"""Build a local Windows RC ZIP from a clean release commit and its verified artifacts."""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from release import save, verify
from source_lib import ROOT, digest, file_hash, git, load_lock, require, rev, text


def pack(sources, candidate, out):
    lock = load_lock()
    require(lock["channel"] == "candidate", "Expected a candidate")
    require(
        text(ROOT, "branch", "--show-current") == "release/v" + lock["version"], "Wrong candidate branch"
    )
    require(
        not text(ROOT, "status", "--porcelain", "--untracked-files=no"), "Commit the release files first"
    )
    project = rev(ROOT)
    checksum = out.with_suffix(".zip.sha256")
    require(out.suffix == ".zip" and not out.exists() and not checksum.exists(), "Use a new .zip name")
    verify(
        argparse.Namespace(
            sources=sources,
            artifacts=candidate / "artifacts",
            remote=False,
            history=False,
            lint=False,
            wheel=None,
        )
    )
    report = json.loads((candidate / "checks.json").read_bytes())
    require(report["channel"] == "candidate" and report["version"] == lock["version"], "Wrong test report")
    require(report["sources"] == {k: r["revision"] for k, r in lock["sources"].items()}, "Untested sources")
    expected = {a["name"]: a for a in lock["assets"]}
    require(report["wheel"]["sha256"] == expected[report["wheel"]["name"]]["sha256"], "Untested wheel")
    require(all(report["results"][k]["passed"] > 0 for k in ("engine", "api")), "Missing test runs")
    require(
        (ROOT / "versions.json").read_bytes() == (candidate / "versions.json").read_bytes(), "Lock drift"
    )

    # The project archive comes from Git, never the live installation or a recursive directory walk.
    with ZipFile(io.BytesIO(git(ROOT, "archive", "--format=zip", project))) as source:
        contents = {name: source.read(name) for name in source.namelist() if not name.endswith("/")}
    require(not any(n.startswith(("dist/", "src/")) for n in contents), "Unexpected tracked assets")
    for name, asset in expected.items():
        data = (candidate / "artifacts" / name).read_bytes()
        require(digest(data) == asset["sha256"], "Artifact changed during packing")
        contents["dist/" + name] = data
    contents["dist/project-commit.txt"] = (project + "\n").encode()
    sums = "".join(f"{digest(data)}  {name}\n" for name, data in sorted(contents.items()))
    contents["SHA256SUMS.txt"] = sums.encode()
    out.parent.mkdir(exist_ok=True, parents=True)
    with ZipFile(out, "x") as archive:
        for name, data in sorted(contents.items()):
            entry = ZipInfo("LocalLLM/" + name)
            entry.compress_type = ZIP_STORED if name.endswith((".whl", ".bundle")) else ZIP_DEFLATED
            archive.writestr(entry, data)
    with ZipFile(out) as archive:
        require(len(archive.namelist()) == len(contents), "Incomplete ZIP")
        for name, data in contents.items():
            require(archive.read("LocalLLM/" + name) == data, "ZIP contents differ: " + name)
    save(checksum, (file_hash(out) + "  " + out.name + "\n").encode())
    print(out, len(contents), "files", file_hash(out))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sources", type=Path, default=ROOT / "src")
    p.add_argument("--candidate", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    pack(args.sources.resolve(), args.candidate.resolve(), args.out.resolve())
