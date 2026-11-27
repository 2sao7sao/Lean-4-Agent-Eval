"""业务组合拆解 / 路线图生成测试。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lean_eval.business import (
    analyze_portfolio,
    build_requirement,
    validate_portfolio,
    write_roadmaps,
)
from lean_eval.requirements import compile_requirement

REPO = Path(__file__).resolve().parents[1]


def minimal_portfolio(lean_file: str | None = None) -> dict:
    portfolio = {
        "portfolio_id": "test.portfolio.v1",
        "title": "test",
        "as_of": "2026-11-27",
        "tiers": {"T1": "rules", "T2": "exec", "T3": "lean", "T4": "human"},
        "businesses": [{
            "id": "biz.test",
            "name": "测试业务",
            "owner": "test",
            "summary": "测试",
            "evidence": ["unit test"],
            "deliverables": ["out/a.json"],
            "capabilities": [{"id": "cap.one", "name": "能力", "tasks": ["task_one"]}],
            "tasks": [{
                "id": "task_one",
                "name": "任务一",
                "tier": "T1",
                "priority": "P0",
                "status": "ready",
                "deliverable": "out/a.json",
                "note": "说明",
                "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]},
                "clauses": [{
                    "id": "C1", "text": "必须产出 a.json", "kind": "artifact",
                    "severity": "error",
                    "check": {"type": "file_exists", "path": "out/a.json"},
                    "evidence": {"artifact": "out/a.json"},
                }],
            }],
            "invariants": [],
            "roadmap": [{"phase": "P0", "window": "W1", "goal": "g", "outputs": ["o"], "exit": "e"}],
        }],
        "lean_projects": [],
        "global_roadmap": [],
    }
    if lean_file:
        portfolio["lean_projects"] = [{
            "id": "lean.test", "name": "测试 Lean", "file": lean_file,
            "business": "biz.test", "priority": "P0", "status": "skeleton",
            "theorems": ["t1"], "why": "test", "next": "prove",
        }]
    return portfolio


class BusinessPortfolioTest(unittest.TestCase):
    def test_valid_and_generate(self):
        portfolio = minimal_portfolio()
        errors, _warnings = validate_portfolio(portfolio, root=REPO)
        self.assertEqual(errors, [])
        analysis = analyze_portfolio(portfolio)
        self.assertEqual(analysis["businesses"], 1)
        self.assertEqual(analysis["tasks_total"], 1)
        self.assertGreater(analysis["readiness"], 0)
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_roadmaps(portfolio, Path(tmp))
            self.assertTrue(Path(paths["portfolio"]).is_file())
            self.assertTrue((Path(tmp) / "biz.test.md").is_file())
            self.assertTrue((Path(tmp) / "requirements" / "biz.test.task_one.json").is_file())
            req = json.loads((Path(tmp) / "requirements" / "biz.test.task_one.json").read_text(encoding="utf-8"))
            self.assertEqual(req["samples"]["good_traces"], ["good.jsonl"])
            spec = compile_requirement(req, source="generated")
            self.assertTrue(spec.valid, spec.lint_errors())

    def test_invalid_cases(self):
        portfolio = minimal_portfolio()
        portfolio["businesses"][0]["tasks"][0]["tier"] = "T9"
        portfolio["businesses"][0]["tasks"][0]["clauses"] = []
        errors, _ = validate_portfolio(portfolio, root=REPO)
        self.assertTrue(any("tier" in e for e in errors))
        self.assertTrue(any("clauses" in e for e in errors))

        portfolio2 = minimal_portfolio()
        portfolio2["businesses"][0]["tasks"][0]["clauses"][0]["check"] = {"type": "not_a_rule"}
        errors2, _ = validate_portfolio(portfolio2, root=REPO)
        self.assertTrue(errors2)

        portfolio3 = minimal_portfolio()
        portfolio3["businesses"][0]["tasks"].append(dict(portfolio3["businesses"][0]["tasks"][0]))
        errors3, _ = validate_portfolio(portfolio3, root=REPO)
        self.assertTrue(any("task id 重复" in e for e in errors3))

    def test_lean_project_file_check(self):
        portfolio = minimal_portfolio("Test.lean")
        errors, _ = validate_portfolio(portfolio, root=REPO)
        self.assertTrue(any("Lean 文件不存在" in e for e in errors))
        with tempfile.TemporaryDirectory() as tmp:
            lean = Path(tmp) / "Test.lean"
            lean.write_text("theorem t : True := trivial\n", encoding="utf-8")
            errors2, _ = validate_portfolio(portfolio, root=tmp)
            self.assertEqual(errors2, [])
            # root 为仓库时，缺少文件仍报错；说明校验是相对 root 的
            self.assertTrue(errors)

    def test_cli_check_real_portfolio(self):
        proc = subprocess.run([sys.executable, "-m", "lean_eval", "roadmap",
                               "--portfolio", "business/portfolio.json", "--check"],
                              cwd=str(REPO), capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("业务线 4", proc.stdout)
        self.assertIn("OK", proc.stdout)

    def test_build_requirement_has_lean_contract_if_present(self):
        portfolio = minimal_portfolio()
        task = dict(portfolio["businesses"][0]["tasks"][0])
        task["lean_contract"] = {"theorem_name": "t", "statement": "theorem t : True"}
        req = build_requirement(task, portfolio["businesses"][0])
        self.assertIn("lean_contract", req)
        self.assertEqual(req["task"]["task_id"], "biz.test.task_one")
