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
| 1 | `test_alpha_action_delivery` | 22 | 49.44 / 41.02 | Replace 18-country/oversized repeated moves with a small synthetic delivery world; preserve source identity, ordering, UTF-16 limits, rate/network retries, partial delivery and trade-persistence failure. |
| 1 | `test_italy_futurism_deadline` | 26 | 24.88 / 25.03 | Replace country deadline definitions with a generic stable-ID once-only opening deadline; preserve exact move eligibility, consumed/unconsumed histories, edit/delete/number reuse, restart and save rollback. |
| 2 | `test_phase8_acceptance` | 26 | 16.09 / 6.93 | Consolidate duplicated service-authored lifecycle scenarios into Trigger/condition/approval capabilities and synthetic E2E; preserve recurrence, all foreign approvals, source receipts and war/World War order. |
| 2 | `test_britain_fleet_reconstruction` | 22 | 12.79 / 13.80 | Generic lifetime-limited delayed strict exchange/skip; preserve regular/exempt aggregate payment, unavailable/stale/live authority, competing responses, shortage and atomic replacement retry. |
| 2 | `test_alpha_campaign_display` | 19 | 10.32 / 8.81 | Synthetic public/private Decision/branch/approval/manual presentation; preserve recipients, locale/HTML constraints, actual receipts, hidden deferred effects and admin overrides. |
| 2 | `test_france_country_rendering` | 8 | 9.84 / 8.07 | Synthetic long Markdown/table country content; preserve pagination, supported balanced HTML, content/order, callback limits, permission and stale pages. |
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
