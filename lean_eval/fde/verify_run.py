"""M3 运行时验证：真实 agent 产物 + trace → Receipt v2 / Verdict v2。

边界：
* 运行时检查用 bundle 中的 Python/SQL 参考 + PPTX 抽取（TCB）；
* T3 来自 Domain/Sales.lean 的模型定理，不表示每次运行被 Lean 内核证明；
* runner 记录输入与产物摘要，verifier 在载入参考实现前复核证据。摘要不认证提交者身份。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..util import sha256_file, sha256_obj, write_json
from .compiler import import_module
from .pptx import extract_pptx, verify_facts
from .runner import input_hashes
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
    deps = t3.get("dependencies") or []
    deps_ok = bool(deps) and all(
        (root / "formal" / dep["module"]).is_file()
        and sha256_file(root / "formal" / dep["module"]) == dep.get("sha256") for dep in deps)
    audited = (t3.get("axiom_audit") or {}).get("ok") is True
    ok = actual == t3.get("file_hash") and t3.get("status") == "proved" and deps_ok and audited
    theorems = set(t3.get("theorems") or [])
    required = {"conservation", "zero_base"}
    return {
        "tier": "T3" if ok and required.issubset(theorems) else "T2",
        "available": True,
        "file_hash_ok": actual == t3.get("file_hash"),
        "dependencies_ok": deps_ok, "axiom_audit_ok": audited,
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
        checker_version="fde-verifier.v0.3",
        diagnostic=diagnostic,
    )


def _reference_analysis(expected: dict[str, Any]) -> dict[str, Any]:
    """Use the input-derived reference for both JSON and slide checks."""
    groups = {}
    for key, cur in expected["by"].items():
        delta = expected["delta"][key]
        groups[key] = {"cur": cur, "prev": cur - delta, "delta": delta,
                       "growth": expected["growth"][key]}
    cur, prev = expected["total_cur"], expected["total_prev"]
    return {"keys": groups, "totals": {"cur": cur, "prev": prev, "delta": cur - prev}}


def _matches(actual: Any, expected: dict[str, Any]) -> bool:
    # A missing field is different from explicit null. True is not one cent.
    return isinstance(actual, dict) and all(
        k in actual and type(actual[k]) is type(value) and actual[k] == value
        for k, value in expected.items()
    )


def _evidence_issues(contract_path, contract, run_dir, run, bundle, manifest):
    """Validate the recorded run before executing or parsing its bundled files."""
    if run.get("run_hash") != sha256_obj({k: v for k, v in run.items() if k != "run_hash"}):
        return ["run_hash"]
    issues = []
    if run.get("exit_code") != 0:
        issues.append("agent_exit")
    if run.get("contract_sha256") != sha256_file(contract_path):
        issues.append("contract_file")
    body = {k: v for k, v in contract.items() if k != "frozen_at"}
    body["contract_hash"] = contract.get("base_contract_hash", "")
    if contract.get("contract_hash") != sha256_obj(body):
        issues.append("contract_hash")
    digest = sha256_obj({k: v for k, v in manifest.items() if k != "bundle_hash"})
    if digest != contract.get("bundle_hash") or digest != manifest.get("bundle_hash"):
        issues.append("bundle_hash")
    for name in ("SalesModel.py", "SalesSQL.py", "sales.sql", "SalesModel.lean"):
        path = bundle / name
        if not path.is_file() or sha256_file(path) != manifest.get("files", {}).get(name):
            issues.append("bundle/" + name)
    source = run.get("input", {})
    recorded = source.get("files") or {}
    if (not source.get("dir") or not {"task.json", "data.csv"} <= recorded.keys()
            or input_hashes(Path(source["dir"])) != recorded):
        issues.append("input")
    trace_path = run_dir / "trace.jsonl"
    if not trace_path.is_file() or sha256_file(trace_path) != run.get("trace", {}).get("sha256"):
        return issues + ["trace"]
    events = _read_trace(trace_path)
    for name in ("analysis.json", "report.pptx"):
        path = run_dir / "artifacts" / name
        recorded_hash = run.get("artifacts", {}).get(name, {}).get("sha256")
        trace_hashes = [e.get("sha256") for e in events if e.get("event") == "artifact" and e.get("path") == name]
        if not path.is_file() or sha256_file(path) != recorded_hash or trace_hashes != [recorded_hash]:
            issues.append("artifacts/" + name)
    return issues


def _save_report(report, out_dir):
    report["verification_hash"] = sha256_obj(report)
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        write_json(out / "verify_report.json", report)
        write_json(out / "receipts.json", {"receipts": report["receipts"]})
    return report


def verify_run(contract_path: str | Path, run_dir: str | Path, bundle_dir: str | Path,
               out_dir: str | Path | None = None, repo_root: str | Path = ".") -> dict[str, Any]:
    contract = json.loads(Path(contract_path).read_text(encoding="utf-8"))
    run = json.loads((Path(run_dir) / "run.json").read_text(encoding="utf-8"))
    bundle = Path(bundle_dir)
    manifest = json.loads((bundle / "bundle_manifest.json").read_text(encoding="utf-8"))
    contract_hash = str(contract.get("contract_hash"))
    issues = _evidence_issues(contract_path, contract, Path(run_dir), run, bundle, manifest)
    if issues:
        return _save_report({
            "schema": "run_verification.v0.1", "contract_hash": contract_hash,
            "run_hash": run.get("run_hash"), "bundle_hash": manifest.get("bundle_hash"),
            "trace": {"complete": False}, "artifact_checks": {}, "evidence_issues": issues,
            "receipts": [], "verdict": evaluate_v2(contract_hash, contract.get("requirements") or [], {}),
            "model_evidence": {"tier": "T0", "available": False},
            "tier_summary": {"runtime": "T0", "model": "T0"},
        }, out_dir)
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
    if not isinstance(analysis, dict):
        analysis = {}
    pptx_facts = extract_pptx(pptx_path) if pptx_path.is_file() else {"slide_count": 0, "numbers": [], "all_text": ""}

    ref = import_module(bundle / "SalesModel.py", "fde_verify_ref_" + contract_hash[:8])
    expected = _reference_analysis(ref.evaluate(rows, task.get("cur"), task.get("prev"), task.get("dim")))
    pptx_check = verify_facts(expected, pptx_facts)
    required = expected["keys"]
    submitted = analysis.get("keys")
    groups = submitted if isinstance(submitted, dict) else {}
    key_issues = {
        "missing_keys": sorted(required.keys() - groups.keys()),
        "extra_keys": sorted(groups.keys() - required.keys()),
        "invalid_keys": sorted(k for k in required.keys() & groups.keys()
                               if not _matches(groups[k], required[k])),
    }
    key_ok = bool(required) and not any(key_issues.values())
    totals_ok = bool(rows) and _matches(analysis.get("totals"), expected["totals"])
    conservation_ok = analysis.get("conservation") is True and totals_ok and key_ok and (
        sum(item["delta"] for item in groups.values()) == expected["totals"]["delta"]
    )
    zero_base_ok = analysis.get("zero_base") is True and key_ok and all(
        groups[k]["growth"] is None for k, item in required.items() if item["prev"] == 0
    )
    checks: dict[str, Any] = {}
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
    if not global_ok or pptx_check["verdict"] != "unknown":
        checks["R5"] = pptx_check["ok"] and global_ok
    checks["R6"] = approval_ok and global_ok

    receipts = []
    for req in contract.get("requirements") or []:
        rid = str(req.get("id"))
        if rid not in checks:
            continue  # evaluate_v2 returns unknown when a check has no receipt.
        diag = {"checks": checks, "missing_pptx_numbers": pptx_check.get("missing_numbers"),
                "trace_complete": trace_complete, **key_issues}
        if rid == "R5":
            diag["pptx_group_table"] = pptx_check["group_table"]
        receipts.append(_receipt(req, checks[rid], contract_hash, evidence_base, diag))
    result = evaluate_v2(contract_hash, contract.get("requirements") or [],
                         {r.check_id: r for r in receipts})
    model = _t3_evidence(contract, Path(repo_root))
    report = {
        "schema": "run_verification.v0.1", "evidence_issues": [],
        "run_hash": run.get("run_hash"),
        "contract_hash": contract_hash,
        "bundle_hash": manifest.get("bundle_hash"),
        "trace": {"complete": trace_complete, "events": len(trace), "tool_calls": run.get("trace", {}).get("tool_calls")},
        "artifact_checks": {"analysis_present": analysis_path.is_file(),
                            "pptx_present": pptx_path.is_file(),
                            "pptx_facts": pptx_check,
                            "keys_ok": key_ok, **key_issues, "totals_ok": totals_ok,
                            "conservation_ok": conservation_ok, "zero_base_ok": zero_base_ok,
                            "unit_ok": unit_ok, "approval_before_send": approval_ok},
        "receipts": [r.to_dict() for r in receipts],
        "verdict": result,
        "model_evidence": model,
        "tier_summary": {"runtime": "T2", "model": model.get("tier")},
    }
    return _save_report(report, out_dir)
