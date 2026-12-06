# Security Policy

`Lean-4-Agent-Eval` builds checkable evaluation contracts, offline evaluation datasets, and formal verdict aggregation models. It is a local research prototype and is **not** a hardened multi-tenant execution sandbox.

## Do Not Commit

- API keys, tokens, cookies, or provider credentials (including DeepSeek-style keys; `.github/workflows/secrets.yml` scans full git history via `.gitleaks.toml`).
- Non-synthetic business CSV files, internal financial spreadsheets, or customer PII.
- Private intake transcripts, session files, or local evaluation bundles generated under `.artifacts/`.

## Reporting a Vulnerability

For non-sensitive hardening improvements (for example, stricter path/symlink validation in dataset bundles or schema checks), open a GitHub issue.

For sensitive vulnerabilities or accidental credential exposure, contact the repository owner (`@2sao7sao`) privately via GitHub rather than posting exploit details or secrets in a public issue.

## Current Trust Boundaries

- **Review and bundle hashes (`SHA-256`)** detect accidental drift between a reviewed contract and downstream artifacts. They do **not** authenticate reviewer identity or resist an active attacker who rewrites both content and hashes.
- **`agent/` vs `evaluator/` bundle directories** enforce a handoff convention so private reference oracles (`reference.json`, `row-audit.json`, `controls/`) stay out of the agent input folder. Process-level filesystem isolation is planned for M3 ([Issue #1](https://github.com/2sao7sao/Lean-4-Agent-Eval/issues/1)).
- **`scripts/check_formal.py`** audits Lean axiom footprints locally or in CI; it is not an isolated container sandbox for untrusted `.lean` source code.
