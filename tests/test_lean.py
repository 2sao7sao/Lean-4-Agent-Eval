"""Lean 内核后端测试：fake lean 验证解析逻辑 + 真实内核集成（含伪造审计攻击回归）。"""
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
    assemble_candidate_file,
    build_audit_file,
    doctor,
    evaluate_lean,
    find_lean,
    run_lean_candidate,
)
from lean_eval.trace import parse_trace

FAKE_LEAN = r'''#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
if "--version" in args:
    print("Lean (fake) version 4.0.0")
    sys.exit(0)
path = args[-1]
base = os.path.basename(path)
here = os.path.dirname(os.path.abspath(path))
cand_path = os.path.join(here, "Candidate.lean")
try:
    cand = open(cand_path, encoding="utf-8").read()
except OSError:
    cand = ""


def emit(sev, data):
    print(json.dumps({"severity": sev, "data": data,
                      "pos": {"line": 1, "column": 1},
                      "endPos": {"line": 1, "column": 1},
                      "kind": "", "fileName": path, "isSilent": False,
                      "keepFullRange": False, "caption": ""}))


if base == "Candidate.lean":
    if "BADCOMPILE" in cand:
        emit("error", "unknown identifier 'foo'")
        sys.exit(1)
    sys.exit(0)

# Audit.lean: 模拟"导入模块后审计"的输出
if "BADAXIOM" in cand:
    emit("information", "'demo_thm' depends on axioms: [myAx]")
elif "MISSING_THEOREM" in cand or "theorem demo_thm" not in cand:
    emit("error", "unknown constant 'demo_thm'")
    sys.exit(1)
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

    def test_assemble_files(self):
        cand_text, theorems = assemble_candidate_file(TASK, candidate_for(GOOD), self.cfg)
        self.assertIn("import Init", cand_text)
        self.assertIn("theorem demo_thm", cand_text)
        self.assertNotIn("#print axioms", cand_text)
        self.assertEqual(theorems, ["demo_thm"])
        audit_text = build_audit_file(theorems)
        self.assertIn("import Candidate", audit_text)
        self.assertIn("#check @demo_thm", audit_text)
        self.assertIn("#print axioms demo_thm", audit_text)

    def test_good_proof(self):
        run, checks = evaluate_lean(TASK, candidate_for(GOOD), self.cfg)
        self.assertTrue(run.ran)
        self.assertTrue(run.ok, run.stdout + run.stderr + run.audit_stdout + run.audit_stderr)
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

    def test_audit_error_when_theorem_missing(self):
        proof = "theorem other_thm : True := True.intro"
        task = {"task_id": "demo", "kind": "lean",
                "lean": {"theorem_name": "other_thm", "statement": "theorem other_thm : True"}}
        self.assertFalse("demo_thm" in proof)
        run, checks = evaluate_lean(task, candidate_for(proof + "\n-- BADCOMPILE"), self.cfg)
        self.assertFalse(run.ok)
        self.assertTrue(any(not c.passed for c in checks))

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
        self.assertTrue(run.ok, run.stdout + run.stderr + run.audit_stdout + run.audit_stderr)
        self.assertEqual(run.axioms, [])
        self.assertIn("demo_thm :", run.check_output)

        bad = "theorem demo_thm (a b : Nat) : a + b = b + a := by sorry"
        run2, checks2 = evaluate_lean(TASK, candidate_for(bad), cfg)
        self.assertTrue(run2.ok)
        self.assertEqual(run2.axioms, ["sorryAx"])
        axiom_check = [c for c in checks2 if c.check_id == "lean.axioms"][0]
        self.assertFalse(axiom_check.passed)

    def test_forged_audit_message_cannot_hide_axiom(self):
        """回归 P0：候选自己写 #print axioms clean 不能再伪造审计结果。"""
        proof = "\n".join([
            "theorem clean : True := True.intro",
            "#print axioms clean",
            "@[simp] axiom magic : False",
            "theorem demo_thm (a b : Nat) : a + b = b + a := False.elim magic",
        ])
        run = run_lean_candidate(TASK, candidate_for(proof), load_config())
        self.assertTrue(run.ran)
        self.assertIn("magic", run.axioms or [], {"axioms": run.axioms, "stdout": run.stdout,
                                                  "audit_stdout": run.audit_stdout})
        self.assertNotEqual(run.axioms, [])

    def test_char_literal_cannot_hide_sorry(self):
        proof = "def c : Char := '\"'\ntheorem demo_thm (a b : Nat) : a + b = b + a := by sorry"
        run = run_lean_candidate(TASK, candidate_for(proof), load_config())
        self.assertTrue(run.ran)
        self.assertEqual(run.axioms, ["sorryAx"])

    def test_doctor(self):
        doc = doctor(load_config())
        self.assertTrue(doc["available"])
        self.assertIn("version", doc["lean_version"].lower())
