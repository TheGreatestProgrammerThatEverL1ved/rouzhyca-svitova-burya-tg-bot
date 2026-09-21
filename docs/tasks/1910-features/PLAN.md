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

Each phase should normally produce:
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

For every implementation phase:

1. reconstruct current state from repository docs/code;
2. establish the relevant test baseline;
3. implement **only that phase**;
4. add/update in-bot help for new non-obvious Admin/player functionality;
5. run focused tests;
6. run the full hermetic suite;
7. inspect the final diff;
8. update `docs/tasks/1910-features/STATUS.md` concisely;
9. stop for independent review.

Do **not** begin the next phase in the same autonomous run unless the user explicitly asks.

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

# Baseline before Phase 1

Accepted starting branch checkpoint:

`c75170d088edd252de0d65c9c3f77236a3d24683`

This checkpoint contains docs/specification only beyond `main`; no 1910 production implementation has started.

At the start of Phase 1, re-establish:
- full pytest baseline (historically 329 passing before 1910 feature code);
- architecture inventory;
- callback/command inventory;
- import/compile baseline;
- representative simulation digest.

If the current baseline differs, record why before changing production code.

---

# Phase 1 — Multi-country ownership and controller model

## Purpose

Replace the current single-country player assumption with the ownership/controller foundation required by all later approval and trade behavior.

This phase must solve ownership cleanly **before** branches/approvals depend on it.

## Required behavior

### Persistence/model
Support:

`player -> [countries]`

Migrate legacy `player["country"]` safely.

Choose one authoritative ownership representation and make reverse country-controller lookup derived/normalized rather than independently drifting.

The preferred direction is:
- player-controlled country IDs/names are canonical;
- country controller lists are derived/rebuilt/normalized compatibility indexes where existing code needs them.

If repository evidence strongly favors another single-authority representation, document it before implementation.

### Domain/application API
Introduce clear helpers/services for:
- countries controlled by player;
- controllers of country;
- player controls country;
- assign country to player;
- unassign one country;
- unassign all;
- delete-country cleanup.

Do not scatter raw `player["countries"]` lookups through Telegram modules.

### My Country
- 0 countries -> existing unassigned behavior;
- 1 -> direct country view allowed;
- >1 -> country selector first.

Country-specific flows must retain explicit selected-country context.

### Admin assignment UX
Admins must be able to:
- add another controlled country without replacing existing ownership;
- remove one controlled country;
- see all countries controlled by a player.

Provide in-bot help if the assignment workflow is no longer obvious.

### Trades
Starting a trade from a multi-country user:
- prompt origin country first;
- then target country.

The selected origin stays in the draft.

### Trade signatures
If one player controls both trade countries:
- their one signature action marks that player's signature on both controlled sides;
- all other required controllers still must sign.

### Control Decisions
One-Control-Decision-per-move remains **per country**, not per player.

A dual-country controller can still act for each country according to the rules of each country.

## Compatibility

Legacy single-country JSON must normalize without losing ownership.

Registration/config seeding must remain compatible with old `country` values while new persisted state uses the new model.

## Acceptance

Prove:
- legacy migration;
- 0/1/2+ country players;
- assignment/unassignment/reassignment;
- country deletion cleanup;
- My Country selector;
- trade origin selector;
- dual-controller trade signature;
- two countries controlled by one player remain independent for country-level decision limits;
- reload preserves ownership exactly;
- no regressions for normal one-country players;
- architecture/i18n/full suite pass.

## Stop

Do not build deferred approvals yet.

---

# Phase 2 — Generic condition and effect foundation

## Purpose

Create the generic state semantics later branches/triggers need before building their Telegram workflows.

This phase is deliberately lower-level and must remain country-agnostic.

## 2A. Structured conditions

Extend current conditions with a clear structured representation supporting:

- AND/all;
- OR/any-of;
- NOT;
- local numeric/resource comparisons;
- global comparisons;
- fixed foreign-country resource comparisons;
- acting-country war state;
- foreign-country `at war`;
- foreign-country `at war with`;
- current move comparisons;
- Control Decision history/use-count predicates.

Keep existing simple condition syntax working for compatibility where practical.

Do not create arbitrary Python/expression evaluation.

Complex new definitions should use explicit structured condition data.

### Decision-history semantics

Support:
- specific decision used;
- specific decision not used;
- use count comparison;
- used this move;
- relevant total count where required.

Use existing persisted decision history as the authoritative basis, extending it only where current information is insufficient.

## 2B. Generic effects

Preserve delta effects and add explicit exact assignment.

At minimum:
- resource/global delta;
- exact resource assignment.

Required example:
- `UNR.soldiers = 0`;
- `UNR.military_factories = 0`.

Assignment must be transactional with sibling effects and validated against normal resource schema rules.

Do not fake assignment with a huge negative number.

## 2C. Runtime effect context

Design effect/condition evaluation so later deferred resolutions can supply selected branch/target context without country-specific Python code.

Do not build the full branch Telegram UX in this phase.

## Admin help

Update condition/effect help to document only syntax/schema that actually exists after this phase, with copyable examples.

## Acceptance

Prove:
- legacy conditions still work;
- nested AND/OR/NOT;
- decision-history leaves;
- move leaves;
- foreign-war predicates;
- exact set operation;
- transactional rollback/failure behavior;
- JSON normalize/reload;
- no eval/arbitrary-expression path;
- Admin help matches implementation;
- full suite/architecture/i18n pass.

## Stop

Do not start deferred resolution UI/workflows.

---

# Phase 3 — Deferred resolution, branches, approvals and runtime selections

## Purpose

Implement the reusable persistent workflow for human decisions that occur after a source mechanic is already consumed.

Depends on:
- Phase 1 controller model;
- Phase 2 generic conditions/effects.

## Persistent resolution model

Represent enough state for:
- stable ID;
- source mechanic type/id/country;
- source move;
- available move;
- resolution type;
- branch/options;
- required responders;
- responder choices;
- selected runtime targets where applicable;
- success/failure result;
- pending/resolved lifecycle;
- resolution metadata/audit info.

The model must survive restart/reload.

Do not create parallel storage formats for Admin vs country vs player choices unless behavior genuinely differs.

## Next-move lifecycle

For a source Control Decision on move N:
- source is consumed on move N;
- deferred prompt becomes actionable on move N+1;
- it is not another Control Decision;
- branch-dependent effects wait for resolution.

## Player branch

All controllers of the acting country must confirm the same branch.

No majority vote.

Conflicting choices remain unresolved until reconciled.

## Country Approval

All controllers of the target country must approve.

One decline rejects.

## Admin Approval

- player-facing name remains `Admin Approval`;
- only SysAdmins can resolve;
- one SysAdmin response is sufficient.

No separate Main Commandant bot role.

## Rejection/failure

The source mechanic stays consumed.

- explicit failure branch -> apply it;
- otherwise -> no effects.

Do not persist a `Rejected by SysAdmins` decision state.

## Runtime selections

Add reusable selector support only for classification-approved automatic targets:
- one country;
- multiple countries;
- branch;
- own resource/extra-resource where explicitly required.

Do not automate targets marked manual in the tracker.

## Concurrency/idempotency

Must handle:
- repeated button clicks;
- two controllers responding near-simultaneously;
- reload while pending;
- duplicate resolution attempt;
- SysAdmin retry;
- country ownership changing while a request is pending.

Define controller snapshot vs live-controller semantics explicitly from repository evidence; if product behavior is ambiguous, ask before implementation.

## UX/help

Players need:
- pending request visibility;
- who still needs to respond;
- selected choice where safe;
- resolution result.

Admins need Help with:
- branch creation;
- country approval;
- Admin Approval;
- failure branch;
- next-move timing;
- controller unanimity;
- hot-fix by increasing allowed uses.

## Acceptance

Prove representative examples:
- simple two-branch decision;
- multi-controller unanimous branch;
- conflicting branch choices;
- country approval all-accept;
- one decline rejects;
- one SysAdmin Admin Approval;
- default failure;
- explicit failure branch;
- reload while pending;
- source decision remains consumed after rejection;
- no rejected-state field;
- runtime one/multi-target selections;
- no second-decision interference on source move;
- full suite/architecture/i18n pass.

## Stop

Do not build Trigger v1 in this phase.

---

# Phase 4 — Control Decision Trigger v1

## Purpose

Add durable Control-Decision-driven delayed/counted behavior while deliberately keeping persistent National Spirit/event automation out of v1.

Depends on:
- Phase 2 condition/effect primitives;
- Phase 3 deferred resolution model.

## Required v1 trigger sources

Only Control Decision lifecycle/history.

Support:
- N moves after decision use;
- check condition after N moves;
- apply effect if condition remains true;
- use/history counter predicates;
- next-move activation of deferred resolution;
- one-shot follow-up effects tied to a Control Decision.

## Architecture for v2

Trigger v1 must have a source/event abstraction that can later admit:
- National Spirit state;
- resource-change events;
- construction events;
- completed trades;
- World War flag changes;
- World Tension threshold events;
- war duration.

Do not expose those source types in v1 Admin UI yet.

Avoid a design where v2 means replacing every persisted v1 trigger definition.

## Idempotency

A trigger occurrence must not fire twice after:
- retry;
- reload;
- Next Move callback duplication;
- process restart.

Persist enough execution markers to prove one-time delivery.

## Admin UX/help

Admins need:
- create/edit/delete/enable trigger;
- source Control Decision;
- delay;
- condition;
- effect;
- branch/approval follow-up where supported;
- clear explanation that v1 is Control-Decision-focused.

## Acceptance

Use real generic mechanics, not country-specific code, to characterize examples such as:
- decision history prerequisite;
- delayed 3-move effect;
- delayed condition re-check;
- delayed branch/approval;
- missed duplicate firing after restart.

Run simulation/reload coverage plus full suite.

## Independent gate

Trigger v1 must receive independent PASS before Trigger v2 work can begin later.

## Stop

Do not implement National Spirit recurring triggers.

---

# Phase 5 — First-class National Spirits

## Purpose

Add durable named Spirit state required by corrected country mechanics and later Trigger v2.

## Spirit model

At minimum:
- stable ID;
- country;
- name;
- full description;
- active flag;
- optional generic static modifiers/effects/reference data.

Inactive is not deleted.

## Required behavior

- Admin create/edit/delete where safe;
- activate/deactivate;
- player country view displays active Spirits and descriptions;
- conditions may query Spirit active/inactive state;
- generic effects may activate/deactivate a Spirit;
- deactivation from Control Decisions works transactionally.

Required named-state examples include:
- `В чужій тіні`;
- `Голос знизу`;
- `Віденський контроль`;
- `За океаном`;
- `Шовкові кайдани`.

Do not add recurring/event Trigger-v2 semantics yet.

## UX/help

Admin panel needs understandable Spirit management and examples.

Players must see the full Spirit text including manual effects.

## Acceptance

Prove:
- CRUD/state;
- condition check;
- effect-driven activate/deactivate;
- reload;
- player rendering;
- Admin Help;
- no deletion when merely inactive;
- full suite/i18n/architecture pass.

## Stop

Do not implement Trigger v2 yet.

---

# Phase 6 — Economic/access primitives

## Purpose

Implement independent reusable 1910 accounting primitives that do not require Trigger v2.

## 6A. Cap-exempt units

Support persistent:
- cap-exempt soldiers;
- cap-exempt ships.

Rules:
- included in military strength/resource totals as defined by presentation;
- excluded from normal steel/oil cap consumption;
- untradable;
- hidden in UI when zero;
- visible/labeled when nonzero;
- safe through cap recalculation/reload.

Do not hack cap multipliers to simulate exemption.

## 6B. `can_trade`

Persistent per-country bool, default true.

When false:
- cannot start/send;
- cannot sign/accept for that country.

Admin editable.

USA starts false in imported 1910 data and becomes true at move 5 through a formalized mechanism implemented before import.

## 6C. Completed-trade counters

Expose completed bot trade history/counts generically for formal conditions/triggers.

Do not count political treaties.

## Acceptance

Prove:
- cap-exempt cap behavior;
- hidden-zero rendering;
- trade cannot transfer exempt pools;
- `can_trade` blocks origin and signature;
- Admin edit;
- reload;
- one-country/multi-country trade interaction;
- authoritative completed-trade count;
- full suite/i18n pass.

---

# Phase 7 — Global campaign rules for 1910

## Purpose

Implement the global automatic rules that are not country-specific.

Keep these as explicit global campaign rules rather than forcing them into Trigger v1.

## 7A. World Tension thresholds

Persist which thresholds have fired.

One-time:
- 25%;
- 50%;
- 75%;
- 100%.

If one state change crosses multiple unfired thresholds, fire all in ascending order.

Automatic effects:
- 25: all −100 finances;
- 50: all −15 happiness and permanent +50 base building/infrastructure cost;
- 75: all −150 finances, +20 soldiers, +10 ships;
- 100 `Total War / Тотальна війна`: all −3 factories, +1 military factory, −20 happiness.

Persistent political rule changes remain described/manual where the spec says so.

Do not set `world_war` automatically.

## 7B. `world_war` global flag

Admin-maintained 0/1 global variable.

Provide clear Admin labeling so it is not confused with the 100% `Total War` threshold.

## 7C. Long-war happiness

Add deterministic move-based war duration.

From the 4th active move of a war onward:
- apply −7 happiness per move to the participating countries according to the rulebook.

Existing timestamps remain for audit/compatibility, but wall-clock time does not determine move duration.

Prevent duplicate application on repeated Next Move/restart.

## Acceptance

Prove:
- each threshold exactly once;
- falling/rising tension does not refire;
- crossing multiple thresholds fires all;
- permanent +50 cost persists;
- `world_war` remains independent;
- war start move/reload;
- −7 begins on correct war move;
- one application per move;
- ended war stops penalties;
- full move progression/simulation/regression suite pass.

---

# Phase 8 — Trigger v2

## Purpose

Only after Trigger v1 has independent PASS and first-class National Spirits exist, extend the trigger engine to persistent/event-driven sources.

This phase occurs **before final country import** to avoid importing Trigger-v2 mechanics as temporary manual definitions and immediately migrating them.

## Required event/source families

Add only those needed by the audited 1910 mechanics, such as:
- National Spirit active state / recurring move tick;
- resource-change event/cumulative delta;
- construction-completed event/count;
- completed trade event/count;
- World War flag transition;
- persisted global/campaign event where required.

Do not create a universal event bus for hypothetical future use.

Reuse:
- Phase 2 conditions/effects;
- Phase 3 resolutions/branches;
- Phase 4 Trigger persistence/execution model.

## Known target mechanics

Must be sufficient to represent:
- Russia `Тюрма народів` recurring Spirit logic;
- Ottoman `Шовкові кайдани`;
- Britain deterministic `Імперська рівновага` thresholds;
- Greece automated `Діти Ерени` transition;
- Poland `Підтримка еліти`.

Manual parts remain manual.

## Migration

Existing Trigger-v1 definitions/state must remain valid or migrate explicitly and safely.

Do not duplicate v1 and v2 execution paths if one generalized engine can preserve v1 semantics cleanly.

## UX/help

Upgrade Trigger Help to explain the new sources and examples without exposing irrelevant internals.

## Acceptance

For each known Trigger-v2 target, prove the generic engine can express the automatic portion without named-country code.

Also prove:
- v1 trigger behavior unchanged;
- event idempotency;
- reload;
- branch reuse;
- no duplicate execution;
- full suite/simulation/i18n/architecture pass.

---

# Phase 9 — 1910 country data import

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

If an imported mechanic cannot be represented by accepted generic primitives, **HOLD** and ask/plan; do not hard-code it.

---

# Phase 10 — Low-priority review

## Purpose

Revisit, but do not automatically implement, the explicit low-priority board only after core system/import is stable.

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
Phase 10 Low-priority review
          │
          ▼
Final Validation
```

The exact internal implementation within a phase may change if repository evidence supports a safer/simple design, but product behavior and phase acceptance boundaries must remain intact unless the user approves a material change.
