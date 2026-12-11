"""AI FDE 自纠偏状态机：ErrorCategory → 路由动作 → Dynamic Schema 演化。

纯标准库实现（dataclasses + enum），不依赖 Lean/LLM。
输入是 EvalResponse（由 fidelity/proof 报告适配而来）；输出是 CorrectionDecision。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from .agent import FdeRequest


class LoopStage(str, Enum):
    SOURCE_CURATION = "source_curation"
    SCHEMA_INDUCTION = "schema_induction"
    EMPIRICAL_AUDIT = "empirical_audit"
    PROOF_SYNTHESIS = "proof_synthesis"
    SELF_CORRECT = "self_correct"
    HUMAN_CLARIFY = "human_clarify"
    HARVEST_TASKLIB = "harvest_tasklib"
    COMPLETED = "completed"


class ErrorCategory(str, Enum):
    NONE = "none"
    AXIOM_VIOLATION = "axiom_violation"
    SYNTAX_OR_TYPE = "syntax_or_type"
    EMPIRICAL_COUNTEREXAMPLE = "empirical_counterexample"
    SOT_CONFLICT = "sot_conflict"
    SEMANTIC_DRIFT = "semantic_drift"
    MISSING_PRECONDITION = "missing_precondition"
    UNKNOWN = "unknown"


@dataclass
class EvalResponse:
    task_id: str
    gate_verdicts: dict[str, str] = field(default_factory=dict)
    counterexamples: list[dict[str, Any]] = field(default_factory=list)
    forbidden_hits: list[str] = field(default_factory=list)
    ambiguous: list[dict[str, Any]] = field(default_factory=list)
    semantic_drift: bool = False
    proof_status: str = "missing"  # proved / failed / missing
    proof_tier: str = "T0"
    proof_theorems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tasklib_reuse_ratio: float | None = None

    @property
    def category(self) -> ErrorCategory:
        if self.forbidden_hits:
            return ErrorCategory.AXIOM_VIOLATION
        if self.gate_verdicts.get("G1") == "fail" or self.gate_verdicts.get("G2") == "fail":
            return ErrorCategory.SYNTAX_OR_TYPE
        if self.counterexamples:
            return ErrorCategory.EMPIRICAL_COUNTEREXAMPLE
        if self.ambiguous:
            return ErrorCategory.SOT_CONFLICT
        if self.semantic_drift:
            return ErrorCategory.SEMANTIC_DRIFT
        if self.gate_verdicts.get("G3") == "fail" or self.gate_verdicts.get("G5") == "fail":
            return ErrorCategory.MISSING_PRECONDITION
        if self.gate_verdicts.get("G4") == "fail" or self.gate_verdicts.get("G8") == "fail":
            return ErrorCategory.EMPIRICAL_COUNTEREXAMPLE
        if self.gate_verdicts.get("G6") == "fail":
            return ErrorCategory.SOT_CONFLICT
        if self.gate_verdicts.get("G7") == "fail":
            return ErrorCategory.SEMANTIC_DRIFT
        if self.proof_status != "proved":
            return ErrorCategory.SYNTAX_OR_TYPE
        return ErrorCategory.NONE

    def to_dict(self) -> dict[str, Any]:
        d = {
            "task_id": self.task_id,
            "gate_verdicts": self.gate_verdicts,
            "counterexamples": self.counterexamples,
            "forbidden_hits": self.forbidden_hits,
            "ambiguous": self.ambiguous,
            "semantic_drift": self.semantic_drift,
            "proof_status": self.proof_status,
            "proof_tier": self.proof_tier,
            "proof_theorems": self.proof_theorems,
            "notes": self.notes,
            "category": self.category.value,
        }
        if self.tasklib_reuse_ratio is not None:
            d["tasklib_reuse_ratio"] = self.tasklib_reuse_ratio
        return d


@dataclass
class DynamicSchema:
    schema_id: str = "dynamic_schema"
    version: int = 0
    constraints: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=lambda: ["TaskLib.Core", "TaskLib.Algebra"])
    history: list[dict[str, Any]] = field(default_factory=list)

    def evolve(self, reason: str, patches: list[str], evidence: list[dict[str, Any]] | None = None) -> "DynamicSchema":
        self.version += 1
        self.constraints.extend(p for p in patches if p not in self.constraints)
        self.history.append({
            "version": self.version,
            "reason": reason,
            "patches": patches,
            "evidence": evidence or [],
        })
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_id": self.schema_id,
            "version": self.version,
            "constraints": self.constraints,
            "imports": self.imports,
            "history": self.history,
        }


@dataclass
class ClarificationTicket:
    ticket_id: str
    question: str
    options: list[str]
    evidence: list[dict[str, Any]] = field(default_factory=list)
    blocking: bool = True
    created_round: int = 0

    def __post_init__(self):
        if not 2 <= len(self.options) <= 5:
            raise ValueError("ClarificationTicket 需要 2-5 个封闭选项")

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "question": self.question,
            "options": self.options,
            "evidence": self.evidence,
            "blocking": self.blocking,
            "created_round": self.created_round,
        }


@dataclass
class CorrectionDecision:
    category: ErrorCategory
    action: str
    next_stage: LoopStage
    reason: str
    reset_proof_retries: bool = False
    ticket: ClarificationTicket | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category.value,
            "action": self.action,
            "next_stage": self.next_stage.value,
            "reason": self.reason,
            "reset_proof_retries": self.reset_proof_retries,
            "ticket": self.ticket.to_dict() if self.ticket else None,
        }


@dataclass
class ProgressChecklist:
    sources_ranked: int = 0
    tasklib_imported: bool = True
    empirical_pass_rate: float = 0.0
    propositions_verified: int = 0
    propositions_total: int = 0
    open_tickets: int = 0
    tasklib_reuse_ratio: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sources_ranked": self.sources_ranked,
            "tasklib_imported": self.tasklib_imported,
            "empirical_pass_rate": round(self.empirical_pass_rate, 4),
            "propositions_verified": self.propositions_verified,
            "propositions_total": self.propositions_total,
            "open_tickets": self.open_tickets,
            "tasklib_reuse_ratio": self.tasklib_reuse_ratio,
        }


def _ticket(round_no: int, category: ErrorCategory, response: EvalResponse,
            reason: str, options: list[str] | None = None) -> ClarificationTicket:
    if options is None:
        options = [
            "A. 补充/修正业务状态边，保留当前命题",
            "B. 视为历史脏数据，过滤后重跑",
            "C. 修订业务命题（明确弱化或加强）",
            "D. 升级人工评审，暂停自动闭环",
        ]
    return ClarificationTicket(
        ticket_id="T-" + category.value + "-" + str(round_no),
        question=reason,
        options=options,
        evidence=list(response.counterexamples or [])[:5],
        blocking=True,
        created_round=round_no,
    )


class SelfCorrectionStateMachine:
    def __init__(self, task_id: str, max_rounds: int = 6,
                 max_schema_evolutions: int = 3, max_proof_retries: int = 2,
                 max_clarifications: int = 1,
                 schema: DynamicSchema | None = None):
        self.task_id = task_id
        self.max_rounds = max_rounds
        self.max_schema_evolutions = max_schema_evolutions
        self.max_proof_retries = max_proof_retries
        self.max_clarifications = max_clarifications
        self.schema = schema or DynamicSchema()
        self.stage = LoopStage.SOURCE_CURATION
        self.round = 0
        self.proof_retries = 0
        self.schema_evolutions = 0
        self.tickets: list[ClarificationTicket] = []
        self.trace: list[dict[str, Any]] = []
        self.last_response: EvalResponse | None = None
        self.harvested = False

    # ---- 路由 ----
    def route(self, response: EvalResponse) -> CorrectionDecision:
        self.last_response = response
        category = response.category
        if category is ErrorCategory.NONE:
            if response.proof_tier == "T3":
                return CorrectionDecision(category, "harvest_tasklib", LoopStage.HARVEST_TASKLIB,
                                          "所有门禁通过且 T3 证明完成，进入 Harvest")
            return CorrectionDecision(category, "repair_proof", LoopStage.PROOF_SYNTHESIS,
                                      "门禁通过但缺少 T3 证明", reset_proof_retries=False)
        if category is ErrorCategory.AXIOM_VIOLATION:
            if self.proof_retries >= self.max_proof_retries:
                return self._human(response, category, " axiom/sorry 重试超预算")
            return CorrectionDecision(category, "repair_axiom", LoopStage.PROOF_SYNTHESIS,
                                      "命中 sorry/axiom，禁止作弊；补零 sorry 证明")
        if category is ErrorCategory.SYNTAX_OR_TYPE:
            if self.proof_retries >= self.max_proof_retries:
                return self._human(response, category, "证明/类型修复重试超预算")
            return CorrectionDecision(category, "repair_type", LoopStage.PROOF_SYNTHESIS,
                                      "语法/类型错误；保持本体不变，修证明")
        if category is ErrorCategory.EMPIRICAL_COUNTEREXAMPLE:
            if self.schema_evolutions < self.max_schema_evolutions:
                return CorrectionDecision(category, "evolve_dynamic_schema", LoopStage.SCHEMA_INDUCTION,
                                          "实证反例触发 DynamicSchema 演化", reset_proof_retries=True)
            return self._human(response, category, "DynamicSchema 演化预算耗尽，需业务裁定",
                               options=[
                                   "A. 追加业务状态/约束后继续自动闭环",
                                   "B. 将反例标记为历史脏数据并过滤",
                                   "C. 修订命题（弱化/加强）并重跑",
                               ])
        if category is ErrorCategory.SOT_CONFLICT:
            return self._human(response, category, "多源口径冲突，需要 split SoT / 业务裁定")
        if category is ErrorCategory.SEMANTIC_DRIFT:
            return CorrectionDecision(category, "realign_semantics", LoopStage.SCHEMA_INDUCTION,
                                      "回译偏离；重新对齐业务语义")
        if category is ErrorCategory.MISSING_PRECONDITION:
            return CorrectionDecision(category, "add_preconditions", LoopStage.SCHEMA_INDUCTION,
                                      "规格空洞/变异存活；扩充 DynamicSchema 前置条件")
        return self._human(response, category, "未知错误类别，升级人工")

    def _human(self, response: EvalResponse, category: ErrorCategory, reason: str,
               options: list[str] | None = None) -> CorrectionDecision:
        ticket = _ticket(self.round + 1, category, response, reason, options)
        return CorrectionDecision(category, "human_clarify", LoopStage.HUMAN_CLARIFY,
                                  reason, ticket=ticket)

    # ---- 应用决策 ----
    def apply(self, decision: CorrectionDecision,
              extra_patches: list[str] | None = None,
              agent_record: dict[str, Any] | None = None) -> None:
        self.stage = decision.next_stage
        if decision.ticket is not None:
            if len(self.tickets) < self.max_clarifications:
                self.tickets.append(decision.ticket)
            else:
                self.tickets.append(decision.ticket)
        if decision.action in {"evolve_dynamic_schema", "realign_semantics", "add_preconditions"}:
            patches = []
            if self.last_response:
                patches = [str(c.get("mutant") or c.get("kind") or "empirical_constraint")
                           for c in self.last_response.counterexamples[:3]]
                if not patches and self.last_response.ambiguous:
                    patches = ["resolve_ambiguity"]
            if decision.action == "add_preconditions":
                patches = patches + ["add_precondition:" + str(self.last_response.proof_theorems[:1])]
            patches.extend(extra_patches or [])
            self.schema.evolve(decision.reason, patches or ["schema_patch"],
                               evidence=self.last_response.counterexamples if self.last_response else [])
            self.schema_evolutions += 1
        if decision.reset_proof_retries:
            self.proof_retries = 0
        if decision.action in {"repair_axiom", "repair_type", "repair_proof"}:
            self.proof_retries += 1
        if decision.action == "harvest_tasklib":
            self.harvested = True
            self.stage = LoopStage.COMPLETED
        self.trace.append({
            "round": self.round,
            "category": decision.category.value,
            "action": decision.action,
            "next_stage": self.stage.value,
            "reason": decision.reason,
            "schema_version": self.schema.version,
            "proof_retries": self.proof_retries,
            "ticket": decision.ticket.to_dict() if decision.ticket else None,
            "agent_call": agent_record,
        })

    def checklist(self) -> ProgressChecklist:
        response = self.last_response
        empirical = 0.0
        if response:
            gates = response.gate_verdicts
            checks = [gates.get("G4"), gates.get("G8")]
            empirical = sum(1 for v in checks if v == "pass") / 2.0
        total = len(response.proof_theorems) if response else 0
        verified = total if response and response.proof_status == "proved" else 0
        return ProgressChecklist(
            sources_ranked=len(self.schema.imports) + len(self.schema.constraints),
            tasklib_imported=bool(self.schema.imports),
            empirical_pass_rate=empirical,
            propositions_verified=verified,
            propositions_total=total,
            open_tickets=len(self.tickets),
            tasklib_reuse_ratio=response.tasklib_reuse_ratio if response else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "stage": self.stage.value,
            "round": self.round,
            "schema": self.schema.to_dict(),
            "proof_retries": self.proof_retries,
            "schema_evolutions": self.schema_evolutions,
            "tickets": [t.to_dict() for t in self.tickets],
            "harvested": self.harvested,
            "checklist": self.checklist().to_dict(),
            "correction_trace": self.trace,
        }


def fidelity_to_eval_response(task_id: str, fidelity_report: dict[str, Any],
                              proof_report: dict[str, Any] | None = None) -> EvalResponse:
    gates = {g.get("id"): g for g in (fidelity_report.get("gates") or [])}
    verdicts = {gid: g.get("verdict", "unknown") for gid, g in gates.items()}
    forbidden: list[str] = []
    counterexamples: list[dict[str, Any]] = []
    ambiguous: list[dict[str, Any]] = []

    g1 = gates.get("G1") or {}
    ev1 = g1.get("evidence") or {}
    forbidden.extend(ev1.get("forbidden_hits") or [])
    g2 = gates.get("G2") or {}
    ev2 = g2.get("evidence") or {}
    forbidden.extend(ev2.get("lean_hazards") or [])
    for h in ev2.get("dsl_hazards") or []:
        if isinstance(h, dict):
            forbidden.append(str(h.get("message") or h.get("code") or "hazard"))

    g4 = gates.get("G4") or {}
    for sample in (g4.get("evidence") or {}).get("samples") or []:
        if isinstance(sample, dict) and (sample.get("ok") is False or sample.get("rejected") is False):
            counterexamples.append({"gate": "G4", "sample": sample})
    g8 = gates.get("G8") or {}
    ev8 = g8.get("evidence") or {}
    for key in ("python_vs_sql", "python_vs_lean"):
        for item in ev8.get(key) or []:
            counterexamples.append({"gate": "G8", "kind": key, "mismatch": item})
    for item in ev8.get("python_vs_sql_random") or []:
        counterexamples.append({"gate": "G8", "kind": "random", "mismatch": item})

    g6 = gates.get("G6") or {}
    for amb in (g6.get("evidence") or {}).get("ambiguities") or []:
        if isinstance(amb, dict) and not amb.get("resolved", False):
            ambiguous.append(amb)
    semantic_drift = bool(gates.get("G7") and gates["G7"].get("verdict") != "pass")
    proof_status = str((proof_report or {}).get("status") or "missing")
    proof_tier = str((proof_report or {}).get("tier") or "T0")
    theorems = list((proof_report or {}).get("theorems") or [])
    return EvalResponse(
        task_id=task_id,
        gate_verdicts=verdicts,
        counterexamples=counterexamples,
        forbidden_hits=forbidden,
        ambiguous=ambiguous,
        semantic_drift=semantic_drift,
        proof_status=proof_status,
        proof_tier=proof_tier,
        proof_theorems=theorems,
        notes=list(fidelity_report.get("blocked_gates") or []),
    )


def run_dynamic_loop(task_id: str, out_dir: str | Path,
                     round_evaluator: Callable[[int, DynamicSchema], EvalResponse],
                     max_rounds: int = 6, max_schema_evolutions: int = 3,
                     max_proof_retries: int = 2,
                     state_machine: SelfCorrectionStateMachine | None = None,
                     fde_agent: Any = None,
                     agent_context: dict[str, Any] | None = None) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sm = state_machine or SelfCorrectionStateMachine(
        task_id, max_rounds=max_rounds,
        max_schema_evolutions=max_schema_evolutions,
        max_proof_retries=max_proof_retries,
    )
    rounds: list[dict[str, Any]] = []
    llm_calls: list[dict[str, Any]] = []
    for round_no in range(1, max_rounds + 1):
        sm.round = round_no
        response = round_evaluator(round_no, sm.schema)
        decision = sm.route(response)
        agent_record = None
        if fde_agent is not None and decision.action in {
                "evolve_dynamic_schema", "realign_semantics", "add_preconditions"}:
            ctx = agent_context or {}
            request = FdeRequest(
                task_id=task_id,
                data_profile=dict(ctx.get("data_profile") or {}),
                proposition=str(ctx.get("proposition") or ""),
                schema_version=sm.schema.version,
                schema=sm.schema.to_dict(),
                failure_context=response.to_dict(),
                requirements=list(ctx.get("requirements") or []),
            )
            proposal = fde_agent.propose(request)
            sm.apply(decision, extra_patches=proposal.schema_patches, agent_record=proposal.call_record)
            agent_record = proposal.call_record
            llm_calls.append(agent_record)
        else:
            sm.apply(decision)
        rounds.append({
            "round": round_no,
            "response": response.to_dict(),
            "decision": decision.to_dict(),
            "stage": sm.stage.value,
            "checklist": sm.checklist().to_dict(),
            "schema_version": sm.schema.version,
            "agent_call": agent_record,
        })
        if sm.stage in {LoopStage.COMPLETED, LoopStage.HUMAN_CLARIFY, LoopStage.HARVEST_TASKLIB}:
            break
    converged = sm.stage == LoopStage.COMPLETED
    report = {
        "schema": "dynamic_loop_report.v0.1",
        "task_id": task_id,
        "rounds": len(rounds),
        "final_stage": sm.stage.value,
        "converged": converged,
        "harvested": sm.harvested,
        "state_machine": sm.to_dict(),
        "checklist": sm.checklist().to_dict(),
        "correction_trace": sm.trace,
        "llm_calls": llm_calls,
        "rounds_detail": rounds,
    }
    (out / "dynamic_loop_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report
