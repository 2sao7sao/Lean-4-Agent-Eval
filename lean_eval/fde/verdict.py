"""Verdict Core v2：保证等级 T0–T3 + 回执 - 裁决。

对齐 Spec `5.4：回执必须属于当前合同。PASS 要求等级达标，匹配的 FAIL / ERROR 任意等级均上报。
缺回执/哈希不符/等级不足 → UNKNOWN。这里只实现可判定的 Python 参考；
Lean 版见 formal/Lean4AgentEval/VerdictV2.lean（MVP 同步提供定义与核心定理）。
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Iterable

TIER_RANK = {"T0": 0, "T1": 1, "T2": 2, "T3": 3}
VERDICTS = {"pass", "fail", "error", "unknown"}


def tier_rank(tier: str) -> int:
    if tier not in TIER_RANK:
        raise ValueError("未知 tier: " + str(tier))
    return TIER_RANK[tier]


@dataclass
class Receipt:
    check_id: str
    verdict: str
    tier: str
    contract_hash: str
    evidence_ids: list[str]
    checker_version: str = "fde-verifier.v0.1"
    diagnostic: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if d["diagnostic"] is None:
            d.pop("diagnostic")
        return d


def judge(contract_hash: str, min_tier: str, receipt: Receipt | None) -> str:
    if receipt is None:
        return "unknown"
    if receipt.verdict not in VERDICTS:
        return "unknown"
    if receipt.contract_hash != contract_hash:
        return "unknown"
    if receipt.verdict == "pass" and tier_rank(receipt.tier) < tier_rank(min_tier):
        return "unknown"
    return receipt.verdict


def aggregate_verdicts(verdicts: Iterable[str]) -> str:
    vs = list(verdicts)
    if not vs:
        return "unknown"
    if any(v == "fail" for v in vs):
        return "fail"
    if any(v == "error" for v in vs):
        return "error"
    if any(v != "pass" for v in vs):
        return "unknown"
    return "pass"


def evaluate_v2(contract_hash: str, requirements: list[dict[str, Any]],
                receipts: dict[str, Receipt | None]) -> dict[str, Any]:
    rows = []
    for req in requirements:
        rid = str(req.get("id"))
        min_tier = str(req.get("min_tier") or "T2")
        receipt = receipts.get(rid)
        verdict = ("unknown" if receipt is not None and receipt.check_id != rid
                   else judge(contract_hash, min_tier, receipt))
        rows.append({"requirement_id": rid, "min_tier": min_tier,
                     "receipt": receipt.to_dict() if receipt else None,
                     "verdict": verdict})
    overall = aggregate_verdicts(r["verdict"] for r in rows)
    return {"overall": overall, "requirements": rows}


def receipt_from_dict(data: dict[str, Any]) -> Receipt:
    return Receipt(
        check_id=str(data.get("check_id") or ""),
        verdict=str(data.get("verdict") or "unknown"),
        tier=str(data.get("tier") or "T0"),
        contract_hash=str(data.get("contract_hash") or ""),
        evidence_ids=list(data.get("evidence_ids") or []),
        checker_version=str(data.get("checker_version") or "unknown"),
        diagnostic=data.get("diagnostic"),
    )
