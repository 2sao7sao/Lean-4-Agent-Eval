#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== 1. 先跑 M3（TaskLib / Domain / 真实 run / DRT） =="
bash scripts/run_fde_m3_demo.sh

echo
echo "== 2. v0.2 Dynamic Schema 自纠偏闭环 =="
python3 - <<'PY'
import json
from pathlib import Path
from lean_eval.fde.self_correction import EvalResponse
from lean_eval.fde_loop import run_dynamic_loop
from lean_eval.fde.metrics import build_fde_metrics

GATES = {g: "pass" for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9")}
responses = [
    EvalResponse(
        task_id="sales_snapshot",
        gate_verdicts={**GATES, "G4": "fail", "G8": "fail"},
        counterexamples=[{"gate": "G4", "sample": {"key": "north", "growth": "0/1"}}],
        proof_status="proved", proof_tier="T3",
        proof_theorems=["conservation", "zero_base", "sales_trace_conserves"],
        tasklib_reuse_ratio=1.0,
    ),
    EvalResponse(
        task_id="sales_snapshot",
        gate_verdicts=GATES,
        proof_status="proved", proof_tier="T3",
        proof_theorems=["conservation", "zero_base", "sales_trace_conserves"],
        tasklib_reuse_ratio=1.0,
    ),
]
out = Path("formalized/fde_sales_demo-v02/dynamic")
report = run_dynamic_loop("sales_snapshot", out,
                          lambda round_no, schema: responses[round_no - 1],
                          max_rounds=4, max_schema_evolutions=2)
proof = json.loads(Path("formalized/fde_sales_demo-m3/proof_report.json").read_text(encoding="utf-8"))
metrics = build_fde_metrics(report, proof)
Path("formalized/fde_sales_demo-v02").mkdir(parents=True, exist_ok=True)
Path("formalized/fde_sales_demo-v02/fde_metrics.json").write_text(
    json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"converged": report["converged"], "rounds": report["rounds"],
                  "final_stage": report["final_stage"], "metrics": metrics},
                 ensure_ascii=False, indent=2))
PY

echo
echo "== 3. TaskLib 编译检查 =="
export PATH="$HOME/.elan/bin:$PATH"
cd formal
LEAN_PATH=$PWD lean -o TaskLib/Core/Provenance.olean TaskLib/Core/Provenance.lean 2>&1 | tail -2
LEAN_PATH=$PWD lean -o TaskLib/Core/GuardedFSM.olean TaskLib/Core/GuardedFSM.lean 2>&1 | tail -2
LEAN_PATH=$PWD lean -o TaskLib/Algebra/Conservation.olean TaskLib/Algebra/Conservation.lean 2>&1 | tail -2
cd ..

echo
echo "== 4. 生成 HTML（含 v0.2 结果） =="
python3 scripts/build_fde_html.py

echo
echo "== 完成 =="
echo "  dynamic loop: formalized/fde_sales_demo-v02/dynamic/dynamic_loop_report.json"
echo "  metrics:      formalized/fde_sales_demo-v02/fde_metrics.json"
echo "  html:         docs/12-fde-spec-implementation.html"
