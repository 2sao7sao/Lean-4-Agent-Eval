"""Standalone CSV runner. The builder embeds the approved rule projection."""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
import re
import sqlite3
import time

RULES = None


def scale(text, factor, allow_negative):
    # Parse the decimal digits directly, with no floating-point conversion.
    if not re.fullmatch(r"[+-]?[0-9]{1,30}(?:\.[0-9]{1,30})?", text):
        raise ValueError("需要十进制金额或数量")
    whole, _, fraction = text.partition(".")
    amount, remainder = divmod(int(whole + fraction) * factor, 10 ** len(fraction))
    if remainder or abs(amount) > 2**63 - 1:
        raise ValueError("无法精确换算为指定范围内的整数")
    if amount < 0 and not allow_negative:
        raise ValueError("不允许负数")
    return amount


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def records(directory, name, table, db):
    path = directory / (name + ".csv")
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{name} 需要普通 CSV 文件")
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if (len(set(h.casefold() for h in header)) != len(header)
                or any(not h.strip() or "." in h or "\x00" in h for h in header)
                or not set(table["columns"]).issubset(header)):
            raise ValueError(f"{name} 表头无效或缺列")
        if db is not None:
            columns = [table.get("aliases", {}).get(field, field) for field in header]
            db.execute(f"CREATE TABLE {quote(name)} ({', '.join(map(quote, columns))})")
            insert = f"INSERT INTO {quote(name)} VALUES ({', '.join('?' for _ in header)})"
        for cells in reader:
            line = f"{name} 第 {reader.line_num} 行"
            if len(cells) != len(header):
                raise ValueError(f"{line} 列数不符")
            row = dict(zip(header, cells))
            key = row[table["key"]]
            if not key.strip() or key in seen:
                raise ValueError(f"{line} 主键为空或重复")
            seen.add(key)
            for field, choices in table["require"].items():
                if row[field] not in choices:
                    raise ValueError(f"{line} {field} 超出允许值")
            if any(not row[field].strip() for field in table["where"]):
                raise ValueError(f"{line} 筛选字段为空")
            included = all(row[field] in choices for field, choices in table["where"].items())
            for field, conversion in table["convert"].items():
                try:
                    row[field] = scale(row[field], *conversion)
                except ValueError as exc:
                    raise ValueError(f"{line} {field} {exc}") from exc
            if db is not None:
                db.execute(insert, tuple(row.values()) if "aliases" in table else cells)
            yield key, row, included


def run_query(db, tables, legacy):
    """Read-only subset of the project query adapter for previously reviewed SQL."""
    reads = set()
    functions = {"sum", "avg", "min", "max", "count", "coalesce", "ifnull", "nullif",
                 "abs", "round", "lower", "upper", "length", "substr", "trim", "like"}

    def authorize(action, first, second, database, trigger):
        if action == sqlite3.SQLITE_READ and first in tables and database == "main":
            reads.add(first)
        elif action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in functions:
            pass
        elif action != sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    ticks = 0
    deadline = time.monotonic() + 15

    def stop():
        nonlocal ticks
        ticks += 1
        return int(ticks > 50_000 or time.monotonic() > deadline)

    db.execute("PRAGMA query_only=ON")
    db.set_authorizer(authorize)
    db.set_progress_handler(stop, 1000)
    cursor = db.execute(legacy["sql"])
    if not cursor.description or not reads:
        raise ValueError("旧查询必须读取已确认的表")
    columns = [field[0] for field in cursor.description]
    if len(set(c.casefold() for c in columns)) != len(columns) or legacy["key"] not in columns:
        raise ValueError("旧查询输出列重复或缺少主键")
    result = {}
    for values in cursor:
        row = dict(zip(columns, values))
        key = row.pop(legacy["key"])
        if len(result) >= 100_000 or time.monotonic() > deadline:
            raise ValueError("旧查询超出行数或时间限制")
        if type(key) not in (str, int) or not str(key).strip() or str(key) in result:
            raise ValueError("旧查询输出主键为空或重复")
        if not row or any(type(amount) is not int for amount in row.values()):
            raise ValueError("旧查询必须返回整数指标")
        result[str(key)] = row
    return result


def solve(directory, rules, db=None):
    tables, root = rules["tables"], rules["root"]
    parents, result, balances = set(), {}, {}
    for key, row, included in records(directory, root, tables[root], db):
        parents.add(key)
        if included:
            result[key] = {label: row[col] for label, col in tables[root]["measures"].items()}
            balances[key] = {label: row[col] for label, col in rules["reconcile"].items()}
    if not result:
        raise ValueError("筛选后主表为空")

    # Each child contributes to one parent accumulator. Sibling tables
    # never participate in the same row loop.
    for name, table in tables.items():
        if name == root:
            continue
        matched = set()
        for _, row, included in records(directory, name, table, db):
            key = row[table["link"]]
            if key not in parents:
                raise ValueError(f"{name} 存在无法关联的记录")
            if included and key in result:
                matched.add(key)
                for label, column in table["measures"].items():
                    result[key][label] = result[key].get(label, 0) + row[column]
        missing = result.keys() - matched
        if missing and table["missing"] == "reject":
            raise ValueError(f"{name} 缺少必需明细")
        for key in missing:
            result[key].update(dict.fromkeys(table["measures"], 0))

    for key, values in result.items():
        for label, amount in balances[key].items():
            if values[label] != amount:
                raise ValueError(f"{label} 与主表对账不符")
    if db is not None:
        return run_query(db, tables, rules["legacy"])
    for values in result.values():
        for label, (left, op, right) in rules["derived"].items():
            values[label] = values[left] + values[right] if op == "+" else values[left] - values[right]
        if any(abs(n) > 2**63 - 1 for n in values.values()):
            raise ValueError("结果超出整数范围")
    return result


def main():
    parser = argparse.ArgumentParser(description="从同批 CSV 按业务规则生成逐项明细")
    parser.add_argument("--csv-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if RULES is None:
        parser.error("请使用已构建的 solve.py")
    try:
        if "legacy" in RULES:
            with closing(sqlite3.connect(":memory:")) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA temp_store=MEMORY")
                result = solve(args.csv_dir, RULES, db)
        else:
            result = solve(args.csv_dir, RULES)
        output = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(output + "\n")
    except (OSError, csv.Error, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
