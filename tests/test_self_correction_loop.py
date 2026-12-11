"""自纠偏状态机 / 动态闭环测试（Spec v0.2 M2）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from lean_eval.fde.self_correction import (
    DynamicSchema,
    EvalResponse,
    ErrorCategory,
    LoopStage,
    SelfCorrectionStateMachine,
    fidelity_to_eval_response,
)
from lean_eval.fde_loop import run_dynamic_loop

GATES_PASS = {g: "pass" for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9")}


def make_response(**overrides) -> EvalResponse:
    data = {
        "task_id": "sales_snapshot",
        "gate_verdicts": dict(GATES_PASS),
        "counterexamples": [],
        "forbidden_hits": [],
        "ambiguous": [],
        "semantic_drift": False,
        "proof_status": "proved",
        "proof_tier": "T3",
        "proof_theorems": ["conservation", "zero_base"],
        "notes": [],
    }
    data.update(overrides)
    return EvalResponse(**data)


class RouteTest(unittest.TestCase):
    def test_proof_failure_then_repair(self):
        m = SelfCorrectionStateMachine("task", max_proof_retries=2)
        m.round = 1
        decision = m.route(make_response(proof_status="failed", proof_tier="T0"))
        self.assertEqual(decision.category, ErrorCategory.SYNTAX_OR_TYPE)
        self.assertEqual(decision.next_stage, LoopStage.PROOF_SYNTHESIS)
        self.assertEqual(decision.action, "repair_type")
        m.apply(decision)
        self.assertEqual(m.stage, LoopStage.PROOF_SYNTHESIS)
        self.assertEqual(m.proof_retries, 1)
        m.round = 2
        decision2 = m.route(make_response())
        m.apply(decision2)
        self.assertEqual(m.stage, LoopStage.COMPLETED)
        self.assertTrue(m.harvested)

    def test_axiom_violation_ticket_after_budget(self):
        m = SelfCorrectionStateMachine("task", max_proof_retries=0)
        m.round = 1
        decision = m.route(make_response(forbidden_hits=["sorry"]))
        self.assertEqual(decision.category, ErrorCategory.AXIOM_VIOLATION)
        self.assertEqual(decision.next_stage, LoopStage.HUMAN_CLARIFY)
        self.assertIsNotNone(decision.ticket)
        self.assertTrue(2 <= len(decision.ticket.options) <= 5)

    def test_empirical_counterexample_evolves_schema_and_resets_retries(self):
        m = SelfCorrectionStateMachine("task", max_schema_evolutions=2)
        m.proof_retries = 2
        m.round = 1
        decision = m.route(make_response(
            gate_verdicts={**GATES_PASS, "G4": "fail"},
            counterexamples=[{"gate": "G4", "sample": {"ok": False}}],
        ))
        self.assertEqual(decision.category, ErrorCategory.EMPIRICAL_COUNTEREXAMPLE)
        self.assertEqual(decision.action, "evolve_dynamic_schema")
        m.apply(decision)
        self.assertEqual(m.stage, LoopStage.SCHEMA_INDUCTION)
        self.assertEqual(m.schema.version, 1)
        self.assertEqual(m.proof_retries, 0)
        self.assertEqual(m.schema_evolutions, 1)

    def test_over_budget_escalates_to_clarification(self):
        m = SelfCorrectionStateMachine("task", max_schema_evolutions=1)
        m.round = 1
        r1 = make_response(gate_verdicts={**GATES_PASS, "G8": "fail"},
                           counterexamples=[{"gate": "G8", "mismatch": {}}])
        d1 = m.route(r1)
        m.apply(d1)
        self.assertEqual(m.schema.version, 1)
        m.round = 2
        d2 = m.route(r1)
        self.assertEqual(d2.next_stage, LoopStage.HUMAN_CLARIFY)
        m.apply(d2)
        self.assertEqual(m.stage, LoopStage.HUMAN_CLARIFY)
        self.assertTrue(m.tickets)
        self.assertEqual(m.tickets[-1].options[0][0], "A")
        self.assertGreaterEqual(m.checklist().to_dict()["open_tickets"], 1)

    def test_checklist_fields(self):
        m = SelfCorrectionStateMachine("task")
        m.round = 1
        r = make_response(tasklib_reuse_ratio=0.75)
        m.route(r)
        checklist = m.checklist().to_dict()
        self.assertEqual(checklist["propositions_total"], 2)
        self.assertGreaterEqual(checklist["empirical_pass_rate"], 1.0)
        self.assertEqual(checklist["tasklib_reuse_ratio"], 0.75)


class AdapterTest(unittest.TestCase):
    def test_fidelity_to_eval_response_forbidden(self):
        report = {"blocked_gates": ["G1"], "gates": [
            {"id": "G1", "verdict": "fail", "evidence": {"forbidden_hits": ["sorry"]}},
            {"id": "G4", "verdict": "fail", "evidence": {"samples": [{"ok": False}]}},
        ]}
        proof = {"status": "failed", "tier": "T0", "theorems": ["conservation"]}
        response = fidelity_to_eval_response("task", report, proof)
        self.assertEqual(response.category, ErrorCategory.AXIOM_VIOLATION)
        self.assertIn("sorry", response.forbidden_hits)
        self.assertTrue(any(c["gate"] == "G4" for c in response.counterexamples))

    def test_fidelity_to_eval_response_ambiguity_and_drift(self):
        report = {"gates": [
            {"id": "G6", "verdict": "fail", "evidence": {"ambiguities": [
                {"id": "AMB-zero-base", "resolved": False, "question": "zero base?"}]}},
            {"id": "G7", "verdict": "fail", "evidence": {"approved": False}},
        ]}
        response = fidelity_to_eval_response("task", report, {"status": "proved", "tier": "T3"})
        self.assertEqual(response.category, ErrorCategory.SOT_CONFLICT)
        self.assertEqual(len(response.ambiguous), 1)

    def test_fidelity_to_eval_response_missing_precondition(self):
        report = {"gates": [
            {"id": "G3", "verdict": "fail", "evidence": {}},
            {"id": "G5", "verdict": "fail", "evidence": {"survival_ratio": 0.5}},
        ]}
        response = fidelity_to_eval_response("task", report, {"status": "proved", "tier": "T3"})
        self.assertEqual(response.category, ErrorCategory.MISSING_PRECONDITION)


class DynamicLoopTest(unittest.TestCase):
    def test_proof_failure_then_converges(self):
        responses = [
            make_response(proof_status="failed", proof_tier="T0"),
            make_response(),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            report = run_dynamic_loop("task", tmp, lambda r, schema: responses[r - 1], max_rounds=4)
            self.assertTrue(report["converged"])
            self.assertEqual(report["rounds"], 2)
            self.assertEqual(report["correction_trace"][0]["action"], "repair_type")
            self.assertTrue((Path(tmp) / "dynamic_loop_report.json").is_file())

    def test_empirical_counterexample_evolves_and_converges(self):
        responses = [
            make_response(gate_verdicts={**GATES_PASS, "G4": "fail"},
                          counterexamples=[{"gate": "G4", "sample": {"ok": False}}]),
            make_response(),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            report = run_dynamic_loop("task", tmp, lambda r, schema: responses[r - 1],
                                      max_rounds=4, max_schema_evolutions=2)
            self.assertTrue(report["converged"])
            self.assertGreaterEqual(report["state_machine"]["schema"]["version"], 1)
            self.assertEqual(report["correction_trace"][0]["action"], "evolve_dynamic_schema")

    def test_over_budget_escalates(self):
        bad = make_response(gate_verdicts={**GATES_PASS, "G8": "fail"},
                            counterexamples=[{"gate": "G8", "mismatch": {}}])
        with tempfile.TemporaryDirectory() as tmp:
            report = run_dynamic_loop("task", tmp, lambda r, schema: bad,
                                      max_rounds=6, max_schema_evolutions=1)
            self.assertFalse(report["converged"])
            self.assertEqual(report["final_stage"], "human_clarify")
            tickets = report["state_machine"]["tickets"]
            self.assertTrue(tickets)
            self.assertGreaterEqual(len(tickets[0]["evidence"]), 0)
            self.assertGreaterEqual(len(tickets[0]["options"]), 2)


if __name__ == "__main__":
    unittest.main()
