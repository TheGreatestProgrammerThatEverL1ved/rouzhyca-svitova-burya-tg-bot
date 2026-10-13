# Test suite organization and measurements

[TESTING](TESTING.md) owns the executable daily and release commands.
`pytest.ini` owns Core selection; the repository-root collection hook in `conftest.py`
assigns every other case to Edge. [The module inventory](test_suite_inventory.csv)
records each module's current purpose, before/retained/Core/Edge counts and
serial setup + call + teardown time. These measurements describe the October 13,
2026 worktree against baseline `0aaf10656ae17861ffe906a0f86f54b027ca6f0f`;
they are evidence, not future timing guarantees or authorization for another phase.

## Coverage and selection

| Contract | Core evidence | Additional Edge protection |
| --- | --- | --- |
| Startup/deployment | Polling/webhook selection, real startup hook, restored/malformed trade scheduling, live job queue | Full malformed-record/restart matrix, missing queue and initialization failures, architecture inventory |
| Privacy/authority | Real dispatcher across all six ingress workflows and three shared chat types, missing/mismatched origin rejection, private EN/UK player/Admin/SysAdmin routes in all modes | Shared-origin language × mode × chat matrix, remaining malformed origins and stale editor families |
| 1910 import/ownership | Actual 33-player artifact import in every mode/language, exact complete state and reload, all registered country menus in EN, full ownership API/compatibility suite | Artifact regeneration/reproducibility, all UK player menus, transport/schema/refresh failure matrices and full restart |
| Persistence/backups/R2 | Atomic store/batch rollback, legacy round trips, fake valid/corrupt remote recovery, latest upload generation/outage retry, pre-delete backup delivery in all modes/languages, Normal replacement failure in EN/UK | All backup-delivery failures, recovery interruptions/aliases, worker shutdown/log rotation and full failure combinations |
| Runtime modes | All six switches in EN/UK, retained progress/preferences/restart, reset/backups, role authority, stale selectors, serialized moves and fake-mirror isolation | Every reset/path-alias/linked-backup error, remaining role/environment combinations and extended sandbox gameplay |
| Gameplay | Pure rules and transactional use cases, trades/signatures/access, economy, typed effects, conditions, decision history/privacy, deferred foreign revalidation, Spirits/Triggers/WT, current seed mechanics | Full campaign corrections, exhaustive payment/resource matrices, counters/authoring variants and diagnostic trajectories |
| EN/UK/data fidelity | Locale/placeholder and keyboard contracts, standard Showcase vocabulary, native selection/buttons, all production inventory/text and starting resources, complete technical/player source hashes and Decision identities | All 202 player-dossier deletion probes, numeric corruption probes, source/accounting/manual details, every faction rendering and oversized delivery |

The historical modules remain where their failure detection differs:
`test_phase1_gameplay.py` tests real Telegram orchestration, atomic commits and
inert legacy fields; `test_domain_rules.py` tests pure rules; and
`test_application_services.py` tests transactional use cases. Likewise,
`test_phase1_persistence.py` protects aggregate compatibility/extension retention,
whereas `test_persistence_boundary.py` directly protects JsonStore and normalization.
`test_phase2_admin_authoring.py` and `test_phase6_architecture.py` protect editing
and composition/route boundaries. `test_phase8_acceptance.py` authors generic
mechanics through services and checks sources/lifecycle; `test_production_1910.py`
checks the actual imported Ukrainian campaign. Shared themes do not establish
redundancy, and none of these modules was removed.

## Bounded consolidation and setup changes

One case was removed from `tests/test_domain_rules.py`:
`test_decisions_cover_local_foreign_global_and_war_conditions`. Its A=10/B=20,
global tension=2 and active A/B war scenario overlaps
`test_condition_evaluation_preserves_local_foreign_and_war_classification`.
All three removed assertions were carried into that retained test unchanged in
meaning: case-insensitive war lookup, the combined local/foreign/global/war
condition list, and `(False, True)` foreign-only failure classification. The
retained scenario also checks extra resources, local failures, an ended A/C war
and malformed conditions. This reduces duplicate setup without dropping an
assertion or introducing a large combined workflow.

The collection hook lives at the repository root so future tests outside
`tests/` also default to Edge. A disposable root-level test was collected only
by Edge; the real partition checker included it, then returned to the original
3,131-case set after cleanup.

Four new cases protect test infrastructure: two actual collection-hook
regressions, one exact old/new fixture-state and isolation comparison, and one
default audit-path regression. Net change is **3,128 → 3,131 cases** and
**114 → 115 modules**. No parameter matrix, source ledger or known bug
reproduction was deleted or sampled out of the complete suite.

The production fixture previously repeated installation, role setup and 18
player registrations/assignments for every case in seven importing modules.
Its setup alone cost about 161 seconds. A session fixture now prepares bytes
through those same real APIs; each requesting module/worker prepares its own
template, and each test gets a separate temporary file, Database/lock and fresh
configuration. Only immutable bytes are shared. The comparison test reconstructs
the previous setup, proves snapshot/file equality, mutates one copy and proves
another remains pristine. Explicit bootstrap, registration, persistence and
reload tests still exercise their own construction paths.

The human fidelity verifier now reads the five immutable readability adaptations
once per document verification, instead of once per section. It still reparses
the independently mutated document and technical source, verifies provenance and
all original prose/hash/order assertions, and runs every deletion probe.

Composition tests previously left the global gameplay logger attached to
`data/audit.log`, which exposed later tests and process workers to shared file
writes/rotation. The autouse fixture now uses a per-test path, closes newly added
global handlers and restores previous handlers, level and propagation. Explicit
fake-mirror log tests still exercise their real handlers. Existing repository
audit-file hashes were checked unchanged after the isolated validation runs.

## Timing method and results

The Core/Edge/full runtime benchmarks ran one at a time on Linux / Python
3.12.3 / pytest 9.0.2, AMD Ryzen 9
3900X (24 logical CPUs), 64,237 MiB RAM; 44,119 MiB was available at baseline.
The baseline used GNU `time -v`, full serial pytest and `--durations=30`.
A temporary pytest hook recorded every collected node ID, report phase and
fixture setup duration. Later wall measurements include interpreter, collection,
worker startup and teardown; a 100 ms `/proc` sampler recorded aggregate RSS of
the pytest process and its subprocesses. Baseline GNU maximum RSS measures the
largest process, so it is not directly comparable to the sampled aggregate.
Fixture timings include dependency setup where pytest nests hooks; do not sum
all fixture rows as independent costs. Collection-only runs execute no fixtures.
Exploratory runs used to tune selection are excluded from the final table.

| Run | Cases | Pytest seconds | Wall seconds | Memory MiB / method |
| --- | ---: | ---: | ---: | --- |
| Baseline collection | 3,128 | 0.81 | 1.30 | 87.18 / GNU largest process |
| Retained collection | 3,131 | 0.97 | 1.55 | 88.80 / GNU largest process |
| Baseline full serial | 3,128 | 533.81 | 534.66 | 201.75 / GNU largest process |
| Retained full serial | 3,131 | 383.81 | 384.69 | 197.62 / sampled sum RSS |
| Core serial | 706 | 55.16 | 56.13 | 164.57 / sampled sum RSS |
| Core serial repeat 1 | 706 | 57.43 | 58.14 | 164.68 / sampled sum RSS |
| Core serial repeat 2 | 706 | 57.61 | 58.35 | 164.63 / sampled sum RSS |
| Edge serial | 2,425 | 325.58 | 326.45 | 203.13 / sampled sum RSS |
| Full / 2 workers | 3,131 | 196.18 | 196.72 | 352.70 / sampled sum RSS |
| Full / 4 workers, final root policy | 3,131 | 104.11 | 104.85 | 597.56 / sampled sum RSS |
| Full / 4 workers repeat, final root policy | 3,131 | 101.78 | 102.20 | 597.70 / sampled sum RSS |
| Core / 4 workers | 706 | 17.57 | 17.99 | 494.54 / sampled sum RSS |

The retained serial run is **28.1% faster** than baseline. Final four-worker runs are about **3.7× faster** than retained serial, with all cases preserved. Core meets the under-60-second target serially and takes about **18 seconds** with optional workers.

The collection hook was subsequently moved from `tests/conftest.py` to the repository root to cover future tests outside that directory. Its classification logic and all current selected node IDs stayed identical. The final serial Core and repeated complete four-worker gates above verify that root policy; earlier full serial/Edge/2-worker measurements record the same retained case set and fixture implementation.

Initial four-worker comparisons also passed every case: **103.82 s / 591.17 MiB** and **107.37 s / 587.74 MiB** wall/summed RSS. Every worker run was checked against the exact retained node-ID set; no missing/duplicate execution, collection mismatch, skipped case, worker crash or ordering flake was observed.

## Slow cases and expensive fixtures

The 30 slowest baseline cases, with retained serial times (all phases):

| Test node | Before seconds | After seconds |
| --- | ---: | ---: |
| `tests/test_production_1910.py::test_production_rendering_player_admin_and_descriptions` | 15.113 | 13.591 |
| `tests/test_alpha_action_delivery.py::test_real_full_move_and_all_country_oversized_pages[uk-True]` | 9.712 | 8.672 |
| `tests/test_alpha_action_delivery.py::test_real_full_move_and_all_country_oversized_pages[en-True]` | 9.694 | 8.812 |
| `tests/test_1910_players.py::test_populated_snapshot_reproduces_preserves_all_other_fields_and_reloads` | 6.367 | 6.457 |
| `tests/test_1910_upload.py::test_import_registration_languages_country_access_and_real_restart` | 5.871 | 6.062 |
| `tests/test_game_simulation.py::test_simulation_is_repeatable_and_preserves_fixture` | 3.381 | 3.367 |
| `tests/test_alpha_action_delivery.py::test_real_full_move_and_all_country_oversized_pages[en-False]` | 3.062 | 2.110 |
| `tests/test_alpha_action_delivery.py::test_real_full_move_and_all_country_oversized_pages[uk-False]` | 3.059 | 2.047 |
| `tests/test_france_country_rendering.py::test_long_france_country_pages_reachable_balanced_and_permission_checked[en]` | 2.304 | 1.270 |
| `tests/test_france_country_rendering.py::test_long_france_country_pages_reachable_balanced_and_permission_checked[uk]` | 2.269 | 1.264 |
| `tests/test_production_1910.py::test_romania_committed_trades_and_usa_access` | 2.214 | 1.162 |
| `tests/test_alpha_action_delivery.py::test_middle_page_failure_is_incomplete_other_players_and_actions_continue` | 2.181 | 1.226 |
| `tests/test_sysadmin_self_test.py::test_real_performance_callback_is_isolated_in_both_modes[True-uk]` | 2.099 | 2.134 |
| `tests/test_sysadmin_self_test.py::test_real_performance_callback_is_isolated_in_both_modes[True-en]` | 2.090 | 2.084 |
| `tests/test_alpha_action_delivery.py::test_paginator_content_order_and_markups_survive_numbered_envelope` | 2.083 | 1.113 |
| `tests/test_production_1910.py::test_britain_recurring_bands_and_ottoman_move_eight[1]` | 2.041 | 0.908 |
| `tests/test_production_1910.py::test_britain_recurring_bands_and_ottoman_move_eight[0]` | 2.012 | 0.996 |
| `tests/test_production_1910.py::test_britain_recurring_bands_and_ottoman_move_eight[5]` | 1.997 | 0.970 |
| `tests/test_sysadmin_self_test.py::test_callback_self_test_never_touches_live_database_or_r2[False]` | 1.925 | 1.960 |
| `tests/test_1910_players.py::test_every_populated_player_can_open_actual_country_menu[uk]` | 1.905 | 1.891 |
| `tests/test_alpha_campaign_display.py::test_ah10_public_options_actual_resolution_and_no_stale_rebroadcast[decline-en]` | 1.904 | 0.706 |
| `tests/test_sysadmin_self_test.py::test_real_performance_callback_is_isolated_in_both_modes[False-en]` | 1.892 | 1.915 |
| `tests/test_sysadmin_self_test.py::test_real_performance_callback_is_isolated_in_both_modes[False-uk]` | 1.887 | 1.991 |
| `tests/test_production_1910.py::test_ottoman_approval_removal_requires_both_countries_and_survives_reload[None]` | 1.870 | 0.753 |
| `tests/test_1910_players.py::test_every_populated_player_can_open_actual_country_menu[en]` | 1.846 | 1.920 |
| `tests/test_production_1910.py::test_existing_trade_trigger_timing_edit_is_prospective_and_preserves_history[5]` | 1.807 | 0.776 |
| `tests/test_game_simulation.py::test_simulation_never_discovers_r2_or_touches_active_database` | 1.746 | 1.685 |
| `tests/test_modern_game_simulation.py::test_simulation_suppresses_live_audit_mirror_without_suppressing_live_thread` | 1.739 | 1.658 |
| `tests/test_alpha_campaign_display.py::test_ah10_public_options_actual_resolution_and_no_stale_rebroadcast[decline-uk]` | 1.703 | 0.730 |
| `tests/test_alpha_campaign_display.py::test_ah10_public_options_actual_resolution_and_no_stale_rebroadcast[accept-uk]` | 1.703 | 0.728 |

Setup measurements:

| Fixture / scope | Before invocations | Before seconds | After invocations | After seconds |
| --- | ---: | ---: | ---: | ---: |
| Seven imported 1910 `db` fixtures / function | 158 | 161.309 | 159 | 2.807 |
| Immutable 1910 templates / session per module | 0 | 0 | 7 | 7.158 |
| `tests/test_database_delete_backup.py:routed:function` | 84 | 39.346 | 84 | 39.151 |
| `tests/test_private_chat_boundary.py:routed:function` | 36 | 17.418 | 36 | 17.030 |
| `tests/test_1910_upload.py:upload_env:function` | 40 | 15.982 | 40 | 16.382 |
| `tests/test_showcase_trades.py:showcase:function` | 16 | 4.924 | 16 | 4.864 |
| `tests/test_trade_startup.py:startup:function` | 60 | 3.571 | 60 | 3.460 |
| `tests/test_italy_futurism_deadline.py:db:function` | 25 | 2.672 | 25 | 2.457 |
| `:tmp_path:function` | 2391 | 3.348 | 3131 | 5.328 |

Serial report-phase totals: setup **252.10 → 102.32 s**, call **279.33 → 278.83 s**. The improvement comes mainly from removing repeated setup; meaningful runtime assertions remain.

Large parameter families remain complete: the player dossier has 265 cases, including all 202 independently mutated Decisions; bootstrap has 125 validation/install cases; production has 113 cases after adding fixture equivalence; cap safety has 107 cases; cap-exempt Deals have 100; fake R2 recovery has 93. Variants exercise different input shapes, API/transport boundaries, country/target/resource identities, strict/clamped policies, terminal outcomes or local/remote failure states. EN/UK and mode cross-products are sampled only for Core selection; every variant still runs in Edge or Core.

## Parallelism and remaining work

Four process workers with explicit `--dist=load` are adopted as an **optional**
developer command. Plain pytest remains serial. `pytest-xdist==3.8.0` and
`execnet==2.1.2` live only in `requirements-dev.txt`; Production requirements are
unchanged. The measured pool stays below 600 MiB summed RSS, comfortably below
available memory. Two workers were benchmarked for comparison; four were faster
and passed repeated complete runs, including after the final root-policy change.

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
```

The [xdist distribution documentation](https://pytest-xdist.readthedocs.io/en/stable/distribution.html)
describes the process scheduling mode. [Pytest temporary-directory behavior](https://docs.pytest.org/en/stable/how-to/tmp_path.html)
provides separate worker temporary roots. Review confirmed temporary DB paths,
independent immutable template copies, monkeypatch restoration of process-local
environment/globals, fake Telegram/R2 transports and no listening-port fixtures.
Default audit paths and handlers now stay within each test. Existing source/JSON
and repository audit-file hashes remained unchanged across the worker checks.
No unsafe parallelization remained observed after that isolation fix. This
qualifies the measured fixed pool, not arbitrary `-n auto` memory/process counts.
A session fixture is per requesting module/worker, not a single cross-process
mutable database. Do not replace these copies with shared writable fixture state.

Remaining overlap is deliberately retained between generic rule/service tests,
actual campaign tests, source-fidelity assertions, imported corrections and
whole-system simulations. The expensive complete/oversized render cases detect
content/ordering/transport failures that ordinary rendering smoke tests cannot.
Bootstrap and approval/payment suites exercise different schema, immutable-source,
live-authority and effect paths. Further consolidation needs assertion/setup
comparisons, not a module-name or line-count heuristic. This change does not
claim a whole-suite rewrite or that every remaining overlap is indispensable.

## Changed files and validation entrypoints

| Purpose | Files |
| --- | --- |
| Modes and optional workers | `pytest.ini`, `requirements-dev.txt`, `conftest.py`, `tests/conftest.py`, `scripts/check_test_modes.py`, `tests/test_suite_modes.py` |
| Immutable production fixture and its existing importers | `tests/test_production_1910.py`, `tests/test_alpha_action_delivery.py`, `tests/test_alpha_campaign_display.py`, `tests/test_alpha_resource_losses.py`, `tests/test_britain_fleet_reconstruction.py`, `tests/test_deferred_decision_association.py`, `tests/test_france_country_rendering.py` |
| Bounded consolidation, ledger reads and audit isolation regression | `tests/test_domain_rules.py`, `tests/test_1910_human_rulebook.py`, `tests/test_logging_utils.py` |
| Commands, evidence and module inventory | `docs/TESTING.md`, `docs/TEST_SUITE.md`, `docs/test_suite_inventory.csv` |

Timing runs used the same temporary report/fixture hook for the baseline and
retained suite. To repeat ordinary timing without instrumentation:

```bash
/usr/bin/time -v .venv/bin/python -m pytest --collect-only -q
/usr/bin/time -v .venv/bin/python -m pytest -q --durations=30
/usr/bin/time -v .venv/bin/python -m pytest -q -m core --durations=30
/usr/bin/time -v .venv/bin/python -m pytest -q -m edge --durations=30
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
```

The focused gate exercised collection policy, audit formatting/isolation, domain
conditions, all human-rulebook probes and fixture equivalence: **291 passed**.
The independent Core/Edge and full serial/worker gates are recorded above.
Protected-source/JSON and existing audit-file hashes were also compared across
the isolated runs. Production code, campaign JSON, accepted fidelity ledgers and
Production requirements were not edited. The unrelated untracked `index.html`
was left untouched. Commit/push supplies the independent review boundary;
R12, another phase, merge and deployment are outside this change.
