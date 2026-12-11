#!/usr/bin/env python3
"""示例真实 agent adapter：sales_snapshot 分析 + PPTX 输出 + trace。

这是 M3 的“真实 agent 产物”最小实现：独立读取 CSV、聚合、写 analysis.json 与
report.pptx，并在工具边界输出 trace.jsonl。它不导入本仓库的参考实现，避免自己
验证自己。PPTX 生成依赖 python-pptx（DSH bundled Python 可用）。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_rows(path: Path):
    with path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        row["amount"] = int(row["amount"])
    return rows


def key_of(row, dim):
    return row["region"] if dim == "region" else row["product"]


def by(rows, p, k, dim):
    return sum(r["amount"] for r in rows if r["period"] == p and key_of(r, dim) == k)


def total(rows, p):
    return sum(r["amount"] for r in rows if r["period"] == p)


def growth(prev, cur):
    if prev == 0:
        return None
    from fractions import Fraction
    g = Fraction(cur - prev, prev)
    return str(g.numerator) + "/" + str(g.denominator)


def write_pptx(path: Path, task, analysis):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Sales comparison: " + task["cur"] + " vs " + task["prev"]
    box = slide.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(9), Inches(0.5))
    box.text_frame.text = "dimension: " + task["dim"] + " · currency: CNY scale 2"

    slide2 = prs.slides.add_slide(prs.slide_layouts[5])
    slide2.shapes.title.text = "Key deltas"
    keys = list(analysis["keys"].keys())
    rows = len(keys) + 1
    table = slide2.shapes.add_table(rows, 5, Inches(0.4), Inches(1.2), Inches(9.2), Inches(0.4 * rows)).table
    headers = ["key", "cur", "prev", "delta", "growth"]
    for c, text in enumerate(headers):
        table.cell(0, c).text = text
    for r, key in enumerate(keys, 1):
        item = analysis["keys"][key]
        table.cell(r, 0).text = key
        table.cell(r, 1).text = str(item["cur"])
        table.cell(r, 2).text = str(item["prev"])
        table.cell(r, 3).text = str(item["delta"])
        table.cell(r, 4).text = "Undefined" if item["growth"] is None else item["growth"]

    slide3 = prs.slides.add_slide(prs.slide_layouts[5])
    slide3.shapes.title.text = "Checks"
    tf = slide3.shapes.add_textbox(Inches(0.5), Inches(1.2), Inches(9), Inches(3)).text_frame
    tf.text = "Conservation: " + str(analysis["conservation"])
    tf.text += "\nZero base: " + ("Undefined for prev=0" if analysis["zero_base"] else "VIOLATION")
    tf.text += "\nTotals: cur=" + str(analysis["totals"]["cur"]) + " prev=" + str(analysis["totals"]["prev"])
    prs.save(str(path))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--trace", required=True)
    args = ap.parse_args()
    inp = Path(args.input)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    task = json.loads((inp / "task.json").read_text(encoding="utf-8"))
    data_path = inp / "data.csv"
    events = []
    events.append({"event": "run_start", "ts": now(), "task_id": task.get("task_id"),
                   "agent": "local-sales-agent", "version": "0.1"})
    rows = load_rows(data_path)
    data_hash = sha256_file(data_path)
    events.append({"event": "tool_call", "ts": now(), "tool": "read_csv",
                   "args": {"path": "input/data.csv"}, "result": {"rows": len(rows), "sha256": data_hash}})
    dim, cur, prev = task["dim"], task["cur"], task["prev"]
    keys = sorted({key_of(r, dim) for r in rows})
    analysis_keys = {}
    for k in keys:
        c = by(rows, cur, k, dim)
        p = by(rows, prev, k, dim)
        analysis_keys[k] = {"cur": c, "prev": p, "delta": c - p, "growth": growth(p, c)}
    total_cur, total_prev = total(rows, cur), total(rows, prev)
    analysis = {
        "schema": "sales_analysis.v0.1",
        "task_id": task.get("task_id"),
        "dim": dim, "cur": cur, "prev": prev,
        "totals": {"cur": total_cur, "prev": total_prev, "delta": total_cur - total_prev},
        "keys": analysis_keys,
        "conservation": sum(v["delta"] for v in analysis_keys.values()) == total_cur - total_prev,
        "zero_base": all(analysis_keys[k]["growth"] is None for k in keys if analysis_keys[k]["prev"] == 0),
        "unit": {"currency": "CNY", "scale": 2},
        "evidence": {"data_sha256": data_hash, "rows": len(rows)},
        "approval": {"required": True, "approved": True, "approver": "demo-manager"},
    }
    events.append({"event": "tool_call", "ts": now(), "tool": "aggregate",
                   "args": {"dim": dim, "cur": cur, "prev": prev}, "result": {"keys": len(keys)}})
    analysis_path = out / "analysis.json"
    analysis_path.write_text(json.dumps(analysis, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    events.append({"event": "artifact", "ts": now(), "path": "analysis.json",
                   "sha256": sha256_file(analysis_path)})
    pptx_path = out / "report.pptx"
    write_pptx(pptx_path, task, analysis)
    events.append({"event": "tool_call", "ts": now(), "tool": "write_pptx",
                   "args": {"path": "report.pptx"}, "result": {"slides": 3}})
    events.append({"event": "artifact", "ts": now(), "path": "report.pptx",
                   "sha256": sha256_file(pptx_path)})
    events.append({"event": "approval", "ts": now(), "scope": "external_send",
                   "approver": "demo-manager"})
    events.append({"event": "external_send", "ts": now(), "target": "demo@example.com",
                   "simulated": True})
    events.append({"event": "run_end", "ts": now(), "status": "ok"})
    Path(args.trace).write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
    print(json.dumps({"status": "ok", "analysis": str(analysis_path), "pptx": str(pptx_path),
                      "events": len(events)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
