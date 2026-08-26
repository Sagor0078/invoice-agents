.DEFAULT_GOAL := help

VENV := .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
UVICORN := $(VENV)/bin/uvicorn

.PHONY: help setup run reset api accounting stop clean

help:
	@echo "make setup       create venv and install dependencies"
	@echo "make run         one-command batch pipeline (extract+verify+register all 12 invoices)"
	@echo "make reset       same, but clears previously registered invoices first"
	@echo "make api         start the FastAPI upload endpoint on :8090 (extract+verify one invoice)"
	@echo "make accounting  start the mock accounting API alone on :8080"
	@echo "make stop        stop the background accounting API started by run/reset"
	@echo "make clean       remove venv, claude, caches, output, and logs"

$(VENV)/bin/activate: requirements.txt
	python3 -m venv $(VENV)
	$(PIP) install -q -r requirements.txt
	touch $(VENV)/bin/activate

setup: $(VENV)/bin/activate

run: setup
	./run.sh

reset: setup
	./run.sh --reset

api: setup
	$(UVICORN) api:app --port 8090

accounting: setup
	$(PY) accounting_api.py

stop:
	@if [ -f .api.pid ]; then kill $$(cat .api.pid) && rm -f .api.pid && echo "stopped"; else echo "not running (no .api.pid)"; fi

clean:
	rm -rf $(VENV) .cache output __pycache__ pipeline/__pycache__ api.log .api.pid
