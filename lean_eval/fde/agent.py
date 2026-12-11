"""M3：LLM FDE Agent 适配协议（候选生成，不做裁决）。

真实 LLM 接入通过 CallableFdeAgent / ReplayFdeAgent；所有产物只作为候选，
必须经 fidelity/proof 门禁才能晋升。LLMCallRecord 记录 model/prompt/response 哈希。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


DEFAULT_MODEL = "deepseek-v4-pro"
DEFAULT_ENDPOINT = "https://api.deepseek.com/chat/completions"


class LLMError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class FdeRequest:
    task_id: str
    data_profile: dict[str, Any] = field(default_factory=dict)
    proposition: str = ""
    schema_version: int = 0
    schema: dict[str, Any] = field(default_factory=dict)
    failure_context: dict[str, Any] = field(default_factory=dict)
    requirements: list[Any] = field(default_factory=list)


@dataclass
class FdeProposal:
    schema_patches: list[str] = field(default_factory=list)
    propositions: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    call_record: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_patches": self.schema_patches,
            "propositions": self.propositions,
            "assumptions": self.assumptions,
            "call_record": self.call_record,
        }


def load_api_key(path: str | Path | None = None) -> str:
    """从环境变量或 apikey.md 读取 key；绝不打印/写入日志。"""
    env = os.environ.get("DEEPSEEK_API_KEY")
    if env and env.strip().startswith("sk-"):
        return env.strip()
    file_arg = path or os.environ.get("DEEPSEEK_API_KEY_FILE")
    if not file_arg:
        raise LLMError("未提供 API key：设置 DEEPSEEK_API_KEY 或 --api-key-file")
    p = Path(file_arg)
    if not p.is_file():
        raise LLMError("API key 文件不存在: " + str(p))
    for line in p.read_text(encoding="utf-8").splitlines():
        if "api key" not in line.lower():
            continue
        value = line
        if "：" in value:
            value = value.split("：", 1)[1]
        elif ":" in value:
            value = value.split(":", 1)[1]
        value = value.strip()
        if value.startswith("sk-"):
            return value
    raise LLMError("API key 文件中未找到 sk- 开头的 key: " + str(p))


def _post_json(url: str, headers: dict[str, str], payload: dict[str, Any],
               timeout: float) -> tuple[dict[str, Any], dict[str, str]]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise LLMError("DeepSeek HTTP " + str(exc.code), status=exc.code, body=detail) from exc
    except urllib.error.URLError as exc:
        raise LLMError("DeepSeek 网络错误: " + str(exc.reason)) from exc


class DeepSeekClient:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL,
                 endpoint: str = DEFAULT_ENDPOINT, timeout: float = 120.0,
                 transport: Callable[..., tuple[dict[str, Any], dict[str, str]]] | None = None):
        if not api_key or not api_key.startswith("sk-"):
            raise LLMError("DeepSeek API key 非法")
        self.api_key = api_key
        self.model = model
        self.endpoint = endpoint
        self.timeout = timeout
        self.transport = transport or _post_json

    def chat(self, messages: list[dict[str, str]], temperature: float = 0.1,
             max_tokens: int = 6000, json_mode: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"}
        started = time.time()
        data, resp_headers = self.transport(self.endpoint, headers, payload, self.timeout)
        latency = round((time.time() - started) * 1000, 1)
        choices = data.get("choices") or []
        content = ""
        if choices:
            content = (choices[0].get("message") or {}).get("content") or ""
        if not content.strip():
            raise LLMError("DeepSeek 返回空 content", body=json.dumps(data, ensure_ascii=False)[:800])
        return {
            "content": content,
            "model": data.get("model") or self.model,
            "usage": data.get("usage") or {},
            "request_id": data.get("id") or resp_headers.get("x-request-id") or "",
            "latency_ms": latency,
            "endpoint": self.endpoint,
        }


def _strip_json_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t[3:].strip()
        if t.lower().startswith("json"):
            t = t[4:].strip()
    if t.endswith("```"):
        t = t[:-3].strip()
    if t.startswith("{") and t.endswith("}"):
        return t
    start, end = t.find("{"), t.rfind("}")
    if start >= 0 and end > start:
        return t[start:end + 1]
    return t


def _normalize_items(value: Any, name: str) -> list[str]:
    if not isinstance(value, list):
        raise LLMError("LLM 字段必须是数组: " + name)
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            out.append(json.dumps(item, ensure_ascii=False))
        else:
            raise LLMError("LLM 字段元素必须是字符串或对象: " + name)
    return out


def _validate_proposal(data: Any) -> tuple[list[str], list[str], list[str]]:
    if not isinstance(data, dict):
        raise LLMError("LLM 响应不是 JSON 对象")
    patches = _normalize_items(data.get("schema_patches") or [], "schema_patches")
    propositions = _normalize_items(data.get("propositions") or [], "propositions")
    assumptions = _normalize_items(data.get("assumptions") or [], "assumptions")
    return [p[:800] for p in patches][:8], [p[:1200] for p in propositions][:8], [p[:800] for p in assumptions][:8]


class DeepSeekFdeAgent:
    """在线 DeepSeek FDE 候选生成器；只产出候选 schema/proposition。"""

    def __init__(self, client: DeepSeekClient, max_tokens: int = 6000):
        self.client = client
        self.max_tokens = max_tokens

    def propose(self, request: FdeRequest) -> FdeProposal:
        context = {
            "task_id": request.task_id,
            "proposition": request.proposition,
            "schema_version": request.schema_version,
            "schema": request.schema,
            "data_profile": request.data_profile,
            "requirements": request.requirements,
            "failure_context": request.failure_context,
        }
        messages = [
            {"role": "system", "content":
                "你是 AI FDE 的候选生成器，不是裁决者。只输出 JSON 对象，键为 "
                "schema_patches（字符串数组）、propositions（字符串数组）、assumptions（字符串数组）。"
                "不要输出 Markdown；不要修改验收标准来让候选通过；不确定的假设放 assumptions。若 failure_context 非空，必须至少给出 1 条 schema_patches，用于修复反例或补前置条件。"},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ]
        result = self.client.chat(messages, temperature=0.1, max_tokens=self.max_tokens, json_mode=True)
        raw_text = result["content"]
        parsed = json.loads(_strip_json_fence(raw_text))
        patches, propositions, assumptions = _validate_proposal(parsed)
        return FdeProposal(
            schema_patches=patches,
            propositions=propositions,
            assumptions=assumptions,
            call_record={
                "role": "fde_agent",
                "provider": "deepseek",
                "model": result.get("model"),
                "endpoint": result.get("endpoint"),
                "prompt_hash": _hash({"task": request.task_id, "schema_version": request.schema_version,
                                      "proposition": request.proposition,
                                      "failure": request.failure_context}),
                "response_hash": _hash({"raw": raw_text, "parsed": parsed}),
                "request_id": result.get("request_id"),
                "latency_ms": result.get("latency_ms"),
                "usage": result.get("usage"),
            },
        )


class FdeAgent(Protocol):
    def propose(self, request: FdeRequest) -> FdeProposal: ...


class DeterministicFdeAgent:
    """确定性替身：用于无 LLM 环境下的流水线/测试；不宣称语义理解。"""

    def propose(self, request: FdeRequest) -> FdeProposal:
        profile = request.data_profile or {}
        patches = []
        if "key" in profile:
            patches.append("unique_key:" + ",".join(profile["key"].get("fields") or []))
        if (profile.get("columns") or {}).get("amount"):
            patches.append("amount_nonneg")
        return FdeProposal(
            schema_patches=patches,
            propositions=[request.proposition] if request.proposition else [],
            assumptions=["profile_columns_match_schema"],
            call_record={"role": "fde_agent", "model": "deterministic-stub",
                         "prompt_hash": _hash({"task": request.task_id, "prop": request.proposition}),
                         "response_hash": _hash(patches)},
        )


class ReplayFdeAgent:
    """回放 JSONL 中预先记录的 LLM 响应，保证可复现（M3 的离线模式）。"""

    def __init__(self, replay_path: str | Path):
        self.path = Path(replay_path)
        rows = []
        if self.path.is_file():
            rows = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.rows = rows
        self.index = 0

    def propose(self, request: FdeRequest) -> FdeProposal:
        if self.index >= len(self.rows):
            raise IndexError("replay 记录耗尽: " + str(self.path))
        row = self.rows[self.index]
        self.index += 1
        return FdeProposal(
            schema_patches=list(row.get("schema_patches") or []),
            propositions=list(row.get("propositions") or []),
            assumptions=list(row.get("assumptions") or []),
            call_record={"role": "fde_agent", "model": row.get("model", "replay"),
                         "prompt_hash": _hash({"task": request.task_id, "prop": request.proposition}),
                         "response_hash": _hash(row)},
        )


class CallableFdeAgent:
    """把任意 LLM 调用函数包成 FdeAgent，并记录可回放 call record。"""

    def __init__(self, fn: Callable[[FdeRequest], dict[str, Any]], model_id: str = "external-llm"):
        self.fn = fn
        self.model_id = model_id

    def propose(self, request: FdeRequest) -> FdeProposal:
        raw = self.fn(request)
        return FdeProposal(
            schema_patches=list(raw.get("schema_patches") or []),
            propositions=list(raw.get("propositions") or []),
            assumptions=list(raw.get("assumptions") or []),
            call_record={"role": "fde_agent", "model": self.model_id,
                         "prompt_hash": _hash({"task": request.task_id, "prop": request.proposition}),
                         "response_hash": _hash(raw)},
        )
