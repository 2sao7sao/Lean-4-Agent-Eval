# Contributing to Lean-4-Agent-Eval

`Lean-4-Agent-Eval` turns ambiguous task requests into reviewable evaluation contracts, independently recomputed evaluation datasets, and formally checked mandatory verdict aggregation. Contributions should strengthen verification rigor, reproducibility, or M3 runtime integration without inflating what the prototype proves.

## Project Layers and Where to Contribute

| Layer | Location | What contributors improve |
| --- | --- | --- |
| Intake & Spec Compiler (M1) | `src/lean4_agent_eval/intake.py`, `sales_spec.py`, `contract_builder.py` | Deterministic clarification rules, conflict detection, provenance tracking, review-hash invalidation. |
| Contract & Receipt Schemas | `schemas/*.schema.json`, `src/lean4_agent_eval/contracts.py` | Static schema rules, mandatory-check coverage, freeze gates. |
| Dataset & Dual Oracles (M2) | `src/lean4_agent_eval/sales_cases.py`, `sales_reference.py`, `sales_reference_sql.py`, `sales_graders.py`, `dataset_bundle.py` | Scenario mutations, independent reference recomputation, adversarial grader counterexamples, bundle integrity. |
| Formal Verdict Core | `formal/Lean4AgentEval/Verdict.lean`, `formal/AxiomAudit.lean`, `scripts/check_formal.py` | Mandatory verdict combinators, Lean 4 theorems, axiom footprint audits, negative controls. |
| Real Runner & File Checks (M3) | `src/lean4_agent_eval/ports.py`, [Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1) | Tool-boundary trace capture, real `.pptx` parsing/rendering, end-to-end runner adapters. |

## Good Scoped Contributions

- **M3 runner & file checks ([Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)):** Implement a minimal local runner adapter, `.pptx` slide inspector, or tool-event trace validator behind `ports.py` with positive and negative controls.
- **Adversarial grader counterexamples:** Add synthetic candidate submissions that test subtle rounding, missing-dimension, or unit-mismatch failure modes in `sales_graders.py` and `tests/test_dataset.py`.
- **Intake ambiguity regressions:** Add tricky phrasing or conflicting metric turns in `tests/test_intake.py` to ensure uncertain inputs trigger `needs_clarification` rather than silent guessing.
- **Documentation & translations:** Keep `README.md`, `README.zh.md`, `docs/index.html`, and `docs/*.md` aligned with verified CLI outputs.

## Local Setup

Requires Python 3.11+.

```bash
git clone https://github.com/2sao7sao/Lean-4-Agent-Eval.git
cd Lean-4-Agent-Eval
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements-dev.txt
```

Optional editable install (exposes `lean4-intake` and `lean4-evalset` in `.venv/bin`):

```bash
.venv/bin/python -m pip install -e .
```

> Keep working from a source checkout: `contracts.py` and `dataset_bundle.py` resolve `schemas/` and source-file SHA-256 fingerprints relative to the repository root.

## Required Quality Checks

Run all Python checks before opening a pull request:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
.venv/bin/python scripts/intake.py demo
.venv/bin/python scripts/evalset.py build \
  --contract .artifacts/m1-demo/contract.json \
  --input examples/sales-to-ppt/input/sales.csv \
  --out .artifacts/m2-check
.venv/bin/python scripts/evalset.py verify \
  --bundle .artifacts/m2-check \
  --contract .artifacts/m1-demo/contract.json
.venv/bin/python scripts/check_project.py
```

If you have `elan`/`lake` installed with the toolchain pinned in [`formal/lean-toolchain`](formal/lean-toolchain) (`leanprover/lean4:v4.35.0`), also run:

```bash
python3 scripts/check_formal.py
```

GitHub Actions runs both the Python test suite and `scripts/check_formal.py` (plus `.gitleaks.toml` secret scanning) on every pull request.

## Honesty and Evidence Discipline

1. **Never invent numbers.** Every test, scenario, control, or theorem count in docs must come from running the command at a stated commit or date.
2. **Keep negative controls.** Any new checker or formal rule must include a counterexample or negative control showing that invalid candidates are rejected (for example, an always-`PASS` grader or `sorryAx` proof must fail verification).
3. **Separate verification tiers.** Keep Lean formal proofs, deterministic Python recomputation, runtime policy checks, and empirical/model-judge scores distinct; never merge them into a single "formal confidence score".
4. **Preserve `UNKNOWN` and `ERROR`.** Missing evidence must not silently count as `PASS`, and evaluator crashes must stay `ERROR` rather than being misattributed to the agent under test.
5. **Keep data synthetic.** Follow [SECURITY.md](SECURITY.md): never commit API keys, real business CSVs, private conversation logs, or `.artifacts/` outputs.

## Pull Request Checklist

- [ ] Focused scope with conventional commit prefix (`feat:`, `fix:`, `docs:`, `ci:`, `chore:`).
- [ ] Positive and negative regression tests added or updated under `tests/` (or `formal/`).
- [ ] `unittest`, `scripts/check_project.py`, and dataset `build`/`verify` pass locally.
- [ ] Relative Markdown links resolve cleanly.
- [ ] Boundaries ("what this does not prove") remain accurate whenever capabilities change.
