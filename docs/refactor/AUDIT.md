# Repository Architecture Audit

## Executive Summary

The bot has substantial working functionality and several useful foundations: explicit configuration models, a human-readable JSON store with atomic local replacement, domain dataclasses, localization catalogs, structured gameplay logging, and 131 tests. The codebase is nevertheless difficult to change safely because almost every feature has accumulated in `bot/main.py`. At 20,425 lines and 348 top-level functions, that module simultaneously owns Telegram routing, authorization, conversational state, presentation, game rules, persistence orchestration, operational tooling, and startup. `bot/database.py` is a second broad boundary: its 1,428-line `Database` class has 75 methods covering storage mechanics, migration, and most persisted entities.

The highest-impact work is therefore not a framework rewrite. It is to establish behavioral protection, extract pure game rules and cohesive application services from `main.py`, give JSON persistence explicit repository boundaries while preserving its format, and then split Telegram workflows by feature. This order reduces risk: game behavior and persistence semantics can be tested without Telegram before the large handler module is dismantled.

The current test baseline is not green: `.venv/bin/python -m pytest -q` produced **115 passed, 16 failed, 170 warnings in 264.19 seconds** on 2026-08-27. Several failures are stale test doubles or expectations, but others expose contract drift (resource emoji defaults, trade defaults, localization behavior, and parser return shape). Tests also attempted real R2 access because the repository `.env` was loaded during test construction, accounting for much of the four-minute runtime and making local results dependent on developer credentials and network state. These failures must be classified against intended behavior before structural refactoring.

## Current Architecture

### Modules and responsibilities

- `bot/main.py` is the effective application. It builds `python-telegram-bot`, registers commands and generic callback/text/document handlers, routes callback strings, holds per-user workflow dictionaries in `context.user_data`, reads and refreshes application caches in `application.bot_data`, performs authorization, renders messages and keyboards, applies game rules, updates the database, broadcasts results, manages roles and environment exports, and selects polling or webhook startup.
- `bot/database.py` owns the in-memory dictionary, JSON loading and normalization, legacy migration, atomic local writes, R2 restore/upload, and CRUD for settings, localization overrides, control decisions, wars, countries, players, roles, trades, globals, and tradable resources. `initialise_from_config` additionally seeds and merges configuration defaults.
- `bot/config.py` defines Pydantic v1 models and permissive parsers for countries, modifiers, rules, resource caps, passive effects, languages, seeds, and environment-backed secrets/roles. `config.json` contains checked-in game defaults and seed templates; secrets come from `.env`/environment variables.
- `bot/models.py` contains `Country`, `Trade`, `Player`, and `Deal` dataclasses plus resource and modifier constants. The models also render user-facing HTML summaries, so they are not purely domain objects.
- `bot/utils.py` contains resource/trade formatting, record-to-model mapping, production calculations, cap enforcement, and small lookups. It mixes pure game calculations with presentation.
- `bot/keyboards.py` builds Telegram inline keyboards. General menus are separated here, but many feature-specific and dynamically paginated keyboards remain in `main.py`.
- `bot/i18n.py` loads bundled JSON locales, discovers editable categories/keys, merges persisted overrides, resolves language fallback, and supplies callable translators. `bot/locales/*.json` are the static presentation catalogs.
- `bot/resource_filters.py` centralizes base/extra/disabled resource selection and storage lookup.
- `bot/logging_utils.py` produces rotating structured JSON audit logs and optionally mirrors them through R2.
- `bot/storage/r2.py` is the active S3-compatible remote adapter. `bot/storage/cloudcube.py` is a parallel older S3 adapter that is tested but not used by production composition. `bot/storage/__init__.py` additionally aliases `CloudCubeStorage` to `R2Storage`, which obscures the distinction.
- `Procfile` runs `python -m bot.main` as a Heroku web dyno. `main()` chooses webhook or polling from `PC_MODE`, `USE_WEBHOOK`, and `WEBHOOK_URL`. `runtime.txt` pins Python 3.11.8, while the inspected local environment used Python 3.12.3.

### Important dependencies

`python-telegram-bot` 20.7 supplies Telegram routing, rate limiting, job queue support, and webhook serving. Pydantic 1.10.13 validates configuration. Boto3/botocore implement R2 and CloudCube access. `python-dotenv` loads and, in sysadmin workflows, rewrites environment configuration. Markdown converts country descriptions to Telegram-compatible HTML. There is no separate web framework, database server, dependency injection framework, migration tool, linter, type checker, coverage configuration, or CI workflow.

### Control and data flows

Startup is `main()` → `load_config()` → `build_application()`. Application construction configures logs, creates `Database`, optionally restores JSON from R2, normalizes/migrates it, synchronizes runtime settings, seeds configuration, bootstraps roles, creates localization, populates `application.bot_data`, and registers broad Telegram handlers. Webhook mode appends the bot token as the URL path; polling and webhook both discard pending updates on start.

Telegram callbacks enter one generic `handle_callback` router and branch by string prefix into menu, country, language, trade, sysadmin, or admin handlers. Text and document updates similarly enter broad routers which consult ad hoc descriptors such as `awaiting_input`, `admin_state`, `trade_draft`, `deal_purchase`, and `awaiting_amount` in `context.user_data`. Handlers then combine validation, mutations, formatting, navigation, and Telegram calls.

The database holds one mutable dictionary behind a process-local `RLock`. `snapshot()` deep-copies it. `update()` mutates it and normally serializes the entire database to a fixed `.tmp` file, atomically replaces the JSON file, and synchronously uploads that file to R2. A batch context can combine writes, but many flows issue multiple independent updates. Remote restore occurs before every `Database` instance loads its local path unless no R2 configuration is visible.

Trades are assembled as per-user drafts, persisted under a generated sequence ID, scheduled for timeout, broadcast according to type, signed through callbacks, and executed after all required country players sign. Execution validates balances, transfers resources, archives the trade, updates notifications, and logs an audit event.

The next-move flow is a single 512-line async function. It snapshots rules and state, calculates production, applies selected control decisions and cross-country/global changes, applies scheduled passive effects, advances the move, writes the database, enforces caps through subsequent per-country writes, records audit events, broadcasts decisions and war status, and broadcasts eligible standard trades.

## Major Features to Preserve

- Registration with optional password enforcement, player records, country assignment, language preference, and `/start`, `/password`, and `/language` behavior.
- Country views with descriptions, national goals, base and extra resources, disabled resources, modifiers, active wars, and production-building purchases.
- Country-specific purchasable deals with per-move limits and purchase tracking.
- Trade drafting, configurable tradable resources, silent/standard/peace types, expiration, participant signatures and revocation, notifications, balance enforcement, execution, history, and audit logging.
- Move progression: factory/military/shipyard production, configurable rules and multipliers, resource caps, selected control decisions, passive effects, move advancement, notifications, and standard-trade broadcast.
- Control decisions with conditions, usage limits/history, local/global/foreign-country effects, selection, administration, and war-related markers.
- War creation, active/history status, termination metadata, and player broadcasts.
- Admin workflows for countries, players, resource adjustment, globals, modifiers, deals, extra/disabled/tradable resources, rules, resource caps, passive effects, descriptions, goals, decisions, wars, registration settings, i18n, and move execution.
- Sysadmin workflows for announcements, role assignment, database import/export/delete confirmation, environment export, audit/application log retrieval, and error alerts.
- English/Ukrainian localization, configurable language list/default, runtime text and locale overrides, resource labels/emojis, and Telegram HTML/Markdown presentation.
- JSON game-state compatibility, startup normalization and legacy migrations, atomic local writes, optional R2 restore/mirroring, structured rotating audit logs, and local polling/Heroku webhook modes.

## Main Problems

### 1. `main.py` has no enforceable responsibility boundary — critical

The module's size is a symptom of coupling, not merely style. Feature behavior crosses routing, workflow state, rendering, domain calculation, database mutation, logging, and Telegram I/O in the same functions. Examples include `_process_country_deal_purchase` (300 lines), `handle_trade_actions` (254), `execute_trade` (233), `_admin_control_decisions` (577), `_apply_resource_adjustment` (581), and `perform_next_move` (512). The admin area alone contains many 100–400-line state machines.

Consequences are visible in the tests: they import private `main` helpers, assemble partial `SimpleNamespace` Telegram objects, and invoke broad routers to test small rules. A change to entity-aware text extraction broke four otherwise unrelated admin/registration tests. Feature additions repeatedly touch `main.py` (161 historical commits, the hottest production file), increasing merge and regression risk.

### 2. Domain behavior is coupled to Telegram and mutable context — critical

Core operations such as trade execution, purchases, decision evaluation, resource expressions, wars, and next-move resolution accept Telegram context/query objects, emit messages during mutation, consult `application.bot_data` caches, and write directly to `Database`. There is no stable application-level command/result boundary. This prevents deterministic domain testing and makes partial failures hard to reason about: state can be persisted before notifications fail, while retry behavior is implicit.

Per-user workflows are untyped dictionaries with string handler names and feature-specific keys. `handle_text_message` is a 399-line dispatcher over these descriptors. State shapes and allowed transitions are not centralized, and stale state can collide with later workflows.

### 3. Persistence combines schema, migration, repositories, file I/O, and remote I/O — high

`Database` provides useful locking and deep-copy isolation, but its 75-method API exposes one repository for every aggregate. `_normalize_payload` and entity-specific normalization are embedded beside storage mechanics. Callers frequently mutate raw nested dictionaries through lambdas, bypassing invariant-specific methods.

Every normal write serializes the full state and performs a synchronous R2 upload while holding the `RLock`. These calls run from async Telegram handlers, so storage latency blocks the event loop and the database lock. `perform_next_move` writes once for the main mutation and then once per country when enforcing caps, potentially uploading the entire database repeatedly. The lock protects only one process; the fixed temporary filename and read-modify-write model do not support multiple workers. Remote upload failure is logged and local execution continues, which is deliberate availability behavior but can lose Heroku state on restart. Startup restore favors the remote object whenever available, so consistency/conflict policy needs explicit characterization.

### 4. One concept has multiple representations and sources of truth — high

Country/resource data exists as raw JSON dictionaries, Pydantic configuration models, dataclasses, and handler-local projections. Rules, caps, i18n settings, tradable resources, registration password, roles, passive effects, and resource emojis may exist in config, persisted JSON, and `application.bot_data`. Hand-written refresh helpers try to keep caches aligned, but precedence differs by concept and is not expressed as one policy.

Known baseline drift illustrates this: resource emoji defaults expected by tests are absent from `models.py`; `Trade.trade_type` defaults to `silent` while a test expects `standard`; `_parse_resource_changes` now returns grouped resource/global maps while its test expects the old flat value. These may be intentional product changes, but the repository does not clearly designate the authoritative contract.

### 5. Game rules are scattered and some logic is duplicated — high

Production and cap calculations are in `utils.py`, while purchase calculations, control-decision conditions, expression parsing, passive effects, war behavior, and move orchestration live in `main.py`. Similar coercion/normalization code appears in config, database load, admin input, and runtime application. Resource access requires repeated decisions about base versus extra storage and disabled resources. The long next-move function repeats parsing that already exists in `PassiveEffectConfig` and performs cap persistence separately from the main transaction.

This makes the order of rule application and failure semantics hard to see. Those are gameplay contracts and must be characterized before extraction, not redesigned incidentally.

### 6. Presentation and localization boundaries are inconsistent — medium/high

Keyboards are split between `keyboards.py` and `main.py`; formatting is split among `models.py`, `utils.py`, and `main.py`; models import utilities locally to avoid circular imports. Translator call conventions are structural but represented only by a `Protocol`, and tests use incompatible stubs, causing two current failures when formatting keyword arguments were introduced.

Bundled locale JSON, database overrides, configuration settings, and runtime caches form a capable system, but editable-key discovery and admin editing add considerable responsibility to `i18n.py` and `main.py`. Presentation should consume domain/application results rather than being called from them.

### 7. Storage adapters and deployment documentation have stale edges — medium

R2 is the production path. `cloudcube.py` duplicates most of the S3 adapter implementation and has its own tests and `.env.example` entries, but production does not compose it; `storage/__init__.py` confusingly aliases `CloudCubeStorage` to `R2Storage`. This should be resolved only after verifying whether CloudCube remains a supported operational feature.

The README project-layout section omits several current modules and features. It says `data/database.json` ships with Exampleland and suggests keeping it under version control, but `.gitignore` ignores `data/**` and the tracked seed is `example_database.json`. `formatting.md` omits at least the top-level `passive_effects` and `registration_password_required` currently used by `DEFAULT_DB`. The README also describes `per_resource` passive effects, while runtime country application iterates `per_building`; this requires a behavior check before documentation or code is changed.

There is no checked-in CI, lint/type/format configuration, or test isolation configuration. `requirements.in` includes pytest as a runtime input, and the compiled header says Python 3.12 while Heroku pins 3.11.8.

### 8. Tests are broad but fragile and incomplete — high

The suite protects meaningful behavior around database migration/seeding, registration, i18n, keyboards, resource filtering/caps/formatting, selected admin flows, trade creation/notification/logging, CloudCube parsing, and calculation helpers. It is valuable and should be repaired, not replaced wholesale.

However, many tests exercise private helpers and enormous routers with incomplete fakes. There is little direct coverage for purchases/deals, full trade signing and execution failure modes, next-move ordering and passive effects, control-decision application/conditions, wars, sysadmin database operations, R2 behavior, startup mode, and end-to-end callback authorization. No coverage measurement is configured, so absence of tests is based on inspected test inventory rather than a percentage.

Tests are not environment-hermetic: `Database()` calls `R2Storage.from_env()`, and the local `.env` made tests contact a real configured endpoint. This produced 170 botocore deprecation warnings and a 264-second run. Tests must explicitly disable external adapters by default and opt into fakes for storage integration.

## Test and Reliability State

### Observed baseline

- Command: `.venv/bin/python -m pytest -q`
- Environment: local virtualenv on Python 3.12.3; bare `pytest` was not on `PATH`.
- Result: 131 collected-equivalent outcomes, 115 passed, 16 failed, 170 warnings, 264.19 seconds.
- Four failures came from `DummyMessage` objects lacking `entities`/`caption_entities` after `_message_text_with_entities` began reading them.
- Five failures reflected stale presentation expectations or fixtures: default steel/oil emojis, admin panel row count, and translator stubs that do not accept formatting keywords.
- Other failures reflected behavior/expectation drift in language follow-up text, resource-change parser shape, default trade type, and location of default emoji data.
- R2 initialization attempted network access from tests because environment credentials were visible. The endpoint was unreachable in the test environment; the code logged warnings and fell back locally.

No production Telegram, Heroku, R2, or live-data behavior was invoked as part of this audit. No code coverage, static analysis, or type-check baseline is available.

### Protection needed before extraction

Add or repair tests that explicitly lock down:

- JSON normalization, migrations, unknown-key preservation expectations, seed precedence, and import/export round trips using representative legacy/current fixtures.
- Trade draft defaults, validation, timeout, signatures, execution atomicity, history, and notification failure behavior.
- Exact next-move ordering for production, decisions, passive effects, caps, move number, audit records, and broadcasts.
- Purchases/deals, control-decision conditions and usage, wars, and role/authorization boundaries.
- Callback-data compatibility and important HTML/localized message structure without asserting incidental row layout unless it is product behavior.
- R2 restore/upload behavior through injected fakes, with external storage disabled for all other tests.
- Polling/webhook selection as a pure startup decision without contacting Telegram.

## Important Repository Constraints

- The JSON document is both the primary store and a human-edited/imported/exported interface. Existing top-level keys, nested record shapes, string player keys, trade records, and normalization behavior are compatibility surfaces. Migrations must remain idempotent and preserve unrecognized resource/global names.
- Heroku's filesystem is ephemeral. Remote persistence failure is therefore operationally significant even though the bot intentionally continues locally. The current single-process, whole-document model should remain the assumed deployment topology unless explicitly changed.
- R2 keys are `data/database.json` and `logs/audit.log`, optionally under `R2_PREFIX`. Existing objects must remain readable during any storage refactor.
- Telegram callback data, command names, role checks, HTML parse modes, menu navigation, per-user conversation state, trade timeout semantics, broadcasts, and notification recipients are externally observable contracts.
- Config and persisted state have feature-specific precedence. In particular, environment supplies secrets and bootstrap roles; persisted settings can override i18n defaults and mutable rules; `config.json` supplies seed/default values. Each precedence rule must be captured before consolidation.
- Resources are extensible strings. Base and extra resources, disabled flags, custom emojis/names, caps, expressions, trades, deals, decisions, and passive effects must continue to work with campaign-defined keys.
- Localization includes bundled English/Ukrainian catalogs plus persisted overrides and an optional international catalog. Runtime editing must not discard unknown/custom locale entries.
- Audit and application logs are user-facing sysadmin operational features, not merely developer logging.

## Recommended Target Architecture

Use a small layered package without introducing a framework:

1. **Domain rules**: pure dataclasses/value types and functions for resources, production/caps, purchases/deals, trades, decisions/conditions, passive effects, wars, and move resolution. They accept plain typed inputs and return explicit results/events; they do not import Telegram, `Database`, environment variables, or localization.
2. **Application services**: cohesive operations such as `TradeService`, `MoveService`, `CountryService`, and administrative state changes. A service is warranted only where an operation coordinates repositories, time/IDs, audit events, or multiple domain rules. Simple calculations stay functions. Services return results for adapters to render and notify.
3. **Persistence**: keep a `JsonStore` responsible only for locked load/atomic save/batching and a remote mirror port. Put schema normalization/migrations in an explicit module and expose small repositories or one typed game-state repository grouped by aggregate. Preserve the on-disk JSON shape; do not introduce an ORM or relational schema. Ensure one logical operation results in one local commit and, where appropriate, one remote sync.
4. **Telegram adapter**: a composition root plus feature modules for registration/language, country, trade, admin, and sysadmin workflows. These modules own callbacks, Telegram rendering, keyboard construction, authorization at adapter entry, notifications, and typed conversation-state records. Callback strings remain compatible while routing is moved.
5. **Presentation/i18n**: keep locale loading and translation as infrastructure; place message and keyboard builders by feature. Domain models should not render HTML or import formatters. Centralize resource labels/emojis and translator invocation conventions.
6. **Operations/configuration**: one runtime settings object should resolve environment, config defaults, and persisted mutable settings with documented precedence. R2 should implement the remote-mirror interface. Retain CloudCube only if repository history or deployment evidence confirms it is supported; otherwise remove it and its alias in a separately validated cleanup.

The target should not introduce event sourcing, a generic command bus, a plugin system, an ORM, or deep class hierarchies. Domain result objects and a few coordinating services are sufficient for this repository.

## Refactoring Priorities

1. Repair and isolate the baseline, then add characterization around JSON compatibility and the high-risk game flows.
2. Extract shared resource semantics and pure game rules, culminating in a deterministic next-move engine.
3. Separate JSON mechanics, migration, repositories, and remote mirroring; make logical operations single commits and storage dependencies injectable.
4. Introduce application services for trades, countries/purchases, decisions/wars, and move coordination.
5. Split Telegram handlers and typed workflow state by player-facing feature, preserving callback and message contracts.
6. Split admin/sysadmin workflows and consolidate presentation/i18n boundaries.
7. Resolve configuration/cache precedence, stale CloudCube/R2 edges, dependency/test tooling, and documentation drift.
8. Run repository-wide compatibility, reliability, and architectural validation, then remove only code proven obsolete.
