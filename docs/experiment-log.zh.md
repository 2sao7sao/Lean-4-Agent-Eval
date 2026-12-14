# Lean-4-Agent-Eval · 实验记录与技术说明

[返回项目首页](../README.zh.md) · [English](experiment-log.md)

以下记录保留了各次实验的运行环境和验证范围。命令均在仓库根目录运行。

<a id="delivery"></a>
## 从需求到交付，换一句回答会怎样？

2026-12-14 · [执行说明](18-fde-delivery.zh.md) · [出题方法](../.agents/skills/fde-benchmark/SKILL.md) · [上游评分器共读](17-benchmark-walkthrough.zh.md) · [项目手记](journey/06-one-box.md)

Python 3.12.6、Lean 4.35.0。`python3 -m benchmarks.fde_pilot --out reports/pilot` 用模拟客户和真实子进程跑三次交付。未说明退款归属时停在 `CLARIFY`，要求“昨天”但表里没有日期时返回 `UNSUPPORTED`。两种情况下都没有生成合同。

| 任务 | 开发集后的选择 | 旧 SQL 正确批次 | 成品正确批次 | 重复主键处理 | 原数据重跑 |
| --- | --- | ---: | ---: | --- | ---: |
| 订单净额 | 按实体分别汇总 | 1/6 | 6/6 | 拒绝，无产物 | 160 元 |
| 每箱 12 件 | 保留已审查询 | 5/5 | 5/5 | 拒绝，无产物 | 57 件 |
| 每箱 24 件 | 按确认的单位重建 | 1/5 | 5/5 | 拒绝，无产物 | 93 件 |

开发集决定是否修复，迁移题仅用于复评。每个有效批次要求全部明细正确。重复主键单列。三个交付分别有 7、6、6 张通过回执。[Lean 判定](../formal/Lean4AgentEval/Delivery.lean)核对题卡与程序摘要、计划和回执的对应关系。运行器负责判断输入、执行和产物。超时保留原查询成绩，也会阻断交付。未做系统级隔离、生产部署或真实收益评估。

**另出一道题。** 零售程序冻结后，未参与构建的 AI 测试者只读表头及约定，自行设计一批订单，先[封存手算答案](../examples/fde_benchmark/retail-transfer/manifest.json)，再执行一次。7 笔含 1 笔取消，6 笔共 18 个整数金额[逐项一致](../examples/fde_benchmark/retail-transfer/result.json)，净额 364.04 元。它仍属同一业务类型的单批合成验证。公开后单列为回归题，重跑还会用 Lean 核对。

**Skill 独立试用。** 另一次只提供报销提醒需求和表头，生成了[6 个场景和 5 条验收规则](../examples/fde_benchmark/reminder/card.json)。无业务确认或实际助手，执行为 0/6，结论待定。结构校验能拒绝不存在的检查项，无法识别业务上写反的预期。三个上游离线入口复跑汇总一致。另测 FDE-Bench 040 增加一个新 ID，文件有效性、质量仍为 1，未改旧基线。本项目因此增加了额外行与同总额错明细控制。

<a id="next-batch"></a>
## 业务规则相同，第二批数据能沿用昨天的答案吗？

2026-12-13 · [项目定位](journey/05-the-next-batch.md) · [合成退款记录](../examples/data_grounding/retail/refunds.csv) · [回归测试](../tests/test_data_contract.py)

只把订单 0004 的 500 分退款 R3 从待处理改为成功。旧快照的审查记录触发 `NEEDS_REVIEW`，计算暂停。模拟确认新快照后，旧 SQL 结果为 225 元，独立复算为 155 元。两者仍只在订单 0001 上相差 70 元。模拟确认差异后，新合同拒绝昨天的 160 元明细，接受今天手算的 155 元明细。金额单位、已付款筛选和成功退款规则保持不变。

```bash
python3 -m unittest tests.test_data_contract.DataContractTest.test_settled_refund_requires_fresh_evidence
```

本例验证 Python 和 SQLite 数据合同复核流程。测试代码模拟两次审查并提供候选明细。尚未自动生成业务 Agent，也没有运行真实的每日任务。另跑 `make verify`，197 项测试通过，销售领域 Lean 证明及公理审计通过。

<a id="iteration"></a>
## 每次改版，哪些判断变了？

2026-12-13 · [为什么两个版本都是 6 分](journey/04-same-score.md) · [复现说明](../benchmarks/README.md) · [输入版本](../benchmarks/sources.json) · [汇总结果](../benchmarks/panel.json)

**先让外部评分器给固定样本判分。** Python 3.12.6，NumPy 1.26.4，pandas 2.3.2。首次下载 10 个文件，逐个校验 SHA-256，随后断开下载步骤用本地缓存重跑，汇总一致。没有调用模型、连接 ServiceNow 或把参考答案交给 Agent。

| 来自哪里 | 实际跑过什么 | 观察结果 | 还缺什么 |
| --- | --- | --- | --- |
| [FDE-Bench](https://github.com/baidubce/FM-Agent/tree/main/FDE-Bench) | 案例 040 的文件评分器，参考 CSV 加四种改动 | 原版和逆序版有效，质量分均为 1.0。缺行、重复、分组为空均无效。 | 客户模拟、隐藏需求的澄清、独立 Agent 交付 |
| [FDE-Gym](https://github.com/deeplethe/fde-gym) | [校园预约](https://huggingface.co/datasets/DeepLethe/FDE-Gym-examples)初始状态下的 82 个场景 | 后台不变，9 个已满足，43 个未达成，30 个应办未办。9 × 1 + 43 × 0 − 30 × 1 = **−21**，符合上游基线。 | 实际部署后相同场景的增量，真实对话及违规操作 |
| [WorkArena](https://github.com/ServiceNow/WorkArena) | 单独执行知识库问答类的 `validate`，1,000 条配置各送入 5 种消息 | 标准答案、肯定句、否定句各有 1,000 次奖励 1。空答和只有用户发言各有 1,000 次奖励 0，任务仍未结束。 | 浏览器操作、独立过程记录和真实实例的最终状态 |

**再看我们的裁决。** 将同类观察合为一项，另加过期证据、检查项放错、缺少操作记录等干预，共 [20 项本地检查](../benchmarks/controls.json)。同一适配器、同一组标签，只换 [bb562c8](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/bb562c8) 和本轮的 Python 裁决核心。分组匹配数依次为 5/7 → 7/7、5/6 → 6/6、6/7 → 6/7。三处变化来自两类已知修复。它们不能折算成外部基准得分或泛化能力。Lean 的[过期回执定理](../formal/Lean4AgentEval/VerdictV2.lean)只覆盖模型内的合同身份规则。

**尚未解决的一项。** 只信正奖励会放过否定句。要求整条回答与某个可接受答案一致，会让否定句进入复核，也会把正确的完整肯定句送去复核。两种办法都是 6/7。报告同时列出修复和退步，保留 `unknown`、`error`。本轮另跑 `make verify`，196 项测试通过，销售领域定理公理审计及端到端演示通过。

```bash
python3 -m benchmarks.replay --baseline historical
python3 -m benchmarks.replay --out reports/v1.json
# 改版后另存下一份快照
python3 -m benchmarks.replay --baseline reports/v1.json --out reports/v2.json
python3 -m benchmarks.trend reports/v1.json reports/v2.json
```

**下一次检验。** 先锁住同一批 Agent 的回答、操作和交付物，独立标注每个要求，比较不同版本的验收器。再冻结判卷办法，只改变 Agent，检查哪些任务从失败走向成功。开发题和留出题按完整任务隔开，分别看澄清、操作、交付、业务结果。相同任务换随机种子仍算同一任务的重复观察。[跨版本工具](../benchmarks/trend.py)已用合成记录检查复发、预算指纹变化和题目泄漏，尚未收集真实 Agent 的多轮数据。工具只能核对提交的记录和摘要，无法确认外部系统实际遵守预算。

<a id="business-coverage"></a>
## 多业务与公开测试集

| 验证方向 | 场景或候选测试集 | 当前状态 |
| --- | --- | --- |
| 多表统一与取数 | 零售净额、库存入库、团队工单用时 | 零售与库存有可运行 CSV 样例，工单以合成 SQLite 回归测试覆盖。 |
| 发现可关联的表 | [LakeBench](https://github.com/BIT-DataLab/LakeBench) | 已调研；待选择有标注的小子集。 |
| 数据库取数与业务上下文 | [BIRD](https://bird-bench.github.io/) / [LiveSQLBench](https://livesqlbench.ai/) | 已调研；优先考虑本地 SQLite 子集。 |
| 复杂 SQL 工作流 | [Spider 2.0](https://spider2-sql.github.io/) | 已调研；待固定任务版本与环境。 |
| 多步业务分析 | [DABstep](https://huggingface.co/datasets/adyen/DABstep) | 已调研；待选择能独立核验的任务。 |

本表的公开数据基准仍待运行。发现可关联表、SQL 结果正确、业务指标合理、交付有用需要分别评估。见[实验矩阵与接入规则](13-data-grounded-evaluation.md#7-多业务验证与公开-benchmark)。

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
python -m pip install -e '.[pptx]'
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

### 2026-12-13 · 对账、裁决和证据复核

以 [bb562c8](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/bb562c8) 为复核起点。在只含 Git 已提交文件的新目录、新 Python 3.12 虚拟环境中安装 `.[pptx]`，用 Lean 4.35.0 执行 `make verify`。**186 项测试通过，无跳过**。销售领域 11 个命名定理通过检查。端到端脚本生成 PPTX，六项检查通过。独立 Python 与 SQL 差分运行 100,000 组，零分歧。未调用模型 API。

| 实验 | 观察 | 能说明什么 |
| --- | --- | --- |
| [裁决对照](../tests/test_verdict_parity.py) | 1,365 种列表和 132 种回执。修复前 32 种旧合同负面回执处理不同，修复后 1,497 项一致。 | 已测范围内 Python 与 Lean 对旧回执和缺失证据的判定一致。 |
| [严格合同](../tests/test_contract_lean.py) | 可选 v2 会执行 Lean。净额 100 − 30 填 69 的错误参考被拒，工具缺失或文件变更会阻断。 | 识别行、字段、整数和派生公式问题。不能确认业务口径本身正确。 |
| [CSV 反例](../tests/test_contract_probe.py) | 单笔净额原来均为 70 元。拆行后旧 SQL 算出 40 或 170 元，另一个变体一致。 | 同一条查询会在单快照上碰巧答对。 |
| [销售交付](../tests/test_fde_m3.py) | 合同、快照、执行记录、程序包或交付物发生变化时，拒绝签发通过回执。自定义公理样例可编译但未获 T3。 | 检出本次测试中的过期证据和公理依赖。未做第三方身份认证。 |

[复现实验](14-data-contract.md#strict-and-probe) · [综合评估与试验设计](16-assessment.zh.md)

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
- **证明范围。** [`fde/proof.py`](../lean_eval/fde/proof.py) 在独立进程导入本次编译结果，检查声明的传递公理依赖，允许 `propext`、`Quot.sound`、`Classical.choice`。仍需人工审查命题含义，并信任本地工具链和运行环境。
- **证据来源。** [`verify_run.py`](../lean_eval/fde/verify_run.py) 复核文件摘要。旧运行缺少合同绑定时返回 `unknown`，需重新生成。摘要不认证提交者，不能防止整套本地记录被一起替换。[`contract.py`](../lean_eval/fde/contract.py) 比较规则名称，仍可能漏掉同名规则弱化。
- **执行与展示检查有限。** 运行器提供临时目录、超时和资源限制，没有操作系统级文件或网络隔离。样例表格通过后，其他页面仍可能与它矛盾。图表、语言和渲染尚未独立核实。
- **不能从演示推断泛化。** 两轮自纠偏 demo 使用预设响应；随机 Python↔SQL 差分检查说明限定生成范围内的实现一致性，不是 Agent 成功率、真实业务代表性或统计置信结论。

<a id="next-steps"></a>
## 下一步

| 优先级 | 下一项验收目标 |
| --- | --- |
| **1 · 独立验证裁判** | 先用外部构造的错误交付与正确交付做盲测，比较总额、模型评审与合同检查。复核同名规则被弱化的案例。 |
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
