# Pre-production readiness status

Program baseline: `f6f2083666d32d80200527ccd8caf4dce1552bf5` (`refactor-v2`).

Accepted Phase 1 baseline: `e1f226a180dc430e2711992776d1567cb230be4a`.

Accepted Phase 2 baseline: `89b811f341b9864515d9b8ad389523f7359b1b89`.

Accepted Phase 3 baseline: `d602e0cd816120cd5a9bf634bc22901defcb1474`.

Overall state: **Phases 1–3 accepted; Phase 4 ready for independent acceptance**;
Phase 5 and Final Validation have not started.

Next phase after Phase 4 acceptance: **Phase 5 — SysAdmin self-test button**.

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

## Phase 3 — Performance and code-efficiency audit

Implementation, regression coverage, and reproducible benchmark commit:
`58f6e77890bf5a6988c09fd11233efaf0f6e69bf`.

### Environment and method

- Machine: AMD Ryzen 9 3900X (12 cores / 24 logical CPUs), Linux
  `7.0.0-30-generic` x86_64, CPython `3.12.3` / GCC `13.3.0`, glibc `2.39`.
- Timer: `time.perf_counter_ns()`; focused profiles used `cProfile`; peak
  allocation observations used `tracemalloc`.
- Reproducible command: `.venv/bin/python scripts/phase3_benchmark.py`.
  Focused profiles use `--profile resolve_move`, `--profile modifiers`, or
  `--profile scheduled_effects`; `--quick` is a shorter smoke run.
- Every ordinary timing used programmatically generated state and a temporary
  directory. The benchmark removes all R2 environment variables in-process; no
  live R2 or Telegram call is made. State reset/copy preparation needed only to
  make iterations equivalent occurs outside the timed interval.
- Fast pure operations used 5 warm-ups plus 31 measurements; load, pure move,
  and Scheduled Effect operations used 3 plus 15; fsync/committed operations
  used 3 plus 9. Results below are median and nearest-rank p95. The direct save
  phase breakdown used 9 sequential measurements, and the deliberately slow
  fake mirror used 1 warm-up plus 7 measurements.
- The small scenario is 5 countries / 10 players / 20 Campaign Modifiers / 3
  Scheduled Effects / 2 trades / 1 war (`18,546` compact JSON bytes). The
  representative scenario is 25 countries / 50 players / 100 modifiers / 15
  effects / 12 trades / 8 wars (`91,254` bytes). Both include realistic base and
  extra resources, fixed and ratio caps, Control Decisions, selections/history,
  deals, trade history, country descriptions, static modifiers, globals, and
  disabled resources. No committed game fixture or Telegram E2E harness was
  created.

### Baseline and post-change timings

All entries are milliseconds as `median / p95`. The baseline is the untouched
accepted Phase 2 head `89b811f`; post-change uses the identical scenario and
iteration method at `58f6e77`.

| Representative operation | Baseline | Post-change |
| --- | ---: | ---: |
| Database construction/load + normalization | 7.85 / 8.39 | 8.09 / 9.86 |
| `Database.snapshot()` | 2.30 / 2.66 | 2.31 / 2.68 |
| One equivalent full-state `deepcopy` | 2.25 / 2.32 | 2.27 / 2.40 |
| JSON serialization | 2.97 / 3.29 | 2.95 / 3.00 |
| Local atomic JSON save, mirror disabled | 4.47 / 4.58 | 4.58 / 4.72 |
| Pure `resolve_move()` | 309.62 / 330.23 | 128.48 / 143.24 |
| `MoveService.progress()` including commit | 327.44 / 343.26 | 141.65 / 155.26 |
| `resolve_all_effective_modifiers()` | 130.34 / 136.12 | 38.67 / 39.15 |
| Scheduled Effect resolution/application | 40.42 / 54.57 | 40.68 / 54.48 |
| Cap enforcement on all countries | 0.483 / 0.566 | 0.478 / 0.490 |
| Global resource adjustment including commit | 141.60 / 143.32 | 49.60 / 50.35 |
| Trade execution including commit | 140.74 / 142.76 | 48.73 / 62.46 |
| Building construction/purchase including commit | 14.58 / 14.74 | 12.64 / 12.85 |
| Deal purchase including commit | 9.36 / 9.55 | 9.44 / 10.48 |
| Large country presentation | 0.386 / 0.475 | 0.383 / 0.476 |
| Trade presentation | 0.012 / 0.013 | 0.012 / 0.013 |

Post-change medians at the small and representative sizes show the expected
bounded scaling rather than a fixed-size-only result:

| Operation | 5 countries | 25 countries |
| --- | ---: | ---: |
| Load + normalization | 2.26 | 8.09 |
| Snapshot | 0.477 | 2.31 |
| Local atomic save | 1.43 | 4.58 |
| Pure move | 8.20 | 128.48 |
| All-country modifier resolution | 2.27 | 38.67 |
| Scheduled Effects | 1.72 | 40.68 |
| All-country cap enforcement | 0.097 | 0.478 |
| Global resource adjustment + commit | 4.93 | 49.60 |
| Trade execution + commit | 4.96 | 48.73 |
| Building purchase + commit | 3.28 | 12.64 |
| Deal purchase + commit | 2.47 | 9.44 |

### Profiler and persistence findings

- Before optimization, five representative modifier passes made `25,000`
  `CampaignModifier.from_mapping()` calls and 5.43 million total profiled calls;
  definition normalization/model construction was repeated for every country.
  Afterward the same work makes `500` model calls (100 per pass), 1.82 million
  total calls, and spends only 0.026 profiled seconds across definition
  preparation rather than 0.631 seconds. Condition evaluation count and order
  are unchanged and now dominate the remaining 38.67 ms median.
- Five profiled pure moves fell from 15.37 million calls / 5.386 profiled seconds
  to 8.17 million / 2.412 seconds. Absolute cProfile timings include profiler
  overhead; the benchmark table is the wall-time comparison.
- The representative pure move performs the required source, pre-production,
  and pre-cap copies plus one evaluation snapshot for each of 15 due Scheduled
  Effects. The full service path also performs the database snapshot, commit
  working copy, and defensive commit-return copy. Despite those 21 whole-state
  copies, peak traced allocation is about `1,054,535` bytes and the defensive
  return copy costs a measured 2.31 ms median. Snapshot isolation and rollback
  semantics therefore remain intact.
- Scheduled Effect profiling attributes almost all profiled time to the
  per-effect evaluation snapshots. At 40.68 ms median / 54.48 ms p95 for 15 due
  effects, this is not an operational problem and preserves the guarantee that
  all targets of one effect evaluate against one pre-effect state.
- Representative local save phase medians are 4.03 ms for JSON encoding/write,
  0.014 ms for flush, 0.486 ms for fsync, and 0.067 ms for atomic replacement;
  total median is 4.62 ms. The post-run total p95 was 7.27 ms due to one fsync
  outlier, not CPU work.
- Move, global adjustment, trade execution, building purchase, and deal purchase
  each invoke exactly one local full save and one fake-mirror upload. No repeated
  persistence was found in these representative mutations.
- A configured admin's first `/start` was the concrete exception: on the
  representative state it performed two local saves and took 33.15 ms median
  even with fallback-password persistence disabled. The post-change path performs
  one save and takes 29.12 ms median; the regression test also covers the normal
  fallback-password write in the same batch.
- A fake mirror that deliberately sleeps for 25 ms raises representative save
  median from 4.58 ms locally to 29.96 ms and is invoked synchronously. R2 is
  likewise called synchronously by both `JsonStore` and the timed `R2LogHandler`.
  A slow or unavailable network can therefore block the Telegram event loop for
  its network latency even though the local operation is small.

### Bounded optimizations

1. `resolve_all_effective_modifiers()` now validates/builds immutable modifier
   models and resolves configured target names once per all-country pass. It
   retains the same strict model validation, first-duplicate-wins behavior,
   case-insensitive country matching, enabled/condition filtering, deterministic
   ID ordering, static multiplier composition, transient result lifetime, and
   caller-supplied definition behavior. There is no persistent cache. A focused
   regression compares the all-country result to the existing single-country
   resolver for all/selected/one/stale/duplicate/invalid definitions and proves
   one model-construction attempt per raw definition. This reduced representative
   all-country modifier time by 70%, pure move by 59%, and committed move by 57%.
2. The synchronous database portion of `/start` now uses the existing
   rollback-aware `Database.batch_update()`. Role detection, fallback-password
   persistence, player creation, persisted admin role, recovered country
   assignment, and name refresh remain one pre-`await` transition, producing one
   local/mirror write rather than two or three. Focused registration/persistence
   coverage asserts the one-write boundary.

No JSON schema, gameplay rule, callback, UI/i18n, dependency, deployment,
durability, or notification-recipient behavior changed.

### Code-efficiency and async audit

- Production contains 59 Python modules, 27,595 physical lines, and 25,533
  nonblank/non-comment lines. The largest files remain
  `telegram/admin_countries.py` (4,816 lines), `admin_decisions.py` (1,888),
  `admin_economy.py` (1,645), and `admin_localization.py` (1,533). The largest
  functions are workflow state machines: `_apply_resource_adjustment` (607
  lines), `_admin_control_decisions` (601), and `_admin_extra_resources` (439).
  They are maintainability hotspots, but profiling did not make them runtime
  hotspots, and splitting them solely for line count would be a speculative,
  high-callback-risk refactor.
- A static import-graph walk found 57 of 59 production module nodes reachable
  from `bot.main`; the remaining two nodes are package `__init__.py` modules.
  The callback/command architecture inventory still proves
  all 268 callback expressions and complete Admin/SysAdmin command routing. No
  dead production module or route was proven.
- A conservative AST definition/reference and unused-import scan was reconciled
  against alias imports, re-exports, handler composition, tests, and history.
  It found small compatibility/test-only helpers and two stale local import aliases,
  but no expensive dead path. Removing those has no measurable benefit and was
  deliberately left out of the performance diff.
- Async handlers call synchronous database methods. Local snapshots, saves, and
  the optimized CPU paths are bounded below roughly 156 ms p95 in the deliberately
  dense representative scenario, so mechanically moving every operation to a
  thread is not justified. Remote database and audit-log mirroring remain an
  event-loop risk because real network latency is unbounded.

### Intentionally deferred

- Remote mirroring was not moved to a background worker/thread. A correct change
  must preserve local-authoritative durability, upload ordering, best-effort error
  handling, shutdown behavior, and concurrency semantics across database and
  audit-log mirrors; that is not a small Phase 3 optimization. The measured
  synchronous risk should be addressed as a focused operational-reliability task.
- No condition/resource index was added. After pass-local modifier preparation,
  realistic all-country resolution is 38.67 ms median. Persistent or invalidated
  indexes would add state-lifetime complexity for no current production need.
- Scheduled Effect and transaction copies were not weakened. Their measured time
  and memory are comfortable at representative scale, while the accepted snapshot
  guarantees are behaviorally important.
- Large admin workflow modules were not split, dead-code cleanup was not expanded,
  and the trade path was not specialized to resolve only two countries. Their
  current timings are comfortable and a broader rewrite would be speculative.

### Validation evidence

- Untouched accepted Phase 2 baseline: `296 passed in 2.17s`.
- Focused Campaign Modifier, Scheduled Effect, application service, Resource Cap,
  and domain suite: `90 passed in 0.51s`.
- Focused registration and persistence suite: `34 passed in 0.39s`.
- Final hermetic suite: `297 passed in 2.19s`.
- Phase 1 i18n contract plus callback/architecture inventory: `11 passed in
  1.09s`; 268 callback expressions and complete Admin/SysAdmin routes remain
  unchanged.
- Locale/config/JSON validation: 7 repository JSON files parsed; `BotConfig`
  accepted `config.json`; English `790`, Ukrainian `790`, and shared international
  `24` scalar messages.
- `.venv/bin/python -m compileall -q bot scripts` passed; all 58 production
  submodules imported.
- Full pre/post benchmark and all three focused cProfile commands completed with
  remote mirroring disabled; persistence counts and peak allocations are included
  above.
- Implementation commit staged diff check and final `git diff --check` passed.

Phase 3 was independently accepted at
`d602e0cd816120cd5a9bf634bc22901defcb1474`.

## Phase 4 — Whole-system E2E simulation and benchmark harness

Delivered:

- Added `tests/data/e2e_game_initial.json`, a deterministic current JSON database
  with 25 countries, 50 EN/UK players, Admin/SysAdmin roles, base and extra
  resources, static modifiers, fixed and ratio caps, Control Decisions, Scheduled
  Campaign Effects, Conditional Campaign Modifiers, deals, active/history trades,
  globals, and active war bookkeeping.
- Added the reusable, pytest-independent `bot.diagnostics.game_simulation` core.
  It accepts explicit fixture/work paths, copies the source fixture, constructs an
  isolated counting database, raises on invariant failure, and returns a structured
  report with per-operation/per-move nanosecond timings, operation/save counts,
  fixture hash, stable final projection, and final projection digest.
- Made remote-mirror selection explicit at the `Database` boundary: omitting
  `remote_mirror` retains normal `R2Storage.from_env()` production discovery, while
  explicitly passing `None` disables it. The simulator always passes `None` and an
  explicit working path, so real R2 credentials and the active `DATA_PATH` cannot
  be selected accidentally.
- Exercised real application services for purchases, trades, decisions/wars, moves,
  persistence, caps, Scheduled Effects, and Campaign Modifiers. The scenario uses
  three moves plus a save/reload boundary, a failed and successful Decision,
  one/selected/all/global schedules, condition-based activation/deactivation,
  static × conditional modifier composition, actual building/deal charges, a fully
  signed standard trade, and dynamic cap enforcement.
- Exercised real top-level `start`, `handle_callback`, and `handle_text_message`
  routing with actual PTB `Update`, `User`, `Message`, and `CallbackQuery` objects
  bound to a recording no-network Bot transport. The 14-update route covers EN and
  UK `/start`/country presentation, Main → country, Main → Admin, admin resource
  adjustment through callbacks plus text input, failed/successful Control Decision
  callbacks, a building purchase, and a deal quantity workflow.
- Added regressions for current fixture topology, repeatability, exact final
  resource/effect accounting, unchanged source fixture bytes/hash, explicit R2
  isolation under convincing credentials, untouched active database bytes, and
  preservation of ordinary production R2 auto-discovery.
- Added `.venv/bin/python scripts/run_game_simulation.py` using the same simulator
  core, with concise PASS/FAIL benchmark output and optional `--json` or retained
  `--work-directory` output. Documented it in `README.md`.
- Did not add a SysAdmin self-test entry/button or any Phase 5 behavior.

Deterministic result and representative local benchmark:

- Stable final projection digest:
  `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`.
- Fixture SHA-256:
  `fb448432abf85aa09ca6d6af8622eb7022469fc084e1d2a0f3edf97d0d691b83`.
- Final move/tension: move `4`, tension `6`; exact focused country, Decision,
  Scheduled Effect, war, trade, deal, and modifier invariants are asserted in both
  the core and regression test.
- Representative CLI run: total `178.86 ms`, initial load `3.34 ms`, Telegram
  routing `94.95 ms`, admin portion `18.55 ms`, building purchase `9.19 ms`, deal
  purchase `5.70 ms`, standard trade `26.67 ms`, reload `2.80 ms`; moves 1–3 were
  `11.60 / 12.89 / 12.54 ms`. These are observations, not CI thresholds.
- Counts: 19 local database saves, 14 Telegram updates, 60 Scheduled Effect target
  applications, 75 condition skips, 4 trade signatures, 1 standard trade execution,
  0 remote downloads, and 0 remote uploads.

Validation evidence:

- Untouched accepted Phase 3 baseline: `297 passed in 2.22s`.
- Focused simulation suite: `4 passed in 0.78s`.
- Focused persistence/R2/simulation suite: `33 passed in 0.81s`.
- Final hermetic suite: `301 passed in 2.58s`.
- Phase 1 i18n contract, callback/architecture inventory, and Phase 4 simulation:
  `15 passed in 1.64s`.
- `.venv/bin/python -m compileall -q bot scripts` passed; all repository JSON,
  including the committed E2E database, parsed successfully.
- Standalone CLI and `--json` modes completed with PASS; `git diff --check` passed.

**Phase 4 is ready for independent acceptance. Stop here; do not begin Phase 5
until Phase 4 is accepted.**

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
2. Phase 2 — Admin discoverability and menu polish: accepted.
3. Phase 3 — Performance/code-efficiency audit: ready for independent acceptance.
4. Phase 4 — Whole-system E2E simulation and benchmark harness: next after Phase
   3 acceptance.
5. Phase 5 — SysAdmin self-test button using the isolated simulator.
6. Final Validation — final pre-production checks after Phases 1–5 are accepted.

Do not start later phases early unless required to make the current phase correct and testable.
