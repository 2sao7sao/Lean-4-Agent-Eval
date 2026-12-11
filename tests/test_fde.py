"""AI FDE 本体 / 自动 Lean / 闭环诊断测试。"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from lean_eval.config import load_config
from lean_eval.fde_loop import run_loop
from lean_eval.lean_runner import find_lean
from lean_eval.leanify import generate_lean
from lean_eval.ontology import (
    analyze_ontology,
    compile_ontology,
    diagnose_certificate,
    generate_questions,
    load_ontology,
    validate_ontology,
)
from lean_eval.requirements import compile_requirement

REPO = Path(__file__).resolve().parents[1]
ONTOLOGY = REPO / "business" / "fde" / "interactive_graph.ontology.json"
CANDIDATES = REPO / "business" / "fde" / "candidates"


class OntologyTest(unittest.TestCase):
    def test_example_valid(self):
        ontology = load_ontology(ONTOLOGY)
        errors, _warnings = validate_ontology(ontology, root=ONTOLOGY.parent)
        self.assertEqual(errors, [])

    def test_invalid_ontology_cases(self):
        ontology = load_ontology(ONTOLOGY)
        bad = copy.deepcopy(ontology)
        bad["requirements"][0]["acceptance"].pop("check")  # T1 没有 checker
        errors, _ = validate_ontology(bad, root=ONTOLOGY.parent)
        self.assertTrue(any("没有 acceptance.check" in e for e in errors))

        bad2 = copy.deepcopy(ontology)
        bad2["requirements"][4]["acceptance"] = {}  # T3 没有 formal target
        errors2, _ = validate_ontology(bad2, root=ONTOLOGY.parent)
        self.assertTrue(any("T3" in e for e in errors2))

        bad3 = copy.deepcopy(ontology)
        bad3["evidence_model"]["samples"]["bad_traces"] = []
        errors3, _ = validate_ontology(bad3, root=ONTOLOGY.parent)
        self.assertTrue(any("bad_traces" in e for e in errors3))

        bad4 = copy.deepcopy(ontology)
        bad4["formal_targets"][0]["template"] = "unknown_template"
        errors4, _ = validate_ontology(bad4, root=ONTOLOGY.parent)
        self.assertTrue(any("template" in e for e in errors4))

    def test_analysis_and_questions(self):
        ontology = load_ontology(ONTOLOGY)
        analysis = analyze_ontology(ontology)
        self.assertEqual(analysis["requirements"], 5)
        self.assertEqual(analysis["decidable"], 4)
        self.assertEqual(analysis["formal_targets"], 1)
        self.assertEqual(analysis["theorems"], 7)
        self.assertGreater(analysis["readiness"], 0.8)
        questions = generate_questions(ontology)
        self.assertTrue(any(q["blocking"] for q in questions))
        self.assertTrue(any("形式化目标" in q["question"] for q in questions))

    def test_compile_ontology_to_valid_requirement(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = compile_ontology(ONTOLOGY, Path(tmp))
            self.assertTrue(Path(package["requirement_path"]).is_file())
            req = json.loads(Path(package["requirement_path"]).read_text(encoding="utf-8"))
            spec = compile_requirement(req, source=package["requirement_path"])
            self.assertTrue(spec.valid, spec.lint_errors())
            self.assertEqual(len(spec.clauses), 4)
            self.assertTrue(Path(package["config_path"]).is_file())
            self.assertTrue((Path(tmp) / "samples").is_dir())
            self.assertTrue((Path(tmp) / "artifacts" / "out" / "drama.json").is_file())

    def test_diagnose_false_accept_and_uncovered(self):
        cert = {
            "verdict": "invalid",
            "validation": {"false_accepts": [{"trace_id": "bad-1"}], "false_rejects": []},
            "lint": {"errors": []},
            "mutation": {"uncovered_error_clauses": ["RU9"], "unkilled": []},
        }
        diag = diagnose_certificate(cert, load_ontology(ONTOLOGY))
        layers = diag["layers"]
        self.assertIn("spec", layers)
        self.assertIn("ontology", layers)
        self.assertIn("formal", layers)
        self.assertTrue(any("RU9" in str(a) for a in diag["actions"]))
        self.assertTrue(any("bad-1" in str(a) for a in diag["actions"]))


class LeanifyTest(unittest.TestCase):
    def test_generate_lean_skeleton(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = generate_lean(ONTOLOGY, Path(tmp), check=False)
            self.assertEqual(len(manifest["files"]), 1)
            entry = manifest["files"][0]
            text = Path(entry["file"]).read_text(encoding="utf-8")
            self.assertIn("namespace InteractiveDramaDemo", text)
            for theorem in ("start_reaches_all", "endings_reachable", "acyclic",
                            "choice_binary", "relations_closed"):
                self.assertIn(theorem, text)
            self.assertIn("sorry", text)
            self.assertEqual(entry["proof_status"], "sorry")
            self.assertEqual(entry["data_hash"], manifest["files"][0]["data_hash"])

    def test_generated_lean_compiles_when_lean_available(self):
        if not find_lean(load_config()):
            self.skipTest("Lean 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            manifest = generate_lean(ONTOLOGY, Path(tmp), check=True)
            compile_info = manifest["files"][0]["compile"]
            self.assertTrue(compile_info["available"])
            self.assertTrue(compile_info["ok"], compile_info.get("stderr"))


class FdeLoopTest(unittest.TestCase):
    def test_end_to_end_loop_converges(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = run_loop(ONTOLOGY, Path(tmp), candidates_dir=CANDIDATES,
                              validate=True, mutation=True, cfg=load_config())
            self.assertTrue(report["converged"], report.get("diagnosis"))
            self.assertEqual(report["spec_verdict"], "valid")
            self.assertEqual(len(report["iterations"]), 2)
            self.assertFalse(report["iterations"][0]["passed"])
            self.assertTrue(report["iterations"][1]["passed"])
            self.assertTrue((Path(tmp) / "loop_report.md").is_file())
            self.assertTrue((Path(tmp) / "loop_report.json").is_file())
