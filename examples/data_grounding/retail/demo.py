"""Bounded, offline multi-table experiment; not a general ontology compiler."""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import sqlite3
from collections import Counter
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUPPORTED_SEMANTICS = {
    "currency": "CNY", "unit": "fen", "order_filter": "paid",
    "refund_filter": "succeeded", "refund_attribution": "order_cohort_snapshot",
    "time_scope": "entire_fixture_snapshot_no_calendar_period",
    "missing_refund": "zero", "missing_line": "reject",
    "discount_tax_shipping": "none_in_fixture", "rounding": "reject_sub_fen",
    "negative_amounts": "reject",
}


class GroundingError(ValueError):
    def __init__(self, code: str, detail: str):
        self.code = code
        super().__init__(f"{code}: {detail}")


def load_fixture():
    contract = json.loads((HERE / "contract.json").read_text())
    raw = {}
    for name, source in contract["sources"].items():
        with (HERE / source["file"]).open(newline="", encoding="utf-8") as stream:
            raw[name] = list(csv.DictReader(stream))
    expected = json.loads((HERE / "expected.json").read_text())
    return raw, contract, expected


def normalize(raw, contract):
    """Validate the complete fixture; never infer money units or repair keys."""
    if contract.get("semantics") != SUPPORTED_SEMANTICS:
        raise GroundingError("needs_clarification", "unsupported or unresolved business rule")
    if set(raw) != {"orders", "lines", "refunds"}:
        raise GroundingError("schema", "the fixture requires exactly three tables")
    result = {}
    for name, source in contract["sources"].items():
        records, keys = [], set()
        for row in raw[name]:
            if set(row) != set(source["fields"]):
                raise GroundingError("schema", name)
            item = {}
            for column, rule in source["fields"].items():
                value = row[column]
                if not isinstance(value, str) or not value.strip():
                    raise GroundingError("null", f"{name}.{column}")
                if rule["type"] == "money":
                    if rule.get("unit") not in {"fen", "yuan"}:
                        raise GroundingError("needs_clarification", f"unit of {name}.{column}")
                    try:
                        amount = Decimal(value)
                    except InvalidOperation as exc:
                        raise GroundingError("amount", f"{name}.{column}") from exc
                    if not amount.is_finite() or amount < 0:
                        raise GroundingError("amount", f"{name}.{column}")
                    # Keep SQLite arithmetic within a bounded, exact integer range.
                    if amount > 10**12:
                        raise GroundingError("amount", "outside this demo's supported range")
                    # Integer-ratio conversion avoids Decimal context rounding away tiny fractions.
                    numerator, denominator = amount.as_integer_ratio()
                    numerator *= 100 if rule["unit"] == "yuan" else 1
                    if numerator % denominator or numerator // denominator > 10**12:
                        raise GroundingError("amount", f"precision or range of {name}.{column}")
                    value = numerator // denominator
                elif rule["type"] == "enum":
                    if value not in rule["values"]:
                        raise GroundingError("enum", f"{name}.{column}: {value}")
                elif rule["type"] != "id":
                    raise GroundingError("needs_clarification", f"type of {name}.{column}")
                item[rule["to"]] = value
            key = item[source["key"]]
            if key in keys:
                raise GroundingError("duplicate_key", f"{name}: {key}")
            keys.add(key)
            records.append(item)
        if len(records) > 10000:
            raise GroundingError("size", "bounded fixture only, not a database connector")
        result[name] = records
    orders = {r["order_id"]: r for r in result["orders"]}
    for name in ("lines", "refunds"):
        for row in result[name]:
            if row["order_id"] not in orders:
                raise GroundingError("orphan", f"{name}: {row['order_id']}")
    for key, order in orders.items():
        lines = [r for r in result["lines"] if r["order_id"] == key]
        if not lines:
            raise GroundingError("missing_line", key)
        if sum(r["amount_minor"] for r in lines) != order["paid_minor"]:
            raise GroundingError("reconciliation", key)
    return result


def database(tables):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
      CREATE TABLE orders(order_id TEXT PRIMARY KEY, paid_minor INTEGER, status TEXT, currency TEXT);
      CREATE TABLE lines(line_id TEXT PRIMARY KEY, order_id TEXT, amount_minor INTEGER);
      CREATE TABLE refunds(refund_id TEXT PRIMARY KEY, order_id TEXT, amount_minor INTEGER, status TEXT);
    """)
    for table, columns in {
        "orders": ("order_id", "paid_minor", "status", "currency"),
        "lines": ("line_id", "order_id", "amount_minor"),
        "refunds": ("refund_id", "order_id", "amount_minor", "status"),
    }.items():
        conn.executemany(
            f"INSERT INTO {table} VALUES ({','.join('?' for _ in columns)})",
            [tuple(row[c] for c in columns) for row in tables[table]],
        )
    conn.commit()
    return conn


def query(conn, file):
    rows = conn.execute((HERE / file).read_text()).fetchall()
    return {r["order_id"]: {k: r[k] for k in ("gross_minor", "refund_minor", "net_minor")} for r in rows}


def python_reference(raw):
    """Second path: original CSV strings, Fraction arithmetic, no normalized rows or SQL."""
    result = {}
    for order in raw["orders"]:
        if order["pay_state"] != "paid":
            continue
        key = order["order_code"]
        gross = sum(Fraction(r["line_total_yuan"]) * 100 for r in raw["lines"] if r["order_ref"] == key)
        refund = sum(int(r["refund_fen"]) for r in raw["refunds"]
                     if r["order_no"] == key and r["refund_state"] == "succeeded")
        if Fraction(gross).denominator != 1:
            raise GroundingError("amount", "reference received a sub-fen value")
        result[key] = {"gross_minor": int(gross), "refund_minor": refund, "net_minor": int(gross) - refund}
    return result


def accepts(candidate, expected):
    """Exact identifiers, field coverage and integers; no tolerance or missing-group pass."""
    if not isinstance(candidate, dict) or set(candidate) != set(expected):
        return False
    for key, wanted in expected.items():
        row = candidate[key]
        if not isinstance(row, dict) or set(row) != set(wanted):
            return False
        if any(type(row[k]) is not int or row[k] != v for k, v in wanted.items()):
            return False
    return True


def calculate(raw, contract, sql="reference.sql"):
    conn = database(normalize(raw, contract))
    try:
        return query(conn, sql)
    finally:
        conn.close()


def controls(raw, contract, expected):
    records = []

    def record(case, family, ok):
        records.append({"case": case, "family": family, "check_passed": bool(ok)})

    record("baseline", "normal", accepts(calculate(raw, contract), expected)
           and accepts(python_reference(raw), expected))
    reverse = {name: list(reversed(rows)) for name, rows in raw.items()}
    record("row_permutation", "metamorphic", accepts(calculate(reverse, contract), expected))
    split = copy.deepcopy(raw)
    split["refunds"][0]["refund_fen"] = "400"
    split["refunds"].append({"refund_id": "R4", "order_no": "0001", "refund_fen": "600", "refund_state": "succeeded"})
    record("split_refund", "metamorphic", accepts(calculate(split, contract), expected))
    empty = copy.deepcopy(raw)
    empty["refunds"] = []
    no_refunds = {key: {"gross_minor": row["gross_minor"], "refund_minor": 0, "net_minor": row["gross_minor"]}
                  for key, row in expected.items()}
    record("no_refunds", "boundary", accepts(calculate(empty, contract), no_refunds))
    bad_inputs = []
    duplicate = copy.deepcopy(raw)
    duplicate["orders"].append(copy.deepcopy(duplicate["orders"][0]))
    bad_inputs.append(("duplicate_order", duplicate, contract, "duplicate_key"))
    orphan = copy.deepcopy(raw)
    orphan["refunds"][0]["order_no"] = "absent"
    bad_inputs.append(("orphan_refund", orphan, contract, "orphan"))
    precision = copy.deepcopy(raw)
    precision["lines"][0]["line_total_yuan"] = "60.001"
    bad_inputs.append(("sub_fen_amount", precision, contract, "amount"))
    ambiguous = copy.deepcopy(contract)
    ambiguous["sources"]["lines"]["fields"]["line_total_yuan"]["unit"] = "unknown"
    bad_inputs.append(("ambiguous_unit", raw, ambiguous, "needs_clarification"))
    for name, data, spec, code in bad_inputs:
        try:
            calculate(data, spec)
        except GroundingError as exc:
            record(name, "invalid_input", exc.code == code)
        else:
            record(name, "invalid_input", False)
    missing = copy.deepcopy(expected)
    del missing["0002"]
    wrong = copy.deepcopy(expected)
    wrong["0001"]["net_minor"] += 1
    extra = copy.deepcopy(expected)
    extra["unknown_order"] = dict(expected["0001"])
    for name, candidate in (("missing_group", missing), ("wrong_amount", wrong), ("extra_group", extra),
                            ("naive_join", calculate(raw, contract, "legacy.sql"))):
        record(name, "grader_counterexample", not accepts(candidate, expected))
    return records


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(out):
    raw, contract, expected = load_fixture()
    canonical = normalize(raw, contract)
    checked = controls(raw, contract, expected)
    if not all(c["check_passed"] for c in checked):
        raise RuntimeError("fixture control failed; no successful report emitted")
    # Refuse to overwrite any prior evidence directory.
    out.mkdir(parents=True, exist_ok=False)
    conn = database(canonical)
    try:
        correct, legacy = query(conn, "reference.sql"), query(conn, "legacy.sql")
        with sqlite3.connect(out / "canonical.sqlite") as dest:
            conn.backup(dest)
    finally:
        conn.close()
    comparison = {
        "unit": "CNY_fen", "manual_expected": expected,
        "python_from_raw": python_reference(raw), "sql_from_normalized": correct,
        "legacy_sql": legacy,
        "expected_net_total": sum(r["net_minor"] for r in expected.values()),
        "legacy_net_total": sum(r["net_minor"] for r in legacy.values()),
    }
    files = ["contract.json", "expected.json", "legacy.sql", "reference.sql", "demo.py", "orders.csv", "lines.csv", "refunds.csv"]
    manifest = {
        "scope": "full synthetic fixture only; no production sampling or agent run",
        "sources": {p: hashlib.sha256((HERE / p).read_bytes()).hexdigest() for p in files},
        "sampling": contract["sampling"],
        "hash_limit": "Reproduction identifiers, not authenticated provenance or runtime enforcement.",
    }
    profiles = {name: {"rows": len(rows), "grain": contract["sources"][name]["grain"],
                        "null_counts": {c: sum(not r.get(c) for r in rows) for c in contract["sources"][name]["fields"]}}
                for name, rows in raw.items()}
    cardinality = {name: dict(Counter(row["order_id"] for row in canonical[name])) for name in ("lines", "refunds")}
    ontology = {
        "status": "proposal_from_manually_authored_fixture_contract",
        "objects": [{"name": name, "grain": s["grain"], "key": s["key"], "fields": s["fields"]}
                    for name, s in contract["sources"].items()],
        "links": contract["joins"], "metric": "net_minor = gross_minor - succeeded_refund_minor",
        "semantics": contract["semantics"], "provenance": "contract.json + manifest.json + validation.json",
        "integration": "design example; not accepted by the existing single-SalesRow FDE compiler",
    }
    for name, value in {
        "manifest.json": manifest, "profiles.json": profiles,
        "validation.json": {"scope": "all rows in fixture", "result": "pass", "child_counts_by_order": cardinality,
                            "checks": ["schema", "nulls", "unique_keys", "units", "enums", "foreign_keys", "order_line_reconciliation"]},
        "comparison.json": comparison, "ontology.proposed.json": ontology, "controls.json": checked,
    }.items():
        write_json(out / name, value)
    (out / "report.md").write_text(
        "# Multi-table fixture result\n\n"
        f"{len(checked)} fixture controls passed. "
        f"Correct net: CNY {Decimal(comparison['expected_net_total']) / 100:.2f}; "
        f"naive join: CNY {Decimal(comparison['legacy_net_total']) / 100:.2f}.\n\n"
        "Python reads raw CSV strings with Fraction arithmetic; SQLite reads explicitly normalized integer amounts. "
        "Both match the separately authored expected.json. The meaning of the rules is still a fixture assumption.\n\n"
        "This is not a real Agent result, public benchmark score, production-data guarantee, or Lean proof. "
        "The existing FDE verifier is unchanged. See comparison.json, controls.json and ontology.proposed.json.\n",
        encoding="utf-8",
    )
    return {"result": "CHECKS_PASSED_FOR_SYNTHETIC_FIXTURE", "controls": len(checked), "out": str(out)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.out), ensure_ascii=False))
