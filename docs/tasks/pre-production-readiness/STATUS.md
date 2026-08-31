# Pre-production readiness status

Program baseline: `f6f2083666d32d80200527ccd8caf4dce1552bf5` (`refactor-v2`).

Phase 1 baseline: `1418328275d747a2af972e0e8e31380019922318`.

Overall state: **Phase 1 ready for independent acceptance**; Phases 2–5 and
Final Validation have not started.

Next phase: **Phase 2 — Admin discoverability and menu polish**.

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

Deferred UX findings for Phase 2:

- Admin Panel row layout and broader help/discoverability remain as planned; Phase 1
  deliberately did not redesign menus or rewrite already-localized flows.
- Existing Control Decision condition guidance exposes the internal helper name
  `_normalise_condition_key` and is too dense for first-time admins. Rework it with
  concise, copyable examples alongside the other Phase 2 guidance improvements.

## Evidence gathered during planning

- `bot/keyboards.py::admin_panel_keyboard` currently contains two 3-button rows, so the requested two-buttons-per-row cleanup is concrete rather than cosmetic speculation.
- `tests/test_keyboards.py` currently characterizes that Admin Panel layout and will need intentional updates in Phase 2.
- Control Decision and Campaign Modifier flows contain partial condition guidance, but discoverability is inconsistent and Campaign Modifier guidance does not show enough copyable examples for an admin unfamiliar with the parser.
- Shared condition grammar is owned by `bot/domain/state_changes.py`; admin documentation must derive from that behavior rather than inventing a parallel syntax.
- There is no existing repository benchmark or end-to-end test harness found by repository search.
- `bot/main.py::build_application` provides a clean composition root suitable for higher-level tests.
- `tests/conftest.py` already removes R2 credentials from the test environment, supporting a hermetic E2E design.
- The preferred comprehensive-test design is synthetic Telegram updates through real routing/handlers with a fake Telegram transport and isolated DB state. Automating many real Telegram user accounts is explicitly not required because it would be credential/rate-limit dependent and non-hermetic.
- The eventual Telegram self-test should be SysAdmin-only and reuse the simulator core rather than invoking pytest from a handler.

## Program sequence

1. Phase 1 — Complete i18n coverage: ready for independent acceptance.
2. Phase 2 — Admin discoverability and menu polish.
3. Phase 3 — Performance/code-efficiency audit with benchmarks before optimization.
4. Phase 4 — Whole-system E2E simulation and benchmark harness.
5. Phase 5 — SysAdmin self-test button using the isolated simulator.
6. Final Validation — final pre-production checks after Phases 1–5 are accepted.

Do not start later phases early unless required to make the current phase correct and testable.
