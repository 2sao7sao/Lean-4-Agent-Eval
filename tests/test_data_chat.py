"""Conversation acceptance, evidence boundaries and model adapter controls."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from lean_eval.data_contract.chat import dialogue
from lean_eval.data_contract.checks import check, load
from lean_eval.config import load_config
from lean_eval.lean_runner import find_lean
from lean_eval.util import write_json

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/data_grounding"


class DataChatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.session = self.dir / "chat"
        self.bundle = self.session / "bundle"
        self.output = []

    def config(self, domain="inventory", goal="逐商品核验期末库存"):
        # Deliberately exclude answers, reference SQL, manually authored results and legacy demo code.
        src = self.dir / domain
        src.mkdir(exist_ok=True)
        for file in (EXAMPLES / domain).iterdir():
            if file.suffix == ".csv" or file.name == "legacy.sql":
                shutil.copy(file, src)
        return {"goal": goal, "reviewer": "fixture", "source": str(src), "sql": str(src / "legacy.sql"),
                "selected": None, "kind": "csv", "model": None, "dictionary": None}

    def talk(self, config, *replies, client=None):
        queue = iter(replies)
        return dialogue(self.session, config, client, lambda _: next(queue, "暂停"), self.output.append)

    def state(self):
        return load(self.session / "session.json")["state"]

    def test_inventory_reject_ambiguous_then_accept_short_answer(self):
        result = self.talk(self.config(), "确认口径", "每箱12件或24件", "大概每箱12件")
        self.assertEqual(result, 2)
        self.assertEqual(self.state()["stage"], "CLARIFY")
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.talk(None, "12件", "确认口径"), 0)
        self.assertEqual(check(self.bundle, EXAMPLES / "inventory/expected.json")["verdict"], "PASS")
        plan = load(self.bundle / "verification_plan.json")
        self.assertEqual(plan["formal_model"][0]["theorem"], "TaskLib.MetricTotals.sum_add")
        self.assertFalse(plan["lean_executed_during_build"])
        self.assertTrue(plan["runtime_checks"])
        self.assertEqual(plan["human_review"]["reviewer"], "fixture")

    def test_strict_chat_resumes_with_lean_required(self):
        if not find_lean({}):
            self.skipTest("Lean unavailable")
        self.assertEqual(self.talk({**self.config(), "lean": True}, "暂停"), 2)
        self.assertEqual(self.talk(None, "每箱12件", "确认口径"), 0)
        plan = load(self.bundle / "verification_plan.json")
        self.assertTrue(plan["lean_executed_during_build"])
        self.assertTrue(plan["require_lean_at_check"])
        report = check(self.bundle, EXAMPLES / "inventory/expected.json")
        self.assertTrue(report["lean"]["accepted"])

    def test_retail_requires_distinct_difference_review(self):
        config = self.config("retail", "按订单核验净额")
        self.assertEqual(self.talk(config, "按退款发生月", "确认口径"), 2)
        self.assertEqual(self.state()["stage"], "CLARIFY")
        self.assertEqual(self.talk(None, "退款按原订单归属", "确认口径", "确认口径", "确认差异 不清楚"), 2)
        self.assertEqual(self.state()["stage"], "REVIEW_DIFF")
        self.assertIn("230.00 元", self.state()["prompt"])
        self.assertIn("160.00 元", self.state()["prompt"])
        self.assertFalse(list(self.session.rglob("evaluation_contract.json")))
        self.assertEqual(self.talk(None, "确认差异 直接关联导致退款和明细重复，按订单汇总。"), 0)
        self.assertEqual(check(self.bundle, EXAMPLES / "retail/expected.json")["verdict"], "PASS")
        self.assertEqual(check(self.bundle, self.bundle / "legacy_result.json")["verdict"], "FAIL")
        roles = [h["kind"] for h in load(self.bundle / "intake.json")["history"]]
        self.assertEqual(roles[-2:], ["confirm_plan", "confirm_difference"])
        self.assertEqual(load(self.bundle / "verification_plan.json")["formal_model"][0]["theorem"],
                         "TaskLib.MetricTotals.sum_sub")

    def test_changed_factor_changes_reference_and_correction_resets_review(self):
        config = self.config(goal="检查库存，每箱12件")
        self.assertEqual(self.talk(config, "改为每箱24件", "确认口径"), 2)
        self.assertEqual(self.state()["stage"], "REVIEW_DIFF")
        self.assertIn("93 件", self.state()["prompt"])
        self.assertEqual(self.talk(None, "修改 每箱12件"), 2)
        self.assertEqual(self.state()["stage"], "REVIEW_PLAN")
        self.assertIsNone(self.state()["plan"]["reviewed_by"])
        self.assertIsNone(self.state()["plan"]["difference_review"])
        self.assertEqual(self.talk(None, "确认口径"), 0)
        self.assertEqual(load(self.bundle / "diff.json")["reference_totals"]["closing_qty"], 57)

    def test_dictionary_provides_factor_without_extra_question(self):
        config = self.config()
        config["dictionary"] = str(write_json(self.dir / "dictionary.json", {"receipts.boxes": "整箱数，每箱12件"}))
        self.assertEqual(self.talk(config), 2)
        self.assertEqual(self.state()["stage"], "REVIEW_PLAN")
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.talk(None, "确认口径"), 0)
        self.assertIn("dictionary:receipts.boxes", [row["source"] for row in load(self.bundle / "intake.json")["evidence"]])
        with self.assertRaisesRegex(ValueError, "已经结束"):
            self.talk(None, "确认口径")

    def test_conflicting_goal_and_dictionary_cannot_auto_select(self):
        config = self.config(goal="逐商品算库存，每箱24件")
        config["dictionary"] = str(write_json(self.dir / "dict.json", {"receipts.boxes": "每箱12件"}))
        self.assertEqual(self.talk(config, "确认口径"), 2)
        self.assertIn("不一致", self.state()["prompt"])
        self.assertEqual(self.talk(None, "每箱12件", "确认口径"), 0)
        self.assertEqual(load(self.bundle / "diff.json")["reference_totals"]["closing_qty"], 57)

    def test_retracting_a_decision_invalidates_the_proposal(self):
        for domain, goal, answer in (("inventory", "核对库存，每箱12件", "改为12件"),
                                     ("retail", "按订单核验净额，退款按原订单归属", "按原订单归属")):
            with self.subTest(domain=domain):
                self.session = self.dir / ("retract-" + domain)
                self.assertEqual(self.talk(self.config(domain, goal), "这个规则我不确定", "确认口径"), 2)
                self.assertEqual(self.state()["stage"], "CLARIFY")
                self.assertIn("失效", (self.session / "proposal.md").read_text(encoding="utf-8"))
                self.assertFalse((self.session / "bundle").exists())
                self.assertEqual(self.talk(None, answer), 2)
                self.assertEqual(self.state()["stage"], "REVIEW_PLAN")

    def test_reject_stale_dictionary_sql_or_rows(self):
        for target in ("dictionary", "sql", "csv"):
            with self.subTest(target=target):
                self.session = self.dir / ("pending-" + target)
                config = self.config()
                path = write_json(self.dir / "dictionary.json", {"receipts.boxes": "每箱12件"})
                config["dictionary"] = str(path)
                self.assertEqual(self.talk(config), 2)
                if target == "dictionary":
                    write_json(path, {"receipts.boxes": "每箱24件"})
                else:
                    path = Path(config["sql"]) if target == "sql" else Path(config["source"]) / "items.csv"
                    with path.open("a") as stream:
                        stream.write("-- revision\n" if target == "sql" else "D,3,piece\n")
                with self.assertRaisesRegex(ValueError, "已改变"):
                    self.talk(None, "确认口径")
                self.assertFalse((self.session / "bundle").exists())

    def test_refuse_missing_goal_coverage_or_unsupported_grouping(self):
        self.assertEqual(self.talk(self.config(goal="按月预测库存，输出PPT"), "确认口径"), 2)
        self.assertEqual(self.state()["stage"], "UNSUPPORTED")
        self.assertFalse(self.bundle.exists())

    def test_confirmed_history_is_bound_to_contract(self):
        self.assertEqual(self.talk(self.config(), "每箱12件", "确认口径"), 0)
        write_json(self.bundle / "intake.json", {"approved": True})
        with self.assertRaisesRegex(ValueError, "证据"):
            check(self.bundle, EXAMPLES / "inventory/expected.json")

    def test_bad_data_does_not_become_a_pass(self):
        config = self.config()
        path = Path(config["source"]) / "receipts.csv"
        with path.open("a") as stream:
            stream.write("r4,unknown,4,posted\n")
        self.assertEqual(self.talk(config, "每箱12件", "确认口径"), 2)
        self.assertEqual(self.state()["stage"], "BLOCKED")
        self.assertFalse(self.bundle.exists())

    def test_mock_model_on_unseen_sqlite_schema_and_no_raw_rows_in_request(self):
        db = self.dir / "tickets.sqlite"
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript("""
              CREATE TABLE teams(id TEXT PRIMARY KEY);
              CREATE TABLE tickets(ticket TEXT PRIMARY KEY, team TEXT REFERENCES teams(id), minutes INTEGER);
              INSERT INTO teams VALUES ('private-team-A'), ('B');
              INSERT INTO tickets VALUES ('T1','private-team-A',7);
            """)
        sql = self.dir / "ticket.sql"
        sql.write_text("SELECT id, coalesce(sum(minutes),0) AS elapsed FROM teams "
                       "LEFT JOIN tickets ON team=id GROUP BY id")
        config = {"goal": "逐团队核对工单总时长", "reviewer": "fixture", "source": str(db),
                  "sql": str(sql), "kind": "sqlite", "selected": None, "dictionary": None, "model": "mock"}
        plan = {"scope": "全部工单，包含零工时团队", "unit": "minute", "legacy_input": "raw", "root": "teams",
                "tables": {"teams": {"key": "id", "rename": {}, "where": {}, "require": {}},
                           "tickets": {"key": "ticket", "rename": {}, "where": {}, "require": {},
                                       "link": "team", "missing": "zero"}},
                "measures": {"elapsed": {"source": "tickets.minutes", "factor": 1, "allow_negative": False}},
                "derived": {}, "reconcile": {}}
        client = Mock(model="mock")
        client.chat.side_effect = [{"content": json.dumps({"questions": ["没有工单的团队如何处理？"], "plan": None})},
                                   {"content": json.dumps({"questions": [], "plan": plan})}]
        self.assertEqual(self.talk(config, "按零保留", client=client), 2)
        self.assertEqual(self.state()["stage"], "REVIEW_PLAN")
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.talk(None, "确认口径", client=client), 0)
        self.assertEqual(load(self.bundle / "reference.json"), {"private-team-A": {"elapsed": 7}, "B": {"elapsed": 0}})
        self.assertEqual(client.chat.call_count, 2)
        payload = client.chat.call_args.args[0][1]["content"]
        self.assertNotIn("private-team-A", payload)
        self.assertIn("按零保留", payload)

    def test_model_cannot_approve_its_own_plan(self):
        config = self.config()
        config["model"] = "mock"
        client = Mock(model="mock")
        client.chat.return_value = {"content": json.dumps(
            {"questions": [], "plan": {"reviewed_by": "agent", "difference_review": {"reason": "ok"}}})}
        with self.assertRaisesRegex(ValueError, "未授权"):
            self.talk(config, client=client)
        self.assertFalse(self.bundle.exists())


class MetricModelTest(unittest.TestCase):
    @unittest.skipUnless(find_lean(load_config()), "Lean unavailable")
    def test_metric_theorem_types_and_dependencies(self):
        # Audit in an independent importer, including both expected propositions.
        lean = find_lean(load_config())
        source = ROOT / "formal/TaskLib/Algebra/MetricTotals.lean"
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(source, Path(tmp) / "MetricTotals.lean")
            opts = dict(cwd=tmp, env={**os.environ, "LEAN_PATH": tmp}, timeout=60,
                        capture_output=True, text=True)
            built = subprocess.run([lean, "-o", "MetricTotals.olean", "MetricTotals.lean"], **opts)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            audit = ["import MetricTotals"]
            for name, op in (("sum_add", "+"), ("sum_sub", "-")):
                audit += [
                    f"example (xs : List (Int × Int)) : (xs.map fun p => p.1 {op} p.2).sum =",
                    f"    (xs.map Prod.fst).sum {op} (xs.map Prod.snd).sum :=",
                    f"  TaskLib.MetricTotals.{name} xs",
                    f"#print axioms TaskLib.MetricTotals.{name}",
                ]
            (Path(tmp) / "Audit.lean").write_text("\n".join(audit), encoding="utf-8")
            result = subprocess.run([lean, "Audit.lean"], **opts)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for name in ("sum_add", "sum_sub"):
                pattern = rf"'TaskLib\.MetricTotals\.{name}' depends on axioms: \[([^\]]*)\]"
                found = re.search(pattern, result.stdout)
                self.assertIsNotNone(found, result.stdout)
                self.assertLessEqual(set(found[1].split(", ")), {"propext", "Quot.sound", "Classical.choice"})
