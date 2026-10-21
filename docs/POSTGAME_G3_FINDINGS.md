# G3 — Post-game incident evidence and performance findings

Investigation date: **2026-10-20**. Investigated production source and tests:
**`56df38bc5887e06f885dd0e1ab171c931ae18ea4`**, on
`post-2026-1910-refinement`. This report is the only G3 repository change.
No gameplay, error-reporting implementation, schemas, rulebook, runtime databases
or services were changed. No deployment, merge, live Telegram, Heroku or R2
operation was performed. Subsequent phases require separate authorization.

**G3b follow-up (2026-10-21):** Q1 Option B was independently approved and
implemented on the same refinement branch. Explicit zero construction prices or
cost multipliers (including conditional/Spirit cost factors) remain supported;
negative/malformed/nonfinite values and overflowing compositions reject safely.
Positive underflow cannot authorize free construction. UI and execution share
strict pricing with exact binary fractions for subnormal products and retain
ordinary float rounding and live WT order. See [DATABASE](DATABASE.md) for the
current policy and `tests/test_building_pricing.py` for permanent regressions.
The investigation tables and executable appendix below describe the original
G3 source, not the hardened behavior. This generic fix does **not** establish or
fix the historical Greece incident. G4 and other phases remain separately gated.

### G3b validation

All gameplay checks used temporary databases, fake transports and no live remote
mirror. Final checks on 2026-10-21:

| Command | Result |
| --- | --- |
| Focused command below | **680 passed**, 11.70 s |
| `.venv/bin/python -m pytest -q -m core` | **1133 passed**, 2328 deselected, 115.86 s |
| `.venv/bin/python -m pytest -q` | **3460 passed, 1 pre-existing failure**, 403.68 s |
| `.venv/bin/python -m pytest -q tests/test_game_simulation.py tests/test_sysadmin_self_test.py` | **26 passed**, 18.31 s |
| `.venv/bin/python scripts/check_test_modes.py` | **PASS**, 1133 Core + 2328 Edge = 3461; no overlap/stale entries |
| `.venv/bin/python scripts/check_documentation.py` | **PASS**, 26 Markdown files, 243 internal links/anchors, 138 source references |
| `git diff --cached --check` | **PASS** |

```bash
.venv/bin/python -m pytest -q tests/test_building_pricing.py tests/test_domain_rules.py tests/test_application_services.py tests/test_campaign_modifiers.py tests/test_spirits.py tests/test_spirit_authoring.py tests/test_admin_spirits.py tests/test_admin_campaign_modifiers.py tests/test_wt_rules.py tests/test_resource_caps.py tests/test_country_resource_caps.py tests/test_resource_cap_safety.py tests/test_admin_modifiers.py tests/test_player_country_flows.py tests/test_persistence_boundary.py tests/test_phase1_persistence.py tests/test_event_facts.py tests/test_trigger_counters.py tests/test_i18n_contract.py
```

The new pricing module contains **204 regression cases**. Simulation fixture and
final-state digest assertions are unchanged. Its exact save expectations changed
from 124 to 120 because four rejected construction attempts (insufficient funds,
cap, disabled resource, ownership) now avoid writes.

The full-suite failure is
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`:
its snapshot expects 385 callback expressions, while untouched starting HEAD
`42981b6b6c11bdf732d7f13accf79688a1a8c18d` and G3b both contain **390 identical
expressions**. Running that test and
`tests/test_game_simulation.py::test_simulation_is_repeatable_and_preserves_fixture`
in a temporary archive of starting HEAD produced **1 failed, 1 passed** (5.25 s).
The callback snapshot remains unchanged; no callback routes were added or edited.
This known baseline failure means the complete suite is **not green**.

## Evidence matrix and confidence

| Item | Current evidence and actual result | Confidence / disposition |
| --- | --- | --- |
| **PG-08: alleged free military factories** | [Sanitized historical evidence](POSTGAME_EVIDENCE.md) describes 97 paid construction groups, Greece's move-7 debit of 250 (`event:1003`–`event:1005`), and a later paid 300 purchase. Synthetic current paid purchases, retries, concurrent requests, live WT/conditional/Spirit pricing, ownership rejection and failed-write rollback behave as charged. Nonpositive prices/factors and positive float underflow reproduce zero-cost construction. | **High** confidence in reproduced current behavior; **historical cause unverified**. No evidence identifies a Greece exploit, connects a zero-cost configuration to Greece, or establishes the deployed SHA. No country-specific fix, refund or accusation is justified. |
| **PG-07: “Request timed out”** | Supplied audit excerpt contains no exception stack or timeout. G2 recognizes Telegram transport errors. A controlled `TimedOut` after durable purchase reproduces a committed paid purchase with missing later handler audit entry. Awaited fake answer/send/edit calls extend handler lock occupancy. | **High** confidence in these boundaries and synthetic failure; **low** confidence in any historical root-cause hypothesis. A transport error does not establish CPU overload or failed accounting. G2 improves diagnosis; it does not prove the incident fixed. |
| **ENG-01: slow updates** | Measured synchronous purchase/move computation, Trigger dispatch, JSON save, fake remote queue/upload and real purchase subhandler with delayed fake transport. Deep copying, condition evaluation and JSON encoding are visible profile costs. Actual isolated diagnostic worker runs off-thread; remote uploads already use a bounded worker. | **High** confidence for these local workloads only. Production queue depths, storage performance, CPU allocation and HTTP timing are unavailable. No production bottleneck or optimization target is proven. |
| **DOC-02: reproducible incident evidence** | This report provides one sanitized intake checklist, source/cause correlation procedure, executable disposable harness and executed-check results. It distinguishes immutable facts from incomplete handler logs and captures snapshot/mode/deployment boundaries. | **Delivered as a documented workflow**, not runtime instrumentation or a recovered historical incident. Operator-supplied missing evidence remains missing. |

G1 is present at `cac0e83` (merged by `5307b05`): purchase output cap validation
now runs even without country overrides. G2 is present at the investigated HEAD:
`56df38b` adds sanitized context, traceback-tail retention and transport
classification. Both were inspected and their relevant tests were rerun below.
The planning document's old cap reproduction and raw/head-only error formatting
are historical descriptions, not the current implementation.

## Provenance and historical limits

Read: [AGENTS](../AGENTS.md), [documentation hierarchy](README.md),
[implementation plan](POSTGAME_IMPLEMENTATION_PLAN.md),
[backlog](POSTGAME_BACKLOG.md), [evidence](POSTGAME_EVIDENCE.md),
[testing](TESTING.md) and the campaign's [English rules](Games/Third-Svitova-Burya-1910/RULES_EN.md).
Implementation observations below come from current source, tests and disposable
synthetic executions, rather than assuming those documents still describe code.

The original `database (50).json` and `audit-log (2).txt` were **not accessed**.
They were not committed to GitHub; all historical statements here are secondary
evidence from `POSTGAME_EVIDENCE.md`. Its snapshot has move 13, WT 68, 1,953 facts
and Greece at 7 military factories / 350 money. Its 30-record log excerpt covers
14:46:40–16:47:54 UTC on October 18 and describes a 16:15:37 purchase taking Greece
to 8 factories / 50 money, followed by insufficient-fund attempts, including
attempts at zero funds. That discrepancy suggests an earlier snapshot or another
capture boundary; it does not establish lost writes, a mode mismatch or fraud.
Neither a deployed commit nor the relevant application errors is available.

A snapshot is not a complete timeline. Absence from that snapshot cannot refute
later events; a limited audit excerpt cannot prove absence of a successful action.
The reported 97 paid groups support those observed purchases, not universal
completeness of the original audit or an inspection of all unseen operations.

## Current runtime and mutation boundaries

Source anchors refer to the investigated SHA; the appendix changes no source.

| Boundary | Verified implementation and consequence |
| --- | --- |
| Telegram ingress | `bot/main.py:77–101` builds PTB with `AIORateLimiter`, private-chat ingress, commands, callbacks and error handler. No concurrent-update override; `tests/test_player_adapters.py::test_composed_handlers_commands_and_sequential_updates_are_unchanged` asserts `concurrent_updates == 1`. Ordinary queued updates can therefore wait **before** a handler starts. |
| Active DB/update serialization | `bot/runtime_database.py:202` wraps commands/callbacks/text/documents and trade timers with one `asyncio.Lock`, refreshes session generation and establishes audit mode. The lock covers **the entire awaited handler**, including network delivery. `bot/main.py:149` answers the initial callback only after this lock is acquired. A synchronous DB operation also blocks the event loop before a waiting coroutine can begin measuring lock acquisition. |
| Mode switch and identity | `RuntimeDatabaseManager._publish` publishes the active DB and clears sessions/increments generation under serialization. Non-navigation callbacks check message freshness in `main.handle_callback`; `player_country_context.resolve` also binds session token to actor/chat/message/country and live ownership. Old screens may remain valid within a generation for their original country; a token is not a one-use payment receipt. Tests exercise mode invalidation and switch waiting for in-flight notifications. |
| Purchase | `bot/telegram/country.py:509,710` uses the same `purchase_cost` as the service, allows only known buildings, and renders the returned executed cost. A callback contains no executable price. `bot/application/countries.py:87` rechecks live ownership, quantity, disabled resource, modifiers, affordability and output cap within `Database.commit`. It debits money and credits the full quantity together; no partial capped purchase. |
| Local transaction | `bot/database.py:257` holds an `RLock`, clones state, invokes the mutator, handles WT/Trigger sources, validates infrastructure, saves and returns a copied snapshot. A failed local write restores previous in-memory state. `JsonStore.save` in `bot/persistence.py:472` writes indented JSON to a sibling temporary file, flushes/fsyncs and replaces the target. Rejections can still take the generic commit/save path without a semantic state change. |
| Effects/Triggers/facts | `bot/domain/effects.py:103` stages declared effects and records requested/applied amounts with operation-specific source IDs. `bot/application/triggers.py:145` dispatches newly committed sources and any immediate consequences **inside the transaction**, with cycle/dependency guards (16 depth / 256 produced). `MoveService.progress` also dispatches sources/due occurrences within its move commit and records dispatch progress to avoid duplicate source processing at the outer boundary. |
| Remote storage and audit | `RemoteUploadWorker.submit` makes an immutable local copy synchronously, then uploads on one daemon worker, coalescing superseded pending snapshots and retrying failures. Active plus pending is bounded; there is no remote-upload wait in ordinary `JsonStore.save`. Snapshot preparation and audit formatting/rotation are still local caller work. `R2LogHandler` uses the same worker concept with its own cadence; bounded drain is a shutdown concern. |
| Telegram transport/error | `common.send_html_pages` performs sequential page sends; its optional transient policy allows up to three attempts (NetworkError delays 1/2 s; bounded RetryAfter delay plus 0.1 s). `edit_html_pages` edits then sends overflow pages. Move broadcasts/announcements iterate recipients. G2's `error_alerts.handle_application_error` logs sanitized stack structure, classifies `NetworkError` except `BadRequest`, plus `RetryAfter`, and suppresses duplicate alerts for 300 s. A built-in `TimeoutError` or a business exception caused by `TimedOut` retains business diagnostics. No automatic replay of a mutation is introduced. |
| Isolated diagnostics | `sysadmin_self_test._start_self_test` acknowledges startup and schedules a lifecycle task; `_run_self_test_lifecycle` uses `asyncio.to_thread` for an isolated temporary simulation. Its 120 s deadline shields the worker and retains the single-run guard until the worker actually ends. Completion obtains current mode/language. This is already different from synchronous gameplay transactions and is not a reason to move active DB work outside the lock. |

Installed PTB **20.7** was inspected locally: `telegram/request/_httpxrequest.py`
converts `httpx.TimeoutException` to `telegram.error.TimedOut`, with a distinct
pool-timeout message, and other HTTP failures to `NetworkError`.
`HTTPXRequest` defaults are connect/read/write 5 s and pool 1 s; construction and
individual API methods can override them (media writes also differ). Those are
library defaults, **not observed production effective timeouts**. The library inspection
constructed no client or network request; executed tests used hermetic fixtures
and fake transports. A callback that
waits too long to be answered and an outbound HTTP timeout are different failure
boundaries; the user's message text alone does not distinguish them.

## Military-factory increases and attribution

The following are distinct routes; increased infrastructure alone is not proof
of a paid-construction failure. No Greece-specific purchase branch was found.

| Route | Evidence and attribution |
| --- | --- |
| Paid construction | `CountryService._purchase_building`: two resource facts (debit / building increase) and `construction_completed`, sharing `source.kind=building_purchase` and `source.id=cause_id=purchase:<country>:<resource>:<move>:<next-fact-number>`. Quantity cost is rounded per unit, then multiplied by quantity. Accepted repeated requests are separate charged purchases; there is no callback-level purchase deduplication. |
| Decisions, including foreign effects | `domain/moves.py:134` calls the effect engine with `decision_used` / stable use ID. Immediate awards may add/set infrastructure without a money payment if the definition says so. Control Decision use history identifies definition/revision and use; a display number is not an ID. |
| Trigger awards | `application/triggers.py:81` applies effects with `trigger_occurrence` / occurrence ID. Trace that immutable occurrence back to its Trigger and source event. A construction can legitimately cause a separate reward in the same commit. The purchase result's before/after describes its own debit/output; final committed facts/snapshot must also account for Trigger effects. |
| Deferred choices/approvals | `application/resolutions.py:444` uses `resolution`, an ID incorporating resolution/stage/option, with the resolution ID as cause. Follow the resolution source to the original Decision or Trigger. A later approval award is not another building purchase. |
| WT awards | `domain/wt_rules.py:89`: threshold source ID and cause (default `wt:<threshold>`), requested/applied resource facts and once-only threshold receipt. Default WT-100 explicitly gives +1 military factory. Pricing uses **current** WT, not whether that receipt exists. No claim that an unseen Greece increase was such an award. |
| Scheduled awards | `domain/campaign_effects.py:315` applies `scheduled_effect` source IDs including effect/move/country, cause `scheduled:<effect-id>:<move>`. Spirit state/ticks can drive modifiers or Triggers; a passive multiplier alone creates no infrastructure award. |
| Deals | `CountryService._purchase_deal` can produce declared infrastructure outputs, subject to inputs/caps. Facts use `deal_purchase` and that purchase's cause; these outputs do not become `construction_completed`. Inspect the saved definition rather than requiring the normal building price. |
| Trades | `application/trades.py:233` records `completed_trade` facts and completion ledger. UI/configured tradable-resource policy normally excludes buildings under the campaign rules, but the domain validates declared resource offers/balances rather than a hard-coded universal ban on infrastructure. An allowed configured transfer moves existing factories rather than creating a construction reward. |
| Admin accounting / repairs | `AdminResourceService.adjust_single/adjust_many` records `admin_resource` operation UUID/cause, including requested/applied delta. Authorized exact/delta workflows may increase infrastructure. Cap-floor edits can also raise a balance (`resource_caps.py`, `enforce_new_caps`) and mark a recovery cutover instead of construction facts. `gameplay=False` repairs intentionally create no reward facts. |
| Initialization/import/compatibility | Country creation, opt-in config bootstrap, authorized snapshot replacement and legacy repair establish/replace balances; they are not purchases. `Database._load` normalizes without dispatching gameplay rewards. `repair_infrastructure` can floor a corrupt negative value to zero; this is no earned factory. Consult `event_fact_coverage`, recovery cutovers and import/mode boundaries before interpreting incomplete history. |
| Ordinary production | `domain/moves.py:157` produces money, divisions and ships. It does **not** build factories. A Spirit production factor therefore cannot independently explain a new military factory. |

`event_facts.resource_change` omits a fact when both requested delta and actual
change are zero. A zero-cost construction therefore creates **only the building
resource fact and construction-completed fact**, with no zero-money debit row.
The seven primary zero-path probes verified that exact shape and reload equality.
Incident searches must start from **all** construction facts/positive
infrastructure changes, join by source/cause, and identify missing debit rows;
starting only from negative-money facts would miss this current zero-cost path.
Requested delta is not proof of application: compare `applied_delta`, before/after,
pool, cap reconciliation and any separate effects in the same transaction.

## Purchase reproductions: procedures and observed results

The executable appendix contains the precise setup, assertions and benchmark
instrumentation. All states and actors are generated fictionally, all database
paths are under a disposable `TemporaryDirectory`, all databases explicitly use
`remote_mirror=None`, and transport is fake. These are investigations of current
behavior, not new committed regression tests or reproductions of the live game.

| Synthetic procedure | Actual result |
| --- | --- |
| Start A at 350 money, WT 0, base 250, factors 1; buy twice | First success costs 250, leaves 100 and one military factory; second `insufficient`. |
| Same at WT 68, establishing WT in the initial snapshot to separate threshold side effects | First success costs 300, leaves 50; second `insufficient`. |
| Start with exactly 300 at WT 68; release two purchase threads at a barrier | Exactly one `success`, one `insufficient`; final money 0 and one factory. The database's `RLock`, independently of Telegram serialization, prevents overspending. |
| Start with 600 at WT 68; repeat the accepted request | Two paid successes, total 600 and two factories. This is repeated purchasing, not a free replay. Routed stale/forged/session cases below cover callback identity separately. |
| Display WT-0 price, raise live WT to 68, reset starting money to 350 after threshold effects, execute | Old display 250; executed cost 300. No stale-screen price freeze. |
| Active conditional ×0.5 when money >=900 and active Spirit ×0.5 | UI helper cost 63 for base 250. Lower money from 1000 to 800: live UI/service 125. Deactivate Spirit: both 250. Round-up is preserved. |
| Base 0, base −250; global factor 0, −1; static country factor 0, −1; positive global `1e-200` × static `1e-200` | **All seven** succeed at cost 0 from zero funds, creating one factory, two source-linked facts and reload-identical state. Config models for base/global/static values do not impose positive-finite pricing constraints. Static Admin float input also lacks such a bound (`text_router.py:152,219`, `admin_economy._apply_modifier_update`). |
| Two valid conditional factors `1e-200`, or two active Spirits with those factors | Both dynamic products underflow to zero and allow cost-0 construction. Each factor individually passes the positive-finite validator. `resolve_effective_modifiers` multiplies sorted conditional definitions, then active Spirits, with no final positivity guard. |
| Try each of 0, −1, NaN, +infinity as a single conditional or Spirit factor | All eight definitions rejected by their model validators. This distinguishes those authoring boundaries from permissive static/global inputs; it does not make the final composed product safe. |
| Global factor `1e-6`, base 250, one money | Cost 1, success. Positive rounding should survive hardening. |
| Global NaN or +infinity | `ValueError` / `OverflowError`; memory and disk unchanged. |
| Global **−infinity** | Cost 0, success. `cost <= 0` catches negative infinity before `ceil`; nonfinite inputs do not all produce safe exceptions. Static nonfinite values have a different existing fallback to 1 in `_static_base`, so behavior must be checked at each boundary. |
| Force `_write` to raise `OSError` on a paid purchase | Error propagates; full in-memory state and original disk bytes unchanged. No debit, building, fact or Trigger is durably accepted. |
| Remove ownership before service mutation | `unauthorized`; current ownership is checked in the commit. |
| Real purchase subhandler with fake `query.answer` raising `TimedOut` **after** commit | Paid success is durable: money 350→50, factory 0→1, three facts, reload matches. `log_game_event` receives **zero calls** because the await aborts before its later call. This is a reproduced audit-completeness gap, not a free purchase. |

The price formula in `domain/economy.py:34` is
`ceil((base + live_WT_increment) * global * effective_country_factor)`, with a
minimum 1 only when the computed float is positive; nonpositive computed values
return 0. The global and effective factor multiply **before** base multiplication,
so a positive-factor product can already be exactly zero. WT's +50 is applied to
the base before the composed multiplier. The service uses current modifiers;
config/default prices alone cannot establish a historical deployed price.

Executed existing tests additionally cover all three building types, G1 global
and country caps, quantity, concurrent purchases, rollback/reload, WT-before-
static/conditional/Spirit multiplication and UI/executed-cost agreement.
`test_player_country_flows::test_independent_screens_old_button_and_forged_token`
shows an old valid same-generation screen still targets its original country,
while forged/wrong actor/wrong message/lost-session routes fail.
`test_admin_multi_country_assignment::test_removal_and_purchase_recheck_ownership_in_one_commit`
covers the ownership race. `test_test_mode` covers active-only real-route writes,
switch session invalidation, independent storage and switch waiting for handlers
**and notifications**. These ran; they are not proof of production behavior or
exactly-once ingestion of every possible duplicated Telegram update.

## Synthetic measurements

Measured on the local developer host, not a production dyno: CPython **3.12.3**,
Linux **7.0.0-38-generic x86_64 / glibc 2.39**, AMD Ryzen 9 3900X, 24 logical
CPUs reported, PTB 20.7, httpx 0.25.2, pydantic 1.10.13. Timers use
`perf_counter_ns`. Temporary database files were on `/tmp`'s ext4 filesystem;
repository files are on ecryptfs, so these disk figures are not measurements of
that filesystem or Heroku storage. This was an ordinary shared host, without
CPU pinning, cache eviction or production resource limits. Benchmarks ran after
pytest completed, not alongside the test suite. Instrumentation adds overhead.

Two generated states begin at move 6 / WT 8, each with **2,000 fictional history
facts** (chosen to exercise history-copy/save work near the secondary snapshot's
fact count, not recreate its contents), 17 construction-counter Triggers and
selected Decisions, wars, pending trades, modifiers, scheduled effects and caps
from `scripts.phase3_benchmark.build_scenario`. Every purchase triggers 17 small
oil awards, so the sample includes actual effect dispatch, not just a no-op scan.
Every measured operation resets to the same normalized baseline outside its
timer. One warmup and **seven** recorded operations per state/action; p95 uses
nearest rank and therefore equals max at this small sample size. This is a
repeatable microbenchmark, not a reliable tail-latency estimate.

| State | Players | Conditional modifiers / scheduled effects / Triggers | Purchase facts / occurrences added | Move facts / occurrences added | Final JSON bytes after move |
| --- | ---: | --- | --- | --- | ---: |
| 18 countries | 36 | 72 / 11 / 17 | 20 / 17 | 343 / 0 | 1,207,822 |
| 25 countries | 50 | 100 / 15 / 17 | 20 / 17 | 576 / 0 | 1,367,936 |

The 17 construction subscribers do not fire for these move-only samples (zero
construction); move timings still include their source scans and ordinary
Decision/scheduled/production effects. The existing real diagnostic below adds
recurring Trigger and Resolution trajectories. These states are not copied
campaign/player records and do not claim to match the historical workload.

All following entries are **median / p95=max, in milliseconds**. Nested spans
are inclusive and must not be summed: JSON/fsync/replace are inside save,
Trigger dispatch is inside transaction, and move resolution includes its own
state-copy/effect work. `json_dump` includes streamed local writes; it is not
pure CPU encoding time. Unbroken service totals include initial/final deep
copies, mutator work, commit validation, dispatch and persistence; the profile
identifies work outside the narrower spans.

| Measured span | 18-country purchase | 18-country move | 25-country purchase | 25-country move |
| --- | ---: | ---: | ---: | ---: |
| Service including commit | 84.878 / 113.999 | 196.768 / 231.701 | 94.263 / 101.573 | 255.044 / 271.076 |
| Purchase effective modifiers | 2.457 / 2.791 | — | 3.736 / 4.501 | — |
| Purchase arithmetic | 0.042 / 0.047 | — | 0.051 / 0.057 | — |
| Pure move resolution, including effects | — | 99.831 / 106.938 | — | 153.428 / 171.862 |
| Move source dispatch | — | 3.846 / 4.359 | — | 5.742 / 5.887 |
| Move due-occurrence pass | — | 0.007 / 0.027 | — | 0.006 / 0.007 |
| Outer commit source dispatch | 3.264 / 27.424 | 0.248 / 0.323 | 3.397 / 3.899 | 0.237 / 0.249 |
| Local JsonStore.save | 35.763 / 38.372 | 41.467 / 47.510 | 38.797 / 46.756 | 43.828 / 44.790 |
| JSON dump/write | 34.307 / 36.868 | 39.811 / 45.732 | 36.885 / 45.254 | 42.246 / 42.841 |
| File fsync | 1.041 / 1.298 | 1.138 / 1.213 | 1.089 / 1.298 | 1.088 / 1.497 |
| Atomic path replacement | 0.294 / 0.369 | 0.307 / 0.393 | 0.309 / 0.434 | 0.280 / 0.291 |

A separate single-run cProfile pass deliberately adds much more overhead; do
not compare its total with the unprofiled timings. At 18 countries it recorded
0.867 s overall, with inclusive deep-copy time 0.406 s, JSON dump/write 0.249 s
and all-country modifier resolution 0.147 s. At 25 countries: 1.110 s overall,
deep copy 0.481 s, JSON dump/write 0.267 s, modifiers 0.264 s; condition-failure
evaluation accounts for 0.256 s inclusive. These nested costs suggest places to
inspect if production measurements warrant it; they do not prove which caused
the reported incidents.

### Waiting, transport and event-loop scheduling

The harness invokes the **real `_handle_country_purchase` subhandler** inside
the real `serialized_database_update` wrapper, with a real runtime manager and
fake answer/reply/edit methods. It omits main dispatch's initial callback answer,
private ingress and real PTB HTTP/rate-limit processing. Another serialized
handler is submitted concurrently. Five recorded pairs per fake delay, after
one warmup; both first-handler database and rendering work are real.

The follower records submission, coroutine entry and lock acquisition separately.
Thus submission→entry measures event-loop scheduling blocked by synchronous work,
while entry→acquisition measures waiting after the coroutine actually attempts
the lock. That latter span can include the first handler's **later** synchronous
rendering work as well as awaited transport. It is not pure network latency.
This controlled contention is not a measurement of PTB's upstream serial-update
queue, which can postpone invoking a handler altogether in production.

| Follower or first-handler span, ms median / p95=max | Zero-delay fake API | 50 ms per fake API |
| --- | ---: | ---: |
| Follower submission → lock acquisition | 211.481 / 229.794 | 375.494 / 382.900 |
| Follower submission → coroutine entry | 110.862 / 132.086 | 109.397 / 119.901 |
| Follower coroutine entry → lock acquisition | 96.604 / 116.323 | 262.998 / 266.859 |
| First handler purchase service, including commit/save | 87.039 / 106.027 | 85.598 / 95.480 |
| Other first-handler work, including snapshots/rendering | 122.509 / 141.989 | 137.020 / 140.285 |
| Fake callback answer | 0.033 / 0.034 | 50.117 / 50.125 |
| Fake success message | 0.004 / 0.004 | 50.095 / 50.121 |
| Fake country-view edit | 0.019 / 0.022 | 50.102 / 50.113 |

Individual paired intervals add, but independently summarized medians need not.
The extra three fake 50 ms API delays extend lock occupancy; they are injected
values, not measured Telegram performance. Even the zero-delay control includes
real snapshot/rendering/commit work. No HTTP timeout occurred in these timing
runs; the separate postcommit `TimedOut` probe is an intentional fake failure.
A several-second transport/retry would retain this same serialization boundary,
but no production duration or timeout frequency can be inferred here.

### Existing remote and diagnostic workers

A fake mirror blocks its first upload on an event while eight local saves run
on the 25-country baseline. Excluding the first warmup, save median/p95 was
**35.632 / 36.096 ms**. Synchronous immutable-snapshot copy:
**0.528 / 0.572 ms**; complete mirror enqueue, including that copy:
**0.640 / 0.689 ms**. These are nested caller costs, not additional
remote-upload waits. The worker held at most **2** snapshots (one active,
one pending); a 1 ms flush did not drain the deliberately blocked upload.
Releasing the gate allowed generation **8** to sync after **2** fake upload
calls for eight submitted generations. The first fake upload spent
**250.798 ms** waiting on the artificial gate, and the second
**0.003 ms**. Neither contacted R2. Existing outage/rollover/shutdown
regressions were also executed. Local snapshot copying is the relevant caller
boundary; remote transport already occurs elsewhere.

The existing `_run_self_test_worker` ran through `asyncio.to_thread`, with a
10 ms coroutine heartbeat beside it. Actual completion elapsed time:
**1704.408 ms**, diagnostic's own total **1692.905 ms**.
Heartbeat: 131 intervals, median **12.165 ms**,
p95 **15.595 ms**, max **35.084 ms**.
The event loop kept running during the real isolated calculation; the GIL and
shared CPU still permit lag. This is not a claim that moving arbitrary CPU work
to a thread provides parallel CPU speedup or makes active DB mutations safe.

The diagnostic completed 15 moves across its load/modern/WT-war trajectories,
60 fake Telegram updates, 124 local saves, 27 Trigger occurrences and 7 created
Resolutions; **zero remote uploads/downloads**. Stable final digest:
`d5e7684127255a4e407d3b113d3862916be0a5471fcaeb2a8391f76d0b58ef05`.
Its cumulative/inclusive save time was 378.528 ms,
Trigger transactions 172.738 ms and Resolution responses
317.148 ms. These diagnostic timers overlap; they are not
additive stage timings. Executed self-test lifecycle regressions separately
verify responsiveness, timeout guard lifetime, active-DB isolation and completion
following a mode/language switch.

## Remaining hypotheses and discriminating evidence

| Hypothesis | What current evidence permits | What would discriminate it |
| --- | --- | --- |
| Greece had a zero/underflow price configuration | Reproduced generic mechanism; no historical link. | Deployed base/global/static values and active conditional/Spirit definitions at the alleged success, plus source-linked facts. |
| An award/transfer or stale display looked like a free construction | Separate award routes and stale quotes exist; no identified historical case. | Before/after captures and the complete source/cause chain, including Trigger/Resolution/WT/Deal/admin records. |
| Repeated/concurrent ordinary paid requests bypassed payment | Not reproduced in the current paid-path probes; arbitrary unseen deployments/compositions remain unverified. | Exact deployed SHA, action sequence, durable facts and sanitized error/mode boundaries. |
| Snapshot/audit discrepancy was a mode or capture-time mismatch | Possible; the secondary evidence does not establish which. | Independently recorded snapshot UTC/mode/deployment and matching post-action facts. |
| HTTP transport, rate limit or pool contention caused timeouts | Library maps such failures; no matching historical stack. | Sanitized exception/cause, API operation, effective request settings and per-call duration. |
| Queued updates/lock occupancy or synchronous work delayed answers | Current boundaries and synthetic contention demonstrate a mechanism, not the historical cause. | Receipt-to-entry, coroutine-to-lock, event-loop lag, compute/save and API spans on the affected deployment. |
| Slow remote upload blocked purchases directly | Ordinary save does not wait for upload; synchronous snapshot preparation remains possible caller work. | Local save/queue-copy spans, worker state and error time; distinguish bounded shutdown drain from a gameplay handler. |
| Missing purchase audit line means no committed purchase | Contradicted by the postcommit transport-failure reproduction. | Durable local facts and a timed post-action snapshot; do not use the excerpt alone. |

## Incident capture checklist (canonical sanitized intake)

Use this checklist for a new PG-08/PG-07/ENG-01 report. Start a small sanitized
incident record in the operator's controlled incident channel; add reviewed,
nonprivate findings here or to `POSTGAME_EVIDENCE.md` only when needed. Keep raw
records in authorized private custody. This report is not an instruction to
retrieve a live database or enable new production logging.

1. **Identity and boundary:** assign an incident reference; record UTC occurrence
   time including seconds/timezone, capture time separately, game move, deployment
   commit SHA (not the investigator's local HEAD), active mode
   Normal/Testing/Showcase, and whether a restart/switch/import occurred nearby.
   Mark unavailable fields `unknown`; do not infer mode or deployment from a
   filename, screenshot or today's configuration.
2. **Action and expectation:** country or stable pseudonym, building/resource,
   quantity, action type (purchase/Decision/Trigger/Deal/trade/admin/approval),
   expected behavior, observed behavior, whether there was an acknowledged
   response and whether the operator retried. Describe callback **route/action**
   only; never copy raw callback bytes, flow tokens, keyboard payloads or drafts.
3. **Accounting where authorized:** smallest before/after balances with independent
   capture times; money, military factories and any payment/output pools involved.
   Record quoted vs executed price, base, live WT/increment, static/global factors,
   matching conditional definition IDs/revisions and active Spirit IDs/revisions.
   Record cap/disabled status without exposing private foreign predicates or
   balances. Label a stale screen as a quote, not a committed snapshot.
4. **Correlate durable sources:** event IDs, source kind/ID and cause ID; requested
   and applied deltas/pool/before/after; construction fact and associated debit
   (explicitly note absent debit); Decision use/definition/revision, Trigger
   occurrence/source identity, resolution/stage/option or completed trade ID as
   applicable. Follow the **whole** cause chain, including same-commit rewards.
   Names/numbers and sequential event IDs are not global identities across modes
   or replaced databases. If a source string includes a private country/actor,
   use consistent pseudonyms in every linked field.
5. **Application-error context:** relevant short time window; exception type,
   sanitized cause chain and application frame locations; API operation
   answer/send/edit/polling where known; whether error occurred before commit,
   during save or after durable success. Distinguish HTTP connect/read/write/pool
   failure, Telegram rejected/stale callback, rate limiting, built-in compute
   deadline and business error. Preserve unknowns rather than classifying from
   “Request timed out” alone. G2's transport alerts are concise; controlled logs
   retain sanitized stack structure. Alert suppression does not mean errors
   stopped; duplicate logs may exist without another alert.
6. **Timing if available:** update receipt/submission, handler entry, lock wait,
   compute/effects, local commit, remote queue, individual API start/end and first
   callback answer. Record monotonic durations separately from UTC correlation.
   Current logs do **not** provide all these spans automatically; mark missing.
   A pre-handler queue delay cannot be reconstructed from a single handler timer.
7. **Evidence coverage and sanitization:** record excerpt start/end, truncation,
   snapshot capture/reload boundary, audit rotation/retention gaps,
   `event_fact_coverage`/cutover, missing facts/definitions and conflicting sources.
   Store an operator-generated digest/reference if useful without uploading the
   original. Document that a failed postcommit reply can omit the purchase audit
   line and that zero-cost construction omits a money fact. Check replacements
   locally for player IDs/usernames, chat IDs, full callbacks, credentials,
   token-bearing URLs, free text and private logs before sharing. G2 redaction is
   assistance, not authorization to publish private application context.
8. **Safe reproduction and conclusion:** reproduce from the minimal fictional
   state with temporary paths, `remote_mirror=None` and fake transports; record
   command/source SHA/results. Classify each conclusion as confirmed behavior,
   reproduced defect/configuration weakness, plausible hypothesis, or unavailable
   evidence. Keep UTC/time/mode/source conflicts visible. Do not replay historical
   effects or mutate balances as part of triage.

Compact intake template (all values reviewed/sanitized):

```text
Incident reference / item IDs:
Occurred UTC / captured UTC / game move:
Deployed SHA / active mode / nearby restart-switch-import:
Country pseudonym / action / resource / quantity / retry:
Expected / observed / response acknowledged:
Quote time + cost / executed cost / relevant WT + factors + caps:
Authorized before -> after balances + capture times:
Event IDs / source kind+ID / cause ID / linked definition revisions:
Requested -> applied deltas / pool / missing debit or other facts:
Sanitized exception + cause + app frames / API operation / commit boundary:
Measured spans + environment / unavailable spans:
Excerpt/snapshot coverage / cutovers / discrepancy / other missing evidence:
Reproduction command + source SHA / actual result / confidence:
```

For the historical Greece report specifically, the minimum useful next evidence
is a **particular alleged free success** (UTC/move/mode/deployed SHA, quantity and
before/after), its full relevant cause group and active pricing definitions, plus
an independently timed post-action snapshot or sanitized application failure.
For timeouts, obtain the matching error/cause and API operation, not another
unrelated production/audit entry. These are requests for evidence in a future
authorized collection task, not blockers to delivering G3.

## Minimal recommendations and G3b gate

1. **G3b needs a small acceptance adjustment; retain its bounded goal.** Keep the
   seven zero-path cases, tiny positive round-up, WT-before-multiplier, UI/service
   parity, rollback/reload/compatibility and no facts on rejection. Explicitly add
   dynamic conditional-only and Spirit-only positive underflow, negative infinity,
   finite-factor overflow/nonfinite composed results, and the absent money-fact
   shape. Validate the effective result as well as inputs; merely tightening the
   positive-finite dynamic validator does not prevent underflow. Reordering float
   operations alone is not a proof. Do not propagate nonfinite costs to `ceil`.
2. **Q1 remains a blocking product decision for G3b, not G3.** Decide whether
   explicitly configured zero construction is supported and how to distinguish it
   from invalid negative/nonfinite inputs or positive arithmetic underflow. Decide
   how legacy malformed values are rejected/reported without silent migration or
   balance changes. Recommended policy from the plan remains sensible: reject
   negative/nonfinite inputs, preserve explicitly authorized zero if wanted, and
   ensure mathematically positive purchases round up to at least 1. No new policy
   or hardening was implemented here. This recommendation does not establish the
   Greece incident's cause and must not be sold as its repair.
3. **For PG-07/ENG-01, collect bounded spans before optimization.** In a separately
   authorized instrumentation task, capture privacy-safe mode/generation/action,
   queue/lock entry, compute, commit and per-API elapsed time with a correlation
   reference. Separate transport failure from mutation outcome and do not retry
   accounting blindly after ambiguous send failure. Preserve G2 classification
   and existing bounded delivery retries. Effective HTTP settings/cause type,
   event-loop lag and actual deployment resources would decide the next fix.
4. **Close only the measured audit gap in a separately scoped change.** Consider
   recording the already-committed purchase outcome before awaited delivery,
   linking it to durable fact/cause IDs. Keep audit as reporting, not a second
   transaction or a new source of rewards. Define delivery failure separately;
   no event replay or broad error-reporting rewrite follows from this report.
5. **Keep current concurrency safeguards.** Local profiles justify inspecting
   clone/JSON/modifier costs only if real spans show they dominate. Remote upload
   is already asynchronous; making it asynchronous again would miss synchronous
   snapshot preparation. Diagnostic calculation is already off-thread and
   isolated; sharing that worker design with active DB mutation without preserving
   mode/transaction/session guarantees is outside G3. No cache, lock removal,
   event-loop rewrite or increased concurrency is justified by these timings.

No Q2/G4 policy decision was taken and no G3b/G4/later phase was begun. Stop after
this report's independent review. Historical incident root causes remain open
until the missing evidence supports a stronger conclusion.

## Executed hermetic validation

Executed against the investigated production/test source; all checks use the
repository's hermetic fixtures. The standalone benchmark/probes ran separately
from pytest. The full Edge/full-suite release gate was **not** run for this
documentation-only investigation. No live hands-on Telegram test was performed.

```bash
.venv/bin/python -m pytest -q \
  tests/test_main_helpers.py tests/test_action_delivery.py \
  tests/test_country_resource_caps.py tests/test_campaign_modifiers.py \
  tests/test_wt_rules.py tests/test_event_facts.py \
  tests/test_trigger_counters.py tests/test_trigger_sources.py \
  tests/test_player_country_flows.py tests/test_admin_multi_country_assignment.py \
  tests/test_remote_mirroring.py tests/test_sysadmin_self_test.py \
  tests/test_test_mode.py tests/test_player_adapters.py
# PASS: 417 passed in 25.67s

.venv/bin/python -m pytest -q -m core
# PASS: 1119 passed, 2138 deselected in 114.87s

.venv/bin/python scripts/check_test_modes.py
# PASS: 1119 Core + 2138 Edge = 3257 total; no overlap or stale entries

PYTHONPATH=. .venv/bin/python /tmp/postgame_g3.py
# PASS: all probe assertions, timed workloads, fake worker and real diagnostic
```

Focused G2 cases actually executed include both languages, long/chained
tracebacks, `TimedOut`/`NetworkError`/`RetryAfter`, built-in timeout and wrapped
business error classification, redaction, UTF-16 budgets, duplicate suppression,
failed alert delivery/recovery and benign-not-modified handling. G1's caps and
pricing regressions also executed. No tests were weakened or changed.
The source inventory above additionally includes inspected paths not individually
probed here (e.g. every possible generic reward/import composition); inspection
is not reported as a new test PASS. The Core result has broader coverage but does
not establish a historical root cause. The embedded appendix was extracted and replayed successfully with the same
probe outcomes, workload counts and stable diagnostic digest. Final staged diff
and whitespace checks passed; only this report was staged.

## Executable reproduction appendix

Copy the following Python block to `/tmp/postgame_g3.py`, then run from the
repository root at the investigated SHA (the report-only commit has identical
production/test sources):

```bash
PYTHONPATH=. .venv/bin/python /tmp/postgame_g3.py > /tmp/postgame-g3-results.json
```

No application builder, `load_config`, `.env` loading or live client is used.
The imported benchmark **builder** generates synthetic state; its CLI is not
run. Real services are exercised on temporary files, fake remote uploads are
gated in memory, and UI calls use fake query transport. Instrumentation wraps
functions only in this standalone process. The script emits synthetic results
and profile summaries; exact timings naturally vary. Ownership-normalization
warnings for the minimal fictional fixture are harmless fixture setup, not
application errors. The diagnostic worker creates and cleans its own temporary
fixtures and suppresses synthetic audit output through the existing context.

```python
"""Run from repository root: PYTHONPATH=. .venv/bin/python /tmp/postgame_g3.py."""
import asyncio, cProfile, io, json, math, os, platform, pstats, statistics, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from telegram.error import TimedOut
from bot.application.countries import CountryService
from bot.application.moves import MoveService
from bot.config import BotConfig
from bot.database import Database, fresh_country_record
from bot.domain.campaign_modifiers import CampaignModifier, resolve_effective_modifiers
from bot.domain.economy import purchase_cost
from bot.domain.event_facts import resource_change
from bot.domain.spirits import normalize_spirit
from bot.domain.trigger_counters import new_progress
from bot.domain.triggers import normalize_definition
from bot.i18n import I18nManager
from bot.logging_utils import isolated_diagnostic_audit
from bot.persistence import JsonStore
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager, serialized_database_update
from bot.telegram import country as ui
from scripts.phase3_benchmark import build_scenario
import bot.application.triggers as triggers
import bot.application.moves as moves
import bot.application.countries as countries
import bot.persistence as persistence
from bot.telegram.sysadmin_self_test import _run_self_test_worker

R, K = 'military_factories', 'military_factory_cost_multiplier'
OUT = {}
def ms(start): return (time.perf_counter_ns()-start)/1e6
def stats(values):
    s=sorted(values)
    return dict(n=len(s), median=round(statistics.median(s),3),
                p95=round(s[math.ceil(.95*len(s))-1],3), max=round(max(s),3))
def buy(db, base=250, factor=1, quantity=1):
    return CountryService(db).purchase_building_for_player(actor_user_id=1,
        country='A', resource=R, quantity=quantity, base_prices={R:base},
        global_modifiers={R:factor}, modifier_key=K)
def world(root, money=0, static=1, wt=0):
    db=Database(path=root/'probe.json', remote_mirror=None)
    db.replace_data({'countries':{'A':fresh_country_record({'name':'A',
        'resources':{'money':money,R:0},'modifiers':{K:static}})},
        'players':{'1':{'user_id':1,'registered':True,'countries':['A']}},
        'global_variables':{'move_number':1,'tension':wt}})
    return db

def probes(root):
    rows=[]
    for label, base, factor, static in [
        ('base_zero',0,1,1),('base_negative',-250,1,1),
        ('global_zero',250,0,1),('global_negative',250,-1,1),
        ('static_zero',250,1,0),('static_negative',250,1,-1),
        ('positive_underflow',250,1e-200,1e-200)]:
        db=world(root,static=static); result=buy(db,base,factor)
        assert (result.status,result.cost,result.after)==('success',0,{'money':0,R:1})
        facts=list(db.snapshot()['event_facts'].values())
        assert [f['kind'] for f in facts]==['resource_changed','construction_completed']
        assert all(f['source']['kind']=='building_purchase' for f in facts)
        assert Database(path=db.path,remote_mirror=None).snapshot()==db.snapshot()
        rows.append([label,result.status,result.cost,len(facts)])
    db=world(root,money=1); result=buy(db,factor=1e-6)
    assert result.status=='success' and result.cost==1
    rows.append(['tiny_positive',result.status,result.cost])
    for factor in [float('nan'),float('inf'),-float('inf')]:
        db=world(root); before=db.snapshot(); disk=db.path.read_bytes()
        try: result=buy(db,factor=factor)
        except (ValueError,OverflowError) as error:
            assert db.snapshot()==before and db.path.read_bytes()==disk
            rows.append([str(factor),type(error).__name__,'unchanged'])
        else:
            assert factor==-float('inf') and result.status=='success' and result.cost==0
            rows.append([str(factor),result.status,result.cost])
    for wt,cost in [(0,250),(68,300)]:
        db=world(root,money=350,wt=wt)
        first,second=buy(db),buy(db)
        assert (first.status,first.cost,second.status)==('success',cost,'insufficient')
        rows.append([f'paid_wt_{wt}',first.cost,first.after,second.status])
    db=world(root,money=600,wt=68)
    assert [buy(db).cost for _ in range(2)]==[300,300]
    assert db.snapshot()['countries']['A']['resources'][R]==2
    rows.append(['repeat_paid',600,2])
    db=world(root,money=300,wt=68); barrier=Barrier(2)
    def race(_): barrier.wait(); return buy(db).status
    with ThreadPoolExecutor(2) as pool: results=sorted(pool.map(race,range(2)))
    assert results==['insufficient','success']
    rows.append(['race',results,db.snapshot()['countries']['A']['resources']['money']])
    db=world(root,money=350)
    old=purchase_cost({R:250},{},{},R,K,state=db.snapshot())
    db.commit(lambda s:s['global_variables'].update(tension=68))
    db.commit(lambda s:s['countries']['A']['resources'].update(money=350))
    result=buy(db); assert old==250 and result.cost==300
    rows.append(['stale_wt',old,result.cost])
    db=world(root,money=1000)
    s=db.snapshot(); s['campaign_modifiers']=[dict(id='c',name='c',enabled=True,
        target_mode='one',target_countries=['A'],modifier_key=K,multiplier=.5,
        conditions=['money >= 900'])]
    s['spirits']={'s':dict(id='s',revision=1,name='s',description='',country='A',
        active=True,modifiers={K:.5})}
    db.replace_data(s)
    def display():
        s=db.snapshot(); return ui._calculate_purchase_cost(BotConfig(bot_token='fake'),
            ui.build_country(s['countries']['A']),R,
            effective_modifiers=resolve_effective_modifiers(s,'A'),snapshot=s)
    assert display()==63
    db.commit(lambda s:s['countries']['A']['resources'].update(money=800))
    result=buy(db); assert display()==125 and result.cost==125
    db.commit(lambda s:s['spirits']['s'].update(active=False))
    assert display()==250 and buy(db).cost==250
    rows.append(['live_condition_spirit',63,125,250])
    for kind in ['conditional','spirit']:
        for value in [0,-1,float('nan'),float('inf')]:
            try:
                if kind=='conditional': CampaignModifier.from_mapping({**s['campaign_modifiers'][0],'multiplier':value})
                else: normalize_spirit({**s['spirits']['s'],'modifiers':{K:value}})
            except ValueError: pass
            else: raise AssertionError((kind,value))
    rows.append(['conditional_spirit_invalid','8 rejected'])
    # Valid positive dynamic factors can also compose to zero.
    for kind in ['conditional','spirit']:
        db=world(root); state=db.snapshot()
        if kind=='conditional':
            state['campaign_modifiers']=[{**s['campaign_modifiers'][0],
                'id':str(i),'multiplier':1e-200,'conditions':[]} for i in range(2)]
        else:
            state['spirits']={str(i):{**s['spirits']['s'],'id':str(i),
                'active':True,'modifiers':{K:1e-200}} for i in range(2)}
        db.replace_data(state); result=buy(db)
        assert result.status=='success' and result.cost==0
        rows.append([kind+'_positive_underflow',result.cost])
    db=world(root,money=300,wt=68); before=db.snapshot(); disk=db.path.read_bytes()
    with patch.object(db,'_write',side_effect=OSError('synthetic failure')):
        try: buy(db)
        except OSError: pass
        else: raise AssertionError('write must fail')
    assert db.snapshot()==before and db.path.read_bytes()==disk
    rows.append(['write_failure','memory/disk unchanged'])
    db.commit(lambda s:s['players']['1'].update(countries=[]))
    assert buy(db).status=='unauthorized'
    rows.append(['lost_ownership','unauthorized'])
    OUT['probes']=rows

async def transport_probe(root):
    db=world(root,money=350,wt=68); cfg=BotConfig(bot_token='fake',enable_i18n=True)
    ctx=NS(application=NS(bot_data={'db':db,'config':cfg,'i18n':I18nManager(cfg)}),user_data={})
    query=NS(from_user=NS(id=1,full_name='Synthetic',username=None),
        message=NS(reply_text=AsyncMock()),answer=AsyncMock(side_effect=TimedOut()),
        edit_message_text=AsyncMock())
    with patch.object(ui,'log_game_event') as audit:
        try: await ui._handle_country_purchase(query,R,ctx,cfg,db,country_name='A')
        except TimedOut: pass
        else: raise AssertionError('expected transport failure')
        assert not audit.called
    state=db.snapshot(); assert state['countries']['A']['resources']['money']==50
    assert len(state['event_facts'])==3
    OUT['postcommit_transport_failure']={'money':50,'factories':1,'facts':3,'audit_calls':0,
        'reload_equal':Database(path=db.path,remote_mirror=None).snapshot()==state}

def workload(n,history):
    s=build_scenario('g3',n,2*n).state
    for i in range(history):
        resource_change(s,source_kind='synthetic_history',source_id=str(i),cause_id=str(i),
            country='Country 00',resource='oil',before=i,requested_delta=1,after=i+1)
    for i in range(17):
        ident=f't{i}'
        s['trigger_definitions'][ident]=normalize_definition(dict(id=ident,revision=1,
            name=ident,enabled=True,source=dict(kind='construction_count',country='Country 00',
            types=[R],threshold=1,repeat='each_threshold'),action=dict(kind='effects',effects=[
                dict(type='add_resource',target='acting',resource='oil',value=1)])))
        s['trigger_counter_progress'][ident]=new_progress(s,1)
    return s

def bench(root,n,history):
    db=Database(path=root/f'bench{n}.json',remote_mirror=None)
    db.replace_data(workload(n,history)); baseline=db.snapshot()
    result={}; counts={}
    for operation in ['purchase','move']:
        samples=[]
        for i in range(8):
            db.replace_data(baseline); spans={}
            def wrap(label,function):
                def call(*a,**kw):
                    start=time.perf_counter_ns()
                    try: return function(*a,**kw)
                    finally: spans[label]=spans.get(label,0)+ms(start)
                return call
            with ExitStack() as stack:
                for obj,name,label in [(db._store,'save','save'),
                    (persistence.json,'dump','json_dump'),(persistence.os,'fsync','fsync'),
                    (Path,'replace','replace'),(triggers,'dispatch_committed_sources','dispatch_commit'),
                    (moves,'dispatch_committed_sources','dispatch_move'),
                    (moves,'dispatch_due_occurrences','due_move'),(moves,'resolve_move','resolve_move'),
                    (countries,'resolve_effective_modifiers','price_modifiers'),
                    (countries,'purchase_cost','price_cost')]:
                    stack.enter_context(patch.object(obj,name,wrap(label,getattr(obj,name))))
                start=time.perf_counter_ns()
                if operation=='purchase':
                    r=CountryService(db).purchase_building(country='Country 00',resource=R,
                        base_prices={R:250},global_modifiers={},modifier_key=K)
                    assert r.status=='success'
                else: MoveService(db).progress(caps={},expected_move=6)
                spans['total']=ms(start)
            if i: samples.append(spans)
        result[operation]={k:stats([s.get(k,0) for s in samples]) for k in samples[0]}
        final=db.snapshot()
        counts[operation]=dict(new_facts=len(final['event_facts'])-len(baseline['event_facts']),
            occurrences=len(final['trigger_occurrences']))
    db.replace_data(baseline)
    profile=cProfile.Profile(); profile.enable()
    MoveService(db).progress(caps={},expected_move=6)
    profile.disable(); stream=io.StringIO()
    pstats.Stats(profile,stream=stream).strip_dirs().sort_stats('cumulative').print_stats(14)
    OUT[f'workload_{n}']=dict(countries=n,players=2*n,history=history,modifiers=len(baseline['campaign_modifiers']),
        scheduled=len(baseline['scheduled_campaign_effects']),triggers=17,
        json_bytes=db.path.stat().st_size,measurements=result,counts=counts,profile=stream.getvalue())
    return db,baseline

class Mirror:
    def __init__(self): self.entered=Event(); self.release=Event(); self.upload_ms=[]
    def download_to_file(self,key,path): return False
    def upload_file(self,path,key):
        start=time.perf_counter_ns(); self.entered.set(); assert self.release.wait(10)
        self.upload_ms.append(ms(start)); return True

def mirror_probe(root,state):
    mirror=Mirror(); store=JsonStore(root/'mirror.json',remote_mirror=mirror,remote_key='synthetic-only')
    samples=[]; copies=[]; queues=[]
    original_copy=store._remote_worker._copy_snapshot
    original_queue=store._queue_mirror
    def copy(*a):
        start=time.perf_counter_ns()
        try: return original_copy(*a)
        finally: copies.append(ms(start))
    def queue():
        start=time.perf_counter_ns()
        try: return original_queue()
        finally: queues.append(ms(start))
    store._remote_worker._copy_snapshot=copy
    store._queue_mirror=queue
    try:
        for i in range(8):
            start=time.perf_counter_ns(); store.save(state); samples.append(ms(start))
            assert mirror.entered.wait(2)
        pending=store._remote_worker.pending_snapshot_count
        assert pending<=2 and not store.wait_for_remote(.001)
        mirror.release.set(); assert store.wait_for_remote(5)
        OUT['mirror']=dict(save_while_upload_blocked=stats(samples[1:]),pending=pending,
            copy_ms=stats(copies[1:]),queue_ms=stats(queues[1:]),
            requested=store._remote_worker.generation,synced=store._remote_worker.synced_generation,
            uploads=len(mirror.upload_ms),upload_ms=mirror.upload_ms)
    finally: mirror.release.set(); assert store.shutdown_remote(5)

async def lock_probe(db,state):
    cfg=BotConfig(bot_token='fake'); runtime=RuntimeConfig(cfg,db,I18nManager(cfg))
    manager=RuntimeDatabaseManager(db,cfg,runtime)
    ctx=NS(application=NS(bot_data={'database_manager':manager,'db':db,
        'config':cfg,'i18n':runtime.i18n}),user_data={})
    rows=[]
    @serialized_database_update
    async def held(context,*,delay):
        acquired=time.perf_counter_ns(); net={}; service=[]
        class FakeTransport:
            async def call(self,method,*a,**kw):
                start=time.perf_counter_ns(); await asyncio.sleep(delay); net[method]=ms(start)
            async def answer(self,*a,**kw): await self.call('answer',*a,**kw)
            async def reply_text(self,*a,**kw): await self.call('send',*a,**kw)
            async def edit_message_text(self,*a,**kw): await self.call('edit',*a,**kw)
        transport=FakeTransport()
        query=NS(from_user=NS(id=100000,full_name='Synthetic',username=None),
            message=NS(message_id=1,reply_text=transport.reply_text),
            answer=transport.answer,edit_message_text=transport.edit_message_text)
        original=CountryService.purchase_building_for_player
        def timed(*a,**kw):
            start=time.perf_counter_ns()
            try: return original(*a,**kw)
            finally: service.append(ms(start))
        with patch.object(CountryService,'purchase_building_for_player',timed):
            await ui._handle_country_purchase(query,R,context,cfg,db,country_name='Country 00')
        net['handler_other']=ms(acquired)-sum(net.values())-sum(service)
        return acquired,sum(service),net
    @serialized_database_update
    async def follower(context): return time.perf_counter_ns()
    async def queued_follower(context):
        entered=time.perf_counter_ns()
        acquired=await follower(context)
        return entered,acquired
    for delay in [0,.05]:
        values=[]
        for i in range(6):
            db.replace_data(state); start=time.perf_counter_ns()
            first=asyncio.create_task(held(ctx,delay=delay))
            # Start both together: follower waits through synchronous DB work plus awaits.
            second=asyncio.create_task(queued_follower(ctx))
            acquired,compute,net=await first; entered,end=await second
            if i: values.append(dict(submission_to_acquire=(end-start)/1e6,
                event_loop_scheduling=(entered-start)/1e6,lock_wait=(end-entered)/1e6,
                compute=compute,**net))
        rows.append(dict(fake_delay_ms=delay*1000,phases={k:stats([v[k] for v in values]) for k in values[0]}))
    OUT['lock_transport']=rows

async def diagnostic_probe():
    ticks=[]; done=False
    async def heartbeat():
        while not done:
            start=time.perf_counter_ns(); await asyncio.sleep(.01); ticks.append(ms(start))
    task=asyncio.create_task(heartbeat()); start=time.perf_counter_ns()
    try: report=await asyncio.to_thread(_run_self_test_worker)
    finally: done=True; await task
    OUT['diagnostic']=dict(elapsed_ms=ms(start),heartbeat_interval_ms=stats(ticks),
        report=report.to_dict()['timings_ms'],counts=report.operation_counts,
        digest=report.final_state_sha256)

with tempfile.TemporaryDirectory(prefix='postgame-g3-') as temporary, isolated_diagnostic_audit():
    root=Path(temporary); probes(root); asyncio.run(transport_probe(root))
    bench(root,18,2000); db,state=bench(root,25,2000)
    mirror_probe(root,state); asyncio.run(lock_probe(db,state)); asyncio.run(diagnostic_probe())
OUT['environment']=dict(python=platform.python_version(),platform=platform.platform(),timer='perf_counter_ns')
print(json.dumps(OUT,indent=2))
```
