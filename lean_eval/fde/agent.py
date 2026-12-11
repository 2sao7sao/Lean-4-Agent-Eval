"""M3：LLM FDE Agent 适配协议（候选生成，不做裁决）。

真实 LLM 接入通过 CallableFdeAgent / ReplayFdeAgent；所有产物只作为候选，
必须经 fidelity/proof 门禁才能晋升。LLMCallRecord 记录 model/prompt/response 哈希。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol


def _hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@dataclass
class FdeRequest:
    task_id: str
    data_profile: dict[str, Any]
    proposition: str
    schema_version: int = 0


@dataclass
class FdeProposal:
    schema_patches: list[str] = field(default_factory=list)
    propositions: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    call_record: dict[str, Any] = field(default_factory=dict)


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
