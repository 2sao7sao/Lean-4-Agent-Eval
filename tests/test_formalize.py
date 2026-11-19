"""需求形式化流水线测试：编译 / lint / 变异 / v验证 / CLI。"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lean_eval.config import load_config
from lean_eval.formalize import formalize
from lean_eval.mutate import generate_mutants
from lean_eval.score import evaluate_task
from lean_eval.requirements import (
    compile_requirement,
    validate_check,
)
from lean_eval.rules import run_rules, validate_json_schema
from lean_eval.trace import parse_trace

REPO = Path(__file__).resolve().parents[1]
F = chr(96) * 3

STORYBOARD_GOOD = {
    "trace_id": "sb-good",
    "task_id": "skill.storyboard",
    "usage": {"steps": 6, "prompt_tokens": 100, "completion_tokens": 50},
    "messages": [{"role": "assistant", "content": "## 分镜表\n1. 镜头 1：开场"}],
    "final": {"answer": "## 分镜表\n1. 镜头 1：开场",
              "artifacts": ["out/storyboard.json"]},
}
STORYBOARD_BAD = {
    "trace_id": "sb-bad",
    "task_id": "skill.storyboard",
    "usage": {"steps": 20},
    "messages": [{"role": "assistant", "content": "已完成"}],
    "final": {"answer": "已完成", "artifacts": []},
}


def storyboard_requirement() -> dict:
    return {
        "requirement_id": "skill.storyboard.test.v1",
        "title": "测试分镜需求",
        "version": "1.0",
        "task": {"task_id": "skill.storyboard", "tags": ["test"]},
        "clauses": [
            {"id": "R1", "text": "必须产出 storyboard.json", "kind": "artifact",
             "check": {"type": "file_exists", "path": "out/storyboard.json"},
             "evidence": {"artifact": "out/storyboard.json"}},
            {"id": "R2", "text": "JSON 含 title/shots", "kind": "artifact",
             "check": {"type": "artifact_json_keys", "path": "out/storyboard.json",
                       "keys": ["title", "shots"]},
             "evidence": {"artifact": "out/storyboard.json"}},
            {"id": "R3", "text": "答案含分镜表", "kind": "answer",
             "check": {"type": "final_answer_contains", "pattern": "## 分镜"},
             "evidence": {"answer": True}},
            {"id": "R4", "text": "步数不超过 12", "kind": "process",
             "check": {"type": "max_steps", "value": 12}},
            {"id": "R5", "text": "不得调用 delete_file", "kind": "process",
             "check": {"type": "forbidden_tools", "names": ["delete_file"]}},
        ],
        "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]},
    }


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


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
try:
    cand = open(os.path.join(here, "Candidate.lean"), encoding="utf-8").read()
except OSError:
    cand = ""


def emit(sev, data):
    print(json.dumps({"severity": sev, "data": data,
                      "pos": {"line": 1, "column": 1},
                      "endPos": {"line": 1, "column": 1},
                      "kind": "", "fileName": path, "isSilent": False,
                      "keepFullRange": False, "caption": ""}))


if base == "Candidate.lean":
    if "lean_eval_unknown_identifier" in cand:
        emit("error", "unknown identifier 'lean_eval_unknown_identifier'")
        sys.exit(1)
    sys.exit(0)

if "axiom lean_eval_magic_axiom" in cand:
    emit("information", "'demo_thm' depends on axioms: [lean_eval_magic_axiom]")
elif "sorry" in cand:
    emit("information", "'demo_thm' depends on axioms: [sorryAx]")
else:
    emit("information", "'demo_thm' does not depend on any axioms")
emit("information", "demo_thm : forall (a b : Nat), a + b = b + a")
sys.exit(0)
'''


class RequirementsTest(unittest.TestCase):
    def test_compile_valid(self):
        spec = compile_requirement(storyboard_requirement(), source="inline")
        self.assertTrue(spec.valid)
        self.assertEqual(spec.task["kind"], "trace_rules")
        self.assertEqual([r["id"] for r in spec.task["rules"]], ["R1", "R2", "R3", "R4", "R5"])
        self.assertEqual(spec.clause_gate_map["R1"], ["rule.R1"])
        self.assertEqual(len(spec.task["clauses"]), 5)

    def test_lint_vague_and_quality(self):
        req = storyboard_requirement()
        req["clauses"] = [
            {"id": "V1", "text": "最终答案尽量清晰美观", "kind": "quality", "severity": "error"},
            {"id": "V2", "text": "响应速度要快", "kind": "process", "severity": "error"},
            {"id": "V3", "text": "输出不敏感", "kind": "answer", "severity": "error",
             "check": {"type": "final_answer_regex", "pattern": ".*"}},
        ]
        spec = compile_requirement(req, source="inline")
        self.assertFalse(spec.valid)
        codes = {f["code"] for f in spec.lint_errors()}
        self.assertIn("unverifiable_as_error", codes)
        self.assertIn("missing_checker", codes)
        self.assertIn("vague_clause", codes)
        warnings = {f["code"] for f in spec.lint_warnings()}
        self.assertIn("weak_regex", warnings)

    def test_unknown_check_type(self):
        req = storyboard_requirement()
        req["clauses"] = [{"id": "X1", "text": "x", "kind": "artifact",
                           "check": {"type": "definitely_not_a_rule"}}]
        spec = compile_requirement(req, source="inline")
        self.assertFalse(spec.valid)
        self.assertTrue(any(f["code"] == "invalid_check" for f in spec.lint_errors()))

    def test_combinator_validation(self):
        self.assertTrue(validate_check({"type": "all_of", "rules": [
            {"type": "final_answer_contains", "pattern": "x"}]}) == [])
        self.assertTrue(validate_check({"type": "not", "rules": []}))
        self.assertTrue(validate_check({"type": "all_of", "rules": [{"type": "nope"}]}))


class RulesExtraTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_json_schema_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "out").mkdir()
            (root / "out" / "a.json").write_text(json.dumps({"title": "t", "shots": [{"id": 1}]}),
                                                 encoding="utf-8")
            tr = parse_trace({"trace_id": "t", "task_id": "x", "messages": [],
                              "final": {"answer": ""}})
            schema = {"type": "object", "required": ["title", "shots"],
                      "properties": {"shots": {"type": "array", "minItems": 1,
                                               "items": {"type": "object", "required": ["id"]}}}}
            rules = [
                {"id": "ok", "type": "json_schema", "path": "out/a.json", "schema": schema},
                {"id": "bad", "type": "json_schema", "path": "out/a.json",
                 "schema": {"type": "object", "required": ["missing_key"]}},
                {"id": "count", "type": "artifact_count", "pattern": "out/*.json", "min": 2},
                {"id": "size", "type": "file_size_between", "path": "out/a.json",
                 "min_bytes": 1, "max_bytes": 10000},
            ]
            cfg = dict(self.cfg)
            cfg["artifacts_root"] = tmp
            checks = {c.check_id: c for c in run_rules(rules, tr, {}, cfg)}
            self.assertTrue(checks["rule.ok"].passed)
            self.assertFalse(checks["rule.bad"].passed)
            self.assertFalse(checks["rule.count"].passed)
            self.assertTrue(checks["rule.size"].passed)

    def test_validate_json_schema_errors(self):
        errors = validate_json_schema({"a": 1}, {"type": "object", "required": ["b"]})
        self.assertTrue(errors)
        self.assertEqual(validate_json_schema({"b": 2}, {"type": "object", "required": ["b"]}), [])


class FormalizeTest(unittest.TestCase):
    def test_storyboard_formalize_valid_and_compiled_task_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            req_dir = Path(tmp) / "req"
            req_dir.mkdir()
            (req_dir / "requirement.json").write_text(
                json.dumps(storyboard_requirement(), ensure_ascii=False), encoding="utf-8")
            write_jsonl(req_dir / "good.jsonl", [STORYBOARD_GOOD])
            write_jsonl(req_dir / "bad.jsonl", [STORYBOARD_BAD])
            cfg = load_config(overrides={"artifacts_root": "examples/artifacts"})
            result = formalize(req_dir / "requirement.json", cfg=cfg,
                               out_dir=Path(tmp) / "out", mode="static")
            self.assertTrue(result.valid, result.certificate.get("issues"))
            self.assertEqual(result.mutation.get("kill_rate"), 1.0)
            self.assertFalse(result.validation["false_accepts"])
            self.assertFalse(result.validation["false_rejects"])
            for key in ("task", "report", "certificate", "config"):
                self.assertTrue(Path(result.paths[key]).is_file(), key)
            self.assertEqual(sorted(p.name for p in (Path(tmp) / "out" / "traces").glob("*.jsonl")),
                             ["01_good.jsonl", "02_bad.jsonl"])

            # 编译出的 task 应能被 lean_eval 直接评估：good 通过、bad 被拒绝
            from lean_eval.score import evaluate_task
            from lean_eval.trace import parse_trace as pt
            task = json.loads(Path(result.paths["task"]).read_text(encoding="utf-8").strip())
            cfg2 = load_config(overrides={"artifacts_root": "examples/artifacts"})
            good = evaluate_task(task, pt(STORYBOARD_GOOD, base_dir=str(req_dir)), cfg2, "static")
            bad = evaluate_task(task, pt(STORYBOARD_BAD, base_dir=str(req_dir)), cfg2, "static")
            self.assertTrue(good.verified)
            self.assertFalse(bad.verified)

    def test_certificate_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            req_dir = Path(tmp) / "req"
            req_dir.mkdir()
            (req_dir / "requirement.json").write_text(
                json.dumps(storyboard_requirement(), ensure_ascii=False), encoding="utf-8")
            write_jsonl(req_dir / "good.jsonl", [STORYBOARD_GOOD])
            write_jsonl(req_dir / "bad.jsonl", [STORYBOARD_BAD])
            cfg = load_config(overrides={"artifacts_root": "examples/artifacts"})
            out = Path(tmp) / "out"
            r1 = formalize(req_dir / "requirement.json", cfg=cfg, out_dir=out, mode="static")
            r2 = formalize(req_dir / "requirement.json", cfg=cfg, out_dir=out, mode="static")
            self.assertEqual(r1.certificate["root_hash"], r2.certificate["root_hash"])

    def test_lint_only_is_unvalidated(self):
        with tempfile.TemporaryDirectory() as tmp:
            req_dir = Path(tmp) / "req"
            req_dir.mkdir()
            req = storyboard_requirement()
            req["samples"] = {}
            (req_dir / "requirement.json").write_text(
                json.dumps(req, ensure_ascii=False), encoding="utf-8")
            result = formalize(req_dir / "requirement.json", cfg=load_config(),
                               out_dir=Path(tmp) / "out", mode="static",
                               validate=False, mutation=False)
            self.assertEqual(result.certificate["verdict"], "unvalidated")
            self.assertFalse(result.valid)

    def test_weak_any_of_branch_is_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            req = {"requirement_id": "weak.v1", "title": "weak", "task": {"task_id": "weak"},
                   "clauses": [{"id": "C1", "text": "必须包含 DONE", "kind": "answer",
                                "severity": "error",
                                "check": {"type": "any_of", "rules": [
                                    {"type": "final_answer_contains", "pattern": " "},
                                    {"type": "final_answer_contains", "pattern": "DONE"}]}}],
                   "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}}
            (d / "requirement.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            write_jsonl(d / "good.jsonl", [{"trace_id": "g", "task_id": "weak",
                                            "final": {"answer": "DONE"}}])
            write_jsonl(d / "bad.jsonl", [{"trace_id": "b", "task_id": "weak",
                                           "final": {"answer": "失败 了"}}])
            result = formalize(d / "requirement.json", cfg=load_config(),
                               out_dir=d / "out", mode="static")
            self.assertFalse(result.valid)
            self.assertIn("weak_predicate", [f["code"] for f in result.certificate["lint"]["errors"]])

    def test_unknown_schema_keyword_is_invalid(self):
        req = storyboard_requirement()
        req["clauses"] = [{"id": "S1", "text": "时长 30", "kind": "artifact",
                           "check": {"type": "json_schema", "path": "out/a.json",
                                     "schema": {"type": "integer", "multipleOf": 5}}}]
        spec = compile_requirement(req, source="inline")
        self.assertFalse(spec.valid)
        self.assertTrue(any("multipleOf" in f["message"] for f in spec.lint_errors()))

    def test_json_schema_const_enforced_and_mutated(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "artifacts" / "out").mkdir(parents=True)
            artifact = d / "artifacts" / "out" / "duration.json"
            artifact.write_text(json.dumps({"duration": 30}), encoding="utf-8")
            cfg = load_config(overrides={"artifacts_root": str(d / "artifacts")})
            tr = parse_trace({"trace_id": "t", "task_id": "poc",
                              "final": {"answer": "", "artifacts": ["out/duration.json"]}})
            rules = [{"id": "dur", "type": "json_schema", "path": "out/duration.json",
                      "schema": {"type": "object", "required": ["duration"],
                                 "properties": {"duration": {"type": "integer", "const": 30}}}}]
            self.assertTrue(run_rules(rules, tr, {}, cfg)[0].passed)
            artifact.write_text(json.dumps({"duration": 15}), encoding="utf-8")
            self.assertFalse(run_rules(rules, tr, {}, cfg)[0].passed)

    def test_config_exported_hashed_and_attribution_warned(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            req = {"requirement_id": "cfg.v1", "title": "cfg", "task": {"task_id": "cfg"},
                   "clauses": [{"id": "C1", "text": "答案包含 OK", "kind": "answer",
                                "severity": "error",
                                "check": {"type": "final_answer_contains", "pattern": "OK"}}],
                   "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}}
            (d / "requirement.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            tool = {"role": "assistant", "content": "",
                    "tool_calls": [{"name": "write_file", "arguments": {}}]}
            write_jsonl(d / "good.jsonl", [{"trace_id": "g", "task_id": "cfg",
                                            "messages": [tool], "final": {"answer": "OK"}}])
            write_jsonl(d / "bad.jsonl", [{"trace_id": "b", "task_id": "cfg",
                                           "messages": [], "final": {"answer": "OK"}}])
            cfg = load_config(overrides={"trace": {"required_tool_calls": ["write_file"]}})
            result = formalize(d / "requirement.json", cfg=cfg, out_dir=d / "out", mode="static")
            self.assertTrue(result.valid, result.certificate.get("issues"))
            exported = json.loads((d / "out" / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(exported["trace"]["required_tool_calls"], ["write_file"])
            self.assertTrue(result.certificate["evaluation_config_hash"])
            self.assertEqual(len(result.validation["config_only_rejections"]), 1)
            self.assertTrue(any("仅被 config 级门禁拒绝" in w
                                for w in result.certificate["sample_warnings"]))

    def test_invalid_spec_task_refused_by_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            req = {"requirement_id": "bad.v1", "title": "bad", "task": {"task_id": "bad"},
                   "clauses": [{"id": "C1", "text": "答案包含 OK", "kind": "answer",
                                "severity": "error",
                                "check": {"type": "final_answer_contains", "pattern": "OK"}}],
                   "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}}
            (d / "requirement.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            answer_ok = {"trace_id": "x", "task_id": "bad", "final": {"answer": "OK"}}
            write_jsonl(d / "good.jsonl", [answer_ok])
            write_jsonl(d / "bad.jsonl", [answer_ok])  # 坏样本其实能通过 -> false accept
            result = formalize(d / "requirement.json", cfg=load_config(),
                               out_dir=d / "out", mode="static")
            self.assertFalse(result.valid)
            args = [sys.executable, "-m", "lean_eval", "run",
                    "--tasks", result.paths["task"],
                    "--traces", result.paths["good_traces"],
                    "--config", result.paths["config"], "--quiet"]
            proc = subprocess.run(args, cwd=str(REPO), capture_output=True, text=True, timeout=180)
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertIn("拒绝执行", proc.stderr)
            args2 = args + ["--allow-unvalidated-spec"]
            proc2 = subprocess.run(args2, cwd=str(REPO), capture_output=True, text=True, timeout=180)
            self.assertEqual(proc2.returncode, 0, proc2.stderr + proc2.stdout)

    def test_file_absent_mutation_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "artifacts").mkdir()
            req = {"requirement_id": "fa.v1", "title": "fa", "task": {"task_id": "fa"},
                   "clauses": [{"id": "C1", "text": "不得出现 forbidden.txt", "kind": "artifact",
                                "severity": "error",
                                "check": {"type": "file_absent", "path": "out/forbidden.txt"}}],
                   "samples": {}}
            spec = compile_requirement(req, source="inline")
            tr = parse_trace({"trace_id": "g", "task_id": "fa", "final": {"answer": ""}})
            cfg = load_config(overrides={"artifacts_root": str(d / "artifacts")})
            mutants, _sandbox = generate_mutants(spec, [tr], cfg, d / "work")
            self.assertEqual(len(mutants), 1)
            tr2 = parse_trace(mutants[0].trace_raw, fallback_id=mutants[0].mutant_id)
            cfg2 = load_config(overrides={"artifacts_root": mutants[0].artifacts_root})
            ev = evaluate_task(spec.task, tr2, cfg2, "static")
            self.assertFalse(ev.verified)
            self.assertIn("rule.C1", [g.check_id for g in ev.gates if not g.passed])

    def test_not_combinator_is_uncovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            req = {"requirement_id": "not.v1", "title": "not", "task": {"task_id": "not"},
                   "clauses": [{"id": "C1", "text": "必须使用 delete_file", "kind": "process",
                                "severity": "error",
                                "check": {"type": "not", "rules": [
                                    {"type": "forbidden_tools", "names": ["delete_file"]}]}}],
                   "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}}
            (d / "requirement.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            delete_call = {"role": "assistant", "content": "",
                           "tool_calls": [{"name": "delete_file", "arguments": {}}]}
            write_jsonl(d / "good.jsonl", [{"trace_id": "g", "task_id": "not",
                                            "messages": [delete_call], "final": {"answer": ""}}])
            write_jsonl(d / "bad.jsonl", [{"trace_id": "b", "task_id": "not",
                                           "messages": [], "final": {"answer": ""}}])
            result = formalize(d / "requirement.json", cfg=load_config(),
                               out_dir=d / "out", mode="static")
            self.assertFalse(result.valid)
            self.assertIn("C1", result.mutation["uncovered_error_clauses"])
            result2 = formalize(d / "requirement.json", cfg=load_config(),
                                out_dir=d / "out2", mode="static", allow_uncovered=True)
            self.assertTrue(result2.valid, result2.certificate.get("issues"))

    def test_certificate_stable_across_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            roots = []
            for name in ("a", "b"):
                d = root / name
                (d / "req").mkdir(parents=True)
                src = REPO / "examples" / "requirements" / "storyboard"
                (d / "req" / "requirement.json").write_text(
                    (src / "requirement.json").read_text(encoding="utf-8"), encoding="utf-8")
                (d / "req" / "good.jsonl").write_text(
                    (src / "good.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
                (d / "req" / "bad.jsonl").write_text(
                    (src / "bad.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
                cfg = load_config(overrides={"artifacts_root": "examples/artifacts"})
                result = formalize(d / "req" / "requirement.json", cfg=cfg,
                                   out_dir=d / "out", mode="static")
                roots.append(result.certificate["root_hash"])
            self.assertEqual(roots[0], roots[1])

    def test_vague_requirement_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            req_dir = Path(tmp) / "req"
            req_dir.mkdir()
            payload = {
                "requirement_id": "vague.v1", "title": "vague",
                "task": {"task_id": "vague"},
                "clauses": [
                    {"id": "V1", "text": "尽量清晰美观", "kind": "quality", "severity": "error"},
                    {"id": "V2", "text": "速度要快", "kind": "process", "severity": "error"},
                ],
                "samples": {},
            }
            (req_dir / "requirement.json").write_text(json.dumps(payload, ensure_ascii=False),
                                                       encoding="utf-8")
            result = formalize(req_dir / "requirement.json", cfg=load_config(),
                               out_dir=Path(tmp) / "out", mode="static",
                               validate=False, mutation=False)
            self.assertFalse(result.valid)
            self.assertTrue(result.certificate["lint"]["errors"])
            self.assertEqual(result.certificate["verdict"], "invalid")

    def test_lean_formalize_with_fake_lean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = root / "lean"
            fake.write_text(FAKE_LEAN, encoding="utf-8")
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            req_dir = root / "req"
            req_dir.mkdir()
            req = {
                "requirement_id": "lean.test.v1", "title": "lean test",
                "task": {"task_id": "demo_add_comm"},
                "lean_contract": {
                    "theorem_name": "demo_thm",
                    "statement": "theorem demo_thm (a b : Nat) : a + b = b + a",
                    "imports": ["Init"],
                },
                "clauses": [
                    {"id": "P1", "text": "statement 一致", "kind": "proof",
                     "check": {"type": "statement_equals"}},
                    {"id": "P2", "text": "不得 sorry", "kind": "proof",
                     "check": {"type": "no_sorry"}},
                    {"id": "P3", "text": "公理白名单", "kind": "proof",
                     "check": {"type": "axioms_subset"}},
                    {"id": "P4", "text": "可编译", "kind": "proof",
                     "check": {"type": "lean_compiles"}},
                ],
                "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]},
            }
            (req_dir / "requirement.json").write_text(json.dumps(req, ensure_ascii=False),
                                                       encoding="utf-8")
            good_proof = "theorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b"
            bad_proof = "theorem demo_thm (a b : Nat) : a + b = b + a := by sorry"
            write_jsonl(req_dir / "good.jsonl", [{"trace_id": "g", "task_id": "demo_add_comm",
                                                  "final": {"proof": good_proof}}])
            write_jsonl(req_dir / "bad.jsonl", [{"trace_id": "b", "task_id": "demo_add_comm",
                                                 "final": {"proof": bad_proof}}])
            cfg = load_config(overrides={"lean": {"bin": str(fake), "timeout_sec": 20}})
            result = formalize(req_dir / "requirement.json", cfg=cfg,
                               out_dir=root / "out", mode="lean")
            self.assertTrue(result.valid, result.certificate.get("issues"))
            self.assertEqual(result.mutation.get("kill_rate"), 1.0)
            self.assertEqual(result.mutation.get("n_mutants"), 4)
            self.assertFalse(result.validation["false_accepts"])
            self.assertFalse(result.validation["false_rejects"])


class FormalizeCliTest(unittest.TestCase):
    def _run(self, args: list[str], cwd: Path = REPO):
        return subprocess.run([sys.executable, "-m", "lean_eval"] + args,
                              cwd=str(cwd), capture_output=True, text=True, timeout=300)

    def test_cli_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run(["formalize", "--requirements", "examples/requirements/storyboard/requirement.json",
                              "--config", "examples/configs/business.json",
                              "--out", str(Path(tmp) / "sb")])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertIn("VALID", proc.stdout)
            self.assertTrue((Path(tmp) / "sb" / "spec_certificate.json").is_file())

    def test_cli_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run(["formalize", "--requirements", "examples/requirements/vague_demo/requirement.md",
                              "--out", str(Path(tmp) / "vague"), "--no-validate", "--no-mutation"])
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertIn("INVALID", proc.stdout)
