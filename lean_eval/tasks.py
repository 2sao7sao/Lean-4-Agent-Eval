"""lean_eval.tasks — 任务规格（"命题"）加载与校验。

一个 task 就是评估系统里的"命题"：
* kind=lean：lean.statement 是待证命题，lean.theorem_name 是被审计的定理名；
* kind=trace_rules：rules 是对 trace 的声明式验收条件（业务 skill 验收用）；
* 二者可以组合（同一个 task 既有 Lean 证明要求，也有产物/流程规则）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from .util import read_json, read_jsonl, truncate

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*$")


class TaskSpecError(ValueError):
    pass


def _iter_files(paths: Iterable[str | Path]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            files.extend(sorted(p.rglob("*.jsonl")))
            files.extend(sorted(p.rglob("*.json")))
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(f"task 路径不存在: {p}")
    return files


def load_tasks(paths: Iterable[str | Path]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for f in _iter_files(paths):
        if f.suffix == ".jsonl":
            rows = read_jsonl(f)
        else:
            obj = read_json(f)
            rows = obj if isinstance(obj, list) else (obj.get("tasks") if isinstance(obj, dict) else None)
        if not isinstance(rows, list):
            raise TaskSpecError(f"{f}: task 文件必须是 JSON 数组、JSONL 或包含 tasks 数组的对象")
        for row in rows:
            if not isinstance(row, dict):
                raise TaskSpecError(f"{f}: task 必须是 JSON 对象")
            tasks.append(normalize_task(row, source=str(f)))
    if not tasks:
        raise TaskSpecError(f"未加载到任何 task（{list(map(str, paths))}）")
    seen: dict[str, str] = {}
    for t in tasks:
        tid = t["task_id"]
        if tid in seen:
            raise TaskSpecError(f"task_id 重复: {tid}（{seen[tid]} 与 {t.get('source')}）")
        seen[tid] = str(t.get("source"))
    return tasks


def normalize_task(row: dict[str, Any], source: str | None = None) -> dict[str, Any]:
    task = dict(row)
    tid = task.get("task_id") or task.get("id")
    if not tid or not isinstance(tid, str):
        raise TaskSpecError(f"{source}: task 缺少字符串字段 task_id")
    task["task_id"] = tid
    task.setdefault("nl", task.get("description") or task.get("prompt") or "")
    task.setdefault("tags", [])
    if not isinstance(task["tags"], list):
        task["tags"] = [str(task["tags"])]
    lean = task.get("lean")
    if lean is not None and not isinstance(lean, dict):
        raise TaskSpecError(f"task {tid}: lean 字段必须是对象")
    lean = dict(lean or {})
    if lean.get("theorem_name") and not IDENT_RE.match(str(lean["theorem_name"])):
        raise TaskSpecError(f"task {tid}: lean.theorem_name 非法标识符: {lean['theorem_name']}")
    if lean.get("statement") and not isinstance(lean["statement"], str):
        raise TaskSpecError(f"task {tid}: lean.statement 必须是字符串")
    if lean:
        task["lean"] = lean
    rules = task.get("rules") or []
    if not isinstance(rules, list):
        raise TaskSpecError(f"task {tid}: rules 必须是数组")
    task["rules"] = rules
    if not task.get("kind"):
        if lean:
            task["kind"] = "lean"
        elif rules:
            task["kind"] = "trace_rules"
        else:
            task["kind"] = "generic"
    if task["kind"] not in {"lean", "trace_rules", "generic", "hybrid"}:
        raise TaskSpecError(f"task {tid}: 未知 kind: {task['kind']}（可选 lean/trace_rules/generic/hybrid）")
    if source:
        task["source"] = source
    return task


def task_summary(task: dict[str, Any]) -> dict[str, Any]:
    lean = task.get("lean") or {}
    return {
        "task_id": task["task_id"],
        "kind": task.get("kind"),
        "nl": truncate(str(task.get("nl") or ""), 200),
        "tags": task.get("tags") or [],
        "theorem_name": lean.get("theorem_name"),
        "statement": truncate(str(lean.get("statement") or ""), 500),
        "n_rules": len(task.get("rules") or []),
        "source": task.get("source"),
    }
