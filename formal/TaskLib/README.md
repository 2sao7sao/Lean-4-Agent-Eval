# TaskLib（类 Mathlib 的 AI FDE 领域库）

| 模块 | 内容 | 依赖 |
| --- | --- | --- |
| `Core/Provenance.lean` | `SourceMeta`、`SoTEntry`、`SimplePersistentEnvExtension` 持久化注册表、`resolveSoTConflict`、`traceDirectSources` / `traceLineage` | `import Lean` |
| `Core/GuardedFSM.lean` | `GuardedFSM` class（guard/apply/invariant/[DecidablePred]）、`step`、`InvariantPreserved`、`NoDeadlock`、`auditSnapshots` | `import Init` |
| `Algebra/Conservation.lean` | `Conservable`、`trace_conserves`、`MonotonicTransition`、`SeparationOfDuties` | `import Init` |
| [Algebra/MetricTotals.lean](Algebra/MetricTotals.lean) | 对已按对象对齐的整数对，证明逐行加减后求和与分别求和后加减一致。仅覆盖算术关系。 | `import Init` |

## 编译

TaskLib 的 `.olean` 由 `lean_eval/fde/proof.py` 的 `build_tasklib` 增量生成；也可手工：

```bash
cd formal
export PATH="$HOME/.elan/bin:$PATH"
export LEAN_PATH=$PWD
lean -o TaskLib/Core/Provenance.olean TaskLib/Core/Provenance.lean
lean -o TaskLib/Core/GuardedFSM.olean TaskLib/Core/GuardedFSM.lean
lean -o TaskLib/Algebra/Conservation.olean TaskLib/Algebra/Conservation.lean
lean TaskLib/Algebra/MetricTotals.lean
```

`formal/Lean4AgentEval/Domain/Sales.lean` 通过 `import TaskLib.Core.Provenance` /
`GuardedFSM` / `Algebra.Conservation` 完成实例化，并保留旧的 `KeyAmount` /
`SalesSpec` / `conservation` / `zero_base` 符号。

## 边界

- `Provenance` 使用 Lean 环境扩展（`import Lean`）；`GuardedFSM` / `Conservation` 只依赖 `Init`。
- `traceDirectSources` 依赖 Lean 常量依赖图；MVP 未对每个声明自动打 `SoT` 标签（需要后续 command/macro）。
- 通用性与 `TaskLib Reuse Ratio` 的精确统计仍是 V1 工作；当前 MVP 以领域证明导入 TaskLib 记为完全复用。
