## Summary

<!-- What changed and why? Link any related issue (e.g. Refs #1). -->

## Verification Run

<!-- Paste real command outputs from your checkout; do not invent counts. -->

- [ ] `.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v`
- [ ] `.venv/bin/python scripts/check_project.py`
- [ ] `.venv/bin/python scripts/intake.py demo` / `scripts/evalset.py` (when touching M1/M2)
- [ ] `python3 scripts/check_formal.py` (or verified via CI `Lean verdict model` job)

## Evidence & Boundary Check

- [ ] Negative controls / counterexamples included for any new checker or theorem.
- [ ] "What this does not prove" boundaries updated or confirmed unchanged.
- [ ] No API keys, real business CSVs, private transcripts, or `.artifacts/` files committed.
