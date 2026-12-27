# Dispatch Desk — initial workspace

A multi-warehouse order-fulfilment system: FastAPI backend + React frontend.
This is the **initial (defective) workspace** of the task: it runs, but it
contains six planted defects (B1-B6) described in `../TASK.md`. Your job is
to fix them without breaking existing behaviour.

## Stack

- Backend: Python 3.12, FastAPI, SQLAlchemy 2, psycopg 3
- Database: PostgreSQL 16 (`log_statement=all` recommended)
- Frontend: Node 20+, Vite 5, React 18, TypeScript 5

## Quick start (native PostgreSQL, no Docker)

```bash
make pg-start                      # native PG16 on 127.0.0.1:54329
make setup                         # deps + database + deterministic seed
make api                           # backend on 127.0.0.1:8000
make web                           # frontend dev server on 127.0.0.1:5173
```

The frontend dev server proxies `/api` to `127.0.0.1:8000`.

## Test suite

```bash
make test
```

`tests/test_contracts.py` encodes the public API contract (these pass).
`tests/test_bugs.py` pinpoints the six planted defects (these fail until
B1-B6 are fixed).

## Seed users

| username | password | role       |
|----------|----------|------------|
| alice    | secret   | operator   |
| bob      | secret   | operator   |
| carol    | secret   | supervisor |

## Docker compose path

```bash
docker compose up --build
```

## Notes

- The API answers on `/api/...`; every response carries an `X-Query-Count`
  header with the number of SQL statements the request executed.
- Money amounts are integer cents in the database; API responses include a
  `total_cents` field and a `total` field.
