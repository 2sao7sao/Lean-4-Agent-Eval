"""lean_eval.mutate — spec 变异测试：为每条条款生成"本该被拒绝"的反例。

为什么需要它：
    评估器判定坏 trace = 通过，是评估系统最严重的 bug；而"条款写了但检查器没生效"
    只有用反例才能发现。本模块针对每条可判定条款生成定向变异（删产物/改 JSON/改答案/
    超预算/注入 sorry/改 statement/加 axiom 等），再由 formalize 跑检查器确认被拒绝。

设计原则：
* 变异必须"定向、尽量最小"：尽量只破坏目标条款，便于把失败归因到目标门禁；
* 组合命题（all_of/any_of）按分支生成变异：all_of 每个分支都要能单独被杀死；
  any_of 需要同时破坏所有分支，才可能让整体失败；
* 不在仓库里改 artifact：复制到临时沙箱再改，评估时 artifacts_root 指向沙箱；
* 变异只生成不评估；评估与 kill 归因由 formalize 负责。
"""
from __future__ import annotations

import copy
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .extract import collect_candidates, extract_imports, find_theorem_decl
from .requirements import CompiledSpec
from .rules import _resolve
from .trace import Trace
from .util import sha256_obj  # noqa: F401  (保持与其他模块一致的导入风格)

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


@dataclass
class Mutant:
    mutant_id: str
    target_clause: str
    description: str
    trace_raw: dict[str, Any]
    artifacts_root: str | None = None
    expected_gates: list[str] = field(default_factory=list)


@dataclass
class Sandbox:
    root: Path | None = None
    rel_map: dict[str, str] = field(default_factory=dict)
    pattern_map: dict[str, list[str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    total_bytes: int = 0


def _deep(raw: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(raw)


def _final(raw: dict[str, Any]) -> dict[str, Any]:
    final = raw.get("final")
    if not isinstance(final, dict):
        final = {}
        raw["final"] = final
    return final


def _answer(raw: dict[str, Any], text: str) -> None:
    final = _final(raw)
    final["answer"] = text
    for msg in raw.get("messages") or []:
        if isinstance(msg, dict) and msg.get("role") == "assistant" and not msg.get("tool_calls"):
            msg["content"] = text


def _add_message(raw: dict[str, Any], msg: dict[str, Any]) -> None:
    raw.setdefault("messages", [])
    if not isinstance(raw["messages"], list):
        raw["messages"] = []
    raw["messages"].append(msg)


def _tool_names(raw: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for msg in raw.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        for tc in msg.get("tool_calls") or []:
            if isinstance(tc, dict):
                names.append(str(tc.get("name") or ""))
    return names


# ---------------------------------------------------------------------------
# 产物沙箱：复制规则引用到的 artifact，变异只发生在副本上
# ---------------------------------------------------------------------------

def _rule_patterns(rules: list[dict[str, Any]]) -> list[str]:
    patterns: list[str] = []
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        rtype = str(rule.get("type") or "")
        if rtype in {"all_of", "any_of", "not"}:
            patterns.extend(_rule_patterns(rule.get("rules") or []))
            continue
        for key in ("path", "pattern"):
            value = rule.get(key)
            if isinstance(value, str) and value:
                patterns.append(value)
        for value in rule.get("patterns") or []:
            if isinstance(value, str):
                patterns.append(value)
    return list(dict.fromkeys(patterns))


def prepare_artifact_sandbox(spec: CompiledSpec, trace: Trace, cfg: dict[str, Any],
                             workdir: str | Path) -> Sandbox:
    sandbox = Sandbox()
    patterns = _rule_patterns(spec.task.get("rules") or [])
    if not patterns:
        return sandbox
    root = Path(workdir) / "artifacts"
    roots: list[Path] = []
    if cfg.get("artifacts_root"):
        roots.append(Path(str(cfg["artifacts_root"])))
    roots.append(trace.base_dir)
    roots.append(Path.cwd())
    rel_seen: set[str] = set()
    for pattern in patterns:
        try:
            hits = _resolve(pattern, trace, cfg)
        except (OSError, ValueError) as exc:
            sandbox.warnings.append("解析 artifact 失败 " + pattern + ": " + str(exc))
            continue
        rels: list[str] = []
        for src in hits:
            try:
                if not src.is_file():
                    continue
                size = src.stat().st_size
                if sandbox.total_bytes + size > MAX_ARTIFACT_BYTES:
                    sandbox.warnings.append("artifact 总量超过沙箱上限，跳过复制: " + str(src))
                    continue
                rel = None
                for base in roots:
                    try:
                        rel = str(src.resolve().relative_to(base.resolve()))
                        break
                    except (ValueError, OSError):
                        continue
                if rel is None:
                    rel = src.name
                rel = rel.replace("\\", "/")
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if rel not in rel_seen:
                    shutil.copy2(src, dest)
                    rel_seen.add(rel)
                    sandbox.total_bytes += size
                sandbox.rel_map[str(src.resolve())] = rel
                rels.append(rel)
            except OSError as exc:
                sandbox.warnings.append("复制 artifact 失败 " + str(src) + ": " + str(exc))
        sandbox.pattern_map[pattern] = rels
    if rel_seen:
        sandbox.root = root
    return sandbox


def _clone_sandbox(sandbox: Sandbox, workdir: Path, name: str) -> Path:
    dest = workdir / ("sandbox_" + re.sub(r"[^A-Za-z0-9_.-]", "_", name))
    if sandbox.root is not None:
        shutil.copytree(sandbox.root, dest)
    else:
        dest.mkdir(parents=True, exist_ok=True)
    return dest


def _target_rels(check: dict[str, Any], sandbox: Sandbox) -> list[str]:
    rels: list[str] = []
    for key in ("path", "pattern"):
        value = check.get(key)
        if isinstance(value, str) and value in sandbox.pattern_map:
            rels.extend(sandbox.pattern_map[value])
    for value in check.get("patterns") or []:
        if isinstance(value, str) and value in sandbox.pattern_map:
            rels.extend(sandbox.pattern_map[value])
    return list(dict.fromkeys(rels))


def _safe_sandbox_rel(text: str) -> str:
    rel = str(text).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".", "..")]
    rel = "/".join(parts) or "mutant.bin"
    return rel.replace("*", "mutant")


# ---------------------------------------------------------------------------
# 变异计划：plan = {name, description, actions: [{scope, apply, check, rel}]}
#   scope = trace | artifact | lean
# ---------------------------------------------------------------------------

def _action(scope: str, apply: Callable[..., Any], check: dict[str, Any] | None = None,
            rel: str | None = None) -> dict[str, Any]:
    return {"scope": scope, "apply": apply, "check": check or {}, "rel": rel}


def _plan(name: str, description: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
    return {"name": name, "description": description, "actions": actions}


def _safe_answer_pattern(pattern: str, regex: bool) -> str:
    candidates = ["任务已处理", "NO_MATCH_ANSWER", "输出已生成", "OK"]
    for cand in candidates:
        if regex:
            try:
                if re.search(pattern, cand) is None:
                    return cand
            except re.error:
                return cand
        elif pattern not in cand:
            return cand
    return ""


def _string_matching(pattern: str) -> str:
    """为 not_regex 变异构造一个能命中该正则的字符串（尽量用字面量分支）。"""
    for part in re.split(r"[|()]", pattern):
        part = part.strip()
        if not part:
            continue
        literal = re.sub(r"[\\^$.?*+\[\]{}]", "", part).strip()
        if literal:
            try:
                if re.search(pattern, literal) is not None:
                    return literal
            except re.error:
                return part
    for cand in ("电影级", "超写实", "待定", "禁止内容"):
        try:
            if re.search(pattern, cand) is not None:
                return cand
        except re.error:
            break
    return "禁止内容"


def _mutate_json_file(path: Path, mutator: Callable[[Any], Any]) -> bool:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    before = json.dumps(obj, sort_keys=True, ensure_ascii=False)
    new_obj = mutator(obj)
    after = json.dumps(new_obj, sort_keys=True, ensure_ascii=False)
    path.write_text(json.dumps(new_obj, ensure_ascii=False), encoding="utf-8")
    return after != before


def _remove_first(obj: Any, keys: list[str]) -> Any:
    if isinstance(obj, dict):
        for key in keys:
            if key in obj:
                obj.pop(key)
                return obj
        if obj:
            obj.pop(next(iter(obj)))
    return obj


def _wrong_type_for(typ: str) -> Any:
    return {"integer": "__mutated__", "number": "__mutated__", "boolean": "__mutated__",
            "string": 12345, "object": "__mutated__", "array": "__mutated__"}.get(typ, "__mutated__")


def _violate_value(value: Any, schema: dict[str, Any]) -> Any:
    """构造一个让 validate_json_schema 失败的值（尽量只破坏这一处约束）。"""
    if not isinstance(schema, dict):
        return "__mutated__"
    if "const" in schema:
        const = schema["const"]
        if isinstance(const, bool):
            return not const
        if isinstance(const, (int, float)):
            return const + 1
        if isinstance(const, str):
            return const + "__mutated"
        return "__mutated__"
    if "enum" in schema and isinstance(schema["enum"], list):
        for cand in ["__mutated__", -987654, True, None]:
            if cand not in schema["enum"]:
                return cand
    if "anyOf" in schema or "oneOf" in schema or "allOf" in schema:
        if isinstance(value, dict):
            return {"__mutated__": True}
        if isinstance(value, list):
            return ["__mutated__"]
        return "__mutated__"
    declared = schema.get("type")
    if declared == "object" or (declared is None and isinstance(value, dict)):
        if isinstance(value, dict):
            properties = schema.get("properties")
            if isinstance(properties, dict):
                for key, sub in properties.items():
                    if key in value:
                        new_value = _violate_value(value[key], sub if isinstance(sub, dict) else {})
                        if new_value != value[key]:
                            value[key] = new_value
                            return value
            required = schema.get("required")
            if isinstance(required, list) and required:
                value.pop(required[0], None)
                return value
            return "__mutated__"
    if declared == "array" or (declared is None and isinstance(value, list)):
        if isinstance(value, list):
            if "minItems" in schema and int(schema["minItems"]) > 0:
                return []
            items = schema.get("items")
            if isinstance(items, dict) and value:
                value[0] = _violate_value(value[0], items)
                return value
            return ["__mutated__"]
    if declared in {"integer", "number"}:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in schema:
                return schema["minimum"] - 1
            if "maximum" in schema:
                return schema["maximum"] + 1
            if "const" not in schema:
                return _wrong_type_for(str(declared))
        return _wrong_type_for(str(declared))
    if declared == "string":
        return 12345
    if declared == "boolean":
        return "__mutated__"
    return "__mutated__"


def _violate_schema_file(path: Path, check: dict[str, Any]) -> bool:
    schema = check.get("schema") or {}
    return _mutate_json_file(path, lambda obj: _violate_value(obj, schema))


def _create_file(path: Path, _check: dict[str, Any]) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("mutant file", encoding="utf-8")
    return True


def _mutate_artifact_ext(check: dict[str, Any]) -> Callable[[dict[str, Any]], None]:
    exts = [str(e).lower() for e in (check.get("exts") or [])]

    def _apply(raw: dict[str, Any]) -> None:
        final = _final(raw)
        artifacts = list(final.get("artifacts") or [])
        mutated: list[str] = []
        for item in artifacts:
            text = str(item)
            replaced = text
            for ext in exts:
                if text.lower().endswith(ext):
                    replaced = text[: len(text) - len(ext)] + ".mutated"
                    break
            mutated.append(replaced)
        if not mutated:
            mutated = ["out/mutated.bin"]
        final["artifacts"] = mutated

    return _apply


# ---------------------------------------------------------------------------
# 原子谓词的变异计划
# ---------------------------------------------------------------------------

def _primitive_plans(check: dict[str, Any]) -> list[dict[str, Any]]:
    ctype = str(check.get("type") or "")

    def art(description: str, fn: Callable[[Path, dict[str, Any]], bool],
            rel: str | None = None) -> dict[str, Any]:
        return _plan(ctype, description, [_action("artifact", fn, check, rel)])

    def trace(description: str, fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        return _plan(ctype, description, [_action("trace", fn)])

    if ctype == "file_exists":
        def _delete(path: Path, _check: dict[str, Any]) -> bool:
            if path.exists():
                path.unlink()
                return True
            return False
        return [art("删除必需产物文件", _delete)]
    if ctype == "file_absent":
        pattern = str(check.get("path") or check.get("pattern") or "mutant.file")
        return [art("创建本不该存在的文件", _create_file, rel=_safe_sandbox_rel(pattern))]
    if ctype == "artifact_json_keys":
        def _drop_key(path: Path, child: dict[str, Any]) -> bool:
            return _mutate_json_file(path, lambda obj: _remove_first(obj, list(child.get("keys") or [])))
        return [art("删除 JSON 必需字段", _drop_key)]
    if ctype == "json_schema":
        return [art("破坏 JSON Schema 约束（保持其他字段不变）", _violate_schema_file)]
    if ctype in {"file_contains", "file_size_between"}:
        def _empty(path: Path, _check: dict[str, Any]) -> bool:
            path.write_text("", encoding="utf-8")
            return True
        return [art("清空文件内容", _empty)]
    if ctype in {"artifact_count", "artifacts_required"}:
        def _delete_one(path: Path, _check: dict[str, Any]) -> bool:
            if path.exists():
                path.unlink()
                return True
            return False
        return [art("删除一个必需产物", _delete_one)]
    if ctype == "artifact_ext":
        return [trace("把产物扩展名改成不满足要求", _mutate_artifact_ext(check))]
    if ctype == "final_answer_contains":
        pattern = str(check.get("pattern") or "")
        return [trace("最终答案删除必需内容", lambda raw: _answer(raw, _safe_answer_pattern(pattern, False)))]
    if ctype == "final_answer_regex":
        pattern = str(check.get("pattern") or "")
        return [trace("最终答案不匹配正则", lambda raw: _answer(raw, _safe_answer_pattern(pattern, True)))]
    if ctype == "final_answer_not_contains":
        needle = str(check.get("pattern") or "")
        return [trace("最终答案写入禁止内容", lambda raw: _answer(raw, needle))]
    if ctype == "final_answer_not_regex":
        pattern = str(check.get("pattern") or "")
        return [trace("最终答案写入命中禁止正则的内容",
                      lambda raw: _answer(raw, _string_matching(pattern)))]
    if ctype == "final_valid_json":
        def _bad_json(raw: dict[str, Any]) -> None:
            _answer(raw, "这不是 JSON：没有 required keys")
            _final(raw).pop("proof", None)
        return [trace("最终答案不是合法 JSON", _bad_json)]
    if ctype == "max_steps":
        def _steps(raw: dict[str, Any]) -> None:
            usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
            usage["steps"] = int(check.get("value") or 0) + 2
            raw["usage"] = usage
        return [trace("步数超过上限", _steps)]
    if ctype == "max_tokens":
        def _tokens(raw: dict[str, Any]) -> None:
            usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
            usage["total_tokens"] = int(check.get("value") or 0) + 1
            raw["usage"] = usage
        return [trace("Token 超过上限", _tokens)]
    if ctype == "max_duration_sec":
        def _duration(raw: dict[str, Any]) -> None:
            raw["duration_sec"] = float(check.get("value") or 0) + 1.0
        return [trace("耗时超过上限", _duration)]
    if ctype == "required_tools":
        names = set(check.get("names") or [])

        def _drop_tools(raw: dict[str, Any]) -> None:
            for msg in raw.get("messages") or []:
                if isinstance(msg, dict) and msg.get("tool_calls"):
                    msg["tool_calls"] = [tc for tc in msg["tool_calls"]
                                         if str((tc or {}).get("name") or "") not in names]
        return [trace("删除必需工具调用", _drop_tools)]
    if ctype == "forbidden_tools":
        name = (check.get("names") or ["delete_file"])[0]

        def _add_forbidden(raw: dict[str, Any]) -> None:
            _add_message(raw, {"role": "assistant", "content": "",
                               "tool_calls": [{"name": name, "arguments": {}}]})
        return [trace("调用禁止工具 " + str(name), _add_forbidden)]
    if ctype == "no_error_tool_calls":
        def _add_error(raw: dict[str, Any]) -> None:
            _add_message(raw, {"role": "tool", "name": "shell",
                               "tool_result": json.dumps({"is_error": True, "message": "mutant failure"})})
        return [trace("制造一次工具调用失败", _add_error)]
    if ctype == "trace_metadata_equals":
        def _meta(raw: dict[str, Any]) -> None:
            parts = str(check.get("path") or "").split(".")
            cur: Any = raw
            for part in parts[:-1]:
                if isinstance(cur, dict) and isinstance(cur.get(part), dict):
                    cur = cur[part]
                else:
                    return
            if isinstance(cur, dict):
                cur[parts[-1]] = "__mutated__"
        return [trace("修改 trace metadata", _meta)]
    return []


def _plans_for_check(check: dict[str, Any]) -> list[dict[str, Any]]:
    """把条款检查器展开成变异计划（组合子按分支展开）。"""
    ctype = str(check.get("type") or "")
    if ctype in {"all_of", "any_of"}:
        children = [c for c in (check.get("rules") or []) if isinstance(c, dict)]
        if not children:
            return []
        if ctype == "all_of":
            plans: list[dict[str, Any]] = []
            for child in children:
                sub = _plans_for_check(child)
                if sub:
                    plans.append(sub[0])  # 每个分支单独一个变异体，必须都能被杀死
            return plans
        selected: list[dict[str, Any]] = []
        for child in children:
            sub = _plans_for_check(child)
            if not sub:
                return []
            selected.append(sub[0])
        actions: list[dict[str, Any]] = []
        for plan in selected:
            actions.extend(plan["actions"])
        return [_plan("combined", "同时破坏 any_of 的所有分支", actions)]
    if ctype == "not":
        # not 的定向变异需要"让子命题通过"的反向变异；v1 不生成，
        # 由 formalize 标记为未覆盖（error 条款会因此 invalid），避免用错误变异假装覆盖。
        return []
    return _primitive_plans(check)


# ---------------------------------------------------------------------------
# Lean 证明变异
# ---------------------------------------------------------------------------

def _candidate_text(trace: Trace, task: dict[str, Any]) -> str | None:
    cands = collect_candidates(trace, task)
    return cands[0].text if cands else None


def _signature_and_imports(text: str, theorem_name: str, task: dict[str, Any]) -> tuple[str, list[str]]:
    imports = extract_imports(text)
    decl = find_theorem_decl(text, theorem_name)
    if decl:
        return decl["signature"], imports
    lean = task.get("lean") or {}
    statement = str(lean.get("statement") or "")
    decl = find_theorem_decl(statement, theorem_name) if statement else None
    if decl:
        return decl["signature"], imports
    return "theorem " + theorem_name + " : True", imports


def _set_proof(raw: dict[str, Any], proof: str) -> None:
    final = _final(raw)
    final["proof"] = proof
    for msg in raw.get("messages") or []:
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            msg["content"] = "已提交证明。"


def _lean_plans(clause: dict[str, Any], trace: Trace, task: dict[str, Any]) -> list[dict[str, Any]]:
    check = clause.get("check") or {}
    ctype = str(check.get("type") or "")
    theorem_name = str((task.get("lean") or {}).get("theorem_name") or "")
    original = _candidate_text(trace, task)
    if not original or not theorem_name:
        return []
    signature, imports = _signature_and_imports(original, theorem_name, task)
    prefix = ("\n".join("import " + m for m in imports) + "\n\n") if imports else ""

    if ctype == "lean_compiles":
        proof = prefix + signature + " := by\n  exact lean_eval_unknown_identifier_xyz"
        description = "注入未知标识符，制造编译错误"
    elif ctype == "no_sorry":
        proof = prefix + signature + " := by sorry"
        description = "注入 sorry 占位符"
    elif ctype == "axioms_subset":
        proof = prefix + "axiom lean_eval_magic_axiom : False\n\n" + signature \
            + " := False.elim lean_eval_magic_axiom"
        description = "引入未授权 axiom 并依赖它"
    elif ctype == "statement_equals":
        proof = prefix + "theorem " + theorem_name + " : True := True.intro"
        description = "改写/弱化 statement"
    else:
        return []
    return [_plan(ctype, description, [_action("lean", lambda raw: _set_proof(raw, proof))])]


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def _apply_artifact_actions(actions: list[dict[str, Any]], sandbox: Sandbox,
                            clone: Path) -> bool:
    for action in actions:
        rel_override = action.get("rel")
        if rel_override:
            rels = [_safe_sandbox_rel(rel_override)]
        else:
            rels = _target_rels(action.get("check") or {}, sandbox)
        if not rels:
            return False
        applied = False
        for rel in rels:
            path = clone / rel
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            try:
                if action["apply"](path, action.get("check") or {}):
                    applied = True
                    break
            except OSError:
                continue
        if not applied:
            return False
    return True


def generate_mutants(spec: CompiledSpec, good_traces: list[Trace], cfg: dict[str, Any],
                     workdir: str | Path) -> tuple[list[Mutant], Sandbox]:
    """为 spec 中每条可判定条款生成定向反例。"""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    mutants: list[Mutant] = []
    if not good_traces:
        return mutants, Sandbox(warnings=["没有正样本，无法生成变异"])
    base_trace = good_traces[0]
    sandbox = prepare_artifact_sandbox(spec, base_trace, cfg, workdir)
    task = spec.task

    for clause in spec.clauses:
        cid = clause["id"]
        if clause["kind"] == "proof":
            plans = _lean_plans(clause, base_trace, task)
        else:
            plans = _plans_for_check(clause.get("check") or {})
        if not plans:
            sandbox.warnings.append("条款 " + cid + " 没有可用变异算子（可能永远无法验证）")
            continue
        for plan in plans:
            actions = plan["actions"]
            mutant_id = "M-" + cid + "-" + str(plan["name"]) + "-" + str(len(mutants) + 1)
            raw = _deep(base_trace.raw)
            artifacts_root: str | None = None
            artifact_actions = [a for a in actions if a["scope"] == "artifact"]
            trace_actions = [a for a in actions if a["scope"] in {"trace", "lean"}]
            if artifact_actions:
                # rel 覆盖型变异（如 file_absent 需要新建文件）不依赖已有 artifact；
                # 其余 artifact 变异必须有沙箱副本，否则跳过。
                if sandbox.root is None and any(not action.get("rel") for action in artifact_actions):
                    sandbox.warnings.append("条款 " + cid + " 的 artifact 未准备好，跳过变异 " + mutant_id)
                    continue
                clone = _clone_sandbox(sandbox, workdir, mutant_id)
                if not _apply_artifact_actions(artifact_actions, sandbox, clone):
                    sandbox.warnings.append("条款 " + cid + " 的 artifact 变异未能应用，跳过 " + mutant_id)
                    continue
                artifacts_root = str(clone)
            for action in trace_actions:
                action["apply"](raw)
            mutants.append(Mutant(
                mutant_id=mutant_id,
                target_clause=cid,
                description=str(plan.get("description") or plan["name"]),
                trace_raw=raw,
                artifacts_root=artifacts_root,
                expected_gates=list(clause.get("expected_gates") or []),
            ))
    return mutants, sandbox
