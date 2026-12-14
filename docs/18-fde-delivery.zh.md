# 从一句业务需求到能带走的程序

[首页](../README.zh.md) · [三个基准的源码共读](17-benchmark-walkthrough.zh.md) · [出题 Skill](../.agents/skills/fde-benchmark/SKILL.md) · [本轮记录](experiment-log.zh.md#delivery)

**店主手里只有订单、商品明细、退款三张表和一条旧查询。** 他希望每次拿到新表，都能核对每笔订单的净额。我们用这件小事验证 AI FDE 应具备的五项能力。交付物是一个本地 Python 程序。运行它无需模型，也不用再次安装 Lean。

## 先看交付物

在源码根目录运行。开发阶段需要 Python 3.10+、elan 和 [Lean 4.35.0](../formal/lean-toolchain)。使用新目录，每次保留上一次运行的证据。

```bash
python3 -m benchmarks.fde_pilot --out reports/pilot
cat reports/pilot/report.md
python3 -I reports/pilot/retail/run/solution/solve.py \
  --csv-dir examples/fde_benchmark/retail-transfer/batch --out reports/new-orders.json
```

这批新订单有两个编号分别叫 `0007` 和 `7`。打开产物，应该能看到两条不同记录。六笔已付款订单的净额合计 364.04 元。可以[自己按单核算](../examples/fde_benchmark/retail-transfer/design.md)。

| 去哪儿看 | 能核对什么 |
| --- | --- |
| `reports/pilot/retail/intake/conversation.md` | 业务方被问了什么，哪一次确认锁定了规则 |
| `intake/bundle/` | 字段、表关系、旧 SQL 差异、数据合同、派生公式和评分器反例 |
| `run/benchmark.json` | 开发与迁移用例、案例输入摘要、证据要求和预算 |
| `run/iteration.json` | 旧程序在哪些开发题上失败，以及保留或重建的选择 |
| `run/evidence/` | 每次运行的输入与程序摘要、退出码、实际输出、差异和 Lean 结果 |
| `run/release.json` | 全部计划项的版本回执、交付裁决和文件摘要 |
| `run/solution/` | 可搬走的 `solve.py`、`USAGE.md`。只在验收通过后生成 |

上表后六行相对于 `reports/pilot/retail/`。同级还有 `stock12` 和 `stock24` 两组库存实验。`unanswered` 和 `no-date` 保留两个被暂停的请求。模拟客户的回答仅用于仓库样例，见[试点驱动程序](../benchmarks/fde_pilot.py)。

## 按自己的回答走一遍

```bash
D=examples/data_grounding/retail
S=reports/shop-chat
python3 -m lean_eval data-contract chat --lean \
  --goal "按订单核验销售净额" --csv-dir "$D" --legacy-sql "$D/legacy.sql" --out "$S"
```

先回答退款归属，再检查提案。这个例子缺少日期，所以只能在整个快照上计算。若认可原单归属，可回答 `退款按原订单归属`，审查后输入 `确认口径`。还有一个差异需要解释。比较订单 0001 的两行商品与两笔退款，独立判断是否确认差异。完整问答见[对话指南](15-fde-intake.md)。只有 `READY` 状态会生成合同。

```bash
python3 -m lean_eval data-contract deliver --bundle "$S/bundle" \
  --csv-dir "$D" --legacy-sql "$D/legacy.sql" --out reports/shop-run
python3 -m lean_eval.benchmark_card reports/shop-run/benchmark.json
```

跨人交付时有可信来源的合同摘要，可在 `deliver` 加 `--expect-hash`。新表或旧查询有变化时，原合同不会自动授权新的验收。可重复使用已交付的程序计算同口径新批次，若要对新批次签发新的验收记录需单独审查。

## 如何判定修复有效

1. **需求拆解。** 用现有表结构提出计划。客户没说明退款归属，流程就暂停。客户要求计算昨天且没有日期，拒绝给出臆测值。库存用相同输入只改每箱件数，检查程序是否真的采用回答。
2. **形式化。** 将确认的筛选、主键、计量单位及加减关系编成合同。原表分数运算和规范化 SQLite 两条路径核对参考值。[Lean 明细判定](../formal/Lean4AgentEval/DataContract.lean)检查整数行一致性及声明的加减关系。过滤、关联和 CSV 解释仍由运行时负责。
3. **自动评估。** 用原始输入、拆行、移除可选明细考旧查询。另备状态切换、换编号和倒序、重复主键，具体题型依合同可用字段生成。评分器还会被漏单、多单、改金额、总额不变但两笔互换等反例检查。每个程序在新目录中获得当前 CSV 和程序本身，评委再独立读回产物。
4. **一次有条件的修复。** 只有开发题能决定方案。旧查询全部答对时保留经过审查的 SQL，否则从确认的规则生成分表汇总的程序。多个子表都有多行是排查提示，不能据此断定根因。候选冻结后再跑迁移题。未通过就停止交付，绝不根据迁移结果重选。这个版本只有两种构建策略，尚未支持通用代码自改。
5. **交付。** [Lean 交付判定](../formal/Lean4AgentEval/Delivery.lean)要求试题计划非空、ID 唯一，每题按顺序恰有一张同版的通过回执。回执中的 `contract_hash` 是整份题卡的摘要，题卡内另含业务合同摘要，`candidate_hash` 是程序摘要。任何缺证据、检查故障或明确失败都会阻断。只接受本次 `release.json` 明确标记 `DELIVERED` 且摘要相符的程序。

```bash
python3 -m unittest tests.test_fde_delivery tests.test_delivery_gate tests.test_solution_builder
```

Python 的故障注入测试用替身隔离外部 Lean 进程。交付判定测试和完整试点实际调用 Lean。形式定理说的是给定证据满足什么条件，无法证明证据来源、客户口径或真实收益。没有独立签名时，摘要也无法防止整套文件被一起替换。

## 怎样用同一个 Skill 设计另一场考试

输入 `$fde-benchmark` 和一个业务目标。比如[报销提醒的公开需求](../examples/fde_benchmark/reminder/visible.txt)只给两个表头。先请它找一个会改变结果的问题，再看[模拟客户的两个答案](../examples/fde_benchmark/reminder/simulated_customer.json)。把[评委题卡](../examples/fde_benchmark/reminder/card.json)留给评委。这里有 5 条规则、6 个案例，尚未运行提醒助手。

```bash
python3 -m lean_eval.benchmark_card examples/fde_benchmark/reminder/card.json
```

结构校验检查标识、覆盖、预算和划分等条件。它判断不了自然语言业务规则是否正确。通用题卡是设计接口，当前 `deliver` 从已审合同生成并执行专用题卡，不能直接运行任意业务题卡。

## 这次能证明到哪里

- 合成数据只覆盖单个主表、直接关联的子表和整数加减。多表自动对话支持零售和库存样式。运行器在内存中处理输入，适合小批数据。
- 新目录和 Python 隔离参数用于减少环境干扰，未做系统级读写或联网隔离。只在可信环境运行受控模板和已审核 SQL。保留查询的程序会嵌入原 SQL 和注释，分享前先检查其中的信息。其他证据可能包含业务数据，请留在受控环境。
- 合成变体之间有相关性。换编号和排列能抓出硬编码，但不能证明跨行业泛化。业务 KPI、真实客户体验、上线后的稳定性都需要另做观测。
