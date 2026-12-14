# Lean-4-Agent-Eval · 实验记录与技术说明

[返回项目首页](../README.zh.md) · [English](experiment-log.md)

以下记录保留了各次实验的运行环境和验证范围。命令均在仓库根目录运行。

<a id="business-coverage"></a>
## 多业务与公开测试集

| 验证方向 | 场景或候选测试集 | 当前状态 |
| --- | --- | --- |
| 多表统一与取数 | 零售净额、库存入库、团队工单用时 | 零售与库存有可运行 CSV 样例，工单以合成 SQLite 回归测试覆盖。 |
| 发现可关联的表 | [LakeBench](https://github.com/BIT-DataLab/LakeBench) | 已调研；待选择有标注的小子集。 |
| 数据库取数与业务上下文 | [BIRD](https://bird-bench.github.io/) / [LiveSQLBench](https://livesqlbench.ai/) | 已调研；优先考虑本地 SQLite 子集。 |
| 复杂 SQL 工作流 | [Spider 2.0](https://spider2-sql.github.io/) | 已调研；待固定任务版本与环境。 |
| 多步业务分析 | [DABstep](https://huggingface.co/datasets/adyen/DABstep) | 已调研；待选择能独立核验的任务。 |

尚未运行上述公开 benchmark。发现可关联表、SQL 结果正确、业务指标合理、交付有用是不同层次；需要分别评估。合成反例、公开任务和真实业务样本的成绩也应分别报告。见[实验矩阵与接入规则](13-data-grounded-evaluation.md#7-多业务验证与公开-benchmark)。

<a id="sales-to-ppt"></a>
## 销售数据分析到 PPT

当前样例按区域或产品比较 1 月与 2 月销售额，涉及整数金额、零基数增长率、分组守恒和真实 PPTX 文件。

| 环节 | 输入与输出 |
| --- | --- |
| 描述任务 | [已确认请求](../examples/fde/sales/request.confirmed.json)与 [CSV](../examples/fde/sales/data/sales.csv) → 任务模型 IR。 |
| 构建检查 | [销售规格](../examples/fde/sales/spec.dsl) → Lean 模型、Python/SQL 参考与清单。 |
| 审查规格 | G1–G9 保真度门禁 → 报告、演示确认记录、冻结合同。 |
| 执行任务 | [销售适配脚本](../examples/fde/sales/agent/sales_agent.py) → `analysis.json`、`report.pptx`、trace 和哈希。 |
| 检查交付 | 数值复算、PPTX 文本提取 → 逐项回执、运行判定；模型证明另行记录。 |

完整销售 demo 需要按[工具链说明](06-lean-toolchain.md)安装 Lean **4.35.0**，保证 `PATH` 中能找到 `lean`，并在当前虚拟环境安装 PPTX 依赖：

```bash
python -m pip install python-pptx
lean --version

bash scripts/run_fde_spec_demo.sh
bash scripts/run_fde_m3_demo.sh
```

产物位于 `formalized/fde_sales_demo/` 和 `formalized/fde_sales_demo-m3/`。规格脚本会重建其 demo 目录，并重新生成 `docs/12-fde-spec-implementation.html`；需要保留旧运行时，请在临时检出副本中执行。M3 脚本在合同已存在时会复用它。

随附适配器是**确定性的 Python 程序**。它自行记录执行过程，模拟审批和外发，没有实际向外发送报告。PPTX 检查读取文本、数字和原生表格，尚未验证渲染效果。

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

### 2026-12-13 · 销售报告少一行会怎样

本地使用 Python 3.12.6 和 Lean 4.35.0 运行全部 **169 项测试，全部通过，无跳过**。未调用模型 API。[手记与对照结果](journey/02-the-missing-region.md)记录了完整交付与六份错误交付。另有 [12 项针对性测试](../tests/test_fde_m3.py)，使用最小幻灯片 XML 验证分组、表格和回执处理。两类检查有重叠，不合并计算检出率。

- [按原表核对名单](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/43fc9ea)后，缺失、多余和错误分组分别列出。没有对应检查器的合同条目返回 `unknown`。Lean 命题 `Sales.totals_do_not_determine_coverage` 证明加一个新零值分组不改变三列合计，单独查询该定理的公理依赖得到 `[propext]`。
- [逐行核对演示文稿](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/9745229)使用样例的 `key / cur / prev / delta / growth` 原生表头、整数分和分数字符串。上期为零时，分析文件要求显式 `null`，表格接受空白或 `Undefined`。其他检查均通过但没有识别出支持的表头时，R5 返回 `unknown`。

### 2026-12-12 · 修复前的基线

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
- **证明升级尚需补强。** 通用 Lean task 后端已有公理审计，但 [`fde/proof.py`](../lean_eval/fde/proof.py) 目前按编译和关键词检查升级等级；信任其 T3 标签前，需要独立审计自定义公理及导入依赖。
- **证据绑定仍有缺口。** [`verify_run.py`](../lean_eval/fde/verify_run.py) 还需要确认合同、输入、bundle 和交付文件属于同一次执行。[`contract.py`](../lean_eval/fde/contract.py) 目前只比较规则名称，无法发现同名规则的含义发生变化。
- **执行与展示检查有限。** 运行器提供临时目录、超时和资源限制，没有操作系统级文件或网络隔离。样例表格通过后，其他页面仍可能与它矛盾。图表、语言和渲染尚未独立核实。
- **不能从演示推断泛化。** 两轮自纠偏 demo 使用预设响应；随机 Python↔SQL 差分检查说明限定生成范围内的实现一致性，不是 Agent 成功率、真实业务代表性或统计置信结论。

<a id="next-steps"></a>
## 下一步

| 优先级 | 下一项验收目标 |
| --- | --- |
| **1 · 先让裁判可靠** | 拒绝过期证据、合同不匹配和不支持的规格修改。审计定理依赖，为每次误接受补回归反例。 |
| **2 · 扩展数据合同** | 增加按实体取样、复合键和跨期规则，扩展前继续保持逐项对账和口径确认。 |
| **3 · 检验跨业务的需求理解** | 在未见过的表结构上实测模型，分别记录漏问、误问、错误口径和审查后通过率。 |
| **4 · 接入多业务与真实 Agent** | 固定公开 benchmark 子集，扩展库存/订阅/客服场景，独立采集工具 trace，检查真实交付与 PPT 渲染。 |
| **5 · 固定标准迭代** | 应用真实修改并重新执行，区分数据错误、语义错误、Agent 错误和评估器错误；在保留集上衡量改进。 |

<a id="documentation"></a>
## 文档与实现

| 资源 | 用途 |
| --- | --- |
| [数据先行架构](13-data-grounded-evaluation.md) | 多表读取、统一与验证、FDE 本体、Lean 边界和多业务实验计划。 |
| [对话生成合同](15-fde-intake.md) | 用中文问答确认业务口径、核对差异、查看每项规则的验证方式。 |
| [数据合同指南](14-data-contract.md) · [零售](../examples/data_grounding/retail) · [库存](../examples/data_grounding/inventory) | 生成口径模板、对账、审查差异、验收 JSON 结果。 |
| [需求形式化流程](08-formalization-pipeline.md) | 结构化需求、执行检查、反例与证书。 |
| [FDE 方案](11-ai-fde-lean-agent.md) | 任务建模、形式化和迭代设计；阅读时区分计划与实现。 |
| [实现说明](12-fde-spec-implementation.html) | 生成的 HTML 说明，证据对应生成它的那次运行。 |
| [销售样例](../examples/fde/sales) | 已确认请求、规格、用例、数据和本地适配器。 |
| [TaskLib](../formal/TaskLib/README.md) · [销售领域](../formal/Lean4AgentEval/Domain/Sales.lean) | 可复用定义与具体模型定理。 |
| [Python 实现](../lean_eval) · [测试](../tests) · [CI](../.github/workflows/ci.yml) | 代码入口、回归覆盖与自动检查。 |
