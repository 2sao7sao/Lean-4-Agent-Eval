"""lean_eval.ontology — AI FDE 验收本体：校验、分析、澄清问题、编译、诊断。

核心思想：在「业务自然语言」与「task/Lean 命题」之间增加一个可执行的中间层：
    FDE Ontology（意图 / 现实 / 验收合同 / 形式化目标 / 演化状态）
它既是需求知识图谱，也是编译源：能生成 requirement、评估数据集、Lean 证明义务，
并把评估失败归因回 agent / spec / ontology / formal / evidence 五层。

本模块只依赖标准库与现有 requirements 校验器，不调用 LLM；LLM 负责起草本体，
确定性代码负责校验、编译、诊断，形成可审计闭环。
"""
from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path
from typing import Any

from .requirements import compile_requirement, validate_check
from .util import ensure_dir, read_json, sha256_obj, truncate, write_json, write_text

TIERS = ("T1", "T2", "T3", "T4")
REQUIREMENT_KINDS = {"artifact", "answer", "process", "quality", "safety", "semantic", "proof"}
ONTOLOGY_STATUSES = {"draft", "reviewed", "active", "deprecated"}
FORMAL_TEMPLATES = {"graph_invariants"}  # v1；timeline 模板在下一阶段加入
LAYERS = ("agent", "spec", "ontology", "formal", "evidence", "environment")
FENCE = chr(96) * 3


class OntologyError(ValueError):
    pass


def load_ontology(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise OntologyError("ontology 文件不存在: " + str(p))
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise OntologyError("ontology JSON 非法: " + str(exc)) from exc
    if not isinstance(data, dict):
        raise OntologyError("ontology 根节点必须是 JSON 对象")
    return data


def _resolve(base: Path, rel: Any) -> Path:
    p = Path(str(rel))
    return p if p.is_absolute() else (base / p)


def _ids(items: Any) -> set[str]:
    out: set[str] = set()
    for item in items or []:
        if isinstance(item, dict) and item.get("id"):
            out.add(str(item["id"]))
    return out


def validate_ontology(ontology: dict[str, Any], root: str | Path = ".") -> tuple[list[str], list[str]]:
    """校验 ontology 的结构与可执行编译条件，返回 (errors, warnings)。"""
    errors: list[str] = []
    warnings: list[str] = []
    root = Path(root)
    base = root

    oid = ontology.get("ontology_id")
    if not isinstance(oid, str) or not oid:
        errors.append("缺少字符串字段 ontology_id")
    if not ontology.get("version"):
        warnings.append("缺少 version")
    if ontology.get("status") not in ONTOLOGY_STATUSES:
        warnings.append("status 建议为 draft/reviewed/active/deprecated，当前: " + str(ontology.get("status")))

    meta = ontology.get("meta") or {}
    if not isinstance(meta, dict):
        errors.append("meta 必须是对象")
        meta = {}
    for key in ("business", "owner"):
        if not meta.get(key):
            warnings.append("meta 缺少 " + key)

    intent = ontology.get("intent") or {}
    if not isinstance(intent, dict):
        errors.append("intent 必须是对象")
        intent = {}
    if not intent.get("goal"):
        errors.append("intent.goal 不能为空（没有目标就无法判断验收是否完成）")
    for key in ("non_goals", "stakeholders", "constraints", "success_metrics"):
        if not isinstance(intent.get(key), list):
            warnings.append("intent." + key + " 建议为数组")

    reality = ontology.get("reality") or {}
    if not isinstance(reality, dict):
        errors.append("reality 必须是对象")
        reality = {}
    artifacts = reality.get("artifacts") or []
    if not isinstance(artifacts, list) or not artifacts:
        warnings.append("reality.artifacts 为空：无法判断验收对象是什么")
        artifacts = []
    artifact_ids = _ids(artifacts)
    for art in artifacts:
        if not isinstance(art, dict) or not art.get("id"):
            errors.append("reality.artifacts 每项必须有 id")
            continue
        if not art.get("path"):
            warnings.append("artifact " + str(art.get("id")) + " 缺少 path")

    requirements = ontology.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        errors.append("requirements 必须是非空数组")
        requirements = []
    req_ids: set[str] = set()
    formal_targets = ontology.get("formal_targets") or []
    if not isinstance(formal_targets, list):
        errors.append("formal_targets 必须是数组")
        formal_targets = []
    ft_ids = _ids(formal_targets)
    for idx, ru in enumerate(requirements):
        prefix = "requirements[" + str(idx) + "]"
        if not isinstance(ru, dict):
            errors.append(prefix + " 必须是对象")
            continue
        rid = ru.get("id")
        if not isinstance(rid, str) or not rid:
            errors.append(prefix + " 缺少字符串 id")
            continue
        if rid in req_ids:
            errors.append("requirement id 重复: " + rid)
        req_ids.add(rid)
        if not ru.get("statement"):
            errors.append(rid + " 缺少 statement（验收条款必须有可引用的原文）")
        if ru.get("kind") not in REQUIREMENT_KINDS:
            errors.append(rid + " 的 kind 非法: " + str(ru.get("kind")))
        tier = ru.get("tier")
        if tier not in TIERS:
            errors.append(rid + " 的 tier 非法: " + str(tier))
        if ru.get("severity") not in {"error", "warning", "info"}:
            errors.append(rid + " 的 severity 非法: " + str(ru.get("severity")))
        conf = ru.get("confidence")
        if not isinstance(conf, (int, float)) or not 0 <= float(conf) <= 1:
            warnings.append(rid + " 缺少 0-1 的 confidence")
        source = ru.get("source")
        if not isinstance(source, dict) or not (source.get("quote") or source.get("ref")):
            warnings.append(rid + " 缺少 source.quote/ref：无法追溯需求来源")
        acceptance = ru.get("acceptance")
        if not isinstance(acceptance, dict):
            errors.append(rid + " 缺少 acceptance 对象")
            continue
        if tier in {"T1", "T2"}:
            check = acceptance.get("check")
            if not isinstance(check, dict):
                errors.append(rid + " 是 " + str(tier) + " 但没有 acceptance.check（无法编译成评估任务）")
            else:
                for err in validate_check(check, rid + "."):
                    errors.append(err)
            if ru.get("kind") in {"artifact", "answer"} and not acceptance.get("evidence"):
                warnings.append(rid + " 缺少 evidence：报告/证书无法追溯检查对象")
        elif tier == "T3":
            ft_ref = acceptance.get("formal_target") or ru.get("formal_target")
            if not ft_ref:
                errors.append(rid + " 是 T3 但没有 formal_target")
            elif str(ft_ref) not in ft_ids:
                errors.append(rid + " 引用了不存在的 formal_target: " + str(ft_ref))
        elif tier == "T4":
            if not acceptance.get("rationale") and not ru.get("rationale"):
                warnings.append(rid + " 是 T4（人工/LLM 判定）但没有 rationale")

    for idx, ft in enumerate(formal_targets):
        prefix = "formal_targets[" + str(idx) + "]"
        if not isinstance(ft, dict):
            errors.append(prefix + " 必须是对象")
            continue
        fid = ft.get("id")
        if not fid:
            errors.append(prefix + " 缺少 id")
            continue
        if ft.get("template") not in FORMAL_TEMPLATES:
            errors.append(str(fid) + " 的 template 非法: " + str(ft.get("template")))
        if not isinstance(ft.get("data"), dict) or not ft.get("data"):
            errors.append(str(fid) + " 缺少 data（模板实例化需要具体数据/参数）")
        for ref in ft.get("requirement_ids") or []:
            if str(ref) not in req_ids:
                errors.append(str(fid) + " 引用了不存在的 requirement: " + str(ref))
        theorems = ft.get("theorems")
        if not isinstance(theorems, list) or not theorems:
            errors.append(str(fid) + " 缺少 theorems 列表")
            theorems = []
        for ti, th in enumerate(theorems):
            if not isinstance(th, dict) or not th.get("name") or not th.get("statement"):
                errors.append(str(fid) + ".theorems[" + str(ti) + "] 需要 name/statement")
        trust = ft.get("trust") or {}
        if trust.get("statement_review") not in {"pending", "approved", "rejected"}:
            warnings.append(str(fid) + " 的 trust.statement_review 建议为 pending/approved/rejected")
        if trust.get("proof_status") not in {"sorry", "proved", "failed"}:
            warnings.append(str(fid) + " 的 trust.proof_status 建议为 sorry/proved/failed")

    evidence = ontology.get("evidence_model") or {}
    if not isinstance(evidence, dict):
        errors.append("evidence_model 必须是对象")
        evidence = {}
    samples = evidence.get("samples") or {}
    if not isinstance(samples, dict):
        errors.append("evidence_model.samples 必须是对象")
        samples = {}
    for key in ("good_traces", "bad_traces"):
        entries = samples.get(key) or []
        if not isinstance(entries, list):
            errors.append("evidence_model.samples." + key + " 必须是数组")
            continue
        if key == "bad_traces" and not entries:
            errors.append("缺少 bad_traces：没有反例就无法证明评估器能拒绝坏结果")
        for rel in entries:
            if not _resolve(base, rel).exists():
                errors.append("样本文件不存在: " + str(rel))
    artifacts_root = evidence.get("artifacts_root")
    if artifacts_root and not _resolve(base, artifacts_root).exists():
        warnings.append("artifacts_root 不存在: " + str(artifacts_root))

    evolution = ontology.get("evolution") or {}
    if not isinstance(evolution, dict):
        errors.append("evolution 必须是对象")
        evolution = {}
    seen_unknown: set[str] = set()
    for idx, unk in enumerate(evolution.get("unknowns") or []):
        if not isinstance(unk, dict) or not unk.get("id"):
            errors.append("evolution.unknowns[" + str(idx) + "] 缺少 id")
            continue
        if unk["id"] in seen_unknown:
            errors.append("unknown id 重复: " + str(unk["id"]))
        seen_unknown.add(str(unk["id"]))
        if not unk.get("question"):
            warnings.append("unknown " + str(unk["id"]) + " 缺少 question")
        if unk.get("blocking") and ontology.get("status") in {"active"}:
            warnings.append("active ontology 仍有 blocking unknown: " + str(unk["id"]))
    return errors, warnings


def analyze_ontology(ontology: dict[str, Any]) -> dict[str, Any]:
    requirements = ontology.get("requirements") or []
    formal_targets = ontology.get("formal_targets") or []
    evidence = ontology.get("evidence_model") or {}
    samples = evidence.get("samples") or {}
    by_tier = {t: 0 for t in TIERS}
    by_severity = {"error": 0, "warning": 0, "info": 0}
    for ru in requirements:
        by_tier[ru.get("tier")] = by_tier.get(ru.get("tier"), 0) + 1
        by_severity[ru.get("severity")] = by_severity.get(ru.get("severity"), 0) + 1
    decidable = sum(1 for ru in requirements
                    if ru.get("tier") in {"T1", "T2"}
                    and isinstance((ru.get("acceptance") or {}).get("check"), dict))
    formal = sum(1 for ru in requirements if ru.get("tier") == "T3")
    human = sum(1 for ru in requirements if ru.get("tier") == "T4")
    blocking = [u for u in (ontology.get("evolution") or {}).get("unknowns") or []
                if isinstance(u, dict) and u.get("blocking")]
    low_conf = [ru.get("id") for ru in requirements
                if isinstance(ru.get("confidence"), (int, float)) and float(ru["confidence"]) < 0.7]
    total = len(requirements) or 1
    samples_score = 0.0
    if samples.get("good_traces"):
        samples_score += 0.5
    if samples.get("bad_traces"):
        samples_score += 0.5
    unknown_score = 1.0 if not blocking else max(0.0, 1.0 - 0.25 * len(blocking))
    readiness = round((decidable * 1.0 + formal * 0.7 + human * 0.2) / total * 0.6
                      + samples_score * 0.25 + unknown_score * 0.15, 4)
    cover = {
        "requirements": len(requirements),
        "by_tier": by_tier,
        "by_severity": by_severity,
        "decidable": decidable,
        "formal": formal,
        "human": human,
        "formal_targets": len(formal_targets),
        "theorems": sum(len(ft.get("theorems") or []) for ft in formal_targets),
        "samples_good": len(samples.get("good_traces") or []),
        "samples_bad": len(samples.get("bad_traces") or []),
        "blocking_unknowns": len(blocking),
        "low_confidence": low_conf,
        "readiness": readiness,
    }
    actions: list[str] = []
    if not samples.get("bad_traces"):
        actions.append("补至少 1 条 bad trace（反例是评估器可证伪的前提）")
    if blocking:
        actions.append("先关闭 blocking unknown：" + "；".join(str(u.get("id")) + "=" + str(u.get("question")) for u in blocking))
    if low_conf:
        actions.append("复核低置信度条款：" + ", ".join(str(x) for x in low_conf))
    for ft in formal_targets:
        trust = ft.get("trust") or {}
        if trust.get("statement_review") == "pending":
            actions.append("形式化目标 " + str(ft.get("id")) + " 的定理陈述需业务/形式化双人确认")
        if trust.get("proof_status") == "sorry":
            actions.append("形式化目标 " + str(ft.get("id")) + " 仍有 sorry，需补证明后才能作为 T3 证书")
    if not actions:
        actions.append("本体可进入 formalize 编译；下一步是生成 task 与跑评估")
    cover["next_actions"] = actions
    cover["ontology_hash"] = sha256_obj(ontology)
    return cover


def generate_questions(ontology: dict[str, Any]) -> list[dict[str, Any]]:
    """从缺口中生成澄清问题（确定性的 FDE 提问器；Phase 2 可接 LLM 排序）。"""
    questions: list[dict[str, Any]] = []
    def add(qid, question, why, owner="业务方", blocking=False):
        questions.append({"id": qid, "question": question, "why": why,
                          "owner": owner, "blocking": blocking})
    intent = ontology.get("intent") or {}
    reality = ontology.get("reality") or {}
    evidence = ontology.get("evidence_model") or {}
    samples = evidence.get("samples") or {}
    if not intent.get("non_goals"):
        add("Q-NONGOAL", "这次验收明确不覆盖哪些情况？", "没有 non-goals 会低估范围，导致验收边界漂移", "FDE + 业务")
    if not intent.get("stakeholders"):
        add("Q-STAKE", "谁对验收结果负责？谁能否决上线？", "验收责任人不清会导致规则冲突无法裁决", "业务方")
    if not samples.get("good_traces"):
        add("Q-GOOD", "请提供 3-10 条真实成功交付 trace。", "没有正样本无法证明 spec 不会误伤正常交付", "业务方", True)
    if not samples.get("bad_traces"):
        add("Q-BAD", "请指出 1-3 条必须被拒绝的失败交付（含上下文）。", "没有反例就无法证明检查器能拒绝坏结果", "业务方 + 评估", True)
    for ru in ontology.get("requirements") or []:
        rid = str(ru.get("id"))
        if not (ru.get("source") or {}).get("quote"):
            add("Q-SRC-" + rid, "条款 " + rid + " 的原始依据是什么？", "无来源的条款无法在需求变更时追溯", "业务方")
        if isinstance(ru.get("confidence"), (int, float)) and float(ru["confidence"]) < 0.7:
            add("Q-CONF-" + rid, "条款 " + rid + " 的判定标准是否已和业务确认？", "低置信度条款直接当 error 会制造错误门禁", "业务方 + FDE")
        if ru.get("tier") == "T4":
            add("Q-T4-" + rid, "条款 " + rid + " 只能人工/LLM 判定，谁来复核、多久一次？", "T4 不能作为自动硬门禁，需要人工流程", "业务方")
    for ft in ontology.get("formal_targets") or []:
        trust = ft.get("trust") or {}
        if trust.get("statement_review") != "approved":
            add("Q-FORMAL-" + str(ft.get("id")), "形式化目标 " + str(ft.get("id")) + " 的定理陈述是否准确表达了业务规则？", "自动生成的 Lean 语句需要语义确认，否则只是语法正确", "业务 + 形式化")
    for unk in (ontology.get("evolution") or {}).get("unknowns") or []:
        if unk.get("question"):
            add("Q-UNK-" + str(unk.get("id")), str(unk["question"]), "未决问题会阻塞形式化/评估", str(unk.get("owner") or "业务方"),
                bool(unk.get("blocking")))
    return questions


def compile_ontology(ontology_path: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """把 ontology 编译成自包含的 requirement 包（requirement + samples + artifacts + config）。"""
    path = Path(ontology_path)
    base = path.resolve().parent
    ontology = load_ontology(path)
    errors, warnings = validate_ontology(ontology, root=base)
    if errors:
        raise OntologyError("ontology 校验失败: " + "; ".join(errors[:8]))
    out = ensure_dir(out_dir)
    samples_dir = ensure_dir(out / "samples")
    evidence = ontology.get("evidence_model") or {}
    samples = evidence.get("samples") or {}
    copied_samples: dict[str, list[str]] = {"good_traces": [], "bad_traces": []}
    for key in ("good_traces", "bad_traces"):
        for idx, rel in enumerate(samples.get(key) or []):
            src = _resolve(base, rel)
            dst = samples_dir / (str(idx) + "_" + src.name)
            shutil.copyfile(src, dst)
            copied_samples[key].append("samples/" + dst.name)
    artifacts_rel = evidence.get("artifacts_root")
    config: dict[str, Any] = {}
    if artifacts_rel:
        src_art = _resolve(base, artifacts_rel)
        dst_art = out / "artifacts"
        if src_art.exists():
            if dst_art.exists():
                shutil.rmtree(dst_art)
            shutil.copytree(src_art, dst_art)
            config["artifacts_root"] = str(dst_art.resolve())
    write_json(out / "config.json", config)
    write_json(out / "ontology.json", ontology)

    clauses: list[dict[str, Any]] = []
    formal_refs: list[dict[str, Any]] = []
    for ru in ontology.get("requirements") or []:
        tier = ru.get("tier")
        acceptance = ru.get("acceptance") or {}
        if tier in {"T1", "T2"} and isinstance(acceptance.get("check"), dict):
            clauses.append({
                "id": str(ru["id"]),
                "text": str(ru["statement"]),
                "kind": str(ru.get("kind") or "artifact"),
                "severity": str(ru.get("severity") or "error"),
                "check": copy.deepcopy(acceptance["check"]),
                "evidence": copy.deepcopy(acceptance.get("evidence") or {}),
            })
        elif tier == "T3":
            formal_refs.append({"requirement_id": ru["id"],
                                "formal_target": acceptance.get("formal_target") or ru.get("formal_target")})
    requirement = {
        "requirement_id": str(ontology["ontology_id"]) + ".spec",
        "title": str(ontology["ontology_id"]) + " / " + truncate(str((ontology.get("intent") or {}).get("goal") or ""), 80),
        "version": str(ontology.get("version") or "0.1"),
        "owner": str((ontology.get("meta") or {}).get("owner") or "FDE"),
        "deliverable": str((ontology.get("intent") or {}).get("goal") or ""),
        "task": {"task_id": str(ontology["ontology_id"]), "tags": [str((ontology.get("meta") or {}).get("business") or "")]},
        "clauses": clauses,
        "samples": copied_samples,
        "fde": {"ontology_id": ontology.get("ontology_id"), "formal_targets": formal_refs,
                "ontology_hash": sha256_obj(ontology)},
    }
    write_json(out / "requirement.json", requirement)
    spec = compile_requirement(requirement, source=str((out / "requirement.json").resolve()))
    analysis = analyze_ontology(ontology)
    package = {
        "ontology_id": ontology.get("ontology_id"),
        "requirement_path": str((out / "requirement.json").resolve()),
        "config_path": str((out / "config.json").resolve()),
        "samples": copied_samples,
        "clauses": [c["id"] for c in clauses],
        "spec_valid": spec.valid,
        "lint_errors": spec.lint_errors(),
        "lint_warnings": spec.lint_warnings(),
        "analysis": analysis,
        "warnings": warnings,
    }
    write_json(out / "compile_report.json", package)
    return package


def _mutation_issues(cert: dict[str, Any]) -> list[dict[str, Any]]:
    mutation = cert.get("mutation") or {}
    issues: list[dict[str, Any]] = []
    for clause in mutation.get("uncovered_error_clauses") or []:
        issues.append({"layer": "spec", "action": "条款 " + str(clause) + " 没有 targeted kill：补变异/拆分条款/换更强检查器",
                       "owner": "FDE + 评估"})
    for mutant in mutation.get("unkilled") or []:
        issues.append({"layer": "spec", "action": "变异 " + str(mutant.get("mutant_id")) + " 未被杀死：spec 过弱",
                       "owner": "FDE + 评估"})
    return issues


def diagnose_certificate(cert: dict[str, Any], ontology: dict[str, Any] | None = None) -> dict[str, Any]:
    """把 spec 证书/评估失败归因到五层，并给出可执行的修复动作。"""
    actions: list[dict[str, Any]] = []
    verdict = cert.get("verdict")
    validation = cert.get("validation") or {}
    lint = (cert.get("lint") or {}).get("errors") or []
    false_accepts = validation.get("false_accepts") or []
    false_rejects = validation.get("false_rejects") or []
    if false_accepts:
        actions.append({"layer": "spec", "action": "bad trace 被放行：补条款/加强谓词/确认 bad 样本是否缺证据",
                        "owner": "FDE + 评估", "evidence": [t.get("trace_id") for t in false_accepts]})
        actions.append({"layer": "ontology", "action": "检查该 bad trace 对应的业务失败是否没有进入验收条款（本体缺口）",
                        "owner": "FDE + 业务", "evidence": []})
    if false_rejects:
        actions.append({"layer": "evidence", "action": "good trace 被误伤：核对 artifact 路径/阈值/环境，或 bad 样本在污染 good 设定",
                        "owner": "FDE + 业务", "evidence": [t.get("trace_id") for t in false_rejects]})
        actions.append({"layer": "spec", "action": "若确认业务正常，放宽过严谓词；若不确定，补澄清问题而不是直接改规则",
                        "owner": "FDE", "evidence": []})
    for item in lint:
        code = item.get("code")
        layer = "ontology" if code in {"vague_clause", "unverifiable_as_error", "no_bad_samples", "no_good_samples"} else "spec"
        actions.append({"layer": layer, "action": "lint " + str(code) + ": " + str(item.get("message")),
                        "owner": "FDE" if layer == "spec" else "业务 + FDE", "evidence": [item.get("clause_id")]})
    actions.extend(_mutation_issues(cert))
    if ontology:
        analysis = analyze_ontology(ontology)
        for unk in (ontology.get("evolution") or {}).get("unknowns") or []:
            if unk.get("blocking"):
                actions.append({"layer": "ontology", "action": "关闭 blocking unknown: " + str(unk.get("question")),
                                "owner": str(unk.get("owner") or "业务方"), "evidence": [unk.get("id")]})
        for ft in ontology.get("formal_targets") or []:
            trust = ft.get("trust") or {}
            if trust.get("proof_status") == "sorry":
                actions.append({"layer": "formal", "action": "形式化目标 " + str(ft.get("id")) + " 仍有 sorry，补证明后登记 T3 证书",
                                "owner": "形式化工程师", "evidence": [ft.get("id")]})
            if trust.get("statement_review") != "approved":
                actions.append({"layer": "ontology", "action": "确认形式化目标 " + str(ft.get("id")) + " 的定理陈述语义",
                                "owner": "业务 + 形式化", "evidence": [ft.get("id")]})
    if verdict == "unvalidated":
        actions.append({"layer": "evidence", "action": "spec 未验证：至少补 1 条 good 和 1 条 bad 样本后重跑 formalize",
                        "owner": "FDE + 业务", "evidence": []})
    if not actions:
        actions.append({"layer": "agent", "action": "spec 有效且样本通过；下一步用真实候选 trace 跑评估并检查失败门禁",
                        "owner": "FDE", "evidence": []})
    by_layer: dict[str, list[dict[str, Any]]] = {}
    for action in actions:
        by_layer.setdefault(action["layer"], []).append(action)
    return {
        "verdict": verdict,
        "layers": by_layer,
        "actions": actions,
        "issue_count": len(actions),
    }


def render_diagnosis(diag: dict[str, Any], ontology_id: str = "") -> str:
    lines = ["# FDE 诊断报告" + ((" · " + ontology_id) if ontology_id else ""), ""]
    lines.append("> spec 结论: " + str(diag.get("verdict")))
    lines.append("> 待处理动作: " + str(diag.get("issue_count")))
    lines.append("")
    layers = diag.get("layers") or {}
    title = {"agent": "Agent / 候选交付", "spec": "Spec / 检查器", "ontology": "Ontology / 需求语义",
             "formal": "Lean 形式化", "evidence": "证据 / 样本", "environment": "环境"}
    for name in LAYERS:
        items = layers.get(name) or []
        if not items:
            continue
        lines.append("## " + title.get(name, name))
        lines.append("")
        for act in items:
            evidence = act.get("evidence") or []
            suffix = (" · 证据: " + ", ".join(str(x) for x in evidence)) if evidence else ""
            lines.append("- [" + str(act.get("owner")) + "] " + str(act.get("action")) + suffix)
        lines.append("")
    lines.append("## 建议的下一次迭代")
    lines.append("")
    lines.append("1. 先修 ontology 语义缺口（blocking unknown / 低置信条款），不要直接放宽 spec。")
    lines.append("2. 再修 spec 可证伪性（变异未覆盖、false accept）。")
    lines.append("3. 最后修 agent / 证据；每次修改都 bump version 并生成新证书记录。")
    lines.append("")
    return "\n".join(lines)
