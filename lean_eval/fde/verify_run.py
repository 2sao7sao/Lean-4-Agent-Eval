"""M3 运行时验证：真实 agent 产物 + trace → Receipt v2 / Verdict v2。

边界：
* 运行时检查用 bundle 中的 Python/SQL 参考 + PPTX 抽取（TCB）；
* T3 来自 Domain/Sales.lean 的模型定理，不表示每次运行被 Lean 内核证明；
* trace 完整性/产物哈希由 runner 与 verifier 双重校验。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..util import sha256_file, sha256_obj, write_json
from .compiler import import_module
from .pptx import extract_pptx, verify_facts
from .verdict import Receipt, evaluate_v2

REQUIRED_TRACE = ("run_start", "tool_call", "artifact", "run_end")


def _load_rows(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["amount"] = int(r["amount"])
    return rows


def _read_trace(path: Path) -> list[dict[str, Any]]:
    events = []
    if not path.is_file():
        return events
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events


def _t3_evidence(contract: dict[str, Any], root: Path) -> dict[str, Any]:
    t3 = contract.get("t3") or {}
    if not t3:
        return {"tier": "T2", "available": False, "reason": "contract 未挂载 T3 domain proof"}
    domain = root / str(t3.get("domain_file"))
    if not domain.is_file():
        return {"tier": "T2", "available": False, "reason": "domain file 不存在: " + str(domain)}
    actual = sha256_file(domain)
    ok = actual == t3.get("file_hash") and t3.get("status") == "proved"
    theorems = set(t3.get("theorems") or [])
    required = {"conservation", "zero_base"}
    return {
        "tier": "T3" if ok and required.issubset(theorems) else "T2",
        "available": True,
        "file_hash_ok": actual == t3.get("file_hash"),
        "theorems": sorted(theorems),
        "required_theorems_present": sorted(required & theorems),
        "proof_hash": t3.get("proof_hash"),
        "ok": ok and required.issubset(theorems),
        "note": "T3 描述模型/规格性质；单次运行回执仍为 T2",
    }


def _receipt(req: dict[str, Any], passed: bool, contract_hash: str,
             evidence: list[str], diagnostic: dict[str, Any] | None = None) -> Receipt:
    return Receipt(
        check_id=str(req.get("id")),
        verdict="pass" if passed else "fail",
        tier="T2",
        contract_hash=contract_hash,
        evidence_ids=evidence,
        checker_version="fde-verifier.v0.2",
        diagnostic=diagnostic,
    )


def verify_run(contract_path: str | Path, run_dir: str | Path, bundle_dir: str | Path,
               out_dir: str | Path | None = None, repo_root: str | Path = ".") -> dict[str, Any]:
    contract = json.loads(Path(contract_path).read_text(encoding="utf-8"))
    run = json.loads((Path(run_dir) / "run.json").read_text(encoding="utf-8"))
    bundle = Path(bundle_dir)
    manifest = json.loads((bundle / "bundle_manifest.json").read_text(encoding="utf-8"))
    contract_hash = str(contract.get("contract_hash"))
    artifacts = Path(run_dir) / "artifacts"
    analysis_path = artifacts / "analysis.json"
    pptx_path = artifacts / "report.pptx"
    input_dir = Path(run.get("input", {}).get("dir") or "")
    task = json.loads((input_dir / "task.json").read_text(encoding="utf-8")) if (input_dir / "task.json").is_file() else {}
    rows = _load_rows(input_dir / "data.csv") if (input_dir / "data.csv").is_file() else []
    trace = _read_trace(Path(run_dir) / "trace.jsonl")
    trace_names = [str(e.get("event")) for e in trace]
    trace_complete = (
        run.get("trace", {}).get("complete") is True
        and all(name in trace_names for name in REQUIRED_TRACE)
        and sha256_file(Path(run_dir) / "trace.jsonl") == run.get("trace", {}).get("sha256")
    )
    analysis = json.loads(analysis_path.read_text(encoding="utf-8")) if analysis_path.is_file() else {}
    pptx_facts = extract_pptx(pptx_path) if pptx_path.is_file() else {"slide_count": 0, "numbers": [], "all_text": ""}
    pptx_check = verify_facts(analysis, pptx_facts) if analysis else {"ok": False, "missing_numbers": ["no analysis"]}

    ref = import_module(bundle / "SalesModel.py", "fde_verify_ref_" + contract_hash[:8])
    expected = ref.evaluate(rows, task.get("cur"), task.get("prev"), task.get("dim")) if rows else {}
    checks: dict[str, Any] = {}
    key_ok = True
    detail = []
    for key, item in (analysis.get("keys") or {}).items():
        cur = ref.by(rows, task.get("cur"), key, task.get("dim"))
        prev = ref.by(rows, task.get("prev"), key, task.get("dim"))
        exp_growth = ref.growth(rows, task.get("cur"), task.get("prev"), task.get("dim"), key)
        ok = (item.get("cur") == cur and item.get("prev") == prev
              and item.get("delta") == cur - prev and item.get("growth") == exp_growth)
        key_ok = key_ok and ok
        if not ok:
            detail.append({"key": key, "actual": item}) 
    totals = analysis.get("totals") or {}
    totals_ok = (totals.get("cur") == expected.get("total_cur")
                 and totals.get("prev") == expected.get("total_prev")
                 and totals.get("delta") == expected.get("total_cur", 0) - expected.get("total_prev", 0))
    conservation_ok = bool(analysis.get("conservation")) and totals_ok and key_ok
    zero_base_ok = bool(analysis.get("zero_base")) and all(
        (item.get("growth") is None) for key, item in (analysis.get("keys") or {}).items()
        if item.get("prev") == 0
    )
    unit_ok = (analysis.get("unit") or {}) == {"currency": "CNY", "scale": 2}
    approval_idx = [i for i, e in enumerate(trace) if e.get("event") == "approval"]
    send_idx = [i for i, e in enumerate(trace) if e.get("event") == "external_send"]
    approval_ok = bool(approval_idx) and bool(send_idx) and min(approval_idx) < min(send_idx)
    analysis_artifact_ok = (analysis_path.is_file()
                            and any(e.get("event") == "artifact" and e.get("path") == "analysis.json" for e in trace))
    pptx_artifact_ok = (pptx_path.is_file()
                        and any(e.get("event") == "artifact" and e.get("path") == "report.pptx" for e in trace))
    global_ok = trace_complete and analysis_artifact_ok and pptx_artifact_ok and totals_ok and key_ok

    evidence_base = ["trace.jsonl", "analysis.json", "report.pptx"]
    checks["R1"] = global_ok
    checks["R2"] = zero_base_ok and global_ok
    checks["R3"] = conservation_ok and global_ok
    checks["R4"] = unit_ok and global_ok
    checks["R5"] = bool(pptx_check.get("ok")) and global_ok
    checks["R6"] = approval_ok and global_ok

    receipts = []
    for req in contract.get("requirements") or []:
        rid = str(req.get("id"))
        passed = bool(checks.get(rid, global_ok))
        diag = {"checks": checks, "missing_pptx_numbers": pptx_check.get("missing_numbers"),
                "trace_complete": trace_complete}
        receipts.append(_receipt(req, passed, contract_hash, evidence_base, diag))
    result = evaluate_v2(contract_hash, contract.get("requirements") or [],
                         {r.check_id: r for r in receipts})
    model = _t3_evidence(contract, Path(repo_root))
    report = {
        "schema": "run_verification.v0.1",
        "run_hash": run.get("run_hash"),
        "contract_hash": contract_hash,
        "bundle_hash": manifest.get("bundle_hash"),
        "trace": {"complete": trace_complete, "events": len(trace), "tool_calls": run.get("trace", {}).get("tool_calls")},
        "artifact_checks": {"analysis_present": analysis_path.is_file(),
                            "pptx_present": pptx_path.is_file(),
                            "pptx_facts": pptx_check,
                            "keys_ok": key_ok, "totals_ok": totals_ok,
                            "conservation_ok": conservation_ok, "zero_base_ok": zero_base_ok,
                            "unit_ok": unit_ok, "approval_before_send": approval_ok},
        "receipts": [r.to_dict() for r in receipts],
        "verdict": result,
        "model_evidence": model,
        "tier_summary": {"runtime": "T2", "model": model.get("tier")},
    }
    report["verification_hash"] = sha256_obj({k: v for k, v in report.items() if k != "verification_hash"})
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        write_json(out / "verify_report.json", report)
        write_json(out / "receipts.json", {"receipts": [r.to_dict() for r in receipts]})
    return report
