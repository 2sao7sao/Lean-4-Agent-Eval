"""T3 领域证明检查与合同挂载。

MVP 检查：Lean 编译通过、无 sorry/admit、扫描公理相关 token；提取 theorem 名与哈希。
合同挂载：把 domain proof 作为模型的 T3 证据写入新合同版本（runtime receipt 仍 T2，
因为 T3 描述模型/规格性质，不描述单次运行）。
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import load_config
from ..lean_runner import find_lean
from ..util import sha256_file, sha256_obj, write_json
from .ir import load_json

FORBIDDEN = ("sorry", "admit", "native_decide")

TASKLIB_MODULES = [
    "TaskLib/Core/Provenance.lean",
    "TaskLib/Core/GuardedFSM.lean",
    "TaskLib/Algebra/Conservation.lean",
]


def build_tasklib(formal_dir: str | Path, lean: str) -> dict[str, Any]:
    """编译 TaskLib 依赖为 .olean（增量：源文件更新才重编）。"""
    formal = Path(formal_dir)
    env = dict(os.environ)
    env["LEAN_PATH"] = str(formal)
    results = []
    for rel in TASKLIB_MODULES:
        src = formal / rel
        if not src.is_file():
            raise ProofError("TaskLib 源文件不存在: " + str(src))
        olean = src.with_suffix(".olean")
        if olean.is_file() and olean.stat().st_mtime >= src.stat().st_mtime:
            results.append({"module": rel, "olean": str(olean), "cached": True})
            continue
        proc = subprocess.run([lean, "-o", str(olean), str(src)], cwd=str(formal),
                              env=env, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            raise ProofError("TaskLib 编译失败 " + rel + ": " + (proc.stdout + proc.stderr)[-2000:])
        results.append({"module": rel, "olean": str(olean), "cached": False,
                        "stdout": proc.stdout[-1000:]})
    return {"modules": results, "lean_path": str(formal)}


class ProofError(ValueError):
    pass


def check_domain_proof(path: str | Path, out_path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path).resolve()
    if not p.is_file():
        raise ProofError("domain proof 不存在: " + str(p))
    text = p.read_text(encoding="utf-8")
    lean = find_lean(load_config())
    if not lean:
        raise ProofError("Lean 不可用")
    root = Path.cwd().resolve()
    formal = root / "formal"
    tasklib = build_tasklib(formal, lean)
    env = dict(os.environ)
    env["LEAN_PATH"] = str(formal)
    proc = subprocess.run([lean, str(p)], cwd=str(p.parent), env=env,
                          capture_output=True, text=True, timeout=300)
    forbidden_hits = [w for w in FORBIDDEN if re.search(r"\b" + w + r"\b", text)]
    theorems = re.findall(r"^\s*(?:theorem|lemma)\s+([A-Za-z0-9_']+)", text, re.M)
    try:
        rel = p.relative_to(Path.cwd().resolve())
    except ValueError:
        rel = p
    proof = {
        "schema": "domain_proof.v0.1",
        "domain_file": str(rel),
        "file_hash": sha256_file(p),
        "compile": {"ok": proc.returncode == 0, "exit_code": proc.returncode,
                    "stdout": proc.stdout[-3000:], "stderr": proc.stderr[-3000:]},
        "forbidden_hits": forbidden_hits,
        "theorems": theorems,
        "tier": "T3" if proc.returncode == 0 and not forbidden_hits else "T0",
        "status": "proved" if proc.returncode == 0 and not forbidden_hits else "failed",
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "lean": {"path": lean, "note": "MVP 检查为编译 + sorry 扫描；#print axioms 审计待接入"},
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
    if proof.get("status") != "proved" or proof.get("tier") != "T3":
        raise ProofError("proof 未通过 T3 检查，不能挂载")
    attached = dict(contract)
    attached["base_contract_hash"] = contract.get("contract_hash")
    attached["t3"] = {
        "status": "proved",
        "tier": "T3",
        "domain_file": proof.get("domain_file"),
        "file_hash": proof.get("file_hash"),
        "proof_hash": proof.get("proof_hash"),
        "theorems": proof.get("theorems") or [],
        "note": "T3 描述模型/规格性质；运行时回执仍按 T2 记录",
    }
    attached["model_evidence_tier"] = "T3"
    attached["contract_hash"] = sha256_obj({k: v for k, v in attached.items() if k != "frozen_at"})
    write_json(out_path, attached)
    return attached
