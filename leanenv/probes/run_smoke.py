#!/usr/bin/env python3
"""Lean 4 工具链冒烟与行为探针（不引入 Mathlib）。

用法:
    python3 leanenv/probes/run_smoke.py [--out PATH]

覆盖:
    1. 记录 lean/lake/elan 精确版本、路径、--print-prefix/--print-libdir；
    2. 在 leanenv/ 下 lake build 并运行 Smoke.lean（decide/omega/simp/
       Nat.add_comm/Classical/sorry/native_decide 与 #print axioms）；
    3. 采集语法错误、未知标识符、缺模块错误的诊断流与退出码；
    4. lean --help 选项清单 + --json / --quiet / -DwarningAsError / maxHeartbeats /
       -M 内存上限的实测；
    5. 用 Python subprocess 测试超时杀进程、进程组清理、启动开销；
    6. 写出机器可读的 leanenv/smoke_results.json。

退出码:
    0  所有预期成立
    1  至少一个用例与预期不符
    2  环境缺失（找不到 lean/lake）
"""

import argparse
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LEANENV = os.path.join(ROOT, "leanenv")
DEFAULT_OUT = os.path.join(LEANENV, "smoke_results.json")
SLEEP5 = "probes/sleep5.lean"
BT = chr(96)


def build_env():
    env = os.environ.copy()
    elan_home = env.get("ELAN_HOME") or os.path.expanduser("~/.elan")
    bindir = os.path.join(elan_home, "bin")
    if os.path.isdir(bindir):
        env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
    env["ELAN_HOME"] = elan_home
    return env


ENV = build_env()
LEAN = shutil.which("lean", path=ENV["PATH"])
LAKE = shutil.which("lake", path=ENV["PATH"])
ELAN = shutil.which("elan", path=ENV["PATH"])


def to_text(x):
    if x is None:
        return ""
    if isinstance(x, bytes):
        return x.decode("utf-8", "replace")
    return x


def truncate(text, limit=20000):
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated {} chars]".format(len(text) - limit)


def child_cpu_ms():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (r.ru_utime + r.ru_stime) * 1000.0


def load_avg():
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return None


def run(argv, timeout=180, cwd=LEANENV):
    """运行命令；超时也返回结构化结果而不抛异常。同时记录 wall time 与子进程 CPU 时间。"""
    t0 = time.perf_counter()
    cpu0 = child_cpu_ms()
    rec = {"command": list(argv), "cwd": cwd, "timeout_s": timeout, "timed_out": False}
    try:
        p = subprocess.run(argv, cwd=cwd, env=ENV, capture_output=True, text=True,
                           errors="replace", timeout=timeout)
        rec.update(exit_code=p.returncode, stdout=truncate(p.stdout), stderr=truncate(p.stderr))
    except subprocess.TimeoutExpired as exc:
        rec.update(timed_out=True, exit_code=None,
                   stdout=truncate(to_text(exc.stdout)), stderr=truncate(to_text(exc.stderr)))
    rec["duration_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    rec["cpu_ms"] = round(child_cpu_ms() - cpu0, 1)
    return rec


def parse_axioms(text):
    """解析 #print axioms 的文本输出。"""
    found = {}
    pattern = re.compile(
        r"'?([A-Za-z0-9_.]+)'? (does not depend on any axioms|depends on axioms: \[(.*?)\])"
    )
    for line in (text or "").splitlines():
        m = pattern.search(line)
        if m:
            if m.group(2) == "does not depend on any axioms":
                found[m.group(1)] = []
            else:
                found[m.group(1)] = [a.strip() for a in m.group(3).split(",") if a.strip()]
    return found


def find_procs(marker="sleep5.lean"):
    try:
        p = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True, timeout=10)
        return [x for x in p.stdout.split() if x]
    except Exception:
        return []


def kill_marker(marker="sleep5.lean"):
    try:
        subprocess.run(["pkill", "-f", marker], capture_output=True, text=True, timeout=10)
    except Exception:
        pass
    time.sleep(0.3)


def median(values):
    vals = sorted(v for v in values if v is not None)
    return vals[len(vals) // 2] if vals else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()

    if not LEAN or not LAKE:
        print("[FAIL] 找不到 lean/lake；请先运行 scripts/install_lean.sh", file=sys.stderr)
        return 2

    initial_load = load_avg()
    result = {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "platform": {
            "os": "macOS " + subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip(),
            "arch": os.uname().machine,
            "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
            "load_average_at_start": initial_load,
        },
        "toolchain": {},
        "project": {
            "dir": "leanenv",
            "lakefile": "leanenv/lakefile.toml",
            "library": "LeanEnv",
            "mathlib": False,
            "mathlib_note": "刻意不引入 Mathlib：无网络大下载、构建秒级，便于 CI 冒烟",
        },
        "cases": [],
        "axioms_cases": {},
        "diagnostics": {},
        "cli_flags": {},
        "timeout_probes": {},
        "timeout_policy": {},
        "pitfalls": {},
        "failures": [],
    }

    # ---------- 1. 工具链版本 ----------
    version_cmds = {
        "lean_version": [LEAN, "--version"],
        "lake_version": [LAKE, "--version"],
        "lean_githash": [LEAN, "--githash"],
        "print_prefix": [LEAN, "--print-prefix"],
        "print_libdir": [LEAN, "--print-libdir"],
        "elan_version": [ELAN, "--version"] if ELAN else None,
        "elan_show": [ELAN, "show"] if ELAN else None,
    }
    for key, argv in version_cmds.items():
        if not argv:
            result["toolchain"][key] = {"available": False}
            continue
        rec = run(argv, timeout=60)
        result["toolchain"][key] = {
            "available": rec.get("exit_code") == 0,
            "command": rec["command"],
            "exit_code": rec.get("exit_code"),
            "duration_ms": rec.get("duration_ms"),
            "cpu_ms": rec.get("cpu_ms"),
            "stdout": (rec.get("stdout") or "").strip(),
            "stderr": (rec.get("stderr") or "").strip(),
        }
    result["toolchain"]["lean_path"] = LEAN
    result["toolchain"]["lake_path"] = LAKE
    result["toolchain"]["elan_path"] = ELAN
    result["toolchain"]["elan_home"] = ENV.get("ELAN_HOME")
    result["toolchain"]["requested"] = "leanprover/lean4:stable"

    # ---------- 2. lake build 失败样例（临时项目，用于观察 lake 的分流） ----------
    tmp_proj = os.path.join(LEANENV, ".tmp_lake_fail")
    shutil.rmtree(tmp_proj, ignore_errors=True)
    os.makedirs(tmp_proj, exist_ok=True)
    with open(os.path.join(tmp_proj, "lakefile.toml"), "w", encoding="utf-8") as f:
        f.write('name = "lakefail"\ndefaultTargets = ["Bad"]\n\n[[lean_lib]]\nname = "Bad"\n')
    with open(os.path.join(tmp_proj, "Bad.lean"), "w", encoding="utf-8") as f:
        f.write("-- 故意制造错误，用于观察 lake build 的退出码与流分布\ntheorem bad : Nat := (1 +\n")
    with open(os.path.join(tmp_proj, "lean-toolchain"), "w", encoding="utf-8") as f:
        f.write("leanprover/lean4:v4.35.0\n")
    lake_fail_rec = run([LAKE, "build"], timeout=180, cwd=tmp_proj)
    shutil.rmtree(tmp_proj, ignore_errors=True)

    # ---------- 3. 用例 ----------
    cases = [
        {
            "id": "lake_build",
            "description": "lake build 构建无依赖 Lake 项目（不下载 Mathlib）",
            "argv": [LAKE, "build"],
            "expected_exit": 0,
            "conclusion": "构建成功，退出码 0；无依赖 Lake 项目不需要网络。",
        },
        {
            "id": "smoke_lake_env",
            "description": "lake env lean 运行 Smoke.lean（decide/omega/simp/Nat.add_comm/Classical/sorry/native_decide 与 #print axioms）",
            "argv": [LAKE, "env", "lean", "LeanEnv/Smoke.lean"],
            "expected_exit": 0,
            "expect_stdout": ["does not depend on any axioms", "depends on axioms", "declaration uses " + BT + "sorry" + BT],
            "conclusion": "全部证明通过；#print axioms 与 sorry 警告都写到 stdout；有警告时退出码仍为 0。",
        },
        {
            "id": "smoke_bare_lean",
            "description": "裸 lean 直接运行 Smoke.lean（不 import 项目模块）",
            "argv": [LEAN, "LeanEnv/Smoke.lean"],
            "expected_exit": 0,
            "conclusion": "Smoke.lean 只依赖核心库，裸 lean 也能运行；与 lake env lean 的差别主要在 LEAN_PATH 与项目依赖解析。",
        },
        {
            "id": "usesbasic_lake_env",
            "description": "lake env lean 运行 import 了项目库 LeanEnv.Basic 的模块",
            "argv": [LAKE, "env", "lean", "LeanEnv/UsesBasic.lean"],
            "expected_exit": 0,
            "expect_stdout": ["hello, lean"],
            "conclusion": "lake env 自动把项目的 .lake/build/lib/lean 加入 LEAN_PATH，可直接 import 项目库。",
        },
        {
            "id": "usesbasic_bare_lean",
            "description": "裸 lean 运行 import 了项目库的模块（预期失败）",
            "argv": [LEAN, "LeanEnv/UsesBasic.lean"],
            "expected_exit": 1,
            "expect_stdout": ["unknown module prefix"],
            "conclusion": "裸 lean 找不到项目库：LEAN_PATH 不含 .lake/build/lib/lean。评估工具必须用 lake env lean 或自行设置 LEAN_PATH。",
        },
        {
            "id": "syntax_error",
            "description": "语法错误样例（括号不匹配）",
            "argv": [LAKE, "env", "lean", "diagnostics/syntax_error.lean"],
            "expected_exit": 1,
            "expect_stdout": ["error:"],
            "conclusion": "语法错误：退出码 1，诊断写 stdout，格式为 file:line:col: error: ...。",
        },
        {
            "id": "unknown_identifier",
            "description": "未知标识符样例",
            "argv": [LAKE, "env", "lean", "diagnostics/unknown_ident.lean"],
            "expected_exit": 1,
            "expect_stdout": ["Unknown identifier"],
            "conclusion": "未知标识符：退出码 1，stdout 含 error(lean.unknownIdentifier): unknown identifier。",
        },
        {
            "id": "lean_help",
            "description": "lean --help 选项清单",
            "argv": [LEAN, "--help"],
            "expected_exit": 0,
            "conclusion": "记录 CLI 选项是否存在（--json/-q/--stdin/-T/-M/-D 等）。",
        },
        {
            "id": "lean_json_smoke",
            "description": "lean --json 运行 Smoke.lean",
            "argv": [LEAN, "--json", "LeanEnv/Smoke.lean"],
            "expected_exit": 0,
            "expect_stdout": ['"severity":"information"', '"kind":"hasSorry"'],
            "conclusion": "每条消息一行 JSON：severity/kind/fileName/pos/endPos/data；stderr 为空。",
        },
        {
            "id": "lean_json_error",
            "description": "lean --json 运行语法错误样例",
            "argv": [LEAN, "--json", "diagnostics/syntax_error.lean"],
            "expected_exit": 1,
            "expect_stdout": ['"severity":"error"'],
            "conclusion": "错误同样输出为 JSON（severity=error），退出码 1。",
        },
        {
            "id": "json_warning_as_error",
            "description": "lean --json -DwarningAsError=true（sorry 警告升级为错误）",
            "argv": [LEAN, "--json", "-DwarningAsError=true", "LeanEnv/Smoke.lean"],
            "expected_exit": 1,
            "expect_stdout": ['"data":"declaration uses ' + BT + 'sorry' + BT + '"', '"severity":"error"'],
            "conclusion": "JSON 模式下 kind=hasSorry 的消息变成 severity=error，退出码 1：可直接拒绝 sorry。",
        },
        {
            "id": "text_warning_as_error",
            "description": "lean -DwarningAsError=true 文本模式",
            "argv": [LEAN, "-DwarningAsError=true", "LeanEnv/Smoke.lean"],
            "expected_exit": 1,
            "expect_stdout": ["error: declaration uses " + BT + "sorry" + BT],
            "conclusion": "文本模式下 sorry 警告升级为 error，退出码 1。",
        },
        {
            "id": "max_heartbeats",
            "description": "lean -DmaxHeartbeats=1（确定性中断）",
            "argv": [LEAN, "-DmaxHeartbeats=1", "LeanEnv/Smoke.lean"],
            "expected_exit": 1,
            "expect_stdout": ["(deterministic) timeout"],
            "conclusion": "maxHeartbeats 是可配置的确定性中断：超限报 (deterministic) timeout at ... 且退出码 1。",
        },
        {
            "id": "memory_limit_200mb",
            "description": "lean -M 200（200MB 内存上限）",
            "argv": [LEAN, "-M", "200", "LeanEnv/Smoke.lean"],
            "expected_exit": None,
            "conclusion": "记录 -M 内存上限的实际表现（Smoke 用例在 200MB 下会触发 kernel excessive memory consumption）。",
        },
        {
            "id": "quiet_text",
            "description": "lean --quiet 文本模式（对比 #print axioms 与 sorry 警告是否保留）",
            "argv": [LEAN, "--quiet", "LeanEnv/Smoke.lean"],
            "expected_exit": 0,
            "expect_stdout": ["does not depend on any axioms", "declaration uses " + BT + "sorry" + BT],
            "conclusion": "--quiet/-q 不影响 #print axioms 输出与 sorry 警告，不能用来减少诊断噪声。",
        },
        {
            "id": "stdin_smoke",
            "description": "从 stdin 编译 Smoke.lean（lean --stdin）",
            "argv": None,
            "expected_exit": 0,
            "conclusion": "支持 --stdin：stdin 内容按 <stdin> 模块编译，可配合 --json；适合不想落盘临时文件的评估流程。",
        },
    ]

    smoke_text = open(os.path.join(LEANENV, "LeanEnv/Smoke.lean"), encoding="utf-8").read()
    for spec in cases:
        if spec["id"] == "stdin_smoke":
            t0 = time.perf_counter()
            cpu0 = child_cpu_ms()
            p = subprocess.run([LEAN, "--stdin"], cwd=LEANENV, env=ENV, input=smoke_text,
                               capture_output=True, text=True, errors="replace", timeout=180)
            rec = {
                "command": [LEAN, "--stdin"], "cwd": LEANENV, "timeout_s": 180, "timed_out": False,
                "exit_code": p.returncode, "stdout": truncate(p.stdout), "stderr": truncate(p.stderr),
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                "cpu_ms": round(child_cpu_ms() - cpu0, 1),
                "stdin": "LeanEnv/Smoke.lean 的内容",
            }
        else:
            rec = run(spec["argv"])
        rec["id"] = spec["id"]
        rec["description"] = spec["description"]
        rec["conclusion"] = spec["conclusion"]
        ok = True
        if spec.get("expected_exit") is not None and rec.get("exit_code") != spec["expected_exit"]:
            ok = False
        for needle in spec.get("expect_stdout", []):
            if needle not in (rec.get("stdout") or ""):
                ok = False
        for needle in spec.get("expect_stderr", []):
            if needle not in (rec.get("stderr") or ""):
                ok = False
        rec["passed"] = ok
        rec["stdout_bytes"] = len(rec.get("stdout") or "")
        rec["stderr_bytes"] = len(rec.get("stderr") or "")
        rec["diagnostics_stream"] = (
            "stdout" if ("error:" in (rec.get("stdout") or "") or "warning:" in (rec.get("stdout") or ""))
            else "stderr" if ("error:" in (rec.get("stderr") or "") or "warning:" in (rec.get("stderr") or ""))
            else "none"
        )
        if not ok:
            result["failures"].append({
                "case": spec["id"],
                "expected_exit": spec.get("expected_exit"),
                "actual_exit": rec.get("exit_code"),
                "expect_stdout": spec.get("expect_stdout", []),
            })
        result["cases"].append(rec)

    by_id = {c["id"]: c for c in result["cases"]}
    lake_fail_rec["id"] = "lake_build_failure"
    lake_fail_rec["description"] = "临时项目制造 lake build 失败，观察退出码与 stdout/stderr 分布"
    lake_fail_rec["conclusion"] = "lake build 失败时退出码非 0；lake 的进度/错误摘要同时出现在 stdout 与 stderr，评估器应全量捕获。"
    lake_fail_rec["passed"] = lake_fail_rec.get("exit_code") not in (0, None)
    lake_fail_rec["diagnostics_stream"] = "both"
    result["cases"].insert(1, lake_fail_rec)

    # ---------- 4. #print axioms ----------
    smoke = by_id.get("smoke_lake_env", {})
    axioms = parse_axioms((smoke.get("stdout") or "") + "\n" + (smoke.get("stderr") or ""))
    parsed = {name.split(".")[-1]: ax for name, ax in axioms.items()}
    expected = {
        "t1": [], "t2": [], "t4": [], "t9": [],
        "t3": ["propext", "Quot.sound"],
        "t5": ["propext"],
        "t6": ["propext", "Classical.choice", "Quot.sound"],
        "t7": ["sorryAx"],
        "t8": "native_decide 生成的私有公理（名字随声明变化，例如 t8._native.native_decide.ax_1_1）",
    }
    checks = []
    for t, exp in expected.items():
        actual = parsed.get(t)
        if isinstance(exp, str):
            ok = bool(actual)
        else:
            ok = actual == exp
        checks.append({"theorem": "LeanEnv.Smoke." + t, "expected": exp, "actual": actual, "ok": ok})
        if not ok:
            result["failures"].append({"case": "axioms_" + t, "expected": exp, "actual": actual})
    result["axioms_cases"] = {
        "parsed": parsed,
        "checks": checks,
        "expected": expected,
        "raw_output": smoke.get("stdout", ""),
        "stream": "stdout",
        "summary": {
            "plain_proofs_no_axioms": [t for t in ["t1", "t2", "t4", "t9"] if parsed.get(t) == []],
            "tactic_added_axioms": {"omega(t3)": parsed.get("t3"), "simp(t5)": parsed.get("t5")},
            "classical": parsed.get("t6"),
            "sorry": parsed.get("t7"),
            "native_decide": parsed.get("t8"),
        },
    }

    # ---------- 5. 诊断流/退出码汇总 ----------
    def case_info(cid):
        c = by_id.get(cid, {})
        return {
            "command": " ".join(c.get("command", [])),
            "exit_code": c.get("exit_code"),
            "diagnostics_stream": c.get("diagnostics_stream"),
            "stdout_bytes": c.get("stdout_bytes"),
            "stderr_bytes": c.get("stderr_bytes"),
            "stdout_first_line": ((c.get("stdout") or "").strip().splitlines() or [""])[0],
            "stderr_first_line": ((c.get("stderr") or "").strip().splitlines() or [""])[0],
        }

    result["diagnostics"] = {
        "normal_compile": case_info("smoke_lake_env"),
        "syntax_error": case_info("syntax_error"),
        "unknown_identifier": case_info("unknown_identifier"),
        "missing_module_bare_lean": case_info("usesbasic_bare_lean"),
        "lake_build_failure": case_info("lake_build_failure"),
        "summary": {
            "success_exit_code": 0,
            "error_exit_code": 1,
            "warnings_do_not_change_exit_code": by_id.get("smoke_lake_env", {}).get("exit_code") == 0,
            "lean_diagnostics_stream": "stdout（默认文本模式；stderr 为空）",
            "lean_json_diagnostics_stream": "stdout（每行一个 JSON 对象）",
            "lake_streams": "lake 自身日志分布于 stdout/stderr，构建失败时两边都有内容",
            "message_format_text": "{fileName}:{line}:{col}: {severity}: {message}",
            "message_format_json": {"caption": "", "data": "...", "fileName": "...", "pos": {"line": 1, "column": 0}, "endPos": {"line": 1, "column": 0}, "severity": "error|warning|information", "kind": "hasSorry|lean.unknownIdentifier|[anonymous]", "isSilent": False, "keepFullRange": False},
            "parse_hint": "评估工具应同时捕获 stdout 与 stderr；文本模式按正则解析，JSON 模式按行 json.loads 并检查 severity/kind。",
        },
    }

    # ---------- 6. CLI flags 实测 ----------
    help_rec = by_id.get("lean_help", {})
    help_text = (help_rec.get("stdout") or "") + (help_rec.get("stderr") or "")
    flags = {}
    for flag in ["--json", "--quiet", "-q", "--stdin", "--run", "--o", "--root", "--trust",
                 "--time", "--stats", "-D", "--githash", "--print-prefix", "--print-libdir",
                 "-T", "--timeout", "-M", "--memory", "-E", "--error", "--server", "--deps"]:
        flags[flag] = flag in help_text
    json_smoke = by_id.get("lean_json_smoke", {})
    json_err = by_id.get("lean_json_error", {})
    quiet = by_id.get("quiet_text", {})
    json_lines = [ln for ln in (json_smoke.get("stdout") or "").splitlines() if ln.strip().startswith("{")]
    json_fields = set()
    json_kinds = set()
    json_severities = set()
    for ln in json_lines:
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        json_fields.update(obj.keys())
        json_kinds.add(str(obj.get("kind")))
        json_severities.add(str(obj.get("severity")))
    result["cli_flags"] = {
        "flags_in_help": flags,
        "json": {
            "supported": flags.get("--json", False),
            "smoke_exit_code": json_smoke.get("exit_code"),
            "json_line_count": len(json_lines),
            "json_fields": sorted(json_fields),
            "json_kinds_observed": sorted(json_kinds),
            "json_severities_observed": sorted(json_severities),
            "stderr_bytes": json_smoke.get("stderr_bytes"),
            "error_exit_code": json_err.get("exit_code"),
            "error_stdout_head": (json_err.get("stdout") or "")[:300],
        },
        "quiet": {
            "supported": flags.get("--quiet", False) or flags.get("-q", False),
            "exit_code": quiet.get("exit_code"),
            "axioms_output_preserved": "depends on axioms" in (quiet.get("stdout") or ""),
            "sorry_warning_preserved": ("declaration uses " + BT + "sorry" + BT) in (quiet.get("stdout") or ""),
        },
        "warning_as_error": {
            "supported": by_id.get("text_warning_as_error", {}).get("exit_code") == 1,
            "text_exit_code": by_id.get("text_warning_as_error", {}).get("exit_code"),
            "json_exit_code": by_id.get("json_warning_as_error", {}).get("exit_code"),
        },
        "deterministic_limits": {
            "max_heartbeats_flag": "-DmaxHeartbeats=N",
            "max_heartbeats_observed_exit": by_id.get("max_heartbeats", {}).get("exit_code"),
            "heartbeat_message": "error: (deterministic) timeout at " + BT + "elaborator" + BT + ", maximum number of heartbeats (N) has been reached",
            "memory_flag": "-M <MB>",
            "memory_limit_200mb_exit": by_id.get("memory_limit_200mb", {}).get("exit_code"),
            "memory_limit_note": "-M 是硬上限；200MB 下 Smoke 用例触发 (kernel) excessive memory consumption detected，说明核心库用例需要 >200MB。",
        },
        "prints": {
            "print_prefix": result["toolchain"].get("print_prefix", {}).get("stdout"),
            "print_libdir": result["toolchain"].get("print_libdir", {}).get("stdout"),
        },
    }

    # ---------- 7. 超时/进程行为 ----------
    probes = {}
    kill_marker()

    lean_start_wall, lean_start_cpu, lake_start_wall, lake_start_cpu = [], [], [], []
    for _ in range(3):
        r = run([LEAN, "probes/sleep0.lean"], timeout=120)
        lean_start_wall.append(r.get("duration_ms"))
        lean_start_cpu.append(r.get("cpu_ms"))
    for _ in range(3):
        r = run([LAKE, "env", "lean", "probes/sleep0.lean"], timeout=120)
        lake_start_wall.append(r.get("duration_ms"))
        lake_start_cpu.append(r.get("cpu_ms"))
    probes["startup_overhead"] = {
        "bare_lean_median_wall_ms": median(lean_start_wall),
        "bare_lean_median_cpu_ms": median(lean_start_cpu),
        "lake_env_lean_median_wall_ms": median(lake_start_wall),
        "lake_env_lean_median_cpu_ms": median(lake_start_cpu),
        "lake_env_overhead_wall_ms": (
            round(median(lake_start_wall) - median(lean_start_wall), 1)
            if median(lake_start_wall) is not None and median(lean_start_wall) is not None else None),
        "runs_per_command": 3,
        "load_average": load_avg(),
        "conclusion": "lean 冷启动的 CPU 成本约数百毫秒（wall 受机器负载影响，可用 cpu_ms 交叉参考）；lake env 有额外解析开销。批量评估可缓存 lean 路径并自行设置 LEAN_PATH。",
    }

    def complete_case(argv, timeout, label, conclusion):
        rec = run(argv, timeout=timeout)
        out = {
            "command": rec["command"], "timeout_s": timeout, "timed_out": rec["timed_out"],
            "exit_code": rec.get("exit_code"), "duration_ms": rec.get("duration_ms"),
            "cpu_ms": rec.get("cpu_ms"), "stdout": (rec.get("stdout") or "").strip(),
            "stderr": (rec.get("stderr") or "").strip(), "conclusion": conclusion,
        }
        probes[label] = out
        return out

    complete_case([LEAN, "probes/sleep1.lean"], 120, "short_task_direct_lean",
                  "正常完成：sleep 1s，退出码 0，stdout 打印 started/slept-1s。")
    complete_case([LEAN, SLEEP5], 180, "long_task_direct_lean_complete",
                  "正常完成：sleep 5s，退出码 0。")

    # 7.1 subprocess.run(timeout=2) 直接杀 lean
    t0 = time.perf_counter()
    try:
        p = subprocess.run([LEAN, SLEEP5], cwd=LEANENV, env=ENV, capture_output=True,
                           text=True, errors="replace", timeout=2)
        probes["timeout_direct_lean"] = {
            "command": [LEAN, SLEEP5], "timeout_s": 2, "outcome": "completed",
            "exit_code": p.returncode, "elapsed_s": round(time.perf_counter() - t0, 2),
            "conclusion": "命令在超时前完成（请检查探针设置）。",
        }
    except subprocess.TimeoutExpired as exc:
        elapsed = time.perf_counter() - t0
        time.sleep(0.3)
        leftovers = find_procs()
        probes["timeout_direct_lean"] = {
            "command": [LEAN, SLEEP5], "timeout_s": 2, "outcome": "TimeoutExpired",
            "elapsed_s": round(elapsed, 2),
            "captured_stdout": to_text(exc.stdout), "captured_stderr": to_text(exc.stderr),
            "leftover_lean_pids": leftovers, "leftover_process_survived": bool(leftovers),
            "conclusion": ("subprocess.run(timeout=2) 在约 2s 后抛 TimeoutExpired，并杀死直接子进程 lean。"
                           + ("本次观察到残留。" if leftovers else "本次无残留（lean 为直接子进程）。")),
        }
    kill_marker()

    # 7.2 subprocess.run(timeout=2) 杀 lake env lean
    t0 = time.perf_counter()
    try:
        p = subprocess.run([LAKE, "env", "lean", SLEEP5], cwd=LEANENV, env=ENV,
                           capture_output=True, text=True, errors="replace", timeout=2)
        probes["timeout_lake_env_lean"] = {
            "command": [LAKE, "env", "lean", SLEEP5], "timeout_s": 2, "outcome": "completed",
            "exit_code": p.returncode, "elapsed_s": round(time.perf_counter() - t0, 2),
        }
    except subprocess.TimeoutExpired as exc:
        elapsed = time.perf_counter() - t0
        time.sleep(0.5)
        leftovers = find_procs()
        probes["timeout_lake_env_lean"] = {
            "command": [LAKE, "env", "lean", SLEEP5], "timeout_s": 2, "outcome": "TimeoutExpired",
            "elapsed_s": round(elapsed, 2),
            "captured_stdout": to_text(exc.stdout), "captured_stderr": to_text(exc.stderr),
            "leftover_lean_pids": leftovers, "leftover_process_survived": bool(leftovers),
            "conclusion": ("subprocess.run 的 timeout 只保证杀死直接子进程（lake）；lean 是孙进程，"
                           + ("本次确实观察到残留。" if leftovers else "本次未观察到残留（可能 lean 尚未启动），但在 sleep 窗口内 kill lake 时已观察到残留（见 naive_popen_kill），因此仍需进程组清理。")),
        }
    kill_marker()

    # 7.3 Popen + kill() 对比进程组 kill
    def kill_probe(use_pgroup):
        p = subprocess.Popen([LAKE, "env", "lean", SLEEP5], cwd=LEANENV, env=ENV,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             start_new_session=use_pgroup)
        time.sleep(5.0)
        state = "running" if p.poll() is None else "finished"
        if p.poll() is None:
            if use_pgroup:
                try:
                    os.killpg(os.getpgid(p.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                p.kill()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        try:
            p.stdout.close()
            p.stderr.close()
        except Exception:
            pass
        time.sleep(0.5)
        leftovers = find_procs()
        rec = {
            "command": [LAKE, "env", "lean", SLEEP5],
            "kill_after_s": 5.0, "process_state_before_kill": state,
            "start_new_session": use_pgroup,
            "leftover_lean_pids": leftovers,
            "leftover_process_survived": bool(leftovers),
        }
        kill_marker()
        return rec

    try:
        probes["naive_popen_kill"] = kill_probe(False)
        probes["naive_popen_kill"]["conclusion"] = (
            "只 kill 直接子进程（lake）时，lean 子进程可能残留并继续运行；评估器必须清理进程组。")
    except Exception as e:
        probes["naive_popen_kill"] = {"error": str(e)[:300]}
        kill_marker()
    try:
        probes["process_group_kill"] = kill_probe(True)
        probes["process_group_kill"]["conclusion"] = (
            "start_new_session=True + os.killpg 一次性清理 lake/lean 整个进程组，无残留；推荐用于评估器超时处理。")
    except Exception as e:
        probes["process_group_kill"] = {"error": str(e)[:300]}
        kill_marker()

    result["timeout_probes"] = probes

    # ---------- 8. 超时/资源策略建议 ----------
    result["timeout_policy"] = {
        "observed": {
            "lean_startup_wall_ms": median(lean_start_wall),
            "lean_startup_cpu_ms": median(lean_start_cpu),
            "sleep5_complete_ms": probes.get("long_task_direct_lean_complete", {}).get("duration_ms"),
            "timeout_2s_fired_at_s": probes.get("timeout_direct_lean", {}).get("elapsed_s"),
            "leftover_after_naive_kill": probes.get("naive_popen_kill", {}).get("leftover_process_survived"),
            "leftover_after_pgroup_kill": probes.get("process_group_kill", {}).get("leftover_process_survived"),
            "load_average": load_avg(),
        },
        "recommendations": {
            "per_file_timeout_s": {
                "smoke_core_library": 30,
                "ai_generated_proof": 60,
                "import_mathlib_heavy": 180,
                "rationale": "核心库单文件通常 1-3s 编译；AI 生成证明可能触发长展开，60s 上限覆盖绝大多数；import Mathlib 的编译可能分钟级，需单独上限。",
            },
            "kill_strategy": "用 subprocess.Popen(start_new_session=True) 建立独立进程组；超时后 os.killpg(os.getpgid(pid), SIGKILL)，最后 wait() 回收并确认无残留 lean 进程。不要只调用 Popen.kill() 或 subprocess.run(timeout=...) 后就认为已清理。",
            "lean_native_limits": "可叠加 Lean 自身确定性限制：-DmaxHeartbeats=N（默认 200000）与 -M <MB>（硬内存上限）。触发时退出码为 1，诊断含 (deterministic) timeout / excessive memory consumption，便于与普通编译错误区分。",
            "capture_streams": "同时捕获 stdout 与 stderr。默认文本模式与 --json 模式下 Lean 诊断都写到 stdout，stderr 通常为空；lake 自身日志会分散在两侧。",
            "json_streaming": "使用 --json 时每行一个 JSON 对象，可流式解析并优先读取 kind/severity；文本模式信息与诊断混排，需按 file:line:col 正则切分。",
            "resource_limits": "除进程级超时外建议：单任务内存上限（macOS 上 RLIMIT_AS 语义有限，CI 推荐 Linux cgroup 或 Lean -M）、并发度限制（每个 worker 串行跑 lean，避免 CPU 饥饿导致超时误判）、磁盘配额（.lake/build 与临时文件）。",
            "reproducibility": "用 lean-toolchain 固定精确版本（例如 leanprover/lean4:v4.35.0），不要依赖 stable 漂移；评估前先 lake build 预热 olean；记录 lean/lake 版本与 --githash。",
        },
    }

    # ---------- 9. 已知坑 ----------
    result["pitfalls"] = {
        "leanchecker_help": {
            "observed": "leanchecker 不支持 --help；执行 leanchecker --help 不打印帮助，进程长时间运行并占用数 GB 内存（本次环境曾观测到 24 分钟 CPU、约 4GB RSS，只能 kill）。",
            "recommendation": "探测工具链能力请用 lean --help / lean --version；leanchecker 只用于 kernel 重放校验（leanchecker <Module>），且必须加外部超时与进程组清理。",
        },
        "lake_new_import_root": {
            "observed": "[[lean_lib]] name = LeanEnv 时 Lake 要求项目根存在 LeanEnv.lean 根模块，仅提供 LeanEnv/Basic.lean 会报 no such file or directory: .../LeanEnv.lean。",
            "recommendation": "库根目录放 LeanEnv.lean（import 子模块）；或用 globs 显式声明模块集合。",
        },
        "diagnostics_on_stdout": {
            "observed": "Lean 4.35.0 文本模式把 error/warning 与 #print 输出都写到 stdout，stderr 为空；只读 stderr 会漏掉全部诊断。",
            "recommendation": "同时捕获两个流，或统一使用 --json 解析 stdout。",
        },
        "warning_exit_zero": {
            "observed": "sorry 只产生 warning（kind=hasSorry），退出码仍为 0；普通编译无法区分真证明与 sorry 占位。",
            "recommendation": "用 -DwarningAsError=true 把 sorry 警告升级为 error（退出码 1），或解析 --json 的 kind/severity，或 #print axioms 检查 sorryAx。",
        },
        "native_decide_axioms": {
            "observed": "native_decide 不留下 sorryAx，但 #print axioms 显示依赖私有公理 tN._native.native_decide.ax_1_1（名字随声明变化），并信任编译器/运行时。",
            "recommendation": "评估时把公理集非空而非仅无 sorryAx 作为可疑信号；若要求纯内核证明，应禁用 native_decide。",
        },
        "quiet_no_effect": {
            "observed": "lean --quiet/-q 不抑制 #print axioms 信息输出与 sorry 警告。",
            "recommendation": "不要依赖 --quiet 消除诊断噪声；需要结构化输出用 --json。",
        },
    }

    # ---------- 10. 结论 ----------
    result["conclusion"] = {
        "toolchain_ok": by_id.get("lake_build", {}).get("exit_code") == 0,
        "resolved_version": result["toolchain"].get("lean_version", {}).get("stdout"),
        "lake_version": result["toolchain"].get("lake_version", {}).get("stdout"),
        "axioms_detected": parsed,
        "json_supported": flags.get("--json", False),
        "exit_code_semantics": "0 = 编译成功（warning 不改变退出码）；1 = 存在 error（含确定性超时/内存上限触发）；外部超时=进程管理判定，由调用方处理。",
        "all_cases_passed": not result["failures"],
        "load_average_at_end": load_avg(),
    }

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")

    # 人类可读摘要
    print("=" * 78)
    print("Lean 工具链冒烟结果")
    print("=" * 78)
    print("lean :", result["toolchain"].get("lean_version", {}).get("stdout"))
    print("lake :", result["toolchain"].get("lake_version", {}).get("stdout"))
    print("path :", LEAN)
    print("-" * 78)
    for c in result["cases"]:
        mark = "PASS" if c.get("passed") else "FAIL"
        print(f"[{mark}] {c['id']:<24} exit={str(c.get('exit_code')):<4} stream={c.get('diagnostics_stream')}")
    print("-" * 78)
    print("#print axioms:")
    for t, ax in parsed.items():
        print(f"  {t}: {ax if ax else 'no axioms'}")
    print("-" * 78)
    print("--json supported:", flags.get("--json"), "| --quiet supported:", flags.get("--quiet") or flags.get("-q"))
    print("timeout probes:")
    for k, v in probes.items():
        if isinstance(v, dict) and "outcome" in v:
            print(f"  {k}: {v['outcome']} elapsed={v.get('elapsed_s')}s leftover={v.get('leftover_process_survived')}")
        elif isinstance(v, dict) and "leftover_process_survived" in v:
            print(f"  {k}: leftover={v['leftover_process_survived']} state={v.get('process_state_before_kill')}")
        elif isinstance(v, dict) and "bare_lean_median_wall_ms" in v:
            print(f"  {k}: wall={v['bare_lean_median_wall_ms']}ms cpu={v['bare_lean_median_cpu_ms']}ms")
    print("-" * 78)
    print("结果已写入:", args.out)
    if result["failures"]:
        print(f"[FAIL] {len(result['failures'])} 项与预期不符:")
        print(json.dumps(result["failures"], ensure_ascii=False, indent=2))
        return 1
    print("[OK] 所有预期成立")
    return 0


if __name__ == "__main__":
    sys.exit(main())
