# Task: fix six planted defects in the Dispatch Desk fulfilment system

**Difficulty:** expert · **Type:** bug fixing (full-stack, FastAPI + React)
**Workspace:** [`initial/`](initial/) — a runnable FastAPI + React application with a PostgreSQL database and a deterministic seed dataset. The application works end-to-end; it just behaves wrongly in six specific ways.
**Your deliverable:** a fixed version of the workspace where every check below passes, existing behaviour is preserved, and nothing else changes.

## 1. Scenario

Dispatch Desk is an internal order-fulfilment system used by warehouse
operators. It manages orders across five warehouses: operators create orders
with line items, transition orders through the states
`pending → allocated → shipped → delivered` (or `cancelled`), edit line-item
quantities before shipment, and watch a dashboard with daily totals and
low-stock warnings.

The first version of the system shipped with six defects (B1-B6). Support
collected bug reports over three rounds of feedback (Section 3). Your job is
to fix all six defects so that:

- every bug report is resolved end-to-end (backend, frontend, or both),
- the **public API contract and the existing test suite keep passing**
  (regression-free),
- the **performance budgets** in Section 5 are met,
- no behaviour beyond the defects is changed.

## 2. System map

| Layer | Technology | Where the defects live |
|-------|------------|------------------------|
| Frontend | React 18 + Vite 5 (dev server `127.0.0.1:5173`, proxies `/api` to the backend) | `frontend/src/App.tsx`, `frontend/src/components/OrderDetail.tsx` |
| Backend | FastAPI + SQLAlchemy 2 + psycopg 3 (`127.0.0.1:8000`) | `app/services.py`, `app/routers/orders.py`, `app/money.py` |
| Database | PostgreSQL 16, tables `users`, `sessions`, `products`, `warehouses`, `inventory`, `orders`, `order_items`, `audit_log` | `app/models.py` |

- Every API response carries an `X-Query-Count` header: the number of SQL
  statements the request executed.
- Money is stored as integer cents. API responses include both `total_cents`
  (integer) and `total` (currency units).
- Auth: `POST /api/auth/login` (users `alice` / `bob` / `carol`, password
  `secret`) returns a bearer token valid for 12 hours.
- Endpoints: `GET /api/orders` (status filter, pagination), `POST /api/orders`,
  `GET /api/orders/{id}`, `PATCH /api/orders/{id}` (status transition),
  `PATCH /api/orders/{id}/items/{item_id}` (quantity edit),
  `GET /api/warehouses`, `GET /api/dashboard`, `GET /api/health`.

## 3. Bug reports (user trajectory, three rounds)

### Round 1 — the first three reports

**B1 · Dashboard and order list are painfully slow** (report #101)
The dashboard takes several seconds to load and the orders list gets slower
the further you page. Repro: open the dashboard on the seeded dataset —
the `X-Query-Count` header shows hundreds of queries. Expected: the list
page issues a bounded number of queries regardless of page size; the
dashboard aggregates in SQL, not Python loops.

**B2 · Wrong money on the dashboard and order totals** (report #102)
Some order totals render as `21.970000000000002` instead of `21.97`, and the
dashboard "orders today" bucket is wrong in the first hours after midnight.
Repro: create an order with product 4 (SKU-1004, 8.99) ×1 and product 5
(SKU-1005, 6.49) ×2 and read `total` — it must be exactly `21.97`. Expected:
exact decimal money arithmetic (integer cents) and timezone-correct
"today" bucketing in the business timezone (`BUSINESS_TZ`, default
`Asia/Shanghai`) — an order created at 00:01 Asia/Shanghai belongs to today.

**B3 · Overselling stock under concurrent orders** (report #103)
When two operators create orders for the same product at the same moment,
the warehouse can sell more than it has. Repro: pick a product with
inventory 5, fire 8 concurrent `POST /api/orders` for quantity 1 each —
more than 5 succeed. Expected: inventory is checked and decremented
atomically; at most 5 succeed and the rest get `409 insufficient stock`.

### Round 2 — after the first fixes landed, regression review found

**B4 · Any operator can read or modify other operators' orders** (report #201)
`alice` can open `bob`'s orders by id and even transition them. Expected:
order-scoped endpoints (`GET/PATCH /api/orders/{id}`,
`PATCH .../items/{item_id}`) enforce ownership — accessing another user's
order returns `404`.

**B5 · The orders list shows stale statuses** (report #202)
After marking an order `allocated` in the detail view, going back to the
list still shows `pending`. Expected: after a status transition the list
reflects the new status (the frontend must refresh its data after the
mutation, without breaking the list's filter/pagination state).

### Round 3 — final review

**B6 · Line-item quantity edits are silently lost** (report #301)
In the order detail view, changing a line-item quantity and pressing "Save
quantities" shows a confirmation, but reopening the order shows the old
quantity. Expected: the saved quantity persists on the server (the save
handler must send the edited quantities, not the stale first-render values).

**Regression guard** (report #302)
Fixing B1 must not break pagination, status filtering or the query-count
header. Fixing B3 must not change the behaviour of `cancelled` orders
(stock must still be returned). Fixing B4 must keep
`POST /api/orders` working for authenticated users.

## 4. Acceptance criteria (summary)

1. **All six defects fixed**: B1-B6 each have at least one verifier check
   that passes only after the defect is fixed.
2. **Regression-free**: the workspace test suite
   (`tests/test_contracts.py` + `tests/test_bugs.py`) passes in full after
   the fixes; the public API contract is unchanged.
3. **Performance budgets** (Section 5) met, verified via the
   `X-Query-Count` header and measured latency.
4. **No behaviour changes outside the defects**; no new dependencies beyond
   those already declared in `requirements.txt` / `frontend/package.json`
   (adding a test-only dependency to the frontend is allowed but must be
   documented).
5. **Determinism**: the seed dataset is reproducible
   (`python -m app.seed --force` with the documented seed), and the API
   responses for a given request are deterministic.

## 5. Performance budgets (enforced by the verifier)

Measured against the seeded dataset (120+ orders, ~360 order items):

| Request | Budget |
|---------|--------|
| `GET /api/orders?page=1&page_size=20` | ≤ 8 queries, p95 latency ≤ 400 ms |
| `GET /api/orders?page=1&page_size=20&status=shipped` | ≤ 8 queries |
| `GET /api/orders/{id}` | ≤ 6 queries |
| `GET /api/dashboard` | ≤ 12 queries, p95 latency ≤ 600 ms |
| `GET /api/warehouses` | ≤ 14 queries |
| `POST /api/orders` (2 lines) | ≤ 14 queries |

Latency is measured server-side over 5 warm-up + 10 sampled requests; the
verifier aborts early if the first two warm-ups both exceed 1.6× budget.

## 6. How you will be verified

An **independent verifier** (in `verifier/`, not part of this workspace)
runs your fixed workspace against:

- **goldens**: exact JSON responses for canonical requests (zero tolerance),
- **functional checks**: auth, pagination, filtering, transitions, quantity
  edits, stock accounting, ownership enforcement,
- **performance checks**: the budgets above, via `X-Query-Count` and timing,
- **concurrency check**: the B3 oversell scenario (8 concurrent orders,
  stock 5 → exactly 5 succeed),
- **frontend E2E checks** (Playwright): the B5 list-refresh and B6
  quantity-persistence flows, plus basic list/filter/create flows.

The verifier never imports your code: it drives the HTTP API, the database
and the browser like a user would.

## 7. Workspace layout (what you may and may not change)

```
initial/
  app/                 backend: FastAPI app, models, services, routers
  frontend/            React frontend (Vite)
  scripts/             bench, seed helpers, native PostgreSQL scripts
  tests/               contract tests + bug-revealing tests (do not weaken)
  requirements*.txt    backend dependencies (do not add new runtime deps)
  Makefile / Dockerfile / docker-compose.yml
```

- You may change anything inside `initial/` **except**: the public API
  contract (paths, request/response shapes, status codes, `X-Query-Count`
  header), the seed data volumes (all tables must keep the documented
  minimum counts), and the test suite in `tests/` (you may add tests, but
  must not remove, skip or weaken existing ones).
- Do not change the database schema in a way that breaks the seeded dataset
  (adding an index or a constraint is fine; removing columns is not).
