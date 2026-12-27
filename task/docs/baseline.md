# Baseline: what the initial workspace does (measured, not estimated)

All numbers below were captured by the independent verifier
(`verifier/run_verifier.py`, 44 checks) and the workspace test suite against
the **initial** workspace on the reference machine: Windows 11, Python 3.12,
PostgreSQL 16.10 native on `127.0.0.1:54329` with `log_statement=all`,
Node 22 / Vite 5, Chromium (Playwright), deterministic seed 20261227.
Raw outputs: `logs/` and `verifier/evidence/`.

## Test suite (`pytest tests`)

| Suite | Tests | Initial result |
|-------|------:|----------------|
| `tests/test_contracts.py` (public API contract) | 17 | 17 passed |
| `tests/test_bugs.py` (defect-pinning tests) | 8 | **7 failed**, 1 passed |
| Total | 25 | **7 failed, 18 passed** |

The failing tests are: `test_b2_money_rounding_exact`,
`test_b2_api_total_no_float_noise`,
`test_b2_dashboard_today_bucket_uses_business_timezone`,
`test_b4_cannot_read_other_users_order`,
`test_b4_cannot_patch_other_users_order`, `test_b1_list_query_budget`,
`test_b1_dashboard_query_budget`.

Defects B3 (oversell race), B5 (stale list) and B6 (lost quantity edit) are
not covered by the workspace tests as shipped — they are exercised by the
independent verifier (C01, E05, E06) in a real server + browser environment.

## Verifier result (initial workspace)

`overall: FAIL — 24/44 passed, 20 failed`.

| Check | Measured on initial | Budget / expectation | Verdict |
|-------|--------------------:|----------------------|---------|
| P01 `GET /api/orders?page=3&page_size=20` | 122 queries | ≤ 8 | FAIL |
| P02 `GET /api/orders?page=2&page_size=50` | 304 queries | ≤ 8 | FAIL |
| P03 status-filter list | 29 queries | ≤ 8 | FAIL |
| P04 `GET /api/orders/4` | 12 queries | ≤ 6 | FAIL |
| P05 `GET /api/dashboard` | 156 queries (p95 120.5 ms) | ≤ 12 (≤ 600 ms) | FAIL |
| P06 `GET /api/warehouses` | 25 queries | ≤ 14 | FAIL |
| A02 PostgreSQL log: cold 20-row list | 124 statements | ≤ 8 | FAIL |
| A03 PostgreSQL log: dashboard | 172 statements, 0 `GROUP BY` | ≤ 12, ≥ 1 `GROUP BY` | FAIL |
| A04 PostgreSQL log: N+1 detector | 20 `order_items`, 50 `products`, 50 `warehouses` statements | each ≤ 3 | FAIL |
| C01 oversell race (12 concurrent 3-line orders, stock 5, two rounds) | **9 accepted** each round, 3 rejected, stock 0 (sold 9) | exactly 5 accepted per round | FAIL |
| G05 order 1 detail | `line_total 269.96999999999997` | `269.97` | FAIL |
| G07 dashboard | `today_value 650.4200000000001` | `650.42` | FAIL |
| F07 create order | `total 248.96999999999997` | `248.97` | FAIL |
| F14/F15/F16 ownership | `alice` reads/patches `bob`'s order (200); `bob` reads `alice`'s order 1 (200) | 404 | FAIL |
| F17 dashboard "today" (order at 00:01 Asia/Shanghai) | `today_orders` 11 → 11 | +1 | FAIL |
| F19 exact money | order total 248.96999999999997, order 1 total 289.43999999999994, dashboard 963.8600000000001 | exact cents / 100 | FAIL |
| E05 browser: transition in detail, back to list | row still `pending` | `allocated` | FAIL |
| E06 browser: edit qty 1→2, save, reopen | shows 1 (API 1) | 2 | FAIL |

Everything else passes on the initial workspace (goldens G01–G04, G06, G08;
functional F01–F06, F08–F13, F18; E2E E01–E04) — the workspace is a working
application, not a broken skeleton.

## Reference solution (for comparison)

`overall: PASS — 44/44 passed`, `pytest tests`: 25 passed. Query counts drop
to 6 / 6 / 6 / 5 / 4 / 3 (P01–P06); PostgreSQL log audit 6 / 4 (1 `GROUP BY`)
/ 1-1-1; C01 accepts exactly 5 of 12 concurrent orders; E05/E06 pass in real
Chromium. See `solution/BENCHMARKS.md` and `verifier/report.json`.
