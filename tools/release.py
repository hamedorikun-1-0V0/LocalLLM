"""Verify or prepare a LocalLLM source pair. No network writes, tags or branch changes."""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

from source_lib import (
    COMPONENTS,
    PROJECT,
    ROOT,
    digest,
    file_hash,
    git,
    load_lock,
    materialize,
    replay,
    require,
    rev,
    text,
    tree,
    verify_wheel,
)


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as out:
        out.write(data)


def duplicate_defs(data, name):
    module = ast.parse(data, filename=name)
    for scope in ast.walk(module):
        if not isinstance(scope, (ast.ClassDef, ast.Module)):
            continue
        seen = {}
        for node in scope.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if any(
                (isinstance(d, ast.Name) and d.id == "overload")
                or (
                    isinstance(d, ast.Attribute)
                    and (
                        d.attr == "overload"
                        or (
                            d.attr in ("setter", "getter", "deleter")
                            and getattr(d.value, "id", None) == node.name
                        )
                    )
                )
                for d in node.decorator_list
            ):
                continue
            if node.name in seen:
                yield f"{name}:{node.lineno}: {node.name} redefines line {seen[node.name]}"
            seen[node.name] = node.lineno


def lint(repo, commit, name):
    """Inspect the recorded blobs, independent of any local config or ignored build files."""
    with tempfile.TemporaryDirectory(prefix="llm-check-") as scratch:
        dest = Path(scratch) / name
        materialize(repo, commit, dest)
        package = dest / "exllamav3" if name == "exllamav3" else dest
        files = sorted(package.rglob("*.py"))
        require(files, "Empty Python source")
        issues = [line for p in files for line in duplicate_defs(p.read_bytes(), str(p.relative_to(dest)))]
        if issues:
            print("\n".join(issues), flush=True)
        ruff = shutil.which("ruff")
        require(ruff, "ruff not found on PATH; install ruff before running release lint")
        p = subprocess.run([ruff, "check", "--no-cache", "--select", "F821,F822", str(package)], cwd=dest)
        require(p.returncode == 0 and not issues, f"{name} release checks failed")
        print(f"{name} checked {len(files)} modules")


def verify_record(repo, r, patch, remote=False):
    require(digest(patch) == r["patch_sha256"], "Patch digest mismatch")
    require(replay(repo, r["base"], patch) == r["tree"], "Patch replay differs from locked source tree")
    git(repo, "merge-base", "--is-ancestor", r["base"], r["revision"])
    require(tree(repo, r["revision"]) == r["tree"], "Locked commit has unexpected tree")
    if r["tag"]:
        require(
            rev(repo, "refs/tags/" + r["tag"]) == r["revision"], "Component tag does not match revision"
        )
    if remote:
        head = "refs/heads/" + r["branch"]
        refs = [head]
        if r["tag"]:
            refs.extend(["refs/tags/" + r["tag"], "refs/tags/" + r["tag"] + "^{}"])
        ids = {s.split()[1]: s.split()[0] for s in text(repo, "ls-remote", r["fork"], *refs).splitlines()}
        require(head in ids, "Source branch does not exist on GitHub")
        if r["tag"]:
            tag = refs[1]
            require(ids.get(tag + "^{}", ids.get(tag)) == r["revision"], "Remote tag mismatch")
        if ids[head] != r["revision"]:
            git(repo, "merge-base", "--is-ancestor", r["revision"], ids[head])


def history(sources):
    records = json.loads((ROOT / "docs/source-history.json").read_bytes())
    count = 0
    for name in COMPONENTS:
        repo = sources / name
        for r in records[name]:
            tag = r["project_version"]
            require(rev(ROOT, "refs/tags/" + tag) == r["project_commit"], f"Project tag {tag} moved")
            require(rev(repo, "refs/tags/" + r["tag"]) == r["revision"], f"Component tag {r['tag']} moved")
            require(tree(repo, r["revision"]) == r["tree"], f"Tree mismatch for {name} {tag}")
            patch = git(ROOT, "show", r["project_commit"] + ":patches/" + name + ".patch")
            require(
                digest(patch) == r["patch_sha256"] and replay(repo, r["upstream_base"], patch) == r["tree"],
                f"Reconstruction failed for {name} {tag}",
            )
            count += 1
    print("Verified historical source pairs:", count // 2)


def verify(args):
    lock = load_lock()
    if args.artifacts:
        require(lock["channel"] == "candidate", "Use --artifacts with a candidate manifest")
        for asset in lock["assets"]:
            path = args.artifacts / asset["name"]
            require(
                path.stat().st_size == asset["bytes"] and file_hash(path) == asset["sha256"],
                "Candidate asset mismatch: " + asset["name"],
            )
            if path.suffix == ".whl":
                args.wheel = path
            else:
                check_bundle(args.sources / path.stem, lock["sources"][path.stem], path)
            print("Verified", asset["name"])
    for name, r in lock["sources"].items():
        repo = args.sources / name
        verify_record(repo, r, (ROOT / r["patch"]).read_bytes(), args.remote)
        if args.lint:
            lint(repo, r["revision"], name)
        print(name, r["revision"], r["tree"], "OK", flush=True)
    if args.history:
        history(args.sources)
    if args.wheel:
        if lock["channel"] in ("release", "candidate"):
            (info,) = [a for a in lock["assets"] if a["name"].endswith(".whl")]
            require(
                info["name"] == args.wheel.name
                and info["sha256"] == file_hash(args.wheel)
                and info["bytes"] == args.wheel.stat().st_size,
                "Wheel does not match versions.json",
            )
        print(
            verify_wheel(args.wheel, args.sources / "exllamav3", lock["sources"]["exllamav3"]["revision"])
        )


def patch_bytes(repo, base, tip):
    return git(
        repo,
        "diff",
        "--no-color",
        "--no-textconv",
        "--no-ext-diff",
        "--no-renames",
        "--full-index",
        "--binary",
        base,
        tip,
        "--",
    )


def check_bundle(repo, record, path):
    git(repo, "bundle", "verify", str(path.resolve()))
    refs = text(repo, "bundle", "list-heads", str(path.resolve())).split()
    require(
        refs == [record["revision"], "refs/heads/" + record["branch"]],
        "Unexpected refs in " + path.name,
    )


def candidate_bundle(repo, record, dest):
    """Export only the reviewed branch and its ancestors. No other remotes, tags or local refs."""
    path = dest.resolve() / (repo.name + ".bundle")
    require(not path.exists(), "Use a new output directory for candidate sources")
    git(repo, "bundle", "create", str(path), "refs/heads/" + record["branch"])
    check_bundle(repo, record, path)
    return dict(name=path.name, bytes=path.stat().st_size, sha256=file_hash(path))


def source_pair(opts):
    spec = load_lock()
    version = opts.version
    require(re.fullmatch(r"\d+(?:\.\d+){2,3}(?:\+[a-z0-9]+(?:\.[a-z0-9]+)*)?", version), "Invalid version")
    is_preview = bool(opts.preview)
    require(is_preview == ("+" in version), "Preview versions need a local suffix such as +kfc.1")
    require(not opts.source_only or is_preview, "Only a preview may omit the wheel")
    branch = opts.preview or ("release/v" + version if opts.rc else "localllm")
    git(opts.sources / "exllamav3", "check-ref-format", "--branch", branch)
    spec.update(
        version=version,
        channel="preview" if is_preview else "candidate" if opts.rc else "release",
        source_tag=None if is_preview or opts.rc else "v" + version,
        assets=[],
    )
    changes = {}
    for name, r in spec["sources"].items():
        repo = opts.sources / name
        new_base = opts.engine_base if name == "exllamav3" else opts.api_base
        base = rev(repo, new_base or r["base"])
        sha = rev(repo, "refs/heads/" + branch)
        require(rev(repo) == sha, f"{name}: use a worktree checked out at {branch}")
        if opts.rc:
            require(text(repo, "branch", "--show-current") == branch, f"{name}: check out {branch}")
            git(repo, "merge-base", "--is-ancestor", "refs/heads/localllm", sha)
        require(
            not text(repo, "status", "--porcelain", "--untracked-files=no"),
            f"Commit tracked changes in {name}",
        )
        git(repo, "merge-base", "--is-ancestor", base, sha)
        git(repo, "merge-base", "--is-ancestor", r["revision"], sha)
        git(repo, "diff", "--check", r["revision"], sha)
        if not is_preview:
            tag = "refs/tags/localllm-v" + version
            if text(repo, "tag", "--list", "localllm-v" + version):
                require(rev(repo, tag) == sha, f"Published tag would move: {tag}")
        patch = patch_bytes(repo, base, sha)
        expected = tree(repo, sha)
        require(replay(repo, base, patch) == expected, f"Invalid patch for {name}")
        r.update(
            base=base,
            revision=sha,
            tree=expected,
            tag=None if is_preview or opts.rc else "localllm-v" + version,
            branch=branch,
            patch_sha256=digest(patch),
        )
        changes[r["patch"]] = patch
        print(name, sha, expected, "patch verified", flush=True)
    return spec, changes


def candidate(opts):
    require(not opts.out.exists(), "Select a new output directory")
    spec, changes = source_pair(opts)
    is_preview = spec["channel"] == "preview"
    if not is_preview:
        require(
            not text(ROOT, "tag", "--list", "v" + opts.version),
            "A project release with that tag already exists",
        )
    for name, r in spec["sources"].items():
        lint(opts.sources / name, r["revision"], name)
    report = {}
    if not opts.source_only:
        wheel = opts.wheel
        engine = opts.sources / "exllamav3"
        if wheel is None:
            folder = opts.out / "artifacts"
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "tools/build_wheel.py"),
                    "--version",
                    opts.version,
                    "--repo",
                    str(engine),
                    "--ref",
                    spec["sources"]["exllamav3"]["revision"],
                    "--out",
                    str(folder),
                    "--work",
                    str(opts.work),
                    "--jobs",
                    str(opts.jobs),
                ],
                check=True,
            )
            (wheel,) = folder.glob("*.whl")
        label, _, extra = opts.version.partition("+")
        expected = (
            "+localllm" + label.replace(".", "") + ("." + extra if extra else "") + ".cu130.torch2.11.0-"
        )
        require(expected in wheel.name, "Wheel version label does not match candidate")
        info = verify_wheel(wheel, engine, spec["sources"]["exllamav3"]["revision"])
        report["wheel"] = info
        if not is_preview:
            artifact = {k: info[k] for k in ("name", "bytes", "sha256")}
            if spec["channel"] == "release":
                artifact["url"] = (
                    f"https://github.com/{PROJECT}/LocalLLM/releases/download/v{opts.version}/"
                    + quote(wheel.name)
                )
            spec["assets"].append(artifact)
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-I",
                str(ROOT / "tools/test_wheel.py"),
                "--sources",
                str(opts.sources),
                "--wheel",
                str(wheel),
                "--out",
                str(opts.out / "tests"),
            ],
            check=True,
        )
        tested = json.loads((opts.out / "tests/report.json").read_bytes())
        require(
            tested["sources"] == {k: v["revision"] for k, v in spec["sources"].items()}
            and tested["wheel"] == info,
            "Tested components differ from locked candidate",
        )
        # Keep a ready-to-distribute wheel in the candidate even for a verified prior build.
        dest = opts.out / "artifacts" / wheel.name
        if dest.resolve() != wheel.resolve():
            require(file_hash(wheel) == info["sha256"], "Wheel changed after validation")
            save(dest, wheel.read_bytes())
        require(file_hash(dest) == info["sha256"], "Copied wheel differs from verified candidate")
        report["results"] = tested["results"]
        if opts.rc:
            for name, record in spec["sources"].items():
                spec["assets"].append(candidate_bundle(opts.sources / name, record, dest.parent))
    else:
        require(is_preview and not opts.wheel, "Source-only generation is only for unreleased previews")
    changes["versions.json"] = (json.dumps(spec, indent=2) + "\n").encode()
    for path, payload in changes.items():
        save(opts.out / path, payload)
    checksums = "".join(f"{digest(data)}  {file}\n" for file, data in sorted(changes.items()))
    if "wheel" in report:
        checksums += f"{info['sha256']}  artifacts/{info['name']}\n"
    for asset in spec["assets"]:
        if asset["name"].endswith(".bundle"):
            checksums += f"{asset['sha256']}  artifacts/{asset['name']}\n"
    save(opts.out / "SHA256SUMS.txt", checksums.encode())
    report.update(
        version=opts.version,
        channel=spec["channel"],
        source_only=opts.source_only,
        sources={k: v["revision"] for k, v in spec["sources"].items()},
    )
    save(opts.out / "checks.json", (json.dumps(report, indent=2) + "\n").encode())
    print("Candidate written to", opts.out)
    if opts.apply:
        require(
            not text(ROOT, "status", "--porcelain", "--untracked-files=no", "--", *changes),
            "Existing tracked changes detected. Review the generated files instead.",
        )
        require(
            text(ROOT, "branch", "--show-current") not in ("main", "master", ""),
            "Use a release worktree to apply a candidate",
        )
        for path, payload in changes.items():
            tmp = (ROOT / path).with_suffix(".candidate")
            save(tmp, payload)
            tmp.replace(ROOT / path)
        print("Updated the three tracked files. Review git diff before committing.")


def changes(opts):
    require(not opts.out.exists(), "Select a new output directory")
    for name in COMPONENTS:
        d = opts.sources / name
        a, b = [
            rev(d, "refs/tags/localllm-v" + version.removeprefix("v")) for version in (opts.old, opts.new)
        ]
        patch = patch_bytes(d, a, b)
        require(replay(d, a, patch) == tree(d, b), "Incremental patch mismatch")
        save(opts.out / (name + ".patch"), patch)
        save(opts.out / (name + ".txt"), git(d, "log", "--reverse", "--oneline", a + ".." + b))
        print(name, a, b, len(patch), "patch bytes")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(required=True)
    for name, fn in (("verify", verify), ("candidate", candidate), ("changes", changes)):
        command = sub.add_parser(name)
        command.set_defaults(fn=fn)
        command.add_argument(
            "--sources", type=Path, default=ROOT / "src", help="Folder containing both fork checkouts"
        )
        if name == "verify":
            command.add_argument("--remote", action="store_true")
            command.add_argument("--history", action="store_true")
            command.add_argument("--lint", action="store_true")
            command.add_argument("--artifacts", type=Path, help="Verify the RC wheel and both Git bundles")
        else:
            command.add_argument("--out", type=Path, required=True)
        if name != "changes":
            command.add_argument("--wheel", type=Path)
        if name == "candidate":
            command.add_argument("--version", required=True)
            channel = command.add_mutually_exclusive_group()
            channel.add_argument("--preview", metavar="FEATURE_BRANCH")
            channel.add_argument(
                "--rc",
                action="store_true",
                help="Test release/v<VERSION> and its wheel before advancing localllm or creating tags",
            )
            command.add_argument("--api-base")
            command.add_argument("--engine-base")
            command.add_argument("--apply", action="store_true")
            command.add_argument(
                "--source-only",
                action="store_true",
                help="Produce an unreleased source preview without a binary",
            )
            command.add_argument("--jobs", type=int, default=4)
            command.add_argument("--work", type=Path, default=ROOT / "tmp/w")
        if name == "changes":
            command.add_argument("old")
            command.add_argument("new")
    opts = p.parse_args()
    opts.sources = opts.sources.resolve()
    if getattr(opts, "wheel", None):
        opts.wheel = opts.wheel.resolve()
    opts.fn(opts)


if __name__ == "__main__":
    main()
