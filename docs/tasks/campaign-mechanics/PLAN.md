# Campaign Mechanics Cleanup and Rebuild Plan

## Goal

Finish the refactor by removing session-specific mechanics that were encoded as source/config special cases, then restore the useful capability as a small, generic, admin-managed campaign-mechanics system.

The desired end state is:

- core resource/game-state behavior remains implemented explicitly in Python;
- campaign-specific bonuses, penalties, periodic effects, conditions, and supported modifiers do not require country-specific Python branches or manual JSON editing;
- authorized admins create and edit supported campaign mechanics through Telegram workflows;
- JSON remains the persistence format and R2 backup unit, but JSON is not the required configuration interface;
- the bot remains a resource/state-management tool, not a battle/tactics engine;
- no generic scripting/plugin/rules language is introduced.

Read and follow `AGENTS.md` and the bilingual game rules before gameplay-related changes:

- `docs/game-rules/GAME_RULES_EN.md`
- `docs/game-rules/GAME_RULES_UK.md`

## Current baseline

Task baseline: commit `aabc225b6948f1a10edbc7ea62df50913de74361` on `refactor-v2`.

The previous architectural refactor and repository-wide validation are complete. This is a separate, final bounded program of work focused on campaign-specific residue and its replacement.

## Hard constraints

1. **Keep human-editable JSON persistence.** New definitions may be stored in JSON, but normal administration must happen through the bot rather than manual JSON edits.
2. **Do not expand bot scope into tactical/battle adjudication.** Wars may remain as bookkeeping/state for resource mechanics and conditions; do not implement combat resolution, tactics, map movement, casus-belli judgment, or Commander decisions.
3. **Preserve unrelated behavior.** Trades, resources, construction, caps, Control Decisions, registration, roles, localization, persistence, R2, notifications, and other existing features must not change silently.
4. **Intentional removals in Phase 1 are approved behavior changes.** The legacy Global Rules and legacy Passive Effects behavior described below may be removed rather than preserved. Do not preserve obsolete campaign behavior merely because characterization tests exist for it.
5. **No arbitrary user code or scripting language.** Do not add Python snippets, eval, plugins, event buses, command buses, general-purpose expression languages, or nested workflow engines.
6. **Prefer a small fixed vocabulary of reusable mechanics.** Add a new primitive only when a real required mechanic cannot be represented cleanly by existing primitives.
7. **Do not create country/session-specific source branches.** No `if country == ...`, named one-off rule handlers, or scenario-specific Python modules.
8. **Avoid unrelated framework, dependency, Python, deployment, and persistence changes.**
9. **Keep each phase independently reviewable.** Do not begin later phases early unless needed for correctness of the current phase.
10. **No unnecessary code or architecture.** Follow the repository rule that every abstraction/helper/module must have a concrete purpose.

## Current problem

The repository currently mixes genuine reusable mechanics with prior-session special cases.

### Legacy Global Rules

The `rules` structure looks data-driven but its behavior is actually implemented by named Python branches such as `double_money_on_full_happiness` and `broadcast_standard_trades`. Adding an arbitrary JSON rule does not create new behavior unless Python knows that exact rule name.

This is configuration-shaped hard-coding and should not be the future extension mechanism.

### Legacy Passive Effects

The current passive-effect schema supports fixed fields such as scope, countries, move interval/range, resource/global changes, `per_resource`, and `per_building`. It is seeded/fallback-capable from checked-in config and has a large Telegram editor inside `admin_rules.py`.

This implementation should be removed rather than generalized in place. The useful capability—scheduled conditional state changes—will be rebuilt with simpler explicit semantics.

### Country modifiers

Some modifier keys represent real supported calculation points, including production, construction cost, and caps. These are legitimate core capabilities.

However, the current admin UI can accept arbitrary modifier keys even though arbitrary keys are not consumed by the domain. The future UI must expose only supported capabilities instead of allowing inert values that merely look configurable.

### Control Decisions

Control Decisions already contain useful generic primitives: conditions, local resource changes, cross-country resource changes, global changes, usage limits, and state/history. Their pure condition/effect behavior should be reused rather than duplicated.

## Target architecture

Maintain a clear distinction between two categories.

### Core mechanics

Core mechanics are stable capabilities of the bot and remain explicit Python behavior, for example:

- resource storage and adjustments;
- standard production;
- construction/purchases;
- resource caps;
- trades;
- Control Decisions;
- move progression;
- global numeric variables;
- admin bookkeeping operations;
- supported calculation modifiers.

### Campaign mechanics

Campaign mechanics are definitions that vary between game sessions and should normally be admin-configurable without code changes, for example:

- apply +100 money every two moves to selected countries;
- apply a resource penalty between moves 3 and 7;
- change a global variable on a schedule;
- apply an effect only when a resource/global condition passes;
- apply one of the explicitly supported production/cost/cap modifiers to selected countries under supported conditions.

The implementation should support only the reusable primitives the bot actually needs.

A suitable vocabulary is expected to stay close to:

- **targets:** one country, selected countries, all countries;
- **conditions:** safe resource/global comparisons and existing relevant bookkeeping conditions;
- **actions:** resource deltas, cross-country resource deltas where justified, global-variable deltas;
- **timing:** enabled state, start move, optional end move, every N moves;
- **modifiers:** an explicit catalog of supported calculation modifiers.

Do not treat this list as a requirement to build every combination immediately. Each phase should implement only what its acceptance criteria require.

---

# Phase 1 — Remove legacy campaign mechanics

## Purpose

Delete the misleading/obsolete Global Rules and Passive Effects systems so later work starts from a clean core rather than layering a second engine over the first.

This phase is intentionally destructive to those two legacy feature families. It is not a behavior-preservation migration for them.

## Required work

### Remove legacy Global Rules

Remove the active Global Rules feature end-to-end, including as applicable:

- `RuleConfig` and rule parsing/config defaults;
- checked-in `config.json` rule examples/defaults;
- `rules` bootstrap/seeding/fallback ownership;
- runtime `rules` access that exists solely for this feature;
- `RULE_DEFINITIONS` and Global Rules Telegram admin workflows;
- `admin:rules` routing and Admin Panel entry;
- named rule interpretation such as `double_money_on_full_happiness`;
- the `broadcast_standard_trades` named-rule switch;
- tests/localization/docs that exist only for the removed system.

After removal, normal standard-trade behavior should remain the ordinary product behavior; do not replace the old rule switch with another hidden campaign flag.

### Remove legacy Passive Effects

Remove the active legacy Passive Effects feature end-to-end, including as applicable:

- passive-effect config models/parsers/serializers used solely by the legacy system;
- checked-in passive-effect examples/defaults;
- config fallback/bootstrap behavior;
- runtime `passive_effects` fallback/ownership;
- move-resolution application of the old passive-effect schema;
- passive-effect result/broadcast plumbing that has no remaining purpose;
- the old admin Passive Effects editor and `admin:passive_effects` routing;
- `per_resource` and `per_building` legacy semantics;
- tests/localization/docs that exist only for the removed system.

### Legacy persisted JSON

Old databases may still contain `rules` and `passive_effects` keys.

The bot must not crash or accidentally reactivate removed behavior when such keys are present. Prefer the smallest safe compatibility behavior. They may be ignored/preserved as inert legacy data or removed by an existing normalization path if that is clearly safe. Do not create an elaborate migration framework solely for these obsolete fields.

### Preserve core mechanics

Do not remove or redesign merely because they are nearby:

- resource caps;
- global variables;
- Control Decisions;
- wars as bookkeeping/state;
- supported country modifiers;
- deals;
- tradable/extra/disabled resources;
- move progression itself;
- standard production/construction/trade behavior.

### Structural cleanup allowed in this phase

Because `bot/telegram/admin_rules.py` currently mixes modifiers, resource caps, Global Rules, and Passive Effects, removing the latter two may justify splitting the remaining real responsibilities if doing so makes the resulting code materially clearer.

Do not split files merely to hit a size target. A sensible outcome may be focused modules such as `admin_modifiers.py` and `admin_resource_caps.py`, but derive the minimal final structure from the actual remaining code.

## Phase 1 done when

- no active Global Rules UI/runtime/domain behavior remains;
- no active legacy Passive Effects UI/runtime/domain behavior remains;
- `double_money_on_full_happiness`, `broadcast_standard_trades` as a rule, `per_resource`, and `per_building` are not active campaign mechanisms;
- checked-in config no longer seeds prior-session Global Rules/Passive Effects;
- old JSON containing those keys can still be loaded safely without activating them;
- resource caps, Control Decisions, global variables, standard production, construction, trades, roles, localization, persistence, and R2 behavior still pass their relevant tests;
- no live external services are contacted by tests;
- the full hermetic suite passes after tests for intentionally removed features are deleted/replaced appropriately;
- the final Phase 1 diff contains no implementation of the replacement Campaign Effects system.

---

# Phase 2 — Consolidate reusable condition/effect primitives

## Purpose

Create one small pure-domain implementation for reusable conditions and state changes before introducing a second consumer.

## Required work

Use the existing Control Decision domain behavior as the starting evidence. Remove meaningful duplication between `domain/decisions.py`, Telegram/admin condition parsing/evaluation, and future effect needs.

The shared pure behavior should cover only primitives already justified by real use, such as:

- normalizing/evaluating supported conditions;
- local resource deltas;
- global-variable deltas;
- cross-country resource deltas if still required by Control Decisions;
- safe projections/validation needed to prevent invalid state.

The final module/name is an implementation choice; `bot/domain/effects.py` is a possible shape, not a requirement.

Do not introduce a generic scripting engine.

## Phase 2 done when

- Control Decisions use the shared pure primitives without behavior regression;
- Telegram adapters no longer carry duplicated authoritative condition/effect logic where the domain already owns it;
- the primitives have no Telegram/database/storage/config/environment dependencies;
- focused tests cover the shared behavior;
- no Scheduled/Campaign Effects UI is implemented yet;
- full hermetic suite passes.

---

# Phase 3 — Add dynamic Scheduled Campaign Effects

## Purpose

Restore the useful part of Passive Effects as a cleaner generic feature that admins can create/edit/delete entirely through the bot.

## Minimum supported model

A Scheduled Campaign Effect should have explicit, validated fields sufficient for the current game needs:

- stable ID/internal identity;
- human-readable name;
- enabled/disabled state;
- target: one, selected, or all countries, and/or global-only actions as appropriate;
- schedule: every N moves, start move, optional end move;
- zero or more supported conditions;
- resource changes;
- global-variable changes.

Do not reintroduce `per_resource`, `per_building`, arbitrary modifier bags, or named Python rule handlers.

Definitions should be persisted as structured JSON state through the Database/persistence boundary.

## Admin workflow

Provide a usable Telegram admin lifecycle:

- list effects;
- create effect through a guided flow;
- preview before saving;
- view details;
- enable/disable;
- edit supported fields;
- delete with confirmation;
- handle expired/stale callback state safely.

Manual JSON editing must not be required.

## Runtime

Move progression should apply eligible Scheduled Campaign Effects through pure/domain logic and one application/persistence transition, preserving existing atomicity semantics.

Effect outcomes may be included in move summaries if useful and already justified by product behavior, but do not rebuild large broadcast machinery merely for parity with the deleted legacy implementation.

## Phase 3 done when

- an admin can create, edit, enable/disable, and delete Scheduled Campaign Effects without editing JSON;
- one/selected/all-country targeting works;
- schedule start/end/every-N semantics are deterministic and tested;
- supported conditions work through the shared domain primitives;
- resource/global changes apply correctly and atomically on move progression;
- definitions survive JSON round-trip/restart;
- invalid definitions are rejected clearly;
- no country/session-specific Python code is required to create a new effect;
- full hermetic suite passes.

---

# Phase 4 — Make supported modifiers explicit and optionally conditional

## Purpose

Keep useful country modifiers while removing the misleading ability to create arbitrary inert modifier keys, then add only the generic conditional-modifier capability actually needed for campaign bonuses/national-spirit-like effects.

## Required work

### Supported modifier catalog

Define one authoritative catalog of modifier capabilities that the domain really consumes, such as current production, construction-cost, and cap multipliers.

Admin UI must select from supported capabilities rather than accept arbitrary modifier names.

Do not expose a modifier in the UI unless domain behavior consumes it.

### Conditional campaign modifiers

If repository/game evidence confirms the need, allow a campaign definition to apply a supported modifier to selected/all countries under supported conditions.

Example conceptually:

- target: all countries;
- condition: `happiness >= 100`;
- modifier: factory production;
- multiplier: `2.0`.

This replaces cases such as the old named `double_money_on_full_happiness` rule without hard-coded rule names.

Use the smallest model that integrates cleanly with the Scheduled Effect/shared-condition architecture. Do not build arbitrary mathematical transformations or priority engines.

## Phase 4 done when

- arbitrary unsupported modifier keys cannot be created through normal admin workflows;
- every exposed modifier maps to a real domain calculation point;
- required conditional modifier behavior is generic and data-driven, if implemented;
- no named campaign rule branches are reintroduced;
- existing legitimate country modifier behavior remains compatible or is deliberately migrated with tests;
- full hermetic suite passes.

---

# Phase 5 — Integration and admin cleanup

## Purpose

Clean the remaining integration seams after the replacement features exist, without opening another broad refactor campaign.

## Required work

Review and simplify:

- Admin Panel organization for resources, countries, campaign mechanics, and game state;
- obsolete callbacks, locale strings, helpers, config fields, imports, and tests from the removed systems;
- ownership of modifier/cap/effect Telegram workflows;
- runtime/config fallbacks that no longer serve a purpose;
- example/config/database documentation so it reflects the actual control plane.

A full visual redesign of the Admin Panel is not required. Improve grouping only where it materially improves usability or removes confusing obsolete entries.

## Phase 5 done when

- no dead Global Rules/legacy Passive Effects residue remains;
- campaign mechanics have clear admin entry points;
- remaining admin modules have coherent responsibilities;
- docs/config examples describe the current architecture rather than old mechanisms;
- full hermetic suite passes;
- Final Validation is the only remaining task.

---

# Final Validation

Perform a repository-wide validation only after Phases 1–5 are accepted.

At minimum verify:

- old Global Rules code and named rule branches are gone;
- old Passive Effects implementation, `per_resource`, and `per_building` campaign behavior are gone;
- no obsolete config defaults silently recreate them;
- old persisted JSON can load safely;
- Campaign Effects full CRUD works through Telegram with no manual JSON requirement;
- definitions survive current JSON/R2 persistence flows through fakes;
- targeting, schedules, conditions, resource changes, global changes, enable/disable, and deletion work;
- supported modifiers are explicit and actually consumed;
- Control Decisions still work;
- normal production, construction, caps, trades, resources, roles, localization, notifications, and unrelated callbacks are unchanged unless explicitly approved;
- bot application construction remains hermetic;
- domain/application dependency direction remains clean;
- full test suite, compile/import/annotation checks, dependency checks, and diff checks pass;
- no live Telegram, R2, Heroku, or other external services are contacted.

Fix only concrete defects found by final validation. Do not use Final Validation for opportunistic redesign.

When the task is fully complete and reviewed, delete this task directory (`docs/tasks/campaign-mechanics/`) unless the documents have become genuinely durable product documentation. Git history retains the execution record.
