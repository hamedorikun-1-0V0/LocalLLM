"""Review official updates without changing source, index, branches or local runtime files."""

from __future__ import annotations

import argparse
import collections
import json
import re
import subprocess
from pathlib import Path

from source_lib import COMPONENTS, ROOT, git, load_lock, require, rev, text


def paths(repo, a, b):
    return {
        p.decode("utf-8")
        for p in git(repo, "diff", "--no-renames", "--name-only", "-z", a, b).split(b"\0")
        if p
    }


def merge_preview(repo, local, upstream):
    # merge-tree writes temporary Git objects but never touches a checkout or its index.
    p = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "merge-tree",
            "--write-tree",
            "--name-only",
            "-z",
            "--no-messages",
            local,
            upstream,
        ],
        capture_output=True,
    )
    if p.returncode not in (0, 1):
        raise RuntimeError(p.stderr.decode("utf8", "replace"))
    entries = p.stdout.split(b"\0")
    require(re.fullmatch(b"[a-f0-9]{40}", entries[0]), "Unknown merge-tree output, use Git 2.38+")
    conflicts = [x.decode("utf8") for x in entries[1:] if x]
    require(bool(conflicts) == bool(p.returncode), "Failed to parse merge-tree conflicts")
    return conflicts


def review(repo, r, fetch, ref=None):
    key = r["upstream_branch"]
    if fetch:
        require(
            text(repo, "remote", "get-url", "origin").rstrip("/").removesuffix(".git").lower()
            == r["upstream"].removesuffix(".git").lower(),
            "Expected origin to point to the official source",
        )
        git(
            repo,
            "fetch",
            "--no-recurse-submodules",
            "--no-tags",
            "--no-write-fetch-head",
            "origin",
            "refs/heads/" + key + ":refs/remotes/origin/" + key,
        )
    upstream = rev(repo, ref or "refs/remotes/origin/" + key)
    local = rev(repo, r["revision"])
    base = text(repo, "merge-base", local, upstream)
    left = paths(repo, base, local)
    right = paths(repo, base, upstream)
    shared = left & right
    identical = shared - paths(repo, local, upstream)
    conflicts = set(merge_preview(repo, local, upstream))
    fields = {
        "same_final_content": sorted(identical),
        "changed_on_both": sorted(shared - identical),
        "upstream_only": sorted(right - left),
        "local_only": sorted(left - right),
        "conflicts": sorted(conflicts),
    }
    output = git(
        repo,
        "log",
        "--reverse",
        "--topo-order",
        "--format=%x1e%H%x1f%P%x1f%as%x1f%s",
        "--name-only",
        "-z",
        "--no-renames",
        local + ".." + upstream,
    )
    counts = collections.Counter()
    rows = []
    for raw in output.split(b"\x1e")[1:]:
        meta, _, tail = raw.partition(b"\0")
        sha, parents, date, title = meta.decode("utf8", "replace").split("\x1f", 3)
        files = {line.decode("utf8") for line in tail.lstrip(b"\n").split(b"\0") if line}
        if len(parents.split()) > 1:
            category = "merge"
        elif not files:
            category = "no_file_change"
        elif files <= identical:
            category = "same_final_content"
        elif files & conflicts:
            category = "touches_conflicts"
        elif files & left:
            category = "overlap"
        else:
            category = "upstream_only"
        rtc = bool(
            re.search(r"\b(?:nvrtc|hiprtc|rtc)\b", title, re.I)
            or any(re.search(r"(?:^|/)rtc(?:[_.]|/)", p) for p in files)
        )
        counts[category] += 1
        rows.append(
            dict(
                commit=sha,
                date=date,
                subject=title,
                category=category,
                rtc=rtc,
                files=sorted(files),
                conflict_paths=sorted(files & conflicts),
            )
        )
    expected = int(text(repo, "rev-list", "--count", local + ".." + upstream))
    require(len(rows) == len({r["commit"] for r in rows}) == expected, "Missing commits in review")
    return dict(
        merge_base=base,
        locked=local,
        upstream=upstream,
        total=expected,
        counts=counts,
        rtc_related=sum(row["rtc"] for row in rows),
        paths=fields,
        commits=rows,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sources", type=Path, default=ROOT / "src")
    p.add_argument("--fetch", action="store_true", help="Fetch only the official dev and main branches")
    p.add_argument("--out", type=Path, required=True, help="New JSON report path")
    p.add_argument("--engine-ref", help="Optional pinned upstream SHA for a reproducible local comparison")
    p.add_argument("--api-ref")
    args = p.parse_args()
    require(not args.out.exists(), "Use a fresh report path")
    if args.fetch and (args.engine_ref or args.api_ref):
        p.error("Choose --fetch or local comparison refs")
    data = {}
    spec = load_lock()
    for name in COMPONENTS:
        r = review(
            args.sources / name,
            spec["sources"][name],
            args.fetch,
            args.engine_ref if name == "exllamav3" else args.api_ref,
        )
        data[name] = r
        print(
            name,
            r["upstream"],
            r["total"],
            "commits",
            dict(r["counts"]),
            "RTC",
            r["rtc_related"],
            "files",
            {k: len(v) for k, v in r["paths"].items()},
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
