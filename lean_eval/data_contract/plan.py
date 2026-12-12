"""Validate an explicit, single-root aggregation plan and its data assumptions."""
from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal

from .sources import empty, names


class Clarify(ValueError):
    """A decision is missing or outside the supported language."""


class InvalidData(ValueError):
    """A confirmed data precondition is false."""


def require(condition, message):
    if not condition:
        raise Clarify(message)


def shape(obj, keys, path):
    require(isinstance(obj, dict), f"{path} 需要 JSON 对象")
    require(obj.keys() == set(keys), f"{path} 缺少或不支持的字段 {sorted(set(keys) ^ obj.keys())}")


def validate(plan, tables, snapshot_id):
    shape(plan, ["snapshot_id", "goal", "scope", "unit", "reviewed_by", "legacy_input", "root",
                 "tables", "measures", "derived", "reconcile", "difference_review"], "answers")
    require(plan["snapshot_id"] == snapshot_id, "表或旧 SQL 已改变，请重新核对快照和口径")
    for key in ("goal", "scope", "unit", "reviewed_by"):
        require(isinstance(plan[key], str) and plan[key].strip(), f"请填写 {key}")
    root = plan["root"]
    require(isinstance(root, str) and root in tables, "请选择一个结果主表 root")
    require(plan["legacy_input"] in ("raw", "mapped"), "请确认旧 SQL 读取 raw 还是 mapped")
    shape(plan["tables"], tables, "tables")
    root_key = None
    for name in [root, *[t for t in tables if t != root]]:
        table = tables[name]
        item = plan["tables"][name]
        shape(item, ["key", "rename", "where", "require"] + ([] if name == root else ["link", "missing"]), name)
        require(item["key"] in table.columns, f"{name} 需要有效单列主键 key")
        aliases = item["rename"]
        require(isinstance(aliases, dict) and aliases.keys() <= set(table.columns), f"{name}.rename 含未知列")
        if name == root:
            root_key = aliases.get(item["key"], item["key"])
        else:
            require(item["link"] in table.columns, f"{name} 需要关联主表的列 link")
            require(item["missing"] in ("zero", "reject"), f"{name} 缺少匹配行按零计算还是阻断？")
            require(aliases.get(item["link"], root_key) == root_key, f"{name} 关联列的统一名称必须与主键一致")
        names([target(plan, name, c) for c in table.columns], name + " 统一列")
        for rule in ("require", "where"):
            conditions = item[rule]
            require(isinstance(conditions, dict) and conditions.keys() <= set(table.columns),
                    f"{name}.{rule} 引用了未知字段")
            for column, choices in conditions.items():
                require(isinstance(choices, list) and choices and all(
                    isinstance(s, str) and s.strip() for s in choices), f"{name}.{column} 需要非空字符串列表")

    for key in ("measures", "derived", "reconcile"):
        require(isinstance(plan[key], dict), f"{key} 必须是对象")
    measures = plan["measures"]
    require(measures, "请指定至少一个基础指标及其输入单位换算倍数")
    names([root_key, *measures, *plan["derived"]], "结果字段")
    require(plan["reconcile"].keys() <= measures.keys(), "对账必须指定已有的基础指标")
    factors = {}
    used = {root}
    for kind in ("measures", "reconcile"):
        for label, rule in plan[kind].items():
            shape(rule, ["source", "factor", "allow_negative"], f"{kind}.{label}")
            source, factor = rule["source"], rule["factor"]
            require(isinstance(source, str) and source.count(".") == 1, "source 需要 表名.字段名")
            name, col = source.split(".")
            require(name in tables and col in tables[name].columns, f"未知字段 {source}")
            item = plan["tables"][name]
            require(col not in (item["key"], item.get("link")), f"{source} 是标识，不能作为金额或数量")
            require(col not in item["where"], f"{source} 同时参与换算与过滤，请先在快照中分开这两列")
            require(type(factor) is int and 0 < factor <= 10**9, f"{source} 需要明确正整数换算倍数")
            require(type(rule["allow_negative"]) is bool, f"{source} 是否允许负数？")
            require(factors.setdefault(source, rule) == rule, f"{source} 存在冲突的换算或符号规则")
            if kind == "reconcile":
                require(name == root, f"{source} 对账字段必须在主表")
            used.add(name)
    require(used == tables.keys(), "存在未使用的子表，请明确指标或缩小选表范围")
    for label, expr in plan["derived"].items():
        require(isinstance(expr, list) and len(expr) == 3 and all(isinstance(v, str) for v in expr)
                and expr[0] in measures and expr[1] in ("+", "-") and expr[2] in measures,
                f"{label} 仅支持两个基础指标相加或相减")
    return root_key, factors


def target(plan, name, column):
    item = plan["tables"][name]
    if column == item.get("link"):
        root = plan["tables"][plan["root"]]
        return root["rename"].get(root["key"], root["key"])
    return item["rename"].get(column, column)


def scaled(value, factor, source):
    # SQLite REAL has lost decimal precision. Require an exact text or integer source.
    if type(value) not in (str, int) or not re.fullmatch(r"[+-]?[0-9]{1,30}(?:\.[0-9]{1,30})?", str(value)):
        raise InvalidData(f"{source} 需要十进制文本或整数，无法精确换算")
    n, d = Decimal(value).as_integer_ratio()
    quotient, remainder = divmod(n * factor, d)
    if remainder or abs(quotient) > 2**63 - 1:
        raise InvalidData(f"{source} 精度或范围超限，不能舍入")
    return quotient


def normalize(tables, plan, factors):
    root = plan["root"]
    mapped, fields, joins, counts, retained = {}, [], [], {}, {}
    for name, table in tables.items():
        rule = plan["tables"][name]
        keys = set()
        normalized = []
        counts[name] = Counter()
        for col in table.columns:
            source = f"{name}.{col}"
            fields.append({"source": source, "target": target(plan, name, col),
                           "factor": factors.get(source, {}).get("factor"),
                           "allow_negative": factors.get(source, {}).get("allow_negative"),
                           "unit": plan["unit"] if source in factors else None,
                           "status": "reviewed", "evidence": f"answers.json#/tables/{name}"})
        for line, row in enumerate(table.rows, 1):
            for col in {rule["key"], *rule["require"], *rule["where"], *([rule["link"]] if name != root else [])}:
                if empty(row[col]):
                    raise InvalidData(f"{name}.{col} 第 {line} 条记录为空")
            key = str(row[rule["key"]])
            if type(row[rule["key"]]) not in (int, str) or key in keys:
                raise InvalidData(f"{name}.{rule['key']} 主键重复或类型无效，记录 {line}")
            keys.add(key)
            for col, choices in rule["require"].items():
                if str(row[col]) not in choices:
                    raise InvalidData(f"{name}.{col} 第 {line} 条不在允许值内")
            values = {}
            for col, value in row.items():
                source = f"{name}.{col}"
                if source in factors:
                    value = scaled(value, factors[source]["factor"], source)
                    if value < 0 and not factors[source]["allow_negative"]:
                        raise InvalidData(f"{source} 第 {line} 条不允许负数")
                elif col in (rule["key"], rule.get("link"), *rule["where"]):
                    if type(value) not in (str, int):
                        raise InvalidData(f"{source} 只能用文本或整数标识")
                    value = str(value)
                values[target(plan, name, col)] = value
            normalized.append(values)
            if included(row, rule):
                group = str(row[rule["key"] if name == root else rule["link"]])
                counts[name][group] += 1
        mapped[name] = normalized
        retained[name] = {"input": len(table.rows), "after_filters": sum(counts[name].values())}
    root_keys = {str(r[plan["tables"][root]["key"]]) for r in tables[root].rows}
    if not counts[root]:
        raise InvalidData("主表筛选后没有可验收对象，请核对筛选条件与快照")
    for name, rule in plan["tables"].items():
        if name == root:
            continue
        raw_links = Counter(str(r[rule["link"]]) for r in tables[name].rows)
        orphans = raw_links.keys() - root_keys
        if orphans:
            raise InvalidData(f"{name}.{rule['link']} 有 {len(orphans)} 个关联键找不到主表记录")
        absent = counts[root].keys() - counts[name].keys()
        if absent and rule["missing"] == "reject":
            raise InvalidData(f"{name} 筛选后缺少 {len(absent)} 个主表对象的明细")
        joins.append({"child": f"{name}.{rule['link']}", "parent": f"{root}.{plan['tables'][root]['key']}",
                      "cardinality": "many_to_one", "orphan_policy": "reject", "missing": rule["missing"],
                      "missing_groups": len(absent), "max_children": max(raw_links.values(), default=0),
                      "plan": "aggregate_before_left_join", "status": "reviewed"})
    fanout = []
    for key in sorted(counts[root]):
        sizes = {n: c[key] for n, c in counts.items() if n != root}
        if sum(size > 1 for size in sizes.values()) >= 2:
            fanout.append({"key": key, "filtered_children": sizes})
    return mapped, fields, joins, {"rows": retained, "fanout_risks": fanout}


def included(row, rule):
    return all(str(row[c]) in allowed for c, allowed in rule["where"].items())
