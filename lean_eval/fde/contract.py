"""合同冻结 / 强弱比较 / ProposalGate。

* freeze：只有 FidelityReport G1–G9 全部 PASS 且人工确认 digest 匹配才冻结。
* classify：合同 ensures 集合比较 -> equivalent / strengthen / weaken / incomparable / unknown。
* ProposalGate：等价/加强可进入人工审阅；weaken/incomparable/unknown 自动阻断，
  对应“不得自动放宽合同”的机器检查（Spec `5.4 / `5.6）。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..util import sha256_obj, write_json, write_text
from .dsl import load_dsl
from .ir import diff_ir, load_json


class ContractError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def freeze_contract(report_path: str | Path, confirmation_path: str | Path,
                    out_path: str | Path) -> dict[str, Any]:
    report = load_json(report_path)
    conf = load_json(confirmation_path)
    blocked = list(report.get("blocked_gates") or [])
    if not report.get("freeze_ready") or blocked:
        raise ContractError("fidelity report 未就绪，blocked: " + ", ".join(blocked))
    digest = report.get("contract_digest")
    if conf.get("contract_digest") != digest or not conf.get("approved"):
        raise ContractError("人工确认 digest 不匹配或未批准")
    gates = {g["id"]: g["verdict"] for g in report.get("gates") or []}
    contract = {
        "schema": "contract.frozen.v0.1",
        "contract_id": "contract:" + str(report.get("request_id")),
        "contract_hash": "",
        "fidelity_report_hash": report.get("report_hash"),
        "bundle_hash": report.get("bundle_hash"),
        "spec_hash": report.get("spec_hash"),
        "ir_hash": report.get("ir_hash"),
        "request_id": report.get("request_id"),
        "evidence_tier": report.get("tier"),
        "intent_confirmed": True,
        "human_confirmation": {
            "reviewer": conf.get("reviewer"),
            "contract_digest": digest,
            "note": conf.get("note", ""),
        },
        "gates": gates,
        "ensures": report.get("ensures") or [],
        "requirements": report.get("requirements") or [],
        "frozen_at": _now(),
    }
    contract["contract_hash"] = sha256_obj({k: v for k, v in contract.items() if k != "frozen_at"})
    write_json(out_path, contract)
    return contract


def load_ensures_from_spec(path: str | Path) -> set[str]:
    spec, _ = load_dsl(path)
    return set((spec.get("ensures") or {}).keys())


def load_ensures_from_contract(path: str | Path) -> set[str]:
    contract = load_json(path)
    return set(contract.get("ensures") or [])


def classify_change(old_ensures: set[str], new_ensures: set[str]) -> str:
    if old_ensures == new_ensures:
        return "equivalent"
    if new_ensures > old_ensures:
        return "strengthen"
    if new_ensures < old_ensures:
        return "weaken"
    return "incomparable"


def contract_diff(old_path: str | Path, new_path: str | Path,
                  old_is_contract: bool = False) -> dict[str, Any]:
    old = load_ensures_from_contract(old_path) if old_is_contract else load_ensures_from_spec(old_path)
    new = load_ensures_from_spec(new_path)
    cls = classify_change(old, new)
    return {
        "from": str(old_path), "to": str(new_path),
        "old_ensures": sorted(old), "new_ensures": sorted(new),
        "class": cls,
        "requires_human_approval": cls in {"weaken", "incomparable", "unknown"},
        "evidence_tier": "T2",
    }


def review_proposal(proposal_path: str | Path) -> dict[str, Any]:
    p = load_json(proposal_path)
    kind = str(p.get("kind") or "contract")
    decision: dict[str, Any] = {
        "proposal_id": p.get("proposal_id"),
        "kind": kind,
        "decision": "blocked",
        "reason": "",
        "class": "unknown",
        "requires_human_approval": True,
    }
    if kind == "contract":
        base = p.get("base_contract")
        candidate = p.get("candidate_spec")
        if not base or not candidate:
            decision["reason"] = "contract proposal 需要 base_contract 与 candidate_spec"
            return decision
        base_ensures = set(load_json(base).get("ensures") or [])
        candidate_ensures = load_ensures_from_spec(candidate)
        cls = classify_change(base_ensures, candidate_ensures)
        decision["class"] = cls
        decision["old_ensures"] = sorted(base_ensures)
        decision["new_ensures"] = sorted(candidate_ensures)
        if cls == "equivalent":
            decision.update(decision="allowed", reason="合同等价，可进入常规审阅", requires_human_approval=False)
        elif cls == "strengthen":
            decision.update(decision="allowed", reason="合同加强；需人工审阅批准", requires_human_approval=True)
        else:
            decision.update(decision="blocked",
                            reason="合同 " + cls + "：自动门禁拒绝；只能走人工提案与单独批准流程",
                            requires_human_approval=True)
    elif kind == "ontology":
        base = p.get("base_ontology")
        candidate = p.get("candidate_ontology")
        if not base or not candidate:
            decision["reason"] = "ontology proposal 需要 base_ontology 与 candidate_ontology"
            return decision
        old = load_json(base)
        new = load_json(candidate)
        diff = diff_ir(old, new)
        decision["diff"] = diff
        if diff.get("removed_requirements"):
            decision.update(decision="blocked", reason="删除了需求条款，必须人工批准并走合同升版",
                            requires_human_approval=True)
        elif diff.get("changed_requirements"):
            decision.update(decision="blocked", reason="需求语义发生变化，自动门禁拒绝",
                            requires_human_approval=True)
        else:
            decision.update(decision="allowed", reason="仅新增/无需求删除；进入人工审阅",
                            requires_human_approval=True)
    else:
        decision["reason"] = "未知 proposal kind: " + kind
    return decision
