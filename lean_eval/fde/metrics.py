"""FDE 指标：TaskLib Reuse Ratio / Correction Rounds / Strict Soundness@k。"""
from __future__ import annotations

from typing import Any


def tasklib_reuse_ratio(proof_report: dict[str, Any] | None, explicit: float | None = None) -> float | None:
    if explicit is not None:
        return max(0.0, min(1.0, float(explicit)))
    if not proof_report:
        return None
    tasklib = proof_report.get("tasklib") or {}
    modules = tasklib.get("modules") or []
    theorems = proof_report.get("theorems") or []
    if not modules or not theorems:
        return None
    # MVP：领域证明引入 TaskLib 模块即视为完全复用（生产应按依赖常量精确统计）
    return 1.0


def build_fde_metrics(loop_report: dict[str, Any] | None = None,
                      proof_report: dict[str, Any] | None = None,
                      reuse_ratio: float | None = None) -> dict[str, Any]:
    ratio = tasklib_reuse_ratio(proof_report, reuse_ratio)
    rounds = None
    if loop_report:
        rounds = int(loop_report.get("rounds") or 0)
    theorems = list((proof_report or {}).get("theorems") or [])
    return {
        "tasklib_reuse_ratio": ratio,
        "correction_rounds": rounds,
        "converged": bool((loop_report or {}).get("converged")),
        "t3_theorems": len(theorems) if (proof_report or {}).get("tier") == "T3" else 0,
        "strict_soundness": 1.0 if (proof_report or {}).get("status") == "proved" else 0.0,
    }
