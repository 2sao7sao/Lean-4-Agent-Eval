"""lean_eval.trace — Trace 加载与归一化。

支持三类输入：
1. 标准 schema（本仓库 examples/traces 使用的格式）；
2. OpenAI/Anthropic 风格的 messages（自动识别 content blocks 与 tool_calls）；
3. 任意格式 + 字段映射（在 config.trace.field_map 里用点路径指定）。

设计原则：trace 是只读输入。归一化不修改原始数据，保留 raw 与 sha256，
供"证书"证明评估所依据的 trace 未被篡改。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .config import DEFAULT_CONFIG
from .util import canonical_json, dotget, read_json, read_jsonl, sha256_obj


ROLE_ALIASES = {
    "human": "user",
    "user": "user",
    "system": "system",
    "developer": "system",
    "ai": "assistant",
    "assistant": "assistant",
    "bot": "assistant",
    "tool": "tool",
    "function": "tool",
    "observation": "tool",
}


@dataclass
class Message:
    role: str
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_name: str | None = None
    tool_result: str | None = None
    raw: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "chars": len(self.content or ""),
            "tool_calls": [tc.get("name") for tc in self.tool_calls],
            "tool_name": self.tool_name,
            "tool_result_chars": len(self.tool_result or ""),
        }


@dataclass
class Trace:
    trace_id: str
    task_id: str
    raw: dict[str, Any]
    messages: list[Message]
    final_proof: str
    final_answer: str
    artifacts: list[str]
    usage: dict[str, Any]
    metadata: dict[str, Any]
    source_path: str | None
    base_dir: Path
    agent_name: str = ""
    agent_model: str = ""
    started_at: str = ""
    duration_sec: float = 0.0
    hash: str = ""

    def text_of(self, role: str) -> str:
        return "\n".join(m.content for m in self.messages if m.role == role and m.content)

    @property
    def steps(self) -> int:
        return int(self.usage.get("steps") or len(self.messages) or 0)

    @property
    def total_tokens(self) -> int:
        return int(self.usage.get("total_tokens") or 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "task_id": self.task_id,
            "agent": {"name": self.agent_name, "model": self.agent_model},
            "started_at": self.started_at,
            "duration_sec": self.duration_sec,
            "usage": self.usage,
            "artifacts": self.artifacts,
            "n_messages": len(self.messages),
            "hash": self.hash,
            "source_path": self.source_path,
        }


def _join_text_blocks(content: Any) -> tuple[str, list[dict], str | None]:
    """解析 content：字符串 / content blocks（OpenAI、Anthropic 风格）。"""
    if content is None:
        return "", [], None
    if isinstance(content, str):
        return content, [], None
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"], [], None
        content = [content]
    texts: list[str] = []
    tool_calls: list[dict] = []
    tool_result: str | None = None
    for block in content:
        if isinstance(block, str):
            texts.append(block)
            continue
        if not isinstance(block, dict):
            texts.append(str(block))
            continue
        btype = str(block.get("type") or "").lower()
        if btype in {"text", "input_text", "output_text"} or "text" in block:
            texts.append(str(block.get("text") or ""))
        elif btype in {"tool_use", "tool_call", "function_call"}:
            name = block.get("name") or (block.get("function") or {}).get("name") or ""
            args = block.get("input", block.get("arguments", block.get("function", {}).get("arguments")))
            tool_calls.append({"name": str(name), "arguments": args})
        elif btype in {"tool_result", "function_call_output"}:
            inner = block.get("content", block.get("output", ""))
            if isinstance(inner, list):
                inner = _join_text_blocks(inner)[0]
            tool_result = str(inner)
        else:
            if block.get("content"):
                texts.append(_join_text_blocks(block["content"])[0])
    return "\n".join(t for t in texts if t), tool_calls, tool_result


def _normalize_tool_call(tc: Any) -> dict[str, Any]:
    if not isinstance(tc, dict):
        return {"name": str(tc), "arguments": None}
    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
    name = tc.get("name") or fn.get("name") or tc.get("tool_name") or ""
    args = tc.get("arguments", tc.get("input", fn.get("arguments")))
    return {"name": str(name), "arguments": args}


def normalize_message(raw: Any) -> Message:
    if isinstance(raw, str):
        return Message(role="assistant", content=raw, raw={"role": "assistant", "content": raw})
    if not isinstance(raw, dict):
        return Message(role="assistant", content=str(raw), raw={"content": str(raw)})
    role = ROLE_ALIASES.get(str(raw.get("role") or "assistant").lower(), str(raw.get("role") or "assistant"))
    content, blocks_calls, blocks_result = _join_text_blocks(raw.get("content"))
    tool_calls = [_normalize_tool_call(tc) for tc in (raw.get("tool_calls") or [])]
    if raw.get("function_call"):
        tool_calls.append(_normalize_tool_call(raw["function_call"]))
    tool_calls.extend(blocks_calls)
    tool_name = raw.get("name") or raw.get("tool_name")
    tool_result = raw.get("tool_result") if isinstance(raw.get("tool_result"), str) else None
    if role == "tool":
        tool_result = tool_result or blocks_result or content
    return Message(
        role=role,
        content=content,
        tool_calls=tool_calls,
        tool_name=str(tool_name) if tool_name else None,
        tool_result=tool_result,
        raw=raw,
    )


def _normalize_usage(raw_usage: Any, messages: list[Message]) -> dict[str, Any]:
    usage: dict[str, Any] = dict(raw_usage) if isinstance(raw_usage, dict) else {}
    prompt = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
    completion = usage.get("completion_tokens") or usage.get("output_tokens") or 0
    total = usage.get("total_tokens") or (int(prompt) + int(completion))
    usage.setdefault("prompt_tokens", int(prompt))
    usage.setdefault("completion_tokens", int(completion))
    usage["total_tokens"] = int(total)
    usage.setdefault("steps", len(messages))
    return usage


def _normalize_artifacts(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw]
    out: list[str] = []
    if isinstance(raw, dict):
        raw = list(raw.values())
    for item in raw:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            for key in ("path", "file", "filepath", "name", "url"):
                if isinstance(item.get(key), str):
                    out.append(item[key])
                    break
    return out


def parse_trace(raw: dict[str, Any], mapping: dict[str, str] | None = None,
                source_path: str | None = None, base_dir: str | Path | None = None,
                fallback_id: str | None = None) -> Trace:
    """把任意原始 trace 转成归一化 Trace。"""
    merged_map = dict(DEFAULT_CONFIG["trace"]["field_map"])
    merged_map.update(mapping or {})
    def get(key: str) -> Any:
        return dotget(raw, merged_map.get(key, key))
    messages_raw = get("messages") or []
    messages = [normalize_message(m) for m in messages_raw] if isinstance(messages_raw, list) else []
    task_id = get("task_id") or dotget(raw, "metadata.task_id") or ""
    trace_id = get("trace_id") or dotget(raw, "metadata.trace_id") or fallback_id or ""
    if not task_id:
        raise ValueError(f"trace 缺少 task_id（{source_path or '内存对象'}）")
    if not trace_id:
        trace_id = f"{task_id}#{abs(hash(canonical_json(raw))) % 10**8:08d}"
    usage = _normalize_usage(get("usage"), messages)
    final_answer = get("final_answer") or ""
    final_proof = get("final_proof") or ""
    if isinstance(final_answer, (dict, list)):
        final_answer = json.dumps(final_answer, ensure_ascii=False)
    if isinstance(final_proof, (dict, list)):
        final_proof = json.dumps(final_proof, ensure_ascii=False)
    return Trace(
        trace_id=str(trace_id),
        task_id=str(task_id),
        raw=raw,
        messages=messages,
        final_proof=str(final_proof),
        final_answer=str(final_answer),
        artifacts=_normalize_artifacts(get("artifacts")),
        usage=usage,
        metadata=get("metadata") or {},
        source_path=source_path,
        base_dir=Path(base_dir) if base_dir else (Path(source_path).parent if source_path else Path(".")),
        agent_name=str(get("agent_name") or ""),
        agent_model=str(get("agent_model") or ""),
        started_at=str(get("started_at") or ""),
        duration_sec=float(get("duration_sec") or 0.0),
        hash=sha256_obj({"raw": raw}),
    )


def load_traces(paths: Iterable[str | Path], mapping: dict[str, str] | None = None,
                base_dir_override: str | Path | None = None) -> list[Trace]:
    """加载 trace 文件或目录。目录会递归读取 *.jsonl / *.json。"""
    traces: list[Trace] = []
    seen: set[str] = set()
    files: list[Path] = []
    for raw_path in paths:
        p = Path(raw_path)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.jsonl")))
            files.extend(sorted(p.rglob("*.json")))
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(f"trace 路径不存在: {p}")
    for f in files:
        base = Path(base_dir_override) if base_dir_override else f.parent
        if f.suffix == ".jsonl":
            rows = read_jsonl(f)
        else:
            obj = read_json(f)
            if isinstance(obj, list):
                rows = obj
            elif isinstance(obj, dict) and isinstance(obj.get("traces"), list):
                rows = obj["traces"]
            else:
                rows = [obj]
        for idx, row in enumerate(rows):
            tr = parse_trace(row, mapping=mapping, source_path=str(f), base_dir=base,
                             fallback_id=f"{f.stem}#{idx}" if len(rows) > 1 else f.stem)
            if tr.trace_id in seen:
                tr.trace_id = f"{tr.trace_id}#{idx}"
            seen.add(tr.trace_id)
            traces.append(tr)
    if not traces:
        raise ValueError(f"未加载到任何 trace（路径: {[str(p) for p in paths]}）")
    return traces


def normalize_trace_stats(trace: Trace) -> dict[str, Any]:
    """trace 结构统计（用于评分与报告）。"""
    tool_names: dict[str, int] = {}
    failed_tool_calls = 0
    for m in trace.messages:
        for tc in m.tool_calls:
            name = tc.get("name") or "unknown"
            tool_names[name] = tool_names.get(name, 0) + 1
        if m.role == "tool" and m.tool_result:
            low = m.tool_result.lower()
            if '"is_error": true' in low or '"is_error":true' in low or "exit code: 1" in low:
                failed_tool_calls += 1
    return {
        "n_messages": len(trace.messages),
        "n_user": sum(1 for m in trace.messages if m.role == "user"),
        "n_assistant": sum(1 for m in trace.messages if m.role == "assistant"),
        "n_tool_calls": sum(tool_names.values()),
        "tool_calls": tool_names,
        "failed_tool_calls": failed_tool_calls,
        "steps": trace.steps,
        "total_tokens": trace.total_tokens,
        "prompt_tokens": trace.usage.get("prompt_tokens", 0),
        "completion_tokens": trace.usage.get("completion_tokens", 0),
        "duration_sec": trace.duration_sec,
        "artifacts": trace.artifacts,
        "agent": {"name": trace.agent_name, "model": trace.agent_model},
        "trace_hash": trace.hash,
    }
