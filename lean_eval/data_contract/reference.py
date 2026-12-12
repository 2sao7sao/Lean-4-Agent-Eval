"""Reference paths: raw-record arithmetic and grouped SQL over normalized columns."""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction

from .plan import InvalidData, included, target
from .sources import create_table, quote


def from_rows(tables, plan):
    def read(row, rule):
        column = rule["source"].split(".")[1]
        value = Fraction(row[column]) * rule["factor"]
        if value.denominator != 1:
            raise InvalidData("原表复算不能得到整数")
        return value.numerator

    root = plan["root"]
    parent = plan["tables"][root]
    parents = {str(r[parent["key"]]): r for r in tables[root].rows if included(r, parent)}
    result = {key: {} for key in sorted(parents)}
    for label, metric in plan["measures"].items():
        name = metric["source"].split(".")[0]
        rule = plan["tables"][name]
        values = defaultdict(int)
        for row in tables[name].rows:
            if included(row, rule):
                key = str(row[rule.get("link", rule["key"])])
                values[key] += read(row, metric)
        for key, record in result.items():
            record[label] = values[key]
            if label in plan["reconcile"] and values[key] != read(parents[key], plan["reconcile"][label]):
                raise InvalidData(f"{label} 与主表对账不符，标识 {key}")
    for label, (a, op, b) in plan["derived"].items():
        for row in result.values():
            row[label] = row[a] + row[b] if op == "+" else row[a] - row[b]
    return result


def populate(conn, tables, mapped, plan):
    for name, table in tables.items():
        columns = [target(plan, name, c) for c in table.columns]
        create_table(conn, name, columns, (tuple(row[c] for c in columns) for row in mapped[name]))


def compile_sql(plan, result_key):
    """Each child subquery emits at most one row per parent key."""
    q = quote
    root = plan["root"]
    group = q(result_key)
    params, joins, expressions = [], [], {}
    # Parameters in child subqueries appear before the parent WHERE.
    def where(name):
        clauses = []
        for column, choices in plan["tables"][name]["where"].items():
            field = q(target(plan, name, column))
            prefix = "p." if name == root else ""
            clauses.append(f"{prefix}{field} IN ({', '.join('?' for _ in choices)})")
            params.extend(choices)
        return " WHERE " + " AND ".join(clauses) if clauses else ""

    for index, name in enumerate(plan["tables"]):
        aggregates = []
        for label, metric in plan["measures"].items():
            source, column = metric["source"].split(".")
            if source != name:
                continue
            col = q(target(plan, name, column))
            if source == root:
                expressions[label] = f"p.{col}"
            else:
                aggregates.append(f"SUM({col}) AS {q(label)}")
                expressions[label] = f"COALESCE(c{index}.{q(label)}, 0)"
        if name != root:
            child = f"SELECT {group}, {', '.join(aggregates)} FROM {q(name)}{where(name)} GROUP BY {group}"
            joins.append(f"LEFT JOIN ({child}) AS c{index} ON c{index}.{group} = p.{group}")
    for label, (a, op, b) in plan["derived"].items():
        expressions[label] = f"({expressions[a]} {op} {expressions[b]})"
    columns = [f"p.{group}"] + [f"{expr} AS {q(label)}" for label, expr in expressions.items()]
    sql = "SELECT " + ",\n       ".join(columns) + f"\nFROM {q(root)} AS p\n"
    sql += "\n".join(joins) + "\n" + where(root) + f"\nORDER BY p.{group}"
    return sql, params


def from_sql(conn, plan, result_key):
    sql, params = compile_sql(plan, result_key)
    cursor = conn.execute(sql, params)
    columns = [c[0] for c in cursor.description]
    result = {}
    for row in cursor:
        if row[0] in result or any(type(value) is not int for value in row[1:]):
            raise InvalidData("SQL 复算返回重复标识或非整数，请核对范围和粒度")
        result[row[0]] = dict(zip(columns[1:], row[1:]))
    return result, sql, params
