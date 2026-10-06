# Pre-production readiness status

Program baseline: `f6f2083666d32d80200527ccd8caf4dce1552bf5` (`refactor-v2`).

Current 1910 release preparation extends these diagnostics; see
[the current status](../1910-features/STATUS.md) and
[whole-system coverage](../../diagnostics/WHOLE_SYSTEM_COVERAGE.md). The evidence
below is the historical pre-production-readiness checkpoint.

Accepted Phase 1 baseline: `e1f226a180dc430e2711992776d1567cb230be4a`.

Accepted Phase 2 baseline: `89b811f341b9864515d9b8ad389523f7359b1b89`.

Accepted Phase 3 baseline: `d602e0cd816120cd5a9bf634bc22901defcb1474`.

Accepted Phase 4 baseline: `5a6cf901e4a04c5c9d4da9198ecb7335dd2aa6d4`.

Accepted Phase 5 baseline: `9d54bf1465006fde4df29e15885b9591c812c4cf`.

Final Validation i18n correction:
`0ac818b` (`fix: localize indirect admin resource labels`).

Accepted R2 operational-reliability correction:
`55b22a58236e4fd4e620a82bea0a57036d535676`
(`fix: mirror R2 uploads off update thread`).

Final Validation baseline:
`fd2320977605010f0b95bfe7464d4ea6d6500de5` (`refactor-v2`).

Overall state: **Phases 1–5 and the focused R2 operational-reliability
correction are accepted. Final pre-production validation: PASS. The complete
pre-production-readiness program is COMPLETE and ready for independent final
acceptance.**

No deployment, merge, schema migration, gameplay change, or additional refactor
was performed by Final Validation. `PLAN.md` and this status are preserved for
one final independent review.

## Final pre-production validation — PASS

Validation started from a clean worktree at the exact required head
`fd2320977605010f0b95bfe7464d4ea6d6500de5`, matching `origin/refactor-v2`.
The accepted R2 correction was inspected independently rather than accepted from
the earlier status claims. No concrete correctness, durability, ordering, i18n,
gameplay, authorization, isolation, or performance defect was found, so no
production code was changed.

### Exact commands and results

Fresh hermetic baseline:

```text
.venv/bin/python -m pytest -q
```

Result: `329 passed in 3.76s`.

Focused persistence, R2, audit, shutdown, diagnostics-isolation, and compatibility
surface:

```text
.venv/bin/python -m pytest -q tests/test_remote_mirroring.py tests/test_r2_storage.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_logging_utils.py tests/test_player_adapters.py tests/test_game_simulation.py tests/test_sysadmin_self_test.py
```

Result: `68 passed in 1.64s`. The suite proves local atomic authority; non-blocking
database and audit callers; one serialized latest-only worker per configured
object; bounded active/pending state under 75 writes; newest-generation
convergence; false/raised failure recovery; no local rollback; coherent rollover;
successful and bounded-failure PTB drains; startup fallback; explicit boto
timeouts/retries; and zero R2 discovery, worker, upload, or download activity in
the explicitly isolated simulator and SysAdmin PASS/FAIL paths.

Cumulative i18n, callback, command, architecture, Admin UX, authorization, and
SysAdmin diagnostic contracts:

```text
.venv/bin/python -m pytest -q tests/test_i18n_contract.py tests/test_phase6_architecture.py
.venv/bin/python -m pytest -q tests/test_admin_help.py tests/test_keyboards.py tests/test_tradable_resources.py tests/test_resource_caps.py tests/test_admin_authorization_boundaries.py tests/test_main_roles_rules.py
.venv/bin/python -m pytest -q tests/test_sysadmin_self_test.py tests/test_player_adapters.py tests/test_game_simulation.py
```

Results: `12 passed in 1.59s`, `32 passed in 0.46s`, and `28 passed in 1.46s`.
All 271 callback expressions retain the accepted fingerprint and the complete
Admin/SysAdmin command inventories are routed. The Admin Panel remains 13
two-action rows plus Back alone; the SysAdmin Panel remains six two-action rows
plus Back alone. Control Decision, Scheduled Effect, Conditional Modifier, and
Resource Cap Help remains reachable with real grammar examples and preserved
draft/selection state. The self-test coverage proves authorization, confirmation,
prompt callback return, ordinary-route responsiveness, duplicate rejection,
post-timeout guard retention, PASS/FAIL ordering, live-state and RuntimeConfig/I18n
isolation, and exactly zero simulator remote activity.

Standalone whole-system simulation and fixture check:

```text
.venv/bin/python scripts/run_game_simulation.py
.venv/bin/python scripts/run_game_simulation.py
sha256sum tests/data/e2e_game_initial.json
```

Results: PASS at `182.81 ms` and `187.62 ms`. Both runs retained 25 countries,
50 players, three moves, 19 local saves, 14 synthetic Telegram updates, 60 applied
and 75 skipped Scheduled Effect targets, zero remote downloads/uploads, and digest
`e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`.
The fixture remained unchanged at
`fb448432abf85aa09ca6d6af8622eb7022469fc084e1d2a0f3edf97d0d691b83`.
Assertions cover representative real Telegram routing, persistence reload,
failed/successful Control Decisions, country/global Scheduled Effects,
Conditional Modifier composition/deactivation, construction, deal purchase,
signed standard trade, fixed/dynamic caps, and war-condition transitions.

Standalone full Phase 3 benchmark:

```text
.venv/bin/python scripts/phase3_benchmark.py
```

It completed in full mode with R2 disabled. Representative 25-country / 50-player
medians / p95 were:

| Operation | Current ms median / p95 |
| --- | ---: |
| Database load + normalization | 8.351 / 8.735 |
| Local atomic save | 4.715 / 5.796 |
| Pure move | 132.751 / 152.027 |
| Committed move | 146.417 / 167.352 |
| All-country Campaign Modifiers | 39.493 / 40.622 |
| Scheduled Effects | 42.443 / 59.508 |
| All-country cap enforcement | 0.499 / 0.557 |
| Global adjustment + commit | 50.921 / 52.416 |
| Trade execution + commit | 50.139 / 67.813 |
| Building purchase + commit | 14.064 / 15.003 |
| Deal purchase + commit | 10.093 / 12.663 |
| Large country render | 0.395 / 0.502 |
| Trade render | 0.013 / 0.013 |

The 25 ms fake-remote mutation caller measured `5.059 / 5.314 ms`, coalesced
eight rapid saves into three uploads, and drained successfully. Each isolated
move/global/trade/building/deal mutation retained exactly one local save and one
eventual upload. Campaign Modifier preparation remains once per definition per
all-country pass. The results remain in the accepted performance class and show
no material CPU, file-copy, or remote-latency regression.

Structural commands:

```text
.venv/bin/python -m compileall -q bot scripts
# import every module found by pkgutil.walk_packages(bot.__path__, "bot.")
# json.loads() every path returned by: git ls-files '*.json'
# bot.config.load_config(Path("config.json"))
# top-level AST import-graph cycle check over every bot Python module
git diff --check f6f2083666d32d80200527ccd8caf4dce1552bf5..HEAD
git diff --check
```

Results: compile passed; all 61 discoverable production submodules imported;
all 8 checked-in JSON files parsed; `BotConfig` accepted `config.json`; locale
scalar counts remain English `800`, Ukrainian `800`, and shared `24`; the
62-node / 321-edge production top-level import graph has no cycles; and both
diff checks passed.

### Final audit findings

- EN/UK locale topology and formatter arguments match. Normal Telegram prose and
  buttons remain localized, including the earlier indirect resource-label fixes.
  New R2/shutdown text is confined to technical logging and documentation; no
  new user-visible English path was introduced.
- `bot.main` remains composition, startup, shutdown, and top-level routing only.
  Domain/application remain Telegram-independent, diagnostics do not enter normal
  production composition, sequential PTB update processing remains
  `application.concurrent_updates == 1`, and no bot-wide concurrency was added.
- The R2 worker inspection found no stale-generation overwrite path, mutable-source
  upload, snapshot-file collision, unbounded pending queue, unobserved storage
  exception, or production worker leak. Local JSON replacement precedes best-effort
  snapshot submission, uploads are serialized, later commits replace only the
  pending generation, retries retain the newest dirty state, and bounded shutdown
  cannot be held indefinitely by a blocked daemon upload.
- The cumulative production diff from
  `f6f2083666d32d80200527ccd8caf4dce1552bf5` is limited to accepted i18n/help and
  menu work, measured pass-local modifier and registration batching optimizations,
  deterministic isolated diagnostics/self-test, and asynchronous bounded remote
  reliability. No dependency/deployment metadata, JSON schema/normalizer, model,
  application-service, command/callback capability, notification routing, or
  gameplay rule drift was found. No speculative framework, dead route, or cleanup
  work was added.

**Final pre-production validation: PASS. The entire pre-production-readiness
program is COMPLETE and ready for independent final acceptance.**

## Focused R2 operational reliability — accepted

Exact HOLD baseline: `ba46a822a7b9418ce983ec4ad2cec8bfba8abf41`.

Implementation, regression coverage, benchmark adaptation, lifecycle wiring, and
durable persistence documentation commit:
`55b22a58236e4fd4e620a82bea0a57036d535676`
(`fix: mirror R2 uploads off update thread`).

### Delivered semantics

- `JsonStore.save()` retains the accepted immediate commit boundary: it serializes
  the normalized/validated database payload to a same-directory temporary file,
  flushes and fsyncs it, and atomically replaces local JSON. Only after replacement
  does it copy an immutable upload snapshot into the focused remote worker. Snapshot
  preparation or remote failure cannot roll back or raise through the successful
  local commit.
- Each configured remote object has one lazy daemon worker and one latest-only
  pending slot. One upload may be active while one newer immutable snapshot is
  pending; further commits replace that pending snapshot. A monotonically increasing
  generation records the target. Uploads are serialized, so an older generation
  cannot complete after and overwrite a newer successful generation. Once the
  current generation succeeds, R2 represents the latest committed local database;
  intermediate burst states may be coalesced deliberately.
- Failed/false uploads leave the latest generation dirty. Retries use capped
  `1 / 5 / 30 / 60 / 300`-second backoff without adding workers or per-commit queue
  entries; a later commit replaces the dirty snapshot with the newest state. The
  first failure and then at most one repeated worker failure per five minutes are
  logged, and recovery is logged. Upload exceptions are observed inside the worker;
  no thread exception is left unhandled.
- `R2LogHandler` still writes and rotates the local structured audit log in the
  logging caller. Timed and post-rollover mirroring now queues an immutable snapshot
  instead of performing R2 work in `emit()`/`doRollover()`. The rollover regression
  proves the final remote payload is a complete parseable snapshot of the current
  active log, while local rotation remains intact.
- Production composition retains sequential Telegram updates
  (`application.concurrent_updates == 1`) and registers a PTB `post_shutdown`
  callback. Normal shutdown stops each worker from accepting new snapshots, forces
  pending retry delay to zero, and waits at most 10 seconds per database/audit
  mirror. It logs an explicit incomplete-drain error and returns if R2 remains
  blocked. Workers are daemon threads, so an overdue boto call cannot hold process
  exit indefinitely. Abrupt SIGKILL remains capable of losing local-only Heroku
  changes and is documented as such.
- R2 construction, bucket probing, startup restore, upload, and download share an
  explicit boto policy: 3-second connect timeout, 10-second read timeout, standard
  retry mode, and three total attempts. Startup restore remains synchronous and
  retains missing key, legacy leading-slash key, 403, unavailable-remote, and local
  fallback behavior.
- Explicit `remote_mirror=None` still bypasses R2 discovery and now also constructs
  no remote worker. Phase 4 CLI/pytest diagnostics and both Phase 5 PASS/FAIL worker
  paths prove zero discovery, worker, upload, and download activity under convincing
  production-like R2 environment variables.
- README persistence wording now distinguishes authoritative atomic local commits,
  asynchronous latest-state convergence, burst coalescing, bounded graceful drain,
  and the remaining Heroku/SIGKILL durability window. No dependency, deployment,
  JSON schema, gameplay, callback, i18n/Admin UX, notification, or update-concurrency
  behavior changed.

### Performance evidence

The Final Validation baseline recorded a representative local-save median of
`4.74 ms` and a synchronous 25 ms fake-mirror median of `30.14 ms`; remote latency
was added directly to every mutation.

The identical full benchmark after this correction recorded local save
`4.751 / 5.083 ms` median/p95 and the 25 ms fake-mirror caller path
`5.108 / 5.369 ms`. Eight rapid saves (one warm-up plus seven measurements)
coalesced into three background uploads and the explicit remote drain completed.
The caller added about `0.36 ms`, not 25 ms; background completion still incurred
the controlled delay. Each isolated representative move/global/trade/building/deal
mutation retained exactly one local save and one eventual remote upload. These are
observations, not CI timing thresholds.

### Regression and validation evidence

- Exact untouched HOLD baseline: `316 passed in 3.79s`.
- Focused persistence/R2/audit/lifecycle/simulator/compatibility surface:
  `80 passed in 2.46s` before the final rollover/isolation additions; every focused
  addition also passed in the final suite.
- Final full hermetic suite: `329 passed in 3.86s`.
- Controlled mirrors prove: a real persisted `/start` mutation and the next ordinary
  route return while upload is blocked; oldest-in-flight plus multiple newer commits
  converges to the newest payload; false and raised failures recover; 75 outage
  mutations retain one worker and at most one active plus one pending snapshot;
  available shutdown drains the newest state; unavailable shutdown returns within
  its bound; blocked audit upload leaves the caller/event loop responsive; audit
  rotation remains coherent; and the real PTB shutdown callback drains or reports a
  bounded failure.
- Startup coverage proves current restore, missing object, legacy key, forbidden,
  exception/unavailable fallback, and bounded client configuration without live R2.
  Existing injected fake `RemoteMirror` tests now wait for the explicit drain and
  assert the uploaded JSON payload/key rather than assuming a synchronous source
  path; their persistence guarantees were strengthened, not weakened.
- The standalone simulator passed twice at `209.46 ms` and `209.52 ms`, both with
  25 countries, 50 players, three moves, 19 local saves, 14 Telegram updates, zero
  remote operations, and stable digest
  `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`.
  Fixture SHA-256 remained
  `fb448432abf85aa09ca6d6af8622eb7022469fc084e1d2a0f3edf97d0d691b83`.
- Phase 1 i18n plus callback/architecture inventory: `12 passed in 1.64s`; all 271
  callback expressions and complete routes remain accounted for. Compile passed;
  all 61 discoverable production modules imported; all 8 repository JSON files
  parsed; `BotConfig` accepted `config.json`; and `git diff --check` passed.

**The synchronous-R2 production blocker is resolved and independently accepted
by the fresh Final Validation above.**

## Historical initial Final pre-production validation — HOLD

Validation started from the exact independently accepted Phase 5 head
`9d54bf1465006fde4df29e15885b9591c812c4cf`. The worktree was clean and matched
`origin/refactor-v2` before validation.

### Proven corrective i18n defect

The focused indirect-output audit found two normal Ukrainian admin paths that
the direct Telegram sink checker could not see:

- the Tradable Resources overview called `format_resource_label()` without its
  recipient translator for the highlighted resource and enabled-resource list;
- Resource Cap ratio buttons called the same formatter without their translator.

Known base resources were therefore humanized in English (`Money`, `Steel`) in
otherwise Ukrainian output. Commit `0ac818b` passes the translator through the
three formatting calls and adds route-level Ukrainian regressions for the
overview/highlight and ratio button. It does not change locale topology,
callbacks, persistence, or gameplay.

Focused correction command:

```text
.venv/bin/python -m pytest -q tests/test_tradable_resources.py tests/test_resource_caps.py tests/test_i18n_contract.py
```

Result: `14 passed in 0.83s`; `git diff --check` passed. The complete suite after
the correction passed with `316 passed in 3.61s`, and
`.venv/bin/python -m compileall -q bot scripts` passed before the correction was
committed separately.

The follow-up formatter call-site audit found only one production
`format_resource_label()` call without a translator: `_resource_emoji()`, which
discards the label and returns only the configured emoji. No further
user-visible leak was found. Raw tracebacks, exception types, callback data,
IDs, timestamps, paths, serialized reply markup, and audit/application log
payloads remain untranslated where they are technical evidence rather than
normal UI prose.

### Final functional and structural evidence

Initial untouched Phase 5 baseline command:

```text
sha256sum tests/data/e2e_game_initial.json
.venv/bin/python -m pytest -q
```

Result: fixture SHA-256
`fb448432abf85aa09ca6d6af8622eb7022469fc084e1d2a0f3edf97d0d691b83` and
`316 passed in 3.43s`.

Post-correction focused contract commands:

```text
.venv/bin/python -m pytest -q tests/test_i18n_contract.py tests/test_phase6_architecture.py
.venv/bin/python -m pytest -q tests/test_sysadmin_self_test.py tests/test_player_adapters.py tests/test_game_simulation.py tests/test_admin_help.py tests/test_keyboards.py tests/test_tradable_resources.py tests/test_resource_caps.py
```

Results: `12 passed in 1.63s` and `52 passed in 1.65s`, respectively. The first
command proves EN/UK topology and formatter parity, production-used key
coverage, direct-sink literal protection, 271 callback expressions with the
accepted fingerprint, complete Admin/SysAdmin command routing, production
composition importability, and Telegram independence of domain/application.
The second covers the real-router self-test lifecycle/isolation, sequential
production update configuration, simulator, Help state preservation/parser
examples, Admin/SysAdmin layouts, and the corrected indirect Ukrainian resource
labels.

Structural commands:

```text
.venv/bin/python -m compileall -q bot scripts
# import every module found by pkgutil.walk_packages(bot.__path__, "bot.")
# json.loads() every path from: git ls-files '*.json'
# bot.config.load_config(Path("config.json"))
git diff --check f6f2083666d32d80200527ccd8caf4dce1552bf5..HEAD
git diff --check
```

Results: compile passed; all 61 discoverable production submodules imported;
all 8 checked-in JSON files parsed; `BotConfig` accepted `config.json`; locale
scalar counts remained English `800`, Ukrainian `800`, and shared
international `24`; both diff checks passed. A top-level AST import-graph walk
over 62 package/module nodes found no cycle. The diagnostics core's deliberate
function-local imports of real Telegram routes do not participate in production
composition startup.

### Final i18n and Admin UX findings

- Normal Telegram prose/buttons are covered by EN/UK locale keys after the
  focused correction. Locale topology and formatter placeholders match exactly;
  shared keys remain limited to the existing 24 language-neutral values.
- Main Admin Panel retains all 26 action callbacks in 13 two-action rows with
  Back alone. SysAdmin Panel retains all capabilities in six two-action rows
  with Back alone.
- Control Decision, Scheduled Effect, Conditional Modifier, and Resource Cap
  Help remain reachable from their list/detail/editor surfaces. Help clears
  stale text-input state while preserving valid feature drafts/selections.
- Tested copyable examples continue to match `domain/state_changes.py` for
  local, global, foreign-country, cross-country, and war conditions; global
  Scheduled Effects retain their documented restricted subset. No internal
  helper name appears in guidance.
- SysAdmin self-test PASS output has direct Ukrainian coverage. FAIL, timeout,
  busy, confirmation, running, and safe internal-failure wrappers have matching
  EN/UK locale entries and formatter fields; invariant/type details remain
  concise technical diagnostic data.

### Whole-system and SysAdmin diagnostic findings

Post-correction standalone commands:

```text
.venv/bin/python scripts/run_game_simulation.py
.venv/bin/python scripts/run_game_simulation.py
sha256sum tests/data/e2e_game_initial.json
```

Both runs passed with the accepted stable digest
`e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`.
Representative totals were `185.29 ms` and `181.54 ms`; Telegram routing was
`102.32 ms` and `97.75 ms`. Both retained 25 countries, 50 EN/UK players, three
moves, 19 local saves, 14 synthetic Telegram updates, 60 applied and 75 skipped
Scheduled Effect targets, and zero remote downloads/uploads. The fixture hash
remained unchanged after both runs.

The simulator core and its invariants are shared directly by pytest, the CLI,
and the SysAdmin worker. Current assertions cover failed/successful Control
Decisions, one/selected/all/global Scheduled Effects, Conditional Modifier
composition/deactivation, building and deal purchases, a signed standard trade,
caps, war bookkeeping, three move transitions, persistence reload, representative
EN/UK real routing, non-negative resources, unchanged static modifiers, and the
stable projection/digest.

The real-router self-test audit verifies SysAdmin-only authorization for both
entry and confirmation callbacks, explicit confirmation, callback return while
the worker is blocked, a subsequent ordinary route completing, sequential
production update processing (`application.concurrent_updates == 1`), one
application/process guard, duplicate rejection across SysAdmins, a real worker
thread boundary, temporary-directory cleanup, active database identity/bytes
isolation, impossible R2 discovery/upload/download, untouched RuntimeConfig and
I18n data, localized result wrappers, timeout delivery with guard retention,
safe observation/logging of late worker errors, and successful rerun after
completion. Bot-wide update concurrency remains unchanged.

### Performance and cumulative architecture findings

Final full benchmark command:

```text
.venv/bin/python scripts/phase3_benchmark.py
```

It completed in full mode with R2 disabled. Representative 25-country / 50-player
medians / p95 were:

| Operation | Current ms median / p95 |
| --- | ---: |
| Database load + normalization | 8.60 / 9.11 |
| Local atomic save | 4.74 / 4.90 |
| Pure move | 131.28 / 152.92 |
| Committed move | 145.14 / 161.55 |
| All-country Campaign Modifiers | 39.60 / 40.29 |
| Scheduled Effects | 40.83 / 57.07 |
| All-country cap enforcement | 0.50 / 0.60 |
| Global adjustment + commit | 50.65 / 52.23 |
| Trade execution + commit | 49.74 / 65.12 |
| Building purchase + commit | 13.36 / 13.71 |
| Deal purchase + commit | 9.94 / 13.17 |
| Large country render | 0.390 / 0.493 |
| Trade render | 0.012 / 0.013 |

The all-country Campaign Modifier regression still proves exactly one
`CampaignModifier.from_mapping()` attempt per raw definition and equality with
the accepted single-country resolver across all/selected/one/stale/duplicate/
invalid definitions. Preparation remains pass-local; no persistent cache,
invalidation system, resource index, or changed snapshot/cap/move semantics was
introduced.

The cumulative production diff from
`f6f2083666d32d80200527ccd8caf4dce1552bf5` contains only the accepted
localization/help surfaces, bounded registration/modifier optimizations,
explicit simulator isolation boundary, fixed whole-game diagnostic, and
SysAdmin self-test. No dependency/deployment metadata changed. Domain and
application remain Telegram-independent; the production top-level import graph
is acyclic. The hermetic suite and repeated stable simulation found no unintended
change to move progression, resources/caps, construction, deals/trades, Control
Decisions, Scheduled Effects, Conditional Modifiers, war bookkeeping,
persistence compatibility, registration, or authorization. No dead route/module,
new framework, generalized test engine, or further blocking/repeated-work path
was proven.

### Historical HOLD finding: synchronous R2 mirroring

Classification: **production-readiness blocker requiring a separate focused
operational-reliability task (HOLD).**

Evidence:

- `JsonStore.save()` atomically commits locally and then calls `_mirror()` in the
  same caller thread. `R2Storage.upload_file()` uses synchronous boto3 transfer
  calls. Every representative mutation still makes one local save and one remote
  upload.
- `R2LogHandler.emit()` also performs its timed mirror synchronously in the
  logging caller.
- Production intentionally uses one sequential Telegram update processor. A
  slow database or audit-log upload therefore blocks unrelated updates, not
  merely the initiating operation.
- The full benchmark's 25 ms fake mirror raised representative save median from
  `4.74 ms` to `30.14 ms`, demonstrating direct latency addition. Installed
  botocore `Config(signature_version="s3v4")` reports 60-second connect and
  read timeouts; the repository defines no shorter timeout/retry budget.
- This cannot be accepted as an optional low-scale limitation for the documented
  Heroku deployment: its local filesystem is ephemeral, and the README relies on
  uploading every change to R2 to survive dyno replacement. Remote durability is
  therefore operationally material even at 25 countries / 50 players.

A safe correction needs an explicit design for local-authoritative commit
semantics, ordered/coalesced database uploads, audit-log behavior, retry and
timeout policy, shutdown draining, error visibility, and concurrent mutation
ordering. Implementing that redesign inside Final Validation would violate the
bounded defect policy and the instruction not to introduce a broad async
mirror/job-queue change here.

That recommendation has now been implemented in the focused commit recorded
above. Production deployment and final program acceptance remain on HOLD pending
independent acceptance of the correction and a fresh Final Validation rerun.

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

Phase 4 was independently accepted at
`5a6cf901e4a04c5c9d4da9198ecb7335dd2aa6d4`.

## Phase 5 — SysAdmin self-test button

Implementation, regression coverage, and i18n commit:
`e9faa229d1bb7df04a2992b20537eefdf9fca349`.

Responsiveness correction implementation and regression commit:
`83daa69ef581de54f002fedf79f59ee49b69fd7f`.

Delivered:

- Added a localized `Run self-test` action to the existing SysAdmin panel and
  regrouped all existing capabilities into six two-action rows with Back alone.
  The only intentional callback expressions are `sysadmin:self_test`,
  `sysadmin:self_test:confirm`, and the confirmation screen's existing
  `sysadmin:panel` return route.
- Added explicit EN/UK confirmation text stating that the built-in isolated
  25-country / 50-player scenario does not use or modify the active game database,
  never connects to Cloudflare R2, and may briefly use CPU. Confirm and Cancel are
  separate actions; the first callback never starts the simulator.
- Removed the simulator's top-level dependency on `bot.main`. The real `start`,
  callback, and text routing entry points are now imported only inside the
  isolated Telegram exercise, keeping normal
  `main -> sysadmin_router -> diagnostics` composition acyclic. A fresh-process
  import regression covers the production composition path.
- Uses one application-scoped in-flight guard. Confirmation reserves a starting
  state before its first await, renders the localized running message, schedules
  a PTB-managed `Application.create_task()` lifecycle, and returns while the
  simulator is still running. The managed lifecycle runs
  `run_game_simulation()` through `asyncio.to_thread()` and owns PASS, FAIL, and
  the 120-second user-facing timeout reporting.
- The lifecycle shields the worker from the user-facing timeout and remains alive
  until the actual worker finishes. Duplicate runs therefore remain rejected
  after a timeout; late worker exceptions are observed and logged before the
  guard is released. Rendering `running` before task creation prevents a fast
  PASS/FAIL result from being overwritten, and an initial rendering failure
  releases the starting reservation without starting a worker.
- The worker owns a `TemporaryDirectory`, always removes it after success or
  failure, and uses the diagnostics-owned
  `DEFAULT_GAME_SIMULATION_FIXTURE`. The standalone CLI now uses the same constant;
  no fixture is copied into `bot/data`.
- Added concise localized PASS output with scenario size, move count, total/load,
  Telegram, admin, purchase/deal/trade, per-move timings, local saves, zero remote
  operations, and a shortened stable digest. FAIL output includes a safe exception
  type and concise invariant/generic detail, logs the full exception through the
  application logger, and returns to the SysAdmin panel. Timeout and busy states
  are localized separately.
- Added route-level regressions for player/Admin denial of both manually crafted
  callback forms, authorized confirmation, callback-handler return while a
  controlled worker remains blocked, an ordinary route completing afterward,
  execution on a different thread, duplicate rejection, initial-message failure
  cleanup, result ordering, guard release after success/failure, and guard
  retention after a UI timeout while the worker remains active.
- Added explicit PASS/FAIL safety coverage with a separate sentinel live
  `Database`, convincing R2 credentials, forbidden R2 discovery/upload/download,
  and unchanged live bytes/state, RuntimeConfig reference, I18n translations, and
  `application.bot_data["db"]` identity.

Representative local diagnostic observation:

- The isolated self-test worker passed in `179.94 ms` total, including
  `100.49 ms` of synthetic Telegram routing, with 19 local saves, zero remote
  uploads/downloads, and stable digest
  `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`.
  This is an operational observation, not a CI performance threshold.

Validation evidence:

- Untouched accepted Phase 4 baseline: `301 passed in 2.56s`.
- Focused SysAdmin self-test, simulator/R2 isolation, keyboard, authorization,
  i18n, and callback/architecture suite: `45 passed in 2.35s`.
- Final Phase 5 hermetic suite: `314 passed in 3.19s`.
- Phase 1 i18n contract plus callback/command architecture inventory:
  `12 passed in 1.45s`; all 271 callback expressions and complete Admin/SysAdmin
  command routing are accounted for.
- The standalone simulator passed once before implementation (`167.09 ms`) and
  twice afterward (`170.14 ms` and `170.06 ms`). All three runs retained 25
  countries, 50 players, 3 moves, 19 local saves, zero remote operations, and the
  accepted stable digest.
- `.venv/bin/python -m compileall -q bot scripts` passed; all 61 discoverable bot
  modules imported, including the production composition root and diagnostics.
- All 8 repository JSON files parsed. English and Ukrainian each contain 800
  scalar messages, shared international contains 24, and EN/UK topology and
  formatter placeholders match exactly.
- Staged implementation `git diff --check` passed.

Responsiveness correction validation evidence:

- Exact untouched correction baseline `1aa5d04dccd0e638a0aa9b10318160750f121ef5`:
  `314 passed in 3.43s`.
- Controlled self-test lifecycle, responsiveness, timeout, authorization, and
  live-state/R2 isolation suite: `14 passed in 0.62s`.
- Focused Phase 5 surface covering the self-test, simulator, R2/database,
  authorization, i18n, keyboards, production composition, and callback/command
  architecture: `85 passed in 2.79s`.
- Final correction hermetic suite: `316 passed in 3.50s`.
- Phase 1 i18n contract plus callback/command architecture inventory:
  `12 passed in 1.56s`; all 271 callback expressions remain accounted for.
- The standalone simulator passed twice (`181.39 ms` and `184.28 ms`). Both runs
  retained 25 countries, 50 players, 3 moves, 19 local saves, zero remote
  operations, and stable digest
  `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`.
- `.venv/bin/python -m compileall -q bot scripts` passed; all 61 discoverable bot
  modules imported. All 8 repository JSON files parsed; English/Ukrainian/shared
  locale scalar counts remain `800` / `800` / `24`, with topology and formatter
  parity covered by the i18n contract.
- Final `git diff --check` passed. Production still uses sequential update
  processing (`application.concurrent_updates == 1`); no bot-wide concurrency
  setting or production `ApplicationBuilder` composition changed.

Phase 5 was independently accepted at
`9d54bf1465006fde4df29e15885b9591c812c4cf` after the responsiveness
correction.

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
3. Phase 3 — Performance/code-efficiency audit: accepted.
4. Phase 4 — Whole-system E2E simulation and benchmark harness: accepted.
5. Phase 5 — SysAdmin self-test button using the isolated simulator: accepted.
6. Initial Final Validation — HOLD recorded at `ba46a82` on the synchronous R2
   production-readiness blocker documented above.
7. Focused R2 operational reliability — resolved at `55b22a5`; accepted by the
   fresh Final Validation rerun.
8. Final Validation rerun — PASS at exact baseline `fd23209`; the complete
   program is ready for independent final acceptance.

Do not start later phases early unless required to make the current phase correct and testable.
