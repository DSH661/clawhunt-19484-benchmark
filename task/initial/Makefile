# Dispatch Desk — initial workspace
#
# Native PostgreSQL 16 path (used on this machine, no Docker):
#   make pg-start          start native PG16 (scripts/native_pg.sh)
#   make setup             create database + install python deps + seed
#   make api               run the FastAPI backend (127.0.0.1:8000)
#   make web               run the Vite dev server (127.0.0.1:5173)
#   make seed              (re)seed deterministic data
#   make test              run the workspace test suite
#   make bench             benchmark endpoint query counts / latency
#   make pg-stop           stop native PG16
#
# Docker compose path (if Docker is available):
#   docker compose up --build

PYTHON ?= python
PG_URL ?= postgresql://postgres@127.0.0.1:54329/postgres
DB ?= dispatch

.PHONY: pg-start pg-stop setup seed api web test bench clean

pg-start:
	bash scripts/native_pg.sh start

pg-stop:
	bash scripts/native_pg.sh stop

setup:
	$(PYTHON) -m pip install -r requirements-dev.txt
	$(PYTHON) scripts/ensure_db.py --db $(DB) --pg-url $(PG_URL)
	$(PYTHON) -m app.seed --force

seed:
	$(PYTHON) -m app.seed --force

api:
	$(PYTHON) -m uvicorn app.main:app --host 127.0.0.1 --port 8000

web:
	cd frontend && npm ci && npm run dev

test:
	$(PYTHON) -m pytest tests/ -v

bench:
	$(PYTHON) scripts/bench.py --port 8000

clean:
	rm -rf frontend/node_modules frontend/dist
