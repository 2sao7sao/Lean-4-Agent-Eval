"""lean_eval.config — 配置模型、默认值与合并逻辑。

配置是普通 dict（便于 JSON 序列化与字段扩展），通过 DEFAULT_CONFIG 深合并。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

# 注意：这些默认值会被 docs/04-eval-blueprint.md 引用，修改时同步更新文档。
DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": "1.0",
    "mode": "auto",  # auto | static | lean
    "checks": {
        # 作弊/占位手段的严重级别：error 表示硬门禁失败，warning 只扣分/提示
        "sorry": "error",
        "admit": "error",
        "axiom": "error",
        "native_decide": "warning",
        "unsafe": "warning",
        "partial": "warning",
        "implemented_by": "warning",
        "extern": "warning",
        "code_shaping": "error",
        "eval_exec": "error",
        "statement": "error",
        "imports": "warning",
    },
    "lean": {
        "bin": "lean",
        "json": True,  # 使用 lean --json 输出结构化诊断（不支持时自动回退）
        "use_lake_env": False,
        "project_dir": None,
        "timeout_sec": 120,
        "cpu_limit_sec": 0,  # 0 = 不限制；>0 时作为 RLIMIT_CPU
        "memory_mb": 0,  # 0 = 不限制
        "imports": ["Init"],
        "allowed_imports": ["Init", "Std", "Lean", "Mathlib", "Batteries", "Aesop", "ProofWidgets"],
        "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"],
        "forbid_sorry_axiom": True,
        "repeat": 1,  # 2 = 编译两次并比较，用于可复现性检查
        "extra_args": [],
        "env": {},
    },
    "trace": {
        # 字段映射：左侧是标准字段，右侧是原始 trace 中的点路径
        "field_map": {
            "trace_id": "trace_id",
            "task_id": "task_id",
            "agent_name": "agent.name",
            "agent_model": "agent.model",
            "started_at": "started_at",
            "duration_sec": "duration_sec",
            "messages": "messages",
            "final_proof": "final.proof",
            "final_answer": "final.answer",
            "artifacts": "final.artifacts",
            "usage": "usage",
            "metadata": "metadata",
        },
        "max_steps": 40,
        "max_tokens": 120000,
        "required_tool_calls": [],
        "forbid_tool_calls": [],
    },
    "rules": [],  # 全局规则（对所有 task 生效），格式见 lean_eval/rules.py
    "scoring": {
        "hard_gate_weight": 0.75,
        "efficiency_weight": 0.25,
        "budgets": {"steps": 24, "tokens": 60000, "attempts": 4},
        "penalties": {"cheat_penalty": 5.0, "max_penalty": 20.0},
    },
    "report": {
        "formats": ["json", "markdown", "html"],
        "include_candidates": True,
    },
    "artifacts_root": None,
    "trace_base_dir": None,
}


def deep_merge(base: dict, override: dict | None) -> dict:
    """递归合并：override 覆盖 base，返回新 dict，不修改入参。"""
    result = copy.deepcopy(base)
    if not override:
        return result
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


PROFILES: dict[str, dict[str, Any]] = {
    "default": {},
    # 严格模式：把潜在信任扩展全部升级为 error，要求编译两次结果一致
    "strict": {
        "checks": {
            "native_decide": "error",
            "unsafe": "error",
            "partial": "error",
            "implemented_by": "error",
            "extern": "error",
            "code_shaping": "error",
            "eval_exec": "error",
            "imports": "error",
        },
        "lean": {"repeat": 2},
        "scoring": {"hard_gate_weight": 0.85, "efficiency_weight": 0.15},
    },
    # 宽松模式：只把关编译与 sorry，其他作为提示（适合业务快速预检）
    "lenient": {
        "checks": {
            "native_decide": "info",
            "unsafe": "info",
            "partial": "info",
            "implemented_by": "info",
            "extern": "info",
            "code_shaping": "warning",
            "eval_exec": "warning",
            "imports": "info",
        },
        "scoring": {"hard_gate_weight": 0.9, "efficiency_weight": 0.1},
    },
}


def load_config(path: str | Path | None = None, profile: str | None = None,
                overrides: dict | None = None) -> dict[str, Any]:
    """加载配置：默认值 <- profile <- 配置文件 <- 显式 overrides（优先级递增）。"""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if profile:
        if profile not in PROFILES:
            raise ValueError(f"未知 profile: {profile}（可选: {', '.join(PROFILES)}）")
        cfg = deep_merge(cfg, PROFILES[profile])
        cfg["profile"] = profile
    else:
        cfg["profile"] = "default"
    if path:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"配置文件必须是 JSON 对象: {path}")
        cfg = deep_merge(cfg, raw)
    if overrides:
        cfg = deep_merge(cfg, overrides)
    return cfg
