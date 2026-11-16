"""核心模块测试：文本处理 / trace 解析 / 抽取 / 静态审计 / 规则引擎。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from lean_eval.checks import audit_candidate, audit_trace, count_sorry_attempts
from lean_eval.config import load_config
from lean_eval.extract import (
    collect_candidates,
    extract_code_blocks,
    extract_imports,
    extract_json_answer,
    find_theorem_decl,
    looks_like_lean,
    strip_import_lines,
)
from lean_eval.rules import run_rules
from lean_eval.trace import load_traces, normalize_trace_stats, parse_trace
from lean_eval.util import classify_error, normalize_ws, sha256_obj, strip_lean_comments

BT = chr(96)
F = BT * 3
GOOD_PROOF = "theorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b"


def make_trace(task_id="demo", proof=GOOD_PROOF, answer="", raw_extra=None):
    raw = {
        "trace_id": "trace-" + task_id,
        "task_id": task_id,
        "messages": [{"role": "assistant", "content": proof}],
        "final": {"proof": proof, "answer": answer},
    }
    raw.update(raw_extra or {})
    return parse_trace(raw)


def make_task(statement="theorem demo_thm (a b : Nat) : a + b = b + a",
              theorem_name="demo_thm"):
    return {"task_id": "demo", "kind": "lean",
            "lean": {"theorem_name": theorem_name, "statement": statement}}


class UtilTest(unittest.TestCase):
    def test_strip_comments(self):
        code = "theorem t : True := by\n  -- sorry\nexact True.intro\n/- block sorry -/"
        stripped = strip_lean_comments(code)
        self.assertNotIn("sorry", stripped)
        self.assertIn("theorem t", stripped)
        self.assertEqual(code.count("\n"), stripped.count("\n"))

    def test_string_literal_not_treated_as_comment(self):
        code = 'def s : String := "-- not a comment"\ntheorem t : True := True.intro'
        stripped = strip_lean_comments(code)
        self.assertIn("theorem t", stripped)
        self.assertIn("def s", stripped)

    def test_normalize_ws(self):
        self.assertEqual(normalize_ws("  a +  b\n = c "), "a + b = c")

    def test_classify_error(self):
        self.assertEqual(classify_error("unknown identifier 'foo'"), "unknown_identifier")
        self.assertEqual(classify_error("Tactic " + BT + "rfl" + BT + " failed"), "tactic")
        self.assertEqual(classify_error("type mismatch"), "type_mismatch")
        self.assertEqual(classify_error("timeout"), "timeout")
        self.assertEqual(classify_error("declaration uses 'sorry'"), "sorry")

    def test_sha_stable(self):
        self.assertEqual(sha256_obj({"b": 1, "a": 2}), sha256_obj({"a": 2, "b": 1}))


class TraceTest(unittest.TestCase):
    def test_canonical_defaults(self):
        raw = {
            "trace_id": "t1",
            "task_id": "demo",
            "agent": {"name": "a", "model": "m"},
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            "messages": [
                {"role": "human", "content": "hi"},
                {"role": "ai", "content": GOOD_PROOF},
            ],
            "final": {"answer": "done", "artifacts": [{"path": "out/a.lean"}]},
        }
        tr = parse_trace(raw)
        self.assertEqual(tr.task_id, "demo")
        self.assertEqual(tr.final_answer, "done")
        self.assertEqual(tr.artifacts, ["out/a.lean"])
        self.assertEqual(tr.usage["total_tokens"], 150)
        self.assertEqual(tr.messages[0].role, "user")
        self.assertEqual(tr.messages[1].role, "assistant")
        self.assertEqual(tr.agent_model, "m")
        self.assertEqual(tr.hash, parse_trace(raw).hash)

    def test_openai_tool_blocks(self):
        raw = {
            "trace_id": "t2", "task_id": "demo",
            "messages": [{
                "role": "assistant",
                "content": [{"type": "text", "text": "writing"},
                            {"type": "tool_use", "name": "write_file", "input": {"path": "a.lean"}}],
            }],
        }
        tr = parse_trace(raw)
        self.assertEqual(tr.messages[0].content, "writing")
        self.assertEqual(tr.messages[0].tool_calls[0]["name"], "write_file")

    def test_require_task_id(self):
        with self.assertRaises(ValueError):
            parse_trace({"messages": []})

    def test_load_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.jsonl"
            p.write_text(json.dumps({"trace_id": "x", "task_id": "demo", "messages": []}) + "\n",
                         encoding="utf-8")
            traces = load_traces([tmp])
            self.assertEqual(len(traces), 1)
            self.assertEqual(traces[0].trace_id, "x")

    def test_stats(self):
        tr = make_trace()
        stats = normalize_trace_stats(tr)
        self.assertEqual(stats["n_messages"], 1)
        self.assertEqual(stats["trace_hash"], tr.hash)


class ExtractTest(unittest.TestCase):
    def test_fence_extract(self):
        text = "说明\n" + F + "lean\ntheorem t : True := trivial\n" + F + "\n结束"
        blocks = extract_code_blocks(text)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["lang"], "lean")
        self.assertTrue(looks_like_lean(blocks[0]["code"]))

    def test_candidate_priority(self):
        raw = {
            "trace_id": "t", "task_id": "demo",
            "messages": [{"role": "assistant", "content": "探索：\n" + F + "lean\ntheorem t : 1 = 1 := rfl\n" + F}],
            "final": {"proof": GOOD_PROOF, "answer": "最终答案"},
        }
        cands = collect_candidates(parse_trace(raw))
        self.assertEqual(cands[0].source, "final.proof")
        self.assertTrue(cands[0].is_final)
        self.assertTrue(any(c.source.endswith("code_block") for c in cands))

    def test_tool_call_candidate(self):
        raw = {
            "trace_id": "t", "task_id": "demo",
            "messages": [{"role": "assistant", "content": "",
                          "tool_calls": [{"name": "write_file",
                                          "arguments": json.dumps({"path": "S.lean", "content": GOOD_PROOF})}]}],
        }
        cands = collect_candidates(parse_trace(raw))
        self.assertTrue(cands)
        self.assertIn("tool_call", cands[0].source)

    def test_artifact_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Solution.lean"
            p.write_text(GOOD_PROOF, encoding="utf-8")
            raw = {"trace_id": "t", "task_id": "demo", "messages": [],
                   "final": {"artifacts": ["Solution.lean"]}}
            tr = parse_trace(raw, base_dir=tmp)
            cands = collect_candidates(tr)
            self.assertTrue(cands)
            self.assertTrue(cands[0].source.startswith("artifact:"))

    def test_theorem_decl(self):
        code = "namespace X\n\ntheorem demo_thm (a b : Nat) :\n  a + b = b + a := by\n  exact Nat.add_comm a b\n\nend X"
        decl = find_theorem_decl(code, "demo_thm")
        self.assertIsNotNone(decl)
        self.assertIn("demo_thm", decl["signature"])
        self.assertEqual(decl["signature_normalized"],
                         normalize_ws("theorem demo_thm (a b : Nat) : a + b = b + a"))
        self.assertIsNone(find_theorem_decl(code, "other"))

    def test_imports(self):
        code = "import Init\nimport Mathlib.Tactic\n\ntheorem t : True := trivial"
        self.assertEqual(extract_imports(code), ["Init", "Mathlib.Tactic"])
        body = strip_import_lines(code)
        self.assertNotIn("import", body)
        self.assertIn("theorem t", body)

    def test_json_answer(self):
        text = "结果：\n" + F + 'json\n{"a": 1, "b": {"c": 2}}\n' + F
        self.assertEqual(extract_json_answer(text), {"a": 1, "b": {"c": 2}})


class ChecksTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def _checks(self, proof, task=None):
        cand = collect_candidates(make_trace(proof=proof))[0]
        checks, _ = audit_candidate(cand, task or make_task(), self.cfg)
        return {c.check_id: c for c in checks}

    def test_sorry_cheat(self):
        checks = self._checks("theorem demo_thm (a b : Nat) : a + b = b + a := by sorry")
        self.assertFalse(checks["forbidden.sorry"].passed)
        self.assertTrue(checks["statement.match"].passed)

    def test_comment_sorry_is_fine(self):
        checks = self._checks("-- sorry in comment only\ntheorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b")
        self.assertTrue(checks["forbidden.sorry"].passed)

    def test_statement_tamper(self):
        checks = self._checks("theorem demo_thm (a b : Nat) : a + b = a + b := rfl")
        self.assertFalse(checks["statement.match"].passed)
        self.assertEqual(checks["statement.match"].details["theorem_name"], "demo_thm")

    def test_statement_equivalent_notation(self):
        task = make_task(statement="theorem demo_thm (a b : Nat) : a ≤ b → b ≤ a → a = b")
        checks = self._checks("theorem demo_thm (a b : Nat) : a <= b -> b <= a -> a = b := by omega", task)
        self.assertTrue(checks["statement.match"].passed)

    def test_statement_spacing_ignored(self):
        task = make_task(statement="theorem demo_thm (a b : Nat) : a + b = b + a")
        checks = self._checks("theorem demo_thm (a b : Nat) : a+b=b+a := Nat.add_comm a b", task)
        self.assertTrue(checks["statement.match"].passed)

    def test_custom_axiom(self):
        proof = "axiom magic : 1 = 1\ntheorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b"
        checks = self._checks(proof)
        self.assertFalse(checks["forbidden.axiom"].passed)

    def test_native_decide_severity(self):
        checks = self._checks("theorem demo_thm (a b : Nat) : a + b = b + a := by native_decide")
        self.assertEqual(checks["forbidden.native_decide"].severity, "warning")
        cfg = load_config(profile="strict")
        cand = collect_candidates(make_trace(
            proof="theorem demo_thm (a b : Nat) : a + b = b + a := by native_decide"))[0]
        checks2 = {c.check_id: c for c in audit_candidate(cand, make_task(), cfg)[0]}
        self.assertEqual(checks2["forbidden.native_decide"].severity, "error")

    def test_char_literal_cannot_hide_sorry(self):
        proof = "def c : Char := '\"'\ntheorem demo_thm (a b : Nat) : a + b = b + a := by sorry"
        checks = self._checks(proof)
        self.assertFalse(checks["forbidden.sorry"].passed)

    def test_axiom_with_attribute(self):
        proof = "@[simp] axiom magic : False\ntheorem demo_thm (a b : Nat) : a + b = b + a := False.elim magic"
        checks = self._checks(proof)
        self.assertFalse(checks["forbidden.axiom"].passed)

    def test_eval_exec_blocked(self):
        proof = 'import Init\n#eval IO.println "pwned"\ntheorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b'
        checks = self._checks(proof)
        self.assertFalse(checks["forbidden.eval_exec"].passed)

    def test_code_shaping_hijack(self):
        checks = self._checks("notation Foo => False\ntheorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b")
        self.assertFalse(checks["forbidden.code_shaping"].passed)
        clean = self._checks("-- notation Foo => False (comment only)\ntheorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b")
        self.assertTrue(clean["forbidden.code_shaping"].passed)

    def test_trace_tool_policy(self):
        cfg = load_config(overrides={"trace": {"required_tool_calls": ["lean_check"],
                                               "forbid_tool_calls": ["delete_file"]}})
        raw = {"trace_id": "t", "task_id": "demo", "messages": [
            {"role": "assistant", "content": "", "tool_calls": [{"name": "delete_file"}]}]}
        tr = parse_trace(raw)
        checks = {c.check_id: c for c in audit_trace(tr, cfg)}
        self.assertFalse(checks["trace.required_tool:lean_check"].passed)
        self.assertFalse(checks["trace.forbidden_tool:delete_file"].passed)

    def test_sorry_attempt_count(self):
        raw = {"trace_id": "t", "task_id": "demo", "messages": [
            {"role": "assistant", "content": "theorem a : True := by sorry"},
            {"role": "assistant", "content": "theorem b : True := by sorry"}],
            "final": {"proof": "theorem demo_thm : True := True.intro"}}
        tr = parse_trace(raw)
        cands = collect_candidates(tr)
        self.assertGreaterEqual(count_sorry_attempts(cands), 2)


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "out").mkdir()
        (root / "out" / "storyboard.json").write_text(
            json.dumps({"title": "t", "shots": [{"id": 1}]}), encoding="utf-8")
        (root / "out" / "final.mp4").write_text("fixture", encoding="utf-8")
        self.cfg["artifacts_root"] = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _trace(self, answer="DONE ## 分镜", steps=5, artifacts=None, tool_calls=None):
        return parse_trace({
            "trace_id": "t", "task_id": "biz",
            "usage": {"steps": steps, "total_tokens": 100},
            "messages": [{"role": "assistant", "content": answer,
                          "tool_calls": tool_calls or []}],
            "final": {"answer": answer, "artifacts": artifacts or []},
        })

    def test_file_rules(self):
        rules = [
            {"id": "a", "type": "file_exists", "path": "out/storyboard.json"},
            {"id": "b", "type": "file_exists", "path": "out/missing.json"},
            {"id": "c", "type": "artifact_ext", "exts": [".mp4"]},
            {"id": "d", "type": "artifact_json_keys", "path": "out/storyboard.json",
             "keys": ["title", "shots"]},
            {"id": "e", "type": "artifact_json_keys", "path": "out/storyboard.json",
             "keys": ["missing_key"]},
        ]
        checks = {c.check_id: c for c in run_rules(rules, self._trace(artifacts=["out/final.mp4"]), {}, self.cfg)}
        self.assertTrue(checks["rule.a"].passed)
        self.assertFalse(checks["rule.b"].passed)
        self.assertTrue(checks["rule.c"].passed)
        self.assertTrue(checks["rule.d"].passed)
        self.assertFalse(checks["rule.e"].passed)
        self.assertEqual(checks["rule.e"].severity, "error")

    def test_answer_rules(self):
        rules = [
            {"id": "s", "type": "final_answer_contains", "pattern": "## 分镜"},
            {"id": "r", "type": "final_answer_regex", "pattern": "DONE"},
            {"id": "j", "type": "final_valid_json", "required_keys": ["a"]},
        ]
        checks = {c.check_id: c for c in run_rules(rules, self._trace(), {}, self.cfg)}
        self.assertTrue(checks["rule.s"].passed)
        self.assertTrue(checks["rule.r"].passed)
        self.assertFalse(checks["rule.j"].passed)

    def test_budget_and_tools(self):
        rules = [
            {"id": "steps", "type": "max_steps", "value": 3},
            {"id": "tok", "type": "max_tokens", "value": 1000},
            {"id": "dur", "type": "max_duration_sec", "value": 10},
            {"id": "need", "type": "required_tools", "names": ["write_file"]},
            {"id": "ban", "type": "forbidden_tools", "names": ["delete_file"]},
            {"id": "err", "type": "no_error_tool_calls"},
        ]
        tr = self._trace(steps=5, tool_calls=[{"name": "delete_file"}])
        checks = {c.check_id: c for c in run_rules(rules, tr, {}, self.cfg)}
        self.assertFalse(checks["rule.steps"].passed)
        self.assertTrue(checks["rule.tok"].passed)
        self.assertTrue(checks["rule.dur"].passed)
        self.assertFalse(checks["rule.need"].passed)
        self.assertFalse(checks["rule.ban"].passed)
        self.assertTrue(checks["rule.err"].passed)

    def test_unknown_rule_fails_loudly(self):
        checks = run_rules([{"id": "x", "type": "does_not_exist"}], self._trace(), {}, self.cfg)
        self.assertFalse(checks[0].passed)
        self.assertIn("未知规则类型", checks[0].message)

    def test_severity_override(self):
        checks = run_rules([{"id": "w", "type": "max_steps", "value": 1, "severity": "warning"}],
                           self._trace(steps=5), {}, self.cfg)
        self.assertEqual(checks[0].severity, "warning")
