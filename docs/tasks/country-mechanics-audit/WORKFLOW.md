# Country mechanics implementation workflow

This is the current workflow for turning the country dossiers into maintainable bot data and generic mechanics.

## Non-negotiable ambiguity rule

At **every future step**:
- if source wording, classification, game behavior, implementation semantics, or UX behavior is ambiguous, **stop and ask the user before writing or implementing it**;
- do not silently infer missing effects;
- do not “clean up” game design by invention;
- preserve manual/political/combat text even when the bot does not automate it.

## Workflow

### 1. Create durable audit/tracking files — DONE
Created the country-mechanics audit workspace in the repository.

Artifacts include:
- `PLAN.md`
- `STATUS.md`
- `QUESTIONS.md`
- `INVENTORY.md`
- `CLASSIFICATION.md` (superseded initial pass)
- `RECONCILIATION.md`
- `SOURCE_CORRECTIONS.md`
- `TODO_LOW_PRIORITY.md`
- `MANUAL_MECHANICS.md`

### 2. Analyze the complete uploaded country dossier — DONE
- Full `Svitova_Burya_Countries.md` reviewed.
- 18 countries/factions reviewed.
- 247 level-3 Control Decision/National Spirit/Unique Mechanic headings audited.
- Current generic engine checked against the source.

### 3. Ask classification/context questions — DONE
Questions covered:
- Global Tension / World War;
- map/combat boundaries;
- timers/triggers;
- conditions;
- cap-exempt units;
- branches/approvals;
- National Spirits;
- trade/treaty behavior;
- unique country systems;
- manual vs automatic boundaries.

### 4. User answers and policy reconciliation — DONE
All material clarification rounds have been recorded.

### 5. Classify every mechanic — DONE
Each mechanic/effect/condition has been reconciled as:
- automatic/currently representable;
- automatic after generic bot feature work;
- mixed automatic/manual;
- permanent manual;
- temporary manual until Trigger v2/low-priority work;
- in-bot human approval/choice.

### 6. User confirmation/final corrections — DONE
Latest corrections include:
- 1910 timeline;
- Total War at 100% WT;
- separate Admin `world_war` flag;
- one-time WT triggers;
- source typo/grammar fixes;
- revised country effects;
- Trigger v1/v2 direction;
- SysAdmin-only Admin Approval;
- final manual/automatic decisions.

### 7. Final manual-only cross-check and tracker — DONE
`MANUAL_MECHANICS.md` now tracks:
- permanent outside-bot handling;
- temporary manual mechanics;
- low-priority deferred mechanics;
- Admin/country approval conditions;
- manual portions of mixed mechanics.

The old task “figure out the Austria-Hungary problem” is **removed**. The product behavior is already decided:
- one player may control multiple countries;
- ownership becomes `player -> [countries]`;
- `My country` first asks which controlled country to open;
- trades first ask which controlled country is sending;
- a player controlling both trade sides satisfies both of their controlled-side signatures;
- Control Decision branches and country approvals require only one current controller response, with a SysAdmin fallback while the country has zero controllers; trade signatures remain separate;
- Austria-Hungary and Hungary keep independent Control Decision slots. Under resolved Q2, the `Брати по короні` Austria-dominant conflict rule is manual: if selections conflict, the human game operator reverts Hungary's selection. No country-specific voting, priority role, or coupled-slot automation is required.

### 8. Create corrected canonical `Svitova_Burya_Countries.md` — DONE
Add the original country dossier to the repository as a corrected canonical version.

It must:
- preserve every country, description, National Spirit, Control Decision, unique mechanic and manual effect;
- fix grammar, punctuation, formatting and heading syntax;
- apply all explicit corrections from `SOURCE_CORRECTIONS.md`;
- use corrected names such as `Реконструкція флоту` and `Голос знизу`;
- split `Арсенал демократії` and `За океаном` into separate spirits;
- make Greece decision 5 a real separate heading;
- apply the revised Hungary `Мадяризація`;
- preserve intentionally empty Belgium decisions 12/13;
- remove/rephrase only content explicitly approved for removal/change;
- **not** erase manual effects just because they are not implemented by the bot.

Before writing any uncertain correction, ask the user.

**Completed artifact:** `docs/game-rules/Svitova_Burya_Countries.md`
- 18 country/faction sections preserved;
- 249 level-3 headings after fixing the two known structural issues;
- all frozen source corrections applied;
- manual/political/combat effects preserved in descriptions;
- Belgium decisions 12/13 intentionally remain empty.

### 9. Create `Countries_to_implement.md` for coding agents — DONE
Created the agent-facing implementation specification at `docs/game-rules/Countries_to_implement.md`, derived from the corrected dossier + final reconciliation.

It must explain:
- exactly which effects are automated and which stay manual;
- how mixed effects are represented;
- Admin Approval / country approval / player-branch lifecycle;
- next-move resolution semantics;
- single-responder live-controller semantics and zero-controller SysAdmin fallback, distinct from trade signatures;
- failure branches and default failure behavior;
- no persistent “Rejected by SysAdmins” state;
- multi-country ownership;
- Trigger v1 and future Trigger v2;
- National Spirit state;
- WT one-time triggers;
- long-war automatic happiness penalty;
- `can_trade`;
- cap-exempt troops/ships;
- exact resource assignment;
- richer conditions (NOT / OR / any-of / decision history / foreign-country war predicates);
- source corrections and intentionally empty/unknown effects;
- low-priority/deferred work.

Engineering instructions in that file must explicitly require:
- OOP/domain objects for stateful mechanics where they improve clarity (for example Branch/Resolution, Trigger, National Spirit, controller ownership), without unnecessary inheritance/framework abstraction;
- clean responsibility boundaries consistent with the current domain/application/telegram/storage architecture;
- readable, typed, testable code;
- no country-specific hard-coded branches where data-driven generic mechanics can represent the rule;
- simple APIs and maintainable persistence;
- backwards-compatible JSON normalization/migration;
- strong hermetic regression tests;
- clear in-bot Admin/SysAdmin help for every non-obvious feature;
- examples showing Admins how to configure/use Branches, Triggers, approval workflows, National Spirits, conditions, cap-exempt resources, etc.;
- user-facing descriptions must still contain manual effects even when the engine ignores them.

If implementation semantics are ambiguous while writing this spec, ask the user first.

### 10. Build the implementation roadmap from `Countries_to_implement.md` — DONE
The dependency-driven implementation roadmap now lives at `docs/tasks/1910-features/PLAN.md`.

Expected dependency families:
1. multi-country ownership/permissions and country selection UX;
2. reusable deferred resolution/branch/approval infrastructure;
3. condition grammar/history extensions;
4. Control Decision Trigger v1, explicitly designed for future v2;
5. named National Spirit objects/state;
6. cap-exempt units;
7. `can_trade`;
8. exact resource assignment;
9. WT one-time thresholds + persistent unlocked rules;
10. automatic long-war happiness penalty;
11. any additional generic primitives proven necessary by the corrected dossier.

Do not implement low-priority tasks opportunistically.

### 11. Implement in bounded phases with independent review — NEXT
For every phase:
- establish baseline;
- implement only the bounded generic capability;
- add Admin/user help;
- add focused tests;
- run full hermetic tests;
- independently review before moving forward.

Do not import all countries while the generic foundation is unstable.

### 12. Import the corrected country data
After the required generic mechanics are stable:
- create/import all country resources;
- extra resources;
- Control Decisions;
- National Spirits;
- conditions;
- branches;
- approvals;
- manual descriptions;
- special flags/configuration.

The corrected `Svitova_Burya_Countries.md` is the human-readable canonical source; `Countries_to_implement.md` explains bot semantics.

### 13. Trigger v2
Only after Trigger v1 is proven stable:
- replace/extend v1 cleanly;
- support National Spirits and persistent/event-driven mechanics;
- automate the items marked TEMP MANUAL → Trigger v2;
- preserve v1 behavior/data or migrate it explicitly.

Trigger v1 must be designed from day one so v2 is an extension/replacement, not a rewrite caused by avoidable architecture mistakes.

### 14. Revisit low-priority to-do
Review `TODO_LOW_PRIORITY.md` only after core mechanics/data are stable.

Currently includes:
- Russia construction/infrastructure purchase limit;
- possible Serbia `Сербський націоналізм` automation;
- possible Serbia `Порохова бочка` automation.

### 15. Final country-system validation

After normal full-system validation is green, run the **Final high-end refinement pass** using the best coding/reasoning model available at that time (current preference: GPT-6 Astra at XHigh, or Max if appropriate; use a stronger model if one is available). This is a repository-wide maintainability/correctness review and refactor gate, not a place to add new gameplay scope. Re-run full validation after refinements and obtain independent PASS before final history cleanup/PR.
Perform:
- source-to-database completeness check;
- manual-effect description preservation check;
- EN/UK/i18n checks where relevant;
- permission/multi-country tests;
- branch/approval concurrency tests;
- Trigger tests;
- full 25-country/50-player simulation extensions if needed;
- persistence/reload/R2 isolation;
- Admin discoverability/help audit;
- complete hermetic suite.

After the refinement pass receives independent PASS, perform a final manual-mechanics reconciliation before history cleanup/PR. Compare the implemented bot and imported data with `MANUAL_MECHANICS.md`, `Svitova_Burya_Countries.md`, and `Countries_to_implement.md`. Produce `docs/game-rules/1910_MANUAL_OPERATOR_CHECKLIST.md` containing only the actions and mechanic portions that still require human operation at release, including intentional edge cases and deferred work. Remove tracker items that became automated, and distinguish outside-bot actions from in-bot human approvals. Verify each checklist entry against current behavior and source text; unresolved discrepancies hold final acceptance.

Only after this reconciliation and independent PASS should the new country system be considered ready for live testing.
