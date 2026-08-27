# Current Status

**Phase:** Phase 2 complete; Phase 3 is next
**Current focus:** Domain rules are extracted and the existing Telegram adapter delegates to them.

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

## Phase 2 completed
- Added a pure `bot.domain` package for resource storage and mutation, production and caps, purchase/deal validation, trade validation and transfers, control-decision conditions/effects, safe resource expressions, passive-effect scheduling, war queries, and deterministic move resolution.
- `MoveResult` returns a copied next state plus structured applied/failed decision and passive-effect outcomes used by existing audit and broadcast paths. Resolution preserves the characterized production → decisions → passive effects → caps → move advancement order.
- Existing Telegram handlers delegate purchases, deals, trades, decisions, wars, expressions, and move resolution to the domain APIs. Compatibility wrappers keep existing imports and tests stable; persistence remains unchanged for Phase 3.
- Added direct domain tests for purity, input immutability, extensible resource transfers, expression safety, condition types, purchase constraints, and complete move outcomes. An architecture test prevents domain imports from Telegram, persistence, localization, or storage.

## Validation
- Phase 2 quality-gate review removed the unreachable legacy implementation below the `MoveResult.state` write and the redundant handler-level cap pass; move caps now come solely from the tested resolver result.
- Shared resource access now preserves base resources in `resources` and custom resources in `extra_resources` for trade validation, execution, cap enforcement, and audit-state capture. Direct and handler-level tests cover execution and capping of a configured custom tradable resource.
- Reviewed the remaining extraction additions and compatibility wrappers; no other code was removed without evidence that it was unreachable or unused.
- `.venv/bin/python -m pytest -q` → **150 passed in 0.78s** with no external-service attempts.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.
- Dependency search and the architecture test confirm `bot.domain` has no Telegram, database, filesystem, environment, localization, or storage imports.

## Next
- Begin Phase 3 in `PLAN.md`: establish explicit JSON store, migration, transaction, and remote-mirror boundaries while preserving the existing JSON format.
