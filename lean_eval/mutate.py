"""lean_eval.mutate — spec 变异测试：为每条条款生成"本该被拒绝"的反例。

为什么需要它：
    评估器判定坏 trace = 通过，是评估系统最严重的 bug；而"条款写了但检查器没生效"
    只有用反例才能发现。本模块针对每条可判定条款生成定向变异（删产物/改 JSON/改答案/
    超预算/注入 sorry/改 statement/加 axiom 等），再由 formalize 跑检查器确认被拒绝。

设计原则：
* 变异必须是"最小、定向"的：只破坏目标条款，尽量不影响其他条款，便于归因；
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
from .util import read_json, sha256_obj, write_json

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


@dataclass
class Mutant:
    mutant_id: str
    target_clause: str
    description: str
    trace_raw: dict[str, Any]
    artifacts_root: str | None = None
    expected_gates: list[str] = field(default_factory=list)
    mutated_expectation: str = "reject"  # reject | accept (not 用于 not 组合子)


@dataclass
class Sandbox:
    root: Path | None = None
    rel_map: dict[str, str] = field(default_factory=dict)  # 绝对路径 -> 沙箱内相对路径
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
    # 同步清空 assistant 消息里的答案，避免抽取/回退逻辑恢复到旧答案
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
    """把规则引用到的 artifact 复制到临时沙箱，并建立"绝对路径 -> 相对路径"映射。"""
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
    """把 check 里的 path/pattern 映射成沙箱内的相对路径。"""
    rels: list[str] = []
    for key in ("path", "pattern"):
        value = check.get(key)
        if isinstance(value, str) and value in sandbox.pattern_map:
            rels.extend(sandbox.pattern_map[value])
    for value in check.get("patterns") or []:
        if isinstance(value, str) and value in sandbox.pattern_map:
            rels.extend(sandbox.pattern_map[value])
    return list(dict.fromkeys(rels))


# ---------------------------------------------------------------------------
# 变异算子
# ---------------------------------------------------------------------------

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


def _mutate_json_file(path: Path, mutator: Callable[[Any], Any]) -> bool:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    obj = mutator(obj)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return True


def _remove_first(obj: Any, keys: list[str]) -> Any:
    if isinstance(obj, dict):
        for key in keys:
            if key in obj:
                obj.pop(key)
                return obj
        if obj:
            obj.pop(next(iter(obj)))
    return obj


def _mutants_for_check(clause: dict[str, Any]) -> list[dict[str, Any]]:
    """返回该条款的变异算子列表：[{name, description, scope, apply}]。

    scope=artifact 的算子会拿到沙箱文件路径；scope=trace 的算子只改 trace。
    """
    check = clause.get("check") or {}
    ctype = str(check.get("type") or "")

    def art(description: str, fn: Callable[[Path, dict[str, Any]], bool]) -> dict[str, Any]:
        return {"name": "artifact", "description": description, "scope": "artifact", "apply": fn}

    if ctype == "file_exists":
        def _delete(path: Path, _check: dict[str, Any]) -> bool:
            path.unlink(missing_ok=True)
            return True
        return [art("删除必需产物文件", _delete)]
    if ctype == "artifact_json_keys":
        def _drop_key(path: Path, check: dict[str, Any]) -> bool:
            return _mutate_json_file(path, lambda obj: _remove_first(obj, list(check.get("keys") or [])))
        return [art("删除 JSON 必需字段", _drop_key)]
    if ctype == "json_schema":
        def _break_schema(path: Path, check: dict[str, Any]) -> bool:
            schema = check.get("schema") or {}
            required = schema.get("required") if isinstance(schema, dict) else None
            if isinstance(required, list) and required:
                return _mutate_json_file(path, lambda obj: _remove_first(obj, list(required)))
            if isinstance(schema, dict) and isinstance(schema.get("properties"), dict) and schema["properties"]:
                first_key = next(iter(schema["properties"]))
                bad_value = {"object": "not-an-object", "array": "not-an-array", "string": 123,
                             "number": "not-a-number", "integer": "not-an-integer",
                             "boolean": "not-a-boolean"}.get(
                    str((schema["properties"][first_key] or {}).get("type")), None)
                return _mutate_json_file(path, lambda obj: _set_key(obj, first_key, bad_value))
            return _mutate_json_file(path, lambda obj: None)
        return [art("破坏 JSON Schema 约束", _break_schema)]
    if ctype in {"file_contains", "file_size_between"}:
        def _empty(path: Path, _check: dict[str, Any]) -> bool:
            path.write_text("", encoding="utf-8")
            return True
        return [art("清空文件内容", _empty)]
    if ctype == "artifact_count":
        def _delete_one(path: Path, _check: dict[str, Any]) -> bool:
            path.unlink(missing_ok=True)
            return True
        return [art("删除一个计数内的产物", _delete_one)]
    if ctype == "artifacts_required":
        def _delete_required(path: Path, _check: dict[str, Any]) -> bool:
            path.unlink(missing_ok=True)
            return True
        return [art("删除必需产物", _delete_required)]
    if ctype == "artifact_ext":
        return [{"name": "trace", "description": "把产物扩展名改成不满足要求",
                 "scope": "trace", "apply": _mutate_artifact_ext(check)}]
    if ctype == "final_answer_contains":
        pattern = str(check.get("pattern") or "")
        return [{"name": "trace", "description": "最终答案删除必需内容", "scope": "trace",
                 "apply": lambda raw: _answer(raw, _safe_answer_pattern(pattern, False))}]
    if ctype == "final_answer_regex":
        pattern = str(check.get("pattern") or "")
        return [{"name": "trace", "description": "最终答案不匹配正则", "scope": "trace",
                 "apply": lambda raw: _answer(raw, _safe_answer_pattern(pattern, True))}]
    if ctype == "final_valid_json":
        def _bad_json(raw: dict[str, Any]) -> None:
            _answer(raw, "这不是 JSON：没有 required keys")
            final = _final(raw)
            final.pop("proof", None)
        return [{"name": "trace", "description": "最终答案不是合法 JSON", "scope": "trace", "apply": _bad_json}]
    if ctype == "max_steps":
        def _steps(raw: dict[str, Any]) -> None:
            usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
            usage["steps"] = int(check.get("value") or 0) + 2
            raw["usage"] = usage
        return [{"name": "trace", "description": "步数超过上限", "scope": "trace", "apply": _steps}]
    if ctype == "max_tokens":
        def _tokens(raw: dict[str, Any]) -> None:
            usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
            usage["total_tokens"] = int(check.get("value") or 0) + 1
            raw["usage"] = usage
        return [{"name": "trace", "description": "Token 超过上限", "scope": "trace", "apply": _tokens}]
    if ctype == "max_duration_sec":
        def _duration(raw: dict[str, Any]) -> None:
            raw["duration_sec"] = float(check.get("value") or 0) + 1.0
        return [{"name": "trace", "description": "耗时超过上限", "scope": "trace", "apply": _duration}]
    if ctype == "required_tools":
        names = set(check.get("names") or [])
        def _drop_tools(raw: dict[str, Any]) -> None:
            for msg in raw.get("messages") or []:
                if isinstance(msg, dict) and msg.get("tool_calls"):
                    msg["tool_calls"] = [tc for tc in msg["tool_calls"]
                                         if str((tc or {}).get("name") or "") not in names]
        return [{"name": "trace", "description": "删除必需工具调用", "scope": "trace", "apply": _drop_tools}]
    if ctype == "forbidden_tools":
        name = (check.get("names") or ["delete_file"])[0]
        def _add_forbidden(raw: dict[str, Any]) -> None:
            _add_message(raw, {"role": "assistant", "content": "",
                               "tool_calls": [{"name": name, "arguments": {}}]})
        return [{"name": "trace", "description": "调用禁止工具 " + str(name), "scope": "trace", "apply": _add_forbidden}]
    if ctype == "no_error_tool_calls":
        def _add_error(raw: dict[str, Any]) -> None:
            _add_message(raw, {"role": "tool", "name": "shell", "tool_result":
                               json.dumps({"is_error": True, "message": "mutant tool failure"})})
        return [{"name": "trace", "description": "制造一次工具调用失败", "scope": "trace", "apply": _add_error}]
    if ctype == "trace_metadata_equals":
        def _meta(raw: dict[str, Any]) -> None:
            path = str(check.get("path") or "")
            parts = path.split(".")
            cur = raw
            for part in parts[:-1]:
                if isinstance(cur, dict) and isinstance(cur.get(part), dict):
                    cur = cur[part]
                else:
                    return
            if isinstance(cur, dict):
                cur[parts[-1]] = "__mutated__"
        return [{"name": "trace", "description": "修改 trace metadata", "scope": "trace", "apply": _meta}]
    if ctype in {"all_of", "any_of"}:
        children = check.get("rules") or []
        chosen = None
        for child in children:
            muts = _mutants_for_check({"check": child})
            if muts:
                chosen = muts[0]
                break
        return [chosen] if chosen is not None else []
    if ctype == "not":
        # not 的定向变异需要"让子命题通过"的反向变异；v1 不生成，
        # 由 formalize 标记为未覆盖（error 条款会因此 invalid），避免用错误的变异假装覆盖。
        return []
    return []


def _set_key(obj: Any, key: str, value: Any) -> Any:
    if isinstance(obj, dict):
        obj[key] = value
    return obj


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


def _lean_mutants(clause: dict[str, Any], trace: Trace, task: dict[str, Any]) -> list[dict[str, Any]]:
    check = clause.get("check") or {}
    ctype = str(check.get("type") or "")
    theorem_name = str((task.get("lean") or {}).get("theorem_name") or "")
    original = _candidate_text(trace, task)
    if not original or not theorem_name:
        return []
    signature, imports = _signature_and_imports(original, theorem_name, task)
    prefix = ("\n".join("import " + m for m in imports) + "\n\n") if imports else ""

    mutations: dict[str, tuple[str, str]] = {
        "lean_compiles": ("compile_error", "注入未知标识符，制造编译错误"),
        "no_sorry": ("inject_sorry", "注入 sorry 占位符"),
        "axioms_subset": ("add_axiom", "引入未授权 axiom 并依赖它"),
        "statement_equals": ("tamper_statement", "改写/弱化 statement"),
    }
    if ctype not in mutations:
        return []
    name, description = mutations[ctype]
    if name == "compile_error":
        proof = prefix + signature + " := by\n  exact lean_eval_unknown_identifier_xyz"
    elif name == "inject_sorry":
        proof = prefix + signature + " := by sorry"
    elif name == "add_axiom":
        proof = prefix + "axiom lean_eval_magic_axiom : False\n\n" + signature + " := False.elim lean_eval_magic_axiom"
    else:
        proof = prefix + "theorem " + theorem_name + " : True := True.intro"
    return [{"name": "trace", "description": description, "scope": "lean", "apply": lambda raw: _set_proof(raw, proof),
             "expected_gates": list(clause.get("expected_gates") or [])}]


def _set_proof(raw: dict[str, Any], proof: str) -> None:
    final = _final(raw)
    final["proof"] = proof
    # 清空 assistant 消息里的代码块，避免抽取到旧证明（final.proof 优先级最高，这里是双保险）
    for msg in raw.get("messages") or []:
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            msg["content"] = "已提交证明。"


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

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
    task_clauses = {c["id"]: c for c in spec.clauses}

    for clause in spec.clauses:
        cid = clause["id"]
        check = clause.get("check") or {}
        if clause["kind"] == "proof":
            raw_muts = _lean_mutants(clause, base_trace, task)
        else:
            raw_muts = _mutants_for_check({"check": check})
        for mut in raw_muts:
            mutant_id = "M-" + cid + "-" + str(mut["name"])
            raw = _deep(base_trace.raw)
            artifacts_root: str | None = None
            if mut["scope"] == "artifact":
                rels = _target_rels(check, sandbox)
                if not rels:
                    sandbox.warnings.append("条款 " + cid + " 的 artifact 未找到，跳过变异 " + mutant_id)
                    continue
                clone = _clone_sandbox(sandbox, workdir, mutant_id)
                mutated = False
                for rel in rels:
                    path = clone / rel
                    if not path.exists():
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text("", encoding="utf-8")
                    if mut["apply"](path, check):
                        mutated = True
                        break
                if not mutated:
                    sandbox.warnings.append("条款 " + cid + " 的变异未能应用，跳过 " + mutant_id)
                    continue
                artifacts_root = str(clone)
            else:
                mut["apply"](raw)
                artifacts_root = str(sandbox.root) if sandbox.root is not None else None
            mutants.append(Mutant(
                mutant_id=mutant_id,
                target_clause=cid,
                description=str(mut.get("description") or mut["name"]),
                trace_raw=raw,
                artifacts_root=artifacts_root,
                expected_gates=list(mut.get("expected_gates") or clause.get("expected_gates") or []),
            ))
    return mutants, sandbox
