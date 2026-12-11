# Lean 形式化（保证平面 MVP）

| 文件 | 内容 | 状态 |
| --- | --- | --- |
| `VerdictV2.lean` | T0–T3、Receipt、judge，以及 pass_needs_tier / stale_receipt_blocks / low_tier_pass_blocks / fail_any_tier_dominates | ✅ 编译通过，无 sorry |
| `Domain/Sales.lean` | 保留 KeyAmount/SalesSpec/conservation/zero_base，并实例化 TaskLib.GuardedFSM + Conservable；10 条 T3 定理（含 sales_trace_conserves） | ✅ 编译通过，无 sorry |
| `Refines.lean` | 合同强弱比较定义与 refl/trans/strengthen_safe | ✅ 编译通过，无 sorry |

## 运行

```bash
export PATH="$HOME/.elan/bin:$PATH"
cd formal
LEAN_PATH=$PWD lean -o TaskLib/Core/Provenance.olean TaskLib/Core/Provenance.lean
LEAN_PATH=$PWD lean -o TaskLib/Core/GuardedFSM.olean TaskLib/Core/GuardedFSM.lean
LEAN_PATH=$PWD lean -o TaskLib/Algebra/Conservation.olean TaskLib/Algebra/Conservation.lean
cd Lean4AgentEval
lean VerdictV2.lean
lean Refines.lean
cd Domain && LEAN_PATH=$(cd ../.. && pwd) lean Sales.lean
```

## 边界

- 这些文件证明的是**判定核心**的性质，不是业务规格（Domain/Sales.lean）的性质。
- 生成 bundle 中的 `SalesModel.lean` 是可执行模型 + `#eval` 差分用例，不含 T3 定理；
  因此 FidelityReport 的 tier 最高 T2。
- 业务领域的 T3 证明（守恒、零基数等）是下一阶段 M4/M5 的交付，不在本 MVP 中宣称。
