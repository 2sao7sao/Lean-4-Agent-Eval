"""lean_eval.util — 基础工具：JSON/JSONL 读写、哈希、文本归一化、Lean 注释剥离。

本模块是整个评估器的"最小可信基"的一部分：只依赖 Python 标准库，
所有判断都是确定性的、可复现的。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# 时间 / 路径 / 文件读写
# ---------------------------------------------------------------------------

def now_iso() -> str:
    """本地时区的 ISO 时间戳。"""
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def ensure_dir(path: str | os.PathLike) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_text(path: str | os.PathLike) -> str:
    return Path(path).read_text(encoding="utf-8")


def read_json(path: str | os.PathLike) -> Any:
    return json.loads(read_text(path))


def read_jsonl(path: str | os.PathLike) -> list[dict]:
    """读取 JSONL，忽略空行与 # 开头的注释行。"""
    rows: list[dict] = []
    for lineno, line in enumerate(read_text(path).splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: 非法 JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"{path}:{lineno}: 每行必须是 JSON 对象，实际为 {type(obj).__name__}")
        rows.append(obj)
    return rows


def write_text(path: str | os.PathLike, text: str) -> Path:
    p = Path(path)
    ensure_dir(p.parent)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return p


def write_json(path: str | os.PathLike, obj: Any, indent: int = 2) -> Path:
    return write_text(path, json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=False) + "\n")


# ---------------------------------------------------------------------------
# 哈希 / 序列化：用于"证书"与不可变输入审计
# ---------------------------------------------------------------------------

def canonical_json(obj: Any) -> str:
    """稳定序列化：key 排序、无多余空白，保证同样输入得到同样哈希。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_obj(obj: Any) -> str:
    return sha256_text(canonical_json(obj))


def sha256_file(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# 文本处理
# ---------------------------------------------------------------------------

def dotget(obj: Any, path: str | None, default: Any = None) -> Any:
    """按 'a.b.c' 取值；对 list 也支持数字下标。"""
    if not path:
        return default
    cur = obj
    for part in str(path).split("."):
        if cur is None:
            return default
        if isinstance(cur, dict):
            if part not in cur:
                return default
            cur = cur[part]
        elif isinstance(cur, (list, tuple)):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return default
        else:
            return default
    return cur


def normalize_ws(text: str) -> str:
    """归一化空白：换行/连续空白折叠为单个空格，便于比较 Lean 声明。"""
    return re.sub(r"\s+", " ", text or "").strip()


def truncate(text: str, limit: int = 600) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [已截断，共 {len(text)} 字符]"


def strip_lean_comments(code: str) -> str:
    """移除 Lean 注释（-- 行注释、/- -/ 可嵌套块注释），保留字符串字面量。

    注释替换为空格、保留换行，因此行列号与原文一致，便于报告定位。
    字符串字面量保留原样（判断作弊关键词时不应把字符串内容误判为代码）。
    """
    out: list[str] = []
    i = 0
    n = len(code)
    depth = 0
    in_str = False
    while i < n:
        c = code[i]
        nxt = code[i + 1] if i + 1 < n else ""
        if depth > 0:
            if c == "/" and nxt == "-":
                depth += 1
                out.append("  ")
                i += 2
                continue
            if c == "-" and nxt == "/":
                depth -= 1
                out.append("  ")
                i += 2
                continue
            out.append("\n" if c == "\n" else " ")
            i += 1
            continue
        if in_str:
            if c == "\\" and i + 1 < n:
                out.append("  ")
                i += 2
                continue
            if c == '"':
                in_str = False
            out.append(" " if c != "\n" else "\n")
            i += 1
            continue
        if c == "'" and (i == 0 or not (code[i - 1].isalnum() or code[i - 1] in "_'")):
            # Lean 字符字面量：'a'、'\n'、'"' 等；避免被误判为字符串开头而吞掉后续代码
            m = re.match(r"'(?:\\.|[^'\\\n])'", code[i:])
            if m:
                out.extend(" " * len(m.group(0)))
                i += len(m.group(0))
                continue
        if c == '"':
            in_str = True
            out.append(" ")
            i += 1
            continue
        if c == "-" and nxt == "-":
            while i < n and code[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if c == "/" and nxt == "-":
            depth = 1
            out.append("  ")
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def word_re(word: str) -> re.Pattern:
    """匹配独立标识符，避免 sorry 命中 sorryAx 之外的东西（如 'sorry' 字符串）。"""
    return re.compile(r"(?<![A-Za-z0-9_'])" + re.escape(word) + r"(?![A-Za-z0-9_'])")


def line_of(code: str, index: int) -> int:
    return code.count("\n", 0, index) + 1


def classify_error(message: str) -> str:
    """把 Lean / 检查器的错误信息归类，供报告统计与修复建议使用。"""
    m = (message or "").lower()
    if "timeout" in m or "timed out" in m:
        return "timeout"
    if "declaration uses 'sorry'" in m or "sorryax" in m or "declaration uses sorry" in m:
        return "sorry"
    if "depends on axioms" in m:
        return "axiom"
    if "unknown identifier" in m or "unknown constant" in m or "unknown namespace" in m or "invalid field" in m:
        return "unknown_identifier"
    if "unexpected" in m or "syntax error" in m or "expected" in m and "token" in m:
        return "syntax"
    if "type mismatch" in m or "application type mismatch" in m or "failed to synthesize" in m:
        return "type_mismatch"
    if "unsolved goals" in m or "tactic" in m or "no goals" in m or "unknown tactic" in m:
        return "tactic"
    if "maximum recursion depth" in m or "heartbeats" in m or "maximum heartbeats" in m:
        return "resource"
    if "import" in m:
        return "import"
    return "other"


def tail_lines(text: str, n: int = 12) -> str:
    lines = (text or "").rstrip().splitlines()
    return "\n".join(lines[-n:])


ERROR_KIND_LABELS_ZH = {
    "timeout": "超时",
    "sorry": "sorry 占位",
    "axiom": "公理依赖",
    "unknown_identifier": "未知标识符",
    "syntax": "语法错误",
    "type_mismatch": "类型不匹配",
    "tactic": "tactic 失败/未完成目标",
    "resource": "资源超限",
    "import": "import 问题",
    "other": "其他",
}
