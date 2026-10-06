# 1910 feature program — status

Branch: `features-for-1910`.
Phase 9 is **independently accepted at
`d12e50944b18bcf2d732272b0dfefad7ed096385`**, with 18/18 production countries
imported. Phases 1–8 and the accepted gameplay prerequisites remain accepted.

## Release Preparation — Step 1

**Implementation and validation: PASS; pending independent review.**
[RELEASE_PREP_STEP1.md](RELEASE_PREP_STEP1.md) defines the bounded scope.
Fetched origin was exactly the accepted checkpoint; the clean local branch was
fast-forwarded to it before changes. No later starting commits existed.

The single simulation core now combines load, rich modern gameplay and WT/war
trajectories. CLI and confirmed SysAdmin Test Performance reuse it, with complete
state digests, timings/counts and synthetic real Telegram routing. Fresh-country
construction shares explicit modern defaults across default/custom/template
paths; example and test state use the same schema. Legacy persisted campaigns
and accepted production configuration/gameplay remain compatible. Diagnostic
audit events are suppressed in their own context so live audit/R2 handlers and
concurrent live events remain isolated. Full coverage and deliberate boundaries:
[WHOLE_SYSTEM_COVERAGE.md](../../diagnostics/WHOLE_SYSTEM_COVERAGE.md).

Russia `Колос на глиняних ногах`, Serbia `Сербський націоналізм` and Serbia
`Порохова бочка` remain manually handled until **Step: Last**.

## Production coverage

`config.json` now has one `campaign_bootstrap`, dataset `svitova-burya-1910:v1`:
18 countries/factions, 202 Decisions, 36 dossier Spirits plus Imperial Balance
and Elite Support (38 named definitions), 14 Triggers and 9 Deals. The source
completeness audit covers every country, Decision number/title/full description,
Spirit/full description, starting balance, extra currency, initial state,
repeatability, branch/approval, Deal and stable ID. Goals and starting resources
have dedicated fields; manual narratives remain visible. Exampleland and all
competing seeds are cleared; existing global defaults match the checkpoint.

Actual production tests prove fresh installation, durable receipt, no startup
facts/opening move, explicit initialization, byte-stable repeated startup,
reload, mismatch refusal and preservation of existing campaigns/Admin edits and
deletions. Representative gameplay covers corrected immediate effects, history,
branches, Country/Admin Approval, delayed/recurring Triggers, Spirit lifecycle,
Poland requested-happiness/construction counters, cap-exempt gains/Serbia's
unlimited Deal, exact assignments, fixed caps, USA trade unlock, committed-trade
readiness and pending work across reload. All player/Admin country and Decision
pages and full descriptions are checked in EN/UK against Telegram limits.

## Confirmed rules and generic runtime fixes

All `SOURCE_CORRECTIONS.md` items are applied, including Germany 3/16,
Austria-Hungary 3/10, Ottoman 5/6, Russia 7, Hungary 1, Serbia's unlimited
20-unit exempt Deal, deleted conditional caps and the title/deadline corrections.
Additional user confirmations are recorded in the corresponding documents:
- UNR Decision 5 grants +40 **regular** soldiers after Austria-Hungary approval.
- The Ottoman unnamed-Decision removal route is deferred to manual Admin
  deactivation. Decision 1 does not remove it; move-8 expiry and France/Britain
  approval removal remain automatic.
- Ottoman move-8 mandatory −2 factories / −2 military factories clamp at zero
  and still deactivate. Generic negative `add_resource` effects may opt into
  `clamp_at_zero: true`; ordinary costs keep rejecting insufficient balances.
  Tests cover zero/insufficient/sufficient balances, requested/applied facts,
  invalid authoring, sibling rollback, save failure and reload.
- World War is exposed through Global Variables read/edit/conditions/localization
  with Admin-only 0/1 transitions, independent of WT. The existing top-level
  persisted flag remains canonical, with no duplicate global or migration.

Bootstrap initializes counter progress using the existing authoring helper in
its atomic installation; failed save rolls definitions/progress/receipt back.
Receipt/freshness behavior is unchanged. Generic rendering now handles war-age
and completed-trade predicates and paginates long Decision lists. No
country-specific production Python or new engine architecture is introduced.

## Manual and deferred boundary

Political status, diplomacy, map/front/province movement, combat, route access,
arbitrary outcomes and other reconciled human judgments remain manual and in
player-facing descriptions. Russia's construction purchase limit and Serbia's
`Сербський націоналізм` / `Порохова бочка` remain manual until **Step: Last**. Belgium
12/13 are empty; Hungary 9 and future Finland outcomes remain undefined. The
only country caps are AH steel 200, Belgium steel 100, Poland steel 85 and Hungary
factories 2. No conditional caps, synthetic political state, production-data
reset or live external service access is introduced.

## Release-prep validation evidence

Commands actually run against this candidate:

- `.venv/bin/python -m pytest -q tests/test_country_creation.py tests/test_game_simulation.py tests/test_modern_game_simulation.py tests/test_sysadmin_self_test.py tests/test_sysadmin_operations.py tests/test_logging_utils.py --tb=short`
  — **57 passed in 33.96s**. Includes six deliberately broken mechanics,
  repeated full state/digest, source/live path and linked-file guards, credentials,
  worker failure/timeout/guard/responsiveness and concurrent live audit isolation.
- `.venv/bin/python -m pytest -q tests/test_production_1910.py tests/test_campaign_bootstrap.py tests/test_database.py tests/test_country_resource_caps.py tests/test_admin_modifiers.py tests/test_spirits.py tests/test_phase1_persistence.py tests/test_persistence_boundary.py tests/test_typed_effects.py tests/test_wt_rules.py --tb=short`
  — **365 passed in 124.65s**.
- `.venv/bin/python -m pytest -q tests/test_i18n_contract.py tests/test_phase6_architecture.py tests/test_keyboards.py tests/test_admin_help.py tests/test_player_adapters.py --tb=short`
  — **39 passed in 6.56s**; i18n, callback/command inventory and architecture.
- `.venv/bin/python -m pytest -q --tb=short`
  — **1425 passed in 226.91s**, unfiltered, no exclusions.
- `.venv/bin/python scripts/run_game_simulation.py --json` — **PASS** twice;
  both canonical final states/digests equal. The source SHA matches the unchanged
  fixture. **25 countries / 50 players / 3 load moves**, **4 / 5 / 7 modern moves**,
  **3 countries / 5 WT/war moves**; total **15 moves**. **124 local saves,
  6 reloads, 60 routed updates, 5 purchases, 4 Deals, 2 trades, 7 signatures,
  425 facts, 27 Trigger occurrences, 7 Resolutions (6 resolved)**.
  Remote uploads/downloads **0/0**. Digest:
  `0bfc34479abf4b0f8235835e017132c6c6894973ccb36833ce8101a8d2b71451`.
- Standalone Python call to `sysadmin_self_test._run_self_test_worker()` — **PASS**,
  same counts/digest; EN/UK summary lengths **675/759**, below 4096.
- `.venv/bin/python scripts/phase3_benchmark.py` — **PASS**, full baseline with
  warmups/iterations, 5-country/10-player and 25-country/50-player scenarios;
  fake mirror only, no network. Representative median/p95 milliseconds below.
- `.venv/bin/python -m compileall -q bot scripts tests` — passed.
- Python `json.load` over `git ls-files '*.json'` — **9 files parsed**.
- `load_config(Path('config.json'))`, with dotenv disabled and dummy process-local
  credentials — passed, **18 bootstrap countries**. `config.json` is unchanged.
- EN/UK self-test placeholder sets — equal (**19 fields**); every coverage test
  reference exists. Final source/schema/branch/report checks and
  `git diff --check` — passed.

| Full benchmark operation (25 countries / 50 players) | Median ms | p95 ms |
| --- | ---: | ---: |
| Load / normalize | 25.670 | 27.793 |
| Local JSON save | 12.272 | 14.813 |
| Pure move resolution | 1428.505 | 1690.952 |
| Move service / commit | 1555.983 | 1736.107 |
| All effective modifiers | 82.566 | 119.002 |
| Scheduled Effects | 1032.725 | 1260.804 |
| Building purchase / commit | 34.731 | 65.490 |
| Deal / commit | 60.417 | 72.839 |
| Trade execution / commit | 26.639 | 29.396 |
| Large country render | 1.840 | 2.869 |

These are measurements from this environment, not performance limits. Simulator
reference timings: total **4266.41 ms**, load **25.89**, routing **1219.67**, Admin
**73.39**, purchase **127.93**, Deal **86.19**, trade **220.68**, reload **145.31**,
saves **934.74**, Trigger transactions **447.64**, Resolution responses **753.76**.
Timing groups overlap as described in the coverage document. No optimization pass
was undertaken. Fake benchmark mirror requests are distinct from the simulator's
zero remote operations.

## Stop boundary

The next bounded step is **independent review of this Step 1 candidate**.
The delivery gate is a committed/pushed `features-for-1910`, remote/local HEAD
equality and a clean worktree. The later maintainability/performance and UX work needs separate
acceptance and a new session.
