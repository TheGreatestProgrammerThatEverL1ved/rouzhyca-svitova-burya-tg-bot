# 1910 feature program — status

Branch: `features-for-1910`.
Current state: **Implementation baseline complete — Alpha testing in progress**,
through independently accepted `eafdabad596983b927193de9608eaa758508bacb`.
The active bounded mission is [Goal A — Alpha stabilization](ALPHA_STABILIZATION.md).
Campaign rule sync, documentation cleanup and final production database remain
Goals B, C and D; do not begin them during Goal A.

Goal A at `620ebd3` received independent review: HOLD for one infrastructure
cost-vs-loss blocker. The bounded refinement is now **PASS-ready for independent
review**. Default infrastructure reductions clamp; explicit typed
`clamp_at_zero: false` costs require full payment and reject atomically when
unaffordable. All 22 production negative infrastructure operations were audited;
only four cost flags were added (Bulgaria 8, Insurgents 8, both Ottoman 1 options).
The other Goal A work remains accepted. Persistent local Testing/reset, infrastructure/Next Move,
trade feedback, Scheduled guidance, Trigger discovery, grouped Admin navigation
and EN/UK routes are covered. Full hermetic validation: **1567 tests passed**;
the handoff records isolation, restart policy and deterministic diagnostics.
This remains alpha stabilization, not a production-readiness declaration.

Phase 9 is **independently accepted at
`d12e50944b18bcf2d732272b0dfefad7ed096385`**, with 18/18 production countries
imported. Phases 1–8 and the accepted gameplay prerequisites remain accepted.

## Release Preparation — Step 1

**Independently accepted at `dc463dea176e370ad5b49f5cec7454bf6f89a314`.**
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
  and still deactivate. Goal A default infrastructure losses clamp at zero;
  explicit `clamp_at_zero: false` declares strict costs. Other negative
  `add_resource` effects may opt into `clamp_at_zero: true`. Ordinary costs
  keep rejecting insufficient balances.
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

## Release Preparation — Step 2

**Implementation and validation: PASS-ready for independent review.**
Starting checkpoint: `dc463dea176e370ad5b49f5cec7454bf6f89a314`, independently
accepted as Step 1 PASS. Live origin matched it; clean local HEAD was
fast-forwarded to it. No unreviewed later starting commits existed.

[RELEASE_PREP_STEP2.md](RELEASE_PREP_STEP2.md) records the bounded mission,
production-area review and material deferred costs.
[UX_OPTIMIZATION_PLAN.md](UX_OPTIMIZATION_PLAN.md) maps all important player,
Admin and SysAdmin flows and prioritizes future batches, with callback/state/
persistence implications. **The broad UX plan is not implemented.**

### Implemented refinements

- Effect bundles copy only effect-owned mutable collections and touched country
  records; WT increases still isolate every country. Historical ledgers and
  definitions remain read-only. Atomic failure/rollback and country-reference
  publication are preserved.
- Scheduled Effects copy only pre-effect countries/globals/Spirits for conditions,
  preserving same-snapshot eligibility across targets and ordered definitions.
- Move production/cap modifier projections and effect cap projections use the
  read-only resolver directly, avoiding redundant full campaign copies.
- Pure condition spelling normalization has a bounded 512-entry cache. No live
  value, eligibility, target lookup or modifier result is cached; there is no
  campaign invalidation problem. Mutation/alias-order regression test passes.
- Existing Decision Edit opens an optional-field overview. Name, Description,
  lifetime uses (0 unlimited), enabled state, Changes/conditions, branch options,
  approvals and targets/delayed bindings reuse one atomic draft and existing
  sub-editors. Save is explicit; nested Back returns naturally; overview Back
  and edit Cancel discard to the same list. Creation keeps its wizard. Stable
  identity/history, stale revision/deletion checks and save-failure rollback are
  retained. EN/UK prompts and Help describe the interaction.
- A focused overview/navigation module and one shared save helper remove the
  creation/edit responsibility overlap without splitting unrelated war or
  country workflows. No persistence/schema/dependency/framework changes.

### Measurements

Full `scripts/phase3_benchmark.py` before/after, same unchanged scenarios,
warmups and iterations: 5 countries/10 players and 25/50; representative 100
modifiers, 15 schedules, 12 trades, 8 wars, 99,661 JSON bytes. CPython 3.12.3,
Linux x86_64. Milliseconds below are representative median/p95, not limits.
Small load/save/render differences include normal machine noise; the material
wins are effect/move work and repeated spelling normalization.

| Operation (25 countries / 50 players) | Before median | After median | Before p95 | After p95 |
| --- | ---: | ---: | ---: | ---: |
| Load / normalize | 11.008 | 9.467 | 13.782 | 9.913 |
| Local JSON save | 5.603 | 5.071 | 7.111 | 5.148 |
| Pure move | 896.169 | 105.763 | 937.666 | 107.301 |
| Committed move | 945.488 | 133.039 | 976.248 | 146.860 |
| All effective modifiers | 56.900 | 30.219 | 59.204 | 30.522 |
| Scheduled Effects | 667.024 | 32.612 | 684.807 | 34.141 |
| All-country caps | 0.549 | 0.514 | 0.709 | 0.523 |
| All-country resource adjustment | 70.531 | 42.127 | 93.659 | 56.680 |
| Trade | 12.723 | 10.636 | 14.158 | 10.699 |
| Building purchase | 16.684 | 14.265 | 35.843 | 29.198 |
| Deal | 16.685 | 14.065 | 18.541 | 15.593 |
| Country render | 0.398 | 0.385 | 0.541 | 0.538 |

Pure-move peak allocations: 2,111,520 → 1,023,535 bytes; Scheduled Effects:
1,393,771 → 844,299 bytes. Each measured mutation still has **one local save**
and one fake-mirror upload; the real simulator remains remote **0/0**.

Same five-call cProfile targets: Scheduled Effects **16.086 → 0.769 s**;
pure moves **20.494 → 1.998 s**; modifiers **0.978 → 0.518 s**. Baseline effect
application spent 14.730 s in Scheduled Effects, dominated by whole-state copies.
Full-core profile **8.170 → 6.787 s**, with overlapping snapshot/commit/save
costs; details and deliberately retained work are in RELEASE_PREP_STEP2.

Additional unchanged benchmark tools, default sizes/repeats, baseline executed
from an isolated archive of the accepted checkpoint:

| Probe | Before median ms | After median ms |
| --- | ---: | ---: |
| Trigger source move, 100 / 500 occurrences | 52.06 / 281.76 | 30.90 / 164.96 |
| Counter commit, 100 / 500 facts and trades | 7.77 / 31.96 | 6.88 / 29.36 |
| Fact scan, 1,000 / 5,000 facts | 13.09 / 65.14 | 11.75 / 60.79 |
| Fact commit, 1,000 / 5,000 facts | 34.06 / 168.68 | 32.10 / 161.88 |

Fact scan/serialization were not rewritten; modest differences are not claimed
as algorithmic improvements. History/counters retain identical payload sizes
and assertions. Simulation total **2059.46 → 1488.08 / 1487.44 ms**, Trigger
transactions **229.28 → 176.46 / 178.18**, Resolution responses
**294.08 → 209.47 / 208.19**; timer groups overlap.

### Validation actually run

All commands use `.venv/bin/python`, isolated local fixtures and no live services.

- Pre-change focused hot paths: campaign effects/modifiers, application services,
  Trigger dispatch/counters and Resolutions — **166 passed in 2.01s**.
- Editor/authoring/branch/approval/target, authorization, Help, i18n, keyboards,
  architecture, war and assignment contracts — **191 passed in 5.44s**;
  final added target-preservation coverage also passes in the full suite.
- Shared runtime/Trigger/Spirit/Resolution/cap/database/persistence/remote-worker
  focused suites — **352 passed in 3.35s**.
- Condition/modifier/structured/authoring suites — **98 passed in 0.77s**.
- `-m pytest -q --tb=short` — **1449 passed in 72.80s**, unfiltered, no exclusions.
  Initial full-suite regressions (unintended war-route replacement and removed
  Help contract text) were corrected; valid tests were retained.
- `scripts/run_game_simulation.py --json` — PASS before and twice after;
  **all complete canonical projections**, fixture hash, final digest and counts
  are exactly equal. Digest:
  `0bfc34479abf4b0f8235835e017132c6c6894973ccb36833ce8101a8d2b71451`.
  **15 moves, 124 saves, 6 reloads, 60 routed updates, 425 facts, 27 Trigger
  occurrences, 7 Resolutions / 6 resolved**, remote operations **0/0**.
- Standalone `_run_self_test_worker()` — PASS, same counts/digest; EN/UK summary
  **672/756 characters**. Worker timeout/isolation/authorization contracts pass
  in the full suite. Whole-system code/fixture/coverage/assertions unchanged.
- Full `scripts/phase3_benchmark.py`, all three `--profile` targets, full-core
  cProfile, and source/counter/event-fact benchmark tools run before/after.
  Scenarios, warmups/iterations, save counts and payload sizes match.
- Checkpoint-vs-final direct comparison of complete move states/results and
  Scheduled states/results in both benchmark scenarios — **equal**, with
  deterministic use IDs in that isolated comparison process. No runtime UUID
  patching or diagnostic assertion reduction. Comparison SHA-256:
  `9ab56b1ec7a544783b42f4e3223242af22191a04f6d4f13bbf09f693e6b70e55`.
- `-m compileall -q bot scripts tests` — passed. All **9 tracked JSON** parse;
  config loads with dotenv disabled and dummy process-local credentials,
  **18 bootstrap countries**, bytes unchanged.
- Imports/cycles, domain/application Telegram independence, main composition,
  callbacks/commands, EN/UK placeholders and keyboard/Help limits — pass in the
  architecture/i18n/Help suites and full suite. Inventory is **386 callback
  expressions**; only the intended overview factory and contextual Back
  expressions alter its fingerprint. Top-level commands unchanged.
- Final diff reviewed for scope, mutable ownership and draft lifecycle;
  `git diff --check` — passed.

### Deferred findings and stop boundary

Snapshots and durable pretty JSON still scale with history; do not remove them
without a narrower read/batching design. Local commits still run synchronously
in Telegram handlers; worker migration needs separate ordering tests. Large
country/economy handlers contain mixed input/formula/presentation concerns;
characterize distinct grammars before extracting. Existing compatibility/cache
fallbacks remain operational and are not removed merely for aesthetics.

UX priorities include accidental Decision deletion/move advance, long custom
screens, root/country navigation and syntax authoring. They are recommendations
for the user's hands-on test, not implemented features. Russia/Serbia's three
manual mechanics remain deferred until **Step: Last**. No game-rule change,
final reconciliation/checklist, history squash, PR, merge or deployment.

Delivery gate: three coherent commits (runtime, Decision UX, audit/report), push
`features-for-1910`, live remote/local equality and clean worktree. Then **STOP
for independent Step 2 review**; implementation evidence is not independent
acceptance. After acceptance the user tests the bot before further UX work.
