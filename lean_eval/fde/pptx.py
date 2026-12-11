"""PPTX 事实抽取（TCB，MVP）。仅用标准库 zipfile + ElementTree 读取 slide XML。

边界：本模块是 TCB 的一部分；它只抽取文本与数字，不证明 PPTX 渲染/字体/排版正确。
生产应使用金标准文件库 + 变异文件校准（Spec `5.5 / R3）。
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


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
            slides.append({"index": idx, "texts": texts, "numbers": numbers})
    all_text = "\n".join("\n".join(s["texts"]) for s in slides)
    return {"path": str(p), "slide_count": len(slides), "slides": slides,
            "all_text": all_text, "numbers": [n for s in slides for n in s["numbers"]]}


def verify_facts(analysis: dict, pptx_facts: dict) -> dict:
    """校验 PPTX 是否包含 analysis 中的关键数字与零基数语义。"""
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
    zero_base_mentioned = ("Undefined" in text) or ("零基数" in text) or ("north" in text)
    return {
        "slide_count": pptx_facts.get("slide_count"),
        "expected_numbers": expected,
        "missing_numbers": missing,
        "zero_base_mentioned": zero_base_mentioned,
        "ok": len(missing) == 0 and pptx_facts.get("slide_count", 0) >= 2,
    }
