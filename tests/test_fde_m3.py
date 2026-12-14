"""M3 / TaskLib / Harvest / 指标测试。"""
from __future__ import annotations

import csv
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from lean_eval.fde.agent import DeterministicFdeAgent, FdeRequest, ReplayFdeAgent
from lean_eval.fde.compiler import compile_bundle
from lean_eval.fde.dsl import load_dsl
from lean_eval.fde.harvest import HarvestCandidate, HarvestGate
from lean_eval.fde.ir import profile_from_csv, propose_ir
from lean_eval.fde.metrics import build_fde_metrics, tasklib_reuse_ratio
from lean_eval.fde.pptx import A_NS
from lean_eval.fde.proof import ProofError, attach_proof, check_domain_proof
from lean_eval.fde.runner import input_hashes, run_agent
from lean_eval.fde.verify_run import verify_run
from lean_eval.lean_runner import find_lean
from lean_eval.report import build_report, render_dashboard_html
from lean_eval.util import sha256_file, sha256_obj, write_json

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
            self.assertTrue(proof["axiom_audit"]["ok"])
            self.assertIn("Sales.conservation", proof["axiom_audit"]["theorems"])
            self.assertIn("conservation", proof["theorems"])
            self.assertIn("totals_do_not_determine_coverage", proof["theorems"])
            self.assertIn("zero_base", proof["theorems"])
            self.assertIn("sales_trace_conserves", proof["theorems"])
            self.assertIn("sales_invariant_preserved", proof["theorems"])
            modules = [m["module"] for m in proof["tasklib"]["modules"]]
            self.assertTrue(any("TaskLib/Core/GuardedFSM.lean" in m for m in modules))
            self.assertTrue(any("TaskLib/Algebra/Conservation.lean" in m for m in modules))


    def test_custom_axiom_and_forged_output_cannot_promote(self):
        if not find_lean({}):
            self.skipTest("Lean 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            domain = base / "Bad.lean"
            domain.write_text('import Init\naxiom arbitrary : False\n'
                              'theorem fake : False := arbitrary\n'
                              '#eval IO.println "DOMAIN_AUDIT []"\n', encoding="utf-8")
            proof = check_domain_proof(domain, base / "proof.json")
            self.assertTrue(proof["compile"]["ok"])
            self.assertIn("arbitrary", proof["axiom_audit"]["unexpected"])
            self.assertEqual(proof["tier"], "T0")
            proof.update(status="proved", tier="T3")
            write_json(base / "proof.json", proof)
            write_json(base / "base.json", {})
            with self.assertRaises(ProofError):
                attach_proof(base / "base.json", base / "proof.json", base / "out.json")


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
            run = run_agent(EX / "agent" / "input", EX / "agent" / "sales_agent.py", tmp / "run",
                            timeout_sec=180, contract_path=t3)
            self.assertEqual(run["exit_code"], 0, run.get("stderr"))
            self.assertTrue(run["trace"]["complete"])
            self.assertIn("analysis.json", run["artifacts"])
            self.assertIn("report.pptx", run["artifacts"])
            report = verify_run(t3, tmp / "run", bundle["dir"], out_dir=tmp / "verify")
            self.assertEqual(report["verdict"]["overall"], "pass", report)
            self.assertEqual(report["tier_summary"], {"runtime": "T2", "model": "T3"})
            self.assertTrue(report["artifact_checks"]["pptx_facts"]["ok"])
            self.assertTrue((tmp / "verify" / "receipts.json").is_file())


class M3CoverageTest(unittest.TestCase):
    """Use minimal slide XML fixtures here. M3RunTest runs the real adapter."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bundle, request = make_bundle(self.root)
        self.requirements = request["requirements"]
        self.inputs = self.root / "input"
        shutil.copytree(EX / "agent" / "input", self.inputs)
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()
        self.analysis = {
            "keys": {s["key"]: {"cur": s["by"], "prev": s["by"] - s["delta"],
                                "delta": s["delta"], "growth": s["growth"]}
                     for s in request["samples"]["good"]},
            "totals": {"cur": 195000, "prev": 170000, "delta": 25000},
            "unit": {"currency": "CNY", "scale": 2}, "conservation": True, "zero_base": True,
        }
        self.table = [
            ["key", "cur", "prev", "delta", "growth"],
            ["east", "160000", "150000", "10000", "1/15"],
            ["west", "30000", "20000", "10000", "1/2"],
            ["north", "5000", "0", "5000", "Undefined"],
        ]

    def write_slides(self):
        totals = ET.Element(A_NS + "t")
        totals.text = "Totals: 195000 170000"
        slide = ET.Element("slide")
        table = ET.SubElement(slide, A_NS + "tbl")
        for cells in self.table:
            row = ET.SubElement(table, A_NS + "tr")
            for text in cells:
                cell = ET.SubElement(row, A_NS + "tc")
                ET.SubElement(cell, A_NS + "t").text = text
        with zipfile.ZipFile(self.artifacts / "report.pptx", "w") as zf:
            zf.writestr("ppt/slides/slide1.xml", ET.tostring(totals))
            zf.writestr("ppt/slides/slide2.xml", ET.tostring(slide))

    def verify(self):
        contract = self.root / "contract.json"
        body = {"contract_hash": "", "requirements": self.requirements, "bundle_hash": self.bundle["bundle_hash"]}
        body["contract_hash"] = sha256_obj(body)
        write_json(contract, body)
        write_json(self.artifacts / "analysis.json", self.analysis)
        self.write_slides()
        events = [{"event": "run_start"}, {"event": "tool_call"}, {"event": "tool_call"}]
        events.extend({"event": "artifact", "path": p.name, "sha256": sha256_file(p)}
                      for p in sorted(self.artifacts.iterdir()))
        events.extend({"event": e} for e in ("approval", "external_send", "run_end"))
        trace = self.root / "trace.jsonl"
        trace.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        run = {"input": {"dir": str(self.inputs), "files": input_hashes(self.inputs)},
               "contract_sha256": sha256_file(contract), "exit_code": 0,
               "trace": {"complete": True, "sha256": sha256_file(trace)},
               "artifacts": {p.name: {"sha256": sha256_file(p)} for p in self.artifacts.iterdir()}}
        write_json(self.root / "run.json", {**run, "run_hash": sha256_obj(run)})
        return verify_run(contract, self.root, self.bundle["dir"])

    def test_changed_evidence_blocks_grading_before_reference_loading(self):
        self.assertEqual(self.verify()["verdict"]["overall"], "pass")
        for path, issue in ((self.root / "contract.json", "contract_file"),
                            (self.inputs / "data.csv", "input"), (self.inputs / "task.json", "input"),
                            (self.root / "trace.jsonl", "trace"),
                            (self.artifacts / "analysis.json", "artifacts/analysis.json"),
                            (self.artifacts / "report.pptx", "artifacts/report.pptx"),
                            (Path(self.bundle["dir"]) / "SalesModel.py", "bundle/SalesModel.py")):
            with self.subTest(issue=issue):
                saved = path.read_bytes()
                path.write_bytes(saved + b"\n")
                report = verify_run(self.root / "contract.json", self.root, self.bundle["dir"])
                self.assertEqual(report["verdict"]["overall"], "unknown")
                self.assertIn(issue, report["evidence_issues"])
                self.assertFalse(report["receipts"])
                path.write_bytes(saved)

    def test_wrong_bundle_or_run_identity_cannot_pass(self):
        self.verify()
        manifest = Path(self.bundle["dir"]) / "bundle_manifest.json"
        write_json(manifest, {**load(manifest), "bundle_hash": "wrong"})
        report = verify_run(self.root / "contract.json", self.root, self.bundle["dir"])
        self.assertIn("bundle_hash", report["evidence_issues"])
        run = self.root / "run.json"
        write_json(run, {**load(run), "exit_code": 1})
        report = verify_run(self.root / "contract.json", self.root, self.bundle["dir"])
        self.assertIn("run_hash", report["evidence_issues"])

    def test_missing_north_despite_correct_totals(self):
        self.assertEqual(self.verify()["verdict"]["overall"], "pass")
        del self.analysis["keys"]["north"]
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        self.assertTrue(report["artifact_checks"]["totals_ok"])
        self.assertEqual(report["artifact_checks"]["missing_keys"], ["north"])
        self.assertEqual(report["receipts"][0]["diagnostic"]["missing_keys"], ["north"])

    def test_zero_amount_group_comes_from_rows_even_if_task_omits_it(self):
        with (self.inputs / "data.csv").open("a", encoding="utf-8") as fh:
            fh.write("2026-02,inactive,A,0\n")
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        self.assertEqual(report["artifact_checks"]["missing_keys"], ["inactive"])
        self.analysis["keys"]["inactive"] = dict(cur=0, prev=0, delta=0, growth=None)
        self.assertEqual(self.verify()["verdict"]["overall"], "fail")  # still missing on the slide
        self.table.append(["inactive", "0", "0", "0", ""])
        self.assertEqual(self.verify()["verdict"]["overall"], "pass")

    def test_extra_zero_group(self):
        self.analysis["keys"]["ghost"] = dict(cur=0, prev=0, delta=0, growth=None)
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        self.assertEqual(report["artifact_checks"]["extra_keys"], ["ghost"])

    def test_product_dimension_and_slide_numbers_follow_input(self):
        task = load(self.inputs / "task.json")
        task["dim"] = "product"
        write_json(self.inputs / "task.json", task)
        self.analysis["keys"] = {
            "A": dict(cur=135000, prev=100000, delta=35000, growth="7/20"),
            "B": dict(cur=60000, prev=70000, delta=-10000, growth="-1/7"),
        }
        self.table[1:] = [["A", "135000", "100000", "35000", "7/20"],
                          ["B", "60000", "70000", "-10000", "-1/7"]]
        self.assertEqual(self.verify()["verdict"]["overall"], "pass")
        del self.analysis["keys"]["B"]
        self.table[-1][3] = "10000"
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        self.assertEqual(report["artifact_checks"]["missing_keys"], ["B"])
        self.assertEqual(report["artifact_checks"]["pptx_facts"]["missing_numbers"], [-10000])

    def test_zero_cannot_be_replaced_by_false(self):
        self.analysis["keys"]["north"]["prev"] = False
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        self.assertEqual(report["artifact_checks"]["invalid_keys"], ["north"])

    def test_growth_must_be_explicit_for_zero_base(self):
        del self.analysis["keys"]["north"]["growth"]
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        self.assertEqual(report["artifact_checks"]["invalid_keys"], ["north"])
        self.assertFalse(report["artifact_checks"]["zero_base_ok"])

    def test_empty_or_malformed_groups_fail(self):
        for groups in ({}, None, [], {"north": None}, {"north": {"cur": "bad"}}):
            with self.subTest(groups=groups):
                self.analysis["keys"] = groups
                self.assertEqual(self.verify()["verdict"]["overall"], "fail")

    def test_unknown_requirement_has_no_passing_receipt(self):
        self.requirements.append({"id": "unimplemented", "min_tier": "T2"})
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "unknown")
        self.assertIsNone(report["verdict"]["requirements"][-1]["receipt"])

    def test_swapped_slide_labels_with_all_numbers_present(self):
        self.table[1][0], self.table[2][0] = "west", "east"
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        self.assertTrue(report["artifact_checks"]["keys_ok"])
        slides = report["artifact_checks"]["pptx_facts"]
        self.assertEqual(slides["missing_numbers"], [])
        self.assertEqual(slides["group_table"]["invalid_keys"], ["east", "west"])

    def test_repeated_slide_row_and_fabricated_growth(self):
        self.table.append(self.table[1])
        self.table[3][-1] = "0%"
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "fail")
        table = report["artifact_checks"]["pptx_facts"]["group_table"]
        self.assertEqual(table["duplicate_keys"], ["east"])
        self.assertEqual(table["invalid_keys"], ["north"])

    def test_reordered_columns_and_rows_are_valid(self):
        self.table = [row[::-1] for row in self.table]
        self.table[1:] = reversed(self.table[1:])
        self.assertEqual(self.verify()["verdict"]["overall"], "pass")

    def test_unrecognized_table_with_correct_numbers_is_unknown(self):
        self.table[0][0] = "unrecognized"
        report = self.verify()
        self.assertEqual(report["verdict"]["overall"], "unknown")
        verdicts = {r["requirement_id"]: r["verdict"] for r in report["verdict"]["requirements"]}
        self.assertEqual(verdicts["R5"], "unknown")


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
