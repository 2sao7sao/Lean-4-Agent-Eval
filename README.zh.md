<!-- 从提交 8896e83 恢复的 7SAO / 童童原版视觉资产。 -->
<img src="assets/readme-banner.png" alt="Lean-4-Agent-Eval — 把验收要求变成可检查的合同" width="100%" />

<p align="center">
  <a href="https://github.com/2sao7sao">7SAO</a> 自进化 Agent 技术栈 · 第三层：验证 ·
  <a href="https://github.com/2sao7sao/EvolveMemory">EvolveMemory</a>（人）·
  <a href="https://github.com/2sao7sao/EvolveKB">EvolveKB</a>（知识）·
  <strong>Lean-4-Agent-Eval</strong>（验收）
</p>

# Lean-4-Agent-Eval

**从业务需求与真实数据出发，构建 Agent 的验收合同、评估集和可复核证据。**

<p align="center">
  <a href="README.md">English</a> ·
  <a href="#quick-start">快速开始</a> ·
  <a href="#how-it-works">工作流程</a> ·
  <a href="#business-coverage">业务与基准</a> ·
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

Agent 写出了看似合理的答案，也可能用错数据、重复统计，或没有完成任务。可靠评估先弄清数据含义和现有业务规则，再约定“什么才算做好”。

项目目标是通过简单沟通构建：**需求拆解 → 数据读取与取样 → 多表统一与验证 → FDE 业务本体 → 验收合同与评估集 → 执行取证 → 判定与迭代**。本体就是业务对象、关系和规则的机器可读描述；Lean 检查其中能够精确定义的形式性质。

多表分析是第一条验证路径。采购库存、SaaS 经营、客服运营，以及编程和文案任务都属于目标范围；销售 PPT 与漫剧均为具体样例。完整方案见[数据先行架构](docs/13-data-grounded-evaluation.md)。

| 能力 | 当前实现 |
| --- | --- |
| 生成数据合同和评估合同 | CSV / SQLite 多表与旧 SQL → 字段和关联候选 → 澄清问题 → 双路径复算与差异报告 → 可执行的逐对象验收。见[使用说明](docs/14-data-contract.md)。 |
| 用一句需求起草合同 | [对话入口](docs/15-fde-intake.md)读取目标、字典和旧 SQL，遇到关键歧义会追问。内置库存、零售两种表结构，也支持显式启用模型起草。 |
| 检查规格 | 静态检查、正反例、变异、澄清记录和审查确认；销售编译器按领域模板生成 Lean/Python/SQL 模型。 |
| 执行并检查交付 | 本地命令适配器生成分析 JSON、实际 PPTX 和 trace；评估器复算数值并提取页面文本。 |
| 复用形式性质 | TaskLib 提供来源、带条件的状态迁移和守恒定义；销售领域包含 10 个命名定理。 |
| 提出修正 | 有轮数上限的状态机对失败进行分类并记录修改候选；支持重放和可选 DeepSeek 提案，随附的两轮演示使用预设评估响应。 |

**当前是研究原型。** 正常交付路径能够运行，但反例审查发现了验收器和证明升级流程中的误判通过问题。使用 PASS 或 T3 作为验收依据前，请先阅读[验证边界](#boundaries)。

<a id="quick-start"></a>
## 快速开始

用 Python 3.10+ 和两张合成表试一次中文对话。默认离线运行，只依赖标准库。每次新建会话请换一个输出目录。

```bash
git clone https://github.com/2sao7sao/Lean-4-Agent-Eval.git
cd Lean-4-Agent-Eval
python3 -m venv .venv
source .venv/bin/activate

python -m lean_eval data-contract chat \
  --goal "核对每个商品的期末库存" \
  --csv-dir examples/data_grounding/inventory \
  --legacy-sql examples/data_grounding/inventory/legacy.sql \
  --out reports/inventory-chat
```

回答 `每箱12件`，核对屏幕上的业务规则和 `reports/inventory-chat/proposal.md` 中的字段映射，再输入 `确认口径`。系统会保留没有收货的商品，得到期末库存 **57 件**。用手工答案核验每个商品。

```bash
python -m lean_eval data-contract check \
  --bundle reports/inventory-chat/bundle \
  --candidate examples/data_grounding/inventory/expected.json
```

**旧 SQL 算错了怎么办？** [零售样例](docs/15-fde-intake.md#retail)中，订单 `0001` 的两条明细和两笔退款直接关联，产生了四行。旧 SQL 算出 **230 元**，分开汇总后是 **160 元**。系统会暂停，等人解释差异或修改规则。已有结构化口径的团队仍可用 [`build --answers` 批量生成](docs/14-data-contract.md)。

<details>
<summary><strong>已有组件：结构化需求与 trace 离线检查</strong></summary>

下面保留旧分镜夹具，用于检查通用规则机制；它不代表项目的业务范围。

```bash
python -m lean_eval doctor
python -m lean_eval formalize \
  --requirements examples/requirements/storyboard/requirement.json \
  --config examples/configs/business.json \
  --mode static --out reports/quickstart-spec
python -m lean_eval run \
  --tasks reports/quickstart-spec/task.jsonl \
  --traces reports/quickstart-spec/traces \
  --config reports/quickstart-spec/config.json \
  --mode static --out reports/quickstart-run
```

查看 `spec_report.md` 与 `dashboard.html`。规格夹具有 9 条条款、1 个正确 trace 和 1 个错误 trace；`static` 未经过 Lean 内核检查。

</details>

<a id="how-it-works"></a>
## 工作流程

```mermaid
flowchart TD
  A["业务需求 + 数据源 + 原取数逻辑"] --> B["取样 / 快照 + 多表画像"]
  B --> C["澄清字段含义、单位、粒度与关联"]
  C --> D["统一视图 + 数据校验 + 原 SQL 对账"]
  D --> E["有数据依据的 FDE 本体"]
  E --> F["验收合同 + 评估集 + 独立参考"]
  F --> G["Agent 执行 + trace + 最终交付"]
  G --> H["过程 / 结果检查 + 单独记录的形式证明"]
  H --> I["逐项判定 + 固定标准下迭代"]
```

**多表路径已支持对话确认和逐对象验收。** 当前读取所选表的完整快照，支持一张主表、直接关联的子表和整数指标。生成的验证计划区分业务确认、运行时核验和 Lean 可证明的算术关系。销售 FDE 仍使用独立的单表模板，多表合同尚未覆盖真实 Agent 的执行轨迹或 PPT 交付。

另有两个入口。`python -m lean_eval` 支持通用 task/trace 评估和结构化需求编译。`python scripts/leval.py` 负责销售规格、合同审查、本地运行和证明挂载。

销售编译器使用领域模板，尚不能理解并执行任意规格表达式。模型给出的修改是候选方案，需要实际应用后重新编译、执行检查，才能证明改进有效。

<a id="business-coverage"></a>
## 多业务与公开测试集

| 验证方向 | 场景或候选测试集 | 当前状态 |
| --- | --- | --- |
| 多表统一与取数 | 零售净额、库存入库、团队工单用时 | 零售与库存有可运行 CSV 样例，工单以合成 SQLite 回归测试覆盖。 |
| 发现可关联的表 | [LakeBench](https://github.com/BIT-DataLab/LakeBench) | 已调研；待选择有标注的小子集。 |
| 数据库取数与业务上下文 | [BIRD](https://bird-bench.github.io/) / [LiveSQLBench](https://livesqlbench.ai/) | 已调研；优先考虑本地 SQLite 子集。 |
| 复杂 SQL 工作流 | [Spider 2.0](https://spider2-sql.github.io/) | 已调研；待固定任务版本与环境。 |
| 多步业务分析 | [DABstep](https://huggingface.co/datasets/adyen/DABstep) | 已调研；待选择能独立核验的任务。 |

尚未运行上述公开 benchmark。发现可关联表、SQL 结果正确、业务指标合理、交付有用是不同层次；需要分别评估。合成反例、公开任务和真实业务样本的成绩也应分别报告。见[实验矩阵与接入规则](docs/13-data-grounded-evaluation.md#7-多业务验证与公开-benchmark)。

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

本地复核于 **2026-12-12**，使用 Python 3.12.6 和 Lean 4.35.0。下方旧 FDE 审查基于 [`956ee9f`](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/956ee9f)。本次没有调用模型 API。

| 检查 | 实际结果 | 能说明什么 |
| --- | --- | --- |
| `python -m unittest discover -s tests -t . -v` | **157 项通过，无跳过** | 新增 13 项测试，包含问答、撤回口径、暂停恢复、模拟模型提案和两条 Lean 定理的独立检查。 |
| 对话生成合同 | 零售净额 160 元，旧结果 230 元被拒。期末库存 57 件，含无收货商品。 | 两套模拟口径的结果匹配各自手工答案。SQLite 工单样例用模拟模型响应，保留零工时团队。 |
| 旧结构化需求夹具 | `VALID`；正确样本通过，错误样本被拒；变异检出率 `1.0` | 随附规格夹具上的评估行为符合预期。 |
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
| **2 · 扩展数据合同** | 增加按实体取样、复合键和跨期规则，扩展前继续保持逐项对账和口径确认。 |
| **3 · 检验跨业务的需求理解** | 在未见过的表结构上实测模型，分别记录漏问、误问、错误口径和审查后通过率。 |
| **4 · 接入多业务与真实 Agent** | 固定公开 benchmark 子集，扩展库存/订阅/客服场景，独立采集工具 trace，检查真实交付与 PPT 渲染。 |
| **5 · 固定标准迭代** | 应用真实修改并重新执行，区分数据错误、语义错误、Agent 错误和评估器错误；在保留集上衡量改进。 |

<a id="documentation"></a>
## 文档与实现

| 资源 | 用途 |
| --- | --- |
| [数据先行架构](docs/13-data-grounded-evaluation.md) | 多表读取、统一与验证、FDE 本体、Lean 边界和多业务实验计划。 |
| [对话生成合同](docs/15-fde-intake.md) | 用中文问答确认业务口径、核对差异、查看每项规则的验证方式。 |
| [数据合同指南](docs/14-data-contract.md) · [零售](examples/data_grounding/retail) · [库存](examples/data_grounding/inventory) | 生成口径模板、对账、审查差异、验收 JSON 结果。 |
| [需求形式化流程](docs/08-formalization-pipeline.md) | 结构化需求、执行检查、反例与证书。 |
| [FDE 方案](docs/11-ai-fde-lean-agent.md) | 任务建模、形式化和迭代设计；阅读时区分计划与实现。 |
| [实现说明](docs/12-fde-spec-implementation.html) | 生成的 HTML 说明，证据对应生成它的那次运行。 |
| [销售样例](examples/fde/sales) | 已确认请求、规格、用例、数据和本地适配器。 |
| [TaskLib](formal/TaskLib/README.md) · [销售领域](formal/Lean4AgentEval/Domain/Sales.lean) | 可复用定义与具体模型定理。 |
| [Python 实现](lean_eval) · [测试](tests) · [CI](.github/workflows/ci.yml) | 代码入口、回归覆盖与自动检查。 |

## 7SAO 项目协作

**[EvolveMemory](https://github.com/2sao7sao/EvolveMemory)** 维护随时间变化的个人上下文；**[EvolveKB](https://github.com/2sao7sao/EvolveKB)** 把知识变成可用、可审查的执行方法；**Lean-4-Agent-Eval** 检查任务是否满足验收合同。

三者目前独立运行。统一视觉表示项目组合，不意味着已经完成系统集成。
