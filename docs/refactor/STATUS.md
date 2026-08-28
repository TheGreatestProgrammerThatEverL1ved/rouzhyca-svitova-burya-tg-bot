# Current Status

**Phase:** Phase 7C complete; Phase 7D is next
**Current focus:** Bounded Phase 7 quality gate. Final Validation remains a separate later step.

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
- R2 is the sole remote-storage adapter behind the `RemoteMirror` boundary. The obsolete CloudCube implementation, compatibility alias, tests, and environment examples were removed together.
- R2 retains the deployed `data/database.json` and `logs/audit.log` keys, optional `R2_PREFIX`, startup restore, best-effort upload/audit mirroring, and local human-editable JSON fallback, all covered with fakes.
- Dependency inputs now declare the webhook extra already present in the lock file. Heroku and local tooling use Python 3.12 through `.python-version`; the deprecated Python 3.11 `runtime.txt` pin was removed. Procfile and environment/documentation metadata agree with the supported deployment.

## Current validation
- `.venv/bin/python -m pytest -q` → **191 passed in 1.53s**, with no external-service attempts.
- Focused remote storage/persistence/audit tests → **25 passed in 0.36s**.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `.venv/bin/python -m pip check` passed.
- `git diff --check` passed.

## Known remaining work
- Run the bounded Phase 7 quality gate, then repository-wide Final Validation.

## Next
- Execute **Phase 7D — Phase 7 Quality Gate** from `docs/refactor/PLAN.md`.
- Do not start Final Validation in the same run.
