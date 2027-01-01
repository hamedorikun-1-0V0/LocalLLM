"""Build one immutable Windows CUDA wheel from a committed source tree, without pip install."""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from source_lib import (
    ARCH,
    ROOT,
    materialize,
    read_files,
    require,
    rev,
    tree,
    verify_wheel,
)


def compiler_environment(jobs, temp):
    env = dict(os.environ)
    cuda = Path(env.get("CUDA_HOME", r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.0"))
    vcvars = Path(
        env.get(
            "VCVARS64",
            r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat",
        )
    )
    clang = env.get("EXL3_MOE_CLANG_CL") or env.get("CLANG_CL") or shutil.which("clang-cl.exe")
    if not clang:
        clang = next(
            (
                str(p)
                for p in (
                    Path.home() / "scoop/apps/llvm/current/bin/clang-cl.exe",
                    Path(r"C:\Program Files\LLVM\bin\clang-cl.exe"),
                )
                if p.is_file()
            ),
            "",
        )
    require(
        (cuda / "bin/nvcc.exe").is_file() and vcvars.is_file() and Path(clang).is_file(),
        "Set CUDA_HOME, VCVARS64 and CLANG_CL for CUDA 13.0, VS 2022 and LLVM",
    )
    require(not any(x in str(vcvars) for x in ('"', "%", "\r", "\n")), "Unexpected vcvars path")
    env.update(TMP=str(temp), TEMP=str(temp), LLM_VCVARS_PATH=str(vcvars))
    init = subprocess.run(
        'cmd.exe /d /u /c call "%LLM_VCVARS_PATH%" >nul && set', stdout=subprocess.PIPE, env=env, check=True
    )
    for line in init.stdout.decode("utf-16-le").splitlines():
        key, sep, value = line.partition("=")
        if (
            sep
            and key
            and key.upper().startswith(
                (
                    "PATH",
                    "INCLUDE",
                    "LIB",
                    "VCTOOLS",
                    "VSINSTALL",
                    "WINDOWSSDK",
                    "UNIVERSALCRT",
                    "UCRT",
                    "VSCMD",
                )
            )
        ):
            env[key.upper()] = value
    env["PATH"] = os.pathsep.join((str(cuda / "bin"), str(Path(sys.executable).parent), env["PATH"]))
    env.update(
        CUDA_HOME=str(cuda),
        CUDA_PATH=str(cuda),
        EXL3_MOE_CLANG_CL=clang,
        TORCH_CUDA_ARCH_LIST=ARCH,
        MAX_JOBS=str(jobs),
        DISTUTILS_USE_SDK="1",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        EXLLAMA_VERBOSE="1",
        EXLLAMA_EXT_COMPRESS="require",
    )
    for key in ("EXLLAMA_NOCOMPILE", "EXLLAMA_EXT_DEBUG", "PYTHONPATH"):
        env.pop(key, None)
    require(shutil.which("cl.exe", path=env["PATH"]), "VS C++ environment initialization failed")
    nvcc = subprocess.check_output([str(cuda / "bin/nvcc.exe"), "--version"], env=env, text=True)
    require("release 13.0" in nvcc, "Use CUDA Toolkit 13.0")
    return env


def check_architectures(binary, env):
    tool = Path(env["CUDA_HOME"]) / "bin" / "cuobjdump.exe"
    result = {}
    for kind in ("elf", "ptx"):
        data = subprocess.check_output([str(tool), "--list-" + kind, str(binary)], text=True, env=env)
        result[kind] = dict(collections.Counter(re.findall(r"\.(sm_\d+)\.(?:cubin|ptx)", data)))
    require(
        set(result["elf"]) == {"sm_86", "sm_89", "sm_120"} and set(result["ptx"]) == {"sm_120"},
        "Missing GPU architecture",
    )
    require(
        len(set(result["elf"].values()) | set(result["ptx"].values())) == 1, "Inconsistent GPU payloads"
    )
    return result


def with_fla_notice(data):
    marker = b"[tool.setuptools.package-data]\nexllamav3 = [\n"
    notice = b'    "vendor/fla/LICENSE",\n'
    if notice in data:
        return data
    require(data.count(marker) == 1, "Review upstream package-data before building")
    return data.replace(marker, marker + notice)


def build(opts):
    require(os.name == "nt" and sys.version_info[:2] == (3, 12), "Use Windows Python 3.12")
    require(
        re.fullmatch(r"\d+(?:\.\d+){2,3}(?:\+[a-z0-9]+(?:\.[a-z0-9]+)*)?", opts.version), "Invalid version"
    )
    require(opts.jobs > 0, "Expected positive parallelism")
    import torch

    require(torch.__version__ == "2.11.0+cu130", "Use torch 2.11.0+cu130")
    commit = rev(opts.repo, opts.ref)
    label, _, extra = opts.version.partition("+")
    suffix = "+localllm" + label.replace(".", "") + ("." + extra if extra else "") + ".cu130.torch2.11.0"
    out = opts.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    require(
        not list(out.glob("exllamav3-*" + suffix + "-*.whl")), "Use a new output directory for a rebuild"
    )
    if opts.resume:
        require(re.fullmatch("[a-f0-9]{6}", opts.resume), "Expected a six-character scratch ID")
    work = opts.work.resolve() / (opts.resume or uuid.uuid4().hex[:6])
    require(work.resolve().parent == opts.work.resolve(), "Invalid scratch directory")
    if not opts.resume:
        work.mkdir(parents=True)
    tmp = work / "t"
    tmp.mkdir(exist_ok=True)
    env = compiler_environment(opts.jobs, tmp)
    src = work / "s"
    if opts.resume:
        # Only reuse a private build after reviewing the same source export.
        files = {n: value for n, _, value in read_files(opts.repo, commit)}
        require(
            src.is_dir() and src.resolve().parent == work and not (src / ".git").exists(),
            "Not a build export",
        )
        for name, data in files.items():
            f = src / name
            require(f.resolve().is_relative_to(src) and f.is_file(), "Missing build input " + name)
            content = f.read_bytes()
            require(
                content == data or (name == "pyproject.toml" and content == with_fla_notice(data)),
                "Changed build input " + name,
            )
        for f in src.rglob("*"):
            if not f.is_file():
                continue
            key = f.relative_to(src).as_posix()
            if key in files or key.startswith("exllamav3.egg-info/"):
                continue
            require(
                key == "MANIFEST.in" and f.read_bytes() == b"\ninclude exllamav3/vendor/fla/LICENSE\n",
                "Unexpected build input " + key,
            )
    else:
        materialize(opts.repo, commit, src)
    # Setuptools package-data in the historical engine omits the vendored FLA notice.
    # Include the original notice from the Git tree in this disposable build only.
    require((src / "exllamav3/vendor/fla/LICENSE").is_file(), "Missing vendor license")
    metadata = src / "pyproject.toml"
    metadata.write_bytes(with_fla_notice(metadata.read_bytes()))
    wheel_dir = work / ("wheels-" + uuid.uuid4().hex[:6])
    print("Building", commit, "in", work, flush=True)
    subprocess.run(
        [
            sys.executable,
            "-B",
            "setup.py",
            "egg_info",
            "--tag-build=" + suffix,
            "build",
            "--build-base",
            str(work / "b"),
            "bdist_wheel",
            "--skip-build",
            "--dist-dir",
            str(wheel_dir),
            "--bdist-dir",
            str(work / "wheel_stage"),
        ],
        cwd=src,
        env=env,
        check=True,
    )
    (wheel,) = wheel_dir.glob("*.whl")
    info = verify_wheel(wheel, opts.repo, commit)
    (binary,) = (work / "b").glob("lib.*/*.pyd")
    from source_lib import file_hash

    require(file_hash(binary) == info["binary_sha256"], "Bundled binary mismatch")
    info.update(
        revision=commit,
        tree=tree(opts.repo, commit),
        target=check_architectures(binary, env),
        version=opts.version,
        torch=str(torch.__version__),
    )
    if (src / "tools/audit_ptx.py").is_file():
        for arch in sorted(info["target"]["elf"]):
            record = work / (arch + ".json")
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(src / "tools/audit_ptx.py"),
                    str(binary),
                    "--arch",
                    arch,
                    "--top",
                    "0",
                    "--save-baseline",
                    str(record),
                ],
                env=env,
                check=True,
            )
            kernels = json.loads(record.read_bytes())["kernels"]
            mixed = [v for k, v in kernels.items() if re.search(r"exl3_moe_coop_[ab]_kernelILi0E", k)]
            if (src / "exllamav3/exllamav3_ext/quant/comp_units/exl3_moe_coop_inst_mixed.cu").is_file():
                require(
                    len(mixed) == 2 and all(v["spill_bytes"] == 0 for v in mixed),
                    f"Mixed-kernel resource regression on {arch}",
                )
            info[arch] = dict(kernels=len(kernels), mixed=mixed)
    dest = out / wheel.name
    with wheel.open("rb") as f, dest.open("xb") as g:
        shutil.copyfileobj(f, g)
    require(file_hash(dest) == info["sha256"], "Output checksum mismatch")
    dest.with_suffix(".build.json").write_bytes((json.dumps(info, indent=2) + "\n").encode())
    print(dest, info["sha256"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--version", required=True, help="LocalLLM version without leading v, e.g. 0.3.8.4+kfc.1"
    )
    p.add_argument("--repo", type=Path, default=ROOT / "src/exllamav3")
    p.add_argument("--ref", default="HEAD", help="Commit or release-candidate ref in the engine repo")
    p.add_argument("--work", type=Path, default=ROOT / "tmp/w", help="Short local scratch path for MSVC")
    p.add_argument("--out", type=Path, default=ROOT / "dist")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument(
        "--resume", help="Reuse a trusted local build's six-character scratch ID after a failure"
    )
    build(p.parse_args())
