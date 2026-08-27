# Refactoring Plan

This plan contains major refactoring phases only. Codex determines low-level implementation steps autonomously.

## Goal

Transform the bot from a handler-centered monolith into a small, explicit set of domain rules, application services, JSON persistence components, and Telegram feature adapters. Preserve gameplay, Telegram callbacks and permissions, JSON/database compatibility, localization, operational tooling, and deployment behavior while making core operations deterministic and independently testable.

## Additional Constraints

- Preserve existing JSON keys and record shapes, string-keyed player IDs, custom resource/global/locale keys, import/export behavior, and idempotent legacy normalization.
- Preserve the deployed R2 object keys (`data/database.json` and `logs/audit.log`) and local-fallback behavior. Treat the application as a single writer unless a deliberate concurrency change is approved.
- Preserve command names, callback-data routes, HTML parse behavior, trade timeouts/signatures/notifications, role checks, move broadcasts, and per-user menu/workflow behavior.
- Preserve the precedence of environment secrets/bootstrap roles, checked-in defaults/seeds, and persisted mutable settings until that precedence is characterized and documented.
- Keep campaign-defined resources extensible across resources, caps, trades, deals, decisions, expressions, passive effects, localization, and emojis.
- Do not depend on live Telegram, R2, CloudCube, Heroku, or developer `.env` state in automated tests.

## Target State

Pure domain modules own game calculations and validation. Small application services coordinate logical operations and return explicit results/events. A JSON store owns atomic whole-document persistence; schema migration and aggregate access are separate, and a remote-mirror port isolates R2. Telegram feature modules own routing, typed conversation state, rendering, keyboards, authorization, and notifications. A compact composition root resolves configuration and wires dependencies. Localization and resource presentation have one consistent interface.

## Phase 1 — Stabilize the Behavioral Baseline

Create fast, environment-independent evidence for the behavior that later phases must preserve.

Major work:
- Classify and resolve the 16 baseline failures against current intended behavior; repair stale fakes/expectations without masking real regressions.
- Disable external storage by default in tests and inject fake adapters in storage tests so the full suite performs no network calls.
- Add representative current and legacy JSON fixtures and characterization tests for normalization, seeding, unknown/custom keys, and import/export round trips.
- Add focused characterization for trade execution, purchases/deals, move ordering and passive effects, decisions/conditions, wars, authorization, and startup mode.
- Establish one documented test command and lightweight coverage/static checks only where they provide reliable signal on the pinned Python versions.

**Done when:**
- The full suite is green, repeatable, and does not read developer credentials or contact external services.
- High-risk gameplay, callback, persistence, and deployment contracts needed by later phases have direct tests.
- Any intentional behavior chosen while resolving drift is reflected consistently in code, tests, formatting reference, and user documentation.

## Phase 2 — Extract the Domain Rules

Make game behavior deterministic and independent of Telegram and persistence.

Major work:
- Consolidate base/extra/disabled resource access, names, defaults, labels, and conversions behind clear domain and presentation APIs.
- Extract production, caps, purchase/deal validation, trade validation/transfers, decision conditions/effects, passive-effect scheduling, war rules, and resource expressions into cohesive pure modules.
- Create a pure move resolver that applies the characterized order and returns the new state plus structured outcomes needed for audit logs and broadcasts.
- Keep naturally pure transformations as functions; introduce domain classes only for meaningful state/invariants.

**Done when:**
- Core game rules have no Telegram, environment, filesystem, or database imports and are tested directly.
- Existing handlers delegate to the extracted rules with unchanged observable behavior.
- Move resolution can be tested from input state to output state/events without mocks.

## Phase 3 — Establish the Persistence Boundary

Separate storage mechanics and compatibility policy while retaining JSON as the primary format.

Major work:
- Separate locked atomic JSON load/save, schema normalization/migrations, and aggregate-level state access.
- Replace raw nested-dictionary mutations in feature code with focused repository operations or one typed state transaction boundary.
- Make local store and remote mirror dependencies explicit and injectable; ensure a logical operation performs one atomic local commit and no unnecessary repeated R2 uploads.
- Characterize and preserve startup restore, failed-upload fallback, R2 prefixes/keys, audit-log mirroring, database import/export, and unknown-field handling.

**Done when:**
- Persistence mechanics can be tested independently from game rules and Telegram.
- Current/legacy fixtures round-trip without unintended data loss, and required migrations remain idempotent.
- Trade execution and move progression commit their complete state changes once per logical operation.
- Storage failure and restart behavior is explicit, logged, and covered with fakes.

## Phase 4 — Introduce Application Services

Give multi-step use cases explicit transactional and failure boundaries.

Major work:
- Add only the cohesive coordinators demonstrated by the audit, centered on trades, countries/purchases, decisions/wars, and move progression.
- Return typed results and notification/audit intents instead of calling Telegram from domain operations.
- Centralize clocks, ID generation, authorization inputs, audit event creation, and cache refresh where each is genuinely shared.
- Define partial-failure policy for committed state versus best-effort Telegram notifications.

**Done when:**
- Major state-changing use cases are callable without Telegram objects and have focused tests.
- Telegram handlers translate input to service calls and service results to messages rather than implementing rules.
- Each use case has an obvious commit point and explicit behavior when notification delivery fails.

## Phase 5 — Split Player-Facing Telegram Workflows

Reduce `main.py` to composition/routing while preserving the public Telegram contract.

Major work:
- Move registration/language, country, trade, and player decision flows into focused Telegram modules.
- Replace ad hoc workflow dictionaries and string handler dispatch with small typed state records and explicit transitions.
- Co-locate feature message/keyboard builders where that improves traceability, using the shared localization/resource presentation APIs.
- Preserve all existing command names, callback data, navigation, parse modes, and notification recipients.

**Done when:**
- Player-facing flows no longer depend on the monolithic routers for their internal behavior.
- Callback compatibility and full workflow transitions are covered by adapter-level tests.
- Core player features work through the composed application with no behavior regressions.

## Phase 6 — Split Admin and Sysadmin Workflows

Isolate the largest remaining Telegram state machines and operational controls.

Major work:
- Divide admin workflows by responsibility: countries/players/resources, rules/caps/effects, deals/decisions/wars, and localization/settings.
- Isolate sysadmin roles, announcements, database operations, environment export, logs, and error alerts.
- Centralize authorization guards, pagination/token handling, input prompting, and safe message-edit behavior without building a generic UI framework.
- Keep destructive confirmation, locked environment roles, audit visibility, and all current permission boundaries intact.

**Done when:**
- `main.py` is a compact composition root/router with no game or feature workflow implementation.
- Admin/sysadmin modules have focused responsibilities and adapter tests for permission and confirmation boundaries.
- The complete admin and sysadmin feature inventory remains available.

## Phase 7 — Consolidate Runtime Configuration and Presentation

Remove remaining duplicate sources of truth and stale infrastructure after feature boundaries are stable.

Major work:
- Define and implement one explicit precedence policy for environment, checked-in config, persisted settings, and runtime caches.
- Remove avoidable caches or make refresh ownership explicit.
- Make domain models presentation-free; consolidate translator invocation, resource labels/emojis, HTML rendering, and feature keyboards.
- Determine from deployment/history evidence whether CloudCube is supported; either compose it behind the storage port or remove the dead adapter, alias, tests, and environment documentation.
- Align dependency inputs/lock output, supported Python versions, README, `.env.example`, and `formatting.md` with actual behavior without unrelated upgrades.

**Done when:**
- Every mutable setting has one authoritative source and documented precedence.
- Domain/application layers do not format Telegram output or load environment variables.
- There is one intentional remote-storage abstraction with no misleading aliases or duplicate dormant implementation.
- Documentation and database formatting references match the implemented repository.

## Final Validation

- Run the full hermetic suite on the supported Python version(s), plus configured static checks, with no baseline regressions or external network access.
- Exercise application construction and both polling/webhook selection without contacting Telegram; validate the Heroku process/runtime files.
- Round-trip representative current and legacy JSON snapshots and verify R2 key/prefix behavior through fakes.
- Verify the complete feature inventory in `AUDIT.md`, including player, admin, sysadmin, localization, persistence, audit logging, and notification paths.
- Search dependency direction: domain must not import Telegram, persistence, localization, or environment modules; application services must not import Telegram.
- Inspect module/function sizes and the final dependency graph to confirm `main.py` and `Database` no longer concentrate unrelated responsibilities.
- Inspect the final diff and documentation for changed callbacks, rules, schema, defaults, permissions, deployment behavior, or removed features; any deliberate external change requires explicit approval and migration/release notes.
- Remove compatibility shims and old modules only after searches, tests, and runtime composition prove they are unused.

## Plan Maintenance

Codex may reorder, split, combine, add, or remove planned work when repository evidence justifies it.

Do not change the overall goal or hard constraints without approval. Update `STATUS.md` after material changes to the plan.
