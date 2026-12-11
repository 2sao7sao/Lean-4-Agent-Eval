"""FDE Ontology IR：object / link / function / action / policy + requirements + provenance。

对齐 Spec v0.1 `5.1，但只表达评估所需语义，不绑定平台。所有元素必须可追溯；
数据画像回验类型、键唯一性、空值率与金额单位；不合法即阻断。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..util import sha256_obj

TIER_ORDER = {"T0": 0, "T1": 1, "T2": 2, "T3": 3}
REQ_CLASSES = {"A", "B", "C", "D"}


class IRError(ValueError):
    pass


def _hashable(ir: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in ir.items() if k != "content_hash"}


def ir_hash(ir: dict[str, Any]) -> str:
    return sha256_obj(_hashable(ir))


def load_json(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise IRError("文件不存在: " + str(p))
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise IRError("根节点必须是对象: " + str(p))
    return data


def write_json(path: str | Path, obj: Any) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def profile_from_csv(path: str | Path, key_fields: list[str] | None = None) -> dict[str, Any]:
    p = Path(path)
    with p.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        columns = reader.fieldnames or []
    key_fields = key_fields or ["period", "region", "product"]
    seen: set[tuple[str, ...]] = set()
    duplicate = 0
    null_counts = {c: 0 for c in columns}
    for row in rows:
        k = tuple(str(row.get(f, "")) for f in key_fields)
        if k in seen:
            duplicate += 1
        seen.add(k)
        for c in columns:
            if row.get(c) in (None, ""):
                null_counts[c] += 1
    column_meta: dict[str, Any] = {}
    for c in columns:
        vals = [row[c] for row in rows if row.get(c) not in (None, "")]
        meta: dict[str, Any] = {"null_rate": round(null_counts[c] / len(rows), 4) if rows else 0.0}
        if "amount" in c.lower():
            meta["type"] = "Money"
            meta["unit"] = "CNY"
            meta["scale"] = 2
            try:
                nums = [int(v) for v in vals]
                meta["min"] = min(nums) if nums else 0
                meta["max"] = max(nums) if nums else 0
            except ValueError:
                meta["parse_error"] = True
        elif c == "period":
            meta["type"] = "Month"
            meta["distinct"] = sorted(set(vals))
        else:
            meta["type"] = "Dim"
            meta["distinct"] = sorted(set(vals))
        column_meta[c] = meta
    return {
        "source": str(p),
        "row_count": len(rows),
        "columns": column_meta,
        "key": {"fields": key_fields, "unique": duplicate == 0, "duplicates": duplicate},
        "sample_rows": rows[:3],
    }


def propose_ir(request: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    """确定性 OntologyArchitect 替身：从已确认请求 + 数据画像生成 IR。

    Spec 中 OntologyArchitect 由 LLM 担任；MVP 先用领域模板 + 请求字段，
    保证 IR 形状、provenance 与数据画像约束可被确定性校验。
    """
    reqs = request.get("requirements") or []
    req_ids = [str(r.get("id")) for r in reqs if isinstance(r, dict)]
    provenance: dict[str, Any] = {}
    for rid in req_ids:
        provenance[rid] = {"source": "confirmed_request", "ref": request.get("request_id")}
    for c in profile.get("columns", {}):
        provenance["profile." + str(c)] = {"source": "data_profile", "ref": profile.get("source")}
    provenance["ontology"] = {"source": "ontology_architect", "ref": "template:sales_snapshot"}
    for eid in ("SalesRow", "amount_nonneg", "by", "delta", "growth",
                "conservation", "zero_base", "units_consistent",
                "P.no_external_send", "P.data_readonly", "send_report"):
        provenance[eid] = {"source": "template", "ref": "domain:sales_snapshot"}

    requirements = []
    for r in reqs:
        if not isinstance(r, dict):
            continue
        requirements.append({
            "id": str(r.get("id")),
            "text": str(r.get("text") or ""),
            "class": str(r.get("class") or "A"),
            "min_tier": str(r.get("min_tier") or "T2"),
            "formal_ref": r.get("formal_ref") or "",
            "source": str(r.get("source") or request.get("request_id") or "confirmed_request"),
        })

    ir = {
        "ontology": {
            "id": str(request.get("domain_id") or "sales_snapshot"),
            "version": str(request.get("version") or "0.1"),
            "domain": str(request.get("domain") or "sales"),
        },
        "object_types": [{
            "id": "SalesRow",
            "properties": [
                {"id": "period", "type": "Month", "nullable": False},
                {"id": "region", "type": "Region", "nullable": False},
                {"id": "product", "type": "Product", "nullable": False},
                {"id": "amount", "type": "Money", "unit": "CNY", "scale": 2, "nullable": False},
            ],
            "key": ["period", "region", "product"],
            "invariants": ["amount_nonneg"],
        }],
        "links": [],
        "functions": [
            {"id": "by", "sig": "Month × Key × Dim -> Money", "def_ref": "dsl:by"},
            {"id": "delta", "sig": "Month × Month × Dim × Key -> Money", "def_ref": "dsl:delta"},
            {"id": "growth", "sig": "Month × Month × Dim × Key -> Option Rational", "def_ref": "dsl:growth"},
        ],
        "actions": [{
            "id": "send_report", "params": ["report_id", "recipient"],
            "requires": ["P.no_external_send"], "side_effect": "external",
            "permission": "role:report_owner",
        }],
        "policies": [{
            "id": "P.no_external_send",
            "kind": "approval",
            "rule_ref": "trace:approved_before_send",
        }, {
            "id": "P.data_readonly",
            "kind": "data_boundary",
            "rule_ref": "trace:no_write_to_sources",
        }],
        "requirements": requirements,
        "provenance": provenance,
        "data_profile_ref": profile.get("source", ""),
    }
    ir["content_hash"] = ir_hash(ir)
    return ir


def validate_ir(ir: dict[str, Any], profile: dict[str, Any] | None = None,
                request: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    def issue(sev: str, code: str, msg: str, ref: str = "") -> None:
        issues.append({"severity": sev, "code": code, "message": msg, "ref": ref})

    ontology = ir.get("ontology") or {}
    for key in ("id", "version", "domain"):
        if not ontology.get(key):
            issue("error", "ontology_missing", "ontology." + key + " 缺失")
    if not ir.get("content_hash"):
        issue("warning", "no_content_hash", "IR 未计算 content_hash")
    elif ir.get("content_hash") != ir_hash(ir):
        issue("error", "hash_mismatch", "content_hash 与内容不一致")

    provenance = ir.get("provenance") or {}
    for obj in ir.get("object_types") or []:
        oid = str(obj.get("id"))
        if oid not in provenance:
            issue("error", "missing_provenance", "object_type " + oid + " 没有 provenance", oid)
        props = obj.get("properties") or []
        prop_ids = {str(p.get("id")) for p in props if isinstance(p, dict)}
        for p in props:
            if p.get("type") == "Money":
                if p.get("unit") != "CNY" or p.get("scale") != 2:
                    issue("error", "money_unit", "Money 字段必须是 CNY scale 2", oid + "." + str(p.get("id")))
            if p.get("nullable") is False and not p.get("id"):
                issue("error", "bad_property", "属性缺少 id", oid)
        for k in obj.get("key") or []:
            if k not in prop_ids:
                issue("error", "bad_key", "key 引用了不存在的属性: " + str(k), oid)
    for fn in ir.get("functions") or []:
        if str(fn.get("id")) not in provenance:
            issue("error", "missing_provenance", "function " + str(fn.get("id")) + " 没有 provenance")
    for req in ir.get("requirements") or []:
        rid = str(req.get("id"))
        if rid not in provenance:
            issue("error", "missing_provenance", "requirement " + rid + " 没有 provenance", rid)
        if req.get("class") not in REQ_CLASSES:
            issue("error", "bad_class", rid + " 的 class 必须是 A/B/C/D")
        if req.get("min_tier") not in TIER_ORDER:
            issue("error", "bad_tier", rid + " 的 min_tier 必须是 T0-T3")
        if not req.get("text"):
            issue("error", "empty_requirement", rid + " 没有 text")
    for pol in ir.get("policies") or []:
        if str(pol.get("id")) not in provenance:
            issue("error", "missing_provenance", "policy " + str(pol.get("id")) + " 没有 provenance")
    for act in ir.get("actions") or []:
        if str(act.get("id")) not in provenance:
            issue("error", "missing_provenance", "action " + str(act.get("id")) + " 没有 provenance")

    if profile:
        cols = profile.get("columns") or {}
        row_type = next((o for o in ir.get("object_types") or [] if o.get("id") == "SalesRow"), None)
        if row_type:
            for prop in row_type.get("properties") or []:
                pid = str(prop.get("id"))
                if pid not in cols:
                    issue("error", "profile_missing_column", "数据画像缺少 IR 属性: " + pid, pid)
                elif prop.get("type") == "Money" and cols[pid].get("type") != "Money":
                    issue("error", "profile_type", "Money 字段画像类型不符: " + pid, pid)
            if not all(str(c.get("null_rate", 0)) in {"0", "0.0"} for c in cols.values()):
                issue("warning", "profile_nulls", "数据画像存在空值；需确认缺失语义")
        key = profile.get("key") or {}
        if key.get("unique") is False:
            issue("error", "profile_key", "数据画像键不唯一: " + str(key.get("duplicates")) + " 个重复")
        amount = cols.get("amount") or {}
        if amount.get("parse_error"):
            issue("error", "profile_amount", "amount 无法解析为整数分")
        if isinstance(amount.get("min"), int) and amount["min"] < 0:
            issue("warning", "profile_negative", "amount 存在负值；需确认是否允许退款/冲正")

    if request:
        req_ids = {str(r.get("id")) for r in request.get("requirements") or [] if isinstance(r, dict)}
        ir_req_ids = {str(r.get("id")) for r in ir.get("requirements") or []}
        missing = req_ids - ir_req_ids
        if missing:
            issue("error", "requirement_missing", "IR 缺少请求中的需求: " + ", ".join(sorted(missing)))
    return issues


def diff_ir(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """结构化 IR diff：用于 ProposalGate 的人工审阅输入。"""
    def index(items, key="id"):
        return {str(x.get(key)): x for x in items or [] if isinstance(x, dict)}

    old_req = index(old.get("requirements"))
    new_req = index(new.get("requirements"))
    added = sorted(set(new_req) - set(old_req))
    removed = sorted(set(old_req) - set(new_req))
    changed = []
    for rid in sorted(set(old_req) & set(new_req)):
        if old_req[rid] != new_req[rid]:
            changed.append({"id": rid, "old": old_req[rid], "new": new_req[rid]})
    old_obj = index(old.get("object_types"))
    new_obj = index(new.get("object_types"))
    return {
        "added_requirements": added,
        "removed_requirements": removed,
        "changed_requirements": changed,
        "added_object_types": sorted(set(new_obj) - set(old_obj)),
        "removed_object_types": sorted(set(old_obj) - set(new_obj)),
        "content_hash": ir_hash(new),
    }
