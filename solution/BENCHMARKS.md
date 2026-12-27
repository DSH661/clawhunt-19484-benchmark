# Benchmarks — initial vs reference (#19484, Dispatch Desk)

Every number below was measured by the independent verifier
(`verifier/run_verifier.py`, 44 checks) on the same machine and the same
deterministic seed (20261227).

**Environment**: Windows 11, Python 3.12, PostgreSQL 16.10 native on
`127.0.0.1:54329` with `log_statement=all`, Node 22 + Vite 5 dev server,
Chromium 1208 driven by Playwright. Docker is not installed on the build host;
`docker-compose.yml` is provided but all numbers are native PostgreSQL runs.

Raw reports: `verifier/report.json` (reference), `verifier/initial-report.json`
(initial), `verifier/evidence/bench-*.json`, `logs/`.

## Overall

| Workspace | Verifier result | Checks passed |
|-----------|-----------------|---------------|
| `task/initial` | **FAIL** | 24 / 44 |
| `solution/reference` | **PASS** | 44 / 44 |
| ALT (alternative implementation) | **PASS** | 44 / 44 |
| 7 shortcut variants (S1–S7) | **FAIL** | each caught by ≥ 1 check |

## Query-count budgets (`X-Query-Count`, cold request)

| Check | Request | Initial | Reference | Budget | Verdict (initial → reference) |
|-------|---------|--------:|----------:|-------:|-------------------------------|
| P01 | `GET /api/orders?page=3&page_size=20` | 122 | 6 | ≤ 8 | FAIL → PASS |
| P02 | `GET /api/orders?page=2&page_size=50` | 304 | 6 | ≤ 8 | FAIL → PASS |
| P03 | `GET /api/orders?status=shipped&page=2&page_size=20` | 29 | 6 | ≤ 8 | FAIL → PASS |
| P04 | `GET /api/orders/4` | 12 | 5 | ≤ 6 | FAIL → PASS |
| P05 | `GET /api/dashboard` | 156 | 4 | ≤ 12 | FAIL → PASS |
| P06 | `GET /api/warehouses` | 25 | 3 | ≤ 14 | FAIL → PASS |

## Latency (client-side, 3 warm-ups + 10 samples, p95)

| Check | Endpoint | Initial p95 | Reference p95 | Budget |
|-------|----------|------------:|--------------:|-------:|
| P03 | `GET /api/orders?page=1&page_size=20` | 73.1 ms | 32.3 ms | ≤ 400 ms |
| P05 | `GET /api/dashboard` | 120.5 ms | 32.0 ms | ≤ 600 ms |

(Latency alone is not the discriminator on this host — the query counts are;
the latency budgets guard against trading queries for slow queries.)

## PostgreSQL statement-log audit (independent of the header)

| Check | What is measured | Initial | Reference | Budget |
|-------|------------------|--------:|----------:|-------:|
| A02 | real SQL statements for one cold 20-row list request | 124 | 6 | ≤ 8 |
| A03 | statements for one dashboard request / `GROUP BY` present | 172 / 0 | 4 / 1 | ≤ 12 and ≥ 1 |
| A04 | `order_items` / `products` / `warehouses` statements in one list request | 20 / 50 / 50 | 1 / 1 / 1 | each ≤ 3 |

## Concurrency (C01)

12 pre-connected clients, after a 12-way pool warm-up, each POST a three-line
order whose first line is one unit of a product with stock 5 (the two filler
lines widen the read-check-write window). Two rounds, stock reset to 5 before
each round:

| Workspace | Round 1 (accepted / 409) | Round 2 (accepted / 409) | Final stock | Verdict |
|-----------|--------------------------|--------------------------|------------:|---------|
| initial | **9** / 3 (oversell: 4 units beyond stock) | **9** / 3 | 0 | FAIL |
| reference | 5 / 7 | 5 / 7 | 0 | PASS |
| S7-unlocked-stock | 9 / 3 | 9 / 3 | 0 | FAIL |
| ALT (atomic conditional UPDATE) | 5 / 7 | 5 / 7 | 0 | PASS |

## Correctness / regression

| Check | Initial | Reference |
|-------|---------|-----------|
| Goldens G01–G08 (exact JSON) | 6/8 (G05 float `269.96999999999997`, G07 `today_value 650.4200000000001`) | 8/8 |
| Functional F01–F19 | 13/19 (fails: F07 float total, F14/F15/F16 ownership, F17 today bucket 11→11 instead of +1, F19 exact money) | 19/19 |
| Playwright E2E E01–E06 | 4/6 (E05 stale list `pending`, E06 reopened qty 1 instead of 2) | 6/6 |
| Workspace tests `pytest tests` | 7 failed, 18 passed | 25 passed |

## Reproduce

```bash
python verifier/run_verifier.py --target task/initial --label initial \
    --report verifier/initial-report.json --evidence-dir verifier/evidence \
    --pg-url postgresql://postgres@127.0.0.1:54329/postgres --pg-log <postgresql.log>
python verifier/run_verifier.py --target solution/reference --label reference \
    --report verifier/report.json --evidence-dir verifier/evidence ...
python verifier/check_discrimination.py --pg-url ... --pg-log ...
```
