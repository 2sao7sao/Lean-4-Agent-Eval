"""lean_eval.lean_runner — 调用真实 Lean 内核验证候选证明。

信任边界设计（重要）：
    候选代码先编译成模块（Candidate.olean），再由**独立的可信审计文件**（Audit.lean）
    导入该模块并执行 #check / #print axioms。这样候选代码里的任何 #print/#eval 输出
    都无法伪造公理审计结果（此前同文件审计的漏洞已修复）。
    候选编译期仍可能执行 IO（#eval 等），因此静态审计默认禁止 #eval/run_cmd/#exit，
    正式评估应在容器/bwrap 中运行（详见 docs/04 `8 与 docs/07 评审记录）。

Lean 4.35.0 实测事实（详见 docs/06）：
* 诊断输出到 stdout，error 时退出码 1，仅 warning 时退出码 0；
* --json 每行一个 JSON 消息（severity/data/pos/fileName/kind）；
* #print axioms 输出 "'t' depends on axioms: [...]" 或 "'t' does not depend on any axioms"；
* lean -o Candidate.olean Candidate.lean 可生成模块，供审计文件 import。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .extract import extract_imports, find_theorem_decl, strip_import_lines
from .models import Candidate, Check
from .util import classify_error, truncate

DIAG_RE = re.compile(r"^(?P<file>[^:\n]+?):(?P<line>\d+):(?P<col>\d+):\s*(?P<sev>error|warning|info):\s*(?P<msg>.*)$")
AXIOM_DEPENDS_RE = re.compile(r"depends on axioms:\s*\[(?P<axioms>[^\]]*)\]")
AXIOM_NONE_RE = re.compile(r"does not depend on any axioms")
SEVERITY_MAP = {"error": "error", "warning": "warning", "info": "info", "information": "info"}

CANDIDATE_MODULE = "Candidate"
AUDIT_MODULE = "Audit"


@dataclass
class LeanRun:
    """一次 Lean 内核检查的完整记录（候选编译 + 独立审计），可写入报告与证书。"""

    command: list[str]
    file_text: str
    audit_command: list[str] = field(default_factory=list)
    audit_file_text: str = ""
    ran: bool = False
    ok: bool = False
    exit_code: int | None = None
    audit_exit_code: int | None = None
    timed_out: bool = False
    audit_ok: bool = False
    duration_sec: float = 0.0
    audit_duration_sec: float = 0.0
    stdout: str = ""
    stderr: str = ""
    audit_stdout: str = ""
    audit_stderr: str = ""
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    audit_diagnostics: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    audit_messages: list[dict[str, Any]] = field(default_factory=list)
    axioms: list[str] | None = None
    axiom_line: str = ""
    check_output: str = ""
    theorems: list[str] = field(default_factory=list)
    error_kind: str | None = None
    skipped_reason: str | None = None
    repeat_consistent: bool | None = None
    lean_version: str = ""
    json_mode: bool = True

    def to_dict(self, include_output: bool = True, max_output: int = 8000) -> dict[str, Any]:
        out: dict[str, Any] = {
            "command": self.command,
            "audit_command": self.audit_command,
            "ran": self.ran,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "audit_exit_code": self.audit_exit_code,
            "audit_ok": self.audit_ok,
            "timed_out": self.timed_out,
            "duration_sec": round(self.duration_sec + self.audit_duration_sec, 3),
            "compile_duration_sec": round(self.duration_sec, 3),
            "audit_duration_sec": round(self.audit_duration_sec, 3),
            "axioms": self.axioms,
            "axiom_line": self.axiom_line,
            "theorems": self.theorems,
            "error_kind": self.error_kind,
            "repeat_consistent": self.repeat_consistent,
            "lean_version": self.lean_version,
            "json_mode": self.json_mode,
            "check_output": self.check_output,
            "diagnostics": self.diagnostics[:20],
            "audit_diagnostics": self.audit_diagnostics[:20],
        }
        if self.skipped_reason:
            out["skipped_reason"] = self.skipped_reason
        if include_output:
            out["stdout"] = truncate(self.stdout, max_output)
            out["stderr"] = truncate(self.stderr, max_output)
            out["audit_stdout"] = truncate(self.audit_stdout, max_output)
            out["audit_stderr"] = truncate(self.audit_stderr, max_output)
            out["file_text"] = self.file_text
            out["audit_file_text"] = self.audit_file_text
        return out


class LeanUnavailable(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 环境发现
# ---------------------------------------------------------------------------

def _elan_bin() -> Path:
    return Path.home() / ".elan" / "bin"


def find_lean(cfg: dict[str, Any]) -> str | None:
    lean_cfg = cfg.get("lean") or {}
    bin_name = str(lean_cfg.get("bin") or "lean")
    p = Path(bin_name)
    if p.is_absolute():
        return str(p) if p.is_file() else None
    found = shutil.which(bin_name)
    if found:
        return found
    for candidate in (_elan_bin() / bin_name, Path("/usr/local/bin") / bin_name):
        if candidate.is_file():
            return str(candidate)
    return None


def find_lake(cfg: dict[str, Any]) -> str | None:
    found = shutil.which("lake")
    if found:
        return found
    candidate = _elan_bin() / "lake"
    if candidate.is_file():
        return str(candidate)
    return None


def _version_of(exe: str, args: list[str]) -> tuple[str, bool]:
    try:
        proc = subprocess.run([exe] + args, capture_output=True, text=True, timeout=20)
        text = (proc.stdout or proc.stderr or "").strip()
        return text, proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return "", False


def doctor(cfg: dict[str, Any]) -> dict[str, Any]:
    """检查 Lean 后端可用性（供 CLI doctor / 报告使用）。"""
    lean_path = find_lean(cfg)
    lake_path = find_lake(cfg)
    out: dict[str, Any] = {
        "available": bool(lean_path),
        "lean_path": lean_path,
        "lean_version": "",
        "lake_available": bool(lake_path),
        "lake_path": lake_path,
        "lake_version": "",
    }
    if lean_path:
        version, ok = _version_of(lean_path, ["--version"])
        out["lean_version"] = version if ok else ""
        out["lean_version_ok"] = ok
    if lake_path:
        version, ok = _version_of(str(lake_path), ["--version"])
        out["lake_available"] = ok
        out["lake_version"] = version if ok else ""
    import sys
    out["python"] = sys.version.split()[0]
    return out


# ---------------------------------------------------------------------------
# 文件组装：候选模块 + 独立审计文件
# ---------------------------------------------------------------------------

def assemble_candidate_file(task: dict[str, Any], candidate: Candidate,
                            cfg: dict[str, Any]) -> tuple[str, list[str]]:
    """组装候选模块文件：imports + prelude + 候选代码（不含任何审计命令）。

    返回 (文件内容, 待审计定理名列表)。
    """
    lean_spec = task.get("lean") or {}
    lean_cfg = cfg.get("lean") or {}
    imports: list[str] = []
    for mod in list(lean_cfg.get("imports") or []) + list(lean_spec.get("imports") or []):
        if mod and mod not in imports:
            imports.append(mod)
    for mod in extract_imports(candidate.text):
        if mod not in imports:
            imports.append(mod)
    body = strip_import_lines(candidate.text)
    prelude = str(lean_spec.get("prelude") or "").strip()

    theorem = str(lean_spec.get("theorem_name") or "").strip()
    theorems: list[str] = []
    if theorem and find_theorem_decl(body, theorem):
        theorems.append(theorem)

    parts: list[str] = []
    if imports:
        parts.append("\n".join("import " + m for m in imports))
    if prelude:
        parts.append(prelude)
    parts.append(body)
    return "\n\n".join(parts).strip() + "\n", theorems


def build_audit_file(theorems: list[str]) -> str:
    """可信审计文件：导入候选模块，执行 #check 与 #print axioms。

    候选代码不在该文件中重放，因此候选无法伪造审计输出。
    """
    lines = ["import " + CANDIDATE_MODULE, ""]
    for theorem in theorems:
        lines.append("#check @" + theorem)
    for theorem in theorems:
        lines.append("#print axioms " + theorem)
    return "\n".join(lines).strip() + "\n"


# ---------------------------------------------------------------------------
# 进程执行
# ---------------------------------------------------------------------------

def _make_preexec(cpu_limit: int, mem_mb: int):
    def _preexec() -> None:
        try:
            import resource
            if cpu_limit:
                resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit + 5))
            if mem_mb:
                limit = int(mem_mb) * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
            resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024 * 1024, 32 * 1024 * 1024))
        except (ImportError, ValueError, OSError):
            pass

    return _preexec


def _run_process(cmd: list[str], cwd: str, timeout_sec: float,
                 env: dict[str, str], cpu_limit: int = 0, mem_mb: int = 0) -> dict[str, Any]:
    started = time.time()
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace", env=env, start_new_session=True,
            preexec_fn=_make_preexec(cpu_limit, mem_mb) if os.name == "posix" else None,
        )
    except OSError as exc:
        return {"ran": False, "exit_code": None, "stdout": "", "stderr": str(exc),
                "timed_out": False, "duration_sec": 0.0, "error": str(exc)}
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            stdout, stderr = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            stdout, stderr = "", ""
    return {
        "ran": True,
        "exit_code": proc.returncode,
        "stdout": stdout or "",
        "stderr": stderr or "",
        "timed_out": timed_out,
        "duration_sec": time.time() - started,
    }


# ---------------------------------------------------------------------------
# 输出解析：优先 --json 结构化消息，回退到文本诊断格式
# ---------------------------------------------------------------------------

def _parse_messages(stdout: str, stderr: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or "severity" not in obj:
            continue
        pos = obj.get("pos") or {}
        messages.append({
            "severity": SEVERITY_MAP.get(str(obj.get("severity")), str(obj.get("severity"))),
            "message": str(obj.get("data") or obj.get("message") or ""),
            "line": pos.get("line"),
            "col": pos.get("column"),
            "kind": obj.get("kind") or "",
            "fileName": obj.get("fileName") or "",
            "raw_severity": str(obj.get("severity") or ""),
        })
    return messages


def _parse_diagnostics(stdout: str, stderr: str) -> list[dict[str, Any]]:
    messages = _parse_messages(stdout, stderr)
    if messages:
        return [{
            "file": m.get("fileName", ""),
            "line": m.get("line"),
            "col": m.get("col"),
            "severity": m["severity"],
            "message": m["message"],
            "kind": m.get("kind", ""),
            "stream": "stdout",
        } for m in messages]
    diags: list[dict[str, Any]] = []
    for stream, text in (("stdout", stdout), ("stderr", stderr)):
        for line in (text or "").splitlines():
            m = DIAG_RE.match(line.strip())
            if m:
                diags.append({
                    "file": m.group("file"),
                    "line": int(m.group("line")),
                    "col": int(m.group("col")),
                    "severity": m.group("sev"),
                    "message": m.group("msg"),
                    "stream": stream,
                })
            elif diags and line.startswith((" ", "\t")) and line.strip():
                diags[-1]["message"] += "\n" + line.strip()
    return diags


def _message_texts(messages: list[dict[str, Any]], stdout: str, stderr: str) -> list[tuple[str, str]]:
    if messages:
        return [(m["severity"], m["message"]) for m in messages]
    out: list[tuple[str, str]] = []
    for line in (stdout or "").splitlines():
        out.append(("", line))
    for line in (stderr or "").splitlines():
        out.append(("", line))
    return out


def _parse_axioms(messages: list[dict[str, Any]], stdout: str, stderr: str) -> tuple[list[str] | None, str]:
    for _severity, text in _message_texts(messages, stdout, stderr):
        for line in str(text).splitlines():
            if "depends on axioms:" in line:
                m = AXIOM_DEPENDS_RE.search(line)
                if m:
                    raw = [a.strip() for a in m.group("axioms").split(",") if a.strip()]
                    return raw, line.strip()
            if AXIOM_NONE_RE.search(line):
                return [], line.strip()
    return None, ""


def _parse_check_output(messages: list[dict[str, Any]], stdout: str, theorem: str = "") -> str:
    candidates: list[str] = []
    for _severity, text in _message_texts(messages, stdout, ""):
        for line in str(text).splitlines():
            if theorem and line.strip().startswith(theorem + " : "):
                candidates.append(line.strip())
            elif " : " in line and ("∀" in line or "→" in line or line.strip().startswith("theorem ")):
                candidates.append(line.strip())
    return "\n".join(candidates[:5])


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def _base_cmd(lean_path: str, lake_path: str | None, use_lake: bool,
              json_mode: bool, extra_args: list[str]) -> list[str]:
    if use_lake and lake_path:
        cmd = [lake_path, "env", "lean"]
    else:
        cmd = [lean_path]
    if json_mode:
        cmd.append("--json")
    cmd.extend(extra_args)
    return cmd


def run_lean_candidate(task: dict[str, Any], candidate: Candidate,
                       cfg: dict[str, Any]) -> LeanRun:
    """编译候选模块并执行独立公理审计；永不抛出（错误都记录在 LeanRun 里）。"""
    lean_cfg = cfg.get("lean") or {}
    lean_spec = task.get("lean") or {}
    lean_path = find_lean(cfg)
    file_text, theorems = assemble_candidate_file(task, candidate, cfg)
    audit_text = build_audit_file(theorems) if theorems else ""
    if not lean_path:
        return LeanRun(command=[], file_text=file_text, audit_file_text=audit_text,
                       theorems=theorems, skipped_reason="未找到 Lean 可执行文件（lean）")
    version, _ = _version_of(lean_path, ["--version"])
    timeout_sec = float(lean_cfg.get("timeout_sec") or 120)
    repeat = max(1, int(lean_cfg.get("repeat") or 1))
    json_mode = bool(lean_cfg.get("json", True))
    extra_args = list(lean_cfg.get("extra_args") or [])
    env = dict(os.environ)
    env.update({str(k): str(v) for k, v in (lean_cfg.get("env") or {}).items()})
    lean_dir = str(Path(lean_path).parent)
    env["PATH"] = lean_dir + os.pathsep + env.get("PATH", "")
    use_lake = bool(lean_cfg.get("use_lake_env"))
    project_dir = lean_cfg.get("project_dir")
    lake_path = find_lake(cfg)
    lake_lean_path = ""
    if use_lake and project_dir and lake_path:
        # 实验性：用 lake 项目的 LEAN_PATH（例如 Mathlib 依赖）给普通 lean 调用提供搜索路径
        try:
            probe = subprocess.run([lake_path, "env", "printenv", "LEAN_PATH"],
                                   cwd=str(Path(project_dir).resolve()),
                                   capture_output=True, text=True, timeout=60)
            if probe.returncode == 0:
                lake_lean_path = probe.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            lake_lean_path = ""
    cpu_limit = int(lean_cfg.get("cpu_limit_sec") or 0)
    mem_mb = int(lean_cfg.get("memory_mb") or 0)
    runs: list[LeanRun] = []

    for _attempt in range(repeat):
        tmpdir = tempfile.mkdtemp(prefix="lean_eval_")
        project_files: list[Path] = []
        try:
            workdir = tmpdir
            cand_path = Path(tmpdir) / (CANDIDATE_MODULE + ".lean")
            audit_path = Path(tmpdir) / (AUDIT_MODULE + ".lean")
            audit_file_text = audit_text
            audit_file_arg = AUDIT_MODULE + ".lean"
            cand_file_arg = CANDIDATE_MODULE + ".lean"
            cand_path.write_text(file_text, encoding="utf-8")

            compile_env = dict(env)
            lean_path_entries = workdir + ((os.pathsep + lake_lean_path) if lake_lean_path else "")
            prev_lp = compile_env.get("LEAN_PATH", "")
            compile_env["LEAN_PATH"] = lean_path_entries + ((os.pathsep + prev_lp) if prev_lp else "")
            base_cmd = _base_cmd(lean_path, lake_path, False, json_mode, extra_args)
            compile_cmd = base_cmd + ["-o", CANDIDATE_MODULE + ".olean", cand_file_arg]
            proc = _run_process(compile_cmd, workdir, timeout_sec, compile_env, cpu_limit, mem_mb)
            if json_mode and not proc["timed_out"]:
                combined_out = proc["stderr"] + proc["stdout"]
                if any(k in combined_out.lower() for k in ("unknown option", "unrecognized", "unknown argument")):
                    json_mode = False
                    base_cmd = _base_cmd(lean_path, lake_path, False, json_mode, extra_args)
                    compile_cmd = base_cmd + ["-o", CANDIDATE_MODULE + ".olean", cand_file_arg]
                    proc = _run_process(compile_cmd, workdir, timeout_sec, compile_env, cpu_limit, mem_mb)
            compile_diags = _parse_diagnostics(proc["stdout"], proc["stderr"])
            compile_messages = _parse_messages(proc["stdout"], proc["stderr"])
            compile_errors = [d for d in compile_diags if d["severity"] == "error"]
            compile_ok = bool(proc["ran"]) and not proc["timed_out"] and not compile_errors
            error_kind = None
            if proc["timed_out"]:
                error_kind = "timeout"
            elif compile_errors:
                error_kind = classify_error(compile_errors[0]["message"])
            elif proc["exit_code"] not in (0, None):
                error_kind = classify_error(proc["stderr"] or proc["stdout"])

            audit_proc: dict[str, Any] = {"ran": False, "exit_code": None, "stdout": "", "stderr": "",
                                          "timed_out": False, "duration_sec": 0.0}
            audit_diags: list[dict[str, Any]] = []
            audit_messages: list[dict[str, Any]] = []
            axioms: list[str] | None = None
            axiom_line = ""
            check_output = ""
            audit_ok = False
            if compile_ok and theorems:
                audit_path.write_text(audit_file_text, encoding="utf-8")
                audit_base = _base_cmd(lean_path, lake_path, False, json_mode, extra_args)
                audit_cmd = audit_base + [audit_file_arg]
                audit_env = dict(env)
                prev = audit_env.get("LEAN_PATH", "")
                audit_env["LEAN_PATH"] = workdir + ((os.pathsep + prev) if prev else "")
                if lake_lean_path:
                    audit_env["LEAN_PATH"] += os.pathsep + lake_lean_path
                audit_proc = _run_process(audit_cmd, workdir, timeout_sec, audit_env, cpu_limit, mem_mb)
                audit_diags = _parse_diagnostics(audit_proc["stdout"], audit_proc["stderr"])
                audit_messages = _parse_messages(audit_proc["stdout"], audit_proc["stderr"])
                audit_errors = [d for d in audit_diags if d["severity"] == "error"]
                audit_ok = bool(audit_proc["ran"]) and not audit_proc["timed_out"] and not audit_errors
                axioms, axiom_line = _parse_axioms(audit_messages, audit_proc["stdout"], audit_proc["stderr"])
                check_output = _parse_check_output(audit_messages, audit_proc["stdout"],
                                                   theorems[0] if theorems else "")
            run = LeanRun(
                command=compile_cmd,
                file_text=file_text,
                audit_command=(audit_base + [audit_file_arg]) if (compile_ok and theorems) else [],
                audit_file_text=audit_file_text,
                ran=bool(proc["ran"]),
                ok=bool(compile_ok and (not theorems or (audit_ok and axioms is not None))),
                exit_code=proc["exit_code"],
                audit_exit_code=audit_proc["exit_code"] if (compile_ok and theorems) else None,
                timed_out=bool(proc["timed_out"]),
                audit_ok=bool(audit_ok),
                duration_sec=proc["duration_sec"],
                audit_duration_sec=audit_proc["duration_sec"] if (compile_ok and theorems) else 0.0,
                stdout=proc["stdout"],
                stderr=proc["stderr"],
                audit_stdout=audit_proc["stdout"],
                audit_stderr=audit_proc["stderr"],
                diagnostics=compile_diags,
                audit_diagnostics=audit_diags,
                messages=compile_messages,
                audit_messages=audit_messages,
                axioms=axioms,
                axiom_line=axiom_line,
                check_output=check_output,
                theorems=theorems,
                error_kind=error_kind,
                lean_version=version,
                json_mode=json_mode,
            )
            runs.append(run)
        finally:
            for p in project_files:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            shutil.rmtree(tmpdir, ignore_errors=True)

    first = runs[0]
    if len(runs) > 1:
        def signature(r: LeanRun) -> str:
            return json.dumps({
                "ok": r.ok, "exit": r.exit_code, "axioms": r.axioms,
                "errors": [d["message"] for d in r.diagnostics if d["severity"] == "error"],
                "audit_errors": [d["message"] for d in r.audit_diagnostics if d["severity"] == "error"],
            }, sort_keys=True, ensure_ascii=False)
        first.repeat_consistent = all(signature(r) == signature(first) for r in runs[1:])
        first.duration_sec = max(r.duration_sec for r in runs)
        first.audit_duration_sec = max(r.audit_duration_sec for r in runs)
    return first


def evaluate_lean(task: dict[str, Any], candidate: Candidate,
                  cfg: dict[str, Any]) -> tuple[LeanRun, list[Check]]:
    """执行 Lean 内核检查（候选编译 + 独立审计）并产出硬门禁 Check。"""
    lean_cfg = cfg.get("lean") or {}
    lean_spec = task.get("lean") or {}
    run = run_lean_candidate(task, candidate, cfg)
    checks: list[Check] = []

    if not run.ran:
        checks.append(Check(
            "lean.available", "lean", "error", False,
            "Lean 不可用：" + str(run.skipped_reason),
            {"skipped_reason": run.skipped_reason},
        ))
        return run, checks

    if run.timed_out:
        checks.append(Check(
            "lean.compile", "lean", "error", False,
            "Lean 编译超时（>" + str(lean_cfg.get("timeout_sec")) + "s）",
            {"timeout_sec": lean_cfg.get("timeout_sec"), "error_kind": "timeout"},
        ))
    else:
        errors = [d for d in run.diagnostics if d["severity"] == "error"]
        details: dict[str, Any] = {"exit_code": run.exit_code, "n_errors": len(errors),
                                   "error_kind": run.error_kind or "", "json_mode": run.json_mode}
        if errors:
            details["first_error"] = errors[0]["message"]
            details["first_error_location"] = str(errors[0]["line"]) + ":" + str(errors[0]["col"])
        compile_ok = run.ran and not errors
        checks.append(Check(
            "lean.compile", "lean", "error", compile_ok,
            "Lean 编译通过" if compile_ok else "Lean 编译失败（" + str(len(errors)) + " 个 error）",
            details,
        ))

    if run.theorems:
        if run.axioms is None:
            audit_errors = [d for d in run.audit_diagnostics if d["severity"] == "error"]
            details = {"theorems": run.theorems, "audit_ok": run.audit_ok,
                       "audit_exit_code": run.audit_exit_code}
            if audit_errors:
                details["first_audit_error"] = audit_errors[0]["message"]
                details["first_audit_error_location"] = str(audit_errors[0]["line"]) + ":" + str(audit_errors[0]["col"])
            checks.append(Check(
                "lean.axioms", "lean", "error", False,
                "无法完成公理审计：独立审计文件编译失败或未输出 #print axioms（候选可能未定义该定理）",
                details,
            ))
        else:
            allowed = set(lean_spec.get("allowed_axioms") or lean_cfg.get("allowed_axioms") or [])
            if lean_cfg.get("forbid_sorry_axiom", True):
                allowed -= {"sorryAx"}
            unexpected = [a for a in run.axioms if a not in allowed]
            passed = not unexpected
            checks.append(Check(
                "lean.axioms", "lean", "error", passed,
                "公理审计通过（依赖: " + (", ".join(run.axioms) if run.axioms else "无") + "）"
                if passed else "公理审计失败：出现未授权公理 " + ", ".join(unexpected),
                {"axioms": run.axioms, "allowed_axioms": sorted(allowed), "unexpected": unexpected},
            ))
    else:
        checks.append(Check(
            "lean.axioms", "lean", "warning", True,
            "任务未指定定理名或候选未包含该定理，跳过公理审计", {"skipped": True},
        ))

    if run.repeat_consistent is not None:
        checks.append(Check(
            "lean.reproducible", "lean", "error", bool(run.repeat_consistent),
            "重复编译结果一致" if run.repeat_consistent else "重复编译结果不一致（非确定性）",
            {"repeat": int(lean_cfg.get("repeat") or 1)},
        ))

    return run, checks
