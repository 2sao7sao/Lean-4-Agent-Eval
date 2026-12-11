#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

ONTOLOGY="business/fde/interactive_graph.ontology.json"
BASE="formalized/fde/interactive"

echo "== 1. FDE Ontology 校验 / 分析 / 澄清问题 =="
python3 -m lean_eval fde validate --ontology "$ONTOLOGY"
python3 -m lean_eval fde analyze --ontology "$ONTOLOGY"
python3 -m lean_eval fde questions --ontology "$ONTOLOGY"

echo
echo "== 2. Ontology → requirement 包（formalize 可执行） =="
python3 -m lean_eval fde compile --ontology "$ONTOLOGY" --out "$BASE/ontology"

echo
echo "== 3. Ontology → Lean 定理陈述骨架（自动生成，允许 sorry warning） =="
python3 -m lean_eval fde leanify --ontology "$ONTOLOGY" --out "$BASE/lean" --check

echo
echo "== 4. 端到端闭环：候选 iter1 失败 → iter2 修复 =="
python3 -m lean_eval fde loop --ontology "$ONTOLOGY" --out "$BASE/loop" --candidates business/fde/candidates

echo
echo "== 完成：本体 / requirement / Lean 骨架 / 闭环报告均已生成 =="
echo "   report: $BASE/loop/loop_report.md"
echo "   lean:   $BASE/lean/InteractiveDramaDemo.lean"
