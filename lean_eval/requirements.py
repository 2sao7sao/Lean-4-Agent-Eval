"""lean_eval.requirements — 业务需求到任务规格（命题）的编译器。

核心思想：
    一条业务需求 = 一组原子命题（clauses）。每条命题必须
      ① 绑定一个确定性检查器（规则谓词 / Lean 内核门禁）；
      ② 声明它依赖的证据（artifact / final answer / proof / trace 统计）；
      ③ 可被反例（负样本 + 变异）证伪——否则它不是一个可评估的命题。
    本模块负责：加载需求、校验结构、编译成 task、lint 不可判定/过弱条款。

需求文件格式（JSON，或用 Markdown 包裹一个 json 代码块）：
{
  "requirement_id": "skill.storyboard.v1",
  "title": "短视频分镜 skill 验收",
  "version": "1.0",
  "deliverable": "...",
  "task": {"task_id": "skill.storyboard", "tags": ["business"]},
  "lean_contract": {
    "theorem_name": "...", "statement": "theorem ...", "imports": ["Init"],
    "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"]
  },
  "clauses": [
    {"id": "R1", "text": "必须产出 storyboard.json",
     "kind": "artifact", "severity": "error",
     "check": {"type": "file_exists", "path": "out/storyboard.json"},
     "evidence": {"artifact": "out/storyboard.json"}}
  ],
  "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}
}
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .util import read_json, sha256_obj, truncate

CLAUSE_KINDS = {"artifact", "answer", "process", "proof", "quality", "semantic"}

TIER = {
    "artifact": "T1-结构谓词",
    "answer": "T1-内容谓词",
    "process": "T1-过程谓词",
    "proof": "T3-Lean 内核",
    "quality": "T4-主观判断（只能 warning）",
    "semantic": "T4-语义判断（只能 warning）",
}

RULE_CHECK_TYPES = {
    "file_exists", "file_absent", "artifacts_required", "artifact_ext",
    "artifact_json_keys", "json_schema", "artifact_count", "file_size_between",
    "file_contains", "final_answer_contains", "final_answer_regex",
    "final_answer_not_contains", "final_answer_not_regex", "final_valid_json",
    "max_steps", "max_tokens", "max_duration_sec",
    "required_tools", "forbidden_tools", "no_error_tool_calls", "trace_metadata_equals",
    "all_of", "any_of", "not",
}

LEAN_CHECK_GATES: dict[str, list[str]] = {
    "lean_compiles": ["lean.compile"],
    "no_sorry": ["forbidden.sorry", "lean.axioms"],
    "axioms_subset": ["lean.axioms"],
    "statement_equals": ["statement.match"],
    "lean_reproducible": ["lean.reproducible"],
}

VAGUE_TERMS = [
    "尽量", "尽可能", "良好", "优秀", "美观", "合理", "适当", "友好", "高质量",
    "清晰", "流畅", "快速", "稳定", "差不多", "若干", "一些", "等等", "视情况", "酌情",
    "最好", "完善", "丰富", "生动", "自然", "专业", "合适", "足够", "较好",
    "reasonable", "good", "nice", "appropriate", "as much as possible", "user-friendly",
]

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "file_exists": ("path",),
    "file_absent": ("path",),
    "artifacts_required": ("patterns",),
    "artifact_ext": ("exts",),
    "artifact_json_keys": ("path", "keys"),
    "json_schema": ("path", "schema"),
    "artifact_count": ("pattern",),
    "file_size_between": ("path",),
    "file_contains": ("path", "pattern"),
    "final_answer_contains": ("pattern",),
    "final_answer_regex": ("pattern",),
    "final_answer_not_contains": ("pattern",),
    "final_answer_not_regex": ("pattern",),
    "max_steps": ("value",),
    "max_tokens": ("value",),
    "max_duration_sec": ("value",),
    "required_tools": ("names",),
    "forbidden_tools": ("names",),
    "trace_metadata_equals": ("path", "value"),
}


class RequirementError(ValueError):
    pass


def validate_schema_definition(schema: Any, prefix: str = "", depth: int = 0) -> list[str]:
    """校验 JSON Schema 定义本身：未知关键字、类型错误、嵌套过深都显式报错（fail-closed）。"""
    from .rules import SCHEMA_ALLOWED_KEYS

    errors: list[str] = []
    if depth > 20:
        return [prefix + "schema 嵌套过深（>20）"]
    if not isinstance(schema, dict):
        return [prefix + "schema 必须是对象"]
    unknown = sorted(set(schema) - SCHEMA_ALLOWED_KEYS)
    if unknown:
        errors.append(prefix + "不支持的 schema 关键字 " + ", ".join(unknown))
    for keyword in ("allOf", "anyOf", "oneOf"):
        subs = schema.get(keyword)
        if subs is not None:
            if not isinstance(subs, list) or not subs:
                errors.append(prefix + keyword + " 必须是非空数组")
            else:
                for i, sub in enumerate(subs):
                    errors.extend(validate_schema_definition(sub, prefix + keyword + "[" + str(i) + "].", depth + 1))
    if "not" in schema:
        errors.extend(validate_schema_definition(schema["not"], prefix + "not.", depth + 1))
    properties = schema.get("properties")
    if properties is not None:
        if not isinstance(properties, dict):
            errors.append(prefix + "properties 必须是对象")
        else:
            for key, sub in properties.items():
                errors.extend(validate_schema_definition(sub, prefix + "properties." + str(key) + ".", depth + 1))
    if "items" in schema:
        errors.extend(validate_schema_definition(schema["items"], prefix + "items.", depth + 1))
    if "pattern" in schema:
        try:
            re.compile(str(schema["pattern"]))
        except re.error as exc:
            errors.append(prefix + "pattern 非法: " + str(exc))
    return errors


def lint_check_strength(check: Any, prefix: str = "", depth: int = 0) -> list[tuple[str, str, str]]:
    """检查谓词是否过弱/永远成立（错放行风险）。返回 (level, code, message)。"""
    findings: list[tuple[str, str, str]] = []
    if not isinstance(check, dict) or depth > 10:
        return findings
    ctype = str(check.get("type") or "")
    if ctype in {"all_of", "any_of", "not"}:
        for i, sub in enumerate(check.get("rules") or []):
            findings.extend(lint_check_strength(sub, prefix + "rules[" + str(i) + "].", depth + 1))
        if ctype == "any_of":
            findings.append(("warning", "combinator_branch_coverage",
                             prefix + "any_of 的多个分支只能整组变异验证，可能存在弱分支；建议拆成独立条款"))
        return findings
    if ctype == "final_answer_contains":
        pattern = str(check.get("pattern") or "")
        if len(pattern.strip()) < 2:
            findings.append(("error", "weak_predicate",
                             prefix + "final_answer_contains 模式过短/仅空白，几乎任意答案都能通过"))
    elif ctype in {"final_answer_regex", "final_answer_not_regex"}:
        pattern = str(check.get("pattern") or "")
        try:
            compiled = re.compile(pattern)
            if compiled.search("") is not None:
                if ctype == "final_answer_regex":
                    findings.append(("error", "weak_predicate",
                                     prefix + "该正则对空字符串也成立，无法区分好坏答案"))
                else:
                    findings.append(("error", "weak_predicate",
                                     prefix + "该 not_regex 对空字符串也成立，会拒绝一切答案"))
            elif pattern.strip() in {".", ".*", ".+", "..", r"\S", r"\w", "[a-z]", "[A-Za-z]", "[0-9]"}:
                findings.append(("error", "weak_predicate",
                                 prefix + "该正则过宽（可匹配大量无关文本）"))
            elif len(pattern.strip()) < 3:
                findings.append(("warning", "weak_predicate", prefix + "正则过短，可能过宽"))
        except re.error:
            pass
    elif ctype == "final_answer_not_contains":
        pattern = str(check.get("pattern") or "")
        if len(pattern.strip()) < 2:
            findings.append(("error", "weak_predicate",
                             prefix + "final_answer_not_contains 模式过短/仅空白，几乎会拒绝一切答案"))
    return findings


@dataclass
class CompiledSpec:
    requirement: dict[str, Any]
    task: dict[str, Any]
    clauses: list[dict[str, Any]]
    lint: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    requirement_hash: str = ""
    task_hash: str = ""
    source: str | None = None

    @property
    def clause_gate_map(self) -> dict[str, list[str]]:
        return {c["id"]: list(c.get("expected_gates") or []) for c in self.clauses}

    def lint_errors(self) -> list[dict[str, Any]]:
        return [f for f in self.lint if f["level"] == "error"]

    def lint_warnings(self) -> list[dict[str, Any]]:
        return [f for f in self.lint if f["level"] == "warning"]

    @property
    def valid(self) -> bool:
        return not self.lint_errors()


def load_requirement(path: str | Path) -> tuple[dict[str, Any], str]:
    p = Path(path)
    if p.is_dir():
        candidates = sorted(p.glob("requirement*.json")) + sorted(p.glob("*.json"))
        if not candidates:
            raise RequirementError("目录中没有需求文件: " + str(p))
        p = candidates[0]
    if p.suffix.lower() in {".md", ".markdown"}:
        text = p.read_text(encoding="utf-8")
        m = re.search(r"```json\s*\n(.*?)```", text, re.S)
        if not m:
            raise RequirementError("Markdown 需求文件里没有 json 代码块: " + str(p))
        raw = json.loads(m.group(1))
    else:
        raw = read_json(p)
    if not isinstance(raw, dict):
        raise RequirementError("需求文件必须是 JSON 对象: " + str(p))
    return normalize_requirement(raw, source=str(p))


def normalize_requirement(raw: dict[str, Any], source: str | None = None) -> tuple[dict[str, Any], str]:
    req = copy.deepcopy(raw)
    rid = req.get("requirement_id")
    if not rid or not isinstance(rid, str):
        raise RequirementError("需求缺少字符串字段 requirement_id")
    req.setdefault("title", rid)
    req.setdefault("version", "0.1")
    req.setdefault("owner", "business")
    req.setdefault("deliverable", req.get("title"))
    task = req.get("task") or {}
    if not isinstance(task, dict):
        raise RequirementError("task 字段必须是对象")
    task.setdefault("tags", [])
    req["task"] = task
    if "lean_contract" in req and not isinstance(req["lean_contract"], dict):
        raise RequirementError("lean_contract 必须是对象")
    clauses = req.get("clauses") or []
    if not isinstance(clauses, list) or not clauses:
        raise RequirementError("clauses 必须是非空数组")
    for idx, clause in enumerate(clauses):
        if not isinstance(clause, dict):
            raise RequirementError("clauses[" + str(idx) + "] 必须是对象")
        cid = clause.get("id")
        if not cid or not isinstance(cid, str):
            raise RequirementError("clauses[" + str(idx) + "] 缺少字符串 id")
        if not re.match(r"^[A-Za-z][A-Za-z0-9_.-]*$", cid):
            raise RequirementError("clause id 非法（需以字母开头，仅含字母数字_.-）: " + cid)
        kind = clause.get("kind") or "artifact"
        if kind not in CLAUSE_KINDS:
            raise RequirementError("clause " + cid + " 的 kind 未知: " + str(kind))
        clause["kind"] = kind
        clause.setdefault("severity", "error")
        clause.setdefault("text", "")
        clause.setdefault("evidence", {})
    req["clauses"] = clauses
    samples = req.get("samples") or {}
    if not isinstance(samples, dict):
        raise RequirementError("samples 必须是对象")
    req["samples"] = samples
    return req, source or ""


def validate_check(check: Any, prefix: str = "") -> list[str]:
    errors: list[str] = []
    if not isinstance(check, dict):
        return [prefix + "check 必须是对象"]
    ctype = str(check.get("type") or "")
    if not ctype:
        return [prefix + "check.type 缺失"]
    if ctype in {"all_of", "any_of", "not"}:
        inner = check.get("rules")
        if not isinstance(inner, list) or not inner:
            errors.append(prefix + ctype + " 必须包含非空 rules 数组")
        else:
            if ctype == "not" and len(inner) != 1:
                errors.append(prefix + "not 必须恰好包含 1 条子规则")
            for i, sub in enumerate(inner):
                errors.extend(validate_check(sub, prefix + "rules[" + str(i) + "]."))
        return errors
    if ctype not in RULE_CHECK_TYPES:
        return [prefix + "未知检查类型: " + ctype]
    for field_name in REQUIRED_FIELDS.get(ctype, ()):
        if check.get(field_name) in (None, "", []):
            errors.append(prefix + ctype + " 缺少参数 " + field_name)
    if ctype in {"final_answer_regex", "final_answer_not_regex"}:
        try:
            re.compile(str(check.get("pattern") or ""))
        except re.error as exc:
            errors.append(prefix + "正则非法: " + str(exc))
    if ctype == "json_schema":
        schema = check.get("schema")
        if not isinstance(schema, dict):
            errors.append(prefix + "json_schema.schema 必须是对象")
        else:
            errors.extend(validate_schema_definition(schema, prefix + "schema."))
    if ctype in {"max_steps", "max_tokens", "max_duration_sec"}:
        value = check.get("value")
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            errors.append(prefix + ctype + ".value 必须是正数")
    if ctype in {"required_tools", "forbidden_tools"} and not isinstance(check.get("names"), list):
        errors.append(prefix + ctype + ".names 必须是数组")
    return errors


def _slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", text).strip("-").lower()
    return slug or "task"


def compile_requirement(req: dict[str, Any], source: str | None = None) -> CompiledSpec:
    """把需求编译成 task 规格 + 条款计划 + lint 结果。"""
    req, source = normalize_requirement(req, source)
    rid = req["requirement_id"]
    task_cfg = req["task"]
    task_id = task_cfg.get("task_id") or _slug(rid)
    lean_contract = req.get("lean_contract")
    task_kind = "lean" if lean_contract else "trace_rules"

    lint: list[dict[str, Any]] = []
    warnings: list[str] = []

    def lint_finding(level: str, code: str, message: str, clause_id: str | None = None,
                     suggestion: str = "") -> None:
        lint.append({"level": level, "code": code, "clause_id": clause_id,
                     "message": message, "suggestion": suggestion})

    lean_section: dict[str, Any] = {}
    if lean_contract:
        name = lean_contract.get("theorem_name") or ""
        statement = lean_contract.get("statement") or ""
        if not name:
            lint_finding("error", "lean_theorem_name_missing", "lean_contract 缺少 theorem_name")
        if not statement:
            lint_finding("error", "lean_statement_missing", "lean_contract 缺少 statement")
        elif "theorem" not in statement and "lemma" not in statement:
            lint_finding("error", "lean_statement_incomplete",
                         "lean.statement 必须是完整定理声明（theorem <name> ... : <结论>）",
                         suggestion="把命题写成 theorem <name> <binders> : <conclusion>")
        elif name and name not in statement:
            lint_finding("warning", "statement_name_mismatch",
                         "statement 中没有出现 theorem_name（statement 保护可能失效）",
                         suggestion="确保声明中的定理名与 theorem_name 一致")
        lean_section = {
            "theorem_name": name,
            "statement": statement,
            "imports": lean_contract.get("imports") or [],
            "prelude": lean_contract.get("prelude") or "",
            "allowed_axioms": lean_contract.get("allowed_axioms") or [],
        }

    clauses: list[dict[str, Any]] = []
    rules: list[dict[str, Any]] = []
    ids: set[str] = set()
    for clause in req["clauses"]:
        cid = clause["id"]
        text = str(clause.get("text") or "")
        kind = clause["kind"]
        severity = str(clause.get("severity") or "error")
        if severity not in {"error", "warning", "info"}:
            lint_finding("error", "bad_severity", "severity 只能是 error/warning/info", cid)
            severity = "error"
        if cid in ids:
            lint_finding("error", "duplicate_clause_id", "条款 id 重复: " + cid, cid)
        ids.add(cid)
        if not text.strip():
            lint_finding("error", "empty_clause_text", "条款 text 为空，无法追溯到需求", cid)
        if any(term.lower() in text.lower() for term in VAGUE_TERMS):
            level = "error" if severity == "error" else "warning"
            lint_finding(level, "vague_clause",
                         "条款包含主观/模糊措辞（尽量/良好/高质量/合理…），无法确定性判定",
                         cid, suggestion="量化成可测量谓词（字段/阈值/数量/耗时），或把 severity 降为 warning")
        if kind in {"quality", "semantic"} and severity == "error":
            lint_finding("error", "unverifiable_as_error",
                         "quality/semantic 条款不能作为 error 级硬门禁（只能 warning/info）", cid,
                         suggestion="改由人工/LLM 复核，并标记为 warning")
        check = clause.get("check")
        expected_gates: list[str] = []
        compiled_rule: dict[str, Any] | None = None
        if kind == "proof":
            if not lean_contract:
                lint_finding("error", "proof_without_lean_contract",
                             "proof 条款需要 lean_contract 才能编译", cid)
            else:
                ctype = str((check or {}).get("type") or "")
                if ctype not in LEAN_CHECK_GATES:
                    lint_finding("error", "unknown_lean_check",
                                 "proof 条款的检查类型必须是 " + ", ".join(sorted(LEAN_CHECK_GATES)), cid)
                else:
                    expected_gates = list(LEAN_CHECK_GATES[ctype])
        else:
            if check is None:
                if kind in {"quality", "semantic"}:
                    lint_finding("warning", "quality_without_checker",
                                 "quality/semantic 条款没有检查器，将只记录为人工复核项", cid)
                else:
                    lint_finding("error", "missing_checker",
                                 "可判定条款缺少 check（不能只有文字描述）", cid,
                                 suggestion="绑定 file_exists / json_schema / final_answer_contains / max_steps 等检查器")
            else:
                check_errors = validate_check(check, "clause " + cid + " ")
                for err in check_errors:
                    lint_finding("error", "invalid_check", err, cid)
                if not check_errors:
                    ctype = str(check.get("type") or "")
                    if ctype in RULE_CHECK_TYPES:
                        compiled_rule = copy.deepcopy(check)
                        compiled_rule["id"] = cid
                        compiled_rule["severity"] = severity
                        compiled_rule["message"] = text or ("未满足条款 " + cid)
                        expected_gates = ["rule." + cid]
                        rules.append(compiled_rule)
                    if ctype == "final_answer_regex" and str(check.get("pattern") or "") in {"", ".*", ".+", "^.*$", "^.+$"}:
                        lint_finding("warning", "weak_regex", "正则过宽（可匹配任意内容），可能让坏 trace 通过", cid)
                    for level, code, message in lint_check_strength(check, "clause " + cid + " "):
                        lint_finding(level, code, message, cid,
                                     suggestion="收窄谓词/正则；any_of 建议拆成独立条款")
                    if ctype in {"file_exists", "artifact_json_keys", "json_schema", "file_contains", "file_size_between"} \
                            and not clause.get("evidence"):
                        lint_finding("warning", "missing_evidence",
                                     "artifact 类条款未声明 evidence，报告/证书无法追溯检查对象", cid,
                                     suggestion="在 evidence 中写明 artifact 路径")
                    if ctype in {"final_answer_contains", "final_answer_regex", "final_valid_json"} \
                            and not clause.get("evidence"):
                        lint_finding("warning", "missing_evidence",
                                     "answer 类条款未声明 evidence（final.answer）", cid)
        clauses.append({
            "id": cid,
            "text": text,
            "kind": kind,
            "severity": severity,
            "tier": TIER.get(kind, ""),
            "check": check,
            "evidence": clause.get("evidence") or {},
            "expected_gates": expected_gates,
            "compiled_rule": compiled_rule is not None,
        })

    if lean_contract and not any(c["kind"] == "proof" for c in clauses):
        lint_finding("warning", "no_proof_clauses",
                     "声明了 lean_contract 但没有 proof 条款（statement/公理/编译门禁仍会自动检查）")
    if not lean_contract and any(c["kind"] == "proof" for c in clauses):
        lint_finding("error", "proof_without_lean_contract", "有 proof 条款但缺少 lean_contract")

    samples = req.get("samples") or {}
    if not samples.get("good_traces"):
        lint_finding("warning", "no_good_samples", "没有 good_traces 正样本，spec 未被验证过")
    if not samples.get("bad_traces"):
        lint_finding("warning", "no_bad_samples", "没有 bad_traces 负样本，无法验证 spec 会拒绝坏 trace")

    task: dict[str, Any] = {
        "task_id": task_id,
        "kind": task_kind,
        "tags": list(task_cfg.get("tags") or []) + ["formalized", rid],
        "nl": str(req.get("deliverable") or req.get("title") or ""),
        "rules": rules,
        "source_requirement": rid,
        "requirement_version": str(req.get("version") or ""),
        "clauses": [{"id": c["id"], "kind": c["kind"], "severity": c["severity"],
                     "tier": c["tier"], "expected_gates": c["expected_gates"]} for c in clauses],
    }
    if lean_section:
        task["lean"] = lean_section

    return CompiledSpec(
        requirement=req,
        task=task,
        clauses=clauses,
        lint=lint,
        warnings=warnings,
        requirement_hash=sha256_obj({"requirement": req}),
        task_hash=sha256_obj(task),
        source=source,
    )


def spec_clause_table(spec: CompiledSpec) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for c in spec.clauses:
        check = c.get("check") or {}
        rows.append({
            "clause": c["id"],
            "kind": c["kind"],
            "tier": c["tier"],
            "severity": c["severity"],
            "text": truncate(c["text"], 160),
            "checker": str(check.get("type") or "-"),
            "expected_gates": ", ".join(c.get("expected_gates") or []) or "-",
        })
    return rows
