# AI FDE × Lean：从业务需求到可自迭代验证闭环

> 2026-12-14 · [产品定位](journey/05-the-next-batch.md)与[首个可运行的方案交付实验](18-fde-delivery.zh.md)。用户可以从业务问题出发，无需自备 Agent。解决方案可以是工具、工作流或 Agent。多表整数任务已能按确认的规则生成独立程序，销售 PPT 运行器仍需要传入业务脚本。

> 2026-12-11 方向补充：涉及业务数据的任务，先完成取样、多表字段统一、关联验证和原 SQL 对账，再构造本体。最新前置架构与可运行实验见[数据先行的 Agent 自动化评估](13-data-grounded-evaluation.md)。本文中的具体业务夹具不限定项目适用范围。

> Spec v0.1 的工程实现与 HTML 说明见 [docs/12-fde-spec-implementation.html](12-fde-spec-implementation.html)（IR / DSL / G1–G9 / 合同冻结 / ProposalGate / Verdict v2）。
>
> 本文是 lean4agent 的产品/技术方案 v2：把 **AI FDE（Forward Deployed Engineer）** 与 **Lean 形式化验证** 结合，形成
> **需求 → 验收本体 → 自动 task → 自动 Lean 证明义务 → 自动评估 → 失败归因 → 修复 → 再评估** 的闭环。
> 已有基础：docs/08（需求→类 Lean 任务）、docs/10（业务拆解与 Lean 路线）、lean_eval 评估器、FDE MVP（ontology/leanify/fde_loop）。
> MVP 代码是「骨架可运行」而不是「全自动生产」；本文明确区分已落地与待建设。

---

## 0. 核心命题

**不要让 AI 直接写 Lean 证明，也不要让 FDE 只写 PRD。**
中间缺的是一层**可执行、可审计的验收本体（FDE Ontology）**：

```text
业务语言（模糊、多轮、含例外）
        ↓  AI FDE 抽取/澄清/决策
FDE Ontology（意图 / 现实 / 合同 / 形式化目标 / 演化）
        ↓  确定性编译器
task spec + 评估数据集 + Lean 证明义务
        ↓  评估器 / Lean 内核
证书（spec 证书 + run 证书 + proof 证书）
        ↓  失败归因（agent/spec/ontology/formal/evidence）
修复动作 → 版本升级 → 再评估（闭环）
```

一句话：**FDE 负责把“业务上什么叫对”变成机器可检验的合同；Lean 负责其中数学性质的内核级可信；Agent 负责在闭环里持续修复，但不得自证自判。**

---

## 1. 三个错位与对应解法

| 错位 | 典型做法 | 问题 | 解法 |
| --- | --- | --- | --- |
| 需求 → 交付错位 | FDE 写 PRD，工程凭理解实现 | 验收标准在脑内，无法自动判定 | 把验收写成 ontology + clauses |
| 交付 → 证明错位 | 直接让 LLM 把需求“翻译”成 Lean | 语句语义错、无数据绑定、无法评估 | 模板化 statement + 数据哈希 + 语义确认 |
| 证明 → 评估错位 | 有一个 Lean 定理就宣称可信 | 定理没覆盖业务失败模式；评估器可能放水 | spec 自验证 + 变异测试 + 双门禁 + 反例 |

**Lean 化的本质不是“写证明”，而是可判定、可证伪、可复现**（docs/08）。FDE 把模糊需求压缩成这三条性质；Lean 只在“数学性质决定业务正确性”时兜底。

---

## 2. AI FDE 是什么、不是什么

### 2.1 定义

AI FDE 是一个嵌入业务线的 agent（或 agent 团队），对以下四件事负责：

1. **需求建模**：把对话、文档、现有系统、历史事故，转成 FDE Ontology；
2. **验收设计**：为每条需求选择 T1 规则 / T2 可执行检查 / T3 Lean / T4 人工，并给出证据契约；
3. **闭环交付**：跑评估、读失败门禁、修 agent 或修 spec，直到 spec 有效 + 候选通过；
4. **信任管理**：维护假设、未决问题、决策记录、版本与证书，避免“改规则让自己通过”。

### 2.2 边界（必须写进制度）

| AI FDE 可以做 | AI FDE 不可以做 |
| --- | --- |
| 起草 ontology、生成澄清问题 | 自行批准 ontology 变更 |
| 选择模板生成 Lean 语句 | 自行确认定理语义正确 |
| 根据失败门禁提出修复方案 | 自己修改验收标准来让候选通过 |
| 生成/修复候选交付 | 伪造评估结果或跳过变异测试 |
| 汇总证据、写报告 | 替代 Lean 内核/人工终审 |

**核心机制：写者与判者分离。** FDE agent 可以提出 spec 变更，但变更必须走版本升级 + 独立复核 + 重新变异测试；Lean 证明由内核检查，不由 agent 自述。

---

## 3. 核心中间层：FDE 验收本体

### 3.1 五层结构

| 层 | 回答的问题 | 主要内容 | 编译到 |
| --- | --- | --- | --- |
| Intent | 为什么做、成功是什么、不做什么 | goal / non_goals / stakeholders / constraints / metrics | 任务标题、范围、停止条件 |
| Reality | 交付物是什么、数据长什么样、trace 怎么采 | artifacts / schemas / producers / consumers / trace contract | file/schema/trace 检查器 |
| Contract | 什么算通过、什么必须拒绝 | requirements: kind / tier / severity / check / evidence / confidence | task clauses + 样本 + 变异 |
| Formal | 哪些性质必须用数学证明 | formal_targets: template / data / theorems / trust | Lean 定义 + 定理陈述 + 证明义务 |
| Evolution | 哪些还不知道、谁决定、改了什么 | unknowns / questions / decisions / change_log / versions | 澄清问题、诊断动作、版本证书 |

### 3.2 一条 requirement 的字段（最小契约）

```json
{
  "id": "RU1",
  "statement": "结构 JSON 必须产出在 out/drama.json",
  "kind": "artifact",
  "tier": "T1",
  "severity": "error",
  "confidence": 0.98,
  "source": {"quote": "结构 JSON 是唯一事实源", "ref": "制作链路 SOP"},
  "acceptance": {
    "check": {"type": "file_exists", "path": "out/drama.json"},
    "evidence": {"artifact": "out/drama.json"}
  }
}
```

硬规则：

1. 没有 `source` 的条款不能被当作 error（无法追溯）；
2. T1/T2 必须有 `check`；T3 必须有 `formal_target`；T4 必须有 `rationale` 与人工流程；
3. 每条 error 条款必须至少能被一条 bad trace 或不变量反例证伪；
4. `confidence` < 0.7 自动进入澄清队列，不得直接当硬门禁。

### 3.3 本体不是 PRD

| PRD | FDE Ontology |
| --- | --- |
| 给人读 | 给编译器和人读 |
| 静态文档 | 可版本化、可 diff、可执行 |
| 验收靠会议 | 验收有 check/evidence/certificate |
| 变更靠口头 | 变更必须 bump version + 重跑变异 |
| 不含未决状态 | unknowns / blocking / decisions 显式建模 |

---

## 4. 端到端架构

### 4.1 流水线

```text
[0] Intake          对话/文档/工单/历史 trace
      ↓ 抽取 + 澄清
[1] Ontology        五层本体（draft → reviewed → active）
      ↓ 分诊 T1/T2/T3/T4
[2] Compile         requirement 包 + 样本 + config + task
      ↓ formalize
[3] Spec 自验证     lint → good/bad → 变异 → spec 证书
      ↓ 通过才允许跑
[4] Leanify         模板实例化 → Lean 定理陈述（sorry）→ 编译检查
      ↓ 证明（人工/LLM+tactics）→ 内核审计
[5] Evaluate        候选 trace × task → 门禁 → run 证书
      ↓ 失败门禁
[6] Diagnose        归因到 agent/spec/ontology/formal/evidence
      ↓ 修复动作
[7] Iterate         agent 修复或 spec/ontology 升版 → 回到 [2]/[5]
```

### 4.2 七个阶段的产物与门禁

| 阶段 | 产物 | 门禁 | 谁负责 |
| --- | --- | --- | --- |
| Intake | 原始资料、问答记录 | 至少有 goal + 一个可验收交付 | FDE |
| Ontology | ontology.json（版本化） | 结构校验 + 无 blocking unknown（active 前） | FDE + 业务 |
| Compile | requirement.json / config.json / samples | requirement 能编译且 valid | 编译器 |
| Spec 自验证 | spec_report.md / spec_certificate.json | lint 0 error + 样本无误判 + 变异 kill 100% | 评估器（独立） |
| Leanify/Prove | Lean 骨架 + manifest + 证明 | 语句编译；证明无 sorry + 公理白名单 | 形式化 + Lean 内核 |
| Evaluate | run report + certificate + dashboard | 候选 trace 全通过 | 评估器 |
| Diagnose/Iterate | 诊断报告 + 新版本证书 | 每次修改都有归因与回归 | FDE + 评估 |

### 4.3 Agent 角色（建议用 Agent Teams 实现）

| 角色 | 职责 | 写权限 |
| --- | --- | --- |
| FDE Lead | 编排、维护 ontology、做范围/风险决策 | ontology、decision log |
| Requirements Analyst | 抽取实体/流程/例外/trace 契约 | ontology 草稿 |
| Formalizer | 选模板、起草 Lean statement、证明搜索 | Lean 文件（受审） |
| Red Team / Evaluator | 造 bad trace、变异测试、挑战 spec | 测试集、不修改 spec |
| Registrar / Auditor | 证书、哈希、版本、公理审计 | 证书只读校验 |

**FDE Lead 不能兼任唯一 Evaluator。** Red Team 的 bad trace 与 FDE 的 good trace 分开维护。

### 4.4 状态机

```text
INTAKE → ONTOLOGY_DRAFT → CLARIFY → ONTOLOGY_REVIEWED
      → SPEC_DRAFT → SPEC_VALIDATED → EVAL → DIAGNOSED
      → (PATCH_AGENT | PATCH_SPEC | PATCH_ONTOLOGY | PATCH_FORMAL)
      → RE_EVAL → PROMOTE | ESCALATE
```

- `SPEC_VALIDATED` 之前不允许跑生产评估（防“坏 spec 跑出 PASS”）；
- `PATCH_SPEC` 必须 bump version 并重新跑 formalize 的 lint/样本/变异；
- `PROMOTE` 需要业务 + 评估 + 形式化三方签字（可自动检查签名/证书）。

---

## 5. 需求 → 本体：自动 FDE 前端

### 5.1 输入源

- 业务方对话/会议纪要/PRD；
- 现有系统 schema、SOP、历史事故；
- 真实 trace（成功/失败）、人工评审记录；
- 现有测试集/判定器/标注（最强证据）。

### 5.2 抽取管线（Phase 1 可接 LLM，Phase 0 手工）

1. **实体抽取**：stakeholders / artifacts / systems / schemas / trace fields；
2. **目标与反目标**：goal / non_goals / constraints / metrics；
3. **验收条款候选**：从“必须/不能/超过/至少/只能”句式抽 clause；
4. **可判定性分诊**：有现成 checker → T1；可写确定性检查 → T2；数学不变量 → T3；主观 → T4；
5. **证据绑定**：每条 clause 绑定 artifact/answer/process 证据；
6. **冲突检测**：条款互斥、阈值重叠、artifact 不存在；
7. **缺口生成问题**：无样本、低置信、无来源、范围不清、无 non-goals。

### 5.3 澄清问题生成（已实现）

`python3 -m lean_eval fde questions --ontology ...` 会为以下缺口生成问题：

| 缺口 | 示例问题 | 是否 blocking |
| --- | --- | --- |
| 无 bad trace | “请指出 1-3 条必须被拒绝的失败交付” | 是 |
| 无 non-goals | “这次验收明确不覆盖哪些情况？” | 否 |
| 条款无 source | “条款 RUx 的原始依据是什么？” | 否 |
| confidence < 0.7 | “判定标准是否已和业务确认？” | 否 |
| T4 条款 | “谁来人工复核、多久一次？” | 否 |
| 形式化目标未审 | “定理陈述是否准确表达业务规则？” | 否 |
| 未决 unknown | 由 unknown 自带问题 | 视 blocking |

### 5.4 分诊决策树

```text
能否用确定性谓词判定？
  是 → 现成规则（T1）或写 checker（T2）
  否 → 是否数学/结构不变量？
          是 → T3（模板化 Lean + 数据绑定）
          否 → 是否可人工/LLM 审核？
                  是 → T4（warning/info，不硬门禁）
                  否 → 需求不可判定：降级/拆细/拒绝
```

**T3 的准入条件**（缺一不可）：可数学定义；数据可快照；错误可被反例证伪；证明成本 < 业务收益；有明确 owner。

---

## 6. 本体 → 自动 Lean

### 6.1 自动形式化的三档（不要混为一谈）

| 档位 | 自动做什么 | 可信度 | v1 状态 |
| --- | --- | --- | --- |
| A. 模板实例化 | 从 ontology data 生成 Lean 定义 + 定理陈述 | 语法/类型可信；语义待确认 | ✅ 已实现（graph_invariants） |
| B. LLM 起草 statement | 从中文条款生成候选 Lean 语句 | 需语义审查 + statement mutation | 待建设 |
| C. LLM/策略证明 | 生成 tactics/lemma 搜索证明 | Lean 内核最终裁决 | 待建设 |

**自动生成的只是“证明义务”，不是“已证明”。** Leanify 生成的文件含 `sorry`，manifest 标记 `proof_status=sorry`，不得进入 T3 证书。

### 6.2 v1 模板：有限图不变量

输入：节点集合、边集合、起点、结局、选择点、story 点、边 relation。
生成：

- 类型/常量：`start`、`allNodes`、`edges`、`EdgeRel`、`outDegree`；
- 归纳关系：`Path`、`PathPos`；
- 辅助引理：`path_trans`（已自动证明）；
- 定理陈述：可达性、结局可达、无环、选择点出度 2、story 出度 1、ending 出度 0、relation 值域；
- 每条定理的证明体：`sorry`（待人工/策略补）。

生成文件带 `data_hash` 与 `file_hash`；数据或模板变化会改变哈希，防止“证明复用旧数据”。

### 6.3 Statement fidelity：自动形式化最大的风险

Lean 编译通过不代表定理表达了业务。需要三层校验：

1. **语义审查**：业务 + 形式化双人确认 `trust.statement_review=approved`；
2. **statement mutation**：对定理/数据做“弱化/反向/边界”变异，检查定理是否真的会失败；
   - 例：把“所有结局可达”改成“存在结局可达”→ 变弱，不应通过原证明；
   - 例：删一条边 → 可达性定理应失败；
3. **独立翻译**：用另一条路径（人工或第二个 agent）把同一业务规则写成独立 statement，比较差异。

### 6.4 可信边界

| 风险 | 控制 |
| --- | --- |
| 语句错 | 语义审查 + statement mutation + 独立翻译 |
| 数据旧 | data_hash 绑定；数据快照版本化 |
| 假证明 | Lean 内核 + 公理白名单 + `#print axioms` |
| 环境漂移 | Lean 版本固定（4.35.0）+ 工具链哈希 |
| 不可信输入 | 候选编译/证明隔离；禁止 `#eval/run_cmd/#exit` |
| 自证自判 | 证明者与审查者分离；注册表记录所有版本 |

### 6.5 Lean 任务与证书

证明完成后，把定理登记为 proof 条款（`statement_equals / no_sorry / axioms_subset / lean_compiles / lean_reproducible`），由 formalize 生成 spec 证书；执行证书由 run 生成。两层证书都绑定 ontology hash、data hash、工具链与配置。

---

## 7. 本体 → 自动评估

### 7.1 编译

`python3 -m lean_eval fde compile --ontology ... --out ...` 生成自包含包：

```text
ontology/
  requirement.json     # 只含 T1/T2 可判定条款
  config.json          # artifacts_root 等
  samples/             # 从 ontology 复制/解析的 good/bad trace
  artifacts/           # 验收对象快照
  ontology.json        # 快照（审计）
  compile_report.json  # 编译结果 + lint
```

### 7.2 样本与变异

- good trace 必须全过；bad trace 必须全拒；
- 每个 error 条款至少一个 targeted mutant；
- 未覆盖/未杀死 → spec invalid（不是 warning）；
- bad 样本只被 config 门禁拒绝时告警“未归因到条款”。

### 7.3 双门禁

| 门禁 | 命令 | 通过条件 | 失败含义 |
| --- | --- | --- | --- |
| Spec 门禁 | `lean_eval formalize` | valid + 变异 100% | 命题本身不可信，禁止评估 |
| Run 门禁 | `lean_eval run` | 全部 task verified | 候选交付未达标 |

### 7.4 Trace/evidence 契约

ontology 的 `reality.trace_contract` 规定必需字段与证据：
trace_id、task_id、messages、final.answer/artifacts、usage、tool_calls。
证据必须可追溯：artifact 路径、哈希、生成时间、agent/model 版本；不能只给截图或自然语言总结。

---

## 8. 自迭代：从失败到修复

### 8.1 五层归因

| 层 | 典型信号 | 修复方向 |
| --- | --- | --- |
| Agent | 候选 trace 失败门禁 rule.*；答案/产物缺失 | 改 prompt/工具/流程，重跑 |
| Spec | false accept、unkilled mutant、uncovered clause | 补条款/加强谓词/补变异 |
| Ontology | 低置信条款、blocking unknown、无 source、范围冲突 | 回业务澄清，改本体 |
| Formal | 定理 sorry/失败、statement review pending、数据哈希变化 | 补证明/改语句/重绑数据 |
| Evidence | good 被误伤、样本缺失、artifact 路径错 | 修证据/样本/环境 |

### 8.2 修复动作矩阵

| 诊断 | 先修什么 | 禁止 |
| --- | --- | --- |
| false accept | 补 ontology 缺口 + 加强 spec，再重跑 bad | 直接改坏样本为通过 |
| false reject | 核对 artifact/阈值/环境；补澄清 | 直接放宽所有 error |
| uncovered | 补 mutant 或拆 clause | 用 --allow-uncovered 长期放行 |
| 候选失败 | 修 agent/工具；若业务正常才动 spec | 改 spec 让当前候选通过 |
| 定理 sorry | 补证明/换更强模板 | 把 sorry 当已验证 |
| statement 未审 | 业务确认后再进证书 | LLM 自审自批 |

### 8.3 收敛与停止

- 成功：spec valid + 最近一轮候选全通过 + T3 证明无 sorry（若声明 T3）；
- 部分成功：T1/T2 通过，T3 证明待补 → 证书标注 `trust=static`；
- 升级：连续 N 轮同类失败 / 需要业务决策 / 成本超预算 → 交人；
- 回滚：新版本 spec 导致历史 good 回归 → 回滚版本并保留事故记录。

### 8.4 防奖励黑客

1. **验收标准与优化目标分离**：agent 不能同时改 spec 与候选；
2. **版本化 + 证书链**：每次 spec 变更都有 hash、diff、审批记录；
3. **holdout**：保留未参与调试的 bad trace/数据；
4. **变异测试**：spec 越松，变异越容易存活 → 自动暴露；
5. **独立评估器**：用另一个 agent/进程重算关键门禁；
6. **成本/时间预算**：防止通过无限重试碰运气。

### 8.5 版本与回滚

ontology、requirement、Lean 文件、config、评估器版本全部纳入证书；任何一项变化生成新 root hash。回滚是恢复到上一个完整证书，而不是只回滚单个文件。

---

## 9. 实例：互动剧图不变量（MVP 已跑通）

### 9.1 本体事实

- 184 节点 / 225 边 / 45 章 / 4 结局；路径数 1,099,579,015,296；
- 5 条 requirement：4 条 T1（artifact 存在、schema、答案报告、unknown=0）+ 1 条 T3（图不变量）；
- 1 个 formal target，7 条定理；1 个 blocking unknown（3 条 unknown 边处理方式）。

### 9.2 运行结果

```bash
python3 -m lean_eval fde analyze --ontology business/fde/interactive_graph.ontology.json
# 条款 5 · T1/T2/T3/T4 = 4/0/1/0 · 定理 7 · 就绪度 92.7%
# blocking unknown 1

python3 -m lean_eval fde compile --ontology ... --out formalized/fde/interactive/ontology
# 4 clauses → VALID，lint 0 error，样本 good/bad 1/1

python3 -m lean_eval fde leanify --ontology ... --out .../lean --check
# 生成 7 条定理 + 1 条已证辅助引理；Lean 编译 OK（含 sorry warning）

python3 -m lean_eval fde loop --ontology ... --out .../loop --candidates business/fde/candidates
# spec: valid, root 0f6ef4463f3e488c, mutation kill 1.0
# iter1: FAIL（RU1/RU2/RU3/RU4）
# iter2: PASS
# 闭环收敛: 是
```

### 9.3 诊断输出（节选）

- Ontology：关闭 blocking unknown U1；确认 FT1 定理语义；
- Formal：FT1 仍有 sorry，补证明后才能作为 T3 证书；
- Agent：iter1 候选失败门禁 RU1-RU4，修 agent 输出与证据。

这正是闭环该有的样子：**spec 先可信，再判断候选；候选失败先归因 agent，而不是直接改 spec。**

---

## 10. 指标体系

| 维度 | 指标 | 目标 |
| --- | --- | --- |
| 需求 | 条款覆盖率、blocking unknown 数、来源覆盖率 | P0 条款 100% 有 source |
| Spec | lint error、变异 kill、false accept/reject | 0 / 100% / 0 |
| Lean | 定理数、sorry 数、公理数、statement 审阅率 | T3 目标 0 sorry |
| Agent | pass@1、成本、延迟、修复轮次 | 按业务线设阈值 |
| 闭环 | 收敛率、平均迭代轮次、回归率 | 收敛率 > 80% |
| 信任 | 证书完整率、可复现率、独立复核率 | 100% |

---

## 11. 路线图

| 阶段 | 时间 | 目标 | 交付 |
| --- | --- | --- | --- |
| P0（已落地 MVP） | 当前 | 本体 schema / compile / leanify / loop / 诊断 | 互动剧实例 + 测试 + 文档 |
| P1 | 2-4 周 | LLM 抽取 ontology + 问题排序 + statement 起草 | intake agent；statement mutation；人工审阅 UI/CLI |
| P2 | 4-8 周 | 证明自动化 + 数据绑定 + holdout/回归 | Lean tactic 搜索；data snapshot；多业务接入 |
| P3 | 8-12 周 | 多 agent FDE + 生产集成 | Agent Teams 编排；CI/证书注册表；成本治理 |

**P1 的关键不是“让 LLM 写证明”，而是“让 LLM 把业务语言抽取成可审阅本体，并生成可变异验证的 statement 候选”。**

---

## 12. 风险与反模式

| 风险/反模式 | 后果 | 对策 |
| --- | --- | --- |
| 把 ontology 当 PRD 写 | 无法编译/无法证伪 | 每条 clause 必须有 check/evidence/tier |
| 直接让 LLM 输出 Lean theorem | 语句错但类型通过 | statement 审查 + mutation + 独立翻译 |
| 用 T3 包装主观质量 | 伪形式化 | T4 只 warning；T3 必须有数学定义与反例 |
| 为了通过而改 spec | 奖励黑客 | 写判分离、版本/证书、holdout |
| 只跑 good 样本 | 检查器放水 | formalize 强制 bad + 变异 |
| 证明有 sorry 也发证书 | 虚假可信 | proof_status 门槛；T3 证书要求 0 sorry |
| 数据/标注过期 | 证明与生产脱节 | data_hash + 版本化 + 定期回归 |

---

## 13. 代码地图与命令

| 能力 | 代码 |
| --- | --- |
| 本体校验/分析/问题/编译/诊断 | `lean_eval/ontology.py` |
| 自动 Lean 模板 | `lean_eval/leanify.py` |
| 闭环编排 | `lean_eval/fde_loop.py` |
| CLI | `lean_eval/cli.py`（`fde validate/analyze/questions/compile/leanify/loop/diagnose`） |
| 示例本体 | `business/fde/interactive_graph.ontology.json` |
| 示例候选 | `business/fde/candidates/iter1|iter2` |
| 测试 | `tests/test_fde.py` |
| 路线图 | `docs/10-business-lean-roadmap.md` |

一键演示：

```bash
bash scripts/run_fde_demo.sh
```

---

## 14. 下一步（需要你确认的决策）

1. **第一个真实业务**：用互动剧图不变量继续，还是换一个更高频的业务（分镜/尾帧/路由）？
2. **ontology 的 owner**：谁有权把 draft 改成 active？业务负责人是谁？
3. **T3 边界**：哪些数学性质愿意投入证明成本？首批建议只做图不变量 + 时间轴。
4. **数据/标注**：revision 数据、尾帧标注、样本 trace 由谁维护、多久刷新？
5. **自动化程度**：P1 是否允许 LLM 起草 ontology/statement？若允许，审批流程是什么？

先把这五个问题定下来，P1 就能按“真实业务 + 真实 trace + 真实 owner”推进，而不是继续堆 demo。

---

## 附录 A：Ontology 最小骨架

```json
{
  "ontology_id": "fde.<business>.v1",
  "version": "1.0",
  "status": "draft",
  "meta": {"business": "...", "owner": "...", "source": ["..."]},
  "intent": {"goal": "...", "non_goals": [], "stakeholders": [], "constraints": [], "success_metrics": []},
  "reality": {"artifacts": [], "trace_contract": {}},
  "requirements": [],
  "formal_targets": [],
  "evidence_model": {"samples": {"good_traces": [], "bad_traces": []}, "artifacts_root": "..."},
  "evolution": {"unknowns": [], "decisions": [], "change_log": []}
}
```

## 附录 B：失败 → 修复映射

| 失败信号 | 归因层 | 第一动作 |
| --- | --- | --- |
| good trace false reject | evidence/spec | 查 artifact 路径/阈值/样本污染；再决定是否放宽 |
| bad trace false accept | spec/ontology | 补条款或加强谓词；检查业务失败是否未建模 |
| uncovered error clause | spec | 补 mutant 或拆条款；禁止长期 --allow-uncovered |
| 候选门禁失败 | agent/evidence | 修 agent 输出/工具；spec 暂不动 |
| Lean 编译失败 | formal | 修 statement/data/imports；不是改评估标准 |
| Lean sorry | formal | 补证明或换模板；不得发 T3 证书 |
| statement review pending | ontology | 业务+形式化确认语义后再入证书 |
| blocking unknown | ontology | 回业务决策；关闭后 bump version |

## 附录 C：Lean 自动化的信任等级

| 等级 | 含义 | 可用于 |
| --- | --- | --- |
| L0 模板骨架 | 定理陈述可编译，含 sorry | 规划/评审，不得作为验收 |
| L1 语句已审 | statement_review=approved，仍 sorry | 需求确认，不得作为 T3 证书 |
| L2 内核证明 | 无 sorry，公理白名单通过 | T3 spec 门禁 |
| L3 数据绑定 + 复现 | L2 + data_hash + 工具链 + 重跑一致 | 生产级 T3 证书 |
