"""The same SQL can agree on one snapshot and disagree after a valid edit."""
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from lean_eval.cli import main
from lean_eval.data_contract.checks import check, load
from lean_eval.data_contract.pipeline import build
from lean_eval.data_contract.probe import probe
from lean_eval.util import sha256_file

DATA = Path(__file__).resolve().parents[1] / "examples" / "data_grounding"


class ProbeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.csv = self.tmp / "input"
        shutil.copytree(DATA / "retail_single", self.csv)
        self.sql = self.tmp / "legacy.sql"
        shutil.copyfile(DATA / "retail" / "legacy.sql", self.sql)
        self.bundle = self.tmp / "bundle"
        self.out = self.tmp / "probe"
        self.base = build(self.csv, "csv", self.sql, self.bundle, self.csv / "answers.json")
        self.assertEqual(self.base["diff"], "MATCH")

    def test_interventions_identify_coincidental_match_without_changing_contract(self):
        originals = {p: sha256_file(p) for p in self.tmp.rglob("*") if p.is_file()}
        with redirect_stdout(io.StringIO()) as stream:
            code = main(["data-contract", "probe", "--bundle", str(self.bundle),
                         "--csv-dir", str(self.csv), "--legacy-sql", str(self.sql), "--out", str(self.out)])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(stream.getvalue())["status"], "COUNTEREXAMPLE")
        report = load(self.out / "probe.json")
        self.assertEqual(report["counterexamples"], 2)
        self.assertEqual(report["checked"], 3)
        self.assertFalse(report["proves_equivalence"])
        self.assertEqual([c["diff"]["legacy_totals"]["net_minor"] for c in report["cases"]],
                         [4000, 17000, 10000])
        self.assertEqual([c["diff"]["reference_totals"]["net_minor"] for c in report["cases"]],
                         [7000, 7000, 10000])
        self.assertEqual(check(self.bundle, self.csv / "expected.json")["verdict"], "PASS")
        self.assertEqual(originals, {p: sha256_file(p) for p in originals})
        with self.assertRaises(FileExistsError):
            probe(self.bundle, self.csv, self.sql, self.out)

    def test_correct_raw_inventory_query_is_not_claimed_equivalent(self):
        d = DATA / "inventory"
        b = self.tmp / "inventory"
        build(d, "csv", d / "legacy.sql", b, d / "answers.json")
        report = probe(b, d, d / "legacy.sql", self.out)
        self.assertEqual(report["status"], "NO_COUNTEREXAMPLE")
        self.assertGreater(report["checked"], 0)
        self.assertFalse(report["proves_equivalence"])

    def test_already_wrong_query_does_not_count_as_new_counterexample(self):
        d = DATA / "retail"
        b = self.tmp / "retail"
        build(d, "csv", d / "legacy.sql", b, d / "answers.json")
        report = probe(b, d, d / "legacy.sql", self.out)
        self.assertEqual(report["status"], "BASELINE_DIFFERS")
        self.assertEqual(report["attempted"], 0)

    def test_stale_sources_sql_and_evidence_stop_the_probe(self):
        for path in (self.csv / "lines.csv", self.sql, self.bundle / "answers.json"):
            old = path.read_bytes()
            path.write_bytes(old.replace(b"100.00", b"110.00") if path.suffix == ".csv" else old + b"\n")
            with self.assertRaises(ValueError):
                probe(self.bundle, self.csv, self.sql, self.out)
            path.write_bytes(old)
        with self.assertRaises(ValueError):
            probe(self.bundle, self.csv, self.sql, self.out, expected_hash="different")
        self.assertFalse(self.out.exists())

    def test_limit_and_stable_replay(self):
        for limit in (0, 101):
            with self.assertRaises(ValueError):
                probe(self.bundle, self.csv, self.sql, self.out, limit)
        again = self.tmp / "again"
        for path in (self.out, again):
            self.assertEqual(probe(self.bundle, self.csv, self.sql, path, 1)["checked"], 1)
        self.assertEqual(load(self.out / "probe.json"), load(again / "probe.json"))
