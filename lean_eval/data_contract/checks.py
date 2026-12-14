"""Executable keyed-result checks shared by reconciliation and the independent grader."""
from __future__ import annotations

import json
from pathlib import Path

from ..util import sha256_file, sha256_obj, write_json


def load(path: Path):
    def unique(pairs):
        result = {}
        for key, val in pairs:
            if key in result:
                raise ValueError(f"JSON 含重复键 {key}")
            result[key] = val
        return result

    def invalid(value):
        raise ValueError(f"非法数值 {value}")

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique, parse_constant=invalid)


def compare(expected, candidate):
    if not isinstance(candidate, dict):
        raise ValueError("提交应是以业务标识为键的 JSON 对象")
    missing = sorted(expected.keys() - candidate.keys())
    extra = sorted(candidate.keys() - expected.keys())
    changes = []
    for key in sorted(candidate.keys() & expected.keys()):
        actual, wanted = candidate[key], expected[key]
        if not isinstance(actual, dict):
            changes.append({"key": key, "issue": "invalid_row"})
            continue
        for label in sorted(actual.keys() | wanted.keys()):
            value = actual.get(label)
            if label not in wanted or label not in actual or type(value) is not int or value != wanted[label]:
                delta = value - wanted[label] if type(value) is int and label in wanted else None
                issue = ("extra_field" if label not in wanted else "missing_field" if label not in actual
                         else "not_integer" if type(value) is not int else "value")
                changes.append({"key": key, "field": label, "issue": issue,
                                "expected": wanted.get(label), "actual": value, "delta": delta})
    return {"match": not (missing or extra or changes), "missing": missing, "extra": extra, "changes": changes}


def totals(result, fields):
    return {label: sum(row[label] for row in result.values()) for label in fields
            if all(type(row.get(label)) is int for row in result.values())}


def reconcile(expected, old, result_key, validation):
    if result_key not in old["columns"]:
        raise ValueError(f"旧 SQL 缺少已约定的结果标识列 {result_key}，请核对输出粒度与映射")
    records = {}
    duplicates = []
    for row in old["rows"]:
        key = row[result_key]
        if type(key) not in (str, int) or not str(key).strip():
            raise ValueError("旧 SQL 的结果标识必须是非空文本或整数")
        key = str(key)
        if key in records:
            duplicates.append(key)
        else:
            records[key] = {c: v for c, v in row.items() if c != result_key}
    if duplicates:
        raise ValueError(f"旧 SQL 输出存在重复标识 {sorted(set(duplicates))[:10]}，不能按单行覆盖，请核对粒度")
    diff = compare(expected, records)
    fields = list(next(iter(expected.values())))
    diff.update(reference_totals=totals(expected, fields), legacy_totals=totals(records, fields),
                fanout_risks=validation["fanout_risks"])
    diff["status"] = "MATCH" if diff["match"] else "DIFFERENT"
    return diff, records


def criteria(fields):
    return [
        {"id": "keys", "rule": "exact_key_set", "evidence": "reference.json",
         "counterexample": "missing_group"},
        {"id": "columns", "rule": "exact_field_set", "fields": fields,
         "evidence": "reference.json", "counterexample": "missing_field"},
        *[{"id": f"exact.{field}", "rule": "equal_integer_per_key", "field": field,
           "evidence": "reference.json", "counterexample": f"change.{field}"} for field in fields],
    ]


def controls(expected):
    key = next(iter(expected))
    # Replace just one row at a time. Large snapshots need only one extra key index.
    candidate = expected.copy()
    del candidate[key]
    results = {"valid": compare(expected, expected)["match"],
               "missing_group": not compare(expected, candidate)["match"]}
    extra = "__outside__"
    while extra in expected:
        extra += "_"
    results["extra_group"] = not compare(expected, {**expected, extra: expected[key]})["match"]
    other = next((k for k, row in expected.items() if row != expected[key]), None)
    if other is not None:
        swapped = {**expected, key: expected[other], other: expected[key]}
        results["same_total_wrong_rows"] = not compare(expected, swapped)["match"]
    candidate[key] = expected[key].copy()
    del candidate[key][next(iter(expected[key]))]
    results["missing_field"] = not compare(expected, candidate)["match"]
    for label in expected[key]:
        candidate[key] = expected[key].copy()
        candidate[key][label] += 1
        results[f"change.{label}"] = not compare(expected, candidate)["match"]
    if not all(results.values()):
        raise ValueError("评分器未通过正反例检查")
    return results


EVIDENCE = ("manifest.json", "answers.json", "data_contract.json", "field_mapping.json", "join_rules.json",
            "validation.json", "ontology.json", "diff.json", "reference.json", "reference.sql",
            "reference_params.json", "legacy_result.json", "controls.json")


CHAT_EVIDENCE = ("intake.json", "verification_plan.json")


def verification_plan(plan, fields):
    """Separate actual checks from supporting arithmetic and human decisions."""
    algebra = []
    for label, (left, op, right) in plan["derived"].items():
        name = "sum_add" if op == "+" else "sum_sub"
        algebra.append({
            "criterion": "exact." + label, "expression": [left, op, right],
            "theorem": "TaskLib.MetricTotals." + name,
            "source": "formal/TaskLib/Algebra/MetricTotals.lean",
            "assumptions": "Two integer measures already aligned to exactly the same entities and unit.",
            "scope": "Arithmetic identity only. No SQL, join or agent proof.",
        })
    return {
        "human_review": {"scope": plan["scope"], "unit": plan["unit"], "reviewer": plan["reviewed_by"],
                         "decisions": ["entity grain", "filters", "conversions", "missing children"],
                         "difference_review": plan["difference_review"]},
        "runtime_checks": criteria(fields), "data_preconditions": "validation.json",
        "formal_model": algebra, "lean_executed_during_build": False,
    }


def contract(out, plan, result_key, ref, snapshot_id, intake=None, *, lean=False):
    evidence = EVIDENCE
    if lean:
        from .lean_check import verify
        checked = verify(ref, ref, plan["derived"])
        if not checked["accepted"]:
            raise ValueError("Lean 拒绝参考结果，不能生成合同")
        write_json(out / "lean_check.json", checked)
        evidence += ("lean_check.json",)
    if intake is not None:
        write_json(out / "intake.json", intake)
        verification = verification_plan(plan, list(next(iter(ref.values()))))
        if lean:
            verification.update(lean_executed_during_build=True, lean_evidence="lean_check.json",
                                lean_checker="DataContract.accepts", require_lean_at_check=True)
        write_json(out / "verification_plan.json", verification)
        evidence += CHAT_EVIDENCE
    body = {
        "schema": "data-eval.v2" if lean else "data-eval.v1", "snapshot_id": snapshot_id, "goal": plan["goal"],
        "scope": plan["scope"], "reviewed_by": plan["reviewed_by"], "unit": plan["unit"],
        "result_key": result_key, "format": "json_object_keyed_by_id",
        "evidence_class": "runtime_check", "requirements": criteria(list(next(iter(ref.values())))),
        "evidence_sha256": {name: sha256_file(out / name) for name in evidence},
    }
    if intake is not None:
        body["intake"] = "chat.v1"
    if lean:
        body["lean_executed_during_build"] = True
        body["require_lean_at_check"] = True
    return {**body, "contract_hash": sha256_obj(body)}


def verified_bundle(bundle, expected_hash=None):
    obj = load(bundle / "evaluation_contract.json")
    if not isinstance(obj, dict):
        raise ValueError("合同格式错误")
    digest = obj.pop("contract_hash", None)
    if digest != sha256_obj(obj) or (expected_hash is not None and expected_hash != digest):
        raise ValueError("合同摘要不一致")
    evidence = EVIDENCE + (CHAT_EVIDENCE if obj.get("intake") == "chat.v1" else ())
    strict = obj.get("schema") == "data-eval.v2"
    if strict:
        if obj.get("require_lean_at_check") is not True or obj.get("lean_executed_during_build") is not True:
            raise ValueError("严格合同缺少 Lean 要求")
        evidence += ("lean_check.json",)
    elif obj.get("schema") != "data-eval.v1" or "require_lean_at_check" in obj:
        raise ValueError("合同版本未知或随附证据已变化")
    if obj.get("intake") not in (None, "chat.v1") or obj.get("evidence_sha256") != {
            name: sha256_file(bundle / name) for name in evidence}:
        raise ValueError("合同版本未知或随附证据已变化")
    ref = load(bundle / "reference.json")
    if not isinstance(ref, dict) or not ref or not isinstance(next(iter(ref.values())), dict):
        raise ValueError("缺少有效的参考结果")
    fields = list(next(iter(ref.values())))
    if (not fields or obj.get("requirements") != criteria(fields) or not compare(ref, ref)["match"]
            or any(row.keys() != set(fields) for row in ref.values())):
        raise ValueError("参考结果或验收规则不完整")
    return digest, ref, strict


def check(bundle, candidate_path, expected_hash=None, *, lean=False):
    digest, ref, strict = verified_bundle(bundle, expected_hash)
    fields = list(next(iter(ref.values())))
    try:
        candidate = load(candidate_path)
        diff = compare(ref, candidate)
    except ValueError as exc:
        return {"verdict": "FAIL", "contract_hash": digest, "reason": str(exc)}
    invalid_row = any(c["issue"] == "invalid_row" for c in diff["changes"])
    complete = not (diff["missing"] or diff["extra"])
    checks = {"keys": complete,
              "columns": complete and not invalid_row and not any(
                  c["issue"] in ("missing_field", "extra_field") for c in diff["changes"])}
    for label in fields:
        checks["exact." + label] = (checks["keys"] and not invalid_row and
                                    not any(c.get("field") == label for c in diff["changes"]))
    result = {"verdict": "PASS" if diff["match"] else "FAIL", "contract_hash": digest,
              "checks": checks, "diff": diff}
    if strict or lean:
        if not all(isinstance(r, dict) and all(type(v) is int for v in r.values()) for r in candidate.values()):
            result["lean"] = {"status": "INVALID_INPUT", "executed": False}
            return result
        from .lean_check import verify
        files = load(bundle / "lean_check.json")["files"] if strict else None
        proof = verify(ref, candidate, load(bundle / "data_contract.json")["derived"], files)
        if proof["accepted"] != diff["match"]:
            raise ValueError("Python 与 Lean 判定不一致，停止验收")
        result["lean"] = {**proof, "executed": True}
    return result
