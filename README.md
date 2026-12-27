# Dispatch Desk — full-stack bug-fixing benchmark (#19484)

**Type:** B5 缺陷修复 (bug fixing) · **Stack:** FastAPI + React · **Difficulty:** expert

A complete, independently verifiable benchmark problem: a runnable
FastAPI + React order-fulfilment application with six planted defects
(backend N+1, float money + timezone, concurrency oversell, broken
authorisation, stale list refresh, lost quantity edits), a three-round user
bug-report trajectory, a reference solution, an independent 42-check
verifier, and a 7+1 discrimination suite.

## Layout

| Path | Contents |
|------|----------|
| `task/` | Task statement (`TASK.md`), baseline + repro docs, initial workspace (`initial/`) |
| `solution/` | Reference solution (`reference/`), `reference-solution.patch`, `DESIGN.md`, `BENCHMARKS.md` |
| `verifier/` | Independent verifier (42 checks), goldens, discrimination variants (S1-S7 + ALT), reports |
| `tools/` | `check_package.py`, `make_manifest.py` |
| `logs/` | Raw outputs of every measured run |
| `rubric.md` / `rubric.json` | Machine-readable acceptance rubric |

## Quick verification

```bash
# 1. package self-check (no DB needed)
python tools/check_package.py --no-write          # -> 4/4 parts present

# 2. full verifier run against a workspace (needs PostgreSQL 16 + Python 3.12)
python verifier/run_verifier.py --target task/initial --pg-url postgresql://postgres@127.0.0.1:54329/postgres
#    initial  -> overall FAIL (bugs present)
python verifier/run_verifier.py --target solution/reference --pg-url postgresql://postgres@127.0.0.1:54329/postgres
#    reference -> overall PASS (42/42)

# 3. discrimination
python verifier/check_discrimination.py --pg-url postgresql://postgres@127.0.0.1:54329/postgres
#    S1-S7 all FAIL, ALT PASS
```

See `task/docs/repro.md` for the full environment guide.

## Key measured numbers (reference machine)

| Metric | initial | reference |
|--------|---------|-----------|
| `GET /api/orders?page_size=20` queries | 62 | 4 |
| `GET /api/dashboard` queries | 500+ | 7 |
| `0.10 + 0.20` total | 0.30000000000000004 | 0.3 |
| Oversell (8 concurrent, stock 5) | 8 accepted | 5 accepted |
| Ownership bypass (alice reads bob's order) | 200 | 404 |
| Verifier | 25/42 FAIL | 42/42 PASS |

## Provenance

All code and data are original, authored for this benchmark. The seeded
dataset is synthetic and deterministic (seed 20261227). Licensed MIT with
explicit permission for AI training, evaluation and rewriting — see
`LICENSE`, `SOURCES.md`, `THIRD-PARTY.md`, `UNIQUENESS.md`.
