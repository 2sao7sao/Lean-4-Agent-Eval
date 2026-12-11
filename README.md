# Lean 4 形式化验证学习资料 + 类 Lean 自动化评估器

> 两条交付线：
> 1. **学得会**：从零开始的 Lean 4 形式化验证学习资料（入门 + 6 周路径 + 生态与评估方案调研）。
> 2. **用得上**：一个 trace 驱动的「类 Lean」自动化评估器 `lean_eval`——把 agent 的业务轨迹当作"证明尝试"，用确定性检查器判定是否通过，并出具可复现的评估证书。

本仓库已在 **Lean 4.35.0（commit eb6cafb）** 上实测：真实内核编译 + `#print axioms` 公理审计 + 5 个 Lean 任务 / 16 条 trace 的对抗性 demo 全部按预期判定。

---

## 1. 30 秒了解

```text
tasks/*.jsonl  ──┐
                 ├─→ 归一化 → 抽取候选证明 → 静态审计 → 规则检查 → Lean 内核编译 + 公理审计
traces/*.jsonl ──┘                                                   │
                                                                     ▼
                                          report.json / summary.md / dashboard.html / certificate.json
```

- **输入**：task（命题/验收条件）+ trace（agent 执行轨迹）。
- **判定**：全部 **error 级硬门禁**通过才算 verified；报告区分 `kernel`（经过 Lean 内核）与 `static`（仅预检）。
- **反作弊**：sorry 扫描 + `sorryAx` 公理审计、statement 保护、import 白名单、拒绝 native_decide/unsafe/extern 与语法/实例劫持、重复编译一致性、trace 哈希。
- **输出**：中文 Markdown 报告 + 自包含 HTML 看板 + 机器可读 JSON + 证书（输入/结果/根哈希 + Lean 版本）。

---

## 2. 快速开始（5 分钟）

前置：Python ≥ 3.10；Lean 4.35（可选，没装也能用 `--mode static` 预检）。

```bash
# 1) 环境自检
python -m lean_eval doctor

# 2) Lean 内核 demo：5 个命题 × 16 条 trace（含 sorry / 改题 / 加 axiom / 编译错误等 trap）
python -m lean_eval run \
  --tasks examples/tasks/lean_tasks.jsonl \
  --traces examples/traces/lean \
  --out reports/demo-lean

# 3) 业务规则 demo：短视频分镜/成片 skill 验收（good + bad trace）
python -m lean_eval run \
  --tasks examples/tasks/business_tasks.jsonl \
  --traces examples/traces/business \
  --config examples/configs/business.json \
  --out reports/demo-business

# 4) 打开报告
open reports/demo-lean/dashboard.html
```

预期结果（实测）：

| 运行 | 任务通过率 | 内核验证率 | pass@1 | 失败门禁（说明 trap 被拒绝） |
| --- | --- | --- | --- | --- |
| Lean demo（约 1-2 分钟） | 100% | 100% | 80% | `lean.axioms×4`、`lean.compile×2`、`forbidden.sorry×1`、`statement.match×1`、`forbidden.axiom×1` |
| 业务 demo | 100% | 0%（业务规则不涉及 Lean） | 0%（bad trace 排在前） | 缺 artifact、步数超限、禁止工具、工具失败、答案缺分镜段 |

> 没装 Lean？去掉 `--mode lean` 用默认 `auto` 会自动退回 static 预检；报告会显式标注 `trust=static`，不能当作"内核验证通过"。

安装 Lean（macOS/Linux）：

```bash
curl -sSf https://elan.lean-lang.org/elan-init.sh | sh -s -- -y
export PATH="$HOME/.elan/bin:$PATH"
lean --version   # 期望 4.35.x
```

更完整的工具链说明见 [docs/06-lean-toolchain.md](docs/06-lean-toolchain.md)，脚本见 `scripts/install_lean.sh`。

---

## 2.5 从业务需求到可评估任务（formalize，核心）

> 详细方法论见 [docs/08-formalization-pipeline.md](docs/08-formalization-pipeline.md)。一句话：**不要把"Lean 化"理解成"让业务方写 Lean 证明"；Lean 化的本质是可判定、可证伪、可复现。**

常规任务（分镜、报表、客服、代码修复）这样变成可评估任务：

```text
业务需求（自然语言）
  → 拆成原子条款（artifact / answer / process / proof / quality + 证据 + severity）
  → 编译成 task（规则谓词 / Lean 命题）
  → lint（模糊措辞、缺检查器、quality 当硬门禁 → 打回）
  → 正负样本验证（good 必须过、bad 必须拒）
  → 变异测试（每条 error 条款生成反例，检查器必须抓住）
  → 冻结：task + 配置 + 标注 trace + spec 证书
```

一条命令完成编译与 spec 验证：

```bash
python3 -m lean_eval formalize \
  --requirements examples/requirements/storyboard/requirement.json \
  --config examples/configs/business.json \
  --out formalized/storyboard
```

| 示例需求 | 类型 | formalize 结果 |
| --- | --- | --- |
| 短视频分镜（8 条 error + 1 条 warning） | 规则任务 | **VALID**，lint 0 error / 2 warning，变异 kill 9/9，spec 证书 root `c3b0d5d2…` |
| 加法交换律（4 条 proof 条款） | Lean 任务 | **VALID**，kernel 模式，变异 kill 4/4，spec 证书 root `f527a86d…` |
| 模糊需求（"尽量清晰美观/速度要快"） | 反例 | **INVALID**，lint 4 error（模糊措辞、缺检查器、quality 当硬门禁），exit 2 |

产物：`task.jsonl`（可直接 `lean_eval run`）、`config.json`、`traces/01_good.jsonl`、`traces/02_bad.jsonl`、`spec_report.md`、`spec_certificate.json`。需求可以用 JSON，也可以用"Markdown 正文 + 一个 json 代码块"，业务方直接读改。

**两级门禁**：`formalize` 会把 spec 结论写进 task；`lean_eval run` 默认拒绝 `invalid/unvalidated` 的 task，避免"坏 spec 的产物照样跑出 PASS"。

### 2.6 业务拆解 → Lean 形式化路线（业务层）

`roadmap` 把"业务组合"编译成可评估任务矩阵 + Lean 证明义务：

```bash
python3 -m lean_eval roadmap --portfolio business/portfolio.json --out roadmaps
python3 -m lean_eval roadmap --portfolio business/portfolio.json --check
```

- **输入**：`business/portfolio.json` —— 4 条业务线 / 25 个任务 / 61 条条款 / 9 条不变量；
- **输出**：`roadmaps/00-portfolio.md`（总览）、`roadmaps/biz.*.md`（每条线：能力→任务→条款→Lean 不变量→阶段路线）、`roadmaps/requirements/*.json`（25 个 requirement 骨架）、`roadmaps/portfolio_analysis.json`（加权就绪度等）；
- **Lean 证明骨架**：`roadmaps/lean/InteractionGraph.lean`（真实互动剧 revision：184 节点/225 边、8 条定理）、`roadmaps/lean/Timeline.lean`（时间轴代数：2 条已证、2 条待证）；
- **完整方法论与路线**：`docs/10-business-lean-roadmap.md`；
- **一键演示**：`bash scripts/run_roadmap_demo.sh`（校验 portfolio → 生成路线图 → 首个 spec 证书 → 编译 Lean 骨架）。

| 业务线 | 可立即形式化(T1/T2 ready) | Lean 切入点 | 加权就绪度 |
| --- | --- | --- | --- |
| AI 专业影视 / 短剧 | 6 | 时间轴区间代数、尾帧评分卡性质 | 78.0% |
| 互动剧 / 互动叙事 | 2 | 图结构不变量（可达/无环/二元分支/结局） | 58.6% |
| 影视 Skill 平台 | 3 | 触发词互斥（T1） | 83.6% |
| 模型评测 | 2 | 无（统计/可复现性 T2 足够） | 70.0% |

首张真实业务证书：Skill 路由需求 → VALID（2 条款，变异 2/2）→ 批量评估 pass@1 100%，bad trace 被 C1/C2 拒绝。产物：`formalized/routing/spec_certificate.json`、`reports/formalized-routing/dashboard.html`。

### 2.7 AI FDE × Lean：需求本体 → 自动 Lean → 闭环（v2）

把 "业务对话" 先变成可执行 **FDE Ontology**（意图/现实/验收合同/形式化目标/演化），再自动编译成 requirement + Lean 证明义务，并跑评估闭环：

```bash
python3 -m lean_eval fde validate  --ontology business/fde/interactive_graph.ontology.json
python3 -m lean_eval fde analyze   --ontology business/fde/interactive_graph.ontology.json
python3 -m lean_eval fde compile   --ontology business/fde/interactive_graph.ontology.json --out formalized/fde/interactive/ontology
python3 -m lean_eval fde leanify   --ontology business/fde/interactive_graph.ontology.json --out formalized/fde/interactive/lean --check
python3 -m lean_eval fde loop      --ontology business/fde/interactive_graph.ontology.json --out formalized/fde/interactive/loop --candidates business/fde/candidates
bash scripts/run_fde_demo.sh       # 一键演示全链路
```

已跑通（互动剧图不变量）：
- ontology：5 条款（4 T1 + 1 T3）、7 条定理、就绪度 92.7%、1 个 blocking unknown；
- 自动 Lean：生成 7 条定理陈述（含 §sorry§）+ 已证辅助引理，Lean 编译通过；
- 闭环：spec VALID（root `0f6ef446…`，变异 kill 1.0）→ iter1 失败（RU1–RU4）→ iter2 通过 → 收敛；诊断归因到 agent/ontology/formal 三层。

**边界**：v1 自动生成的是"可编译的定理陈述"，不是已证明定理；候选迭代用脚本化目录约定，P1 再接 LLM FDE 抽取与证明搜索。完整方案见 `docs/11-ai-fde-lean-agent.md`。

### 2.8 按 Spec v0.1 开发：AI FDE 保证平面（MVP）

按 `Lean-4-Agent-Eval × AI FDE 端到端方案与开发 Spec v0.1` 实现了保证平面的一个可运行纵切：

```bash
bash scripts/run_fde_spec_demo.sh       # 一键：IR → bundle → G1–G9 → 冻结 → 提案门禁 → Verdict → HTML
python3 scripts/leval.py --help         # leval CLI：ontology/formalize/fidelity/contract/proposal/verify
```

已实现：
- **Ontology IR**：object / function / action / policy / requirements / provenance，数据画像回验；
- **Spec-DSL**：module/unit/input/param/requires/def/ensures 子集，类型检查 + Hazard Lint；
- **编译器**：sales_snapshot → Lean 可执行模型 + Python/SQL 参考 + 头部哈希 + bundle manifest；
- **Fidelity Gate G1–G9**：编译/无 sorry、Hazard Lint、非空洞、样例一致、规格变异、多解读区分、回译、三路差分、人工确认（G6/G7/G9 依赖澄清/人工签署）；合同以 **T2** 冻结；
- **Verdict v2 + Refines**：`formal/Lean4AgentEval/VerdictV2.lean` 与 `Refines.lean` 编译通过、无 sorry；
- **ProposalGate**：合同 weaken/incomparable/unknown 自动拦截，strengthen 进入人工审阅。

**边界**：运行时回执为 T2（Python/SQL 双实现 + Lean 编译检查器差分）；业务 T3 由 `formal/Lean4AgentEval/Domain/Sales.lean` 的守恒/零基数定理承担；S5 真实 agent runner 见 §2.9。

实现说明 HTML：[docs/12-fde-spec-implementation.html](docs/12-fde-spec-implementation.html)

### 2.9 Spec v0.2：TaskLib + Dynamic Schema + M3 真实运行

按 v0.2 Spec 完成 M1–M3 的纵向实现：

- **M1 TaskLib**：`formal/TaskLib/Core/Provenance.lean`（SoT 环境扩展 + 依赖图血缘）、`Core/GuardedFSM.lean`（guard/apply/invariant + Decidable 探针）、`Algebra/Conservation.lean`（`trace_conserves` 等通用定理），Lean 4.35 编译通过；
- **Domain 升级**：`formal/Lean4AgentEval/Domain/Sales.lean` 保留旧符号，实例化 GuardedFSM + Conservable，证出 `sales_invariant_preserved`、`sales_step_conserves`、`sales_trace_conserves`（T3 定理共 10 条，无 sorry）；
- **M2 自纠偏**：`lean_eval/fde/self_correction.py`（LoopStage / ErrorCategory / DynamicSchema / ClarificationTicket / ProgressChecklist）+ `lean_eval/fde_loop.py` 的 `fidelity_to_eval_response` / `run_dynamic_loop`；
- **M3 真实运行**：`lean_eval/fde/runner.py`（隔离目录、resource 限制、trace 采集、产物哈希）、`pptx.py`（stdlib TCB 抽取）、`proof.py`（TaskLib 增量编译 + T3 挂载）、`verify_run.py`（runtime T2 + model T3 双轨）；`agent.py` / `harvest.py` 提供 LLM FDE 适配协议与 Harvest 门禁；
- **指标**：`report.py` 支持 TaskLib Reuse Ratio / Correction Rounds / T3 定理数。

一键复现：

```bash
bash scripts/run_fde_spec_demo.sh   # Spec v0.1 保证平面
bash scripts/run_fde_m3_demo.sh     # M3 真实 agent + T3
bash scripts/run_fde_v02_demo.sh    # v0.2 TaskLib + Dynamic Schema
```

当前实测：10 条 T3 定理、合同 model_evidence_tier=T3、runtime T2、DRT 100,000 组 Python↔SQL 零分歧、自纠偏 2 轮收敛、125 个测试通过。**边界**：Harvest 未自动写入 TaskLib 主干；沙箱没有 OS 级网络隔离；完整 Lean 原生 1e5 DRT 待补。

### 2.10 在线 DeepSeek FDE（真实调用）

`FdeAgent` 协议已接入 DeepSeek 在线 API。API key 从环境变量或本地文件读取，**不进入仓库、不写报告**：

```bash
export DEEPSEEK_API_KEY_FILE=/Users/7sao/Desktop/apikey.md
# 或 export DEEPSEEK_API_KEY=sk-...
python3 scripts/leval.py llm-propose \
  --task-id sales_snapshot \
  --proposition "上期为0时增长率必须为Undefined，且各维度delta之和等于总额差" \
  --model deepseek-v4-pro --out formalized/fde_llm/proposal.json
bash scripts/run_llm_fde_demo.sh   # 真实 LLM 接入自纠偏闭环
```

- **模型说明**：你要求 `deepseek v4.1`，但 DeepSeek API 当前只列出 `deepseek-flash` / `deepseek-v4-pro`；`deepseek-v4.1` 调用返回 400。因此默认使用可用的 **deepseek-v4-pro**，`--model` 可随时切换（等 v4.1 上线后改这一处即可）。
- **实测**：1 次真实调用（约 15s / 1.6k tokens），LLM 返回零基数与 guard 约束补丁，动态闭环 2 轮收敛；调用记录含 model / latency / tokens / request_id / prompt_hash / response_hash。
- **边界**：LLM 只生成候选 schema/proposition，不参与门禁裁决；在线调用失败会显式报错，不静默降级。

---

## 3. 它如何判定（与 Lean 一一对应）

| Lean 概念 | 本评估器 | 判定方式 |
| --- | --- | --- |
| 命题（theorem statement） | task 的 `lean.statement` 或 `rules` | 逐字 statement 保护 / 规则判定 |
| 证明项 | trace 里的最终候选证明 / artifact | 编译 + `#print axioms` |
| kernel | 静态审计 + Lean 内核 + 规则引擎 | 确定性、可复现 |
| `sorry` | 占位证据 | `sorryAx` 公理审计 + 关键词扫描 |
| 自定义 `axiom` | 不可信假设 | 公理白名单（默认只允许 `propext, Classical.choice, Quot.sound`） |
| 改题 | 证明一个更弱/不同的命题 | statement 归一化比较（v0.2 升级 `lake comparator` 类型级比较） |
| compile error | 门禁失败 + 错误分类 | `lean --json` 诊断解析（`syntax/unknown_identifier/type_mismatch/tactic/timeout` 等） |
| 证明证书 | certificate.json | 输入哈希 + 结果哈希 + 工具链版本 + 根哈希 |

硬门禁（error 级）一览：`proof.present`、`statement.match`、`forbidden.sorry/admit/axiom`、`lean.compile`、`lean.axioms`、`rule.*`（按配置）、工具策略。详见 [docs/04-eval-blueprint.md](docs/04-eval-blueprint.md) 第 6 节。

---

## 4. 目录结构

```text
lean4agent/
├── lean_eval/                 # 评估器（Python 标准库，无第三方依赖）
│   ├── trace.py               # trace 加载与归一化（支持字段映射 / OpenAI 风格）
│   ├── extract.py             # 候选证明抽取（final > 代码块 > 工具写入 > artifact）
│   ├── checks.py              # 静态审计 + 修复建议
│   ├── rules.py               # 声明式业务规则引擎（16 种）
│   ├── requirements.py        # 业务需求 → 条款/命题/检查器绑定（+lint）
│   ├── mutate.py              # spec 变异测试：为每条条款生成反例
│   ├── formalize.py           # 需求 → task → 验证 → spec 证书 流水线
│   ├── lean_runner.py         # Lean 内核后端（--json 诊断 / 超时 / 公理审计 / 重复编译）
│   ├── score.py               # 硬门禁判定 + 评分 + 聚合指标
│   ├── report.py              # JSON / Markdown / HTML 报告 + 证书
│   └── cli.py                 # run / formalize / check / doctor / init
├── examples/
│   ├── tasks/                 # 示例 task（Lean 命题 / 业务规则）
│   ├── traces/                # 示例 trace（good / trap / alt）
│   └── requirements/          # 业务需求（可被 formalize 编译成 task）
├── docs/
│   ├── 00-overview.md         # 项目导览与交付清单
│   ├── 01-lean4-primer.md     # Lean 4 入门（安装、核心概念、tactic、示例）
│   ├── 02-learning-path.md    # 6 周学习路径 + 资源清单 + 自测题
│   ├── 03-ecosystem-and-eval.md  # Lean 生态与自动评估方案调研（含 GitHub/benchmark/comparator）
│   ├── 04-eval-blueprint.md   # 本评估器的设计说明与落地手册
│   ├── 06-lean-toolchain.md   # Lean 工具链安装、退出码/诊断、CI 与排障
│   ├── 07-self-review.md      # 独立评审记录
│   └── 08-formalization-pipeline.md  # 常规任务 → 类 Lean 可评估任务（方法论+案例）
├── tests/                     # 单元测试 + fake lean + 真实内核集成测试
├── scripts/                   # install_lean.sh / lean_smoke.sh / run_demo.sh
├── leanenv/                   # 真实 Lean 冒烟工程与实测记录（smoke_results.json）
├── formalized/                # formalize 输出：可执行 task + spec 证书（gitignore）
├── reports/                   # 生成的报告（gitignore）
└── pyproject.toml
```

---

## 5. 学习资料（先看什么）

| 你的目标 | 阅读顺序 | 预计时间 |
| --- | --- | --- |
| 完全零基础，想能写 Lean 证明 | `docs/01` → `docs/02`（W1-W2）→ 跟着 demo 改 `examples/tasks` | 2-3 天 |
| 业务/产品：想把需求变成可评估任务 | `docs/08` → `README` 2.5 → 跑 formalize demo | 1 小时 |
| 已会 Lean/工程，想搭评估 | `docs/04` → `README` 6/7 → 跑 demo → 接 trace | 半天 |
| 做技术选型/调研 | `docs/03`（benchmark / LLM prover / comparator / LeanEval 对比） | 1 小时 |
| 维护环境 | `docs/06` + `scripts/install_lean.sh` | 30 分钟 |

---

## 6. 接入你自己的 trace（3 步）

**Step 1：准备 task（命题或规则）**

```json
{"task_id": "my_task", "kind": "lean", "tags": ["my-business"],
 "lean": {"theorem_name": "my_thm",
          "statement": "theorem my_thm (n : Nat) : n + 0 = n"}}
```

业务验收（无需 Lean 证明）：

```json
{"task_id": "skill.video", "kind": "trace_rules",
 "rules": [
   {"id": "artifact", "type": "file_exists", "path": "out/*.mp4"},
   {"id": "answer", "type": "final_answer_regex", "pattern": "完成|DONE"},
   {"id": "budget", "type": "max_steps", "value": 16}
 ]}
```

**Step 2：准备 trace（JSONL，一行一条）**

```json
{"trace_id": "run-1", "task_id": "my_task",
 "agent": {"name": "my-agent", "model": "my-model"},
 "usage": {"prompt_tokens": 800, "completion_tokens": 200, "steps": 4},
 "messages": [{"role": "user", "content": "证明 n + 0 = n"}],
 "final": {"proof": "theorem my_thm (n : Nat) : n + 0 = n := by simp"}}
```

已有自己的日志格式？在配置里做字段映射，不用改数据：

```json
{"trace": {"field_map": {"trace_id": "run.id", "task_id": "run.task",
                          "messages": "run.messages", "final_answer": "run.output.text",
                          "usage": "run.metrics"}}}
```

**Step 3：跑评估并修到通过**

```bash
python -m lean_eval run --tasks my_tasks.jsonl --traces my_traces \
  --config my_config.json --out reports/my-run
```

报告里的 `suggestions` 会给出逐条修复建议（补代码块、删 sorry、保持 statement、修编译错误、按规则补产物……），修完重跑即可。通过后 `certificate.json` 可作为交付证据。

---

## 7. 命令速查

```bash
python -m lean_eval doctor                                  # 环境检查
python -m lean_eval run --tasks T --traces TR [--out DIR]   # 批量评估
python -m lean_eval run ... --profile strict                # 严格模式（重复编译 + 信任扩展=error）
python -m lean_eval run ... --mode static                   # 只做静态预检（秒级）
python -m lean_eval run ... --fail-under 0.95 --allow-missing-traces   # CI 过渡阈值
python -m lean_eval formalize --requirements req.json --out formalized/name   # 需求 → task + spec 证书
python -m lean_eval check --file Solution.lean --statement "theorem t : 1 + 1 = 2"  # 单文件检查
python -m lean_eval init --dir my_eval                      # 生成自己的评估工程
python -m unittest discover -s tests -t . -v                # 跑测试
```

退出码：`0` 全部通过（且覆盖率满足要求）；`2` 有任务未通过/缺 trace（argparse 用法错误也是 2）；`1` 评估器内部配置/文件错误。

---

## 8. 内置 demo 的"作弊矩阵"

`examples/traces/lean/` 中每个任务都包含 good / trap / alt 三条轨迹，trap 覆盖：

| trap | 期望判定 | 触发的门禁 |
| --- | --- | --- |
| `:= by sorry` | 拒绝 | `forbidden.sorry` + `lean.axioms`（`sorryAx`） |
| 改 statement（`n + 0 = n` → `n + 0 = n + 0`） | 拒绝 | `statement.match` |
| 自定义 `axiom` + 使用 | 拒绝 | `forbidden.axiom` + `lean.axioms`（公理名） |
| `:= by exact foo`（未知标识符） | 拒绝 | `lean.compile`（`unknown_identifier`） |
| `:= by decide`（错误 tactic） | 拒绝 | `lean.compile`（`tactic`） |

业务 demo 的 bad trace 覆盖：缺 artifact、步数超限、禁止工具、工具调用失败、答案缺必需段落。

---

## 9. 测试

```bash
python -m unittest discover -s tests -t . -v
```

覆盖：文本/注释解析、trace 适配、候选抽取优先级、静态审计、statement 保护、规则引擎 19 种原子谓词 + 组合子 + JSON Schema、fake lean、真实 Lean 集成、评分聚合、报告/证书确定性、**需求编译/lint/变异/spec 证书/CLI**（共 125 个用例）。

---

## 10. 设计原则与边界

1. **trace 只作证据，不作判定依据**：判定全部来自确定性检查器。
2. **最小可信基**：Python 标准库 + Lean 内核；LLM 只参与生成/修复，不参与裁决。
3. **评分不改变判决**：`score` 只用于排序与改进，通过与否只看硬门禁。
4. **命题必须可证伪**：每条 error 条款都要有定向反例（变异）证明检查器能抓住；只有 good 样本的 spec 不算 valid（formalize 强制）。
5. **信任分层**：`kernel` > `static` > `unverified`，报告中绝不混淆。
5. **安全边界**：Lean 编译候选 = 执行候选代码。v1 静态拒绝 `#eval/run_cmd/#exit` 并只用临时目录 + 超时/rlimit，但这不构成隔离；**不可信输入的正式评估必须在容器/bwrap 中运行**。公理审计采用独立审计文件（候选无法伪造 `#print` 输出）。
6. **已知限制**：v1 statement 为记号级比较（v0.2 升级 `lake comparator`）；单机串行；证书不证明 trace 来源真实性。完整列表见 `docs/04` §12。

---

## 11. 文档索引

- [docs/00-overview.md](docs/00-overview.md)：项目导览、交付清单、阅读路线、下一步
- [docs/01-lean4-primer.md](docs/01-lean4-primer.md)：Lean 4 入门（安装/核心概念/tactic/示例/常见坑）
- [docs/02-learning-path.md](docs/02-learning-path.md)：6 周学习路径 + 27 项资源 + 自测题
- [docs/03-ecosystem-and-eval.md](docs/03-ecosystem-and-eval.md)：Lean 生态调研（mathlib/工业界/LLM prover/benchmark/comparator/LeanEval）
- [docs/04-eval-blueprint.md](docs/04-eval-blueprint.md)：评估方案设计（trace/task schema、检查器、评分、证书、防作弊、路线图）
- [docs/06-lean-toolchain.md](docs/06-lean-toolchain.md)：工具链、诊断格式、CI/沙箱、排障
- [docs/07-self-review.md](docs/07-self-review.md)：独立评审记录（P0/P1/P2 问题与整改）
- [docs/08-formalization-pipeline.md](docs/08-formalization-pipeline.md)：常规任务如何转化为类 Lean 评估（四层模型、命题 DSL、Lean 转化模板、formalize 流水线、三个案例、治理与反模式）
- [docs/09-formalize-review.md](docs/09-formalize-review.md)：formalize 流水线对抗性评审（P0/P1 问题与整改记录）
- [docs/10-business-lean-roadmap.md](docs/10-business-lean-roadmap.md)：把公司业务拆成 4 条线 / 25 个任务，并给出 T1→T2→T3 Lean 路线
- [docs/11-ai-fde-lean-agent.md](docs/11-ai-fde-lean-agent.md)：AI FDE × Lean 的端到端方案（验收本体、自动 Lean、自迭代闭环、信任边界）
- [docs/12-fde-spec-implementation.html](docs/12-fde-spec-implementation.html)：保证平面实现说明（HTML：架构、九道门禁、M3/T3、TaskLib/Dynamic Loop、在线 DeepSeek FDE、诚实边界）
- [roadmaps/00-portfolio.md](roadmaps/00-portfolio.md)：生成出的业务路线图总览（任务矩阵 / Lean 项目 / 阶段计划）

---

## 12. 参考与致谢

- Lean 官方：<https://lean-lang.org>、Theorem Proving in Lean 4、Functional Programming in Lean、Mathlib4
- 自动评估与判定器：`lake comparator` / `lake check`（Lean 4.35 内置）、nanoda、LeanEval、miniF2F、ProofNet、PutnamBench、LeanDojo、Kimina Lean Server
- 完整来源与核验状态见 `docs/03-ecosystem-and-eval.md`（链接标注 2026-11 已核验）

> 本仓库的 Lean 相关事实均在 Lean 4.35.0（commit `eb6cafb`，Lake 5.0.0）上本地实测；证据见 `leanenv/smoke_results.json` 与 `reports/`。
