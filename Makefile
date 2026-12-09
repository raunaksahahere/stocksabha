PY ?= $(CURDIR)/.venv/bin/python

.PHONY: setup fixture demo test api web llm-local

setup:            ## create venv + install backend and frontend deps
	python3 -m venv .venv && PIP_USER=0 .venv/bin/pip install -r backend/requirements.txt
	cd frontend && npm install

fixture:          ## regenerate the SYNTHETIC development dataset
	cd backend && $(PY) scripts/make_fixture.py

demo:             ## regenerate every file in outputs/ (deterministic, no LLM needed)
	cd backend && $(PY) scripts/run_desk.py && $(PY) scripts/update_readme.py

test:             ## run the full test suite
	cd backend && $(PY) -m pytest -q

api:              ## run the backend locally on :8000
	cd backend && $(PY) -m uvicorn app.main:app --reload --port 8000

web:              ## run the frontend locally on :5173
	cd frontend && npm run dev

llm-local:        ## serve a local model behind a key + Cloudflare quick tunnel
	bash llm_server/run_local.sh
