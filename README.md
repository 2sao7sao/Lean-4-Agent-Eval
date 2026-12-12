<!-- Original 7SAO / Tongtong artwork restored from commit 8896e83. -->
<img src="assets/readme-banner.png" alt="Lean-4-Agent-Eval — Turn acceptance into a checkable contract" width="100%" />

<p align="center">
  Layer 03 of the <a href="https://github.com/2sao7sao">7SAO</a> self-evolving agent stack ·
  <a href="https://github.com/2sao7sao/EvolveMemory">EvolveMemory</a> (person) ·
  <a href="https://github.com/2sao7sao/EvolveKB">EvolveKB</a> (knowledge) ·
  <strong>Lean-4-Agent-Eval</strong> (verification)
</p>

# Lean-4-Agent-Eval

**Ground agent evaluation in business requirements and real data: acceptance contracts, test cases, and inspectable evidence.**

<p align="center">
  <a href="README.zh.md">简体中文</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">Pipeline</a> ·
  <a href="#business-coverage">Domains & benchmarks</a> ·
  <a href="#sales-to-ppt">Sales → PPT</a> ·
  <a href="#current-evidence">Evidence</a> ·
  <a href="#next-steps">Next steps</a> ·
  <a href="#documentation">Docs</a>
</p>

<p align="center">
  <a href="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml"><img src="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI workflow status" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.10%2B-E8B78D" alt="Python 3.10+" /></a>
  <a href="formal/Lean4AgentEval/Domain/Sales.lean"><img src="https://img.shields.io/badge/Lean-4.35.0-E8B78D" alt="Lean 4.35.0 checked locally" /></a>
  <a href="#boundaries"><img src="https://img.shields.io/badge/Stage-research_prototype-E8B78D" alt="Research prototype" /></a>
</p>

## Why Lean-4-Agent-Eval

An agent can produce a convincing answer while using the wrong data, counting records twice, or missing the task. Reliable evaluation starts with data meaning and existing business rules, then defines what counts as success.

The goal is a short conversation that produces **requirements → data access and sampling → multi-table alignment and validation → grounded business ontology → acceptance contracts and cases → execution evidence → verdict and iteration**. An ontology describes business objects, relationships, and rules. Lean checks the formal properties that can be precisely modeled.

Multi-table analysis is the first validation path. Procurement, SaaS operations, customer support, coding, and writing are also in scope; sales slides and storyboards are individual examples. See the [data-grounded architecture proposal (Chinese)](docs/13-data-grounded-evaluation.md).

| Capability | Current implementation |
| --- | --- |
| Build data and evaluation contracts | Multiple CSV or SQLite tables and existing SQL → proposed mappings and joins → clarification → two reference calculations and a diff → executable checks per entity. See the [guide in Chinese](docs/14-data-contract.md). |
| Define what to evaluate | Structured requirements and an ontology IR: a machine-readable description of the task, data, actions, and policies. General conversational intake is still a target. |
| Check the specification | Lint, positive/negative examples, mutations, clarification records, and review confirmation. The sales compiler emits fixed-domain Lean/Python/SQL models. |
| Run and inspect a delivery | A local command adapter writes `analysis.json`, an actual `report.pptx`, and a trace; the verifier recomputes numbers and extracts slide text. |
| Reuse formal properties | TaskLib supplies provenance, guarded state transitions, and conservation definitions; the sales domain contains 10 named theorems. |
| Propose corrections | A bounded state machine routes failures and records candidate changes. Replay and optional DeepSeek adapters can supply proposals; the bundled two-round demos use scripted evaluation responses. |

**Research prototype:** the normal delivery path runs, but adversarial review found false-accept cases in the current verifier and proof-promotion path. See [boundaries](#boundaries) before using a PASS or T3 label as an acceptance decision.

<a id="quick-start"></a>
## Quick start

Use Python 3.10+ to build a contract from three synthetic tables and legacy SQL, then check a result for every order. This example uses the supplied simulation decisions and only the standard library.

```bash
git clone https://github.com/2sao7sao/Lean-4-Agent-Eval.git
cd Lean-4-Agent-Eval
python3 -m venv .venv
source .venv/bin/activate

python -m lean_eval data-contract build \
  --csv-dir examples/data_grounding/retail \
  --legacy-sql examples/data_grounding/retail/legacy.sql \
  --answers examples/data_grounding/retail/answers.json \
  --out reports/retail-ready

python -m lean_eval data-contract check \
  --bundle reports/retail-ready \
  --candidate examples/data_grounding/retail/expected.json
```

Open `reports/retail-ready/report.md`. Two lines and two refunds on order `0001` create four rows in the legacy join. Its **CNY 230** total differs from the recomputed **CNY 160**. The fixture explains this difference, so the contract is `READY` while the comparison remains `DIFFERENT`. The hand-calculated candidate passes. Checking `reports/retail-ready/legacy_result.json` instead returns `FAIL`.

**For new data**, omit `--answers` on the first run and choose a fresh output directory. Expect `NEEDS_REVIEW` (exit 2), proposed mappings and joins, questions, and an answer template. Review the business rules and rerun. Unexplained differences pause contract generation. See the [guide in Chinese](docs/14-data-contract.md) and the [inventory example](examples/data_grounding/inventory).

<details>
<summary><strong>Existing component: structured requirements and offline trace checks</strong></summary>

The older storyboard fixture remains a check of the generic rule machinery; it does not define the project's business scope.

```bash
python -m lean_eval doctor
python -m lean_eval formalize \
  --requirements examples/requirements/storyboard/requirement.json \
  --config examples/configs/business.json \
  --mode static --out reports/quickstart-spec
python -m lean_eval run \
  --tasks reports/quickstart-spec/task.jsonl \
  --traces reports/quickstart-spec/traces \
  --config reports/quickstart-spec/config.json \
  --mode static --out reports/quickstart-run
```

Inspect `spec_report.md` and `dashboard.html`. This fixture has 9 clauses, one good trace, and one bad trace. `static` does not check a Lean kernel proof.

</details>

<a id="how-it-works"></a>
## How it works

```mermaid
flowchart TD
  A["Business goal + sources + existing extraction logic"] --> B["Sampling / snapshot + table profiles"]
  B --> C["Clarify meaning, units, grain, and relationships"]
  C --> D["Canonical views + data checks + existing-SQL reconciliation"]
  D --> E["Grounded business ontology"]
  E --> F["Acceptance contract + cases + independent references"]
  F --> G["Agent execution + trace + deliverables"]
  G --> H["Process / outcome checks + separate formal evidence"]
  H --> I["Per-criterion verdicts + fixed-standard iteration"]
```

**The data-contract path runs from selected tables through per-entity result checks.** It reads full snapshots and supports one parent, direct children, and integer metrics. Rules suggest fields and reviewers supply decisions in JSON. The separate sales FDE compiler still uses a single-table template. Multi-table contracts have no integration with that compiler, real agent traces, or Lean proofs yet.

Other workflows include generic task/trace evaluation and structured formalization via `python -m lean_eval`, and sales-specific specification review, execution, and proof attachment via `python scripts/leval.py`.

The sales compiler is a domain template, not a general compiler for arbitrary specification expressions. Model output is a proposal, and a correction must be applied and checked again before it can establish an improvement.

<a id="business-coverage"></a>
## Business coverage and public benchmarks

| Evaluation layer | Scenario or candidate benchmark | Status |
| --- | --- | --- |
| Multi-table alignment and extraction | Net sales, inbound inventory, and team ticket time | Runnable retail and inventory CSV examples plus a synthetic SQLite regression for support tickets. |
| Discovering related tables | [LakeBench](https://github.com/BIT-DataLab/LakeBench) | Researched; a labelled subset remains to be selected. |
| Database queries and business context | [BIRD](https://bird-bench.github.io/) / [LiveSQLBench](https://livesqlbench.ai/) | Researched; local SQLite subsets are initial candidates. |
| Complex SQL workflows | [Spider 2.0](https://spider2-sql.github.io/) | Researched; task versions and environments remain to be pinned. |
| Multi-step business analysis | [DABstep](https://huggingface.co/datasets/adyen/DABstep) | Researched; independently verifiable tasks remain to be selected. |

These public benchmarks have **not been run** in this project. Table discovery, query correctness, business semantics, and useful delivery require separate evidence. Report synthetic controls, public tasks, and real business samples separately. See the [experiment matrix and integration rules](docs/13-data-grounded-evaluation.md#7-多业务验证与公开-benchmark).

<a id="sales-to-ppt"></a>
## Sales analysis → PPT delivery

The current fixture compares January and February sales by region or product. It exercises exact integer amounts, zero-base growth, group conservation, and a real PPTX file.

| Stage | Input → output |
| --- | --- |
| Describe the task | [Confirmed request](examples/fde/sales/request.confirmed.json) + [CSV](examples/fde/sales/data/sales.csv) → ontology IR. |
| Build the checks | [Sales specification](examples/fde/sales/spec.dsl) → Lean model, Python/SQL references, manifest. |
| Review the specification | Fidelity gates G1–G9 → report, demo review confirmation, frozen contract. |
| Execute | [Local sales adapter](examples/fde/sales/agent/sales_agent.py) → `analysis.json`, `report.pptx`, trace, hashes. |
| Inspect | Numeric checks + PPTX text extraction → receipts and runtime verdict, with model proof reported separately. |

For the full sales demo, install Lean **4.35.0** with [the toolchain instructions](docs/06-lean-toolchain.md), make `lean` available on `PATH`, and install the adapter's PPTX dependency in the active virtual environment:

```bash
python -m pip install python-pptx
lean --version

bash scripts/run_fde_spec_demo.sh
bash scripts/run_fde_m3_demo.sh
```

Outputs go to `formalized/fde_sales_demo/` and `formalized/fde_sales_demo-m3/`. The spec script resets its demo output directory and regenerates `docs/12-fde-spec-implementation.html`; use it in a disposable checkout if preserving earlier runs. The M3 script reuses a frozen demo contract when one already exists.

The supplied adapter is a **deterministic Python program**, not an autonomous LLM agent. Its trace and approval/send events are adapter-authored; the demo does not independently observe or authorize a real external send. PPTX extraction checks text and numbers, not rendered appearance.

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

Local regression ran on **2026-12-12** with Python 3.12.6 and Lean 4.35.0. The earlier FDE audit refers to [`956ee9f`](https://github.com/2sao7sao/Lean-4-Agent-Eval/commit/956ee9f). No model API was called.

| Check | Observed result | What it establishes |
| --- | --- | --- |
| `python -m unittest discover -s tests -t . -v` | **144 tests passed**, no skips | Includes 12 new contract tests, the earlier three-table experiment, and existing FDE / Lean regressions. |
| Data and evaluation contracts | Retail net CNY 160, wrong CNY 230 rejected. Closing inventory 57 pieces, including items with no receipts. | Both simulations match independent manual answers. A separate SQLite ticket test retains teams with zero minutes. |
| Legacy structured-requirement fixture | `VALID`; good accepted, bad rejected; mutation kill rate `1.0` | Behavior on the supplied specification fixtures. |
| Sales adapter and runtime verifier | Process exit `0`; actual analysis/PPTX collected; baseline verdict `pass` | The normal local file-delivery path runs. |
| Standalone Python↔SQL differential check | **100,000 cases**, zero mismatches | Agreement within the deterministic random generator; separate from Fidelity G8's random-test wiring issue. |
| `leval proof check` on the sales domain | Compile succeeds; **10 named theorems** reported | Domain source compiles under this toolchain; the current promotion gate still lacks dependency axiom auditing. |
| Additional adversarial review | Incomplete groups, stale artifact hashes, mismatched bundle identity, weakened same-name rules, and custom-axiom proof probes expose false accepts | Existing green tests do not establish trustworthy acceptance of arbitrary submissions. |

The earlier M2 implementation (`55` scenarios / `60` grader controls) is preserved in git history. Its Python package and CLI were replaced by the current source tree, so those counts are not the current runner's benchmark results.

<a id="boundaries"></a>
## Boundaries

- **Formal model vs. runtime:** Lean checks statements in a defined model. It does not establish that natural-language intent, CSV/PPTX extraction, Python execution, or an adapter-written trace faithfully represents reality.
- **Proof promotion needs hardening:** the generic Lean task backend audits axioms, but [`fde/proof.py`](lean_eval/fde/proof.py) currently promotes on compilation and keyword checks. Imported dependencies and custom axioms need independent auditing before trusting its T3 label.
- **Runtime acceptance needs negative controls:** [`verify_run.py`](lean_eval/fde/verify_run.py) needs complete-group validation and end-to-end contract/input/bundle/artifact binding. [`contract.py`](lean_eval/fde/contract.py) compares rule names rather than their meaning.
- **Execution and presentation:** the runner uses a temporary directory, timeout and resource limits, without OS-level filesystem/network confinement. PPTX checks currently match extracted numbers; page semantics, chart correctness, language and rendering remain incomplete.
- **Learning and generalization:** two-round correction demos use scripted responses. Random Python↔SQL differential checks test implementation agreement within their generator, not agent success rates, business representativeness, or statistical confidence over real tasks.

<a id="next-steps"></a>
## Next steps

| Priority | Next acceptance target |
| --- | --- |
| **1 · Make the checker trustworthy** | Reject missing groups, stale evidence, unknown checks and mismatched contracts; audit theorem dependencies; reject unsupported specification changes. Keep each discovered false accept as a regression. |
| **2 · Extend data contracts** | Add entity-based sampling, composite keys, and period attribution while preserving reconciliation and review. |
| **3 · Generate criteria through conversation** | Use requirements, data dictionaries, and existing SQL to ask material clarification questions; generate checks, independent references, and counterexamples once semantics are confirmed. |
| **4 · Validate across domains and actual agents** | Pin public benchmark subsets, add inventory/subscription/support scenarios, independently collect tool traces, and check real deliverables and PPT rendering. |
| **5 · Iterate against fixed standards** | Apply real changes and rerun; separate data, semantic, agent, and evaluator failures, and measure improvement on held-out tasks. |

<a id="documentation"></a>
## Documentation

| Resource | Purpose |
| --- | --- |
| [Data-grounded architecture (Chinese)](docs/13-data-grounded-evaluation.md) | Multi-table access, alignment and validation, business ontology, formal boundaries, and cross-domain experiments. |
| [Data contract guide (Chinese)](docs/14-data-contract.md) · [Retail](examples/data_grounding/retail) · [Inventory](examples/data_grounding/inventory) | Generate a decision template, review differences, and check keyed JSON results. |
| [Formalization pipeline](docs/08-formalization-pipeline.md) | Structured requirements, executable checks, counterexamples and certificates. |
| [FDE design](docs/11-ai-fde-lean-agent.md) | Task modeling, formalization and iteration design; distinguish plans from implemented paths. |
| [Implementation walkthrough](docs/12-fde-spec-implementation.html) | Generated HTML explanation; evidence reflects the run that generated it. |
| [Sales fixtures](examples/fde/sales) | Confirmed request, specification, cases, reference data and local adapter. |
| [TaskLib](formal/TaskLib/README.md) · [Sales domain](formal/Lean4AgentEval/Domain/Sales.lean) | Reusable definitions and concrete model theorems. |
| [Python implementation](lean_eval) · [Tests](tests) · [CI](.github/workflows/ci.yml) | Entry points, regression coverage and automated checks. |

## The 7SAO stack

**[EvolveMemory](https://github.com/2sao7sao/EvolveMemory)** maintains evolving context about people. **[EvolveKB](https://github.com/2sao7sao/EvolveKB)** turns knowledge into usable, reviewable procedures. **Lean-4-Agent-Eval** checks whether a task met its acceptance contract.

These are separate prototypes. The shared visual identity describes the portfolio; it does not claim an already-integrated system.
