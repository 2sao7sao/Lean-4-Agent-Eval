"""M3：TaskLib Harvest 门禁（通用引理反哺）。

候选引理必须：通过 Lean 编译（可选）、无 sorry/axiom/native_decide、有文档、
去客户化、命名不与现有 TaskLib 冲突，且显式标记为 reusable。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


FORBIDDEN = ("sorry", "admit", "native_decide", "axiom")
CUSTOMER_MARKERS = ("acme", "customer_", "客户", "内部项目", "project_x")


@dataclass
class HarvestCandidate:
    lemma_name: str
    code: str
    source_task: str = ""
    imports: list[str] = field(default_factory=list)
    reusable: bool = True
    compiled: bool | None = None


@dataclass
class HarvestDecision:
    lemma_name: str
    accepted: bool
    checks: dict[str, bool]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"lemma_name": self.lemma_name, "accepted": self.accepted,
                "checks": self.checks, "reason": self.reason}


class HarvestGate:
    def __init__(self, existing_names: set[str] | None = None):
        self.existing_names = existing_names or set()

    def review(self, candidate: HarvestCandidate) -> HarvestDecision:
        code = candidate.code
        checks = {
            "has_lemma": bool(re.search(r"^\s*(theorem|lemma)\s+" + re.escape(candidate.lemma_name) + r"\b", code, re.M)),
            "no_forbidden": not any(re.search(r"\b" + w + r"\b", code) for w in FORBIDDEN),
            "has_doc": bool(re.search(r"/-|--", code)),
            "anonymized": not any(marker.lower() in code.lower() for marker in CUSTOMER_MARKERS),
            "unique_name": candidate.lemma_name not in self.existing_names,
            "reusable": candidate.reusable,
            "compiled": candidate.compiled is True,
        }
        failed = [name for name, ok in checks.items() if not ok and name != "compiled"]
        # compiled 未知时允许进入人工复核，不自动入仓
        accepted = not failed and candidate.compiled is True
        reason = "ok" if accepted else ("未通过: " + ", ".join(failed) if failed else "缺少 Lean 编译证据")
        return HarvestDecision(candidate.lemma_name, accepted, checks, reason)

    def harvest(self, candidate: HarvestCandidate, out_dir: str | Path) -> HarvestDecision:
        decision = self.review(candidate)
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        if decision.accepted:
            (out / (candidate.lemma_name + ".lean")).write_text(candidate.code, encoding="utf-8")
        return decision
