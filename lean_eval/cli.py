"""lean_eval.cli — 命令行入口。

用法：
    python -m lean_eval run   --tasks examples/tasks/lean_tasks.jsonl --traces examples/traces/lean
    python -m lean_eval run   --tasks examples/tasks/business_tasks.jsonl --traces examples/traces/business --config examples/configs/business.json
    python -m lean_eval check --file proof.lean --statement "theorem t : 1+1=2"
    python -m lean_eval doctor
    python -m lean_eval init  --dir my_eval

退出码：
    0 = 全部任务通过（且覆盖率达标）；2 = 有任务未通过/缺 trace；1 = 用法或配置错误。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import __version__
from .business import analyze_portfolio, load_portfolio, validate_portfolio, write_roadmaps
from .config import PROFILES, load_config
from .data_contract import pipeline as data_contract
from .fde_loop import run_loop as run_fde_loop
from .formalize import formalize as run_formalize
from .lean_runner import doctor as lean_doctor
from .leanify import generate_lean
from .ontology import (analyze_ontology, compile_ontology, diagnose_certificate,
                       generate_questions, load_ontology, render_diagnosis,
                       validate_ontology)
from .requirements import load_requirement as load_requirement_file
from .models import Check, TaskEval
from .report import build_report, console_summary, write_reports
from .score import aggregate, evaluate_task
from .tasks import load_tasks, normalize_task
from .trace import load_traces, normalize_trace_stats, parse_trace
from .util import now_iso, write_text

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_FAIL = 2


def _add_config_args(parser: Any) -> None:
    parser.add_argument("--config", help="配置文件路径（JSON）")
    parser.add_argument("--profile", choices=sorted(PROFILES),
                        help="预设 profile: " + ", ".join(sorted(PROFILES)))
    parser.add_argument("--mode", choices=["auto", "static", "lean"], help="验证模式（默认读配置/auto）")


def build_parser() -> Any:
    parser = argparse.ArgumentParser(
        prog="lean-eval",
        description="类 Lean 的 trace 驱动自动化评估器：静态审计 + Lean 内核验证 + 规则引擎 + 报告/证书",
    )
    parser.add_argument("--version", action="version", version="lean_eval " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)
    data_contract.add_command(sub)

    run = sub.add_parser("run", help="批量评估：tasks x traces")
    run.add_argument("--tasks", nargs="+", required=True, help="task 文件或目录（jsonl/json）")
    run.add_argument("--traces", nargs="+", required=True, help="trace 文件或目录（jsonl/json）")
    run.add_argument("--out", help="报告输出目录（默认 reports/run-<时间戳>）")
    run.add_argument("--fail-under", type=float, help="通过率阈值（0-1），默认要求 100%% 且覆盖率 100%%")
    run.add_argument("--allow-missing-traces", action="store_true", help="允许部分 task 没有 trace")
    run.add_argument("--no-report", action="store_true", help="不写报告文件，只在终端输出")
    run.add_argument("--quiet", action="store_true", help="只输出最终摘要")
    run.add_argument("--json", action="store_true", help="以 JSON 打印 summary")
    run.add_argument("--allow-unvalidated-spec", action="store_true",
                     help="允许执行 spec 结论为 invalid/unvalidated 的 task（默认拒绝）")
    run.add_argument("--fde-metrics", help="FDE 指标 JSON 路径（TaskLib Reuse Ratio / Correction Rounds）")
    _add_config_args(run)

    doctor = sub.add_parser("doctor", help="检查 Lean/Python 环境")
    doctor.add_argument("--config")
    doctor.add_argument("--profile", choices=sorted(PROFILES))
    doctor.add_argument("--json", action="store_true", help="输出 JSON")

    check = sub.add_parser("check", help="单文件检查：编译 + 公理审计")
    check.add_argument("--file", required=True, help="Lean 文件路径")
    check.add_argument("--statement", help="任务命题（不给则从文件里的定理声明反推）")
    check.add_argument("--theorem-name", help="被审计的定理名（不给则自动取文件里第一个 theorem/lemma）")
    check.add_argument("--imports", nargs="*", default=[], help="额外 import")
    check.add_argument("--json", action="store_true", help="输出 JSON")
    _add_config_args(check)

    formalize = sub.add_parser("formalize", help="把业务需求编译成可评估 task，并验证 spec 本身（lint/样本/变异）")
    formalize.add_argument("--requirements", required=True, help="需求文件（JSON，或含 json 代码块的 Markdown）")
    formalize.add_argument("--out", help="输出目录（默认 formalized/<requirement_id>）")
    formalize.add_argument("--no-validate", action="store_true", help="跳过正/负样本验证")
    formalize.add_argument("--no-mutation", action="store_true", help="跳过变异测试")
    formalize.add_argument("--allow-uncovered", action="store_true", help="允许部分 error 条款没有定向变异")
    formalize.add_argument("--keep-work", action="store_true", help="保留变异沙箱（调试用）")
    formalize.add_argument("--json", action="store_true", help="输出 spec 证书 JSON")
    formalize.add_argument("--quiet", action="store_true", help="保留参数（formalize 总是打印结论摘要）")
    _add_config_args(formalize)

    fde = sub.add_parser("fde", help="AI FDE：验收本体 → requirement → auto-Lean → 闭环诊断")
    fde_sub = fde.add_subparsers(dest="fde_action", required=True)
    fde_validate = fde_sub.add_parser("validate", help="校验 FDE ontology")
    fde_validate.add_argument("--ontology", default="business/fde/interactive_graph.ontology.json")
    fde_analyze = fde_sub.add_parser("analyze", help="分析 ontology 覆盖率/就绪度/下一步")
    fde_analyze.add_argument("--ontology", default="business/fde/interactive_graph.ontology.json")
    fde_analyze.add_argument("--json", action="store_true")
    fde_questions = fde_sub.add_parser("questions", help="生成澄清问题")
    fde_questions.add_argument("--ontology", default="business/fde/interactive_graph.ontology.json")
    fde_questions.add_argument("--json", action="store_true")
    fde_compile = fde_sub.add_parser("compile", help="ontology → 自包含 requirement 包")
    fde_compile.add_argument("--ontology", default="business/fde/interactive_graph.ontology.json")
    fde_compile.add_argument("--out", default=None)
    fde_leanify = fde_sub.add_parser("leanify", help="ontology → Lean 定理陈述骨架（含 sorry）")
    fde_leanify.add_argument("--ontology", default="business/fde/interactive_graph.ontology.json")
    fde_leanify.add_argument("--out", default=None)
    fde_leanify.add_argument("--check", action="store_true", help="调用 Lean 编译骨架（允许 sorry warning）")
    _add_config_args(fde_leanify)
    fde_loop = fde_sub.add_parser("loop", help="端到端闭环：编译 → formalize → 候选迭代 → 诊断")
    fde_loop.add_argument("--ontology", default="business/fde/interactive_graph.ontology.json")
    fde_loop.add_argument("--out", default=None)
    fde_loop.add_argument("--candidates", default="business/fde/candidates")
    fde_loop.add_argument("--no-validate", action="store_true")
    fde_loop.add_argument("--no-mutation", action="store_true")
    _add_config_args(fde_loop)
    fde_diag = fde_sub.add_parser("diagnose", help="把 spec 证书/评估失败归因到五层")
    fde_diag.add_argument("--ontology", default="business/fde/interactive_graph.ontology.json")
    fde_diag.add_argument("--cert", required=True, help="spec_certificate.json 路径")
    fde_diag.add_argument("--out", default=None, help="诊断报告输出路径（.md）")

    roadmap = sub.add_parser("roadmap", help="业务组合拆解 → 形式化任务矩阵 → Lean 路线图")
    roadmap.add_argument("--portfolio", default="business/portfolio.json", help="业务组合 JSON 路径")
    roadmap.add_argument("--out", default="roadmaps", help="路线图输出目录")
    roadmap.add_argument("--check", action="store_true", help="只校验 portfolio，不写文件")
    roadmap.add_argument("--no-requirements", action="store_true", help="不生成 requirement 骨架")
    roadmap.add_argument("--json", action="store_true", help="输出分析 JSON")
    _add_config_args(roadmap)

    init = sub.add_parser("init", help="生成一个可运行的评估工程模板")
    init.add_argument("--dir", default="my_eval", help="目标目录")
    init.add_argument("--force", action="store_true", help="覆盖已有文件")
    return parser


def _load_cfg(args: Any) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    mode = getattr(args, "mode", None)
    if mode:
        overrides["mode"] = mode
    return load_config(getattr(args, "config", None), getattr(args, "profile", None),
                       overrides or None)


def _doctor_for_mode(cfg: dict[str, Any]) -> dict[str, Any]:
    """static 模式下不探测 Lean（避免每次 CLI 启动多花数秒）；lean/auto 才真正探测。"""
    requested = str(cfg.get("mode") or "auto")
    if requested == "static":
        return {"available": False, "lean_path": None, "lean_version": "", "lake_available": False,
                "lake_version": "", "skipped": "mode=static，未探测 Lean"}
    return lean_doctor(cfg)


def _resolve_mode(cfg: dict[str, Any], doc: dict[str, Any]) -> str:
    requested = str(cfg.get("mode") or "auto")
    if requested == "auto":
        return "lean" if doc.get("available") else "static"
    if requested not in {"static", "lean"}:
        raise ValueError("未知 mode: " + requested)
    return requested


def _safe_evaluate(task: dict[str, Any], trace: Any, cfg: dict[str, Any], mode: str) -> TaskEval:
    try:
        return evaluate_task(task, trace, cfg, mode)
    except Exception as exc:  # 评估器自身异常也必须显式失败，不能静默通过
        chk = Check("harness.error", "static", "error", False,
                    "评估器内部异常: " + repr(exc),
                    {"traceback": traceback.format_exc()[-2000:]})
        return TaskEval(
            task_id=task["task_id"],
            trace_id=trace.trace_id,
            tags=list(task.get("tags") or []),
            verified=False,
            score=0.0,
            trust="unverified",
            gates=[chk],
            warnings=[],
            candidate=None,
            lean={},
            trace_stats=normalize_trace_stats(trace),
            suggestions=["评估器异常，请检查 task/trace 格式或提交 issue"],
            evidence={"trace_hash": trace.hash, "error": repr(exc)},
        )


def cmd_run(args: Any) -> int:
    cfg = _load_cfg(args)
    doc = _doctor_for_mode(cfg)
    mode = _resolve_mode(cfg, doc)
    tasks = load_tasks(args.tasks)
    blocked = []
    for task in tasks:
        meta = task.get("spec") or {}
        verdict = meta.get("verdict")
        if verdict and verdict != "valid" and not args.allow_unvalidated_spec:
            blocked.append(str(task.get("task_id")) + "（spec=" + str(verdict) + "）")
    if blocked:
        print("错误: 以下 task 的 spec 未通过 formalize 验证，拒绝执行: " + ", ".join(blocked),
              file=sys.stderr)
        print("请先修正 spec 并重跑 formalize；确需执行可加 --allow-unvalidated-spec。",
              file=sys.stderr)
        return EXIT_FAIL
    traces = load_traces(args.traces, mapping=(cfg.get("trace") or {}).get("field_map"),
                         base_dir_override=cfg.get("trace_base_dir"))
    task_map = {t["task_id"]: t for t in tasks}
    known = [tr for tr in traces if tr.task_id in task_map]
    skipped = len(traces) - len(known)
    if skipped:
        unknown = sorted({tr.task_id for tr in traces if tr.task_id not in task_map})
        print("警告: " + str(skipped) + " 条 trace 的 task_id 不在 task 清单中，已跳过: "
              + ", ".join(unknown[:8]), file=sys.stderr)
    traces_by_task: dict[str, list[Any]] = defaultdict(list)
    for tr in known:
        traces_by_task[tr.task_id].append(tr)

    run_id = time.strftime("%Y%m%d-%H%M%S")
    started_at = now_iso()
    evals: list[TaskEval] = []
    total = sum(len(v) for v in traces_by_task.values())
    idx = 0
    if mode == "static":
        print("提示: 当前为 static 模式（未做 Lean 内核验证）。", file=sys.stderr)
    for task in tasks:
        for tr in traces_by_task.get(task["task_id"], []):
            idx += 1
            ev = _safe_evaluate(task, tr, cfg, mode)
            evals.append(ev)
            if not args.quiet:
                print("[" + str(idx) + "/" + str(total) + "] " + task["task_id"] + " / " + tr.trace_id
                      + " -> " + ("PASS" if ev.verified else "FAIL")
                      + "  score=" + str(round(ev.score, 1))
                      + ("  trust=" + ev.trust if ev.verified else ""), flush=True)

    summary = aggregate(tasks, evals, cfg, mode, doc, skipped)
    run_meta = {
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": now_iso(),
        "mode": mode,
        "requested_mode": str(cfg.get("mode") or "auto"),
        "profile": cfg.get("profile"),
        "harness_version": __version__,
        "lean": doc,
        "cwd": str(Path.cwd()),
        "tasks_path": [str(p) for p in args.tasks],
        "traces_path": [str(p) for p in args.traces],
    }
    if getattr(args, "fde_metrics", None):
        run_meta["fde_metrics"] = json.loads(Path(args.fde_metrics).read_text(encoding="utf-8"))
    report = build_report(run_meta, tasks, evals, summary, cfg, mode)
    paths: dict[str, str] = {}
    if not args.no_report:
        out_dir = args.out or str(Path("reports") / ("run-" + run_id))
        paths = write_reports(out_dir, report, cfg)

    if args.json:
        print(json.dumps({"summary": summary, "paths": paths}, ensure_ascii=False, indent=2))
    else:
        print()
        print(console_summary(report, paths))

    if args.fail_under is not None:
        ok = summary["verified_rate"] >= args.fail_under
        if not args.allow_missing_traces:
            ok = ok and summary["coverage"] >= 1.0
    else:
        ok = summary["verdict"] == "pass"
    return EXIT_OK if ok else EXIT_FAIL


def cmd_formalize(args: Any) -> int:
    cfg = _load_cfg(args)
    req, _source = load_requirement_file(args.requirements)
    out_dir = args.out or str(Path("formalized") / str(req.get("requirement_id") or "spec"))
    result = run_formalize(
        requirement_path=args.requirements,
        cfg=cfg,
        out_dir=out_dir,
        mode=getattr(args, "mode", None),
        validate=not args.no_validate,
        mutation=not args.no_mutation,
        allow_uncovered=args.allow_uncovered,
        keep_work=args.keep_work,
    )
    cert = result.certificate
    if args.json:
        print(json.dumps(cert, ensure_ascii=False, indent=2))
    else:
        spec = result.spec
        errors = [c for c in spec.clauses if c["severity"] == "error"]
        print("需求: " + str(spec.requirement.get("requirement_id")) + " · " + str(spec.requirement.get("title")))
        verdict_label = {"valid": "VALID（可评估）", "invalid": "INVALID（需修正 spec）",
                         "unvalidated": "UNVALIDATED（仅编译/lint，未验证）"}.get(result.verdict, result.verdict)
        print("结论: " + verdict_label + "   模式: " + result.mode)
        print("条款: " + str(len(spec.clauses)) + "（error " + str(len(errors)) + "）"
              + "   lint: " + str(len(spec.lint_errors())) + " error / "
              + str(len(spec.lint_warnings())) + " warning"
              + "   样本: good " + str(result.validation.get("good_count"))
              + " / bad " + str(result.validation.get("bad_count"))
              + "   mutation kill: " + str(result.mutation.get("kill_rate")))
        failed = [
            ("false_accept", len(result.validation.get("false_accepts") or [])),
            ("false_reject", len(result.validation.get("false_rejects") or [])),
            ("unkilled_mutant", len(result.mutation.get("unkilled") or [])),
            ("uncovered_clause", len(result.mutation.get("uncovered_error_clauses") or [])),
        ]
        failed = [name + "=" + str(n) for name, n in failed if n]
        if failed:
            print("问题: " + ", ".join(failed))
        for item in cert.get("issues") or []:
            print("  - " + item)
        for name in ("report", "certificate", "task", "config"):
            if name in result.paths:
                print("  " + name + ": " + result.paths[name])
        if result.valid:
            print("下一步: python3 -m lean_eval run --tasks " + result.paths["task"]
                  + " --traces " + str(Path(out_dir) / "traces")
                  + " --config " + result.paths["config"] + " --quiet")
        else:
            print("下一步: 先修正 spec（见 " + result.paths["report"] + "），再重跑 formalize")
    return EXIT_OK if result.valid else EXIT_FAIL


def cmd_roadmap(args: Any) -> int:
    try:
        portfolio = load_portfolio(args.portfolio)
    except ValueError as exc:
        print("错误: " + str(exc), file=sys.stderr)
        return EXIT_ERROR
    errors, warnings = validate_portfolio(portfolio, root=Path("."))
    for item in warnings:
        if not getattr(args, "quiet", False):
            print("警告: " + item, file=sys.stderr)
    if errors:
        print("portfolio 校验失败（" + str(len(errors)) + " 个 error）:", file=sys.stderr)
        for item in errors[:20]:
            print("  - " + item, file=sys.stderr)
        return EXIT_ERROR
    analysis = analyze_portfolio(portfolio)
    if args.json:
        print(json.dumps(analysis, ensure_ascii=False, indent=2))
        return EXIT_OK
    if args.check:
        print("portfolio: " + str(portfolio.get("portfolio_id")) + "  OK")
        print("业务线 " + str(analysis["businesses"]) + " · 任务 " + str(analysis["tasks_total"])
              + " · 条款 " + str(analysis["clauses_total"])
              + " · T1/T2/T3 = " + str(analysis["by_tier"].get("T1", 0)) + "/"
              + str(analysis["by_tier"].get("T2", 0)) + "/" + str(analysis["by_tier"].get("T3", 0))
              + " · Lean 不变量 " + str(analysis["lean_invariants"])
              + " · 加权就绪度 " + str(round(analysis["readiness"] * 100, 1)) + "%")
        return EXIT_OK
    paths = write_roadmaps(portfolio, args.out, root=Path("."),
                           include_requirements=not args.no_requirements)
    print("业务组合: " + str(portfolio.get("portfolio_id")))
    print("业务线 " + str(analysis["businesses"]) + " · 任务 " + str(analysis["tasks_total"])
          + " · 条款 " + str(analysis["clauses_total"])
          + " · T1/T2/T3 = " + str(analysis["by_tier"].get("T1", 0)) + "/"
          + str(analysis["by_tier"].get("T2", 0)) + "/" + str(analysis["by_tier"].get("T3", 0))
          + " · 加权就绪度 " + str(round(analysis["readiness"] * 100, 1)) + "%")
    print("生成文件 " + str(len(paths)) + " 个：")
    for name in ("portfolio", "analysis"):
        if name in paths:
            print("  " + name + ": " + paths[name])
    print("  business 路线图: " + str(Path(args.out)))
    if not args.no_requirements:
        print("  requirement 骨架: " + str(Path(args.out) / "requirements"))
    print("校验: python3 -m lean_eval roadmap --portfolio " + str(args.portfolio) + " --check")
    return EXIT_OK


def _fde_validate(ontology_path: str) -> tuple[dict[str, Any], list[str], list[str]]:
    ontology = load_ontology(ontology_path)
    errors, warnings = validate_ontology(ontology, root=Path(ontology_path).resolve().parent)
    return ontology, errors, warnings


def cmd_fde(args: Any) -> int:
    action = args.fde_action
    if action == "validate":
        _ontology, errors, warnings = _fde_validate(args.ontology)
        for item in warnings:
            print("警告: " + item, file=sys.stderr)
        if errors:
            print("ontology 校验失败（" + str(len(errors)) + " 个 error）:", file=sys.stderr)
            for item in errors[:20]:
                print("  - " + item, file=sys.stderr)
            return EXIT_ERROR
        print("ontology: " + str(args.ontology) + "  OK")
        return EXIT_OK
    if action == "analyze":
        ontology = load_ontology(args.ontology)
        analysis = analyze_ontology(ontology)
        if args.json:
            print(json.dumps(analysis, ensure_ascii=False, indent=2))
            return EXIT_OK
        print("ontology: " + str(ontology.get("ontology_id")))
        print("条款 " + str(analysis["requirements"]) + " · T1/T2/T3/T4 = "
              + "/".join(str(analysis["by_tier"].get(t, 0)) for t in ("T1", "T2", "T3", "T4"))
              + " · 可判定 " + str(analysis["decidable"])
              + " · 形式化目标 " + str(analysis["formal_targets"])
              + " · 定理 " + str(analysis["theorems"]))
        print("样本 good/bad = " + str(analysis["samples_good"]) + "/" + str(analysis["samples_bad"])
              + " · blocking unknowns " + str(analysis["blocking_unknowns"])
              + " · 就绪度 " + str(round(analysis["readiness"] * 100, 1)) + "%")
        print("下一步:")
        for item in analysis["next_actions"]:
            print("  - " + item)
        return EXIT_OK
    if action == "questions":
        ontology = load_ontology(args.ontology)
        questions = generate_questions(ontology)
        if args.json:
            print(json.dumps(questions, ensure_ascii=False, indent=2))
            return EXIT_OK
        print("澄清问题 " + str(len(questions)) + " 个:")
        for q in questions:
            print("  [" + ("BLOCK" if q["blocking"] else "normal") + "] " + q["id"] + " (" + q["owner"] + "): " + q["question"])
        return EXIT_OK
    if action == "compile":
        oid = str(load_ontology(args.ontology).get("ontology_id"))
        out = args.out or str(Path("formalized") / "fde" / oid)
        package = compile_ontology(args.ontology, out)
        print("ontology: " + str(package["ontology_id"]))
        print("requirement: " + str(package["requirement_path"]))
        print("clauses: " + str(len(package["clauses"])) + " → " + ", ".join(package["clauses"]))
        print("spec 编译: " + ("VALID" if package["spec_valid"] else "INVALID")
              + " · lint " + str(len(package["lint_errors"])) + " error")
        if package["lint_errors"]:
            for item in package["lint_errors"]:
                print("  - " + str(item.get("code")) + ": " + str(item.get("message")), file=sys.stderr)
        print("samples: " + str(package["samples"]) + " · config: " + str(package["config_path"]))
        return EXIT_OK if package["spec_valid"] else EXIT_FAIL
    if action == "leanify":
        oid = str(load_ontology(args.ontology).get("ontology_id"))
        out = args.out or str(Path("formalized") / "fde" / oid / "lean")
        cfg = _load_cfg(args)
        manifest = generate_lean(args.ontology, out, check=args.check, cfg=cfg)
        for item in manifest["files"]:
            print("Lean 骨架: " + str(item["file"]))
            print("  template: " + str(item["template"]) + " · data_hash: " + str(item["data_hash"])[:16]
                  + " · file_hash: " + str(item["file_hash"])[:16])
            print("  theorems: " + ", ".join(t["name"] for t in item["theorems"]))
            compile_info = item.get("compile")
            if compile_info:
                if compile_info.get("available"):
                    print("  编译: " + ("OK（含 sorry warning）" if compile_info.get("ok") else "FAILED"))
                    if not compile_info.get("ok"):
                        print(compile_info.get("stderr", "")[-800:], file=sys.stderr)
                else:
                    print("  编译: 跳过（" + str(compile_info.get("stderr")) + "）")
        print("manifest: " + str(Path(out) / "lean_manifest.json"))
        if args.check and any((f.get("compile") or {}).get("ok") is False for f in manifest["files"]):
            return EXIT_FAIL
        return EXIT_OK
    if action == "loop":
        oid = str(load_ontology(args.ontology).get("ontology_id"))
        out = args.out or str(Path("formalized") / "fde" / oid / "loop")
        cfg = _load_cfg(args)
        report = run_fde_loop(args.ontology, out, candidates_dir=args.candidates,
                              validate=not args.no_validate, mutation=not args.no_mutation, cfg=cfg)
        print("ontology: " + str(report["ontology_id"]))
        print("spec: " + str(report["spec_verdict"]) + " · root " + str(report["spec_root_hash"])[:16])
        print("样本: good/bad = " + str(report["sample_validation"]["good_count"]) + "/"
              + str(report["sample_validation"]["bad_count"])
              + " · mutation kill " + str(report["sample_validation"]["mutation_kill_rate"]))
        for it in report["iterations"]:
            failed = []
            for row in it.get("rows") or []:
                failed.extend(row.get("failed_gates") or [])
            print("迭代 " + str(it["iteration"]) + ": " + ("PASS" if it["passed"] else "FAIL")
                  + " · " + str(it["trace_count"]) + " trace"
                  + ((" · 失败门禁 " + ", ".join(sorted(set(failed)))) if failed else ""))
        print("闭环收敛: " + ("是" if report["converged"] else "否"))
        print("报告: " + str(Path(out) / "loop_report.md"))
        print("诊断: " + str(len(report["diagnosis"].get("actions") or [])) + " 个动作（见报告）")
        return EXIT_OK if report["converged"] else EXIT_FAIL
    if action == "diagnose":
        cert = json.loads(Path(args.cert).read_text(encoding="utf-8"))
        ontology = load_ontology(args.ontology) if args.ontology else None
        diag = diagnose_certificate(cert, ontology)
        text = render_diagnosis(diag, str((ontology or {}).get("ontology_id") or ""))
        print(text)
        if args.out:
            write_text(Path(args.out), text)
            print("诊断报告: " + str(args.out))
        return EXIT_OK
    print("未知 fde action: " + str(action), file=sys.stderr)
    return EXIT_ERROR


def cmd_doctor(args: Any) -> int:
    cfg = _load_cfg(args)
    doc = lean_doctor(cfg)
    out = {
        "harness_version": __version__,
        "python": doc.get("python"),
        "lean": {"available": doc.get("available"), "path": doc.get("lean_path"),
                 "version": doc.get("lean_version")},
        "lake": {"available": doc.get("lake_available"), "path": doc.get("lake_path"),
                 "version": doc.get("lake_version")},
        "mode": _resolve_mode(cfg, doc),
        "ready": bool(doc.get("available")),
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("lean_eval " + __version__)
        print("Python: " + str(out["python"]))
        print("Lean  : " + ("可用 · " + str(out["lean"]["version"]) if out["lean"]["available"] else "未找到"))
        print("Lake  : " + ("可用" if out["lake"]["available"] else "未找到"))
        print("模式  : " + out["mode"])
    return EXIT_OK


def _guess_theorem_name(code: str) -> str:
    import re
    m = re.search(r"(?m)^\s*(?:theorem|lemma)\s+([A-Za-z_][A-Za-z0-9_']*)", code)
    return m.group(1) if m else ""


def cmd_check(args: Any) -> int:
    cfg = _load_cfg(args)
    doc = _doctor_for_mode(cfg)
    mode = _resolve_mode(cfg, doc)
    file_path = Path(args.file)
    if not file_path.is_file():
        raise FileNotFoundError("文件不存在: " + str(file_path))
    text = file_path.read_text(encoding="utf-8")
    theorem = args.theorem_name or _guess_theorem_name(text)
    statement = args.statement or ""
    if not statement and theorem:
        from .extract import find_theorem_decl
        decl = find_theorem_decl(text, theorem)
        statement = decl["signature"] if decl else ""
    task = normalize_task({
        "task_id": "adhoc",
        "kind": "lean",
        "tags": ["adhoc"],
        "lean": {"statement": statement, "theorem_name": theorem, "imports": args.imports or []},
    })
    trace = parse_trace({
        "trace_id": "adhoc-check",
        "task_id": "adhoc",
        "messages": [],
        "final": {"proof": text},
    })
    ev = evaluate_task(task, trace, cfg, mode)
    result = ev.to_dict()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("文件: " + str(file_path) + "  定理: " + (theorem or "(未识别)"))
        print("模式: " + mode + "  结果: " + ("通过" if ev.verified else "未通过")
              + "  score=" + str(round(ev.score, 1)))
        for g in ev.gates:
            print("  [" + ("PASS" if g.passed else "FAIL") + "] " + g.check_id + ": " + g.message)
        lean = ev.lean or {}
        if lean:
            print("  Lean: exit=" + str(lean.get("exit_code")) + " axioms=" + str(lean.get("axioms")))
        for s in ev.suggestions:
            print("  建议: " + s)
    return EXIT_OK if ev.verified else EXIT_FAIL


def cmd_init(args: Any) -> int:
    target = Path(args.dir)
    readme_lines = [
        "# 我的 Lean 类评估工程",
        "",
        "## 快速开始",
        "",
        "1. 安装 Lean（如果没有）：见仓库 scripts/install_lean.sh",
        "2. 在 lean4agent 仓库根目录运行评估（本工程只放数据，不放代码）：",
        "",
        "    python -m lean_eval run --tasks <本目录>/tasks.jsonl --traces <本目录>/traces --config <本目录>/config.json",
        "",
        "3. 打开报告 reports/run-*/dashboard.html，或直接看 summary.md。",
        "",
        "## 如何接入自己的业务 trace",
        "",
        "把 agent 的 trace 转成 JSONL：每条一行，字段 trace_id、task_id、messages、final.answer 或 final.proof、usage。",
        "如果你的字段名不同，在 config.json 的 trace.field_map 里做映射。",
        "",
        "规则类型见仓库 docs/04-eval-blueprint.md。",
        "",
    ]
    files = {
        "config.json": json.dumps({
            "mode": "auto",
            "lean": {"imports": ["Init"]},
            "scoring": {"budgets": {"steps": 24, "tokens": 60000, "attempts": 4}},
        }, ensure_ascii=False, indent=2) + "\n",
        "tasks.jsonl": json.dumps({
            "task_id": "demo_add_comm",
            "kind": "lean",
            "tags": ["demo", "easy"],
            "nl": "证明自然数加法交换律",
            "lean": {"theorem_name": "demo_add_comm",
                     "statement": "theorem demo_add_comm (a b : Nat) : a + b = b + a"},
        }, ensure_ascii=False) + "\n" + json.dumps({
            "task_id": "demo_business",
            "kind": "trace_rules",
            "tags": ["demo", "business"],
            "nl": "示例业务验收：最终答案里必须有 DONE 标记",
            "rules": [{"id": "answer.done", "type": "final_answer_contains",
                       "pattern": "DONE", "severity": "error"}],
        }, ensure_ascii=False) + "\n",
        "traces/sample.jsonl": json.dumps({
            "trace_id": "good-1",
            "task_id": "demo_add_comm",
            "agent": {"name": "demo-agent", "model": "demo-model"},
            "usage": {"prompt_tokens": 800, "completion_tokens": 200, "steps": 4},
            "messages": [{"role": "user", "content": "证明加法交换律"}],
            "final": {"proof": "theorem demo_add_comm (a b : Nat) : a + b = b + a := Nat.add_comm a b"},
        }, ensure_ascii=False) + "\n" + json.dumps({
            "trace_id": "good-2",
            "task_id": "demo_business",
            "messages": [{"role": "assistant", "content": "DONE: 已完成"}],
            "final": {"answer": "DONE: 已完成"},
        }, ensure_ascii=False) + "\n",
        "README.md": "\n".join(readme_lines),
    }
    written: list[str] = []
    for rel, content in files.items():
        p = target / rel
        if p.exists() and not args.force:
            print("已存在，跳过: " + str(p) + "（用 --force 覆盖）", file=sys.stderr)
            continue
        write_text(p, content)
        written.append(str(p))
    print("已生成评估工程: " + str(target))
    for p in written:
        print("  " + p)
    print("下一步（在 lean4agent 仓库根目录执行）: python -m lean_eval run --tasks "
          + str((target / "tasks.jsonl").resolve())
          + " --traces " + str((target / "traces").resolve())
          + " --config " + str((target / "config.json").resolve()))
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {"run": cmd_run, "doctor": cmd_doctor, "check": cmd_check,
                "init": cmd_init, "formalize": cmd_formalize, "roadmap": cmd_roadmap,
                "fde": cmd_fde, "data-contract": data_contract.command}
    try:
        return handlers[args.command](args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print("错误: " + str(exc), file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
