"""Read one consistent set of tables, keeping CSV identifiers as text."""
from __future__ import annotations

import csv
import math
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from ..util import sha256_obj, sha256_text


@dataclass
class Table:
    columns: list[str]
    rows: list[dict]
    primary: list[str] = field(default_factory=list)
    foreign: dict[str, str] = field(default_factory=dict)


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def names(values, label):
    seen = set()
    for value in values:
        if (not isinstance(value, str) or not value.strip() or "." in value or "\x00" in value
                or value.casefold() in seen):
            raise ValueError(f"{label}名称为空、重复或含点号: {value!r}")
        seen.add(value.casefold())
    if not seen:
        raise ValueError(f"缺少{label}")


def empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


def create_table(conn, name, columns, rows):
    names(columns, name + " 字段")
    cols = ", ".join(quote(c) for c in columns)
    # No affinity: retain exact strings (including 0001) and already normalized integers.
    conn.execute(f"CREATE TABLE {quote(name)} ({cols})")
    slots = ",".join("?" for _ in columns)
    conn.executemany(f"INSERT INTO {quote(name)} VALUES ({slots})", rows)


def csv_table(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        columns = next(reader, [])
        names(columns, path.name + " 字段")
        rows = []
        for row in reader:
            if len(row) != len(columns):
                raise ValueError(f"{path.name} 第 {reader.line_num} 行列数不符")
            rows.append(dict(zip(columns, row)))
    return Table(columns, rows)


def sqlite_table(conn, name):
    cursor = conn.execute(f"SELECT * FROM {quote(name)}")
    columns = [item[0] for item in cursor.description]
    names(columns, name + " 字段")
    rows = []
    for row in cursor:
        if any(isinstance(v, bytes) or (isinstance(v, float) and not math.isfinite(v)) for v in row):
            raise ValueError(f"{name} 含二进制或非有限数值，需先提供可核验的投影")
        rows.append(dict(zip(columns, row)))
    info = conn.execute(f"PRAGMA table_info({quote(name)})").fetchall()
    primary = [c[1] for c in sorted(info, key=lambda c: c[5]) if c[5]]
    fks = conn.execute(f"PRAGMA foreign_key_list({quote(name)})").fetchall()
    foreign = {r[3]: f"{r[2]}.{r[4]}" for r in fks if r[4] and sum(x[0] == r[0] for x in fks) == 1}
    return Table(columns, rows, primary, foreign)


@contextmanager
def snapshot(source: Path, kind: str, selected=None):
    """SQLite queries share a read transaction. CSV SQL sees the exact loaded rows."""
    if kind not in ("sqlite", "csv"):
        raise ValueError("需要 CSV 或 SQLite")
    uri = source.resolve().as_uri() + "?mode=ro" if kind == "sqlite" else ":memory:"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("BEGIN")
        if kind == "sqlite":
            available = {r[0]: None for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'")}
        else:
            available = {p.stem: p for p in source.glob("*.csv") if p.is_file()}
        chosen = sorted(selected or available)
        names(chosen, "表")
        if len(chosen) < 2 or not set(chosen) <= available.keys():
            raise ValueError("请选择至少两张存在的表，CSV 表名为文件名去掉 .csv")
        tables = {}
        for name in chosen:
            if kind == "csv":
                table = csv_table(available[name])
                create_table(conn, name, table.columns, (tuple(row.values()) for row in table.rows))
            else:
                table = sqlite_table(conn, name)
            tables[name] = table
        yield conn, tables


def manifest(tables, kind, sql):
    sources = {}
    for name, table in tables.items():
        # Preserve the scan order, since a legacy query may rely on it.
        sources[name] = {"columns": table.columns, "rows": len(table.rows),
                         "primary": table.primary, "foreign": table.foreign,
                         "rows_sha256": sha256_obj(table.rows)}
    body = {"kind": kind, "sampling": "all_rows_of_selected_tables",
            "tables": sources, "legacy_sql_sha256": sha256_text(sql)}
    return {**body, "snapshot_id": sha256_obj(body)}


def query(conn, sql, allowed):
    """Allow a single bounded read over the chosen tables. No DDL, files or PRAGMAs."""
    reads = set()
    allowed = {n.casefold() for n in allowed}

    def authorize(action, arg1, arg2, db, trigger):
        if action == sqlite3.SQLITE_READ and (arg1 or "").casefold() in allowed and db in ("main", None):
            reads.add(f"{arg1}.{arg2 or '*'}")
        elif action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() not in {
                "load_extension", "readfile", "writefile", "random", "randomblob", "changes",
                "last_insert_rowid", "total_changes", "current_timestamp", "current_date",
                "current_time", "zeroblob"}:
            pass
        elif action not in (sqlite3.SQLITE_SELECT, getattr(sqlite3, "SQLITE_RECURSIVE", 33)):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    ticks = 0

    def stop():
        nonlocal ticks
        ticks += 1
        return int(ticks > 50_000)

    conn.execute("PRAGMA query_only=ON")
    conn.set_authorizer(authorize)
    conn.set_progress_handler(stop, 1000)
    try:
        cur = conn.execute(sql)
        if not cur.description or not reads:
            raise ValueError("旧 SQL 需要读取选定表并返回一张结果表")
        columns = [c[0] for c in cur.description]
        names(columns, "SQL 输出列")
        rows = cur.fetchmany(100_001)
        if len(rows) > 100_000:
            raise ValueError("SQL 输出超过 100000 行，请缩小输入快照")
        if any(isinstance(v, bytes) or (isinstance(v, float) and not math.isfinite(v))
               for row in rows for v in row):
            raise ValueError("SQL 结果含二进制或非有限数值")
        return {"columns": columns, "reads": sorted(reads), "rows": [dict(zip(columns, r)) for r in rows]}
    finally:
        conn.set_progress_handler(None, 0)
        # This connection is closed by the caller after the single legacy query.
        # Python 3.10 does not support disabling the authorizer via None.
