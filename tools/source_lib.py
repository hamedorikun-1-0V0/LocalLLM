"""Shared, read-only source checks and binary-safe Git operations. Python 3.12+."""

from __future__ import annotations

import ast
import base64
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = {"exllamav3": ("turboderp-org", "dev"), "tabbyAPI": ("theroyallab", "main")}
PROJECT = "hamedorikun-1-0V0"
ARCH = "8.6;8.9;12.0+PTX"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load_lock(root=ROOT):
    obj = json.loads((root / "versions.json").read_bytes())
    require(
        obj["schema"] == 1 and set(obj["sources"]) == set(COMPONENTS), "Invalid sources in versions.json"
    )
    require(obj["channel"] in ("release", "candidate", "preview"), "Unsupported channel")
    if obj["channel"] == "candidate":
        require(
            re.fullmatch(r"\d+(?:\.\d+){2,3}", obj["version"]) and obj["source_tag"] is None,
            "An untagged candidate needs a numeric version",
        )
        wheels = [asset for asset in obj["assets"] if asset["name"].endswith(".whl")]
        require(len(wheels) == 1, "A candidate must pin exactly one wheel")
        wheel = wheels[0]
        require(
            len(obj["assets"]) == 3
            and {a["name"] for a in obj["assets"]}
            == {wheel["name"], "exllamav3.bundle", "tabbyAPI.bundle"},
            "Expected both candidate source bundles and the wheel",
        )
        for asset in obj["assets"]:
            require(
                re.fullmatch("[a-f0-9]{64}", asset["sha256"])
                and type(asset["bytes"]) is int
                and asset["bytes"] > 0,
                "Invalid candidate asset",
            )
        require(
            re.fullmatch(r"exllamav3-[A-Za-z0-9+._-]+-cp312-cp312-win_amd64\.whl", wheel["name"])
            and ("+localllm" + obj["version"].replace(".", "") + ".cu130.torch2.11.0-") in wheel["name"],
            "Invalid candidate wheel",
        )
    for name, (owner, branch) in COMPONENTS.items():
        r = obj["sources"][name]
        require(
            r["upstream"] == f"https://github.com/{owner}/{name}.git" and r["upstream_branch"] == branch,
            "Unexpected upstream",
        )
        require(
            r["fork"] == f"https://github.com/{PROJECT}/{name}.git"
            and re.fullmatch(r"[\w][\w./-]*", r["branch"]),
            "Unexpected fork or branch",
        )
        require(
            r["patch"] == f"patches/{name}.patch" and re.fullmatch("[a-f0-9]{64}", r["patch_sha256"]),
            "Invalid patch record",
        )
        for field in ("revision", "base", "tree"):
            require(re.fullmatch("[a-f0-9]{40}", r[field]), f"{name} needs a full {field} ID")
        if obj["channel"] == "release":
            require(
                r["tag"] == "localllm-v" + obj["version"] and r["branch"] == "localllm",
                "Tag/version mismatch",
            )
        else:
            require(r["tag"] is None, "Unreleased components must not claim release tags")
            if obj["channel"] == "candidate":
                require(r["branch"] == "release/v" + obj["version"], "Candidate branch/version mismatch")
    return obj


def git(d, *args, data=None, extra=None):
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "Never",
        "GIT_OPTIONAL_LOCKS": "0",
        **(extra or {}),
    }
    p = subprocess.run(["git", "-C", str(d), *args], input=data, capture_output=True, env=env)
    if p.returncode:
        raise RuntimeError(f"git {args[0]} failed in {d}\n" + p.stderr.decode("utf-8", "replace")[-1000:])
    return p.stdout


def text(d, *args, **kw):
    return git(d, *args, **kw).decode("utf-8").strip()


def rev(d, ref="HEAD"):
    return text(d, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")


def tree(d, ref="HEAD"):
    return text(d, "rev-parse", "--verify", "--end-of-options", ref + "^{tree}")


def replay(d, base, patch):
    """An alternate object database and a fresh index keep the checkout untouched."""
    common = Path(text(d, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "objects"
    with tempfile.TemporaryDirectory(prefix="llm-verify-") as tmp:
        root = Path(tmp)
        git(root, "init", "--quiet", "--bare")
        (root / "objects" / "info" / "alternates").write_bytes((common.as_posix() + "\n").encode())
        git(root, "read-tree", base)
        if patch:
            git(root, "apply", "--binary", "--cached", "--whitespace=nowarn", "-", data=patch)
        return text(root, "write-tree")


def read_files(repo, commit, prefix=None):
    """Read blobs and modes without checking out the requested revision."""
    entries = git(repo, "ls-tree", "-rz", commit, *(("--", prefix) if prefix else ())).split(b"\0")
    objects = []
    for item in entries:
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        mode, kind, oid = meta.split()
        require(kind == b"blob" and mode in (b"100644", b"100755"), f"Unexpected repository entry {path!r}")
        objects.append((path.decode("utf8"), mode, oid))
    buffer = io.BytesIO(
        git(repo, "cat-file", "--batch", data=b"".join(oid + b"\n" for _, _, oid in objects))
    )
    for name, mode, oid in objects:
        actual, kind, size = buffer.readline().split()
        require(oid == actual and kind == b"blob", f"Invalid object for {name}")
        content = buffer.read(int(size))
        require(buffer.read(1) == b"\n", f"Truncated object {name}")
        yield name, mode, content


def materialize(repo, commit, dest):
    dest.mkdir(parents=True, exist_ok=False)
    for name, mode, data in read_files(repo, commit):
        path = (dest / name).resolve()
        require(path.is_relative_to(dest.resolve()), "Unexpected export path")
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as f:
            f.write(data)
        if mode == b"100755" and os.name != "nt":
            path.chmod(0o755)


def package_version(raw):
    module = ast.parse(raw)
    if len(module.body) == 1 and isinstance(module.body[0], ast.Assign):
        assign = module.body[0]
        if len(assign.targets) == 1 and getattr(assign.targets[0], "id", None) == "__version__":
            v = ast.literal_eval(assign.value)
            require(isinstance(v, str), "Version must be a string")
            return v
    raise ValueError("Expected only a __version__ assignment")


def verify_wheel(path, repo, commit):
    """Validate wheel contents without running code supplied by the archive."""
    path = Path(path)
    h = file_hash(path)
    historic = h == "13a6cde95ab838aa910025ed81e96be41c67bcdfb53d9911db8c5494055e30a4"
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        require(len(names) == len(z.namelist()) and z.testzip() is None, "Invalid wheel archive")
        require(
            all(
                not n.startswith("/") and "\\" not in n and ":" not in n and ".." not in n.split("/")
                for n in names
            ),
            "Unsafe wheel path",
        )
        (record,) = [s for s in names if s.endswith(".dist-info/RECORD")]
        prefix = record.split("/")[0] + "/"
        metadata = BytesParser().parsebytes(z.read(prefix + "METADATA"), headersonly=True)
        platform = BytesParser().parsebytes(z.read(prefix + "WHEEL"), headersonly=True)
        require(
            metadata["Name"] == "exllamav3" and platform["Tag"] == "cp312-cp312-win_amd64",
            "Unexpected wheel metadata",
        )
        require(
            path.name == f"exllamav3-{metadata['Version']}-cp312-cp312-win_amd64.whl",
            "Wheel filename and metadata disagree",
        )
        rows = list(csv.reader(io.StringIO(z.read(record).decode("utf8"))))
        require(
            len(rows) == len(names) and {r[0] for r in rows} == names, "Wheel RECORD does not match archive"
        )
        for name, checksum, n in rows:
            if name == record:
                continue
            data = z.read(name)
            value = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            require(checksum == "sha256=" + value and n == str(len(data)), "Wheel RECORD mismatch: " + name)
        expected = {n: raw for n, _, raw in read_files(repo, commit, "exllamav3")}
        runtime = "exllamav3/version.py"
        if historic:
            # The original v0.3.8.4 release predates the license packaging fix.
            expected.pop("exllamav3/vendor/fla/LICENSE", None)
        (native,) = [n for n in names if n.endswith(".pyd")]
        require(native == "exllamav3_ext.cp312-win_amd64.pyd", "Wrong extension name")
        packaged = {n for n in names if n != native and not n.startswith(prefix)}
        require(
            packaged == set(expected), f"Wheel and Git files differ: {sorted(packaged ^ set(expected))[:8]}"
        )
        for file, source in expected.items():
            raw = z.read(file)
            if historic and file == runtime:
                require(
                    package_version(raw) == package_version(source) + "+localllm0384.cu130.torch2.11.0",
                    "Unexpected historical version",
                )
            else:
                equal = raw == source or (
                    b"\0" not in source and raw.replace(b"\r\n", b"\n") == source.replace(b"\r\n", b"\n")
                )
                require(equal, "Wheel source mismatch: " + file)
        binary_sha = digest(z.read(native))
    return dict(
        name=path.name,
        bytes=path.stat().st_size,
        sha256=h,
        binary_sha256=binary_sha,
        source_count=len(packaged),
    )
