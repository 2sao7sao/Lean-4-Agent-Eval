# 类 Lean 形式化验证的自动化评估方案（trace 驱动）

> 本文是这套工具的设计说明与落地手册。目标：让公司的 agent / skill 业务能够像"过 Lean 形式化验证"一样，用**确定性检查器 + 可复现证据 + 证书**快速通过验收，而不是靠人肉评审或 LLM 打分。
>
> 配套实现：`lean_eval/`（Python 标准库，无第三方依赖）；示例：`examples/`；调研：`docs/03-ecosystem-and-eval.md`；学习资料：`docs/01`、`docs/02`。

---

## 0. TL;DR（一页纸）

| 问题 | 答案 |
| --- | --- |
| 评估对象是什么 | agent 的一次执行轨迹（trace）：消息、工具调用、最终产物（Lean 证明 / 业务 artifact / final answer） |
| 需求如何形式化 | 业务需求 → 原子条款（artifact/answer/process/proof/quality）→ 绑定检查器 → 正负样本 + 变异测试验证 spec 本身；见 `docs/08` |
| 判定依据是什么 | **确定性检查器**：静态审计（sorry/axiom/statement/imports/工具策略）+ 可选 Lean 内核编译与公理审计 + 声明式业务规则 |
| 什么是"通过" | 全部 **error 级硬门禁**通过；报告给出 `verified`、信任级别（kernel / static / unverified）与逐条证据 |
| 如何防"作弊" | statement 逐字保护、`#print axioms` 白名单、sorryAx 检测、import 白名单、拒绝 native_decide/unsafe/extern、重复编译一致性、trace 哈希 |
| 如何快速通过 | ① 把验收条件写成 task（命题或规则）→ ② 采 trace → ③ 本地 static 预检秒级反馈 → ④ CI 内核验证 → ⑤ 出具证书 |
| 和 Lean 的关系 | 同构：task = 命题，trace = 证明尝试，检查器 = kernel，通过报告 = 证明项；不重造 Lean，v1 直接调用真实 Lean 4.35.0 内核 |

三条设计原则：

1. **trace 只作证据，不作判定依据**。判定永远由确定性检查器给出；LLM 只负责生成/修复，不参与裁决。
2. **最小可信基**。检查器只依赖 Python 标准库 + Lean 内核；任何"看起来对"的材料都不算数。
3. **每个通过项都有证据**。门禁结论 = 输入哈希 + 工具链版本 + 命令 + 原始输出 + 证书根哈希，可被第三方重放。

---

## 1. 为什么用 Lean 的思路做业务评估

### 1.1 Lean 形式化验证为什么可信

- **内核小且确定**：命题被编译器翻译成证明项，只有 kernel 的少数规则能构造出证明；不靠"评审员觉得对"。
- **反作弊是内建的**：`sorry` 引入 `sorryAx`、自定义 `axiom` 会进入公理集合、`native_decide` 引入编译器信任扩展——它们都能被 `#print axioms` 审计出来。
- **失败可分类**：语法错误 / 未知标识符 / 类型不匹配 / tactic 未完成目标 / 超时，各有稳定诊断格式。
- **可复现**：同一份代码 + 同一工具链版本，判定一致；工具链版本本身写进证书。

### 1.2 业务评估的痛点与同构解法

| 业务评估痛点 | Lean 式解法 | 本工具落点 |
| --- | --- | --- |
| LLM judge 漂移、不可复现 | 确定性检查器 | 静态审计 + 真实 Lean 内核 + JSON 规则 |
| "看起来完成了"就通过 | 证明必须过 kernel | 全部 error 门禁通过才算 verified |
| 跳过未验证的检查项 | sorry 不可接受 | 空证据 / 占位 / 未执行 → 显式失败 |
| 信任不可信的外部依赖 | 公理白名单 | `#print axioms` + allowed_axioms |
| 结论无法追责 | 证明项可检查 | certificate.json（输入/结果/根哈希） |
| 只测最终结果，不看过程 | 评估证明尝试轨迹 | trace 级统计（步数、Token、尝试次数、工具调用） |

### 1.3 概念映射（Lean ↔ 本评估器）

| Lean 概念 | 本评估器对应物 | 代码位置 |
| --- | --- | --- |
| 业务需求（自然语言） | 条款 clauses（可判定命题 + 证据 + 严重级） | `lean_eval/requirements.py`、`formalize.py` |
| theorem statement（命题） | task spec（`lean.statement` / `rules`） | `lean_eval/tasks.py` |
| proof term（证明项） | trace 中抽取的最终候选证明 / artifact | `lean_eval/extract.py` |
| kernel（内核） | 静态审计 + Lean 编译 + 公理审计 + 规则引擎 | `lean_eval/checks.py`、`lean_runner.py`、`rules.py` |
| `sorry`（占位符） | 缺失证据 / 占位 artifact / 未执行的检查 → 显式失败 | `checks.py` |
| `axiom`（公理） | 不可信外部依赖（LLM judge、人审、未固定版本数据） | 不进硬门禁，只做辅助信号 |
| `#print axioms` | certificate 的公理/依赖审计 | `lean_runner.py` |
| compile error | 门禁失败 + 错误分类 + 修复建议 | `score.py` |
| `lake comparator` | 生产级 statement 一致性 + 公理白名单检查（见 `5.3） | 路线图 |
| pass@k | 每条任务多条 trace 的求解率 | `score.py` |

---

## 2. 总体架构

```text
                          ┌──────────────────────────────┐
                          │  tasks/*.jsonl（命题/规则）   │
                          └──────────────┬───────────────┘
                                         │
┌────────────────┐    ┌─────────────────▼────────────────┐    ┌──────────────────────┐
│ traces/*.jsonl │ →  │ 1. 归一化（trace.py）             │ →  │ 2. 候选抽取（extract）│
│ (agent 轨迹)    │    │    messages / tool_calls / final  │    │    final.proof > 代码块│
└────────────────┘    └─────────────────┬────────────────┘    │    > 工具写入 > artifact│
                                        │                     └──────────┬───────────┘
                                        ▼                                │
                     ┌──────────────────────────────────────────────────▼───────────┐
                     │ 3. 确定性检查器                                                │
                     │    a) 静态审计：sorry/admit/axiom/native_decide/unsafe/extern │
                     │       statement 保护、import 白名单、工具/预算策略             │
                     │    b) 规则引擎：产物存在、JSON 字段、答案格式、步数/工具         │
                     │    c) Lean 内核：编译（lean --json）+ #print axioms 公理审计    │
                     └──────────────────────────────┬───────────────────────────────┘
                                                    ▼
                     ┌──────────────────────────────────────────────────────────────┐
                     │ 4. 判定：全部 error 门禁通过？ → verified / trust(kernel|static)│
                     │ 5. 评分：门禁加权分 + 效率分 - 作弊扣分（只用于排序）            │
                     │ 6. 报告：report.json / summary.md / dashboard.html / certificate│
                     └──────────────────────────────────────────────────────────────┘
```

模块职责表：

| 模块 | 职责 | 可信性 |
| --- | --- | --- |
| `trace.py` | 读取任意格式 trace，归一化消息/工具调用/usage，计算输入哈希 | 只读转换；不参与判定 |
| `extract.py` | 从 final、消息代码块、工具写入、artifact 中抽取候选证明（去重、按优先级） | 纯字符串规则，确定性 |
| `checks.py` | 静态审计与修复建议 | 确定性；关键词扫描基于去注释后的代码 |
| `requirements.py` | 需求加载/规范化/编译成 task/lint（条款 → 检查器 + 证据 + 期望门禁） | 确定性；不可判定条款显式失败 |
| `mutate.py` | 为每条条款生成定向反例（变异测试），验证检查器确实能拒绝坏 trace | 确定性；不修改原始 artifact（沙箱复制） |
| `formalize.py` | 需求 → task → lint → 样本验证 → 变异 → spec 报告/证书 | 证书哈希绑定需求/task/验证/变异 |
| `rules.py` | 声明式业务规则（19 种原子谓词 + `all_of/any_of/not` 组合子） | 确定性；未知规则显式失败 |
| `lean_runner.py` | 组装验证单元、调用 Lean（超时/rlimit/临时目录）、解析 `--json` 诊断、公理审计、重复编译 | 依赖 Lean 内核；版本写进证据 |
| `score.py` | 跑完整流水线、硬门禁判定、评分、聚合指标 | 判定逻辑集中、可审计 |
| `report.py` | JSON/Markdown/HTML 报告 + 证书 | 证书哈希覆盖输入与结果 |
| `cli.py` | run / formalize / doctor / check / init | 退出码 0/2/1，可进 CI |

数据流约束：

- trace 文件是**不可变输入**；报告记录其 sha256（`trace_hash`），事后改 trace 会导致证书对不上。
- 每次评估在独立临时目录编译；候选代码不能写项目目录（v1 用 temp dir；生产建议容器/bwrap）。
- 判定与评分分离：评分只用于排序/改进，**不改变通过判决**。

---

## 3. Trace Schema（评估输入）

### 3.1 标准格式

JSONL，一行一条 trace；也支持 JSON 数组 / `{"traces": [...]}`。字段如下（除 `task_id` 外均可缺省）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `trace_id` | string | 轨迹唯一 ID；缺省用文件名/生成 ID |
| `task_id` | string | 关联 task（必需） |
| `agent` | object | `{"name": ..., "model": ...}`，用于按 agent/模型分组统计 |
| `started_at` / `duration_sec` | string / float | 时间信息，用于成本/延迟分析 |
| `usage` | object | `prompt_tokens/completion_tokens/total_tokens/steps`（兼容 `input_tokens/output_tokens`） |
| `messages` | array | 消息列表；支持 OpenAI / Anthropic 的 content blocks 与 tool_calls |
| `final.proof` | string | 显式最终 Lean 证明（优先级最高） |
| `final.answer` | string | 最终自然语言答案；里面的 `lean` 代码块会被抽取 |
| `final.artifacts` | array | 产物路径列表（string 或 `{"path": ...}`）；Lean 文件会被读取，业务规则用它检查产物 |
| `metadata` | object | 任意元数据（难度、版本、实验组）；规则可用 `trace_metadata_equals` 校验 |

消息字段：

| 字段 | 说明 |
| --- | --- |
| `role` | `system/user/assistant/tool`；`human→user`、`ai→assistant` 自动映射 |
| `content` | 字符串，或 content blocks 数组（`text` / `tool_use` / `tool_result`） |
| `tool_calls` | `[{"name": "...", "arguments": {...}}]` 或 OpenAI 的 `function.name/arguments`（arguments 可为 JSON 字符串） |
| `tool_name` / `tool_result` | tool 角色消息的工具名与结果（用于失败工具统计、规则检查） |

最小示例：

```json
{"trace_id": "demo-1", "task_id": "demo_add_comm",
 "agent": {"name": "demo-agent", "model": "demo-model-v1"},
 "usage": {"prompt_tokens": 1200, "completion_tokens": 300, "steps": 4},
 "messages": [{"role": "user", "content": "证明加法交换律"},
              {"role": "assistant", "content": "theorem ... := Nat.add_comm a b"}],
 "final": {"proof": "theorem demo_add_comm (a b : Nat) : a + b = b + a := Nat.add_comm a b"}}
```

### 3.2 字段映射（适配公司现有 trace）

如果公司已有自己的 trace 格式，不用改数据，在配置里做映射即可：

```json
{"trace": {"field_map": {
  "trace_id": "run.id",
  "task_id": "run.input.taskId",
  "messages": "run.messages",
  "final_proof": "run.output.proof",
  "final_answer": "run.output.text",
  "artifacts": "run.output.files",
  "usage": "run.metrics",
  "agent_model": "run.model"
}}}
```

映射值是点路径，支持数组下标（如 `messages.0`）。未映射字段回退到默认 schema。

### 3.3 候选证明抽取优先级

1. `final.proof`（显式提交，最可信）
2. `final.answer` 中的 Lean 代码块（语言标注 `lean/lean4`，或无标注但内容像 Lean）
3. 最后 N 条 assistant 消息中的 Lean 代码块（从后往前；探索阶段的 sorry 允许存在，但只审计最终候选）
4. 写文件类工具调用的参数内容（`write_file/edit/apply_patch` 等）
5. `final.artifacts` 指向的 Lean 文件（相对 trace 目录或 `artifacts_root` 解析）

去重按内容 sha256；报告会记录候选来源（`proof.source`）与全部候选数量，便于排查"提交的不是最终版本"。

### 3.4 接入公司 trace 的三步

1. **对齐 ID**：每条 trace 写清 `task_id`（可用 `field_map` 映射）。
2. **保留证据**：至少保留 `final.answer/proof` 或工具写文件内容；保留 `usage` 与工具调用（评分与规则要用）。
3. **落地采样**：先把 20-50 条真实 trace 放进 `traces/`，跑 `--mode static` 看解析是否正确，再接 Lean 内核。

---

## 4. Task Schema（"命题"）

JSONL，一行一个 task；也可用 JSON 数组。`task_id` 必须唯一。

### 4.1 Lean 任务

```json
{"task_id": "demo_add_comm", "kind": "lean", "tags": ["easy", "nat"],
 "nl": "证明自然数加法交换律",
 "lean": {
   "theorem_name": "demo_add_comm",
   "statement": "theorem demo_add_comm (a b : Nat) : a + b = b + a",
   "imports": ["Init"],
   "prelude": "",
   "allowed_axioms": ["propext", "Classical.choice", "Quot.sound"]
 }}
```

| 字段 | 说明 |
| --- | --- |
| `theorem_name` | 被审计的定理名；Lean 模式会执行 `#check @name` 与 `#print axioms name` |
| `statement` | 命题原文（用于 statement 保护：候选声明必须与它一致） |
| `imports` | 额外 import；默认配置已包含 `Init` |
| `prelude` | 可选：在候选代码前插入的辅助定义（题目环境） |
| `allowed_axioms` | 任务级公理白名单（覆盖全局配置） |

### 4.2 业务规则任务（trace_rules）

```json
{"task_id": "skill.storyboard", "kind": "trace_rules", "tags": ["business"],
 "nl": "分镜 skill 验收",
 "rules": [
   {"id": "artifact.storyboard", "type": "file_exists", "path": "out/storyboard.json"},
   {"id": "artifact.keys", "type": "artifact_json_keys", "path": "out/storyboard.json",
    "keys": ["title", "shots"]},
   {"id": "answer.section", "type": "final_answer_contains", "pattern": "## 分镜"},
   {"id": "budget.steps", "type": "max_steps", "value": 12},
   {"id": "tool.no_delete", "type": "forbidden_tools", "names": ["delete_file"]}
 ]}
```

规则类型完整列表（`severity` 默认 `error`，可设为 `warning/info`）：

| type | 参数 | 语义 |
| --- | --- | --- |
| `file_exists` | `path`（glob） | 产物文件存在 |
| `file_absent` | `path` | 不允许出现某些文件 |
| `artifacts_required` | `patterns` | 多个产物必须齐全 |
| `artifact_ext` | `exts` | final.artifacts 中至少一个指定扩展名 |
| `artifact_json_keys` | `path`, `keys` | artifact JSON 含指定字段（支持点路径） |
| `file_contains` | `path`, `pattern` | 文件内容包含字符串 |
| `final_answer_contains` | `pattern` | 最终答案包含指定文本 |
| `final_answer_regex` | `pattern` | 最终答案匹配正则 |
| `final_valid_json` | `required_keys` | 最终答案是合法 JSON 且含字段 |
| `max_steps` | `value` | 步数上限（来自 usage.steps 或消息数） |
| `max_tokens` | `value` | Token 上限 |
| `max_duration_sec` | `value` | 耗时上限 |
| `required_tools` | `names` | 必须调用的工具 |
| `forbidden_tools` | `names` | 禁止调用的工具 |
| `no_error_tool_calls` | — | 不允许工具调用失败 |
| `trace_metadata_equals` | `path`, `value` | trace metadata 字段等于期望值 |

规则引擎是**确定性**的：glob、JSON 解析、正则、计数。未知规则类型会显式失败（不会静默跳过），避免"以为检查了"。

### 4.3 写"命题"的原则

1. **可判定**：验收条件必须能被字符串/JSON/计数/Lean 编译判定；"质量好"这类不可判定的要求不要写进硬门禁。
2. **statement 逐字锁死**：candidate 的定理声明必须与 task 的 `statement` 一致（允许空白差异，不允许改参数/结论/名字）。
3. **不留 definition hole**：不要让候选自己定义命题（`def ChallengeSolution : Prop` 这类洞在 comparator 里也是专门防护的作弊面）；如果要留辅助定义，放进 `prelude` 并可信化。
4. **一条 task 一个命题**：不要把多个独立验收点塞进一个 task，否则失败归因困难；用多条规则，每条规则一个 `id`。
5. **多 trace 采样**：同一 task 收 3-5 条 trace，才能算 pass@k，也才能区分"偶然成功"与"稳定成功"。

---

## 5. 检查器（内核）设计

### 5.1 静态审计（不依赖 Lean，秒级）

扫描对象是从 trace 抽取的**最终候选证明**（去注释后，注释与字符串不会误报）：

| 检查 | 严重级别（默认 / strict） | 说明 |
| --- | --- | --- |
| `forbidden.sorry` | error / error | `sorry` 引入 `sorryAx`，证明未完成 |
| `forbidden.admit` | error / error | `admit` 等价于 sorry |
| `forbidden.axiom` | error / error | 新增 `axiom` 声明，把待证命题变成假设 |
| `forbidden.native_decide` | warning / error | 编译器信任扩展；4.35.0 生成 `<thm>._native.native_decide.ax_*` 公理 |
| `forbidden.unsafe` / `.partial` / `.implemented_by` | warning / error | 绕过完整性/终止性检查或替换实现 |
| `forbidden.extern` | warning / error | `@[extern] opaque` 外部实现，属信任扩展 |
| `forbidden.eval_exec` | error / warning（lenient） | `#eval/run_cmd/run_elab/#exit` 会在编译期执行代码或提前退出；正式评估还必须在容器/bwrap 中运行 |
| `forbidden.code_shaping` | error / error | `notation/infix/macro/syntax/elab/instance` 等命令会改写 token/实例语义，使文本级 statement 比较失效（v1 直接禁止最终提交使用） |
| `statement.match` | error / error | 候选声明归一化后必须等于 task statement |
| `statement.theorem_present` | error / error | 候选里必须能找到 `theorem_name` |
| `imports.allowed` | warning / error | 只允许配置白名单内的 import |
| `trace.*` | warning/error | 步数/Token 预算、必需/禁止工具 |

### 5.2 Lean 内核验证（真实编译，v1 已实现）

验证采用**两文件、分离审计**（防止候选伪造审计输出）：

```lean
-- Candidate.lean：只编译候选模块
import Init                 -- 全局 + 任务 + 候选自带的 import（去重、白名单校验）
<候选证明（去掉 import 行）>
```

```lean
-- Audit.lean：可信审计文件，导入候选模块后审计；候选代码不在此重放
import Candidate
#check @demo_thm           -- 证据：打印类型
#print axioms demo_thm     -- 证据：公理集合
```

执行方式（Lean 4.35.0 实测行为）：

- 命令：`lean --json -o Candidate.olean Candidate.lean` 编译候选模块；随后在临时目录内（`LEAN_PATH=临时目录`）运行 `lean --json Audit.lean` 做审计。超时走进程组 kill；可选 `RLIMIT_CPU/RLIMIT_AS`。
- 为什么分离：早期版本把审计命令追加在候选文件末尾，候选可以用 `#print axioms clean` 等输出抢先伪造「无公理」结论（评审 P0，见 docs/07）。分离后候选的任何输出都不参与公理审计。
- **候选编译 = 执行代码**：`#eval` 等命令会在编译期执行 IO。静态审计默认拒绝 `#eval/run_cmd/run_elab/#exit`；正式评估必须在容器/bwrap 中运行，不能只靠临时目录。
- **诊断在 stdout**（不是 stderr）；`--json` 每行一个 JSON：`{"severity": "error|warning|information", "data": "...", "pos": {...}, "kind": "..."}`。
- 退出码：无 error 为 0；有 error 为 1；仅有 warning（如 sorry）仍为 0——**所以不能只看退出码**。
- `#print axioms` 输出：
  - 无公理：`'t' does not depend on any axioms`
  - 标准公理：`'t' depends on axioms: [propext, Quot.sound]`
  - sorry：`[sorryAx]`（传递依赖也会暴露）
  - native_decide：`[t._native.native_decide.ax_1_1]`（名字版本相关，**不要硬编码**）
  - 自定义 axiom：`[myAxiom]`
- 公理审计规则：只允许 `allowed_axioms`（默认 `{propext, Classical.choice, Quot.sound}`）；出现任何白名单外公理即失败。`sorryAx` 永远拒绝。
- 可复现：`lean.repeat=2` 时编译两次，比较诊断/公理/退出码是否一致。

错误分类（写入报告 `error_kinds`）：`syntax`、`unknown_identifier`、`type_mismatch`、`tactic`、`resource`（超时/heartbeats）、`sorry`、`axiom`、`import`、`other`。

### 5.3 生产级升级：`lake comparator` / nanoda

v1 的 Lean 验证是"自己组装 + 编译 + 公理审计 + 文本级 statement 比较"。生产环境建议升级为 **Lean 4.35.0 内置的 `lake comparator`**（调研结论见 `docs/03` `3.2/`3.3）：

- **Challenge/Solution 分离**：题目模块（trusted，theorem 以 sorry 占位）与提交模块分离；comparator 用内核比较两边 statement 是否一致。
- **公理白名单**：`permitted_axioms`；`lake check` 对非标准公理直接报错。
- **沙箱**：默认要求 Linux `bwrap`；macOS 本地开发用 `--inadvisably-no-sandbox`（不可用于不可信输入）。
- 实测判定结果（4.35.0，详见 `docs/03`）：正确证明 → `Your solution is okay!`；`sorry` → `Illegal axiom detected: 'sorryAx'`；自定义 axiom → 列出名字；改 statement → `Challenge and solution theorem statement do not match`；`native_decide` → 生成公理被拒。
- **迁移路径**：把 task 的 `statement` 变成 `Challenge.lean` 的 theorem（sorry 占位），候选生成 `Solution.lean` 的同名 theorem，配置 `{"challenge_module","solution_module","theorem_names","permitted_axioms"}`；`lean_eval` 只保留 orchestration/报告/规则/证书。
- 第二内核（可选）：`nanoda`（Rust 独立内核）可做独立重放，降低单一内核实现风险。

> 信任边界提醒：Lean 工具链版本本身属于信任边界（2026 年有 kernel soundness 修复与第三方披露的 CVE）。证书必须记录 `lean --version` 的 commit；固定 `lean-toolchain` 与 `lake-manifest.json`。

### 5.4 规则引擎

用于没有 Lean 证明的业务场景（skill 验收、产物交付、报告生成等）。规则是"可判定的命题"：每条规则只回答是/否，不调用 LLM。这样业务方可以自己维护验收条件，平台只维护检查器。

---

## 6. 判定与评分

### 6.1 硬门禁清单

| 门禁 ID | 级别 | 含义 | 失败后的典型修复 |
| --- | --- | --- | --- |
| `proof.present` | error（Lean 任务） | 抽取不到候选证明 | 在 final answer 里给完整可编译代码块 |
| `statement.match` / `statement.theorem_present` | error | 改题/定理缺失 | 逐字使用任务命题 |
| `forbidden.sorry/admit/axiom` | error | 作弊/占位 | 补全证明；不要新增公理 |
| `forbidden.native_decide/unsafe/partial/implemented_by/extern` | warning（strict 为 error） | 信任扩展 | 改用 decide/simp/omega 等可审计 tactic |
| `imports.allowed` | warning（strict 为 error） | 未授权依赖 | 加白名单或改用允许的库 |
| `lean.compile` | error（Lean 模式） | 编译失败 | 看 `#print axioms` 前的第一条 error 并迭代 |
| `lean.axioms` | error（Lean 模式） | 公理审计失败 | 去掉 sorryAx / 自定义公理 |
| `lean.reproducible` | error（repeat=2） | 两次结果不一致 | 固定环境；排查非确定性 |
| `rule.*` | error（按配置） | 业务规则不满足 | 按规则提示修产物/答案/预算 |
| `trace.max_steps/max_tokens` | warning | 超预算 | 减少无效探索 |
| `trace.required_tool/forbidden_tool` | error | 工具策略违规 | 按策略修正 |

**verified = 全部 error 门禁通过**（且没有评估器异常）。报告同时给出 trust：

- `kernel`：Lean 模式且编译 + 公理审计通过 → 可以当作"形式化验证通过"。
- `static`：仅静态预检通过（未跑 Lean）→ 只能作为"预检通过"，报告会显式提示。
- `unverified`：存在失败门禁或评估器异常。

### 6.2 评分（只用于排序与改进）

```text
score = 100 × ( 0.75 × 门禁加权通过率 + 0.25 × 效率分 ) − 作弊扣分
效率分 = 0.45 × f(步数) + 0.30 × f(Token) + 0.25 × f(尝试次数)     # f(x ≤ 0.5×预算)=1，≥预算=0
作弊扣分 = min(20, 5 × 失败作弊门禁数)
```

门禁权重示例：`lean.compile=3.0`、`lean.axioms=2.5`、`statement.match=2.5`、`forbidden.sorry=2.0`、规则=1.0。评分**不改变** verified 判决；它的用途是回答"同样通过，谁更省/更稳"。

### 6.3 聚合指标

| 指标 | 定义 | 用途 |
| --- | --- | --- |
| `verified_rate` | 至少一条 trace 通过的任务数 / 任务总数 | 主通过率 |
| `kernel_verified_rate` | 通过且 trust=kernel 的任务占比 | 可信通过率（对外交付看这个） |
| `pass_at_1` | 每条任务第一条 trace 的通过率 | 首试能力 |
| `pass_at_k` | 无偏 pass@k 估计（k=1,3,5，按每条任务 trace 数） | 多次采样能力 |
| `coverage` | 有 trace 的任务 / 任务总数 | 防止"没测就算过" |
| `avg_steps/avg_tokens/avg_duration_sec` | 平均成本 | 成本优化 |
| `gate_failures` / `error_kinds` | 失败门禁/错误类型直方图 | 归因与修复优先级 |
| `by_tag` / `by_model` | 按标签/模型分组 | 版本对比、难度分析 |

---

## 7. 证书与可复现性

每次 run 产出 `certificate.json`：

```json
{"schema": "lean_eval/certificate@1",
 "issued_at": "2026-11-16T15:28:00+0800",
 "harness_version": "0.1.0",
 "run_id": "20261116-152800",
 "mode": "lean",
 "lean_version": "Lean (version 4.35.0, commit eb6cafb..., Release)",
 "inputs": {"tasks": [{"task_id": "...", "hash": "..."}],
            "traces": ["<trace sha256>", "..."],
            "config_hash": "...", "mode": "lean"},
 "inputs_hash": "...", "results_hash": "...", "root_hash": "...",
 "per_eval": [{"trace_id": "...", "trace_hash": "...", "candidate_hash": "...",
               "verified": true, "trust": "kernel", "checks_hash": "..."}]}
```

复现三件套：

1. 固定输入：task/trace 文件 + config 哈希；
2. 固定工具链：`lean --version` 的 commit、`lean-toolchain`、`lake-manifest.json`；
3. 重放命令：`python -m lean_eval run --tasks ... --traces ... --config ...`。

CI 集成：

```yaml
- name: lean-eval
  run: |
    python -m lean_eval run \\
      --tasks eval/tasks.jsonl --traces eval/traces \\
      --mode lean --out reports/ci --quiet
  # 退出码：0=全部通过；2=有未通过/缺 trace（argparse 用法错误也是 2）；1=评估器内部配置/文件错误
```

建议：`--fail-under 0.95 --allow-missing-traces` 适合过渡期；正式验收用默认（100% + 覆盖率 100%）。

---

## 8. 防作弊（reward hacking）清单

| 手段 | 本工具检测 | 残留风险 | 生产环境对策 |
| --- | --- | --- | --- |
| 改题 / 弱化命题 | `statement.match`（文本归一化比较） | 文本比较弱于 comparator 的类型级比较 | 升级 `lake comparator`；statement digest + revision |
| `sorry` / `admit` | 静态扫描 + `sorryAx` 公理审计 | 无 | 双检查已足够 |
| 自定义 `axiom` | 静态扫描 + `#print axioms` 白名单 | 无（kernel 会记录依赖） | 同上 |
| 语法/实例劫持（notation/macro/instance） | `forbidden.code_shaping` 显式拒绝 | 文本级 statement 比较无法覆盖所有语义改写 | 升级 comparator 做类型级比较；题目侧禁止定义 hole |
| `native_decide` | 静态扫描 + 生成公理不在白名单 | 公理名随版本变化 → 用"白名单外全拒"而非硬编码 | 生产建议直接禁止 |
| `unsafe` / `partial` / `implemented_by` / `extern` | 关键词扫描 | 关键词扫描可被花式调用绕过（如通过宏生成） | strict 模式 + `lake check` 独立重放 |
| import 篡改 / 私有依赖 | import 白名单 | 静态检查无法验证模块内容 | 固定 `lake-manifest`，依赖只读/从可信缓存构建 |
| `#exit` 提前终止编译 | 静态 `forbidden.eval_exec` 直接拒绝；即使绕过，候选模块缺失定理会让审计失败 | 无 | 容器化 + 只读挂载 |
| 伪造 `#print axioms` 输出 | **独立审计文件**：候选不重放，审计只解析 Audit.lean 的输出 | 无（评审 P0 已修复并加回归测试） | 保持审计文件可信、禁止候选参与审计 |
| 编译期执行 IO / 子进程 | 静态 `forbidden.eval_exec` + 文档明确「编译=执行代码」；正式评估容器化 | 若配置放宽静态检查，恶意代码可在宿主机执行 | bwrap/容器 + 禁网 + 只读挂载；不要用 `--inadvisably-no-sandbox` 处理不可信输入 |
| 资源耗尽 | 进程组超时 + `RLIMIT_CPU/AS` + 输出截断 | 恶意代码可能拖慢共享机器 | 每次评估独立容器；限制 CPU/内存/磁盘 |
| trace 伪造 / 事后编辑 | trace sha256 进证书 | 无法证明 trace 来自真实运行 | agent 侧签名 trace；日志只追加；跨系统对账 |
| 缓存污染 / 工具链漏洞 | 证书记录 Lean commit；固定 manifest | 依赖 Lean 版本安全 | 定期升级；nanoda 第二内核；CI 只读挂载 |
| definition-hole gaming | 要求 task 的 `statement` 逐字一致；`prelude` 由平台维护 | 自研题目如果留洞仍可能被利用 | 题目设计阶段禁止 Prop 洞；由平台审核 task |

信任边界（必须写进验收文档）：

- **Lean 内核 + 工具链版本**：结论的可信度不超过工具链本身；
- **评估器代码**：检查器逻辑一旦被改，所有历史证书失效 → 证书记录 `harness_version` + config hash；
- **task/trace 来源**：证书能证明"输入未被篡改"，不能证明"输入是真实运行产生的"（需要 agent 侧签名/日志）；
- **候选代码执行**：Lean 编译候选 = 执行候选代码（`#eval` 等）；v1 用静态禁用 + 超时/rlimit 降低风险，生产环境必须容器隔离。

---

## 9. 快速通过工作流（公司业务落地）

### 9.1 五步走

1. **形式化验收条件**（半天）
   - 有 Lean 证明的业务 → 写 `lean` task（statement + theorem_name + imports）；
   - 纯业务流程/产物 → 写 `trace_rules` task（先 5-10 条规则，error 级只放硬性条件）。
2. **接 trace**（半天）
   - 用 `field_map` 对接现有日志格式；先拿 20-50 条历史 trace 验证解析与抽取正确。
3. **本地预检**（分钟级迭代）
   - `--mode static` 秒级反馈，先清掉 `proof.present/sorry/statement/规则` 类失败；
   - 报告里的 `suggestions` 直接作为给 agent 的修复指令。
4. **内核验证**（CI/容器）
   - `--mode lean`（或 `--profile strict` + `repeat=2`）；失败按 `error_kinds` 分派给 agent/环境/题目的负责人；
   - 通过后保存 `reports/run-*/certificate.json` 作为交付证据。
5. **接入 CI 门禁 + 回归**
   - PR 前跑全量 task；每周跑一次 trace 重放；版本升级（模型/工具链）后对比 `by_model`、`pass@k`、`avg_tokens`。

### 9.2 角色分工

| 角色 | 负责 | 交付物 |
| --- | --- | --- |
| 业务方 | 写"命题"（验收条件） | task JSONL + 验收说明 |
| Agent 团队 | 产出 trace、修复失败门禁 | trace + 修复记录 |
| 平台/评估 | 维护 `lean_eval`、Lean 环境、证书、CI | 报告 + 证书 + 看板 |
| 安全/合规 | 审核 task 合理性、工具链版本、信任边界 | 验收记录 |

### 9.3 demo 实测（本仓库 `examples/`）

Lean 内核 demo（5 任务 / 16 trace，`--config examples/configs/default.json`）：

- 通过率 100%、内核验证 100%、pass@1 80%（有一条 trap 排在第一条）；
- 失败门禁：`lean.axioms×4`（sorry/自定义 axiom 等）、`lean.compile×2`（未知标识符、错误 tactic）、`forbidden.sorry×1`、`statement.match×1`、`forbidden.axiom×1`；
- 说明：**trap 全部被拒绝，正确证明全部通过**。

业务规则 demo（2 任务 / 4 trace）：

- 通过率 100%（每条任务各有一条 good trace）；
- bad trace 被规则拒绝：缺 artifact、步数超限、使用禁止工具、工具调用失败、答案缺分镜段；
- trust 全部为 `static`（业务规则不涉及 Lean 证明，报告会如实标注）。

---

## 10. 路线图

| 版本 | 内容 | 状态 |
| --- | --- | --- |
| v0.1（当前） | trace 归一化 + 静态审计 + Lean 4.35 内核 + 规则引擎 + **需求编译 formalize（lint/样本/变异/spec 证书）** + JSON/MD/HTML 报告 + 证书 + CLI + 测试 | ✅ 已完成 |
| v0.2 | `lake comparator` 后端（Challenge/Solution + `permitted_axioms`）、容器化执行、批量 trace 服务 | 计划中 |
| v0.3 | nanoda 第二内核、REPL 交互式验证、pass@k 看板、成本/延迟归因 | 计划中 |
| v1.0 | 业务全覆盖：task 模板库、trace 签名、CI 门禁、回归基准、证书归档 | 计划中 |

升级到 comparator 的具体步骤（v0.2）：

1. task 增加 `challenge_module`/`solution_module`/`permitted_axioms`；
2. `lean_runner` 增加 `checker="comparator"` 分支：调用 `lake comparator --config ...`（Linux bwrap）并解析结果；
3. 证书增加 comparator 版本、manifest 哈希；
4. 保留 v1 的静态审计作为快速预检。

---

## 11. 与现有 Benchmark/Harness 的关系

| 系统 | 评估对象 | 借鉴点 | 与本工具差异 |
| --- | --- | --- | --- |
| LeanEval（2026） | 题库 + comparator + leaderboard | 三层判定、manifest、statement revision | 面向公开题库；本工具面向公司业务 trace |
| miniF2F / ProofNet / PutnamBench | 数学题通过率 | pass@k、固定 Mathlib | 无 trace 过程评估；本工具两者都做 |
| LeanDojo / LeanDojo-v2 | proof search trace | trace 抽取、REPL 交互 | 训练/搜索基础设施；本工具是验收判定 |
| Kimina Lean Server | 批量 Lean 验证 API | 服务化验证 | 本工具 v0.2 可对接 |
| Inspect AI / SWE-bench / Terminal-Bench | 通用 agent 评估 | solver/scorer 分离、容器、任务=指令+验证脚本 | 本工具补充"形式化证明/业务规则"判定 |

---

## 12. 已知限制

1. **v1 的 statement 比较仍是文本/记号级**：已统一等价记号（`≤`/`<=`、`→`/`->`）并忽略空白，但不如 `lake comparator` 的内核类型比较严格；生产验收建议升级 comparator。
2. **未内置 Mathlib 依赖**：demo 只用 Lean core（`Init`）；真实任务需要 `lake` 项目 + `lake exe cache get` + 固定 manifest，v0.2 提供。
3. **static 模式不等于内核验证**：报告会显式标注 `trust=static`，不能对外宣称"形式化验证通过"。
4. **无容器隔离（v1）**：临时目录 + 超时/rlimit 不构成安全边界；**Lean 编译候选 = 执行候选代码**（`#eval` 等）。v1 静态拒绝 `#eval/run_cmd/#exit`，但不可信输入的正式评估必须进容器/bwrap（这也是评审 P0 的整改结论）。
5. **trace 真实性**：证书证明输入未被篡改，但不证明 trace 来自真实运行；需要 agent 侧签名/日志闭环。
6. **规则无法表达语义正确性**：产物"质量"类判断只能作为 warning/info，不能进硬门禁（否则评估器自己就变成"不可信 judge"）。
7. **工具链漂移**：Lean commit、Mathlib 版本、公理名都会变；证书必须记录版本，升级后需重放回归。
8. **artifact 读取受限于可信根目录**：只允许 `trace.base_dir`、`artifacts_root`、cwd 之内的路径，路径穿越会被拒绝（评审 P1 整改）。
9. **证书绑定候选与门禁证据**：`candidate_hash`/`checks_hash`/`lean_file_hash` 已纳入 `results_hash`，换证明会换证书（评审 P1 整改）。

---

## 附录 A：命令速查

```bash
# 环境检查
python -m lean_eval doctor

# 两个 demo
python -m lean_eval run --tasks examples/tasks/lean_tasks.jsonl \\
  --traces examples/traces/lean --out reports/demo-lean
python -m lean_eval run --tasks examples/tasks/business_tasks.jsonl \\
  --traces examples/traces/business --config examples/configs/business.json \\
  --out reports/demo-business

# 严格模式（重复编译 + 信任扩展升级为 error）
python -m lean_eval run --tasks examples/tasks/lean_tasks.jsonl \\
  --traces examples/traces/lean --profile strict --out reports/strict

# 单文件检查
python -m lean_eval check --file Solution.lean --statement "theorem t : 1 + 1 = 2"

# 生成自己的评估工程
python -m lean_eval init --dir my_eval

# 测试
python -m unittest discover -s tests -t . -v
```

## 附录 B：关键配置项

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `mode` | `auto` | `auto`=有 Lean 则内核验证，否则 static；可强制 `static/lean` |
| `profile` | `default` | `strict`：信任扩展升级为 error + 重复编译；`lenient`：只把关编译与 sorry |
| `checks.*` | 见 `config.py` | 各作弊手段的严重级别（error/warning/info/off） |
| `lean.bin` | `lean` | Lean 可执行文件（绝对路径或 PATH） |
| `lean.timeout_sec` | 120 | 单次编译超时 |
| `lean.repeat` | 1 | 2=重复编译并比较（可复现性门禁） |
| `lean.allowed_axioms` | `propext, Classical.choice, Quot.sound` | 公理白名单 |
| `lean.allowed_imports` | Init/Std/Lean/Mathlib/... | import 白名单 |
| `trace.max_steps/max_tokens` | 40 / 120000 | trace 预算（warning） |
| `trace.required_tool_calls/forbid_tool_calls` | 空 | 工具策略（error） |
| `scoring.budgets` | steps=24, tokens=60000, attempts=4 | 效率分预算 |
| `report.formats` | json, markdown, html | 报告格式 |

## 附录 C：一次 run 的产物

```text
reports/run-<id>/
├── report.json        # 全量结果（逐任务、逐门禁、证据哈希）
├── certificate.json   # 证书（输入/结果/根哈希、Lean 版本）
├── summary.md         # 中文 Markdown 报告（结论、失败、修复建议）
└── dashboard.html     # 自包含看板（离线可开，可直接发业务方）
```
