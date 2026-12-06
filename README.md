<img src="assets/readme-banner.png" alt="Lean-4-Agent-Eval — Turn acceptance into a checkable contract" width="100%" />

<p align="center">
  Layer 03 of the 7SAO self-evolving agent stack ·
  <a href="https://github.com/2sao7sao/EvolveMemory">EvolveMemory</a> (person) ·
  <a href="https://github.com/2sao7sao/EvolveKB">EvolveKB</a> (knowledge) ·
  <strong>Lean-4-Agent-Eval</strong> (verification)
</p>

# Lean-4-Agent-Eval

**Turn short task requests into reviewable evaluation contracts, independently recomputed evaluation datasets, and Lean-checked mandatory verdict aggregation.**

<p align="center">
  <a href="./README.zh.md">简体中文</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#current-evidence">Evidence</a> ·
  <a href="#status-and-roadmap">Roadmap</a> ·
  <a href="#boundaries">Boundaries</a> ·
  <a href="#documentation">Docs</a>
</p>

<p align="center">
  <a href="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml"><img src="https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI workflow status" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-E8B78D" alt="MIT license" /></a>
  <a href="./pyproject.toml"><img src="https://img.shields.io/badge/python-3.11%2B-E8B78D" alt="Python 3.11+" /></a>
  <a href="./CHANGELOG.md"><img src="https://img.shields.io/badge/version-0.3.0_(M2_offline)-E8B78D" alt="Version 0.3.0 — M2 offline prototype" /></a>
  <a href="./formal/lean-toolchain"><img src="https://img.shields.io/badge/Lean_4-verdict_model-E8B78D" alt="Lean 4 verdict model" /></a>
</p>

## Why Lean-4-Agent-Eval

Finishing a tool call or producing a fluent summary does not prove an agent satisfied the user's goal. Reliable evaluation first turns ambiguous requirements into explicit, hash-bound acceptance criteria, then checks process evidence and deliverables against independent oracles without letting `UNKNOWN` or missing checks pass silently.

`Lean-4-Agent-Eval` is organized around six stages: **requirement decomposition → acceptance contract compilation → dataset construction → execution evidence capture → layered verification → regression iteration**.

| Capability | Current scope (`v0.3.0`, M0–M2 offline prototype) |
| --- | --- |
| Clarify ambiguous requests | Extracts explicit parameters for the monthly sales-snapshot-to-PPT workflow; asks targeted questions when fields are missing, uncertain, conflicting, or out of scope. |
| Compile acceptance criteria | Dynamically generates 6 requirements, 8 mandatory checks, and 5 evidence classes from metric, period, currency/unit, grouping dimensions, slide count, language, and external-send policy. |
| Review & hash-bound confirmation | Tracks per-field turn provenance (`T001`…); binds confirmation to a canonical `SHA-256` review digest; invalidates prior confirmation whenever requirements are corrected. |
| Validate contract integrity | Rejects empty mandatory check sets, duplicate IDs, dangling references, uncovered mandatory requirements, and premature execution freeze. |
| Build stratified datasets | Generates **55** deterministic CSV scenarios (`12` normal, `13` boundary, `30` anomaly) partitioned `19 / 18 / 18` across development, calibration, and holdout without cross-split source leakage. |
| Recompute references twice | Primary Python oracle (`Decimal` + `Fraction`) is independently verified by a separate positional CSV parser + `SQLite` integer aggregator (`sales_reference_sql.py`), including row-level audit trails. |
| Stress-test graders | Replays **60** synthetic grader controls (`12 PASS`, `39 FAIL`, `6 UNKNOWN`, `3 ERROR`) covering 1-cent errors, wrong units/groupings, fabricated zero-base growth, keyword stuffing, missing evidence, and simulated extractor faults. |
| Prove verdict combinators | Lean 4 (`formal/Lean4AgentEval/Verdict.lean`, **11 named theorems**) proves non-empty mandatory pass semantics, `FAIL` dominance, and missing-receipt blocking, audited against custom axioms and `sorryAx`. |

This repository is a **local domain-rule prototype** that requires no LLM API key. M0–M2 run offline today; real agent execution, actual `.pptx` parsing/rendering, and runtime tool-boundary trace capture are tracked in M3 ([Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)).

<a id="quick-start"></a>
## Quick start

Requires Python 3.11+. The walkthrough replays synthetic intake turns and builds an offline evaluation bundle locally.

```bash
git clone https://github.com/2sao7sao/Lean-4-Agent-Eval.git
cd Lean-4-Agent-Eval
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt

# 1. Replay M1 intake -> clarification -> review -> synthetic confirmation
.venv/bin/python scripts/intake.py demo

# 2. Build M2 evaluation dataset (55 scenarios + 60 grader controls)
.venv/bin/python scripts/evalset.py build \
  --contract .artifacts/m1-demo/contract.json \
  --input examples/sales-to-ppt/input/sales.csv \
  --out .artifacts/m2-demo

# 3. Independently verify references and controls in a fresh process
.venv/bin/python scripts/evalset.py verify \
  --bundle .artifacts/m2-demo \
  --contract .artifacts/m1-demo/contract.json
```

Expected M1 summary (`scripts/intake.py demo`):

```text
needs_clarification → needs_clarification → ready_for_review → requirements_confirmed
user_turns: 3 · requirements: 6 · acceptance_checks: 8
contract_status: draft · execution_ready: false
```

Expected M2 summary (`scripts/evalset.py build` and `verify`):

- `status: "PASS_FOR_M2_DATASET_AND_CONTROLS"`
- `reference_checks: 55` (`development: 19`, `calibration: 18`, `holdout: 18`; `normal: 12`, `boundary: 13`, `anomaly: 30`; `completed: 24`, `needs_clarification: 31`)
- `control_count: 60` (`PASS: 12`, `FAIL: 39`, `UNKNOWN: 6`, `ERROR: 3` — `FAIL` means intentionally defective control candidates were caught and rejected)

Inspect `.artifacts/m1-demo/` (`contract.json`, `review.md`, `session.json`) and `.artifacts/m2-demo/` (`bundle.json`, `verification.json`, `agent/`, `evaluator/`). Hand only a single `agent/<split>/<case-id>/` directory to an agent under test; `evaluator/` holds private reference answers, row-level audits, and grader controls. Target directories are write-once; pass a fresh `--out` path on re-runs (or run `.venv/bin/python scripts/evalset.py demo --out .artifacts/another-demo`).

To start an interactive Chinese/English intake session:

```bash
.venv/bin/python scripts/intake.py chat \
  --request '帮我分析销售数据，做一份五页中文PPT给经营负责人，说明变化贡献。' \
  --session .artifacts/my-intake/session.json \
  --out .artifacts/my-intake/export
```

<a id="how-it-works"></a>
## How it works

```mermaid
flowchart TD
  A["Ambiguous user request"] --> B["M1: Explicit field extraction & conflict/missing clarification"]
  B --> C["Reviewable draft contract + provenance + SHA-256 review digest"]
  C --> D["Hash-bound requirements confirmation (status stays draft)"]
  D --> E["M2: Stratified case builder (55 CSV scenarios · 19/18/18 splits)"]
  E --> F["Dual-oracle check (Decimal/Fraction vs positional CSV + SQLite) + 60 grader controls"]
  F -. "M3 next (#1)" .-> G["Runner boundary: real agent trace + analysis.json + rendered PPTX"]
  G -. "Mandatory receipt map" .-> H["Lean 4 Verdict Core: PASS / FAIL / UNKNOWN / ERROR"]
```

While mandatory parameters remain missing or contradictory, `contract` stays `null`—the compiler asks rather than silently picking one interpretation. **Requirements confirmation does not freeze execution:** generated contracts remain `status: "draft"` (`execution_ready: false`) until M3 business checkers, reviewer authentication, and runtime boundaries are connected.

<a id="current-evidence"></a>
## Current evidence

Re-verified on **2026-12-05** against baseline commit `38d3d95` on Python 3.11.7 (building on the dated [M1 validation](docs/m1-validation.md) and [M2 validation](docs/m2-validation.md) records from 2026-11-16):

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
.venv/bin/python scripts/check_project.py
```

| Verification slice | Command / source | Observed result (`38d3d95`) | What it establishes |
| --- | --- | --- | --- |
| Python regression suite | `python -m unittest discover -s tests -p 'test_*.py' -v` | **70 / 70 passed** | Contract boundaries, clarification state machine, confirmation invalidation, exact decimal math, split isolation, oracle tamper detection, and grader counterexamples. |
| Repository asset check | `python scripts/check_project.py` | `PASS_FOR_REPOSITORY_ASSETS` | JSON Schemas, hand-authored baseline fixture (`examples/sales-to-ppt/`), 10-row oracle (`2200.00` → `1800.00` CNY, `-400.00` CNY, exact `-2/11` / `-18.18%`), M1 replay, and relative Markdown links. |
| M1 intake replay | `python scripts/intake.py demo` | `PASS_FOR_M1_DEMO` (`6` reqs, `8` checks) | 3 synthetic turns compile into a hash-bound `draft` contract without claiming execution readiness. |
| M2 offline bundle & SQLite oracle | `python scripts/evalset.py build` + `verify` | **55 / 55** references + **60 / 60** controls | Independent SQLite recomputation matches primary Decimal/Fraction results and row audits; all 60 synthetic grader controls hit expected verdicts. |
| Lean 4 verdict model (`v4.35.0`) | `python3 scripts/check_formal.py` (CI on `main`) | **11 named theorems** + **4 negative controls** | Not re-run locally without `lake`; verified in GitHub Actions on `38d3d95` ([CI run #44452136053](https://github.com/2sao7sao/Lean-4-Agent-Eval/actions/runs/44452136053), 2026-11-19). |

<a id="status-and-roadmap"></a>
## Status and roadmap

Current package version: `0.3.0` (first packaged draft release, covering M0–M2 offline).

| Milestone / area | State | Next acceptance step |
| --- | --- | --- |
| **M0** — Product architecture, JSON Schemas & Lean verdict core | **Done** | Keep contract/receipt schemas, baseline fixture recomputation, and the 11-theorem Lean axiom audit green in CI. |
| **M1** — Deterministic intake to evaluation contract | **Done** (sales-to-PPT rules) | Add real user phrasing calibration samples while keeping uncertain or unsupported terms in `needs_clarification`. |
| **M2** — Offline dataset builder & dual-oracle verification | **Done** (`55` cases, `60` controls) | Enforce OS/container-level holdout isolation once an execution runner is attached. |
| **M3** — Real files, PPTX rendering & runner traces | **Next** ([Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)) | Connect a runner/tool boundary, capture verifiable traces, inspect real `analysis.json` and rendered `.pptx` slides, and run a real agent end to end. |
| **M4** — Calibrated judges & budgeted regression loops | **Planned** | Calibrate rubric judges against human labels, track `pass@k` vs repeat consistency, and block metric gains achieved by relaxing contracts. |
| **Docs & release packaging** | **Ready (`v0.3.0`)** | Enable GitHub Pages (`docs/` workflow) after merging to `main` and publish `v0.3.0`. |

See [docs/roadmap.md](docs/roadmap.md) for milestone completion gates.

<a id="boundaries"></a>
## Boundaries (what this does not prove)

- **Lean 4 scope:** The 11 theorems in [`formal/Lean4AgentEval/Verdict.lean`](formal/Lean4AgentEval/Verdict.lean) prove properties of mandatory verdict aggregation (`combine`, `aggregate`, `evaluateRequired`) only. They do **not** prove natural-language understanding, Python-to-Lean implementation equivalence, CSV/PPT parsing correctness, trace authenticity, or agent reliability.
- **No real agent or PPTX execution yet:** All current M1/M2 runs report `agent_execution: NOT_PERFORMED`, `actual_ppt_validation: NOT_IMPLEMENTED`, and `full_contract_verdict: NOT_ASSESSED`. Presentation grader controls operate on synthetic extracted projection fields, not rendered `.pptx` files.
- **Rule-based intake & integrity hashes:** `SalesSpecCompiler` covers the documented monthly sales-snapshot-to-PPT template without an LLM; out-of-template nuances must still be checked against the original request during review. `SHA-256` review and bundle digests catch accidental drift, not unauthenticated identity spoofing or coordinated tampering.
- **Synthetic splits:** The `19 / 18 / 18` development/calibration/holdout partitions verify source-group isolation and byte deduplication on synthetic tables; they are not access-isolated production holdouts or statistical benchmarks over real user traffic.

Full trust-boundary breakdown: [docs/verification-boundary.md](docs/verification-boundary.md).

<a id="documentation"></a>
## Documentation

Detailed design and validation documents in `docs/` are written in Chinese; `README.md`, `docs/index.html`, `CHANGELOG.md`, `CONTRIBUTING.md`, and `docs/releases/v0.3.0.md` provide full English reference coverage.

| Document / directory | Purpose |
| --- | --- |
| [Static overview (`docs/index.html`)](docs/index.html) | Single-page English overview of the contract model, verification boundary, milestones, and CLI commands (GitHub Pages source). |
| [Intake & contract API (`docs/intake.md`)](docs/intake.md) | Supported fields, session state machine, CLI subcommands, and Python API (`SalesSpecCompiler`). |
| [Dataset & dual-oracle verification (`docs/evaluation-dataset.md`)](docs/evaluation-dataset.md) | Input rules, `55`-case strata, `agent/` vs `evaluator/` layout, Decimal vs SQLite recomputation, and `60` grader controls. |
| [System architecture (`docs/architecture.md`)](docs/architecture.md) | Module ports (`ports.py`), object lifecycle, content hashing rules, and trace/end-to-end separation. |
| [Contract semantics (`docs/evaluation-contract.md`)](docs/evaluation-contract.md) · [`schemas/`](schemas) | Contract fields, freeze conditions, check methods, and four-valued verdict aggregation (`PASS` / `FAIL` / `UNKNOWN` / `ERROR`). |
| [Verification boundary (`docs/verification-boundary.md`)](docs/verification-boundary.md) | What Lean 4, M1 rules, and M2 dual oracles prove—and what remains outside proof scope. |
| [M1 validation (`docs/m1-validation.md`)](docs/m1-validation.md) · [M2 validation (`docs/m2-validation.md`)](docs/m2-validation.md) | Dated (`2026-11-16`) local verification records, negative controls, and reproduction steps. |
| [Sales-to-PPT example (`examples/sales-to-ppt/README.md`)](examples/sales-to-ppt/README.md) | 10-row synthetic CSV, hand-computed oracle values, draft rubric, and baseline case plan. |
| [Release notes (`docs/releases/v0.3.0.md`)](docs/releases/v0.3.0.md) · [`CHANGELOG.md`](CHANGELOG.md) | `v0.3.0` scope, historical commit timeline, and prototype boundaries. |
| [`src/lean4_agent_eval/`](src/lean4_agent_eval) · [`tests/`](tests) · [`formal/`](formal) | Python implementation, `70`-test `unittest` suite, and Lean 4 verdict model + axiom audit. |

## Contributing, stack, and license

Read [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, required checks, and scoped M3 tasks ([Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)). Follow [SECURITY.md](SECURITY.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md): keep all committed fixtures synthetic and never commit credentials, customer files, or `.artifacts/` outputs.

Sibling repositories in the **7SAO self-evolving agent stack** (independent prototypes today; shared trace and closed-loop integration planned in later stages):

- **Layer 01 — [EvolveMemory](https://github.com/2sao7sao/EvolveMemory):** Governed long-term user memory with write policies, use gates, correction, and audit trails.
- **Layer 02 — [EvolveKB](https://github.com/2sao7sao/EvolveKB):** Execution-first knowledge runtime turning documents into grounded claims, `SKILL.md` playbooks, and reviewed updates.
- **Layer 03 — Lean-4-Agent-Eval (this repo):** Acceptance contracts, dual-oracle datasets, and Lean-checked verdict aggregation.

Licensed under the [MIT License](LICENSE).
