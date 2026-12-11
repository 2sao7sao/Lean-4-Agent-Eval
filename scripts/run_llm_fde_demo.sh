#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")/.."

KEY_FILE="$DEEPSEEK_API_KEY_FILE"
if [ -z "$KEY_FILE" ]; then KEY_FILE="$HOME/Desktop/apikey.md"; fi
MODEL="$DEEPSEEK_MODEL"
if [ -z "$MODEL" ]; then MODEL="deepseek-v4-pro"; fi
if [ ! -f "$KEY_FILE" ]; then
  echo "API key file not found: $KEY_FILE" >&2
  echo "Set DEEPSEEK_API_KEY_FILE or DEEPSEEK_API_KEY." >&2
  exit 1
fi

echo "== Online DeepSeek FDE: model=$MODEL =="
python3 - "$KEY_FILE" "$MODEL" <<'PY'
import json
import sys
from pathlib import Path

from lean_eval.fde.agent import DeepSeekClient, DeepSeekFdeAgent, load_api_key
from lean_eval.fde.self_correction import EvalResponse
from lean_eval.fde_loop import run_dynamic_loop

key_file, model = sys.argv[1], sys.argv[2]
GATES = {g: "pass" for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9")}
responses = [
    EvalResponse(
        task_id="sales_snapshot",
        gate_verdicts={**GATES, "G4": "fail"},
        counterexamples=[{"gate": "G4", "sample": {"key": "north", "growth": "0/1",
                                                   "why": "zero base must be Undefined"}}],
        proof_status="proved", proof_tier="T3",
        proof_theorems=["conservation", "zero_base"],
        tasklib_reuse_ratio=1.0,
    ),
    EvalResponse(
        task_id="sales_snapshot",
        gate_verdicts=GATES,
        proof_status="proved", proof_tier="T3",
        proof_theorems=["conservation", "zero_base"],
        tasklib_reuse_ratio=1.0,
    ),
]

client = DeepSeekClient(load_api_key(key_file), model=model, timeout=180)
agent = DeepSeekFdeAgent(client, max_tokens=6000)
out = Path("formalized/fde_llm/dynamic")
report = run_dynamic_loop(
    "sales_snapshot", out,
    lambda round_no, schema: responses[round_no - 1],
    max_rounds=3, max_schema_evolutions=2,
    fde_agent=agent,
    agent_context={
        "proposition": "上期为0时增长率必须为Undefined，且各维度delta之和等于总额差",
        "data_profile": {"row_count": 10, "key": ["period", "region", "product"]},
        "requirements": [],
    },
)
calls = report.get("llm_calls") or []
summary = {
    "converged": report["converged"],
    "rounds": report["rounds"],
    "final_stage": report["final_stage"],
    "llm_calls": len(calls),
    "model": calls[0].get("model") if calls else None,
    "latency_ms": calls[0].get("latency_ms") if calls else None,
    "tokens": (calls[0].get("usage") or {}).get("total_tokens") if calls else None,
    "schema_patches": report["state_machine"]["schema"]["constraints"],
}
print(json.dumps(summary, ensure_ascii=False, indent=2))
print("report: " + str(out / "dynamic_loop_report.json"))
PY
