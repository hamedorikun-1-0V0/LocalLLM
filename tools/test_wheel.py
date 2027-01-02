"""Run isolated GPU, generator and TabbyAPI release tests. Does not install the wheel."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

ENGINE = """tests/util tests/tokenizer tests/cache tests/generator tests/modules/moe tests/modules/embedding tests/modules/draft
tests/moe_cpu/test_promote_step.py tests/moe_cpu/test_swap_candidates.py
tests/moe_cpu/test_swap_sweep_inference_mode.py tests/moe_cpu/test_split_defer_guard.py
tests/moe_cpu/test_stream_layout.py tests/moe_cpu/test_pinned_arena_windows.py
tests/modules/linear/test_linear_lora_graph.py tests/modules/linear/test_lora_runtime.py
tests/loader/test_autosplit_cleanup.py tests/loader/test_stloader_win_nobuf.py""".split()
MIXED = """tests/modules/moe/test_mixed_k_kfc.py tests/modules/moe/test_kfc_fixed_swap.py
tests/modules/moe/test_kfc_grouped.py tests/moe_cpu/test_session_routes.py tests/util/test_kfc_capture_and_loader.py
tests/cache/test_disk_writer_pressure.py tests/moe_cpu/test_gpu_expert_mib.py tests/util/test_boost_margin.py
tests/modules/embedding/test_row_table_cache.py tests/modules/draft/test_dflash2.py
tests/modules/draft/test_proposal_head.py tests/util/test_release_checks.py""".split()


def worker(kind, scratch, out):
    from source_lib import require

    scratch = Path(scratch)
    home = scratch / kind
    home.mkdir()
    engine = scratch / "wheel"
    base = scratch / ("tabbyAPI" if kind == "api" else "exllamav3")
    os.chdir(base)
    for key in tuple(os.environ):
        if key.startswith(("EXL3_", "TABBY_")) and key not in (
            "EXL3_TEST_TOKENIZER_CONFIG",
            "EXL3_TEST_MODELS",
            "EXL3_TEST_MODEL_ROOT",
            "EXL3_TEST_MODEL_DIR",
            "EXL3_DRAFT_PROPOSAL_HEAD",
        ):
            os.environ.pop(key)
    os.environ.update(
        EXL3_SELF_TEST="1",
        EXL3_EXPERT_STATS_DIR=str(home / "profiles"),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        XDG_CACHE_HOME=str(home / "cache"),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONDONTWRITEBYTECODE="1",
        TEMP=str(home),
        TMP=str(home),
        PYTHONPATH=os.pathsep.join([str(engine), str(base)]),
    )
    if kind == "mixed":
        os.environ.update(EXL3_MOE_MIXED_GEMV_MIN_ROWS="4", EXL3_MOE_MIXED_PREFILL_ROWS="128")
    sys.path[:0] = [str(engine), str(base)]
    import exllamav3
    import exllamav3_ext
    import pytest
    import torch

    def verify_imports():
        require(Path(exllamav3.__file__).resolve().is_relative_to(engine), "Incorrect Python package")
        require(Path(exllamav3_ext.__file__).resolve().parent == engine, "Incorrect CUDA extension")
        for name, module in tuple(sys.modules.items()):
            if name.startswith("exllamav3.") and getattr(module, "__file__", None):
                require(Path(module.__file__).resolve().is_relative_to(engine), "Foreign module: " + name)

    verify_imports()
    require(torch.cuda.is_available(), "GPU validation needs a CUDA device")
    print(kind, torch.__version__, torch.cuda.get_device_name(), flush=True)
    # The req_*.py clients require a live server. Run every in-process API module.
    paths = {
        "engine": ENGINE.copy(),
        "mixed": MIXED,
        "api": sorted(str(p) for p in Path("tests").glob("test_*.py")),
    }[kind]
    require(paths, "No release tests were found")
    if kind == "engine" and (base / "exllamav3/modules/moe_history.py").exists():
        paths += ["tests/moe_cpu/test_session_routes.py", "tests/moe_cpu/test_gpu_expert_mib.py"]
    args = [
        "-q",
        "-p",
        "no:cacheprovider",
        "-rs",
        "--tb=short",
        "--basetemp=" + str(home / "pytest"),
        "--junitxml=" + str(Path(out) / (kind + ".xml")),
    ]
    if kind != "api":
        args.append("--slow")
    result = pytest.main(args + paths)
    verify_imports()
    raise SystemExit(result)


def result_counts(xml):
    from source_lib import require

    suite = xml.find("testsuite")
    total, failed, errors, skips = (
        int(suite.attrib[key]) for key in ("tests", "failures", "errors", "skipped")
    )
    # pytest 9 includes successful subtests in the aggregate, even though they
    # have no separate testcase element. Report top-level testcases separately.
    cases = list(suite.iter("testcase"))
    reasons = Counter(el.attrib.get("message", "") for el in suite.iter("skipped"))
    require(
        total >= len(cases) > skips and failed + errors == 0 and sum(reasons.values()) == skips,
        "Empty, inconsistent or failed test report",
    )
    return dict(passed=len(cases) - skips, skipped=skips, subtests=total - len(cases), skip_reasons=reasons)


def main():
    from source_lib import materialize, require, rev, verify_wheel

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--wheel", type=Path, required=True)
    p.add_argument("--sources", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    root = a.sources.resolve()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    heads = {k: rev(root / k) for k in ("exllamav3", "tabbyAPI")}
    info = verify_wheel(a.wheel, root / "exllamav3", heads["exllamav3"])
    results = {}
    with tempfile.TemporaryDirectory(prefix="llm-") as tmp:
        scratch = Path(tmp).resolve()
        for name, revision in heads.items():
            materialize(root / name, revision, scratch / name)
        with zipfile.ZipFile(a.wheel) as wheel:
            wheel.extractall(scratch / "wheel")
        kinds = ["engine", "api"]
        if (scratch / "exllamav3/exllamav3/modules/moe_fixed.py").exists():
            kinds.append("mixed")
        for kind in kinds:
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).resolve()),
                    "worker",
                    kind,
                    str(scratch),
                    str(out),
                ],
                check=True,
            )
            xml = ElementTree.parse(out / (kind + ".xml"))
            results[kind] = result_counts(xml)
    require(all(rev(root / k) == r for k, r in heads.items()), "A component changed during verification")
    (out / "report.json").write_text(
        json.dumps(dict(sources=heads, wheel=info, results=results), indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(*sys.argv[2:])
    else:
        main()
