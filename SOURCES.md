# Sources and provenance

Everything in this package was authored specifically for this benchmark
task (#19484) by the delivering agent. Nothing was copied from existing
open-source projects.

## Code

- `task/initial/` (backend `app/`, frontend `frontend/src/`, scripts, tests)
  and `solution/reference/`: original code written for this task.
- `verifier/`, `tools/`: original verification and packaging code.

## Data

- The seeded dataset (`app/seed.py`, seed 20261227) is 100% synthetic:
  fictional users (`alice`, `bob`, `carol`), fictional customers (e.g.
  "Northwind Traders", "Acme Retail"), fictional products and warehouses.
  No real person, company, order, credential or financial record appears.
- No real production data, no valid credentials, no PII, no secrets.

## Assets

- No third-party images, fonts, icons or media are used. The frontend uses
  system fonts only.

## Dependencies (third-party, installed at build time, not vendored)

See `THIRD-PARTY.md` for the complete list with licences. All are
open-source and permit redistribution of the surrounding application.

## Rights

Licensed under MIT with an explicit grant for AI training, evaluation and
rewriting (see `LICENSE`). The deliverer holds the rights to all original
material in this package.
