"""Check an FDE benchmark design before running it. No model calls or grading."""
from __future__ import annotations

import argparse
from pathlib import Path

from .data_contract.checks import load
from .util import sha256_obj


def _require(test, reason):
    if not test:
        raise ValueError(reason)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _names(value, label):
    _require(isinstance(value, list) and value and all(map(_text, value)), label)
    _require(len(set(value)) == len(value), f"{label} 中有重复值")
    return set(value)


def _rows(card, key):
    items = card.get(key)
    _require(isinstance(items, list) and items and all(isinstance(row, dict) for row in items), key)
    _names([row.get("id") for row in items], key + ".id")
    return items


def validate(card):
    _require(isinstance(card, dict) and card.get("schema") == "fde-benchmark.v1", "未知题卡版本")
    for key in ("goal", "scope", "baseline", "metric", "stop"):
        _require(_text(card.get(key)), f"缺少 {key}")
    public = _names(card.get("visible"), "visible")
    private = _names(card.get("private"), "private")
    _require(public.isdisjoint(private), "用户可见材料与评分私有材料重叠")
    for key in ("attempt_limit", "timeout_seconds"):
        _require(type(card.get(key)) is int and card[key] > 0, f"{key} 必须是正整数")
    rules = _rows(card, "criteria")
    ids = {rule["id"] for rule in rules}
    for rule in rules:
        _require(rule.get("stage") in ("clarification", "trace", "delivery", "outcome"), "未知验收阶段")
        for key in ("rule", "evidence", "method", "counterexample"):
            _require(_text(rule.get(key)), f"{rule['id']} 缺少 {key}")
    cases = _rows(card, "cases")
    coverage, splits, family = set(), set(), {}
    for case in cases:
        split, group = case.get("split"), case.get("family")
        _require(split in ("dev", "transfer", "holdout") and _text(group), "缺少分组或未知数据划分")
        _require(_text(case.get("expected")), f"{case['id']} 缺少预期行为")
        refs = _names(case.get("checks"), case["id"] + ".checks")
        _require(refs <= ids, f"{case['id']} 引用了不存在的检查项")
        coverage.update(refs)
        splits.add(split)
        kinds = family.setdefault(group, set())
        kinds.add(split)
        _require("holdout" not in kinds or len(kinds) == 1, "同一任务族同时出现在开发或迁移与盲测中")
    _require(coverage == ids, f"未被用例覆盖的检查项 {sorted(ids - coverage)}")
    _require("dev" in splits, "缺少开发集")
    return {"design_sha256": sha256_obj(card), "cases": len(cases),
            "criteria": len(rules), "splits": sorted(splits)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("card", type=Path)
    try:
        print(validate(load(parser.parse_args().card)))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
