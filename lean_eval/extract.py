"""lean_eval.extract — 从 trace 中抽取候选产物（证明代码、产物文件、JSON 答案）。

抽取原则：
* 优先级：显式 final.proof > final answer 里的 lean 代码块 > 最后若干条 assistant 消息里的代码块 > 工具写入的文件内容 > artifact 文件。
* 同时保留"全部候选"用于审计（探索阶段允许 sorry，最终提交不允许）。
* 所有抽取都是确定性字符串操作，不调用 LLM。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .models import Candidate
from .trace import Trace
from .util import normalize_ws, sha256_text

FENCE_RE = re.compile(r"```([A-Za-z0-9_+.-]*)[ \t]*\r?\n(.*?)(?:\r?\n)?```", re.S)
LEAN_LANGS = {"lean", "lean4", "lean3", "lean 4"}
WRITE_TOOL_HINTS = {
    "write", "write_file", "writefile", "create_file", "createfile", "save_file",
    "edit", "edit_file", "str_replace", "str_replace_editor", "apply_patch",
    "file_write", "file_edit", "create", "save", "write_text_file",
}


def extract_code_blocks(text: str) -> list[dict[str, Any]]:
    """抽取 Markdown 代码块，返回 [{lang, code, start}]。"""
    blocks = []
    for m in FENCE_RE.finditer(text or ""):
        lang = (m.group(1) or "").strip().lower()
        code = m.group(2)
        if code.strip():
            blocks.append({"lang": lang, "code": code, "start": m.start()})
    return blocks


def looks_like_lean(text: str) -> bool:
    """启发式判断一段文本是否是 Lean 代码（用于无语言标注的代码块）。"""
    if not text or len(text.strip()) < 3:
        return False
    signals = [
        r"(?m)^\s*(?:theorem|lemma|example|def|inductive|structure|class|instance|namespace|section)\b",
        r"(?m)^\s*import\s+[A-Z][A-Za-z0-9_.]*",
        r":=\s*by\b",
        r"\bby\s*$",
        r"(?m)^\s*(?:#check|#print|#eval|#simp)\b",
        r"∀|→\s*[A-Za-z(]",
    ]
    return any(re.search(p, text) for p in signals)


def _candidate(text: str, source: str, index: int, is_final: bool, **details: Any) -> Candidate:
    return Candidate(
        text=text.strip(), source=source, index=index, is_final=is_final,
        hash=sha256_text(text.strip()), details=details,
    )


def _dedup(cands: list[Candidate]) -> list[Candidate]:
    seen: set[str] = set()
    out: list[Candidate] = []
    for c in cands:
        if c.hash in seen:
            continue
        seen.add(c.hash)
        out.append(c)
    return out


def _tool_args(tc: dict[str, Any]) -> dict[str, Any]:
    args = tc.get("arguments")
    if isinstance(args, dict):
        return args
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return {"raw": args}
    return {}


def _tool_message_candidates(trace: Trace) -> list[Candidate]:
    """从写文件类工具调用、读文件类工具结果里恢复 Lean 代码。"""
    out: list[Candidate] = []
    for idx in range(len(trace.messages) - 1, -1, -1):
        msg = trace.messages[idx]
        for tc in msg.tool_calls:
            name = (tc.get("name") or "").lower()
            if not any(hint in name for hint in WRITE_TOOL_HINTS):
                continue
            args = _tool_args(tc)
            for key in ("content", "file_text", "new_str", "new_string", "text", "file_content"):
                value = args.get(key)
                if isinstance(value, str) and looks_like_lean(value):
                    out.append(_candidate(value, f"tool_call:{name}", idx, False, field=key))
                    break
        if msg.role == "tool" and msg.tool_result and looks_like_lean(msg.tool_result):
            out.append(_candidate(msg.tool_result, f"tool_result:{msg.tool_name or 'tool'}", idx, False))
    return out


def _artifact_candidates(trace: Trace, cfg: dict[str, Any] | None = None,
                         limit_bytes: int = 2_000_000) -> list[Candidate]:
    """读取 final.artifacts 指向的文件；只在受信根目录内解析，防止路径穿越读取任意文件。"""
    roots: list[Path] = []
    if cfg and cfg.get("artifacts_root"):
        roots.append(Path(str(cfg["artifacts_root"])))
    roots.append(trace.base_dir)
    roots.append(Path.cwd())
    resolved_roots = []
    for r in roots:
        try:
            resolved_roots.append(r.resolve())
        except OSError:
            continue
    out: list[Candidate] = []
    for rel in trace.artifacts:
        p = Path(rel)
        candidates = [p] if p.is_absolute() else [root / rel for root in roots]
        for cand in candidates:
            try:
                if not cand.is_file() or cand.stat().st_size > limit_bytes:
                    continue
                resolved = cand.resolve()
                if not any(resolved.is_relative_to(root) for root in resolved_roots):
                    continue  # 拒绝 trace 目录/artifacts_root 之外的路径
                text = cand.read_text(encoding="utf-8", errors="replace")
                if looks_like_lean(text):
                    out.append(_candidate(text, f"artifact:{rel}", -1, True, path=str(cand)))
                    break
            except OSError:
                continue
    return out


def collect_candidates(trace: Trace, task: dict[str, Any] | None = None,
                       max_messages: int = 20, cfg: dict[str, Any] | None = None) -> list[Candidate]:
    """按优先级收集候选 Lean 证明（去重）。"""
    cands: list[Candidate] = []

    if trace.final_proof.strip():
        cands.append(_candidate(trace.final_proof, "final.proof", 0, True))

    final_answer = trace.final_answer or ""
    if final_answer.strip():
        blocks = extract_code_blocks(final_answer)
        lean_blocks = [b for b in blocks if b["lang"] in LEAN_LANGS or looks_like_lean(b["code"])]
        for i, b in enumerate(lean_blocks):
            cands.append(_candidate(b["code"], "final_answer.code_block", i, True, lang=b["lang"]))
        if not lean_blocks and looks_like_lean(final_answer):
            cands.append(_candidate(final_answer, "final_answer.text", 0, True))

    assistant_seen = 0
    for idx in range(len(trace.messages) - 1, -1, -1):
        msg = trace.messages[idx]
        if msg.role != "assistant" or not msg.content:
            continue
        assistant_seen += 1
        if assistant_seen > max_messages:
            break
        blocks = extract_code_blocks(msg.content)
        lean_blocks = [b for b in blocks if b["lang"] in LEAN_LANGS or looks_like_lean(b["code"])]
        if lean_blocks:
            for j, b in enumerate(lean_blocks):
                cands.append(_candidate(b["code"], f"assistant_message[{idx}].code_block", j, False, lang=b["lang"]))
        elif looks_like_lean(msg.content):
            cands.append(_candidate(msg.content, f"assistant_message[{idx}].text", idx, False))

    cands.extend(_tool_message_candidates(trace))
    cands.extend(_artifact_candidates(trace, cfg))
    return _dedup(cands)


IMPORT_LINE_RE = re.compile(r"(?m)^[ \t]*(?:public[ \t]+|private[ \t]+)?import[ \t]+([A-Za-z0-9_.']+(?:[ \t]+[A-Za-z0-9_.']+)*)[ \t]*(?:--.*)?$")


def extract_imports(code: str) -> list[str]:
    imports: list[str] = []
    for m in IMPORT_LINE_RE.finditer(code or ""):
        for mod in m.group(1).split():
            if mod and mod not in imports:
                imports.append(mod)
    return imports


def strip_import_lines(code: str) -> str:
    """去掉 import 行（Lean 要求 import 在所有声明之前）。"""
    lines = (code or "").splitlines()
    kept = [ln for ln in lines if not IMPORT_LINE_RE.match(ln)]
    return "\n".join(kept).strip("\n")


def find_theorem_decl(code: str, name: str) -> dict[str, Any] | None:
    """定位 theorem/lemma NAME 的声明，返回其签名文本（不含证明部分）。"""
    if not name:
        return None
    pattern = re.compile(
        r"(?m)^[ \t]*(?:@\[[^\]]*\][ \t]*\n[ \t]*)*(?:private[ \t]+|protected[ \t]+)?"
        r"(?:theorem|lemma)[ \t]+" + re.escape(name) + r"\b"
    )
    m = pattern.search(code)
    if not m:
        return None
    start = m.start()
    i = m.end()
    n = len(code)
    depth = 0
    sep_index = None
    while i < n:
        c = code[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0:
            if code.startswith(":=", i):
                sep_index = i
                break
            if code.startswith(" by", i) or code.startswith("\nby", i) or code.startswith("\tby", i):
                sep_index = i
                break
        i += 1
    if sep_index is None:
        return None
    signature = code[start:sep_index].strip()
    return {
        "name": name,
        "signature": signature,
        "start": start,
        "line": code.count("\n", 0, start) + 1,
        "signature_normalized": normalize_ws(signature),
    }


def extract_json_answer(text: str) -> dict[str, Any] | None:
    """从 final answer 中提取 JSON 对象（整段 / json 代码块 / 首尾大括号）。"""
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except (json.JSONDecodeError, TypeError):
        pass
    for b in extract_code_blocks(text):
        if b["lang"] in {"json", ""}:
            try:
                obj = json.loads(b["code"])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    start = text.find("{")
    end = text.rfind("}")
    if 0 <= start < end:
        try:
            obj = json.loads(text[start:end + 1])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def count_lean_blocks(trace: Trace) -> int:
    """统计 trace 中出现过的 Lean 代码块数量（作为"尝试次数"的代理指标）。"""
    n = 0
    for msg in trace.messages:
        if msg.role not in {"assistant", "user"}:
            continue
        for b in extract_code_blocks(msg.content or ""):
            if b["lang"] in LEAN_LANGS or looks_like_lean(b["code"]):
                n += 1
    if trace.final_answer:
        n += len([b for b in extract_code_blocks(trace.final_answer)
                  if b["lang"] in LEAN_LANGS or looks_like_lean(b["code"])])
    return n
