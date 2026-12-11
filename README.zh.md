<!-- 从提交 8896e83 恢复的 7SAO / 童童原版视觉资产。 -->
<img src="assets/readme-banner.png" alt="Lean-4-Agent-Eval — 把验收要求变成可检查的合同" width="100%" />

<p align="center">
  <a href="https://github.com/2sao7sao">7SAO</a> 自进化 Agent 技术栈 · 第三层：验证 ·
  <a href="https://github.com/2sao7sao/EvolveMemory">EvolveMemory</a>（人）·
  <a href="https://github.com/2sao7sao/EvolveKB">EvolveKB</a>（知识）·
  <strong>Lean-4-Agent-Eval</strong>（验收）
</p>

# Lean-4-Agent-Eval

**把 Agent 需求变成可审查的验收合同、可执行的检查和可复核的证据。**

<p align="center">
  <a href="README.md">English</a> ·
  <a href="#quick-start">快速开始</a> ·
  <a href="#how-it-works">工作流程</a> ·
  <a href="#sales-to-ppt">销售分析到 PPT</a> ·
  <a href="#current-evidence">验证记录</a> ·
  <a href="#next-steps">下一步</a> ·
  <a href="#documentation">文档</a>
</p>

<p align="center">
  <a href="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml"><img src="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI 状态" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.10%2B-E8B78D" alt="Python 3.10+" /></a>
  <a href="formal/Lean4AgentEval/Domain/Sales.lean"><img src="https://img.shields.io/badge/Lean-4.35.0-E8B78D" alt="本地检查工具链 Lean 4.35.0" /></a>
  <a href="#boundaries"><img src="https://img.shields.io/badge/Stage-research_prototype-E8B78D" alt="研究原型" /></a>
</p>

## 为什么做这个项目

Agent 写出了看似合理的答案，也可能没有完成任务。可靠的评估需要先约定“什么才算做好”，再检查实际交付物和背后的证据。

项目目标是通过简单沟通构建任务专属的评估流程：**需求拆解 → 验收合同 → 评估集 → 执行取证 → 判定 → 回归迭代**。当前用结构化需求、有限的销售规格模板和本地运行验证这条路径。

| 能力 | 当前实现 |
| --- | --- |
| 描述评估目标 | 结构化需求与 Ontology IR，即机器可读的任务、数据、动作和权限描述；通用对话入口仍待建设。 |
| 检查规格 | 静态检查、正反例、变异、澄清记录和审查确认；销售编译器按领域模板生成 Lean/Python/SQL 模型。 |
| 执行并检查交付 | 本地命令适配器生成分析 JSON、实际 PPTX 和 trace；评估器复算数值并提取页面文本。 |
| 复用形式性质 | TaskLib 提供来源、带条件的状态迁移和守恒定义；销售领域包含 10 个命名定理。 |
| 提出修正 | 有轮数上限的状态机对失败进行分类并记录修改候选；支持重放和可选 DeepSeek 提案，随附的两轮演示使用预设评估响应。 |

**当前是研究原型。** 正常交付路径能够运行，但反例审查发现了验收器和证明升级流程中的误判通过问题。使用 PASS 或 T3 作为验收依据前，请先阅读[验证边界](#boundaries)。

<a id="quick-start"></a>
## 快速开始

需要 Python 3.10+。下面先用合成的结构化需求跑通离线检查，只依赖标准库，无需模型密钥或 Lean 环境。

```bash
git clone https://github.com/2sao7sao/Lean-4-Agent-Eval.git
cd Lean-4-Agent-Eval
python3 -m venv .venv
source .venv/bin/activate

python -m lean_eval doctor

# 编译验收条款，并用正确/错误样本检查评分规则。
python -m lean_eval formalize \
  --requirements examples/requirements/storyboard/requirement.json \
  --config examples/configs/business.json \
  --mode static --out reports/quickstart-spec

# 评估随附 trace，生成报告。
python -m lean_eval run \
  --tasks reports/quickstart-spec/task.jsonl \
  --traces reports/quickstart-spec/traces \
  --config reports/quickstart-spec/config.json \
  --mode static --out reports/quickstart-run
```

查看 `reports/quickstart-spec/spec_report.md` 和 `reports/quickstart-run/dashboard.html`。规格样例返回 `VALID`，包含 9 条条款、1 个正确 trace 和 1 个错误 trace。这是对评估机制的合成检查，不是 Agent 性能分数；`static` 表示未经过 Lean 内核证明检查。

<a id="how-it-works"></a>
## 工作流程

```mermaid
flowchart TD
  A["结构化需求 + 数据画像"] --> B["可审查的任务模型与规格"]
  B --> C["正反例 + 参考计算 + 规格检查"]
  C --> D["审查确认 + 冻结合同"]
  D --> E["本地适配器执行"]
  E --> F["分析 JSON + PPTX + trace"]
  F --> G["运行检查与模型证明分别记录"]
  G --> H["逐项回执 + 判定 + 失败诊断"]
  H -. "提出修正；真实修改与重评闭环待接通" .-> B
```

当前有两个入口：`python -m lean_eval` 负责通用 task/trace 评估和结构化需求编译；`python scripts/leval.py` 负责销售规格、保真度门禁、合同审查、本地运行和证明挂载。销售 demo 从一份已经标记确认的请求文件开始，尚未通过开放式沟通获得这份确认。

销售编译器使用领域模板，尚不能理解并执行任意规格表达式。模型给出的修改是候选方案，需要实际应用后重新编译、执行检查，才能证明改进有效。

<a id="sales-to-ppt"></a>
## 销售数据分析到 PPT

当前样例按区域或产品比较 1 月与 2 月销售额，涉及整数金额、零基数增长率、分组守恒和真实 PPTX 文件。

| 环节 | 输入与输出 |
| --- | --- |
| 描述任务 | [已确认请求](examples/fde/sales/request.confirmed.json)与 [CSV](examples/fde/sales/data/sales.csv) → 任务模型 IR。 |
| 构建检查 | [销售规格](examples/fde/sales/spec.dsl) → Lean 模型、Python/SQL 参考与清单。 |
| 审查规格 | G1–G9 保真度门禁 → 报告、演示确认记录、冻结合同。 |
| 执行任务 | [销售适配脚本](examples/fde/sales/agent/sales_agent.py) → `analysis.json`、`report.pptx`、trace 和哈希。 |
| 检查交付 | 数值复算、PPTX 文本提取 → 逐项回执、运行判定；模型证明另行记录。 |

完整销售 demo 需要按[工具链说明](docs/06-lean-toolchain.md)安装 Lean **4.35.0**，保证 `PATH` 中能找到 `lean`，并在当前虚拟环境安装 PPTX 依赖：

```bash
python -m pip install python-pptx
lean --version

bash scripts/run_fde_spec_demo.sh
bash scripts/run_fde_m3_demo.sh
```

产物位于 `formalized/fde_sales_demo/` 和 `formalized/fde_sales_demo-m3/`。规格脚本会重建其 demo 目录，并重新生成 `docs/12-fde-spec-implementation.html`；需要保留旧运行时，请在临时检出副本中执行。M3 脚本在合同已存在时会复用它。

随附适配器是**确定性的 Python 程序**，并非自主调用模型的业务 Agent。trace 和审批/外发事件由适配器自己记录；demo 没有独立观测或授权真实外发。PPTX 检查读取文本与数字，尚未验证渲染效果。

<details>
<summary><strong>可选：模型生成 FDE 提案</strong></summary>

DeepSeek 适配器可以提出 schema 修改和命题。配置 `DEEPSEEK_API_KEY` 或私有密钥文件，并通过 `DEEPSEEK_MODEL` 选择账户可用的模型：

```bash
python scripts/leval.py llm-propose \
  --task-id sales_snapshot \
  --proposition '上期为零时增长率应为未定义，分组差额必须与总差额一致。' \
  --model "$DEEPSEEK_MODEL" \
  --out formalized/fde_llm/proposal.json
```

这一步会调用网络 API。2026-12-11 的本次 review 未调用模型，也未核验供应商当前模型列表。`run_llm_fde_demo.sh` 接收模型提案后使用预先写好的“失败→通过”评估响应，不能据此证明提案实际修复了问题。

</details>

<a id="current-evidence"></a>
## 当前验证记录

本地复核日期：**2026-12-11**；源码：**[`956ee9f`](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/956ee9f)**；Python 3.12.6、Lean 4.35.0。本次没有调用模型 API。

| 检查 | 实际结果 | 能说明什么 |
| --- | --- | --- |
| `python -m unittest discover -s tests -t . -v` | **125 项通过，无跳过** | 当前回归测试通过，包含确定性适配器与 Lean 测试。 |
| 结构化需求快速开始 | `VALID`；正确样本通过，错误样本被拒；变异检出率 `1.0` | 随附规格夹具上的评估行为符合预期。 |
| 销售适配器与运行验收 | 进程退出 `0`；收集到实际分析/PPTX；基准判定 `pass` | 正常的本地文件交付路径可运行。 |
| 独立 Python↔SQL 差分检查 | **100,000 组**，零分歧 | 限定随机生成范围内的实现一致性；与 Fidelity G8 内部的随机输入接线问题分开记录。 |
| 销售领域 `leval proof check` | 编译成功，报告 **10 个命名定理** | 该领域源码在此工具链下能编译；升级门禁仍缺依赖公理审计。 |
| 额外反例 review | 漏分组、过期文件哈希、错误 bundle 标识、同名规则弱化、自定义公理均暴露误接受 | 现有测试全绿，不等于可以可靠验收任意提交。 |

旧版 M2 的 `55` 个场景、`60` 个评分器控制保留在 Git 历史中。对应 Python 包和 CLI 已被当前目录替换，这些历史数量不能算作新版运行器的评估结果。

<a id="boundaries"></a>
## 验证边界

- **形式模型与真实执行分开。** Lean 检查已定义模型中的命题，不会自动保证需求理解、CSV/PPTX 提取、Python 执行或适配器自报 trace 符合现实。
- **证明升级尚需补强。** 通用 Lean task 后端已有公理审计，但 [`fde/proof.py`](lean_eval/fde/proof.py) 目前按编译和关键词检查升级等级；信任其 T3 标签前，需要独立审计自定义公理及导入依赖。
- **运行验收尚需负向控制。** [`verify_run.py`](lean_eval/fde/verify_run.py) 需要补齐分组完整性和合同、输入、bundle、产物的绑定；[`contract.py`](lean_eval/fde/contract.py) 目前比较规则名称，尚未比较规则含义。
- **执行与展示检查有限。** 运行器提供临时目录、超时和资源限制，没有操作系统级文件/网络隔离。PPTX 目前主要检查数字是否出现；页面语义、图表正确性、语言和渲染检查尚不完整。
- **不能从演示推断泛化。** 两轮自纠偏 demo 使用预设响应；随机 Python↔SQL 差分检查说明限定生成范围内的实现一致性，不是 Agent 成功率、真实业务代表性或统计置信结论。

<a id="next-steps"></a>
## 下一步

| 优先级 | 下一项验收目标 |
| --- | --- |
| **1 · 先让裁判可靠** | 拒绝漏分组、过期证据、未知检查项和合同不匹配；审计定理依赖；拒绝不支持的规格修改。每个已发现误接受都成为回归反例。 |
| **2 · 接通真实修正闭环** | 把候选修改应用到有版本的实际文件，重新编译、执行检查；验收标准保持不变，用真实结果判断改进。 |
| **3 · 补回简单沟通入口** | 把用户回答变成可审查请求，显式记录不确定口径，再为销售任务生成场景和标准。 |
| **4 · 验证实际 Agent 行为** | 接入独立工具边界采集、真实 PPT 渲染与人工标注的错误产物；用保留任务评估多个 Agent，再讨论泛化能力。 |

<a id="documentation"></a>
## 文档与实现

| 资源 | 用途 |
| --- | --- |
| [需求形式化流程](docs/08-formalization-pipeline.md) | 结构化需求、执行检查、反例与证书。 |
| [FDE 方案](docs/11-ai-fde-lean-agent.md) | 任务建模、形式化和迭代设计；阅读时区分计划与实现。 |
| [实现说明](docs/12-fde-spec-implementation.html) | 生成的 HTML 说明，证据对应生成它的那次运行。 |
| [销售样例](examples/fde/sales) | 已确认请求、规格、用例、数据和本地适配器。 |
| [TaskLib](formal/TaskLib/README.md) · [销售领域](formal/Lean4AgentEval/Domain/Sales.lean) | 可复用定义与具体模型定理。 |
| [Python 实现](lean_eval) · [测试](tests) · [CI](.github/workflows/ci.yml) | 代码入口、回归覆盖与自动检查。 |

## 7SAO 项目协作

**[EvolveMemory](https://github.com/2sao7sao/EvolveMemory)** 维护随时间变化的个人上下文；**[EvolveKB](https://github.com/2sao7sao/EvolveKB)** 把知识变成可用、可审查的执行方法；**Lean-4-Agent-Eval** 检查任务是否满足验收合同。

三者目前独立运行。统一视觉表示项目组合，不意味着已经完成系统集成。
