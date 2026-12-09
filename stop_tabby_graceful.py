import subprocess
import sys
import urllib.request


def main():
    if len(sys.argv) < 3:
        sys.exit(0)
    port = sys.argv[1]
    pid = sys.argv[2]

    # 1. Gracefully unload model so ExLlamaV3 saves hot expert_stats & flushes kv_disk_cache
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/model/unload",
            data=b"",
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception:
        pass

    # 2. Force-terminate the entire process tree to guarantee 0 VRAM / 0 RAM residue
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", pid],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


if __name__ == "__main__":
    main()
