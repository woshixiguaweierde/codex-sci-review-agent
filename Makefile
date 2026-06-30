PY ?= .venv/bin/python
PIP ?= .venv/bin/pip

.PHONY: setup doctor production-check verify test check ready smoke demo-happy demo-fail-q02 demo-fail-q03 live-source-smoke live-production-check live-smoke refresh-outputs check-outputs outputs prune-artifacts prune-artifacts-apply regression clean-pyc

setup:
	python3 -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

doctor:
	$(PY) run_review.py doctor

production-check:
	$(PY) run_review.py doctor --production

verify:
	$(PY) scripts/validate_repo.py
	$(PY) -m compileall -q .

test:
	$(PY) -m pytest -q

check: verify test

ready: check live-source-smoke check-outputs

smoke:
	$(PY) scripts/smoke_gate1.py

demo-happy:
	$(PY) orchestrator/runtime_v2.py --scenario happy

demo-fail-q02:
	$(PY) orchestrator/runtime_v2.py --scenario fail-q02

demo-fail-q03:
	$(PY) orchestrator/runtime_v2.py --scenario fail-q03

live-source-smoke:
	$(PY) scripts/live_source_smoke.py --topic "ocular surface tight junction barrier integrity" --retmax 1

live-production-check:
	$(PY) scripts/live_production_check.py

live-smoke:
	$(PY) orchestrator/runtime_v2.py --scenario happy --mode hybrid --topic "ocular surface tight junction barrier integrity" --pubmed-retmax 3 --max-fulltext 1

refresh-outputs:
	$(PY) scripts/manage_outputs.py refresh

check-outputs:
	$(PY) scripts/manage_outputs.py refresh --check

outputs: refresh-outputs
	@printf "Output index: %s/outputs/INDEX.md\n" "$$(pwd)"
	@printf "\nStable output links:\n"
	@ls -l outputs 2>/dev/null || true
	@printf "\nRecent run directories:\n"
	@ls -dt artifacts/run-* 2>/dev/null | head -10 || true

prune-artifacts:
	$(PY) scripts/manage_outputs.py prune --keep 80

prune-artifacts-apply:
	$(PY) scripts/manage_outputs.py prune --keep 80 --apply

regression: verify demo-happy demo-fail-q02 demo-fail-q03 test

clean-pyc:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	find . -name "*.pyc" -delete
