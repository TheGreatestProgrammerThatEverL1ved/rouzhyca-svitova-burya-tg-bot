# Functional test suite

[TESTING](TESTING.md) owns executable commands. Pytest tests the bot's current
reusable capabilities and their integration. Markdown prose, historical country
rules, correction provenance and old commits are reviewed separately. The
source/correction CSV ledgers remain available as evidence; no pytest test reads
those ledgers or requires a documentation paragraph/hash/deletion probe.

`pytest.ini` selects Core; the root `conftest.py` assigns every other discovered
case to Edge. Core and Edge are disjoint and together form the complete functional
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
| Real deployment artifact | One real-configuration parse/pristine import/idempotency/reload smoke, plus existing routed 33-player upload and sandbox import failure coverage |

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

The current serial inventory still prioritizes the unchanged backup suite
(**138.756 s**), routed upload (**59.909 s**), SysAdmin diagnostics (**53.327 s**),
Showcase localization (**50.281 s**) and trade startup (**47.853 s**); the named
Italy deadline costs **24.874 s**. These are module phase costs, not predicted
savings. Next candidates remain the reviewed backup matrix, Italy deadline and
repeated runtime/ingress/import setup. Their review, implementation and any dependency
manifest fix are outside C1. No production code, rules, campaign/seed JSON,
requirements, deployment files or live data/services changed.
