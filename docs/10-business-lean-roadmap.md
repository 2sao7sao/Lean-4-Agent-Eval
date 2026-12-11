# 业务拆解与 Lean 形式化路线（公司业务 v1）

> 交付物：业务组合 `business/portfolio.json` + 路线图生成器 `lean_eval roadmap` + 生成结果 `roadmaps/` + 两份 Lean 证明骨架。
> 本文回答两个问题：**公司业务如何拆成可评估任务**，以及**哪些部分值得/能够走 Lean 形式化**。
> 配套：方法论见 [docs/08](08-formalization-pipeline.md)；评估器见 [docs/04](04-eval-blueprint.md)；环境见 [docs/06](06-lean-environment.md)；AI FDE 闭环见 [docs/11](11-ai-fde-lean-agent.md)。

---

## 0. TL;DR

公司业务拆成 **4 条业务线 / 25 个可评估任务 / 61 条可判定条款 / 9 条不变量（其中 4 条 T3 Lean）**：

| 业务线 | 任务数 | P0 | 可立即形式化（T1/T2 ready） | Lean 切入点 | 加权就绪度 |
| --- | --- | --- | --- | --- | --- |
| AI 专业影视 / 短剧（四风格 skill） | 10 | 3 | 6 | 时间轴区间代数、尾帧评分卡性质 | 78.0% |
| 互动剧 / 互动叙事 | 6 | 3 | 2 | **图结构不变量**（可达/无环/二元分支/结局） | 58.6% |
| 影视 Skill 路由与验收平台 | 5 | 2 | 3 | 触发词互斥（T1 规则）；无 Lean | 83.6% |
| 模型 / 供应商评测 | 4 | 0 | 2 | 无 Lean（统计与可复现性，T2 足够） | 70.0% |

**结论**：
1. 大部分业务验收可以立即用 T1 规则 + 标注 trace + 变异测试落地，**不需要为每个任务写 Lean 证明**。
2. 真正值得上 Lean 的是两类：**组合爆炸的图结构**（互动剧 184 节点、1.099e12 条路径）和**时间轴/区间代数**（分镜拼接、视频装配）；再加一类**规则本身的性质**（尾帧评分卡是否与业务硬规则一致）。
3. 第一张真实业务证书已跑通：Skill 路由需求 → VALID（2 条款，变异 2/2）→ 批量评估 pass@1 100%，bad trace 被 C1/C2 拒绝。

---

## 1. 为什么先做业务拆解，而不是直接写 Lean

业务需求直接翻译成 Lean 有三个问题：

| 问题 | 例子 | 后果 |
| --- | --- | --- |
| 需求不可判定 | "画面自然流畅""速度快" | Lean 里无法定义，硬写就是伪形式化 |
| 判定对象错位 | "四风格路由"其实是分类行为，不是数学定理 | 写证明不解决业务验收 |
| 证据链缺失 | 没有 trace / 产物 / 标注 | 证明对了也无法判定生产交付 |

因此拆解顺序是：**业务目标 → 交付物 → 能力 → 可评估任务 → 命题/不变量**。命题再按可判定性与成本分成 T1–T4，Lean（T3）只承接"数学性质确实决定业务正确性"的部分。

### 1.1 四层拆解模型

| 层 | 本仓库载体 | 内容 | 例子 |
| --- | --- | --- | --- |
| 业务组合 | `business/portfolio.json` | 业务线、负责人、交付物、证据 | 4 条业务线 |
| 能力 | `capabilities` | 业务链路上的能力单元 | 风格路由、资产、分镜、图不变量 |
| 任务 | `tasks` | 一次可验收的交付，含 clauses | 分镜脚本、尾帧判定、图 schema |
| 命题 | `clauses` / `invariants` | T1/T2 规则谓词，或 T3 Lean 定理 | `file_exists`、`json_schema`、`endings_reachable` |

### 1.2 拆解原则

1. **以交付物为锚**：每个 task 必须有一个可见产物（文件、JSON、视频、最终答案）或明确的最终答案。
2. **以现有验收材料为证据**：优先复用已有的测试集、判定器、标注、SOP；不凭空发明验收标准。
3. **先 T1 后 T2/T3**：能用规则确定的，绝不升级到 Lean；T3 只留给"穷举不可行、性质决定正确性"的问题。
4. **每个 error 条款都要能被证伪**：formalize 的变异测试要求检查器真的能拦住反例；没有反例的条款不许当硬门禁。
5. **每个 T3 命题要有证明策略**：定理陈述、数据来源、证明思路、预期工作量，缺一不可。

---

## 2. 业务全景（证据驱动）

业务事实来自工作区现有材料，而不是通用假设：

| 业务线 | 核心交付物 | 业务事实 / 证据 | 当前验收方式 |
| --- | --- | --- | --- |
| AI 专业影视 / 短剧 | 设定表、剧本、资产、分镜 JSON、逐镜视频、成片 | 四风格 skill 的 description/路由；24 条剧情版模拟 query；v1–v3 测试矩阵；山海经 V6.0 六条不可漂移规则 | 人工评审 + 测试集 + 看板 |
| 互动剧 | 结构 JSON、分章剧本、逐片段视频、成片、尾帧判定 | revision 401：184 节点 / 225 边 / 45 章 / 4 结局；45 个二元选择点；尾帧 155 yes / 67 no / 3 unknown；判定器 90.5% | 拓扑分析 + 判定器 + 24 条测试 |
| Skill 平台 | SKILL.md、验收矩阵、跑批结果、交付包 | 四风格路由对照；v3 测试数据 20 条 query；跑批报告/看板 | 路由准确率 + 人工抽检 |
| 模型评测 | benchmark 矩阵、跑批结果、对比报告 | 2025–2026 Benchmark 研究报告；批量请求脚本；多轮 runs | 指标对比 + 人工结论 |

> 说明：这是 v1 业务盘点。若公司还有未体现在工作区的业务线（如 ToB 交付、海外发行），只需在 `portfolio.json` 增加一个 business 条目，重跑 `roadmap` 即可生成新路线图。

---

## 3. 拆解结果总览（由生成器统计）

运行：

```bash
python3 -m lean_eval roadmap --portfolio business/portfolio.json --out roadmaps
```

输出：`roadmaps/00-portfolio.md`（总览）、`roadmaps/biz.*.md`（每条业务线）、`roadmaps/requirements/*.json`（25 个 requirement 骨架）、`roadmaps/portfolio_analysis.json`（机器可读统计）。

### 3.1 层级分布

| 指标 | 数值 |
| --- | --- |
| 业务线 / 任务 / 条款 | 4 / 25 / 61 |
| T1 规则任务 | 16 |
| T2 可执行规格任务 | 8 |
| T3 Lean 入口任务 | 1（互动剧图不变量） |
| 不变量 | 9（T3：4） |
| 状态 | ready 13 / scaffold 5 / planned 7 |
| 加权就绪度 | 72.9% |

### 3.2 为什么 T3 只有 1 个任务、却有 4 条 Lean 不变量

"任务"是可验收交付，Lean 证明往往不是独立交付，而是**嵌入任务的证明义务**：

- 互动剧的 `graph_guard` 是一个任务（T1 守卫 + T3 证明）；
- 其背后的不变量拆成多条定理：可达性、无环、二元分支、结局终止、章节覆盖；
- 影视任务 `storyboard` / `video` 不直接标 T3，但时间轴代数作为 `inv.film.timeline` 挂在交付链路上；
- 尾帧评分卡性质作为 `inv.film.tailframe_rule` 挂靠判定任务。

这避免了"为了 Lean 而 Lean"：证明服务于具体交付物，而不是另起一个研究项目。

---

## 4. 四条业务线的形式化路线

### 4.1 AI 专业影视 / 短剧（`biz.film-pro`）

**链路**：制作全局设定 → 剧本/分场 → 资产 → 分镜（JSON + 逐镜提示词）→ 逐镜视频 → 成片。

**任务拆解（10 个）**：

| 任务 | 层级 | 优先级 | 状态 | 关键条款 |
| --- | --- | --- | --- | --- |
| route 四风格路由 | T1 | P0 | ready | 命中 `movie-pro-*` 之一；不得"无法判断" |
| setting 设定表 | T1 | P0 | ready | durationSec/dialogueMode/dialect/palette/bgm；时长 15–300s |
| script 剧本/分场 | T1 | P1 | scaffold | 出场角色表；⊿ 画面/音效标记 |
| assets 资产清单 | T1 | P1 | ready | characters/scenes/props |
| storyboard 分镜 | T1 | P0 | ready | JSON 结构；最终答案含分镜表 |
| tailframe 尾帧判定 | T2 | P1 | scaffold | 合法 JSON；decision∈{yes,no}；不输出 unknown |
| video 逐镜视频 | T2 | P1 | planned | mp4 产物；步数预算 |
| delivery 交付包 | T1 | P2 | ready | 成片/分镜/资产齐全；大小合理 |
| style_policy 画风策略 | T1 | P2 | ready | 禁用"电影级/超写实/真人皮肤毛孔/游戏式肌肉" |
| acceptance 验收矩阵 | T1 | P2 | planned | 至少 10 条用例 |

**路线**：

| 阶段 | 时间 | 做什么 | 退出标准 |
| --- | --- | --- | --- |
| P0 | 第 1–2 周 | route/setting/storyboard/delivery/style_policy 的 T1 spec；接 formalize 证书 | 5 个 P0/P2 任务 valid，变异 100% |
| P1 | 第 3–6 周 | T2：时间轴不变量、资产引用闭包、尾帧回归（225 边/24 测试） | 历史 bad trace 全拒；注入缺陷 100% 捕获 |
| P2 | 第 7–10 周 | T3：`Timeline.lean` 时间轴代数；尾帧评分卡硬规则一致性 | 核心定理无 sorry；评分卡加前置闸门 |
| P3 | 第 11–16 周 | CI、v1–v3 回归看板、成本/延迟 | 风格/模型升级自动回归 |

**Lean 切入点**：

- `Timeline.lean`：`Clip(start,duration)`、`NonOverlapping`、`totalDuration`、拼接保持性；
- 已证：`totalDuration_append`、`nonOverlapping_tail`；
- 待证：`concat_nonOverlapping`（需边界前条件）、`map_preserves_total`；
- 尾帧评分卡：证明/反证"时间跳跃 ⇒ 不沿用"。当前 7 项打分卡在 `jump=-2`、阈值 3、其余 5 项各 +1 时，**存在 jump 但总分仍 ≥3 的路径**，与业务硬规则不一致 → 需要把时间跳跃改成前置硬闸门，而不是只扣分。

### 4.2 互动剧（`biz.interactive`）

**事实**：184 节点 / 225 边 / 45 章 / 4 结局 / 单起点 DAG / 45 个二元选择点；路径总数 **1,099,579,015,296**；尾帧标注 155 yes / 67 no / 3 unknown；判定器 90.5%。

**任务拆解（6 个）**：

| 任务 | 层级 | 优先级 | 状态 | 关键条款 |
| --- | --- | --- | --- | --- |
| schema 结构 JSON | T1 | P0 | ready | schemaVersion/projectId/graph；边 relation 值域 |
| graph_guard 图不变量守卫 | T3 | P0 | planned | T1：产物存在/结构；T3：6 类图定理 |
| tailframe 尾帧判定 | T1 | P0 | ready | 合法 JSON；decision∈{yes,no}；无 unknown |
| chapter 章节覆盖 | T2 | P1 | scaffold | missingChapters 为空 |
| video 片段视频 | T2 | P1 | planned | 逐片段 mp4；数量 ≥1 |
| version_diff 版本 diff | T2 | P2 | planned | added/removed/changed；无孤儿节点 |

**路线**：

| 阶段 | 做什么 | 退出标准 |
| --- | --- | --- |
| P0 第 1–2 周 | schema + 尾帧值域门禁；unknown=0 检查 | 新结构 JSON 全部过 T1 |
| P1 第 3–6 周 | T2 图算法：可达/出度/章节覆盖；225 边尾帧回归 | 注入 10 类结构缺陷全捕获 |
| P2 第 7–10 周 | T3 `InteractionGraph.lean`：8 条定理 | 核心定理无 sorry；与 T2 结果一致 |
| P3 第 11–14 周 | 版本 diff、视频装配一致性 | revision 升级自动回归 |

**为什么必须 Lean**：路径数 1.099e12，穷举/采样都无法证明"所有结局可达、无环、分支严格二元"；这些是**有限图上的可判定性质**，Lean 证明成本远低于全量枚举，且版本升级可重放。

**已知缺口**：3 条 unknown 必须在目标版本清零；当前数据每条边的 relation 需与版本冻结策略绑定（见 `inv.int.tailframe`）。

### 4.3 影视 Skill 平台（`biz.skill-platform`）

**任务（5 个）**：skill_contract（T1/P0）、routing（T1/P0）、matrix（T1/P1）、regression（T2/P1）、delivery（T1/P2）。

**第一张真实业务证书（已跑通）**：

```bash
# 1) 从业务骨架生成 valid spec（2 条款，变异 2/2）
python3 -m lean_eval formalize \
  --requirements business/first_spec/routing.requirement.json \
  --out formalized/routing
# => VALID, root 552496b47e3eaf21…, mutation kill 1.0

# 2) 用编译出的 task 批量评估（good 通过 / bad 被拒）
python3 -m lean_eval run \
  --tasks formalized/routing/task.jsonl \
  --traces formalized/routing/traces \
  --config formalized/routing/config.json \
  --out reports/formalized-routing --quiet
# => 通过率 100%，pass@1 100%，失败门禁 rule.C1×1 / rule.C2×1
```

产物：`formalized/routing/spec_certificate.json`、`reports/formalized-routing/certificate.json`、`reports/formalized-routing/dashboard.html`。

**路线**：P0 技能契约 + 路由 + matrix（T1）；P1 回归阈值与历史对比（T2）；P2 交付包与 CI。

### 4.4 模型 / 供应商评测（`biz.model-eval`）

**任务（4 个）**：matrix（T1/P1）、repro（T2/P1）、report（T1/P2）、cost（T2/P2）。

**路线**：先把矩阵/报告/复现信息 T1 化，再用 T2 统计阈值（成本、延迟、显著性）保证跨模型对比可复现。**不需要 Lean**：这里的正确性是统计/流程性质，不是数学定理；强行 Lean 化只会增加维护成本。

---

## 5. Lean 项目技术方案

### 5.1 互动剧图结构（`roadmaps/lean/InteractionGraph.lean`）

数据直接来自 revision 401：184 节点编号化、225 条边、起点/结局/选择点/story 点、边 relation。

| 定理 | 含义 | 证明策略 | 状态 |
| --- | --- | --- | --- |
| `path_trans` | 路径可传递 | 归纳 | ✅ 已证 |
| `start_reaches_all` | 所有节点从起点可达 | 为每节点构造路径证书 + `decide` | 待证 |
| `endings_reachable` | 4 个结局均可达 | 同上 | 待证 |
| `acyclic` | 无正长度回路 | 拓扑序 rank 严格递增 | 待证 |
| `choice_binary` | 选择点出度 = 2 | 逐节点 `decide`/数据引理 | 待证 |
| `story_single` | story 出度 = 1 | 同上 | 待证 |
| `ending_terminal` | ending 出度 = 0 | 同上 | 待证 |
| `relations_closed` | relation ∈ {yes,no} | 目标版本 unknown 清零后 `decide` | 待证 |
| `unknown_count_current` | 当前 unknown=3 | `decide`（已知缺口） | 待证 |

编译：`cd roadmaps/lean && lean InteractionGraph.lean` → exit 0，8 条 sorry warning（骨架成立，尚未证明）。

### 5.2 时间轴代数（`roadmaps/lean/Timeline.lean`）

定义：`Clip(start,duration)`、`finish`、`Compatible`、`NonOverlapping`、`totalDuration`。

| 定理 | 含义 | 状态 |
| --- | --- | --- |
| `totalDuration_append` | 拼接总时长 = 两者之和 | ✅ 已证 |
| `nonOverlapping_tail` | 去首片段仍无重叠 | ✅ 已证 |
| `concat_nonOverlapping` | 两个无重叠列表在边界兼容下拼接仍无重叠 | 待证 |
| `map_preserves_total` | 逐片段时长不变 ⇒ 总时长不变 | 待证 |

业务对应：分镜总时长守恒、视频装配无重叠、转码/裁剪不改变总时长（避免"成片 30s 变 27s"）。

### 5.3 尾帧评分卡性质（`inv.film.tailframe_rule`）

现有判定：场景/地点时段/文本相似/主语/同章/音效各 +1，时间跳跃 −2，总分 ≥3 → yes。

**形式化问题**：业务规则说"时间跳跃必须不沿用"，但评分卡并不保证：
`jump = −2`，其余 5 项最多 +5，总分最多 +3 → **仍可判 yes**。这是一个"规则与实现不一致"的典型例子。

路线：把时间跳跃改为前置硬闸门（jump 命中 ⇒ 直接 no，不进入打分），再证明 `timeJump_forces_no`；这比继续调权重更安全，也便于写 Lean 定理。

### 5.4 工具链与证书

- Lean **4.35.0** 固定（`docs/06`）；Lean 侧证书记录版本、公理集、statement 哈希。
- T3 证明完成后，把定理登记为 proof 条款（`statement_equals / no_sorry / axioms_subset / lean_compiles`），用 formalize 生成 spec 证书。
- 证明文件本身不进入运行时评估；运行时仍用 task + trace + 证书。

---

## 6. 从业务任务到证书的操作流程

```text
business/portfolio.json
  └─ roadmap（本命令）→ roadmaps/00-portfolio.md + biz.*.md + requirements/*.json
       └─ 业务方补 good/bad 样本（真实 trace）
            └─ formalize → VALID/INVALID + spec_certificate.json
                 └─ lean_eval run → execution certificate + dashboard
```

两级门禁不变：

1. **spec 门禁**：`formalize` exit 0（valid），证明"命题可判定、有反例、检查器有效"；
2. **run 门禁**：`lean_eval run` exit 0（verified），证明"这批 trace 真的满足命题"。

`task.jsonl` 带 `spec.verdict`；run 默认拒绝 invalid/unvalidated 产物（`--allow-unvalidated-spec` 显式放行）。

---
## 7. 治理与指标

| 指标 | 定义 | 目标 |
| --- | --- | --- |
| 加权就绪度 | (P0×3+P1×2+P2×1+P3×0.5) 按 ready/scaffold/planned 加权 | 每季度 +15pp |
| T1 覆盖 | 已 ready 的 T1/T2 任务 / 总任务 | P0 100% |
| 变异 kill 率 | targeted kill / 变异总数 | 100%（error 条款） |
| false accept | bad trace 被误判通过 | 0 |
| T3 完成度 | 无 sorry 定理 / 目标定理 | 每阶段 100% |
| 证书可复现 | 同输入重跑 root hash 一致 | 100% |

治理动作：

- `portfolio.json` 变更（新增业务/任务/优先级）→ 重跑 `roadmap` → diff 路线图 → 人工评审；
- 每季度评审一次 tiers：T3 证明成本高，必须证明其业务收益（返工/事故/审核成本）；
- 所有 P0 任务的 spec 证书进入 CI；invalid/unvalidated 阻断合并。

---

## 8. 风险与开放问题

1. **业务盘点边界**：当前 4 条业务线来自工作区材料；ToB 交付、海外发行等未覆盖，需要业务方确认。
2. **尾帧评分卡不一致**：已发现"时间跳跃仍可 yes"的规则漏洞；需要产品确认是否改为硬闸门（会改变判定结果）。
3. **3 条 unknown 边**：标注未完成；目标版本必须清零，否则 T2 回归口径不稳定。
4. **T3 证明工作量**：图不变量可达性证书 + 拓扑序 rank 是主要成本；建议先做 4 个核心定理（可达/无环/二元分支/结局），章节覆盖延后。
5. **视觉语义不可 Lean**：角色一致性、画风相似度属于 T2（CLIP/人工）或 T4；不要伪装成内核验证。
6. **模型评测无 Lean**：统计显著性需要 T2 + 冻结输入；强行形式化收益低。
7. **数据/标注 ownership**：graph 数据、尾帧标注、测试集由谁维护需明确，否则证书会过期。

---

## 9. 下一步（2 周）

| 天 | 动作 | 产出 |
| --- | --- | --- |
| D1–D2 | 业务方确认 4 条业务线/优先级；补充未覆盖业务 | portfolio v1.1 |
| D3–D5 | 为 5 个 P0 任务补真实 good/bad trace，跑 formalize | 5 份 spec 证书 |
| D6–D8 | 互动剧：unknown 清零；图检查器与 Lean 证明开工 | T2 checker + 2 条定理 |
| D9–D10 | 影视：时间轴 checker + 尾帧回归；确认评分卡闸门 | T2 checker + 规则决议 |
| D11–D14 | CI 接入；第一版业务看板 | run 证书 + dashboard |

**需要你们提供**：① 确认/补充业务线与优先级；② P0 任务的真实 trace（每条任务 3–10 条，含 1–2 条 bad）；③ 互动剧 revision 数据与尾帧标注的 owner；④ 是否同意把"时间跳跃"升级为硬闸门。

---

## 10. 文件索引

- 业务组合：[business/portfolio.json](../business/portfolio.json)
- 路线图总览：[roadmaps/00-portfolio.md](../roadmaps/00-portfolio.md)
- 业务线路线图：[film-pro](../roadmaps/biz.film-pro.md) · [interactive](../roadmaps/biz.interactive.md) · [skill-platform](../roadmaps/biz.skill-platform.md) · [model-eval](../roadmaps/biz.model-eval.md)
- Lean 骨架：[InteractionGraph.lean](../roadmaps/lean/InteractionGraph.lean) · [Timeline.lean](../roadmaps/lean/Timeline.lean) · [README](../roadmaps/lean/README.md)
- 首个业务 spec：[routing requirement](../business/first_spec/routing.requirement.json) · [spec 证书](../formalized/routing/spec_certificate.json) · [执行看板](../reports/formalized-routing/dashboard.html)
- 生成器：[lean_eval/business.py](../lean_eval/business.py) · CLI：`python3 -m lean_eval roadmap --help`
