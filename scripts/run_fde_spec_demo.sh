#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

BASE="formalized/fde_sales_demo"
BASE_DIR="formalized/fde_sales_demo"
LEVAL="python3 scripts/leval.py"
DEMO="examples/fde/sales"

expect_code() {
  local want="$1"; shift
  set +e
  "$@"
  local got=$?
  set -e
  if [ "$got" != "$want" ]; then
    echo "expected exit $want, got $got: $*" >&2
    exit 1
  fi
}

rm -rf "$BASE"
mkdir -p "$BASE"

echo "== 0. 环境 =="
$LEVAL doctor

echo
echo "== 1. S0/S1: 已确认请求 + 数据画像 → Ontology IR =="
$LEVAL ontology propose --out "$BASE/ontology"

echo
echo "== 2. S2: IR + Spec-DSL → FormalBundle（Lean/Python/SQL） =="
$LEVAL formalize --ontology "$BASE/ontology/ir.json" --out "$BASE/bundle"

echo
echo "== 3. S3: Fidelity Gate（G9 未签署 → 阻断，预期 exit 2） =="
expect_code 2 $LEVAL fidelity run --bundle "$BASE/bundle" --out "$BASE/fidelity"

echo
echo "== 4. G9: 人工审阅确认（演示用；生产接 SSO） =="
$LEVAL fidelity confirm --report "$BASE/fidelity/fidelity_report.json" --reviewer "demo-business-owner" --out "$BASE/confirmation.json"

echo
echo "== 5. 重跑 Fidelity Gate（G9 pass） =="
$LEVAL fidelity run --bundle "$BASE/bundle" --confirmation "$BASE/confirmation.json" --out "$BASE/fidelity_final"

echo
echo "== 6. 冻结合同（T2） =="
$LEVAL contract freeze --report "$BASE/fidelity_final/fidelity_report.json" --confirmation "$BASE/confirmation.json" --out "$BASE/contract.frozen.json"

echo
echo "== 7. 合同强弱分类 + ProposalGate =="
expect_code 2 $LEVAL contract diff --old "$BASE/contract.frozen.json" --new "$DEMO/spec.weakened.dsl" --old-contract > "$BASE/diff_weaken.json"
expect_code 2 $LEVAL proposal review --proposal "$DEMO/proposals/weaken_zero_base.json" > "$BASE/proposal_weaken.json"
$LEVAL proposal review --proposal "$DEMO/proposals/strengthen_amounts.json" > "$BASE/proposal_strengthen.json"

echo
echo "== 8. Verdict v2：Receipts → 裁决 =="
python3 - "$BASE" <<'PY'
import json
import sys
from pathlib import Path
base = Path(sys.argv[1])
contract = json.loads((base / "contract.frozen.json").read_text(encoding="utf-8"))
receipts = []
for req in contract.get("requirements") or []:
    receipts.append({
        "check_id": req["id"], "verdict": "pass", "tier": "T2",
        "contract_hash": contract["contract_hash"],
        "evidence_ids": ["case:C1-region", "case:C2-product"],
        "checker_version": "fde-checker.v0.1",
    })
(base / "receipts.json").write_text(json.dumps({"receipts": receipts}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
$LEVAL verify --contract "$BASE/contract.frozen.json" --receipts "$BASE/receipts.json" --out "$BASE/verdict.json"

echo
echo "== 9. Lean 判定核心编译检查 =="
export PATH="$HOME/.elan/bin:$PATH"
cd formal/Lean4AgentEval
lean VerdictV2.lean 2>&1 | tail -3
lean Refines.lean 2>&1 | tail -3
cd ../..

echo
echo "== 10. 生成实现说明 HTML =="
python3 scripts/build_fde_html.py

echo
echo "== 完成 =="
echo "  IR:        $BASE/ontology/ir.json"
echo "  bundle:    $BASE/bundle/bundle_manifest.json"
echo "  report:    $BASE/fidelity_final/fidelity_report.json"
echo "  contract:  $BASE/contract.frozen.json"
echo "  verdict:   $BASE/verdict.json"
echo "  html:      docs/12-fde-spec-implementation.html"
