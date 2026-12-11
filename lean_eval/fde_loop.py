"""lean_eval.fde_loop — AI FDE 的端到端闭环编排（v1，脚本化候选）。

流程：
    ontology
      → compile_ontology（requirement 包 + samples + artifacts）
      → formalize（spec 自身验证 + 证书）
      → candidates 逐轮评估（真实 trace 目录；v1 用脚本化候选模拟 FDE 修复）
      → diagnose_certificate（失败归因到 agent/spec/ontology/formal/evidence）
      → loop_report（下一步动作 + 是否收敛）

注意：v1 不调用 LLM，不自动改 spec；候选提供器是确定的目录约定，
用于验证闭环的控制流与诊断归因。Phase 2 把 candidates 替换为 FDE agent 生成的真实 trace。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .config import deep_merge, load_config
from .formalize import formalize
from .fde.self_correction import (
    CorrectionDecision, DynamicSchema, EvalResponse, LoopStage, ProgressChecklist,
    SelfCorrectionStateMachine, fidelity_to_eval_response, run_dynamic_loop as _run_dynamic_loop,
)
from .ontology import analyze_ontology, compile_ontology, diagnose_certificate, load_ontology, render_diagnosis
from .score import evaluate_task
from .trace import load_traces
from .util import ensure_dir, sha256_obj, write_json, write_text

FENCE = chr(96) * 3


def _gate_layer(gate_id: str) -> str:
    if gate_id.startswith("rule."):
        return "agent_or_spec"
    if gate_id.startswith("trace."):
        return "evidence"
    if gate_id.startswith(("lean.", "proof.")):
        return "formal"
    return "environment"


def _iteration_dirs(candidates_dir: Path) -> list[Path]:
    if not candidates_dir.exists():
        return []
    dirs = [p for p in sorted(candidates_dir.iterdir()) if p.is_dir()]
    return dirs


def _load_iteration_traces(iter_dir: Path) -> list[Any]:
    paths = sorted(iter_dir.glob("*.jsonl"))
    if not paths:
        return []
    return load_traces([str(p) for p in paths])


def run_loop(ontology_path: str | Path, out_dir: str | Path,
             candidates_dir: str | Path | None = None,
             validate: bool = True, mutation: bool = True,
             cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    path = Path(ontology_path)
    ontology = load_ontology(path)
    out = ensure_dir(out_dir)
    compiled = compile_ontology(path, out / "ontology")
    compiled_cfg = load_config(compiled.get("config_path"))
    cfg_base = deep_merge(copy.deepcopy(cfg or load_config()), compiled_cfg)
    formal = formalize(compiled["requirement_path"], cfg=cfg_base,
                       out_dir=out / "spec", mode="static",
                       validate=validate, mutation=mutation)
    diagnosis = diagnose_certificate(formal.certificate, ontology)
    iterations: list[dict[str, Any]] = []
    candidates = Path(candidates_dir) if candidates_dir else None
    if candidates:
        for iter_dir in _iteration_dirs(candidates):
            traces = _load_iteration_traces(iter_dir)
            cfg_iter = copy.deepcopy(cfg_base)
            cfg_iter["artifacts_root"] = str((iter_dir / "artifacts").resolve())
            rows = []
            for trace in traces:
                if trace.task_id != formal.spec.task["task_id"]:
                    rows.append({"trace_id": trace.trace_id, "skipped": True,
                                 "reason": "task_id 不匹配: " + trace.task_id})
                    continue
                ev = evaluate_task(formal.spec.task, trace, cfg_iter, "static")
                failed = [g.check_id for g in ev.gates if not g.passed]
                rows.append({"trace_id": trace.trace_id, "verified": ev.verified,
                             "failed_gates": failed,
                             "failed_gate_layers": sorted({_gate_layer(g.check_id) for g in ev.gates if not g.passed})})
            passed = bool(rows) and all(r.get("verified") for r in rows)
            iterations.append({"iteration": iter_dir.name, "trace_count": len(traces),
                               "passed": passed, "rows": rows})
    iteration_actions: list[dict[str, Any]] = []
    for it in iterations:
        if it.get("passed"):
            continue
        for row in it.get("rows") or []:
            if not row.get("failed_gates"):
                continue
            layers = row.get("failed_gate_layers") or []
            iteration_actions.append({
                "iteration": it.get("iteration"),
                "layer": "agent" if "agent_or_spec" in layers else (layers[0] if layers else "agent"),
                "action": "候选 trace " + str(row.get("trace_id")) + " 未通过门禁 "
                          + ", ".join(row.get("failed_gates") or [])
                          + "：先修 agent 输出/证据；若确认业务正常再检查 spec 是否过严",
                "owner": "FDE / Agent 开发者",
            })
    converged = bool(formal.valid and iterations and iterations[-1].get("passed"))
    report = {
        "ontology_id": ontology.get("ontology_id"),
        "ontology_hash": sha256_obj(ontology),
        "requirement": compiled["requirement_path"],
        "spec_verdict": formal.verdict,
        "spec_root_hash": formal.certificate.get("root_hash"),
        "spec_certificate": formal.paths.get("certificate"),
        "clauses": [c["id"] for c in formal.spec.clauses],
        "sample_validation": {
            "good_count": formal.validation.get("good_count"),
            "bad_count": formal.validation.get("bad_count"),
            "false_accepts": len(formal.validation.get("false_accepts") or []),
            "false_rejects": len(formal.validation.get("false_rejects") or []),
            "mutation_kill_rate": formal.mutation.get("kill_rate"),
            "uncovered_error_clauses": formal.mutation.get("uncovered_error_clauses") or [],
        },
        "iterations": iterations,
        "iteration_actions": iteration_actions,
        "converged": converged,
        "diagnosis": diagnosis,
        "ontology_analysis": analyze_ontology(ontology),
    }
    write_json(out / "loop_report.json", report)
    write_text(out / "loop_report.md", render_loop_report(report, ontology))
    return report


def run_dynamic_loop(task_id: str, out_dir: Any, round_evaluator: Any,
                     max_rounds: int = 6, max_schema_evolutions: int = 3,
                     max_proof_retries: int = 2,
                     state_machine: Any = None, fde_agent: Any = None,
                     agent_context: dict[str, Any] | None = None) -> dict[str, Any]:
    """按轮执行评估并调用 SelfCorrectionStateMachine.route()。

    round_evaluator(round_no, schema) -> EvalResponse。
    本体演化时自动重置 proof_retries；输出 dynamic_loop_report.json。
    """
    return _run_dynamic_loop(task_id, out_dir, round_evaluator,
                             max_rounds=max_rounds,
                             max_schema_evolutions=max_schema_evolutions,
                             max_proof_retries=max_proof_retries,
                             state_machine=state_machine,
                             fde_agent=fde_agent,
                             agent_context=agent_context)


def render_loop_report(report: dict[str, Any], ontology: dict[str, Any]) -> str:
    lines: list[str] = []
    add = lines.append
    add("# AI FDE 闭环报告")
    add("")
    add("> ontology: " + str(report.get("ontology_id")) + " · hash " + str(report.get("ontology_hash"))[:16])
    add("> spec 结论: " + str(report.get("spec_verdict")) + " · root " + str(report.get("spec_root_hash"))[:16])
    add("> 闭环收敛: " + ("是" if report.get("converged") else "否（仍有失败门禁或未跑候选）"))
    add("")
    add("## 1. Spec 自身验证")
    add("")
    sv = report.get("sample_validation") or {}
    add("| 指标 | 值 |")
    add("| --- | --- |")
    add("| good / bad 样本 | " + str(sv.get("good_count")) + " / " + str(sv.get("bad_count")) + " |")
    add("| false accept / false reject | " + str(sv.get("false_accepts")) + " / " + str(sv.get("false_rejects")) + " |")
    add("| mutation kill rate | " + str(sv.get("mutation_kill_rate")) + " |")
    add("| uncovered error clauses | " + str(", ".join(sv.get("uncovered_error_clauses") or []) or "无") + " |")
    add("")
    add("## 2. 候选迭代")
    add("")
    iterations = report.get("iterations") or []
    if not iterations:
        add("（未提供 candidates 目录，跳过候选评估）")
    else:
        add("| 迭代 | trace 数 | 通过 | 失败门禁 |")
        add("| --- | --- | --- | --- |")
        for it in iterations:
            failed = []
            for row in it.get("rows") or []:
                failed.extend(row.get("failed_gates") or [])
            add("| " + str(it.get("iteration")) + " | " + str(it.get("trace_count")) + " | "
                + ("是" if it.get("passed") else "否") + " | " + (", ".join(sorted(set(failed))) or "-") + " |")
    if report.get("iteration_actions"):
        add("### 候选失败归因")
        add("")
        for act in report["iteration_actions"]:
            add("- [" + str(act.get("layer")) + "] " + str(act.get("action")))
        add("")
    add("")
    add("## 3. 失败归因（五层）")
    add("")
    diagnosis = report.get("diagnosis") or {}
    add(render_diagnosis(diagnosis, str(report.get("ontology_id"))).split("\n", 1)[-1])
    add("")
    add("## 4. 本体分析")
    add("")
    analysis = report.get("ontology_analysis") or {}
    add("- 加权就绪度: " + str(round(float(analysis.get("readiness") or 0) * 100, 1)) + "%")
    add("- T1/T2/T3/T4: " + "/".join(str((analysis.get("by_tier") or {}).get(t, 0)) for t in ("T1", "T2", "T3", "T4")))
    add("- blocking unknowns: " + str(analysis.get("blocking_unknowns")))
    add("")
    add("## 5. 下一次迭代")
    add("")
    for action in analysis.get("next_actions") or []:
        add("- " + str(action))
    add("")
    return "\n".join(lines)
