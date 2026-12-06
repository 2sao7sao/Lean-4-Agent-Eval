# Changelog

All notable changes to `Lean-4-Agent-Eval` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions prior to `1.0.0` track milestone prototypes (`0.1` = M0 architecture & Lean verdict core, `0.2` = M1 intake-to-contract, `0.3` = M2 offline dataset & dual-oracle verification).

## [Unreleased]

### Planned (M3 — [Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1))

- Connect runner/tool-boundary trace capture and verify trace completeness and provenance.
- Parse and render actual `.pptx` deliverables alongside full `analysis.json` narrative/citation schemas.
- Run a real agent against a versioned CSV-to-report contract slice while separating deliverable defects, process violations, and grader error.

## [0.3.0] - 2026-12-05

First packaged release consolidating the M0–M2 offline prototype (`55da0cd`), MIT relicensing (`38d3d95`), CI + secret scanning (`de04809`), unified 7SAO Tongtong brand assets, bilingual READMEs, project governance files, and the static documentation site.

### Added

- **7SAO brand kit (`assets/`):** Confirmed Tongtong `point` pose (`assets/brand/penguin.png`), self-contained `1600 × 600` SVG/PNG hero banners (`assets/readme-banner.svg`, `assets/readme-banner.png`), and provenance rules (`assets/brand/README.md`).
- **Bilingual entrypoints:** English `README.md` and Chinese `README.zh.md` with unified stack framing, verified quick-start commands, architecture flow, dated evidence at commit `38d3d95`, roadmap linked to Issue #1, and explicit verification boundaries.
- **Static documentation site (`docs/index.html`) and Pages workflow (`.github/workflows/pages.yml`):** Single-page overview covering the contract model, verification boundary, milestones, and reproducible CLI commands, ready to publish from `docs/` once GitHub Pages is enabled.
- **Source-checkout package metadata (`pyproject.toml`):** PEP 621 metadata (`version = "0.3.0"`) and optional `lean4-intake` / `lean4-evalset` console scripts alongside `requirements-dev.txt`.
- **Contributor and governance docs:** `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `.github/ISSUE_TEMPLATE/{bug_report.yml,feature_request.yml,config.yml}`, `.github/pull_request_template.md`, and `docs/releases/v0.3.0.md`.

### Historical Milestones Included in `0.3.0`

- **2026-11-19 (`38d3d95`):** Relicensed repository under MIT (`LICENSE`).
- **2026-11-18 (`780f9e9` → `de04809`):** Added GitHub Actions CI running the 70-test Python `unittest` suite and `scripts/check_formal.py` (pinned `leanprover/lean4:v4.35.0` build, 11-theorem axiom audit, 4 negative controls), plus `.gitleaks.toml` history scanning for provider credentials including DeepSeek key patterns.
- **2026-11-16 (`55da0cd`, M2):** Implemented `SalesCaseBuilder`, `dataset_bundle`, `sales_reference` (Decimal/Fraction), `sales_reference_sql` (independent positional CSV + SQLite integer recomputation), `sales_graders`, and `scripts/evalset.py` (`55` scenarios across `19/18/18` splits, `60` grader controls, `27` new tests → `70` total).
- **2026-11-16 (`0b1d1e0`, M1):** Implemented deterministic `SalesSpecCompiler`, multi-turn clarification, provenance tracking, hash-bound requirements confirmation, invalidation on correction, and `scripts/intake.py` (`43` tests).
- **2026-11-16 (`b6c8d60` → `dc47678`, M0):** Defined `EvaluationContract`, `CheckReceipt`, and `sales-analysis` JSON Schemas, baseline `examples/sales-to-ppt/` fixture, `scripts/check_project.py`, and the Lean 4 mandatory verdict aggregation model (`formal/Lean4AgentEval/Verdict.lean`, 11 named theorems).

### Prototype Boundaries

- Lean proofs cover mandatory verdict aggregation (`Verdict.lean`) only; they do **not** prove natural-language parsing, Python implementation equivalence, CSV/PPT parsing, trace completeness, or agent capability.
- Real agent execution, actual `.pptx` file parsing/rendering, and runtime tool-boundary trace capture remain unimplemented (`agent_execution: NOT_PERFORMED`, `actual_ppt_validation: NOT_IMPLEMENTED`, `full_contract_verdict: NOT_ASSESSED`).
