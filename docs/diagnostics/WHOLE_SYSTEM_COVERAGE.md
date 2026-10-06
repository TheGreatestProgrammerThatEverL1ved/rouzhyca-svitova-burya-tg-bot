# Whole-system diagnostic

`bot.diagnostics.run_game_simulation` is the single core used by the CLI,
regression tests and SysAdmin **Test Performance**. The modern campaign helper
is a trajectory within that core, not another runner or diagnostic framework.
The inventory below was established from services and routes at accepted
checkpoint `d12e509` and checked against the implemented trajectory.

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
| Every 1910 dossier and accepted production rule | Compact generic simulation deliberately does not copy all production data | `test_production_1910.py`, `test_phase8_acceptance.py`, `test_campaign_bootstrap.py` |
| Human diplomacy/combat/fronts and deferred Russia/Serbia mechanics | No automated primitive exists or is requested; manual until Step: Last | `docs/tasks/country-mechanics-audit/MANUAL_MECHANICS.md` |

## Fresh country defaults and the example

`fresh_country_record` completes **new** records. Admin default/custom creation
and configured templates use `country_record_from_template`, then that shared
constructor. Missing base resources are zero; exempt divisions/ships are zero;
`can_trade` is true; caps/extras/deals/disabled resources/players are empty;
description/goal are empty; all eight supported static modifiers are neutral
**1.0**, not zero. Supplied values, template overrides and configured default
modifiers are retained. The legacy income alias retains its effective value.
Ownership is assigned separately; new countries create no events or resolutions.
Existing persisted campaigns retain their compatibility loader; this is not a
migration. Empty country caps are explicit and mean use the global cap policy.
Template Deals use canonical inputs/outputs; the general constructor preserves
legacy Deal data for compatibility with existing direct callers/edit workflows.

`example_database.json` is an executable, human-readable example of current
persistence: two countries, ordinary Deal, fixed cap, exempt pools, blocked trade,
an inactive Spirit and disabled Trigger. Loading it activates neither sample
mechanic. Copy it only to an isolated database to experiment. It represents an
existing campaign and is **not** the fresh production 1910 bootstrap: start a
fresh production campaign with the configured bootstrap instead. The tracked
example and diagnostic fixture load/reload byte-stably without normalization
changes (`test_country_creation.py`).
