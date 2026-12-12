"""Evidence for a review, never approval based on a name or a value match."""
from __future__ import annotations

import re
from collections import Counter

from .sources import empty


def key_stem(column):
    return re.sub(r"(?i)(?:^id$|[_ ](?:id|key|ref|code|no|number)|编号|编码|单号)$", "", column).lower()


def identifier(column):
    return column.lower() != key_stem(column)


def profile(tables):
    profiles, values = {}, {}
    for name, table in tables.items():
        profiles[name] = {}
        for column in table.columns:
            counts = Counter(str(row[column]) for row in table.rows if not empty(row[column]))
            nulls = len(table.rows) - sum(counts.values())
            unique = bool(counts) and len(counts) == len(table.rows)
            values[name, column] = counts
            profiles[name][column] = {
                "nulls": nulls, "distinct": len(counts), "unique_nonempty": unique,
                "declared_primary": table.primary == [column],
                "declared_parent": table.foreign.get(column),
                "identifier_hint": identifier(column),
                "storage_types": sorted({type(row[column]).__name__ for row in table.rows}),
            }
    return profiles, values


def discover(tables, snapshot_id):
    profiles, values = profile(tables)
    joins = []
    for (child, col), counts in values.items():
        for (parent, key), parents in values.items():
            if child == parent:
                continue
            declared = tables[child].foreign.get(col) == f"{parent}.{key}"
            unique = profiles[parent][key]["unique_nonempty"]
            same = col.casefold() == key.casefold()
            stem = key_stem(col) == key_stem(key) and bool(key_stem(col))
            if not declared and not (unique and (identifier(key) or same or stem or tables[parent].primary == [key])):
                continue
            overlap = counts.keys() & parents.keys()
            if not declared and not (overlap and (same or stem or len(overlap) == len(counts))):
                continue
            joins.append({
                "child": f"{child}.{col}", "parent": f"{parent}.{key}",
                "cardinality": "many_to_one" if unique else "unverified",
                "declared": declared, "matching_name": same or stem,
                "matching_distinct": len(overlap), "unmatched_distinct": len(counts) - len(overlap),
                "max_children": max(counts.values(), default=0),
                "nulls": profiles[child][col]["nulls"], "status": "candidate",
            })
    # Propose a single root only when it explains relationships to every other table.
    candidates = []
    for name, table in tables.items():
        for key in table.columns:
            matches = [j for j in joins if j["parent"] == f"{name}.{key}"
                       and (j["declared"] or j["matching_name"] or j["max_children"] > 1)]
            if len({j["child"].split(".")[0] for j in matches}) == len(tables) - 1:
                candidates.append((name, key, matches))
    root, parent_key, links = candidates[0] if len(candidates) == 1 else (None, None, [])
    options, mappings, questions = {}, [], []
    for name, table in tables.items():
        matches = [j for j in links if j["child"].split(".")[0] == name]
        link = matches[0]["child"].split(".")[1] if len(matches) == 1 else None
        keys = [c for c in table.columns if profiles[name][c]["unique_nonempty"]
                and identifier(c) and c != link]
        key = table.primary[0] if len(table.primary) == 1 else keys[0] if len(keys) == 1 else None
        item = {"key": parent_key if name == root else key, "rename": {}, "where": {}, "require": {}}
        if name != root:
            item.update(link=link, missing=None)
        if len(matches) > 1:
            options_text = "、".join(j["child"] for j in matches)
            questions.append({"id": f"link.{name}", "question": f"{options_text} 都能关联主表，业务使用哪一列？"})
        options[name] = item
        for c in table.columns:
            mappings.append({"source": f"{name}.{c}", "target": parent_key if c == link else c,
                             "status": "candidate", "evidence": profiles[name][c]})
            if re.search(r"(?i)amount|total|price|qty|quantity|units|fen|yuan|cents|boxes|opening|金额|数量|单价", c):
                questions.append({"id": f"unit.{name}.{c}", "question": f"{name}.{c} 用什么单位？需要按多少倍换算？"})
            if re.search(r"(?i)state|status|currency|状态|币种", c):
                questions.append({"id": f"filter.{name}.{c}", "question": f"{name}.{c} 哪些值纳入计算，哪些值出现就应阻断？"})
        suggested = f"候选唯一键为 {item['key']}。" if item["key"] else "请指定唯一键。"
        if name != root:
            suggested += (f"是否通过 {link} 关联？" if link else "请指定关联列。") + "缺少明细时按零计算还是阻断？"
        questions.append({"id": f"grain.{name}", "question": f"{name} 每行代表什么？{suggested}"})
    questions.extend([
        {"id": "root", "question": "要按哪个对象逐项验收？请核对主表、输出标识、关联方向与重名字段。"},
        {"id": "scope", "question": "这个快照覆盖什么范围？跨期事件按哪个时点归属？"},
        {"id": "measures", "question": "结果有哪些指标？分别从哪列汇总、如何加减、如何与主表对账？"},
        {"id": "legacy_input", "question": "旧 SQL 使用原表还是字段统一后的表？输出单位是否已经一致？"},
        {"id": "reviewed_by", "question": "请记录口径的确认来源。样例配置只代表模拟假设。"},
    ])
    template = {
        "snapshot_id": snapshot_id, "goal": None, "scope": None, "unit": None, "reviewed_by": None,
        "legacy_input": "raw", "root": root, "tables": options,
        "measures": {}, "derived": {}, "reconcile": {}, "difference_review": None,
    }
    return profiles, mappings, joins, questions, template
