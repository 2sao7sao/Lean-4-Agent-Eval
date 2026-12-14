"""Business acceptance and negative controls for data-contract v1."""
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path

from lean_eval.cli import main
from lean_eval.data_contract.checks import check, load
from lean_eval.data_contract.pipeline import build
from lean_eval.util import sha256_file, sha256_obj, write_json

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "data_grounding"


class DataContractTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.retail = EXAMPLES / "retail"
        self.inventory = EXAMPLES / "inventory"
        self.counter = 0

    def run_build(self, source, answers=None, *, kind="csv", selected=None, sql=None):
        self.counter += 1
        out = self.base / str(self.counter)
        path = write_json(self.base / "input.json", answers) if answers is not None else None
        result = build(source, kind, sql or source / "legacy.sql", out, path, selected)
        if result["status"] != "READY":
            self.assertFalse((out / "evaluation_contract.json").exists())
        return result, out

    def test_discover_candidates_only(self):
        for source, root, key, links in (
            (self.retail, "orders", "order_code", {"lines.order_ref", "refunds.order_no"}),
            (self.inventory, "items", "sku", {"receipts.sku_ref"}),
        ):
            with self.subTest(source=source.name):
                result, out = self.run_build(source)
                self.assertEqual(result["status"], "NEEDS_REVIEW")
                draft = load(out / "answers.template.json")
                self.assertEqual(draft["root"], root)
                self.assertEqual(draft["tables"][root]["key"], key)
                self.assertEqual({j["child"] for j in load(out / "join_rules.json")}, links)
                self.assertIsNone(draft["unit"])
                self.assertTrue(load(out / "questions.json"))
                self.assertFalse((out / "reference.json").exists())

    def test_difference_needs_explanation_bound_to_plan(self):
        plan = load(self.retail / "answers.json")
        plan["difference_review"] = None
        result, out = self.run_build(self.retail, plan)
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        diff = load(out / "diff.json")
        self.assertEqual(diff["reference_totals"]["net_minor"], 16000)
        self.assertEqual(diff["legacy_totals"]["net_minor"], 23000)
        self.assertEqual({d["key"] for d in diff["changes"]}, {"0001"})
        self.assertEqual(diff["fanout_risks"][0]["filtered_children"], {"lines": 2, "refunds": 2})
        answer = load(out / "answers.template.json")
        answer["difference_review"]["reason"] = "两条明细与两次退款相乘，按订单分别汇总。"
        result, _ = self.run_build(self.retail, answer)
        self.assertEqual(result["status"], "READY")
        answer["scope"] = "different interpretation"
        result, _ = self.run_build(self.retail, answer)
        self.assertEqual(result["status"], "NEEDS_REVIEW")

    def test_two_independent_hand_references_and_legacy_control(self):
        for group in (self.retail, self.inventory):
            with self.subTest(group=group.name):
                result, out = self.run_build(group, load(group / "answers.json"))
                self.assertEqual(result["status"], "READY", result)
                self.assertEqual(load(out / "reference.json"), load(group / "expected.json"))
                self.assertEqual(check(out, group / "expected.json", result["contract_hash"])["verdict"], "PASS")
                expected = "FAIL" if group == self.retail else "PASS"
                self.assertEqual(check(out, out / "legacy_result.json")["verdict"], expected)
                self.assertEqual(load(out / "questions.json"), [])
                self.assertIn("LEFT JOIN", (out / "reference.sql").read_text())
                self.assertTrue(all(load(out / "controls.json").values()))

    def test_reject_balanced_errors_missing_and_invalid_types(self):
        _, out = self.run_build(self.retail, load(self.retail / "answers.json"))
        for mutation in ("omit", "extra", "balanced", "float", "bool", "missing_field"):
            with self.subTest(mutation=mutation):
                value = load(self.retail / "expected.json")
                if mutation == "omit":
                    del value["0002"]
                elif mutation == "extra":
                    value["unseen"] = value["0002"]
                elif mutation == "balanced":
                    value["0001"]["net_minor"] += 1
                    value["0002"]["net_minor"] -= 1
                elif mutation == "missing_field":
                    del value["0002"]["gross_minor"]
                else:
                    value["0002"]["refund_minor"] = 0.0 if mutation == "float" else False
                receipt = check(out, write_json(self.base / "candidate.json", value))
                self.assertEqual(receipt["verdict"], "FAIL")
                if mutation == "omit":
                    self.assertFalse(any(receipt["checks"].values()))
        repeated = self.base / "bad.json"
        repeated.write_text('{"0001": {}, "0001": {}}')
        self.assertIn("重复", check(out, repeated)["reason"])

    def test_contract_and_evidence_binding(self):
        _, out = self.run_build(self.inventory, load(self.inventory / "answers.json"))
        candidate = self.inventory / "expected.json"
        with self.assertRaisesRegex(ValueError, "摘要"):
            check(out, candidate, "wrong")
        path = out / "evaluation_contract.json"
        original = load(path)
        edited = load(path)
        edited["requirements"].pop()
        edited.pop("contract_hash")
        edited["contract_hash"] = sha256_obj(edited)
        write_json(path, edited)
        with self.assertRaisesRegex(ValueError, "规则不完整"):
            check(out, candidate)
        write_json(path, original)
        write_json(out / "reference.json", {})
        with self.assertRaisesRegex(ValueError, "证据"):
            check(out, candidate)

    def test_changed_inputs_require_new_review(self):
        plan = load(self.inventory / "answers.json")
        for file in ("legacy.sql", "items.csv"):
            with self.subTest(file=file):
                folder = shutil.copytree(self.inventory, self.base / file)
                with (folder / file).open("a") as stream:
                    stream.write("-- SQL revision\n" if file.endswith(".sql") else "D55,6,piece\n")
                result, _ = self.run_build(folder, plan)
                self.assertEqual(result["status"], "NEEDS_REVIEW")
                self.assertEqual(result["diff"], "NOT_COMPUTED")

    def test_settled_refund_requires_fresh_evidence(self):
        """Same business rule, new snapshot. Yesterday's answer must fail today."""
        plan = load(self.retail / "answers.json")
        day1, first = self.run_build(self.retail, plan)
        yesterday = self.retail / "expected.json"
        self.assertEqual(check(first, yesterday, day1["contract_hash"])["verdict"], "PASS")

        source = shutil.copytree(self.retail, self.base / "settled")
        refunds = source / "refunds.csv"
        refunds.write_text(refunds.read_text().replace("R3,0004,500,pending", "R3,0004,500,succeeded"))
        stale, draft = self.run_build(source, plan)
        self.assertEqual(stale["status"], "NEEDS_REVIEW")
        self.assertEqual(stale["diff"], "NOT_COMPUTED")

        # Simulate two review decisions on synthetic data only.
        plan["snapshot_id"] = load(draft / "manifest.json")["snapshot_id"]
        result, review = self.run_build(source, plan)
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        diff = load(review / "diff.json")
        self.assertEqual(diff["reference_totals"]["net_minor"], 15500)
        self.assertEqual(diff["legacy_totals"]["net_minor"], 22500)
        self.assertEqual({row["key"] for row in diff["changes"]}, {"0001"})
        updated = load(review / "answers.template.json")
        updated["difference_review"]["reason"] = "模拟复核：0001 仍多计 70 元，0004 的 5 元退款已成功。"
        day2, second = self.run_build(source, updated)
        self.assertEqual(day2["status"], "READY")
        self.assertNotEqual(day1["contract_hash"], day2["contract_hash"])
        self.assertEqual(check(second, yesterday, day2["contract_hash"])["verdict"], "FAIL")
        rows = load(yesterday)
        rows["0004"].update(refund_minor=500, net_minor=3500)
        today = write_json(self.base / "today.json", rows)
        self.assertEqual(check(second, today, day2["contract_hash"])["verdict"], "PASS")

    def test_invalid_data_blocks_after_snapshot_review(self):
        for n, (name, replacement, expected) in enumerate([
            ("orders", ("0002,", "0001,"), "主键重复"),
            ("refunds", ("R1,0001", "R1,9999"), "找不到"),
            ("lines", ("60.00", "60.000000000000000000001"), "精度"),
            ("lines", ("60.00", "61.00"), "对账不符"),
            ("lines", ("L3,0002,50.00\n", ""), "缺少"),
            ("orders", ("CNY", "USD"), "允许值"),
            ("refunds", ("1000,", "-1000,"), "负数"),
            ("refunds", ("pending", "unknown"), "允许值"),
        ]):
            with self.subTest(case=expected):
                folder = shutil.copytree(self.retail, self.base / f"dirty{n}")
                path = folder / f"{name}.csv"
                path.write_text(path.read_text().replace(*replacement))
                _, draft = self.run_build(folder)
                plan = load(self.retail / "answers.json")
                plan["snapshot_id"] = load(draft / "manifest.json")["snapshot_id"]
                result, _ = self.run_build(folder, plan)
                self.assertEqual(result["status"], "BLOCKED", result)
                self.assertIn(expected, result["note"])

    def test_unconfirmed_rules_and_unsupported_changes(self):
        for key, value in (("reviewed_by", ""), ("root", "unknown"), ("unit", None),
                           ("derived", {"bad": ["gross_minor", "/", "refund_minor"]}),
                           ("measures", {"bad": {"source": "lines.line_total_yuan", "factor": 0,
                                                "allow_negative": False}})):
            with self.subTest(key=key):
                plan = load(self.retail / "answers.json")
                plan[key] = value
                result, _ = self.run_build(self.retail, plan)
                self.assertEqual(result["status"], "NEEDS_REVIEW")

    def sqlite_fixture(self):
        db = self.base / "support.sqlite"
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript("""
                CREATE TABLE "团队" ("编号" TEXT PRIMARY KEY);
                CREATE TABLE tickets ("id" INTEGER PRIMARY KEY, team TEXT REFERENCES "团队"("编号"), minutes INTEGER);
                CREATE TABLE unrelated (hidden TEXT);
                INSERT INTO "团队" VALUES ('01'), ('02');
                INSERT INTO tickets VALUES (1, '01', 4), (2, '01', 7);
                INSERT INTO unrelated VALUES ('private');
            """)
        sql = self.base / "support.sql"
        sql.write_text('WITH totals AS (SELECT team, SUM(minutes) AS spent FROM tickets GROUP BY team) '
                       'SELECT "编号", coalesce(spent,0) AS spent FROM "团队" LEFT JOIN totals ON team="编号"')
        return db, sql

    def test_sqlite_native_snapshot_declared_fk_and_zero_activity(self):
        db, sql = self.sqlite_fixture()
        initial = sha256_file(db)
        options = dict(kind="sqlite", selected=["团队", "tickets"], sql=sql)
        _, out = self.run_build(db, **options)
        self.assertTrue(any(j["declared"] for j in load(out / "join_rules.json")))
        plan = load(out / "answers.template.json")
        self.assertEqual(plan["root"], "团队")
        plan.update(goal="核对每个团队的工单用时", unit="minute", scope="full fixture", reviewed_by="test",
                    measures={"spent": {"source": "tickets.minutes", "factor": 1, "allow_negative": False}})
        plan["tables"]["tickets"]["missing"] = "zero"
        result, out = self.run_build(db, plan, **options)
        self.assertEqual(result["status"], "READY", result)
        self.assertEqual(load(out / "reference.json"), {"01": {"spent": 11}, "02": {"spent": 0}})
        self.assertEqual(sha256_file(db), initial)

    def test_sql_is_read_only_and_scoped(self):
        db, sql = self.sqlite_fixture()
        initial = sha256_file(db)
        for text in ("DELETE FROM tickets", "SELECT * FROM unrelated", "PRAGMA table_info(tickets)",
                     "SELECT * FROM tickets; DROP TABLE tickets", "ATTACH ':memory:' AS other",
                     "SELECT load_extension('ignored') FROM tickets"):
            with self.subTest(sql=text):
                sql.write_text(text)
                _, out = self.run_build(db, kind="sqlite", selected=["团队", "tickets"], sql=sql)
                self.assertIn("legacy_query", {q["id"] for q in load(out / "questions.json")})
        self.assertEqual(sha256_file(db), initial)

    def test_duplicate_result_identifiers_do_not_overwrite(self):
        sql = self.base / "bad.sql"
        sql.write_text("SELECT sku_ref AS sku, boxes AS closing_qty FROM receipts")
        _, draft = self.run_build(self.inventory, sql=sql)
        plan = load(self.inventory / "answers.json")
        plan["snapshot_id"] = load(draft / "manifest.json")["snapshot_id"]
        result, _ = self.run_build(self.inventory, plan, sql=sql)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("重复标识", result["note"])

    def test_cli_exit_codes_and_no_overwrite(self):
        out = self.base / "bundle"
        common = ["data-contract", "build", "--csv-dir", str(self.retail),
                  "--legacy-sql", str(self.retail / "legacy.sql")]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(common + ["--out", str(self.base / "draft")]), 2)
            self.assertEqual(main(common + ["--answers", str(self.retail / "answers.json"), "--out", str(out)]), 0)
            self.assertEqual(main(common + ["--out", str(out)]), 1)
            check_args = ["data-contract", "check", "--bundle", str(out), "--candidate"]
            self.assertEqual(main(check_args + [str(self.retail / "expected.json")]), 0)
            self.assertEqual(main(check_args + [str(out / "legacy_result.json")]), 2)
            self.assertEqual(main(check_args + [str(out / "missing.json")]), 1)
