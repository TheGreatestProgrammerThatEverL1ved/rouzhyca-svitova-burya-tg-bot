# Current Status

**Phase:** Phase 6 complete; Phase 7 is next
**Current focus:** Admin and sysadmin workflows are isolated behind focused Telegram adapters; configuration and presentation consolidation remains intentionally deferred to Phase 7.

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

## Phase 3 completed
- Added an independently testable `JsonStore` for locked JSON loads, unique temporary-file writes, atomic replacement, and best-effort remote restore/mirroring through an injected protocol. R2 continues to use `data/database.json`; failed restores retain local data and failed uploads retain the committed local copy.
- Moved JSON normalization and legacy migrations into `DatabaseNormalizer` without changing the human-editable schema. Direct tests cover idempotence and preservation of unknown country and top-level fields.
- Kept the existing aggregate-oriented `Database` API while adding a copy-on-write `commit` boundary. Failed mutations and failed batches roll back in-memory state; batches hold the database lock and produce one local save/remote upload.
- Move progression and successful trade execution now have explicit regression assertions proving one persistence save per logical operation.
- Added focused storage tests for operation without Telegram/game rules, atomic-write failure, remote restore/upload failures, and transaction rollback.

## Phase 3 validation
- `.venv/bin/python -m pytest -q` → **159 passed in 0.74s** with no external-service attempts.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.
- Current and legacy fixtures were reloaded twice and compared for idempotence; their custom top-level extensions remained intact.
- Dependency search confirms the local JSON store has no Telegram, domain, configuration, or game-rule imports.
- Reviewed the persistence surface after extraction: `JsonStore`, `RemoteMirror`, `DatabaseNormalizer`, and `Database.commit` each represent a required Phase 3 responsibility; obsolete in-class storage/normalization paths were removed.

## Phase 4 completed
- Added a small `bot.application` layer with focused country, decision/war, trade, and move coordinators. Services accept plain values or domain models, call Phase 2 rules, use the Phase 3 `Database` boundary, and contain no Telegram or presentation imports.
- Building and deal purchases return explicit status and balance results for adapter rendering and audit logging. Trade creation, signatures, expiry, execution, cap enforcement, peace-war completion, and standard-trade queuing now have application APIs.
- Decision selection coordinates domain condition/projection checks, usage limits, and persistence. Admin war transitions use the same service with an injectable clock and explicit decision-marker policy.
- Move progression coordinates the pure resolver and one complete-state commit. Audit formatting and all move, war, and trade delivery remain adapter concerns.
- State commits precede Telegram notification. A regression test proves notification failure does not revert or prevent an executed trade transition.

## Phase 4 validation
- `.venv/bin/python -m pytest -q` → **166 passed** with no external-service attempts.
- Focused application tests execute all four service areas without Telegram objects, assert single commits for trade execution and move progression, and enforce the no-Telegram application dependency.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.
- Reviewed services and handler delegation for duplicate rules, commit points, speculative abstractions, dead compatibility code, and accidental Phase 5 workflow splitting.

## Phase 5 completed
- Added focused `bot.telegram` adapters for registration/language, country views and purchases, player control decisions, trades, shared adapter concerns, authorization, and player text routing. `main.py` retains only the command entrypoints and prefix/root routing needed to compose them.
- Moved deal quantity and trade amount input out of the generic text implementation while preserving the existing `context.user_data` keys and dictionary shapes. Typed replacement was deliberately avoided because the dictionaries are part of the characterized Telegram workflow contract and added record types would not improve the current transitions materially.
- Country building/deal purchases and decision selection delegate to the Phase 4 services. Trade creation, signing, expiry, execution, notifications, standard-trade broadcasts, and timeout scheduling remain adapter concerns around `TradeService`; state commits still precede best-effort notification delivery.
- Centralized only adapter helpers shared by player and admin paths (translation, role lookup, resource presentation, war formatting, pagination, decision presentation, recipient lookup, and runtime resource settings). The extracted modules do not import `bot.main`, and duplicate workflow implementations and temporary dead bodies were removed.
- Added composed handler-order and prefix-routing tests plus adapter-level characterization for decision selection/clearing and the complete trade draft → edit → sign → execute/expire/cancel lifecycle. Existing registration, language, country purchase/deal, callback, keyboard, localization, notification, and failure-boundary tests now target the owning adapters.

## Current validation
- `.venv/bin/python -m pytest -q` → **176 passed in 0.88s**, with no external-service attempts.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.
- A source-level comparison against `HEAD` found the same **36** player `menu:`, `country:`, `language:`, and `trade:` callback expressions with none added or removed. Composed handler tests preserve `/start`, `/language`, `/password`, callback, document, and text registration order.
- Dependency searches confirm `bot.domain` and `bot.application` have no Telegram dependency and extracted adapters do not import the monolithic module. Import/compile checks found no extracted player-workflow cycle.

## Next
- Begin Phase 7 in a separate run: consolidate runtime configuration and presentation without changing the Phase 6 workflow boundaries.

## Phase 6 completed
- Re-established the Phase 5 baseline at **176 passed** before extraction.
- Moved role-source resolution, role bootstrap semantics, and locked/active role calculations into the shared Telegram authorization boundary.
- Added direct characterization for non-admin/admin privilege boundaries, configured-role locking, and the database-delete confirmation route.
- Split sysadmin announcements, database import/export/reset, role/environment operations, log retrieval, error alerts, and callback routing into focused Telegram modules.
- Split shared privileged state/token/input helpers, runtime cache refresh, localization/settings workflows, country/player/resource management, deals, decisions/wars, move progression, and rules/modifiers/caps/passive-effects into focused modules.
- Removed the temporary compatibility imports after retargeting tests to owning adapters. `main.py` is now a 316-line composition/startup and top-level routing module with no player, admin, or sysadmin feature implementation.
- Preserved all 233 callback-data expressions exactly and retained callback-prefix precedence plus handler registration order. Architecture tests enforce callback inventory, feature-command inventory, dependency direction, and the absence of imports from extracted adapters back into `bot.main`.
- Added operational coverage for database import/export, announcements, missing audit/application logs, role locking, authorization boundaries, and destructive database confirmation. Extraction also exposed and fixed missing-database references in empty environment export and missing-log views.
- `.venv/bin/python -m pytest -q` → **189 passed in 1.56s**, with no external-service attempts.
- `.venv/bin/python -m compileall -q bot tests` passed.
- `git diff --check` passed.
