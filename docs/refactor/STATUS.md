# Current Status

**Phase:** Phase 7 complete
**Current focus:** Final Validation is the sole remaining planned work.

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
- R2 writes the canonical `data/database.json` and `logs/audit.log` keys with optional `R2_PREFIX`. Startup restore tries the canonical database key first, then the historical leading-slash form so existing remote state remains recoverable. Failure and key behavior are covered with fakes.
- Dependency inputs now declare the webhook extra already present in the lock file. Heroku and local tooling use Python 3.12 through `.python-version`; the deprecated Python 3.11 `runtime.txt` pin was removed. Procfile and environment/documentation metadata agree with the supported deployment.
- Phase 7D resolved undefined runtime annotation names and verified imports and evaluated annotations across every `bot` module. Presentation residue was reviewed without introducing forwarding modules or moving helpers whose current ownership is genuinely shared.

## Current validation
- `python --version` and `.venv/bin/python --version` → **Python 3.12.3**.
- `.venv/bin/python -m pytest -q` → **193 passed**, with no external-service attempts.
- Callback/command compatibility, configuration, presentation, JSON round-trip, and storage-fake groups passed independently.
- Import/evaluated-annotation sanity check covered **53 modules** with no failures.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `.venv/bin/python -m pip check` passed.
- `git diff --check` passed.

## Known remaining work
- Repository-wide Final Validation.

## Next
- Execute **Final Validation** from `docs/refactor/PLAN.md` in a separate run.
