import ctypes
import json
import os
import runpy
import sys
import threading
import time
import urllib.error
import urllib.request


def _consume_local_preset(argv: list[str], env) -> list[str]:
    """Apply the optional code profile before TabbyAPI or the engine is imported."""
    if not argv or argv[0] != "--localllm-kfc-code":
        return argv
    # Never train the everyday model's placement profile on the optional code path.
    root = env.get("EXL3_EXPERT_STATS_DIR") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "expert_stats"
    )
    env["EXL3_EXPERT_STATS_DIR"] = os.path.join(root, "kfc-code")
    env["EXL3_EXPERT_STATS_MODE"] = "session"
    env["EXL3_MOE_MIXED_GEMV_MIN_ROWS"] = "4"
    env["EXL3_MOE_MIXED_PREFILL_ROWS"] = "0"
    env["EXL3_MOE_FIXED_SWAP"] = "live"
    env["EXL3_MOE_FIXED_SWAP_PAGEABLE"] = "0"
    # Respect an explicit YAML/user BOOST limit; only supply the conservative 4-slot default when unset.
    raw_slots = str(env.get("EXL3_MOE_DECODE_BOOST_SLOTS", "")).strip()
    if not raw_slots:
        env["EXL3_MOE_DECODE_BOOST_SLOTS"] = "4"
    else:
        try:
            slots = int(raw_slots)
        except ValueError:
            slots = 0
        env["EXL3_MOE_DECODE_BOOST_SLOTS"] = str(max(0, slots))
    return argv[1:]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _get_avail_phys_mib() -> int | None:
    if os.name != "nt":
        return None
    try:
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullAvailPhys // (1024 * 1024))
    except Exception:
        pass
    return None


def _apply_pinned_ram_headroom_guard():
    """PolyStrata-inspired resident headroom guard: clamp EXL3_MOE_PINNED_MAX_MIB when host
    free physical RAM is tight (e.g., IDE/browser/game running), while keeping full configured
    budget untouched whenever ample RAM is available."""
    if os.environ.get("EXL3_MOE_PINNED_ARENA", "0").strip() not in ("1", "true", "True"):
        return
    try:
        configured = int(os.environ.get("EXL3_MOE_PINNED_MAX_MIB", "0").strip() or "0")
    except ValueError:
        return
    if configured <= 0:
        return

    try:
        headroom = int(os.environ.get("EXL3_RAM_HEADROOM_MIB", "2560").strip() or "2560")
    except ValueError:
        headroom = 2560
    if headroom <= 0:
        return

    avail = _get_avail_phys_mib()
    if avail is None:
        return

    # Reserve headroom + ~1.5 GiB baseline non-pinned process working set (~4.0 GiB total safety margin)
    safe_cap = max(2048, avail - headroom - 1536)
    if safe_cap < configured:
        os.environ["EXL3_MOE_PINNED_MAX_MIB"] = str(safe_cap)
        print(
            f"[managed-guard] Avail RAM={avail} MiB (headroom={headroom} MiB): "
            f"clamped EXL3_MOE_PINNED_MAX_MIB {configured} -> {safe_cap} MiB to prevent system stall",
            flush=True,
        )
    else:
        print(
            f"[managed-guard] Avail RAM={avail} MiB >= needed: keeping full "
            f"EXL3_MOE_PINNED_MAX_MIB={configured} MiB",
            flush=True,
        )


def _parse_host_port(argv: list[str]) -> tuple[str, int]:
    host = "127.0.0.1"
    port = 5000
    for i, a in enumerate(argv):
        if a == "--host" and i + 1 < len(argv):
            host = argv[i + 1]
        elif a.startswith("--host="):
            host = a.split("=", 1)[1]
        elif a == "--port" and i + 1 < len(argv):
            try:
                port = int(argv[i + 1])
            except ValueError:
                pass
        elif a.startswith("--port="):
            try:
                port = int(a.split("=", 1)[1])
            except ValueError:
                pass
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    return host, port


def _http_json(url: str, payload: dict | None = None, timeout: float = 10.0) -> tuple[int, dict | None]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=("POST" if payload is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(body) if body.strip() else None)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:
        return 0, None


def _has_active_jobs(base_url: str) -> bool:
    code, data = _http_json(f"{base_url}/v1/status", timeout=3.0)
    if code != 200 or not isinstance(data, dict):
        return False
    jobs = data.get("jobs") or []
    for j in jobs:
        stage = str(j.get("stage", "")).lower()
        if stage and stage != "finished":
            return True
    return False


def _warm_start_worker(host: str, port: int, cfg_path: str):
    """PolyStrata-inspired warm_start: waits for /health 200, yields to any active user
    requests via /v1/status, then silently pre-fills configured system/agent prefixes into
    TabbyAPI's #537 prefix/disk cache with max_tokens=1."""
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception as e:
        print(f"[warm-start] Skip: failed to read {cfg_path}: {e}", flush=True)
        return

    if not cfg.get("enabled", True):
        return
    prompts = cfg.get("prompts") or []
    if not prompts:
        return

    base_url = f"http://{host}:{port}"
    delay_sec = float(cfg.get("delay_sec", 2.0))
    idle_poll_sec = float(cfg.get("idle_poll_sec", 1.5))
    max_wait_health = float(cfg.get("health_timeout_sec", 240.0))

    # 1. Wait until TabbyAPI /health returns 200
    t0 = time.monotonic()
    while time.monotonic() - t0 < max_wait_health:
        code, _ = _http_json(f"{base_url}/health", timeout=2.5)
        if code == 200:
            break
        time.sleep(1.0)
    else:
        print("[warm-start] Timed out waiting for /health; aborting.", flush=True)
        return

    # 2. Grace delay so an immediate cold-wake user request enters the queue first
    if delay_sec > 0:
        time.sleep(delay_sec)

    # 3. Fire silent max_tokens=1 prefills only when server has 0 active user jobs
    for idx, entry in enumerate(prompts):
        if not isinstance(entry, dict) or not entry.get("enabled", True):
            continue
        name = entry.get("name", f"prompt_{idx}")

        # Yield politely if user request is running
        waited = 0.0
        while _has_active_jobs(base_url) and waited < 120.0:
            time.sleep(idle_poll_sec)
            waited += idle_poll_sec
        if _has_active_jobs(base_url):
            print(f"[warm-start] Server busy >120s, skipping '{name}'.", flush=True)
            continue

        t_req = time.perf_counter()
        if "messages" in entry:
            payload = {
                "messages": entry["messages"],
                "max_tokens": int(entry.get("max_tokens", 1)),
                "temperature": 0.0,
                "stream": False,
            }
            if entry.get("tools"):
                payload["tools"] = entry["tools"]
            if "chat_template_kwargs" in entry:
                payload["chat_template_kwargs"] = entry["chat_template_kwargs"]
            endpoint = f"{base_url}/v1/chat/completions"
        elif "prompt" in entry:
            payload = {
                "prompt": entry["prompt"],
                "max_tokens": int(entry.get("max_tokens", 1)),
                "temperature": 0.0,
                "stream": False,
            }
            endpoint = f"{base_url}/v1/completions"
        else:
            continue

        code, resp = _http_json(endpoint, payload=payload, timeout=90.0)
        dt = time.perf_counter() - t_req
        if code == 200 and isinstance(resp, dict):
            usage = resp.get("usage") or {}
            ptok = usage.get("prompt_tokens", "?")
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            print(
                f"[warm-start] Pre-warmed '{name}' in {dt:.2f}s "
                f"(prompt_tokens={ptok}, cached={cached})",
                flush=True,
            )
        else:
            print(f"[warm-start] Failed '{name}' (HTTP {code}, {dt:.2f}s)", flush=True)


def _maybe_start_warm_start(argv: list[str]):
    cfg_path = os.environ.get("EXL3_WARM_START_FILE", "").strip()
    if not cfg_path or not os.path.isfile(cfg_path):
        return
    host, port = _parse_host_port(argv)
    th = threading.Thread(
        target=_warm_start_worker,
        args=(host, port, cfg_path),
        name="polystrata-warm-start",
        daemon=True,
    )
    th.start()


def _disable_windows_power_throttling():
    """Exempt headless tray-managed TabbyAPI from Windows 10/11 EcoQoS execution-speed
    throttling and E-core drift on hybrid CPUs (Infernix power_throttling.cpp, strictly lossless)."""
    if os.name != "nt":
        return
    if os.environ.get("EXL3_WIN_DISABLE_POWER_THROTTLING", "1").strip().lower() in ("", "0", "false", "off"):
        return
    try:
        class _PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [
                ("Version", ctypes.c_ulong),
                ("ControlMask", ctypes.c_ulong),
                ("StateMask", ctypes.c_ulong),
            ]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
        k32.SetProcessInformation.restype = ctypes.c_int
        st = _PROCESS_POWER_THROTTLING_STATE(Version=1, ControlMask=1, StateMask=0)
        if k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st)):
            print("[managed-guard] Windows ProcessPowerThrottling disabled (EcoQoS exempt)", flush=True)
    except Exception:
        pass


def main():
    sys.argv[1:] = _consume_local_preset(sys.argv[1:], os.environ)
    _disable_windows_power_throttling()
    _apply_pinned_ram_headroom_guard()
    _maybe_start_warm_start(sys.argv[1:])

    tabby_dir = os.environ.get("LOCALLLM_TABBY_DIR", "").strip() or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "src", "tabbyAPI"
    )
    os.chdir(tabby_dir)
    if tabby_dir not in sys.path:
        sys.path.insert(0, tabby_dir)
    sys.argv = [os.path.join(tabby_dir, "main.py")] + sys.argv[1:]
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
