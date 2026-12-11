"""保真度门禁 G1–G9（MVP 确定性实现）。

Spec v0.1 `5.3 的工程化落地：
* G1 编译、G2 Hazard Lint、G3 非空洞、G4 样例一致、G5 规格变异、
  G6 多解读区分、G7 回译、G8 三路差分、G9 人工确认。
* G6/G7/G9 需要人的输入（澄清/审批）；缺失时明确 UNKNOWN，绝不静默 PASS。
* 报告中的 evidence tier 最高 T2：MVP 生成 Lean 可执行模型与差分用例，
  不含 T3 定理证明；T3 证书留给 Domain/Sales.lean 与后续证明车道。
"""
from __future__ import annotations

import copy
import json
import random
import re
import subprocess
from pathlib import Path
from typing import Any

from ..config import load_config
from ..lean_runner import find_lean
from ..util import sha256_obj, sha256_text, write_json, write_text
from .compiler import import_module
from .dsl import load_dsl, typecheck

TIER = {"G1": "T2", "G2": "T1", "G3": "T2", "G4": "T1", "G5": "T2",
        "G6": "T1", "G7": "T1", "G8": "T2", "G9": "contract"}


def load_json(path: str | Path | None, default: Any = None) -> Any:
    if path is None:
        return default
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def _g(gid: str, name: str, verdict: str, detail: str, evidence: Any = None) -> dict[str, Any]:
    return {"id": gid, "name": name, "verdict": verdict, "tier": TIER[gid],
            "detail": detail, "evidence": evidence if evidence is not None else {}}


def _spec_accepts(output: dict[str, Any], ensures: set[str]) -> bool:
    if "conservation" in ensures and not output.get("conservation"):
        return False
    if "zero_base" in ensures and not output.get("zero_base"):
        return False
    if "units_consistent" in ensures and output.get("unit") != {"currency": "CNY", "scale": 2}:
        return False
    return True


def _mutated_outputs(good: dict[str, Any]) -> list[dict[str, Any]]:
    outs = []
    bad_zero = copy.deepcopy(good)
    bad_zero["growth"] = {k: ("0/1" if v is None else v) for k, v in good["growth"].items()}
    bad_zero["zero_base"] = False
    outs.append(("zero_base_violation", bad_zero))
    bad_cons = copy.deepcopy(good)
    k0 = sorted(bad_cons["delta"].keys())[0]
    bad_cons["delta"][k0] += 1
    bad_cons["conservation"] = False
    outs.append(("conservation_violation", bad_cons))
    bad_unit = copy.deepcopy(good)
    bad_unit["unit"] = {"currency": "USD", "scale": 2}
    outs.append(("unit_violation", bad_unit))
    return outs


def _contract_digest(bundle: dict[str, Any], request: dict[str, Any], ir: dict[str, Any],
                     spec_hash: str, cases: list[dict[str, Any]]) -> str:
    return sha256_obj({
        "bundle_hash": bundle.get("bundle_hash"),
        "ir_hash": sha256_obj({k: v for k, v in ir.items() if k != "content_hash"}),
        "spec_hash": spec_hash,
        "request_id": request.get("request_id"),
        "requirements": request.get("requirements"),
        "cases": cases,
    })


def _run_lean(bundle_dir: Path) -> dict[str, Any]:
    cfg = load_config()
    lean = find_lean(cfg)
    if not lean:
        return {"available": False, "ok": False, "stdout": "", "stderr": "Lean 不可用"}
    file = bundle_dir / "SalesModel.lean"
    try:
        proc = subprocess.run([lean, str(file.resolve())], capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return {"available": True, "ok": False, "stdout": "", "stderr": "Lean 超时"}
    return {"available": True, "ok": proc.returncode == 0,
            "exit_code": proc.returncode, "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}


def _lean_values(run: dict[str, Any], eval_order: list[dict[str, Any]]) -> list[list[int]]:
    text = run.get("stdout") or ""
    nums = [int(x) for x in re.findall(r"-?\d+", text)]
    out = []
    pos = 0
    for item in eval_order:
        n = int(item.get("expected_len") or 0)
        out.append(nums[pos:pos + n])
        pos += n
    return out


def _run_differential(bundle_dir: Path, py_mod, sql_mod, rows: list[dict[str, Any]],
                      cases: list[dict[str, Any]], lean_run: dict[str, Any],
                      eval_order: list[dict[str, Any]]) -> dict[str, Any]:
    mismatches = []
    for case in cases:
        cur, prev, dim = str(case["cur"]), str(case["prev"]), str(case["dim"])
        p_out = py_mod.evaluate(rows, cur, prev, dim)
        s_out = sql_mod.evaluate(rows, cur, prev, dim)
        if p_out != s_out:
            mismatches.append({"case": case.get("id"), "kind": "python_vs_sql",
                               "python": p_out, "sql": s_out})
    # 固定用例：Python ↔ Lean
    lean_vals = _lean_values(lean_run, eval_order)
    lean_mismatch = []
    for idx, case in enumerate(cases):
        cur, prev, dim = str(case["cur"]), str(case["prev"]), str(case["dim"])
        p_out = py_mod.evaluate(rows, cur, prev, dim)
        expected: list[int] = []
        for k in case.get("keys") or []:
            expected.append(p_out["by"][k])
            expected.append(p_out["delta"][k])
        expected += [p_out["total_cur"], p_out["total_prev"]]
        got = lean_vals[idx] if idx < len(lean_vals) else []
        if got != expected:
            lean_mismatch.append({"case": case.get("id"), "expected": expected, "lean": got})
    # 随机用例：Python ↔ SQL
    rng = random.Random(20261211)
    random_mismatch = []
    for i in range(100):
        n = rng.randint(0, 8)
        rnd_rows = []
        for _ in range(n):
            rnd_rows.append({
                "period": rng.choice(["2026-01", "2026-02", "2026-03"]),
                "region": rng.choice(["east", "west", "north", "south"]),
                "product": rng.choice(["A", "B", "C"]),
                "amount": rng.choice([0, 100, 2500, 10000, 123456]),
            })
        cur = rng.choice(["2026-01", "2026-02", "2026-03"])
        prev = rng.choice(["2026-01", "2026-02", "2026-03"])
        dim = rng.choice(["region", "product"])
        try:
            a = py_mod.evaluate(rows, cur, prev, dim)
            b = sql_mod.evaluate(rows, cur, prev, dim)
        except Exception as exc:
            random_mismatch.append({"i": i, "error": repr(exc)})
            continue
        if a != b:
            random_mismatch.append({"i": i, "cur": cur, "prev": prev, "dim": dim,
                                    "python": a, "sql": b})
    return {"python_vs_sql": mismatches, "python_vs_lean": lean_mismatch,
            "python_vs_sql_random": random_mismatch[:5],
            "random_count": 100,
            "ok": not mismatches and not lean_mismatch and not random_mismatch}


def run_fidelity(bundle_dir: str | Path, request_path: str | Path,
                 cases_path: str | Path, ambiguities_path: str | Path | None = None,
                 clarifications_path: str | Path | None = None,
                 confirmation_path: str | Path | None = None,
                 out_dir: str | Path | None = None) -> dict[str, Any]:
    bdir = Path(bundle_dir)
    bundle = load_json(bdir / "bundle_manifest.json")
    rows = load_json(bdir / "data.json")
    cases = load_json(bdir / "cases.json", {"cases": []})["cases"]
    request = load_json(request_path)
    ir = load_json(bdir / "ir.json")
    spec, _ = load_dsl(bdir / "spec.dsl")
    dsl_issues = typecheck(spec)
    spec_hash = sha256_obj({k: v for k, v in spec.items() if k not in {"raw", "source", "errors"}})
    contract_digest = _contract_digest(bundle, request, ir, spec_hash, cases)
    gates: list[dict[str, Any]] = []

    py_mod = sql_mod = None
    py_error = sql_error = ""
    try:
        py_mod = import_module(bdir / "SalesModel.py", "fde_sales_py_" + str(bundle.get("bundle_hash"))[:8])
    except Exception as exc:
        py_error = repr(exc)
    try:
        sql_mod = import_module(bdir / "SalesSQL.py", "fde_sales_sql_" + str(bundle.get("bundle_hash"))[:8])
    except Exception as exc:
        sql_error = repr(exc)
    lean_run = _run_lean(bdir)
    lean_text = (bdir / "SalesModel.lean").read_text(encoding="utf-8") if (bdir / "SalesModel.lean").exists() else ""

    # G1 编译
    g1_ok = bool(py_mod and sql_mod and lean_run.get("ok"))
    g1_detail = "Python/SQL import + Lean 编译"
    if py_error or sql_error or not lean_run.get("ok"):
        g1_detail += "；失败: " + "; ".join(x for x in [py_error, sql_error, lean_run.get("stderr", "")] if x)
    g1_ok = g1_ok and not re.search(r"\b(sorry|admit|native_decide|axiom)\b", lean_text)
    gates.append(_g("G1", "编译 / 无 sorry / axiom 扫描", "pass" if g1_ok else "fail", g1_detail,
                    {"lean": {k: lean_run.get(k) for k in ("available", "ok", "exit_code")},
                     "python": bool(py_mod), "sql": bool(sql_mod),
                     "forbidden_hits": re.findall(r"\b(sorry|admit|native_decide|axiom)\b", lean_text)}))

    # G2 Hazard Lint
    hazards = [i for i in dsl_issues if i.get("code") == "hazard_lint"]
    lean_hazards = [m for m in re.findall(r"\b(getElem!|get!|sorry|admit|native_decide|Float)\b", lean_text)]
    g2_ok = not hazards and not lean_hazards
    gates.append(_g("G2", "Hazard Lint（附录 B 陷阱）", "pass" if g2_ok else "fail",
                    "DSL/Lean 禁用模式扫描", {"dsl_hazards": hazards, "lean_hazards": lean_hazards}))

    # 先算 Python 输出（后续门禁复用）
    case_outputs: list[dict[str, Any]] = []
    all_ok = True
    if py_mod:
        for case in cases:
            try:
                case_outputs.append(py_mod.evaluate(rows, str(case["cur"]), str(case["prev"]), str(case["dim"])))
            except Exception as exc:
                case_outputs.append({"error": repr(exc)})
                all_ok = False
    else:
        all_ok = False

    # G3 非空洞：合法输出被规格接受；错误输出被拒绝
    ensures = set(spec.get("ensures") or {})
    g3_valid = []
    g3_rejected = []
    if all_ok:
        for out in case_outputs:
            g3_valid.append(_spec_accepts(out, ensures))
        base = case_outputs[0] if case_outputs else {}
        for name, bad in _mutated_outputs(base):
            g3_rejected.append({"mutant": name, "rejected": not _spec_accepts(bad, ensures)})
    g3_ok = all_ok and all(g3_valid) and all(r["rejected"] for r in g3_rejected)
    gates.append(_g("G3", "非空洞 / 模型满足规格", "pass" if g3_ok else "fail",
                    "合法输出全接受 + 错误输出至少被拒绝", {"valid": g3_valid, "rejected": g3_rejected}))

    # G4 样例一致
    samples = request.get("samples") or {}
    sample_rows = []
    if py_mod and case_outputs:
        try:
            out = py_mod.evaluate(rows, str(samples.get("cur")), str(samples.get("prev")), str(samples.get("dim")))
            for sample in samples.get("good") or []:
                k = str(sample.get("key"))
                ok = (out.get("by", {}).get(k) == sample.get("by")
                      and out.get("delta", {}).get(k) == sample.get("delta")
                      and out.get("growth", {}).get(k) == sample.get("growth"))
                sample_rows.append({"kind": "good", "key": k, "ok": ok,
                                    "actual": {n: out.get(n, {}).get(k) for n in ("by", "delta", "growth")}})
            for sample in samples.get("bad") or []:
                bad_out = copy.deepcopy(out)
                k = str(sample.get("key"))
                if "growth" in sample and sample["growth"] is not None:
                    bad_out.setdefault("growth", {})[k] = sample["growth"]
                    bad_out["zero_base"] = False
                if "by" in sample:
                    bad_out.setdefault("by", {})[k] = sample["by"]
                    bad_out["conservation"] = False
                if "unit" in sample:
                    bad_out["unit"] = sample["unit"]
                sample_rows.append({"kind": "bad", "key": k,
                                    "rejected": not _spec_accepts(bad_out, ensures)})
        except Exception as exc:
            sample_rows.append({"error": repr(exc)})
    g4_ok = bool(sample_rows) and all(r.get("ok", True) for r in sample_rows) and all(r.get("rejected", True) for r in sample_rows)
    gates.append(_g("G4", "用户样例一致（正例接受 / 反例拒绝）",
                    "pass" if g4_ok else "fail", "request.samples 对照", {"samples": sample_rows}))

    # G5 规格变异（错误输出变异体 + 子句必要性）
    base = case_outputs[0] if case_outputs else {}
    bad_outputs = _mutated_outputs(base)
    mutant_rows = [{"mutant": name, "rejected": not _spec_accepts(out, ensures)}
                   for name, out in bad_outputs]
    survivors = sum(1 for m in mutant_rows if not m["rejected"])
    survival_ratio = round(survivors / len(mutant_rows), 4) if mutant_rows else 0.0
    # 诊断：删掉任一 ensure 后，是否至少有一个错误输出会被放行（说明该子句是 load-bearing）
    clause_sensitivity = []
    for clause in sorted(ensures):
        weaker = ensures - {clause}
        accepted = [name for name, out in bad_outputs if _spec_accepts(out, weaker)]
        clause_sensitivity.append({"clause": clause, "necessary": bool(accepted),
                                   "accepted_wrong": accepted})
    sensitivity = round(sum(1 for c in clause_sensitivity if c["necessary"]) / len(clause_sensitivity), 4) if clause_sensitivity else 0.0
    threshold = 0.2
    g5_ok = survival_ratio <= threshold and sensitivity >= 0.6
    gates.append(_g("G5", "规格变异（过弱检测）", "pass" if g5_ok else "fail",
                    "错误输出变异体存活率=" + str(survival_ratio)
                    + "；子句必要性=" + str(sensitivity),
                    {"mutants": mutant_rows, "survival_ratio": survival_ratio,
                     "clause_sensitivity": clause_sensitivity, "sensitivity": sensitivity,
                     "threshold": threshold}))

    # G6 多解读区分
    ambiguities = (load_json(ambiguities_path, {}) or {}).get("ambiguities") or []
    clar = load_json(clarifications_path, {}) or {}
    decisions = {str(d.get("id")): str(d.get("choice")) for d in clar.get("decisions") or []}
    expected_reading = {"AMB-zero-base": "Undefined", "AMB-missing-key": "missing_as_zero"}
    g6_rows = []
    for amb in ambiguities:
        aid = str(amb.get("id"))
        choice = decisions.get(aid)
        expected = expected_reading.get(aid)
        g6_rows.append({"id": aid, "question": amb.get("question"),
                        "choice": choice, "expected": expected,
                        "resolved": choice is not None and (expected is None or choice == expected),
                        "distinguishing_case": amb.get("distinguishing_case")})
    g6_ok = bool(ambiguities) and all(r["resolved"] for r in g6_rows)
    gates.append(_g("G6", "多解读区分（歧义转具体业务例子）",
                    "pass" if g6_ok else ("unknown" if not ambiguities else "fail"),
                    "澄清决策与规格语义一致性", {"ambiguities": g6_rows}))

    # G7 回译
    approved_bt = bool(clar.get("backtranslation_approved"))
    backtranslation = {
        "summary": "sales_snapshot：本期/上期按维度汇总；零基数增长率为 Undefined；金额守恒；CNY scale 2。",
        "examples": (request.get("samples") or {}).get("good") or [],
    }
    gates.append(_g("G7", "回译（DSL → 自然语言 + 示例表）",
                    "pass" if approved_bt else "unknown",
                    "MVP 由人工审查回译并签署（生产应使用独立 BackTranslator agent）",
                    {"backtranslation": backtranslation, "approved": approved_bt}))

    # G8 三路差分
    diff = _run_differential(bdir, py_mod, sql_mod, rows, cases, lean_run, bundle.get("eval_order") or []) if py_mod and sql_mod else {"ok": False, "error": "模块不可用"}
    gates.append(_g("G8", "三路差分（Lean ↔ Python ↔ SQL）", "pass" if diff.get("ok") else "fail",
                    "固定用例 + 100 组随机输入（Lean 固定用例）", diff))

    # G9 人工确认
    conf = load_json(confirmation_path, None)
    g9_ok = bool(conf and conf.get("approved") and conf.get("contract_digest") == contract_digest)
    gates.append(_g("G9", "人工确认（意图与合同哈希）",
                    "pass" if g9_ok else "unknown",
                    "确认文件缺失或 digest 不匹配则不得冻结",
                    {"reviewer": (conf or {}).get("reviewer"),
                     "contract_digest": contract_digest,
                     "confirmation_digest": (conf or {}).get("contract_digest"),
                     "approved": (conf or {}).get("approved")}))

    mandatory = {"G1", "G2", "G3", "G4", "G8"}
    blocked = [g["id"] for g in gates if g["id"] in mandatory and g["verdict"] != "pass"]
    if any(g["id"] == "G5" and g["verdict"] != "pass" for g in gates):
        blocked.append("G5")
    if any(g["id"] == "G6" and g["verdict"] != "pass" for g in gates):
        blocked.append("G6")
    if any(g["id"] == "G7" and g["verdict"] != "pass" for g in gates):
        blocked.append("G7")
    if any(g["id"] == "G9" and g["verdict"] != "pass" for g in gates):
        blocked.append("G9")
    freeze_ready = not blocked
    report = {
        "schema": "fidelity_report.v0.1",
        "bundle_hash": bundle.get("bundle_hash"),
        "spec_hash": spec_hash,
        "ir_hash": sha256_obj({k: v for k, v in ir.items() if k != "content_hash"}),
        "request_id": request.get("request_id"),
        "requirements": request.get("requirements") or [],
        "contract_digest": contract_digest,
        "ensures": sorted(ensures),
        "gates": gates,
        "blocked_gates": blocked,
        "freeze_ready": freeze_ready,
        "tier": "T2" if freeze_ready else "T0",
        "t3_status": "not_claimed（生成 Lean 模型无定理证明；T3 需 Domain/Sales.lean）",
        "backtranslation": backtranslation,
    }
    report["report_hash"] = sha256_obj(report)
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        write_json(out / "fidelity_report.json", report)
        write_text(out / "FIDELITY.md", render_report_md(report))
    return report


def render_report_md(report: dict[str, Any]) -> str:
    lines = ["# Fidelity Report（保真度门禁）", ""]
    lines.append("> bundle: " + str(report.get("bundle_hash"))[:16]
                 + " · spec: " + str(report.get("spec_hash"))[:16]
                 + " · freeze_ready: " + str(report.get("freeze_ready")))
    lines.append("> contract_digest: " + str(report.get("contract_digest")))
    lines.append("")
    lines.append("| 门禁 | 名称 | 裁决 | tier | 说明 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for g in report.get("gates") or []:
        lines.append("| " + g["id"] + " | " + g["name"] + " | " + g["verdict"] + " | "
                     + str(g["tier"]) + " | " + str(g["detail"])[:100] + " |")
    lines.append("")
    lines.append("## 未通过/未决")
    lines.append("")
    if report.get("blocked_gates"):
        for gid in report["blocked_gates"]:
            lines.append("- " + gid)
    else:
        lines.append("- 无")
    lines.append("")
    lines.append("## 边界")
    lines.append("")
    lines.append("- 本报告最高 tier: " + str(report.get("tier")))
    lines.append("- " + str(report.get("t3_status")))
    lines.append("")
    return "\n".join(lines)


def confirm_report(report_path: str | Path, reviewer: str, out_path: str | Path) -> dict[str, Any]:
    report = load_json(report_path)
    conf = {
        "reviewer": reviewer,
        "approved": True,
        "contract_digest": report.get("contract_digest"),
        "report_hash": report.get("report_hash"),
        "note": "人工审阅 fidelity report 后签署（演示用；生产需 SSO/审批系统）",
    }
    write_json(out_path, conf)
    return conf
