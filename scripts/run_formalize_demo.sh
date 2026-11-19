#!/usr/bin/env bash
# run_formalize_demo.sh — 演示"业务需求 → 可评估任务 → 评估证书"的完整链路
#
# 步骤:
#   1) formalize 两个需求：规则任务（分镜）/ Lean 任务（加法交换律）
#      -> formalized/storyboard/、formalized/lean_add_comm/（task + 标注 trace + spec 证书）
#   2) 用编译出的 task 跑 lean_eval run，产出执行报告与证书
#   3) 演示模糊需求被 lint 打回（exit 2）
#
# 用法:
#   ./scripts/run_formalize_demo.sh                # 全部
#   ./scripts/run_formalize_demo.sh --no-lean      # 跳过需要 Lean 内核的步骤（仅规则 demo）
#   ./scripts/run_formalize_demo.sh -h
#
# 退出码: 0=演示全部符合预期；1=环境/用法错误；2=结果与预期不符
set -uo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || { echo "错误: 无法定位脚本目录" >&2; exit 1; }
ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd) || { echo "错误: 无法定位仓库根目录" >&2; exit 1; }
cd "$ROOT" || exit 1

PYTHON=python3
export PATH="$HOME/.elan/bin:$PATH"

NO_LEAN=0
for arg in "$@"; do
  case "$arg" in
    --no-lean) NO_LEAN=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $arg" >&2; exit 1 ;;
  esac
done

FAIL=0

echo "== [1/3] 规则需求：短视频分镜（8 条 error + 1 条 warning 条款）"
"$PYTHON" -m lean_eval formalize \
  --requirements examples/requirements/storyboard/requirement.json \
  --config examples/configs/business.json \
  --out formalized/storyboard || FAIL=1

echo
echo "== [2/3] Lean 需求：加法交换律（4 条 proof 条款）"
if [ "$NO_LEAN" = "1" ]; then
  echo "   （--no-lean：跳过）"
else
  "$PYTHON" -m lean_eval formalize \
    --requirements examples/requirements/lean_add_comm/requirement.json \
    --out formalized/lean_add_comm || FAIL=1
fi

echo
echo "== [3/3] 模糊需求应被打回（预期 exit=2）"
"$PYTHON" -m lean_eval formalize \
  --requirements examples/requirements/vague_demo/requirement.md \
  --out formalized/vague_demo --no-validate --no-mutation >/dev/null 2>&1
VAGUE_EXIT=$?
echo "   vague_demo formalize exit=${VAGUE_EXIT}（预期 2）"
[ "$VAGUE_EXIT" = "2" ] || FAIL=1

echo
echo "== 用编译出的 task 跑批量评估"
"$PYTHON" -m lean_eval run \
  --tasks formalized/storyboard/task.jsonl \
  --traces formalized/storyboard/traces \
  --config formalized/storyboard/config.json \
  --out reports/formalized-storyboard --quiet || FAIL=1
if [ "$NO_LEAN" = "1" ]; then
  echo "   （--no-lean：跳过 Lean task 的批量评估）"
else
  "$PYTHON" -m lean_eval run \
    --tasks formalized/lean_add_comm/task.jsonl \
    --traces formalized/lean_add_comm/traces \
    --config formalized/lean_add_comm/config.json \
    --out reports/formalized-lean --quiet || FAIL=1
fi

echo
if [ "$FAIL" = "0" ]; then
  echo "==== 演示结论: 全部符合预期 ===="
  echo "  spec 报告与证书:"
  echo "    formalized/storyboard/spec_report.md / spec_certificate.json"
  [ "$NO_LEAN" = "0" ] && echo "    formalized/lean_add_comm/spec_report.md / spec_certificate.json"
  echo "  spec 结论:"
  grep -m1 '结论：' formalized/storyboard/spec_report.md 2>/dev/null || true
  [ "$NO_LEAN" = "0" ] && grep -m1 '结论：' formalized/lean_add_comm/spec_report.md 2>/dev/null || true
  echo "  执行报告:"
  echo "    reports/formalized-storyboard/dashboard.html"
  [ "$NO_LEAN" = "0" ] && echo "    reports/formalized-lean/dashboard.html"
  exit 0
else
  echo "==== 演示失败：请检查上面的错误输出 ====" >&2
  exit 2
fi
