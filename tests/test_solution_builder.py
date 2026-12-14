"""Exercise the exported program with only raw files and the standard library."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from lean_eval.data_contract.solution import build_legacy_tool, build_tool

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "data_grounding"


class SolutionBuilderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = json.loads((EXAMPLES / "retail/answers.json").read_text())

    def batch(self, name):
        folder = self.root / name
        folder.mkdir()
        for path in (EXAMPLES / name).glob("*.csv"):
            shutil.copyfile(path, folder / path.name)
        return folder

    def run_tool(self, script, batch, out, code=0):
        p = subprocess.run([sys.executable, "-I", "-S", str(script), "--csv-dir", str(batch),
                            "--out", str(out)], cwd=self.root, text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stderr)
        if code == 0:
            return json.loads(out.read_text())

    def test_portable_csv_only(self):
        for name in ("retail", "inventory", "retail_single"):
            with self.subTest(name=name):
                plan = json.loads((EXAMPLES / name / "answers.json").read_text())
                folder = self.root / f"build-{name}"
                script = build_tool(plan, folder)
                self.assertTrue((folder / "USAGE.md").is_file())
                self.assertNotIn(plan["snapshot_id"], script.read_text())
                self.assertNotIn(plan["scope"], script.read_text())
                portable = script.rename(self.root / f"{name}.py")
                shutil.rmtree(folder)
                rows = self.run_tool(portable, self.batch(name), self.root / f"{name}.json")
                self.assertEqual(rows, json.loads((EXAMPLES / name / "expected.json").read_text()))

    def test_reuse_without_review_text_and_without_overwrite(self):
        self.plan["difference_review"]["reason"] = "private reviewer note"
        script = build_tool(self.plan, self.root / "tool")
        self.assertNotIn("private reviewer note", script.read_text())
        data = self.batch("retail")
        first = self.root / "first.json"
        self.assertEqual(self.run_tool(script, data, first)["0004"]["net_minor"], 4000)
        refunds = data / "refunds.csv"
        refunds.write_text(refunds.read_text().replace("pending", "succeeded"))
        new = self.run_tool(script, data, self.root / "second.json")
        self.assertEqual(new["0004"]["net_minor"], 3500)
        self.assertEqual(sum(row["net_minor"] for row in new.values()), 15500)
        self.run_tool(script, data, first, code=2)
        self.assertEqual(json.loads(first.read_text())["0004"]["net_minor"], 4000)
        with self.assertRaises(FileExistsError):
            build_tool(self.plan, script.parent)

    def test_invalid_rows_produce_no_delivery(self):
        script = build_tool(self.plan, self.root / "tool")
        data = self.batch("retail")
        out = self.root / "out.json"
        for table, old, new in (
            ("refunds", "R1,", "R2,"),
            ("refunds", "pending", "undecided"),
            ("refunds", "R3,0004", "R3,unknown"),
            ("refunds", "1000,", "-1000,"),
            ("lines", "60.00", "60.001"),
            ("lines", "60.00", "61.00"),
            ("lines", "L3,0002,50.00\n", ""),
            ("orders", "paid_fen", "order_code"),
        ):
            path = data / f"{table}.csv"
            original = path.read_text()
            with self.subTest(table=table, change=new):
                path.write_text(original.replace(old, new))
                self.run_tool(script, data, out, code=2)
                self.assertFalse(out.exists())
                path.write_text(original)

    def test_reject_unsupported_rules_and_paths(self):
        bad = self.root / "bad"
        self.plan["derived"]["net_minor"][1] = "*"
        with self.assertRaises(ValueError):
            build_tool(self.plan, bad)
        self.plan["derived"]["net_minor"][1] = "-"
        self.plan["tables"]["/orders"] = self.plan["tables"].pop("orders")
        with self.assertRaises(ValueError):
            build_tool(self.plan, bad)
        self.assertFalse(bad.exists())

    def test_choices_are_data_and_not_interpreted_as_code(self):
        literal = "au'to\"\\"
        self.plan["tables"]["refunds"]["where"]["refund_state"] = [literal]
        self.plan["tables"]["refunds"]["require"]["refund_state"].append(literal)
        script = build_tool(self.plan, self.root / "tool")
        data = self.batch("retail")
        rows = self.run_tool(script, data, self.root / "result.json")
        self.assertEqual(rows["0001"]["net_minor"], 10000)

    def test_legacy_mapped_preserves_original_join_and_rejects_duplicate_input(self):
        sql = (EXAMPLES / "retail/legacy.sql").read_text()
        legacy = build_legacy_tool(self.plan, sql, self.root / "old")
        current = build_tool(self.plan, self.root / "new")
        raw = self.batch("retail")
        before = self.run_tool(legacy, raw, self.root / "old.json")
        after = self.run_tool(current, raw, self.root / "new.json")
        self.assertEqual(sum(row["net_minor"] for row in before.values()), 23000)
        self.assertEqual(sum(row["net_minor"] for row in after.values()), 16000)
        orders = raw / "orders.csv"
        with orders.open("a") as stream:
            stream.write("0004,4000,paid,CNY\n")
        rejected = self.root / "duplicate.json"
        self.run_tool(legacy, raw, rejected, code=2)
        self.assertFalse(rejected.exists())

    def test_legacy_raw_preserves_text_and_unscaled_unit(self):
        source = EXAMPLES / "inventory"
        plan = json.loads((source / "answers.json").read_text())
        script = build_legacy_tool(plan, (source / "legacy.sql").read_text(), self.root / "inventory-tool")
        data = self.batch("inventory")
        rows = self.run_tool(script, data, self.root / "inv.json")
        self.assertEqual(rows, json.loads((source / "expected.json").read_text()))
        # The raw column must retain the original string, even with leading zeroes.
        stock = data / "items.csv"
        stock.write_text(stock.read_text().replace("A001,15,", "A001,015,"))
        sql = "SELECT sku, length(opening) AS width FROM items"
        probe = build_legacy_tool(plan, sql, self.root / "probe")
        self.assertEqual(self.run_tool(probe, data, self.root / "width.json")["A001"]["width"], 3)

    def test_legacy_restricts_sql_and_disallows_ambiguous_outputs(self):
        raw = self.batch("retail")
        for i, sql in enumerate([
            "DELETE FROM orders",
            "PRAGMA user_version",
            "SELECT name AS order_id, 1 AS n FROM sqlite_master",
            "SELECT order_id, random() AS n FROM orders",
            "SELECT order_id, 1 AS n FROM lines",
            "SELECT order_id, 1 AS n, 2 AS N FROM orders",
            "SELECT order_id, 1 AS n FROM orders; SELECT 1",
        ]):
            with self.subTest(sql=sql):
                script = build_legacy_tool(self.plan, sql, self.root / f"query-{i}")
                out = self.root / "denied.json"
                self.run_tool(script, raw, out, code=2)
                self.assertFalse(out.exists())
