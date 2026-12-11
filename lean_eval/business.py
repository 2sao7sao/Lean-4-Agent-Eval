"""lean_eval.business — 业务组合拆解 → 形式化任务矩阵 → 路线图。

把「业务」作为一等公民：
    portfolio（业务组合）→ business（业务线）→ capability（能力）→ task（可评估任务）
                                                                    → invariant（Lean 证明义务）
    task  = 可编译成 requirement 的 clauses（T1/T2 规则谓词）+ 证据 + 严重级
    invariant = T3 Lean 命题（带 Lean 文件/定理名/证明策略）
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .requirements import validate_check
from .util import ensure_dir, sha256_obj, truncate, write_json, write_text

TIERS = ("T1", "T2", "T3", "T4")
PRIORITIES = ("P0", "P1", "P2", "P3")
STATUSES = ("ready", "scaffold", "planned")
LEAN_STATUSES = ("skeleton", "proved", "planned", "scaffold")
FENCE = chr(96) * 3


class PortfolioError(ValueError):
    pass


def load_portfolio(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise PortfolioError("portfolio 文件不存在: " + str(p))
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PortfolioError("portfolio JSON 非法: " + str(exc)) from exc
    if not isinstance(data, dict):
        raise PortfolioError("portfolio 必须是 JSON 对象")
    return data


def _iter_tasks(portfolio: dict[str, Any]):
    for business in portfolio.get("businesses") or []:
        for task in business.get("tasks") or []:
            yield business, task


def validate_portfolio(portfolio: dict[str, Any], root: str | Path = ".") -> tuple[list[str], list[str]]:
    """校验 portfolio；返回 (errors, warnings)。errors 非空时不应生成路线图。"""
    errors: list[str] = []
    warnings: list[str] = []
    root = Path(root)

    if not portfolio.get("portfolio_id"):
        errors.append("缺少 portfolio_id")
    businesses = portfolio.get("businesses")
    if not isinstance(businesses, list) or not businesses:
        errors.append("businesses 必须是非空数组")
        return errors, warnings
    if not isinstance(portfolio.get("tiers"), dict):
        warnings.append("缺少 tiers 说明（T1/T2/T3/T4 的语义）")

    business_ids: set[str] = set()
    task_ids: set[str] = set()
    for bi, business in enumerate(businesses):
        prefix = "businesses[" + str(bi) + "]"
        if not isinstance(business, dict):
            errors.append(prefix + " 必须是对象")
            continue
        bid = business.get("id")
        if not bid:
            errors.append(prefix + " 缺少 id")
            continue
        if bid in business_ids:
            errors.append("business id 重复: " + str(bid))
        business_ids.add(str(bid))
        for key in ("name", "summary"):
            if not business.get(key):
                warnings.append(str(bid) + " 缺少 " + key)
        if not business.get("evidence"):
            warnings.append(str(bid) + " 缺少 evidence（业务事实来源）")

        tasks = business.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            errors.append(str(bid) + " 没有 tasks")
            tasks = []
        business_task_ids: set[str] = set()
        for ti, task in enumerate(tasks):
            tprefix = str(bid) + ".tasks[" + str(ti) + "]"
            if not isinstance(task, dict):
                errors.append(tprefix + " 必须是对象")
                continue
            tid = task.get("id")
            if not tid:
                errors.append(tprefix + " 缺少 id")
                continue
            full_id = str(bid) + "." + str(tid)
            if full_id in task_ids:
                errors.append("task id 重复: " + full_id)
            task_ids.add(full_id)
            business_task_ids.add(str(tid))
            for key in ("name", "deliverable", "note"):
                if not task.get(key):
                    warnings.append(full_id + " 缺少 " + key)
            if task.get("tier") not in TIERS:
                errors.append(full_id + " 的 tier 非法: " + str(task.get("tier")))
            if task.get("priority") not in PRIORITIES:
                errors.append(full_id + " 的 priority 非法: " + str(task.get("priority")))
            if task.get("status") not in STATUSES:
                errors.append(full_id + " 的 status 非法: " + str(task.get("status")))
            clauses = task.get("clauses")
            if not isinstance(clauses, list) or not clauses:
                errors.append(full_id + " 没有 clauses（无法编译成可评估任务）")
                clauses = []
            clause_ids: set[str] = set()
            for ci, clause in enumerate(clauses):
                cp = full_id + ".clauses[" + str(ci) + "]"
                if not isinstance(clause, dict):
                    errors.append(cp + " 必须是对象")
                    continue
                cid = clause.get("id")
                if not cid:
                    errors.append(cp + " 缺少 id")
                elif cid in clause_ids:
                    errors.append(cp + " clause id 重复: " + str(cid))
                else:
                    clause_ids.add(str(cid))
                if not clause.get("text"):
                    warnings.append(cp + " 缺少 text")
                if clause.get("kind") not in {"artifact", "answer", "process", "proof", "quality", "semantic"}:
                    errors.append(cp + " 的 kind 非法: " + str(clause.get("kind")))
                if clause.get("severity") not in {"error", "warning", "info"}:
                    errors.append(cp + " 的 severity 非法: " + str(clause.get("severity")))
                check = clause.get("check")
                if check is None:
                    if clause.get("kind") not in {"quality", "semantic"}:
                        errors.append(cp + " 缺少 check")
                else:
                    for err in validate_check(check, cp + "."):
                        errors.append(err)
                if clause.get("kind") in {"artifact", "answer"} and not clause.get("evidence"):
                    warnings.append(cp + " 缺少 evidence（检查对象不可追溯）")
            if task.get("tier") == "T3" and not task.get("lean_project"):
                warnings.append(full_id + " 是 T3 但没有 lean_project 关联")
        capabilities = business.get("capabilities") or []
        if not isinstance(capabilities, list):
            errors.append(str(bid) + " 的 capabilities 必须是数组")
            capabilities = []
        for cap in capabilities:
            if not isinstance(cap, dict) or not cap.get("id"):
                errors.append(str(bid) + " 的 capability 缺少 id")
                continue
            for ref in cap.get("tasks") or []:
                if str(ref) not in business_task_ids:
                    errors.append(str(bid) + " 的 capability " + str(cap.get("id")) + " 引用了不存在的 task: " + str(ref))
        invariants = business.get("invariants") or []
        if not isinstance(invariants, list):
            errors.append(str(bid) + " 的 invariants 必须是数组")
        for ii, inv in enumerate(invariants):
            ip = str(bid) + ".invariants[" + str(ii) + "]"
            if not isinstance(inv, dict) or not inv.get("id"):
                errors.append(ip + " 缺少 id")
                continue
            if inv.get("tier") not in TIERS:
                errors.append(ip + " 的 tier 非法")
            if inv.get("priority") not in PRIORITIES:
                errors.append(ip + " 的 priority 非法")
            if inv.get("status") not in LEAN_STATUSES:
                errors.append(ip + " 的 status 非法")
            if inv.get("file") and not (root / str(inv["file"])).is_file():
                warnings.append(str(bid) + " 的 invariant " + str(inv["id"]) + " 引用的 Lean 文件不存在: " + str(inv["file"]))

    lean_projects = portfolio.get("lean_projects") or []
    if not isinstance(lean_projects, list):
        errors.append("lean_projects 必须是数组")
        lean_projects = []
    lean_ids: set[str] = set()
    for li, project in enumerate(lean_projects):
        lp = "lean_projects[" + str(li) + "]"
        if not isinstance(project, dict) or not project.get("id"):
            errors.append(lp + " 缺少 id")
            continue
        if project["id"] in lean_ids:
            errors.append("lean project id 重复: " + str(project["id"]))
        lean_ids.add(str(project["id"]))
        if project.get("status") not in LEAN_STATUSES:
            errors.append(lp + " 的 status 非法")
        if project.get("status") in {"skeleton", "proved"}:
            file_text = project.get("file")
            if not file_text:
                errors.append(lp + " 缺少 file（skeleton/proved 必须指向 Lean 文件）")
            elif not (root / str(file_text)).is_file():
                errors.append(lp + " 的 Lean 文件不存在: " + str(file_text))
    return errors, warnings


def _weight(priority: str) -> float:
    return {"P0": 3.0, "P1": 2.0, "P2": 1.0, "P3": 0.5}.get(priority, 0.5)


def _status_score(status: str) -> float:
    return {"ready": 1.0, "scaffold": 0.5, "planned": 0.2}.get(status, 0.0)


def _business_analysis(business: dict[str, Any]) -> dict[str, Any]:
    tasks = business.get("tasks") or []
    by_tier = {t: 0 for t in TIERS}
    by_status = {s: 0 for s in STATUSES}
    by_priority = {p: 0 for p in PRIORITIES}
    for task in tasks:
        by_tier[task.get("tier")] = by_tier.get(task.get("tier"), 0) + 1
        by_status[task.get("status")] = by_status.get(task.get("status"), 0) + 1
        by_priority[task.get("priority")] = by_priority.get(task.get("priority"), 0) + 1
    weight_sum = sum(_weight(str(task.get("priority"))) for task in tasks) or 1.0
    readiness = sum(_weight(str(task.get("priority"))) * _status_score(str(task.get("status")))
                    for task in tasks) / weight_sum
    return {
        "business_id": business.get("id"),
        "name": business.get("name"),
        "tasks_total": len(tasks),
        "by_tier": by_tier,
        "by_status": by_status,
        "by_priority": by_priority,
        "clauses_total": sum(len(task.get("clauses") or []) for task in tasks),
        "invariants_total": len(business.get("invariants") or []),
        "lean_invariants": sum(1 for inv in business.get("invariants") or [] if inv.get("tier") == "T3"),
        "formalizable_now": sum(1 for task in tasks
                                if task.get("tier") in {"T1", "T2"} and task.get("status") == "ready"),
        "readiness": round(readiness, 4),
    }


def analyze_portfolio(portfolio: dict[str, Any]) -> dict[str, Any]:
    businesses = portfolio.get("businesses") or []
    per = [_business_analysis(b) for b in businesses]
    tasks = list(_iter_tasks(portfolio))
    weight_sum = sum(_weight(str(task.get("priority"))) for _, task in tasks) or 1.0
    readiness = sum(_weight(str(task.get("priority"))) * _status_score(str(task.get("status")))
                    for _, task in tasks) / weight_sum
    by_tier = {t: 0 for t in TIERS}
    by_status = {s: 0 for s in STATUSES}
    for _, task in tasks:
        by_tier[task.get("tier")] = by_tier.get(task.get("tier"), 0) + 1
        by_status[task.get("status")] = by_status.get(task.get("status"), 0) + 1
    return {
        "portfolio_id": portfolio.get("portfolio_id"),
        "portfolio_hash": sha256_obj(portfolio),
        "businesses": len(businesses),
        "tasks_total": len(tasks),
        "by_tier": by_tier,
        "by_status": by_status,
        "clauses_total": sum(len(task.get("clauses") or []) for _, task in tasks),
        "invariants_total": sum(len(b.get("invariants") or []) for b in businesses),
        "lean_invariants": sum(1 for b in businesses for inv in (b.get("invariants") or [])
                               if inv.get("tier") == "T3"),
        "lean_projects": len(portfolio.get("lean_projects") or []),
        "readiness": round(readiness, 4),
        "per_business": per,
    }


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        lines.append("| " + " | ".join("" if cell is None else str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def render_portfolio_md(portfolio: dict[str, Any], analysis: dict[str, Any]) -> str:
    lines: list[str] = []
    add = lines.append
    add("# 业务拆解与 Lean 形式化路线总览")
    add("")
    add("> portfolio: " + str(portfolio.get("portfolio_id")) + " · as_of " + str(portfolio.get("as_of"))
        + " · hash " + analysis["portfolio_hash"][:16])
    if portfolio.get("context"):
        add(">")
        add("> " + str(portfolio["context"]))
    add("")
    add("## 1. 业务组合总览")
    add("")
    rows = []
    for item in analysis["per_business"]:
        rows.append([item["business_id"], item["name"], item["tasks_total"],
                     item["by_priority"].get("P0", 0), item["formalizable_now"],
                     item["lean_invariants"], _pct(item["readiness"])])
    add(_table(["业务线", "名称", "任务数", "P0", "可立即形式化(T1/T2 ready)", "T3 不变量", "加权就绪度"], rows))
    add("")
    add("## 2. 形式化层级矩阵")
    add("")
    rows = []
    for item in analysis["per_business"]:
        rows.append([item["business_id"], item["by_tier"].get("T1", 0), item["by_tier"].get("T2", 0),
                     item["by_tier"].get("T3", 0), item["by_tier"].get("T4", 0)])
    add(_table(["业务线", "T1 规则", "T2 可执行规格", "T3 Lean", "T4 人工/LLM"], rows))
    add("")
    add("## 3. 任务矩阵")
    add("")
    rows = []
    for business, task in _iter_tasks(portfolio):
        rows.append([str(business.get("id")) + "." + str(task.get("id")), task.get("name"),
                     task.get("tier"), task.get("priority"), task.get("status"),
                     len(task.get("clauses") or []), "是" if task.get("lean_project") else ""])
    add(_table(["task", "名称", "层级", "优先级", "状态", "条款数", "关联 Lean"], rows))
    add("")
    add("## 4. Lean 证明项目")
    add("")
    rows = []
    for project in portfolio.get("lean_projects") or []:
        rows.append([project.get("id"), project.get("name"), project.get("business"),
                     project.get("priority"), project.get("status"),
                     ", ".join(project.get("theorems") or []), project.get("file")])
    add(_table(["id", "名称", "业务线", "优先级", "状态", "定理", "Lean 文件"], rows) if rows else "（无）")
    add("")
    add("## 5. 全局路线图")
    add("")
    rows = []
    for item in portfolio.get("global_roadmap") or []:
        rows.append([item.get("phase"), item.get("window"), item.get("goal"),
                     "；".join(item.get("outputs") or []), item.get("exit")])
    add(_table(["阶段", "时间", "目标", "产出", "退出标准"], rows))
    add("")
    add("## 6. 怎么使用")
    add("")
    add(FENCE + "bash")
    add("# 生成路线图与 requirement 骨架（本命令）")
    add("python3 -m lean_eval roadmap --portfolio business/portfolio.json --out roadmaps")
    add("")
    add("# 逐个任务补样本后，用 formalize 生成 valid spec 与证书")
    add("python3 -m lean_eval formalize --requirements roadmaps/requirements/<biz>.<task>.json \\")
    add("  --config examples/configs/business.json --out formalized/<task>")
    add("")
    add("# Lean 任务按 roadmaps/lean/*.lean 的证明义务推进")
    add(FENCE)
    add("")
    add("每个业务线的详细拆解见同目录 <business>.md；requirement 骨架在 requirements/。")
    add("")
    return "\n".join(lines)


def render_business_md(business: dict[str, Any], analysis: dict[str, Any]) -> str:
    lines: list[str] = []
    add = lines.append
    add("# " + str(business.get("name")))
    add("")
    add("> 业务线 " + str(business.get("id")) + " · 负责人 " + str(business.get("owner"))
        + " · 加权就绪度 " + _pct(analysis.get("readiness", 0.0)))
    add("")
    if business.get("summary"):
        add(str(business["summary"]))
        add("")
    if business.get("evidence"):
        add("## 业务事实（证据）")
        add("")
        for item in business["evidence"]:
            add("- " + str(item))
        add("")
    if business.get("deliverables"):
        add("## 交付物")
        add("")
        for item in business["deliverables"]:
            add("- " + str(item))
        add("")
    add("## 1. 能力拆解")
    add("")
    rows = []
    for cap in business.get("capabilities") or []:
        rows.append([cap.get("id"), cap.get("name"), ", ".join(cap.get("tasks") or [])])
    add(_table(["capability", "名称", "包含任务"], rows))
    add("")
    add("## 2. 任务拆解（可评估任务）")
    add("")
    rows = []
    for task in business.get("tasks") or []:
        rows.append([task.get("id"), task.get("name"), task.get("tier"), task.get("priority"),
                     task.get("status"), len(task.get("clauses") or []),
                     "是" if task.get("lean_project") else ""])
    add(_table(["task", "名称", "层级", "优先级", "状态", "条款数", "关联 Lean"], rows))
    add("")
    add("## 3. 条款明细")
    add("")
    for task in business.get("tasks") or []:
        add("### " + str(business.get("id")) + "." + str(task.get("id")) + " · " + str(task.get("name")))
        add("")
        add("交付物：" + str(task.get("deliverable")))
        if task.get("note"):
            add("")
            add("说明：" + str(task.get("note")))
        add("")
        rows = []
        for clause in task.get("clauses") or []:
            check = clause.get("check") or {}
            rows.append([clause.get("id"), clause.get("kind"), clause.get("severity"),
                         truncate(str(clause.get("text") or ""), 80),
                         str(check.get("type") or "-")])
        add(_table(["条款", "kind", "级别", "要求", "检查器"], rows))
        add("")
    invariants = business.get("invariants") or []
    if invariants:
        add("## 4. Lean / T2 不变量")
        add("")
        rows = []
        for inv in invariants:
            rows.append([inv.get("id"), inv.get("name"), inv.get("tier"), inv.get("priority"),
                         inv.get("status"), ", ".join(inv.get("theorems") or []) or "-",
                         inv.get("file") or "-"])
        add(_table(["不变量", "名称", "层级", "优先级", "状态", "定理", "Lean 文件"], rows))
        add("")
        for inv in invariants:
            add("### " + str(inv.get("id")))
            add("")
            add("- 形式化草图：" + str(inv.get("sketch")))
            if inv.get("why"):
                add("- 为什么值得形式化：" + str(inv.get("why")))
            add("")
    add("## 5. 路线图")
    add("")
    rows = []
    for item in business.get("roadmap") or []:
        rows.append([item.get("phase"), item.get("window"), item.get("goal"),
                     "；".join(item.get("outputs") or []), item.get("exit")])
    add(_table(["阶段", "时间", "目标", "产出", "退出标准"], rows))
    add("")
    add("## 6. 下一步")
    add("")
    add("- 用生成的 requirement 骨架补 good/bad 样本，跑 formalize 得到 valid spec 与证书。")
    add("- 按路线图从 T1 → T2 → T3 推进；每个阶段都要留下 spec 证书与回归记录。")
    add("")
    return "\n".join(lines)


def build_requirement(task: dict[str, Any], business: dict[str, Any]) -> dict[str, Any]:
    task_id = str(business.get("id")) + "." + str(task.get("id"))
    req = {
        "requirement_id": task_id + ".v0",
        "title": str(business.get("name")) + " / " + str(task.get("name")),
        "version": "0.1",
        "owner": str(business.get("owner") or "business"),
        "deliverable": str(task.get("deliverable") or task.get("note") or task.get("name")),
        "task": {"task_id": task_id,
                 "tags": [str(business.get("id")), str(task.get("tier")), str(task.get("priority"))]},
        "clauses": task.get("clauses") or [],
        "samples": task.get("samples") or {"good_traces": [], "bad_traces": []},
    }
    if task.get("lean_contract"):
        req["lean_contract"] = task["lean_contract"]
    return req


def write_roadmaps(portfolio: dict[str, Any], out_dir: str | Path,
                   root: str | Path = ".",
                   include_requirements: bool = True) -> dict[str, str]:
    """写出路线图 Markdown、分析 JSON 与 requirement 骨架；返回 {name: path}。"""
    out = ensure_dir(out_dir)
    analysis = analyze_portfolio(portfolio)
    paths: dict[str, str] = {}
    paths["portfolio"] = str(write_text(out / "00-portfolio.md", render_portfolio_md(portfolio, analysis)))
    paths["analysis"] = str(write_json(out / "portfolio_analysis.json", analysis))
    for business, per in zip(portfolio.get("businesses") or [], analysis["per_business"]):
        name = str(business.get("id")) + ".md"
        paths["business:" + str(business.get("id"))] = str(
            write_text(out / name, render_business_md(business, per)))
    if include_requirements:
        req_dir = ensure_dir(out / "requirements")
        for business, task in _iter_tasks(portfolio):
            req = build_requirement(task, business)
            fname = str(business.get("id")) + "." + str(task.get("id")) + ".json"
            paths["requirement:" + str(business.get("id")) + "." + str(task.get("id"))] = str(
                write_json(req_dir / fname, req))
    return paths
