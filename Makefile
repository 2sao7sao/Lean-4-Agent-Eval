PYTHON ?= python3

.PHONY: verify
verify:
	$(PYTHON) -c "import pptx"
	cd formal && lake build
	$(PYTHON) -m unittest discover -s tests -t . -v
	$(PYTHON) scripts/leval.py proof check --domain formal/Lean4AgentEval/Domain/Sales.lean --out build/ci-proof.json
