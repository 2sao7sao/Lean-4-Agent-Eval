#!/usr/bin/env bash
#
# run_demo.sh — 从仓库根运行两条端到端演示，并打印关键结论
#
# 演示:
#   1) Lean 内核 demo：5 个证明任务 × 16 条 trace，真实调用 Lean 编译 + 公理审计
#      -> reports/demo-lean/
#   2) 业务规则 demo：2 个 skill 验收任务，静态规则引擎 + artifacts 校验
#      -> reports/demo-business/
#
# 用法:
#   ./scripts/run_demo.sh                # 两条 demo 都跑
#   ./scripts/run_demo.sh --lean-only    # 只跑 Lean 内核 demo
#   ./scripts/run_demo.sh --business-only# 只跑业务规则 demo
#   ./scripts/run_demo.sh -h
#
# 环境变量:
#   PYTHON        Python 解释器（默认 python3）
#   ELAN_HOME     elan 根目录（默认 ~/.elan，用于把 lean/lake 加入 PATH）
#
# 退出码:
#   0  两条 demo 的评估结论均为「通过」，且报告文件齐全
#   1  环境/用法错误（找不到 python3、示例数据缺失、报告文件缺失）
#   2  至少一条 demo 的评估结论非「通过」（评估器退出码 2）
#
# 说明: Lean 内核 demo 会真实编译约 16 次（每次冷启动 2-3s），总耗时约 1-2 分钟。
set -uo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || { echo "错误: 无法定位脚本目录" >&2; exit 1; }
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd) || { echo "错误: 无法定位仓库根目录" >&2; exit 1; }
cd "$ROOT" || { echo "错误: 无法进入仓库根目录: $ROOT" >&2; exit 1; }

PYTHON="${PYTHON:-python3}"
ELAN_HOME="${ELAN_HOME:-$HOME/.elan}"
export ELAN_HOME
export PATH="$ELAN_HOME/bin:$PATH"

LEAN_ONLY=0
BUSINESS_ONLY=0

usage() {
  cat <<'EOF'
run_demo.sh — 运行仓库的两条端到端演示

用法:
  ./scripts/run_demo.sh                 # Lean 内核 demo + 业务规则 demo
  ./scripts/run_demo.sh --lean-only     # 只跑 Lean 内核 demo
  ./scripts/run_demo.sh --business-only # 只跑业务规则 demo
  ./scripts/run_demo.sh -h              # 本帮助

产物:
  reports/demo-lean/      dashboard.html / summary.md / report.json / certificate.json
  reports/demo-business/  dashboard.html / summary.md / report.json / certificate.json

退出码:
  0  两条 demo 评估结论均为通过，报告齐全
  1  环境/用法错误
  2  至少一条 demo 的评估结论非通过（评估器退出码 2）
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --lean-only) LEAN_ONLY=1 ;;
    --business-only) BUSINESS_ONLY=1 ;;
    *) echo "错误: 未知参数: $1（--help 查看用法）" >&2; exit 1 ;;
  esac
  shift
done

if [ "$LEAN_ONLY" -eq 1 ] && [ "$BUSINESS_ONLY" -eq 1 ]; then
  echo "错误: --lean-only 与 --business-only 不能同时使用" >&2
  exit 1
fi

fail() { echo "错误: $*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

have "$PYTHON" || fail "找不到 $PYTHON（可用 PYTHON=/path/to/python3 覆盖）"
[ -f lean_eval/cli.py ] || fail "当前目录不是仓库根（缺少 lean_eval/）: $ROOT"

RC_LEAN=""
RC_BIZ=""
OVERALL=0
REPORT_MISSING=0
DASH_LIST=""

record_status() { # <exit code>
  if [ "$1" -eq 2 ]; then
    OVERALL=2
  elif [ "$1" -ne 0 ] && [ "$OVERALL" -eq 0 ]; then
    OVERALL=1
  fi
}

show_report_facts() { # <report dir>
  local dir="$1"
  printf '   报告结论:\n'
  if [ -f "$dir/summary.md" ]; then
    grep -E '^\*\*评估结论' "$dir/summary.md" | sed 's/^/     /'
    awk -F'|' '/任务通过率|内核验证率|证书根哈希/ {gsub(/^ +| +$/,"",$2); gsub(/^ +| +$/,"",$3); printf "     %s: %s\n", $2, $3}' "$dir/summary.md"
  else
    printf '     [WARN] 未找到 %s/summary.md\n' "$dir"
  fi
  if [ -f "$dir/dashboard.html" ]; then
    printf '     报告文件: %s/dashboard.html\n' "$dir"
    DASH_LIST="$DASH_LIST $dir/dashboard.html"
  else
    printf '     [FAIL] 未找到 %s/dashboard.html\n' "$dir"
    REPORT_MISSING=1
  fi
}

TOTAL=2
[ "$LEAN_ONLY" -eq 1 ] && TOTAL=1
[ "$BUSINESS_ONLY" -eq 1 ] && TOTAL=1
IDX=0
START_ALL=$(date +%s)

# ---------------------------------------------------------------------------
# demo 1: Lean 内核验证
# ---------------------------------------------------------------------------
if [ "$BUSINESS_ONLY" -eq 0 ]; then
  IDX=$((IDX + 1))
  have lean || fail "找不到 lean。请先运行 ./scripts/install_lean.sh"
  [ -f examples/tasks/lean_tasks.jsonl ] || fail "缺少 examples/tasks/lean_tasks.jsonl"
  [ -d examples/traces/lean ] || fail "缺少 examples/traces/lean/"
  printf '== [%d/%d] Lean 内核 demo：5 个证明任务 × 16 条 trace（真实调用 Lean）\n' "$IDX" "$TOTAL"
  printf '   $ %s -m lean_eval run --tasks examples/tasks/lean_tasks.jsonl --traces examples/traces/lean --out reports/demo-lean\n' "$PYTHON"
  START=$(date +%s)
  "$PYTHON" -m lean_eval run \
    --tasks examples/tasks/lean_tasks.jsonl \
    --traces examples/traces/lean \
    --out reports/demo-lean
  RC_LEAN=$?
  ELAPSED=$(( $(date +%s) - START ))
  printf '   -> exit=%s，耗时 %ss\n' "$RC_LEAN" "$ELAPSED"
  show_report_facts reports/demo-lean
  record_status "$RC_LEAN"
  printf '\n'
fi

# ---------------------------------------------------------------------------
# demo 2: 业务规则验收
# ---------------------------------------------------------------------------
if [ "$LEAN_ONLY" -eq 0 ]; then
  IDX=$((IDX + 1))
  [ -f examples/tasks/business_tasks.jsonl ] || fail "缺少 examples/tasks/business_tasks.jsonl"
  [ -d examples/traces/business ] || fail "缺少 examples/traces/business/"
  [ -f examples/configs/business.json ] || fail "缺少 examples/configs/business.json"
  printf '== [%d/%d] 业务规则 demo：2 个 skill 验收任务（规则引擎 + artifacts）\n' "$IDX" "$TOTAL"
  printf '   $ %s -m lean_eval run --tasks examples/tasks/business_tasks.jsonl --traces examples/traces/business --config examples/configs/business.json --out reports/demo-business\n' "$PYTHON"
  START=$(date +%s)
  "$PYTHON" -m lean_eval run \
    --tasks examples/tasks/business_tasks.jsonl \
    --traces examples/traces/business \
    --config examples/configs/business.json \
    --out reports/demo-business
  RC_BIZ=$?
  ELAPSED=$(( $(date +%s) - START ))
  printf '   -> exit=%s，耗时 %ss\n' "$RC_BIZ" "$ELAPSED"
  show_report_facts reports/demo-business
  record_status "$RC_BIZ"
  printf '\n'
fi

END_ALL=$(date +%s)
TOTAL_ELAPSED=$((END_ALL - START_ALL))

if [ "$REPORT_MISSING" -eq 1 ] && [ "$OVERALL" -eq 0 ]; then
  OVERALL=1
fi

printf '==== 演示结论 ====\n'
[ -n "$RC_LEAN" ] && printf '  Lean 内核 demo : exit=%s  -> reports/demo-lean/\n' "$RC_LEAN"
[ -n "$RC_BIZ" ] && printf '  业务规则 demo  : exit=%s  -> reports/demo-business/\n' "$RC_BIZ"
printf '  总耗时: %ss\n' "$TOTAL_ELAPSED"
if [ "$OVERALL" -eq 0 ]; then
  printf '  结论: PASS（评估器退出码 0，报告文件齐全）\n'
else
  printf '  结论: FAIL（脚本退出码 %s；评估器退出码 2 表示评估结论非通过，1 表示环境/用法错误）\n' "$OVERALL"
fi
printf '\n'
printf '  打开报告（浏览器）:\n'
for f in $DASH_LIST; do printf '    %s\n' "$f"; done
printf '  命令行提示（macOS）: open reports/demo-lean/dashboard.html reports/demo-business/dashboard.html\n'
printf '  关键内容: summary.md（可读摘要）、certificate.json（输入哈希与工具链版本）、report.json（全量数据）\n'
exit "$OVERALL"
