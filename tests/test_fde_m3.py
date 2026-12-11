"""M3 / TaskLib / Harvest / 指标测试。"""
from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from lean_eval.fde.agent import DeterministicFdeAgent, FdeRequest, ReplayFdeAgent
from lean_eval.fde.compiler import compile_bundle
from lean_eval.fde.dsl import load_dsl
from lean_eval.fde.harvest import HarvestCandidate, HarvestGate
from lean_eval.fde.ir import profile_from_csv, propose_ir
from lean_eval.fde.metrics import build_fde_metrics, tasklib_reuse_ratio
from lean_eval.fde.proof import attach_proof, check_domain_proof
from lean_eval.fde.runner import run_agent
from lean_eval.fde.verify_run import verify_run
from lean_eval.lean_runner import find_lean
from lean_eval.report import build_report, render_dashboard_html
from lean_eval.util import sha256_obj

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "fde" / "sales"
DOMAIN = ROOT / "formal" / "Lean4AgentEval" / "Domain" / "Sales.lean"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows():
    with (EX / "data" / "sales.csv").open(encoding="utf-8", newline="") as fh:
        data = list(csv.DictReader(fh))
    for r in data:
        r["amount"] = int(r["amount"])
    return data


def make_bundle(tmp: Path):
    request = load(EX / "request.confirmed.json")
    profile = profile_from_csv(EX / "data" / "sales.csv", key_fields=request["key"])
    ir = propose_ir(request, profile)
    module, _ = load_dsl(EX / "spec.dsl")
    cases = load(EX / "cases.json")["cases"]
    return compile_bundle(module, ir, request, rows(), cases, tmp / "bundle"), request


class TaskLibProofTest(unittest.TestCase):
    def test_domain_proof_uses_tasklib(self):
        if not find_lean({}):
            self.skipTest("Lean 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            proof = check_domain_proof(DOMAIN, Path(tmp) / "proof.json")
            self.assertEqual(proof["status"], "proved", proof.get("compile"))
            self.assertEqual(proof["tier"], "T3")
            self.assertIn("conservation", proof["theorems"])
            self.assertIn("zero_base", proof["theorems"])
            self.assertIn("sales_trace_conserves", proof["theorems"])
            self.assertIn("sales_invariant_preserved", proof["theorems"])
            modules = [m["module"] for m in proof["tasklib"]["modules"]]
            self.assertTrue(any("TaskLib/Core/GuardedFSM.lean" in m for m in modules))
            self.assertTrue(any("TaskLib/Algebra/Conservation.lean" in m for m in modules))


class M3RunTest(unittest.TestCase):
    def test_real_agent_run_and_verify(self):
        if not find_lean({}):
            self.skipTest("Lean 不可用")
        try:
            from lean_eval.fde.runner import find_agent_python
            import subprocess
            py = find_agent_python()
            probe = subprocess.run([py, "-c", "import pptx"], capture_output=True, timeout=30)
            if probe.returncode != 0:
                self.skipTest("无 python-pptx 解释器")
        except Exception:
            self.skipTest("无 python-pptx 解释器")
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            bundle, request = make_bundle(tmp)
            with tempfile.TemporaryDirectory():
                pass
            proof = check_domain_proof(DOMAIN, tmp / "proof.json")
            base = tmp / "base.json"
            base.write_text(json.dumps({
                "schema": "contract.frozen.v0.1",
                "contract_id": "contract:test",
                "contract_hash": sha256_obj(request["requirements"]),
                "requirements": request["requirements"],
                "ensures": ["conservation", "zero_base", "units_consistent"],
                "bundle_hash": bundle["bundle_hash"],
                "evidence_tier": "T2",
            }), encoding="utf-8")
            t3 = tmp / "contract.t3.json"
            attach_proof(base, tmp / "proof.json", t3)
            run = run_agent(EX / "agent" / "input", EX / "agent" / "sales_agent.py", tmp / "run", timeout_sec=180)
            self.assertEqual(run["exit_code"], 0, run.get("stderr"))
            self.assertTrue(run["trace"]["complete"])
            self.assertIn("analysis.json", run["artifacts"])
            self.assertIn("report.pptx", run["artifacts"])
            report = verify_run(t3, tmp / "run", bundle["dir"], out_dir=tmp / "verify")
            self.assertEqual(report["verdict"]["overall"], "pass", report)
            self.assertEqual(report["tier_summary"], {"runtime": "T2", "model": "T3"})
            self.assertTrue(report["artifact_checks"]["pptx_facts"]["ok"])
            self.assertTrue((tmp / "verify" / "receipts.json").is_file())


class HarvestAndAgentTest(unittest.TestCase):
    def test_harvest_gate(self):
        gate = HarvestGate(existing_names={"conservation"})
        good = HarvestCandidate(
            lemma_name="conservation_general",
            code="/-- 通用守恒 -/\ntheorem conservation_general (xs : List Int) : xs.sum = xs.sum := by rfl\n",
            compiled=True,
        )
        self.assertTrue(gate.review(good).accepted)
        bad = HarvestCandidate(
            lemma_name="customer_secret",
            code="theorem customer_secret : True := by sorry\n",
            compiled=True,
        )
        decision = gate.review(bad)
        self.assertFalse(decision.accepted)
        self.assertFalse(decision.checks["no_forbidden"])
        self.assertFalse(decision.checks["anonymized"])

    def test_agent_protocols(self):
        request = FdeRequest("task", {"columns": {"amount": {}}, "key": {"fields": ["id"]}}, "conservation")
        proposal = DeterministicFdeAgent().propose(request)
        self.assertTrue(proposal.schema_patches)
        self.assertTrue(proposal.propositions)
        with tempfile.TemporaryDirectory() as tmp:
            replay = Path(tmp) / "replay.jsonl"
            replay.write_text(json.dumps({"schema_patches": ["p"], "propositions": ["q"],
                                          "assumptions": []}) + "\n", encoding="utf-8")
            agent = ReplayFdeAgent(replay)
            proposal2 = agent.propose(request)
            self.assertEqual(proposal2.propositions, ["q"])
            self.assertEqual(proposal2.call_record["model"], "replay")


class MetricsTest(unittest.TestCase):
    def test_metrics(self):
        loop = {"rounds": 2, "converged": True}
        proof = {"tier": "T3", "status": "proved", "theorems": ["conservation", "zero_base"],
                 "tasklib": {"modules": [{"module": "TaskLib/Core/GuardedFSM.lean"}]}}
        metrics = build_fde_metrics(loop, proof)
        self.assertEqual(metrics["tasklib_reuse_ratio"], 1.0)
        self.assertEqual(metrics["correction_rounds"], 2)
        self.assertEqual(metrics["t3_theorems"], 2)
        self.assertTrue(metrics["converged"])
        self.assertIsNone(tasklib_reuse_ratio(None))

    def test_report_renders_fde_metrics(self):
        metrics = {"tasklib_reuse_ratio": 1.0, "correction_rounds": 2, "t3_theorems": 3, "converged": True}
        report = build_report({"run_id": "r", "fde_metrics": metrics}, [], [],
                              {"verdict": "pass", "verified_rate": 1.0, "kernel_verified_rate": 1.0,
                               "pass_at_1": 1.0, "pass_at_k": 1.0, "coverage": 1.0,
                               "tasks_solved": 0, "tasks_total": 0, "avg_score": 0,
                               "traces_total": 0, "avg_steps": 0, "avg_tokens": 0},
                              {}, "static")
        self.assertIn("fde_metrics", report)
        html = render_dashboard_html(report)
        self.assertIn("TaskLib Reuse", html)
        self.assertIn("Correction Rounds", html)
