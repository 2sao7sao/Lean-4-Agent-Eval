# 数据合同模块 · CSV / SQLite

如果想直接回答“每箱 12 件”或“退款按原订单归属”，从[对话入口](15-fde-intake.md)开始。本文介绍手工维护口径文件和批量运行的方式。两条路径共用同一套对账和检查逻辑。

在仓库根目录用 Python 3.10+ 运行。模块只用标准库，离线完成字段发现、规则校验、旧 SQL 对账、合同生成和结果检查。

**数据合同**约定每行代表什么、哪些记录纳入计算、各表怎样连接、如何换算。**评估合同**约定交付结果必须覆盖哪些对象、哪些字段，以及每个数值如何核对。两份合同分别写入 `data_contract.json` 和 `evaluation_contract.json`。

## 1. 先看拿到数据后会问什么

```bash
python -m lean_eval data-contract build \
  --csv-dir examples/data_grounding/inventory \
  --legacy-sql examples/data_grounding/inventory/legacy.sql \
  --out reports/inventory-draft
```

第一次运行预期返回 `NEEDS_REVIEW`，退出码为 2。打开 `report.md` 能看到旧查询读取的表和列、候选字段映射、关联以及待确认问题。库存样例中，`receipts.sku_ref` 的值都出现在 `items.sku` 里。两者可能是同一商品编码。收货数量按箱记录，期初按件记录，每箱多少件需要业务规则说明。

模块使用列名、值重叠、唯一性和 SQLite 声明的主外键推荐候选。若多个主表都说得通，主表候选留空。初次在原表上无法运行的旧 SQL 会写入问题清单，方便检查是否需要改用已映射的表。此时 `diff.json` 标记 `NOT_COMPUTED`，没有假设正确答案。

SQLite 输入只需替换数据源参数。下面的路径和表名代表使用者自己的文件。

```bash
python -m lean_eval data-contract build \
  --sqlite snapshot.sqlite --table items --table receipts \
  --legacy-sql legacy.sql --out reports/my-draft
```

## 2. 确认口径，生成合同

复制 `answers.template.json` 后填写。可直接查看[库存口径](../examples/data_grounding/inventory/answers.json)和[零售口径](../examples/data_grounding/retail/answers.json)。随附文件已填写模拟业务规则，便于复现，不代表实际业务审批。

| 字段 | 如何填写 |
| --- | --- |
| `snapshot_id` | 保留本次候选文件中的摘要。输入类型、所选表结构、按读取顺序记录的行值或查询文本变化后，需要重新核对。 |
| `goal`、`scope`、`unit`、`reviewed_by` | 目标、快照范围、所有指标统一后的最小单位和确认来源。范围是文字记录，跨月或时区归属需先体现在快照或筛选字段里。 |
| `legacy_input` | `raw` 在原表上执行旧查询，`mapped` 在改名和换算后的表上执行。旧查询自行处理过滤条件。 |
| `root`、`tables` | 选择一张主表，每张表的 `key` 都指定原始单列唯一键。主表每个入选对象输出一条结果。 |
| `link`、`missing` | 仅子表填写。用原始关联列指向主键。筛选后无匹配行时，`zero` 表示零，`reject` 阻断。若初始主表不明确，选定主表后删去它的这两项。 |
| `rename` | 每张表原始列名到统一列名的映射。子表关联列自动继承主表统一键名。未改名的列保持原名。 |
| `require`、`where` | 都按原字段名填写非空字符串列表。前者在全表验证允许值，后者筛选纳入计算的行。不同列取交集，同列取并集。空对象表示无此条件。 |
| `measures` | 每个基础指标声明 `source`（原表.原列）、正整数倍数 `factor` 和是否接受负值 `allow_negative`。子表指标先按关联键求和。 |
| `derived` | 例 `{"closing_qty": ["opening_qty", "+", "received_qty"]}`。仅支持两个基础指标相加、相减。 |
| `reconcile` | 可选对账项，填空对象或指定基础指标需与主表哪一列一致。规则结构与基础指标相同。 |
| `difference_review` | 初始为 `null`。有差异时，从新模板保留本次 `digest` 并填写具体 `reason`。 |

```bash
python -m lean_eval data-contract build \
  --csv-dir examples/data_grounding/inventory \
  --legacy-sql examples/data_grounding/inventory/legacy.sql \
  --answers examples/data_grounding/inventory/answers.json \
  --out reports/inventory-ready

python -m lean_eval data-contract check \
  --bundle reports/inventory-ready \
  --candidate examples/data_grounding/inventory/expected.json
```

期初 21 件，已过账 3 箱，每箱 12 件，合计 **57 件**。三个商品分别为 51、6、0 件。旧 SQL 和参考一致，手工结果应得到 `PASS`。

## 3. 旧查询有差异时怎么办

零售样例的旧 SQL 使用统一列名，因此选择 `mapped`。订单 0001 有两条明细和两笔退款，直接关联产生四行，净额由 70 元翻倍到 140 元。三笔有效订单的净额合计由 160 元变为 230 元。

```bash
python -m lean_eval data-contract build \
  --csv-dir examples/data_grounding/retail \
  --legacy-sql examples/data_grounding/retail/legacy.sql \
  --answers examples/data_grounding/retail/answers.json \
  --out reports/retail-ready

python -m lean_eval data-contract check \
  --bundle reports/retail-ready \
  --candidate reports/retail-ready/legacy_result.json
```

样例口径已附这份差异的解释，故建合同返回 `READY`，对账仍标记 `DIFFERENT`。上面的第二条命令会返回 **FAIL** 并指出订单 0001 的三处字段错误。将候选换成 [expected.json](../examples/data_grounding/retail/expected.json) 可验证通过路径。

要复现暂停审查的过程，复制零售口径，把 `difference_review` 改成 `null`，指定副本和新的输出目录运行。查看 `diff.json` 中的缺失对象、多余对象、字段差异、合计与多表重复计算风险。差额为旧值减参考值。多张子表都有多行只说明存在重复风险，仍需阅读查询确认原因。

如果参考规则有错，修改规则并重新计算。如果确认采用参考规则，填写本次输出的 `answers.template.json` 中的差异解释，用作下一次的 `--answers`。旧解释绑定本次数据、查询、规则和差异，变更后需重新确认。程序检查解释是否存在及摘要是否一致，解释本身仍由业务人员判断。

## 4. 怎样验收和复核

| 阶段 | 产物 | 可以复核的内容 |
| --- | --- | --- |
| 发现 | `manifest.json`、`profiles.json`、`field_mapping.json`、`join_rules.json`、`questions.json`、`answers.template.json` | 数据范围、摘要、空值、唯一性、关联证据、待确认口径 |
| 复算 | `answers.json`、`data_contract.json`、`validation.json`、`reference.json`、`reference.sql`、`reference_params.json` | 已选映射、筛选行数、孤儿记录校验、原值精确计算与统一表 SQL 的一致性 |
| 对账 | `legacy_result.json`、`diff.json`、`report.md`、`status.json` | 逐对象差异、状态、差异解释和下一步 |
| 生成 | `ontology.json`、`controls.json`、`evaluation_contract.json` | 业务对象、关系与指标，评分器正反例结果和正式验收条款 |

候选为按标识组织的 JSON 对象，标识保留前导零。每个对象必须提供完整字段和精确整数，不能用浮点数、布尔值或数字字符串替代。同一标识重复、漏项、多项、逐项数值不对，即使汇总一致也会失败。参考答案和对账结果仅供评估方使用。

| 状态 | 退出码 | 含义 |
| --- | ---: | --- |
| `READY` / `PASS` | 0 | 分别表示合同生成成功、候选结果符合合同 |
| `NEEDS_REVIEW` / `BLOCKED` | 2 | 分别表示待确认、数据违反前提。均无可执行评估合同 |
| `FAIL` | 2 | 候选结果明确违反合同 |
| `ERROR` | 1 | 输入文件、查询、可比较性或证据完整性发生错误。命令行参数错误由 argparse 单独处理 |

`check` 校验合同和随附证据摘要。可附加 `--expect-hash`，传入从独立可信位置记录的合同摘要。目录内自带的哈希用于检测变化，不能证明审查者身份。输出目录须为新目录，避免覆盖上一轮记录。

## 5. 适用范围

- 适合可放入内存的本地快照。默认全量读取选中表，未传 `--table` 时读取所有普通表或目录中的小写 `.csv` 文件。SQLite 使用只读事务。CSV 为 UTF-8 文本，读取值保留为字符串，多文件一致性由导出方确保。
- 旧 SQL 为单条 SQLite 只读查询，允许 CTE。输出必须含统一后的主键列，且每个标识最多一行。指标列和单位应与合同一致。拒绝写入、越界读取和多语句，限制查询步数及 10 万行结果。仅运行来源可信的 SQL，进程没有操作系统级隔离。
- 支持一张主表和多张直接关联的子表。当前不支持复合键、多跳连接、按有效期匹配、任意公式或混合单位的输出。输入字段名和表名不可含点号。数值输入用整数或精确十进制文本，SQLite REAL 和不能精确换算的数值会被拒绝。
- 原表路径与 SQL 路径共享已确认的业务定义。两者一致仍需独立样本检查定义是否合理。默认合同为 `data-eval.v1`。销售 FDE 冻结流程、过程 trace 和真实 Agent 尚未与数据合同打通。

<a id="strict-and-probe"></a>
## 6. 让旧 SQL 多做几道题

从仓库根目录执行。下面用一笔模拟订单和[同一条旧 SQL](../examples/data_grounding/retail/legacy.sql)。每次实验请使用新的输出目录。

```bash
D=examples/data_grounding/retail_single
S=examples/data_grounding/retail/legacy.sql
B=reports/one-order
python3 -m lean_eval data-contract build --csv-dir "$D" --legacy-sql "$S" \
  --answers "$D/answers.json" --out "$B"
python3 -m lean_eval data-contract check --bundle "$B" --candidate "$D/expected.json"
python3 -m lean_eval data-contract probe --bundle "$B" --csv-dir "$D" \
  --legacy-sql "$S" --out "$B-probe"
```

预期原快照 `MATCH`，手算答案 `PASS`，最后一步 `COUNTEREXAMPLE`，退出码 **2**。检查 `reports/one-order-probe/report.md` 和 `probe.json`。三次变体中，两次拆行保持净额 7,000 分不变，旧 SQL 分别得到 4,000 和 17,000 分。第三次移除允许缺失的退款，两边都得到 10,000 分。

`probe` 只读已确认的 CSV 输入和合同。它会校验快照、SQL 与随附证据，按需要用 `--expect-hash` 指定外部保存的摘要。实验在内存副本中按顺序拆分子表指标或移除允许缺失的子表分组。每次都重新检查数据条件、原表计算和 SQLite 计算。模拟变体不继承人工批准，也不会替换原始合同。它们符合程序可检查的条件，仍可能不符合未写进合同的业务限制。

| 结果 | 退出码 | 含义 |
| --- | ---: | --- |
| `BASELINE_DIFFERS` | 2 | 旧 SQL 在原始输入上已经不同，先查看原始差异 |
| `COUNTEREXAMPLE` | 2 | 至少一个符合已声明条件的变体使两边结果不同 |
| `NO_COUNTEREXAMPLE` | 0 | 有有效试验，本次范围内没发现差异，不证明 SQL 等价 |
| `INCONCLUSIVE` | 3 | 没有可比较的有效变体 |
| `ERROR` | 1 | 输入发生变化或实验执行失败 |

`--limit` 限制尝试次数，默认 12，范围 1 到 100。原始 CSV 以外的数据源暂不支持 `probe`。输出含业务标识和金额，请按原数据的权限保存。

## 7. 让 Lean 参加验收

在源码目录准备好 elan、Lean 和 Lake，版本由 [lean-toolchain](../formal/lean-toolchain) 指定。默认 Python 路径不依赖这些工具。

```bash
(cd formal && lake build)
D=examples/data_grounding/retail
B=reports/retail-strict
python3 -m lean_eval data-contract build --lean --csv-dir "$D" \
  --legacy-sql "$D/legacy.sql" --answers "$D/answers.json" --out "$B"
python3 -m lean_eval data-contract check --bundle "$B" --candidate "$D/expected.json"
python3 -m lean_eval data-contract check --bundle "$B" --candidate "$B/legacy_result.json"
```

预期 `READY → PASS → FAIL`，最后一步退出码 2。`build --lean` 或 `chat --lean` 创建 `data-eval.v2`。生成前检查参考值的加减公式、正确样本和漏行反例，将结果与 Lean 文件摘要写入 `lean_check.json` 并绑定到合同。以后执行 `check` 自动要求 Lean。原有 v1 合同也可以单次运行 `check --lean`，不会修改原合同。

格式无效的候选在 Python 入口直接拒绝。对整数行，Lean 独立解析 JSON，逐对象检查完整行、字段、数值及声明的派生关系。结果中的 `lean.executed` 和 `lean.accepted` 记录本次运行。工具缺失、模型文件摘要改变或 Python 与 Lean 判定冲突时停止验收。此时检查命令返回 `ERROR`，不会偷偷切回基础模式。

两边共享参考结果，仍会受错误口径影响。[Lean 定理](../formal/Lean4AgentEval/DataContract.lean)适用于解码后的整数表，未证明取样、字段映射、SQL 等价性、JSON 解析器、Agent 执行或身份真实性。
