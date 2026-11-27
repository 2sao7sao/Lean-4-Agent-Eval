# Lean 证明骨架（T3 路线）

本目录是「业务拆解 → Lean 形式化」的**证明义务清单**，不是已完成的形式化验证。

| 文件 | 业务线 | 状态 | 说明 |
| --- | --- | --- | --- |
| `InteractionGraph.lean` | 互动剧 | skeleton | 真实 revision 401 数据（184 节点 / 225 边 / 4 结局），含 8 条待证明定理（`sorry`） |
| `Timeline.lean` | 专业影视 | skeleton | 分镜/视频时间轴代数；已证 `nonOverlapping_tail`、`totalDuration_append`，其余 2 条待证 |

## 如何检查骨架可编译

```bash
cd roadmaps/lean
export PATH="$HOME/.elan/bin:$PATH"
lean InteractionGraph.lean   # 有 sorry warning，exit 0
lean Timeline.lean
```

> 注意：`sorry` 只表示命题陈述成立且可编译，**不代表已证明**。按 docs/04 与 docs/08 的评估口径，这不是 `verified`。

## 证明路线（建议顺序）

### 互动剧图不变量
1. 先证辅助引理：`path_trans`（已证）、`outDegree` 的计算性质。
2. 可达性：为每个节点构造一条从 `start` 的显式路径（可达性证书），用 `decide`/`simp` 校验；不要尝试枚举 1,099,579,015,296 条路径。
3. 无环：从边集构造拓扑序（rank 严格递增），证明所有边满足 `rank src < rank dst`。
4. 出度：逐节点 `decide` 或由数据构造的引理证明。
5. 目标版本 unknown=0：先完成 3 条 unknown 标注，再把 `relations_closed` 替换为 `by decide`。

### 时间轴代数
1. 已证 `totalDuration_append` 与 `nonOverlapping_tail`。
2. `concat_nonOverlapping` 需要边界条件：`∀ a ∈ xs, ∀ b ∈ ys, Compatible a b`。
3. `map_preserves_total` 对「转码/裁剪不改时长」建模，需补充 `f` 的时长不变假设。

## 与评估器的关系

- 这些定理属于 T3（Lean 内核）层；证明完成后应在 `lean_eval` 的 task 中登记为 proof 条款（`statement_equals / lean_compiles / axioms_subset / no_sorry`），并生成 spec 证书。
- 证明文件本身不进入生产评估；生产评估用 `formalize` 生成的任务 + 真实 trace。
