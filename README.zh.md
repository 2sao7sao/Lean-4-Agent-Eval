<img src="assets/cover-zh.png" width="100%" alt="Lean-4-Agent-Eval · 同一批订单，是 230 元还是 160 元？" />

<p align="center">
  <a href="README.md">English</a> ·
  <a href="#how-it-works">怎么做</a> ·
  <a href="#quick-start">亲手试试</a> ·
  <a href="docs/journey/README.md">项目手记</a> ·
  <a href="#build-together"><strong>一起长期共建</strong></a>
</p>

**“我只有几张表，能帮我做个每天核对销售净额的 Agent 吗？”**

这是 **Lean-4-Agent-Eval** 想接下的工作。我们的目标是做一名自动化的现场交付工程师（AI FDE）。你带来业务问题，它负责问清规则、构建 Agent、检查交付、修复问题，再把能持续运行的 Agent 交给你。[为什么我们要看第二天的结果？](docs/journey/05-the-next-batch.md)

**今天可以带走一个会算账的程序。** 给定业务口径和几张 CSV，系统先考旧 SQL。答对了就保留，有错就按确认过的规则重建一次。Lean 复核明细和交付回执，通过后生成独立运行的 `solve.py`。[查看完整交付实验](#delivery) · [一起读三个基准](docs/17-benchmark-walkthrough.zh.md) · [用 Skill 出题](.agents/skills/fde-benchmark/SKILL.md)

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

**如果老报表碰巧算对了呢？** 100 元商品退了 30 元，旧 SQL 算出 70 元。把商品拆成两行，它改口说 40 元。换成拆退款，它又说 170 元。[亲手给旧 SQL 换几道题](docs/14-data-contract.md#strict-and-probe)。

**Lean 参与哪一步？** 在 `data-contract build` 或 `chat` 后加 `--lean`，[Lean 检查器](formal/Lean4AgentEval/DataContract.lean)会核对完整的整数明细和约定的加减公式。合同生成后，验收时自动要求再次运行 Lean。哪些记录该算、退款归哪个月，仍需人来确认。

<a id="delivery"></a>

## 把下一批数据交给它

同一张入库表，客户说每箱 12 件时，旧查询算出 57 件。客户改说每箱 24 件，旧查询仍算 57 件。要证明系统真的听懂了，得把新程序拿出来再跑一次。

| 模拟需求 | 开发集后的动作 | 旧查询答对批次 | 交付程序答对批次 | 重新运行结果 |
| --- | --- | ---: | ---: | ---: |
| 按订单扣除成功退款 | 分别汇总商品和退款 | 1/6 | 6/6 | 160 元 |
| 每箱 12 件 | 保留原 SQL | 5/5 | 5/5 | 57 件 |
| 每箱 24 件 | 按新口径重建 | 1/5 | 5/5 | 93 件 |

在源码根目录使用 Python 3.10+ 和[固定版本的 Lean](formal/lean-toolchain)。不用模型密钥。

```bash
python3 -m benchmarks.fde_pilot --out reports/pilot
python3 -I reports/pilot/retail/run/solution/solve.py \
  --csv-dir examples/data_grounding/retail --out reports/today.json
```

以上是两种业务里的合成批次。每项另测一次重复主键，必须拒绝且不留结果文件。题目来自相同样本，不能当成独立盲测。重复运行请用新目录。[查看口径、失败条件和适用范围](docs/18-fde-delivery.zh.md)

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

**怎么知道验收器有没有进步？** 在 WorkArena 的一项知识库检查里，“答案是 X”和“答案不是 X”都拿了满分。我们把它和 FDE-Bench、FDE-Gym 的样例一起留下来，[每次改版都用同一套题复查](docs/experiment-log.zh.md#iteration)。

**目前的边界。** 三个外部基准只做了局部离线回放。离线对话支持两种样例表结构，销售转 PPT 样例能逐行核对表格。图表渲染和真实 Agent 的表现还有待验证。[查看实验和已知问题](docs/experiment-log.zh.md#boundaries)。

<details>
<summary><strong>从哪个入口开始？怎么完整验证项目？</strong></summary>

| 想做什么 | 从这里开始 |
| --- | --- |
| 把业务需求变成可执行的验收规则 | 主线是 `data-contract chat / build / check`。用 `probe` 为 CSV 上的旧 SQL 找反例。 |
| 复核 PPT 和过程记录 | [销售文件演示](docs/experiment-log.zh.md#sales-to-ppt)使用独立的冻结合同和本地适配器。 |
| 使用早期实验工具 | `init / run / formalize / roadmap` 仍可单独运行。 |

完整测试需要 elan 和[指定的 Lean 工具链](formal/lean-toolchain)。在仓库根目录的 Python 虚拟环境中执行。

```bash
python3 -m pip install -e '.[pptx]'
make verify
```

项目采用 [MIT 许可](LICENSE)。当前为开发版，命令行与安装包共用[版本来源](lean_eval/__init__.py)。合同格式、历史版本标签和包版本分别管理。

</details>

**项目手记** · [改一个数字，程序会跟着变吗？](docs/journey/06-one-box.md) · [今天算对了，明天谁来算？](docs/journey/05-the-next-batch.md)

<a id="build-together"></a>

## 一起把它做下去

总额对了，明细却是错的，能发现吗？复制[手算答案](examples/data_grounding/retail/expected.json)，把订单 0002 和 0004 的金额互换。总额还是 160 元，检查器会同时指出两笔错误。

我想找愿意长期一起给 Agent 出难题的人。[带来一个虚构的例子](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/new?title=A+result+that+looks+right+but+fails%3A+)，写下一个看起来很对的错误答案，以及能识破它的规则。我们一起把这些例子做成评估集。

[数据合同](docs/14-data-contract.md) · [销售分析到 PPT](docs/experiment-log.zh.md#sales-to-ppt) · [基准与结果](docs/experiment-log.zh.md) · [测试](tests) · [CI](https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml)

---

[7SAO](https://github.com/2sao7sao) 的另外两个独立实验 · [EvolveMemory](https://github.com/2sao7sao/EvolveMemory) · [EvolveKB](https://github.com/2sao7sao/EvolveKB)
