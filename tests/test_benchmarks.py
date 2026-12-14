"""Offline CI. Synthetic trials below exercise the comparator, never agent scores."""
import copy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmarks import freeze, replay, trend


class ReplayTests(unittest.TestCase):
    def test_no_regressions_on_frozen_controls(self):
        result = replay.compare(replay.read(replay.HERE / "current.json"), replay.run())
        self.assertFalse(result["regressed"], result)
        self.assertEqual(sum(s["total"] for s in result["by_source"].values()), 20)

    def test_trace_and_state_are_separate(self):
        rows = replay.run()["rows"]
        self.assertEqual(rows["fde-gym/goal"]["actual"], "pass")
        self.assertEqual(rows["fde-gym/goal@missing_trace"]["actual"], "unknown")
        self.assertEqual(rows["workarena/empty"]["actual"], "unknown")
        self.assertEqual(rows["workarena/canonical@error"]["actual"], "error")

    def test_same_total_can_hide_a_regression(self):
        reward, exact = replay.run(policy="reward"), replay.read(replay.HERE / "current.json")
        diff = replay.compare(reward, exact)
        self.assertEqual(diff["status"], "regression")
        self.assertEqual(diff["fixed"], ["workarena/negated"])
        self.assertEqual(diff["regressed"], ["workarena/sentence"])
        self.assertEqual(diff["by_source"]["workarena"], {"before": 6, "after": 6, "total": 7})

    def test_reject_drift_and_missing_or_invalid_results(self):
        good = replay.run()
        for edit in (
            lambda r: r.update(panel="changed"),
            lambda r: r["rows"].pop("fde-gym/goal"),
            lambda r: r["rows"]["fde-gym/goal"].update(expected="unknown"),
            lambda r: r["rows"]["fde-gym/goal"].update(actual="skip"),
        ):
            bad = copy.deepcopy(good)
            edit(bad)
            with self.assertRaises(ValueError):
                replay.compare(good, bad)
            with self.assertRaises(ValueError):
                replay.compare(bad, good)
        with self.assertRaises(ValueError):
            replay.unique([("a", 1), ("a", 2)])

    def test_cannot_collapse_mixed_configuration_results(self):
        data = {"configs": 2, "reward_one": {"case": 1}, "exact": {"case": 0}}
        with self.assertRaises(ValueError):
            replay.observation("workarena", data, "case")

    def test_offline_series_cannot_mix_external_trials(self):
        a = dict(replay.run(), version="v0")
        b = dict(replay.run(), version="v1")
        history = trend.timeline(None, [a, b])
        self.assertEqual(history["fde-bench/calibration"][-1]["status"], "unchanged")
        with self.assertRaises(ValueError):
            trend.timeline(None, [a, dict(b, schema=trend.SCHEMA)])

    def test_cache_is_offline_and_verified_before_loading(self):
        with TemporaryDirectory() as tmp, patch.object(freeze, "urlopen") as network:
            root = Path(tmp)
            manifest = {"suite": {"sha256": {"grader.py": "0" * 64}}}
            with self.assertRaises(FileNotFoundError):
                freeze.prepare(manifest, root, root / "out", False)
            (root / "suite").mkdir()
            (root / "suite/grader.py").write_text("raise Exception()")
            with self.assertRaises(ValueError):
                freeze.prepare(manifest, root, root / "out", True)
            self.assertFalse((root / "out/suite/grader.py").exists())
            network.assert_not_called()


class TrendTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "protocol.json"
        self.spec = {
            "track": "evaluator",
            "pins": {k: sha256(k.encode()).hexdigest() for k in
                     ("tasks", "environment", "budget", "rubric", "agent_outputs")},
            "attempts": {key: {"source": "fde-bench", "split": split, "stage": "delivery",
                               "task": key, "seed": 1, "expected": "fail"}
                         for key, split in [("a", "dev"), ("b", "holdout")]},
        }
        self.path.write_text(json.dumps(self.spec))

    def snapshot(self, version, a, b):
        return {"version": version, "schema": trend.SCHEMA,
                "panel": sha256(self.path.read_bytes()).hexdigest(),
                "rows": {key: {"actual": value, "expected": "fail"}
                         for key, value in [("a", a), ("b", b)]}}

    def test_reopened_defects_and_held_out_effect_are_visible(self):
        runs = [self.snapshot("v0", "pass", "fail"), self.snapshot("v1", "fail", "error"),
                self.snapshot("v2", "pass", "unknown")]
        report = trend.timeline(self.path, runs)
        self.assertEqual(report["fde-bench/dev/delivery"][-1]["reopened"], ["a"])
        held = report["fde-bench/holdout/delivery"]
        self.assertEqual(held[1]["regressed"], ["b"])
        self.assertEqual(held[1]["verdicts"], {"error": 1})
        self.assertEqual(held[2]["verdicts"], {"unknown": 1})
        self.assertEqual(held[2]["attempts"], 1)

    def test_drifted_budget_or_duplicate_run_rejected(self):
        run = self.snapshot("v0", "pass", "fail")
        with self.assertRaises(ValueError):
            trend.timeline(self.path, [run, run])
        self.spec["pins"]["budget"] = "1" * 64
        self.path.write_text(json.dumps(self.spec))
        with self.assertRaises(ValueError):
            trend.timeline(self.path, [run, self.snapshot("v1", "fail", "fail")])

    def test_same_task_in_two_splits_rejected_even_with_different_seeds(self):
        self.spec["attempts"]["b"].update(task="a", seed=2)
        self.path.write_text(json.dumps(self.spec))
        with self.assertRaises(ValueError):
            trend.protocol(self.path)
