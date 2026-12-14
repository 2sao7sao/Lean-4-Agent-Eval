"""Integration checks for the ordered Lean release predicate."""
import subprocess
import unittest
from unittest.mock import patch

from lean_eval.data_contract.delivery_gate import verify
from lean_eval.lean_runner import find_lake
from lean_eval.util import sha256_obj


def receipt(key, **changes):
    return {"case_id": key, "contract_hash": "contract", "candidate_hash": "tool", "verdict": "pass",
            **changes}


class DeliveryGateTest(unittest.TestCase):
    @unittest.skipUnless(find_lake({}), "Lake unavailable")
    def test_lean_requires_exact_bound_passes_in_order(self):
        planned = ["订单", "next"]
        a, b = map(receipt, planned)
        report = verify("contract", "tool", planned, [a, b])
        self.assertTrue(report["accepted"])
        self.assertIn("Lean4AgentEval/Delivery.lean", report["files"])
        self.assertEqual(report["input_hash"], sha256_obj(
            {"contract_hash": "contract", "candidate_hash": "tool", "planned": planned, "receipts": [a, b]}))
        cases = [
            ([], []), ([""], [receipt("")]), (planned, [a]), (planned, [b, a]),
            (planned, [a, b, b]), (planned, [a, a]), (["next", "next"], [b, b]),
            (planned, [a, receipt("next", contract_hash="old")]),
            (planned, [a, receipt("next", candidate_hash="old")]),
            *((planned, [a, receipt("next", verdict=v)]) for v in ("fail", "error", "unknown")),
        ]
        for ids, rows in cases:
            with self.subTest(plan=ids, receipts=rows):
                self.assertFalse(verify("contract", "tool", ids, rows)["accepted"])
        with self.assertRaisesRegex(ValueError, "invalid receipt fields"):
            verify("contract", "tool", planned, [a, {**b, "extra": True}])

    @patch("lean_eval.data_contract.delivery_gate.find_lake", return_value=None)
    def test_missing_lake_blocks(self, _):
        with self.assertRaisesRegex(ValueError, "Lake"):
            verify("contract", "tool", ["next"], [receipt("next")])

    @patch("lean_eval.data_contract.delivery_gate.find_lake", return_value="lake")
    def test_execution_errors_cannot_pass(self, _):
        for result in (subprocess.CompletedProcess([], 1, "", "build failed"),
                       subprocess.CompletedProcess([], 0, '{"accepted": 1}', ""),
                       subprocess.TimeoutExpired([], 120)):
            with self.subTest(result=result), patch("subprocess.run", side_effect=[result, result]):
                with self.assertRaises(ValueError):
                    verify("contract", "tool", ["next"], [receipt("next")])
