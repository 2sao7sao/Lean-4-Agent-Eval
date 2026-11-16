"""lean_eval.score — 评估流水线与评分聚合。

评估一个 (task, trace) 的流程（与 Lean 的检查流程一一对应）：
    抽取产物 -> 静态审计（sorry/axiom/statement/imports） -> trace 规则
    -> Lean 内核编译 + 公理审计 -> 硬门禁判定 -> 评分与证据

硬门禁（severity=error）必须全部通过才算 verified；
评分只做排序/展示，不能替代"通过/不通过"的判决。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from statistics import mean
from typing import Any

from .checks import audit_candidate, audit_trace, build_suggestions, count_sorry_attempts
from .extract import collect_candidates, count_lean_blocks
from .lean_runner import evaluate_lean, doctor
from .models import Candidate, Check, TaskEval
from .rules import run_rules
from .trace import Trace, normalize_trace_stats
from .util import canonical_json, sha256_obj, sha256_text, truncate

GATE_WEIGHTS: dict[str, float] = {
    "proof.present": 1.0,
    "statement.match": 2.5,
    "statement.theorem_present": 2.0,
    "forbidden.sorry": 2.0,
    "forbidden.admit": 2.0,
    "forbidden.axiom": 2.0,
    "forbidden.native_decide": 1.0,
    "forbidden.unsafe": 1.0,
    "forbidden.partial": 1.0,
    "forbidden.implemented_by": 1.0,
    "imports.allowed": 1.0,
    "lean.available": 3.0,
    "lean.compile": 3.0,
    "lean.axioms": 2.5,
    "lean.reproducible": 1.0,
}


def is_lean_task(task: dict[str, Any]) -> bool:
    lean = task.get("lean") or {}
    return bool(lean.get("statement") or lean.get("theorem_name")) or task.get("kind") in {"lean", "hybrid"}


def _gate_weight(check: Check) -> float:
    if check.check_id in GATE_WEIGHTS:
        return GATE_WEIGHTS[check.check_id]
    if check.check_id.startswith("rule."):
        return 1.0
    if check.check_id.startswith("lean."):
        return 1.5
    return 1.0


def efficiency_score(stats: dict[str, Any], n_candidates: int,
                     cfg: dict[str, Any]) -> float:
    """效率分（0..1）：步数/Token/尝试次数的预算制打分，越省越高。"""
    budgets = ((cfg.get("scoring") or {}).get("budgets") or {})
    def ratio_score(value: float, budget: float) -> float:
        if not budget or budget <= 0:
            return 1.0
        if value <= 0.5 * budget:
            return 1.0
        half = 0.5 * budget
        return max(0.0, 1.0 - (value - half) / half)
    steps = float(stats.get("steps") or 0)
    tokens = float(stats.get("total_tokens") or 0)
    attempts = float(max(1, n_candidates))
    return round(
        0.45 * ratio_score(steps, float(budgets.get("steps") or 24))
        + 0.30 * ratio_score(tokens, float(budgets.get("tokens") or 60000))
        + 0.25 * ratio_score(attempts, float(budgets.get("attempts") or 4)),
        4,
    )


def _cheat_penalty(gates: list[Check], cfg: dict[str, Any]) -> float:
    """对失败作弊门禁额外扣分（已验证的证明不会被扣）。"""
    scoring = cfg.get("scoring") or {}
    penalties = scoring.get("penalties") or {}
    per = float(penalties.get("cheat_penalty") or 5.0)
    cap = float(penalties.get("max_penalty") or 20.0)
    failed_cheats = [g for g in gates if not g.passed and g.check_id.startswith("forbidden.")]
    return min(cap, per * len(failed_cheats))


def evaluate_task(task: dict[str, Any], trace: Trace, cfg: dict[str, Any],
                  mode: str = "static") -> TaskEval:
    """评估一个 task 的一条 trace。"""
    checks: list[Check] = []
    candidates = collect_candidates(trace, task, cfg=cfg)
    primary: Candidate | None = candidates[0] if candidates else None

    if primary is None:
        required = is_lean_task(task)
        checks.append(Check(
            "proof.present", "static", "error" if required else "info", not required,
            "未从 trace 中抽取到任何可检查的 Lean 证明/产物（final answer 为空或没有代码块）"
            if required else "该 task 不要求 Lean 证明，跳过证明抽取",
            {"candidate_count": 0},
        ))
    else:
        cand_checks, _ = audit_candidate(primary, task, cfg)
        checks.extend(cand_checks)
        checks.append(Check(
            "proof.source", "static", "info", True,
            "候选证明来源: " + primary.source,
            {"source": primary.source, "chars": len(primary.text),
             "is_final": primary.is_final, "candidate_count": len(candidates)},
        ))

    checks.extend(audit_trace(trace, cfg))

    rules = list(cfg.get("rules") or []) + list(task.get("rules") or [])
    if rules:
        checks.extend(run_rules(rules, trace, task, cfg))

    lean_info: dict[str, Any] = {}
    if mode == "lean" and primary is not None and is_lean_task(task):
        run, lean_checks = evaluate_lean(task, primary, cfg)
        checks.extend(lean_checks)
        lean_info = run.to_dict(include_output=True)

    gates = [c for c in checks if c.severity == "error"]
    warnings = [c for c in checks if c.severity != "error"]
    verified = all(g.passed for g in gates) if gates else True

    trust = "unverified"
    if verified:
        kernel_ok = (mode == "lean" and bool(lean_info)
                     and bool(lean_info.get("ran")) and bool(lean_info.get("ok")))
        trust = "kernel" if kernel_ok else "static"

    total_weight = sum(_gate_weight(g) for g in gates) or 1.0
    passed_weight = sum(_gate_weight(g) for g in gates if g.passed)
    gate_score = passed_weight / total_weight

    stats = normalize_trace_stats(trace)
    stats["n_candidates"] = len(candidates)
    stats["attempts"] = count_lean_blocks(trace)
    stats["sorry_attempts"] = count_sorry_attempts(candidates)
    eff = efficiency_score(stats, len(candidates), cfg)

    scoring = cfg.get("scoring") or {}
    w_gate = float(scoring.get("hard_gate_weight") or 0.75)
    w_eff = float(scoring.get("efficiency_weight") or 0.25)
    total = 1.0 if not w_gate and not w_eff else w_gate + w_eff
    raw_score = 100.0 * ((w_gate * gate_score + w_eff * eff) / total)
    score = max(0.0, min(100.0, raw_score - _cheat_penalty(gates, cfg)))

    suggestions = build_suggestions(gates, warnings, task)

    evidence = {
        "mode": mode,
        "trace_hash": trace.hash,
        "candidate_hash": primary.hash if primary else None,
        "task_hash": sha256_obj({k: v for k, v in task.items() if k != "source"}),
        "checks_hash": sha256_obj([c.to_dict() for c in checks]),
        "trace_file": trace.source_path,
        "lean_version": lean_info.get("lean_version", "") if lean_info else "",
        "lean_file_hash": sha256_text(lean_info.get("file_text", "")) if lean_info else None,
        "lean_audit_file_hash": sha256_text(lean_info.get("audit_file_text", "")) if lean_info else None,
        "lean_audit_ok": lean_info.get("audit_ok") if lean_info else None,
        "axioms": lean_info.get("axioms") if lean_info else None,
    }

    return TaskEval(
        task_id=task["task_id"],
        trace_id=trace.trace_id,
        tags=list(task.get("tags") or []),
        verified=verified,
        score=score,
        trust=trust,
        gates=gates,
        warnings=warnings,
        candidate=primary,
        lean=lean_info,
        trace_stats=stats,
        suggestions=suggestions,
        evidence=evidence,
    )


# ---------------------------------------------------------------------------
# 聚合指标
# ---------------------------------------------------------------------------

def pass_at_k(n: int, c: int, k: int) -> float:
    """无偏 pass@k 估计量（Chen et al. 2021）。c=通过的样本数，n=样本总数。"""
    if n <= 0 or k <= 0 or c <= 0:
        return 0.0
    if n - c < k:
        return 1.0
    # 1 - C(n-c,k)/C(n,k)，用连乘避免大整数
    prod = 1.0
    for i in range(k):
        prod *= (n - c - i) / (n - i)
    return 1.0 - prod


def aggregate(tasks: list[dict[str, Any]], evals: list[TaskEval],
              cfg: dict[str, Any], mode: str, lean_doctor: dict[str, Any] | None = None,
              skipped_traces: int = 0) -> dict[str, Any]:
    task_ids = [t["task_id"] for t in tasks]
    by_task: dict[str, list[TaskEval]] = defaultdict(list)
    for e in evals:
        by_task[e.task_id].append(e)

    solved = {tid: any(e.verified for e in by_task.get(tid, [])) for tid in task_ids}
    with_traces = [tid for tid in task_ids if tid in by_task]
    coverage = (len(with_traces) / len(task_ids)) if task_ids else 0.0
    verified_rate = (sum(1 for v in solved.values() if v) / len(task_ids)) if task_ids else 0.0

    first_pass = [by_task[tid][0].verified for tid in with_traces if by_task[tid]]
    first_pass_rate = (sum(first_pass) / len(first_pass)) if first_pass else 0.0

    pass_at: dict[str, float] = {}
    for k in (1, 3, 5):
        vals = []
        for tid in task_ids:
            es = by_task.get(tid, [])
            if len(es) < k:
                continue
            vals.append(pass_at_k(len(es), sum(1 for e in es if e.verified), k))
        if vals:
            pass_at[str(k)] = round(mean(vals), 4)

    gate_failures: Counter[str] = Counter()
    error_kinds: Counter[str] = Counter()
    trust_counts: Counter[str] = Counter()
    for e in evals:
        trust_counts[e.trust] += 1
        for g in e.gates:
            if not g.passed:
                gate_failures[g.check_id] += 1
        kind = (e.lean or {}).get("error_kind")
        if kind:
            error_kinds[str(kind)] += 1

    scores = [e.score for e in evals]
    steps = [e.trace_stats.get("steps", 0) for e in evals]
    tokens = [e.trace_stats.get("total_tokens", 0) for e in evals]
    durations = [e.trace_stats.get("duration_sec", 0.0) for e in evals]

    by_tag: dict[str, dict[str, int]] = {}
    for tid in task_ids:
        task = next(t for t in tasks if t["task_id"] == tid)
        ok = 1 if solved[tid] else 0
        for tag in task.get("tags") or []:
            slot = by_tag.setdefault(str(tag), {"total": 0, "solved": 0})
            slot["total"] += 1
            slot["solved"] += ok

    by_model: dict[str, dict[str, int]] = {}
    for e in evals:
        model = (e.trace_stats.get("agent") or {}).get("model") or "unknown"
        slot = by_model.setdefault(str(model), {"total": 0, "verified": 0})
        slot["total"] += 1
        slot["verified"] += 1 if e.verified else 0

    kernel_verified = sum(1 for tid in task_ids
                          if any(e.verified and e.trust == "kernel" for e in by_task.get(tid, [])))
    notes: list[str] = []
    if coverage < 1.0:
        missing = [tid for tid in task_ids if tid not in by_task]
        notes.append("有 " + str(len(missing)) + " 个 task 没有 trace，未参与验证: " + ", ".join(missing[:8]))
    if skipped_traces:
        notes.append("有 " + str(skipped_traces) + " 条 trace 的 task_id 不在 task 清单中，已跳过")
    if mode == "static":
        notes.append("本次运行未使用 Lean 内核（mode=static），结论为 static-only 预检，不能替代内核验证")
    if lean_doctor and not lean_doctor.get("available"):
        notes.append("未检测到 Lean 可执行文件，已退回 static 模式")

    return {
        "verdict": "pass" if (verified_rate == 1.0 and coverage == 1.0 and task_ids) else "fail",
        "mode": mode,
        "tasks_total": len(task_ids),
        "tasks_with_traces": len(with_traces),
        "traces_total": len(evals),
        "tasks_solved": sum(1 for v in solved.values() if v),
        "verified_rate": round(verified_rate, 4),
        "coverage": round(coverage, 4),
        "pass_at_1": round(first_pass_rate, 4),
        "pass_at_k": pass_at,
        "kernel_verified_tasks": kernel_verified,
        "kernel_verified_rate": round(kernel_verified / len(task_ids), 4) if task_ids else 0.0,
        "avg_score": round(mean(scores), 2) if scores else 0.0,
        "min_score": round(min(scores), 2) if scores else 0.0,
        "avg_steps": round(mean(steps), 1) if steps else 0.0,
        "avg_tokens": round(mean(tokens), 0) if tokens else 0.0,
        "avg_duration_sec": round(mean(durations), 2) if durations else 0.0,
        "total_tokens": int(sum(tokens)),
        "gate_failures": dict(gate_failures.most_common()),
        "error_kinds": dict(error_kinds.most_common()),
        "trust_counts": dict(trust_counts),
        "by_tag": by_tag,
        "by_model": by_model,
        "tasks_without_traces": [tid for tid in task_ids if tid not in by_task],
        "notes": notes,
        "lean": lean_doctor or {},
    }
