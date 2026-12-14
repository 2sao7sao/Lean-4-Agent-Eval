# 从一句业务需求到可执行的评估合同

给出目标、多张表和旧 SQL，系统先看表里有哪些对象、它们如何关联，再提出会改变结果的问题。人确认规则后，系统用原表和统一视图分别计算，逐项比较旧查询。未解释的差异会暂停合同生成。

在仓库根目录使用 Python 3.10+。默认离线执行，每次 `chat` 都要用新目录。无需预填 `answers.json`，手算的 `expected.json` 只在最后验收时传入。

## 1. 试一次库存核对

```bash
python -m lean_eval data-contract chat \
  --goal "核对每个商品的期末库存" \
  --csv-dir examples/data_grounding/inventory \
  --legacy-sql examples/data_grounding/inventory/legacy.sql \
  --out reports/inventory-chat
```

| 你会看到 | 你可以怎么做 |
| --- | --- |
| `CLARIFY` 旧 SQL 乘了 12，每箱实际有多少件？ | 输入 `每箱12件`。只说“大概 12 件”会继续询问。 |
| `REVIEW_PLAN` 期初加已过账收货，未收货商品保留期初 | 查看 `proposal.md`，核对后输入 `确认口径`。若应为每箱 24 件，直接输入 `改为每箱24件`。 |
| `READY` 合同已生成 | 查看 `bundle/report.md`。按每箱 12 件计算，期初 21 件加收货 36 件，期末共 57 件。 |

试着在命令中加上 `--dictionary examples/data_grounding/inventory/dictionary.json`，并更换输出目录。字典明确写着“每箱12件”，系统可以直接展示草案。目标和字典的倍数冲突时仍会追问。旧查询中的倍数只作提示。

输入 `暂停`、`退出` 或结束标准输入可以保留待审问题，退出码为 2。继续同一会话时运行

```bash
python -m lean_eval data-contract resume --session reports/inventory-chat
```

恢复和确认时会重新检查输入。表、SQL 或字典已改变时请新建会话。`BLOCKED` 表示数据或合同无法通过检查，`UNSUPPORTED` 表示超出可表达范围。请先看 `conversation.md` 及对应的 `review-*/report.md`（如有）。已结束的会话无法追加确认。

<a id="retail"></a>
## 2. 旧 SQL 和参考值不一致时怎么办

```bash
python -m lean_eval data-contract chat \
  --goal "按订单核验销售净额" \
  --csv-dir examples/data_grounding/retail \
  --dictionary examples/data_grounding/retail/dictionary.json \
  --legacy-sql examples/data_grounding/retail/legacy.sql \
  --out reports/retail-chat
```

1. **先确认业务口径。** 回答 `退款按原订单归属`。核对只计已付款订单、仅扣成功退款、明细金额从元换成分等规则后，输入 `确认口径`。如果要按退款发生月统计，样例缺少日期，不能用原订单规则代替。
2. **再看差异。** 这时会出现 `REVIEW_DIFF`。订单 `0001` 有两条明细和两笔成功退款。直接连接变成四行，商品金额从 100 元变成 200 元，退款从 30 元变成 60 元。这一单的净额多出 70 元，整批订单的净额也从 160 元变成 230 元。
3. **给出判断。** 核对样例后可输入 `确认差异 订单0001的明细和退款直接关联导致重复计算，分别按订单汇总与手算一致。` 如果规则有误，输入 `修改` 加空格和新的口径，例如库存场景下的 `修改 每箱12件`。修改后需要重新确认。原因的真实性由审查人负责。

合同生成后，分别检查手算答案和旧查询结果。第一个命令应返回 `PASS`，第二个应返回 `FAIL`（退出码 2）并列出订单 `0001` 的三个错误字段。

```bash
python -m lean_eval data-contract check \
  --bundle reports/retail-chat/bundle \
  --candidate examples/data_grounding/retail/expected.json
python -m lean_eval data-contract check \
  --bundle reports/retail-chat/bundle \
  --candidate reports/retail-chat/bundle/legacy_result.json
```

`READY` 只表示合同可用于核验。旧结果仍记为 `DIFFERENT`。要验收 Agent，把 `--candidate` 换成 Agent 提交的逐对象 JSON 文件。请勿向被测 Agent 提供参考答案或整份证据目录。

## 3. 谁负责验证什么

| 问题 | 验证方式 | 可以复核的文件 |
| --- | --- | --- |
| 退款归哪一笔？箱和件怎么换算？ | 业务人员审查范围、筛选、单位、缺失记录和差异原因 | `conversation.md`、`proposal.md`、`bundle/intake.json` |
| 哪些字段是同一件事？一行代表什么？ | 检查主键与关联，按主表标识分别汇总各张子表，再对齐 | `bundle/field_mapping.json`、`join_rules.json`、`data_contract.json`、`ontology.json` |
| 表内数据和交付数值对吗？ | 原表 Python 与统一视图 SQLite 对算，再逐项检查对象集合、字段集合和整数值 | `bundle/validation.json`、`diff.json`、`reference.json`、`evaluation_contract.json`、`controls.json` |
| 逐行加减再汇总，与分别汇总后加减等价吗？ | 对已按相同对象和单位对齐的整数对，Lean 证明两条算术恒等式 | [MetricTotals.lean](../formal/TaskLib/Algebra/MetricTotals.lean)、`bundle/verification_plan.json` |

表内省略目录的文件都在 `bundle/` 下。`verification_plan.json` 将每条运行检查关联到反例，为适用的派生指标列出定理和前提。默认生成合同不调用 Lean。使用 `chat --lean` 时，问答恢复后保留该选择，确认口径后会用 Lean 检查参考行和派生公式。验收时必须再次核验。见[严格验收与反例实验](14-data-contract.md#strict-and-probe)。

`check` 会校验合同和随附证据的摘要。需要核对外部留存的合同版本时，用 `--expect-hash` 传入可信记录中的合同摘要。`--reviewer` 只是本地确认来源标签，无身份认证。`session.json` 包含本地路径，会话和报告也可能含业务信息，请按数据权限保存。

## 4. 自己的表怎么接

- **输入**可改为 `--sqlite path/to/db.sqlite --table orders --table lines --table refunds`。CSV 和 SQLite 默认读取全部表，可重复指定 `--table`。旧 SQL 应为只读 SQLite 查询，返回逐对象标识与各指标。可选字典是扁平 JSON，例如 `{"receipts.boxes":"每箱12件"}`，键必须对应原表字段。
- **离线模式**匹配[库存](../examples/data_grounding/inventory)和[零售](../examples/data_grounding/retail)的表名、关键列和业务规则，支持有限的中文回答。请核对提案是否覆盖整句要求。其他结构可先使用[结构化口径](14-data-contract.md)。
- **模型起草**需在 `chat` 和 `resume` 中显式指定相同的 `--model 模型名`。沿用项目的 DeepSeek 客户端，通过 `DEEPSEEK_API_KEY` 或 `--api-key-file` 读取密钥。会发送目标、完整 SQL（包括注释和常量）、表名与字段统计、候选关联、字典和澄清问答。程序不附加原始数据行或查询结果行。外发前请检查这些文本是否含敏感内容。
- **提案权限**只允许模型提出至多两个问题或返回受限的规则草案。它不能直接提交审批、差异说明、替代查询或参考结果。SQLite 工单测试使用模拟响应，尚未验证线上模型的理解质量。
- **范围**限定为全量快照、一个单列主键主表、直接关联子表、可精确转成整数的指标及两个基础指标的加减。跨期归属、任意分组、真实工具轨迹和 PPT 验收仍需单独建模。
