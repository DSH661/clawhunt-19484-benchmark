# Rubric — Dispatch Desk full-stack bug-fixing benchmark (#19484)

Every item is decidable as **yes/no** by the independent verifier
(`verifier/run_verifier.py`); each maps to a verifier check id. A submission
passes when every item below is **yes** (the verifier reports
`overall: PASS` with 42/42 checks).

## AC1 — Complete task (weight 20)

| # | Item | Verifier check |
|---|------|----------------|
| 1.1 | `task/` contains the task statement, docs and a runnable initial workspace | `check_package.py` 4/4 parts present |
| 1.2 | `solution/` contains the reference workspace, patch, DESIGN and BENCHMARKS | `check_package.py` |
| 1.3 | `verifier/` is complete (checks, goldens, discrimination, reports) | `check_package.py` |
| 1.4 | Provenance files (README, SOURCES, LICENSE, THIRD-PARTY, UNIQUENESS) exist and are consistent | `check_package.py` |

## AC2 — Environment starts and reproduces (weight 20)

| # | Item | Verifier check |
|---|------|----------------|
| 2.1 | `python -m uvicorn app.main:app` starts and `/api/health` answers within 60 s | F01 |
| 2.2 | `python -m app.seed --force` reproduces the documented volumes (≥3 users, ≥5 warehouses, ≥8 products, ≥120 orders, ≥300 order items, ≥16 inventory rows) | F02 |
| 2.3 | The verifier can rebuild the workspace in a throw-away database and the goldens match byte-for-byte | G01-G08 |
| 2.4 | Clean-room repro log shows the same pass/fail pattern as the shipped logs | logs/clean-repro.log |

## AC3 — Independent verifier, functional + regression + correctness + performance/interaction (weight 30)

| # | Item | Verifier check |
|---|------|----------------|
| 3.1 | Auth: unauthenticated calls are rejected with 401 | F03 |
| 3.2 | Order list: pagination, status filter, shapes | F04-F06 |
| 3.3 | Order create/get: shapes, validation (400/409/422) | F07-F09 |
| 3.4 | Transitions: legal/illegal, stock returned on cancel | F10-F12 |
| 3.5 | Quantity edit endpoint: persistence + stock delta | F13 |
| 3.6 | Ownership enforcement on all order-scoped endpoints (B4) | F14-F16 |
| 3.7 | Money correctness: exact decimal totals, no float noise (B2) | G01-G04 |
| 3.8 | Timezone correctness: dashboard "today" bucket (B2) | F17 |
| 3.9 | Performance budgets via X-Query-Count + p95 latency (B1) | P01-P06 |
| 3.10 | PostgreSQL-log audit: statement counts and no per-order N+1 pattern (B1) | A01-A04 |
| 3.11 | Concurrency: no oversell (B3) | C01 |
| 3.12 | Frontend E2E: list, filter, create, detail, B5 refresh, B6 persistence | E01-E06 |

## AC4 — Discrimination: incomplete/evasive implementations fail, different correct implementations pass (weight 20)

| # | Item | Verifier check |
|---|------|----------------|
| 4.1 | Shortcut variants S1-S7 all FAIL (each with a first-failure record) | discrimination-report.json |
| 4.2 | Alternative correct implementation ALT passes all checks | discrimination-report.json |
| 4.3 | The verifier is independent (never imports target code) | verifier/common.py |

## AC5 — Provenance and licensing (weight 10)

| # | Item | Verifier check |
|---|------|----------------|
| 5.1 | SOURCES.md lists every asset and its origin | file present + check_package |
| 5.2 | LICENSE is MIT with explicit AI training/evaluation/rewriting grant | file content |
| 5.3 | THIRD-PARTY.md lists dependencies with licences | file present |
| 5.4 | No real data/credentials/PII (seeded data is synthetic and deterministic) | SOURCES.md + seed.py audit |
