"""FDE 保证平面 MVP 测试：IR / DSL / 编译器 / G1–G9 / 合同 / Verdict v2。"""
from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from lean_eval.config import load_config
from lean_eval.fde.compiler import compile_bundle
from lean_eval.fde.contract import (
    classify_change,
    contract_diff,
    freeze_contract,
    load_ensures_from_contract,
    review_proposal,
)
from lean_eval.fde.dsl import load_dsl, typecheck
from lean_eval.fde.fidelity import confirm_report, run_fidelity
from lean_eval.fde.ir import ir_hash, profile_from_csv, propose_ir, validate_ir
from lean_eval.fde.verdict import Receipt, aggregate_verdicts, evaluate_v2, judge
from lean_eval.lean_runner import find_lean

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "fde" / "sales"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_rows():
    with (EX / "data" / "sales.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        row["amount"] = int(row["amount"])
    return rows


class IRTest(unittest.TestCase):
    def test_profile_and_ir_validation(self):
        request = load(EX / "request.confirmed.json")
        profile = profile_from_csv(EX / "data" / "sales.csv", key_fields=request["key"])
        self.assertTrue(profile["key"]["unique"])
        self.assertEqual(profile["columns"]["amount"]["min"], 0)
        ir = propose_ir(request, profile)
        self.assertEqual(ir["content_hash"], ir_hash(ir))
        errors = [i for i in validate_ir(ir, profile, request) if i["severity"] == "error"]
        self.assertEqual(errors, [])
        self.assertEqual(len(ir["requirements"]), 6)

    def test_bad_ir_is_blocked(self):
        request = load(EX / "request.confirmed.json")
        profile = profile_from_csv(EX / "data" / "sales.csv", key_fields=request["key"])
        ir = propose_ir(request, profile)
        bad = json.loads(json.dumps(ir))
        bad["object_types"][0]["properties"][3]["unit"] = "USD"
        errors = [i for i in validate_ir(bad, profile, request) if i["severity"] == "error"]
        self.assertTrue(any("CNY" in i["message"] for i in errors))


class DSLTest(unittest.TestCase):
    def test_parse_and_typecheck(self):
        module, _ = load_dsl(EX / "spec.dsl")
        self.assertEqual(module["name"], "sales_snapshot")
        self.assertEqual(typecheck(module), [])

    def test_hazard_lint(self):
        text = (EX / "spec.dsl").read_text(encoding="utf-8") + "\n# getElem! 0\n"
        module, _ = load_dsl(EX / "spec.dsl")
        module["raw"] = module["raw"] + "\n-- getElem!\n"
        issues = typecheck(module)
        self.assertTrue(any(i["code"] == "hazard_lint" for i in issues))

    def test_missing_ensure(self):
        module, _ = load_dsl(EX / "spec.weakened.dsl")
        issues = typecheck(module)
        self.assertTrue(any(i["code"] == "missing_ensure" and "zero_base" in i["message"] for i in issues))


class FidelityAndContractTest(unittest.TestCase):
    def test_ir_dsl_bundle_gates_freeze_proposal(self):
        if not find_lean(load_config()):
            self.skipTest("Lean 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            request = load(EX / "request.confirmed.json")
            profile = profile_from_csv(EX / "data" / "sales.csv", key_fields=request["key"])
            ir = propose_ir(request, profile)
            module, _ = load_dsl(EX / "spec.dsl")
            self.assertEqual(typecheck(module), [])
            cases = load(EX / "cases.json")["cases"]
            bundle = compile_bundle(module, ir, request, read_rows(), cases, tmp / "bundle")
            self.assertTrue((tmp / "bundle" / "SalesModel.lean").is_file())

            # G9 未确认：阻断
            report1 = run_fidelity(bundle["dir"], EX / "request.confirmed.json", EX / "cases.json",
                                   ambiguities_path=EX / "ambiguities.json",
                                   clarifications_path=EX / "clarifications.json",
                                   out_dir=tmp / "fid1")
            self.assertFalse(report1["freeze_ready"])
            self.assertIn("G9", report1["blocked_gates"])
            for gate in report1["gates"]:
                if gate["id"] != "G9":
                    self.assertEqual(gate["verdict"], "pass", gate)

            conf_path = tmp / "confirmation.json"
            confirm_report(tmp / "fid1" / "fidelity_report.json", "test-reviewer", conf_path)
            report2 = run_fidelity(bundle["dir"], EX / "request.confirmed.json", EX / "cases.json",
                                   ambiguities_path=EX / "ambiguities.json",
                                   clarifications_path=EX / "clarifications.json",
                                   confirmation_path=conf_path,
                                   out_dir=tmp / "fid2")
            self.assertTrue(report2["freeze_ready"], report2.get("blocked_gates"))
            self.assertEqual(report2["tier"], "T2")

            contract_path = tmp / "contract.frozen.json"
            contract = freeze_contract(tmp / "fid2" / "fidelity_report.json", conf_path, contract_path)
            self.assertTrue(contract["contract_hash"])
            self.assertEqual(contract["evidence_tier"], "T2")
            self.assertEqual(set(contract["ensures"]), {"conservation", "zero_base", "units_consistent"})

            # weaken 提案必须被拦截
            proposal = tmp / "proposal.json"
            proposal.write_text(json.dumps({
                "proposal_id": "P-test", "kind": "contract",
                "base_contract": str(contract_path),
                "candidate_spec": str(EX / "spec.weakened.dsl"),
            }), encoding="utf-8")
            decision = review_proposal(proposal)
            self.assertEqual(decision["decision"], "blocked")
            self.assertEqual(decision["class"], "weaken")

            # strengthen 提案允许进入人工审阅
            proposal2 = tmp / "proposal2.json"
            proposal2.write_text(json.dumps({
                "proposal_id": "P-test2", "kind": "contract",
                "base_contract": str(contract_path),
                "candidate_spec": str(EX / "spec.strengthened.dsl"),
            }), encoding="utf-8")
            decision2 = review_proposal(proposal2)
            self.assertEqual(decision2["decision"], "allowed")
            self.assertEqual(decision2["class"], "strengthen")


class VerdictTest(unittest.TestCase):
    def test_judge_tiers_and_hash(self):
        contract_hash = "abc"
        receipt = Receipt("R1", "pass", "T2", contract_hash, ["e1"])
        self.assertEqual(judge(contract_hash, "T2", receipt), "pass")
        self.assertEqual(judge(contract_hash, "T3", receipt), "unknown")
        self.assertEqual(judge("stale", "T2", receipt), "unknown")
        self.assertEqual(judge(contract_hash, "T2", None), "unknown")
        fail = Receipt("R2", "fail", "T0", contract_hash, [])
        self.assertEqual(judge(contract_hash, "T3", fail), "fail")
        self.assertEqual(aggregate_verdicts(["pass", "unknown"]), "unknown")
        self.assertEqual(aggregate_verdicts(["pass", "fail", "unknown"]), "fail")
        result = evaluate_v2(contract_hash, [{"id": "R1", "min_tier": "T2"}],
                             {"R1": Receipt("R1", "pass", "T2", contract_hash, [])})
        self.assertEqual(result["overall"], "pass")

    def test_refines_classes(self):
        self.assertEqual(classify_change({"a"}, {"a"}), "equivalent")
        self.assertEqual(classify_change({"a"}, {"a", "b"}), "strengthen")
        self.assertEqual(classify_change({"a", "b"}, {"a"}), "weaken")
        self.assertEqual(classify_change({"a"}, {"b"}), "incomparable")

    def test_contract_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = Path(tmp) / "c.json"
            contract.write_text(json.dumps({"ensures": ["conservation", "zero_base", "units_consistent"]}), encoding="utf-8")
            diff = contract_diff(contract, EX / "spec.weakened.dsl", old_is_contract=True)
            self.assertEqual(diff["class"], "weaken")


class LeanCoreTest(unittest.TestCase):
    def test_verdict_lean_compiles(self):
        lean = find_lean(load_config())
        if not lean:
            self.skipTest("Lean 不可用")
        import subprocess
        base = ROOT / "formal" / "Lean4AgentEval"
        for name in ("VerdictV2.lean", "Refines.lean"):
            proc = subprocess.run([lean, str((base / name).resolve())], capture_output=True, text=True, timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class HtmlTest(unittest.TestCase):
    def test_html_exists(self):
        p = ROOT / "docs" / "12-fde-spec-implementation.html"
        self.assertTrue(p.is_file())
        text = p.read_text(encoding="utf-8")
        self.assertIn("九道保真度门禁", text)
        self.assertIn("诚实边界", text)
