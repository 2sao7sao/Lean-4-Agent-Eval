"""PPTX 事实抽取（TCB，MVP）。仅用标准库 zipfile + ElementTree 读取 slide XML。

边界：本模块是 TCB 的一部分，只检查文本、数字和样例销售表，不证明 PPTX 渲染/字体/排版正确。
生产应使用金标准文件库 + 变异文件校准（Spec `5.5 / R3）。
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SALES_COLUMNS = {"key", "cur", "prev", "delta", "growth"}


def _tables(root: ET.Element) -> list[list[list[str]]]:
    tables = []
    for table in root.iter(A_NS + "tbl"):
        rows = []
        for row in table.findall(A_NS + "tr"):
            rows.append(["".join(node.text or "" for node in cell.iter(A_NS + "t")).strip()
                         for cell in row.findall(A_NS + "tc")])
        tables.append(rows)
    return tables


def extract_pptx(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError("pptx 不存在: " + str(p))
    slides = []
    with zipfile.ZipFile(p) as zf:
        names = [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        names.sort(key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)))
        for idx, name in enumerate(names, 1):
            root = ET.fromstring(zf.read(name))
            texts = [node.text or "" for node in root.iter(A_NS + "t")]
            numbers = []
            for text in texts:
                numbers.extend(int(x) for x in re.findall(r"-?\d+", text))
            slides.append({"index": idx, "texts": texts, "numbers": numbers, "tables": _tables(root)})
    all_text = "\n".join("\n".join(s["texts"]) for s in slides)
    return {"path": str(p), "slide_count": len(slides), "slides": slides,
            "all_text": all_text, "numbers": [n for s in slides for n in s["numbers"]]}


def _check_group_table(required: dict, slides: list[dict]) -> dict:
    """Match the sample adapter's native tables by header and key, across slides."""
    found = False
    seen, duplicates, invalid = set(), set(), set()
    malformed = 0
    for slide in slides:
        for table in slide.get("tables", []):
            if not table:
                continue
            header = [name.lower() for name in table[0]]
            if not SALES_COLUMNS.issubset(header):
                continue
            found = True
            if len(set(header)) != len(header):
                malformed += 1
                continue
            for cells in table[1:]:
                if len(cells) != len(header):
                    malformed += 1
                    continue
                row = dict(zip(header, cells))
                key = row["key"]
                if key in seen:
                    duplicates.add(key)
                seen.add(key)
                if key not in required:
                    continue
                expected = required[key]
                growth = expected["growth"]
                allowed = ("", "Undefined") if growth is None else (growth,)
                if (row["growth"] not in allowed or
                        any(row[name] != str(expected[name]) for name in ("cur", "prev", "delta"))):
                    invalid.add(key)
    if not found:
        return {"verdict": "unknown", "reason": "no supported sales table"}
    issues = {
        "missing_keys": sorted(required.keys() - seen),
        "extra_keys": sorted(seen - required.keys()),
        "duplicate_keys": sorted(duplicates),
        "invalid_keys": sorted(invalid),
        "malformed_rows": malformed,
    }
    return {"verdict": "fail" if any(issues.values()) else "pass", **issues}


def verify_facts(analysis: dict, pptx_facts: dict) -> dict:
    """对照参考结果检查销售表中的分组和金额，单独记录全文数字检查。"""
    expected = []
    for key, row in (analysis.get("keys") or {}).items():
        expected.append(int(row.get("cur", 0)))
        expected.append(int(row.get("prev", 0)))
        expected.append(int(row.get("delta", 0)))
    expected.extend([int((analysis.get("totals") or {}).get("cur", 0)),
                     int((analysis.get("totals") or {}).get("prev", 0))])
    actual = set(pptx_facts.get("numbers") or [])
    missing = [n for n in expected if n not in actual]
    text = pptx_facts.get("all_text") or ""
    zero_base_mentioned = ("Undefined" in text) or ("零基数" in text)
    table = _check_group_table(analysis["keys"], pptx_facts.get("slides", []))
    verdict = "fail" if missing or pptx_facts.get("slide_count", 0) < 2 else table["verdict"]
    return {
        "slide_count": pptx_facts.get("slide_count"),
        "expected_numbers": expected,
        "missing_numbers": missing,
        "zero_base_mentioned": zero_base_mentioned,
        "group_table": table,
        "verdict": verdict,
        "ok": verdict == "pass",
    }
