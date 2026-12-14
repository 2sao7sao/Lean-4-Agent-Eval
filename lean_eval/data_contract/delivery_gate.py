"""Lean release check on ordered, version-bound receipts.

Checks the supplied claims, not the provenance of the evidence behind them.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ..lean_runner import find_lake
from ..util import canonical_json, sha256_file, sha256_obj

FORMAL = Path(__file__).resolve().parents[2] / "formal"
MODEL = "Lean4AgentEval/Delivery.lean"
ADAPTER = "Checks/Delivery.lean"


def identity() -> dict[str, str]:
    try:
        return {name: sha256_file(FORMAL / name)
                for name in (MODEL, ADAPTER, "lean-toolchain", "lakefile.toml", "lake-manifest.json")}
    except OSError as exc:
        raise ValueError("找不到完整的交付验证器，请使用含 formal 目录的源码检出") from exc


def verify(contract_hash: str, candidate_hash: str, planned: list[str], receipts: list[dict]) -> dict:
    """Require exactly one passing receipt in plan order for each unique case.

    A rejected release returns accepted=False. Malformed evidence or a failed
    checker raises ValueError, so an execution error cannot authorize release.
    """
    files = identity()
    lake = find_lake({})
    if not lake:
        raise ValueError("交付需要 Lake，不能跳过 Lean 检查")
    payload = {"contract_hash": contract_hash, "candidate_hash": candidate_hash,
               "planned": planned, "receipts": receipts}
    env = os.environ.copy()
    env.pop("LEAN_PATH", None)
    env.pop("ELAN_TOOLCHAIN", None)
    for args, stdin in ((["build", "Lean4AgentEval.Delivery"], ""),
                        (["env", "lean", "--run", ADAPTER], canonical_json(payload) + "\n")):
        try:
            proc = subprocess.run([lake, *args], cwd=FORMAL, input=stdin, encoding="utf-8",
                                  capture_output=True, timeout=120, env=env)
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise ValueError("Lean 交付检查未完成") from exc
        if proc.returncode:
            raise ValueError("Lean 交付检查失败 " + (proc.stderr or proc.stdout)[-500:])
    result = json.loads(proc.stdout)
    if not isinstance(result, dict) or set(result) != {"accepted"} or type(result["accepted"]) is not bool:
        raise ValueError("Lean 交付检查返回了无效结果")
    if files != identity():
        raise ValueError("运行中 Lean 交付检查器发生变化")
    return {**result, "files": files, "input_hash": sha256_obj(payload),
            "toolchain": (FORMAL / "lean-toolchain").read_text().strip(),
            "scope": "exactly one pass per planned case in order, bound to contract and candidate"}
