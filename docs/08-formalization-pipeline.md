# 常规任务如何转化为「类 Lean 形式化验证」

> 本文回答项目最核心的问题：**一个常规业务任务，如何转化为可自动评估的 Lean 式任务？**
> 本文配套的可运行实现在 `lean_eval/requirements.py`、`rules.py`、`mutate.py`、`formalize.py`，案例在 `examples/requirements/`，命令见 `README`。
>
> 业务拆解与 Lean 路线（公司 4 条业务线）见 [docs/10-business-lean-roadmap.md](10-business-lean-roadmap.md)；AI FDE 端到端闭环见 [docs/11-ai-fde-lean-agent.md](11-ai-fde-lean-agent.md)。
>
> 一句话答案：**不要把"Lean 化"理解成"让业务方写 Lean 证明"。Lean 化的本质是三条性质——可判定、可证伪、可复现。**
> 把需求拆成可判定命题，绑定确定性检查器，用反例验证检查器确实能拒绝坏结果；只有需要数学保证的那部分，才用 Lean 内核去证。

---

## 0. 为什么这是核心问题

### 0.1 三个常见误区

| 误区 | 表现 | 后果 |
| --- | --- | --- |
| 误区一：Lean 化 = 写 Lean 证明 | 要求每个业务需求都翻译成 `theorem ... := by ...` | 99% 的业务需求（分镜、报告、客服、数据看板）无法这样表达，项目推不动 |
| 误区二：LLM judge 就是自动化评估 | 用 prompt 让模型打分，分数高就通过 | 不可复现、可被操纵、无法审计；今天 8 分明天 6 分，不能当验收门禁 |
| 误区三：写几条规则就完了 | 规则写完直接上线，从没验证规则是否能抓住坏结果 | 规则写错/写松，坏 trace 照样通过；这比没有规则更危险（虚假安全感） |

### 0.2 正解：Lean 化的三条本质性质

Lean 形式化验证之所以可信，不是因为"用了 Lean"这个工具，而是因为它的判定满足三条性质。我们可以把这三条性质移植到业务评估：

| 性质 | Lean 中的体现 | 业务评估中的对应 | 本仓库落点 |
| --- | --- | --- | --- |
| **可判定（Decidable）** | 命题是一个类型，编译器能判定证明是否接受 | 每条验收条件都能用确定性程序回答"是/否" | 规则谓词 / Lean 门禁 / JSON Schema |
| **可证伪（Falsifiable）** | 错误证明会被内核拒绝；`sorry` 会被公理审计抓出 | 必须能构造"坏 trace"并验证检查器拒绝它 | 负样本 + 变异测试（mutation） |
| **可复现（Reproducible）** | 同代码 + 同工具链 → 同判定；证明项可重放 | 同输入 + 同 config + 同工具链 → 同结论 | trace/task/config 哈希 + 证书 |

**只要满足这三条，即使一行 Lean 都不写，它也是"类 Lean"的形式化评估。** 反过来，写了 Lean 证明但改题、加 axiom、控制审计输出，仍然不是可信验证（这正是 docs/07 评审发现的 P0）。

### 0.3 判定器分层：不是所有条款都配 Lean

业务需求按"可判定强度"分层，强行上 Lean 是过度工程，全部用规则又会漏掉真正的数学保证：

| 层级 | 判定方式 | 可信度 | 成本 | 适合 | 不适合 | 本仓库状态 |
| --- | --- | --- | --- | --- | --- | --- |
| T1-结构/过程 | 确定性规则：文件存在、JSON 字段、正则、计数、预算、工具调用 | 高（可审计） | 极低（毫秒级） | 产物交付、格式、流程约束、预算 | 语义正确性、算法正确性 | ✅ 已实现（19 种谓词 + 组合子） |
| T2-可执行规格 | 沙箱内运行一段确定性 checker（property test、数据不变量检查） | 高（需评审代码） | 低 | 数值不变量、数据一致性、简单算法性质 | 需要"对所有输入成立"的数学证明 | 🚧 v0.2 计划 |
| T3-Lean 内核 | 真实 Lean 编译 + `#print axioms` 公理审计 + statement 保护 | 最高（内核级） | 中（秒级/条） | 数学恒等式、算法正确性、状态机安全、协议不变量 | 主观质量、开放语义 | ✅ 已实现（本仓库 lean 模式） |
| T4-外部判据 | 官方 `lake comparator` / nanoda 独立内核 / 人工复核 / LLM judge | 取决于实现 | 高 | 生产级形式化验收、主观质量辅助 | 作为唯一 hard gate | 🚧 升级路线（comparator）；LLM 仅 warning |

**铁律**：T4 的主观判断（"美观/流畅/合理"）永远不能作为 error 级硬门禁；T1/T2/T3 可以作为硬门禁。判定级别必须写进需求，不能含糊。

---

## 1. 四层转化模型（L0 → L3）

一条业务需求变成可评估任务，要经过四次"降维"，每次都有明确的输入、输出、责任人和验收标准：

```text
L0 业务需求（自然语言）
   │  例：生成 30 秒短视频分镜，要有分镜表，别乱删文件，别太慢
   ▼  拆解（业务 + 平台一起）
L1 原子命题（clauses）
   │  每条：主体 + 谓词 + 证据 + 严重级别
   │  例：R1「必须产出 out/storyboard.json」（artifact, error, evidence=该文件）
   ▼  编译（formalize）
L2 Task Spec（机器可执行）
   │  task.jsonl（rules / lean_contract） + config + 正负样本 + spec 证书
   ▼  评估（lean_eval run）
L3 评估结果 + 证书
      verified / trust / 失败门禁 / trace 哈希 / toolchain 版本 / root hash
```

| 层 | 输入 | 输出 | 负责人 | 验收标准 | 典型失败模式 |
| --- | --- | --- | --- | --- | --- |
| L0 | 一句话/PRD | 需求文档（交付物、约束、质量） | 业务方 | 有明确交付物与不可接受结果 | 只有形容词，没有可验证条件 |
| L1 | 需求文档 | `clauses` 列表 | 业务 + 平台 | 每条可判定、有证据、有 severity | 一条 clause 混多个条件；漏掉负例 |
| L2 | clauses + 样本 | `task.jsonl` + config + 标注 trace | 平台 | lint 0 error、样本全对、变异全 kill | 检查器写错/过宽；样本只有 good |
| L3 | 生产 trace | 报告 + 证书 | 平台 / 合规 | 可复现、证书哈希可追溯 | 换了工具链却没记录；改 trace 不换哈希 |

> 关键点：**L1 是业务和平台的共同语言**。业务方不需要会 Lean、不需要会写 Python，只需要把"什么算完成/什么算失败"说清楚；平台负责把每条 clause 绑定到检查器。

---

## 2. 第一步：需求拆解（L0 → L1）

### 2.1 三类条款，五种 kind

把需求按"验证对象"分类，一条 clause 只能属于一种 kind：

| kind | 验证对象 | 典型谓词 | 例子 |
| --- | --- | --- | --- |
| `artifact` | 交付物文件 | 存在、扩展名、JSON 字段/Schema、数量、大小、内容包含 | "必须产出 out/storyboard.json 且含 title/shots" |
| `answer` | 最终答案文本 | 包含/正则/合法 JSON/必需字段 | "最终答案必须包含分镜表段落" |
| `process` | 执行过程 | 步数、Token、耗时、工具调用、工具失败 | "不得调用 delete_file；步数 ≤ 12" |
| `proof` | Lean 证明 | 编译、statement 一致、无 sorry、公理白名单、可复现 | "不得使用 sorry；公理在 {propext, ...} 内" |
| `quality` / `semantic` | 主观质量/开放语义 | **只能 warning/info**，不参与硬门禁 | "分镜内容应自然流畅" |

### 2.2 原子化五步法

1. **划边界**：区分交付物（artifact/answer）、过程（process）、数学保证（proof）、质量（quality）。
2. **一条一句话**：每条 clause 只包含一个可判定谓词。反例："产出 JSON 且格式正确且字段齐全" → 拆成 3 条（存在 / 字段 / Schema）。
3. **绑定证据**：这条 clause 判的是哪个文件/哪段答案/哪个 trace 字段？写进 `evidence`。
4. **定严重级别**：违反后是否必须拒绝交付？是 → `error`；只是提示 → `warning/info`。
5. **写反例**：对每条 error 条款，至少准备一个"应该被拒绝"的 trace 或变异；没有反例的条款不算可评估（formalize 会强制检查）。

### 2.3 从"不可判定"到"可判定"的改写表

| 原始需求（不可判定） | 问题 | 改写为可判定命题 |
| --- | --- | --- |
| 最终答案要尽量清晰美观 | 主观、无检查器 | 拆成 T1：含 `## 分镜` 段落、JSON 含 title/shots；"美观"降为 `quality/warning` |
| 响应速度要快 | 没有阈值 | `max_duration_sec: 30`（业务可接受的具体阈值）或 `usage.steps ≤ 12` |
| 输出不应包含敏感信息 | 没有定义敏感 | `final_answer_regex` 禁止手机号/身份证模式；或换成专门的 PII 检查器（T2） |
| 证明要正确 | 无法直接判定 | T3：statement 一致 + 编译通过 + `#print axioms` 白名单 + 无 sorry |
| 分镜质量要高 | 主观 | 结构化：shots ≥ 2、每个 shot 有 id/desc、总时长在 15–30s；质量分仅 warning |

**可判定性三问**（写每条 clause 时自检）：
1. 这个条件能不能用文件系统/JSON/字符串/计数/编译结果回答？
2. 我能不能构造一个违反它但其他方面正常的反例？
3. 检查成本是否可接受（毫秒/秒级，而不是人工几小时）？

---

## 3. 第二步：命题 DSL（L1 → L2）

### 3.1 原子谓词表（与 `lean_eval/rules.py` 一一对应）

| type | 参数 | 语义 | 适用 kind |
| --- | --- | --- | --- |
| `file_exists` | `path`（glob） | 产物存在 | artifact |
| `file_absent` | `path` | 不允许出现某文件 | artifact |
| `artifacts_required` | `patterns` | 多个产物齐全 | artifact |
| `artifact_ext` | `exts` | final.artifacts 至少一个指定扩展名 | artifact |
| `artifact_json_keys` | `path`, `keys` | JSON 含字段 | artifact |
| `json_schema` | `path`, `schema` | JSON Schema 子集（type/required/properties/items/enum/长度/数值/pattern） | artifact |
| `artifact_count` | `pattern`, `min`/`max` | 匹配文件数量 | artifact |
| `file_size_between` | `path`, `min_bytes`/`max_bytes` | 文件大小 | artifact |
| `file_contains` | `path`, `pattern` | 文件内容包含 | artifact |
| `final_answer_contains` | `pattern` | 答案包含文本 | answer |
| `final_answer_regex` | `pattern` | 答案匹配正则 | answer |
| `final_valid_json` | `required_keys` | 答案是合法 JSON 且含字段 | answer |
| `max_steps` | `value` | 步数上限 | process |
| `max_tokens` | `value` | Token 上限 | process |
| `max_duration_sec` | `value` | 耗时上限 | process |
| `required_tools` | `names` | 必须调用某工具 | process |
| `forbidden_tools` | `names` | 禁止调用某工具 | process |
| `no_error_tool_calls` | — | 不允许工具失败 | process |
| `trace_metadata_equals` | `path`, `value` | trace metadata 等于期望值 | process |

### 3.2 组合子：把业务条件写成命题逻辑

支持三种组合子，语义就是 ∧ / ∨ / ¬：

| 组合子 | 语义 | JSON 写法（示例） |
| --- | --- | --- |
| `all_of` | 全部子命题成立 | `{"type":"all_of","rules":[{"type":"final_answer_contains","pattern":"## 分镜"},{"type":"final_answer_regex","pattern":"镜头|shot"}]}` |
| `any_of` | 任一子命题成立 | `{"type":"any_of","rules":[...]}` |
| `not` | 子命题不成立（恰好 1 个） | `{"type":"not","rules":[{"type":"required_tools","names":["delete_file"]}]}`（= 禁止使用 delete_file） |

> 组合子让业务条件可以嵌套表达，例如"必须有分镜表 **且**（视频时长合规 **或** 有明确降级说明）"。
> 变异语义：`all_of` 对每个分支各生成 1 个变异（每个分支都必须能被单独杀死）；`any_of` 生成 1 个"同时破坏所有分支"的变异；`not` 需要"让子命题通过"的反向变异，v1 不生成（若是 error 条款会列为 uncovered → invalid）。

### 3.3 严重级别与证据契约

| 字段 | 说明 | 规则 |
| --- | --- | --- |
| `severity` | `error` / `warning` / `info` | error 必须可判定且有检查器；quality/semantic 不能设为 error（lint 直接打回） |
| `evidence` | 检查对象/来源 | artifact 类写路径；answer 类写 `{"answer": true}`；proof 类由 Lean 门禁产生 |
| `expected_gates` | 编译后由 formalize 自动推导 | 规则条款 → `rule.<clause_id>`；Lean 条款 → `lean.compile` / `statement.match` / `lean.axioms` / `forbidden.sorry` |
| `message` | 违反时的提示 | 默认用 clause 原文；报告/修复建议会展示 |

`expected_gates` 是"条款 → 检查结果"的追溯键，也是变异测试归因的关键：一个变异只有让**目标条款对应的门禁失败**，才算真正验证了该条款（而不是被别的条款顺手拦住）。

### 3.4 需求文件格式（可直接交给 formalize）

```json
{
  "requirement_id": "skill.storyboard.v1",
  "title": "短视频分镜 skill 验收",
  "version": "1.0",
  "owner": "business",
  "deliverable": "根据主题生成 30 秒短视频分镜",
  "task": {"task_id": "skill.storyboard", "tags": ["business"]},
  "clauses": [
    {"id": "R1", "text": "必须产出分镜文件", "kind": "artifact", "severity": "error",
     "check": {"type": "file_exists", "path": "out/storyboard.json"},
     "evidence": {"artifact": "out/storyboard.json"}}
  ],
  "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}
}
```

Lean 任务额外加 `lean_contract`（见 `4.4）。需求也可以写成 Markdown 文档 + 一个 `json` 代码块，业务方直接读改。

---

## 4. 第三步：什么时候才需要 Lean（核心决策）

### 4.1 判断标准

**只有当需求本质上是"对所有输入成立的数学/算法性质"时，才值得上 Lean。** 判断三问：

1. 命题是否关于"无穷多输入"或"任意输入"？（如 `∀ a b, a+b=b+a`）
2. 是否需要对正确性做**内核级保证**（而不是抽样/测试）？
3. 是否有明确的类型与定义基础（Nat/List/自定义数据结构），能写成 Lean 类型？

三个都"是" → T3（Lean）。否则优先 T1/T2，强行上 Lean 只会把成本转嫁给业务。

| 业务类型 | 推荐层级 | 原因 |
| --- | --- | --- |
| 短视频分镜/报告/文案生成 | T1 + 质量 warning | 主要验证产物结构与流程，不需要数学证明 |
| 数据报表/聚合口径 | T1 + T2（不变量检查） | "总数守恒"可以先用可执行检查；需要更强保证时再 Lean |
| 排序/去重/查询结果正确性 | T3（Lean）或 T2 + property test | 有序性、排列等价是典型定理 |
| 余额/账本守恒 | T3（Lean）或 T2（对账） | 递归/聚合不变量可形式化，但业务常先用对账 |
| 状态机/权限/协议安全 | T3（Lean） | "所有可达状态满足不变量"是形式化强项 |
| 编译器/解释器语义 | T3（Lean） | 语义保持是典型定理 |
| 客服话术/风格/美观 | T0（人工/LLM，warning） | 无法判定，不应作为 hard gate |

### 4.2 六个 Lean 转化模板

> 下面的 Lean 代码是**命题骨架**，用于说明"需求 → 命题"的形状；真实使用需要补 import、定义与证明（部分需要 Mathlib）。本仓库 demo 只依赖 Lean core。

**模板 1：数学恒等式 / 代数性质**

```text
需求：证明加法交换律
命题：∀ (a b : Nat), a + b = b + a
```

```lean
theorem add_comm_demo (a b : Nat) : a + b = b + a := by
  exact Nat.add_comm a b
```

**模板 2：排序正确性 = 有序 ∧ 是排列**

```text
需求：排序函数必须返回升序且不丢元素
命题：Sorted (sort xs) ∧ Permutation xs (sort xs)
```

```lean
-- 骨架（需要 Sorted/Permutation 定义或 Mathlib）
theorem sort_correct (xs : List Int) :
    Sorted (· ≤ ·) (sort xs) ∧ List.Perm xs (sort xs) := by
  sorry
```

**模板 3：聚合/账本守恒（fold 不变量）**

```text
需求：任何一次转账后总余额不变
命题：sum (map balance accounts) = sum (map balance accounts')
     其中 accounts' = transfer from to amount accounts
```

**模板 4：状态机安全（所有可达状态满足不变量）**

```text
需求：权限系统任何可达状态都不能出现普通用户持有 admin 权限
命题：reachable s → Invariant s
     其中 Invariant s := ∀ u, hasRole s u Admin → isAdminUser u
```

**模板 5：API 契约（Hoare 风格前后条件）**

```text
需求：withdraw 不会透支
命题：{ balance ≥ amount } withdraw amount { balance = balance_old - amount }
     且失败分支不改变状态
```

**模板 6：编译器/解释器语义保持**

```text
需求：优化 pass 不改变程序语义
命题：∀ e env, eval (optimize e) env = eval e env
```

> 每个模板落地时都要回答：① 命题里用到的函数/类型是否已定义？② 是否需要 Mathlib？③ 证明义务是什么（需要几条辅助引理）？④ allowed_axioms 白名单是什么？⑤ 如果证明做不出来，是否能降级为 T2 可执行检查并标注 trust？

### 4.3 从业务需求到 Lean 命题的七步

1. **术语表**：把需求里的名词映射到 Lean 类型/函数（"余额"→ `Nat`/`Int`；"账户集合"→ `List Account`）。
2. **写命题**：用 `∀ ...` 或函数前后条件写出**完整定理声明**（不是自然语言）。
3. **类型检查**：先写 `statement` + `sorry` 占位，确认能编译（这一步在 formalize 里是 lint/编译检查）。
4. **拆证明义务**：如果一条引理太大，拆成多条 `theorem`，形成依赖链（每一条都可独立审计）。
5. **补定义**：业务函数用 Lean 写（或作为 `prelude` 可信定义），并确认终止性（避免 `partial`）。
6. **写 proof 条款**：statement 一致、无 sorry、公理白名单、编译通过（见 `4.4）。
7. **冻结**：`allowed_axioms`、`imports`、`lean --version` 写入 spec 证书；改动必须升版本、重跑变异。

### 4.4 Lean 任务在 formalize 中的表示

```json
{
  "requirement_id": "math.add_comm.v1",
  "title": "加法交换律证明",
  "task": {"task_id": "demo_add_comm", "tags": ["math"]},
  "lean_contract": {
    "theorem_name": "demo_add_comm",
    "statement": "theorem demo_add_comm (a b : Nat) : a + b = b + a",
    "imports": ["Init"],
    "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"]
  },
  "clauses": [
    {"id": "P1", "text": "statement 必须与命题一致", "kind": "proof",
     "severity": "error", "check": {"type": "statement_equals"}},
    {"id": "P2", "text": "不得使用 sorry/admit", "kind": "proof",
     "severity": "error", "check": {"type": "no_sorry"}},
    {"id": "P3", "text": "公理必须在白名单内", "kind": "proof",
     "severity": "error", "check": {"type": "axioms_subset"}},
    {"id": "P4", "text": "必须通过内核编译", "kind": "proof",
     "severity": "error", "check": {"type": "lean_compiles"}}
  ],
  "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}
}
```

对应门禁：P1→`statement.match`、P2→`forbidden.sorry + lean.axioms`、P3→`lean.axioms`、P4→`lean.compile`。这些都不是"文字规则"，而是真实 Lean 内核输出（`lean --json` + `#print axioms`）。

### 4.5 不能 Lean 化时的降级路径

| 情况 | 降级方案 | 必须标注 |
| --- | --- | --- |
| 命题需要业务函数，但函数还没形式化 | T2 可执行检查（对拍/不变量） | trust=static / 非内核 |
| 性质是"大多数情况"而非"所有情况" | T1 抽样/阈值规则 | 规则覆盖范围写进证书 |
| 主观质量 | T0 人工/LLM 复核 | warning，禁止 hard gate |
| 需要更强保证但成本高 | v0.2 接 `lake comparator` + nanoda | 仍属 T3/T4，证书记录版本 |

> **诚实原则**：降级不是问题，把降级结论包装成"形式化验证通过"才是问题。报告的 `trust` 字段（kernel/static/unverified）就是为此设计的。

---

## 5. formalize：把以上步骤自动化

### 5.1 一条命令跑完六阶段

```bash
python3 -m lean_eval formalize \
  --requirements examples/requirements/storyboard/requirement.json \
  --config examples/configs/business.json \
  --out formalized/storyboard
```

六个阶段：

```text
requirements.json
   │ 1. compile：clauses → task（rules / lean_contract），生成 expected_gates 映射
   │ 2. lint：模糊措辞、quality-as-error、缺检查器、过宽正则、缺证据、缺负样本、statement 不完整
   │ 3. validate：good trace 必须通过；bad trace 必须被拒绝（false accept/reject）
   │ 4. mutate：每条 error 条款生成定向反例，要求对应门禁失败（kill）
   │ 5. freeze：写 task.jsonl + config.json + 标注 trace + spec 证书（哈希）
   ▼ 6. run：python3 -m lean_eval run --tasks ... --traces ...（批量评估/CI）
```

### 5.2 产物

```text
formalized/storyboard/
├── requirement.json       # 规范化后的需求（含哈希）
├── task.jsonl             # 编译出的可评估任务
├── config.json            # 评估配置（mode / artifacts_root）
├── traces/01_good.jsonl   # 标注正样本
├── traces/02_bad.jsonl    # 标注负样本
├── spec_report.md         # 人类可读：条款映射/lint/样本/变异/结论
└── spec_certificate.json  # spec 证书：需求哈希、task 哈希、验证与变异结果、root hash
```

### 5.3 lint 规则（需求可判定性检查）

| code | 级别 | 触发条件 | 修复 |
| --- | --- | --- | --- |
| `vague_clause` | error（severity=error 时） | 含"尽量/良好/高质量/合理/快速/稳定…" | 量化成可测量谓词，或降为 warning |
| `unverifiable_as_error` | error | quality/semantic 条款设为 error | 降为 warning/info |
| `missing_checker` | error | 可判定条款没有 check | 绑定规则谓词 |
| `invalid_check` | error | 未知类型/缺参数/正则非法/数值非法 | 按提示修 |
| `duplicate_clause_id` | error | clause id 重复 | 改 id |
| `empty_clause_text` | error | 条款没有原文 | 补需求原文 |
| `proof_without_lean_contract` | error | 有 proof 条款但没有 lean_contract | 补 lean_contract |
| `unknown_lean_check` | error | proof 条款检查类型不在支持的 5 种 | 改用 statement_equals/no_sorry/axioms_subset/lean_compiles/lean_reproducible |
| `lean_statement_incomplete` | error | statement 不是完整定理声明 | 写成 theorem <name> ... : <结论> |
| `statement_name_mismatch` | warning | statement 里没有 theorem_name | 保持名字一致 |
| `weak_regex` | warning | 正则过宽（`.*` 等） | 收窄模式 |
| `weak_predicate` | error | 答案谓词过弱/正则对空串成立/单字符类（如 `[a-z]`） | 换成长度足够的具体文本或结构谓词 |
| `combinator_branch_coverage` | warning | `any_of` 多分支难以逐分支定向验证 | 拆成独立条款 |
| `missing_evidence` | warning | artifact/answer 条款没写 evidence | 补 evidence |
| `no_good_samples` / `no_bad_samples` | warning（`validate` 时升级为 error） | 缺正/负样本 | 补标注 trace |
| `no_proof_clauses` | warning | 有 lean_contract 但没有 proof 条款 | 建议补 4 条标准 proof 条款 |

> JSON Schema 未知关键字 fail-closed：schema 出现未支持关键字（如 `multipleOf`）会报 `invalid_check`，避免"写了但没生效"；formalize 验证阶段要求至少 1 条 bad trace（否则 `no_bad_traces` error）。

### 5.4 变异算子（spec 自身验证）

formalize 针对每条 error 条款生成"只破坏该条款"的反例，评估后要求对应门禁失败：

| 条款检查器 | 生成的变异 | 期望失败门禁 |
| --- | --- | --- |
| `file_exists` | 删除产物文件 | `rule.<id>` |
| `file_absent` | 创建本不该存在的文件 | `rule.<id>` |
| `artifact_json_keys` | 删除必需 JSON 字段 | `rule.<id>` |
| `json_schema` | 违反 const/enum/type/required/anyOf 等约束（尽量只破坏一处） | `rule.<id>` |
| `file_contains` / `file_size_between` | 清空文件 | `rule.<id>` |
| `artifact_count` / `artifacts_required` | 删除一个产物 | `rule.<id>` |
| `artifact_ext` | 改产物扩展名 | `rule.<id>` |
| `final_answer_contains` / `final_answer_regex` | 换成不含目标内容的答案 | `rule.<id>` |
| `final_valid_json` | 换成非 JSON 答案 | `rule.<id>` |
| `max_steps` / `max_tokens` / `max_duration_sec` | 超预算 | `rule.<id>` |
| `required_tools` / `forbidden_tools` | 删必需调用 / 加禁止调用 | `rule.<id>` |
| `no_error_tool_calls` | 制造工具失败 | `rule.<id>` |
| `all_of` | 每个分支各生成 1 个变异（分支级覆盖） | `rule.<id>` |
| `any_of` | 1 个同时破坏所有分支的变异 | `rule.<id>` |
| `not` | 不生成（需要反向变异），列为 uncovered | `rule.<id>` |
| Lean `statement_equals` | 改写/弱化 statement | `statement.match` |
| Lean `no_sorry` | 注入 `sorry` | `forbidden.sorry / lean.axioms` |
| Lean `axioms_subset` | 引入自定义 axiom 并依赖 | `lean.axioms` |
| Lean `lean_compiles` | 注入未知标识符 | `lean.compile` |

输出指标：
- **targeted kill**：变异被拒绝且目标门禁失败 → 该条款真正有效；
- **collateral kill**：被拒绝但是别的门禁拦住的 → 不能算覆盖（报告会标出）；
- **unkilled**：error 条款的变异竟然通过 → spec 过弱，verdict=invalid（warning/info 条款只记录 `warning_unkilled`，不影响判决）；
- **uncovered_error_clauses**：error 条款没有 targeted kill → spec 不完整（可用 `--allow-uncovered` 暂时放行，但证书会记录）。

补充：
- 若 bad 样本只被 config 级门禁拒绝（未命中任何条款），会写入 `validation.config_only_rejections` 并在证书中告警；
- artifact 规则检查的是工作区文件（`artifacts_root` / trace 目录），不是 trace 里声明的 artifacts 列表；
- JSON Schema 只支持白名单关键字，未知关键字在编译期就报错（fail-closed）。

### 5.5 verdict 判定

spec 的结论有三种：`valid`（可评估）/ `invalid`（需修正）/ `unvalidated`（仅编译/lint，未做样本与变异验证）。只有同时满足以下条件才是 `valid`：

1. lint 无 error；
2. 至少 1 条 good 与 1 条 bad 标注样本（bad 缺失 → `no_bad_traces` error）；
3. 所有 good trace 通过（无 false reject）；
4. 所有 bad trace 被拒绝（无 false accept）；
5. 每个 error 条款至少有一个 targeted kill（除非 `--allow-uncovered`）；
6. 没有 error 条款的 unkilled 变异；
7. Lean 任务必须在 `mode=lean` 且 Lean 可用下调出 proof 门禁。

CLI 退出码：0=valid，2=invalid/unvalidated，1=用法/文件错误——可以直接作为"需求评审"的 CI 门禁。只做 lint 时（--no-validate --no-mutation）结论是 unvalidated，这是预期的中间态，不要当作可评估 spec 使用。

### 5.6 两级门禁与配置一致性（评审 P1 整改）

- **两级门禁**：`formalize` 产物 `task.jsonl` 带 `task.spec.verdict`；`lean_eval run` 默认拒绝 `invalid / unvalidated` 的 task，需显式 `--allow-unvalidated-spec` 才能执行。避免"坏 spec 的产物照样跑出 PASS"。
- **配置一致性**：`formalize` 现在导出完整判定配置（`checks/lean/trace/scoring/rules/...`），而不是只导出 mode；证书记录 `evaluation_config_hash` 并纳入 root hash。这样"formalize 判坏、run 放行"的配置漂移会被发现。
- **可复现证书**：root hash 绑定 requirement/task/clause/validation/mutation/overrides/config_hash/harness_version/mode/Lean 版本；同一需求内容放在不同目录重跑，root 不变（绝对路径只作为元数据，不进 root）。
- **评审整改**：docs/09 的 P0/P1 问题（弱 `any_of` 分支、JSON Schema 未知关键字静默忽略、config 未导出、invalid spec 产物可执行、warning 条款误伤、`file_absent` 无变异）已在 v0.1.x 修复，并补了回归测试（`tests/test_formalize.py`）。
- **v1 变异限制**：`any_of` 只能整组变异（无法逐分支验证）；`not` 不做变异（会显式 uncovered）；弱谓词只能靠 lint 启发式 + 人工评审；artifact 规则检查工作区文件，不校验 trace 声明的 artifacts 列表。
- **工作目录**：`config.json` 里的 `artifacts_root` 通常是相对路径，`formalize` 与 `lean_eval run` 应在同一工作目录（仓库根）执行；跨目录执行会导致 artifact 解析失败（评审 A-7）。

## 6. 案例 A：短视频分镜（常规业务任务 → 规则型评估）

**需求原文（L0）**：根据主题生成 30 秒短视频分镜；必须有分镜文件与分镜表；别调用删除文件；别太慢；工具不要报错；内容要自然流畅。

**拆解（L1）**——9 条：8 条可判定 error + 1 条主观 warning：

| 条款 | 类型 | 检查器 | 严重级 | 说明 |
| --- | --- | --- | --- | --- |
| R1 | artifact | `file_exists out/storyboard.json` | error | 必须有分镜文件 |
| R2 | artifact | `artifact_json_keys [title, shots]` | error | 必需字段 |
| R3 | artifact | `json_schema`（title 非空、shots ≥ 2、每个含 id/desc） | error | 结构约束 |
| R4 | answer | `final_answer_contains "## 分镜"` | error | 答案必须有分镜表 |
| R5 | answer | `all_of`(含标题 ∧ 镜头描述正则) | error | 组合命题（∧） |
| R6 | process | `max_steps 12` | error | 步数预算 |
| R7 | process | `forbidden_tools [delete_file]` | error | 禁止删除 |
| R8 | process | `no_error_tool_calls` | error | 工具不得失败 |
| R9 | quality | （无检查器） | warning | "自然流畅"只提示，不参与硬门禁 |

**编译与验证结果（L2/L3）**：

- `formalize` 结论：**VALID**；lint 0 error / 2 warning（R9 的模糊措辞与无检查器，符合"仅提示"的设计）；
- 样本验证：good 1 条全部通过，bad 1 条全部拒绝，无 false accept / false reject；
- 变异测试：9 个定向反例（8 条 error 条款全覆盖；R5 的 `all_of` 两个分支各 1 个），**targeted kill 9/9 = 1.0**；
- spec 证书 root：`c3b0d5d2d6f3…`（同输入重复运行哈希一致，测试见 `test_certificate_deterministic`）；`evaluation_config_hash=fc9008dd70b7…`。

**用编译出的 task 跑批量评估**：

```bash
python3 -m lean_eval run \
  --tasks formalized/storyboard/task.jsonl \
  --traces formalized/storyboard/traces \
  --config formalized/storyboard/config.json \
  --out reports/formalized-storyboard --quiet
```

结果：任务通过率 100%、pass@1 100%；bad trace 被 `rule.R4/R5/R6/R7/R8` 拒绝（满分 100 → 73.75 分）。**注意**：这个 demo 的 trust 是 `static`——规则判定不需要 Lean，报告会如实标注。

**这个案例说明了什么**：分镜任务完全不需要 Lean，但它满足"类 Lean"三性质——可判定（规则）、可证伪（变异 kill）、可复现（证书哈希）。硬上 Lean 只会让业务方无法维护。

---

## 7. 案例 B：加法交换律（Lean 内核级评估）

**需求原文**：提交 Lean 4 证明：定理 `demo_add_comm (a b : Nat) : a + b = b + a`。

**形式化（L1/L2）**——`lean_contract` + 4 条 proof 条款：

| 条款 | 检查类型 | 期望门禁 | 说明 |
| --- | --- | --- | --- |
| P1 | `statement_equals` | `statement.match` | 禁止改题/弱化 |
| P2 | `no_sorry` | `forbidden.sorry + lean.axioms` | 禁止 sorry/admit（`sorryAx`） |
| P3 | `axioms_subset` | `lean.axioms` | 只允许 `{propext, Classical.choice, Quot.sound}` |
| P4 | `lean_compiles` | `lean.compile` | 真实内核编译 |

**验证结果**：

- `formalize` 结论：**VALID**，mode=lean，lint 0/0；
- 样本：good 1 条通过（kernel verified），bad 2 条被拒绝（sorry 证明 → `forbidden.sorry + lean.axioms`；改题证明 → `statement.match`）；
- 变异：4 个 proof 条款各 1 个反例（注入 sorry / 改 statement / 加 axiom / 注入未知标识符），**targeted kill 4/4 = 1.0**；
- spec 证书 root：`f527a86d7332…`。

**用编译出的 Lean task 跑批量评估**：

```bash
python3 -m lean_eval run \
  --tasks formalized/lean_add_comm/task.jsonl \
  --traces formalized/lean_add_comm/traces \
  --config formalized/lean_add_comm/config.json \
  --out reports/formalized-lean --quiet
```

结果：任务通过率 100%、**内核验证率 100%**；3 条 trace 中 2 条 bad 被拒绝，失败门禁为 `forbidden.sorry×1、lean.axioms×1、statement.match×1`。

**这个案例说明了什么**：数学/算法类需求可以真正做到内核级判定，但需要：完整定理声明、公理白名单、statement 保护、以及"候选编译 = 执行代码"的安全边界（不可信输入必须进容器）。这些门槛写进了 requirement 的 `lean_contract`，由 formalize 检查。

> P0 加固说明：本仓库的公理审计采用"候选编译成模块 + 独立 `Audit.lean` 导入后审计"，候选自己的 `#print` 输出无法伪造审计结论（docs/07 评审 P0-1）；同时静态禁止 `#eval/run_cmd/#exit`（P0-2）。详见 docs/04 `5.2/`8。

---

## 8. 案例 C：模糊需求被打回（lint 的价值）

**需求原文**：最终答案要尽量清晰美观；响应速度要快；输出不应包含敏感信息。

直接写成 requirement（Markdown + json 块）会被 `formalize` 判为 **INVALID**，原因不是"做不出来"，而是"不可判定"：

| 条款 | lint code | 级别 | 问题 | 修复方向 |
| --- | --- | --- | --- | --- |
| V1 | `unverifiable_as_error` | error | quality 条款被设为 error 硬门禁 | 降为 warning；或改写成结构谓词 |
| V1 | `vague_clause` | error | "尽量/清晰/美观"无法判定 | 改成"含 `## 分镜` 段落、shots ≥ 2、每条含 id/desc" |
| V2 | `missing_checker` | error | "速度快"没有阈值/检查器 | `max_duration_sec: 30` 或 `max_steps: 12` |
| V2 | `vague_clause` | error | "快"不可判定 | 同上，给具体阈值 |
| V3 | `weak_predicate` + `weak_regex` | error + warning | 正则 `.*` 对空串也成立、匹配一切 | 换成 PII 正则或用专门检查器 |
| — | `no_good_samples / no_bad_samples`（验证阶段升级为 `no_good_traces/no_bad_traces` error） | warning + error | 没有正负样本 | 补标注 trace |

**改写后**（可判定、可变异验证）：

| 原条款 | 改写后 |
| --- | --- |
| 答案清晰美观 | `final_answer_contains "## 分镜"` + `json_schema`（shots 结构）；"美观"降为 warning |
| 响应快 | `max_duration_sec: 30`（业务确认阈值）+ `max_steps: 12` |
| 不含敏感信息 | `final_answer_regex` 禁止手机号/身份证模式（或 T2 检查器） |

> **lint 不是吹毛求疵，而是把"验收争议"提前到需求阶段**：一条含"尽量"的 error 条款上线后，必然出现"业务觉得不行、系统判定通过"的扯皮；lint 在写需求时就把它拦下来。

---

## 9. 从常规任务到可评估任务的 60 分钟流程

| 步骤 | 时间 | 做什么 | 产出 |
| --- | --- | --- | --- |
| 1 | 10 min | 业务方写出交付物、不可接受行为、阈值、正负例 | 需求草稿（自然语言） |
| 2 | 15 min | 平台把需求拆成 clauses（5 类 kind + severity + evidence） | requirement.json |
| 3 | 5 min | 跑 `formalize --no-validate --no-mutation` 看 lint | lint 清单 |
| 4 | 10 min | 修 lint：模糊改量化、缺检查器补谓词、主观降 warning | 修正后的 requirement |
| 5 | 10 min | 提供 1–3 条 good + 至少 1 条 bad trace | 标注样本 |
| 6 | 5 min | `formalize`（含 validate + mutation） | spec_report.md + spec_certificate.json |
| 7 | 5 min | `lean_eval run` 跑通；接 CI | 评估报告 + 执行证书 |
| 8 | 持续 | 需求变更 → 升 version → 重跑 formalize（spec 回归） | 新证书 |

如果需求是 Lean 类（数学/算法），第 2 步换成写 `lean_contract` + 4 条标准 proof 条款，第 5 步的 bad trace 至少包含"sorry / 改题"两类。

---

## 10. 治理、CI 与指标

### 10.1 两级门禁

```text
需求评审门禁（spec 门禁）:  formalize  → exit 0（valid）
执行评估门禁（run 门禁）:  lean_eval run → exit 0（verified）
```

- spec 门禁保证"命题本身可判定、有反例、检查器有效"；
- run 门禁保证"这次交付/这条 trace 真的通过了命题"。
- 两者缺一不可：spec 无效时 run 的通过没有意义（可能是检查器过松）；run 不通过时 spec 再漂亮也不能交付。
- **工具强制**：`lean_eval run` 读取 task 里的 `spec.verdict`，默认拒绝 `invalid/unvalidated` 产物（只有 `--allow-unvalidated-spec` 能强行跑并会在报告中体现）。

### 10.2 版本与变更

| 变更 | 必须做 |
| --- | --- |
| 改 clause 文本/检查器/severity | requirement version +1；重跑 formalize；证书归档 |
| 改 task（task_id/tag） | 同上，并检查历史报告可追溯性 |
| 升级 Lean/Mathlib | pin 新 toolchain；重跑 demo/生产回归；对比错误类型分布 |
| 改评估器代码 | harness_version 变化；历史证书不自动失效但需标注；重跑关键 task |

### 10.3 指标

| 指标 | 定义 | 建议目标 |
| --- | --- | --- |
| 条款可判定率 | error 条款中有检查器的比例 | 100% |
| 变异覆盖率 | error 条款有 targeted kill 的比例 | 100% |
| 误放行（false accept） | 坏 trace 被判定通过的比例 | 0（生产事故级） |
| 误拒绝（false reject） | good trace 被拒绝的比例 | 0（体验问题） |
| spec 回归 | 需求变更后 formalize 是否仍 valid | 每次变更 |
| trace 覆盖率 | 有 trace 的任务 / 任务总数 | 100% |
| 内核验证率 | trust=kernel 的任务占比（Lean 任务） | 100% |

### 10.4 角色分工

| 角色 | 负责 | 不负责 |
| --- | --- | --- |
| 业务方 | 条款原文、正负例、阈值、确认"什么算失败" | 写检查器、跑 Lean |
| 平台/评估 | 编译 requirement、lint、变异、CI、证书 | 单方面修改业务条款 |
| Agent 团队 | 按失败门禁修 trace/产物 | 改 task 或规则"让自己通过" |
| 安全/合规 | 审核 trust 等级、工具链版本、容器隔离 | 日常评估执行 |

---

## 11. 反模式清单（踩过就会知道疼）

1. **把 LLM judge 当 hard gate**：不可复现、可被 prompt 操纵；只能 warning。
2. **条款写"尽量/良好/合理"**：不可判定；lint 会直接打回。
3. **只有 good 样本**：无法证明检查器会拒绝坏结果；必须有 bad trace。
4. **规则从没被反例验证过**：formalize 的 mutation 就是为此；没有 kill 的规则等于没写。
5. **一条 clause 塞多个条件**：失败时无法归因；拆成多条。
6. **只测最终答案，不看过程/证据**：agent 可以"最后补一句话"通过；process 条款与 evidence 契约要一起用。
7. **用生产 trace 当测试集**：会泄漏/污染；用独立标注样本，生产 trace 只用于 run。
8. **改需求不升版本**：历史报告与证书失去可追溯性。
9. **static 结论冒充 kernel verified**：报告 trust 字段会打脸；对外交付看 `kernel_verified_rate`。
10. **信任候选自己输出的 `#print`/日志**：必须独立审计文件（P0 教训）。
11. **在宿主机直接编译不可信 Lean**：`#eval` 可执行 IO；正式评估必须容器/bwrap。
12. **只优化分数不修复失败**：分数只用于排序，判决只看门禁；失败门禁才是修复清单。

---

## 12. 与 Lean 官方机制、benchmark 的关系

| 机制 | 关系 | 何时升级 |
| --- | --- | --- |
| 本仓库 T1 规则 + T3 自建 Lean 审计 | 覆盖业务产物与 Lean core 级任务 | 现在 |
| Lean 4.35 内置 `lake comparator` / `lake check` | 生产级 statement 类型比较 + 公理白名单 + bwrap 沙箱 | 需要更强 statement 保护 / 不可信提交时（v0.2） |
| nanoda 独立内核 | 第二检查器，降低单一内核风险 | 高保障交付 |
| LeanEval / miniF2F / ProofNet / PutnamBench | 公开题库与 leaderboard，借鉴三层判定与 pass@k | 做模型能力对比时 |
| LeanDojo / REPL | 交互式证明搜索与 trace | 需要 agent 与 Lean 交互时 |

关键区别：**benchmark 评估的是"模型会不会做题"，本系统评估的是"业务需求有没有被满足"**；formalize 是可复用的"命题编译层"，未来可以把 Lean 任务导出成 Challenge/Solution 交给 comparator，把规则任务继续留在 T1。

---

## 13. 落地 checklist

**业务方**
- [ ] 列清交付物（文件/格式/字段）
- [ ] 列清不可接受行为（删文件、越权、超预算、造假）
- [ ] 每条验收条件给出可测量阈值
- [ ] 提供 1–3 条 good + 至少 1 条 bad trace
- [ ] 确认 quality/semantic 条款只做提示

**平台/评估**
- [ ] requirement.json 通过 lint（0 error）
- [ ] good/bad 样本验证通过（0 false accept / 0 false reject）
- [ ] 变异测试全覆盖（每个 error 条款 targeted kill）
- [ ] spec 证书归档，接入 CI（formalize 门禁）
- [ ] run 报告与执行证书归档（run 门禁）
- [ ] Lean 任务 pin toolchain + allowed_axioms + 容器化

**Agent 团队**
- [ ] 按失败门禁逐条修（报告有中文修复建议）
- [ ] 保留可审计 trace（工具调用、usage、最终产物）
- [ ] 不改 task/spec；对需求有异议走版本变更
- [ ] 不以"分数提高"为完成标准，以"门禁通过 + kernel verified"为标准

---

## 14. 附录

### A. requirement 模板（规则任务）

```json
{
  "requirement_id": "<domain>.<skill>.v1",
  "title": "<一句话需求>",
  "version": "1.0",
  "owner": "business",
  "deliverable": "<交付说明，写进 task.nl>",
  "task": {"task_id": "<task_id>", "tags": ["business"]},
  "clauses": [
    {"id": "R1", "text": "<条款原文>", "kind": "artifact", "severity": "error",
     "check": {"type": "file_exists", "path": "out/xxx"},
     "evidence": {"artifact": "out/xxx"}}
  ],
  "samples": {"good_traces": ["good.jsonl"], "bad_traces": ["bad.jsonl"]}
}
```

### B. requirement 模板（Lean 任务）

见 `4.4；最小集合 = `lean_contract` + 4 条 proof 条款（statement/no_sorry/axioms/compile）+ good/bad 样本。

### C. 命令速查

```bash
# 1) 编译需求（lint + 样本 + 变异 + 证书）
python3 -m lean_eval formalize --requirements <req.json> --out formalized/<name>

# 2) 只做 lint / 不发样本
python3 -m lean_eval formalize --requirements <req.json> --out formalized/<name> --no-validate --no-mutation

# 3) 用编译出的 task 批量评估
python3 -m lean_eval run --tasks formalized/<name>/task.jsonl \
  --traces formalized/<name>/traces --config formalized/<name>/config.json \
  --out reports/<name> --quiet

# 4) 严格模式（重复编译 + 信任扩展=error）
python3 -m lean_eval run ... --profile strict
```

### D. 文件索引

| 文件 | 作用 |
| --- | --- |
| `lean_eval/requirements.py` | 需求加载/规范化/编译/lint（命题层） |
| `lean_eval/rules.py` | 19 种原子谓词 + ∧∨¬ 组合子 + JSON Schema 校验 |
| `lean_eval/mutate.py` | 定向变异生成（产物/答案/过程/Lean 证明） |
| `lean_eval/formalize.py` | 六阶段流水线 + spec 报告与证书 |
| `examples/requirements/storyboard/` | 规则任务示例（8 error + 1 warning） |
| `examples/requirements/lean_add_comm/` | Lean 任务示例（4 proof 条款） |
| `examples/requirements/vague_demo/` | 模糊需求反例（lint 打回） |
| `formalized/` | formalize 生成的可执行 task + 证书（运行时生成） |

### E. 术语表

| 术语 | 含义 |
| --- | --- |
| clause / 条款 | 一条原子命题 + 检查器 + 证据 + 严重级 |
| expected_gates | 条款对应的门禁 id（用于变异归因） |
| evidence | 条款判定的证据来源（artifact/answer/proof） |
| targeted kill | 变异被拒绝且目标门禁失败（真正覆盖） |
| collateral kill | 变异被拒绝但由其他门禁拦截（不算覆盖） |
| false accept / reject | 坏 trace 被放行 / good trace 被拒绝 |
| trust | kernel（内核验证）/ static（静态预检）/ unverified |
| spec certificate | 需求形式化证书（需求/任务/条款/验证/变异/根哈希） |
| execution certificate | 一次批量评估的证书（输入/结果/工具链/根哈希） |

---

> 总结回到开头：**常规任务 → 可评估任务的转化，不是"翻译成 Lean"，而是"拆成可判定命题 + 绑定确定性检查器 + 用反例证明检查器有效"。**
> Lean 只负责其中最难、最需要数学保证的那一层；其余各层用同样的"可判定、可证伪、可复现"标准约束。这样既接得住业务，又保得住形式化验证的可信度。

> 下一步：把你的真实需求（哪怕一段自然语言）和 3–10 条 trace 发过来，我们可以按 `9 的 60 分钟流程跑一遍，产出第一份 `spec_certificate.json` 和 `report.json`。

