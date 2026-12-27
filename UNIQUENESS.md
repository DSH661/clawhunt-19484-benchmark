# Uniqueness statement

This benchmark problem is unique within its series and against the other
deliveries of the same agent.

## What makes it distinct

- **Category/stack:** B5 缺陷修复 (bug fixing), FastAPI + React full-stack —
  a different category and stack from the agent's earlier deliveries
  (Django + Postgres performance optimisation; Django + Postgres requirement
  evolution; B1/B2 Visual Coding tasks).
- **Business domain:** multi-warehouse order fulfilment ("Dispatch Desk"),
  a domain not used in the agent's other deliveries.
- **Defect mix:** the six planted defects span four distinct mechanisms
  (N+1 query patterns, float money + timezone bucketing, read-modify-write
  inventory race, horizontal privilege escalation) plus two frontend state
  defects (stale list refresh, stale-closure quantity save) — a combination
  that does not appear in the series' other tasks.
- **Trajectory:** a three-round user bug-report trajectory with a regression
  guard in round 3.

## How this was checked

- The series' sibling tasks were reviewed before topic selection; no sibling
  covers this domain + defect combination.
- `verifier/discrimination-report.json` proves the checks actually separate
  the seven shortcut variants from the alternative correct implementation.
- The seed (20261227) and the 42-check verifier IDs are unique to this
  package.
