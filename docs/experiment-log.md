# Lean-4-Agent-Eval · Experiments and technical notes

[Back to the project](../README.md) · [简体中文](experiment-log.zh.md)

Results refer to the revisions and environments listed below. Run commands from the repository root.

<a id="delivery"></a>
## From a customer decision to a runnable handoff

2026-12-14 · [Pilot](../benchmarks/fde_pilot.py) · [Benchmark skill](../.agents/skills/fde-benchmark/SKILL.md) · [Walkthrough (中文)](18-fde-delivery.zh.md)

Python 3.12.6 and Lean 4.35.0. Run `python3 -m benchmarks.fde_pilot --out reports/pilot`. Synthetic customer replies drove the actual dialogue engine, Lean checks and subprocess runs. Missing refund attribution paused for clarification. A request for yesterday's figures without a date column was unsupported. Neither produced a contract.

| Trial | Decision on development cases | Legacy correct | Delivered correct | Duplicate key | Fresh result |
| --- | --- | ---: | ---: | --- | ---: |
| Order net sales | Aggregate by entity | 1/6 | 6/6 | Rejected, no file | ¥160 |
| 12 pieces per box | Keep SQL | 5/5 | 5/5 | Rejected, no file | 57 pieces |
| 24 pieces per box | Rebuild with confirmed conversion | 1/5 | 5/5 | Rejected, no file | 93 pieces |

Each valid batch requires exact rows. The separate rejection control brings the required receipt counts to 7, 6 and 6. Only development failures can trigger a single rebuild. The [Lean release predicate](../formal/Lean4AgentEval/Delivery.lean) checks complete, ordered receipts bound to the test plan and executable. Evidence collection remains a runtime responsibility. These related synthetic cases do not establish live business impact or generalization.

After the retail build, a separate AI tester received headers and the business rule, sealed a [hand-calculated batch](../examples/fde_benchmark/retail-transfer/manifest.json) and ran the frozen program once. All 18 integer amounts on six paid orders agreed, one cancelled order was excluded, and net sales were ¥364.04. That single batch is now a public regression case. The pilot reruns it with Lean. There was no OS-level isolation or production deployment.

An independent skill trial produced a [six-case reminder draft](../examples/fde_benchmark/reminder/card.json) from headers alone. No real assistant ran. The design checker caught missing references but accepted a semantically inverted target. A fresh replay of the three upstream slices matched the panel. FDE-Bench 040 also accepted an extra ID at quality 1 in a separate probe. Local checks now exercise extra keys and swapped rows with identical totals.

<a id="next-batch"></a>
## Can yesterday’s answer survive a new batch?

2026-12-13 · [Product direction (中文)](journey/05-the-next-batch.md) · [Synthetic refunds](../examples/data_grounding/retail/refunds.csv) · [Regression test](../tests/test_data_contract.py)

Only the ¥5 refund R3 on order 0004 changed from pending to successful. The previous review triggered `NEEDS_REVIEW` before computation. After simulated snapshot review, the old query returned ¥225 and the independent calculation returned ¥155. Order 0001 still accounted for the entire ¥70 gap. Following simulated review of that difference, the new contract rejected yesterday’s ¥160 breakdown and accepted today's hand-calculated ¥155 breakdown. The business rules stayed fixed.

```bash
python3 -m unittest tests.test_data_contract.DataContractTest.test_settled_refund_requires_fresh_evidence
```

This exercises the Python and SQLite review path. The test supplies both decisions and the candidate values. Building an agent and running a daily job remain open. Separately, `make verify` passed 197 tests, the sales Lean proof and its axiom audit.

<a id="iteration"></a>
## What changed between releases?

2026-12-13 · [Reproduce](../benchmarks/README.md) · [Source pins](../benchmarks/sources.json) · [Observations](../benchmarks/panel.json) · [Local targets](../benchmarks/controls.json)

**Native scoring.** Python 3.12.6, NumPy 1.26.4 and pandas 2.3.2. A fresh download of ten hash-checked inputs and a cache-only replay produced identical aggregates. No model, browser or ServiceNow session ran.

| Source | Slice | Observed | Still open |
| --- | --- | --- | --- |
| [FDE-Bench](https://github.com/baidubce/FM-Agent/tree/main/FDE-Bench) | Case 040 file evaluator | Reference and reversed CSV valid, both quality 1.0. Missing row, duplicate and blank group invalid. | Customer simulation, clarification targets, independent delivery |
| [FDE-Gym](https://github.com/deeplethe/fde-gym) | [Campus booking](https://huggingface.co/datasets/DeepLethe/FDE-Gym-examples), seeded state | 9 goals already met, 43 not reached, 30 withheld. Unchanged KPI −21, matching the published baseline. | Deployed app, dialogue and KPI lift |
| [WorkArena](https://github.com/ServiceNow/WorkArena) | Knowledge search validation method, five message forms per configuration | All 1,000 accepted each of the canonical, affirmative and negated forms. Empty and user-only messages returned zero and remained nonterminal. | Browser actions, captured trace and instance state |

**Verdict replay.** We collapsed uniform outcomes and added receipt interventions for 20 local controls. Swapping only the Python verdict core from [bb562c8](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/bb562c8) to the current revision changed matches from 5/7 to 7/7, 5/6 to 6/6 and 6/7 to 6/7 respectively. Three improvements exercise two known fixes. The [Lean theorem](../formal/Lean4AgentEval/VerdictV2.lean) covers stale contract identity within its formal model. These controls cannot measure agent performance or generalization.

**Open trade-off.** Trusting a positive reward accepts the negation. Exact matching sends it to review and also abstains on a correct full sentence. Both policies score 6/7. The comparison flags the lost case even at equal totals. Local `make verify` passed 196 tests and the sales theorem audit. The end-to-end sales demo passed separately.

**Next experiment.** Fix independently captured outputs and labels to compare evaluators. Freeze the grader to compare agents in a separate series. Group clarification, trace, delivery and outcome by development and held-out task. [Trend tests](../tests/test_benchmarks.py) use synthetic histories. The tool checks submitted records and fingerprints. Actual agent trajectories and real budget adherence remain unverified.

<a id="business-coverage"></a>
## Business coverage and public benchmarks

| Evaluation layer | Scenario or candidate benchmark | Status |
| --- | --- | --- |
| Multi-table alignment and extraction | Net sales, inbound inventory, and team ticket time | Runnable retail and inventory CSV examples plus a synthetic SQLite regression for support tickets. |
| Discovering related tables | [LakeBench](https://github.com/BIT-DataLab/LakeBench) | Researched; a labelled subset remains to be selected. |
| Database queries and business context | [BIRD](https://bird-bench.github.io/) / [LiveSQLBench](https://livesqlbench.ai/) | Researched; local SQLite subsets are initial candidates. |
| Complex SQL workflows | [Spider 2.0](https://spider2-sql.github.io/) | Researched; task versions and environments remain to be pinned. |
| Multi-step business analysis | [DABstep](https://huggingface.co/datasets/adyen/DABstep) | Researched; independently verifiable tasks remain to be selected. |

The public datasets in this table remain untested. Table discovery, query correctness, business semantics and useful delivery require separate evidence. See the [experiment matrix and integration rules](13-data-grounded-evaluation.md#7-多业务验证与公开-benchmark).

<a id="sales-to-ppt"></a>
## Sales analysis → PPT delivery

The current fixture compares January and February sales by region or product. It exercises exact integer amounts, zero-base growth, group conservation, and a real PPTX file.

| Stage | Input → output |
| --- | --- |
| Describe the task | [Confirmed request](../examples/fde/sales/request.confirmed.json) + [CSV](../examples/fde/sales/data/sales.csv) → ontology IR. |
| Build the checks | [Sales specification](../examples/fde/sales/spec.dsl) → Lean model, Python/SQL references, manifest. |
| Review the specification | Fidelity gates G1–G9 → report, demo review confirmation, frozen contract. |
| Execute | [Local sales adapter](../examples/fde/sales/agent/sales_agent.py) → `analysis.json`, `report.pptx`, trace, hashes. |
| Inspect | Numeric checks + PPTX text extraction → receipts and runtime verdict, with model proof reported separately. |

For the full sales demo, install Lean **4.35.0** with [the toolchain instructions](06-lean-toolchain.md), make `lean` available on `PATH`, and install the adapter's PPTX dependency in the active virtual environment:

```bash
python -m pip install -e '.[pptx]'
lean --version

bash scripts/run_fde_spec_demo.sh
bash scripts/run_fde_m3_demo.sh
```

Outputs go to `formalized/fde_sales_demo/` and `formalized/fde_sales_demo-m3/`. The spec script resets its demo output directory and regenerates `docs/12-fde-spec-implementation.html`; use it in a disposable checkout if preserving earlier runs. The M3 script reuses a frozen demo contract when one already exists.

The supplied adapter is a **deterministic Python program**. It records its own trace and simulates approval and delivery. It sends no report externally. PPTX extraction reads text, numbers and native tables. Rendered appearance remains unchecked.

<details>
<summary><strong>Optional: model-generated FDE proposals</strong></summary>

The DeepSeek adapter can propose schema changes and propositions. Configure `DEEPSEEK_API_KEY` or a private key file, and choose a model available to your account through `DEEPSEEK_MODEL`:

```bash
python scripts/leval.py llm-propose \
  --task-id sales_snapshot \
  --proposition 'Zero-base growth must be undefined; group deltas must reconcile.' \
  --model "$DEEPSEEK_MODEL" \
  --out formalized/fde_llm/proposal.json
```

This is an optional network call. The 2026-12-11 review did not call a provider or verify current model availability. `run_llm_fde_demo.sh` demonstrates proposal intake with a prewritten fail→pass response sequence; it does not prove that a proposed change repaired the evaluated system.

</details>

<a id="current-evidence"></a>
## Current evidence

### 2026-12-13 · Counterexamples, verdicts and evidence checks

Starting from [bb562c8](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/bb562c8), we tested the changes in a fresh copy of tracked files and a new Python 3.12 virtual environment with `.[pptx]`. With Lean 4.35.0, `make verify` passed **186 tests with no skips** and checked 11 named sales theorems. The end-to-end demo produced a PPTX and passed six checks. The standalone Python/SQL run had zero mismatches across 100,000 generated inputs. No model API was called.

| Experiment | Observation | Scope |
| --- | --- | --- |
| [Verdict parity](../tests/test_verdict_parity.py) | 1,365 lists and 132 receipt cases. Python disagreed with Lean on 32 stale negative receipts before the fix. All 1,497 now agree. | Bounded comparison of a four-state decision policy. |
| [Strict contracts](../tests/test_contract_lean.py) | The opt-in v2 checker rejects a shared reference with 100 − 30 recorded as 69. Missing tools or changed checker files block grading. | Keyed integer rows and declared addition or subtraction rules. Business choices still require review. |
| [CSV probes](../tests/test_contract_probe.py) | One order initially matched at ¥70. Splitting either child row produced ¥40 or ¥170 in the old SQL. A third variant agreed. | A concrete counterexample to relying on one snapshot. |
| [Sales delivery](../tests/test_fde_m3.py) | Changing the contract, inputs, trace, bundle or artifacts blocks positive receipts. A custom axiom compiled but failed promotion. | Detects the tested evidence drift and axiom dependencies. |

To reproduce the counterexample from a checkout, use a fresh output directory. Add `--lean` to `build` for mandatory Lean rechecking. The last command should exit 2 with `COUNTEREXAMPLE`.

```bash
D=examples/data_grounding/retail_single
S=examples/data_grounding/retail/legacy.sql
B=reports/one-order
python3 -m lean_eval data-contract build --csv-dir "$D" --legacy-sql "$S" --answers "$D/answers.json" --out "$B"
python3 -m lean_eval data-contract check --bundle "$B" --candidate "$D/expected.json"
python3 -m lean_eval data-contract probe --bundle "$B" --csv-dir "$D" --legacy-sql "$S" --out "$B-probe"
```

Read `probe.json` for the exact edits. The search runs on in-memory copies and leaves the reviewed contract intact. `NO_COUNTEREXAMPLE` means only that all comparable variants in this bounded search matched. It cannot establish SQL equivalence.

### 2026-12-13 · A missing row in a sales report

All **169 tests passed locally with no skips** on Python 3.12.6 and Lean 4.35.0. No model API was called. The [build journal in Chinese](journey/02-the-missing-region.md) describes a valid delivery and six faulty ones. The [12 focused tests](../tests/test_fde_m3.py) use minimal slide XML to check group coverage, slide rows and receipts. These checks overlap and do not provide a detection rate for real agents.

- [Input-derived groups](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/43fc9ea) expose missing, extra and incorrect rows. Unimplemented checks return `unknown`. Lean proves in `Sales.totals_do_not_determine_coverage` that adding a fresh zero group leaves all three totals unchanged. An independent `#print axioms` query for this theorem reported `[propext]`.
- [Slide checks](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/9745229) support the example's native `key / cur / prev / delta / growth` tables, integer minor units and fraction strings. A zero base requires explicit `null` in JSON and a blank cell or `Undefined` on the slide. R5 returns `unknown` when the other checks pass but the table header is unrecognized.

### 2026-12-12 · Baseline before the fixes

Local regression ran on **2026-12-12** with Python 3.12.6 and Lean 4.35.0. The earlier FDE audit refers to [`956ee9f`](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/956ee9f). No model API was called.

| Check | Observed result | What it establishes |
| --- | --- | --- |
| `python -m unittest discover -s tests -t . -v` | **157 tests passed**, no skips | 13 additions cover dialogue, withdrawing a decision, resuming reviews, mock model proposals and independent checks of two Lean theorems. |
| Conversational contracts | Retail net CNY 160, wrong CNY 230 rejected. Closing inventory 57 pieces, including items with no receipts. | Both simulations match manual answers. A mocked model response on SQLite tickets retains teams with zero minutes. |
| Legacy structured-requirement fixture | `VALID`; good accepted, bad rejected; mutation kill rate `1.0` | Behavior on the supplied specification fixtures. |
| Sales adapter and runtime verifier | Process exit `0`; actual analysis/PPTX collected; baseline verdict `pass` | The normal local file-delivery path runs. |
| Standalone Python↔SQL differential check | **100,000 cases**, zero mismatches | Agreement within the deterministic random generator; separate from Fidelity G8's random-test wiring issue. |
| `leval proof check` on the sales domain | Compile succeeds; **10 named theorems** reported | Domain source compiles under this toolchain; the current promotion gate still lacks dependency axiom auditing. |
| Additional adversarial review | Incomplete groups, stale artifact hashes, mismatched bundle identity, weakened same-name rules, and custom-axiom proof probes expose false accepts | Existing green tests do not establish trustworthy acceptance of arbitrary submissions. |

The earlier M2 implementation (`55` scenarios / `60` grader controls) is preserved in git history. Its Python package and CLI were replaced by the current source tree, so those counts are not the current runner's benchmark results.

<a id="boundaries"></a>
## Boundaries

- **Formal model vs. runtime:** Lean checks statements in a defined model. It does not establish that natural-language intent, CSV/PPTX extraction, Python execution, or an adapter-written trace faithfully represents reality.
- **Proof scope.** [`fde/proof.py`](../lean_eval/fde/proof.py) imports the compiled domain in a fresh process and checks transitive axiom dependencies against `propext`, `Quot.sound` and `Classical.choice`. The local toolchain and environment remain trusted. The statement itself requires review.
- **Evidence provenance.** [`verify_run.py`](../lean_eval/fde/verify_run.py) rechecks digests. Runs without a recorded contract need to be rerun and yield `unknown`. Digests cannot authenticate a submitter or detect a coordinated replacement of all local records. [`contract.py`](../lean_eval/fde/contract.py) can still miss changes in meaning under identical rule names.
- **Execution and presentation have limits.** The runner uses a temporary directory, a timeout and resource limits without OS-level filesystem or network confinement. Other slides can contradict a correctly matched table. Chart correctness, language and rendering remain unchecked.
- **Learning and generalization:** two-round correction demos use scripted responses. Random Python↔SQL differential checks test implementation agreement within their generator, not agent success rates, business representativeness, or statistical confidence over real tasks.

<a id="next-steps"></a>
## Next steps

| Priority | Next acceptance target |
| --- | --- |
| **1 · Independently test the checker** | Compare total-only checks, a model judge and contract checks on independently labeled correct and faulty submissions. Revisit weakened rules that keep the same name. |
| **2 · Extend data contracts** | Add entity-based sampling, composite keys, and period attribution while preserving reconciliation and review. |
| **3 · Evaluate intake on new schemas** | Run real model proposals on held-out schemas. Track missed questions, unnecessary questions, wrong assumptions and acceptance after review. |
| **4 · Validate across domains and actual agents** | Pin public benchmark subsets, add inventory/subscription/support scenarios, independently collect tool traces, and check real deliverables and PPT rendering. |
| **5 · Iterate against fixed standards** | Apply real changes and rerun; separate data, semantic, agent, and evaluator failures, and measure improvement on held-out tasks. |

<a id="documentation"></a>
## Documentation

| Resource | Purpose |
| --- | --- |
| [Data-grounded architecture (Chinese)](13-data-grounded-evaluation.md) | Multi-table access, alignment and validation, business ontology, formal boundaries, and cross-domain experiments. |
| [Interactive intake (Chinese)](15-fde-intake.md) | Review proposals in Chinese, reconcile differences and inspect how each rule is verified. |
| [Data contract guide (Chinese)](14-data-contract.md) · [Retail](../examples/data_grounding/retail) · [Inventory](../examples/data_grounding/inventory) | Generate a decision template, review differences, and check keyed JSON results. |
| [Formalization pipeline](08-formalization-pipeline.md) | Structured requirements, executable checks, counterexamples and certificates. |
| [FDE design](11-ai-fde-lean-agent.md) | Task modeling, formalization and iteration design; distinguish plans from implemented paths. |
| [Implementation walkthrough](12-fde-spec-implementation.html) | Generated HTML explanation; evidence reflects the run that generated it. |
| [Sales fixtures](../examples/fde/sales) | Confirmed request, specification, cases, reference data and local adapter. |
| [TaskLib](../formal/TaskLib/README.md) · [Sales domain](../formal/Lean4AgentEval/Domain/Sales.lean) | Reusable definitions and concrete model theorems. |
| [Python implementation](../lean_eval) · [Tests](../tests) · [CI](../.github/workflows/ci.yml) | Entry points, regression coverage and automated checks. |
