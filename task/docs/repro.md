# Reproduction guide (native PostgreSQL 16, no Docker required)

Everything below was executed on the reference machine and its raw output is
in `../../logs/`. PostgreSQL runs **natively** (16.10, port 54329,
`log_statement=all`); a `docker-compose.yml` is provided for environments
with Docker, but the verified path here is the native one (the build host has
no Docker).

## 1. Prerequisites

- Python 3.12 with `pip`
- PostgreSQL 16 binaries (`pg_ctl`, `initdb`); the native scripts initialise
  their own data directory
- Node 20+ and npm (frontend + browser E2E)
- Playwright Chromium (`pip install playwright && playwright install chromium`)
  for the E2E checks

## 2. Start PostgreSQL (native)

```bash
bash scripts/native_pg.sh start
# Windows: powershell -ExecutionPolicy Bypass -File scripts\native_pg.ps1 start
# data dir: $PGDATA (default /tmp/dispatch-pgdata, Windows %TEMP%\dispatch-pgdata)
# server: 127.0.0.1:54329, user postgres, trust auth, log_statement=all, lc_messages=C
#   (English log lines "LOG:  statement: ..." are required by the verifier's log audit;
#    the scripts pass -c lc_messages=C and -c log_statement=all to pg_ctl).
```

On the build host the server was already running from
`C:/Users/.../Temp/opencode/pg/data` with log
`C:/Users/.../Temp/opencode/pg/pglogs/postgresql.log`.

## 3. Workspace quick start (backend + seed)

```bash
cd task/initial
pip install -r requirements-dev.txt
python scripts/ensure_db.py --db dispatch --pg-url postgresql://postgres@127.0.0.1:54329/postgres
python -m app.seed --force
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Seeded volumes (deterministic, seed 20261227): 3 users, 5 warehouses,
8 products, 126 orders (120 historical ≥ 2 days old + 6 orders created today
in Asia/Shanghai), 291 order items, 17 inventory rows.

## 4. Frontend

```bash
cd task/initial/frontend
npm ci
npm run dev     # 127.0.0.1:5173, proxies /api → 127.0.0.1:8000 (override: VITE_API_TARGET)
```

## 5. Workspace tests

```bash
cd task/initial && python -m pytest tests -v      # initial: 7 failed, 18 passed
cd solution/reference && python -m pytest tests -v # reference: 25 passed
```

(`tests/conftest.py` seeds the database named in `DATABASE_URL`, default
`postgresql://postgres@127.0.0.1:54329/dispatch_test`.)

## 6. Reproduce each defect manually (initial workspace)

```bash
# B1: query counts
python scripts/bench.py --token <token>          # X-Query-Count far above budget
# B2: float money and UTC "today"
python -c "from app import money; print(money.order_total([(10,1),(20,1)]))"   # 0.30000000000000004
curl -s -H "Authorization: Bearer <token>" http://127.0.0.1:8000/api/dashboard
# B4: ownership
#   login as alice, GET /api/orders/2 (owned by bob) -> 200 in the initial workspace
# B5/B6: open http://127.0.0.1:5173, log in as alice/secret
#   B5: open a pending order, "Mark allocated", back to list -> row still "pending"
#   B6: edit a line quantity, "Save quantities", reopen -> old quantity
# B3: the verifier's C01 check reproduces the oversell race deterministically
```

## 7. Full independent verification (what acceptance checks)

```bash
# reference: PASS 44/44
python verifier/run_verifier.py --target solution/reference --label reference \
    --report verifier/report.json --evidence-dir verifier/evidence \
    --pg-url postgresql://postgres@127.0.0.1:54329/postgres --pg-log <path>/postgresql.log

# initial: FAIL 24/44
python verifier/run_verifier.py --target task/initial --label initial \
    --report verifier/initial-report.json --evidence-dir verifier/evidence ...

# discrimination (S1–S7 fail, ALT passes): writes verifier/discrimination-report.json
python verifier/check_discrimination.py --pg-url ... --pg-log ...

# package self-check
python tools/check_package.py --no-write      # 4/4 parts present, manifest: ok
```

The verifier creates a throw-away database, runs `python -m app.seed --force`
in the target directory, starts `uvicorn app.main:app` on a free port, copies
the target's frontend into a temp dir, starts Vite against the live API and
drives Chromium through the B5/B6 flows. It never imports target code.

## 8. Clean-room reproduction

`logs/clean-repro.log` records copying the package to a fresh temporary
directory, starting PostgreSQL 16 natively there, installing the workspace,
seeding, and re-running the verifier against both `task/initial` and
`solution/reference` — same results as the shipped reports.
