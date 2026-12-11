# 项目导览：从学习 Lean 到搭建「类 Lean」评估

本仓库为同一个目标的两种产出：

1. **学习资料**：Lean 4 形式化验证从入门到生态调研（docs/01-03）；
2. **评估器**：trace 驱动的「类 Lean」自动化评估工具（`lean_eval/` + examples + 报告/证书）。

本文回答三个问题：仓库里有什么、我该按什么顺序读、下一步怎么把它接到公司业务上。

---

## 1. 交付清单

| 交付物 | 路径 | 状态 |
| --- | --- | --- |
| Lean 4 入门（面向工程师） | `docs/01-lean4-primer.md`（401 行） | ✅ 完成，文中 13 个 Lean 代码块已实测编译 |
| 6 周学习路径 + 资源清单 | `docs/02-learning-path.md`（320 行） | ✅ 完成，32 个外链核验（2026-11） |
| Lean 生态与自动评估调研 | `docs/03-ecosystem-and-eval.md`（382 行） | ✅ 完成，含 GitHub/benchmark/comparator/LeanEval |
| 评估方案设计 | `docs/04-eval-blueprint.md` | ✅ 完成（trace/task schema、门禁、评分、证书、防作弊、路线图） |
| **常规任务 → 类 Lean 任务** | `docs/08-formalization-pipeline.md` + `lean_eval/formalize.py` | ✅ 完成（四层模型、命题 DSL、Lean 转化模板、lint/变异/spec 证书，含 3 个案例） |
| **业务拆解 → Lean 路线** | `docs/10-business-lean-roadmap.md` + `business/portfolio.json` + `lean_eval/business.py` | ✅ 完成（4 业务线/25 任务/61 条款；路线图生成器；2 份 Lean 骨架） |
| **AI FDE × Lean 闭环** | `docs/11-ai-fde-lean-agent.md` + `lean_eval/ontology.py` + `fde_loop.py` | ✅ MVP（本体→requirement→自动 Lean 陈述→闭环诊断；互动剧实例） |
| **Spec v0.1 保证平面** | `lean_eval/fde/` + `scripts/leval.py` + `docs/12-fde-spec-implementation.html` | ✅ MVP（IR/DSL/编译器/G1–G9/合同冻结/ProposalGate/Verdict v2） |
| **Spec v0.2 TaskLib + Dynamic Schema** | `formal/TaskLib/` + `lean_eval/fde/self_correction.py` + `runner.py` | ✅ M1–M3 纵向 MVP（TaskLib/GuardedFSM/Conservation、Dynamic Loop、真实 agent runner、T3 10 定理） |
| **在线 DeepSeek FDE** | `lean_eval/fde/agent.py` + `scripts/run_llm_fde_demo.sh` | ✅ 真实 API 调用；deepseek-v4-pro；候选生成 + 动态闭环 |
| Lean 工具链安装与冒烟 | `docs/06-lean-toolchain.md` + `scripts/` + `leanenv/` | ✅ 完成（Lean 4.35.0 实测） |
| 评估器实现 | `lean_eval/`（15 个模块，无第三方依赖） | ✅ 完成（需求编译 + 静态审计 + Lean 内核 + 规则 + 变异 + 报告 + 证书） |
| 可运行示例 | `examples/`（5 个 Lean 任务 + 2 个业务任务 + 20 条 trace + 3 个 requirement） | ✅ 完成 |
| 测试 | `tests/`（125 个用例，含 fake lean、真实内核集成、伪造审计/字符字面量、需求 lint/变异等对抗回归） | ✅ 全部通过 |
| 独立评审 | `docs/07-self-review.md` | ✅ 完成（P0/P1 已整改，见 docs/04 §8/§12 与 git log） |
| 一键 demo | `scripts/run_demo.sh` | ✅ 完成 |

---

## 2. 已验证的关键事实

- 本机工具链：**Lean 4.35.0**（commit `eb6cafb`，2026-10-12 发布）、**Lake 5.0.0**、elan；macOS arm64。
- `lean --json` 可用：诊断逐行 JSON（`severity/data/pos/kind`），**输出走 stdout**；有 error 退出码 1，仅 warning（如 sorry）退出码 0。
- `#print axioms` 实测：正常证明无公理或 `[propext, Classical.choice, Quot.sound]`；`sorry` → `[sorryAx]`；自定义 axiom → 列出名字；`native_decide` → 生成公理（名字随版本变）。
- `lake comparator` / `lake check` 已内置（4.35.0），可做 statement 一致性 + 公理白名单 + 内核验证；macOS 需 `--inadvisably-no-sandbox` 仅本地开发（详见 `docs/03` `3.2/3.3`）。
- 公理审计采用**候选模块 + 独立审计文件**（`import Candidate` 后 `#print axioms`），候选自身的 `#print/#eval` 输出无法伪造审计结论；候选编译期可执行 IO，故静态默认拒绝 `#eval/#exit`，正式评估必须在容器中运行。
- demo 实测：Lean demo 5 任务/16 trace → 通过率 100%、内核验证 100%、pass@1 80%；trap（sorry/改题/加 axiom/编译错误/错误 tactic）全部被拒绝；业务 demo 2 任务/4 trace → bad trace 的缺 artifact/步数超限/禁止工具/工具失败/答案缺段全部被规则拒绝。
- formalize 实测：分镜需求（9 条款）→ VALID，变异 kill 9/9；加法交换律（4 条 proof 条款）→ VALID（kernel 模式），变异 kill 4/4；模糊需求 → INVALID，lint 4 error。重复运行/跨目录 spec 证书 root hash 一致；`lean_eval run` 默认拒绝 invalid/unvalidated 的 task。
- 业务路线实测：4 业务线/25 任务/61 条款 → 加权就绪度 72.9%；首个业务 spec（Skill 路由）VALID、变异 kill 2/2、批量评估 pass@1 100%；互动剧图骨架（184 节点/225 边）与时间轴骨架均可编译。

---

## 3. 按角色阅读

### 3.0 业务/产品：想把需求变成可评估任务

1. `docs/08` 第 1-4 节（30 分钟）：四层模型、五类条款、判定器分层、Lean 适用边界。
2. 跑 `README` 2.5 与 `examples/requirements/` 的 formalize demo，看 `spec_report.md`。
3. 按 `docs/08` 第 2.2 节把需求拆成 clauses，交给平台编译；模糊需求先看第 8 节反例。

### 3.1 工程师：想学会 Lean / 看懂评估原理

1. `docs/01`（2-3 小时）：安装 → 命题即类型 → tactic → 8 个示例 → sorry/公理审计。
2. `docs/02` 第 1-3 周（约 1 周业余）：函数式编程 → 命题证明 → 归纳法。
3. 跑 `examples/tasks/lean_tasks.jsonl` 的 5 个任务，对照 `docs/04` `5` 看检查器如何判定。
4. 用 `python -m lean_eval check --file your.lean` 检查自己的证明。

### 3.2 平台/评估：想快速搭业务评估

1. `docs/08` + `docs/04`（1-2 小时）：先看需求怎么变成命题（四层模型 / 命题 DSL / 变异测试），再看评估器判定。
2. 跑 README 的 demo，打开 `reports/demo-lean/dashboard.html` 与 `formalized/*/spec_report.md`。
3. 用 `python -m lean_eval formalize --requirements <需求>` 编译自己的需求，修 lint、补样本。
4. 用编译出的 `task.jsonl` 跑 `lean_eval run`；接 trace：`docs/04` 第 3 节。
5. 接入 CI：`docs/08` 第 10 节（两级门禁）+ `docs/04` 第 7 节（退出码）。

### 3.3 调研/选型：想知道 Lean 生态与业界方案

1. `docs/03` TL;DR（10 分钟）。
2. `docs/03` `2`（LLM prover 生态）、`3`（benchmark + harness + comparator 实测）、`4`（trace 评估范式）。
3. `docs/03` `5` 的 10 条可执行启示与 `docs/04` `11` 的对比表。

### 3.4 维护环境：想复现/排障

1. `docs/06`（安装、PATH、退出码、诊断格式、超时、CI/沙箱、排障）。
2. `scripts/install_lean.sh`、`scripts/lean_smoke.sh`、`scripts/run_demo.sh`。
3. 证据：`leanenv/smoke_results.json`。

---

## 4. 评估器与 Lean 的对应关系（一句话版）

- **需求编译** = 命题层：把业务需求拆成条款、绑定检查器、用变异测试证明检查器可证伪（`docs/08`）。
- **task** = 命题：Lean 任务用 `lean.statement` 锁死；业务任务用可判定规则表达。
- **trace** = 证明尝试轨迹：消息、工具调用、最终产物。
- **检查器** = kernel：静态审计 + 真实 Lean 编译 + `#print axioms` 公理审计 + 规则引擎。
- **报告/证书** = 证明项：`verified` + 信任级别 + 证据哈希 + 工具链版本，可复现。

详见 `docs/04` `1.3` 的完整映射表。

---

## 5. 下一步：需要你提供什么

要把它接到公司业务上，最小输入是：

1. **3-10 条真实 trace**（任意格式即可，我们先写适配）：能看到最终产物/答案、工具调用、usage。
2. **业务验收条件**：哪些是硬性要求（error）、哪些只是提示（warning）。例如"必须产出 mp4 且时长 15-30s""最终答案必须包含分镜表"。
3. **如果有 Lean 证明任务**：题目 statement + 允许的 import（是否依赖 Mathlib）。

拿到后按 `docs/08` 第 9 节 60 分钟流程：拆条款 → formalize（lint/样本/变异/证书）→ 用编译出的 task 跑 static 预检 → Lean 内核验证 → CI + 双证书。

---

## 6. FAQ

**Q：一个常规任务（不是数学题）怎么转成 Lean 式评估？**
A：不需要把它写成 Lean 证明。按 `docs/08` 拆成可判定条款（产物/答案/过程/证明/质量），绑定确定性检查器，再用 good/bad 样本与变异测试证明检查器能拒绝坏结果。只有真正需要数学保证的部分才用 Lean 内核。

**Q：没装 Lean 能用吗？**
A：能。`--mode static`（或默认 auto + 未安装 Lean）只做静态审计 + 规则检查，报告标注 `trust=static`，适合先跑通流程；正式验收需要 Lean 内核验证。

**Q：为什么不直接用 LLM judge 打分？**
A：LLM judge 不可复现、可被 prompt 操纵，不能作为 hard gate。本工具把 LLM 放在"生成/修复"侧；判定只认确定性检查器。规则里也无法表达"质量好"这类主观条件（只能 warning/info）。

**Q：和 `lake comparator` 什么关系？**
A：v1（本仓库）自己组装证明 + `lean --json` + `#print axioms` + 文本级 statement 比较；`lake comparator` 提供更严格的类型级 statement 比较与 bwrap 沙箱，是 v0.2 的升级方向。两者判定语义一致：statement 一致 + 公理白名单 + 内核接受。

**Q：业务规则任务需要 Lean 吗？**
A：不需要。`kind=trace_rules` 的任务只跑规则引擎，`trust=static`。

**Q：报告里的 `score` 和 `verified` 有什么区别？**
A：`verified` 是判决（全部 error 门禁通过）；`score` 只用于排序/改进（门禁加权分 + 效率分 − 作弊扣分），不改变判决。

**Q：换 Lean 版本会怎样？**
A：证书记录 Lean 版本与 commit；公理名（如 native_decide 生成公理）、诊断格式可能变化。升级后需重放回归；建议固定 `lean-toolchain` 与 `lake-manifest.json`。

---

## 7. 目录导航（详细）

| 路径 | 内容 |
| --- | --- |
| `README.md` | 快速开始、命令、接入指南 |
| `docs/00-overview.md` | 本文：导览与交付清单 |
| `docs/01-lean4-primer.md` | Lean 4 入门 |
| `docs/02-learning-path.md` | 6 周学习路径 |
| `docs/03-ecosystem-and-eval.md` | 生态与评估调研 |
| `docs/04-eval-blueprint.md` | 评估方案设计与落地手册 |
| `docs/06-lean-toolchain.md` | 工具链与环境 |
| `docs/07-self-review.md` | 独立评审记录（评估器） |
| `docs/08-formalization-pipeline.md` | 常规任务 → 类 Lean 可评估任务（方法论 + 案例） |
| `docs/09-formalize-review.md` | formalize 流水线对抗性评审与整改 |
| `docs/10-business-lean-roadmap.md` | 公司业务拆解与 Lean 形式化路线（4 条业务线 / 路线图生成器 / Lean 骨架） |
| `docs/11-ai-fde-lean-agent.md` | AI FDE × Lean：验收本体、自动形式化、自迭代闭环（方案 + MVP） |
| `docs/12-fde-spec-implementation.html` | Spec v0.1 保证平面实现说明（HTML） |
| `lean_eval/` | 评估器实现 |
| `examples/` | 示例 task/trace/config/artifacts/requirements |
| `formalized/` | formalize 输出的可执行 task 与 spec 证书（gitignore，运行时生成） |
| `tests/` | 单元测试与集成测试（125 用例） |
| `lean_eval/fde/` | IR / DSL / 编译器 / Fidelity Gate / 合同 / Verdict v2 / 自纠偏 / M3 runner |
| `formal/TaskLib/` | Provenance / GuardedFSM / Conservation（类 Mathlib 领域库） |
| `formal/Lean4AgentEval/` | VerdictV2.lean / Refines.lean（无 sorry） |
| `examples/fde/sales/` | sales_snapshot 请求、DSL、数据、样例、提案 |
| `business/fde/` | FDE ontology 示例、样本、候选迭代（MVP） |
| `lean_eval/ontology.py` `leanify.py` `fde_loop.py` | 本体编译 / 自动 Lean / 闭环编排 |
| `business/portfolio.json` | 业务组合：业务线 → 能力 → 任务 → 条款/不变量 |
| `roadmaps/` | 生成出的路线图、requirement 骨架与 Lean 证明骨架 |
| `scripts/` | 安装/冒烟/一键 demo 脚本 |
| `leanenv/` | 真实 Lean 冒烟工程与实测 JSON |
| `reports/` | 生成的报告（gitignore，运行时创建） |
