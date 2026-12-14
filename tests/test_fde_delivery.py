"""Adversarial controls for release decisions. The pilot exercises real Lean in CI."""
from __future__ import annotations

import copy
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from lean_eval.benchmark_card import validate
from lean_eval.data_contract import delivery, delivery_gate, lean_check, solution
from lean_eval.data_contract.checks import controls, load
from lean_eval.data_contract.pipeline import build

DATA = Path(__file__).resolve().parents[1] / "examples/data_grounding"


class FDEDeliveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bundle = self.root / "bundle"
        self.out = self.root / "release"

        def fake_rows(ref, candidate, *args):
            return {"accepted": ref == candidate, "files": lean_check.identity()}

        def fake_gate(contract, program, planned, receipts):
            return {"accepted": all(r["verdict"] == "pass" for r in receipts),
                    "files": delivery_gate.identity()}

        for obj, stub in ((lean_check, fake_rows), (delivery_gate, fake_gate)):
            patcher = patch.object(obj, "verify", side_effect=stub)
            patcher.start()
            self.addCleanup(patcher.stop)

    def prepare(self, name="retail", strict=True):
        self.src = shutil.copytree(DATA / name, self.root / "data")
        self.sql = (DATA / "retail" if name == "retail_single" else self.src) / "legacy.sql"
        result = build(self.src, "csv", self.sql, self.bundle, self.src / "answers.json", lean=strict)
        self.assertEqual(result["status"], "READY")
        self.digest = result["contract_hash"]

    def deliver(self):
        return delivery.deliver(self.bundle, self.src, self.sql, self.out, self.digest)

    def test_accidental_match_must_trigger_repair(self):
        self.prepare("retail_single")
        summary = self.deliver()
        self.assertEqual(summary["status"], "DELIVERED")
        self.assertEqual(summary["action"], "rebuild_from_reviewed_rules")
        self.assertTrue(load(self.out / "evidence/original.json")["legacy"]["match"])
        self.assertEqual(load(self.out / "iteration.json")["failed_dev"], ["edit-1", "edit-2"])
        self.assertEqual(summary["fixed"], ["edit-1", "edit-2"])
        self.assertTrue((self.out / "solution/solve.py").is_file())
        with self.assertRaises(FileExistsError):
            self.deliver()

    def test_frozen_design_and_cross_batch(self):
        self.prepare()
        summary = self.deliver()
        card = load(self.out / "benchmark.json")
        self.assertEqual(validate(card)["design_sha256"], summary["benchmark_sha256"])
        self.assertEqual(summary["legacy_correct"], 1)
        self.assertEqual(summary["candidate_correct"], 6)
        self.assertEqual(summary["passed"], 7)
        event = load(self.out / "evidence/state-change.json")
        self.assertEqual(event["output"]["0004"]["net_minor"], 3500)
        self.assertTrue(event["controls"]["same_total_wrong_rows"])
        self.assertTrue(event["controls"]["extra_group"])
        self.assertTrue(controls({"__outside__": {"x": 0}})["extra_group"])
        for change in (
            lambda c: c["cases"].append(c["cases"][0]),
            lambda c: c["cases"][0].update(split="holdout"),
            lambda c: c["cases"][0].update(checks=["absent"]),
            lambda c: c["private"].extend(c["visible"]),
            lambda c: c.update(attempt_limit=0),
            lambda c: c["cases"].pop(),
        ):
            changed = copy.deepcopy(card)
            change(changed)
            with self.assertRaises(ValueError):
                validate(changed)

    def test_no_lean_contract_no_release(self):
        self.prepare(strict=False)
        with self.assertRaisesRegex(ValueError, "严格合同"):
            self.deliver()
        self.assertFalse(self.out.exists())

    def test_stale_snapshot_or_contract_never_releases(self):
        self.prepare()
        original = self.digest
        self.digest = "wrong"
        with self.assertRaisesRegex(ValueError, "合同摘要"):
            self.deliver()
        self.digest = original
        path = self.src / "refunds.csv"
        path.write_text(path.read_text().replace("pending", "succeeded"))
        with self.assertRaisesRegex(ValueError, "快照"):
            self.deliver()
        self.assertFalse(self.out.exists())

    def test_no_dev_failure_retains_reviewed_query(self):
        self.prepare("inventory")
        with patch.object(solution, "build_tool", side_effect=AssertionError):
            report = self.deliver()
        self.assertEqual(report["action"], "retain_legacy_sql")
        self.assertEqual(report["status"], "DELIVERED")
        self.assertEqual(report["fixed"], [])
        self.assertEqual(report["regressed"], [])

    def test_one_timeout_preserves_baseline_and_blocks_release(self):
        self.prepare("inventory")
        execute = delivery._execute

        def timed(script, version, case, timeout):
            if case.name == "rekey":
                raise subprocess.TimeoutExpired("tool", timeout)
            return execute(script, version, case, timeout)

        with patch.object(delivery, "_execute", timed):
            result = self.deliver()
        self.assertEqual(result["status"], "ERROR")
        self.assertEqual(result["candidate_correct"], 4)
        self.assertEqual(result["legacy_correct"], 5)
        self.assertEqual(result["regressed"], ["rekey"])
        self.assertEqual(result["compared_batches"], result["planned_valid_batches"])
        self.assertFalse((self.out / "solution").exists())

    def test_unknown_missing_output_instead_of_pass(self):
        self.prepare()
        with patch.object(delivery, "_execute", return_value=({}, None, "unknown")):
            report = self.deliver()
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["passed"], 0)
        self.assertFalse((self.out / "solution").exists())

    def test_extra_files_block_release(self):
        self.prepare()
        original = solution.build_tool

        def extra(plan, folder):
            script = original(plan, folder)
            (folder / "extra.txt").write_text("not a deliverable")
            return script

        with patch.object(solution, "build_tool", extra), self.assertRaisesRegex(ValueError, "多余"):
            self.deliver()
        self.assertFalse((self.out / "release.json").exists())

    def test_mutated_receipt_does_not_ship(self):
        self.prepare()
        def gate(*args):
            (self.out / "evidence/original.json").write_text("{}")
            return {"accepted": True, "files": delivery_gate.identity()}

        with patch.object(delivery_gate, "verify", side_effect=gate), self.assertRaisesRegex(ValueError, "证据"):
            self.deliver()
        self.assertFalse((self.out / "solution").exists())

    def test_failed_publication_never_records_delivery(self):
        self.prepare()
        with patch.object(Path, "rename", side_effect=OSError("publish failed")), self.assertRaises(OSError):
            self.deliver()
        self.assertFalse((self.out / "release.json").exists())
        self.assertFalse((self.out / "report.md").exists())
