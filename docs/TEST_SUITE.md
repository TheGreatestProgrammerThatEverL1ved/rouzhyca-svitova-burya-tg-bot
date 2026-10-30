# Functional test suite

[TESTING](TESTING.md) owns executable commands. Pytest tests the bot's current
reusable capabilities and their integration. Markdown prose, historical country
rules, correction provenance and old commits are reviewed separately. The
source/correction CSV ledgers remain available as evidence; no pytest test reads
those ledgers or requires a documentation paragraph/hash/deletion probe.

The G21 section below records the current bounded deletion-family measurements;
B1/C1/C2 measurements remain historical evidence. `pytest.ini` selects Core; the
root `conftest.py` assigns every other discovered case to Edge. Core and Edge are
disjoint and together form the complete functional
suite. Explicit markers override the manifest. New unlisted tests default to
Edge, and `scripts/check_test_modes.py` rejects missing, duplicate or stale
selection entries. Test dependencies live in `requirements-dev.txt`; runtime
requirements contain no pytest/xdist dependency.

## Coverage after the bounded consolidation

The retired main `test_production_1910` suite had 113 cases. Its 56 test functions
are individually mapped in [the capability coverage ledger](test_capability_coverage.csv):
prose/configuration oracles are retired, while engine regressions point to generic
executable protection. Equivalent coverage means the same functional failure,
not repeating a historical country's precise values and narrative.

| Capability | Current protection |
| --- | --- |
| Declared local/foreign/global effects, exact assignments, mandatory losses and strict payments | Domain rules, typed effects, cap-exempt units, strict payments and infrastructure loss suites; synthetic narrative-metadata case |
| Building costs, fixed/ratio bounds, regular/exempt resources and move production | Application/economy/Spirit/cap suites; synthetic capped purchase and Spirit deactivation cases |
| Decisions, branches, multi-stage country/SysAdmin approvals, accepted snapshots and live authority | Decision branches/approvals, Resolutions, foreign conditions, contribution timing; synthetic foreign approval and atomic retry cases |
| Stable history, thresholds, current conditions and delayed/recurring sources | Structured conditions, Trigger sources/counters and synthetic prospective opening edit cases |
| Trades, completed-trade conditions, signatures, access and expiry | Trade services/dispatcher/startup/ledger suites; synthetic timed access override and connected E2E |
| Permission, privacy, local atomic persistence, compatibility and restart | Private-chat/ownership/role suites, JsonStore/Database/R2 tests, runtime-mode tests and E2E failed-save retry |
| EN/UK, callback/message limits, pagination and delivery | Locale/keyboard/renderer suites and real dispatcher E2E; remaining delivery regressions retained for subsequent consolidation |
| Real deployment artifact | Real-configuration parse/pristine import/idempotency/reload smoke and one actual populated-artifact routed upload with complete ownership, operator access and inactive-mode isolation; generic fixtures cover upload failures |

The new capability layer adds a small synthetic world, fourteen transactional cases,
three connected dispatcher cases, one artifact smoke and one focused construction-counter filter/restart case in the existing generic counter suite. The dispatcher uses the
real application composition, private-chat boundary, command/callback/text routes
and services. It registers players with the password workflow, assigns ownership,
buys a factory, applies Spirit-adjusted production, consumes a Decision, dispatches
a follow-up Trigger, answers a held choice/country approval, creates/signs a trade,
delivers notifications and restarts on the same JSON. Startup rebinds a pending
trade timer without losing its original deadline or signatures. Both EN and UK
run the complete success trajectory. The rejected terminal branch and failed-move
save keep durable state retryable; failures emit no terminal success notification.

The E2E setup shares the existing real-Update helper and HTML transport assertions.
Only fake Telegram methods and isolated `remote_mirror=None` databases are used.
It does not start a live updater or scheduler. Focused domain/service tests still
cover competing responses and purchases; E2E does not duplicate every failure
matrix. Intermediate approval stages hold payments until terminal success; a
reload may normalize JSON key order on a later no-op commit. Rejected authority
preserves data, and failed atomic writes preserve exact original bytes.

## Removed gates and migration

The technical/player documentation suites (9 + 265 cases), their accounting
render helper and the main campaign suite are retired. Additional retired gates:
the 22-country-payment provenance matrix and its underflow-ledger equality check,
the alpha campaign historical fingerprint, the Showcase old-commit fingerprint,
the documented baseline checksum and the phase-8 canonical-prose render case.
Their production schema/effect/condition/loss/rendering protection remains in the
generic suites named above. The payment suite still tests condition-only versus
actual spending, strict/clamped effects, foreign funding, immutable flags,
retry, races and persistence. The seed suite still tests reproducibility, secrets/
roles sanitization, tracked-source policy, runtime failures/reset and isolation.
The phase-8 lifecycle cases use synthetic narrative instead of reading Markdown.
Manual metadata recovery/invalid-schema cases now use the small generic bootstrap.
No country rules, amounts, definitions, source artifacts or roles were edited.

Every export of the retired main suite was inventoried before deletion:

| Retired export | Consumers and result |
| --- | --- |
| `config`, `production_campaign_bytes`, `db` | Alpha delivery/display/resource losses, Britain fleet, deferred association and France rendering: imported from `campaign_fixture` |
| `payload` | Alpha display, manual metadata recovery, contribution timing: display no longer needs it; contribution timing uses the support module; metadata schema uses the generic bootstrap |
| `decision` | Alpha delivery/display, Britain fleet and deferred association: support module |
| `funded` | Alpha delivery/display/resource losses and deferred association: support module |
| `advance` | Britain fleet and deferred association: support module |
| `reload` | Britain fleet and alpha resource losses: support module |
| `use`, `request`, `respond` | Alpha resource losses, strict payments, alpha delivery (`use`, `request`) and Britain fleet (`request`, `respond`): support module |
| `NAMES` | Alpha delivery/display, strict payments and contribution timing: support module; retired documentation consumers removed |
| `COUNTRY` | Alpha delivery/display/resource losses, Britain fleet, deferred association, France rendering, strict payments and contribution timing: support module |
| `ROOT`, `SLUGS` | Support-module internal dependencies of payload and country lookup retained |
| `COUNTS`, `LOYALTIES`, `balance`, `assert_configured_display`, `add_resource`, `factory_purchase`, `italy_progress` | No surviving consumers; removed with main suite |
| `source_sections`, `source_display` | Only documentation/phase-8 prose consumers; removed, phase-8 narrative replaced |

All eleven retained fixture/helper function bodies are AST-identical to the
reviewed baseline. The immutable template bytes still come from real bootstrap,
registration and assignment APIs. Every requesting test gets an independent local
file/Database/lock. `campaign_fixture.py` is a temporary bridge for the explicitly
retained country consumers, not the fixture for the new capability suite. A later
batch should remove each dependency as its consumer becomes synthetic.

## Measurements and validation

Measured October 14, 2026 against reviewed baseline
`3125399304aebc5e3ffdd2dd3b56726ec39d7e63`, on Linux, Python 3.12.3,
pytest 9.0.2, Intel i7-7700HQ / eight logical CPUs. The baseline worktree and
retained worktree use the same interpreter, dependencies and timing hook. Runs
execute sequentially. No production or campaign JSON changed. Pytest elapsed
seconds consistently include collection/worker overhead; serial phase totals in
the CSV include setup, call and teardown. Case counts come from collected and
actually executed node IDs, not grep counts.

| Run | Before cases / seconds | Retained cases / seconds |
| --- | ---: | ---: |
| Full serial | 3,131 / 689.89 | 2,736 / 546.78 |
| Full / four workers | 3,131 / 186.09 | 2,736 / 194.51 |
| Full / four workers, paired repeat | 3,131 / 184.14 | 2,736 / 165.78 |
| Core / four workers | — | 694 / 37.63 |
| Edge / four workers | — | 2,042 / 136.38 |

Net reduction is **395 cases (12.6%)**: **414 retired**, **19 newly added**;
16 existing bootstrap schema cases were renamed and switched to synthetic input
without changing their assertions. The full serial measurement is **20.7% lower**.
The worker repeat is **10.0% lower**, while the first retained worker run was
4.5% slower. Do not cherry-pick that variation: retained worker runs range
165.78–194.51 seconds, versus baseline 184.14–186.09. Two worker samples do not
establish a stable speed guarantee. The slower run also showed increased phase
time across unchanged nodes (including unmodified import/simulation tests); this
is timing evidence, not proof of its cause.

All full worker runs executed exactly their respective serial node set, without
missing/duplicate/skipped cases. Core/Edge execution is likewise a disjoint union
of the complete retained set. The new capability/E2E/artifact modules together
cost 2.22 seconds in the serial phase report; the existing generic counter suite
also gains the selected-type/country filter/restart case.

Final validation: 42 focused counter/capability/E2E/artifact cases passed;
46 seed cases passed after restoring their still-required subprocess import;
694 Core, 2,042 Edge and 2,736 full serial cases passed; both complete retained
four-worker runs passed. Collection integrity, compileall and diff checks passed;
optional standalone documentation link/navigation lint passed. Test-source hashes
were frozen before final runs; final fixture EOF cleanup was verified AST-identical.
Protected bot/campaign/AGENTS hashes remained unchanged. Pytest was relocated to developer requirements; runtime dependency
pins and deployment configuration were otherwise unchanged.

An initial baseline worker run in an archive failed two Git-index/context checks;
it was discarded and rerun in a proper detached worktree. Exploratory runs with
new fixture mistakes and interrupted serial runs used to close the strict-`>` and
construction-type coverage gaps are excluded from the final timing table.

Reproduce the functional gates (the optional timing hook used here is not a
repository dependency):

```bash
.venv/bin/python -m pytest -q tests/test_trigger_counters.py tests/test_capability_workflows.py tests/test_capability_e2e.py tests/test_artifact_schema.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -m edge -n 4 --dist=load
.venv/bin/python -m pytest -q --durations=15
.venv/bin/python -m pytest -q -n 4 --dist=load --durations=15
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
```

Counts and serial setup + call + teardown totals for every before/after module
are recorded in [the current module inventory](test_suite_inventory.csv).
Retired rows have zero retained cases; new capability rows have zero before cases.
The measurements are local evidence, not runtime guarantees. A lower count does
not prove coverage: the coverage ledger and actual assertions establish the
retained engine paths.

## Prioritized subsequent consolidation inventory

| Priority | Current module | Cases | Before / retained serial seconds | B2 proposal |
| --- | --- | ---: | ---: | --- |
| 1 | `test_italy_futurism_deadline` | 26 | 24.88 / 25.03 | Replace country deadline definitions with a generic stable-ID once-only opening deadline; preserve exact move eligibility, consumed/unconsumed histories, edit/delete/number reuse, restart and save rollback. |
| 2 | `test_phase8_acceptance` | 26 | 16.09 / 6.93 | Consolidate duplicated service-authored lifecycle scenarios into Trigger/condition/approval capabilities and synthetic E2E; preserve recurrence, all foreign approvals, source receipts and war/World War order. |
| 2 | `test_britain_fleet_reconstruction` | 22 | 12.79 / 13.80 | Generic lifetime-limited delayed strict exchange/skip; preserve regular/exempt aggregate payment, unavailable/stale/live authority, competing responses, shortage and atomic replacement retry. |
| 2 | `test_alpha_campaign_display` | 19 | 10.32 / 8.81 | Synthetic public/private Decision/branch/approval/manual presentation; preserve recipients, locale/HTML constraints, actual receipts, hidden deferred effects and admin overrides. |
| 2 | `test_alpha_resource_losses` | 30 | 6.57 / 6.47 | Replace imported country branches with generic foreign base/extra penalties; preserve zero floor, requested/applied receipts, immutable pending state, strict costs and every execution source. |
| 3 | `test_phase6_architecture` | 6 | 4.18 / 2.79 | Rename as composition/routing; replace opaque callback-expression fingerprint with explicit capability contracts where equivalent. Preserve routes, imports and dispatcher composition. |
| 3 | `test_phase2_admin_authoring` | 16 | 1.02 / 0.47 | Already mostly synthetic; consolidate/rename only after comparing current editor/parser/draft and authority assertions. |
| 3 | `test_alpha_infrastructure` | 62 | 1.40 / 1.45 | Already synthetic accounting and failure matrices; descriptive naming/consolidation without deleting distinct payment-versus-loss resource paths. |
| 3 | `test_phase1_gameplay` | 10 | 0.58 / 0.21 | Already generic orchestration/startup/atomicity/legacy behavior; retain distinct adapter assertions under capability names. |
| 3 | `test_phase1_persistence` | 4 | 0.09 / 0.04 | Already generic aggregate compatibility/extension retention; rename/consolidate while preserving coverage distinct from JsonStore. |
| 3 | `test_alpha_navigation` | 2 | 0.09 / 0.11 | Already synthetic editor navigation; merge only if Back/Help/named-draft assertions remain explicit. |

Also isolate the remaining campaign-specific subcases in strict payments,
contribution timing, deferred association, campaign baselines and Showcase
localization/seed generation. Preserve routed real-artifact uploads and privacy/
R2/runtime-mode failures as capability boundaries; do not remove them because a
report number or country name occurs in a fixture. The module CSV provides measured
counts/runtime for these and all other current production areas.

These are proposals for a separate R15-B2 authorization after independent B1
review. They do not authorize implementation, merge, deployment or R12. Modules
with historical names but already synthetic behavior need descriptive naming or
careful consolidation, not removal solely because of their filenames. Preserve
actual failure, authority, privacy, atomicity, stale identity and concurrency
assertions before retiring each country fixture or redundant workflow.

The current remaining gaps are the explicitly retained country/phase fixtures,
repeated large presentation scenarios and overlapping schema/import trajectories.
This batch does not establish that every remaining case is essential or finish
the whole-suite capability conversion. Exact campaign prose/amount fidelity is
now human source review; artifact smoke proves schema/import safety, not that
every historical rule is represented correctly. Hermetic tests do not prove live
Telegram delivery, Heroku retention, R2 cutover or a production deployment.

## R15-B2-C1: generic delivery and country pagination

This bounded implementation follows the approved discovery baseline
[TEST_REFACTOR_AUDIT](TEST_REFACTOR_AUDIT.md) and
[test_refactor_candidates.csv](test_refactor_candidates.csv), both retained
unchanged at reviewed HEAD `364c7ed4361fbda0c5d6db417f79df8d4fa42509`.
Only the delivery and country-rendering suites were generalized. Their current
paths are `tests/test_action_delivery.py` and `tests/test_country_pagination.py`.
The old names in the discovery documents and B1 measurements are historical
references, not current commands or instructions to begin another batch.

Both modules now use `capability_test_support.make_world` with two synthetic
countries, isolated temporary JSON, independent Database/lock state and
`remote_mirror=None`. The shared fake context/query helpers validate Telegram
HTML, UTF-16 message lengths, callback answer lengths and callback-data bytes.
They do not import another test module or any production campaign fixture.
Country selection adds five tiny peers only in its multi-owner variant: seven
owned countries are the minimum to cross the six-item selector page boundary.
The unrelated country suites and their remaining helper consumers were untouched.

### Same-machine measurement

The original modules and their replacements were run serially, in that order,
with the same Python/dependencies and temporary pytest timing hook. These are new
C1 measurements on Linux, Python 3.12.3, pytest 9.0.2 and an Intel i7-7700HQ
with eight logical CPUs. The B1 combined phase total of 49.084 seconds remains
historical evidence, not this batch's before measurement. The hook records
setup/call/teardown reports and
inclusive fixture setup durations; it is not a repository dependency.

| Original → replacement | Cases before → after | Before module phase seconds | After module phase seconds |
| --- | ---: | ---: | ---: |
| Alpha action delivery → action delivery | 22 → 22 | 63.309 | 2.139 |
| France rendering → country pagination | 8 → 8 | 10.547 | 0.934 |
| Combined | **30 → 30** | **73.856** | **3.073** |

The paired command elapsed time was **74.89 → 3.59 seconds (95.2% lower)**.
Combined setup report time was **6.625 → 0.801 seconds**. The original
`production_campaign_bytes` fixture executed twice across the consumer modules
and cost **5.202 seconds** inclusive; 30 `config` setups cost **0.407 seconds**
and 30 `db` loads **0.968 seconds**. Thirty replacement `game` setups, including
small world construction/configuration/ownership, cost **0.756 seconds**.
Fixture durations and setup reports describe overlapping work; do not add them.
The larger gain is in call time: two-country moves and two recipients replace
full 18-country state, 18 recipients and repeated huge descriptions.
These are the original run and the final retained-source run, each in a fresh
process; exploratory timings are excluded. The same final modules cost
**5.449 phase seconds inside full serial execution**, versus 3.073 in the focused
run. That variation is reported, not attributed to an unverified cause. This is
local evidence, not a stable speed guarantee or a paired full-suite benchmark. A final
continuation-time smoke also passed the same 30 cases in **5.34 seconds** without
source changes; it is additional validation, not the instrumented paired run.

No collected cases or test functions were removed or merged: **13 families /
30 cases** remain. Only campaign-specific construction, exact loan prose and
unnecessary stress volume were replaced. Core/Edge assignment stays unchanged:
all 30 cases remain Edge; the full collection stays **115 modules / 1,250
functions / 2,736 cases**, with **694 Core + 2,042 Edge**.

### Functional coverage correspondence

In this table the original names refer to the two reviewed modules; replacement
names refer to the current capability modules. Unchanged names are retained
families, not new independent scenarios.

| Original family (cases) | Replacement and retained failure protection |
| --- | --- |
| `test_direct_action_identity_and_current_scope` (6) | Same name: choice, foreign country approval and SysAdmin approval × EN/UK; exact recipients, accepted Decision identity despite edit, escaped Unicode/markup, available move, responder scope, valid HTML and bounded actionable callback. |
| `test_trigger_source_identity_and_escaping` (4) | Same name: Decision-use versus opening Trigger × EN/UK, source attribution and hidden effect preview; now edits both current Decision and Trigger and checks the accepted request stays identical. |
| `test_next_stage_notices_share_formatter_and_live_authority` (1) | Same name: actual choice response unlocks SysAdmin notice; reassignment changes recipients without rewriting request; revocation during the first send suppresses a later former controller. |
| `test_real_full_move_and_all_country_oversized_pages` (4) | `test_full_move_preserves_country_sections_and_order`: EN/UK × short/long; reverse insertion distinguishes sorted country order; complete descriptions exactly once, correct part counters, accepted uses once and action notices after broad announcements. |
| `test_paginator_content_order_and_markups_survive_numbered_envelope` (1) | Same name: three rich sections cross the page 9→10 boundary; numbered envelopes preserve all HTML/entity/astral text without loss or reordering, with explicit part numbering. |
| `test_transient_retry_delivers_same_page_and_does_not_repeat_move` (2) | Same name: rate limit/network retries use identical send arguments; one move, one use, one immediate effect fact and exact single balance gain; other recipient and pending action still receive delivery. |
| `test_middle_page_failure_is_incomplete_other_players_and_actions_continue` (1) | Same name: permanent middle-page failure logs the failed page, continues later pages/other recipient, reports only one fully successful recipient and still sends war/trade information before the actionable request. |
| `test_retry_exhaustion_and_long_retry_after_are_bounded` (1) | Same name: exhausted network sends stop after three attempts/two waits; excessive server delay stops after one/no waits; exception and log identify incomplete delivery. |
| `test_trade_broadcast_failure_still_notifies_pending_action` (1) | Same name: trade announcement persistence error propagates after committed move, while the pending action is still the final notice. |
| `test_notices_unavailable_resolved_and_country_without_controllers` (1) | Same name: no-controller SysAdmin fallback, actual terminal response and suppressed repeat notice; adds explicit unavailable and missing-request suppression. |
| `test_canonical_france_and_all_country_descriptions_are_telegram_safe` (2) | `test_markdown_tables_and_country_details_are_telegram_safe`: EN/UK synthetic table rows, headings, emphasis, code, link, blockquote, list, Unicode and literal source HTML; balanced escaped output; unchanged snapshot and file bytes. |
| `test_actual_my_country_and_multi_country_france_routes` (4) | `test_my_country_and_paginated_multi_country_selection`: EN/UK × direct/multiple ownership through actual root callback routing; selector next/previous/next, correct country/session, preserved table content, HTML/callback limits and no writes. |
| `test_long_france_country_pages_reachable_balanced_and_permission_checked` (2) | `test_complete_country_pages_previous_next_and_stale_authority`: EN/UK, at least three complete pages equal the full rendered content; unique tail marker; previous/next round trip; stolen token, revoked ownership and expired session fail without redraw or extra mutation. |

The new callback tests use the actual root callback router with validating fake
queries, as their predecessors did; they do not claim live Telegram or composed
`Application.process_update` coverage. Existing composed dispatcher E2E,
private-chat, upload, backup, startup and recovery tests remain in the complete
suite. Real artifact import smoke and the discovery audit remain unchanged.

### Validation and current inventory

| C1 validation | Actually executed cases | Pytest elapsed seconds |
| --- | ---: | ---: |
| Related notification/pagination/application/routing checks | 199 | 39.80 |
| Final retained two-module benchmark | 30 | 3.59 |
| Core serial | 694 | 152.03 |
| Edge serial | 2,042 | 747.72 |
| Full serial | 2,736 | 787.08 |
| Full / four workers | 2,736 | 142.72 |

All runs passed. Core/Edge execution is a disjoint union of the complete serial
set; four workers executed **exactly that same node set**, without duplicate or
skipped cases. The final ten-plus-page envelope boundary also passed in a focused
check. Collection integrity, compileall, optional documentation lint and diff
checks passed. Recorded validation inputs and existing shared-helper bodies
remained unchanged; only the final paginator size adjustment, made before Edge,
was added after the initial related/Core checks. Full serial and four workers
both exercised the final source.

No original full-suite run was benchmarked for C1, so the 787.08-second serial
and 142.72-second worker results are current measurements, **not** evidence of a
paired whole-suite speedup against B1's older runs. No live Telegram/R2/deployment
verification was performed.

Reproduce the gates without the optional timing hook:

```bash
.venv/bin/python -m pytest -q tests/test_action_delivery.py tests/test_country_pagination.py
.venv/bin/python -m pytest -q tests/test_telegram_markdown.py tests/test_application_services.py tests/test_player_adapters.py tests/test_player_country_flows.py tests/test_deferred_decision_association.py tests/test_alpha_campaign_display.py tests/test_trade_notifications.py tests/test_p0_safety_and_details.py tests/test_capability_e2e.py tests/test_capability_workflows.py
.venv/bin/python -m pytest -q -m core
.venv/bin/python -m pytest -q -m edge
.venv/bin/python -m pytest -q --durations=12
.venv/bin/python -m pytest -q -n 4 --dist=load --durations=12
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
```

[The inventory](test_suite_inventory.csv) preserves every B1 column as baseline
evidence and appends explicit `c1_*` columns. C1 before/retained counts cover every
module; current Core/Edge counts and full-serial phase totals come from actual
collected/executed nodes. Targeted before/after columns contain only the paired
two-module measurements above; blank means unmeasured, not zero. Retired paths
have zero C1 retained cases; replacement paths have zero C1 before cases.

Exploratory runs exposed a missing test-only mock import and a synthetic Decision
without an immediate effect fact; both were corrected before the paired retained
benchmark and required gates. The retry case now explicitly asserts the immediate
single gain and fact rather than dropping the original duplicate-mutation check.

The C1 serial inventory prioritized the unchanged backup suite
(**138.756 s**), routed upload (**59.909 s**), SysAdmin diagnostics (**53.327 s**),
Showcase localization (**50.281 s**) and trade startup (**47.853 s**); the named
Italy deadline costs **24.874 s**. These are module phase costs, not predicted
savings. Next candidates remain the reviewed backup matrix, Italy deadline and
repeated runtime/ingress/import setup. Their review, implementation and any dependency
manifest fix are outside C1. No production code, rules, campaign/seed JSON,
requirements, deployment files or live data/services changed.


## R15-B2-C2: generic database upload and player snapshots

Reviewed input: `7acba7f54ca1a49fe49d8fb003c8901f1709dab5`, after independent
C1 acceptance. The retired test_1910_upload.py and test_1910_players.py modules
had **9 families / 43 cases**. Their replacements are `test_database_upload.py`
(**7 families / 31 cases**) and `test_player_snapshots.py` (**3 families / 4 cases**),
plus **one** populated-artifact smoke in `test_artifact_schema.py`. The existing
real-configuration smoke in that module is unchanged. This is **36 replacement
cases**, a net reduction of seven: twelve redundant parameter instances were
consolidated, with five added cases (three authority/generation guards, a separate
safe-baseline-generation case and the dedicated real-artifact smoke).

`database_upload_support.py` provides immutable serialized synthetic snapshots:
two countries, three registered players, multiple controllers and countries,
independent Admin/SysAdmin IDs, differing stored language preferences and one
counter Trigger. Public Database/bootstrap APIs generate them. Every composed
application and mutable database remains function-scoped and local; a session
fixture shares only bytes. Ordinary failure cases create no sandbox seed. The
three-mode cases open small, distinct existing sandbox files through the real
runtime manager; the existing seed/reset suites still exercise pristine seed
construction and its failures.

The real artifact smoke invokes the unchanged populated-snapshot builder once,
compares its complete serialized output with the tracked artifact and its safe
ownership/role/password overlay with the pristine source, then uploads those
actual bytes via `Application.process_update`. Complete forward/reverse records
and ownership queries cover all 33 players and every country. All initial
operators retain Admin/SysAdmin authority and routed SysAdmin-panel access; one
player gets a routed country screen. Durable reload, consumed duplicate upload,
exact inactive sandbox bytes/state, unchanged source artifacts and entire
recovered-state equality protect against invented ownership or gameplay rewards.
There is no 33-player menu loop. The generic upload suite also uses the real
composed dispatcher for every success, rejection, failure and restart case.

No external Python consumer imported either retired module. Their `_update`
(real decoded Telegram Update) and `main` imports still come from the existing
private-chat and runtime-mode support; the new helper reuses C1's Telegram
message assertion. The manifest, executable documentation commands and current
coverage references now name capability suites. The discovery audit and its
per-family candidates CSV remain byte-for-byte historical evidence. Historical
B1/C1 inventory columns are retained; `c2_*` columns own current selection and
measurements, with zero current cases and explicit retired status for removed paths.

### Coverage correspondence for all retired families

Original names below refer to the two retired modules. Each distinct failure
branch survives even when its language cross-product is reduced.

| Retired family / cases | Replacement / cases and retained protection |
| --- | --- |
| `test_actual_snapshot_routed_import_is_complete_isolated_and_durable` / 6 | `test_routed_import_is_complete_isolated_and_durable` / 3, plus the shared real-artifact smoke: each active mode, EN/UK success, exact complete recovery state, inactive state/bytes, imported roles, runtime settings/database publication, generation, sessions, cache, real trade timer cancellation, reload and duplicate guard. |
| `test_import_registration_languages_country_access_and_real_restart` / 1 | `test_import_registration_preferences_and_application_restart` / 1, plus ownership/menu tests and the shared artifact smoke: imported password OFF beats bootstrap/environment fallback, routed registration and both language selectors, stored preferences and relationships across actual composed restart with a matching synthetic bootstrap (receipt must prevent replay/reset), no gameplay mutation. |
| `test_reported_telegram_timeout_retries_only_retrieval_then_imports_once` / 2 | Same family / 2: get-file TimedOut versus download NetworkError, bounded timeout arguments and retry delay, exactly one recovery replacement, sanitized stage diagnostics. |
| `test_precommit_failures_keep_state_generation_and_retry_session` / 16 | Same family / 10: get-file/download exhaustion, terminal BadRequest, malformed JSON, invalid UTF-8, non-object JSON, schema rejection and atomic save failure; exact state/bytes/generation/reload rollback, retryable draft, EN/UK parse/save feedback and sanitized diagnostics. Every variant additionally corrects the failure, retries the same draft successfully, then proves the duplicate cannot replace again. |
| `test_postcommit_failures_are_truthful_consume_upload_and_invalidate_old_sessions` / 10 | Same family / 7: cache, real publication refresh, session refresh, timer refresh and response delivery; EN/UK warning/success paths, durable committed equality, generation/draft invalidation, truthful stage feedback and consumed duplicate. |
| `test_upload_authority_and_generation_guards_precede_download` / 3 | Same family / 6: persisted role revocation, stale decoded message and expired flow, plus ordinary Admin, player with copied session and changed generation; rejection precedes file retrieval and preserves exact storage. |
| `test_committed_import_survives_response_rendering_or_total_delivery_failure` / 2 | Same family / 2: keyboard-render failure with plain fallback versus both response sends failing; durable commit, consumed upload, sanitized committed-stage log and no repeat write. |
| `test_populated_snapshot_reproduces_preserves_all_other_fields_and_reloads` / 1 | `test_snapshot_generation_is_reproducible_sanitized_and_importable` and `test_population_is_canonical_preserves_gameplay_roles_and_reloads` / 2, plus shared artifact smoke: reproducible bytes, bootstrap input unchanged, sanitized secrets/roles/players, no opening events/rewards, unique canonical forward/reverse multi-ownership, registration/preferences, distinct Admin/SysAdmin permissions, unchanged gameplay and reload. The real builder/output/source overlay stays checked once. |
| `test_every_populated_player_can_open_actual_country_menu` / 2 | `test_single_and_multiple_country_menus_respect_preferences_and_ownership` / 2, plus one real-artifact player screen: EN/UK single-country view, multi-country selector and selected country/session, localized Back, Telegram HTML/message/callback bounds and no storage writes; exhaustive artifact membership remains a data assertion. |

### C2 measurements and validation

Measured October 14, 2026 on the same Linux host, Python 3.12.3,
pytest 9.0.2 and eight logical CPUs. Original and replacement runs use the same
interpreter, installed dependencies and timing hook, in fresh processes and
sequentially. No CPU benchmark runs overlap. Eight workers fit the host's
available memory; no dependency or default-worker setting changed. Corrected
full-suite worker pairs use a peer detached checkout at the reviewed HEAD, at
the same directory depth as the retained checkout.

| Targeted run | Modules / cases | Setup + call + teardown seconds |
| --- | ---: | ---: |
| Original upload | 1 / 40 | 41.321 |
| Original players | 1 / 3 | 14.217 |
| Original combined | **2 / 43** | **55.538** |
| Generic upload | 1 / 31 | 5.107 |
| Generic snapshots/menus | 1 / 4 | 0.685 |
| New real-artifact smoke only | 1 / 1 | 3.462 |
| Replacement combined | **3 / 36** | **9.254** |

The paired targeted elapsed time is **56.10 → 9.99 seconds
(82.2% lower)**. Setup report time is
**24.303 → 4.854 seconds**; call time is
**31.190 → 4.351 seconds**; teardown is
0.045 → 0.049 seconds. Forty original `upload_env`
setups cost **24.244 seconds** inclusive; 34 replacement setups cost
**4.667 seconds**. Three byte-fixture setups across the consuming modules cost
**0.125 seconds** inclusive. Fixture costs overlap setup reports; do not add them.
The new real-artifact smoke is included in the replacement measurement; the
unchanged configuration smoke is excluded from both targeted counts.

| C2 validation / benchmark | Executed cases | Pytest elapsed seconds |
| --- | ---: | ---: |
| Related ownership/registration/startup/modes/R2/auth/routing | 371 | 133.57 |
| Final supplemental startup/sandbox roles/persistence/mirroring | 56 | 17.34 |
| Final replacement benchmark | 36 | 9.99 |
| Core serial | 692 | 114.92 |
| Edge serial | 2,037 | 673.93 |
| Full serial | 2,729 | 686.86 |
| Original full / four workers, equal-depth checkout | 2,736 | 183.81 |
| Replacement full / four workers, equal-depth pair | 2,729 | 179.24 |
| Original full / eight workers, equal-depth checkout | 2,736 | 152.23 |
| Replacement full / eight workers, equal-depth pair | 2,729 | 141.39 |

All runs in the table passed without skipped cases. Executed IDs prove Core and
Edge are disjoint and their union equals full serial. Replacement four/eight
workers execute exactly that same set; original four/eight workers execute the
same 2,736-node baseline set. The complete set difference is exactly the 43
retired cases and 36 replacements. Current collection is **115 modules / 1,252
functions / 2,729 cases**, compared with **115 / 1,250 / 2,736** before C2.
Collection integrity, compileall, documentation lint and diff checks passed.
Final focused and required full runs used the same test/selection inputs.
Their hashes were frozen before the broader gates; production, campaign, builder,
dependency and discovery inputs remain unchanged. Related checks preceded the
final receipt-aware restart refinement; focused, supplemental and all final
full/mode gates cover that final source.

An earlier nested-checkout four-worker run passed 2,736 cases in **291.56 seconds**
and the replacement passed 2,729 in **164.13 seconds**. That comparison is excluded
from the primary benchmark: baseline path depth was eight components versus five,
and the 2,693 unchanged nodes also had substantially different aggregate phase
costs (**954.018 versus 624.579 seconds**). Path-validation cost is a possible
confound, not a demonstrated cause. The baseline was moved beside the repository
and both worker pairs rerun at equal depth. The first nested-checkout eight-worker
run was interrupted to make that correction; no incomplete timing is reported
as a pass. Preliminary runs before strengthening bootstrap/restart coverage are
also excluded from the final timing tables.

The corrected four-worker reduction is **4.57 seconds (2.5%)**. Replacement
four-worker samples still vary from 164.13 to 179.24 seconds, so this does not
establish a stable whole-suite speed guarantee. The large focused gain is the
bounded C2 result; do not attribute timing changes across untouched tests to it.
Current full-serial module phase costs are **4.998 seconds** for generic upload,
**0.515** for snapshots and **3.819** for the two artifact smokes. The backup
matrix remains **115.779**, SysAdmin diagnostics **56.742**, trade startup
**47.490**, private ingress **46.054**, Showcase localization **44.136** and Italy's
deadline **29.585** seconds. These are observations, not predicted C3 savings.

The inventory preserves all B1/C1 cells and appends `c2_before_cases`, current
case/mode/status fields, separate full-serial setup/call/teardown totals and the
paired targeted phase totals. Targeted artifact timing covers only the newly
added smoke; its full-serial inventory covers both cases. Blank targeted cells
mean unmeasured. Retired paths have zero C2 current cases and new paths have zero
C2 before cases. No tests read the inventory or the discovery audit as an oracle.

Reproduce final gates without the optional timing hook:

```bash
.venv/bin/python -m pytest -q tests/test_database_upload.py tests/test_player_snapshots.py tests/test_artifact_schema.py::test_populated_artifact_routed_upload_is_complete_isolated_and_durable --durations=12
.venv/bin/python -m pytest -q tests/test_ownership.py tests/test_registration.py tests/test_trade_startup.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_campaign_baselines.py tests/test_player_import_preflight.py tests/test_r2_recovery.py tests/test_r2_storage.py tests/test_admin_authorization_boundaries.py tests/test_player_country_flows.py tests/test_private_chat_boundary.py tests/test_player_adapters.py tests/test_artifact_schema.py
.venv/bin/python -m pytest -q tests/test_main_helpers.py tests/test_sandbox_role_isolation.py tests/test_persistence_boundary.py tests/test_remote_mirroring.py
.venv/bin/python -m pytest -q -m core
.venv/bin/python -m pytest -q -m edge
.venv/bin/python -m pytest -q --durations=12
.venv/bin/python -m pytest -q -n 4 --dist=load --durations=12
.venv/bin/python -m pytest -q -n 8 --dist=load --durations=12
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python -m compileall -q bot scripts tests
.venv/bin/python scripts/check_documentation.py
git diff --check
```


C3 requires separate authorization. The expensive backup matrix, generic opening
deadline replacement for Italy futurism and repeated runtime/ingress setup remain
recommended priorities; the updated full-serial inventory supplies their current
costs. Other over-specific suites include Britain fleet reconstruction, alpha
campaign display/resource losses/infrastructure/navigation, phase-8 acceptance,
phase-6 architecture and phase-1/2 suites. Remaining country subcases in strict
payments, contribution timing, deferred association, baselines and Showcase
localization require their own coverage review. No C3 or R12 work began.
No production code, campaign/seed JSON, player assignments, builders, dependency
manifests or live data/services changed; no merge, deployment or Production import
was performed. Stop for independent review after this bounded batch.

## G21: bounded database-deletion test maintenance

Separately authorized on `post-2026-1910-refinement` from verified HEAD
`d4721dcfb237d64b3d139345209ae6d8d9fe826e`, on 2026-10-29. This test-only task
supersedes the prior G20 stop only for this family; it authorizes no further
phase, merge, deployment, production access or activation. Stop after G21 for
independent review. The historical discovery audit and candidate CSV are unchanged.

### Behavioral coverage ledger

[The exact-node ledger](test_database_delete_coverage.csv) records all **84 old
and new node IDs**, their marker sets and paired serial phase durations. Every
old node maps to the identical new node and markers: **8 Core + 76 Edge**,
all with `anyio`, `parametrize` and `usefixtures`. There are still four test
functions; no parameter instance, assertion or failure injection was removed.
AST comparison of all eight original helpers/tests, including decorators, matches
after normalizing only the three fixture argument aliases. The shared `routed`
fixture and its helper functions are byte-identical to the starting HEAD.

| Original → retained family | Cases before → after | Assertions retained at the same real boundary |
| --- | ---: | --- |
| `test_backup_failure_preserves_everything_and_requires_fresh_confirmation` → same | 24 → 24 | TelegramError, unexpected transport error, snapshot preparation and JSON serialization × EN/UK × all three modes. No replacement/save/publication/cache/timer-refresh calls; exact snapshots/JSON bytes and reload; runtime/database/i18n/config/session/cache/job identity and content; private localized sanitized feedback; backup contents where preparation succeeds; consumed confirmation, expired replay, fresh token and successful isolated retry. |
| `test_success_delivers_full_backup_before_recovery_reset_and_invalidation` → same | 6 → 6 | Original full sandbox seeds in EN/UK × all three modes. Complete byte-exact backup, filename/caption/recipient and unchanged state during awaited delivery, before the real replacement. Exact preserved settings/roles/overrides/tradable resources; `event_mode="recovery"`, complete normalized reset/reload and incomplete-before-cutover coverage; generation/time/publication, cleared sessions/caches, real scheduled-job cancellation, inactive snapshots/bytes, localized success and duplicate suppression. |
| `test_persistence_failure_after_backup_keeps_state_and_allows_fresh_retry` → same | 6 → 6 | EN/UK × all modes; backup delivered before injected real `Path.replace` failure; exact memory/runtime/file/reload rollback and temporary-file cleanup; localized failure; consumed confirmation, rejected replay and fresh successful retry. |
| `test_confirmation_and_current_authority_reject_before_backup` → same | 48 → 48 | Malformed callback, forged token, wrong actor binding, wrong database binding, stale generation, cancelled prompt, ordinary Admin and revoked persistent/bootstrap SysAdmin authority × EN/UK × all modes. No backup, unchanged three snapshots/JSON bytes, active identity/mode/generation/time and scheduled jobs. |

The old failure/authority cross-products repeat the same handler branches across
mode and language. They were investigated and **retained in full**: fixture-only
savings are sufficient, and retaining every conjunction avoids inferring security
or localization equivalence from a smaller matrix.

Only `tests/test_database_delete_backup.py` gains a local `compact_routed` fixture.
For the 78 failure/authority cases it writes three small distinct existing JSON
stores through public Database APIs, using `remote_mirror=None`, independent paths,
a country/balance sentinel, bilingual overrides, tradable resources and a nondefault
cap. It then resolves the unchanged function-scoped `routed` fixture. The real
runtime manager opens those files, adds the same roles/players/ownership, and
composes the same application with fake Telegram transports. `_prepare` still
creates the selected Decision, pending trade, real timeout job, draft and caches.
No mutable application, database, lock or session is shared between tests.

All six success cases retain the **original unmodified fixture and full seeds**,
including their broader definitions and persisted fields. Thus the smaller
failure worlds do not remove complete seeded reset coverage. Existing private-chat,
upload/recovery, authorization, seed/reset and mode suites remain unchanged.
No handler, authorization, normalization, transaction, atomic write, runtime
publication or scheduler boundary is mocked away by the new fixture.

### Same-environment measurements

Original and final commands ran sequentially in fresh processes in the same
checkout, using the same installed Python 3.12.3, pytest 9.0.2 and xdist on Linux
x86_64 (24 logical CPUs). There were no overlapping benchmark runs, dependency
changes or worker-setting changes. A temporary external pytest hook recorded
actual collected IDs/markers, setup/call/teardown reports and inclusive fixture
setup times; it is not a repository dependency or test oracle. Pytest elapsed
time includes collection/worker overhead. Worker phase totals sum across workers
and are not wall time. The CSV contains the serial per-node measurements.

| Focused family run | Before | Final |
| --- | ---: | ---: |
| Executed cases / serial | 84 passed | 84 passed |
| Pytest elapsed / serial | 67.80 s | 15.64 s |
| Setup / serial | 51.726482 s | 12.249505 s |
| Call / serial | 15.557124 s | 2.854496 s |
| Teardown / serial | 0.057159 s | 0.056097 s |
| Executed cases / four workers | 84 passed | 84 passed |
| Pytest elapsed / four workers | 19.59 s | 5.42 s |
| Setup / four workers, summed | 55.416897 s | 13.297066 s |
| Call / four workers, summed | 16.237926 s | 3.126252 s |
| Teardown / four workers, summed | 0.065838 s | 0.060383 s |

Serial `routed` setup executes 84 times in both versions: **51.645841 →
11.577014 seconds** inclusive. The final 78 `compact_routed` setups cost
**8.401312 seconds** inclusive, including their dynamically requested `routed`
setup; do not add these overlapping fixture costs to one another or to setup
reports. Smaller failure snapshots also reduce call-time serialization, comparison
and reload work. Six full-seed success cases remain in the final timings.

Observed focused elapsed reductions are **52.16 seconds (76.9%) serial** and
**14.17 seconds (72.3%) with four workers**. One pair per execution mode is local
evidence, not a stable speed guarantee or a whole-suite speedup claim. Both worker
runs execute exactly the serial 84-node set once, with identical collected markers.
An earlier exploratory all-small fixture passed but was superseded to retain the
six full-seed success cases; its timings and related run are excluded above.

### Executed validation

| Final gate | Observed result |
| --- | --- |
| Focused family, serial / four workers | **84 passed / 84 passed**, 15.64 s / 5.42 s |
| Related deletion/upload/recovery/authorization/persistence/seed/mode/timer/private-chat checks, 14 modules / four workers | **536 passed**, 46.54 s |
| Core / four workers | **3,763 passed**, 118.14 s |
| Full hermetic suite / four workers | **6,104 passed, 1 known failure**, 181.33 s |
| Test-mode classification | **PASS**: 3,763 Core + 2,342 Edge = 6,105; no overlap or stale entries |
| Documentation checker | **PASS**: 37 Markdown files, 710 internal links/anchors, 227 source references |
| Compilation, exact-node/marker/phase ledger reconciliation, original assertion/helper AST comparison and working/staged whitespace | **PASS** |

The full suite remains **failing** solely on the unchanged historical
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
**436 actual / 385 expected**. The same failure was reproduced before editing
at the starting HEAD (1 failed, 1.10 s). Its source and fingerprint fixture are
unchanged, as is every production file. The callback-expression fingerprint
remains `a2b1909a4ea8d3e58c3cbca11f361d1a056e7dc587cc976b967b69f16419946c`.
No unrelated assertion was weakened. Full/Core execution reports prove each
selected node ran once, with no skipped cases; the full 6,105-node set and its
Core subset match actual worker collection.

These broader durations are validation observations, not paired whole-suite
benchmarks. Changes are limited to the deletion test module, this report and the
exact-node CSV ledger. No production code, schema, configuration, seed, gameplay,
live state/service, shared fixture, test selection, main or issue #222/#223 was
changed. The untracked `index.html` remains untouched. Live operation is outside
scope; timing variability and the pre-existing callback-inventory failure remain
the reported limitations. Stop after G21 for independent review.

Reproduce the functional gates from the repository root (the paired measurements
also used the same external `-p g21_measure` hook on each side):

```bash
.venv/bin/python -m pytest -q tests/test_database_delete_backup.py --durations=15
.venv/bin/python -m pytest -q tests/test_database_delete_backup.py -n 4 --dist=load --durations=15
.venv/bin/python -m pytest -q -n 4 --dist=load tests/test_database_delete_backup.py tests/test_database_upload.py tests/test_admin_authorization_boundaries.py tests/test_sysadmin_operations.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_r2_recovery.py tests/test_remote_mirroring.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_testing_seed.py tests/test_sandbox_role_isolation.py tests/test_trade_startup.py tests/test_private_chat_boundary.py
.venv/bin/python -m pytest -q -m core -n 4 --dist=load
.venv/bin/python -m pytest -q -n 4 --dist=load
.venv/bin/python scripts/check_test_modes.py
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m compileall -q bot scripts tests
git diff --check
```
