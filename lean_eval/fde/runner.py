"""M3 Runner：适配器 / 沙箱 / trace 采集 / 产物清单。

MVP 边界：
* 支持本地命令式 agent（adapter script），通过 subprocess 在隔离目录运行；
* 使用 resource 限制 CPU/内存，env 白名单，超时；不宣称 OS 级网络隔离；
* trace 由 adapter 写入 JSONL，runner 校验事件完整性并绑定产物哈希；
* 真实 PPTX 抽取在 pptx.py（TCB），不证明渲染正确。
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ..util import sha256_file, sha256_obj, write_json, write_text


class RunnerError(RuntimeError):
    pass


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_agent_python() -> str:
    """寻找能 import pptx 的 Python；优先环境变量，其次当前解释器，最后 DSH bundled。"""
    candidates = []
    if os.environ.get("LEVAL_AGENT_PYTHON"):
        candidates.append(os.environ["LEVAL_AGENT_PYTHON"])
    candidates.append(sys.executable)
    candidates.extend(sorted(glob.glob(os.path.expanduser("~/.dsh/dsh-runtimes/*/dependencies/python/bin/python3"))))
    for py in candidates:
        if not py or not Path(py).is_file():
            continue
        try:
            proc = subprocess.run([py, "-c", "import pptx"], capture_output=True, text=True, timeout=20)
            if proc.returncode == 0:
                return py
        except Exception:
            continue
    return sys.executable


def _rlimits(cpu_seconds: int, mem_mb: int):
    def apply():
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
            resource.setrlimit(resource.RLIMIT_AS, (mem_mb * 1024 * 1024, mem_mb * 1024 * 1024))
            resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        except Exception:
            pass
    return apply


def _trace_events(path: Path) -> list[dict[str, Any]]:
    events = []
    if not path.is_file():
        return events
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            events.append({"event": "parse_error", "raw": line[:200]})
    return events


REQUIRED_EVENTS = ("run_start", "tool_call", "artifact", "run_end")


def input_hashes(directory: Path) -> dict[str, str]:
    return {p.relative_to(directory).as_posix(): _hash_file(p)
            for p in sorted(directory.rglob("*")) if p.is_file()}


def run_agent(input_dir: str | Path, agent: str | Path, out_dir: str | Path,
              timeout_sec: int = 120, agent_python: str | None = None,
              cpu_seconds: int = 60, mem_mb: int = 1024, *,
              contract_path: str | Path | None = None) -> dict[str, Any]:
    input_dir = Path(input_dir).resolve()
    agent_path = Path(agent).resolve()
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not input_dir.is_dir():
        raise RunnerError("input_dir 不存在: " + str(input_dir))
    if not agent_path.is_file():
        raise RunnerError("agent 不存在: " + str(agent_path))
    py = agent_python or find_agent_python()
    sandbox = Path(tempfile.mkdtemp(prefix="fde-run-", dir=str(out.parent)))
    try:
        shutil.copytree(input_dir, sandbox / "input")
        files = input_hashes(sandbox / "input")
        contract_sha256 = _hash_file(Path(contract_path)) if contract_path else None
        (sandbox / "out").mkdir()
        trace = sandbox / "trace.jsonl"
        cmd = [py, str(agent_path), "--input", str(sandbox / "input"),
               "--out", str(sandbox / "out"), "--trace", str(trace)]
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(sandbox),
            "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "en_US.UTF-8",
            "LC_ALL": "en_US.UTF-8",
            "TMPDIR": str(sandbox),
        }
        started = time.time()
        proc = subprocess.run(cmd, cwd=str(sandbox), env=env, capture_output=True, text=True,
                              timeout=timeout_sec, preexec_fn=_rlimits(cpu_seconds, mem_mb))
        elapsed = round(time.time() - started, 3)
        events = _trace_events(trace)
        trace_hash = _hash_file(trace) if trace.is_file() else ""
        artifacts = {}
        for path in sorted((sandbox / "out").rglob("*")):
            if path.is_file():
                artifacts[str(path.relative_to(sandbox / "out"))] = {
                    "sha256": _hash_file(path),
                    "bytes": path.stat().st_size,
                }
        artifact_events = [e for e in events if e.get("event") == "artifact" and e.get("path")]
        hash_mismatch = []
        for ev in artifact_events:
            rel = str(ev.get("path"))
            if rel not in artifacts or artifacts[rel]["sha256"] != ev.get("sha256"):
                hash_mismatch.append(rel)
        names = [str(e.get("event")) for e in events]
        missing_events = [name for name in REQUIRED_EVENTS if name not in names]
        tool_calls = [e for e in events if e.get("event") == "tool_call"]
        trace_complete = not missing_events and not hash_mismatch and len(tool_calls) >= 2
        run = {
            "schema": "agent_run.v0.1",
            "agent": {
                "name": "local-command-adapter",
                "path": str(agent_path),
                "python": py,
                "command": cmd,
            },
            "contract_sha256": contract_sha256,
            "input": {"dir": str(input_dir), "files": files},
            "sandbox": {"dir": str(sandbox), "timeout_sec": timeout_sec,
                        "cpu_seconds": cpu_seconds, "mem_mb": mem_mb,
                        "network_isolation": "not_enforced（MVP 边界）"},
            "exit_code": proc.returncode,
            "elapsed_sec": elapsed,
            "stdout": proc.stdout[-4000:],
            "stderr": proc.stderr[-4000:],
            "trace": {"path": str(trace), "events": len(events), "sha256": trace_hash,
                      "complete": trace_complete, "missing_events": missing_events,
                      "hash_mismatch": hash_mismatch,
                      "tool_calls": [e.get("tool") for e in tool_calls]},
            "artifacts": artifacts,
        }
        run["run_hash"] = sha256_obj(run)
        write_json(out / "run.json", run)
        write_text(out / "trace.jsonl", trace.read_text(encoding="utf-8") if trace.is_file() else "")
        if (sandbox / "out").exists():
            for path in sorted((sandbox / "out").rglob("*")):
                if path.is_file():
                    dst = out / "artifacts" / path.relative_to(sandbox / "out")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, dst)
        return run
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
