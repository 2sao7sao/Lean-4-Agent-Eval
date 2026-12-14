"""Derive small, reproducible business challenges from the approved CSV rules."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from ..benchmark_card import validate as validate_card
from ..util import sha256_file
from . import delivery_gate, lean_check
from .checks import load
from .plan import included
from .probe import _variants
from .sources import manifest


@dataclass
class Trial:
    name: str
    split: str
    tables: dict
    edit: str
    reject: bool = False
    invariant: bool = False


def trials(tables, plan):
    yield Trial("original", "dev", tables, "已确认的快照", invariant=True)
    for number, (edit, variant) in enumerate(_variants(tables, plan, representatives=True), 1):
        kind, name = edit["kind"], edit["table"]
        label = "拆分一行并保持总量" if kind == "split_child" else "移除一个可选分组"
        yield Trial(f"edit-{number}", "dev", variant, f"{name} · {label}", invariant=kind == "split_child")

    root = plan["root"]
    rules = plan["tables"]
    # Transfer probes are related to the source snapshot. They never count as blind tasks.
    for name, rule in rules.items():
        if name == root or len(rule["where"]) != 1:
            continue
        field, allowed = next(iter(rule["where"].items()))
        if field in (rule["key"], rule["link"]) or allowed[0] not in rule["require"].get(field, []):
            continue
        if any(plan["measures"][m]["source"].split(".")[0] == name for m in plan["reconcile"]):
            continue
        parent = rules[root]
        keys = {r[parent["key"]] for r in tables[root].rows if included(r, parent)}
        for i, row in enumerate(tables[name].rows):
            if row[rule["link"]] in keys and not included(row, rule):
                moved = deepcopy(tables)
                moved[name].rows[i][field] = allowed[0]
                yield Trial("state-change", "transfer", moved, f"将一条 {name}.{field} 改为纳入状态")
                break
        else:
            continue
        break

    # Swap identifiers consistently across parent and child rows and reverse input order.
    moved = deepcopy(tables)
    for name, table in moved.items():
        column = rules[name]["key" if name == root else "link"]
        if column in rules[name]["where"] or column in rules[name]["require"]:
            raise ValueError("标识还用于业务筛选或枚举，无法安全生成改号试题")
        for row in table.rows:
            row[column] = "next-" + row[column]
        table.rows.reverse()
    yield Trial("rekey", "transfer", moved, "换一组主键，保持关联并反转顺序")
    invalid = deepcopy(tables)
    invalid[root].rows.append(invalid[root].rows[0].copy())
    yield Trial("duplicate", "transfer", invalid, "主表重复主键，必须拒绝且不写结果", True)


def design(bundle, plan, contract_hash, cases, sql):
    family = plan["snapshot_id"]
    card = {
        "schema": "fde-benchmark.v1", "contract_hash": contract_hash,
        "goal": plan["goal"], "scope": plan["scope"], "unit": plan["unit"],
        "baseline": "在相同有效快照上重新执行旧 SQL",
        "metric": "逐键、逐列全对的有效批次数 / 计划有效批次数。另报异常拒绝和过程证据。",
        "visible": ["已审结构化规则", "当次原始 CSV", "已审旧 SQL（仅保留原方案时）"],
        "private": ["参考明细", "评分脚本", "其他试题", "旧 SQL 输出", "差异解释"],
        "attempt_limit": 2, "timeout_seconds": 20,
        "stop": "开发集全对就保留旧查询。有差异才按规则重建一次。任何必测项未通过则停止，禁止修改标准。",
        "review": {"decisions_sha256": sha256_file(bundle / "answers.json"),
                   "intake": "chat" if load(bundle / "evaluation_contract.json").get("intake") else "recorded",
                   "fields": list(plan["measures"]), "derived": plan["derived"]},
        "criteria": [
            {"id": "rows", "stage": "delivery", "rule": "键集、字段集和整数值完全一致，派生关系成立",
             "method": "原表与 SQLite 交叉复算，Python 与 Lean 再核对",
             "evidence": "输出文件、摘要、Lean 检查记录", "counterexample": "漏单、多单或同总额错明细"},
            {"id": "trace", "stage": "trace", "rule": "同一版本，所给输入未改动，无多余输出",
             "method": "在新目录执行，运行器检查退出码、前后文件及摘要",
             "evidence": "子进程记录与目录快照", "counterexample": "程序写了额外文件或重写了输入"},
            {"id": "reject", "stage": "delivery", "rule": "重复主键导致明确拒绝且无输出",
             "method": "退出码 2 并指出主键重复", "evidence": "退出码、诊断与目录快照",
             "counterexample": "崩溃或静默去重"},
        ],
        "cases": [
            {"id": case.name, "split": case.split, "family": family,
             "setup": case.edit, "input_sha256": manifest(case.tables, "csv", sql)["snapshot_id"],
             "checks": ["trace", "reject" if case.reject else "rows"],
             "expected": "reject_duplicate" if case.reject else "exact_rows"}
            for case in cases
        ],
        "lean": {"rows": lean_check.identity(), "release": delivery_gate.identity()},
        "limitations": ["synthetic_transfer", "no_independent_holdout", "no_live_business_kpi"],
    }
    if len({row["input_sha256"] for row in card["cases"]}) != len(cases):
        raise ValueError("生成了重复快照，不能把同一输入重复计数")
    validate_card(card)
    return card
