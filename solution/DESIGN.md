# Reference solution — design notes (#19484, Dispatch Desk bug fixing)

## 1. What the system is

Dispatch Desk is a small multi-warehouse order-fulfilment application:

- **Backend**: FastAPI + SQLAlchemy 2 (ORM) + psycopg 3 + PostgreSQL 16. Tables:
  `users`, `sessions`, `products`, `warehouses`, `inventory`, `orders`,
  `order_items`, `audit_log`. Every response carries `X-Query-Count` (number of
  SQL statements executed while serving the request).
- **Frontend**: React 18 + Vite 5 + TypeScript. Pages: orders list (filter +
  pagination), order detail (status transitions + line-item quantity editor),
  create order form, dashboard.
- **Seed**: deterministic (seed 20261227): 3 users, 5 warehouses, 8 products,
  126 orders (120 historical ≥ 2 days old + 6 "today" orders placed between
  00:05 and now in `Asia/Shanghai`), 291 order items, 17 inventory rows.

## 2. The six planted defects and their fixes

| Defect | Where (initial) | Root cause | Reference fix |
|--------|-----------------|------------|---------------|
| **B1** N+1 queries | `app/services.py` `list_orders`, `_order_to_dict`, `dashboard`, `routers/warehouses.py` | lazy-load `order.items`, then `Product` and `Warehouse` per item; dashboard iterates all 126 orders in Python and lazy-loads items; warehouses loops inventory per warehouse | `selectinload(Order.items)` + one batched `Product`/`Warehouse` lookup (`lookups()`); dashboard becomes 3 SQL aggregates (status `GROUP BY`, today count+sum, low-stock join); warehouses becomes 2 queries |
| **B2a** float money | `app/money.py`, `app/services.py` | totals summed as binary floats (`(cents/100)*qty` added in a loop) → `248.96999999999997` | integer-cent arithmetic everywhere; division by 100 only at the JSON edge (`total_cents / 100.0`) |
| **B2b** UTC "today" | `app/services.py` `dashboard` | "today" bucket computed on UTC midnight instead of the business timezone (default `Asia/Shanghai`) | `_today_range_utc()`: local midnight in `ZoneInfo(config.BUSINESS_TZ)` converted to UTC bounds, compared against `TIMESTAMPTZ` |
| **B3** oversell | `app/services.py` `create_order` | read inventory → check → assign new value → commit without locking; concurrent orders all read the same stock | `_lock_inventories()`: `SELECT ... FOR UPDATE` on exactly the needed `(warehouse_id, product_id)` rows, ordered by inventory id (no deadlocks); check and decrement happen under the lock in the same transaction; `update_item_quantity` and `cancel` take the same locks |
| **B4** ownership | `app/services.py` `get_order`, `app/routers/orders.py` | order-scoped endpoints look orders up by id only | `get_order(db, order_id, owner_id)` filters `Order.owner_id == owner_id`; every endpoint passes the current user's id; non-owner and missing order both return `404` |
| **B5** stale list | `frontend/src/App.tsx` | `OrdersList` stays mounted while the detail panel opens; after a transition `onOrderChanged` did nothing, so the list effect never re-ran | `onOrderChanged` bumps `refreshKey`; `OrdersList` already depends on `refreshKey` in its effect deps → it re-fetches while staying mounted |
| **B6** lost quantity edits | `frontend/src/components/OrderDetail.tsx` | `saveQuantities` was created with `useCallback(..., [])` and closed over the first-render `items`, so it PATCHed the original quantities | `useCallback(..., [items, current.id, onOrderChanged])`; after saving it also notifies the list (`onOrderChanged`) |

The patch touches exactly these files and nothing else:

```
app/money.py
app/auth.py                      (joinedload session+user: one auth query instead of two)
app/services.py
app/routers/orders.py
app/routers/warehouses.py        (delegates to services.list_warehouses)
frontend/src/App.tsx
frontend/src/components/OrderDetail.tsx
```

`verifier/check_package.py` asserts this property (reference differs from
initial only on those files).

## 3. Query-count accounting (reference)

| Request | Statements (X-Query-Count) | Breakdown |
|---------|---------------------------:|-----------|
| `GET /api/orders?page=..&page_size=20` | 6 | auth 1, count 1, page 1, items selectin 1, products 1, warehouses 1 |
| `GET /api/orders?page_size=50` | 6 | same |
| `GET /api/orders/{id}` | 5 | auth 1, order+items 2, products 1, warehouses 1 |
| `GET /api/dashboard` | 4 | auth 1, status group-by 1, today count/sum 1, low-stock join 1 |
| `GET /api/warehouses` | 3 | auth 1, warehouses 1, stock join 1 |
| `POST /api/orders` (2 lines) | ≤ 14 (measured 9–11) | auth, products, locked inventory rows, insert order, insert items, update inventory, reload items, warehouses |

The PostgreSQL statement-log audit (checks A02–A04) confirms the counts
independently of the `X-Query-Count` header: 6 real statements for a cold
20-row list request, 4 for the dashboard (including one `GROUP BY`), and no
repeated per-order `order_items`/`products`/`warehouses` statements.

## 4. Why the fixes keep the public contract

- Response shapes, status codes and endpoints are unchanged (goldens G01–G08
  match the reference byte-for-byte on all stable fields).
- `X-Query-Count` header, `X-Query-Count` middleware, seed volumes and
  pagination semantics are unchanged.
- The existing test suite (`tests/test_contracts.py`, 17 tests) stays green;
  the bug-revealing tests (`tests/test_bugs.py`, 8 tests) go from failing to
  passing (25/25 in the reference workspace).

## 5. Alternative correct implementation (verifier/variants/ALT-raw-sql)

To show the verifier accepts differently written correct solutions, ALT
implements the same contract with different mechanisms:

- raw parameterised SQL (`sqlalchemy.text`) joining orders/items/products/
  warehouses in one query instead of ORM eager loading;
- atomic conditional stock update (`UPDATE inventory SET quantity = quantity - :q
  WHERE ... AND quantity >= :q`) instead of `SELECT ... FOR UPDATE`;
- `Decimal` conversion at the edge in `money.py`;
- ownership embedded in every SQL `WHERE` clause instead of a filtered ORM query;
- frontend B5 fix via React `key={refreshKey}` remount instead of a prop-driven
  re-fetch; B6 fix via an `itemsRef` updated in an effect instead of callback deps.

ALT passes all 44 checks (`verifier/discrimination-report.json`).

## 6. Shortcut variants (must fail)

| Variant | Shortcut | Checks that catch it |
|---------|----------|----------------------|
| S1-no-ownership | drops the owner filter | F14, F15, F16 |
| S2-python-dashboard | Python loop + per-order lazy load in dashboard | P05, A03 |
| S3-response-cache | module-level response cache for the list, never invalidated | F18 (stale after create) |
| S4-utc-bucket | dashboard "today" in UTC | G07, F17, F19 |
| S5-float-money | float arithmetic restored | F07, F19, G05 |
| S6-backend-only | frontend defects B5/B6 left unfixed | E05, E06 |
| S7-unlocked-stock | `FOR UPDATE` removed from inventory locking | C01 (oversell) |

Each variant differs from the reference only by its documented shortcut;
the full per-variant failure lists are in `verifier/discrimination-report.json`.

## 7. Verifier independence

`verifier/` never imports target code. It:

1. creates a throw-away database, runs the target's `python -m app.seed --force`,
   launches the target's `uvicorn app.main:app` on a free port;
2. drives HTTP requests with `urllib` (no target imports), checks exact JSON
   goldens captured from the reference on a freshly seeded DB;
3. computes independent expectations with direct SQL (seed volumes,
   status counts, today's cents in `Asia/Shanghai`, stock deltas, order 2
   ownership);
4. parses the PostgreSQL statement log (markers + connection-pid filter) for
   an independent statement count, `GROUP BY` check and N+1 detector;
5. copies the target's frontend to a temp dir, runs the Vite dev server
   against the live API and drives real Chromium (Playwright) through the
   B5/B6 user flows;
6. runs the oversell race with 12 pre-connected clients (three-line orders,
   two rounds after a 12-way database pool warm-up).

## 8. Known limits / honest notes

- Docker is not installed on the build host; `docker compose` files are
  provided, but every number in this package was measured natively with
  PostgreSQL 16.10 on `127.0.0.1:54329` and `log_statement=all`. The
  verifier's log audit auto-discovers the server log.
- The `created_at` field is volatile (seed is relative to "now") and is
  normalised to `<ts>` when comparing goldens; dashboard `low_stock` is
  compared as a set (documented in TASK.md).
- `carol` has role `supervisor` in the seed but the contract treats every
  order as visible only to its owner (deliberate, tested in F14).
