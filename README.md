<img src="assets/cover-en.png" width="100%" alt="Lean-4-Agent-Eval · Same orders. ¥230 or ¥160?" />

<p align="center">
  <a href="README.zh.md">中文</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#quick-start">Demo</a> ·
  <a href="docs/journey/README.md">Build journal (中文)</a> ·
  <a href="#build-together"><strong>Build with me</strong></a>
</p>

**Lean-4-Agent-Eval** turns business rules into tests for AI agents. Give it the tables and the old SQL. It helps you agree on what counts, then checks each answer against the records.

> Your agent reports **¥230** in net sales. The company dashboard says **¥230** too. Would you pass it?

<details>
<summary><strong>Look inside order 0001 before you decide</strong></summary>

**Fail. The correct total is ¥160.** One order has two items (¥60 and ¥40) and two refunds (¥10 and ¥20). The [old query](examples/data_grounding/retail/legacy.sql) pairs each item with each refund, so it counts everything twice.

| Order 0001 | Sales | Refunds | Net |
| --- | ---: | ---: | ---: |
| Four joined rows | ¥200 | ¥60 | ¥140 |
| Sum each table first | ¥100 | ¥30 | ¥70 |

That one extra ¥70 explains the entire gap. [Check the other orders by hand.](examples/data_grounding/retail/README.md)

</details>

## How it works

1. **Ask the question that changes the answer.** Does a refund belong to the original order or the month it was paid out? The sample has no dates. The demo uses a recorded decision to count each refund against its original order.
2. **Recount from the records.** Python reads the raw files. SQLite checks the cleaned tables. Both use the agreed rule. If the old SQL disagrees, someone has to explain the gap or change the rule.
3. **Give the agent a test.** The resulting contract lists every required field and how to check it. Leave out an order, swap two values, or submit the old query’s answer and the checker shows where it failed.

**Where Lean fits.** Once rows and units line up, [Lean 4 proves](formal/TaskLib/Algebra/MetricTotals.lean) that summing each order’s net gives the same result as total sales minus total refunds. Double every row and that equation still holds. That’s why checking the input rows matters.

<a id="quick-start"></a>

## Run the demo

Python 3.10+ · Three synthetic CSV files · No API key or Lean installation required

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

This replay uses [recorded review decisions](examples/data_grounding/retail/answers.json). Expect `PASS` for the hand calculation and **`FAIL` for the old SQL** (exit 2). See `reports/retail-check/report.md`. Use a new output directory for each run.

<details>
<summary><strong>Prefer a conversation? Try the inventory example in Chinese.</strong></summary>

```bash
python3 -m lean_eval data-contract chat \
  --goal "核对每个商品的期末库存" \
  --csv-dir examples/data_grounding/inventory \
  --legacy-sql examples/data_grounding/inventory/legacy.sql \
  --out reports/inventory-chat
```

Reply `每箱12件` (12 pieces per box). Review the proposed rule and enter `确认口径` (confirm). The result is 57 pieces. [Conversation guide in Chinese](docs/15-fde-intake.md).

</details>

**Research limits.** Offline dialogue covers two example schemas. The sales demo now checks each row of its PowerPoint table. Chart rendering and real agent performance remain open questions. [What can still slip through](docs/experiment-log.md#boundaries).

<a id="build-together"></a>

## Build with me

What if the total is right and two orders are wrong? [Swap the values of orders 0002 and 0004](examples/data_grounding/retail/expected.json) in a copy of the answer. The total stays ¥160. The checker catches both.

I’m looking for long-term collaborators who like finding ways an agent can fool a test. [Share a fictional example](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/new?title=A+result+that+looks+right+but+fails%3A+) with a plausible wrong answer and the rule that catches it. Let’s build a test set together.

[Data contracts](docs/14-data-contract.md) · [Sales to PPT](docs/experiment-log.md#sales-to-ppt) · [Benchmarks & results](docs/experiment-log.md) · [Tests](tests) · [CI](https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml)

---

More experiments by [7SAO](https://github.com/2sao7sao) · [EvolveMemory](https://github.com/2sao7sao/EvolveMemory) · [EvolveKB](https://github.com/2sao7sao/EvolveKB)
