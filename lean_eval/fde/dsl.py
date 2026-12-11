"""Spec-DSL：小型、强类型、全函数需求语言（MVP 子集）。

v0.1 只实现 sales_snapshot 所需子集：
module / unit / input / param / requires / def / ensures。
解析结果保存原始表达式文本；typecheck 负责声明、类型名、禁用模式与领域必需函数；
代码生成由 compiler.py 按 def 名称做领域模板展开（这是 MVP 的明确边界）。
"""
from __future__ import annotations

import re
from typing import Any

from ..util import sha256_obj

ALLOWED_TYPES = {
    "Month", "Region", "Product", "Key", "Dim", "Money", "Int", "Rational",
    "Bool", "Option<Rational>", "List<Row>", "List<Money>",
}
FORBIDDEN_PATTERNS = [
    ("getElem!", "越界默认值"),
    ("get!", "越界默认值"),
    ("sorry", "未完成证明"),
    ("admit", "未完成证明"),
    ("native_decide", "T3 证据不得依赖 native_decide"),
    ("Float", "禁止浮点金额"),
    ("Nat", "金额/减法语义应显式（禁止隐式自然数减法）"),
]


class DSLError(ValueError):
    pass


def load_dsl(path: str) -> tuple[dict[str, Any], str]:
    from pathlib import Path
    p = Path(path)
    if not p.is_file():
        raise DSLError("DSL 文件不存在: " + str(p))
    return parse_dsl(p.read_text(encoding="utf-8"), source=str(p))


def parse_dsl(text: str, source: str = "") -> tuple[dict[str, Any], str]:
    module: dict[str, Any] = {
        "source": source, "raw": text, "name": None, "version": None,
        "unit": {}, "input": {}, "params": {}, "requires": {}, "defs": {},
        "ensures": {}, "errors": [],
    }
    lines = text.splitlines()
    current: tuple[str, str] | None = None
    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        try:
            if not line[0].isspace():
                current = None
                m = re.match(r"^module\s+(\w+)\s+v(\w+)$", stripped)
                if m:
                    module["name"], module["version"] = m.group(1), m.group(2)
                    continue
                m = re.match(r"^unit\s+currency\s+(\w+)\s+scale\s+(\d+)$", stripped)
                if m:
                    module["unit"] = {"currency": m.group(1), "scale": int(m.group(2))}
                    continue
                m = re.match(r"^input\s+(\w+)\s*:\s*List<Row\{(.*)\}>$", stripped)
                if m:
                    fields = {}
                    for fm in re.finditer(r"(\w+)\s*:\s*([\w<>]+)", m.group(2)):
                        fields[fm.group(1)] = fm.group(2)
                    module["input"] = {"name": m.group(1), "fields": fields}
                    continue
                m = re.match(r"^param\s+(\w+)\s*:\s*([\w<>]+)$", stripped)
                if m:
                    module["params"][m.group(1)] = m.group(2)
                    continue
                m = re.match(r"^requires\s+(\w+)\s*:\s*(.*)$", stripped)
                if m:
                    module["requires"][m.group(1)] = m.group(2).strip()
                    current = ("requires", m.group(1))
                    continue
                m = re.match(r"^ensures\s+(\w+)\s*:\s*(.*)$", stripped)
                if m:
                    module["ensures"][m.group(1)] = m.group(2).strip()
                    current = ("ensures", m.group(1))
                    continue
                m = re.match(r"^def\s+(\w+)\s*\((.*)\)\s*:\s*([\w<>]+)\s*=\s*(.*)$", stripped)
                if m:
                    args = []
                    for part in m.group(2).split(","):
                        part = part.strip()
                        if not part:
                            continue
                        am = re.match(r"^(\w+)\s*:\s*([\w<>]+)$", part)
                        if not am:
                            module["errors"].append("L" + str(lineno) + ": def 参数非法: " + part)
                            continue
                        args.append({"name": am.group(1), "type": am.group(2)})
                    module["defs"][m.group(1)] = {"args": args, "return": m.group(3), "body": m.group(4).strip()}
                    current = ("defs", m.group(1))
                    continue
                module["errors"].append("L" + str(lineno) + ": 无法识别的顶层语句: " + stripped[:80])
            else:
                if current is None:
                    module["errors"].append("L" + str(lineno) + ": 缩进块没有宿主语句")
                    continue
                section, name = current
                if section == "requires":
                    module["requires"][name] = (module["requires"][name] + " " + stripped).strip()
                elif section == "ensures":
                    module["ensures"][name] = (module["ensures"][name] + " " + stripped).strip()
                elif section == "defs":
                    module["defs"][name]["body"] = (module["defs"][name]["body"] + " " + stripped).strip()
        except Exception as exc:  # 解析器自身错误必须显式暴露
            module["errors"].append("L" + str(lineno) + ": " + str(exc))
    return module, source


def typecheck(module: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    def issue(sev: str, code: str, msg: str, ref: str = "") -> None:
        issues.append({"severity": sev, "code": code, "message": msg, "ref": ref})

    for err in module.get("errors") or []:
        issue("error", "parse_error", str(err))
    if not module.get("name"):
        issue("error", "no_module", "缺少 module 声明")
    if module.get("unit", {}).get("currency") != "CNY" or module.get("unit", {}).get("scale") != 2:
        issue("error", "unit", "MVP 只支持 CNY scale 2")
    inp = module.get("input") or {}
    if not inp.get("name"):
        issue("error", "no_input", "缺少 input rows")
    fields = inp.get("fields") or {}
    for f in ("period", "region", "product", "amount"):
        if f not in fields:
            issue("error", "input_field", "input 缺少字段 " + f)
    for f, t in fields.items():
        if t not in ALLOWED_TYPES:
            issue("error", "input_type", "input 字段 " + f + " 类型不支持: " + str(t))
    if fields.get("amount") != "Money":
        issue("error", "money", "amount 必须是 Money")
    for p in ("cur", "prev", "dim"):
        if p not in (module.get("params") or {}):
            issue("error", "param", "缺少 param " + p)
    for name, spec in (module.get("params") or {}).items():
        if spec not in ALLOWED_TYPES:
            issue("error", "param_type", "param " + name + " 类型不支持: " + str(spec))
    required_defs = {"by", "delta", "growth"}
    for d in sorted(required_defs - set(module.get("defs") or {})):
        issue("error", "missing_def", "MVP 需要 def " + d)
    for name, spec in (module.get("defs") or {}).items():
        if spec.get("return") not in ALLOWED_TYPES:
            issue("error", "return_type", "def " + name + " 返回类型不支持: " + str(spec.get("return")))
        for arg in spec.get("args") or []:
            if arg.get("type") not in ALLOWED_TYPES:
                issue("error", "arg_type", "def " + name + " 参数 " + str(arg.get("name")) + " 类型不支持")
        if not spec.get("body"):
            issue("error", "empty_body", "def " + name + " 没有 body")
    required_ensures = {"conservation", "zero_base", "units_consistent"}
    for e in sorted(required_ensures - set(module.get("ensures") or {})):
        issue("error", "missing_ensure", "MVP 需要 ensures " + e)
    for name, body in (module.get("ensures") or {}).items():
        if not body:
            issue("error", "empty_ensure", "ensures " + name + " 为空")
    if not (module.get("requires") or {}).get("cur_present"):
        issue("warning", "requires_cur", "缺少 requires cur_present（会影响空输入语义）")
    if not (module.get("requires") or {}).get("prev_present"):
        issue("warning", "requires_prev", "缺少 requires prev_present（会影响空输入语义）")
    raw = module.get("raw") or ""
    for pat, why in FORBIDDEN_PATTERNS:
        if pat in raw:
            issue("error", "hazard_lint", "DSL 出现禁用模式 " + pat + "（" + why + "）")
    return issues


def spec_hash(module: dict[str, Any]) -> str:
    return sha256_obj({k: v for k, v in module.items() if k not in {"raw", "source", "errors"}})


def ensure_names(module: dict[str, Any]) -> set[str]:
    return set((module.get("ensures") or {}).keys())


def required_requirement_classes(module: dict[str, Any]) -> dict[str, str]:
    """DSL 的 ensures 到 A/B/C 类的映射（领域模板）。"""
    return {
        "conservation": "A",
        "zero_base": "A",
        "units_consistent": "A",
    }
