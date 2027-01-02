"""Run one shipped profile against the pinned wheel inside a disposable, authenticated ASGI app."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_lib import ROOT, file_hash, load_lock, materialize, require, verify_wheel


def set_arg(args, key, value):
    if key in args:
        args[args.index(key) + 1] = str(value)
    else:
        args.extend((key, str(value)))


def prepare(home, profile, models, output, seed):
    """Only the checked-in templates supply commands. No live config, tokens or warm-start requests."""
    item = yaml.safe_load((ROOT / "llama-swap.example.yaml").read_bytes())["models"][profile]
    model = item["useModelName"]
    require((models / model / "config.json").is_file(), "Missing model " + model)
    args = item["cmd"].split()[2:]
    env = dict(line.split("=", 1) for line in item["env"])
    env.pop("EXL3_WARM_START_FILE", None)
    env.update(
        EXL3_EXPERT_STATS_DIR=str(output / "profiles"),
        EXL3_EXPERT_STATS_MIN_STEPS="1",
        EXL3_REPO_SAM_DIRS=str(home / "wheel/exllamav3"),
    )
    if "EXL3_DRAFT_PROPOSAL_HEAD" in env:
        path = models / Path(env["EXL3_DRAFT_PROPOSAL_HEAD"]).name
        require(path.is_file(), "Missing proposal head: " + str(path))
        env["EXL3_DRAFT_PROPOSAL_HEAD"] = str(path)
    if "--draft-model-dir" in args:
        set_arg(args, "--draft-model-dir", models)
        draft = args[args.index("--draft-model-name") + 1]
        require((models / draft / "config.json").is_file(), "Missing draft " + draft)
    if "--model-name" in args:
        require(args[args.index("--model-name") + 1] == model, "Unexpected model name")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        set_arg(args, "--port", sock.getsockname()[1])
    set_arg(args, "--disable-auth", "false")
    cfg = yaml.safe_load((ROOT / "tabby_config.example.yml").read_bytes())
    cfg["network"].update(host="127.0.0.1", disable_auth=False, allowed_origins=[], enable_metrics=True)
    cfg["logging"].update(log_auth_keys=False, log_live_status=False)
    cfg["model"].update(model_dir=str(models), model_name=model)
    cfg["lora"] = {"lora_dir": str(home / "loras")}
    cfg["memory"].update(disk_cache_dir=str(home / "cache"), disk_cache_size=1024)
    (home / "config.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (home / "sampler_overrides").mkdir()
    shutil.copyfile(
        home / "tabby/sampler_overrides/safe_defaults.yml", home / "sampler_overrides/safe_defaults.yml"
    )
    return dict(profile=profile, model=model, argv=args, env=env, seed=seed, output=str(output))


def sample_adapter(model, home):
    """Exercise hot attach/detach on one actual attention projection with local rank-8 test weights."""
    import torch
    from exllamav3.modules import Linear
    from safetensors.torch import save_file

    layer = next(
        s
        for s in model
        if isinstance(s, Linear) and not s.is_sliced and s.key.endswith(".self_attn.o_proj")
    )
    directory = home / "loras/smoke"
    directory.mkdir(parents=True)
    generator = torch.Generator().manual_seed(67)
    prefix = "base_model.model." + layer.key
    tensors = {
        prefix + ".lora_A.weight": (
            0.005 * torch.randn(8, layer.in_features_unpadded, generator=generator)
        ).half(),
        prefix + ".lora_B.weight": (
            0.005 * torch.randn(layer.out_features_unpadded, 8, generator=generator)
        ).half(),
    }
    save_file(tensors, directory / "adapter_model.safetensors")
    (directory / "adapter_config.json").write_text(
        json.dumps(dict(peft_type="LORA", r=8, lora_alpha=8, target_modules=["o_proj"])), encoding="utf-8"
    )
    return layer.key


def placement_mode(infer_params):
    """A configured promotion count only takes effect when the loader enables spare slots."""
    modules = getattr(infer_params, "moe_cpu_swap_modules", None) or ()
    if not modules:
        return "none"
    if any(getattr(m, "_split_spares", 0) for m in modules):
        require(getattr(infer_params, "moe_cpu_promote_state", None) is not None, "Missing promotion state")
        return "promote"
    return "sweep"


async def exercise(home, run, report):
    import httpx
    from common import auth, model
    from endpoints.server import setup_app

    app = setup_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:

        async def query(path, data=None, admin=False):
            headers = (
                {"x-admin-key": auth.AUTH_KEYS.admin_key}
                if admin
                else {"x-api-key": auth.AUTH_KEYS.api_key}
            )
            async with asyncio.timeout(180):
                if data is None:
                    resp = await client.get(path, headers=headers)
                else:
                    resp = await client.post(path, json=data, headers=headers)
            require(resp.status_code == 200, f"{path}: HTTP {resp.status_code} {resp.text[:180]}")
            return resp.text if path == "/metrics" else resp.json()

        unauthorized = (await client.get("/v1/status")).status_code
        require(unauthorized == 401, "Expected an authenticated test server")
        status = await query("/v1/status")
        require(Path(status["model"]).name == run["model"], "Unexpected backend model")
        report.update(context=model.container.max_seq_len, unauthorized=unauthorized)
        normal = dict(
            prompt="Pattern 1 2 3. Continue this list one number at a time. " * 42 + "\n1 2 3 4 5",
            max_tokens=48,
            temperature=0,
            stream=False,
        )
        usage = []
        for _ in range(2):
            reply = await query("/v1/completions", normal)
            used = reply["usage"]
            require(reply["choices"] and used["completion_tokens"] > 0, "Empty generation")
            usage.append(used)
        cached = usage[-1]["prompt_tokens_details"]["cached_tokens"]
        require(cached > 0, "Repeated prompt missed cache")
        code = "<|im_start|>user\nWrite a complete Python streaming CSV reader and tests. Support newlines inside quotes, escaped quotes, partial UTF-8 chunks and delimiters.<|im_end|>\n<|im_start|>assistant\n<think>"
        reply = await query("/v1/completions", dict(normal, prompt=code, min_tokens=768, max_tokens=768))
        require(
            reply["choices"] and reply["usage"]["completion_tokens"] == 768, "Truncated long generation"
        )
        usage.append(reply["usage"])
        before = (await query("/v1/status"))["cache"]
        metrics = await query("/metrics")
        after = (await query("/v1/status"))["cache"]
        report["placement"] = placement_mode(model.container.model.config.infer_params)
        promotion = report["placement"] == "promote"
        if report["fixed_swap"] != "off":
            require(promotion, "Code profile did not enable promotion")
        # Disabled tiers do not have a live controller. Their Prometheus counters
        # must still read zero, while active tiers must expose real status values.
        optional = set()
        if not after["disk_max_bytes"]:
            optional.add("disk_page_waits")
        if not promotion:
            optional.add("moe_fixed_swaps")
        for name, key, factor in (
            ("ngram_wait_seconds_total", "ngram_wait_ms", 0.001),
            ("kv_cache_page_waits_total", "disk_page_waits", 1),
            ("moe_fixed_swaps_total", "moe_fixed_swaps", 1),
        ):
            (sample,) = [line for line in metrics.splitlines() if line.startswith("tabbyapi:" + name + " ")]
            value = float(sample.split()[-1])
            if key in optional:
                require(value == before.get(key, 0) == after.get(key, 0) == 0, "Inactive counter: " + key)
                continue
            require(
                before[key] * factor - 1e-6 <= value <= after[key] * factor + 1e-6,
                "Counter mismatch: " + key,
            )
        swaps = after.get("moe_fixed_swaps", 0)
        if report["fixed_swap"] == "off":
            require(swaps == 0, "Unexpected fixed exchange in the default profile")
        require(after["ngram_small_lookups"] > 0, "Expected small n-gram lookups")
        report.update(
            generated=[u["completion_tokens"] for u in usage],
            cached_tokens=cached,
            metrics_verified=True,
            fixed_swaps=swaps,
            batches=after["moe_fixed_batches"] if promotion else 0,
            max_swap_ms=after["moe_fixed_max_ms"] if promotion else 0,
            disk_bytes=after["disk_max_bytes"],
            ngram_lookups=after["ngram_small_lookups"],
        )
        if run["profile"].endswith("-lora"):
            require(not report["disk_bytes"], "LoRA needs disk caching disabled")
            target = sample_adapter(model.container.model, home)
            attached = await query(
                "/v1/lora/load", {"loras": [{"name": "smoke", "scaling": 0.8}]}, admin=True
            )
            require(attached == {"success": ["smoke"], "failure": []}, "Failed to attach sample adapter")
            require(
                (await query("/v1/status"))["loras"] == [{"name": "smoke", "scaling": 0.8}],
                "Adapter inactive",
            )
            active = await query("/v1/completions", dict(normal, prompt="A day in the mountains"))
            await query("/v1/lora/unload", {}, admin=True)
            require((await query("/v1/status"))["loras"] == [], "Adapter not unloaded")
            detached = await query("/v1/completions", normal)
            extra = [data["usage"]["completion_tokens"] for data in (active, detached)]
            require(min(extra) > 0, "Empty generation across LoRA hot swap")
            report.update(lora_target=target, lora_active_and_removed_tokens=extra)
        else:
            require(report["disk_bytes"] > 0, "No disk cache")


def worker(home):
    run = json.loads((home / "input.json").read_bytes())
    output = Path(run["output"])
    wheel, tabby = home / "wheel", home / "tabby"
    os.chdir(home)
    paths = [str(wheel), str(tabby), str(ROOT)]
    sys.path[:0] = paths
    for key in tuple(os.environ):
        if key.startswith(("EXL3_", "TABBY_", "LOCALLLM_")):
            os.environ.pop(key)
    os.environ.update(run["env"])
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join(paths),
        XDG_CACHE_HOME=str(home / "runtime"),
        TEMP=str(home),
        TMP=str(home),
    )
    import run_tabby_managed as managed

    args = managed._consume_local_preset(run["argv"], os.environ)
    managed._apply_pinned_ram_headroom_guard()
    managed._disable_windows_power_throttling()
    profiles = Path(os.environ["EXL3_EXPERT_STATS_DIR"])
    require(profiles.resolve().is_relative_to(output), "Tests need a private profile directory")
    profiles.mkdir(parents=True)
    if run["seed"]:
        seed = Path(run["seed"])
        require(seed.suffix == ".json" and seed.is_file(), "Expected a saved profile")
        shutil.copyfile(seed, profiles / seed.name)

    sys.argv = [str(tabby / "main.py"), *args]
    import main as tabby_main
    from endpoints import server
    from common import model
    import exllamav3
    import exllamav3_ext
    from exllamav3.modules.moe_history import fixed_mode, session_profiles_enabled

    require(Path(tabby_main.__file__).resolve().parent == tabby, "Unexpected backend")
    require(Path(exllamav3.__file__).resolve().is_relative_to(wheel), "Unexpected engine")
    extension = Path(exllamav3_ext.__file__).resolve()
    require(
        extension.parent == wheel and file_hash(extension) == run["wheel"]["binary_sha256"],
        "Unexpected CUDA extension",
    )
    report = dict(
        profile=run["profile"],
        model=run["model"],
        wheel=run["wheel"],
        sources=run["sources"],
        stats="session" if session_profiles_enabled() else "ema",
        fixed_swap=fixed_mode(),
        seeded=bool(run["seed"]),
    )
    if run["profile"].endswith("-code"):
        require(report["stats"] == "session" and report["fixed_swap"] == "live", "Code preset inactive")
    else:
        require(report["stats"] == "ema" and report["fixed_swap"] == "off", "Default behavior changed")

    async def in_process(host, port):
        require(host == "127.0.0.1", "Expected local configuration")
        try:
            await exercise(home, run, report)
        except BaseException:
            if model.container:
                await model.unload_model(skip_wait=True, shutdown=True)
            raise

    server.start_api = in_process
    tabby_main.entrypoint()
    require(report.get("metrics_verified") and model.container is None, "Model did not finish and unload")
    saved = list(profiles.glob("*.json"))
    if report["placement"] != "none":
        require(len(saved) == 1, "Expected one saved profile")
        profile = json.loads(saved[0].read_bytes())
        require(
            Path(profile["model_dir"]).name == run["model"] and profile["layers"],
            "Invalid placement profile",
        )
        if report["stats"] == "session":
            require(profile.get("steps", 0) > 0 and profile.get("layer_steps"), "Missing session data")
        elif not run["seed"]:
            require(
                "layer_steps" not in profile and "steps" not in profile, "Default now writes session data"
            )
        report.update(
            profile_file=str(saved[0].relative_to(output)),
            layers=len(profile["layers"]),
            steps=profile.get("steps"),
        )
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, help="Model ID in llama-swap.example.yaml")
    parser.add_argument("--models", type=Path, default=ROOT / "models")
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--seed", type=Path, help="Copy one prior profile for a reload check")
    parser.add_argument("--out", type=Path, required=True, help="Fresh local folder for report and profile")
    opts = parser.parse_args()
    output = opts.out.resolve()
    require(not output.exists(), "Use a fresh output folder")
    lock = load_lock()
    (asset,) = [a for a in lock["assets"] if a["name"].endswith(".whl")]
    require(
        asset["name"] == opts.wheel.name and file_hash(opts.wheel) == asset["sha256"], "Unexpected wheel"
    )
    sources = lock["sources"]
    info = verify_wheel(opts.wheel, ROOT / "src/exllamav3", sources["exllamav3"]["tree"])
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="llm-smoke-") as path:
        home = Path(path).resolve()
        materialize(ROOT / "src/tabbyAPI", sources["tabbyAPI"]["tree"], home / "tabby")
        with zipfile.ZipFile(opts.wheel) as wheel:
            wheel.extractall(home / "wheel")
        seed = str(opts.seed.resolve()) if opts.seed else None
        run = prepare(home, opts.profile, opts.models.resolve(), output, seed)
        run.update(wheel=info, sources={k: v["revision"] for k, v in sources.items()})
        (home / "input.json").write_text(json.dumps(run), encoding="utf8")
        subprocess.run(
            [sys.executable, "-B", "-I", str(Path(__file__).resolve()), "worker", str(home)], check=True
        )
    print("Profile verified:", opts.profile, output / "report.json")


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(Path(sys.argv[2]).resolve())
    else:
        main()
