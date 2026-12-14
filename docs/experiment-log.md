# Lean-4-Agent-Eval · Experiments and technical notes

[Back to the project](../README.md) · [简体中文](experiment-log.zh.md)

Results refer to the revisions and environments listed below. Run commands from the repository root.

<a id="business-coverage"></a>
## Business coverage and public benchmarks

| Evaluation layer | Scenario or candidate benchmark | Status |
| --- | --- | --- |
| Multi-table alignment and extraction | Net sales, inbound inventory, and team ticket time | Runnable retail and inventory CSV examples plus a synthetic SQLite regression for support tickets. |
| Discovering related tables | [LakeBench](https://github.com/BIT-DataLab/LakeBench) | Researched; a labelled subset remains to be selected. |
| Database queries and business context | [BIRD](https://bird-bench.github.io/) / [LiveSQLBench](https://livesqlbench.ai/) | Researched; local SQLite subsets are initial candidates. |
| Complex SQL workflows | [Spider 2.0](https://spider2-sql.github.io/) | Researched; task versions and environments remain to be pinned. |
| Multi-step business analysis | [DABstep](https://huggingface.co/datasets/adyen/DABstep) | Researched; independently verifiable tasks remain to be selected. |

These public benchmarks have **not been run** in this project. Table discovery, query correctness, business semantics, and useful delivery require separate evidence. Report synthetic controls, public tasks, and real business samples separately. See the [experiment matrix and integration rules](13-data-grounded-evaluation.md#7-多业务验证与公开-benchmark).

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
python -m pip install python-pptx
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
- **Proof promotion needs hardening:** the generic Lean task backend audits axioms, but [`fde/proof.py`](../lean_eval/fde/proof.py) currently promotes on compilation and keyword checks. Imported dependencies and custom axioms need independent auditing before trusting its T3 label.
- **Evidence binding remains incomplete.** [`verify_run.py`](../lean_eval/fde/verify_run.py) still needs to establish that the contract, input, bundle and artifacts belong to the same run. [`contract.py`](../lean_eval/fde/contract.py) only compares rule names and can miss changes to their meaning.
- **Execution and presentation have limits.** The runner uses a temporary directory, a timeout and resource limits without OS-level filesystem or network confinement. Other slides can contradict a correctly matched table. Chart correctness, language and rendering remain unchecked.
- **Learning and generalization:** two-round correction demos use scripted responses. Random Python↔SQL differential checks test implementation agreement within their generator, not agent success rates, business representativeness, or statistical confidence over real tasks.

<a id="next-steps"></a>
## Next steps

| Priority | Next acceptance target |
| --- | --- |
| **1 · Make the checker trustworthy** | Reject stale evidence, mismatched contracts and unsupported specification changes. Audit theorem dependencies. Keep each discovered false accept as a regression. |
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
