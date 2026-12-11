#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

BASE="formalized/fde_sales_demo"
M3="formalized/fde_sales_demo-m3"
LEVAL="python3 scripts/leval.py"

echo "== 0. 确保 T2 合同存在（首次运行会重建） =="
if [ ! -f "$BASE/contract.frozen.json" ]; then
  bash scripts/run_fde_spec_demo.sh
else
  echo "found $BASE/contract.frozen.json"
fi

echo
echo "== 1. T3 domain proof 检查（Domain/Sales.lean） =="
$LEVAL proof check --domain formal/Lean4AgentEval/Domain/Sales.lean --out "$M3/proof_report.json"

echo
echo "== 2. 把 T3 证据挂到合同（新版本 contract.t3.json） =="
$LEVAL contract attach-proof --contract "$BASE/contract.frozen.json" \
  --proof "$M3/proof_report.json" --out "$BASE/contract.t3.json"

echo
echo "== 3. M3 真实 agent run（沙箱 + trace + analysis.json + report.pptx） =="
$LEVAL run --contract "$BASE/contract.t3.json" --agent examples/fde/sales/agent/sales_agent.py \
  --input examples/fde/sales/agent/input --out "$M3/run"

echo
echo "== 4. 运行时验证：receipts + verdict（runtime T2 / model T3） =="
$LEVAL verify-run --contract "$BASE/contract.t3.json" --run "$M3/run" \
  --bundle "$BASE/bundle" --out "$M3/verify"

echo
echo "== 5. DRT：Python ↔ SQL 100,000 随机输入 =="
$LEVAL drt --bundle "$BASE/bundle" --n 100000 --out "$M3/drt.json"

echo
echo "== 6. Lean 编译检查（VerdictV2 / Refines / Domain.Sales） =="
export PATH="$HOME/.elan/bin:$PATH"
cd formal/Lean4AgentEval
lean VerdictV2.lean 2>&1 | tail -3
lean Refines.lean 2>&1 | tail -3
cd Domain
LEAN_PATH=$(cd ../.. && pwd) lean Sales.lean 2>&1 | tail -3
cd ../../..

echo
echo "== 7. 重新生成 HTML（包含 M3 结果） =="
python3 scripts/build_fde_html.py

echo
echo "== 完成 =="
echo "  proof:      $M3/proof_report.json"
echo "  run:        $M3/run/run.json"
echo "  verify:     $M3/verify/verify_report.json"
echo "  drt:        $M3/drt.json"
echo "  html:       docs/12-fde-spec-implementation.html"
