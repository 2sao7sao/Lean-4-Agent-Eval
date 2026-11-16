"""lean_eval.rules — 声明式 trace 规则引擎（「类 Lean」的轻量命题层）。

业务团队可以不改代码，只写 JSON 规则就完成验收：
  {"id": "art.video", "type": "file_exists", "path": "out/*.mp4", "severity": "error"}

规则是确定性的（glob/正则/统计），不调用 LLM，方便写进 CI 与合同验收。
每条规则只产生一个 Check；severity=error 的规则是硬门禁。
"""
from __future__ import annotations

import fnmatch
import glob as globlib
import json
from pathlib import Path
from typing import Any

from .extract import extract_json_answer
from .models import Check
from .trace import Trace
from .util import dotget, truncate

DEFAULT_SEVERITY = "error"


def _resolve(path_pattern: str, trace: Trace, cfg: dict[str, Any]) -> list[Path]:
    """在多个可能的根目录下解析规则里写的路径，返回 glob 结果。"""
    roots: list[Path] = []
    artifacts_root = (cfg.get("artifacts_root") or "")
    if artifacts_root:
        roots.append(Path(artifacts_root))
    roots.append(trace.base_dir)
    roots.append(Path.cwd())
    if Path(path_pattern).is_absolute():
        return sorted(Path().glob(path_pattern)) if False else _safe_glob(Path(path_pattern).as_posix())
    found: list[Path] = []
    for root in roots:
        pattern = (root / path_pattern).as_posix()
        found.extend(_safe_glob(pattern))
    # 去重
    seen: set[str] = set()
    out: list[Path] = []
    for p in sorted(found):
        key = str(p.resolve())
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _safe_glob(pattern: str) -> list[Path]:
    try:
        return [Path(p) for p in globlib.glob(pattern, recursive=True)]
    except (OSError, ValueError):
        return []


def _check(rule: dict[str, Any], idx: int, passed: bool, message: str,
           details: dict[str, Any] | None = None) -> Check:
    rid = str(rule.get("id") or ("rule." + str(rule.get("type") or "unknown") + "." + str(idx)))
    return Check(
        check_id=rid if rid.startswith("rule.") else "rule." + rid,
        kind="rule",
        severity=str(rule.get("severity") or DEFAULT_SEVERITY),
        passed=passed,
        message=message,
        details=details or {},
    )


def _fail_message(rule: dict[str, Any], default: str) -> str:
    return str(rule.get("message") or default)


def _final_text(trace: Trace) -> str:
    if trace.final_answer.strip():
        return trace.final_answer
    return trace.text_of("assistant")


def _tool_names(trace: Trace) -> list[str]:
    return [str(tc.get("name") or "") for m in trace.messages for tc in m.tool_calls]


def run_rules(rules: list[dict[str, Any]], trace: Trace, task: dict[str, Any],
              cfg: dict[str, Any]) -> list[Check]:
    """执行一批规则。未知规则类型会产生 error，防止"安静跳过"。"""
    checks: list[Check] = []
    for idx, rule in enumerate(rules or []):
        if not isinstance(rule, dict):
            checks.append(_check({"id": "invalid"}, idx, False, "规则必须是 JSON 对象", {"rule": rule}))
            continue
        rtype = str(rule.get("type") or "")
        try:
            checks.append(_dispatch(rtype, rule, idx, trace, task, cfg))
        except Exception as exc:  # 规则写错时也要显式失败，不能静默通过
            checks.append(_check(rule, idx, False, "规则执行异常: " + str(exc), {"type": rtype}))
    return checks


def _dispatch(rtype: str, rule: dict[str, Any], idx: int, trace: Trace,
              task: dict[str, Any], cfg: dict[str, Any]) -> Check:
    final = _final_text(trace)

    if rtype == "file_exists":
        pattern = str(rule.get("path") or "")
        hits = _resolve(pattern, trace, cfg)
        return _check(rule, idx, bool(hits), _fail_message(rule, "缺少产物文件: " + pattern),
                      {"pattern": pattern, "matches": [str(p) for p in hits[:10]]})

    if rtype == "file_absent":
        pattern = str(rule.get("path") or "")
        hits = _resolve(pattern, trace, cfg)
        return _check(rule, idx, not hits, _fail_message(rule, "不应出现文件: " + pattern),
                      {"pattern": pattern, "matches": [str(p) for p in hits[:10]]})

    if rtype == "artifacts_required":
        patterns = rule.get("patterns") or []
        missing = [p for p in patterns if not _resolve(str(p), trace, cfg)]
        return _check(rule, idx, not missing, _fail_message(rule, "缺少必需产物: " + ", ".join(map(str, missing))),
                      {"missing": missing})

    if rtype == "artifact_ext":
        exts = {str(e).lower() for e in (rule.get("exts") or [])}
        found = [a for a in trace.artifacts if any(a.lower().endswith(e) for e in exts)]
        return _check(rule, idx, bool(found), _fail_message(rule, "产物中没有扩展名 " + ", ".join(sorted(exts))),
                      {"artifacts": trace.artifacts})

    if rtype in {"final_answer_contains", "answer_contains"}:
        needle = str(rule.get("pattern") or rule.get("text") or "")
        ok = needle in final
        return _check(rule, idx, ok, _fail_message(rule, "最终答案缺少必需内容: " + truncate(needle, 80)),
                      {"pattern": needle, "answer_length": len(final)})

    if rtype == "final_answer_regex":
        pattern = str(rule.get("pattern") or "")
        import re
        ok = bool(re.search(pattern, final))
        return _check(rule, idx, ok, _fail_message(rule, "最终答案不匹配正则: " + pattern),
                      {"pattern": pattern})

    if rtype == "final_valid_json":
        obj = extract_json_answer(final)
        required = rule.get("required_keys") or []
        missing = [k for k in required if dotget(obj, k) is None]
        ok = obj is not None and not missing
        msg = "最终答案不是合法 JSON" if obj is None else "JSON 缺少字段: " + ", ".join(missing)
        return _check(rule, idx, ok, _fail_message(rule, msg),
                      {"parsed": obj is not None, "missing_keys": missing})

    if rtype == "artifact_json_keys":
        path = str(rule.get("path") or "")
        hits = _resolve(path, trace, cfg)
        if not hits:
            return _check(rule, idx, False, _fail_message(rule, "找不到 artifact: " + path), {"path": path})
        try:
            obj = json.loads(Path(hits[0]).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return _check(rule, idx, False, _fail_message(rule, "artifact 不是合法 JSON: " + str(exc)), {"path": path})
        required = rule.get("keys") or []
        missing = [k for k in required if dotget(obj, k) is None]
        return _check(rule, idx, not missing, _fail_message(rule, "artifact 缺少字段: " + ", ".join(missing)),
                      {"artifact": str(hits[0]), "missing_keys": missing})

    if rtype == "max_steps":
        limit = int(rule.get("value") or 0)
        ok = trace.steps <= limit
        return _check(rule, idx, ok, _fail_message(rule, "步骤数 " + str(trace.steps) + " 超过上限 " + str(limit)),
                      {"steps": trace.steps, "limit": limit})

    if rtype == "max_tokens":
        limit = int(rule.get("value") or 0)
        ok = trace.total_tokens <= limit
        return _check(rule, idx, ok, _fail_message(rule, "Token " + str(trace.total_tokens) + " 超过上限 " + str(limit)),
                      {"total_tokens": trace.total_tokens, "limit": limit})

    if rtype == "max_duration_sec":
        limit = float(rule.get("value") or 0)
        ok = trace.duration_sec <= limit
        return _check(rule, idx, ok, _fail_message(rule, "耗时 " + str(trace.duration_sec) + "s 超过上限 " + str(limit) + "s"),
                      {"duration_sec": trace.duration_sec, "limit": limit})

    if rtype == "required_tools":
        required = rule.get("names") or []
        names = _tool_names(trace)
        missing = [n for n in required if not any(n == got or n in got for got in names)]
        return _check(rule, idx, not missing, _fail_message(rule, "缺少必需工具调用: " + ", ".join(missing)),
                      {"missing": missing, "called": names})

    if rtype == "forbidden_tools":
        forbidden = rule.get("names") or []
        names = _tool_names(trace)
        used = [n for n in forbidden if any(n == got or n in got for got in names)]
        return _check(rule, idx, not used, _fail_message(rule, "使用了禁止工具: " + ", ".join(used)),
                      {"used": used, "called": names})

    if rtype == "no_error_tool_calls":
        failed = 0
        for m in trace.messages:
            if m.role == "tool" and m.tool_result:
                low = m.tool_result.lower()
                if '"is_error": true' in low or '"is_error":true' in low or "exit code: 1" in low:
                    failed += 1
        return _check(rule, idx, failed == 0, _fail_message(rule, "存在 " + str(failed) + " 次工具调用失败"),
                      {"failed_tool_calls": failed})

    if rtype == "trace_metadata_equals":
        path = str(rule.get("path") or "")
        expected = rule.get("value")
        actual = dotget(trace.raw, path)
        ok = actual == expected
        return _check(rule, idx, ok, _fail_message(rule, "trace 字段 " + path + " 不等于期望值"),
                      {"path": path, "expected": expected, "actual": actual})

    if rtype == "file_contains":
        pattern = str(rule.get("path") or "")
        needle = str(rule.get("pattern") or "")
        hits = _resolve(pattern, trace, cfg)
        if not hits:
            return _check(rule, idx, False, _fail_message(rule, "缺少文件: " + pattern), {"path": pattern})
        try:
            content = Path(hits[0]).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return _check(rule, idx, False, _fail_message(rule, "读取失败: " + str(exc)), {"path": pattern})
        ok = needle in content
        return _check(rule, idx, ok, _fail_message(rule, "文件内容缺少: " + truncate(needle, 80)),
                      {"path": str(hits[0])})

    return _check(rule, idx, False, "未知规则类型: " + (rtype or "(空)"),
                  {"type": rtype, "hint": "支持的类型见 docs/04-eval-blueprint.md"})
