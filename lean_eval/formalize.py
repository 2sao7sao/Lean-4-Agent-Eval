"""lean_eval.formalize — 需求 → 任务 → spec 验证 → 证书 的完整流水线。

流水线（每一步都可审计）：
    1. 加载业务需求（requirements.py），编译成 task 规格（命题 + 检查器绑定）；
    2. lint：模糊措辞、不可判定条款、过宽正则、缺证据、缺负样本等；
    3. 正/负样本验证：good trace 必须通过、bad trace 必须被拒绝；
    4. 变异测试：为每条条款生成定向反例，检查检查器是否真的能抓住；
    5. 冻结：产出 task.jsonl + 配置 + 标注 trace + spec_report.md + spec_certificate.json。

只有 lint 无 error、无 false accept/reject、所有 error 条款都被定向变异覆盖时，
spec 才被判为 valid（可交给 lean_eval run 做批量评估 / CI 门禁）。
"""
from __future__ import annotations

import copy
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__
from .config import load_config
from .lean_runner import doctor as lean_doctor
from .mutate import generate_mutants
from .requirements import (
    CompiledSpec,
    compile_requirement,
    load_requirement,
)
from .score import evaluate_task
from .trace import load_traces, parse_trace
from .util import ensure_dir, now_iso, sha256_obj, truncate, write_json, write_text

Q = chr(96)
FENCE = Q * 3
_VOLATILE_HASH_KEYS = {"artifacts_root", "workdir", "source_path",
                       "warnings", "sample_warnings", "issues"}


def _stable_for_hash(obj: Any) -> Any:
    """移除临时沙箱路径等易变字段，保证同一需求重复 formalize 得到相同根哈希。"""
    if isinstance(obj, dict):
        return {k: _stable_for_hash(v) for k, v in obj.items() if k not in _VOLATILE_HASH_KEYS}
    if isinstance(obj, list):
        return [_stable_for_hash(v) for v in obj]
    return obj


@dataclass
class FormalizeResult:
    spec: CompiledSpec
    mode: str
    validation: dict[str, Any]
    mutation: dict[str, Any]
    verdict: str
    report_md: str
    certificate: dict[str, Any]
    paths: dict[str, str] = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return self.verdict == "valid"


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    text = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    write_text(path, text + ("\n" if text else ""))


def _resolve_paths(entries: Any, base_dir: Path) -> list[str]:
    paths: list[str] = []
    for entry in entries or []:
        p = Path(str(entry))
        if not p.is_absolute():
            p = base_dir / p
        paths.append(str(p))
    return paths


def _load_sample_traces(entries: Any, base_dir: Path, cfg: dict[str, Any],
                        task_id: str) -> tuple[list[Any], list[str]]:
    warnings: list[str] = []
    paths = _resolve_paths(entries, base_dir)
    if not paths:
        return [], warnings
    existing = [p for p in paths if Path(p).exists()]
    missing = [p for p in paths if not Path(p).exists()]
    for p in missing:
        warnings.append("样本文件不存在: " + p)
    if not existing:
        return [], warnings
    traces = load_traces(existing, mapping=(cfg.get("trace") or {}).get("field_map"))
    selected = [t for t in traces if t.task_id == task_id]
    skipped = len(traces) - len(selected)
    if skipped:
        warnings.append(str(skipped) + " 条样本 trace 的 task_id 不是 " + task_id + "，已过滤")
    return selected, warnings


def _gate_clause_map(spec: CompiledSpec) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for clause in spec.clauses:
        for gate in clause.get("expected_gates") or []:
            mapping.setdefault(gate, []).append(clause["id"])
    return mapping


def _resolve_mode(spec: CompiledSpec, cfg: dict[str, Any],
                  requested: str | None) -> tuple[str, dict[str, Any], list[str]]:
    notes: list[str] = []
    doctor = lean_doctor(cfg)
    want = (requested or str(cfg.get("mode") or "auto")).lower()
    is_lean = spec.task.get("kind") == "lean"
    if not is_lean:
        return "static", doctor, notes
    if want == "static":
        notes.append("Lean 任务在 static 模式下无法验证 proof 条款（只做静态预检）")
        return "static", doctor, notes
    if not doctor.get("available"):
        notes.append("未找到 Lean 可执行文件，无法验证 proof 条款")
        return "static", doctor, notes
    return "lean", doctor, notes


def formalize(requirement_path: str | Path, cfg: dict[str, Any] | None = None,
              out_dir: str | Path = "formalized", mode: str | None = None,
              validate: bool = True, mutation: bool = True,
              allow_uncovered: bool = False, keep_work: bool = False,
              verbose: bool = False) -> FormalizeResult:
    cfg = cfg or load_config()
    spec = compile_requirement(*load_requirement(requirement_path))
    requirement_dir = Path(spec.source).resolve().parent if spec.source else Path.cwd()
    out = ensure_dir(out_dir)
    traces_dir = ensure_dir(out / "traces")

    mode_used, doctor, mode_notes = _resolve_mode(spec, cfg, mode)
    if spec.task.get("kind") == "lean" and mode_used != "lean":
        spec.lint.append({"level": "error", "code": "lean_unavailable", "clause_id": None,
                          "message": "Lean 任务需要 Lean 内核验证，但当前模式/环境不可用: "
                                     + "; ".join(mode_notes),
                          "suggestion": "安装 Lean（scripts/install_lean.sh）或改用 --mode lean"})

    good_traces, good_warnings = _load_sample_traces(spec.requirement["samples"].get("good_traces"),
                                                     requirement_dir, cfg, spec.task["task_id"])
    bad_traces, bad_warnings = _load_sample_traces(spec.requirement["samples"].get("bad_traces"),
                                                    requirement_dir, cfg, spec.task["task_id"])
    sample_warnings = good_warnings + bad_warnings
    if validate and not good_traces:
        spec.lint.append({"level": "error", "code": "no_good_traces", "clause_id": None,
                          "message": "没有可用的 good trace，spec 无法验证",
                          "suggestion": "在 samples.good_traces 中提供正样本"})
    if validate and not bad_traces:
        spec.lint.append({"level": "error", "code": "no_bad_traces", "clause_id": None,
                          "message": "没有可用的 bad trace：无法证明 spec 会拒绝坏结果（false accept 风险）",
                          "suggestion": "在 samples.bad_traces 中提供至少 1 条应被拒绝的 trace"})

    # 清理上一次运行的样本，避免旧文件混入（例如改名前的 good.jsonl/bad.jsonl）
    for stale in traces_dir.glob("*.jsonl"):
        try:
            stale.unlink()
        except OSError:
            pass
    _write_jsonl(traces_dir / "01_good.jsonl", [t.raw for t in good_traces])
    _write_jsonl(traces_dir / "02_bad.jsonl", [t.raw for t in bad_traces])

    validation: dict[str, Any] = {
        "good": [], "bad": [], "false_accepts": [], "false_rejects": [],
        "good_count": len(good_traces), "bad_count": len(bad_traces),
        "warnings": sample_warnings, "skipped": False,
        "config_only_rejections": [],
    }
    mutation_report: dict[str, Any] = {"enabled": False, "mutants": [], "by_clause": {},
                                       "uncovered_error_clauses": [], "unkilled": [],
                                       "warning_unkilled": [], "warnings": [], "kill_rate": None}
    gate_map = _gate_clause_map(spec)
    workdir = out / ".mutation_work"

    try:
        if validate and spec.valid:
            for trace in good_traces:
                try:
                    ev = evaluate_task(spec.task, trace, cfg, mode_used)
                except Exception as exc:
                    validation["good"].append({"trace_id": trace.trace_id, "passed": False,
                                               "error": repr(exc)})
                    validation["false_rejects"].append({"trace_id": trace.trace_id, "error": repr(exc)})
                    continue
                passed = ev.verified
                row = {"trace_id": trace.trace_id, "passed": passed, "score": round(ev.score, 2),
                       "failed_gates": [g.check_id for g in ev.gates if not g.passed]}
                validation["good"].append(row)
                if not passed:
                    validation["false_rejects"].append(row)
            for trace in bad_traces:
                try:
                    ev = evaluate_task(spec.task, trace, cfg, mode_used)
                except Exception as exc:
                    validation["bad"].append({"trace_id": trace.trace_id, "rejected": False,
                                              "error": repr(exc)})
                    validation["false_accepts"].append({"trace_id": trace.trace_id, "error": repr(exc)})
                    continue
                rejected = not ev.verified
                failed = [g.check_id for g in ev.gates if not g.passed]
                caught: list[str] = []
                for gate in failed:
                    caught.extend(gate_map.get(gate, []))
                row = {"trace_id": trace.trace_id, "rejected": rejected,
                       "failed_gates": failed, "caught_clauses": sorted(set(caught))}
                validation["bad"].append(row)
                if not rejected:
                    validation["false_accepts"].append(row)
                elif not caught:
                    # 被 config 级门禁（不是条款）拒绝：说明这条负样本没有检验到任何条款
                    validation["config_only_rejections"].append(row)
        else:
            validation["skipped"] = True

        if mutation and spec.valid and good_traces:
            if workdir.exists():
                shutil.rmtree(workdir, ignore_errors=True)
            mutants, sandbox = generate_mutants(spec, good_traces, cfg, workdir)
            mutation_report["enabled"] = True
            mutation_report["n_mutants"] = len(mutants)
            mutation_report["warnings"] = list(sandbox.warnings)
            clause_stats: dict[str, dict[str, Any]] = {
                c["id"]: {"mutants": 0, "targeted_kills": 0, "collateral_kills": 0,
                          "unkilled": [], "severity": c["severity"], "kind": c["kind"]}
                for c in spec.clauses
            }
            for mutant in mutants:
                try:
                    tr = parse_trace(mutant.trace_raw, source_path="<mutant:" + mutant.mutant_id + ">",
                                     base_dir=requirement_dir, fallback_id=mutant.mutant_id)
                    cfg2 = copy.deepcopy(cfg)
                    if mutant.artifacts_root:
                        cfg2["artifacts_root"] = mutant.artifacts_root
                    ev = evaluate_task(spec.task, tr, cfg2, mode_used)
                except Exception as exc:
                    mutation_report["mutants"].append({"mutant_id": mutant.mutant_id,
                                                       "target_clause": mutant.target_clause,
                                                       "error": repr(exc)})
                    clause_stats[mutant.target_clause]["unkilled"].append(mutant.mutant_id)
                    continue
                failed = [g.check_id for g in ev.gates if not g.passed]
                rejected = not ev.verified
                targeted = rejected and any(g in failed for g in mutant.expected_gates)
                collateral = rejected and not targeted
                row = {
                    "mutant_id": mutant.mutant_id,
                    "target_clause": mutant.target_clause,
                    "description": mutant.description,
                    "rejected": rejected,
                    "targeted_kill": targeted,
                    "collateral_kill": collateral,
                    "failed_gates": failed,
                    "expected_gates": list(mutant.expected_gates),
                    "artifacts_root": mutant.artifacts_root,
                }
                mutation_report["mutants"].append(row)
                stats = clause_stats[mutant.target_clause]
                stats["mutants"] += 1
                if targeted:
                    stats["targeted_kills"] += 1
                elif collateral:
                    stats["collateral_kills"] += 1
                else:
                    stats["unkilled"].append(mutant.mutant_id)
                    # warning/info 条款不是硬门禁，其变异"未 kill"不构成 spec 无效；
                    # 只有 error 条款的未 kill 才是真的过弱。
                    if stats["severity"] == "error":
                        mutation_report["unkilled"].append(row)
                    else:
                        mutation_report["warning_unkilled"].append(row)
            mutation_report["by_clause"] = clause_stats
            error_clauses = [c for c in spec.clauses if c["severity"] == "error"]
            mutation_report["uncovered_error_clauses"] = [
                c["id"] for c in error_clauses if clause_stats[c["id"]]["targeted_kills"] == 0]
            total = len(mutants)
            kills = sum(1 for m in mutation_report["mutants"] if m.get("targeted_kill"))
            mutation_report["kill_rate"] = round(kills / total, 4) if total else None
    finally:
        if not keep_work:
            shutil.rmtree(workdir, ignore_errors=True)

    issues: list[str] = []
    if spec.lint_errors():
        issues.append("lint 有 " + str(len(spec.lint_errors())) + " 个 error")
    if validation.get("false_accepts"):
        issues.append("有 " + str(len(validation["false_accepts"]))
                      + " 条坏 trace 被误判为通过（false accept）")
    if validation.get("false_rejects"):
        issues.append("有 " + str(len(validation["false_rejects"]))
                      + " 条 good trace 被误判为失败（false reject）")
    if validation.get("config_only_rejections"):
        sample_warnings.append("有 " + str(len(validation["config_only_rejections"]))
                               + " 条 bad trace 仅被 config 级门禁拒绝（未归因到任何条款），"
                               + "说明该负样本没有检验到条款语义")
    if mutation_report["enabled"]:
        if mutation_report.get("unkilled"):
            issues.append("有 " + str(len(mutation_report["unkilled"]))
                          + " 个变异未被拒绝（检查器过弱）")
        if mutation_report["uncovered_error_clauses"] and not allow_uncovered:
            issues.append("error 条款没有被定向变异覆盖: "
                          + ", ".join(mutation_report["uncovered_error_clauses"]))
    elif spec.valid and validate:
        issues.append("未执行变异测试（无法证明检查器能拒绝坏 trace）")
    if not spec.valid:
        verdict = "invalid"
    elif not validate or not mutation:
        # 只编译/lint 的中间态：不能声称"可评估"，也不算"错误"
        verdict = "unvalidated"
        issues.append("仅完成编译/lint（未执行正负样本验证或变异测试），不能作为可评估 spec 使用")
    elif issues:
        verdict = "invalid"
    else:
        verdict = "valid"

    # 把 spec 结论写进 task，供 lean_eval run 做"两级门禁"（invalid/unvalidated 拒绝执行）
    spec.task["spec"] = {"requirement_id": spec.requirement.get("requirement_id"),
                         "verdict": verdict}
    spec.task_hash = sha256_obj(spec.task)

    task_path = out / "task.jsonl"
    _write_jsonl(task_path, [spec.task])
    write_json(out / "requirement.json", spec.requirement)
    # 导出完整判定配置（而不只是 mode）：保证 formalize 与 run 用的是同一套检查器
    config_out: dict[str, Any] = copy.deepcopy(cfg)
    config_out["mode"] = mode_used
    write_json(out / "config.json", config_out)
    config_hash = sha256_obj(_stable_for_hash({
        k: cfg.get(k) for k in ("checks", "lean", "trace", "scoring", "rules",
                                "artifacts_root", "trace_base_dir", "mode")
    }))

    overrides = {"validate": bool(validate), "mutation": bool(mutation),
                 "allow_uncovered": bool(allow_uncovered)}
    certificate = _build_certificate(spec, mode_used, doctor, validation, mutation_report,
                                     verdict, issues, sample_warnings, overrides, config_hash)
    write_json(out / "spec_certificate.json", certificate)
    report_md = _render_report(spec, mode_used, doctor, validation, mutation_report,
                               verdict, issues, sample_warnings, out, config_hash)
    write_text(out / "spec_report.md", report_md)
    paths = {
        "task": str(task_path),
        "config": str(out / "config.json"),
        "requirement": str(out / "requirement.json"),
        "report": str(out / "spec_report.md"),
        "certificate": str(out / "spec_certificate.json"),
        "good_traces": str(traces_dir / "01_good.jsonl"),
        "bad_traces": str(traces_dir / "02_bad.jsonl"),
    }
    return FormalizeResult(spec=spec, mode=mode_used, validation=validation,
                           mutation=mutation_report, verdict=verdict,
                           report_md=report_md, certificate=certificate, paths=paths)


def _build_certificate(spec: CompiledSpec, mode: str, doctor: dict[str, Any],
                       validation: dict[str, Any], mutation: dict[str, Any],
                       verdict: str, issues: list[str],
                       sample_warnings: list[str],
                       overrides: dict[str, Any] | None = None,
                       config_hash: str = "") -> dict[str, Any]:
    clauses = [{
        "id": c["id"], "text": c["text"], "kind": c["kind"], "severity": c["severity"],
        "tier": c["tier"], "checker": (c.get("check") or {}).get("type"),
        "expected_gates": c.get("expected_gates") or [],
        "evidence": c.get("evidence") or {},
    } for c in spec.clauses]
    body = {
        "schema": "lean_eval/spec-certificate@1",
        "issued_at": now_iso(),
        "harness_version": __version__,
        "mode": mode,
        "evaluation_config_hash": config_hash,
        "lean_version": doctor.get("lean_version") or "",
        "requirement": {
            "requirement_id": spec.requirement.get("requirement_id"),
            "title": spec.requirement.get("title"),
            "version": spec.requirement.get("version"),
            "owner": spec.requirement.get("owner"),
            "source": spec.source,
            "hash": spec.requirement_hash,
        },
        "task": {"task_id": spec.task.get("task_id"), "kind": spec.task.get("kind"),
                 "hash": spec.task_hash},
        "clauses": clauses,
        "lint": {"errors": spec.lint_errors(), "warnings": spec.lint_warnings()},
        "validation": validation,
        "mutation": mutation,
        "verdict": verdict,
        "issues": issues,
        "sample_warnings": sample_warnings,
        "overrides": overrides or {},
    }
    body["root_hash"] = sha256_obj(_stable_for_hash({
        "requirement_hash": spec.requirement_hash,
        "task_hash": spec.task_hash,
        "clauses": clauses,
        "validation": validation,
        "mutation": mutation,
        "verdict": verdict,
        "overrides": overrides or {},
        "evaluation_config_hash": config_hash,
        "harness_version": body["harness_version"],
        "mode": mode,
        "lean_version": body["lean_version"],
    }))
    return body


def _table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(lines)


def _render_report(spec: CompiledSpec, mode: str, doctor: dict[str, Any],
                   validation: dict[str, Any], mutation: dict[str, Any],
                   verdict: str, issues: list[str], sample_warnings: list[str],
                   out: Path, config_hash: str = "") -> str:
    req = spec.requirement
    lines: list[str] = []
    add = lines.append
    add("# 需求形式化报告：" + str(req.get("title") or req.get("requirement_id")))
    add("")
    add("> 结论：**" + {"valid": "可评估（valid）", "invalid": "不可评估（invalid）",
                          "unvalidated": "未验证（unvalidated，仅编译/lint）"}.get(verdict, verdict) + "**")
    add("> 本报告由 lean_eval formalize 生成；spec 证书见同目录 spec_certificate.json。")
    add("")
    add("## 1. 需求与产物")
    add("")
    add(_table(["项目", "值"], [
        ["requirement_id", str(req.get("requirement_id"))],
        ["版本 / 负责人", str(req.get("version")) + " / " + str(req.get("owner"))],
        ["task_id / 类型", str(spec.task.get("task_id")) + " / " + str(spec.task.get("kind"))],
        ["验证模式", mode + (("（" + str(doctor.get("lean_version") or "?")[:70] + "）") if mode == "lean" else "")],
        ["需求哈希", spec.requirement_hash[:16] + "..."],
        ["任务哈希", spec.task_hash[:16] + "..."],
        ["评估配置哈希", (config_hash[:16] + "...") if config_hash else "-"],
        ["输出目录", str(out)],
    ]))
    add("")
    add("## 2. 条款 → 检查器映射（命题落地）")
    add("")
    rows = []
    for c in spec.clauses:
        check = c.get("check") or {}
        rows.append([c["id"], c["kind"], c["tier"], c["severity"],
                     truncate(c["text"], 80), str(check.get("type") or "-"),
                     ", ".join(c.get("expected_gates") or []) or "-",
                     "是" if c.get("compiled_rule") else ("Lean 门禁" if c["kind"] == "proof" else "否")])
    add(_table(["条款", "kind", "层级", "级别", "需求原文（截断）", "检查器", "期望门禁", "已编译"], rows))
    add("")
    add("证据契约（每条命题依赖的证据）：")
    add("")
    ev_rows = []
    for c in spec.clauses:
        ev = c.get("evidence") or {}
        if ev:
            ev_rows.append([c["id"], json.dumps(ev, ensure_ascii=False)])
    add(_table(["条款", "evidence"], ev_rows) if ev_rows else "（未声明）")
    add("")
    add("## 3. Lint（需求可判定性检查）")
    add("")
    if spec.lint:
        add(_table(["级别", "code", "条款", "说明", "建议"], [
            [f["level"], f["code"], f.get("clause_id") or "-", f["message"], f.get("suggestion") or "-"]
            for f in spec.lint]))
    else:
        add("无 lint 问题。")
    add("")
    add("## 4. 正/负样本验证")
    add("")
    good_rows = [[r["trace_id"], "通过" if r.get("passed") else "失败",
                  str(r.get("score", "-")), ", ".join(r.get("failed_gates") or []) or "-"]
                 for r in validation.get("good", [])]
    bad_rows = [[r["trace_id"], "拒绝" if r.get("rejected") else "误放行",
                 ", ".join(r.get("caught_clauses") or []) or "-",
                 ", ".join(r.get("failed_gates") or []) or "-"]
                for r in validation.get("bad", [])]
    add("**Good traces（应通过）**")
    add("")
    add(_table(["trace", "结果", "分数", "失败门禁"], good_rows) if good_rows else "（无）")
    add("")
    add("**Bad traces（应拒绝）**")
    add("")
    add(_table(["trace", "结果", "命中的条款", "失败门禁"], bad_rows) if bad_rows else "（无）")
    add("")
    add("## 5. 变异测试（检查器能不能抓住坏 trace）")
    add("")
    if not mutation.get("enabled"):
        add("未执行（--no-mutation 或 spec/样本不满足条件）。")
    else:
        rows = []
        for cid, st in (mutation.get("by_clause") or {}).items():
            rows.append([cid, st["severity"], st["mutants"], st["targeted_kills"],
                         st["collateral_kills"], ", ".join(st["unkilled"]) or "-"])
        add(_table(["条款", "级别", "变异数", "定向 kill", "附带 kill", "未 kill"], rows))
        add("")
        add("- 定向变异 kill 率：**"
            + (str(mutation.get("kill_rate")) if mutation.get("kill_rate") is not None else "-") + "**")
        if mutation.get("uncovered_error_clauses"):
            add("- 未被定向覆盖的 error 条款：" + ", ".join(mutation["uncovered_error_clauses"]))
        if mutation.get("warnings"):
            add("- 变异告警：")
            for w in mutation["warnings"]:
                add("  - " + w)
    add("")
    add("## 6. 结论与问题")
    add("")
    if issues:
        for item in issues:
            add("- " + item)
    else:
        add("- spec 通过 lint、样本验证与变异测试，可交给 lean_eval 做批量评估。")
    if sample_warnings:
        add("")
        add("样本告警：")
        for w in sample_warnings:
            add("- " + w)
    add("")
    if verdict == "valid":
        add("## 7. 下一步（可直接执行）")
        add("")
        add(FENCE + "bash")
        add("python3 -m lean_eval run \\")
        add("  --tasks " + str(out / "task.jsonl") + " \\")
        add("  --traces " + str(out / "traces") + " \\")
        add("  --config " + str(out / "config.json") + " \\")
        add("  --out reports/" + str(spec.task.get("task_id")) + " --quiet")
        add(FENCE)
    else:
        add("## 7. 下一步（先修正 spec）")
        add("")
        add("当前 spec 结论是 " + verdict + "，不要直接用它做批量评估（lean_eval run 会拒绝执行）。")
        add("请按第 6 节的问题清单修正需求/样本/检查器后重跑 formalize。")
    add("")
    add("> 注意：本目录下的 good/bad trace 只用于验证 spec；真实评估请换成生产 trace。")
    add("")
    return "\n".join(lines)
