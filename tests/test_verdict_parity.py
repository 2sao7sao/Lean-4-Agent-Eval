"""Bounded differential checks against the executable Lean verdict model."""
import itertools
import subprocess
import unittest
from pathlib import Path

from lean_eval.fde.verdict import Receipt, aggregate_verdicts, evaluate_v2, judge
from lean_eval.lean_runner import find_lake

FORMAL = Path(__file__).resolve().parents[1] / "formal"


def python_cases():
    states = ("pass", "fail", "error", "unknown")
    for n in range(6):
        for vs in itertools.product(states, repeat=n):
            yield "aggregate," + "+".join(vs), aggregate_verdicts(vs)
    for minimum in range(4):
        yield f"missing,{minimum}", judge("current", f"T{minimum}", None)
        for h, tier, state in itertools.product(("current", "old"), range(4), states):
            receipt = Receipt("1", state, f"T{tier}", h, ["result"])
            yield f"receipt,{minimum},{h},{tier},{state}", judge("current", f"T{minimum}", receipt)


class VerdictParityTest(unittest.TestCase):
    def test_stale_negative_receipts_do_not_grade_the_current_run(self):
        for state in ("fail", "error"):
            receipt = Receipt("R1", state, "T0", "old", [])
            self.assertEqual(judge("current", "T3", receipt), "unknown")
            self.assertEqual(judge("old", "T3", receipt), state)

    def test_invalid_verdict_or_misfiled_receipt_cannot_pass(self):
        self.assertEqual(aggregate_verdicts(["pass", "typo"]), "unknown")
        other = Receipt("R2", "pass", "T3", "h", [])
        result = evaluate_v2("h", [{"id": "R1"}], {"R1": other})
        self.assertEqual(result["overall"], "unknown")

    def test_lean_and_python_verdicts(self):
        lake = find_lake({})
        if not lake:
            self.skipTest("Lake unavailable")
        for args in (["build", "Lean4AgentEval.VerdictV2"], ["env", "lean", "--run", "Checks/Verdicts.lean"]):
            proc = subprocess.run([lake, *args], cwd=FORMAL, text=True, capture_output=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        lines = proc.stdout.splitlines()
        self.assertEqual(len(lines), 1365 + 128 + 4)
        lean = dict(line.split("=") for line in lines)
        python = dict(python_cases())
        self.assertEqual(lean.keys(), python.keys())
        mismatches = [(k, lean[k], python[k]) for k in lean if lean[k] != python[k]]
        self.assertEqual(len(mismatches), 0, mismatches[:3])
