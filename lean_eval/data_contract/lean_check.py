"""Opt-in checked integer rows. JSON data never becomes Lean source."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ..lean_runner import find_lake
from ..util import sha256_file, sha256_obj

FORMAL = Path(__file__).resolve().parents[2] / "formal"
MODEL = "Lean4AgentEval/DataContract.lean"
ADAPTER = "Checks/DataContract.lean"


def identity():
    if not (FORMAL / MODEL).is_file():
        raise ValueError("需要仓库中的 formal 目录，请在源码检出下使用可编辑安装")
    return {name: sha256_file(FORMAL / name)
            for name in (MODEL, ADAPTER, "lean-toolchain", "lakefile.toml", "lake-manifest.json")}


def verify(reference, candidate, derived, expected_identity=None):
    files = identity()
    if expected_identity is not None and files != expected_identity:
        raise ValueError("Lean 验收器与合同记录的版本不一致")
    lake = find_lake({})
    if not lake:
        raise ValueError("此项验收需要 Lake，无法跳过 Lean 检查")
    payload = {"reference": reference, "candidate": candidate, "derived": derived}
    env = os.environ.copy()
    env.pop("LEAN_PATH", None)
    env.pop("ELAN_TOOLCHAIN", None)
    for args, stdin in ((["build", "Lean4AgentEval.DataContract"], ""),
                        (["env", "lean", "--run", ADAPTER], json.dumps(payload, ensure_ascii=False) + "\n")):
        try:
            proc = subprocess.run([lake, *args], cwd=FORMAL, input=stdin, encoding="utf-8",
                                  capture_output=True, timeout=120, env=env)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Lean 检查超时，未完成验收") from exc
        if proc.returncode:
            raise ValueError("Lean 检查未执行成功 " + (proc.stderr or proc.stdout)[-500:])
    result = json.loads(proc.stdout)
    if (not isinstance(result, dict) or result.get("reference_valid") is not True
            or result.get("missing_row_rejected") is not True or type(result.get("accepted")) is not bool):
        raise ValueError("Lean 未能确认参考值、派生公式或漏行反例")
    return {**result, "files": files, "input_hash": sha256_obj(payload),
            "toolchain": (FORMAL / "lean-toolchain").read_text().strip(),
            "scope": "integer rows and declared +/- rules on this snapshot only"}
