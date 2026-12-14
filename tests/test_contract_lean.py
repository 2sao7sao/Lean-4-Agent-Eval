"""End-to-end checks for the optional Lean-backed data contract."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lean_eval.data_contract.checks import check, load
from lean_eval.data_contract.lean_check import verify
from lean_eval.data_contract.pipeline import build
from lean_eval.lean_runner import find_lake
from lean_eval.util import write_json

DATA = Path(__file__).resolve().parents[1] / "examples/data_grounding/retail"


class ContractLeanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bundle = self.tmp / "bundle"

    def build(self, lean):
        return build(DATA, "csv", DATA / "legacy.sql", self.bundle, DATA / "answers.json", lean=lean)

    @patch("lean_eval.data_contract.lean_check.find_lake", return_value=None)
    def test_no_silent_fallback_on_build(self, _):
        self.assertEqual(self.build(True)["status"], "ERROR")
        self.assertFalse((self.bundle / "evaluation_contract.json").exists())

    @unittest.skipUnless(find_lake({}), "Lake unavailable")
    def test_compulsory_lean_replay_and_tamper_checks(self):
        result = self.build(True)
        self.assertEqual(result["status"], "READY", result)
        obj = load(self.bundle / "evaluation_contract.json")
        self.assertEqual(obj["schema"], "data-eval.v2")
        self.assertTrue(obj["require_lean_at_check"])
        self.assertTrue(load(self.bundle / "lean_check.json")["missing_row_rejected"])
        good = DATA / "expected.json"
        self.assertTrue(check(self.bundle, good, result["contract_hash"])["lean"]["accepted"])
        bad = check(self.bundle, self.bundle / "legacy_result.json")
        self.assertFalse(bad["lean"]["accepted"])
        self.assertEqual(bad["verdict"], "FAIL")
        with patch("lean_eval.data_contract.lean_check.find_lake", return_value=None):
            with self.assertRaisesRegex(ValueError, "Lake"):
                check(self.bundle, good)
        with patch("lean_eval.data_contract.lean_check.identity", return_value={}):
            with self.assertRaisesRegex(ValueError, "版本不一致"):
                check(self.bundle, good)
        write_json(self.bundle / "lean_check.json", {})
        with self.assertRaisesRegex(ValueError, "证据"):
            check(self.bundle, good)

    @unittest.skipUnless(find_lake({}), "Lake unavailable")
    def test_bad_shared_reference_cannot_hide_inconsistent_net(self):
        wrong = {"0001": {"gross": 100, "refund": 30, "net": 69}}
        with self.assertRaisesRegex(ValueError, "派生公式"):
            verify(wrong, wrong, {"net": ["gross", "-", "refund"]})

    @unittest.skipUnless(find_lake({}), "Lake unavailable")
    def test_opt_in_old_bundle_and_disagreement(self):
        self.build(False)
        obj = load(self.bundle / "evaluation_contract.json")
        self.assertEqual(obj["schema"], "data-eval.v1")
        rows = load(DATA / "expected.json")
        swapped = self.tmp / "swapped.json"
        rows["0002"], rows["0004"] = rows["0004"], rows["0002"]
        write_json(swapped, rows)
        self.assertFalse(check(self.bundle, swapped, lean=True)["lean"]["accepted"])
        with patch("lean_eval.data_contract.lean_check.verify", return_value={"accepted": True}):
            with self.assertRaisesRegex(ValueError, "判定不一致"):
                check(self.bundle, swapped, lean=True)
        self.assertEqual(obj, load(self.bundle / "evaluation_contract.json"))

    @unittest.skipUnless(find_lake({}), "Lake unavailable")
    def test_unicode_negative_large_and_reordered_keys(self):
        rows = {"乙": {"差额": -10**21, "出": 10**21, "入": 0},
                "0001": {"出": 4, "差额": -1, "入": 3}}
        candidate = {k: dict(reversed(list(v.items()))) for k, v in reversed(list(rows.items()))}
        rules = {"差额": ["入", "-", "出"]}
        self.assertTrue(verify(rows, candidate, rules)["accepted"])
        del candidate["0001"]
        self.assertFalse(verify(rows, candidate, rules)["accepted"])
