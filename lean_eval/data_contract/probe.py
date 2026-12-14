"""Bounded counterexamples on copies of reviewed CSV snapshots. No new approvals."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from decimal import Decimal, localcontext
from itertools import islice

from ..util import write_json, write_text
from .checks import load, reconcile, verified_bundle
from .plan import InvalidData, included, normalize, validate
from .reference import from_rows, from_sql, populate
from .sources import create_table, manifest, query, snapshot


def _split(value):
    # Stay on the original decimal grid. A non-integral minor unit will be
    # rejected by normalize(), just like it would be in a real input.
    with localcontext() as ctx:
        ctx.prec = 80
        amount = Decimal(value)
        unit = Decimal(1).scaleb(amount.as_tuple().exponent)
        half = (amount / 2).quantize(unit, rounding="ROUND_DOWN")
        return format(half, "f"), format(amount - half, "f")


def _variants(tables, plan, *, representatives=False):
    root = plan["root"]
    parent = plan["tables"][root]
    keys = {r[parent["key"]] for r in tables[root].rows if included(r, parent)}
    for name, table in sorted(tables.items()):
        if name == root:
            continue
        rule = plan["tables"][name]
        pk, link = rule["key"], rule["link"]
        if pk == link:
            continue
        columns = {m["source"].split(".")[1] for m in plan["measures"].values()
                   if m["source"].split(".")[0] == name}
        ids = {r[pk] for r in table.rows}
        dropped = set()
        for i, row in enumerate(table.rows):
            key = row[link]
            if key not in keys or not included(row, rule):
                continue
            a, b = row.copy(), row.copy()
            b[pk] += "__split"
            while b[pk] in ids:
                b[pk] += "_"
            for col in sorted(columns):
                a[col], b[col] = _split(row[col])
            # One new child, same parent and same sums. Never edit the input.
            rows = table.rows[:i] + [a, b] + table.rows[i+1:]
            yield ({"kind": "split_child", "table": name, "parent": key,
                    "id": row[pk], "new_id": b[pk],
                    "values": {c: [a[c], b[c]] for c in sorted(columns)}},
                   {**tables, name: replace(table, rows=rows)})
            if rule["missing"] == "zero" and key not in dropped:
                dropped.add(key)
                rows = [r for r in table.rows if r[link] != key or not included(r, rule)]
                yield ({"kind": "drop_optional_group", "table": name, "parent": key},
                       {**tables, name: replace(table, rows=rows)})
            if representatives:
                break


def _evaluate(tables, plan, factors, result_key, sql):
    mapped, _, _, validation = normalize(tables, plan, factors)
    ref = from_rows(tables, plan)
    with closing(sqlite3.connect(":memory:")) as db:
        populate(db, tables, mapped, plan)
        second, _, _ = from_sql(db, plan, result_key)
        if second != ref:
            raise ValueError("变体的两路参考不一致，不能用于判断旧 SQL")
        if plan["legacy_input"] == "mapped":
            old = query(db, sql, tables)
        else:
            with closing(sqlite3.connect(":memory:")) as raw:
                for name, table in tables.items():
                    create_table(raw, name, table.columns, (tuple(r[c] for c in table.columns) for r in table.rows))
                old = query(raw, sql, tables)
    diff, records = reconcile(ref, old, result_key, validation)
    return ref, records, diff


def probe(bundle, source, legacy_sql, out, limit=12, expected_hash=None):
    if not 1 <= limit <= 100:
        raise ValueError("limit 必须在 1 到 100 之间")
    digest, expected, _ = verified_bundle(bundle, expected_hash)
    plan = load(bundle / "answers.json")
    sql = legacy_sql.read_text(encoding="utf-8-sig")
    with snapshot(source, "csv", sorted(plan["tables"])) as (_, tables):
        base = manifest(tables, "csv", sql)
        if base != load(bundle / "manifest.json"):
            raise ValueError("输入或旧 SQL 与已确认快照不一致")
        result_key, factors = validate(plan, tables, base["snapshot_id"])
        ref, old, baseline = _evaluate(tables, plan, factors, result_key, sql)
        if ref != expected or old != load(bundle / "legacy_result.json"):
            raise ValueError("不能复现已确认的参考或旧查询结果")
        cases = []
        if baseline["match"]:
            for edit, variant in islice(_variants(tables, plan), limit):
                case = {"edit": edit, "snapshot_id": manifest(variant, "csv", sql)["snapshot_id"]}
                cases.append(case)
                try:
                    reference, _, diff = _evaluate(variant, plan, factors, result_key, sql)
                except InvalidData as exc:
                    case.update(status="INVALID_INPUT", reason=str(exc))
                    continue
                if edit["kind"] == "split_child" and reference != expected:
                    raise ValueError("拆行改变了参考结果，停止实验")
                case.update(status=diff["status"], diff=diff)
    found = sum(c["status"] == "DIFFERENT" for c in cases)
    checked = sum(c["status"] in {"MATCH", "DIFFERENT"} for c in cases)
    status = ("BASELINE_DIFFERS" if not baseline["match"] else "COUNTEREXAMPLE" if found
              else "NO_COUNTEREXAMPLE" if checked else "INCONCLUSIVE")
    result = {"status": status, "contract_hash": digest, "baseline": baseline["status"],
              "attempted": len(cases), "checked": checked, "counterexamples": found,
              "invalid_inputs": len(cases) - checked, "limit": limit, "proves_equivalence": False}
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "probe.json", {**result, "snapshot_id": base["snapshot_id"],
                                    "baseline_diff": baseline, "cases": cases})
    lines = ["# 旧 SQL 反例实验", "", f"原始快照 `{baseline['status']}`，实验结果 `{status}`。",
             f"共尝试 {len(cases)} 个变体，其中 {checked} 个符合口径，{found} 个暴露差异。",
             "本实验只检查有限变体，无法证明 SQL 等价。模拟数据不会改写原合同。", ""]
    for i, case in enumerate(cases, 1):
        edit = case["edit"]
        label = "拆分明细" if edit["kind"] == "split_child" else "移除可选明细"
        lines.append(f"- {i}. {label} · {edit['table']} · {edit['parent']} · {case['status']}")
        for item in case.get("diff", {}).get("changes", [])[:8]:
            lines.append(f"  - {item['key']} / {item.get('field', '整行')} · "
                         f"参考 {item.get('expected')}，旧 SQL {item.get('actual')}")
    write_text(out / "report.md", "\n".join(lines) + "\n")
    return result
