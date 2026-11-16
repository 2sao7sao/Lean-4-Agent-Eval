"""Lean 内核后端测试：用 fake lean 验证解析逻辑，并在有真 Lean 时做集成测试。"""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from lean_eval.config import load_config
from lean_eval.extract import collect_candidates
from lean_eval.lean_runner import (
    _run_process,
    assemble_verification_file,
    doctor,
    evaluate_lean,
    find_lean,
)
from lean_eval.trace import parse_trace

FAKE_LEAN = r'''#!/usr/bin/env python3
import json
import sys

args = sys.argv[1:]
if "--version" in args:
    print("Lean (fake) version 4.0.0")
    sys.exit(0)
path = args[-1]
try:
    text = open(path, encoding="utf-8").read()
except OSError:
    sys.exit(2)


def emit(sev, data):
    print(json.dumps({"severity": sev, "data": data,
                      "pos": {"line": 1, "column": 1},
                      "endPos": {"line": 1, "column": 1},
                      "kind": "", "fileName": path, "isSilent": False,
                      "keepFullRange": False, "caption": ""}))


if "BADCOMPILE" in text:
    emit("error", "unknown identifier 'foo'")
    sys.exit(1)
if "BADAXIOM" in text:
    emit("information", "'demo_thm' depends on axioms: [myAx]")
else:
    emit("information", "'demo_thm' does not depend on any axioms")
emit("information", "demo_thm : forall (a b : Nat), a + b = b + a")
sys.exit(0)
'''

TASK = {"task_id": "demo", "kind": "lean",
        "lean": {"theorem_name": "demo_thm",
                 "statement": "theorem demo_thm (a b : Nat) : a + b = b + a"}}
GOOD = "theorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b"


def candidate_for(proof):
    tr = parse_trace({"trace_id": "t", "task_id": "demo", "messages": [],
                      "final": {"proof": proof}})
    return collect_candidates(tr)[0]


class FakeLeanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = Path(self.tmp.name) / "lean"
        self.fake.write_text(FAKE_LEAN, encoding="utf-8")
        self.fake.chmod(self.fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.cfg = load_config(overrides={"lean": {"bin": str(self.fake), "timeout_sec": 20}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_assemble_file(self):
        text, theorems = assemble_verification_file(TASK, candidate_for(GOOD), self.cfg)
        self.assertIn("import Init", text)
        self.assertIn("#print axioms demo_thm", text)
        self.assertIn("#check @demo_thm", text)
        self.assertEqual(theorems, ["demo_thm"])

    def test_good_proof(self):
        run, checks = evaluate_lean(TASK, candidate_for(GOOD), self.cfg)
        self.assertTrue(run.ran)
        self.assertTrue(run.ok, run.stdout + run.stderr)
        self.assertEqual(run.axioms, [])
        self.assertTrue(all(c.passed for c in checks), [c.to_dict() for c in checks])

    def test_axiom_cheat(self):
        run, checks = evaluate_lean(TASK, candidate_for(GOOD + "\n-- BADAXIOM"), self.cfg)
        self.assertEqual(run.axioms, ["myAx"])
        axiom_check = [c for c in checks if c.check_id == "lean.axioms"][0]
        self.assertFalse(axiom_check.passed)

    def test_compile_error(self):
        run, checks = evaluate_lean(TASK, candidate_for(GOOD + "\n-- BADCOMPILE"), self.cfg)
        self.assertFalse(run.ok)
        compile_check = [c for c in checks if c.check_id == "lean.compile"][0]
        self.assertFalse(compile_check.passed)

    def test_lean_unavailable(self):
        cfg = load_config(overrides={"lean": {"bin": str(Path(self.tmp.name) / "no_lean")}})
        run, checks = evaluate_lean(TASK, candidate_for(GOOD), cfg)
        self.assertFalse(run.ran)
        self.assertEqual(checks[0].check_id, "lean.available")
        self.assertFalse(checks[0].passed)

    def test_timeout_kills_process(self):
        proc = _run_process([sys.executable, "-c", "import time; time.sleep(30)"],
                            cwd=self.tmp.name, timeout_sec=1.0, env=dict(os.environ))
        self.assertTrue(proc["timed_out"])
        self.assertLess(proc["duration_sec"], 15)


@unittest.skipUnless(find_lean(load_config()), "本机未安装 Lean，跳过真实内核集成测试")
class RealLeanTest(unittest.TestCase):
    def test_real_kernel_pass_and_sorry(self):
        cfg = load_config()
        run, checks = evaluate_lean(TASK, candidate_for(GOOD), cfg)
        self.assertTrue(run.ran)
        self.assertTrue(run.ok, run.stdout + run.stderr)
        self.assertEqual(run.axioms, [])
        self.assertIn("demo_thm :", run.check_output)

        bad = "theorem demo_thm (a b : Nat) : a + b = b + a := by sorry"
        run2, checks2 = evaluate_lean(TASK, candidate_for(bad), cfg)
        self.assertTrue(run2.ok)
        self.assertEqual(run2.axioms, ["sorryAx"])
        axiom_check = [c for c in checks2 if c.check_id == "lean.axioms"][0]
        self.assertFalse(axiom_check.passed)

    def test_doctor(self):
        doc = doctor(load_config())
        self.assertTrue(doc["available"])
        self.assertIn("version", doc["lean_version"].lower())
