# Goal A — Alpha stabilization

Implementation baseline complete — Alpha testing in progress.
Accepted starting checkpoint: `eafdabad596983b927193de9608eaa758508bacb`.
Live origin, local HEAD and clean worktree verified before changes on 2026-10-06.
No later starting commits exist. This is not a production-readiness claim.

## Scope and constraints

Fix the supplied runtime/UX alpha findings on `features-for-1910`. Preserve
campaign balances, Decision/Spirit definitions, diplomacy and battle rules,
except the generic nonnegative infrastructure invariant and the four strict-cost
annotations required by independent review. Goals B (rule sync),
C (documentation cleanup), D (final production database), Last Russia/Serbia,
PRs, merging and deployment remain excluded. Tests use isolated local files and
fake services; never read/write the user's Normal database or live R2.

## Work and acceptance evidence

1. Infrastructure and Next Move: shared losses clamp factories,
   military_factories and shipyards to zero; recovery repairs legacy negatives;
   explicit costs remain atomic and fully payable. Domain and routed
   `admin:next_move:<expected_move>` regressions prove one save/increment,
   rollback, subsequent mechanics and notification preparation.
2. Isolated Test Mode: one active-database boundary for all handlers/services,
   coherent RuntimeConfig/i18n switching, stale session/callback invalidation,
   SysAdmin-only confirmed switch/reset, persistent local Testing state and
   pristine accepted-campaign reset with backup/access retention. Normal local
   bytes and remote key remain isolated. Restart behavior explicitly tested.
3. Player trades: visible allowed/blocked country labels and persistent EN/UK
   feedback across origin/target selection, creation, pending reopening,
   signing and execution; retain pending signatures/expiry semantics.
4. Scheduled Effects: inline examples for local/global/foreign/war/none/tree
   conditions and delta/negative/set/typed effects; every exact EN/UK example
   parses. Keep deeper Help available.
5. Trigger navigation: plain button labels, discoverable existing CRUD/source/
   occurrences/initialization/Help. EN/UK handler tests exercise full effects
   authoring and resolution authoring, editing/toggle/deletion and Back.
6. Grouped Admin: all existing actions remain reachable in five groups;
   Next Move remains at root; old direct routes remain compatible. Test EN/UK,
   Back, authorization and callback byte limits.
7. Ukrainian: fresh campaign/test defaults enabled/uk, individual EN supported,
   existing DB settings preserved. Route coverage includes all changed flows
   plus player Decisions, Spirits, pending/resolutions, Trigger interactions,
   Scheduled outcomes and applicable Conditional Modifier presentation.
8. Final proof: focused suites, whole-system Test Performance in isolated
   Normal and Testing contexts, deterministic simulation, full hermetic
   `pytest -q`, compileall, tracked JSON parsing/config loading, callback
   inventory/limits, import/architecture/cycles and `git diff --check`. Audit
   every original acceptance requirement before coherent commits/push;
   verify live remote/local equality and clean worktree, then stop for review.

## Current handoff

**Goal A — independently accepted at `50dd31bec29fdf785d1bad9ba988a33c147e9a74`.**
Starting checkpoint `620ebd3cd178efccaf9051e9fb1a87b54707fc73` verified against
clean local HEAD and live origin. The rest of Goal A is independently accepted.
This bounded refinement restores explicitly strict `clamp_at_zero: false`
affordability, annotates the four audited production costs, and proves actual
Decisions/branches plus generic atomicity. Required validation passes; no known
blocker remains. Goal B is now the active mission; see [CAMPAIGN_SYNC.md](CAMPAIGN_SYNC.md).
Goals C/D remain excluded during Goal B.

Original implementation commits: `fc5003f` (infrastructure/Next Move) and
`a791185` (Test Mode, bilingual UX and coverage). This does not declare production
readiness or replace a second manual alpha pass. Stop for independent review
after the refinement; do not begin Goal B automatically.

Infrastructure losses clamp in the shared resource/effect paths; load/import
repair covers regular and extra storage, including fractional legacy negatives.
The commit boundary rejects direct negative assignments. Decision/Scheduled/
Trigger/Resolution/WT/Admin losses remain transactional; insufficient Deal and
trade costs still reject in full. The routed Next Move regression verifies one
save/increment, subsequent mechanics, notification preparation, stale retries
and save-failure rollback. Typed negative infrastructure additions with an absent
flag or `clamp_at_zero: true` are losses and clamp. `clamp_at_zero: false` declares
a strict cost: affordability is checked before storage mutation, and insufficient
payment rejects the whole bundle, including sibling rewards/facts. Legacy local
and foreign infrastructure deltas keep loss semantics. Decision preflight uses
the shared effect path, so failed immediate costs cannot consume uses/history.
Failed resolution responses retain their pending request and apply no held or
sibling effects; the existing EN/UK resource-failure alert suffices. The accepted
immediate/deferred Decision architecture and alternative branch selection remain
unchanged. Diagnostics now distinguish absent/true loss flags from a false cost
flag while keeping their accepted fixture/projection unchanged.

## Production infrastructure audit

All 22 negative infrastructure operations in the accepted bootstrap were reviewed
against canonical [country text](../../game-rules/Svitova_Burya_Countries.md).
The 16 relevant Decision descriptions match the source exactly. Four operations
in three Decisions are strict costs; the other 18 are losses. Only the four
`clamp_at_zero: false` fields were added to `config.json`; numbers, descriptions,
conditions, rewards and other rules are byte/value-equivalent after removing
those annotations. Imported definition tests verify every operation at zero,
actual exchanges at insufficient/exact balances, revoked costs, and both Ottoman
options across reload. No additional explicit infrastructure payment was found.
Bootstrap continues to preserve already-installed definitions and immutable
pending-request snapshots. The annotations apply to fresh imports and Testing
reset; existing campaigns can use the existing Admin typed-effect/branch editor.
This refinement performs no live data migration.

| Definition | Negative infrastructure | Classification and source basis |
| --- | --- | --- |
| Germany 11 | France: −1 factory, −1 military factory | Loss: plunder of occupied French territories |
| Russia 7 | AH: −1 factory | Loss: consequences of occupation/repression |
| Russia 9 | −2 military factories | Loss: political reform consequences |
| Russia 10 | −3 factories, −1 military factory | Loss: land reform is an economic blow |
| Ottoman 1, both options | −1 factory OR −1 military factory | **Strict chosen payment**, confirmed by this refinement |
| Ottoman 2 | Chosen country: −1 shipyard | Loss: blockade consequences |
| Ottoman 12 | Russia: −2 shipyards | Loss: bombardment of strategic facilities |
| Bulgaria 3 | −1 military factory | Loss: recognition of defeat/demilitarization; no specified exchange |
| Bulgaria 8 | −2 factories | **Strict exchange**: “Обміняйте 2 фабрики на 2 заводи” |
| Romania 2 | AH: −1 factory, −1 military factory | Loss: consequences of funding foreign unrest |
| Serbia 2 | −1 military factory | Loss: army suffers from civilian reforms; no specified exchange |
| Serbia 3 | AH: −1 factory | Loss: consequences of funding foreign groups |
| Belgium 8 | −2 factories | Loss: conscription/preparation penalty, retained per refinement scope |
| Hungary 7 | AH: −2 factories | Loss: independence consequences; Hungary's own factory prerequisite stays |
| Italy 3 | Chosen country: −2 factories | Loss: explicitly destroy foreign factories |
| Insurgents 8 | −2 factories | **Strict exchange**: “Обміняйте 2 фабрики на 40 солдат” |
| Ottoman shackles terminal Trigger | −2 factories, −2 military factories | Mandatory loss; existing `clamp_at_zero: true` retained |

## Test Mode operation and ownership

`RuntimeDatabaseManager` owns Normal, lazily loaded Testing and the active DB.
All registered Telegram handlers and trade timers serialize against switching,
including awaited notifications. Services are constructed per request;
RuntimeConfig's retained reference and shared i18n refresh with active ownership.
Audit events from Testing include `database_mode: testing`. Test Performance
continues using its isolated simulation and reacquires the current mode/language
for the result screen if a switch occurs while its worker runs.

The SysAdmin root shows ON/OFF. Switch and reset require actor/session/generation
bound confirmation; reset is offered only in Testing. Storage sits beside the
Normal JSON: `testing_database.json`, reusable `testing_baseline.json` and
timestamped `testing_backups/`. Testing has no remote mirror or remote worker;
its explicit distinct key cannot reach the Normal R2 object. Existing Normal
uploads may drain their own queued snapshots; Testing never supplies them data.

Reset backs up Testing and rebuilds the captured campaign bootstrap (Goal A:
18 countries, 202 Decisions, 38 Spirits, 14 Triggers; Goal B adds the fifteenth
Trigger without changing the reset mechanism), replaces only Testing, retains SysAdmin
access and stays ON. It discards Testing player assignments/progress/preferences,
restoring campaign defaults, as its confirmation explains. Export reuses the
existing active-DB export. Normal bytes, settings, overrides and preferences are
independent. Testing edits persist across restarts on the same local filesystem;
replacement/ephemeral host disks require an exported copy to retain local state.

Every restart intentionally selects Normal, so a stale testing toggle cannot
select a test campaign in production. Switching/reset clears every user session
and derived cache. Old message callbacks/inputs reopen menus or fail safely,
using Telegram creation/edit timestamps against restart/switch time. Telegram's
second-resolution timestamps conservatively expire messages from the switching
second too; reopen the menu or `/start`. Trade jobs carry a database generation;
old timers are cancelled and active pending trades are rescheduled, protecting
colliding IDs and retained trades when returning to Normal.

Fresh current campaign and Testing defaults are i18n enabled / `uk`; existing
persisted settings and individual English selection retain their prior ownership
semantics. Only the audited strict-cost flags refine campaign effects; no
balance/number/description changed. Player country,
Spirits, conditional prices, Scheduled outcomes, Decision branches and
Trigger-generated pending choices/responses have actual EN/UK route coverage.

## Validation evidence (2026-10-06)

- `.venv/bin/python -m pytest -q`: **1567 passed**, 131.06 seconds. Includes
  trade, Trigger, Scheduled/Conditional, resource/effect/move, DB/persistence,
  SysAdmin, navigation, i18n, player Decision/Spirit/resolution and architecture
  suites. Real Test Performance callbacks pass in EN/UK × Normal/Testing using
  temporary DBs with live R2 discovery forbidden.
- Focused shared-effect/resource/branch/resolution/Decision/Trigger/Scheduled/WT/
  Deal/modern diagnostics run: **438 passed**, 15.31 seconds. Final infrastructure
  suite, including legacy local/foreign losses: **62 passed**, 1.24 seconds.
  `.venv/bin/python -m pytest -q tests/test_production_1910.py -k 'infrastructure or exchange or ottoman' --tb=short`:
  **25 passed / 45 deselected**, 35.10 seconds. All 70 production tests pass in
  the final full run, including exact canonical text fidelity.
- Standalone `run_game_simulation(DEFAULT_GAME_SIMULATION_FIXTURE, temporary_dir)`
  ran twice: identical complete-state digests, stable/WT projections and operation
  counts. SHA-256 `0bfc34479abf4b0f8235835e017132c6c6894973ccb36833ce8101a8d2b71451`;
  25 countries / 50 players, 15 moves across all scenarios, 60 Telegram updates,
  27 Trigger occurrences, 7 created/6 resolved resolutions; zero remote transfers.
- `.venv/bin/python -m compileall -q bot scripts tests`: pass.
- All **9 tracked JSON files** parse. `load_config(Path('config.json'))` with
  disabled dotenv and dummy credentials passes. Structural comparison against
  `620ebd3:config.json` is identical after removing the four added strict-cost
  flags. A separate canonical-source check confirms the exact descriptions of
  all 16 Decisions containing negative infrastructure.
- Callback inventory/byte limits, retained direct actions, Telegram-independent
  domain/application and composition import/cycle checks pass in the full suite.
- `git diff --check`: pass; final source/test diff reviewed for bounded scope.

Tests used temporary files and fake services. No live Normal DB, Telegram, R2,
deployment, production DB generation, PR or merge was used.
