# Country mechanics audit — inventory

Source: uploaded `Svitova_Burya_Countries.md`
- Rendered source lines: 2,961
- Source SHA-256: `d6df71739dcfb74547aefd5cc4d82228c47fe70715eb831d322da2eef47d7b53`
- Country/faction sections: 18
- Level-3 Control Decision / National Spirit / Unique Mechanic headings: 247

## Internal classification counts

Across the 247 level-3 headings:
- **72** — fully representable by the current generic engine.
- **64** — BOT+ only.
- **64** — MANUAL only.
- **47** — mixed BOT+ + MANUAL.

Additional `## Унікальна механіка` section roots without independent `###` items were also audited (Belgium, UNR, Poland, Italy, etc.).

The user-facing surfaced list lives in `CLASSIFICATION.md`. Items that are fully representable are deliberately absent there.

## Current generic-engine capability matrix

### Control Decisions — already generic
- name/description;
- enabled state;
- lifetime max uses;
- acting-country resource and extra-resource deltas;
- fixed named other-country resource deltas;
- global-variable deltas;
- ANDed current-state conditions using numeric comparisons, local resources, global variables, fixed foreign-country resources, `at war`, and `at war with <country>`.

### Scheduled Campaign Effects — already generic
- integer resource/global deltas;
- fixed `start_move / end_move / every_moves` schedules;
- fixed one/selected/all country targets;
- current numeric/global/war conditions.

### Conditional Campaign Modifiers — already generic
Only:
- factory production;
- military-factory production;
- shipyard production;
- division-cap multiplier;
- ship-cap multiplier;
- factory cost;
- military-factory cost;
- shipyard cost.

### Resources/caps — already generic
- arbitrary extra resources;
- fixed min/max caps and per-resource ratio caps;
- division/ship cap multipliers;
- standard building purchase cost modifiers;
- disabled standard production resources.

## Frozen BOT+ direction

The audit established the following generic additions as the likely implementation set:
- next-move deferred approval/adjudication/player-choice resolution;
- single-responder Control Decision branches and Country Approvals, using live ownership and a zero-controller SysAdmin fallback (not trade-style unanimity);
- runtime one/multi-country and own-resource target selection;
- NOT / OR / any-of, decision-history and foreign-war conditions;
- event-history triggers and relative timers/cooldowns/deadlines;
- named National Spirit state;
- construction locks/quotas;
- per-move decision/action capacity;
- cap-exempt soldiers/ships;
- selected exchange/deal extensions;
- absolute resource set operations where source explicitly requires them.

## Manual boundary

Do not automate:
- map/territory/province/colony/port state;
- combat efficiency, battle result/loss/movement/front mechanics;
- political effects (casus belli, guarantees, treaty politics, protests/vetoes, bloc changes, etc.);
- political treaty counters;
- trade-route/sea-access enforcement;
- country-specific extra production yields;
- temporary production shutdowns;
- France's World Lender lifecycle for now;
- random/Commander-created events.

## Source anomalies preserved

- Greece decision 5 `Французька військова місія` is embedded inside decision 4 in the source; audit treats it as a separate Control Decision.
- Germany decision 16 `Гетьманат Скоропадського` says `УНР: 15% щастя` without an explicit sign; classification does not invent one.
- Undefined-effect decisions remain valid no-effect decisions.

No production mechanic is implemented by this audit.
