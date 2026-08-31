# Pre-production readiness status

Program baseline: `f6f2083666d32d80200527ccd8caf4dce1552bf5` (`refactor-v2`).

Accepted Phase 1 baseline: `e1f226a180dc430e2711992776d1567cb230be4a`.

Overall state: **Phase 1 accepted; Phase 2 ready for independent acceptance**;
Phases 3–5 and Final Validation have not started.

Next phase after Phase 2 acceptance: **Phase 3 — Performance and code-efficiency
audit**.

## Phase 1 — Complete i18n coverage

Initial implementation/test commit:
`a50b9ca4d0981b6a1a9ff248c2998ae96ea7248d`.

Error-summary/helper correction commit:
`814f7936faea5847000b924235ac402b07480119`.

Delivered:

- Added every production-used English and Ukrainian locale key found by the
  repository-wide translation-call audit, including dynamic finite key families.
- Localized the remaining direct Telegram UI strings in resource-cap admin flows,
  control-decision move broadcasts, and per-recipient SysAdmin error alerts,
  including the complete human-facing update-summary wrapper.
- Localized the war-display separator found by the focused helper-built text audit;
  dynamic country names, IDs, callback data, serialized reply markup, and raw
  traceback/log data remain unchanged.
- Preserved per-language runtime overrides, shared `international.json` fallback,
  locale-specific precedence, editable/dynamic resource and country text, callback
  data, permissions, persistence, and gameplay behavior.
- Added an AST-based production i18n contract covering static keys, explicit finite
  dynamic-key inventories, direct Telegram text sinks (including straightforward
  f-string and concatenation fragments), EN/UK topology, formatter placeholders,
  shared fallback, and runtime overrides.
- Added focused Ukrainian regression coverage for resource-cap validation/results,
  selected-decision broadcasts, and SysAdmin error alerts.

Validation evidence:

- Untouched Phase 1 baseline: `284 passed in 1.77s`.
- Focused i18n/error/helper suite: `21 passed in 0.74s`.
- Final hermetic suite: `292 passed in 2.12s`.
- Locale JSON parsing: English `782`, Ukrainian `782`, shared international `24`
  scalar messages; EN/UK key topology and formatter placeholders match exactly.
- Production translation audit: zero missing static or inventoried finite dynamic
  keys in either language.
- Correction compatibility audit: no callback assignments, authorization checks,
  notification-recipient selection, duplicate suppression, exception signatures,
  traceback formatting, or size-truncation behavior changed relative to
  `7b87683e311d9413ecf85a70a28fd1150f1828d4`.
- `.venv/bin/python -m compileall -q bot` passed; all 57 production modules imported.
- Final `git diff --check` passed.

Phase 1 handoff findings addressed in Phase 2:

- Admin Panel row layout and broader help/discoverability were deliberately deferred
  so Phase 1 did not redesign menus or rewrite already-localized flows.
- Control Decision condition guidance exposed the internal helper name
  `_normalise_condition_key` and was too dense for first-time admins.

## Phase 2 — Admin discoverability and menu polish

Delivered:

- Reworked the main Admin Panel into the requested 13 coherent two-action rows,
  with all 26 existing action callbacks present exactly once and Back alone in the
  final row.
- Added a focused shared admin-help renderer and contextual EN/UK Help entry points
  for Control Decisions, Scheduled Campaign Effects, Conditional Campaign
  Modifiers, and Resource Caps.
- Kept Help callbacks inside the existing authorized feature routes. Help clears
  stale text-input handlers, preserves active drafts/selections, and returns to the
  relevant list, detail, or editor screen; expired state falls back safely.
- Replaced implementation terminology in Control Decision prompts with concise
  operator and example guidance. Documented the actual local/global/foreign/war
  condition grammar, AND semantics, matching/normalization rules, `none`, and the
  unsupported OR/arithmetic/scripting forms without changing the parser.
- Documented Control Decision lifecycle and the real optional text syntax while
  keeping the button editor preferred and reserving cross-country changes for its
  Country resources UI.
- Documented Scheduled Effect scope, targeting, start/end/interval behavior with a
  `2, 5, 8...` example, changes, eligibility, and the global-only condition subset.
- Documented Campaign Modifier targeting/eligibility, supported multiplier
  behavior and composition, transient effective values, timing via
  `global.move_number`, and intentionally did not expose `income_multiplier`.
- Documented fixed/dynamic Resource Cap composition, tightest-ratio behavior,
  Division/Ship cap multipliers, and a concrete steel/division example.
- Added regression coverage for keyboard structure/callback identity, every new
  Help route, authorization, draft preservation, stale state, EN/UK rendering,
  Telegram message size, real condition-engine examples, global-only restrictions,
  and absence of arbitrary condition semantics.
- Updated the callback-expression expectation from 257 to 268 only after all 11
  intentional Help expressions were verified as routed.

Validation evidence:

- Untouched accepted Phase 1 baseline: `292 passed in 2.16s`.
- Focused admin/help/keyboard/i18n/callback suite: `45 passed in 1.31s`.
- Final hermetic suite: `296 passed in 2.16s`.
- Phase 1 i18n contract plus architecture inventory: `11 passed in 1.10s`.
- Locale JSON parsing: English `790`, Ukrainian `790`, shared international `24`
  scalar messages; EN/UK topology and formatter placeholders match exactly.
- `.venv/bin/python -m compileall -q bot` passed; all 58 production modules
  imported.
- Final `git diff --check` passed.
- No domain condition, Scheduled Effect, Campaign Modifier, Resource Cap, or other
  gameplay implementation changed; Phases 3–5 were not started.

## Planning evidence (historical)

- Before Phase 2, `bot/keyboards.py::admin_panel_keyboard` contained two
  3-button rows, so the requested cleanup was concrete rather than cosmetic.
- The pre-Phase 2 keyboard test characterized that old Admin Panel layout.
- Control Decision and Campaign Modifier flows had partial condition guidance, but
  discoverability was inconsistent and the modifier guidance lacked copyable
  examples for an admin unfamiliar with the parser.
- Shared condition grammar is owned by `bot/domain/state_changes.py`; admin documentation must derive from that behavior rather than inventing a parallel syntax.
- There is no existing repository benchmark or end-to-end test harness found by repository search.
- `bot/main.py::build_application` provides a clean composition root suitable for higher-level tests.
- `tests/conftest.py` already removes R2 credentials from the test environment, supporting a hermetic E2E design.
- The preferred comprehensive-test design is synthetic Telegram updates through real routing/handlers with a fake Telegram transport and isolated DB state. Automating many real Telegram user accounts is explicitly not required because it would be credential/rate-limit dependent and non-hermetic.
- The eventual Telegram self-test should be SysAdmin-only and reuse the simulator core rather than invoking pytest from a handler.

## Program sequence

1. Phase 1 — Complete i18n coverage: accepted.
2. Phase 2 — Admin discoverability and menu polish: ready for independent
   acceptance.
3. Phase 3 — Performance/code-efficiency audit with benchmarks before optimization.
4. Phase 4 — Whole-system E2E simulation and benchmark harness.
5. Phase 5 — SysAdmin self-test button using the isolated simulator.
6. Final Validation — final pre-production checks after Phases 1–5 are accepted.

Do not start later phases early unless required to make the current phase correct and testable.
