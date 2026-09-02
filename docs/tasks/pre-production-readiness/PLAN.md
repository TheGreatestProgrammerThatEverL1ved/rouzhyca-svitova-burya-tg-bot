# Pre-production UX, Diagnostics, and Performance Readiness

## Goal

Prepare the bot for production operation by finishing user-facing localization, making admin workflows self-explanatory and visually consistent, auditing performance/code efficiency, and adding a deterministic whole-system simulation/benchmark that can run without touching a live game.

This is a bounded post-refactor readiness program. It must not reopen the completed architecture refactor or change gameplay merely for cleanup.

Baseline: `f6f2083666d32d80200527ccd8caf4dce1552bf5` on `refactor-v2`.

## Hard constraints

1. Preserve accepted gameplay, persistence, callback/permission, notification, and JSON/R2 semantics unless a concrete bug is proven.
2. All normal user-visible Telegram text must resolve through i18n. English literals may remain only as defensive code fallbacks where useful; they must not be the normal path for Ukrainian users.
3. English and Ukrainian locale coverage must stay structurally consistent for production-used keys. Shared `international.json` keys remain valid where language-neutral.
4. Admin guidance must describe the syntax the domain actually accepts; do not invent a second parser or documentation-only syntax.
5. The Admin Panel should use at most two action buttons per row. The Back button must be the only button in its row. Preserve existing callback identities unless a deliberate UX change requires otherwise.
6. Optimization work must be evidence-driven. Profile/benchmark first; do not rewrite code merely to reduce line count or chase speculative micro-optimizations.
7. Automated diagnostics must be hermetic: no live Telegram, Cloudflare R2, Heroku, or production database access.
8. The comprehensive simulation must use an isolated deterministic database fixture committed under `tests/data/`; copy/load it into a temporary or otherwise isolated runtime state for each run. Never mutate the committed fixture in-place.
9. Diagnostic/self-test runs must never upload their database to R2 or replace/mutate the active game database.
10. A Telegram-triggered self-test must be SysAdmin-only, safe against concurrent repeated runs, and must not block the bot event loop for an unbounded period.
11. Do not require automation through real Telegram user accounts. Comprehensive tests should exercise the real application/router/handlers with synthetic Telegram updates and a fake transport where practical. A live multi-account Telegram test would be non-hermetic and credential/rate-limit dependent.
12. No new framework, plugin system, generic UI DSL, benchmark dependency, or test architecture unless repository evidence shows it is necessary.

## Current condition syntax to document, not redesign

The current shared domain grammar in `bot/domain/state_changes.py` supports:

- comparisons: `>`, `>=`, `<`, `<=`, `==`, `!=`;
- numeric literals;
- local resources/extra resources by name, e.g. `happiness >= 100`;
- globals as `global.<name>`, e.g. `global.tension >= 5`;
- another country's resource as `<country>.<resource>`, with country matching case-insensitive, e.g. `France.money < Germany.money`;
- war bookkeeping: `at war` and `at war with <country>`;
- global-only conditions only use numeric/global operands.

Admin help must use real examples and explain where a specific feature accepts only a subset of this grammar.

---

## Phase 1 — Complete i18n coverage

### Purpose

Eliminate production user-facing strings that bypass localization or fall back to English because locale keys are missing.

### Required outcome

- Audit all production Telegram modules, keyboard/presentation helpers, registration, admin/sysadmin flows, error messages, and user-visible notifications.
- Move hard-coded user-facing prose/button labels into the existing translation system.
- Fill missing EN/UK locale entries for every production-used key; keep `international.json` only for genuinely shared/language-neutral values.
- Preserve dynamic game data, emoji-only markers, IDs, timestamps, resource/country names, and internal logs/errors where translation is not applicable.
- Do not treat English `default=` literals alone as localization. The corresponding production-used key should exist in locales so Ukrainian users do not normally receive the English fallback.
- Add durable tests that catch missing production translation keys and obvious literal user-facing Telegram strings without producing a brittle false-positive-heavy static analyzer.
- Preserve editable text override behavior.

### Done when

- No known user-visible production path is hard-coded to English.
- EN/UK production key coverage is validated automatically.
- Existing locale overrides still work.
- Full hermetic suite passes.

---

## Phase 2 — Admin discoverability and menu polish

### Purpose

Make admin functionality understandable to an operator who does not know the code and make the main Admin Panel visually consistent.

### Required outcome

- Rework the main Admin Panel into coherent two-button rows; Back remains alone on the final row.
- Preserve callbacks and authorization.
- Add concise, localized in-bot help for non-obvious admin concepts, especially:
  - Control Decision conditions and resource/global/cross-country change syntax;
  - Scheduled Campaign Effect targeting, schedule, conditions, and changes;
  - Conditional Campaign Modifier targeting, supported modifiers, multiplier composition, and conditions;
  - resource-cap semantics where the current UI is not self-explanatory.
- Prefer a small shared Admin Help surface plus contextual `Help` buttons/links from the relevant flows instead of duplicating long instructions across every prompt.
- Help text must include copyable examples from the actual supported grammar and clearly distinguish local, global, foreign-country, and war conditions.
- Audit nearby admin labels/headings for clarity and grouping, but do not redesign every workflow or change player-side UX that is already clear.
- Keep all new help/UI text in i18n and covered by the Phase 1 contract.

### Done when

- Main Admin Panel has no row with more than two action buttons and Back is alone.
- A new admin can discover the accepted condition/change syntax from inside the bot without reading source code.
- Relevant wizard help is reachable without abandoning the current workflow.
- Full hermetic suite passes.

---

## Phase 3 — Performance and code-efficiency audit

### Purpose

Establish whether the current post-refactor code has meaningful performance or accidental-complexity problems before production-scale games.

### Required outcome

- Follow `docs/agents/AUDITING.md` and inspect repository-wide hot paths and large modules with evidence.
- Establish reproducible local benchmark measurements representative of about 25 countries / 50 players, especially:
  - database load/normalization and save/serialization;
  - one complete move;
  - modifier/effect resolution;
  - cap enforcement/global resource adjustment;
  - representative trade/admin operations;
  - large admin/player rendering where material.
- Identify algorithmic repeated work, avoidable deep copies/normalizations, excessive persistence, blocking I/O in async handlers, or genuinely dead/unnecessary code.
- Make only bounded optimizations with measurable or clearly demonstrated benefit and regression coverage.
- Record baseline and post-change timings in the task status; do not commit machine-specific performance thresholds that are too brittle for CI unless evidence supports a generous upper bound.

### Done when

- There is an evidence-backed performance/complexity audit.
- Proven material issues are fixed or explicitly recorded with rationale for deferral.
- No speculative rewrite was introduced.
- Full hermetic suite passes.

---

## Phase 4 — Whole-system E2E simulation and benchmark harness

### Purpose

Add a deterministic test above the unit/module level that exercises a realistic game across feature boundaries and reports execution timings.

### Required outcome

- Add a committed initial scenario database under `tests/data/` representing roughly 25 countries and 50 players, with enough configuration to exercise the supported feature families.
- Each run starts from a fresh isolated copy/state; source fixture remains unchanged.
- R2/remote mirrors are disabled/absent by construction.
- Build a deterministic simulation covering the major end-to-end product paths, including as applicable:
  - registration/role assumptions needed by the test;
  - country/resource administration;
  - base modifiers and resource caps;
  - Control Decisions;
  - Scheduled Campaign Effects;
  - Conditional Campaign Modifiers;
  - construction/purchases;
  - trades/deals;
  - wars as bookkeeping conditions;
  - multiple move progressions;
  - persistence round-trip/reload;
  - representative player/admin rendering/routing.
- Exercise real Telegram application routing/handlers with synthetic `Update`/callback/message objects and fake bot transport where practical, rather than calling only domain functions.
- Do not attempt to control real Telegram user accounts.
- Produce a concise benchmark result: total duration plus useful per-phase/per-move timings and operation counts.
- The test must fail on incorrect final invariants, not merely finish without exceptions.
- Provide one documented local command to run the E2E/benchmark independently from the normal fast unit suite.

### Done when

- The whole-game simulation is deterministic and repeatable.
- It never touches production JSON or R2.
- It crosses real application/Telegram boundaries where practical.
- It validates meaningful final state and reports timings.
- Full hermetic suite remains green.

---

## Phase 5 — SysAdmin self-test button

### Purpose

Expose the safe simulation/benchmark as an operational diagnostic without turning production into a test runner for pytest.

### Required outcome

- Add a localized SysAdmin-only diagnostic entry/button such as `Run self-test`.
- Require explicit confirmation and clearly state that the live database will not be touched.
- Reuse the Phase 4 deterministic simulator/benchmark core; do not import pytest or execute the test suite from the Telegram handler.
- Run CPU/blocking simulation work off the asyncio event loop (for example through an appropriate thread boundary) with a bounded timeout or other safe completion guard.
- Prevent concurrent duplicate self-test runs in the same bot process.
- Report pass/fail, scenario size, total duration, and useful timing summary back to the SysAdmin.
- The diagnostic database remains isolated and has no R2 mirror.
- Failure must leave the real bot/database untouched and produce a useful localized error/report.

### Done when

- One SysAdmin button can safely run the isolated whole-game diagnostic and benchmark.
- Normal admins/players cannot invoke it.
- The bot remains responsive while it runs.
- Production game state and R2 are provably untouched.
- Full hermetic suite passes.

---

## Final pre-production validation

After Phases 1–5 are independently accepted:

- run the full hermetic suite, E2E simulation, compile/import/JSON/i18n checks, callback/route inventory checks, and `git diff --check`;
- audit user-visible strings for remaining English-only/hard-coded paths;
- audit Admin/SysAdmin keyboard row layouts and help reachability;
- verify the diagnostics feature cannot mutate active DB/R2 and is correctly authorization-gated;
- compare the final cumulative diff against this baseline for scope creep;
- verify no gameplay semantics changed unintentionally;
- retire this task plan/status after independent final acceptance unless some part becomes durable product documentation.
