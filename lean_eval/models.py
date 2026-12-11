"""lean_eval.models — 数据模型（Check / Candidate / TaskEval）。

刻意保持轻量：所有模型都能 to_dict() 成 JSON，便于报告与证书。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Check:
    """一条检查结果。severity=error 的检查是"硬门禁"，任一失败即未通过验证。"""

    check_id: str
    kind: str  # static | rule | lean | trace
    severity: str  # error | warning | info
    passed: bool
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.check_id,
            "kind": self.kind,
            "severity": self.severity,
            "passed": self.passed,
            "message": self.message,
        }
        if self.details:
            out["details"] = self.details
        return out


@dataclass
class Candidate:
    """从 trace 中抽取出的一个候选产物（通常是 Lean 证明代码）。"""

    text: str
    source: str  # final.proof / final_answer / assistant_message[N] / tool_call:write
    index: int
    is_final: bool = False
    hash: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_text: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {
            "source": self.source,
            "index": self.index,
            "is_final": self.is_final,
            "hash": self.hash,
            "chars": len(self.text),
        }
        if self.details:
            out["details"] = self.details
        if include_text:
            out["text"] = self.text
        return out


@dataclass
class TaskEval:
    """一个 task 的一条 trace 的完整评估结果。"""

    task_id: str
    trace_id: str
    tags: list[str]
    verified: bool
    score: float
    trust: str  # kernel | static | unverified
    gates: list[Check]
    warnings: list[Check]
    candidate: Candidate | None
    lean: dict[str, Any]
    trace_stats: dict[str, Any]
    suggestions: list[str]
    evidence: dict[str, Any]

    def to_dict(self, include_candidate: bool = True) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "trace_id": self.trace_id,
            "tags": list(self.tags),
            "verified": self.verified,
            "trust": self.trust,
            "score": round(self.score, 2),
            "gates": [g.to_dict() for g in self.gates],
            "warnings": [w.to_dict() for w in self.warnings],
            "candidate": self.candidate.to_dict() if self.candidate else None,
            "lean": self.lean,
            "trace_stats": self.trace_stats,
            "suggestions": list(self.suggestions),
            "evidence": self.evidence,
        }
