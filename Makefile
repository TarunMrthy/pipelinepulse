.PHONY: up down test lint demo-faults

PYTHON := $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; elif [ -x .venv/Scripts/python.exe ]; then echo .venv/Scripts/python.exe; elif command -v python3 >/dev/null 2>&1; then echo python3; else echo python; fi)

up:
	docker compose up -d

down:
	docker compose down

test:
	$(PYTHON) -m pytest -v

lint:
	$(PYTHON) -m flake8

demo-faults:
	bash scripts/demo_faults.sh
