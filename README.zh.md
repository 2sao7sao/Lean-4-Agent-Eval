<img src="assets/cover-zh.png" width="100%" alt="Lean-4-Agent-Eval · 同一批订单，是 230 元还是 160 元？" />

<p align="center">
  <a href="README.md">English</a> ·
  <a href="#how-it-works">怎么做</a> ·
  <a href="#quick-start">亲手试试</a> ·
  <a href="docs/journey/README.md">项目手记</a> ·
  <a href="#build-together"><strong>一起长期共建</strong></a>
</p>

**Lean-4-Agent-Eval** 把业务要求变成可以执行的 Agent 验收测试。给它几张表和旧 SQL，一起说清楚怎么算，再回到原始记录，逐笔检查答案。

> AI 算出的销售净额是 **230 元**，公司的老报表也是 **230 元**。你会让它通过吗？

<details>
<summary><strong>先点开订单 0001，再做决定</strong></summary>

**不能通过。整批订单的正确净额是 160 元。** 这一单有两件商品，分别是 60 元和 40 元。又有两笔退款，分别是 10 元和 20 元。[老报表的 SQL](examples/data_grounding/retail/legacy.sql) 把每件商品和每笔退款各配了一次，结果都算了两遍。

| 订单 0001 | 商品金额 | 退款 | 净额 |
| --- | ---: | ---: | ---: |
| 直接拼成四行 | 200 元 | 60 元 | 140 元 |
| 各自加总再关联 | 100 元 | 30 元 | 70 元 |

整份报表多出来的 70 元，全在这一单里。[其他订单也可以手算核对。](examples/data_grounding/retail/README.md)

</details>

<a id="how-it-works"></a>

## 它怎么判断对错？

1. **先问会改变答案的问题。** 退款算回原订单，还是记在退款发生月？样例没有日期，演示用事先确认的原订单口径。
2. **从原始记录重新算。** Python 读取原表，SQLite 核对统一后的表。两边用同一套业务口径。旧 SQL 算出的结果有差异时，系统会停下来等人解释或修正规则。
3. **把规则变成考题。** 生成的评估合同写清楚交付需要哪些字段、每个值怎么核对。少一单、两笔金额填反，或直接交出老报表的结果，检查器都能指出哪里有错。

**Lean 能证明哪一部分？** 对象和单位都对齐后，[Lean 4 可以证明](formal/TaskLib/Algebra/MetricTotals.lean)，逐单净额相加等于总销售额减总退款。想象一下，把每一行都复制一遍，这个等式仍然成立。这也解释了为什么还得检查原始数据。

<a id="quick-start"></a>

## 亲手试试

Python 3.10+ · 三张模拟 CSV 表 · 无需 API 密钥，也无需安装 Lean

```bash
git clone https://github.com/2sao7sao/Lean-4-Agent-Eval.git
cd Lean-4-Agent-Eval
D=examples/data_grounding/retail
B=reports/retail-check

python3 -m lean_eval data-contract build \
  --csv-dir "$D" --legacy-sql "$D/legacy.sql" \
  --answers "$D/answers.json" --out "$B"

python3 -m lean_eval data-contract check --bundle "$B" \
  --candidate "$D/expected.json"
python3 -m lean_eval data-contract check --bundle "$B" \
  --candidate "$B/legacy_result.json"
```

这里使用[事先记录的模拟审查结果](examples/data_grounding/retail/answers.json)。手算答案应当 `PASS`，**老报表的结果应当 `FAIL`**（退出码 2）。打开 `reports/retail-check/report.md` 查看差异。再次运行时请换一个输出目录。

<details>
<summary><strong>想自己回答问题？试试库存对话。</strong></summary>

```bash
python3 -m lean_eval data-contract chat \
  --goal "核对每个商品的期末库存" \
  --csv-dir examples/data_grounding/inventory \
  --legacy-sql examples/data_grounding/inventory/legacy.sql \
  --out reports/inventory-chat
```

回答 `每箱12件`。核对业务规则后输入 `确认口径`，期末库存为 57 件。[查看完整对话指南](docs/15-fde-intake.md)。

</details>

**目前的边界。** 离线对话支持两种样例表结构。销售转 PPT 样例已能逐行核对表格。公开基准、图表渲染和真实 Agent 的表现还有待验证。[查看实验和已知问题](docs/experiment-log.zh.md#boundaries)。

**项目手记** · [删掉北区，报告居然通过了。你能用十秒钟发现问题吗？](docs/journey/02-the-missing-region.md)

<a id="build-together"></a>

## 一起把它做下去

总额对了，明细却是错的，能发现吗？复制[手算答案](examples/data_grounding/retail/expected.json)，把订单 0002 和 0004 的金额互换。总额还是 160 元，检查器会同时指出两笔错误。

我想找愿意长期一起给 Agent 出难题的人。[带来一个虚构的例子](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/new?title=A+result+that+looks+right+but+fails%3A+)，写下一个看起来很对的错误答案，以及能识破它的规则。我们一起把这些例子做成评估集。

[数据合同](docs/14-data-contract.md) · [销售分析到 PPT](docs/experiment-log.zh.md#sales-to-ppt) · [基准与结果](docs/experiment-log.zh.md) · [测试](tests) · [CI](https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml)

---

[7SAO](https://github.com/2sao7sao) 的另外两个独立实验 · [EvolveMemory](https://github.com/2sao7sao/EvolveMemory) · [EvolveKB](https://github.com/2sao7sao/EvolveKB)
