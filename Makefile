# macOS / Linux entry point (Windows: .\run.ps1 with the same command names).
#
#   make setup          create .venv and install Python dependencies (tests, CLI, evaluation)
#   make up             start all agents in Docker, offline mode (rules only, no models)
#   make up-llm         start with local models through Ollama (must be running on this machine)
#   make up-claude      as up-llm, but Claude is the orchestrator (needs ANTHROPIC_API_KEY)
#   make check C=CAND-0007   run a background check and print the report
#   make ui             print the demo page address
#   make smoke          9 end-to-end scenarios
#   make test           unit tests
#   make eval           evaluation E1-E3, E5-E8 (offline, a few minutes)
#   make eval-llm       prompt-injection evaluation E4 with three local models (slow)
#   make report         rebuild summary.md and figures from eval/results/results.json (no services needed)
#   make logs S=gate    follow container logs
#   make down           stop everything

PY ?= .venv/bin/python
C ?= CAND-0007
S ?=
COMPOSE = docker compose --profile baseline

.PHONY: help setup up up-llm up-claude check ui smoke test eval eval-llm report logs down

help:
	@sed -n '2,15p' Makefile | sed 's/^# \{0,1\}//'

setup:
	python3 -m venv .venv
	$(PY) -m pip install -q -r requirements.txt matplotlib

up:
	LLM_PROVIDER=mock $(COMPOSE) up -d --build
	$(PY) scripts/wait_ready.py

up-llm:
	LLM_PROVIDER=ollama $(COMPOSE) up -d --build
	$(PY) scripts/wait_ready.py

up-claude:
	@test -n "$$ANTHROPIC_API_KEY" || (echo "Set ANTHROPIC_API_KEY first."; exit 1)
	LLM_PROVIDER=ollama ORCH_LLM_PROVIDER=anthropic $(COMPOSE) up -d --build
	$(PY) scripts/wait_ready.py

check:
	$(PY) scripts/check.py "$(C)"

ui:
	@echo "Open http://localhost:8100/ui"

smoke:
	$(PY) scripts/smoke.py

test:
	$(PY) -m pytest -q

eval:
	$(PY) eval/run_eval.py

eval-llm:
	$(PY) eval/run_eval.py --only E4 --with-llm --llm-models llama3.2 mistral:7b gemma3:4b

report:
	$(PY) eval/run_eval.py --report-only

logs:
	docker compose logs -f $(S)

down:
	$(COMPOSE) down
