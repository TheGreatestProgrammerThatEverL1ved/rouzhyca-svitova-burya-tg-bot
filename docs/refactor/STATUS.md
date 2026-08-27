# Current Status

**Phase:** Phase 1 complete; Phase 2 is next
**Current focus:** Behavioral baseline is stabilized and ready for domain-rule extraction.

## Phase 1 completed
- Classified and resolved all 16 baseline failures from repository history and current contracts. Repaired incomplete Telegram/translator fakes and aligned stale expectations with the established silent-trade default, international resource-emoji source, grouped decision-change parser, current admin callbacks, and current locale content.
- Made tests independent of developer `.env` and R2 credentials. Remote database restore/upload behavior is covered through an injected fake.
- Added representative current and legacy JSON fixtures covering idempotent normalization, migrations, custom-key preservation, seed precedence, and import/export-style round trips.
- Added focused characterization for trade execution and archival, building/deal purchases, move ordering and passive effects, decisions and conditions, wars, role authorization, and polling/webhook startup selection.
- Documented `.venv/bin/python -m pytest -q` as the canonical test command and corrected README purchase defaults to match code and checked-in configuration.

## Validation
- `.venv/bin/python -m pytest -q` → **141 passed in 0.53s**, repeated with the same result and no warnings or external-service attempts.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.

## Next
- Begin Phase 2 in `PLAN.md`: extract deterministic domain rules while preserving the now-characterized behavior. Phase 2 has not started.
