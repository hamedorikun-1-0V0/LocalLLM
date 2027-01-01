"""Offline maintenance regression tests. No external repos, credentials or devices required."""

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from build_wheel import with_fla_notice
from release import changes, duplicate_defs, patch_bytes, verify_record
from source_lib import ROOT, digest, git, load_lock, materialize, replay, rev, tree
from test_wheel import result_counts
from upstream import review


class SourceFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="llm repo ")
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.repo = self.path / "exllamav3"
        self.repo.mkdir()
        git(self.repo, "init", "--quiet", "--initial-branch=main")
        git(self.repo, "config", "core.autocrlf", "false")
        (self.repo / "data.bin").write_bytes(b"\x00\xfe\xffbase")
        (self.repo / "file.txt").write_bytes(b"base\n")
        self.base = self.commit("official")
        git(self.repo, "switch", "-c", "localllm")
        (self.repo / "file.txt").write_bytes(b"local\n")
        (self.repo / "data.bin").write_bytes(b"\0changed")
        (self.repo / "more.txt").write_bytes(b"new\n")
        self.head = self.commit("local")
        git(self.repo, "tag", "localllm-v0.1.0", self.base)
        git(self.repo, "tag", "localllm-v0.2.0", self.head)
        self.patch = patch_bytes(self.repo, self.base, self.head)
        self.entry = dict(
            base=self.base,
            tree=tree(self.repo),
            revision=self.head,
            patch_sha256=digest(self.patch),
            tag="localllm-v0.2.0",
            upstream_branch="main",
            branch="localllm",
        )

    def commit(self, msg):
        git(self.repo, "add", "--all")
        git(
            self.repo,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@localhost",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-m",
            msg,
        )
        return rev(self.repo)

    def test_binary_replay_does_not_modify_index_or_worktree(self):
        path = self.repo / "file.txt"
        path.write_bytes(b"staged\n")
        git(self.repo, "add", "file.txt")
        path.write_bytes(b"in progress\n")
        before = git(self.repo, "diff", "--cached", "--binary")
        verify_record(self.repo, self.entry, self.patch)
        self.assertEqual(before, git(self.repo, "diff", "--cached", "--binary"))
        self.assertEqual(path.read_bytes(), b"in progress\n")
        self.assertEqual(rev(self.repo), self.head)

    def test_bad_pin_and_bad_digest_stop(self):
        for field, value in (
            ("tree", tree(self.repo, self.base)),
            ("patch_sha256", "0" * 64),
            ("revision", self.base),
            ("tag", "localllm-v0.1.0"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_record(self.repo, {**self.entry, field: value}, self.patch)

    def test_empty_patch_is_an_exact_noop(self):
        self.assertEqual(patch_bytes(self.repo, self.head, self.head), b"")
        self.assertEqual(replay(self.repo, self.head, b""), self.entry["tree"])

    def test_clean_export_ignores_local_files(self):
        (self.repo / "settings.yml").write_bytes(b"local only")
        (self.repo / "data.bin").write_bytes(b"changed")
        dest = self.path / "out"
        materialize(self.repo, self.head, dest)
        self.assertEqual((dest / "data.bin").read_bytes(), b"\x00changed")
        self.assertFalse((dest / "settings.yml").exists())

    def test_review_classifies_without_checkout(self):
        git(self.repo, "switch", "main")
        (self.repo / "file.txt").write_bytes(b"official\n")
        tip = self.commit("upstream edit")
        git(self.repo, "switch", "localllm")
        stats = review(self.repo, self.entry, False, tip)
        self.assertEqual(stats["paths"]["conflicts"], ["file.txt"])
        self.assertEqual(stats["counts"]["touches_conflicts"], 1)
        self.assertEqual(rev(self.repo), self.head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), b"")

    def test_release_diff_and_no_overwrite(self):
        git(self.path, "clone", "--quiet", str(self.repo), "tabbyAPI")
        opts = argparse.Namespace(sources=self.path, old="v0.1.0", new="0.2.0", out=self.path / "out")
        changes(opts)
        self.assertEqual((opts.out / "exllamav3.patch").read_bytes(), self.patch)
        with self.assertRaises(ValueError):
            changes(opts)


class ManifestTests(unittest.TestCase):
    def test_subtests_are_separate(self):
        xml = ElementTree.fromstring(
            '<testsuites><testsuite tests="7" failures="0" errors="0" skipped="1">'
            '<testcase/><testcase><skipped message="OS"/></testcase>'
            "</testsuite></testsuites>"
        )
        self.assertEqual(result_counts(xml), dict(passed=1, skipped=1, subtests=5, skip_reasons={"OS": 1}))
        xml.find("testsuite").set("failures", "1")
        with self.assertRaises(ValueError):
            result_counts(xml)

    def test_vendor_notice_in_package(self):
        config = b'[tool.setuptools.package-data]\nexllamav3 = [\n    "py.typed",\n]\n'
        packed = with_fla_notice(config)
        self.assertIn(b'"vendor/fla/LICENSE"', packed)
        self.assertEqual(packed, with_fla_notice(packed))
        with self.assertRaises(ValueError):
            with_fla_notice(b"[unexpected]\n")

    def test_patch_integrity(self):
        for record in load_lock()["sources"].values():
            self.assertEqual(digest((ROOT / record["patch"]).read_bytes()), record["patch_sha256"])

    def test_invalid_sha_is_not_a_ref(self):
        obj = load_lock()
        obj["sources"]["exllamav3"]["base"] = "HEAD"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "versions.json").write_text(json.dumps(obj), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_lock(Path(d))

    def test_duplicates_and_allowed_property_pairs(self):
        bad = b"class M:\n def run(self): pass\n async def run(self): pass\n"
        ok = b"class M:\n @property\n def run(self): pass\n @run.setter\n def run(self,value): pass\n"
        self.assertEqual(len(list(duplicate_defs(bad, "bad.py"))), 1)
        self.assertFalse(list(duplicate_defs(ok, "ok.py")))


if __name__ == "__main__":
    unittest.main()
