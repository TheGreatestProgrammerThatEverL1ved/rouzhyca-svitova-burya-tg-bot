# 1910 feature program — implementation roadmap

## Goal

Implement the corrected 1910 country system as a maintainable extension of the current generic bot engine, without reintroducing country-specific hard-coding or weakening the existing tested architecture.

Canonical implementation contract:
- `docs/game-rules/Countries_to_implement.md`

Canonical game text:
- `docs/game-rules/Svitova_Burya_Countries.md`
- `docs/game-rules/GAME_RULES_UK.md`
- `docs/game-rules/GAME_RULES_EN.md`

Manual/human boundary:
- `docs/tasks/country-mechanics-audit/MANUAL_MECHANICS.md`

Low-priority work:
- `docs/tasks/country-mechanics-audit/TODO_LOW_PRIORITY.md`

If those sources expose a genuine gameplay/UX ambiguity, stop and ask the user before implementing it.

---

# Program rules

## One branch for the whole program

All work remains on:

`features-for-1910`

Do not create a feature branch per phase unless the user explicitly changes this rule.

Phases are **review/acceptance boundaries**, not Git branches or separate PRs.

## Commit hygiene

Each bounded major step should normally produce:
- one coherent implementation/test commit;
- optionally one compact docs/handoff commit when materially useful.

Do not commit per file, tool call, test run, or STATUS edit.

If agent tooling creates noisy temporary commits:
- tell the user immediately;
- continue only if the work is safe;
- clean/squash/reconstruct before any PR;
- prove the cleaned tree is identical.

No PR to `main` until the whole 1910 program and final validation are accepted unless the user explicitly asks for an interim PR.

## Phase gate

For every major implementation step (and at each phase acceptance):

1. reconstruct current state from repository docs/code;
2. establish the relevant test baseline;
3. implement **only that named major step**;
4. add/update in-bot help for new non-obvious Admin/player functionality;
5. run focused tests;
6. run the full hermetic suite;
7. inspect the final diff;
8. update `docs/tasks/1910-features/STATUS.md` concisely;
9. stop for independent review.

Do **not** begin the next major step or phase in the same autonomous run unless the user explicitly asks. Internal steps stop at their own acceptance boundary; phase completion additionally requires the phase-wide independent review.

## Architecture

Preserve:
- domain/application/telegram/storage separation;
- `bot.main` as composition/routing only;
- human-editable JSON persistence;
- hermetic tests;
- EN/UK i18n topology;
- no country-specific production-code branches where generic data can express the mechanic.

Do not add a dependency unless repository evidence shows it is necessary.

---

# Step 0 — Detailed planning checkpoint

This document plans implementation; it does not authorize starting a later step in the same run. Step 0 changes documentation only. The analysis baseline is `16a4ccb233457489578fa0c55c8cf61e04e41c2a`, following the specification checkpoint `c75170d088edd252de0d65c9c3f77236a3d24683`.

Read alongside the canonical sources above:

- `docs/tasks/country-mechanics-audit/WORKFLOW.md`;
- `docs/tasks/country-mechanics-audit/RECONCILIATION.md` (supersedes initial classification);
- `docs/agents/PLANNING.md` and `docs/agents/HANDOFF.md`.

The later roadmap's v2-before-import ordering takes precedence over the older WORKFLOW listing import before v2. No Phase 1–8 product boundary moves in this plan. Fixed Deals extensions belong in Phase 6 because the specification requires them and current Deals cannot express resource-for-resource exchanges. This is an accounting prerequisite, not an import-time feature surprise.

## Evidence that shapes the implementation

Paths below are relative to the repository root. Symbols identify the inspected contracts more durably than line numbers. New module names in subsequent steps are suggested responsibility boundaries, not instructions to create boilerplate.

| Area | Current repository evidence | Consequence for the plan |
| --- | --- | --- |
| Ownership | `bot/database.py`: `assign_player` replaces one country; `register_player` scans reverse rosters and takes the first match; `delete_country`, `unassign_player`, `initialise_from_config` also write singular ownership. `bot/config.py:PlayerSeed`, `bot/models.py:Player`, `bot/utils.py:player_country` encode the same assumption. | Switch authority and all ownership writers together. Keep a derived single-country compatibility view only while old readers remain. Enable additive Admin assignment after player and trade callers are ready. |
| Ownership consumers | `bot/telegram/registration.py:start`, `country.py`, `decisions.py`, `trades.py`, `admin_countries.py`, `admin_entities.py`, and `sysadmin_roles.py` read singular ownership. `common.py` derives broadcast recipients from player records. | Include registration, roster displays, text-input continuations, permissions, notifications, and old buttons; replacing one helper is insufficient. |
| Atomic persistence | `Database.commit` copies state under an `RLock`, rolls back on mutator/save errors; `batch_update` groups writes. `JsonStore.save` serializes, fsyncs, and replaces locally before queuing the R2 mirror. | Domain transition and its durable receipt must share one commit. No Telegram awaits inside it; the existing lock protects one process/database instance, not distributed writers. **Commit does not run `DatabaseNormalizer`**; new write APIs must validate, and load/replace must normalize compatibly. |
| Schema | `bot/database_schema.py` rebuilds decision and war records using explicit fields, stringifies decision conditions, normalizes history lists into counts. No general schema-version migration framework exists. | New fields need explicit normalizer coverage immediately, or reload will erase/stringify them. Use additive collection/version markers where needed, not a wholesale database rewrite. Preserve unrelated extension fields covered by fixtures. |
| Decisions/history | `DecisionWarService.select_decision` stores one replaceable selection per country/move. `domain/moves.py:resolve_move` consumes successful selections and increments `control_decision_history[country][number]`. History has counts only, no use move/occurrence identity. | Do not consume on button selection. Add dated consumption evidence before history/time predicates or trigger linkage. Deferred source consumption occurs when closing move N, with prompts available in N+1. |
| Conditions/effects | `domain/state_changes.py` supports an AND list of simple comparisons, local `at war [with X]`, local/foreign/global operands, deltas, and negative-resource projection. Foreign failures may be deferred until move resolution. `domain/expressions.py` is a separate restricted numeric AST utility. | Extend the actual decision evaluator, not the arithmetic parser. Preserve legacy selection-versus-execution behavior, including missing-target handling. New structured definitions need a validated tree and one transactional executor. |
| Existing scheduling/modifiers | `domain/campaign_effects.py` implements absolute `start_move/end_move/every_moves`, per-effect evaluation snapshots and per-target skips. `campaign_modifiers.py` multiplies matching supported modifiers without changing stored base modifiers. | Neither is already Trigger v1. Preserve their public semantics. Reuse conditions, effects, and effective-modifier calculation; do not introduce a second modifier truth or run a mechanic through both scheduling paths. |
| Move order | `resolve_move` captures production modifiers, then for each country produces and applies its selected decision; then runs Scheduled Campaign Effects, captures cap modifiers, clamps, clears choices, increments move. `MoveService.progress` currently computes outside the commit lock. | Preserve this legacy order, including country-iteration dependence, unless separately approved. Move calculation and expected-move validation must become atomic before durable follow-ups. Opening N+1 work must not shift legacy scheduled effects from their closing-N slot. |
| Trades | `TradeService.create` snapshots controller signature maps; toggle changes one side. `execute` accepts a detached Trade without a durable-existence/full-signature replay guard. Telegram notification code writes detached records after awaits. | Dual-side signing requires application-level authorization and atomic completion; delayed notification writes must not resurrect/overwrite trades. Current trade snapshots are evidence, not an answer to future approval membership policy. |
| Trade history | `TradeService.execute` queues standard broadcasts; `telegram/trades.py:broadcast_standard_trades` later archives them to `trade_history`. Silent/peace successes are not comprehensively recorded there. | Broadcast/archive data is not an authoritative completed-trade counter. Record completions at execution before Phase 8 subscribes to them. |
| Economy | `CountryService.purchase_building/purchase_deal`, `domain/economy.py`, `resource_filters.py`, `models.Country.all_resources`, and `presentation.py` share resource/cost concerns. Deals currently buy one resource with money. Admin resource/global handlers still mutate dictionaries. | Introduce disjoint exempt pools and explicit fixed exchange bundles; centralize touched mutation boundaries before event capture. No arithmetic/exchange language or construction-limit feature is needed. |
| Wars | `DecisionWarService`, compatibility `Database.start_war/end_war`, and peace-trade execution change wars. Records keyed by country pair contain timestamps and decision markers; restarting a pair overwrites its prior war. | Add a distinct war occurrence identity and move dates across every start/end path. Timestamps cannot reconstruct legacy active-move duration. |
| Telegram/help/i18n | `admin_common.py` provides namespace token maps; `admin_help.py` renders contextual Help with Back. Maps and drafts are in `context.user_data`; tokens can be reused on a later screen. `main.py` composes sequential PTB updates; `auth.py` unions configured/persisted roles. | Bind player tokens to flow/screen identity and reauthorize each action. Persist accepted resolutions independently of user_data. Reuse Help navigation, role policy, and EN/UK contracts, not privileged token state for player workflows. |
| Tests | `tests/conftest.py` removes R2 environment and disables dotenv loading; service/domain fixtures use plain records and `tmp_path`; Telegram tests use `SimpleNamespace`/`AsyncMock`. Architecture tests freeze 271 callback expressions and command inventories; i18n tests inventory dynamic keys. | Keep tests hermetic. Add behavior tests before intentionally updating inventory fingerprints; never merely replace a digest to get green. Extend existing fixtures instead of building another harness. |

Resource vocabulary is a compatibility constraint: source finances → stored `money`, soldiers → `divisions`, iron → `steel`; `ships` and `military_factories` already match. Do not rename persisted keys to dossier wording. Use labels/explicit supported aliases at authoring boundaries. Country dictionary names remain identity for this program; introducing UUIDs for every existing country is unnecessary.

## Test gates and how to use each major step

Each step below names its prerequisites, scope, before-work characterization, focused/failure checks, migration/reload checks, permission/concurrency checks, broader gate, and done-when evidence. These apply to that step even when run alone. An internal foundation step may deliberately have no new player entry point; the next UX step must complete before the phase is accepted.

Gate groups reference existing suites; add focused tests for new behavior in the same layers:

- **P — persistence:** `tests/test_database.py`, `test_phase1_persistence.py`, `test_persistence_boundary.py`, `test_remote_mirroring.py`; protects load/replace/seeding, extension fields, memory/disk rollback and complete immutable mirror snapshots. New fixtures use `Database(..., remote_mirror=None)` unless testing a fake mirror.
- **O — ownership/workflows:** `test_registration.py`, `test_utils.py`, `test_player_adapters.py`, `test_main_roles_rules.py`, `test_admin_authorization_boundaries.py`; protects registration, actor identity, country context and role boundaries.
- **D — decisions/rules:** `test_domain_rules.py`, `test_application_services.py`, `test_phase1_gameplay.py`, `test_campaign_effects.py`, `test_campaign_modifiers.py`; protects selection/execution distinction, cross-country effects, move ordering and existing campaign semantics.
- **T — trades:** `test_trade_creation.py`, `test_trade_notifications.py`, `test_trade_logging.py`, `test_tradable_resources.py`, plus application/domain trade tests; protects transfer conservation, all-controller signatures, type-specific recipients, timeout and peace effects.
- **E — economy:** `test_resource_caps.py`, `test_resource_filters.py`, `test_resource_formatting.py`, `test_admin_resource_adjust.py`, `test_admin_globals.py`, `test_admin_modifiers.py`, plus application/campaign-modifier tests; protects displayed versus charged cost, caps, extras and Admin bulk changes.
- **U — UI contracts:** `test_admin_help.py`, `test_admin_tokens.py`, `test_admin_i18n_default_language.py`, `test_i18n.py`, `test_i18n_contract.py`, `test_keyboards.py`, `test_phase6_architecture.py`; protects reachable Help, retained drafts, byte-bounded/routed callbacks, escaped text, EN/UK topology and layer separation.
- **S — system:** `test_game_simulation.py`, `test_sysadmin_self_test.py` and `.venv/bin/python scripts/run_game_simulation.py --json`; protects composed routing, persistence, accounting order and zero remote/active-database access. Add 1910 scenarios without discarding the legacy scenario.

Run focused tests during a step; its listed broader groups before review; and `.venv/bin/python -m pytest -q` before declaring **any major implementation step** complete. Full-suite failures matter because shared normalizers, resource helpers, callbacks and move composition cross the focused boundaries. At each phase end run S as well. Re-run `scripts/phase3_benchmark.py` when occurrence/event growth or move/cap scanning changes, and at final validation; timing is diagnostic, deterministic correctness and bounded work are the gate.

Step 0 verified `.venv/bin/python -m pytest -q`: **329 passed in 4.59s**. Standalone S: **PASS**, 25 countries/50 players/3 moves, 19 saves, 14 synthetic Telegram updates, zero remote downloads/uploads; final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`. The passing suite also verifies imports, callback/command inventory, and fixture preservation. Step 0 also passed `.venv/bin/python -m compileall -q bot scripts`. Before 1.1 re-establish these checks; baseline numbers are evidence, not immutable targets after authorized changes.

## Questions that must be settled before dependent implementation

Planning can finish with explicit questions. These are not permission gates for Step 0 or unrelated steps. At the stated step, inspect any newer source clarification and ask the user if still unresolved; do not encode a guessed answer. Record the answer here before the dependent implementation.

| ID / first affected step | Product decision and evidence |
| --- | --- |
| Q1 / 3.1 — resolved | **Single-responder, live-ownership semantics:** a Control Decision branch is chosen by one authorized controller, and a Country Approval is resolved by one authorized controller of the target country. Eligibility is checked against **current ownership at response time**, not a historical snapshot. If the relevant country currently has zero controllers, **one SysAdmin may respond as the fallback**; this fallback exists only while the live controller set is empty. Do not collect signatures, votes, unanimity, or confirmations from every controller. Do not migrate/rewrite pending requests when ownership changes; re-evaluate authorization when a response is attempted. Trade-signature rules are separate and unchanged. |
| Q2 / 1.4 — resolved | `Брати по короні` Austria-dominant conflict handling is manual. Austria-Hungary and Hungary retain independent Control Decision slots. If their selections conflict, the human game operator manually reverts Hungary's Control Decision. No voting/priority logic, Austria-specific role, or coupled slots belong in production code. |
| Q3 / 6.1 — resolved | Persist disjoint `resources.divisions`/`resources.ships` regular pools and `cap_exempt.divisions`/`cap_exempt.ships` exempt pools; missing legacy exempt pools are zero. Ordinary positive deltas add to regular; ordinary losses consume regular first, then exempt, and cannot exceed the aggregate total. Exact `set_resource` for divisions/ships assigns the aggregate total while preserving as much exempt balance as fits: exempt becomes `min(current_exempt, total)`, regular becomes the remainder; zero clears both. Explicit typed/Admin exempt add/set operations target only divisions or ships. Regular caps and trades affect only regular pools. Total strength is derived and displayed; no aggregate is persisted. |
| Q4 / 7.1–7.2 — resolved | WT one-time consequences have durable receipts and never refire. Rules conditional on current WT, including the +50 infrastructure base cost at WT ≥ 50, switch off and on with WT. Existing campaigns do not infer historical receipts or replay one-time consequences from current WT/timestamps; Admins can deliberately fire an unfired configured threshold through the trigger/effect control machinery, creating the same receipt. Mandatory negative threshold effects clamp each resource at zero without aborting the remaining effects. `world_war` is independent and Admin-controlled. War start move counts as active move 1; missing, unusable or future `started_move` normalizes to current move and persists, without timestamp inference or Admin migration. At each new move, each real country in at least one active war at active move 4 or later loses a flat 7 happiness once, clamped at zero. |
| Q5 / 8.3 — resolved | Poland's +1 Elite Support per +10 happiness counts positive **requested** gains from legitimate gameplay facts accumulated within the current move, even when a cap reduces the applied happiness change. Each complete requested +10 yields one crossing (floor; multiple crossings per fact allowed). Zero and negative requests do not reduce or reset accumulated positive credit. An unfinished remainder is discarded when the source move changes; there is no cross-move carry. Thus same-move requested +5/+5 and +9/+1 each cross once; requested +20 crosses twice; same-move +15/−10/+5 and +20/−20 each cross twice; cross-move +5 then +5 and +9 alone do not cross. At happiness 95, a gameplay request for +10 capped at 100 records requested +10/applied +5 and grants +1 Elite Support. Recovery/import edits do not count. |
| Q6 / 8.2, 8.4 — resolved | Each eligible recurring Spirit tick creates a separate persisted Resolution with its own source tick identity, even while earlier choices remain pending; these requests do not consume Control Decision slots. Deactivation or successful early removal stops future ticks but leaves accepted pending requests valid and answerable from their immutable payload. A duration predicate measures each persisted war occurrence independently: its starting move is active move 1, ended wars stop qualifying, restarted wars start at age 1, and any currently active qualifying occurrence can satisfy the predicate. Britain's Imperial Influence bands are Crisis 0–39, Fragile Balance 40–89, and Golden Age 90–100: exact 40 is Fragile Balance and exact 90 is Golden Age. Golden Age grants +50 finances and +5 happiness each move; Crisis applies −75 finances and −5 happiness each move only below 30. No political/random consequences become automatic. |

Pending definition edits are handled technically by immutable accepted occurrence/request payloads and revisions; new edits affect future occurrences. Admins must see that distinction. Do not erase accepted work when deleting a referenced definition; disable/deny unsafe deletion or retain a tombstone with readable source metadata. This is lifecycle integrity, not an extra gameplay cancellation power.

---

# Phase 1 — Multi-country ownership and controller model

**Outcome:** one ownership authority, explicit acting-country context, and safe multi-country trade signatures. Order: **1.1 → 1.2 → 1.3 → 1.4**. Admin exposure comes last because otherwise old callbacks could operate on the wrong country. No deferred approval machinery, country-specific authority rules, or 1910 data import in this phase.

## 1.1 — Ownership persistence, migration, and compatibility boundary

**Prerequisite:** Step 0 baseline. Establish a focused ownership domain module for queries and transformations and an application boundary for assign-one, remove-one, remove-all, replace-all and delete-country cleanup. `player["countries"]` is canonical, containing unique exact country keys; `country["players"]` is a rebuilt compatibility index. No independently writable legacy `country` field. While old callers remain, expose a derived singular read for exactly one country; multiple countries require explicit context and must never silently select the first.

Change ownership writers together in `database.py`, `database_schema.py`, config seeding, `PlayerSeed`, `Player`, registration and the compatibility helper. Route existing direct singular readers through that query in this same step, including roster/role labels, so removing the stored field does not regress one-country views before 1.2–1.4. Existing replacement assignment calls retain explicit replace semantics until 1.4 changes the Admin UX. A name/language refresh must not replace ownership. Seeding fills missing initial data, not resurrects an explicitly unassigned country on every startup. Keep registered-but-unassigned players and languages/roles intact.

Migration rules: a present canonical list (including empty) wins over legacy fields/indexes; otherwise migrate valid singular ownership and reconcile reverse-only legacy edges. Inspect conflicting/missing-country/non-numeric-ID cases before replacing a file. Do not silently union conflicting edges into new privileges or discard them; report a recoverable migration conflict with original JSON preserved. Reverse-only pre-registration rosters need characterization: converting them into player records must not bypass the password gate or add broadcast recipients. If representing a reserved player needs explicit registration state, update registration checks/recipient queries in this same step, rather than keeping a second ownership table. No unconditional stub registration.

**Validation:** characterize current assignment replacement, roster-only registration, delete/trade/war cleanup and seed reruns first (P/O). Add 0/1/2+ round trips, canonical-empty precedence, duplicate/index repair, conflict preservation, add/remove idempotence, seed-after-unassignment, and failed write rollback. Race two assignments under the database lock; unauthorized application calls cannot assign ownership and read helpers do not mutate it. Reload twice and compare canonical lists/indexes. Broader gate: P + O + T + S; no new player UX beyond safe compatibility responses.

**Done when:** every ownership writer maintains one authority; no current one-country path regresses; multi-country persisted data cannot be misrouted by remaining legacy readers. Document any temporary singular adapter and its removal point (1.4).

## 1.2 — Explicit country context for player actions

**Prerequisite:** 1.1. Update `telegram/country.py`, `decisions.py`, `player_router.py`, `keyboards.py`, `utils.py` and country service calls. My Country: zero keeps unassigned behavior, one opens directly, multiple opens a paginated selector. Purchases, Deals, decision list/select/clear, Back and text quantity input retain the originating country.

Use a small player-flow context/token helper, bound to user and message/flow generation. Country names, lists and serialized drafts do not belong in callback payloads. Reopening another country's screen must not retarget an old purchase/decision button. Session-only selectors may expire after restart and reopen safely; every state-changing continuation revalidates live ownership inside its application transaction. Reuse current role resolution at the adapter boundary; pass actor identity/trusted authorization context into application calls, without importing Telegram there. Do not turn an optional actor parameter into a player-call bypass.

Keep one decision selection per country/move and existing replacement/clear behavior. Two controllers of a country share that slot; one controller of two countries can use both slots. Hungary’s manual same-move restriction is not an extra automatic cross-country limit.

**Validation:** characterize current selection/clear, purchase price recalculation and quantity flow. Test 0/1/many country navigation, two open screens, stale messages, country deletion/reassignment between prompt and commit, forged country/flow tokens, long Unicode names, and concurrent decisions for distinct countries. Reload ownership and resume through a new selector; losing a UI draft must never mutate game state. Confirm Help/Back and EN/UK labels. Broader gate: O + D + E + U + S.

**Done when:** all player country actions have explicit validated context and no fallback to the first owned country. Trade flows remain the bounded next step; this step does not expose new additive Admin assignment.

## 1.3 — Multi-country trade origin and atomic signatures

**Prerequisite:** 1.2. Update `application/trades.py`, `domain/trades.py`, `models.Trade`, `telegram/trades.py`, trade keyboards/presentation and record adapters. Multi-country senders choose origin before target; draft origin remains fixed through amount input and send. Permit two distinct countries controlled by the same user; forbid a country trading with itself. Current-trade views include all controlled sides without duplicate entries.

One sign action sets that actor's required signature on **both controlled sides**; all other required controllers remain necessary. A revoke action clears that actor's participating sides consistently, not a boolean inversion per side that can leave opposite values. Preserve the existing per-trade captured required signature maps for legacy trades; check current control before accepting an actor. Do not silently rewrite an existing trade’s electorate on assignment; expose stale membership/expiry rather than allow a removed controller to sign. Any desired refresh policy needs explicit evidence and must not decide Q1 by analogy.

Sign/execute must reload the current record under one transaction: validate actor, status, deadline, required signatures, countries and balances; transfer once and remove/mark completed atomically. Eliminate detached-record overwrite/resurrection by making notification metadata updates conditional on the current trade. Keep standard/silent/peace recipient and public-broadcast semantics, five-minute/configured expiry and peace-war effects. Persistent completion accounting is 6.3, not a broadcast-derived counter here.

**Validation:** characterize four-controller trade, revoke, expiry, notifications and peace behavior. Test dual-side signing with additional controllers, mixed prior signature values, reassignment while drafting/signing, last-signature races, replay after execution, expiry race and transport failure after commit. Pending legacy signature maps survive JSON/reload; one-country trades keep their behavior. Broader gate: T + O + P + U + S.

**Done when:** an actor controlling both countries signs once for both, resources move once, and stale notification work cannot recreate the trade. No `can_trade`, exempt pools, or approval workflow yet.

## 1.4 — Admin assignment UX and ownership completion audit

**Prerequisites:** 1.3; apply the resolved manual Q2 boundary. Route button and manual-ID assignment in `admin_countries.py` through the same ownership service. Offer add country, remove one, remove all and deliberate replacement as distinct actions; show all controlled countries in player selectors and `sysadmin_roles.py`. Preserve existing registration/role permissions and assignment notification recipients; include previous/new country sets in audit metadata.

Update contextual Help with a two-country example, per-country decision slots and trade-origin behavior. Remove temporary singular internal reads after a repository-wide reference search; retain only an explicitly tested legacy-input compatibility adapter if operationally needed. Country deletion/unassignment must remove only the requested edges, retain unrelated countries, and preserve existing related trade/war cleanup. Avoid a broad rewrite of `admin_countries.py`; extract just ownership workflow if necessary.

**Validation:** characterize both Admin entry routes and existing role displays; test add-versus-replace, removing one of several, final unassignment, absent player/country, stale list tokens and unauthorized Admin text continuations. Repeat assignment requests and simultaneous removal/purchase cannot bypass checks. Save/reload after each lifecycle operation; rerun seeded old fixtures and all one-country flows. Broader gate: O + P + T + U + S, including audited callback/inventory changes. Confirm the Q2 manual boundary without adding policy tests for unimplemented automation.

**Done when:** all Phase 1 requirements are reachable through the bot, the singular-ownership search has no unexplained business-rule readers/writers, and independent phase review passes. Stop before conditions/approvals work.

---

# Phase 2 — Generic conditions and effects

**Outcome:** dated decision facts, structured predicates and transactional typed effects usable by every later source. Order: **2.1 → 2.2 → 2.3 → 2.4**, after Phase 1 acceptance. Conditions and effect transactions are separate review units. Keep legacy conditions and delta definitions executable. Do not implement branch prompts, triggers, Spirits, or arbitrary expression evaluation.

## 2.1 — Decision consumption history and atomic move boundary

**Prerequisite:** Phase 1. Extend the history boundary in `domain/moves.py`, `application/decisions.py`, `application/moves.py` and `database_schema.py`. Migrate existing counts to an undated historical-count component and append immutable dated occurrences for newly consumed decisions. Total uses derive from the undated count plus new occurrences; do not also maintain an independently writable lifetime counter. Each new occurrence identifies country, decision number/stable definition identity, source move and unique use ID. Update all count consumers through one history query API; expose a derived legacy count view only where still needed by rendering/adapters.

Legacy history lists/counts retain their totals but have unknown use dates; never synthesize a use in the current move. Add a history query API for count, used/not-used, used-in-move and aggregate relevant uses; distinguish pending selection from consumed use. References survive definition edits/deletion: keep country+number semantics for legacy history, prevent silent number reuse from rebinding a referenced new definition, and retain source labels/revisions for occurrences.

Move progression must validate an expected current move and compute inside `Database.commit`, replacing the snapshot-then-overwrite pattern. Bind Admin Next Move buttons to the move they were rendered for; repeated callbacks from that screen return an already-advanced result. Legitimately advancing the next move needs its new context. Preserve existing production/decision/scheduled/cap order. This small prerequisite belongs here because dated history must not duplicate or lose concurrent writes; Phase 7 extends the same boundary rather than adding another lock.

**Validation:** characterize failed foreign/local conditions, replaceable selections, finite/unlimited uses and legacy move order. Test failed decisions do not consume, manual/no-effect decisions do consume, totals versus dated use, missing dates, number edits/deletion, simultaneous Next Move/decision/purchase and duplicate expected-move requests. Inject save failure and reload before retry; no duplicate count or stale-state overwrite. Broader gate: D + P + O + U + S. Update Admin wording only for stale-move response; no new scheduling UI.

**Done when:** later predicates/triggers can identify one committed source use without relying on logs, selected buttons, or timestamps.

## 2.2 — Structured predicates and evaluation context

**Prerequisite:** 2.1. Extend/factor the condition responsibility in `domain/state_changes.py`; keep compatibility entry points and update decision/campaign normalizers alongside it. Use validated tagged JSON nodes: `all`/`any` child lists, unary `not`, and whitelisted leaves for comparisons, war, move, and decision history. Comparisons use typed local/fixed-country/global operands. Include foreign `at war` and `at war with`, history count/current-move/used/not-used, and current/source-relative move operands. Move 1 starts 1910; each move is three months, so during 1910 means moves 1–4 and before 1911 means current move <5. No strings interpreted as Python or extensions to the unrelated numeric AST evaluator.

One immutable evaluation context carries acting country, evaluation move, optional source occurrence/move and declared runtime target/resource bindings. An absent binding is an evaluation error, never an implicit current country. Define structural limits (depth/node count), reject empty/invalid new boolean nodes, unknown tags and non-finite numeric values; legacy no-conditions still means eligible. Preserve legacy simple-string AND parsing and local-versus-foreign selection behavior. For new trees, selection must allow genuinely unresolved foreign leaves without making an OR with a true local branch fail; full execution requires a true tree. Invalid references remain invalid even beneath NOT.

**Validation:** characterize legacy comparisons, unsupported text, foreign failure deferral, global-only restrictions and missing references. Test nested AND/OR/NOT, invalid references under NOT, move 4/5, dated/count history, foreign wars, missing bindings and depth limits. Round-trip old/new trees without stringification or invented history dates; evaluation must not mutate input. Pure evaluation has no permissions/concurrency state; integration checks existing application authorization and snapshot behavior. Broader gate: D + P + S. Authoring/rendering/Help is completed in 2.4; do not expose an unsupported editor yet.

**Done when:** one evaluator supports legacy and structured predicates with explicit context and tested selection/execution semantics. Exact assignments remain 2.3; no branch workflow.

## 2.3 — Transactional typed effects and exact assignment

**Prerequisite:** 2.2. Extend/factor the effect responsibility in `domain/state_changes.py`, with application transaction entry points and normalizer support. Reuse 2.2’s context and `domain/resources.py` storage rules; avoid a second target resolver.

Normalize delta maps into internal operations; add explicit `set_resource` and `add_resource` plus global delta, with fixed/acting/bound targets. Stage the whole effect bundle on a working state, resolve all targets, validate integer/base/extra resource rules and projection, then apply atomically with before/after outcomes. Define order for a set and add on the same resource; reject ambiguous duplicate assignments at authoring. Exact zero is preserved (not dropped as an empty delta). New missing targets/invalid assignments fail the bundle. Preserve legacy missing-foreign-target skip behavior through the compatibility adapter rather than silently changing existing definitions. Move/cap timing stays unchanged; aggregate exempt-unit semantics wait for 6.1.

**Validation:** characterize legacy deltas, resource aliases/extras, negative projection and missing-foreign-target skip behavior. Test exact zero, set/add ordering, invalid assignments, sibling rollback, invalid global/resource values and missing bindings. Round-trip old/new bundles, then apply them through the real transaction; inject save failure and concurrent resource changes to prove current-state validation and no partial commit. Existing application authorization remains required; no handler bypass. Broader gate: D + P + E + S. No raw-JSON-only Admin feature is declared complete yet.

**Done when:** one executor supports explicit exact assignment and later runtime bindings without weakening legacy delta contracts; unit/application tests prove zero partial application. No resolution or trigger lifecycle.

## 2.4 — Admin authoring, normalization, and Help integration

**Prerequisite:** 2.3. Wire Control Decision and existing Scheduled Effect/Conditional Modifier authoring to the shared validators without stringifying structured trees. Update `database.py:upsert_control_decision`, schema normalizers, `admin_decisions.py`, `admin_campaign_effects.py`, `admin_campaign_modifiers.py`, decision rendering and common formatting. Keep global-only restrictions on existing global Scheduled Effects. Complex conditions use explicit structured input or a small tree editor; provide a supported in-bot path with validation feedback and readable summary, not a new free-form expression language.

Provide local/foreign exact-set controls next to delta controls. Legacy text `money:100` and one-condition-per-line remain supported; never interpret an old colon delta as assignment. Help must distinguish selection from consumption/history, AND/OR/NOT, foreign war, move/time, exact zero and missing targets; copyable examples must go through the actual parser. Include representative Serbia OR, UNR history OR happiness, and ultimatum exact-set examples using generic fixture countries. Migrate touched Admin resource application to the shared transactional effect boundary where needed; do not refactor unrelated Admin workflows.

**Validation:** characterize Help Back/draft retention and legacy create/edit save flows. Test parser→save→reload→render→execute for old and new examples, invalid-tree feedback without corrupting drafts, editing one field without erasing typed effects, global-only rejection, wrong-role/stale text submissions and concurrent definition edits via revisions. Check EN/UK placeholders, HTML escaping and callback bounds. Broader gate: D + P + E + U + S.

**Done when:** Admins can create and understand every Phase 2 primitive through the bot; reload and editors preserve its meaning; independent Phase 2 review passes. No deferred workflow yet.

---
# Phase 3 — Deferred resolutions, branches, approvals, and runtime selections

**Outcome:** one persistent resolution lifecycle used by Control Decisions now and Spirits/triggers later. Order: **3.1 → 3.2 → 3.3 → 3.4**, after Phase 2 acceptance. No Trigger scheduling, majority voting, new Main Commandant role, automatic manual-target selection, or country import.

## 3.1 — Persistent resolution aggregate and response service

**Prerequisites:** Phase 2; Q1 is resolved with single-responder live-ownership authorization and zero-controller SysAdmin fallback. Add focused domain resolution models and an application resolution service, with JSON normalization in `database_schema.py` and storage through `Database.commit`. A single record contains ID/revision, source kind/identity/country/use ID, source and available moves, immutable accepted definition/description, ordered stage/options, responder authorization scope, the single accepted response when present, target bindings, current stage, pending/resolved state and outcome/audit metadata. Fields may be absent until their stage needs them; do not build a general workflow graph/framework.

Separate a pending request from its terminal outcome. Default failure has no effects but is still a resolved request; it never becomes a `Rejected by SysAdmins` field on the source decision. Repeated commands carry the request/stage revision and actor ID. The response service checks availability, actor eligibility, current state and chosen option within the same commit that records the one response, applies terminal effects, and marks completion. One valid authorized response resolves the stage; do not model a vote set, quorum, unanimity, conflicting-vote reconciliation, or trade-style signatures. Concurrent competing responses must serialize so only one can win and effects execute once. Responder authorization is evaluated from current ownership at response time. If the relevant country has one or more current controllers, one of them may resolve the stage and SysAdmin has no ownership fallback. If it has zero controllers, one SysAdmin may respond as the fallback. Ownership changes do not rewrite the request; a stale former controller is denied, while a newly assigned controller becomes eligible immediately. Zero controllers must never count as implicit acceptance.

Accepted requests are durable; presentation state/message IDs are optional delivery metadata. Query pending/available requests from JSON after restart, without PTB persistence or timer jobs. Preserve source history if a country/definition disappears; an invalid target must not redirect effects. Define non-destructive Admin diagnostics for unresolved configuration; do not invent automatic expiry, refunds or forced overrides.

**Validation:** characterize Database rollback and role/controller queries first. State-machine tests cover creation, unavailable move, invalid stage/option/actor, one authorized response resolving the stage, duplicate responses, two competing finalizers, live ownership changes before response, denial of removed controllers, immediate eligibility of newly assigned controllers, zero-controller SysAdmin fallback, fallback removal once a controller exists again, and save failure. Round-trip every pending/terminal state, edited/deleted source references and retained history. No new player screen in this foundation step; service results must supply responder eligibility and localized presentation data for 3.2. Broader gate: P + O + D.

**Done when:** one source-neutral persistent aggregate can resolve exactly once with permission checks and no handler-owned business rule.

## 3.2 — Decision consumption to next-move player branches

**Prerequisite:** 3.1. Integrate resolution creation with the consumption operation from 2.1 and `domain/moves.py`. A selected decision remains replaceable during move N. On successful consumption when N closes, record its use and create one request with `available_move=N+1` in the same transition. Do not apply branch-dependent gains **or costs** at selection/consumption. Definitions explicitly separate immediate unconditional effects from delayed branch bundles; do not guess the split from sign or narrative. A failed source eligibility check follows existing non-consumption behavior. Rejecting a later request never restores its consumed use.

Implement player-choice branches and a focused `telegram/resolutions.py` adapter with pending inbox/list, request detail, response and outcome views. One authorized controller of the acting country chooses the branch; that valid response resolves the stage immediately. Do not wait for other controllers or collect confirmations. Buttons address bounded stable request/option IDs and revisions; the list is reconstructed from persisted requests, not chat history. Country screens expose pending requests; prompts appear only after the move commit. Notification failure cannot undo gameplay; users can reopen the inbox. Repeated Next Move cannot recreate requests or block a fresh normal decision in N+1.

Admin decision authoring can add named options/effect bundles using Phase 2 controls. Provide Help for next-move timing, single-controller choice, responder eligibility, concurrent/stale response handling, and consumption versus outcome. Expose only player branches until approvals are ready.

**Validation:** characterize legacy immediate/no-effect decision consumption and move broadcasts. Test factory-versus-military-factory branches, one eligible controller resolving the branch, two controllers racing different choices with exactly one committed winner, double clicks, request unavailable in N, available in N+1, source use counted once, branch costs deferred, and next-move ordinary decision independence. Reload before availability and while pending; test denied/stale callbacks and transport failure after commit. Broader gate: D + O + P + U + S.

**Done when:** Admin creates a generic branch in-bot; players consume it in N and resolve it in N+1 through real routed fake-Telegram tests, with durable replay safety. No trigger is needed for ordinary request availability.

## 3.3 — Country/Admin Approval and staged success/failure

**Prerequisite:** 3.2. Extend the same stage model/service, not separate approval storage or executors. Country Approval is a single-response action: one authorized controller of the target country accepts or declines, and that response resolves the stage immediately. Admin Approval uses existing SysAdmin authorization (configured/persisted role policy), one eligible SysAdmin response is enough, and ordinary Admins cannot resolve. Multi-country actors can be eligible in multiple country stages; responses remain tied to the relevant request/stage/country. Neither Country Approval nor player-choice branches reuse trade-signature collection semantics.

Support the demonstrated finite ordered composition: choose a branch, then obtain approval, then execute one final bundle; also multiple named-country approval stages where required by the Ottoman source. Subsequent stages in a request available in N+1 do not silently add another move of delay. Explicit failure effects execute transactionally once; absent failure means no effects. For Britain `Пусті обіцянки`, stage choice precedes SysAdmin approval and rejection applies neither the 300/400 money cost nor any success effect. Its combat/map outcomes remain manual.

Add country approval inboxes, SysAdmin pending view, eligible-responder and result presentation, and role-safe callbacks/text routing. Admin Help explains default/explicit failure, single-responder semantics, ownership policy, chained stages and hot-fix via allowed uses; do not create a rejected-decision state or refund button.

**Validation:** characterize current role bootstrap/union and allowed-use editing. Test one target-controller accept, one target-controller decline, simultaneous competing accept/decline with exactly one committed result, one-SysAdmin Admin Approval, non-SysAdmin resolution attempts, live controller replacement before Country Approval response, zero-controller Country Approval resolved by one SysAdmin, SysAdmin fallback denied once a controller is assigned, duplicate finalization and full failure-bundle rollback. Persist/reload between stages and during responses; source use remains consumed on both outcomes. Show explicit London accept/reject numeric fixture and the zero-cost rejected uprising fixture. Broader gate: O + D + P + U + S.

**Done when:** player branch, Country Approval and Admin Approval share one lifecycle and renderer boundaries, with both failure modes proven through the bot. No parallel approval engine or new bot role.

## 3.4 — Runtime target bindings and complete workflow authoring

**Prerequisite:** 3.3. Add declared selection slots to the same request definition/context: one country, distinct multiple countries with exact/min/max cardinality, and own resource/extra-resource only for an explicitly approved mechanic. No free-form target expressions. Eligible lists come from current country/resource queries; store selected stable country keys/slot values in the request. Validate eligibility again at final application, including deletion, duplicate targets and disabled resources. The one accepted response covers the complete branch-and-target proposal, not merely a branch label with mutable hidden targets.

Use reusable selectors separate from the resolution business rules. Link them from Admin decision authoring and the player pending flow; preserve drafts and selected slots through Help/Back. Normal phase 3 source choices occur at next-move resolution, not as another move-N Control Decision. Keep full descriptions with manual parts, and clearly show which country pays/receives before confirmation. Restrict authoring to supported slots; if no source demonstrates an automatic own-resource choice, leave that option unexposed rather than repurpose manual loyalty allocation.

Acceptance examples: Bulgaria’s one recipient, Greece’s two distinct recipients, Romania’s recipient/forced ship target and Italy’s selected factory target. Do not automate USA loans/seven recipients, Austria-Hungary loyalty allocations/four guests, Britain blockade targets or Romania’s two trade-reward recipients.

**Validation:** characterize existing paginated country/resource token behavior. Test one/many selections, exact cardinality, duplicate/self-target restrictions only when the definition requires them, removed country/resource, forged slots, outdated revisions, competing controller proposals and rollback of a mixed target bundle. Reload a partially selected request and a fully resolved one; verify Help returns to the same proposal and callback UTF-8 length stays within the platform bound. Broader gate: O + D + P + E + U + S.

**Done when:** every Phase 3 source-neutral workflow is Admin-configurable, player-visible, reloadable and independently reviewed. Unapproved manual selections remain descriptions. Stop before Trigger v1.

---

# Phase 4 — Control Decision Trigger v1

**Outcome:** durable delayed Control-Decision follow-ups, with one definition/occurrence/execution model that Phase 8 extends. Order: **4.1 → 4.2 → 4.3**. Phase 3 request availability is a persisted move comparison; it must not become a competing trigger scheduler. Existing Scheduled Campaign Effects retain their legacy absolute schedule and evaluation semantics.

## 4.1 — Trigger definitions, source linkage, and durable occurrences

**Prerequisite:** Phase 3. Add focused `domain/triggers.py` and application boundary as justified by state/lifecycle. Persist trigger definitions separately from execution occurrences. Definition: ID/revision/name/enabled, source discriminator (v1 only `decision_used`), country/decision identity, positive move delay, optional condition tree and effect-or-resolution action. Runtime occurrence: unique `(definition revision, source use ID)` identity, copied execution payload, source/evaluation context, due move, pending/terminal result and linked request ID if applicable. Sequence allocation and occurrence creation share source consumption’s commit.

Use dated use IDs from 2.1; history count predicates are conditions, not an excuse to rescan old lifetime totals and create fictitious uses. Existing decision use history does not retroactively schedule triggers. For consumption in N, delay d means eligible **on entry to N+d**; earliest delayed action is N+1. Immediate effects belong to the source decision. Count/history predicates use the consumed history including that use. Fix this arithmetic in schema/help tests rather than relying on wall-clock jobs.

New empty collections normalize idempotently. Reject unknown v1 source kinds; reserve a tagged source representation without registering hypothetical v2 producers. Accepted occurrences keep their payload when a definition is edited/disabled; communicate that future scheduling changes are distinct from existing pending work. Referenced definition deletion must retain readable occurrence metadata and prevent ID reuse.

**Validation:** characterize current ScheduledCampaignEffect schedule/skip semantics first. Test two uses of a repeatable decision create two distinct occurrences, one replay creates none, history-only migration creates none, malformed source/delay fails, and source deletion/edit does not alter accepted work. Round-trip definitions and pending/terminal occurrences, inject failed creation save and unauthorized CRUD. Broader gate: D + P + O. No Spirit/recurring UI yet.

**Done when:** a committed decision occurrence can schedule exactly one typed follow-up with stable identity and explicit move arithmetic.

## 4.2 — Due execution and deferred-resolution dispatch

**Prerequisite:** 4.1. Integrate a single trigger dispatcher into the atomic move boundary after legacy closing-N accounting and entry to N+1. Evaluate due conditions against the defined current state/context; apply the Phase 2 bundle or create a Phase 3 request once. A request created at a due move is actionable at that move; do not add a second implicit N+1 delay. Plain Phase 3 requests remain visible according to their own `available_move` without being re-created by a trigger.

Process eligible occurrences in a documented deterministic order (due move, stable occurrence ID). Condition false at the scheduled check is a terminal skipped follow-up, not an implicit every-move retry. Technical persistence failure rolls the transition back for safe retry. Invalid/missing targets produce a visible failed occurrence with no partial effects; no invented success/failure gameplay branch beyond its configured resolution. Effects, completion marker and request link share one commit. Persist a terminal reason even for skipped occurrences, so reload cannot fire them later when conditions change.

Preserve legacy Scheduled Effect ordering/target skip behavior and cap semantics. New effects need a cap pass before final persistence without re-running legacy production. Move results expose applied/skipped trigger outcomes for presentation after commit. Reuse the same expected-move protection from 2.1; do not add scheduler threads.

**Validation:** test N→N+1 and N→N+3 tables, delayed current-condition recheck, war ended before due, two due occurrences, skipped-condition terminality, branch/approval dispatch exactly once, duplicate callbacks and reload immediately before/after due execution. Inject failure between staged effects and marker save, proving rollback. A generic Russia-style +20 now/−30 after three moves if still at war is the v1 scenario; politics stays manual and overlapping-war identity must be explicit if required. Broader gate: D + P + U + S.

**Done when:** retries/restarts cannot duplicate effects or prompts, and v1 timing has a tested interaction contract with legacy schedules and Phase 3 requests.

## 4.3 — Trigger Admin lifecycle, Help, and v1 acceptance

**Prerequisite:** 4.2. Provide focused Trigger create/edit/delete/enable controls with source decision selector, delay, condition and effect/resolution action; do not grow `admin_decisions.py` into the trigger workflow. Reference existing decision editor by bounded ID/revision, and reuse condition/effect/resolution editors. Show pending/completed/skipped occurrences and their source move/due move in Admin views, with readable failure reasons. Help explicitly says v1 is Control-Decision-focused, distinguishes definitions from already-scheduled follow-ups, and uses copyable examples accepted by the implemented parser.

Persist/reload authoring outputs with no manual JSON setup requirement. Update router/keyboards/locales and inventory tests intentionally. Preserve delayed occurrence payloads on edits, and deny deletion when it would strand a live reference; no hidden cancellation or mass replay control. Players see relevant pending requests/results through Phase 3, not a second trigger-response inbox.

**Validation:** characterize contextual Help/editor navigation and Admin role gates. Test CRUD, stale revision edits, invalid linkage, long source names, edit/disable with pending occurrence, and Help retaining drafts. End-to-end create→consume→reload→due-effect/approval→replay scenarios must include finite/unlimited source decisions and failed conditions. Broader gate: D + P + O + U + S; benchmark move scanning if occurrence retention materially changes it.

**Done when:** independently reviewed Trigger v1 receives **PASS** and STATUS records that checkpoint. This is a hard prerequisite for Phase 8, not a claim that v2 already exists. No recurring Spirits/resource/construction/trade/World War sources exposed.

---

# Phase 5 — First-class National Spirits

**Outcome:** named persisted state, static modifiers, conditions/effects and full player descriptions. Order: **5.1 → 5.2**, after Phase 4 acceptance. National Spirits are not inferred from country description text. No recurring ticks, activation timers, event rewards or Trigger-v2 source types yet.

## 5.1 — Spirit state, static modifiers, and transactional effects

**Prerequisite:** Phase 4. Add a small Spirit definition/state model (ID, country, name, full description, active flag and optional supported static modifier data) and application CRUD/state operations. Prefer one persisted Spirit record when definition/state share lifecycle; trigger runtime records stay separate. Inactive is preserved, not deleted. Never infer political independence or construction permission from an inactive Spirit.

Add Spirit-active/inactive leaves and activate/deactivate effects through Phase 2’s validated tags/context. Deactivation and sibling country/global effects commit as one bundle, including deferred decisions. Missing Spirit IDs are invalid, not equivalent to inactive (especially under NOT). Support safe deletion only when references can remain valid/readable; keep tombstones or deny referenced deletion with clear diagnostics.

Route static supported Spirit multipliers through `campaign_modifiers.py` effective calculation. Choose one storage authority (Spirit modifier data projected into the existing resolver, or referenced campaign-modifier definitions gated by Spirit state); do not persist effective values in country base modifiers or double-apply the same bonus in both places. Retain existing base/conditional multiplication and snapshots. Automatic USA factory-money multiplier is representable; its per-factory steel/oil remains manual.

**Validation:** characterize legacy modifier composition/snapshot tests. Test CRUD/active/inactive, references, repeated activation/deactivation, mixed-bundle rollback, unknown Spirit under NOT, deactivated modifier removal and no base-state mutation. Normalize empty legacy state; reload every Spirit field and pending request referencing one; race Admin state change against decision resolution under current revision rules. Broader gate: D + E + P + O + S. No new player creation flow in this domain step.

**Done when:** generic named state and static effects work through the same condition/effect and modifier boundaries, without recurring behavior or inferred political rules.

## 5.2 — Spirit management, player rendering, and Help

**Prerequisite:** 5.1. Add a focused Admin Spirit workflow for country selection, create/edit, safe deletion, activate/deactivate and supported static modifiers. Update country models/builders and `presentation.py` to show active Spirits with complete descriptions; inactive Spirits remain accessible to Admins. Long descriptions need paginated detail/messages rather than truncating manual effects or exceeding message limits. Country-sensitive navigation uses Phase 1 context.

Wire Spirit selectors into Control Decision conditions/effects and Phase 3/4 action authoring. Help covers inactive versus deleted, manual text versus automated modifiers, and deactivation after approval. Show generic fixtures for `В чужій тіні`, `Голос знизу`, `Віденський контроль`, `За океаном`, `Шовкові кайдани`; names live only in tests/data, never Python dispatch. No construction lock or Hungary same-move restriction is introduced; these are manual in the tracker. Trade access is Phase 6, so Spirit deactivation alone must not silently set `can_trade`.

**Validation:** characterize description rendering and Admin Help. Test active/inactive display, full long/manual text preservation, escaped names, unauthorized/stale CRUD, Help/Back retaining state, and author→save→reload→decision-deactivate→render. Confirm static multiplier displayed behavior matches production/cost/cap calculation. Broader gate: U + O + P + D + E + S.

**Done when:** named state is discoverable and manageable entirely in-bot, with EN/UK coverage and independent Phase 5 review. Timed activation of Ottoman/Greek Spirits remains Phase 8.

---
# Phase 6 — Economic/access primitives

**Outcome:** correct military pools, enforceable trade access, authoritative completion facts, and the fixed exchanges required by the specification. Order: **6.1 → 6.2 → 6.3 → 6.4**, after Phase 5. No event-trigger engine expansion or country import; Russia’s construction limit, stepped espionage pricing and manual/open-ended exchanges remain excluded.

## 6.1 — Cap-exempt units across accounting, presentation, and trades

**Prerequisites:** Phase 5; Q3 resolved above. Persist disjoint regular and exempt pools under `cap_exempt` keyed by existing `divisions`/`ships`; keep legacy regular resource fields unchanged. Derive total strength as regular + exempt, never persist a third aggregate total. Migrate missing pools to zero. Exempt units bypass the normal steel/oil-derived ceiling and cannot disappear on cap recalculation; do not change cap multipliers to simulate them.

Update `domain/resources.py`, `economy.py:enforce_caps`, `models.Country`, `utils.build_country`, `presentation.py`, resource filters and Admin cap/resource editors. Explicitly distinguish total-strength display/queries, regular tradable balance and pool-specific mutations. Integrate Q3’s approved loss/exact-set policy in the shared effect projector/executor so the ultimatum’s total-zero case and partial losses behave deliberately. All cap entry points (move, trade, purchase/administrative recalculation) preserve exempt pools.

Hide zero exempt lines, show labeled nonzero pools and total strength; avoid double-counting in all-resources views. Add Admin edit and effect authoring for the pools with Help explaining cap and trade behavior. Trade validation must reject exempt-pool transfers even if a user crafts a callback, persisted draft, custom-resource name or global tradable setting; filtering the keyboard alone is insufficient.

**Validation:** characterize current regular caps/storage/extras first. Test regular-at-cap plus exempt gains, oil/steel reductions, disabled/zero pools, cap-multiplier changes, partial losses and exact total zero per Q3, and forged transfers. Reload legacy/new mixed pools and failed-bundle/write rollback; race pool adjustment against transfer using transactional current balances. Broader gate: E + T + D + P + U + S.

**Done when:** every displayed/query total and every tradable/debit balance uses the intended pool semantics, with Admin management and no one-country/multi-country difference in accounting.

## 6.2 — Country trade-access policy

**Prerequisite:** 6.1. Persist boolean `can_trade`, default true; strict normalization rejects malformed new values rather than treating the string `"false"` as true. Add Admin controls and a typed country-flag effect through the shared application/effect boundary. Keep this field authoritative; Spirit state does not create an implicit duplicate flag. UI labels explain who is restricted and how Admin can restore access.

Enforce in `TradeService` at origin draft/send, positive sign/accept and final execution for both sides. A blocked country cannot receive a completed transfer merely because it signed before the flag changed. Keep pending trades and existing signatures for their normal lifetime; blocked completion returns a clear pending/blocked result, no resources move, and expiry remains active. Do not retroactively undo completed trades. Reopening access allows a still-live trade to continue after current authorization/balance checks. Revocation remains possible while blocked.

For an actor controlling both countries, the combined sign action is atomic: it must not silently sign a blocked side or misleadingly half-sign the action. Revalidate draft origin ownership and access on send. Apply the policy to standard, silent and peace trades; human war-ending Admin operations remain available and separate. Exempt-pool restrictions still apply independently.

USA’s move-5 unlock is an explicit dependency on **8.2/8.4**: Phase 6 supplies the boolean and setter; v2’s opening-move source sets it true at entry to move 5 before import. Do not smuggle a non-decision source into Trigger v1 or encode a country-name special case here.

**Validation:** characterize type-specific trade paths. Test false origin, false target, flag toggled between draft/send/sign/finalization, allowed revocation, expiry while blocked, reopen, and dual-side user with only one blocked country. Legacy true default/new false persist across reload; unauthorized/stale Admin input cannot alter the flag. Race final signature with access change, proving one coherent result. Broader gate: T + O + P + E + U + S.

**Done when:** no API path can complete a trade involving a blocked side, and Admins understand/manage existing pending trades without hidden deletion.

## 6.3 — Completed-trade ledger and condition queries

**Prerequisite:** 6.2. Establish one authoritative completion ledger written in `TradeService.execute` with the transfer and unique trade ID, countries, type, completion move/time and actual offers. Reuse the existing history collection only if it can be clearly migrated; otherwise separate authoritative `completed_trades` from legacy broadcast history and stop exposing the latter as a count. Do not maintain independently incremented per-country counters alongside reconstructable records. Derived indexes/caches are disposable.

Count each successful bot resource trade once for each participating country, irrespective of controllers, public/silent type or later broadcast delivery; successful resource-bearing peace trades remain typed facts and can be explicitly filtered. Never count drafts, signatures, failed/expired transfers, duplicate notifications or political treaties. Expose a generic completed-trade count predicate for country/type/counterparty filters actually needed, including Romania’s five-trade prerequisite; do not automatically select its two manual recipients.

Legacy `trade_history`/`pending_trade_broadcasts` can supply only demonstrably completed records, deduplicated by trade ID and excluded if still active. Do not invent historical silent/peace completions or infer completion from a broadcasted active trade. Persist a history-coverage/cutover note and expose incomplete historical coverage to Admins. Imported new campaigns start a complete ledger; reconstructing missing old history requires explicit evidence, not guessed counts. Leave existing notification recipient/timing semantics intact.

**Validation:** characterize standard archival and missing silent/peace history first. Test every trade type/status, notification retries, shared controllers, deduplication, condition boundary 4→5, archival idempotence and unsupported legacy provenance. Reload between execution/broadcast and after duplicate execution attempts; completion and resource transfer roll back together on save error. Broader gate: T + D + P + U + S. Admin Help explains counts versus political agreements and coverage.

**Done when:** formal counts come from committed transfers, survive restart and do not depend on Telegram delivery. Phase 8 can consume these facts without another ledger.

## 6.4 — Fixed multi-resource Deals needed by the dossier

**Prerequisites:** 6.3 and Phase 2 effects. Extend `DealConfig`/`models.Deal`, normalizers/builders, `CountryService.purchase_deal`, `domain/economy.py`, `telegram/admin_deals.py` and player deal UI to support explicit fixed input/output bundles. The current `resource/price_per_unit` shape remains a compatibility input; normalize it to money cost plus one resource output through one purchase executor. Keep positive integer quantity and existing per-move purchase accounting; scale constant bundles by quantity, not arbitrary expressions.

This represents approved Imperial Influence exchanges (fixed money/resources/infrastructure for Influence and Influence for iron/oil), Poland’s 75 money → 1 Elite Support and Italy’s fixed Church Approval exchanges. All use extra-resource IDs and generic data. Apply costs and outputs transactionally with resource/cap rules and clear displayed quantities. Building sacrifices in a Deal are not construction events. A Deal is an internal exchange, not a completed bot trade or an automatic political agreement.

Admin Help covers fixed bundle editing, quantity, input sufficiency and caps. Preserve existing ordinary money-for-resource Deals. Britain’s 20 ships → 50 finances remains explicitly manual despite being representable; open-ended reforms, resource valuation and intelligence price changes remain manual.

**Validation:** characterize old quantity/limit/price behavior. Test old→new normalization/reload, multiple inputs, extras, repeated quantities, insufficient one-of-several costs, negative/invalid quantities, cap/exempt restrictions and all-or-nothing application. Revalidate acting-country permission after prompt and stale deal revision after Admin edit; two purchases cannot overspend or exceed limits. Broader gate: E + D + O + P + U + S.

**Done when:** required fixed exchanges need only data at import, their UI matches charged bundles, and independent Phase 6 review passes. No generic arithmetic or construction-limit engine.

---

# Phase 7 — Global 1910 rules

**Outcome:** persisted one-time WT consequences, independent World War state and deterministic long-war accounting. Order: **7.1 → 7.2 → 7.3**, after Phase 6. These are explicit campaign rules, not Trigger-v1 sources. No casus-belli evaluation, war-permission enforcement, political decisions, battles or victory adjudication.

## 7.1 — WT threshold receipts, live rules, and World War state

**Prerequisites:** Phase 6; apply Q4’s resolved threshold cutover and mandatory-loss policy. Add focused domain/application campaign-rule logic. Persist configured threshold definitions and fired receipts for one-time consequences; derive live conditional-rule presentation/cost from current WT, not receipt history. Supply the canonical 1910 defaults as reviewed configuration: 25 → all −100 money; 50 → all −15 happiness and a live +50 base building cost while WT ≥ 50; 75 → all −150 money/+20 regular soldiers/+10 regular ships; 100 → all −3 factories/+1 military factory/−20 happiness. Mandatory losses clamp at zero. All newly met unfired thresholds run in ascending order in the same transaction as the WT change. Drops/re-crossings never refire one-time effects; live rules reactivate when WT rises again.

Integrate all WT writers: Admin direct/set/bulk global updates, decision effects, scheduled effects, deferred resolutions and triggers via the shared state-change boundary. Checking only during Next Move would miss immediate changes and 80→20 within one move. Keep load/import normalization free of gameplay side effects. Existing states do not infer historical receipts or replay one-time effects from current WT. Admins can manually fire an unfired configured one-time threshold consequence through the trigger/effect control machinery; it applies the canonical bundle transactionally and creates the same durable receipt. Duplicate manual or automatic firing is refused. An unconfigured legacy campaign must not suddenly receive retroactive penalties on load.

Building cost is `(configured base + live WT threshold base increment) × existing global/country modifiers`, with existing rounding. Use the same calculation for keyboard display and transaction charge across all three infrastructure types; do not bake +50 into several config/base fields. The 25/75/100 political rules are shown as manual rules conditional on current WT, not permission enforcement or permanent receipt-based unlocks.

Add separately persisted Admin-managed `world_war` 0/1 with strict Admin input validation/default 0 where absent. WT 100 is labeled Total War, never sets World War. Protect this flag from generic non-Admin effects unless future authorization explicitly expands that scope. Admin UI/Help must show current WT, fired thresholds, live rules and the distinct World War flag.

**Validation:** characterize current global setters, price modifiers and resource-underflow behavior. Test exact boundaries, one jump over four thresholds, fall/rise, repeated assignment, effect-induced WT changes, same-move up/down, all-country atomic rollback and clamped mandatory losses. Verify old/new campaign cutover, manual firing, receipts/reload, +50 turning on/off/on with WT, cost display/charge and separate flag. Race two WT changes; receipts/effects persist once. Broader gate: E + D + P + O + U + S.

**Done when:** every live WT mutation observes the one-time rules transactionally, no load replays old effects, and World War remains an independent human decision.

## 7.2 — War occurrence timing and automatic long-war happiness

**Prerequisites:** 7.1 and resolved Q4. Extend war records with sequential stable occurrence IDs (`war 0`, `war 1`, ...), `started_move`, optional `ended_move`, and country/move penalty receipts as needed. Preserve timestamps, actors, start/end decision markers and peace metadata. Route both application and compatibility database start/end methods, Admin workflows and peace trades through one transition helper. A later war between the same pair is a new occurrence; old trigger context must not attach to it accidentally. Admit the literal `Non-player country` as one participant without creating a playable country record.

Count the start move as active move 1. A war started in S reaches active move 4 on entry to S+3: apply −7 happiness once per real participating country at that move's start and at each later active move, regardless of the number of qualifying wars. Integrate inside the existing expected-move transaction with durable country/move idempotency; ended wars stop future penalties. Keep deterministic move metadata independent of real timestamps. A repeated start call for an already-active war is idempotent and must not reset its age. Admin war lists/details show IDs; ending supports both existing selection and typed ID with live-state/authorization checks.

Legacy wars cannot acquire a fabricated age from `started_at`. On load, preserve a valid `started_move` at or before current move; replace a missing, unusable or future value with current move and persist the normalized value. No Admin migration is required.

**Validation:** characterize all war start/end entry points and peace-trade metadata. Test first/sequential IDs across reload, start S, active moves 1–3 without penalty, move 4 onward, ended before/at boundary, restart same pair, two qualifying wars with flat penalty, different countries, zero clamp, missing/future/valid start normalization, move retries and save failure. Round-trip legacy metadata and normalized dates; reload twice with no repeat penalty. Test non-player participation, Admin list/typed-ID ending and stale/invalid IDs, authorization, peace trade occurrence metadata, simultaneous end-war/Next Move, EN/UK Help and callback/input contracts. Broader gate: D + T + E + P + O + S, full hermetic suite, compile/JSON/i18n/callback checks, diff check, deterministic simulation and relevant move benchmark.

**Done when:** one move-based timing source supports global −7 accounting and later war-duration predicates, with no wall-clock inference or automatic battle/political resolution.

## 7.3 — Global-rule Admin operations and integrated simulation gate

**Prerequisite:** 7.2. Finish Admin presentation in the focused global/war workflows and country/move summaries: fired thresholds, live cost/political-rule text, independent World War, war active-move count and next penalty eligibility. Help must explain that +50 follows current WT, multiple crossings, Total War versus World War, active-move counting, and which judgments remain manual. Use the persisted normalized `started_move` for legacy wars; no war-date migration control or generic exception engine.

Extend `bot/diagnostics/game_simulation.py` and tests with an isolated 1910 scenario combining WT jumps, a later WT drop, construction cost, multiple war moves, peace and reload. Retain the old campaign scenario under its unconfigured rules state. New reports expose deterministic outcomes and receipts, not just a changed digest. Ensure Admin callbacks cannot advance twice and that failed notification delivery cannot rerun global effects. Keep SysAdmin diagnostics isolated from the active database/R2.

**Validation:** characterize current war/global rendering and diagnostic isolation. Test Admin authoring/cutover→reload→automatic effects end to end, malicious/stale war-ID/flag callbacks, both languages and Help navigation. Reconcile expected resources and ledger entries at every threshold/war boundary, not only final snapshots. Broader gate: E + D + T + P + O + U + S; run benchmark for added all-country/move work.

**Done when:** Phase 7’s accounting, migration and Admin control plane pass independent review; no hidden manual JSON operation is needed for enabled rules. Stop before Trigger v2.

---

# Phase 8 — Trigger v2 extending the accepted v1 engine

**Outcome:** the audited persistent/event mechanics can be expressed as generic definitions before import. Order: **8.1 → 8.2 → 8.3 → 8.4**. Requires independent Trigger-v1 PASS, Phases 5–7 and their accepted migration policies. V1 and v2 share definitions, occurrences, dispatcher, receipts, effect executor and resolution service; there is no second trigger engine or version-specific runtime fork.

## 8.1 — Persisted event facts and narrowly scoped producers

**Prerequisite:** Phase 7. Capture both requested and applied resource deltas so Q5 does not block this producer-only step. Extend v1's tagged source envelope and occurrence identity, not a universal pub/sub bus. Minimal event data: stable ID/sequence, kind, source operation/occurrence, move, country/related identities, relevant before/after or quantity, cause ID and bounded payload. Facts and consumer progress are recorded atomically with the originating state transition. Reuse decision-use occurrences, Phase 6 completions and Phase 7 war/threshold receipts as their authoritative facts; do not duplicate their truth in another writable ledger. A durable pending-delivery reference/projection may point at them.

Required producers and scope:

| Producer | Evidence/consumer | Capture boundary |
| --- | --- | --- |
| Opening move; Spirit active/inactive changes | Russia/Ottoman/Britain ticks; Ottoman move-4/8 lifecycle; USA move-5 unlock | Atomic move entry and Spirit state service; persist activation/tick identity, not wall-clock jobs. |
| Requested or applied resource change | Poland’s happiness reward | Structured effect outcomes and touched Admin resource operations; production, decision, approval, scheduled/global effects, Deals and transfers where they request a watched resource change, including a positive request fully removed by a cap. Distinguish causes and requested versus applied delta under Q5. |
| Construction completed with quantity/type | Poland’s cumulative any-two infrastructure reward | Successful `CountryService.purchase_building` transaction. Grants, sales, negative edits and starting inventory are not purchases/constructions. |
| Trade completed | Romania’s formal count; generic completed-trade event family | Phase 6 ledger commit, including silent/type-filtered facts, never broadcast completion. |
| World War transition and war start/end | Greece must react whichever side of `world_war AND at-war` becomes true last; Russia duration context | Admin flag and shared war service, including peace end. Evaluate affected definitions immediately in the transaction, not one move late. |
| WT threshold receipt / war-duration fact when referenced | Accepted global rules and the demonstrated duration/transition predicates | Reuse Phase 7 receipts/timing. Add subscriptions only for an audited definition; do not invent Serbia’s deferred reward or treaty/territory events. |

Extract remaining touched raw resource/global writes from Telegram into focused application mutation boundaries. Do not implement generic database snapshot-diff events: they would treat load/import, cap normalization or several distinct source effects as gameplay events and obscure cause. Normalization/reload creates no fresh event. Admin recovery/import operations must have an explicit non-gameplay mode with a documented cutover, not accidentally award Elite Support from repairing a save.

**Validation:** characterize every listed producer's actual mutation route, including direct Admin edits and failed purchases/trades. Test exactly one durable fact per accepted operation, batch quantity, multiple distinct resource changes, rollback, excluded initialization/negative/nonconstruction changes, fake transport failure and concurrent operations. Reload pending facts and derived progress without replay. Broader gate: D + E + T + P + O + S; benchmark payload growth and scans. Admin-facing diagnostics identify source/move; configuration UI follows in 8.2.

**Done when:** the minimum audited event families have reliable transactional origins and no missing handler-only mutation path; no rewards are enabled merely by emitting an event.

## 8.2 — Recurring and transition sources in the v1 dispatcher

**Prerequisites:** 8.1; resolve relevant Q6 timing/queue semantics. Extend the **same v1** definition parser/source tags and dispatcher with opening-move schedules, Spirit lifecycle/ticks, World War/war transitions and demonstrated duration predicates. Keep persisted v1 definitions/occurrences valid; source adapters translate old fields only if schema evolution requires it. One occurrence-key strategy covers a v1 use, a one-time transition or recurring `(definition, country, move)` tick.

Use Phase 2 conditions/effects and Phase 3 requests for every response. Spirit deactivation, one-time marker and reward commit together. Re-evaluate conditions on relevant changes so Greece works for both flag-first and war-first orders. Recurring Ottoman choices carry distinct source tick identities; an eligible later tick persists its own Resolution even if an earlier one is pending. Deactivation stops future ticks without changing accepted requests, and these choices do not consume Control Decision slots. War duration is evaluated per active persisted war occurrence, restarting at age 1 for a new occurrence. V2 sources explicitly supply `available_move`; the Control Decision N+1 rule must not automatically delay an opening-move Spirit choice again. Define activation/deactivation/reactivation timer anchors in data; no catch-up rewards merely because an Admin enables a definition mid-campaign. Initial campaign move-1 opening uses the same once-per-move receipt through explicit campaign initialization, never a normalizer/load side effect; include that Admin setup path before Phase 9.

Effects can generate further watched facts. Use a deterministic in-transaction work queue with cause/occurrence identities and validated dependency/cycle limits; no recursive unbounded dispatch or reprocessing of the same occurrence. Failure must preserve the transaction/receipt invariant from v1, with readable diagnostics and no partial reward. Legacy Scheduled Campaign Effects keep their existing executor/order and publish relevant committed outcomes to this one trigger dispatcher; do not attach both a schedule and a v2 trigger to execute one mechanic twice.

Transition sources (`world_war_changed`, `spirit_changed`, `war_started`, `war_ended`) optionally accept `repeat: "once"`. The first accepted matching transition consumes the source through the existing durable occurrence, including terminal skipped/failed results. Its identity is stable per Trigger ID/source kind across revisions, country/selector changes and reload; no player-visible lifecycle marker is needed. Omitting the policy preserves one occurrence per distinct matching transition. There is no history replay or receipt reset on editing. For Greece, once-only World War activation and the existing order-independent `world_war_war_active` reward/deactivation compose without extra resources, globals or Spirits.

Extend focused Admin Trigger CRUD/Help for the source kinds implemented here, with timing, conditions, action and occurrence/result views. Preserve v1 controls/drafts. Show recurring Spirit, World War transition and USA move-5 access examples. Do not expose unfinished resource/construction counter sources yet, or introduce hypothetical event plugins/scripting/external queues.

**Validation:** characterize v1 fixtures first. Test v1 unchanged after reload, first opening versus reload, recurring identity, alternate flag/war order, deactivation/reactivation, queued choices per Q6, duplicate event delivery, source edit/delete, invalid cycles and save failure between effects and marker. Unauthorized source CRUD/stale callbacks fail safely; Help returns to the current draft. Broader gate: D + P + O + U + S; benchmark representative tick/occurrence volume.

**Done when:** recurring and transition mechanics execute through the existing dispatcher/resolution service with persistent receipts and complete Admin authoring. Event counters remain the separate next review unit.

## 8.3 — Resource, construction, and completed-trade counters

**Prerequisites:** 8.2 and Q5. Add validated source adapters for the facts captured in 8.1 and existing 6.3 trade ledger, with source/type/country filters required by audited mechanics. Reuse the dispatcher, occurrence keys and transaction from 8.2. No new event engine, transfer ledger or raw-log parser.

Counters consume facts once. Persist only irreducible progress (e.g. consumed-event cursor, remainder and rewarded crossing IDs); derive counts from existing ledgers where complete and cheap. A +4 construction batch produces two any-two crossings, including mixed factory/military-factory/shipyard sequences. Resource gain thresholds support explicit per-move accumulation policies for positive applied or positive requested deltas: retain only the current move's unfinished remainder, award once per complete threshold crossing, and discard the remainder at the next move. The applied policy excludes capped-away value; the requested policy credits the full positive gameplay request despite a cap. Zero and negative values do not undo positive credit under either policy; requested and applied values remain visible in diagnostics. Existing applied-policy definitions keep their meaning. Implement these as validated counter policies, not arbitrary expressions. Incomplete histories begin at the approved cutover without guessed backdated credit.

Counter progress, reward and resulting watched facts share a commit. Use the same bounded cause queue to allow a legitimate resulting change without a self-trigger loop. Explicit source filters prevent a completed Deal from becoming a resource trade or sacrificed/granted buildings from becoming constructions. Admin authoring/Help shows event family, count/filter, threshold, repeat policy, action, current progress and historical coverage. A readable preview identifies which event classes count before saving.

**Validation:** characterize authoritative trade facts and paid construction outcomes. Test threshold 1/2 and mixed construction, multiple crossings per batch, failed/granted/sold construction exclusion, all configured trade types and duplicate broadcast delivery, Q5 happiness examples, nested effect causes and invalid cycles. Reload between facts/crossings; inject rollback between progress/reward and race two producers. Test wrong-role/stale edits, new definition cutover and legacy v1 behavior unchanged. Broader gate: D + E + T + P + O + U + S; benchmark bounded history/progress scanning.

**Done when:** audited event/count mechanics are configurable in the same trigger engine, reward exactly once and need no invented historical facts. The next step validates complete country-mechanic combinations without importing production data.

## 8.4 — Audited-mechanic acceptance fixtures and pre-import gate

**Prerequisite:** 8.3; use the resolved Q5/Q6 values for executable fixture approval. Build small generic test definitions through the real authoring/application path; this is capability validation, not the Phase 9 production country import. Names and numeric campaign configuration belong in fixtures/data only. Use this mapping as the minimum proof matrix:

| Mechanic | Generic representation and required evidence | Remains manual |
| --- | --- | --- |
| Russia — `Тюрма народів` | Active Spirit + opening move + persisted war-duration predicate; −15 soldiers on qualifying moves **after** the fourth war move (source wording, distinct from global −7 at move 4), with approved overlapping/restarted-war semantics. Prove first eligible tick, cessation after war/Spirit ends, reload and no duplicate loss. | Combat efficiency, mobilization/no-attack/front judgments; low-priority construction limit. |
| Ottoman — `Шовкові кайдани` | Inactive named Spirit activated at entry to move 4; move 4–8 ticks apply −10 soldiers and one shared choice of −50 money or −5 happiness. At move 8 include terminal −2 factories/−2 military factories and deactivation once, with the confirmed ordering/unfinished-choice policy. Early removal uses Spirit effects and reusable France/Britain approval stages where configured; both countries’ −200 money/−10 happiness apply only on the defined successful removal. Prove move 3/4/7/8/9 and early deactivation. | Political consent is human response; geography/combat and unspecified narrative outcomes. |
| Britain — deterministic `Імперська рівновага` | Imperial Influence extra resource: Crisis 0–39, Fragile Balance 40–89, Golden Age 90–100. Recurring opening-move effects give +50 finances/+5 happiness in Golden Age and −75 finances/−5 happiness only when Influence <30. Exact 40 is Fragile Balance; exact 90 is Golden Age. Prove 29/30/39/40/89/90/100, entering/leaving bands, no catch-up bonus, fixed approved Deals, reload. | Random events, colonial support/rebellion, political/autonomy effects, imagination-based reforms and manually changed prices; removed 1:1.5 exchange stays removed. |
| Greece — automatic `Діти Ерени` | World War activates the named state; `world_war == 1 AND country at war` gives +20 steel/+25 soldiers and deactivates once. Prove both orderings, already-at-war on flag change, later war entry, repeated flag changes and reload. Reward and deactivation share one commit. | Neutral every-two-moves choice of +125 money/+10 happiness; national-schism crises. |
| Poland — `Підтримка еліти` | Approved watched-happiness gain counter grants +1 Elite Support per qualifying +10; one cumulative counter for any two **built** factories/military factories/shipyards. Prove +5/+5 and capped gains under Q5, +20, mixed construction, multiple crossings, failed/granted construction exclusion, reload and no self-trigger loop. Fixed 75 money exchange uses 6.4. | Political progress/autonomy, battle and territory judgments. |
| USA — trade access readiness | Persist initial `can_trade=false`; one opening-move action sets true on entry to move 5 independently of controllers. Test blocked moves 1–4, queued trade at boundary, duplicate transition/reload and Spirit state changed earlier; no implicit political/war unlock. | War declaration/treaty politics; factory steel/oil yields. |
| Romania — `Торгівля — наше все` readiness | Five completed trades tested via authoritative ledger condition; completion event retries/publicity do not change count. | Two chosen recipient effects and all political treaty counts. |

**Validation:** each fixture must cover a success, non-eligible/failure boundary, restart mid-lifecycle and repeated delivery; any human stage also needs multi-controller/permission coverage. Compose them in an isolated multi-country simulation with ordinary v1 follow-up, scheduled effects, WT/global war accounting and resource caps. Assert intermediates, immutable source/cause links, final accounting and no extra decision consumption; keep the legacy simulation. Use Admin Help examples in parser tests and audit full manual descriptions in displayed fixture mechanics. Broader gate: D + E + T + P + O + U + S, full benchmark and compile/JSON checks.

**Done when:** all named automatic portions are expressible through Admin-authored generic definitions and proven in one engine; v1 migration/behavior remains accepted; manual portions remain unautomated; independent Phase 8 PASS is recorded. Any unresolved fixture semantics remain an explicit HOLD on that acceptance, not a temporary country-specific workaround. **Next program phase is 9, but do not start import in the same run.**

---

# Dependency and boundary review

The default execution order is the numbered order above, with independent review after each major step and phase acceptance before the next phase. This preserves the product roadmap while moving only necessary technical prerequisites earlier:

| Dependency | Reason / boundary |
| --- | --- |
| 1.1 authority → 1.2 contexts → 1.3 trades → 1.4 additive Admin assignment | Prevent an enabled second country from reaching singular workflows. Registration, writes and compatibility adapters migrate together. |
| 2.1 dated uses + atomic expected-move transaction → 2.2 predicates → 2.3 effects | Existing counts cannot prove when a decision was used; snapshot-outside-lock cannot protect durable consumption. This is not early Trigger implementation. |
| 2.2–2.4 → 3.1–3.4 | One validated effect/context representation and one persistent response lifecycle precede approval UI complexity. |
| 3.x → 4.x | V1 can dispatch the existing resolution action. Ordinary N+1 availability stays a query of persistent state, avoiding a second scheduler. |
| 4.3 independent PASS → 5.x, and later 8.x | V2 extends a tested occurrence model; it does not rescue an unfinished v1. |
| 5.x + 6.1/6.2/6.3 + 7.1/7.2 → 8.1–8.4 | Named Spirit state, access/pool effects, completion facts and war/global timing are prerequisites for meaningful producers/conditions. |
| 6.4 → 8.4/9 | Fixed exchanges must be understood before import; event work must distinguish exchanges from construction and resource trades. |
| 8.2/8.4 → USA move-5 behavior → 9 | The source is an opening-move campaign action, not Control-Decision Trigger v1 or a USA code branch. |
| All accepted Phases 1–8 → 9 | Import stays primarily data work; do not temporarily import v2 mechanics as manual definitions and immediately migrate them. |

No generic event bus in Phase 2, trigger runtime in Phase 3, recurring Spirit behavior in Phase 5, or political automation in Phase 7. Existing Scheduled Campaign Effects and Conditional Modifiers remain supported; their legacy dictionaries are not silently replaced by new feature definitions. Revisit a boundary only with concrete evidence and update the plan before implementing the change.

# Step 0 completion review

The planning checkpoint must have exactly the two documentation outputs (`PLAN.md`, `STATUS.md`) and one coherent documentation commit on `features-for-1910`, pushed to the existing remote branch. Check the branch, diff and history; no production/test/config changes, new branch or PR. Future implementation requirements are planned, not claimed implemented.

Before Step 0 acceptance, verify every numbered major step has a coherent independent outcome, explicit dependencies, repository entry points, migration/reload handling, failure and permission/concurrency coverage where relevant, UX/Help responsibility and a measurable done-when gate. Confirm the seven test groups name real repository suites; named v2 mechanics/manual exclusions map to the canonical dossier/reconciliation; unresolved questions identify the first dependent step; and Phases 9/10 plus final validation below retain their original program scope. STATUS stays a current handoff, not a diary.

---

# Prerequisite after Phase 8 — Country fixed resource caps

Implement optional human-editable `countries[name].resource_caps` with fixed
`min`/`max` bounds, reusing the existing cap model and enforcement engine. Global
caps remain defaults; merge only explicitly supplied country bounds and retain
global ratios/modifiers. Legacy campaigns receive no fabricated country limits.
Provide authorized Admin inspect/add/set/clear/remove workflows and EN/UK Help;
political status and manual construction/Spirit restrictions stay human-run.

Acceptance: characterize shared caps first; prove country isolation, config/seed/
normalize/reload/recovery, every cap caller, military pools, requested/applied
facts, permission/stale handling and atomic save rollback. Audit canonical fixed
caps; HOLD on any materially different unsupported non-manual type. Run focused
and D + E + T + P + O + U + S regression gates, full hermetic pytest, deterministic
simulation, compile/JSON/contracts/diff checks and a relevant cap/move benchmark.
Commit and push only this prerequisite, verify remote HEAD, then stop for
independent review. This prerequisite and the later 18/18 import are now
independently accepted at `d12e50944b18bcf2d732272b0dfefad7ed096385`.

---

# Prerequisite before Phase 9 — One-time campaign bootstrap

Authorized starting checkpoint: `39f90cae0b8a14314a57ad7d3153a3042349c1b9`.
Implement an explicit `campaign_bootstrap` bundle with versioned `dataset_id`,
complete initial countries and persisted Decision/Spirit/Trigger definitions.
Reuse authoring validators; validate cross-references before one atomic save with
`campaign_bootstrap_receipt`. Settings/roles alone remain fresh; persisted campaign
evidence and a retained `campaign_state_seen` guard protect played/deleted legacy
campaigns. Matching receipts preserve edits/deletions; existing campaigns and
mismatched IDs receive no imported definitions. Legacy seed behavior stays intact.
No automatic opening move, gameplay facts, production dossier or migration engine.

Done when: generic-fixture startup/reload/no-op/edit/delete/reference/save-failure
and fake-R2 tests pass, plus affected D/E/T/P/O/U/S gates, full hermetic suite,
deterministic simulation, compile/JSON/contracts/diff checks. See
[configuration documentation](../../configuration/CAMPAIGN_BOOTSTRAP.md) and STATUS
for current evidence. Stop after commit/push and independent-review handoff;
The bootstrap and 18/18 import are now independently accepted at `d12e509...`.
The historical HOLD document remains as source context, not the current gate.

---

# Phase 9 — 1910 country data import

Current import gate: **independently accepted, 18/18 imported**, at
`d12e50944b18bcf2d732272b0dfefad7ed096385`. The historical bootstrap HOLD
in `PHASE9_IMPORT_HOLD.md` is resolved. Current work is **Release Preparation —
Step 1**, defined in [RELEASE_PREP_STEP1.md](RELEASE_PREP_STEP1.md).
The Phase 9 scope and acceptance criteria below document the accepted import.

## Purpose

Import the corrected 18-country/faction dossier only after required generic primitives are accepted.

This should be primarily data/configuration work, not a new feature-engine phase.

## Import source

Canonical:
- `Svitova_Burya_Countries.md`;
- `Countries_to_implement.md`;
- `MANUAL_MECHANICS.md`.

Do not use the original uncorrected upload as source.

## Import contents

As applicable:
- countries/resources;
- extra resources;
- starting National Spirits;
- Control Decisions;
- descriptions;
- automatic conditions;
- effects;
- branches;
- approvals;
- Trigger v1/v2 definitions;
- cap-exempt starting state;
- `can_trade`;
- static modifiers;
- manual text.

## Hard rules

- no country-specific Python code;
- manual effects remain in descriptions;
- intentionally empty decisions remain empty;
- unknown effects stay unknown;
- repeatability matches canonical text;
- corrected spelling/names preserved;
- extra currencies/resources preserved.

## Recommended execution

Because the data set is large, import may be validated in data batches, but do not create feature branches or one commit per country.

Use a small number of meaningful data commits if size makes one commit unwieldy.

## Completeness audit

Build/extend a deterministic source-to-database audit that checks at least:
- all 18 countries/factions;
- expected Control Decision numbers/titles;
- expected National Spirits;
- descriptions present;
- manual text not accidentally dropped;
- known corrected items;
- intentionally empty Belgium 12/13;
- no unsupported automatic primitive embedded as raw text pretending to execute.

## Acceptance

Run:
- source completeness;
- DB normalize/reload;
- Admin/player rendering;
- representative branches/approvals/triggers from multiple countries;
- full hermetic suite;
- extended whole-game simulation where necessary.

For any future source ambiguity, inspect complete starting state, Spirits, nearby
Decisions, SOURCE_CORRECTIONS, RECONCILIATION and manual tracking first. Unsigned
numbers default to positive unless the context indicates a cost/loss. Ask with
exact context, recommended interpretation, real alternatives and free-text
Other; continue after
clarification. HOLD only on explicit deferral, an unresolvable question, or a
material generic-capability blocker. Do not hard-code country mechanics.

---

# Step: Last — Low-priority review

## Purpose

These three mechanics remain manually handled until **Step: Last**. They are
excluded from release preparation and are not the next engineering phase. Revisit
only after release preparation and the separately accepted refinement/UX work.

Current items:
- Russia `Колос на глиняних ногах` generic construction/infrastructure purchase limit;
- Serbia `Сербський націоналізм` possible automation;
- Serbia `Порохова бочка` possible automation.

## Decision rule

For each:
- reassess value vs complexity;
- confirm whether it is still needed;
- implement only if the user approves or existing instructions clearly require it.

Do not jeopardize a stable 1910 system for low-value automation.

---

# Final validation — 1910 country system

This is a separate final acceptance run after all accepted phases.

## Functional validation

Verify:
- multi-country ownership;
- assignments;
- My Country selection;
- trade origin/signatures;
- Control Decision per-country limits;
- conditions/history;
- branches;
- Admin Approval;
- Country Approval;
- failure/default failure;
- Trigger v1;
- National Spirits;
- Trigger v2;
- cap-exempt units;
- `can_trade`;
- exact assignments;
- WT thresholds;
- long-war penalty;
- imported country data.

## Source fidelity

Compare canonical dossier to imported state:
- every country/faction;
- every intended Control Decision;
- every Spirit;
- manual descriptions;
- corrected source wording;
- empty/unknown effects;
- automatic/manual split.

## Architecture

Verify:
- no country-specific production-code hacks;
- domain/application remain Telegram-independent;
- main remains composition/routing;
- no cycles;
- no speculative framework growth.

## Persistence

Verify:
- legacy ownership migration;
- new schema reload;
- pending resolutions;
- Trigger execution markers;
- Spirit state;
- threshold fired state;
- war move state;
- R2-safe diagnostics remain isolated.

## UX/i18n

Verify:
- EN/UK topology;
- Admin Help for all non-obvious mechanics;
- multi-country flows;
- pending response visibility;
- no raw implementation terminology leaked unnecessarily.

## Performance/reliability

Re-run:
- full hermetic pytest;
- whole-game simulation;
- benchmark;
- import/compile/JSON checks;
- callback/command inventory;
- relevant concurrency tests.

Extend the deterministic simulation to representative 1910 mechanics where doing so materially improves release confidence.

## Final high-end refinement pass

After all accepted 1910 feature work is implemented and the first complete final-validation pass is green, perform one additional repository-wide refinement pass using the **best coding/reasoning model available at that time**.

Current preference: GPT-6 Astra at the highest practical reasoning setting (prefer XHigh; use Max if available and materially appropriate). If a stronger model is available by then, use that instead.

This pass is a final engineering-quality gate, not a place to add new product scope or reinterpret game rules. It exists specifically because earlier implementation work may have been performed with a less capable model/settings.

The refinement agent must:

- read the full 1910 implementation specification, roadmap, imported data, manual-mechanics boundary, architecture rules, and accepted phase handoffs;
- review **all code changed across the 1910 program**, not only the latest phase;
- look for unnecessary complexity, duplicated logic, country-specific hacks, leaky abstractions, stale compatibility code, brittle lifecycle/state handling, weak typing, unclear names, oversized modules/functions, hidden side effects, and missing edge-case tests;
- verify ownership, branches/approvals, Trigger v1/v2, National Spirits, persistence/migrations, idempotency, Admin UX/help, i18n, and manual-vs-automatic boundaries still match the accepted specification;
- specifically verify Trigger v1/v2 is one coherent engine rather than two accumulated implementations;
- simplify/refactor only where behavior is preserved and repository evidence/tests justify it;
- never invent gameplay semantics merely to make code cleaner;
- raise any material semantic ambiguity to the user instead of silently deciding it;
- after refinements, rerun focused affected tests, the full hermetic suite, deterministic simulations, compile/JSON checks, source-to-database fidelity checks, and relevant benchmark/performance checks;
- perform one final independent diff/architecture review.

Only after this high-end refinement pass receives PASS should the final manual-mechanics reconciliation proceed.

## Final manual-mechanics reconciliation and operator checklist

After all 1910 features and the final refinement pass are complete, reconcile the **actual implemented bot and imported data** against `docs/tasks/country-mechanics-audit/MANUAL_MECHANICS.md`, `docs/game-rules/Svitova_Burya_Countries.md`, and `docs/game-rules/Countries_to_implement.md`. For every tracked manual portion, verify whether it remains human-operated at release; check the canonical sources for omissions and resolve any disagreement with the implemented behavior. Do not carry forward temporary or low-priority labels as manual requirements if the corresponding behavior was implemented.

Deliver `docs/game-rules/1910_MANUAL_OPERATOR_CHECKLIST.md` as the release-time operator checklist. Include only genuinely remaining human actions, with the mechanic/source, when the operator must act, and what they must do. Include intentional edge cases such as `Брати по короні` and still-deferred items; distinguish outside-bot actions from human approvals or choices handled through the bot. Verify the checklist against current code, imported data, and source text. Missing or contradictory entries hold final acceptance.

Only after this reconciliation passes should the history-hygiene/PR/merge gate proceed.

## History hygiene gate

Before PR:
- inspect the entire `features-for-1910` commit history;
- identify microcommit/tool noise;
- squash/reconstruct if needed;
- prove cleaned tree is identical;
- present the cleaned history to the user;
- only then open the PR.

Do not merge or deploy without user instruction.

---

# Planned dependency graph

```text
Phase 1  Multi-country ownership
   │
   ├──────────────┐
   ▼              │
Phase 2  Conditions/effects foundation
   │              │
   ▼              │
Phase 3  Deferred branches/approvals
   │
   ▼
Phase 4  Trigger v1
   │
   ├───────────────┐
   ▼               │
Phase 5  National Spirits
   │               │
   ▼               │
Phase 6  Economic/access primitives
   │               │
   ▼               │
Phase 7  Global 1910 rules
   │               │
   └──────┬────────┘
          ▼
Phase 8  Trigger v2
          │
          ▼
Phase 9  Country data import
          │
          ▼
Final Validation / Release Preparation Step 1
          │
          ▼
Independent acceptance → later refinement / UX session
          │
          ▼
Step: Last Low-priority review (manual until then)
```

The exact internal implementation within a phase may change if repository evidence supports a safer/simple design, but product behavior and phase acceptance boundaries must remain intact unless the user approves a material change.
