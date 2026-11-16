"""端到端测试：评分、聚合、报告、CLI。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lean_eval.config import load_config
from lean_eval.report import (
    build_report,
    console_summary,
    render_dashboard_html,
    render_summary_md,
    write_reports,
)
from lean_eval.score import aggregate, evaluate_task, pass_at_k
from lean_eval.trace import parse_trace

REPO = Path(__file__).resolve().parents[1]
GOOD = "theorem demo_thm (a b : Nat) : a + b = b + a := Nat.add_comm a b"
TASK = {"task_id": "demo", "kind": "lean", "tags": ["easy"],
        "lean": {"theorem_name": "demo_thm",
                 "statement": "theorem demo_thm (a b : Nat) : a + b = b + a"}}


def trace_for(proof, trace_id="t1"):
    return parse_trace({"trace_id": trace_id, "task_id": "demo",
                        "usage": {"steps": 4, "prompt_tokens": 500, "completion_tokens": 100},
                        "messages": [], "final": {"proof": proof}})


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_pass_at_k(self):
        self.assertEqual(pass_at_k(1, 1, 1), 1.0)
        self.assertEqual(pass_at_k(2, 1, 1), 0.5)
        self.assertEqual(pass_at_k(3, 2, 2), 1.0)
        self.assertAlmostEqual(pass_at_k(4, 2, 2), 5.0 / 6.0, places=6)
        self.assertEqual(pass_at_k(0, 0, 1), 0.0)

    def test_static_eval_good_and_bad(self):
        good = evaluate_task(TASK, trace_for(GOOD), self.cfg, "static")
        self.assertTrue(good.verified)
        self.assertEqual(good.trust, "static")
        self.assertGreaterEqual(good.score, 90)

        bad = evaluate_task(TASK, trace_for("theorem demo_thm (a b : Nat) : a + b = b + a := by sorry",
                                            "t2"), self.cfg, "static")
        self.assertFalse(bad.verified)
        self.assertIn("forbidden.sorry", [g.check_id for g in bad.gates if not g.passed])
        self.assertTrue(bad.suggestions)

    def test_rule_task(self):
        task = {"task_id": "biz", "kind": "trace_rules", "tags": [],
                "rules": [{"id": "answer", "type": "final_answer_contains", "pattern": "DONE"}]}
        tr = parse_trace({"trace_id": "b1", "task_id": "biz", "messages": [],
                          "final": {"answer": "DONE"}})
        ev = evaluate_task(task, tr, self.cfg, "static")
        self.assertTrue(ev.verified)
        self.assertEqual(ev.trust, "static")

    def test_aggregate(self):
        tasks = [dict(TASK), dict(TASK, task_id="demo2")]
        evals = [
            evaluate_task(tasks[0], trace_for(GOOD, "t1"), self.cfg, "static"),
            evaluate_task(tasks[0], trace_for(GOOD, "t2"), self.cfg, "static"),
            evaluate_task(tasks[1], trace_for("theorem demo_thm (a b : Nat) : a + b = b + a := by sorry", "t3"),
                          self.cfg, "static"),
        ]
        summary = aggregate(tasks, evals, self.cfg, "static", {"available": False}, skipped_traces=0)
        self.assertEqual(summary["tasks_total"], 2)
        self.assertEqual(summary["tasks_solved"], 1)
        self.assertEqual(summary["verified_rate"], 0.5)
        self.assertEqual(summary["coverage"], 1.0)
        self.assertEqual(summary["pass_at_1"], 0.5)
        self.assertTrue(summary["notes"])


class ReportTest(unittest.TestCase):
    def _build(self):
        cfg = load_config()
        tasks = [dict(TASK)]
        evals = [evaluate_task(tasks[0], trace_for(GOOD), cfg, "static")]
        summary = aggregate(tasks, evals, cfg, "static", {"available": False})
        run_meta = {"run_id": "test-run", "started_at": "2026-11-16T10:00:00+0800",
                    "finished_at": "2026-11-16T10:00:05+0800", "mode": "static",
                    "profile": "default", "harness_version": "0.1.0",
                    "lean": {"lean_version": "Lean (fake)"}}
        return build_report(run_meta, tasks, evals, summary, cfg, "static"), cfg

    def test_report_rendering(self):
        report, cfg = self._build()
        md = render_summary_md(report)
        self.assertIn("类 Lean 形式化验证评估报告", md)
        self.assertIn("demo", md)
        html = render_dashboard_html(report)
        self.assertIn("评估看板", html)
        self.assertIn("demo", html)
        self.assertIn(report["certificate"]["root_hash"], html)

    def test_certificate_binds_candidate(self):
        cfg = load_config()
        tasks = [dict(TASK)]
        good = evaluate_task(tasks[0], trace_for(GOOD), cfg, "static")
        alt = evaluate_task(tasks[0], trace_for(
            "theorem demo_thm (a b : Nat) : a + b = b + a := by omega"), cfg, "static")
        summary = aggregate(tasks, [good], cfg, "static", {"available": False})
        summary2 = aggregate(tasks, [alt], cfg, "static", {"available": False})
        report = build_report({"run_id": "x"}, tasks, [good], summary, cfg, "static")
        report2 = build_report({"run_id": "x"}, tasks, [alt], summary2, cfg, "static")
        self.assertNotEqual(report["certificate"]["root_hash"], report2["certificate"]["root_hash"])

    def test_write_reports_and_deterministic_certificate(self):
        report, cfg = self._build()
        report2, _ = self._build()
        self.assertEqual(report["certificate"]["root_hash"], report2["certificate"]["root_hash"])
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_reports(tmp, report, cfg)
            for key in ("report", "certificate", "summary", "dashboard"):
                self.assertTrue(Path(paths[key]).is_file(), key)
            cert = json.loads(Path(paths["certificate"]).read_text(encoding="utf-8"))
            self.assertEqual(cert["root_hash"], report["certificate"]["root_hash"])
        self.assertIn("评估结论", console_summary(report))


class CliTest(unittest.TestCase):
    def _run(self, args, cwd=REPO):
        return subprocess.run([sys.executable, "-m", "lean_eval"] + args,
                              cwd=str(cwd), capture_output=True, text=True, timeout=180)

    def test_doctor(self):
        proc = self._run(["doctor", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("lean", data)
        self.assertIn("mode", data)

    def test_run_static_no_report(self):
        proc = self._run(["run", "--tasks", "examples/tasks/lean_tasks.jsonl",
                          "--traces", "examples/traces/lean", "--mode", "static",
                          "--no-report", "--quiet"])
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("通过率 100.0%", proc.stdout)

    def test_run_business(self):
        proc = self._run(["run", "--tasks", "examples/tasks/business_tasks.jsonl",
                          "--traces", "examples/traces/business", "--mode", "static",
                          "--config", "examples/configs/business.json", "--no-report", "--quiet"])
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("通过率 100.0%", proc.stdout)

    def test_init_and_run(self):
        """init 生成的工程按文档方式从仓库根目录执行（不需要 PYTHONPATH hack）。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            proc = self._run(["init", "--dir", str(target)])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((target / "tasks.jsonl").is_file())
            proc2 = self._run(["run", "--tasks", str(target / "tasks.jsonl"),
                               "--traces", str(target / "traces"),
                               "--config", str(target / "config.json"), "--mode", "static",
                               "--out", str(target / "reports"), "--quiet"])
            self.assertEqual(proc2.returncode, 0, proc2.stderr + proc2.stdout)
            self.assertTrue((target / "reports" / "summary.md").is_file())

    def test_check_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "Sol.lean"
            f.write_text(GOOD + "\n", encoding="utf-8")
            proc = self._run(["check", "--file", str(f), "--mode", "static", "--json"])
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            data = json.loads(proc.stdout)
            self.assertTrue(data["verified"])
