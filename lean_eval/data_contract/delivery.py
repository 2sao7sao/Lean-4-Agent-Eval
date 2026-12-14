"""Bounded FDE run. Baseline SQL, one rule-compiled replacement, independent checks."""
from __future__ import annotations

import csv
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from ..util import sha256_file, sha256_obj, write_json, write_text
from . import delivery_gate, lean_check
from .benchmark import design, trials
from .checks import compare, controls, load, totals, verified_bundle
from .plan import validate
from .probe import _evaluate
from . import solution
from .sources import manifest, snapshot


def _files(directory):
    paths = list(directory.iterdir())
    if any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError("运行目录出现意外文件类型")
    return {p.name: sha256_file(p) for p in paths}


def _execute(script, version, case, timeout):
    """A fresh directory and a constrained built-in template. No untrusted code."""
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        for name, table in case.tables.items():
            with (cwd / f"{name}.csv").open("x", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=table.columns)
                writer.writeheader()
                writer.writerows(table.rows)
        executable = cwd / "solve.py"
        executable.write_bytes(script.read_bytes())
        before = _files(cwd)
        if before["solve.py"] != version:
            raise ValueError("启动前程序版本已变化")
        proc = subprocess.run([sys.executable, "-I", "-S", "solve.py", "--csv-dir", ".",
                               "--out", "result.json"], cwd=cwd, env={"PYTHONUTF8": "1"},
                              stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                              timeout=timeout)
        after = _files(cwd)
        output = after.pop("result.json", None)
        trace = {"exit": proc.returncode, "before": before, "after": after,
                 "output_sha256": output, "diagnostic": proc.stderr[-400:]}
        if after != before:
            return trace, None, "fail"
        if case.reject:
            if output is not None or proc.returncode == 0:
                return trace, None, "fail"
            refused = proc.returncode == 2 and "主键为空或重复" in proc.stderr
            return trace, None, "pass" if refused else "error"
        if proc.returncode != 0:
            return trace, None, "error"
        if output is None:
            return trace, None, "unknown"
        return trace, load(cwd / "result.json"), None


def _baseline(case, plan, factors, key, sql, expected):
    ref, old, diff = _evaluate(case.tables, plan, factors, key, sql)
    if case.invariant and ref != expected:
        raise ValueError("重算结果与已确认数据矛盾")
    return ref, {"match": diff["match"], "totals": diff["legacy_totals"],
                 "output_sha256": sha256_obj(old), "fanout": bool(diff["fanout_risks"]),
                 "missing": len(diff["missing"]), "extra": len(diff["extra"]),
                 "changes": len(diff["changes"])}


def _decision(dev):
    """Only development failures may determine the intervention."""
    failures = [key for key, (_, old) in dev.items() if not old["match"]]
    action = "rebuild_from_reviewed_rules" if failures else "retain_legacy_sql"
    return {"baseline": "legacy_sql", "failed_dev": failures, "action": action,
            "possible_join_fanout": [k for k in failures if dev[k][1]["fanout"]],
            "candidate": "per_entity" if failures else "legacy_sql",
            "max_repairs": 1, "repairs": int(bool(failures))}


def _grade(script, version, case, card, ref):
    trace, result, verdict = _execute(script, version, case, card["timeout_seconds"])
    row = {"trace": trace}
    if verdict is None:
        diff = compare(ref, result)
        row.update(diff=diff, output=result)
        if any(not isinstance(r, dict) or any(type(x) is not int for x in r.values())
               for r in result.values()):
            verdict = "fail"
        else:
            proof = lean_check.verify(ref, result, card["review"]["derived"], card["lean"]["rows"])
            if proof["accepted"] != diff["match"]:
                raise ValueError("Python 与 Lean 对候选明细的裁决不一致")
            row["lean"] = proof
            verdict = "pass" if proof["accepted"] else "fail"
    return {**row, "verdict": verdict}


def _report(out, rows, summary, plan):
    lines = ["# 本地交付验收", "", plan["goal"], "", f"状态 **{summary['status']}**",
             f"金额或数量单位为 `{plan['unit']}`。汇总仅用于阅读，验收逐个核对全部对象与字段。",
             "", "| 试题 | 变化 | 旧查询 | 交付程序 |", "| --- | --- | --- | --- |"]
    for case in rows:
        old = case.get("legacy")
        status = ("通过" if old["match"] else "失败") if old else "未比较"
        lines.append(f"| {case['case_id']} | {case['setup']} | {status} | {case['verdict']} |")
    lines.extend(["", "开发样例暴露差异，按已确认规则重新构建了程序。" if summary["fixed"]
                  else "详见 iteration.json 的开发集决策。",
                  "迁移题是合成变体，未做独立盲测。输入和输出只在本地测试目录中观察。",
                  "验收通过时可复制 solution 文件夹。换数据后再核对业务口径和输入范围。"])
    write_text(out / "report.md", "\n".join(lines) + "\n")


def _check_inputs(bundle, source, legacy_sql, expected_hash):
    digest, reference, strict = verified_bundle(bundle, expected_hash)
    if not strict:
        raise ValueError("交付要求已确认的 --lean 严格合同")
    plan = load(bundle / "answers.json")
    sql = legacy_sql.read_text(encoding="utf-8-sig")
    with snapshot(source, "csv", sorted(plan["tables"])) as (_, tables):
        current = manifest(tables, "csv", sql)
    if current != load(bundle / "manifest.json"):
        raise ValueError("源数据或 SQL 与已确认快照不一致")
    if lean_check.identity() != load(bundle / "lean_check.json")["files"]:
        raise ValueError("Lean 明细检查器与合同版本不符")
    key, factors = validate(plan, tables, current["snapshot_id"])
    return digest, reference, plan, sql, tables, key, factors


def _package(folder):
    if folder.is_symlink():
        raise ValueError("交付目录不可为链接")
    hashes = _files(folder)
    if set(hashes) != {"solve.py", "USAGE.md"}:
        raise ValueError("交付文件不完整或含多余内容")
    return hashes


def deliver(bundle, source, legacy_sql, out, expected_hash=None):
    digest, expected, plan, sql, tables, key, factors = _check_inputs(
        bundle, source, legacy_sql, expected_hash)
    cases = list(trials(tables, plan))
    card = design(bundle, plan, digest, cases, sql)
    frozen = sha256_obj(card)
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "benchmark.json", card)
    dev = {c.name: _baseline(c, plan, factors, key, sql, expected) for c in cases if c.split == "dev"}
    if dev["original"][1]["output_sha256"] != sha256_obj(load(bundle / "legacy_result.json")):
        raise ValueError("旧查询无法复现实验基线")
    decision = _decision(dev)
    write_json(out / "iteration.json", decision)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        draft = Path(tmp) / "candidate"
        if decision["failed_dev"]:
            script = solution.build_tool(plan, draft)
        else:
            script = solution.build_legacy_tool(plan, sql, draft)
        package = _package(draft)
        version = package["solve.py"]
        rows, receipts = [], []
        for trial, spec in zip(cases, card["cases"], strict=True):
            result = {}
            try:
                if trial.name != spec["id"] or manifest(trial.tables, "csv", sql)["snapshot_id"] != spec["input_sha256"]:
                    raise ValueError("评估输入与冻结题卡不符")
                baseline = dev.get(trial.name)
                if baseline is None and not trial.reject:
                    baseline = _baseline(trial, plan, factors, key, sql, expected)
                ref = None
                if baseline is not None:
                    ref, old = baseline
                    result["legacy"] = old
                    result.update(reference_totals=totals(ref, list(next(iter(ref.values())))),
                                  reference_sha256=sha256_obj(ref), controls=controls(ref))
                result.update(_grade(script, version, trial, card, ref))
            except (ValueError, OSError, csv.Error, OverflowError, sqlite3.Error, subprocess.TimeoutExpired) as exc:
                result.update(verdict="error", reason=str(exc))
            receipt = {"case_id": trial.name, "contract_hash": frozen,
                       "candidate_hash": version, "verdict": result["verdict"]}
            receipts.append(receipt)
            rows.append({**receipt, "split": trial.split, "setup": spec["setup"], **result})
            write_json(out / "evidence" / f"{trial.name}.json", rows[-1])

        planned = [c["id"] for c in card["cases"]]
        gate = delivery_gate.verify(frozen, version, planned, receipts)
        if (gate["files"] != card["lean"]["release"] or _package(draft) != package
                or sha256_obj(load(out / "benchmark.json")) != frozen
                or load(out / "iteration.json") != decision):
            raise ValueError("交付前检测到验证器、程序或题卡发生变化")
        _check_inputs(bundle, source, legacy_sql, digest)
        if any(load(out / "evidence" / f"{r['case_id']}.json") != r for r in rows):
            raise ValueError("验收证据发生变化")
        error = any(r["verdict"] == "error" for r in receipts)
        passed = sum(r["verdict"] == "pass" for r in receipts)
        if gate["accepted"] != (passed == len(planned)):
            raise ValueError("Lean 交付判定与逐项检查矛盾")
        paired = [r for r in rows if "legacy" in r]
        status = "DELIVERED" if gate["accepted"] else "ERROR" if error else "BLOCKED"
        summary = {"status": status, "contract_hash": digest, "benchmark_sha256": frozen,
                   "candidate_sha256": version, "planned": len(planned), "passed": passed,
                   "planned_valid_batches": sum(not c.reject for c in cases),
                   "compared_batches": len(paired),
                   "legacy_correct": sum(r["legacy"]["match"] for r in paired),
                   "candidate_correct": sum(r["verdict"] == "pass" for r in paired),
                   "fixed": [r["case_id"] for r in paired if not r["legacy"]["match"] and r["verdict"] == "pass"],
                   "regressed": [r["case_id"] for r in paired if r["legacy"]["match"] and r["verdict"] != "pass"],
                   "action": decision["action"], "lean_release": gate["accepted"]}
        if gate["accepted"]:
            if (out / "solution").exists() or (out / "solution").is_symlink():
                raise ValueError("目标目录已存在")
            draft.rename(out / "solution")
            if _package(out / "solution") != package:
                raise ValueError("交付程序或说明文件与验收版本不一致")
        _report(out, rows, summary, plan)
        write_json(out / "release.json", {"gate": gate, "receipts": receipts,
                                          "package": package, "summary": summary})
    return summary
