"""Compile reviewed rules into a portable, standalone CSV accounting tool."""
from __future__ import annotations

import json
from pathlib import Path

from .plan import validate
from .sources import Table, names


def _project(plan, sql):
    # Only the raw columns referenced by a reviewed plan are known at build
    # time. Check the rule language here, and the actual headers on each run.
    tables = plan["tables"]
    names(tables, "表")
    if len(tables) < 2 or any("/" in t or "\\" in t or ":" in t for t in tables):
        raise ValueError("仅支持同一目录中的多张 CSV 表")
    columns = {}
    for name, rule in tables.items():
        columns[name] = {rule["key"], *rule["where"], *rule["require"], *rule["rename"]}
        if name != plan["root"]:
            columns[name].add(rule["link"])
    for spec in (*plan["measures"].values(), *plan["reconcile"].values()):
        name, field = spec["source"].split(".")
        columns[name].add(field)
    schema = {}
    for name, fields in columns.items():
        names(fields, name)
        schema[name] = Table(sorted(fields), [])
    result_key, conversions = validate(plan, schema, plan["snapshot_id"])

    # Whitelist machine-readable instructions. Never ship reviewed explanations,
    # sample values, snapshot IDs or references to the checker.
    rules = {}
    for name, table in tables.items():
        fields = ["key", "where", "require"]
        if name != plan["root"]:
            fields += ["link", "missing"]
        rules[name] = {k: table[k] for k in fields}
        rules[name].update(columns=schema[name].columns, convert={}, measures={})
        if sql is not None and plan["legacy_input"] == "mapped":
            aliases = table["rename"].copy()
            if name != plan["root"]:
                aliases[table["link"]] = result_key
            rules[name]["aliases"] = aliases
    for source, spec in conversions.items():
        name, field = source.split(".")
        rules[name]["convert"][field] = [spec["factor"], spec["allow_negative"]]
    for label, metric in plan["measures"].items():
        name, field = metric["source"].split(".")
        rules[name]["measures"][label] = field
    projected = {
        "root": plan["root"], "tables": rules, "derived": plan["derived"],
        "reconcile": {k: v["source"].split(".")[1] for k, v in plan["reconcile"].items()},
    }
    if sql is not None:
        projected["legacy"] = {"sql": sql, "key": result_key}
    return projected


def build_tool(plan: dict, destination: Path) -> Path:
    """Build from an already reviewed answers.json. The caller verifies approval."""
    return _build(plan, destination, None)


def build_legacy_tool(plan: dict, sql: str, destination: Path) -> Path:
    """Package the same local read-only query verified by the calling pipeline."""
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("缺少已确认的旧查询")
    return _build(plan, destination, sql)


def _build(plan, destination, sql):
    try:
        rules = _project(plan, sql)
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("缺少可执行的 CSV 规则") from exc
    data = json.dumps(rules, sort_keys=True, ensure_ascii=True, allow_nan=False)
    template = Path(__file__).with_name("standalone.py").read_text(encoding="utf-8")
    if template.count("RULES = None") != 1:
        raise ValueError("交付模板缺少唯一的规则入口")
    source = template.replace("RULES = None", f"RULES = json.loads({data!r})")
    destination.mkdir(parents=True, exist_ok=False)
    script = destination / "solve.py"
    script.write_text(source, encoding="utf-8")
    method = ("在 SQLite 内存库中执行随附的只读查询。" if sql is not None
              else "先按主键汇总各子表，再计算派生列。")
    (destination / "USAGE.md").write_text(
        "# 多表明细复算\n\n"
        "使用 Python 3.10+ 标准库，单独复制 solve.py 即可运行。\n\n"
        "    python3 -I solve.py --csv-dir ./batch --out ./result.json\n\n"
        "将同一批次的原始 UTF-8 CSV 放在同一目录，保留已确认的表名、列名、单位和取数范围。"
        f"只读取规则声明的表。{method}"
        "输出按主键组织的整数明细，单位与确认的业务规则一致。"
        "文件已存在或输入无效时停止，退出码为 2。业务口径变化时请重新审查并构建。"
        "这个工具自行计算结果，交付验收需另行执行。\n",
        encoding="utf-8",
    )
    return script
