BIN := .venv/bin
.PHONY: setup demo test lint api ui benchmark docker audit
setup:
	python3 -m venv .venv
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -r requirements-dev.txt -e .
demo:
	$(BIN)/dqp demo
	$(BIN)/dqp batch rulesets/demo_manifest.yaml --clean
test:
	$(BIN)/pytest
lint:
	$(BIN)/ruff check . && $(BIN)/ruff format --check .
api:
	$(BIN)/uvicorn dqp.api:app --reload --port 8000
ui:
	$(BIN)/streamlit run app/streamlit_app.py
benchmark:
	$(BIN)/python scripts/benchmark.py
docker:
	docker compose up --build
audit:  # same as CI; see docs/security-exceptions.md for the one documented exception
	$(BIN)/python scripts/check_security_exceptions.py
	$(BIN)/pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940
