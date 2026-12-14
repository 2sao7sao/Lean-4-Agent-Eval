"""T3 领域证明检查与合同挂载。

Lake 构建依赖后，独立导入编译结果，按 Lean 给出的传递公理依赖检查。
合同挂载：把 domain proof 作为模型的 T3 证据写入新合同版本（runtime receipt 仍 T2，
因为 T3 描述模型/规格性质，不描述单次运行）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import load_config
from ..lean_runner import find_lake
from ..util import sha256_file, sha256_obj, write_json
from .ir import load_json

FORBIDDEN = ("sorry", "admit", "native_decide")

TASKLIB_MODULES = [
    "TaskLib/Core/Provenance.lean",
    "TaskLib/Core/GuardedFSM.lean",
    "TaskLib/Algebra/Conservation.lean",
]


ALLOWED_AXIOMS = {"propext", "Quot.sound", "Classical.choice"}


class ProofError(ValueError):
    pass


def _lake(lake, formal, *args, extra_path=None):
    env = os.environ.copy()
    env.pop("LEAN_PATH", None)
    if extra_path:
        env["LEAN_PATH"] = str(extra_path)  # Only the isolated, newly compiled module.
    return subprocess.run([lake, *args], cwd=formal, env=env, capture_output=True,
                          text=True, timeout=300)


def build_tasklib(formal: Path, lake: str) -> dict[str, Any]:
    proc = _lake(lake, formal, "build", "TaskLib")
    if proc.returncode:
        raise ProofError("TaskLib 构建失败 " + (proc.stdout + proc.stderr)[-2000:])
    return {"modules": [{"module": name, "sha256": sha256_file(formal / name)}
                        for name in TASKLIB_MODULES]}


def _audit_domain(formal, lake, text, theorems):
    # The candidate's stdout is never used as evidence for its own axiom audit.
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        src = tmp / "DomainUnderReview.lean"
        src.write_text(text, encoding="utf-8")
        proc = _lake(lake, formal, "env", "lean", "--root=" + str(tmp),
                     "-o", str(src.with_suffix(".olean")), str(src))
        if proc.returncode:
            return proc, {"ok": False, "reason": "compile failed"}
        audit = _lake(lake, formal, "env", "lean", "Checks/Audit.lean", extra_path=tmp)
    records = [s.removeprefix("DOMAIN_AUDIT ") for s in audit.stdout.splitlines()
               if s.startswith("DOMAIN_AUDIT ")]
    if audit.returncode or len(records) != 1:
        return proc, {"ok": False, "reason": "independent audit failed",
                      "diagnostic": (audit.stdout + audit.stderr)[-1000:]}
    facts = dict(json.loads(records[0]))
    names = set(theorems)
    reported = {n: sorted(ds) for n, ds in facts.items() if n.rsplit(".", 1)[-1] in names}
    missing = names - {n.rsplit(".", 1)[-1] for n in reported}
    unexpected = {a for ds in facts.values() for a in ds} - ALLOWED_AXIOMS
    return proc, {"ok": bool(names) and not missing and not unexpected,
                  "checked_declarations": len(facts), "theorems": reported, "missing": sorted(missing),
                  "allowed": sorted(ALLOWED_AXIOMS), "unexpected": sorted(unexpected)}


def check_domain_proof(path: str | Path, out_path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path).resolve()
    if not p.is_file():
        raise ProofError("domain proof 不存在: " + str(p))
    text = p.read_text(encoding="utf-8")
    lake = find_lake(load_config())
    if not lake:
        raise ProofError("需要 Lake 和 formal/lean-toolchain 指定的 Lean")
    formal = Path.cwd().resolve() / "formal"
    tasklib = build_tasklib(formal, lake)
    forbidden_hits = [w for w in FORBIDDEN if re.search(r"\b" + w + r"\b", text)]
    theorems = re.findall(r"^\s*(?:theorem|lemma)\s+([A-Za-z0-9_']+)", text, re.M)
    proc, audit = _audit_domain(formal, lake, text, theorems)
    passed = proc.returncode == 0 and audit["ok"] and not forbidden_hits
    try:
        rel = p.relative_to(Path.cwd().resolve())
    except ValueError:
        rel = p
    proof = {
        "schema": "domain_proof.v0.2", "axiom_audit": audit,
        "domain_file": str(rel),
        "file_hash": sha256_file(p),
        "compile": {"ok": proc.returncode == 0, "exit_code": proc.returncode,
                    "stdout": proc.stdout[-3000:], "stderr": proc.stderr[-3000:]},
        "forbidden_hits": forbidden_hits,
        "theorems": theorems,
        "tier": "T3" if passed else "T0",
        "status": "proved" if passed else "failed",
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "lean": {"lake": lake, "toolchain": (formal / "lean-toolchain").read_text().strip()},
        "tasklib": tasklib,
    }
    proof["proof_hash"] = sha256_obj({k: v for k, v in proof.items() if k != "checked_at"})
    if out_path:
        write_json(out_path, proof)
    return proof


def attach_proof(contract_path: str | Path, proof_path: str | Path,
                 out_path: str | Path) -> dict[str, Any]:
    contract = load_json(contract_path)
    proof = load_json(proof_path)
    expected_hash = sha256_obj({k: v for k, v in proof.items() if k not in {"checked_at", "proof_hash"}})
    if (proof.get("status") != "proved" or proof.get("tier") != "T3"
            or proof.get("schema") != "domain_proof.v0.2" or proof.get("proof_hash") != expected_hash
            or (proof.get("axiom_audit") or {}).get("ok") is not True):
        raise ProofError("proof 未通过 T3 检查，不能挂载")
    attached = dict(contract)
    attached["base_contract_hash"] = contract.get("contract_hash")
    attached["t3"] = {
        "status": "proved",
        "tier": "T3",
        "domain_file": proof.get("domain_file"),
        "file_hash": proof.get("file_hash"),
        "proof_hash": proof.get("proof_hash"),
        "axiom_audit": proof["axiom_audit"],
        "dependencies": proof["tasklib"]["modules"],
        "theorems": proof.get("theorems") or [],
        "note": "T3 描述模型/规格性质；运行时回执仍按 T2 记录",
    }
    attached["model_evidence_tier"] = "T3"
    attached["contract_hash"] = sha256_obj({k: v for k, v in attached.items() if k != "frozen_at"})
    write_json(out_path, attached)
    return attached
