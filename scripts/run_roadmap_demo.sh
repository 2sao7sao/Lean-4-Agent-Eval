#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== 1. 业务组合校验 =="
python3 -m lean_eval roadmap --portfolio business/portfolio.json --check

echo
echo "== 2. 生成路线图 / requirement 骨架 =="
python3 -m lean_eval roadmap --portfolio business/portfolio.json --out roadmaps

echo
echo "== 3. 首个业务 spec：Skill 路由（formalize + run） =="
python3 -m lean_eval formalize --requirements business/first_spec/routing.requirement.json --out formalized/routing
python3 -m lean_eval run \
  --tasks formalized/routing/task.jsonl \
  --traces formalized/routing/traces \
  --config formalized/routing/config.json \
  --out reports/formalized-routing --quiet

echo
echo "== 4. Lean 证明骨架编译（允许 sorry warning） =="
export PATH="$HOME/.elan/bin:$PATH"
cd roadmaps/lean
lean InteractionGraph.lean 2>&1 | tail -3
lean Timeline.lean 2>&1 | tail -3
cd ../..

echo
echo "== 完成：路线图 / 首个 spec 证书 / Lean 骨架均生成 =="
