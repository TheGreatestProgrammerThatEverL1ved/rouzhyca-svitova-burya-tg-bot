# 1910 feature program — status

Branch: `features-for-1910`.
Starting checkpoint: `a8eb8336b8dd2f48af790cae6b118660c12c644d`.
Local/fetched/live remote HEAD were verified equal and the worktree clean before
implementation. Superseded preflight drafts were preserved in stash
`Preserve superseded Phase 9 preflight drafts before authoritative a8eb833 checkpoint`.
Live remote was rechecked at the same checkpoint before committing.

Phases 1–8 and the independently accepted Greece lifecycle, fixed caps, one-time
fail-closed bootstrap and cap-exempt Deal prerequisites remain accepted.

**Phase 9: PASS-ready for independent review — 18/18 production countries imported**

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
`Сербський націоналізм` / `Порохова бочка` remain Phase 10 exclusions. Belgium
12/13 are empty; Hungary 9 and future Finland outcomes remain undefined. The
only country caps are AH steel 200, Belgium steel 100, Poland steel 85 and Hungary
factories 2. No conditional caps, synthetic political state, production-data
reset or live external service access is introduced.

## Validation evidence

All commands below were actually run against the final implementation:
- `.venv/bin/python -m pytest -q tests/test_production_1910.py tests/test_campaign_bootstrap.py tests/test_admin_globals.py tests/test_typed_effects.py tests/test_phase2_admin_authoring.py tests/test_phase8_acceptance.py --tb=short`
  — **284 passed in 53.56s**. The Help text then received a length-only correction;
  its focused checks and the subsequent unfiltered suite pass.
- Explicit D + E + T + P + O + U + S gate command (33 suites listed in PLAN)
  — **317 passed in 5.61s**.
- Decision/Spirit/Trigger/Deal/cap suites (21 files)
  — **585 passed in 8.19s**.
- `.venv/bin/python -m pytest -q --tb=short`
  — **1398 passed in 68.97s**, no exclusions.
- `.venv/bin/python scripts/run_game_simulation.py --json`
  — **PASS**, 25 countries / 50 players / 3 moves, zero remote downloads/uploads;
  final state SHA-256
  `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`.
- `.venv/bin/python -m compileall -q bot scripts tests` — passed.
- Python `json.load` over `git ls-files '*.json'` — **9 files parsed**.
- Checkpoint configuration comparison — all global defaults preserved.
- i18n, callback/command, architecture, hermetic fixtures and rendering contracts
  pass in the unfiltered suite. `git diff --check` — passed.

## Stop boundary

Two coherent commits separate shared runtime fixes from the production import.
The next bounded task is independent Phase 9 review after remote/local HEAD and
clean-worktree verification. Phase 9 is **not independently accepted** by this
implementation report. No Phase 10, separate final-validation phase, cleanup, PR,
merge or deployment has begun. Stop here pending that review.
