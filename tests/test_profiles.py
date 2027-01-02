"""Exercise the same model commands and environment as the proxy, without a desktop."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_tabby_managed as managed
from tools.smoke_profile import placement_mode

ROOT = Path(__file__).resolve().parents[1]
BASES = ("qwen4-dflash-kfc", "qwen4-dflash-kfc-450")


class ProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models = yaml.safe_load((ROOT / "llama-swap.example.yaml").read_bytes())["models"]

    def command(self, model_id):
        item = self.models[model_id]
        env = dict(line.split("=", 1) for line in item["env"])
        self.assertEqual(len(env), len(item["env"]), "Duplicate environment key in " + model_id)
        return item["cmd"].split()[2:], env

    def test_no_ambiguous_proxy_names(self):
        names = set()
        for key, model in self.models.items():
            for name in [key, *model.get("aliases", [])]:
                self.assertNotIn(name.casefold(), names)
                names.add(name.casefold())

    def test_ordinary_commands_are_passed_through_unchanged(self):
        for name in self.models.keys() - {key + "-code" for key in BASES}:
            with self.subTest(name=name):
                args, env = self.command(name)
                for key in (
                    "EXL3_EXPERT_STATS_MODE",
                    "EXL3_MOE_FIXED_SWAP",
                    "EXL3_MOE_MIXED_GEMV_MIN_ROWS",
                ):
                    self.assertNotIn(key, env)
                env["EXL3_EXPERT_STATS_EMA_ALPHA"] = "0.21"
                before = env.copy()
                self.assertEqual(managed._consume_local_preset(args.copy(), env), args)
                self.assertEqual(env, before)

    def test_code_presets_inherit_the_corresponding_model(self):
        paths = set()
        for base in BASES:
            with self.subTest(base=base):
                key = base + "-code"
                item = self.models[key]
                normal_args, normal = self.command(base)
                args, env = self.command(key)
                for field in ("useModelName", "cmdStop", "proxy", "checkEndpoint", "ttl"):
                    self.assertEqual(item[field], self.models[base][field])
                self.assertEqual(env, {**normal, "EXL3_MOE_DECODE_BOOST_SLOTS": "4"})
                self.assertEqual(managed._consume_local_preset(args, env), normal_args)
                path = os.path.join(normal["EXL3_EXPERT_STATS_DIR"], "kfc-code")
                self.assertNotIn(path, paths)
                paths.add(path)
                self.assertEqual(
                    env,
                    {
                        **normal,
                        "EXL3_EXPERT_STATS_DIR": path,
                        "EXL3_EXPERT_STATS_MODE": "session",
                        "EXL3_MOE_MIXED_GEMV_MIN_ROWS": "4",
                        "EXL3_MOE_MIXED_PREFILL_ROWS": "0",
                        "EXL3_MOE_FIXED_SWAP": "live",
                        "EXL3_MOE_FIXED_SWAP_PAGEABLE": "0",
                        "EXL3_MOE_DECODE_BOOST_SLOTS": "4",
                    },
                )

    def test_boost_setting_respects_explicit_value_and_defaults_when_unset(self):
        cases = (
            (None, "4"), ("", "4"), ("  ", "4"), ("0", "0"), ("2", "2"),
            ("4", "4"), ("8", "8"), ("12", "12"), ("bad", "0"), ("-4", "0"),
        )
        for base in BASES:
            for slots, expected in cases:
                with self.subTest(profile=base + "-code", slots=slots):
                    args, env = self.command(base + "-code")
                    if slots is None:
                        env.pop("EXL3_MOE_DECODE_BOOST_SLOTS", None)
                    else:
                        env["EXL3_MOE_DECODE_BOOST_SLOTS"] = slots
                    managed._consume_local_preset(args, env)
                    self.assertEqual(env["EXL3_MOE_DECODE_BOOST_SLOTS"], expected)

    def test_status_matches_loaded_placement_with_and_without_pinned_memory(self):
        ip = SimpleNamespace()
        self.assertEqual(placement_mode(ip), "none")
        ip.moe_cpu_swap_modules = [SimpleNamespace(_split_spares=0)]
        with patch.dict(os.environ, {"EXL3_MOE_CPU_PROMOTE": "2"}):
            self.assertEqual(placement_mode(ip), "sweep")
        ip.moe_cpu_swap_modules[0]._split_spares = 2
        with self.assertRaises(ValueError):
            placement_mode(ip)
        ip.moe_cpu_promote_state = object()
        self.assertEqual(placement_mode(ip), "promote")

    def test_managed_entry_strips_private_switch_before_running_tabby(self):
        args, env = self.command(BASES[1] + "-code")
        normal_args, _ = self.command(BASES[1])
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(sys, "argv", ["run_tabby_managed.py", *args]),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(managed, "_disable_windows_power_throttling"),
            patch.object(managed, "_apply_pinned_ram_headroom_guard"),
            patch.object(managed, "_maybe_start_warm_start") as warm,
            patch.object(managed.os, "chdir"),
            patch.object(managed.runpy, "run_path") as entry,
        ):
            managed.main()
            self.assertEqual(os.environ["EXL3_EXPERT_STATS_MODE"], "session")
            self.assertEqual(sys.argv[1:], normal_args)
            warm.assert_called_once_with(normal_args)
            entry.assert_called_once_with(str(ROOT / "src/tabbyAPI/main.py"), run_name="__main__")


if __name__ == "__main__":
    unittest.main()
