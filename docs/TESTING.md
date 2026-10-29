# Testing and diagnostics

Current commands and safety guidance remain below. Dated phase acceptance
sections record the named phase/starting SHA, including historical failures and
review stops; they are not fresh test results or instructions to restart phases.
See [current postgame status](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
for deliveries through G19 and the G20 documentation review boundary. G20 uses
documentation/source/link and consistency checks; it does not change behavior or
rerun the historical gameplay acceptance matrices. Tests passing do not establish
independent review, `main` inclusion, deployment or activation.

All automated checks are hermetic: temporary local files, fake Telegram transports
and fake mirrors. `tests/conftest.py` removes R2 environment variables, disables
dotenv loading, redirects the default gameplay audit log to each test's temporary
directory and restores its logger handlers/level afterward. Direct diagnostic/test
helpers must explicitly use
`Database(..., remote_mirror=None)` on isolated paths. Never point checks at the
active Normal/Testing/Showcase database or use developer credentials.

## Focused and full checks

Run from the repository root with the installed Python 3.12 environment:

### Daily Core, independent Edge and complete suite

```bash
.venv/bin/python -m pytest -q -m core
.venv/bin/python -m pytest -q -m edge
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_test_modes.py
```

Core covers current startup/polling/webhook and restart timers, private-chat
authorization, Admin/SysAdmin access, generic uploads in all modes and EN/UK,
one real populated-artifact upload, country ownership, atomic persistence and fake R2 recovery/mirroring,
Normal/Testing/Showcase switching and isolation, representative economy/trades,
Decisions/approvals/Spirits/Triggers, and language/keyboard/presentation contracts.
It includes representative rejection, rollback and known-bug cases. Edge keeps
the remaining negative and failure matrices, legacy compatibility, oversized
delivery and whole-system diagnostics. Pytest covers current reusable bot behavior;
Markdown prose, historical corrections and documentation hashes are outside pytest.
Core is the daily feedback loop; the complete suite remains the release gate.

The `core_tests` manifest in `pytest.ini` accepts a module, an unparametrized
test node ID (all its parameter cases), or an exact parameter node ID. Explicit
`@pytest.mark.core` / `@pytest.mark.edge` takes precedence over the manifest;
marking a case with both is a collection error. The repository-root collection
hook assigns every unlisted discovered test to Edge, including new parameter
cases. No test escapes both modes. Review the appropriate Core smoke coverage when adding a feature or
regression; a new test in an already selected module joins Core automatically.
Exact parameter entries deliberately select representative variants and must
stay synchronized with their IDs. The collection-only checker verifies the real
disjoint union and rejects stale/duplicate manifest entries. Plain pytest keeps
running everything; `-m 'core or edge'` selects the same complete suite.

Current counts and measured serial/four-worker runtimes are recorded in
[TEST_SUITE](TEST_SUITE.md). Install developer dependencies for pytest and the
optional process pool:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
```

Plain pytest remains serial. The serial Core, Edge and complete commands require
no worker installation. Use the fixed, validated pool instead of assuming
arbitrary process counts are safe. Measurements, the per-module inventory, fixture costs
and consolidation evidence are in [TEST_SUITE](TEST_SUITE.md). Use focused paths
while editing as before:

```bash
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m pytest -q tests/test_building_pricing.py
.venv/bin/python -m pytest -q tests/test_admin_selector_identity.py tests/test_admin_tokens.py tests/test_main_helpers.py
.venv/bin/python -m pytest -q tests/test_private_chat_boundary.py tests/test_admin_selector_identity.py tests/test_sandbox_role_isolation.py
.venv/bin/python -m pytest -q tests/test_p0_safety_and_details.py
.venv/bin/python -m pytest -q tests/test_alpha_campaign_display.py
.venv/bin/python -m pytest -q tests/test_alpha_resource_losses.py tests/test_action_delivery.py
.venv/bin/python -m pytest -q tests/test_payment_option_conditions.py tests/test_strict_payments.py tests/test_approval_contribution_timing.py
.venv/bin/python -m pytest -q tests/test_resource_cap_safety.py
.venv/bin/python -m pytest -q tests/test_decision_selection_privacy.py tests/test_application_services.py tests/test_structured_conditions.py tests/test_decision_history_moves.py
.venv/bin/python -m pytest -q tests/test_resolution_foreign_conditions.py tests/test_resolutions.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_decision_target_slots.py tests/test_triggers.py tests/test_trigger_sources.py
.venv/bin/python -m pytest -q tests/test_showcase_mode.py tests/test_campaign_baselines.py
.venv/bin/python -m pytest -q tests/test_trade_startup.py tests/test_database_delete_backup.py
.venv/bin/python -m pytest -q tests/test_r2_recovery.py tests/test_r2_storage.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_remote_mirroring.py tests/test_campaign_bootstrap.py
.venv/bin/python scripts/build_1910_baseline.py
.venv/bin/python scripts/check_1910_underflow.py
.venv/bin/python scripts/build_testing_seed.py
.venv/bin/python scripts/build_1910_players.py
.venv/bin/python -m pytest -q tests/test_player_snapshots.py tests/test_database_upload.py tests/test_artifact_schema.py
.venv/bin/python -m pytest -q tests/test_testing_seed.py
.venv/bin/python -m pytest -q tests/test_artifact_schema.py tests/test_capability_workflows.py tests/test_capability_e2e.py
.venv/bin/python -m pytest -q tests/test_phase8_acceptance.py tests/test_campaign_bootstrap.py tests/test_test_mode.py
.venv/bin/python -m pytest -q tests/test_phase6_architecture.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_keyboards.py tests/test_admin_help.py tests/test_alpha_navigation.py
.venv/bin/python -m pytest -q tests/test_game_simulation.py tests/test_modern_game_simulation.py tests/test_sysadmin_self_test.py
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q bot scripts tests
```

Select relevant tests while editing, then run the complete suite for substantial
changes. The synthetic capability and dispatcher suites test resource/building
accounting, immutable Decisions and approvals, Spirits/Triggers, trade signatures,
notifications, atomic failure, persistence and restart. The real-configuration
smoke tests deployment-bundle parsing and pristine, idempotent import without
making an individual country's rules a unit-test objective. Small routed upload fixtures retain transport, schema, authority and isolation
failure coverage; one real populated-artifact smoke verifies the complete roster.

Documentation stays Markdown. Source/correction ledgers remain read-only
provenance records; pytest does not consume them. Both complete country dossiers
still need synchronized source review for accepted campaign-rule changes.
`scripts/check_documentation.py` is optional standalone link/navigation lint,
not part of pytest. The remaining historical test modules and their planned
capability replacements are inventoried in TEST_SUITE for a separately reviewed
R15-B2 task; B1 does not complete that broader consolidation.

Bootstrap/Test Mode suites check
fresh/existing state, receipts, reload, reset and isolation. Architecture tests
protect imports/composition, routes and callback-expression inventory; i18n/Help
and routed tests protect both languages, placeholders, input examples and byte/
message limits. A fixture diagnostic PASS alone cannot prove these whole-repo
contracts or every production campaign rule.

For offline configuration and tracked JSON validation, disable dotenv and set
only process-local dummy bootstrap credentials:

```bash
.venv/bin/python - <<'PYCODE'
from pathlib import Path
from unittest.mock import patch
import json, subprocess
import bot.config as config
for name in subprocess.check_output(['git', 'ls-files', '*.json'], text=True).splitlines():
    json.loads(Path(name).read_text())
path = Path('config.json')
before = path.read_bytes()
with patch.object(config, 'load_dotenv', return_value=False), patch.dict(
    'os.environ', {'BOT_TOKEN': 'offline-test', 'ADMIN_IDS': '',
                   'SYSADMIN_IDS': '', 'REGISTRATION_PASSWORD': ''}):
    loaded = config.load_config(path)
assert path.read_bytes() == before
assert len(loaded.campaign_bootstrap.countries) == 18
print('Tracked JSON parses; config loads without rewriting')
PYCODE
```

`test_r2_recovery.py` exercises composed application startup with mocked R2
clients and temporary databases. It covers valid/legacy restore, malformed and
semantically rejected snapshots with valid/missing/invalid local sources, repeated
restart, exact ownership/history/fact/receipt preservation, unchanged sandbox
files, missing objects/network fallback, prefix/legacy keys, path aliases,
interrupted downloads/writes, fsync/replacement failures and temporary cleanup.
Later deliberate commits still mirror normally. These tests contact no R2 or
Telegram services.

`scripts/check_documentation.py` checks internal links, heading anchors and explicit
source/test file references in every tracked Markdown document, without loading
configuration or runtime storage. It does not check external URLs, ignored runtime
files, command semantics or campaign rules; use the offline artifact verifiers,
generic schema/import tests and human source/implementation review for those.

For documentation changes also search the entire tracked tree
for old paths, classify ambiguity markers and inspect stale rule values in context.
For documentation-only cleanup, verify configuration and campaign artifacts
are unchanged; source-fidelity fixtures must also retain their reviewed content.
Never replace a broad
behavior gate with a grep-only check. Finish with `git diff --check`.

Markdown campaign text enters `render_markdown_html` as raw Markdown. Its
Telegram renderer treats raw HTML as literal text, converts tables to labelled
rows and emits only supported formatting. Do not pre-escape Markdown at callers.
`paginate_html` accepts application-generated HTML and reserves space for closing
and reopening tags within its conservative UTF-16 size bound. Country pages use
session-bound navigation. `test_telegram_markdown.py` and
`test_country_pagination.py` verify structure, escaping, content preservation,
limits and synthetic country menu/selector routes with a validating fake
transport; these checks do not contact Telegram.

`test_p0_safety_and_details.py` checks routed confirmations, Cancel/stale/repeated
callbacks, current authority, database identity, complete detail navigation and
mixed-language terminal outcomes including held effects and capped receipts.

`test_trade_startup.py` checks composed `post_init` registration, unchanged pending
state/file bytes during scheduling, original/overdue deadlines, updater delays,
exactly-once expiry, saved EN/UK notification edits, local and restored snapshots,
reload, all three modes, overlapping IDs and stale-generation rejection. It uses
fake Telegram/R2 transports and temporary paths.

`test_private_chat_boundary.py` uses the composed application and real
`Application.process_update` with fake Telegram transports and temporary databases.
It verifies silent rejection of shared/missing/mismatched origins before any later
handler group, all six interactive entrypoints, preserved private confirmations,
password/configuration isolation and unchanged Normal/Testing/Showcase files.
Private EN/UK player/Admin/SysAdmin routes, database exports and their delivery
fallback, deletion backups, inline/document log and environment views, text/import
workflows, internal notifications and jobs remain covered. Deletion aborts if its
pre-deletion backup cannot be prepared or delivered; see `test_database_delete_backup.py`
for routed EN/UK checks in all three modes, retry/confirmation safety, unchanged
state/files/caches/jobs on backup failure, and persistence rollback after delivery.

`test_admin_selector_identity.py` reproduces the old A/K country-deletion collision
through the real callback route and verifies rejected callbacks preserve snapshots,
files and pending selections. It covers pagination, reopening, panel clearing,
independent namespaces, current authority, EN/UK feedback, callback byte limits,
Back/Help, structured regular/exempt resource selections and all six mode switches.
Shared token issuance uses a process-wide counter that survives selector/state
replacement; only current namespace mappings remain. The runtime startup message
guard protects callbacks from earlier processes. The audited callers include
country creation/removal/assignment/details/description/goals, resources/disabled
resources, caps/ratios, static modifiers, globals/localization/text keys, Decisions,
wars, Deals, trade access, Spirits (including authoring pickers), Triggers,
scheduled effects and campaign modifiers. Direct-builder regressions complement
the routed workflows and the existing authoring suites.

`test_building_pricing.py` covers G3b / Option B: explicit zero prices and cost
factors, WT-before-multiplication, malformed legacy rejection without writes,
nonfinite inputs/compositions, subnormal products and later recovery, live
UI/transaction changes, authoring validation in EN/UK, caps, concurrent/repeated
purchases, rollback/reload, exact facts and free construction Trigger effects.
Critical seven-probe, underflow, live-state and free-Trigger cases join Core.

`test_resource_cap_safety.py` checks finite ratios at the model, serialization,
Database, legacy flattened, load/import and real Admin ADD/UPDATE boundaries.
EN/UK rejection preserves retry input, cached policy, snapshots and database bytes;
move progression still works afterward. Finite ratios with overflowing resource
or modifier products are rejected, while zero/negative and large safe ratios keep
their accounting semantics. Global policy and balance enforcement save once;
later-country enforcement failure and final-save failure roll back every global
edit route. Fixed country overrides, effective modifiers, exempt military pools,
recovery/history coverage, reload and active Normal/Testing/Showcase isolation are
covered without remote I/O.

`test_alpha_resource_losses.py` exercises both real Galicia branches at balances
0–3, existing immutable pending requests after reload, actual deltas, atomic
failure, strict payments and regular/exempt military accounting. It covers
immediate, scheduled, Trigger and all Resolution stage paths.

`test_strict_payments.py` checks explicit strict/clamped deductions through real
Decision consumption, Scheduled Effects, Trigger dispatch and deferred
country/SysAdmin approval. It covers full/exact payment, actual partial penalty
facts, local/foreign base/extra resources, regular/exempt military pools,
immutable accepted flags after edits/reload, R2 prerequisite retry, failed saves
and competing terminal responses. Human source review remains separate;
these explicit-policy cases do not settle unclassified historical effects.

`test_approval_contribution_timing.py` covers foreign accept-only balance checks
at approval rather than request creation, live funding/shortage, decline,
intermediate/final approvals, full combined deductions, R2 mixed-AND scope,
unchanged OR/NOT gates, accepted country/resource bindings, source edits/reload,
save failure, stale/competing responses, military pools, EN/UK private feedback
and Greece Decision 12. It also verifies the single immediate affordability
projection and unchanged failure reporting.

`test_decision_selection_privacy.py` compares selection checks, EN/UK previews and
callbacks across hidden foreign balances, including strict foreign payments and
mixed AND/OR/NOT conditions. It checks latest committed state at Next Move,
reload/history compatibility, local rejections and atomic payment/save failures.

`test_resolution_foreign_conditions.py` exercises real Decision consumption,
immutable Trigger occurrences, staged choices/approvals, bound targets, current
legacy/structured prerequisites and EN/UK callbacks. It checks unchanged pending
state/files with no save on a blocked terminal response, retry without another
use, competing/duplicate/stale/unauthorized responses, reload/source edits/deletion,
strict payment/save rollback and absence of terminal notifications. Mixed Boolean
trees retain their full semantics; local-only prerequisites, intermediate stages,
no-effect declines and Trigger source eligibility keep their existing scope.

`test_action_delivery.py` checks original Decision/Trigger identities,
EN/UK private notices, live responders and later stages, ordering after Decisions,
wars and trades, two synthetic country sections, oversized country sections,
HTML/entities/emoji, numbered pages and isolated delivery failures.

Move Decision delivery retains `send_html_pages` → `paginate_html` at 3500 UTF-16
units, reserving up to 596 units for a localized move/part heading. Each page has
at most three attempts for Telegram rate limits (server delay up to 30 seconds,
plus 0.1 seconds of slack)
and transient network errors. Permanent/exhausted pages are logged as incomplete;
later pages and other recipients are still attempted, and the recipient is not
counted as fully sent. These retries only send the already-compiled page; they
never rerun move mechanics. A lost network acknowledgement can cause a duplicate
page; Telegram does not offer an idempotency key for `sendMessage`. Delivery is
best effort when Telegram is unavailable. Actionable notices follow all broad
announcements, including when trade announcement persistence fails.

## Testing, Showcase and baseline acceptance

`test_player_snapshots.py` uses a small synthetic population to verify safe,
reproducible snapshots, canonical forward/reverse ownership, multiple controllers
and countries, independent Admin/SysAdmin authority, preferences and reload.
Representative single/multiple-country menus run through the real PTB dispatcher
in EN/UK. `test_database_upload.py` uses the same small snapshots for real routed
uploads in Normal, Testing and Showcase, exact inactive-state/byte isolation,
password-OFF precedence, registration/preferences and application restart.
Failures cover retrieval timeout/retry/exhaustion, permanent transport rejection,
malformed JSON/UTF-8/non-object input, schema/save rejection, and post-commit
cache/publication/session/timer/response failures. Pre-commit failures preserve
state, bytes, generation and a usable retry draft; committed uploads consume the
draft even if refresh or delivery fails. Live authority and stale sessions are
checked before download; diagnostics exclude private exception text.

`test_artifact_schema.py` retains one populated-artifact smoke that reproduces
`database_with_players.json` with its unchanged builder and uploads the actual
bytes through the composed dispatcher. It checks all 33 player records and every
forward/reverse relationship directly, all initial operators' routed SysAdmin
access, registration controls, durable reload, no game effects or unrelated
sandbox changes, and one representative player screen. No per-player menu loop
or live Telegram/R2 operation is required.

`test_testing_seed.py` checks every accepted definition/starting value, byte
reproduction with contaminated bootstrap config, zero player/controller/role/secret
state, strict schema/history/definition rejection. Temporary runtime tests cover invalid/missing seeds on initialization
and reset, existing-session reuse without a seed, corrupt existing files, actual
atomic replacement failures at database/baseline/backup boundaries, clean retry,
SysAdmin retention and seed-based reset even with a tampered runtime baseline.
`test_test_mode.py` proves first activation writes the actual separate JSON,
restart retention, EN/UK controls and fake-mirror isolation. Generic workflow tests
create their own countries after activation rather than inheriting bootstrap seeds.

`test_showcase_mode.py` exercises all six transitions in EN/UK, actor/token/current
mode authorization, retained progress/preferences across switches and restart,
independent reset backups, fake-Normal-mirror isolation, active export/import,
failed saves/reload, backup/baseline/replacement failure, path aliases, stale
messages/callbacks/timers, serialized in-flight notifications and Showcase audit.
`test_campaign_baselines.py` validates pristine source schemas/IDs/references,
clean byte-reproducible 1910 generation and receipt/reload/source fidelity, plus
real registration and fictional Decisions, choices, country/SysAdmin approvals,
target binding, Spirits, Triggers/counters, schedules/modifiers, Deals/caps/exempt
pools, trade signatures and war/WT/World War execution. Test actors exist only in
temporary state. Existing import/schema and Testing regressions still
run in the broader suite. JSON ignore rules and docs paths are verified separately.

Follow [SHOWCASE](SHOWCASE.md) for a real operator demonstration. Hermetic passing
checks do not prove a live Telegram session, Heroku disk retention or R2 backup
configuration. Human alpha/deployment checks remain explicitly unverified.

## Manual alpha in Test Mode

SysAdmin confirms Test Mode ON; the whole bot now uses the isolated Testing DB.
Fresh Testing uses the committed player-free seed; configured players/roles/passwords
are not copied. Set Testing registration controls through SysAdmin if needed.
Verify visible mode and run EN/UK player registration, multi-country menus,
construction/Deal/trade paths, Decisions, pending choices/approvals, Spirits,
Triggers/schedules/modifiers and Admin/SysAdmin navigation. Test blocked/stale/
rejected paths as well as success. Reset only after confirming its backup/pristine
replacement prompt: Testing assignments/progress/preferences are discarded,
SysAdmin access retained. Normal remains independent. Switch OFF when done;
restart selects Normal. Test Mode is distinct from the automatic simulator.
This document does not claim a hands-on Telegram alpha session was performed.

## Whole-system diagnostic

`bot.diagnostics.run_game_simulation` is the single core used by the CLI,
regression tests and SysAdmin **Test Performance**. The modern campaign is a
trajectory in that core, not another framework. Fresh-country defaults and the
existing example database are described in [DATABASE](DATABASE.md).

## Running and interpreting results

```bash
.venv/bin/python scripts/run_game_simulation.py
.venv/bin/python scripts/run_game_simulation.py --json
.venv/bin/python scripts/phase3_benchmark.py
```

The simulator copies `tests/data/e2e_game_initial.json` to temporary local files.
`--work-directory PATH` retains those isolated files for inspection; use a
separate directory. Source/live-file collisions, symlinks and hard links are
rejected before copying. Every database explicitly uses `remote_mirror=None`,
including reloads. No real Telegram, R2 discovery or active game state is used. Synthetic gameplay
audit events are suppressed only in the diagnostic context, keeping them out
of live audit files and their R2 mirror while concurrent live events continue. Synthetic Telegram updates pass through real handlers with a
recording transport that checks 4096-character messages, 200-character callback
answers and 64-byte callback data.

The report combines three isolated trajectories: 25 countries / 50 players /
3 load moves, 4 countries / 5 players / 7 modern moves, and 3 countries / 5 WT/war
moves. **15 moves** is their sum, not the age of a single campaign. Move rows
identify their trajectory. JSON includes complete canonical final states,
checkpoints, operation counts, save/load/reload/routing/economy/mechanics timing
and a stable digest. Counts include all three trajectories; Trigger/Resolution
counts come from the modern trajectory because the other two create none.
Timers overlap: routing includes routed Admin/economy actions, save time occurs
inside transactions, and Trigger transactions include source-producing work.
These are representative measurements, not additive CPU profiles or latency
promises. The separate benchmark measures small and representative states with
warmups, iterations, median/p95/max and fake mirror measurements; fake uploads
in that benchmark are not remote requests.

**PASS** means the fixture's expected accounting, authorization, lifecycle and
persistence invariants passed. A failed invariant raises a diagnostic error;
CLI exits nonzero (JSON `status: FAIL` when requested). It does not certify a
production campaign, deployment, real delivery or every possible rule sequence.

SysAdmin → Test Performance → Confirm uses the same core in an isolated worker
thread. The existing 120-second timeout reports timeout while retaining the
run guard until the worker ends. Normal bot callbacks stay responsive. Telegram
shows summary timings, mean/max moves, counts, zero remote activity and the
digest prefix; JSON preserves the detail. Worker authorization, guard, failure
and timeout behavior are proved in `tests/test_sysadmin_self_test.py`.

## Feature → action → invariant

Checkpoint names are in `modern_projection.checkpoints`; `load_state` and
`phase7_projection` provide the other trajectory evidence.

| Feature family / primitive | Implemented action / checkpoint | Invariant |
| --- | --- | --- |
| Registration; player menus; EN/UK | Routed `/start`, My Country and localized views; `registration_ownership_routes` | Registered identity; appropriate menu, localization and Telegram limits |
| Ownership; Admin/SysAdmin boundaries | Assign/remove/reassign, multiple countries/controllers, deny outsider screens/purchases and initialization | Player/reverse index agree; forbidden actions preserve game state |
| Country schema; description/goal | Modern fixture/bootstrap and routed views; fresh creation regression suite | Nine base balances, extras, disabled resources, trade flag, fixed caps, exemption pools and eight static modifiers; text rendered and persisted |
| Production; static/effective modifiers | Load three moves; modern Spirit production and war/peace conditional composition | Exact production; static settings stay separate from effective modifiers |
| Purchases; global/dynamic/fixed caps | Routed load purchase; modern successful, capped, disabled, insufficient and unauthorized purchases | Exact cost/balances; rejections leave balances/facts unchanged; global/dynamic caps and country overrides respected |
| Deals; ordinary/exempt output; limits | Routed load Deal; finite oil, unlimited volunteers, steel cap rejection; `caps_deals_requested_construction_facts` | Ordinary gains, separate exempt divisions/ships, requested facts, per-move limit; no cap charge on exemptions |
| Standard trades; controllers; restrictions | Routed origin/target selection, three multi-controller signatures, blocked origin/target, retry; `trade_controllers_ledger_history` | No completion before every controller signs; one transfer/authoritative committed record, correct history and trade counter |
| Decisions; local/global/foreign typed effects | Routed selection, exact influence, foreign oil, WT delta, mandatory factory loss and exempt add/set | Exact assignment/deltas, configured zero clamp, no failed selected Decision; persisted history |
| AND/OR/NOT; history; repeatability | Structured reform eligibility, Decision/trade-count prerequisite, finite reform and unlimited history Decision | Correct availability and use counts; rejected repeat does not apply |
| Branches; Country/Admin Approval; target slots | Bind Dalmatia using emitted callbacks, confirm branch, foreign controller/Admin approvals; `decisions_history_branches_approvals_pending_reload` | Deferred availability, pending reload, actor/stage/binding checks, bound foreign effect and combined terminal effects; no replay |
| Spirit active/inactive and typed lifecycle | Routed Admin activation; Decision deactivation and opening-move activation; `spirit_recurring_lifecycle_no_transition_replay` | Active modifiers compose; inactive ticks stop; older pending requests remain independently resolvable; reactivation does not replay a once-only transition |
| Coherent Trigger v1/v2 | Delayed Decision-used v1 occurrence, opening moves, recurring Spirit ticks, WT and World War transitions, war start/end/duration | One engine, durable pending/terminal occurrences and source references; skipped conditions; no reload/transition duplicates |
| Requested-resource / construction / trade / exempt counters | Requested happiness +20 applies +5, two building purchases, one committed trade, exempt Deal +40 | Correct source/pool filters, requested vs applied deltas, crossings and durable progress |
| Global numeric state; WT current construction cost | Load globals; WT/war checkpoints jump to 75, total war, drop/reload at 40 | Threshold receipts once, prices use current WT >=50 rather than historic receipt; four thresholds persist |
| Independent World War; wars; war age; long-war penalty | `war_transition_restart_age_conditions`; separate WT/war active and peace moves | WT does not overwrite World War; authorized 0/1 transitions; stable IDs and restart age; overlapping wars give one flat country penalty per move |
| Scheduled Effects; conditional modifiers | Load country/global/one/selected/all schedules; disable aid during its active interval, reload, reenable; war/peace modifier then disable/reload | Exact aid/no-aid/restored-aid deltas and eligibility; durable enable flag; inactive modifier stops affecting production |
| Bootstrap; normalization; persistence | Install rich subset, receipt checks, reload pending work and occurrences, delete used Decision; `scheduled_modifier_disable_bootstrap_no_restore` | No opening facts on load; atomic receipt; no repeated application or deleted-definition restoration; complete-state round trips |
| Modern Admin and SysAdmin routing | Trigger/cap/global and country table/detail/goal/description views, real Spirit edit, SysAdmin confirmation | Real dispatcher and emitted callbacks; expected mutation, permissions and confirmation without recursive simulation |
| Digest / isolation / meaningful failures | Two complete runs; linked/colliding path probes; six deliberately broken mechanics | Source/live sentinel unchanged, zero R2 discovery/worker/activity even with credentials; full game values and reference graph affect digest |

## Frozen Decision eligibility and financial debt (G4b)

`tests/test_frozen_decision_debt.py` is in Core and the complete suite. It implements
the ten approved design rows in AB/BA order and legacy/typed/mixed formats, all six
three-country payment orders, whole prerequisite/Spirit/history boundaries,
ordered financial facts and repayment/production, nonfinancial/military rejection,
selection/current-definition revalidation, branches/approvals/targets, downstream
strictness, counters, persistence/export/import/mode isolation and write/concurrency
failures. `tests/test_decision_selection_privacy.py` retains EN/UK player list and
callback privacy coverage with immediate money payments now selectable.

Compatibility tests deliberately assert existing WT/true-clamp negative-input
floors, configured financial minima and cap attribution, legacy foreign extras
and negative ratio bases. These are preserved limitations, not new debt management.
Deferred positive rewards can still fail below zero. The full scope and matrix
are in the [G4b contract](POSTGAME_G4A_DEBT_DESIGN.md).

Run the new regression module directly with:

```bash
.venv/bin/python -m pytest -q tests/test_frozen_decision_debt.py
```

The pre-existing callback expression inventory mismatch is **390 actual versus
385 expected** in `test_phase6_architecture.py`. G4b leaves that snapshot unchanged;
a full run with that failure must be reported as failing, separately from gameplay
regressions. Exact G4b validation commands and results are recorded in the contract.

## Features tested outside the trajectory

These are precise boundaries, not omissions of modern game primitives. Paths
below are existing high-level suites, run by the full hermetic test gate.

| Feature family | Why a separate test is needed | Evidence under `tests/` |
| --- | --- | --- |
| Worker guard, timeout, failure, responsive live traffic | Requires controlled thread scheduling beside an independent live sentinel | `test_sysadmin_self_test.py` |
| Database export/upload/delete/recovery | Replacement/reset and rollback need purpose-built snapshots; replacing the simulated campaign would destroy the trajectory | `test_sysadmin_operations.py`, `test_admin_authorization_boundaries.py`, `test_phase1_persistence.py`, `test_persistence_boundary.py` |
| R2 lifecycle and credentials | Network excluded; fake mirrors/worker failure injection test production persistence separately | `test_remote_mirroring.py`, `test_r2_storage.py`, `test_persistence_boundary.py`, `test_sysadmin_self_test.py` |
| Announcement recipients; notifications; audit/application log and error delivery | Delivery failure, rate limits and recipient sets require controlled transports | `test_sysadmin_operations.py`, `test_trade_notifications.py`, `test_trade_logging.py`, `test_logging_utils.py`, `test_main_helpers.py`, `test_admin_authorization_boundaries.py` |
| Password, runtime language/text settings, role assignment/environment export | Environment/secret updates and credential views must use controlled configuration rather than operator credentials | `test_registration.py`, `test_runtime_config.py`, `test_language_command.py`, `test_admin_i18n_default_language.py`, `test_admin_authorization_boundaries.py`, `test_sysadmin_operations.py` |
| Full Admin authoring/editing, stale drafts and Help | Edit/input races and exhaustive grammar paths do not belong to a fixed game timeline; representative reads/mutations are routed above | `test_phase2_admin_authoring.py`, `test_admin_triggers.py`, `test_admin_spirits.py`, `test_admin_country_caps.py`, `test_admin_campaign_effects.py`, `test_admin_campaign_modifiers.py`, `test_admin_modifiers.py`, `test_admin_resource_adjust.py`, `test_fixed_deals.py`, `test_admin_help.py` |
| Decision branch/approval/target-slot authoring variants | The trajectory exercises runtime primitives; rejection/editor revisions need independent drafts and fixtures | `test_decision_branches.py`, `test_decision_approvals.py`, `test_decision_target_slots.py`, `test_resolutions.py` |
| Ownership selectors, removed/deleted objects, country deletion, pagination | Concurrent/expired callback generations need separate interacting sessions | `test_admin_multi_country_assignment.py`, `test_player_country_flows.py`, `test_trade_multi_country.py`, `test_database.py` |
| Peace/silent trade, cancellation/expiry, invalid offers | Mutually exclusive trade endings and timer/failure injection require separate timelines | `test_trade_creation.py`, `test_trade_access.py`, `test_application_services.py`, `test_completed_trades.py`, `test_trade_notifications.py` |
| Formula rendering, localized text overrides, keyboard/command surface | Broad rendering and route contracts complement representative actual views; no separate game-state primitive | `test_player_adapters.py`, `test_admin_resource_adjust.py`, `test_admin_help.py`, `test_resource_formatting.py`, `test_runtime_config.py`, `test_keyboards.py`, `test_i18n_contract.py`, `test_phase6_architecture.py` |
| Campaign import schema and reusable mechanics | Compact diagnostics do not verify country prose or adjudicate human rules | `test_artifact_schema.py`, `test_capability_workflows.py`, `test_capability_e2e.py`, `test_campaign_bootstrap.py` |
| Human diplomacy/combat/fronts and deferred Russia/Serbia mechanics | Human adjudication remains manual; Russia/Serbia Step: Last automation proposals are historical and parked | [campaign MANUAL](Games/Third-Svitova-Burya-1910/MANUAL.md) |

## Private Decision failure feedback (G5)

Q3 Option A is approved. Selection callbacks explain visible local requirements,
resource shortage, disabled/exhausted uses and invalid configuration while
preserving unknown foreign selection semantics and existing change/clear flows.
After durable Next Move commit, private diagnostics identify the actual rejected
S0 requirement, strict nonfinancial settlement, unavailable definition or
configuration/scheduling outcome. They do not use final balances. Current
registered controllers receive only their affected country's escaped EN/UK
feedback with the processed move and next available move; foreign/mixed conditions
never expose balances or predicate truth. Pending or retryable deferred approvals
remain independent and do not produce immediate Decision failure messages.

Both new regression modules are Core. The public compatibility fixture
`tests/data/g5_public_move_broadcasts.json` contains only synthetic output. It was
captured by executing `bot/domain/moves.py` and `bot/telegram/admin_moves.py` from
starting HEAD `da1a5f3677ee66401b7ca4ae25ba625c7cc9428b` against the scenarios in
`public_world`, using temporary databases, fake transport and no remote mirror.
Twenty cases (ten scenarios × EN/UK) compare exact public text, HTML, ordering,
numbered envelopes and recipients, including an unassigned registered player.
They cover success, local/foreign/payment/branch/approval/target/scheduling
failures, unselected countries and pending Resolutions. Historical public payment
failure wording remains generic even though the new private reason is accurate.

The private matrix covers multiple controllers/countries, changed/revoked and
unregistered/removed ownership, a stale reverse roster, Normal/Testing/Showcase
isolation, language defaults/preferences/overrides, HTML/length, partial transport
failure, failed authorization/write, stale/repeated Next Move and independent
public/trade/Resolution delivery. Existing G4b and deferred suites protect history,
facts, debt, production timing, Trigger scheduling and retryable approval state.
The existing timing spies now observe the structured projection function, keeping
the same once-only/skipped-projection and public-outcome assertions.

Delivery is best effort and deduplicated within one operation for each
country/move/controller; a long logical message may use several pages. There are
no persistent notification records, retry worker or startup replay. Transport
ambiguity/process crashes still prevent an exactly-once guarantee. Possible
Admin-only alerts for unusual nonfinancial conflicts remain future work.

Run the focused gate exactly as follows:

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_decision_failure_feedback.py tests/test_decision_failure_public_compatibility.py tests/test_decision_selection_privacy.py tests/test_frozen_decision_debt.py tests/test_action_delivery.py tests/test_resolution_foreign_conditions.py tests/test_resolutions.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_decision_target_slots.py tests/test_approval_contribution_timing.py tests/test_move_decision_production.py tests/test_strict_payments.py tests/test_decision_history_moves.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

Final G5 validation on 2026-10-21, using the exact commands above:

| Gate | Result |
| --- | --- |
| Focused gate | **795 passed**, 7.35 s |
| Full Core | **1,387 passed**, 27.08 s |
| Full hermetic suite | **3,714 passed, 1 failed**, 93.85 s |
| Test-mode classification | **PASS**: 1,387 Core + 2,328 Edge = 3,715; no overlap or stale entries |
| Documentation | **PASS**: 27 Markdown files, 261 internal links/anchors, 149 source references |
| `git diff --check` and `git diff --cached --check` | **PASS** |

The sole full-suite failure is the explicitly excluded, pre-existing
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**390 actual versus 385 expected**. Its snapshot remains unchanged. An AST
comparison with `da1a5f3` also proves that all 390 callback expressions are
identical (sorted-expression SHA256
`30bfe3d0256fa20630819582a5c5413536bb33aed91c10c307de774e00e95e1a`).
The full suite is therefore reported as failing, separately from the passing G5
behavior and G4b/deferred regressions. No live Telegram, production database,
Heroku, R2 or deployment validation was performed. Stop after G5 for independent
review; G6 and new Admin diagnostics remain outside this change.

## Zero-resource white peace (G6a)

`test_trade_creation.py` checks exact Peace versus empty Standard/Silent at UI,
service and domain boundaries, one-sided/paid offers, malformed/missing mappings,
amounts, country/actor/timeout rejection, EN/UK “Nothing offered” drafts, existing
Send/sign/retract callbacks, unsent cancellation, private recipients, reload and
no-war completion. `test_domain_rules.py` checks pure zero-transfer state safety.
`test_trade_multi_country.py` extends existing tests with white peace for full and
dual-country electorates, revoked ownership, invalid legacy electorates, concurrent
final signatures/retraction/expiry, duplicate callbacks, rollback and war metadata.
`test_trade_access.py` retains pending signatures while access is blocked and
requires restoration before completing.

`test_completed_trades.py` checks exact committed entries/sequence, reload/counts
and peace/counterparty predicates; malformed/legacy/uncommitted empty records stay
invalid. Transfer/cap spies and deliberately over-cap balances prove white peace
never touches exchange accounting, regular/exempt pools or unrelated base/extra
balances, while nonempty peace retains cap enforcement. `test_trigger_counters.py`
checks one ordinary completion source/counter occurrence, configured capped reward
under the existing country opt-in policy, skipped/failed effects, save rollback,
reload and duplicate-source rejection. White peace itself adds no resource reward or resource-change fact.

`test_showcase_trades.py` extends EN/UK routed war-ending/notification tests with
white peace, retaining unrelated wars/World War state and exact audiences.
`test_private_chat_boundary.py` sends/signs white peace through the composed
private dispatcher in Normal/Testing/Showcase, rejects shared-chat/unauthorized
callbacks and preserves inactive files. `test_trade_startup.py` restores original
white-peace deadlines, expires once with EN/UK notifications and isolates all three
database generations. Minimal mode-timer fixtures now carry explicit empty Peace
offer objects; missing/non-object offers have dedicated rejection tests.
`test_utils.py` and `test_cap_exempt_units.py` preserve identity-only non-Peace parsing
and resource-only domain callers; neither can qualify as empty peace.
The Core manifest adds white-peace concurrency, configured Trigger rollback and
routed three-mode isolation; the existing creation/ledger modules remain Core.

Run the focused gate and then the complete gates:

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_trade_creation.py tests/test_domain_rules.py tests/test_application_services.py tests/test_trade_multi_country.py tests/test_completed_trades.py tests/test_trade_access.py tests/test_war_occurrences.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_triggers.py tests/test_trade_startup.py tests/test_trade_notifications.py tests/test_trade_logging.py tests/test_showcase_trades.py tests/test_private_chat_boundary.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_i18n_contract.py tests/test_keyboards.py tests/test_utils.py tests/test_cap_exempt_units.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

All checks use temporary databases, `remote_mirror=None` or fake mirrors and fake
Telegram transports. The known pre-existing callback-expression inventory mismatch
(390 actual versus 385 expected) remains a separate full-suite failure; neither
its snapshot nor its assertion is changed. Q6 Option B is approved, but terminal
Reject/Withdraw and terminal-action persistence/buttons belong to the next
separately authorized G6b. At G6a delivery, PG-01 remained partial; the G6b
section below records its subsequent completion.

Final G6a validation on 2026-10-22 uses the exact commands above. The focused gate
covers 23 modules; no assertion or callback inventory snapshot was weakened.

| Gate | Result |
| --- | --- |
| Focused trade/integration gate | **629 passed**, 21.59 s |
| Full Core | **1,497 passed**, 29.72 s |
| Full hermetic suite | **3,844 passed, 1 failed**, 93.01 s |
| Test-mode classification | **PASS**: 1,497 Core + 2,348 Edge = 3,845; no overlap or stale entries |
| Documentation | **PASS**: 27 Markdown files, 264 internal links/anchors, 154 source references |
| `git diff --check` and `git diff --cached --check` | **PASS** |

All **390 callback expressions** are identical to starting HEAD `4254898`, with
sorted-expression SHA256
`30bfe3d0256fa20630819582a5c5413536bb33aed91c10c307de774e00e95e1a`.
G6a changes no callback identifiers, signature buttons, trade statuses, schema,
campaign definitions or campaign datasets. Normal/Testing/Showcase checks use
isolated temporary files; no live Telegram, database, Heroku, R2 or deployment
validation is performed.

The full suite remains failing solely on the pre-existing callback inventory
check described above (390 actual versus 385 expected). Its snapshot and assertion
are unchanged; all executed G6a and existing behavioral regressions pass.

## Terminal Peace offers (G6b)

Q6 Option B adds Reject by one current receiving-country controller and Withdraw
by one current proposing-country controller, for empty and paid Peace. The Core
module `test_peace_offer_terminals.py` covers single/dual/replacement controllers,
old signatures and stale reverse rosters, revoked/unregistered/removed actors,
wrong sides, missing parties, blocked trading, explicit actions and original
deadlines. Validation is also exercised with state changed inside the commit
boundary. Whole-state comparisons with a configured completion counter protect
resources, wars, ledger, facts, Trigger occurrences/progress and public broadcasts.

Concurrency covers Reject/Withdraw against one another, duplicate terminal calls,
final signing and expiry, plus deterministic checks of each winning outcome.
Failed local writes preserve memory/disk and permit retry. Reload preserves receipts;
stale object execution, replays and manual pending resurrection cannot complete a
terminal ID. ID allocation skips terminal IDs after a reset sequence. Receipt
validation is checked during both commit and load. G6a/Standard/Silent regressions
retain the original exchange, completion and signature behavior.

EN/UK tests cover initial, opened and refreshed buttons, current replacement
controllers without signer authority, per-player language, overrides, private
terminal edits with removed markup, callback/message limits and partial transport
failure without replay. `test_private_chat_boundary.py` routes both actions for
empty/paid Peace in all three modes, refusing shared chats, privileged nonowners,
wrong sides and prior-generation messages while preserving inactive files.
`test_trade_startup.py` checks terminal offers are not restored after restart and
old timers produce no expiry/reward/notification. Existing mode and generation
suites protect switching separately. All transports/mirrors are fake or disabled.

Run the focused gate, then the complete gates:

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_peace_offer_terminals.py tests/test_trade_creation.py tests/test_domain_rules.py tests/test_application_services.py tests/test_trade_multi_country.py tests/test_completed_trades.py tests/test_trade_access.py tests/test_war_occurrences.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_triggers.py tests/test_trade_startup.py tests/test_trade_notifications.py tests/test_trade_logging.py tests/test_showcase_trades.py tests/test_private_chat_boundary.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_i18n_contract.py tests/test_keyboards.py tests/test_utils.py tests/test_cap_exempt_units.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

No live Telegram, production database, R2, Heroku or deployment validation is
performed. Delivery remains best effort; a failed edit may leave a stale button,
but every subsequent mutation is rejected by authoritative pending identity.
Independent review is the next gate; no later phase is included.

Final G6b validation on 2026-10-22 used the exact commands above:

| Gate | Result |
| --- | --- |
| Focused trade/integration gate (24 modules) | **743 passed**, 67.59 s |
| Full Core | **1,611 passed**, 97.08 s |
| Full hermetic suite | **3,958 passed, 1 failed**, 230.11 s |
| Test-mode classification | **PASS**: 1,611 Core + 2,348 Edge = 3,959; no overlap or stale entries |
| Documentation | **PASS**: 27 Markdown files, 263 internal links/anchors, 155 source references |
| `git diff --check` and `git diff --cached --check` | **PASS** |

The full suite remains **failing** on
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`.
Its unchanged assertion expects 385 expressions; starting HEAD `e1eda4d` has 390,
and G6b has 391. AST comparison proves all existing 390 expressions are retained
unchanged, with only the new `trade:{terminal_action}:{trade_id}` expression added
for the approved Reject/Withdraw buttons. The current sorted-expression SHA256 is
`a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
The stale inventory assertion/snapshot was not weakened or updated. All executed
behavioral regressions pass. Runs overlapped on this host, so these durations are
validation evidence rather than controlled performance measurements.

## Effective resource limits (G7)

`tests/test_effective_resource_limits.py` permanently covers fixed min/max,
matching override/inheritance/clearing, multiple and fixed-plus-ratio ceilings,
effective military multipliers, zero bases/ratios/multipliers, negative legacy
ratios, extra resources/bases, one-sided/unbounded limits, above-limit saved
balances, fractional boundaries, large finite values, conversion/overflow parity,
minimum-before-maximum ordering and infrastructure's final zero floor. Explicit
expected values independently protect arithmetic; each representative assessment
also matches `enforce_caps` on a deep copy. A separate deterministic comparison of
1,500 synthetic cases against starting HEAD `692b21b` matched complete state and
exceptions, including selected-resource enforcement and preceding base limits.

The same module covers regular/exempt divisions and ships, total strength above
regular caps, zero regular/nonzero exempt, headroom, disabled resources, EN/UK,
resource emojis, HTML/template escaping, translation overrides, live Admin global
and country policy edits/clearing, resource/effective modifier changes and reload.
`tests/test_country_pagination.py` now carries live caps and exempt pools through
long balanced HTML pages, previous/next, multi-country selectors and stolen,
revoked and expired sessions. `tests/test_private_chat_boundary.py` routes the
new view in all three modes and EN/UK, checking private-only delivery, distinct
mode balances/ceilings, privileged nonowner rejection, generation invalidation
and no foreign balance/cap disclosure. Whole snapshots and file bytes prove views
leave balances, receipts, facts and inactive modes unchanged. The new assessment,
pagination and routed mode cases join Core; no existing assertion was weakened.

Commands (temporary databases, disabled/fake mirrors and fake transports only):

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_effective_resource_limits.py tests/test_country_resource_caps.py tests/test_resource_caps.py tests/test_resource_cap_safety.py tests/test_admin_country_caps.py tests/test_country_pagination.py tests/test_player_country_flows.py tests/test_player_snapshots.py tests/test_ownership.py tests/test_alpha_navigation.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_keyboards.py tests/test_campaign_modifiers.py tests/test_cap_exempt_units.py tests/test_cap_exempt_queries.py tests/test_cap_exempt_deals.py tests/test_private_chat_boundary.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_sandbox_role_isolation.py tests/test_building_pricing.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

Final validation on 2026-10-22:

| Gate | Result |
| --- | --- |
| Focused cap/Country/i18n/mode gate (22 modules) | **923 passed**, 34.61 s |
| Full Core | **1,667 passed**, 49.89 s |
| Full hermetic suite | **4,006 passed, 1 failed**, 121.10 s |
| Test-mode classification | **PASS**: 1,667 Core + 2,340 Edge = 4,007; no overlap or stale entries |
| Documentation and diff whitespace | **PASS**: 27 Markdown files, 267 internal links/anchors, 155 source references; working and staged diff checks |

The full suite is **not green**: its sole failure is the pre-existing
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`
(391 actual versus 385 expected). AST comparison against `692b21b` proves every
existing callback expression is unchanged and none was added; sorted-expression
SHA256 remains `a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
The callback assertion/snapshot was not changed. The finite new translation-key
set is explicitly added to the EN/UK i18n contract inventory.

Actual excerpts from a synthetic fixture with 60 steel, 40 oil, 50 regular/20
exempt divisions and 30 regular/15 exempt ships; global ratios are 1 and the steel
country maximum 90 overrides global maximum 100:

```text
EN
• 🔩 Steel: Current balance: 60
Fixed maximum: 90 — Country setting overrides the matching global bound.
• 🪖 Divisions: Regular: 50
Cap-exempt: 20; total strength: 70
Inherited global ratio: 🔩 Steel 60 × 1.0 × 1.0 cap multiplier → ceiling 60
Effective minimum: unbounded; current ceiling: 60
Regular headroom: 10
• 🚢 Ships: Regular: 30
Cap-exempt: 15; total strength: 45
Effective minimum: unbounded; current ceiling: 40
Regular headroom: 10

UK
• 🔩 Сталь: Поточний баланс: 60
Фіксований максимум: 90 — Налаштування країни замінює відповідну глобальну межу.
• 🪖 Дивізії: Звичайні: 50
Поза лімітом: 20; загальна сила: 70
Успадковане глобальне співвідношення: 🔩 Сталь 60 × 1.0 × 1.0 множник ліміту → межа 60
Дієвий мінімум: без обмеження; поточна верхня межа: 60
Запас для звичайних сил: 10
• 🚢 Кораблі: Звичайні: 30
Поза лімітом: 15; загальна сила: 45
Дієвий мінімум: без обмеження; поточна верхня межа: 40
Запас для звичайних сил: 10
```

The section also explains authorized Admin editability, inherited global ratios,
changing base resources/modifiers and unchanged above-limit saved balances. These
describe current saved ceilings; G8 below separately assesses purchases after payment.
No campaign dataset, live service, production database or deployment was touched.
Independent review is next; no later goal was started.

## Building purchase availability (G8)

`tests/test_building_purchase_assessment.py` is Core. Independent expected prices
cover all three building types, configured base/global/country factors, active
Spirit and Conditional factors, WT before multiplication without receipts,
ordinary rounding and full base-price display precision, explicit zero, tiny positive prices and invalid/negative/
nonfinite/underflowing/overflowing inputs. Existing `test_building_pricing.py`
now also checks assessment price parity, retaining free construction, invalid
legacy reload, atomic failure, construction-counter receipts and live factor/WT
changes at the commit boundary.

The new module compares one-unit previews with isolated real service executions
for each building across 18 explicit states: exact/insufficient funds, within/
at/above cap, global-only and country overrides, zero caps/free purchases,
steel/money-derived ceilings, disabled/unpriced and simultaneous restrictions.
It preserves funds-before-cap precedence and selected-resource enforcement: a
money cap elsewhere is not reconciled; payment itself shrinks a money-derived
building ceiling. A minimum that prevents the exact requested output is also
rejected. Successful costs, resulting balances and construction facts are checked;
rejected whole snapshots and file bytes remain identical. Missing legacy resource
maps are not normalized by viewing; concurrent eligible previews cannot reserve
or bypass the single remaining building slot.

EN/UK cases check all six display/button states, labels/emojis, stored escaped
overrides, unchanged Deal/Decision/War/Back/Main Menu actions and changed funds,
price validity, cap, disabled status, ownership and WT between rendering/clicking.
The existing modifier-price keyboard fixture now has exactly enough money: its
three unchanged price assertions still test modified costs, while new tests
explicitly cover hiding unaffordable actions. Exact long-page round trips now
include the new purchase section alongside G7 limits; no existing content or
stale-authority assertion was removed.

`tests/test_private_chat_boundary.py` carries distinct owned building counts/caps,
disabled/available types and private purchase information through long EN/UK
pages in Normal/Testing/Showcase. Foreign balances/caps remain absent and views
leave all three snapshots/files/facts/receipts unchanged. New routed purchases
check success, live old-button cap rejection, privileged nonowners, shared chats,
mode-generation invalidation, reload and inactive-file isolation. Existing
multi-country, Spirit/Decision, Deal, authorization, persistence and mode suites
remain part of the focused/full gates.

A separate deterministic comparison against `101926364937f5f56f5b57b0afa88748192ace2c`
executed the original and current services over 1,500 synthetic states using
isolated in-memory commit copies. Complete `PurchaseResult` fields and resulting
states matched in every case: 198 success, 268 insufficient, 151 unauthorized,
274 unavailable, 91 disabled, 227 invalid and 291 capped. Cases varied quantities,
prices, factors, WT, Spirits/Conditions, money, fixed/ratio caps and overrides.
For authorized one-unit cases, assessment status/cost also matched execution.
This supplements the permanent explicit-expectation and real-file tests.

Commands run from the repository root, with temporary databases,
`remote_mirror=None`/fake mirrors and fake Telegram transports:

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_building_purchase_assessment.py tests/test_building_pricing.py tests/test_resource_caps.py tests/test_country_resource_caps.py tests/test_resource_cap_safety.py tests/test_effective_resource_limits.py tests/test_wt_rules.py tests/test_campaign_modifiers.py tests/test_player_country_flows.py tests/test_country_pagination.py tests/test_ownership.py tests/test_private_chat_boundary.py tests/test_admin_authorization_boundaries.py tests/test_application_services.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_sandbox_role_isolation.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_keyboards.py tests/test_cap_exempt_deals.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

Final behavioral validation on 2026-10-22:

| Gate | Result |
| --- | --- |
| Focused pricing/caps/WT/Country/modifier/authority/persistence/mode gate (23 modules) | **1,142 passed**, 31.72 s |
| Full Core | **1,882 passed**, 54.81 s |
| Full hermetic suite | **4,221 passed, 1 failed**, 120.39 s |
| Test-mode classification | **PASS**: 1,882 Core + 2,340 Edge = 4,222; no overlap or stale entries |
| Documentation | **PASS**: 27 Markdown files, 272 internal links/anchors, 156 source references |
| Working/staged `git diff --check` | **PASS** |

The full suite is **failing only** on the pre-existing
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
391 actual versus 385 expected. Its assertion/snapshot is unchanged. AST comparison
against starting HEAD proves every callback expression is identical; the sorted
expression SHA256 remains
`a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
No new informational callback is introduced.

Actual excerpts rendered from a synthetic country with money 180, three of each
building, shipyard max=3, WT=50, global Factory/Shipyard factors=.5 and otherwise
neutral factors (the only active Buy button is Factory):

```text
EN
• 🏦 Factory — 125: Available.
Base 200 + current WT surcharge 50, then price modifiers and rounding → 125.
• 🏭 Military Factory — 300: Insufficient funds; current money 180.
• ⚓️ Shipyard — 150: Building cap reached or exceeded (3 / 3; ceiling after payment).

UK
• 🏦 Фабрика — 125: Доступно.
Базова ціна 200 + поточна надбавка WT 50, далі множники ціни й округлення → 125.
• 🏭 Військовий завод — 300: Недостатньо коштів; поточні фінанси 180.
• ⚓️ Верф — 150: Межі будівель досягнуто або її перевищено (3 / 3; межа після оплати).
```

After disabling Factory and setting an invalid legacy Shipyard price factor,
the same renderer produces these informative lines without their Buy buttons:

```text
EN
• 🏦 Factory: Disabled by the current country configuration.
• ⚓️ Shipyard: Price unavailable: no valid current purchase price.
UK
• 🏦 Фабрика: Вимкнено поточними налаштуваннями країни.
• ⚓️ Верф: Ціна недоступна: немає коректної поточної ціни покупки.
```

The screen explicitly says availability is for one building now and is checked
again when buying. Continuing WT surcharges are separate from once-only threshold
effects. It does not promise capacity/price reservation, explain private foreign
conditions or adjudicate manual construction rules. Disabled/invalid-price gates
short-circuit; the first rejection is not a list of every restriction. G7 retains
current saved limits; purchase ceilings use the post-payment projection instead.
No campaign definitions, production databases, live Telegram, R2, Heroku or
deployment were touched. Stop after G8 for independent review; G9 is excluded.

## Durable WT capture (G10a)

G9 is the accepted design; [G10a](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) implements
pending intent capture only. G10b delivery/retries/fences and G11 source capture
are not implemented. No production database, remote backup, Telegram service or
deployment is used by these checks.

`tests/test_private_notification_capture.py` supplies permanent Core regressions
for explicit SysAdmin/expected-instance/cutover activation; legacy/no-backfill,
unsupported/malformed/unknown-field preservation; automatic/Admin/manual/Decision/
scheduled WT; multiple thresholds/countries and frozen canonical controllers;
actual zero-floor/fixed/ratio-cap/aggregate-pool deltas; Trigger completion before
capture and excluded non-WT facts. Nested/deferred/compatibility paths assert no
early save or group, raw-write bypass rejection without losing pending facts,
once-only projection at flush, and rollback of gameplay,
receipts, facts, Trigger results and ID allocation after injected projector,
validation, serialization, save, fsync and atomic-replace failures. Assertions
compare original snapshots and exact file bytes. Competing manual/automatic
attempts produce one group per occurrence/country; reload produces no duplicates.

Import tests retain both queues in inert archives, allocate a fresh disabled
instance, preserve unrelated imported fields and prove fresh prospective activation
in all modes. Runtime switches/reloads retain independent mode IDs/files with a
transport that fails if sending is attempted. Private exports include the complete
extension. Separate enabled/disabled runs assert identical gameplay/facts/receipts.

Synthetic examples: requested −100 money with 30 available captures −30; requested
+100 at final max 60 with initial 30/40/50 captures +30/+20/+10; 10 regular + 5
exempt divisions with requested −100 captures one aggregate −15. Empty-controller
groups remain inspectable with no recipients. Later controllers do not inherit
older content.

Commands (temporary local databases, `remote_mirror=None` and fake services):

```bash
.venv/bin/python -m pytest -q tests/test_private_notification_capture.py
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_private_notification_capture.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_wt_rules.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_trigger_dispatch.py tests/test_event_facts.py tests/test_r2_recovery.py tests/test_remote_mirroring.py tests/test_test_mode.py tests/test_showcase_mode.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

Final validation on 2026-10-23:

| Gate | Result |
| --- | --- |
| New G10a module | **107 passed**, 4.06 s |
| Focused persistence/WT/Trigger/facts/recovery/mirroring/modes including G10a (13 modules) | **444 passed**, 8.95 s |
| Full Core | **1,989 passed**, 68.57 s |
| Full hermetic suite | **4,328 passed, 1 failed**, 140.71 s |
| Test-mode classification | **PASS**: 1,989 Core + 2,340 Edge = 4,329; no overlap/stale entries |
| Documentation | **PASS**: 29 Markdown files, 346 internal links/anchors, 159 source references |
| Working/staged diff whitespace | **PASS** |

The only full-suite failure is the unchanged baseline
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
391 actual callback expressions versus 385 expected. Its assertion/snapshot was
not changed. AST comparison against starting `d272923216f9f927536c4e179ee199d9d1325f9f`
proves all expressions identical; the sorted SHA256 remains
`a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
No other failures occurred. No Telegram callbacks or delivery capability were added.
Main remains unchanged; no production files, remote backups, deployment or live
activation were touched. Stop after G10a for independent review.

## Durable transport state (G10b1)

[G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) implements internal durable
state/CAS only; G10a capture is unchanged. G10b2 actual delivery, retries/scheduling,
exclusive writer/runtime fencing and G11 source capture remain unimplemented.
No production route calls the new methods. No live activation, database, Telegram,
remote storage or deployment is used by these checks.

`tests/test_notification_delivery.py` exercises a fixed specification matrix of
all eight states against every operation, independent of the implementation's
allowed-transition table. Legal operations validate and reload; illegal operations
compare exact snapshots/file bytes. Each legal operation compares the entire
aggregate with only the addressed recipient transport row replaced, while traps
reject calls to commit, raw write/finalization, capture, WT and Trigger hooks.
This protects balances, receipts, facts, Trigger state, archives, content, sequence
and other recipients, rather than only selected balances. Every test traps
`Bot.send_message` and the Telegram network API (`Bot._do_post`) and asserts no call.

Additional cases cover competing thread claims, duplicate attempts, stale tokens,
boot/generation/instance/mode/recipient mismatch; renewal without shortening,
expiry with active/unknown/dead tasks; new-boot restart before send/after hypothetical
acceptance/ack save failure; ambiguous and temporary retry, server rate delay,
partial successful IDs, final confirmation and terminal-state retry prohibition.
Audited SysAdmin recovery, worker error suspension, revoked ownership returning,
privileged nonowners, country deletion and foreign recipients are explicit.
Pending batches, deferred gameplay and reentrant mutator calls reject transport.
Unknown fields survive extension/content/transport/recipient/lease/history/error/
audit transitions; closed attempts retain lease/preceding-error evidence.
Malformed states/chronology/lease/history/classifications and invalid clocks,
intervals or successful IDs fail closed. All eight states reload and archive on
ordinary import in Normal/Testing/Showcase, with fresh disabled instances.

Claim, confirm and recovery each inject candidate-validation, save, serialization,
fsync and atomic-replace failures. Every failure preserves memory, exact disk bytes
and attempts, removes temporary siblings, and allows retry with the same expectation.
The unchanged `tests/test_private_notification_capture.py` remains the capture
compatibility gate. All databases are temporary with `remote_mirror=None`, injected
clocks and synthetic transport outcomes; there is no actual sender.

Commands from repository root:

```bash
.venv/bin/python -m pytest -q tests/test_notification_delivery.py
.venv/bin/python -m pytest -q tests/test_notification_delivery.py tests/test_private_notification_capture.py
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_notification_delivery.py tests/test_private_notification_capture.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_wt_rules.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_trigger_dispatch.py tests/test_event_facts.py tests/test_ownership.py tests/test_r2_recovery.py tests/test_remote_mirroring.py tests/test_test_mode.py tests/test_showcase_mode.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

Synthetic whole-JSON measurements on 2026-10-23 used two countries/two WT groups,
one recipient with 0/100/1,000 retained temporary failures, real temporary local
files/fsync, no mirror/network, and five claim/confirm samples per size. History
was built with the pure reducer and validated before measurement. Each sample
reset to the same snapshot outside the timed section. Medians include service
CAS, full validation/deep copies, serialization, fsync and publication:

| Retained prior attempts | Snapshot bytes | Claim median | Confirm median |
| --- | --- | --- | --- |
| 0 | 10,033 | 1.34 ms | 1.35 ms |
| 100 | 146,435 | 9.46 ms | 9.55 ms |
| 1,000 | 1,374,937 | 93.44 ms | 86.92 ms |

These local samples demonstrate growth, not a worst-case campaign, throughput
budget or deployment SLA. Many countries/groups/facts, slower disks and larger
histories can be worse. G10b2 must measure representative aggregate sizes and
lease/drain latency before selecting operational defaults. Retention remains
unbounded; this phase introduces no pruning or storage migration.

Final validation on 2026-10-23:

| Gate | Result |
| --- | --- |
| New transport module | **249 passed**, 4.39 s |
| Transport plus unchanged G10a capture | **356 passed**, 7.54 s (G10a: 107 cases) |
| Focused persistence/WT/Trigger/facts/ownership/recovery/mirroring/modes (15 modules) | **718 passed**, 9.63 s |
| Full Core | **2,238 passed**, 64.82 s |
| Full hermetic suite | **4,577 passed, 1 failed**, 117.89 s |
| Test-mode classification | **PASS**: 2,238 Core + 2,340 Edge = 4,578; no overlap/stale entries |
| Documentation | **PASS**: 30 Markdown files, 362 internal links/anchors, 161 source references |
| Working/staged whitespace checks | **PASS** |

AST comparison against starting `dd1ec1980e763adf17fba13e7aded9c0306771e9`
proves every callback expression unchanged: 391 expressions, sorted SHA256
`a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
The sole full-suite failure is the pre-existing
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`, which
still expects 385; its test/snapshot is unchanged. No new test failures occurred. Main, live databases, remote storage and deployment are unchanged.
G10b1 adds no production transport caller. Stop for independent review before G10b2.

## Private WT worker (G10b2)

[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) implements delivery and runtime
fencing on the feature branch. G10a capture and G10b1 state/CAS contracts remain.
At that G10b2 gate, G11 was unimplemented; current production capture is covered
[below](#durable-production-capture-g11-pa). Tests use temporary JSON, `remote_mirror=None`, synthetic
players, fake PTB transports, injected clocks/randomness and blocked requests.
There is no live bot run, database/remote storage operation, activation or deployment.

`tests/test_notification_worker.py` is Core. It exercises success/whole-group
pagination/partial IDs; pre/post-acceptance ambiguity; actual PTB classification,
rate-after beyond one hour, global credential suspension, malformed rendering,
indefinite outages, claim/ack/recovery save faults, both crash windows, fresh-boot
recovery, stale tokens, confirmed non-replay and duplicate-worker/manager rejection.
Blocked sends test mode switch, import, reset, shutdown and synchronous identity
mutation rejection, cancellation resistance/repeated failed drains, between-page
revocation, late successful IDs, live lease renewal and no runtime lock deadlock.
Batch delete/recreate and controller remove/re-add revoke old content while fresh
same-commit capture retains current eligibility; rollback preserves exact bytes.
Tests cover multi-country/frozen controllers, privileged nonowners, unregistered
recipients, all three modes/language storage, current-language retry, EN/UK/pools/
opposing/zero deltas, clamped losses, HTML/UTF-16 pagination, current versus historic
pricing and World War independence. Slow writes keep the loop live; cancellation
waits for actual write termination before lock release/publication. Subprocess
tests prove local ownership exclusion and abnormal-exit release; startup faults
prove release without waiting for garbage collection and exclusion before audit,
restore or Telegram effects.

The unchanged G10a and G10b1 suites remain permanent compatibility gates. Existing
startup/restart fixture helpers now explicitly stop prior workers, shut down the
application and release ownership before building the next instance. Their prior
behavioral assertions remain. Architecture inventory adds the authorized
`post_stop` lifecycle hook; i18n inventories enumerate the new finite keys.
The callback count/fingerprint assertion is unchanged.

Commands, run from the repository root:

```bash
.venv/bin/python -m pytest -q tests/test_notification_worker.py tests/test_notification_delivery.py tests/test_private_notification_capture.py
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_notification_worker.py tests/test_notification_delivery.py tests/test_private_notification_capture.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_wt_rules.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_trigger_dispatch.py tests/test_event_facts.py tests/test_ownership.py tests/test_r2_recovery.py tests/test_remote_mirroring.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_trade_startup.py tests/test_database_upload.py tests/test_action_delivery.py tests/test_decision_failure_public_compatibility.py tests/test_resolutions.py tests/test_trade_notifications.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python scripts/measure_notification_worker.py
git diff --check
git diff --cached --check
```

Synthetic workload measurements and actual rendered EN/UK examples are recorded
in the G10b2 implementation note. Measurements cover up to 1,000 groups / 2,000
retained attempts, ten countries/twenty recipients, long localized pages, slow
writes, rate limits and outages. These are bounded local probes, not a production
capacity or recovery-point guarantee. The whole-JSON growth, possible duplicates,
unretractable accepted messages and unsupported multi-host operation remain explicit.

Final G10b2 validation on 2026-10-23:

| Gate | Result |
| --- | --- |
| New worker/runtime module | **77 passed**, 6.14 s |
| Unchanged G10a + G10b1 | **356 passed**, included in the focused gate |
| Focused persistence/WT/Trigger/ownership/modes/existing notifications (23 modules) | **975 passed**, 22.20 s |
| Full Core | **2,315 passed**, 45.72 s |
| Full hermetic suite | **4,654 passed, 1 failed**, 115.09 s |
| Test-mode classification | **PASS**: 2,315 Core + 2,340 Edge = 4,655; no overlap/stale entries |
| Documentation | **PASS**; checker covers the new note and operating links |
| Working/staged whitespace checks | **PASS** |

The only full-suite failure remains
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
391 expressions versus 385 expected. Its count/fingerprint assertion is unchanged.
AST comparison with starting `6051282` proves every callback expression identical:
SHA256 `a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
No new test failures remain. The commit contains only G10b2 implementation,
verification and documentation; main, live state, remote storage, deployment and
production cutover are unchanged. Stop for independent review; G11 is excluded.


## Durable production capture (G11-Pa)

[Contract](POSTGAME_G11PA_PRODUCTION_CAPTURE.md). All checks use temporary local
state, `remote_mirror=None`, synthetic facts and fake transports; no live bot/data.

```bash
.venv/bin/python -m pytest -q tests/test_production_notification_capture.py tests/test_private_notification_capture.py tests/test_notification_delivery.py tests/test_notification_worker.py tests/test_move_decision_production.py tests/test_hotfix_happiness_production.py
.venv/bin/python -m pytest -q -m core
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

The new Core module covers normal and modified yields, exact full happiness,
each disabled building, fixed/country/ratio caps and exempt pools, zero production,
registered multi-country ownership frozen at the outer save, rollback at projection/
serialization/save/fsync/replace, batch/deferred reconciliation, concurrent/stale
moves, reload, prospective independent cutovers, mode/import isolation, malformed
and compatible records, and WT coexistence in one transaction. Fake WT scans prove
production pending, expired claimed and rate-limited rows never reach rendering,
claim/recovery or WT cooldown/backlog accounting, even with a scan limit of one.
Production-only queues stay inert. Existing capture/transport/worker suites protect
WT compatibility. Actual run results are recorded after validation below.

Executed acceptance (2026-10-24): focused **607 passed**, including **45** new
production cases; Core **2,360 passed / 2,340 deselected**; complete hermetic suite
**4,699 passed / 1 failed**. Test-mode collection: **PASS**, 2,360 Core + 2,340 Edge
= 4,700 total, no overlap or stale entries. Documentation: **PASS**, 32 Markdown
files, 399 internal links/anchors and 194 source references. Working and staged
`git diff --check`: **PASS**.

The sole complete-suite failure remains
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**391 actual versus 385 expected**. The same test independently fails against an
isolated tracked-code archive of starting HEAD
`a5a37bf99b36a18637d4b0d7523bec92d1eed9ab`. Starting/current callback inventories
both contain 391 expressions with identical SHA256
`a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
Its assertion/fixture and every callback expression are unchanged. No new failures
remain. No live Telegram, production data access, deployment, cutover or merge was
performed. G11-Pb remains unimplemented; stop for G11-Pa independent review.

## Private production delivery (G11-Pb)

[G11-Pb contract](POSTGAME_G11PB_PRODUCTION_DELIVERY.md). All checks use temporary
files, synthetic gameplay, `remote_mirror=None`, fake Telegram and injected clocks.
No live bot, production data access, deployment or cutover was performed.

```bash
.venv/bin/python -m pytest -q tests/test_production_notification_delivery.py tests/test_production_notification_capture.py tests/test_notification_worker.py tests/test_notification_delivery.py tests/test_private_notification_capture.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -m core
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python scripts/measure_notification_worker.py --mixed
git diff --check
```

The 28 new Core cases cover EN/UK capped actual-versus-requested production,
immutable historical content despite changed modifiers, delivery/reload/confirmed
silence, temporary/ambiguous/permanent outcomes, real partial-page failure and
whole-group retry in a changed language, claim/ack save failures and crash/restart
recovery, frozen recipients/current ownership (including between pages), identity
controls and in-flight drains, Normal/Testing/Showcase isolation, inert import
archives/prospective activation, mixed due ordering, shared server cooldown and
nonblocking ordinary retry schedules, UTF-16 HTML pagination/escaping, multi-country
ownership and rejection of unsupported families. Two deterministic mixed-workload
cases prove one live sender and one claim/ack save pair against 200 groups and 400
recipient rows while keeping the runtime lock available during network waits.

The Pa capture module retains its capture regressions. Its four Pa-only exclusion
cases now assert expressly authorized production delivery/recovery/coexistence and
production-only instances; frozen content remains checked. Existing WT worker,
transport, capture and i18n tests remain part of the focused gate. Local workload
measurements and their limits are recorded in the contract.

Executed acceptance (2026-10-24): focused **513 passed**, including all **28** new
delivery cases; Core **2,388 passed / 2,340 deselected**; complete hermetic suite
**4,727 passed / 1 failed**. Test-mode collection: **PASS**, 2,388 Core + 2,340 Edge
= 4,728 total with no overlap or stale entries. Documentation: **PASS**, 33 Markdown
files, 421 internal links/anchors and 196 source references. Working and staged
`git diff --check`: **PASS**. The mixed offline probe completed all three sizes;
both families rendered, six pages/three acknowledgements per probe and maximum
one live sender. At 1,000 mixed groups the median claim scan was 621.41 ms;
see the contract for full measurements and limits.

The sole complete-suite failure remains
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**391 actual versus 385 expected**. It independently reproduces in an isolated
tracked-code archive of starting HEAD `258a39c0f9b559380a221fdccdfe692bfb218a87`.
Starting/current inventories both contain 391 callback expressions with SHA256
`a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
Its test/fixture and every callback expression remain unchanged. No new failures
remain. No live database/Telegram access, cutover, deployment or merge occurred.
Stop after G11-Pb for independent review; Trigger/Spirit work remains unstarted.

## Durable Trigger capture (G11-Sa)

[G11-Sa contract](POSTGAME_G11SA_TRIGGER_CAPTURE.md) adds capture only under an
independent prospective `trigger` cutover. All checks use temporary paths,
`remote_mirror=None` and fake transports. No live database, cutover, Telegram,
deployment or merge is involved.

```bash
.venv/bin/python -m pytest -q tests/test_trigger_notification_capture.py tests/test_private_notification_capture.py tests/test_production_notification_capture.py tests/test_notification_delivery.py tests/test_notification_worker.py tests/test_production_notification_delivery.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_trigger_dispatch.py tests/test_spirits.py tests/test_resolutions.py tests/test_resolution_foreign_conditions.py
.venv/bin/python -m pytest -q -m core
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

The 57 new Core cases exercise every Trigger source kind, exact opaque operation
IDs and accepted revisions, delayed Decision-sourced grants, recurring Spirit ticks,
chains, foreign/no-controller effects, mixed pools/opposing deltas, skipped/failed/
zero/dispatched occurrences, verified and missing/foreign/late Spirit evidence,
fixed/ratio/country-floor reconciliation, final batch ownership, deferred boundaries,
projection/save/serialization/fsync/replace rollback, concurrent cutover/events,
legacy reload, import/mode isolation and compatible/malformed state. Capture-enabled
and disabled worlds retain identical gameplay. Fake worker tests prove Trigger-only
queues remain idle and mixed WT/production delivery never renders or claims Trigger
records, even with a one-candidate scan limit. CAS independently rejects a Trigger
claim. Non-Decision terminal Resolution effects remain a separate capture task;
Resolution-caused child Trigger grants retain their own eligible facts.

The known callback-inventory failure independently reproduces in an isolated
tracked-code archive of starting HEAD
`d4df6efa4b60576d2dfd70ab9a30b7d9fa4bef72`: 391 actual versus 385 expected in
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`.
AST comparison proves all starting/current callback expressions identical, with
sorted SHA256 `a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
The inventory assertion/fixture is unchanged.

Executed acceptance (2026-10-24): focused **789 passed** (including all **57** new
cases); Core **2,445 passed / 2,340 deselected**; complete hermetic suite
**4,784 passed / 1 failed**. The sole failure is the unchanged callback inventory
above. Test-mode collection: **PASS**, 2,445 Core + 2,340 Edge = 4,785 total, no
overlap/stale entries. Documentation: **PASS**, 34 Markdown files, 440 internal
links/anchors and 196 source references. Working/staged `git diff --check`: **PASS**.
No assertions/fixtures were weakened. No live activation, deployment or merge was
performed. Stop after G11-Sa for independent review; Trigger delivery remains disabled.

## Private Trigger delivery (G11-Sb)

[G11-Sb contract](POSTGAME_G11SB_TRIGGER_DELIVERY.md). Tests use temporary files,
`remote_mirror=None`, synthetic gameplay and fake Telegram. No live activation,
production data access, deployment or merge is performed.

```bash
.venv/bin/python -m pytest -q tests/test_trigger_notification_delivery.py tests/test_trigger_notification_capture.py tests/test_production_notification_delivery.py tests/test_notification_worker.py tests/test_notification_delivery.py tests/test_private_notification_capture.py tests/test_production_notification_capture.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_trigger_dispatch.py tests/test_spirits.py tests/test_resolutions.py tests/test_resolution_foreign_conditions.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python scripts/measure_notification_worker.py --triggers
git diff --check
git diff --cached --check
```

The new Core module covers generic/verified Spirit rendering with current own-source
visibility, frozen labels after rename/deactivation, missing/foreign/malformed
sources and invalid witnesses, direct/delayed/recurring timing, foreign and chained
effects, caps/opposing deltas/military pools, hidden metadata, EN/UK pagination,
ambiguous/temporary/permanent outcomes, partial sends and current-language retries,
claim/ack faults and restart recovery, frozen recipients/ownership loss and source
visibility loss between pages, mode drains/isolation, import archives, public
Decision/Resolution duplicate exclusion, chronological three-family delivery,
shared server cooldown and ordinary retry fairness.

Six bounded growth cases exercise 60/300 groups, 20/100 Trigger occurrences,
growing event/attempt history and every family selected first. They require a
claim-to-request bound under five seconds, exactly one live sender and claim save,
no extra writes from scans while network I/O is held, an available runtime lock,
two real localized pages and one whole-group acknowledgement save.

Sa's two capture-only exclusion cases now assert authorized shared delivery and
unchanged frozen content. Pb's unsupported-family test uses an unsupported value.
An existing production-only test now advances its injected clock to the new
content's creation time, avoiding a real-second boundary causing a false
`clock_regression`; all behavioral assertions remain unchanged.

Offline probe observations on 2026-10-24 (real temporary JSON/fsync, fake Telegram,
virtual pacing, ten countries/two recipients, one retained failure per row):

| Groups / Trigger occurrences / event facts | Bytes | Claim scan median | Attempt median | Largest event-loop gap |
| --- | --- | --- | --- | --- |
| 300 / 100 / 720 | 2,357,892 | 169.45 ms | 374.45 ms | 25.19 ms |
| 1,500 / 500 / 3,560 | 11,589,632 | 845.77 ms | 1,804.10 ms | 54.86 ms |
| 1,500 / 500 / 3,560, extra 50 ms/save | 11,589,632 | 917.48 ms | 1,934.77 ms | 51.49 ms |

Each probe rendered all three families, sent twelve pages, confirmed six attempts
and observed one live sender. Retained prior attempts grew from 600 to 3,000.
These bounded local samples are not a production SLA; whole-JSON/history growth,
ambiguous duplicates and asynchronous remote recovery limitations remain.

Executed acceptance (2026-10-24): focused **857 passed** (42.73 s), including
**61 new Core cases**; Core **2,506 passed** (61.73 s); complete hermetic suite
**4,845 passed / 1 failed** (121.44 s). Test-mode classification: **PASS**,
2,506 Core + 2,340 Edge = 4,846, with no overlap or stale entries. Documentation:
**PASS**, 35 Markdown files, 461 internal links/anchors and 196 source references.
Working/staged whitespace checks: **PASS**.

The sole complete-suite failure remains
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**391 actual versus 385 expected**. It independently reproduces in an isolated
tracked-code archive of starting HEAD `9dadf2ec91a6e5e7ef26b203e01316dd805063f4`.
Starting/current callback inventories both contain 391 expressions with identical
SHA256 `a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
The inventory assertion/fixture and every callback expression remain unchanged.
No new failures remain. No gameplay/capture/schema changes, live database/Telegram
access, activation, deployment or merge occurred. Stop after G11-Sb for independent
review; remaining notification phases require separate authorization.

## Durable Resolution capture (G11-Ra)

[G11-Ra contract](POSTGAME_G11RA_RESOLUTION_CAPTURE.md). Checks use temporary files,
synthetic requests/facts, `remote_mirror=None` and fake Telegram. No live database,
activation, Telegram run, deployment or merge is performed.

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_resolution_notification_capture.py tests/test_trigger_notification_delivery.py tests/test_trigger_notification_capture.py tests/test_production_notification_delivery.py tests/test_notification_worker.py tests/test_notification_delivery.py tests/test_private_notification_capture.py tests/test_production_notification_capture.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_trigger_dispatch.py tests/test_spirits.py tests/test_resolutions.py tests/test_resolution_foreign_conditions.py tests/test_action_delivery.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

The new Core module covers terminal success/applied decline, pending/continued,
failed prerequisites/execution and stale/unauthorized responses; opaque identities,
accepted staged/optional/bound effects, foreign/no-controller privacy, fixed/ratio/
floor/exempt caps, zero/opposing deltas and final outer reconciliation; registered
controllers frozen at commit; projection/save/serialization/fsync/replace rollback;
prospective independent authorized cutover, pending-before-cutover, no historical
backfill, concurrent finalizers, deferred boundaries, reload, compatible/malformed
state and Normal/Testing/Showcase import archives. Exact public Decision/Decision-
sourced Trigger exclusions preserve independent child Trigger grants. Enabled and
disabled capture worlds have identical gameplay. Four-family capture coexists;
fake worker scans with limit one exclude Resolution pending, expired claimed and
rate-limited records before rendering/recovery/cooldown/backlog accounting. CAS,
renderer and runtime permits independently reject Resolution delivery.

The known callback-inventory failure independently reproduces in an isolated
tracked-code archive of starting HEAD
`1d43e8f3640bead436d168d545c6eae5b7e3e3b1`:
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`,
391 actual versus 385 expected. Starting/current callback AST inventories match
exactly, SHA256 `a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
Its assertion/fixture and every callback expression remain unchanged.

Executed acceptance (2026-10-24), on the final source state:

| Gate | Result |
| --- | --- |
| New Resolution Core module | **63 passed**, 3.31 s |
| Focused capture/delivery/Resolution/source regressions (17 modules) | **942 passed**, 15.94 s |
| Full Core | **2,569 passed**, 80.43 s |
| Full hermetic suite | **4,908 passed, 1 failed**, 153.98 s |
| Test-mode classification | **PASS**: 2,569 Core + 2,340 Edge = 4,909, no overlap/stale entries |
| Documentation | **PASS**: 36 Markdown files, 484 internal links/anchors, 196 source references |
| Working/staged whitespace checks | **PASS** |

The only full-suite failure is the independently reproduced unchanged callback
inventory above; no new failures remain. No existing assertions or fixtures were
weakened. No live data/Telegram access, activation, deployment or merge occurred.
Stop after G11-Ra for independent review; G11-Rb is not authorized by capture.

## Private Resolution delivery (G11-Rb)

[G11-Rb contract](POSTGAME_G11RB_RESOLUTION_DELIVERY.md). All checks use temporary
files, synthetic requests/facts, `remote_mirror=None` and fake Telegram. No live
activation, production data access, issue #223 edit, deployment or merge occurs.

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_resolution_notification_delivery.py tests/test_resolution_notification_capture.py tests/test_trigger_notification_delivery.py tests/test_trigger_notification_capture.py tests/test_production_notification_delivery.py tests/test_notification_worker.py tests/test_notification_delivery.py tests/test_private_notification_capture.py tests/test_production_notification_capture.py tests/test_resolutions.py tests/test_resolution_foreign_conditions.py tests/test_action_delivery.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

The 37 new Core cases cover generic EN/UK messages/HTML/UTF-16 pagination/privacy,
terminal success and applied decline effects, foreign/multiple controllers and
empty envelopes, caps/opposing deltas/military pools, whole-group partial retries
in the current language, ambiguous/temporary/permanent outcomes, claim/ack save
failures, both crash windows and restart/stale-token recovery, current ownership
before/between pages, in-flight mode/identity/import drains, independent mode
queues/languages/instances, import archives/prospective reactivation, public
Decision duplicate exclusion and independent child Trigger effects, four-family
chronological queues, shared server cooldown and ordinary retry fairness.

Eight growing-history cases use 80/400 groups, 20/100 Resolutions, 20/100 Trigger
occurrences, growing event facts and 160/800 retained prior attempts. Every family
is selected first at each size. Assertions bound claim-to-request under five
seconds, one live sender/claim save, no extra scans writing while the request is
held, an available runtime lock, two real localized pages and exactly one whole-
group acknowledgement save with gameplay unchanged. These are bounded local
regressions, not a production SLA. The offline fixture gains optional synthetic
Resolution history; existing probe CLI modes retain their meanings.

Ra's six original family-exclusion cases now assert authorized shared delivery,
lease recovery and rate waits without changing frozen content. Its permit case
now admits an exact owned Resolution claim and rejects a stale token. The remaining
capture/rollback/provenance/privacy/import checks retain their original assertions.
The Trigger allowlist assertion includes the newly authorized family. The i18n
inventory lists the new finite keys and shared pool descriptions.

The known callback-inventory failure independently reproduces in an isolated
tracked-code archive of starting HEAD
`3328a159d952dc7432605ef158252497e7a81117`:
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`,
391 actual versus 385 expected. Starting/current callback AST inventories are
identical, SHA256 `a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
Its assertion/fixture and every callback expression are unchanged.

Executed acceptance (2026-10-25), on the final source state:

| Gate | Result |
| --- | --- |
| New Resolution delivery module | **37 passed**, 42.46 s |
| Focused capture/delivery/Resolution/i18n regressions (13 modules) | **832 passed**, 96.87 s |
| Full Core | **2,606 passed**, 115.52 s |
| Full hermetic suite | **4,945 passed, 1 failed**, 232.09 s |
| Test-mode classification | **PASS**: 2,606 Core + 2,340 Edge = 4,946, no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 506 internal links/anchors, 196 source references |
| Working/staged whitespace checks | **PASS** |

The sole full-suite failure is the independently reproduced unchanged callback
inventory above. No new failures remain. No valid assertions/fixtures were weakened;
only the explicitly authorized Resolution delivery-exclusion expectations changed.
No live data/Telegram access, production activation, issue #223 edit, deployment
or merge occurred. That was the G11-Rb review gate; the separately authorized
G11b implementation and validation are recorded below.

## Player World Overview (G11b)

Main menu → **🌍 World Overview** (`menu:world`) is read-only and available to
registered players without country selection or assignment (Q12 Option B).
`tests/test_world_overview.py` uses temporary JSON, `remote_mirror=None`, fake
Telegram and real routing. No live data, Telegram, notification cutover or deployment
is involved.

```bash
.venv/bin/python -m pytest -q tests/test_world_overview.py tests/test_wt_rules.py tests/test_player_wars_ui.py tests/test_i18n_contract.py tests/test_building_pricing.py tests/test_private_chat_boundary.py
.venv/bin/python -m pytest -q tests/test_ownership.py tests/test_country_pagination.py tests/test_public_countries.py tests/test_test_mode.py tests/test_showcase_mode.py
.venv/bin/python -m pytest -q tests/test_keyboards.py tests/test_world_overview.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

The new Core module exercises both languages, no/single/multiple country ownership,
every default threshold boundary, upcoming/reached-but-unfired/automatic/manual
receipts, receipt reload and edited definition revisions, falling/rising WT,
custom/empty/pricing-only definitions and additive live pricing matched against
purchase calculations. World War changes independently in both directions.
My Wars reuses the existing history/selector and preserves its destination across
selector pages, with Back to the overview and live ownership checks. Long lists
cover 100 definitions, custom HTML/astral resource labels and 50 historical receipts.
User/message/chat/database/session/registration controls reject stale or forged
callbacks. All six Normal/Testing/Showcase transitions invalidate overview/war
controls, display the active mode’s WT/language and preserve all three database
snapshots and files. Player and operator views expose no Admin controls or private
country balances; successful and rejected reads never send notifications or write.

Executed acceptance (2026-10-25). Final Core/full runs include the composition
import correction:

| Gate | Result |
| --- | --- |
| WT/world/player-war/i18n/pricing/private-chat focused checks | **387 passed**, 77.38 s |
| Ownership/country pagination/public discovery/three-mode regressions | **123 passed**, 25.16 s |
| Keyboard/World Overview checks (all 65 new Core cases included) | **77 passed**, 9.78 s |
| Final architecture/World Overview/public discovery routing checks | **88 passed / 1 known inventory failure**, 19.09 s |
| Full Core after composition import correction | **2,671 passed**, 81.01 s |
| Full hermetic suite after composition import correction | **5,010 passed / 1 known inventory failure**, 159.95 s |
| Test-mode classification | **PASS**: 2,671 Core + 2,340 Edge = 5,011, no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 513 internal links/anchors, 198 source references |
| Working/staged whitespace checks | **PASS** |

The sole final-suite failure is the known inventory mismatch detailed below.
No new failures remain. All checks are hermetic; live Telegram appearance remains
unverified. No gameplay/schema/notification changes, live database access,
production activation, issue #223 edit, deployment or merge occurred. Stop after
G11b for independent review; G12 remains unstarted.

The callback-inventory assertion/fixture is unchanged. Its failure independently
reproduces in an isolated tracked-code archive of starting HEAD
`cd12082ef6dfabcde49fe012c4b533a2f8d9a0c6`: **391 actual / 385 expected** in
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`.
The starting AST inventory has SHA256
`a6c76a44afee62a0168503333c15835b00c14baec3e493c335f7c2521cac0603`.
The G11b inventory has **397** expressions, SHA256
`ca1aae65077f03f0c86e41ef96e5b1414af71e48f8de408b20623580989ccc7f`.
A multiset AST comparison retains every pre-existing callback expression and adds
exactly six: the World Overview menu button, its Back button, previous/next page,
Refresh and My Wars. The six additions are covered by the new routing tests.
The main-menu layout assertion now explicitly checks all six rows and every old
button plus World Overview; no valid behavior assertion was weakened. The
composition-root size/import-cycle checks retain their original assertions.


### Safe World Overview refresh refinement

World Overview catches only Telegram `BadRequest` containing “Message is not
modified”, case-insensitively, around its message edit. Unchanged Refresh and
repeated page callbacks complete quietly. Other `BadRequest` and transport errors
propagate unchanged. Validation, ownership/session/mode checks and callback routes
remain outside this edit-only handling; there are no gameplay or storage changes.

The 12 new EN/UK Core cases use actual `telegram.error.BadRequest` objects from
fake Telegram edits: unchanged Refresh and repeated second-page callbacks, entity
and missing-message failures, a different exception type with the same text, and
a successful WT/pricing refresh after a previous unchanged response. Every path
preserves the database snapshot/file and sends no notifications. Before the fix,
the six benign-response/recovery cases reproduced the exception; the six genuine
failure cases passed.

```bash
.venv/bin/python -m pytest -q tests/test_world_overview.py tests/test_wt_rules.py tests/test_player_wars_ui.py tests/test_main_helpers.py tests/test_private_chat_boundary.py tests/test_admin_countries_table_pagination.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

Executed refinement acceptance (2026-10-25), from starting HEAD
`38cb948ba1d2dd65ac254ba59211dacee4dda1a7`:

| Gate | Result |
| --- | --- |
| Focused World Overview/routing/WT/My Wars/edit-error checks | **267 passed**, 73.36 s |
| Full Core | **2,683 passed**, 83.43 s |
| Full hermetic suite | **5,022 passed / 1 known failure**, 144.43 s |
| Test-mode classification | **PASS**: 2,683 Core + 2,340 Edge = 5,023, no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 513 internal links/anchors, 198 source references |
| Working/staged whitespace checks | **PASS** |

The only full-suite failure remains
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**397 actual / 385 expected**. The fixture/assertion is unchanged. Starting/current
callback AST inventories are identical, SHA256
`ca1aae65077f03f0c86e41ef96e5b1414af71e48f8de408b20623580989ccc7f`.
No new failures remain. Validation uses fake transports and isolated JSON only;
live Telegram appearance remains unverified. No gameplay, live database, issue
#223, activation, deployment or merge changes. Stop for independent review;
do not begin G12.

## Country return context for Pending Choices (G12)

`tests/test_pending_country_context.py` uses synthetic accepted requests, temporary
JSON with `remote_mirror=None`, fake Telegram and the real callback router. Country
screens retain the originating country/page, filtered inbox page and detail page
through Help, target selection, proposal edits and response rendering. EN/UK counts
include future requests; unavailable requests expose no response controls.

The 61 new Core cases cover multiple controlled countries and independent messages,
filtered pagination, long escaped/astral text, Help/Back, target selection and saved
proposal revisions; current ownership/registration, forwarded users/messages/chats,
forged tokens/indexes, lost sessions, reloaded DB identity, generation changes,
active snapshot replacement and all six Normal/Testing/Showcase transitions.
A stage advancing to a third country keeps the original return country and sends
only the existing next-stage recipient. One controller resolves a shared-country
stage without extra signatures; repeated/stale responses leave data unchanged.
Navigation reads preserve the database snapshot/file and send no notifications.
Global/SysAdmin and future-request routing retain their existing behavior.

The two existing routed London approval cases now select the rendered buttons
because country entry uses opaque callbacks; all outcome/stale-response assertions
remain, with an added source-country balance check. No valid gameplay assertion
or callback-inventory fixture was weakened. Other country/Spirit read callbacks
retain their existing behavior across an in-process database reload; the new
database-identity check is confined to G12 entry and navigation.

```bash
.venv/bin/python -m pytest -q tests/test_pending_country_context.py
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_pending_country_context.py tests/test_player_country_flows.py tests/test_country_pagination.py tests/test_resolutions.py tests/test_resolution_foreign_conditions.py tests/test_decision_approvals.py tests/test_hotfix_1910_approvals.py tests/test_decision_target_slots.py tests/test_approval_contribution_timing.py tests/test_ownership.py tests/test_sandbox_role_isolation.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_i18n_contract.py tests/test_private_chat_boundary.py tests/test_player_wars_ui.py tests/test_world_overview.py tests/test_player_spirits.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

The known failure
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`
independently reproduces in an isolated tracked-code archive of starting HEAD
`cd3449c3bde09bd044ba8dafc793d99486fd1e07`: **397 actual / 385 expected**,
SHA256 `ca1aae65077f03f0c86e41ef96e5b1414af71e48f8de408b20623580989ccc7f`.
G12 has **398** expressions, SHA256
`626744507e2f21835c48e160ffe81b60b4a146aa7b441859924f046d90b596f4`.
The AST multiset adds the session envelope and replaces two navigation expressions
(country inbox Back and Help Back); global destinations retain their values.
The inventory fixture/assertion is unchanged.

No live database/Telegram access, issue #223 edit, activation, deployment or merge.
Live Telegram appearance remains unverified. That G12 review gate did not authorize
G13; the separately authorized implementation and validation are recorded below.

Executed acceptance (2026-10-25), after confining database identity checks to G12:

| Gate | Result |
| --- | --- |
| New G12 Core module | **61 passed**, 5.97 s |
| Focused country/Resolution/approval/role/mode/i18n/Spirit checks (18 modules) | **654 passed**, 47.67 s |
| Full Core | **2,744 passed**, 101.51 s |
| Full hermetic suite | **5,083 passed / 1 known inventory failure**, 175.31 s |
| Test-mode classification | **PASS**: 2,744 Core + 2,340 Edge = 5,084; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 522 internal links/anchors, 199 source references |
| Working/staged whitespace checks | **PASS** |

The sole full-suite failure is the independently reproduced callback inventory
above; no new failures remain. The Resolution service/domain, actionable
notification module, composition, database/schema/persistence and runtime manager
are byte-identical to starting HEAD. View-authority helpers and the public terminal
broadcast function have identical ASTs. Tests verify unchanged numeric approval
outcomes, one-response resolution and the exact next-stage recipient set.
No gameplay/schema/recipient changes, live access, activation, deployment or merge.
G12's independent review gate did not authorize G13; see its separate scope below.

## National Spirit saved and draft state (G13)

`tests/test_spirit_editor_state.py` adds 76 Core cases using temporary JSON,
`remote_mirror=None`, real Admin routing, fake Telegram and the runtime database
manager. No live database, Telegram, issue #223 edit, production activation,
deployment or merge is involved.

The EN/UK matrix covers activation and deactivation with unsaved name, description,
manual action and modifier edits; repeated already-set requests, unchanged saved
modifiers/effective calculations until Save, exact revision increments, old nonce
rejection and Save/reload. Back/Cancel through inputs, modifiers, description and
Help retains the draft; reopening from the list replaces only the draft, and the
Admin panel clears it. New Spirit creation, manual-action removal and missing saved
records have explicit state labels. Stale editors show current saved activation
without refreshing their revision or accepting writes. Lost Admin rejects Save and
activation. Atomic write failures in either state direction or Save retain the
snapshot, file, draft and nonce; successful retries persist only the requested
operation. Normal/Testing/Showcase cases verify persistence and Normal isolation;
all six mode transitions clear drafts and reject old Save/activation callbacks.

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_spirit_editor_state.py tests/test_admin_spirits.py tests/test_spirits.py tests/test_spirit_authoring.py tests/test_player_spirits.py tests/test_admin_authorization_boundaries.py tests/test_admin_help.py tests/test_admin_modifiers.py tests/test_trigger_sources.py tests/test_trigger_dispatch.py tests/test_i18n_contract.py tests/test_test_mode.py tests/test_showcase_mode.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

The known callback-inventory failure independently reproduces in an isolated
tracked-code archive of starting HEAD
`f8c3e78be76f9b46b2e56683090ab894e118e6e1`:
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`,
**398 actual / 385 expected**. Starting/current callback AST inventories are
identical, SHA256
`626744507e2f21835c48e160ffe81b60b4a146aa7b441859924f046d90b596f4`.
The inventory fixture/assertion is unchanged. No existing behavior assertion was
weakened; the i18n inventory adds the four finite draft-field label keys.

Executed acceptance (2026-10-25), on the final source state:

| Gate | Result |
| --- | --- |
| Focused Spirit/state-source/authorization/Help/i18n/mode checks (13 modules, all 76 new Core cases) | **356 passed**, 17.00 s |
| Full Core | **2,820 passed**, 83.72 s |
| Full hermetic suite | **5,159 passed / 1 known inventory failure**, 144.50 s |
| Test-mode classification | **PASS**: 2,820 Core + 2,340 Edge = 5,160; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 530 internal links/anchors, 201 source references |
| Working/staged whitespace checks | **PASS** |

The sole full-suite failure is the independently reproduced unchanged callback
inventory above; no new failures remain. The Spirit service/domain, database,
schema, persistence, runtime manager and composition are byte-identical to starting
HEAD. No gameplay, effects, calculation, schema or transaction changes occurred.
Live Telegram appearance remains unverified. G13 ended at its independent review
gate; separately authorized G14 is recorded below.

## Resource adjustment guidance and preview (G14)

`tests/test_resource_adjustment_preview.py` adds 92 Core cases using temporary JSON, `remote_mirror=None`,
real Admin/text routing, fake Telegram and the runtime database manager. EN/UK
coverage includes integer/formula/condition examples and existing integral-result
tolerance, delta and exempt exact set, regular/exempt balances, caps/floors,
collateral base/extra-resource cap reductions, negative extras and disabled resources. Single changes
remain immediate; bulk previews create no writes, facts, rewards, receipts or
notifications. Multi-page reviews retain every country, stay within Telegram
limits and offer Confirm only on the final page. All-skipped previews cannot commit.

Confirmation covers actor/input/token/database binding, changed balances, globals,
move, country roster, disabled resources, extra resources, caps, modifiers and
Admin authority, cancellation, failed-write rollback and fresh-input retry, reload,
single-use and concurrent submissions. Normal/Testing/Showcase tests cover bulk
commit, cancellation/failure, immediate exempt sets, independent Normal bytes and
all six mode transitions. Trigger tests distinguish direct adjustment results from
downstream rewards and ensure preview never consumes an occurrence or counter.
Existing resource notification and cap-order assertions now explicitly confirm
bulk previews before checking the unchanged outcomes. The i18n inventory names the
new finite Help/skip keys; no valid accounting assertion is weakened.

```bash
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_resource_adjustment_preview.py tests/test_admin_resource_adjust.py tests/test_cap_exempt_units.py tests/test_cap_exempt_queries.py tests/test_resource_cap_safety.py tests/test_effective_resource_limits.py tests/test_admin_help.py tests/test_admin_authorization_boundaries.py tests/test_admin_selector_identity.py tests/test_trigger_counters.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_i18n.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
git diff --cached --check
```

Executed acceptance (2026-10-26):

| Gate | Result |
| --- | --- |
| Focused adjustment/pool/cap/Help/authorization/Trigger/mode/i18n checks (14 modules) | **461 passed**, 11.36 s |
| Full Core | **2,912 passed**, 88.54 s |
| Full hermetic suite | **5,251 passed / 1 known inventory failure**, 170.22 s |
| Test-mode classification | **PASS**: 2,912 Core + 2,340 Edge = 5,252; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 537 internal links/anchors, 201 source references |
| Adjustment parser compatibility | All eight expression/condition helpers retain their starting ASTs |
| Compilation and working/staged whitespace checks | **PASS** |

The known `tests/test_phase6_architecture.py::test_callback_data_expression_inventory`
failure independently reproduces in an isolated tracked-code archive of starting
HEAD `6ca49b975c2ee22315b956890f188c84e5ba56df`: **398 actual / 385 expected**,
SHA256 `626744507e2f21835c48e160ffe81b60b4a146aa7b441859924f046d90b596f4`.
G14 has **402** callback expressions, SHA256
`f8517f961da5bae3089ffd858db2a02bb9eb957a029b07d72e4bdd68c73b6514`.
The four added expressions are preview pagination, Confirm, Cancel and contextual
input Help. The stale inventory assertion/fixture remains unchanged and is reported
separately from behavioral acceptance.

No live database/Telegram access, issue #223 edit, production activation, deployment
or merge. Live Telegram appearance remains unverified. Full-snapshot staleness is
intentionally conservative: unrelated saved changes also require a fresh preview.
G14 ended at its independent review gate. G15a was separately authorized; see below.


## Schedule and conditional previews (G15a)

`tests/test_campaign_previews.py` compares draft assessments with authoritative
scheduled execution and conditional modifier composition. It covers inclusive
start/end, aligned and unaligned ends, intervals, no-end/huge schedules, disabled
and not-due definitions, matching/nonmatching and missing/case-insensitive targets.
Direct typed estimates cover ordered add/set, overlapping targets with pre-effect
condition snapshots, later bundle failure, clamps, exempt pools, Spirit state,
trade flags and invalid resources or predicate references. Global WT estimates are guarded against cascade
and fact calls; complete snapshot/file comparisons and a failing save double prove
no writes, facts, Trigger occurrences, receipts or notifications in every mode.
Routed EN/UK cases cover every Help field, Back/Cancel and unsaved drafts,
permission denial, current-state/language refresh, mode-switch invalidation and
long balanced HTML pages/callback byte limits. Foreign predicates expose matching
only, and foreign operations keep configured instructions without balances.

```bash
.venv/bin/python -m pytest -q tests/test_campaign_previews.py tests/test_admin_campaign_effects.py tests/test_admin_campaign_modifiers.py tests/test_campaign_effects.py tests/test_campaign_modifiers.py tests/test_admin_help.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_structured_conditions.py tests/test_strict_payments.py tests/test_phase2_admin_authoring.py tests/test_admin_authorization_boundaries.py
.venv/bin/python -m pytest -q -m core
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

Executed acceptance (2026-10-26):

| Gate | Result |
| --- | --- |
| Focused preview/effect/modifier/Help/authoring/authorization/i18n checks (12 modules) | **345 passed**, 12.14 s |
| Final Core (four workers) | **3,023 passed**, 111.98 s |
| Full hermetic suite (four workers) | **5,362 passed / 1 known inventory failure**, 174.97 s |
| Test-mode classification | **PASS**: 3,023 Core + 2,340 Edge = 5,363; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 546 internal links/anchors, 202 source references |
| Compilation and working/staged whitespace checks | **PASS** |

The known `tests/test_phase6_architecture.py::test_callback_data_expression_inventory`
failure was reproduced before edits at starting HEAD
`a719adc8d264c9423ae22932aa5f0d8c501f3195`: **402 actual / 385 expected**.
G15a has **409** expressions, SHA256
`9967a6f22f64e582d35d2cb8ff4cccc77a641f913e99de474cceeba1741a42a1`.
The seven new expressions are four selector Help buttons, shared Help Cancel,
preview pagination and preview Help. The assertion/fixture is unchanged; this
known failure is separate from behavioral acceptance.

Direct estimates follow configured target order from the current snapshot,
before move-boundary caps,
production, other definitions and WT consequences. They do not execute a move or
predict its complete future state. Live Telegram appearance remains unverified.
No gameplay/schema changes, live DB access, production activation, issue #223 edits,
deployment or merge. G15b has its separate authorization and validation below.

## Effective modifier breakdown (G15b)

`tests/test_modifier_breakdown.py` verifies every supported capability's base,
ordered Campaign Modifier and Spirit product against authoritative resolution,
including exact displayed values, legacy alias precedence, multiple contributors,
duplicate IDs, free/zero and exact-underflow purchase factors, invalid prices,
safe inactive reasons and invalid references. Factory tests cover multiple core
happiness copies, legacy/reversed/qualified/structured guards, distinct Spirit,
foreign and compound rules, and exact 99/100/101 happiness semantics. Foreign
names/Spirits/operands/values and evaluator diagnostics never enter the output.
Live private views cover condition/Spirit/base edits, reload, EN/UK, saved text
overrides, ownership, unchanged snapshot/file bytes and oversized balanced HTML.

`tests/test_private_chat_boundary.py::test_modifier_breakdown_routed_selection_privacy_pagination_and_mode_isolation`
exercises real routed My Country selection and page navigation plus Admin
modifier selection, breakdown pages and Back in EN/UK and Normal/Testing/Showcase.
Each mode has distinct saved factors. All three files/facts/receipts remain
unchanged; shared chats, nonowners, revoked Admins and callbacks after a mode
round-trip cannot expose the view. No live transports or storage are used.

```bash
.venv/bin/python -m pytest -q tests/test_modifier_breakdown.py tests/test_campaign_modifiers.py tests/test_hotfix_happiness_production.py tests/test_spirits.py tests/test_admin_modifiers.py tests/test_country_pagination.py tests/test_effective_resource_limits.py tests/test_decision_selection_privacy.py tests/test_resolution_foreign_conditions.py tests/test_private_chat_boundary.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

Executed acceptance (2026-10-27):

| Gate | Result |
| --- | --- |
| Focused modifier/happiness/Spirit/privacy/country/routing regressions (10 modules) | **415 passed**, 77.86 s |
| Final modifier-breakdown and localization-contract checks | **59 passed**, 3.24 s |
| Final Core (four workers) | **3,081 passed**, 97.40 s |
| Final full hermetic suite (four workers) | **5,420 passed / 1 known inventory failure**, 149.90 s |
| Test-mode classification | **PASS**: 3,081 Core + 2,340 Edge = 5,421; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 555 internal links/anchors, 203 source references |
| Compilation and whitespace checks | **PASS** |

G15b leaves modifier calculations, persistence schemas and the callback-inventory
assertion unchanged. Starting HEAD `da16dc7f78ce9a0753bed51f7baf82fd4d04eb44`
already has **409 expressions / 385 expected**, fingerprint
`9967a6f22f64e582d35d2cb8ff4cccc77a641f913e99de474cceeba1741a42a1`.
G15b adds three read-only Admin expressions (open, page navigation and Back),
for **412**, fingerprint
`c1b9636c602871eb0c668dfb22985791d5d0c09dac8506c0529e20141d668e15`.
This known architecture inventory failure is reported separately from behavior.
Live Telegram appearance remains unverified. Stop after G15b for independent
review at that stage. G16a now has separate authorization below; production
activation, deployment and merge remain outside this task.


## Guided Boolean condition authoring (G16a)

`tests/test_condition_editor.py` exercises actual Admin callbacks and text routing
with temporary databases and fake transports. Coverage includes all six condition
entry points; guided AND/OR/NOT creation, group operator edits, nested removal and
unchanged-leaf editing; every predicate family and Decision history test; local,
fixed/bound country, bound resource, global, Spirit and move references; optional
fields; legacy/advanced compatibility; empty/invalid input, depth 12 and aggregate
128-node bounds; Back/Help/Cancel and retry drafts; paginated selectors, exact JSON
inspection and large prompt/continuation limits; stale tokens, parent identity,
draft content, saved revisions, authority and database identity. Runtime switch and
return tests go through the composed callback route. EN/UK roundtrips save/reload
in Normal/Testing/Showcase and compare evaluations and unchanged payment fields.
Per-predicate evaluation checks complement whole-tree equality, avoiding accidental
truth-value agreement in one Boolean context. All tests are offline.

```bash
.venv/bin/python -m pytest -q tests/test_condition_editor.py tests/test_structured_conditions.py tests/test_admin_campaign_effects.py tests/test_admin_campaign_modifiers.py tests/test_admin_triggers.py tests/test_control_decision_edit_menu.py tests/test_decision_branches.py tests/test_admin_help.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_decision_selection_privacy.py tests/test_approval_contribution_timing.py tests/test_payment_option_conditions.py tests/test_resolution_foreign_conditions.py tests/test_admin_selector_identity.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
git diff --check
```

The known `test_callback_data_expression_inventory` failure predates G16a:
starting HEAD has 412 expressions against 385 expected, fingerprint
`c1b9636c602871eb0c668dfb22985791d5d0c09dac8506c0529e20141d668e15`.
G16a adds four tokenized guided/open/result-page expressions, for 416 total,
fingerprint `39b03dccb48e1b9cc818763360fffac3503e240ec8e8e6be69d7c1616f251e55`.
The historical assertion is retained and reported separately.

Executed acceptance (2026-10-27):

| Gate | Result |
| --- | --- |
| Focused structured-condition/authoring/Help/localization/privacy/payment regressions (15 modules) | **471 passed**, 21.37 s |
| Core (four workers) | **3,138 passed**, 101.31 s |
| Full hermetic suite (four workers) | **5,477 passed / 1 known callback-inventory failure**, 186.94 s |
| Test-mode classification | **PASS**: 3,138 Core + 2,340 Edge = 5,478; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 560 internal links/anchors, 205 source references |
| Guided Help examples in EN/UK, compilation and whitespace | **PASS** |

Live Telegram appearance is not verified.
G16a ended at its independent review gate; G16b has separate authorization below.

## Guided typed effects and option controls (G16b)

`tests/test_effect_editor.py` routes Admin callbacks/text through temporary local
Normal/Testing/Showcase databases. Guided and advanced fields produce identical
complete drafts. Tests cover all eight operation families, explicit execution
order, edit/reorder/removal, zero/negative values, absent/strict/clamped policy,
fixed/runtime references, declared delayed-country bindings and resource-binding
restrictions, Spirit identity expiry, operation limits and invalid input. They
also cover independently editable branch labels/effects, optional condition
omission, stable option ordering/IDs/results, actual pending and accepted
Resolution/history immutability, paginated selectors/JSON, UTF-16/HTML/callback
limits, Help/Back/Cancel/form preservation, stale tokens/draft/revisions and
permission rejection. Runtime switch/return checks use the composed callback
route; saves reload through the existing definition APIs in all modes and EN/UK.
Existing typed-effect, branch/approval/slot, payment, Trigger, authoring and
localization tests remain the regression boundary. All checks are offline.

```bash
.venv/bin/python -m pytest -q tests/test_effect_editor.py tests/test_typed_effects.py tests/test_condition_editor.py tests/test_admin_campaign_effects.py tests/test_admin_triggers.py tests/test_control_decision_edit_menu.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_decision_target_slots.py tests/test_admin_help.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_strict_payments.py tests/test_payment_option_conditions.py tests/test_resolution_foreign_conditions.py tests/test_approval_contribution_timing.py tests/test_admin_selector_identity.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
```

The known `test_callback_data_expression_inventory` failure is retained separately.
The starting HEAD has 416 expressions (expected 385), fingerprint
`39b03dccb48e1b9cc818763360fffac3503e240ec8e8e6be69d7c1616f251e55`.
G16b adds two tokenized expressions, for 418, fingerprint
`3121daa53a2f3fff786efbb1c2c869a7c87876fd905b3ae9237c1313a96621c1`.
The finite router and localization inventories include the new commands/keys;
the historical callback-count assertion is unchanged.

Executed acceptance (2026-10-27):

| Gate | Result |
| --- | --- |
| Focused authoring/typed-effect/payment/localization regressions (17 modules) | **611 passed**, 33.41 s |
| Final navigation/authoring regressions (3 modules) | **114 passed**, 4.70 s |
| Core (four workers, final code) | **3,197 passed**, 119.36 s |
| Full hermetic suite (four workers, final code) | **5,536 passed / 1 known callback-inventory failure**, 195.06 s |
| Test-mode classification | **PASS**: 3,197 Core + 2,340 Edge = 5,537; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 566 internal links/anchors, 207 source references |
| Compilation and whitespace | **PASS** |

Live Telegram appearance is not verified. G16b ended at its independent review
gate; G16c has separate authorization below. No production activation, deployment
or merge is performed.


## Contextual Admin Help and validation (G16c)

`tests/test_contextual_admin_help.py` inventories every displayed code example by
its actual target grammar in both languages. It exercises condition/assignment/
branch parsers, declared-slot validation, global-scope model validation, source
normalization, Deal parsing, numeric/formula/filter parsing and actual exempt
amount/ratio input handlers. Existing phase-2 and Trigger tests retain the
Boolean/history and all source-kind examples across the new topics.

Routed tests cover all campaign fields and preview pages, Decision/branch/Spirit
Help, resource selectors and adjustments, guided predicate/operation subfields,
Back/Close draft preservation, invalid inputs without diagnostic/private-value
leaks, EN/UK preferences, legacy Help overrides and oversized stored topic
overrides, bounded balanced HTML,
callback bytes and alerts. New stale checks cover parent replacement/content,
active-input changes, saved revisions, database identity, lost permissions and
exit. All six runtime mode transitions use the composed callback route and
compare Normal state/file bytes; all three modes also exercise field Help and
unsaved drafts. Existing authoring, permission, persistence/reload and atomic
failure regressions remain intact. The tests are offline with temporary JSON,
`remote_mirror=None` and fake Telegram transports.
The final focused rerun also checks restored cap-loss/default/isolation guidance,
existing multi-country examples, exempt Deal topic access and actual war/limit
return buttons.

Commands executed:

```bash
.venv/bin/python -m pytest -q -n 4 tests/test_contextual_admin_help.py tests/test_admin_help.py tests/test_campaign_previews.py tests/test_effect_editor.py tests/test_condition_editor.py tests/test_structured_conditions.py tests/test_typed_effects.py tests/test_phase2_admin_authoring.py tests/test_admin_campaign_effects.py tests/test_admin_campaign_modifiers.py tests/test_admin_triggers.py tests/test_admin_spirits.py tests/test_spirit_editor_state.py tests/test_control_decision_edit_menu.py tests/test_decision_branches.py tests/test_resource_adjustment_preview.py tests/test_admin_authorization_boundaries.py tests/test_admin_selector_identity.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_trade_access.py tests/test_wt_rules.py
.venv/bin/python -m pytest -q -n 4 tests/test_contextual_admin_help.py tests/test_admin_country_caps.py tests/test_cap_exempt_deals.py tests/test_admin_multi_country_assignment.py tests/test_fixed_deals.py tests/test_war_occurrences.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
git diff --cached --check
```

Final acceptance results (2026-10-27):

| Gate | Result |
| --- | --- |
| Focused Help/editor/parser/permission/localization/mode regressions (24 modules) | **867 passed**, 22.07 s |
| Final Help/cap/Deal/multi-country/war topic regressions (6 modules) | **233 passed**, 3.39 s |
| Final Core (four workers) | **3,257 passed**, 116.53 s |
| Final full hermetic suite (four workers) | **5,596 passed / 1 known callback-inventory failure**, 164.62 s |
| New contextual Help cases (included above) | **60 Core cases** |
| Authoritative parser/helper compatibility | **15 function ASTs unchanged** from starting HEAD |
| Test-mode classification | **PASS**: 3,257 Core + 2,340 Edge = 5,597; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 572 internal links/anchors, 208 source references |
| Compilation and working/staged whitespace | **PASS** |

The final full suite reports only the pre-existing callback-inventory failure
below; all behavioral checks pass.

The historical callback-inventory assertion/fixture is unchanged. Before G16c
edits, starting HEAD `88a8f542f91514815801b2f4e49501f61df1d444` reproduced
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**418 actual / 385 expected**, fingerprint
`3121daa53a2f3fff786efbb1c2c869a7c87876fd905b3ae9237c1313a96621c1`.
G16c has **420** callback expressions, fingerprint
`d2c6fcf7c044c6fb504c3cb18037b4924fa1cb4bfbf654e02d4fe8d812efcc5d`.
Two added net expressions serve contextual input Help and topic/return navigation;
existing callback routes remain accepted. The finite command inventory includes
`field_help` and `help_topic`. No valid behavior assertion was weakened: tests now
follow actual topic/return tokens and assert the same draft/permission/persistence
invariants with the new localized summaries. The domain, application, database,
runtime manager, normalizers and authoritative parsers are unchanged.
This known architecture inventory failure is separate from behavior acceptance.
No production activation, live DB access, issue #223 edit, deployment or merge.
Live Telegram appearance remains unverified. Stop after G16c for independent
review; do not begin G17.

## Guided Trigger source and counter editor (G17)

G17 is separately authorized from `15df1f7cbe5c42f117a995ccdbfe5e211ca4520c`
on `post-2026-1910-refinement`. `tests/test_trigger_source_editor.py` exercises
all twelve non-Decision source kinds through real Admin callback/text routes,
in EN/UK and Normal/Testing/Showcase. Guided sources equal advanced JSON after
`normalize_source`; stable IDs, absent optional fields and explicit repeat values
survive Apply, final Save and reload. The existing Decision selector and advanced
JSON parser remain unchanged.

Coverage includes regular/aggregate/cap-exempt pools, requested/applied gains,
source-kind and building/trade filters, positive thresholds, each-threshold/once
boundaries, per-move remainder expiry, optional opponent/counterparty omission,
Spirit ownership/reference expiry and WT threshold selection. Existing source/
counter suites retain actual opening, activation/campaign timer, inclusive war
age, transition, construction quantity and committed-trade/zero-resource peace
semantics, rollback, concurrency and idempotency checks.

Preview checks compare current timing, active Spirits/wars, saved activation
anchors, coverage, current progress, proposed cutover sequences and consumed once
identities. Preview leaves snapshot/file bytes unchanged. Long Unicode IDs and
oversized escaped resource names exercise token payloads and navigable HTML pages.
Changed-source saves preserve accepted occurrences, pending requests, WT receipts
and fact/trade history; unchanged-source saves retain progress. Changed counters
use the existing fresh-progress cutover and only count subsequent evidence.
Disabled definitions retain the service's unchanged-source/missing-reference
compatibility allowance.

Session tests cover parent identity/content, saved revision/deletion, database
identity, active numeric input, permission rejection, expired selectors and
post-Apply source expiry. Help returns to the field, Back retains the form and
Cancel discards it explicitly. All six runtime mode transitions invalidate old
callbacks/input and compare independent database state/file bytes. Checks use
temporary local files, `remote_mirror=None` and fake Telegram transports.

Commands executed:

```bash
.venv/bin/python -m pytest -q -n 4 tests/test_trigger_source_editor.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_triggers.py tests/test_trigger_dispatch.py tests/test_admin_triggers.py tests/test_condition_editor.py tests/test_effect_editor.py tests/test_contextual_admin_help.py tests/test_admin_selector_identity.py tests/test_admin_authorization_boundaries.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_test_mode.py tests/test_showcase_mode.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
git diff --cached --check
```

Acceptance evidence (2026-10-28):

| Gate | Result |
| --- | --- |
| Focused Trigger/source/counter/editor/permission/localization/mode regressions (15 modules) | **580 passed**, 12.26 s |
| Core (four workers) | **3,379 passed**, 95.70 s |
| Final full hermetic suite (four workers) | **5,718 passed / 1 known callback-inventory failure**, 153.39 s |
| New guided-source cases (included above) | **122 Core cases** |
| Test-mode classification | **PASS**: 3,379 Core + 2,340 Edge = 5,719; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 580 internal links/anchors, 210 source references |
| Compilation and whitespace | **PASS** |
| Authoritative schema/service/database/runtime/advanced parser preservation | **7 files byte-for-byte unchanged** from starting HEAD |

The callback-inventory assertion/fixture remains unchanged. Before G17 edits,
the starting HEAD independently reproduced
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**420 actual / 385 expected**. G17 has **421 actual / 385 expected**,
fingerprint `265c98ff718b7622042c6593152b3b2ae4e25cf61f13e4695843e66e73571423`.
G17 adds one tokenized guided-source callback expression; existing routes remain
accepted. This known architecture inventory
failure is separate from behavioral acceptance.

No production activation, live DB access, historical backfill, issue #223 edit,
deployment or merge. Live Telegram appearance remains unverified. Stop after
G17 for independent review; do not begin G17b.

## Spirit activation offset zero (G17 refinement)

Separately authorized from `08ef144860b677688c52c6048dc4bd83c6eeecf3`, the
refinement fixes guided numeric input to accept `first_move=0` only for a
`spirit_tick` with `anchor="activation"`. The authoritative schema already
supports this value. Its existing dispatcher can schedule on the activation
move itself; campaign-anchored first moves, intervals, opening moves, war
durations and counter thresholds still require positive integers.

`tests/test_trigger_activation_offset_editor.py` adds 39 Core cases. Routed
EN/UK × Normal/Testing/Showcase × offsets 0/1 checks preserve values through
Help/Back, Apply, final Save, reopen, reload and advanced JSON. Actual activation,
move progression, deactivation and reactivation produce identical source moves,
availability, status and effects for guided/JSON definitions. Previously
accepted occurrences remain unchanged through reload and later activations.

Negative/invalid input retains the numeric prompt, source form and file bytes
with contextual localized feedback. Every other numeric field rejects zero.
Anchor switches retain zero without coercion; campaign Apply rejects it until
repaired, or switching back permits the original activation offset. Old Help
callbacks and stale saved revisions reject edits, including zero submissions.
Existing G17 tests retain permission, runtime mode-switch, immutable history and
counter-cutover coverage. All checks use temporary files, fake transports and
`remote_mirror=None`.

Commands executed:

```bash
.venv/bin/python -m pytest -q -n 4 tests/test_trigger_activation_offset_editor.py tests/test_trigger_source_editor.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_triggers.py tests/test_trigger_dispatch.py tests/test_admin_triggers.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_contextual_admin_help.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
git diff --cached --check
```

Acceptance evidence (2026-10-28):

| Gate | Result |
| --- | --- |
| Focused Trigger/source/counter/editor/Help/localization regressions (10 modules) | **377 passed**, 7.46 s |
| Core (four workers) | **3,418 passed**, 112.79 s |
| Full hermetic suite (four workers) | **5,757 passed / 1 known callback-inventory failure**, 188.20 s |
| New regression cases (included above) | **39 Core cases** |
| Test-mode classification | **PASS**: 3,418 Core + 2,340 Edge = 5,758; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 581 internal links/anchors, 211 source references |
| Compilation and whitespace | **PASS** |
| Authoritative engine/parser and callback preservation | **unchanged** from starting HEAD |

The known callback-inventory failure independently reproduces at the starting
HEAD: **421 actual / 385 expected**. This refinement changes no callback
expression or inventory assertion/fixture. Domain/application code, source and
counter schemas, runtime manager and advanced parsers remain unchanged. No live
DB access, issue #223 edit, backfill, activation, deployment or merge. Live
Telegram appearance remains unverified. Stop for independent review; do not
begin G17b.

## Friendly target roles and bound-effect previews (G17b)

`tests/test_target_role_labels.py` exercises real Admin callbacks/text and player
Decision/Resolution navigation with temporary local JSON, `remote_mirror=None`
and fake Telegram transports. EN/UK × Normal/Testing/Showcase checks create,
rename and remove independent translations, Apply into parent drafts, final Save,
reopen and reload. Tests retain stable definition/binding IDs and exact effect
references. Missing translations and legacy JSON use friendly fallbacks without
adding metadata to old definitions.

Single, multiple and optional roles retain authoritative cardinality, group-local
distinct-country and self-target validation. Preview tests compare every selected
prefix against `selected_effects`, including optional skips and all five bound
operation families, and verify unchanged state/file bytes. Actual pending and
accepted Decision/Trigger requests retain source/slot snapshots, choices,
occurrences and history through definition edits/reload. Tests also cover new
Decision authoring, player views, duplicate labels, stale tokens/parent identity/
content/revisions/database/input, permission loss, draft-preserving Help/Back,
explicit label-form discard, all six runtime mode transitions and switch-back,
64-binding Unicode/HTML pagination, read-only pages for long selected-country
names, safe rejection of invalid preview bindings and callback/message limits.

Commands:

```bash
.venv/bin/python -m pytest -q -n 4 tests/test_target_role_labels.py tests/test_decision_target_slots.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_admin_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_triggers.py tests/test_trigger_dispatch.py tests/test_resolutions.py tests/test_resolution_foreign_conditions.py tests/test_effect_editor.py tests/test_contextual_admin_help.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_admin_authorization_boundaries.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_alpha_campaign_display.py tests/test_pending_country_context.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
git diff --cached --check
```

Final acceptance evidence (2026-10-28):

| Gate | Result |
| --- | --- |
| Focused target/branch/Trigger/Resolution/player/permission/localization/mode regressions (20 modules) | **660 passed**, 16.90 s |
| Core (four workers, final code) | **3,480 passed**, 91.09 s |
| Full hermetic suite (four workers, final code) | **5,819 passed / 1 known callback-inventory failure**, 156.48 s |
| New G17b cases (included above) | **62 Core cases** |
| Test-mode classification | **PASS**: 3,480 Core + 2,340 Edge = 5,820; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 591 internal links/anchors, 211 source references |
| Compilation and working/staged whitespace | **PASS** |
| Target selection, optional-effect filtering and effect validation functions | **ASTs unchanged** from starting HEAD |

Application, database/compatibility normalizer, persistence and runtime-manager
files are unchanged. Only `normalize_target_slots` admits the optional label
metadata; execution/cardinality/self/distinct semantics are unchanged. Existing
player-formatting tests remain intact, including the plain-text presentation
contract. No valid assertion was weakened.

The starting HEAD independently reproduced the known
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`
failure: **421 expressions / 385 expected**. Its historical assertion and
fingerprint fixture remain unchanged. The finite command/localization inventories
include the new tokenized role editor; callback inventory is reported separately
from behavioral validation. G17b has **422 expressions / 385 expected**,
fingerprint `e8b82d765307e4bd2388048e651aa673906f89dfcf4de2190fe9d26f9136335b`.
The single added expression serves tokenized role-form navigation. Existing
callback routes remain accepted; selector text pagination adds an optional page
suffix to the read-only selector route, retaining its live revision checks.

No live DB access, historical backfill, issue #223 edit, production activation,
deployment or merge. Live Telegram appearance is not verified. G17b ended at its
independent review gate; G18 is separately authorized below.


## Operator menus and country management (G18)

`tests/test_operator_country_hub.py` exercises purpose-based SysAdmin navigation
and the Admin country hub through composed callbacks. All prior direct routes
remain inventoried; existing role, operator-operation and country-table suites
retain their functional assertions. Updated layout/mode tests enter the new
purpose groups before asserting the same action/status labels.

EN/UK tests cover zero/one/many countries/controllers, direct selected-country
forms, roster removal, Add versus Replace for empty/single/multiple ownership,
already-controlled targets, before/after/gained/retained/removed content,
draft-preserving Help/Back, explicit Cancel and duplicate confirmations. Stale
country/player/controller state, authority loss, DB object/mode changes and all
six runtime transitions invalidate old selectors, confirmations and manual input.
Async name-lookup races and threaded service commits verify live revalidation;
expected records and permission are compared inside the mutation transaction.
Atomic save failure preserves memory/file bytes and provides a reviewed retry;
reload confirms persisted canonical ownership and reverse rosters. Unicode/HTML
rosters and assignment previews paginate within Telegram limits. All three
independent local runtime stores are compared for mode isolation, using temporary paths,
`remote_mirror=None` and fake transports. No live service or runtime data is used.

Commands executed:

```bash
.venv/bin/python -m pytest -q -n 4 tests/test_operator_country_hub.py tests/test_alpha_navigation.py tests/test_admin_multi_country_assignment.py tests/test_admin_manual_unassignment.py tests/test_admin_selector_identity.py tests/test_ownership.py tests/test_admin_tokens.py tests/test_main_roles_rules.py tests/test_sandbox_role_isolation.py tests/test_sysadmin_operations.py tests/test_sysadmin_self_test.py tests/test_admin_authorization_boundaries.py tests/test_admin_countries_table_pagination.py tests/test_country_pagination.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_keyboards.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_database_upload.py tests/test_artifact_schema.py
.venv/bin/python -m pytest -q -n 4 tests/test_showcase_localization.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
```

Executed acceptance (2026-10-29):

| Gate | Result |
| --- | --- |
| Focused navigation/ownership/selector/role/localization/mode/upload regressions (21 modules) | **474 passed**, 20.92 s |
| Showcase localization follow-up | **81 passed**, 5.59 s |
| Core (four workers, final production code) | **3,593 passed**, 97.94 s |
| Full hermetic suite (four workers) | **5,932 passed / 1 known callback-inventory failure**, 194.91 s |
| New G18 cases (included above) | **113 Core cases** |
| Test-mode classification | **PASS**: 3,593 Core + 2,340 Edge = 5,933; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 599 internal links/anchors, 212 source references |
| Compilation and whitespace | **PASS** |

Existing layout/assignment tests retain their functional assertions, navigating
through the purpose group or the explicit new Confirm step where required.

Before G18 edits, starting HEAD independently reproduced the historical
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`
failure: **422 actual / 385 expected**, fingerprint
`e8b82d765307e4bd2388048e651aa673906f89dfcf4de2190fe9d26f9136335b`.
G18 has **424 actual / 385 expected**, fingerprint
`b9f7b3c14dbadbc67bedd2f5b1535262c5b5c4100632eea5f1c2cabe4cebf217`.
Two net added expressions serve tokenized hub/preview and grouped navigation;
existing direct routes remain accepted. The inventory test function, including
its historical assertion and fingerprint fixture, is AST-identical to starting
HEAD. Finite command and localization inventories include the new routes/keys;
no valid behavioral assertion is weakened. Domain ownership functions, database/compatibility,
persistence and runtime-manager files are unchanged.

Live Telegram appearance remains unverified. Stop after G18 for independent
review; do not begin G18b. No issue #223 edit, main change, merge, deployment,
activation or production cutover is performed.

## Guided Deal and Trade authoring (G18b)

`tests/test_guided_deal_trade.py` exercises real composed callbacks and text routes
with temporary local JSON, `remote_mirror=None` and fake Telegram transports.
EN/UK × Normal/Testing/Showcase cases cover legacy and bundled/exempt Deal edits,
individual fields versus unchanged fields, regular/exempt separation, unlimited
limits, read-only current/proposed previews, Save/reload, stale revisions/source
content/authority/country/database/generation/message/actor, duplicate saves,
atomic failure with retained retry and competing service commits. Help and Back
retain draft fields; Cancel discards only unsaved work. Long Unicode previews,
menus and summary pages enforce Telegram limits and bounded callback answers.

The existing Trade resource picker is exercised through add/edit/remove on both
sides, current-amount labels, type switching, send, explicit white peace and stale
sent-draft callbacks. Existing creation/access/multi-country suites retain their
functional assertions, including invalid/missing offers, private recipient stocks,
regular-only own military balances, blocked-state explanations, signatures and
restart/terminal semantics. Amount input rechecks ownership, registration, access,
resource availability and draft content. All six mode transitions and switch-back
invalidate old authoring callbacks. Quantity samples prove scaled regular/exempt
bundles, remaining allowance, unchanged state/file bytes, stale prompt/revision
rejection and atomic regular-cost/cap failures. Existing quantity Cancel and
accounting tests retain their assertions.

Commands executed (all local and hermetic):

```bash
.venv/bin/python -m pytest -q -n 4 tests/test_guided_deal_trade.py tests/test_fixed_deals.py tests/test_cap_exempt_deals.py tests/test_deal_quantity_cancel.py tests/test_trade_creation.py tests/test_trade_multi_country.py tests/test_trade_access.py tests/test_trade_startup.py tests/test_showcase_trades.py tests/test_trade_notifications.py tests/test_trade_logging.py tests/test_completed_trades.py tests/test_country_resource_caps.py tests/test_resource_cap_safety.py tests/test_ownership.py tests/test_admin_authorization_boundaries.py tests/test_admin_tokens.py tests/test_admin_selector_identity.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_capability_e2e.py tests/test_player_adapters.py
.venv/bin/python -m pytest -q -n 4 tests/test_guided_deal_trade.py tests/test_deal_quantity_cancel.py tests/test_fixed_deals.py tests/test_cap_exempt_deals.py tests/test_i18n_contract.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
git diff --cached --check
```

Executed acceptance (2026-10-29):

| Gate | Result |
| --- | --- |
| Focused Deal/Trade/quantity/cap/ownership/localization/mode and end-to-end regressions (24 modules) | **937 passed**, 44.89 s |
| Final quantity/override/editor/localization follow-up (5 modules; overlaps focused run) | **223 passed**, 24.59 s |
| Core (four workers, final code) | **3,664 passed**, 111.75 s |
| Full hermetic suite (four workers, final code) | **6,003 passed / 1 known callback-inventory failure**, 178.69 s |
| New G18b cases (included above) | **71 Core cases** |
| Test-mode classification | **PASS**: 3,664 Core + 2,340 Edge = 6,004; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 607 internal links/anchors, 224 source references |
| Compilation and working/staged whitespace | **PASS** |

The starting HEAD independently reproduced the historical callback inventory
failure at **424 actual / 385 expected**. G18b has **435 actual / 385 expected**,
fingerprint `8fb40e556cd51c7ab05565148aef35d746b30cadcb9d03ca18227e014a1a4a3c`.
The architecture test (including its assertion and fingerprint fixture) is
AST-identical to the starting HEAD. The eleven added expressions serve guided
Deal actions, quantity samples/pages, Trade draft controls and bounded navigation.
The mismatch is reported separately from behavioral validation.

Deal/Trade domain rules, purchase and Trade application services, database/schema,
persistence and runtime-manager files are byte-identical to the starting HEAD.
The advanced bundle parser is AST-identical. Existing behavioral assertions remain;
updated UI tests use reviewed Save and the actual tokenized Send/type controls.
The existing quantity prompt key and placeholder contract remain in use alongside
new guidance, including stored EN/UK overrides. Long Trade overviews paginate;
the existing conservative rejection of an oversized amount prompt remains, now
counting UTF-16 units. Live Telegram rendering is not verified.

Changed production files: `bot/application/deals.py`, `bot/keyboards.py`,
`bot/locales/en.json`, `bot/locales/uk.json`, `bot/telegram/admin_deals.py`,
`bot/telegram/country.py`, `bot/telegram/deal_editor.py`,
`bot/telegram/deal_presentation.py`, `bot/telegram/text_router.py`,
`bot/telegram/trades.py`.

Changed tests: `tests/test_cap_exempt_deals.py`, `tests/test_capability_e2e.py`,
`tests/test_fixed_deals.py`, `tests/test_guided_deal_trade.py`,
`tests/test_i18n_contract.py`, `tests/test_player_adapters.py`,
`tests/test_trade_creation.py`, `tests/test_trade_multi_country.py`.

Changed documentation: `docs/FEATURES.md`, `docs/POSTGAME_IMPLEMENTATION_PLAN.md`,
`docs/README.md`, `docs/TESTING.md`, `docs/UX_BACKLOG.md`.

No live database/Telegram/R2/Heroku access, historical changes, issue #223 edit,
main change, merge, deployment or activation. Live Telegram appearance remains
unverified. Stop after G18b for independent review; do not begin G19.

## Friendly text previews and diagnostic naming (G19)

`tests/test_text_previews.py` uses real callback/text routes, temporary local JSON,
`remote_mirror=None` and fake Telegram transports. EN/UK examples retain escaped
braces and exact named-field/conversion/format contracts, with clearly synthetic
text and numeric samples. Literal templates and interpolated examples are HTML
escaped and shortened without cutting entities or UTF-16 pairs. Preview helpers
receive templates and a translator, never player records or balances.

Routed cases cover defaults/active overrides, English fallback, configured and
per-player languages, disabled i18n, existing malformed override preservation and
repair, Add/Edit/Remove, existing-key context resolution, reload, Help/input return,
Back/Cancel discard, stale selectors and duplicate removals. Override, language,
authority, actor, selection and active database changes reject stale mutations.
All six Normal/Testing/Showcase transitions and switch-back invalidate old input
and actions. Injected atomic storage failures preserve memory/file bytes and a
retry, without exposing storage exception details. Reopened editors refresh stale
non-runtime override caches.

`tests/test_sysadmin_self_test.py` retains its existing worker isolation, timeout,
failure, responsiveness and timing assertions. Its Ukrainian name assertion now
expects the accepted label. Real isolated execution also covers Showcase in both
languages. Additional cases check the Test Performance / Перевірка продуктивності
label across every primary visible state, unchanged callback tokens and all
in-progress mode transitions, retaining the single-worker guard and current-mode
completion. Existing localization, authorization and mode suites remain intact.

Commands executed:

```bash
.venv/bin/python -m pytest -q -n 4 tests/test_text_previews.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_admin_i18n_default_language.py tests/test_runtime_config.py tests/test_sysadmin_self_test.py tests/test_keyboards.py tests/test_admin_tokens.py tests/test_admin_authorization_boundaries.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_sandbox_role_isolation.py tests/test_showcase_localization.py
.venv/bin/python -m pytest -q -n 4 -m core
.venv/bin/python -m pytest -q -n 4
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
git diff --cached --check
```

Executed acceptance (2026-10-29):

| Gate | Result |
| --- | --- |
| Focused editor/localization/override/diagnostic/mode/authorization regressions (13 modules) | **343 passed**, 26.17 s |
| Core (four workers, final code) | **3,763 passed**, 103.37 s |
| Full hermetic suite (four workers, final code) | **6,104 passed / 1 known callback-inventory failure**, 178.77 s |
| Added regression cases (included above) | **101 net cases**: 99 Core + 2 Edge |
| Test-mode classification | **PASS**: 3,763 Core + 2,342 Edge = 6,105; no overlap/stale entries |
| Documentation | **PASS**: 37 Markdown files, 614 internal links/anchors, 229 source references |
| Compilation and whitespace | **PASS** |

The starting HEAD independently reproduced the historical callback-inventory
failure at **435 actual / 385 expected**. G19 has **436 actual / 385 expected**,
fingerprint `a2b1909a4ea8d3e58c3cbca11f361d1a056e7dc587cc976b967b69f16419946c`.
Its architecture test and fingerprint baseline are byte-identical to the starting
HEAD. One added expression serves text-editor Help/input return; Edit/Remove
retain their route prefixes with short session tokens. The mismatch remains
separate from behavioral validation. No valid behavioral assertion was weakened.

Diagnostic code differs only in display strings; after excluding string constants,
its AST matches the starting HEAD, including timing calculations, timeout and task
lifecycle. Diagnostic callback literals are unchanged. Domain/application engines,
database/schema, persistence and runtime-manager files are unchanged. Existing
stored overrides and locale key names are retained. Complex unsupported template
formats get safe localized guidance; long previews are explicitly shortened.

Changed production files: `bot/i18n.py`, `bot/keyboards.py`, `bot/locales/en.json`,
`bot/locales/uk.json`, `bot/telegram/admin_localization.py`,
`bot/telegram/sysadmin_self_test.py`, `bot/telegram/text_preview.py`.

Changed tests: `tests/test_text_previews.py`, `tests/test_sysadmin_self_test.py`.

Changed documentation: `docs/FEATURES.md`, `docs/POSTGAME_IMPLEMENTATION_PLAN.md`,
`docs/README.md`, `docs/TESTING.md`, `docs/UX_BACKLOG.md`.

Live Telegram appearance is unverified. No live DB/Telegram/R2/Heroku access,
issue #223 edit, main change, merge, deployment or activation. That was the G19
independent review gate; G20 is separately authorized for documentation only.
Stop after G20 for independent review; do not begin G21 or another phase.
