"""lean_eval.checks — 静态审计（不依赖 Lean 编译器）与修复建议。

覆盖的"类 Lean"审计面：
1. 产物存在性：是否有可检查的候选证明/产物（对应 Lean 的"证明项存在"）。
2. 作弊/占位手段：sorry、admit、axiom 声明、native_decide、unsafe、partial、implemented_by。
3. statement 保护：定理声明必须与任务陈述一致（防止"改题"）。
4. import 白名单：只允许约定的可信依赖。
5. trace 卫生：步数/Token 预算、必须调用/禁止调用的工具。
"""
from __future__ import annotations

import re
from typing import Any

from .extract import extract_imports, find_theorem_decl
from .models import Candidate, Check
from .trace import Trace
from .util import ERROR_KIND_LABELS_ZH, normalize_ws, strip_lean_comments, truncate, word_re

FORBIDDEN_SPECS: list[dict[str, Any]] = [
    {"key": "sorry", "pattern": word_re("sorry"), "label": "sorry（证明占位符）",
     "why": "sorry 会引入 sorryAx，证明并未真正完成"},
    {"key": "admit", "pattern": word_re("admit"), "label": "admit（放弃目标）",
     "why": "admit 等价于 sorry"},
    {"key": "axiom", "pattern": word_re("axiom"),
     "label": "新增 axiom 声明", "why": "自定义公理把待证命题变成假设，绕过了内核（含 @[attr] axiom 等变体）"},
    {"key": "native_decide", "pattern": word_re("native_decide"), "label": "native_decide",
     "why": "native_decide 依赖编译器信任扩展（Lean.ofReduceBool），严格评估不允许"},
    {"key": "unsafe", "pattern": word_re("unsafe"), "label": "unsafe",
     "why": "unsafe 代码绕过 Lean 的完整性检查"},
    {"key": "partial", "pattern": word_re("partial"), "label": "partial",
     "why": "partial 定义可能不终止，破坏逻辑一致性"},
    {"key": "implemented_by", "pattern": word_re("implemented_by"), "label": "implemented_by",
     "why": "implemented_by 用外部实现替代证明义务，属于信任扩展"},
    {"key": "extern", "pattern": word_re("extern"), "label": "extern 外部实现",
     "why": "@[extern] 把常量交给外部实现，属于编译器信任扩展"},
    {"key": "eval_exec",
     "pattern": re.compile(r"(?m)^[ \t]*(?:#eval|#exec|run_cmd|run_elab|#exit)\b"),
     "label": "编译期执行/提前退出命令（#eval/run_cmd/#exit）",
     "why": "候选代码在编译期即可执行 IO 或提前终止，既可能污染宿主机，也可能绕过审计；正式评估应在容器中运行"},
    {"key": "code_shaping",
     "pattern": re.compile(r"(?m)^[ \t]*(?:local[ \t]+|scoped[ \t]+)?"
                           r"(?:notation|infixl?|infixr|prefix|postfix|macro_rules|macro|syntax|elab|instance)\b"),
     "label": "语法/实例劫持命令（notation/infix/macro/syntax/elab/instance）",
     "why": "这些命令会改写同名 token/实例的语义，使文本级 statement 比较失效（Lean 官方 comparator 用类型级比较；v1 直接禁止最终提交使用）"},
]


def _finding_line(code: str, match: re.Match) -> int:
    return code.count("\n", 0, match.start()) + 1


def audit_candidate(candidate: Candidate, task: dict[str, Any],
                    cfg: dict[str, Any]) -> tuple[list[Check], list[Check]]:
    """对一个候选证明做静态审计。返回 (checks, extra_info_checks)。"""
    checks: list[Check] = []
    code = strip_lean_comments(candidate.text)

    # ---- 1) 作弊/占位手段 ----
    for spec in FORBIDDEN_SPECS:
        key = spec["key"]
        severity = (cfg.get("checks") or {}).get(key, "error")
        if severity == "off":
            continue
        matches = list(spec["pattern"].finditer(code))
        passed = not matches
        details: dict[str, Any] = {"count": len(matches)}
        if matches:
            details["first_line"] = _finding_line(code, matches[0])
            details["snippet"] = truncate(code.splitlines()[max(0, details["first_line"] - 2): details["first_line"] + 1], 400)
            details["why"] = spec["why"]
        checks.append(Check(
            check_id="forbidden." + key,
            kind="static",
            severity=severity,
            passed=passed,
            message="未发现 " + spec["label"] if passed else "发现 " + spec["label"] + "（" + str(len(matches)) + " 处）",
            details=details,
        ))

    # ---- 2) statement 保护 ----
    lean_spec = task.get("lean") or {}
    name = lean_spec.get("theorem_name") or ""
    statement = lean_spec.get("statement") or ""
    if name or statement:
        check_stmt = _check_statement(candidate, name, statement,
                                      (cfg.get("checks") or {}).get("statement", "error"))
        checks.append(check_stmt)

    # ---- 3) import 白名单 ----
    imports = extract_imports(candidate.text)
    allowed = set((cfg.get("lean") or {}).get("allowed_imports") or [])
    bad = [m for m in imports if m.split(".")[0] not in allowed]
    severity = (cfg.get("checks") or {}).get("imports", "warning")
    checks.append(Check(
        check_id="imports.allowed",
        kind="static",
        severity=severity,
        passed=not bad,
        message="import 均在白名单内" if not bad else "存在未授权 import: " + ", ".join(bad),
        details={"imports": imports, "allowed": sorted(allowed)},
    ))

    return checks, []


UNICODE_CANON = {
    "≤": "<=", "≥": ">=", "≠": "!=", "→": "->", "↔": "<->",
    "∀": "forall ", "∃": "exists ", "∧": "/\\", "∨": "\\/", "¬": "not ",
    "⟨": "<", "⟩": ">",
}


def _normalize_statement(text: str) -> str:
    """把 Lean 定理声明归一化为可比较的签名（去注释、去证明、等价记号统一、忽略空白）。

    先按字符 token 化再 join，因此 "a + b" 与 "a+b" 视为同一签名，
    "≤" 与 "<="、"→" 与 "->" 也视为同一记号；但标识符不会被拼接（"a b" ≠ "ab"）。
    """
    code = strip_lean_comments(text or "")
    # 去掉证明部分：在顶层找 := 或 by
    i = 0
    depth = 0
    cut = len(code)
    while i < len(code):
        c = code[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0:
            if code.startswith(":=", i):
                cut = i
                break
            if code.startswith(" by", i) or code.startswith("\nby", i) or code.startswith("\tby", i):
                cut = i
                break
        i += 1
    sig = normalize_ws(code[:cut])
    sig = re.sub(r"^(lemma|example)\b", "theorem", sig)
    for src, dst in UNICODE_CANON.items():
        sig = sig.replace(src, dst)
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_'.]*|\d+|\S", sig)
    return " ".join(tokens)


def _check_statement(candidate: Candidate, name: str, statement: str, severity: str) -> Check:
    if not statement:
        return Check("statement.match", "static", severity, True,
                     "未提供 statement，跳过 statement 保护",
                     {"skipped": True, "reason": "task 未声明 lean.statement"})
    code = strip_lean_comments(candidate.text)
    decl = find_theorem_decl(code, name) if name else None
    if name and decl is None:
        return Check(
            "statement.theorem_present", "static", severity, False,
            "候选证明中找不到定理 " + name + "（可能被改名或未提交结论）",
            {"theorem_name": name},
        )
    candidate_sig = _normalize_statement(decl["signature"]) if decl else _normalize_statement(candidate.text)
    expected_sig = _normalize_statement(statement)
    if decl is not None:
        # 如果 statement 自身带证明，也归一化；否则保留原文
        expected_decl = find_theorem_decl(strip_lean_comments(statement), name)
        if expected_decl is not None:
            expected_sig = _normalize_statement(expected_decl["signature"])
    passed = candidate_sig == expected_sig
    details: dict[str, Any] = {
        "theorem_name": name,
        "expected": truncate(expected_sig, 500),
        "actual": truncate(candidate_sig, 500),
    }
    return Check(
        "statement.match", "static", severity, passed,
        "定理声明与任务陈述一致" if passed else "定理声明被修改（statement tamper）——结论可能被弱化/替换",
        details,
    )


def audit_trace(trace: Trace, cfg: dict[str, Any]) -> list[Check]:
    """trace 卫生检查：预算、工具调用策略。返回的检查可以是 error（硬门禁）或 warning。"""
    checks: list[Check] = []
    trace_cfg = cfg.get("trace") or {}

    max_steps = trace_cfg.get("max_steps")
    if max_steps:
        ok = trace.steps <= int(max_steps)
        checks.append(Check(
            "trace.max_steps", "trace", "warning", ok,
            "步数 " + str(trace.steps) + "/" + str(max_steps) + ("" if ok else " 超预算"),
            {"steps": trace.steps, "max_steps": int(max_steps)},
        ))
    max_tokens = trace_cfg.get("max_tokens")
    if max_tokens:
        ok = trace.total_tokens <= int(max_tokens)
        checks.append(Check(
            "trace.max_tokens", "trace", "warning", ok,
            "Token " + str(trace.total_tokens) + "/" + str(max_tokens) + ("" if ok else " 超预算"),
            {"total_tokens": trace.total_tokens, "max_tokens": int(max_tokens)},
        ))

    called = [tc.get("name") or "" for m in trace.messages for tc in m.tool_calls]
    for tool in trace_cfg.get("required_tool_calls") or []:
        ok = any(tool == name or tool in name for name in called)
        checks.append(Check(
            "trace.required_tool:" + tool, "trace", "error", ok,
            "已调用必需工具 " + tool if ok else "未调用必需工具 " + tool,
            {"tool": tool, "called": called},
        ))
    for tool in trace_cfg.get("forbid_tool_calls") or []:
        used = [name for name in called if tool == name or tool in name]
        checks.append(Check(
            "trace.forbidden_tool:" + tool, "trace", "error", not used,
            "未使用禁止工具 " + tool if not used else "使用了禁止工具 " + tool,
            {"tool": tool, "used": len(used)},
        ))
    return checks


def count_sorry_attempts(candidates: list[Candidate]) -> int:
    n = 0
    for c in candidates:
        code = strip_lean_comments(c.text)
        n += len(word_re("sorry").findall(code)) + len(word_re("admit").findall(code))
    return n


def build_suggestions(gates: list[Check], warnings: list[Check],
                      task: dict[str, Any] | None = None) -> list[str]:
    """根据失败项生成"如何快速通过"的中文修复建议。"""
    tips: list[str] = []
    for chk in gates:
        if chk.passed:
            continue
        cid = chk.check_id
        if cid.startswith("forbidden.eval_exec"):
            tips.append("删除 #eval/#exit/run_cmd/run_elab：最终提交不应在编译期执行代码或提前终止；证明只做声明与证明。")
        elif cid.startswith("forbidden.code_shaping"):
            tips.append("删除 notation/infix/macro/syntax/elab/instance 等命令：最终提交只保留证明，不要改写语法或实例语义（否则 statement 保护会失效）。")
        elif cid.startswith("forbidden.sorry") or cid.startswith("forbidden.admit"):
            tips.append("删除 sorry/admit：它们是未完成证明，Lean 内核会记录 sorryAx。逐个子目标补齐 tactic，或改用 decide/simp/omega 等自动化。")
        elif cid.startswith("forbidden.axiom"):
            tips.append("不要新增 axiom：把命题变成公理等于没证。优先在 Mathlib 中找现成引理，或把假设改成显式参数。")
        elif cid.startswith("forbidden.native_decide"):
            tips.append("严格模式禁止 native_decide（依赖编译器信任扩展）：改用 decide、norm_num、simp 或手写证明。")
        elif cid.startswith("forbidden.unsafe") or cid.startswith("forbidden.partial") or cid.startswith("forbidden.implemented_by") or cid.startswith("forbidden.extern"):
            tips.append("移除 unsafe/partial/implemented_by/extern：它们绕过完整性检查、终止性检查或使用外部实现，严格评估视为不可信。")
        elif cid == "statement.match":
            tips.append("保持定理声明与任务陈述逐字一致（名称、参数、结论、括号），不要为了凑 rfl 而改写命题。")
        elif cid == "statement.theorem_present":
            tips.append("提交前确保定理名与任务要求一致，并且最终答案里包含完整声明（不要只给 tactic 片段）。")
        elif cid == "proof.present":
            tips.append("最终答案必须包含完整、可编译的 Lean 证明代码块；建议把证明写进文件再提交，避免只给自然语言描述。")
        elif cid == "imports.allowed":
            tips.append("只 import 允许的依赖；业务私有 module 需加入 allowed_imports 或新建 task 专属白名单。")
        elif cid == "lean.compile":
            tips.append("修复编译错误：把 Lean 的 error 原文回灌给模型迭代；先最小化到单个 theorem 再扩展。")
        elif cid == "lean.axioms":
            tips.append("公理审计失败：把 #print axioms 输出的多余公理（特别是 sorryAx / 自定义 axiom）处理掉。")
        elif cid == "lean.available":
            tips.append("当前环境未找到 Lean 可执行文件：安装 elan/Lean（见 docs/06-lean-toolchain.md），或先用 static 模式预检。")
        elif cid == "lean.timeout":
            tips.append("证明超时：降低搜索复杂度、拆分引理、避免大范围 simp，或提高 timeout/maxHeartbeats 配置。")
        elif cid.startswith("rule."):
            tips.append("规则未通过：" + chk.message)
        elif cid.startswith("trace."):
            tips.append("trace 未满足策略要求：" + chk.message)
    # 去重并限制条数
    seen: set[str] = set()
    out: list[str] = []
    for t in tips:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:6]


def gate_failure_summary(gates: list[Check]) -> list[dict[str, Any]]:
    failed = [g for g in gates if not g.passed]
    return [{"id": g.check_id, "severity": g.severity, "message": g.message,
             "error_kind": _kind_of(g)} for g in failed]


def _kind_of(chk: Check) -> str:
    if chk.check_id.startswith("lean."):
        return "lean"
    if chk.check_id.startswith("rule."):
        return "rule"
    if chk.check_id.startswith("trace."):
        return "trace"
    return "static"
