# Current Status

**Phase:** Phase 7B complete; Phase 7C is next
**Current focus:** Remote-storage/runtime-metadata cleanup. Phase 7D and final validation remain separate later steps.

## Completed
- Behavioral baseline stabilized and hermetic test suite established.
- Domain rules extracted and characterized.
- JSON persistence boundary established with atomic logical commits and fakeable remote mirroring.
- Application services extracted for major state-changing use cases.
- Player-facing Telegram workflows split into focused adapters.
- Admin/sysadmin workflows split into focused adapters.
- `main.py` is now a compact composition/startup and top-level routing module.
- Phase 6 preserved the 233 callback-data expressions, permission boundaries, destructive confirmation behavior, and feature command inventory.
- Runtime-editable settings now resolve through one `RuntimeConfig` boundary. Persisted JSON is authoritative after config/environment bootstrap; runtime consumers no longer maintain independently mutable `bot_data` copies.
- Environment/config-owned locked roles remain distinct from persisted active role membership. I18n config fields are an explicitly refreshed projection because `I18nManager` consumes the shared config model.
- Country and trade rendering now lives in `bot/presentation.py`; core models no longer import localization, Markdown/HTML rendering, or presentation utilities.
- Player/admin country views and all trade notification paths use the extracted renderers with complete-output characterization tests.
- Accidental empty `package.json` and `package-lock.json` artifacts from Phase 7A were removed.

## Current validation
- `.venv/bin/python -m pytest -q` → **195 passed in 1.55s**, with no external-service attempts.
- Focused presentation/trade tests → **23 passed in 0.36s**.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.

## Known remaining work
- Resolve CloudCube/R2 duplication and deployment/dependency metadata inconsistencies.
- Run a bounded Phase 7 quality gate, then repository-wide Final Validation.

## Next
- Execute **Phase 7C — Consolidate Remote Storage and Runtime Metadata** from `docs/refactor/PLAN.md`.
- Do not start Phase 7D or Final Validation in the same run.
