"""lean_eval.report — 生成 JSON/Markdown/HTML 报告与可复现的评估证书。

报告层次：
* report.json       机器可读全量结果（含每个门禁的判定与证据哈希）
* certificate.json  可交付的"评估证书"：输入哈希 + 结果哈希 + 工具链版本 + 根哈希
* summary.md        给人看的结论与逐任务明细
* dashboard.html    自包含单文件看板（无外部依赖，可离线打开/发给业务方）
"""
from __future__ import annotations

import html
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import __version__
from .tasks import task_summary
from .util import ERROR_KIND_LABELS_ZH, ensure_dir, now_iso, sha256_obj, truncate, write_json, write_text

SCHEMA_VERSION = "1.0"

STATUS_ZH = {"pass": "通过", "fail": "未通过"}
TRUST_ZH = {"kernel": "内核验证", "static": "静态预检", "unverified": "未验证"}

CONFIG_SUMMARY_KEYS = ("mode", "profile", "checks", "lean", "trace", "scoring", "rules",
                       "artifacts_root", "trace_base_dir")


def build_report(run_meta: dict[str, Any], tasks: list[dict[str, Any]],
                 evals: list[Any], summary: dict[str, Any], cfg: dict[str, Any],
                 mode: str) -> dict[str, Any]:
    by_task: dict[str, list[Any]] = defaultdict(list)
    for e in evals:
        by_task[e.task_id].append(e)
    include_candidate = bool((cfg.get("report") or {}).get("include_candidates", True))
    task_rows: list[dict[str, Any]] = []
    for task in tasks:
        tid = task["task_id"]
        es = by_task.get(tid, [])
        task_rows.append({
            "task": task_summary(task),
            "solved": any(e.verified for e in es),
            "best_score": round(max((e.score for e in es), default=0.0), 2) if es else None,
            "evals": [e.to_dict(include_candidate=include_candidate) for e in es],
        })
    config_summary = {k: cfg.get(k) for k in CONFIG_SUMMARY_KEYS}
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run": run_meta,
        "config": {"summary": config_summary, "hash": sha256_obj(config_summary)},
        "summary": summary,
        "tasks": task_rows,
    }
    if run_meta.get("fde_metrics"):
        report["fde_metrics"] = run_meta["fde_metrics"]
    report["certificate"] = build_certificate(run_meta, tasks, evals, summary, cfg, mode)
    return report


def build_certificate(run_meta: dict[str, Any], tasks: list[dict[str, Any]],
                      evals: list[Any], summary: dict[str, Any], cfg: dict[str, Any],
                      mode: str) -> dict[str, Any]:
    """生成"评估证书"：任何 claim 都能追溯到输入哈希与工具链版本。"""
    task_hashes = [{"task_id": t["task_id"], "hash": sha256_obj({k: v for k, v in t.items() if k != "source"})}
                   for t in tasks]
    trace_hashes = [{"trace_id": e.trace_id, "task_id": e.task_id,
                     "trace_hash": e.evidence.get("trace_hash"),
                     "candidate_hash": e.evidence.get("candidate_hash"),
                     "verified": e.verified, "trust": e.trust,
                     "checks_hash": e.evidence.get("checks_hash")} for e in evals]
    inputs = {
        "tasks": task_hashes,
        "traces": [t["trace_hash"] for t in trace_hashes],
        "config_hash": sha256_obj({k: cfg.get(k) for k in CONFIG_SUMMARY_KEYS}),
        "mode": mode,
        "lean_version": (run_meta.get("lean") or {}).get("lean_version", ""),
    }
    results = {
        "summary": {k: summary.get(k) for k in ("verdict", "verified_rate", "kernel_verified_rate",
                                               "pass_at_1", "pass_at_k", "tasks_solved", "tasks_total")},
        # 把候选证明/门禁证据的哈希也纳入根哈希，防止"换一个同样正确的证明但证书不变"
        "evals": [{"trace_id": e.trace_id, "verified": e.verified, "trust": e.trust,
                   "score": round(e.score, 2),
                   "candidate_hash": e.evidence.get("candidate_hash"),
                   "checks_hash": e.evidence.get("checks_hash"),
                   "lean_file_hash": e.evidence.get("lean_file_hash"),
                   "axioms": e.evidence.get("axioms")} for e in evals],
    }
    inputs_hash = sha256_obj(inputs)
    results_hash = sha256_obj(results)
    return {
        "schema": "lean_eval/certificate@1",
        "issued_at": run_meta.get("finished_at") or now_iso(),
        "harness_version": __version__,
        "run_id": run_meta.get("run_id"),
        "mode": mode,
        "lean_version": (run_meta.get("lean") or {}).get("lean_version", ""),
        "inputs": inputs,
        "inputs_hash": inputs_hash,
        "results_hash": results_hash,
        "root_hash": sha256_obj({"inputs_hash": inputs_hash, "results_hash": results_hash}),
        "per_eval": trace_hashes,
    }


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def render_summary_md(report: dict[str, Any]) -> str:
    run = report.get("run") or {}
    summary = report.get("summary") or {}
    cert = report.get("certificate") or {}
    lean = run.get("lean") or {}
    lines: list[str] = []
    add = lines.append
    add("# 类 Lean 形式化验证评估报告")
    add("")
    add("> 结论由确定性检查器产出；每个通过项都有可复现证据，详见 `certificate.json`。")
    add("")
    add("## 1. 运行信息")
    add("")
    add("| 项目 | 值 |")
    add("| --- | --- |")
    add("| Run ID | " + str(run.get("run_id", "")) + " |")
    add("| 开始/结束 | " + str(run.get("started_at", "")) + " / " + str(run.get("finished_at", "")) + " |")
    add("| 评估模式 | " + str(summary.get("mode", "")) + "（profile=" + str(run.get("profile", "")) + "） |")
    add("| Lean 版本 | " + str(lean.get("lean_version") or "未使用/未安装") + " |")
    add("| 评估器版本 | " + str(run.get("harness_version", "")) + " |")
    add("| 任务数 / trace 数 | " + str(summary.get("tasks_total", 0)) + " / " + str(summary.get("traces_total", 0)) + " |")
    add("| 证书根哈希 | " + str(cert.get("root_hash", "")) + " |")
    add("")

    add("## 2. 总体结论")
    add("")
    verdict = summary.get("verdict", "fail")
    add("**评估结论：" + STATUS_ZH.get(verdict, verdict) + "**")
    add("")
    add("| 指标 | 值 | 说明 |")
    add("| --- | --- | --- |")
    add("| 任务通过率 | " + _pct(summary.get("verified_rate")) + " | 至少一条 trace 通过的任务 / 任务总数 |")
    add("| 内核验证率 | " + _pct(summary.get("kernel_verified_rate")) + " | 通过且经过 Lean 内核验证的任务占比 |")
    add("| pass@1 | " + _pct(summary.get("pass_at_1")) + " | 每条任务第一条 trace 的通过率 |")
    add("| pass@k | " + _fmt_passk(summary.get("pass_at_k")) + " | 每条任务多条 trace 的求解率 |")
    add("| 覆盖率 | " + _pct(summary.get("coverage")) + " | 有 trace 的任务占比 |")
    add("| 平均分（0-100） | " + str(summary.get("avg_score", 0)) + " | 只用于排序，不作为通过判决 |")
    add("| 平均步数 / Token | " + str(summary.get("avg_steps", 0)) + " / " + str(summary.get("avg_tokens", 0)) + " | 效率参考 |")
    add("")
    notes = summary.get("notes") or []
    if notes:
        add("提示：")
        for n in notes:
            add("- " + str(n))
        add("")

    fde = report.get("fde_metrics") or {}
    if fde:
        add("## 2.1 FDE 指标")
        add("")
        add("| 指标 | 值 |")
        add("| --- | --- |")
        add("| TaskLib Reuse Ratio | " + _pct((fde.get("tasklib_reuse_ratio") or 0) * 100) + " |")
        add("| Correction Rounds | " + str(fde.get("correction_rounds", "-")) + " |")
        add("| T3 theorems | " + str(fde.get("t3_theorems", 0)) + " |")
        add("| Dynamic loop converged | " + str(fde.get("converged")) + " |")
        add("")
    add("## 3. 任务结果")
    add("")
    add("| 任务 | 状态 | 分数 | 信任级别 | 失败门禁 |")
    add("| --- | --- | --- | --- | --- |")
    for row in report.get("tasks") or []:
        task = row.get("task") or {}
        evals = row.get("evals") or []
        status = "通过" if row.get("solved") else "未通过"
        if not evals:
            status = "无 trace"
        trust = _worst_trust(evals)
        failed = _failed_gate_names(evals)
        add("| `" + str(task.get("task_id")) + "` | " + status + " | "
            + str(row.get("best_score") if row.get("best_score") is not None else "-") + " | "
            + TRUST_ZH.get(trust, trust) + " | " + (failed or "-") + " |")
    add("")

    gate_failures = summary.get("gate_failures") or {}
    if gate_failures:
        add("## 4. 失败门禁统计")
        add("")
        add("| 门禁 | 失败次数 |")
        add("| --- | --- |")
        for gid, cnt in gate_failures.items():
            add("| `" + str(gid) + "` | " + str(cnt) + " |")
        add("")
    error_kinds = summary.get("error_kinds") or {}
    if error_kinds:
        add("## 5. Lean 错误类型分布")
        add("")
        add("| 错误类型 | 次数 |")
        add("| --- | --- |")
        for k, v in error_kinds.items():
            add("| " + ERROR_KIND_LABELS_ZH.get(str(k), str(k)) + " | " + str(v) + " |")
        add("")

    by_tag = summary.get("by_tag") or {}
    if by_tag:
        add("## 6. 分类通过率")
        add("")
        add("| 标签 | 通过 / 总数 |")
        add("| --- | --- |")
        for tag, slot in by_tag.items():
            add("| " + str(tag) + " | " + str(slot.get("solved", 0)) + " / " + str(slot.get("total", 0)) + " |")
        add("")

    add("## 7. 逐任务明细")
    add("")
    for row in report.get("tasks") or []:
        task = row.get("task") or {}
        evals = row.get("evals") or []
        add("### `" + str(task.get("task_id")) + "`")
        add("")
        if task.get("statement"):
            add("命题：`" + str(task.get("statement")) + "`")
            add("")
        if not evals:
            add("- 没有 trace，无法验证。")
            add("")
            continue
        for e in evals:
            add("<details>")
            add("<summary>" + ("通过" if e.get("verified") else "未通过") + " · trace `"
                + str(e.get("trace_id")) + "` · 分数 " + str(e.get("score")) + " · "
                + TRUST_ZH.get(str(e.get("trust")), str(e.get("trust"))) + "</summary>")
            add("")
            failed = [g for g in e.get("gates") or [] if not g.get("passed")]
            if failed:
                add("失败门禁：")
                for g in failed:
                    add("- `" + str(g.get("id")) + "`: " + str(g.get("message")))
                    det = g.get("details") or {}
                    if det.get("first_error"):
                        add("  - Lean error: " + str(det.get("first_error")).replace("\n", " ")[:300])
            lean = e.get("lean") or {}
            if lean.get("axioms") is not None:
                add("- 公理审计: " + (", ".join(lean.get("axioms") or []) or "无"))
            stats = e.get("trace_stats") or {}
            add("- 步数 " + str(stats.get("steps")) + " · Token " + str(stats.get("total_tokens"))
                + " · 候选证明 " + str(stats.get("n_candidates")) + " · 尝试 " + str(stats.get("attempts")))
            if e.get("suggestions"):
                add("- 修复建议: " + "；".join(str(s) for s in e["suggestions"]))
            cand = e.get("candidate") or {}
            if cand.get("text"):
                add("")
                add("```lean")
                add(truncate(str(cand.get("text")), 1200).replace("```", "` ` `"))
                add("```")
            add("")
            add("</details>")
            add("")

    add("## 8. 评估口径（可审计）")
    add("")
    add("- 硬门禁：静态审计（sorry/admit/axiom/statement/imports）+ trace 规则 + Lean 编译 + 公理审计；任一 error 级门禁失败即未通过。")
    add("- 信任级别：`kernel`（Lean 内核编译 + #print axioms 通过）> `static`（仅静态预检）> `unverified`。")
    add("- 评分：0.75 × 门禁加权通过率 + 0.25 × 效率分 − 作弊扣分；评分仅用于排序与改进，不改变通过判决。")
    add("- 复现：使用相同 task/trace/config 与 `lean --version`，可重放得到相同的门禁结论；证书包含输入哈希与工具链版本。")
    add("")
    return "\n".join(lines)


def _pct(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "-"


def _fmt_passk(passk: Any) -> str:
    if not isinstance(passk, dict) or not passk:
        return "-"
    return " / ".join("k=" + str(k) + ": " + _pct(v) for k, v in passk.items())


def _worst_trust(evals: list[dict[str, Any]]) -> str:
    order = {"kernel": 2, "static": 1, "unverified": 0}
    trusts = [str(e.get("trust")) for e in evals]
    if not trusts:
        return "unverified"
    return min(trusts, key=lambda t: order.get(t, -1))


def _failed_gate_names(evals: list[dict[str, Any]]) -> str:
    names: list[str] = []
    for e in evals:
        for g in e.get("gates") or []:
            if not g.get("passed") and g.get("id") not in names:
                names.append(str(g.get("id")))
    return ", ".join(names[:4])


# ---------------------------------------------------------------------------
# HTML 看板
# ---------------------------------------------------------------------------

_CSS = """
:root { --bg:#0f172a; --card:#1e293b; --text:#e2e8f0; --muted:#94a3b8; --ok:#22c55e; --bad:#ef4444; --warn:#f59e0b; --accent:#38bdf8; }
* { box-sizing: border-box; }
body { margin:0; padding:32px; background:var(--bg); color:var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }
h1 { margin:0 0 4px; font-size:24px; }
.sub { color:var(--muted); font-size:13px; margin-bottom:24px; }
.cards { display:flex; flex-wrap:wrap; gap:16px; margin-bottom:24px; }
.card { background:var(--card); border-radius:12px; padding:18px 20px; min-width:170px; flex:1; }
.card .label { color:var(--muted); font-size:12px; margin-bottom:8px; }
.card .value { font-size:26px; font-weight:600; }
.card .hint { color:var(--muted); font-size:11px; margin-top:6px; }
.ok { color:var(--ok); } .bad { color:var(--bad); } .warn { color:var(--warn); }
.panel { background:var(--card); border-radius:12px; padding:20px 22px; margin-bottom:24px; }
.panel h2 { font-size:15px; margin:0 0 16px; color:var(--accent); }
.bar { display:flex; align-items:center; gap:10px; margin:7px 0; font-size:12px; }
.bar .name { width:260px; color:var(--muted); text-align:right; }
.bar .track { flex:1; background:#0b1220; height:14px; border-radius:7px; overflow:hidden; }
.bar .fill { height:100%; background:linear-gradient(90deg,#38bdf8,#2563eb); }
.bar .num { width:60px; color:var(--muted); }
table { width:100%; border-collapse:collapse; font-size:13px; }
th { text-align:left; color:var(--muted); font-weight:500; padding:8px 10px; border-bottom:1px solid #334155; }
td { padding:9px 10px; border-bottom:1px solid #1f2937; vertical-align:top; }
tr:hover td { background:#243247; }
details { margin:6px 0; }
summary { cursor:pointer; color:var(--accent); font-size:13px; }
pre { background:#0b1220; padding:12px; border-radius:8px; overflow:auto; font-size:12px; line-height:1.5; white-space:pre-wrap; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.tag { display:inline-block; padding:1px 8px; border-radius:999px; font-size:11px; background:#334155; margin-right:4px; }
.muted { color:var(--muted); }
ul { margin:8px 0 0 18px; padding:0; } li { margin:4px 0; font-size:12px; color:var(--muted); }
"""


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def render_dashboard_html(report: dict[str, Any]) -> str:
    run = report.get("run") or {}
    summary = report.get("summary") or {}
    cert = report.get("certificate") or {}
    lean = run.get("lean") or {}
    verdict = summary.get("verdict", "fail")
    verdict_cls = "ok" if verdict == "pass" else "bad"

    parts: list[str] = []
    parts.append("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>")
    parts.append("<meta name='viewport' content='width=device-width, initial-scale=1'>")
    parts.append("<title>Lean 类形式化验证评估看板 · " + _esc(run.get("run_id", "")) + "</title>")
    parts.append("<style>" + _CSS + "</style></head><body>")
    parts.append("<h1>类 Lean 形式化验证评估看板</h1>")
    parts.append("<div class='sub'>Run <code>" + _esc(run.get("run_id")) + "</code> · "
                 + _esc(run.get("started_at")) + " · 模式 <code>" + _esc(summary.get("mode")) + "</code>"
                 + " · Lean " + _esc(lean.get("lean_version") or "未使用") + "</div>")

    parts.append("<div class='cards'>")
    parts.append(_card("评估结论", STATUS_ZH.get(verdict, verdict), verdict_cls,
                       "任务通过率 " + _pct(summary.get("verified_rate"))))
    parts.append(_card("任务通过", str(summary.get("tasks_solved", 0)) + " / " + str(summary.get("tasks_total", 0)),
                       "", "覆盖率 " + _pct(summary.get("coverage"))))
    parts.append(_card("内核验证率", _pct(summary.get("kernel_verified_rate")), "",
                       "static-only 结论不计入"))
    parts.append(_card("pass@1", _pct(summary.get("pass_at_1")), "", _fmt_passk(summary.get("pass_at_k"))))
    parts.append(_card("平均分", str(summary.get("avg_score", 0)), "", "仅用于排序"))
    fde = report.get("fde_metrics") or {}
    if fde:
        parts.append(_card("TaskLib Reuse", _pct((fde.get("tasklib_reuse_ratio") or 0) * 100),
                           "", "TaskLib 复用比例"))
        parts.append(_card("Correction Rounds", str(fde.get("correction_rounds", "-")),
                           "", "Dynamic Schema 自纠偏轮次"))
    parts.append("</div>")

    notes = summary.get("notes") or []
    if notes:
        parts.append("<div class='panel'><h2>运行提示</h2><ul>")
        for n in notes:
            parts.append("<li>" + _esc(n) + "</li>")
        parts.append("</ul></div>")

    gate_failures = summary.get("gate_failures") or {}
    parts.append("<div class='panel'><h2>失败门禁分布</h2>")
    if gate_failures:
        maxv = max(int(v) for v in gate_failures.values()) or 1
        for gid, cnt in gate_failures.items():
            width = int(int(cnt) / maxv * 100)
            parts.append("<div class='bar'><div class='name'>" + _esc(gid) + "</div>"
                         "<div class='track'><div class='fill' style='width:" + str(width) + "%'></div></div>"
                         "<div class='num'>" + str(cnt) + "</div></div>")
    else:
        parts.append("<div class='muted'>没有失败门禁</div>")
    parts.append("</div>")

    parts.append("<div class='panel'><h2>任务结果</h2><table><thead><tr>"
                 "<th>任务</th><th>状态</th><th>分数</th><th>信任</th><th>trace 数</th><th>失败门禁</th>"
                 "</tr></thead><tbody>")
    for row in report.get("tasks") or []:
        task = row.get("task") or {}
        evals = row.get("evals") or []
        status = "通过" if row.get("solved") else ("无 trace" if not evals else "未通过")
        cls = "ok" if row.get("solved") else "bad"
        parts.append("<tr><td><code>" + _esc(task.get("task_id")) + "</code><br>"
                     "<span class='muted'>" + _esc(truncate(str(task.get("nl") or ""), 90)) + "</span></td>"
                     "<td class='" + cls + "'>" + status + "</td>"
                     "<td>" + _esc(row.get("best_score") if row.get("best_score") is not None else "-") + "</td>"
                     "<td>" + _esc(TRUST_ZH.get(_worst_trust(evals), _worst_trust(evals))) + "</td>"
                     "<td>" + str(len(evals)) + "</td>"
                     "<td class='muted'>" + _esc(_failed_gate_names(evals) or "-") + "</td></tr>")
    parts.append("</tbody></table></div>")

    parts.append("<div class='panel'><h2>逐任务明细</h2>")
    for row in report.get("tasks") or []:
        task = row.get("task") or {}
        evals = row.get("evals") or []
        parts.append("<details><summary><code>" + _esc(task.get("task_id")) + "</code> · "
                     + ("通过" if row.get("solved") else "未通过") + " · " + str(len(evals)) + " 条 trace</summary>")
        if task.get("statement"):
            parts.append("<pre>" + _esc(task.get("statement")) + "</pre>")
        if task.get("nl"):
            parts.append("<div class='muted' style='font-size:12px;margin:8px 0'>" + _esc(task.get("nl")) + "</div>")
        for e in evals:
            parts.append("<div style='margin:12px 0;padding:12px;background:#0b1220;border-radius:8px'>")
            parts.append("<div><b>" + _esc(e.get("trace_id")) + "</b> · "
                         + ("通过" if e.get("verified") else "未通过") + " · 分数 " + _esc(e.get("score"))
                         + " · " + _esc(TRUST_ZH.get(str(e.get("trust")), str(e.get("trust")))) + "</div>")
            failed = [g for g in e.get("gates") or [] if not g.get("passed")]
            if failed:
                parts.append("<ul>")
                for g in failed:
                    parts.append("<li><code>" + _esc(g.get("id")) + "</code>: " + _esc(g.get("message")))
                    det = g.get("details") or {}
                    if det.get("first_error"):
                        parts.append("<pre>" + _esc(truncate(str(det.get("first_error")), 600)) + "</pre>")
                    parts.append("</li>")
                parts.append("</ul>")
            if e.get("suggestions"):
                parts.append("<ul>")
                for s in e["suggestions"]:
                    parts.append("<li>修复建议：" + _esc(s) + "</li>")
                parts.append("</ul>")
            cand = e.get("candidate") or {}
            if cand.get("text"):
                parts.append("<details><summary>查看提交的证明</summary><pre>"
                             + _esc(truncate(str(cand.get("text")), 1600)) + "</pre></details>")
            parts.append("</div>")
        parts.append("</details>")
    parts.append("</div>")

    parts.append("<div class='panel'><h2>评估证书</h2><table><tbody>")
    parts.append("<tr><th>证书 schema</th><td><code>" + _esc(cert.get("schema")) + "</code></td></tr>")
    parts.append("<tr><th>证书根哈希</th><td><code>" + _esc(cert.get("root_hash")) + "</code></td></tr>")
    parts.append("<tr><th>输入哈希</th><td><code>" + _esc(cert.get("inputs_hash")) + "</code></td></tr>")
    parts.append("<tr><th>结果哈希</th><td><code>" + _esc(cert.get("results_hash")) + "</code></td></tr>")
    parts.append("<tr><th>Lean 版本</th><td>" + _esc(lean.get("lean_version") or "未使用") + "</td></tr>")
    parts.append("<tr><th>评估器版本</th><td>" + _esc(report.get("run", {}).get("harness_version")) + "</td></tr>")
    parts.append("</tbody></table>")
    parts.append("<div class='muted' style='font-size:11px;margin-top:10px'>"
                 "报告由 lean_eval 生成；硬门禁全部通过才判定为 verified。"
                 "static-only 结果不能替代 Lean 内核验证。</div></div>")
    parts.append("</body></html>")
    return "".join(parts)


def _card(label: str, value: str, cls: str, hint: str) -> str:
    return ("<div class='card'><div class='label'>" + html.escape(label) + "</div>"
            "<div class='value " + cls + "'>" + html.escape(value) + "</div>"
            "<div class='hint'>" + html.escape(hint) + "</div></div>")


# ---------------------------------------------------------------------------
# 写文件 / 控制台摘要
# ---------------------------------------------------------------------------

def write_reports(out_dir: str | Path, report: dict[str, Any], cfg: dict[str, Any]) -> dict[str, str]:
    out = ensure_dir(out_dir)
    formats = (cfg.get("report") or {}).get("formats") or ["json", "markdown", "html"]
    paths: dict[str, str] = {}
    if "json" in formats:
        paths["report"] = str(write_json(Path(out) / "report.json", report))
        paths["certificate"] = str(write_json(Path(out) / "certificate.json", report.get("certificate") or {}))
    if "markdown" in formats:
        paths["summary"] = str(write_text(Path(out) / "summary.md", render_summary_md(report)))
    if "html" in formats:
        paths["dashboard"] = str(write_text(Path(out) / "dashboard.html", render_dashboard_html(report)))
    return paths


def console_summary(report: dict[str, Any], paths: dict[str, str] | None = None) -> str:
    run = report.get("run") or {}
    summary = report.get("summary") or {}
    verdict = summary.get("verdict", "fail")
    lines = [
        "评估结论: " + STATUS_ZH.get(verdict, verdict).upper()
        + "  通过率 " + _pct(summary.get("verified_rate"))
        + "  内核验证 " + _pct(summary.get("kernel_verified_rate"))
        + "  pass@1 " + _pct(summary.get("pass_at_1")),
        "模式: " + str(summary.get("mode")) + "  profile=" + str(run.get("profile"))
        + "  Lean=" + str((run.get("lean") or {}).get("lean_version") or "未使用"),
        "任务 " + str(summary.get("tasks_solved")) + "/" + str(summary.get("tasks_total"))
        + "  trace " + str(summary.get("traces_total"))
        + "  平均分 " + str(summary.get("avg_score"))
        + "  平均步数 " + str(summary.get("avg_steps")),
    ]
    gate_failures = summary.get("gate_failures") or {}
    if gate_failures:
        top = ", ".join(str(k) + "×" + str(v) for k, v in list(gate_failures.items())[:5])
        lines.append("失败门禁: " + top)
    if paths:
        for name in ("summary", "dashboard", "report", "certificate"):
            if name in paths:
                lines.append("  " + name + ": " + paths[name])
    return "\n".join(lines)
