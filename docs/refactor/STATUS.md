# Current Status

**Phase:** Phase 6 complete; Phase 7A is next
**Current focus:** Runtime configuration consolidation. Presentation separation, remote-storage/runtime-metadata cleanup, and final validation remain separate later steps.

## Completed
- Behavioral baseline stabilized and hermetic test suite established.
- Domain rules extracted and characterized.
- JSON persistence boundary established with atomic logical commits and fakeable remote mirroring.
- Application services extracted for major state-changing use cases.
- Player-facing Telegram workflows split into focused adapters.
- Admin/sysadmin workflows split into focused adapters.
- `main.py` is now a compact composition/startup and top-level routing module.
- Phase 6 preserved the 233 callback-data expressions, permission boundaries, destructive confirmation behavior, and feature command inventory.

## Current validation
- `.venv/bin/python -m pytest -q` → **189 passed in 1.56s**, with no external-service attempts.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.

## Known remaining work
- Consolidate overlapping runtime setting sources and cache ownership.
- Separate presentation from `Country`/`Trade` models and related helpers.
- Resolve CloudCube/R2 duplication and deployment/dependency metadata inconsistencies.
- Run a bounded Phase 7 quality gate, then repository-wide Final Validation.

## Next
- Execute **Phase 7A — Consolidate Runtime Configuration** from `docs/refactor/PLAN.md`.
- Do not start Phase 7B, 7C, 7D, or Final Validation in the same run.
