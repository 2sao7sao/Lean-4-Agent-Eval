#!/usr/bin/env bash
#
# lean_smoke.sh — 一键冒烟：验证 leanenv/ 项目与 Lean 4.35.0 的已记录行为
#
# 用法:
#   ./scripts/lean_smoke.sh           # 跑全部用例
#   ./scripts/lean_smoke.sh -v        # 额外打印每次调用的原始 stdout/stderr
#   ./scripts/lean_smoke.sh --keep    # 保留临时输出目录（失败取证）
#   ./scripts/lean_smoke.sh -h
#
# 期望值来源: leanenv/smoke_results.json（前序采集，2026-11-16T15:25:47+08:00）。
# 覆盖: lake build、#print axioms 各情况、--json 诊断、语法/未知标识符错误、
#       LEAN_PATH 差异（lake env lean vs 裸 lean）、-DwarningAsError。
#
# 退出码:
#   0  全部断言通过（工具链行为与已记录数据一致）
#   1  至少一条断言与预期不符（见 [FAIL] 行）
#   2  环境或项目缺失（找不到 lean/lake，或 leanenv/ 关键文件不全）
#
# 注意: 本脚本会真实调用 Lean（单次冷启动约 2-3s，全部用例约 30s），
#       但不会运行 leanchecker 等可能挂起的探针。
set -uo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || { echo "错误: 无法定位脚本目录" >&2; exit 2; }
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd) || { echo "错误: 无法定位仓库根目录" >&2; exit 2; }
LEANENV="$ROOT/leanenv"

ELAN_HOME="${ELAN_HOME:-$HOME/.elan}"
export ELAN_HOME
export PATH="$ELAN_HOME/bin:$PATH"

VERBOSE=0
KEEP=0

usage() {
  cat <<'EOF'
lean_smoke.sh — leanenv/ 项目冒烟测试（Lean 4.35.0 已记录行为）

用法:
  ./scripts/lean_smoke.sh          # 跑全部用例
  ./scripts/lean_smoke.sh -v       # 额外打印每次调用的原始输出
  ./scripts/lean_smoke.sh --keep   # 保留临时输出目录（默认自动删除）
  ./scripts/lean_smoke.sh -h       # 本帮助

覆盖的 8 组用例:
  1. lake build（leanenv 项目，无 Mathlib）
  2. lake env lean LeanEnv/Smoke.lean（decide/omega/simp/Classical/sorry/native_decide）
  3. lean --json LeanEnv/Smoke.lean（每行一个 JSON 对象）
  4. diagnostics/syntax_error.lean（exit 1，诊断走 stdout）
  5. diagnostics/unknown_ident.lean（error(lean.unknownIdentifier)）
  6. 裸 lean 运行 import 项目库的文件（exit 1，LEAN_PATH 缺项目路径）
  7. lake env lean 运行同一文件（exit 0，lake 注入 LEAN_PATH）
  8. -DwarningAsError=true 把 sorry 警告升级为 error（exit 1）

退出码:
  0  全部断言通过
  1  至少一条断言与预期不符
  2  环境或项目缺失

期望值来源: leanenv/smoke_results.json（2026-11-16T15:25:47+08:00 实测）。
注意: 本脚本不会运行 leanchecker（--help 会挂起），也不做超时/进程组探针。
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    -v|--verbose) VERBOSE=1 ;;
    --keep) KEEP=1 ;;
    *) echo "错误: 未知参数: $1（--help 查看用法）" >&2; exit 2 ;;
  esac
  shift
done

# ---------------------------------------------------------------------------
# 环境与项目检查
# ---------------------------------------------------------------------------
for cmd in lean lake; do
  command -v "$cmd" >/dev/null 2>&1 || {
    echo "错误: 找不到 $cmd。请先运行 ./scripts/install_lean.sh" >&2
    exit 2
  }
done
[ -f "$LEANENV/lakefile.toml" ] || { echo "错误: 缺少 $LEANENV/lakefile.toml" >&2; exit 2; }
[ -f "$LEANENV/LeanEnv/Smoke.lean" ] || { echo "错误: 缺少 leanenv/LeanEnv/Smoke.lean" >&2; exit 2; }
[ -f "$LEANENV/LeanEnv/UsesBasic.lean" ] || { echo "错误: 缺少 leanenv/LeanEnv/UsesBasic.lean" >&2; exit 2; }
[ -f "$LEANENV/diagnostics/syntax_error.lean" ] || { echo "错误: 缺少 leanenv/diagnostics/syntax_error.lean" >&2; exit 2; }
[ -f "$LEANENV/diagnostics/unknown_ident.lean" ] || { echo "错误: 缺少 leanenv/diagnostics/unknown_ident.lean" >&2; exit 2; }

LEAN_VERSION_OUT="$(lean --version 2>&1)" || { echo "错误: lean --version 执行失败" >&2; exit 2; }
LAKE_VERSION_OUT="$(lake --version 2>&1)" || { echo "错误: lake --version 执行失败" >&2; exit 2; }

PASS=0
FAIL=0
FAILED_LIST=""
LAST_OUT=""
LAST_ERR=""
LAST_RC=0
START_TS=$(date +%s)
WORK="$(mktemp -d "${TMPDIR:-/tmp}/lean-smoke.XXXXXX")" || { echo "错误: 无法创建临时目录" >&2; exit 2; }

cleanup() {
  if [ "$KEEP" -eq 0 ]; then rm -rf "$WORK"; fi
}
trap cleanup EXIT HUP INT TERM

# ---------------------------------------------------------------------------
# 断言辅助
# ---------------------------------------------------------------------------
ok() { PASS=$((PASS + 1)); printf '  [PASS] %s\n' "$*"; }

bad() {
  FAIL=$((FAIL + 1))
  FAILED_LIST="${FAILED_LIST}${FAILED_LIST:+, }$1"
  printf '  [FAIL] %s\n' "$1"
  if [ -s "$LAST_OUT" ]; then
    printf '         stdout 前 5 行:\n'
    head -5 "$LAST_OUT" | sed 's/^/         | /'
  fi
  if [ -s "$LAST_ERR" ]; then
    printf '         stderr 前 5 行:\n'
    head -5 "$LAST_ERR" | sed 's/^/         | /'
  fi
}

run_capture() { # <name> <workdir> <command...>
  local name="$1" wd="$2"
  shift 2
  LAST_OUT="$WORK/$name.out"
  LAST_ERR="$WORK/$name.err"
  ( cd "$wd" && "$@" ) >"$LAST_OUT" 2>"$LAST_ERR"
  LAST_RC=$?
  if [ "$VERBOSE" -eq 1 ]; then
    printf '         $ (cd %s && %s)  -> exit=%s\n' "$wd" "$*" "$LAST_RC"
    [ -s "$LAST_OUT" ] && sed 's/^/         stdout| /' "$LAST_OUT"
    [ -s "$LAST_ERR" ] && sed 's/^/         stderr| /' "$LAST_ERR"
  fi
  return 0
}

check_rc() { # <label> <expected>
  if [ "$LAST_RC" -eq "$2" ]; then ok "$1: 退出码 $2"; else bad "$1: 期望退出码 $2，实际 $LAST_RC"; fi
}

check_stdout_has() { # <label> <literal>
  if grep -qF -- "$2" "$LAST_OUT" 2>/dev/null; then
    ok "$1: stdout 含 \"$2\""
  else
    bad "$1: stdout 缺少 \"$2\""
  fi
}

check_stdout_matches() { # <label> <ERE>
  if grep -qE -- "$2" "$LAST_OUT" 2>/dev/null; then
    ok "$1: stdout 匹配 /$2/"
  else
    bad "$1: stdout 不匹配 /$2/"
  fi
}

check_stderr_empty() { # <label>
  local n
  n=$(wc -c < "$LAST_ERR" 2>/dev/null | tr -d ' ')
  n=${n:-0}
  if [ "$n" -eq 0 ]; then ok "$1: stderr 为空"; else bad "$1: 期望 stderr 为空，实际 $n 字节"; fi
}

check_count() { # <label> <expected> <literal>
  local n
  n=$(grep -cF -- "$3" "$LAST_OUT" 2>/dev/null | tr -d ' ')
  n=${n:-0}
  if [ "$n" -eq "$2" ]; then ok "$1: 出现 $2 次"; else bad "$1: 期望出现 $2 次，实际 $n 次"; fi
}

check_all_json_lines() { # <label>
  local total braces
  total=$(grep -c . "$LAST_OUT" 2>/dev/null | tr -d ' '); total=${total:-0}
  braces=$(grep -c '^[{]' "$LAST_OUT" 2>/dev/null | tr -d ' '); braces=${braces:-0}
  if [ "$total" -gt 0 ] && [ "$total" -eq "$braces" ]; then
    ok "$1: $total 行全部是 JSON 对象"
  else
    bad "$1: 非空行 $total，JSON 对象行 $braces"
  fi
}

printf '==== leanenv 冒烟测试 ====\n'
printf '仓库根: %s\n' "$ROOT"
printf 'lean: %s\n' "$LEAN_VERSION_OUT"
printf 'lake: %s\n' "$LAKE_VERSION_OUT"
printf '\n'

# ---------------------------------------------------------------------------
# 1) lake build
# ---------------------------------------------------------------------------
printf '== [1/8] lake build（无 Mathlib 依赖）\n'
run_capture lake_build "$LEANENV" lake build
check_rc "lake build" 0
if grep -qE 'Build completed successfully|Nothing to build' "$LAST_OUT"; then
  ok "lake build: 输出含成功提示"
else
  bad "lake build: 缺少成功提示"
fi
if grep -qE '(^|[[:space:]])error:' "$LAST_OUT" "$LAST_ERR" 2>/dev/null; then
  bad "lake build: 输出中出现 error:"
else
  ok "lake build: 无 error:"
fi

# ---------------------------------------------------------------------------
# 2) #print axioms（文本模式）
# ---------------------------------------------------------------------------
printf '== [2/8] lake env lean LeanEnv/Smoke.lean（#print axioms 各情况）\n'
run_capture smoke_text "$LEANENV" lake env lean LeanEnv/Smoke.lean
check_rc "Smoke.lean 文本模式" 0
check_stderr_empty "Smoke.lean 文本模式（诊断走 stdout）"
check_stdout_has "t1 by decide 无公理" "'LeanEnv.Smoke.t1' does not depend on any axioms"
check_stdout_has "t2 Nat.add_comm 无公理" "'LeanEnv.Smoke.t2' does not depend on any axioms"
check_stdout_has "t3 omega 依赖 propext/Quot.sound" "'LeanEnv.Smoke.t3' depends on axioms: [propext, Quot.sound]"
check_stdout_has "t4 项风格无公理" "'LeanEnv.Smoke.t4' does not depend on any axioms"
check_stdout_has "t5 simp 依赖 propext" "'LeanEnv.Smoke.t5' depends on axioms: [propext]"
check_stdout_has "t6 Classical.em 依赖三条公理" "'LeanEnv.Smoke.t6' depends on axioms: [propext, Classical.choice, Quot.sound]"
check_stdout_has "t7 sorry 警告" 'warning: declaration uses `sorry`'
check_stdout_has "t7 依赖 sorryAx" "'LeanEnv.Smoke.t7' depends on axioms: [sorryAx]"
check_stdout_has "t8 native_decide 私有公理" "'LeanEnv.Smoke.t8' depends on axioms: [t8._native.native_decide.ax_1_1]"
check_stdout_has "t9 Nat.add_zero 无公理" "'LeanEnv.Smoke.t9' does not depend on any axioms"
check_count "无公理定理数（t1/t2/t4/t9）" 4 "does not depend on any axioms"

# ---------------------------------------------------------------------------
# 3) --json 诊断格式
# ---------------------------------------------------------------------------
printf '== [3/8] lean --json LeanEnv/Smoke.lean（机器可读诊断）\n'
run_capture smoke_json "$LEANENV" lean --json LeanEnv/Smoke.lean
check_rc "Smoke.lean --json" 0
check_stderr_empty "Smoke.lean --json（stderr 为空）"
check_all_json_lines "Smoke.lean --json"
check_count "JSON 消息条数（9 条 info + 1 条 sorry warning）" 10 '"caption":'
check_stdout_has "JSON kind=hasSorry" '"kind":"hasSorry"'
check_stdout_has "JSON severity=warning" '"severity":"warning"'

# ---------------------------------------------------------------------------
# 4) 语法错误
# ---------------------------------------------------------------------------
printf '== [4/8] diagnostics/syntax_error.lean（语法错误，exit 1）\n'
run_capture syntax_error "$LEANENV" lake env lean diagnostics/syntax_error.lean
check_rc "语法错误" 1
check_stderr_empty "语法错误（诊断走 stdout）"
check_stdout_matches "语法错误文本格式 file:line:col: error:" '^diagnostics/syntax_error\.lean:[0-9]+:[0-9]+: error:'
check_stdout_has "语法错误信息" "unexpected token"

# ---------------------------------------------------------------------------
# 5) 未知标识符
# ---------------------------------------------------------------------------
printf '== [5/8] diagnostics/unknown_ident.lean（未知标识符，exit 1）\n'
run_capture unknown_ident "$LEANENV" lake env lean diagnostics/unknown_ident.lean
check_rc "未知标识符" 1
check_stderr_empty "未知标识符（诊断走 stdout）"
check_stdout_has "错误种类标注" "error(lean.unknownIdentifier): Unknown identifier"
check_stdout_has "未知标识符名" "thisNameDoesNotExist"

# ---------------------------------------------------------------------------
# 6) 裸 lean 无法 import 项目库（LEAN_PATH 差异）
# ---------------------------------------------------------------------------
printf '== [6/8] 裸 lean 运行 import 项目库的文件（预期 exit 1）\n'
run_capture bare_import "$LEANENV" lean LeanEnv/UsesBasic.lean
check_rc "裸 lean + 项目 import" 1
check_stderr_empty "裸 lean + 项目 import（诊断走 stdout）"
check_stdout_has "缺少 LEAN_PATH 的错误" "unknown module prefix 'LeanEnv'"

# ---------------------------------------------------------------------------
# 7) lake env 注入 LEAN_PATH
# ---------------------------------------------------------------------------
printf '== [7/8] lake env lean 运行同一文件（预期 exit 0）\n'
run_capture usesbasic "$LEANENV" lake env lean LeanEnv/UsesBasic.lean
check_rc "lake env lean + 项目 import" 0
check_stdout_has "#check 输出" "LeanEnv.greeting : String"
check_stdout_has "#eval 输出" '"hello, lean"'

# ---------------------------------------------------------------------------
# 8) warningAsError：sorry 警告升级为 error
# ---------------------------------------------------------------------------
printf '== [8/8] -DwarningAsError=true（sorry 警告升级为 error，exit 1）\n'
run_capture warning_as_error "$LEANENV" lean -DwarningAsError=true LeanEnv/Smoke.lean
check_rc "warningAsError" 1
check_stdout_has "sorry 升级为 error" 'error: declaration uses `sorry`'

# ---------------------------------------------------------------------------
# 结论
# ---------------------------------------------------------------------------
END_TS=$(date +%s)
ELAPSED=$((END_TS - START_TS))
TOTAL=$((PASS + FAIL))
printf '\n==== 冒烟结论 ====\n'
printf '  断言: %d 项（通过 %d，失败 %d）\n' "$TOTAL" "$PASS" "$FAIL"
printf '  耗时: %ss\n' "$ELAPSED"
if [ "$FAIL" -eq 0 ]; then
  printf '  结论: PASS — leanenv 项目与已记录行为一致\n'
  [ "$KEEP" -eq 1 ] && printf '  临时输出: %s\n' "$WORK"
  exit 0
else
  printf '  结论: FAIL — 失败项: %s\n' "$FAILED_LIST"
  if [ "$KEEP" -eq 1 ]; then
    printf '  临时输出: %s\n' "$WORK"
  else
    printf '  提示: 重跑时加 --keep 可保留临时输出取证\n'
  fi
  exit 1
fi
