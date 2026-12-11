"""Regression controls for the bounded multi-table example, not the FDE verifier."""
import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "examples/data_grounding/retail/demo.py"
SPEC = importlib.util.spec_from_file_location("retail_grounding_demo", PATH)
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)


class DataGroundingDemoTests(unittest.TestCase):
    def setUp(self):
        self.raw, self.contract, self.expected = demo.load_fixture()

    def test_three_references_and_known_join_failure(self):
        self.assertEqual(demo.python_reference(self.raw), self.expected)
        self.assertEqual(demo.calculate(self.raw, self.contract), self.expected)
        self.assertEqual(sum(r["net_minor"] for r in self.expected.values()), 16000)
        wrong = demo.calculate(self.raw, self.contract, "legacy.sql")
        self.assertEqual(wrong["0001"]["net_minor"], 14000)
        self.assertEqual(sum(r["net_minor"] for r in wrong.values()), 23000)
        self.assertFalse(demo.accepts(wrong, self.expected))

    def test_normal_boundary_invalid_and_grader_controls(self):
        checks = demo.controls(self.raw, self.contract, self.expected)
        self.assertEqual(len(checks), 12)
        for check in checks:
            with self.subTest(case=check["case"]):
                self.assertTrue(check["check_passed"])

    def test_dirty_sources_fail_before_query(self):
        for table, index, field, value, code in [
            ("orders", 0, "order_code", "", "null"),
            ("orders", 0, "currency", "USD", "enum"),
            ("orders", 0, "pay_state", "unknown", "enum"),
            ("refunds", 1, "refund_id", "R1", "duplicate_key"),
            ("lines", 0, "line_total_yuan", "61.00", "reconciliation"),
            ("lines", 0, "line_total_yuan", "NaN", "amount"),
            ("lines", 0, "line_total_yuan", "60.00000000000000000000000000001", "amount"),
            ("refunds", 0, "refund_fen", "-100", "amount"),
        ]:
            with self.subTest(field=field, value=value):
                raw = copy.deepcopy(self.raw)
                raw[table][index][field] = value
                with self.assertRaises(demo.GroundingError) as error:
                    demo.calculate(raw, self.contract)
                self.assertEqual(error.exception.code, code)

    def test_missing_child_or_schema_is_not_silently_dropped(self):
        raw = copy.deepcopy(self.raw)
        raw["lines"] = [r for r in raw["lines"] if r["order_ref"] != "0002"]
        with self.assertRaises(demo.GroundingError) as error:
            demo.calculate(raw, self.contract)
        self.assertEqual(error.exception.code, "missing_line")
        raw = copy.deepcopy(self.raw)
        del raw["orders"][0]["currency"]
        with self.assertRaises(demo.GroundingError) as error:
            demo.calculate(raw, self.contract)
        self.assertEqual(error.exception.code, "schema")

    def test_unresolved_business_rule_requires_clarification(self):
        self.contract["semantics"]["refund_attribution"] = None
        with self.assertRaises(demo.GroundingError) as error:
            demo.calculate(self.raw, self.contract)
        self.assertEqual(error.exception.code, "needs_clarification")

    def test_grader_rejects_missing_fields_floats_booleans(self):
        for value in (7000.0, True, "7000"):
            candidate = copy.deepcopy(self.expected)
            candidate["0001"]["net_minor"] = value
            self.assertFalse(demo.accepts(candidate, self.expected))
        candidate = copy.deepcopy(self.expected)
        del candidate["0001"]["refund_minor"]
        self.assertFalse(demo.accepts(candidate, self.expected))

    def test_written_evidence_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "run"
            result = demo.run(out)
            self.assertEqual(result["controls"], 12)
            comparison = json.loads((out / "comparison.json").read_text())
            self.assertEqual(comparison["manual_expected"], comparison["sql_from_normalized"])
            self.assertEqual(comparison["manual_expected"], comparison["python_from_raw"])
            ontology = json.loads((out / "ontology.proposed.json").read_text())
            self.assertEqual(len(ontology["links"]), 2)
            self.assertTrue((out / "canonical.sqlite").is_file())
            with self.assertRaises(FileExistsError):
                demo.run(out)


if __name__ == "__main__":
    unittest.main()
