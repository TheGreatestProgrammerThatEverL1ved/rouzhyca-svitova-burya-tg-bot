# World Storm: 1910 - Game Rules for AI Agents

> Rules sources: the repository's base rules plus the supplied **“Зміни на бурю.md”** amendment for the 1910 setting. The newer amendment takes precedence where it changes the older rules. The text below is structured for AI-agent use; bot-scope annotations are repository instructions.

## How AI agents must read this document

This document describes the **whole game**, but the Telegram bot intentionally automates only part of it.

### The bot's intended scope

The bot is primarily a system for tracking and managing **resource flow and related game state**. It may support:

- country resources, production, spending, caps, and value changes;
- construction and other operations whose outcomes are expressed as resources;
- trade agreements and resource transfers;
- global numeric state when it needs to be stored or changed;
- Control Decisions, effects, and similar mechanics where the bot tracks usage and applies defined state changes;
- admin tooling for defining and applying such mechanics;
- recording outcomes that have already been decided by a Commander/moderator.

### What the bot must NOT decide by itself

A rule appearing in this document **does not automatically make it a bot feature**.

Unless a goal explicitly requires it, do not implement:

- selection or evaluation of battle tactics;
- automatic battle winner resolution;
- troop movement on a map, fronts, directions, or cities;
- evaluation of operational plans or strategy;
- judgment of whether a casus belli is valid;
- moderation of diplomacy, negotiations, alliances, or Major Crises;
- crisis speaker lists, timekeeping, or votes;
- final victory adjudication or decisions assigned by the rules to human Commanders;
- an attempt to encode every possible rule exception, because the Chief Commander's ruling may override the written rules.

If a human Commander has already decided a battle, event, or exception, the bot **may** record the resulting resource/state changes when that is part of the requested task.

### Policy for country- and session-specific mechanics

Do not hard-code logic for a specific country, a specific game session, or a one-off scenario.

Mechanics such as unique country effects, passive effects, global rules, special conditions, and similar exceptions should, where practical, be created and edited **dynamically through the bot's admin interface**.

JSON remains a persistence format, but **manual JSON editing must not be the required configuration workflow for these mechanics**. New designs should prefer bot-managed definitions persisted as structured state over country-specific source code.

### How to handle discrepancies

If this document, current code, tests, or persisted data disagree, do not silently change behavior. First establish whether the difference is legacy code, legacy configuration, intentional compatibility, or a real defect. Changing a game rule requires explicit evidence or instruction.

---

## I. Core premise

**World Storm: 1910** is a military-political game beginning in 1910 amid rising international tension. Each country's primary task is to complete its own national objective. A world war may emerge from play, but it is not automatically defined by the numeric Global Tension value.

**Bot relevance:** game context. Do not attempt to automate a complete political simulation.

## II. Turn structure

The game is turn-based. All participants have up to **15 minutes** for a turn. During that time they may plan strategy, negotiate alliances and trade agreements, plan military actions, and so on. Players then submit the results of their turn to the Commander. At the end of the turn, the Commander announces what happened in the world.

A turn has three phases:

1. **Start** - opening effects trigger, including factory income, production, and similar effects.
2. **Diplomatic phase** - negotiations.
3. **End** - the Commander publicly announces the results.

Diplomatic negotiations between countries are prohibited during the final phase.

**Bot relevance:** the bot may automate accounting for opening/end-of-turn state changes and resource flow. Diplomacy itself remains human-run.

## III. National Spirits and Control Decisions

Every country has:

- **National Spirits** - permanent bonuses that last for the whole game;
- **Control Decisions** - actions a country may use once per game by announcing them at the end of a turn.

A country may use no more than **one Control Decision per turn**. Some decisions have prerequisites that must be satisfied before they can be used.

**Bot relevance:** the bot may track availability/usage, evaluate formalized conditions, and apply defined resource/state changes. These mechanics should not require country-specific source code; they should be suitable for dynamic creation/editing through the admin UI.

## IV. Victory

The game runs for the number of turns established before the event and announced by the Commander.

- A country wins and receives **20 victory points** if it achieves the national goals listed in its country dossier.
- Every country receives **10 victory points** if world war did not occur during any turn of the game.
- If several games are played in one session, victory points are used to determine the overall winner.

**Bot relevance:** context unless scorekeeping is explicitly requested. Final victory adjudication is not a default bot responsibility.

## V. Resources

Every country has the following resources:

- 💰 **Finances**
- 🎉 **Happiness (%)**
- 🛠 **Factories** - cost 200 finances to build and produce +50 finances per turn
- 🏭 **Military factories** - cost 250 finances to build and produce +10 land-strength units per turn
- ⚓ **Shipyards** - cost 250 finances to build and produce +10 naval-strength units per turn
- 🪖 **Soldiers / land strength**
- ⛴ **Ships / naval strength**
- 🪨 **Iron**
- 🛢 **Oil**

Finances are generated by factories every turn and are needed for building factories, military factories, and shipyards, for trade agreements, and for spy operations.

Happiness represents how satisfied the country's citizens are. At 100% there are strong privileges; below 10% there are penalties. Happiness may also be a prerequisite for decisions and national goals.

Resource limits:

- land strength may not exceed the country's amount of iron;
- naval strength may not exceed the country's amount of oil.

**Bot relevance:** this is the core automation scope. Resources, production, spending, construction, and caps should be tracked consistently and covered by tests.

## VI. Trade agreements

Countries may exchange any resources **except**:

- military factories;
- factories;
- shipyards;
- happiness.

Examples of allowed agreements include iron for oil, oil for finances, or sending volunteers (free transfer of land strength).

Every trade agreement is announced publicly unless a National Spirit or unique country mechanic says otherwise.

**Bot relevance:** core automation scope. The bot may create, confirm, execute, and log resource transfers and support formalized exceptions represented as data/dynamic mechanics.

## VII. Spies

A spy operation costs **400 finances** and allows a country to learn the exact value of one selected resource belonging to another country. The country chooses whether to receive the information confidentially or make it public.

**Bot relevance:** if this mechanic is automated, the bot may deduct finances and reveal the stored resource value to the proper recipient. Do not invent additional espionage systems.

## VIII. Diplomacy

Countries may conduct a broad range of diplomatic activity. At the end of a turn, each country may make a public political statement.

A political statement costs **50 finances**.

During the diplomatic phase, countries may:

- hold confidential conversations;
- form blocs/alliances;
- issue demands;
- make agreements concerning the map;
- appeal to the Commander.

**Bot relevance:** primarily human gameplay. Do not build an automatic negotiation, alliance, or political-decision system without an explicit goal.

## IX. Global Tension

The game has a numeric **Global Tension (WT)** value that starts at 0.

Separately, the game has a global **`world_war`** state (0/1). It is maintained manually by an Admin. Global Tension, including reaching 100%, **must not automatically set `world_war`**.

### One-time consequences and live Global Tension rules

Each resource consequence below may fire **only once per game**. If Global Tension later decreases and rises again, an already-fired consequence does not repeat. If one change crosses several not-yet-fired thresholds, **all** fire in ascending order. Cost and political rules apply only while the current Global Tension meets their conditions.

#### Below 25% — relative peace

- Countries may not declare wars except where a Control Decision allows it.

#### 25% — diplomatic crisis

Once when the threshold is reached:

- all countries receive **−100 finances**.

While Global Tension is at least 25, countries may declare war if they have a valid *casus belli*.

#### 50% — international instability

Once when the threshold is reached:

- all countries receive **−15% happiness**.

While Global Tension is at least 50, inflation increases the base cost of every infrastructure object by **50 finances**. The increase switches off below 50 and returns if tension rises again.

#### 75% — global arms race

Once when the threshold is reached:

- all countries receive **−150 finances**;
- all countries receive **+20 soldiers** and **+10 ships**.

While Global Tension is at least 75, *casus belli* no longer increases Global Tension and the initiator of an artificial war loses only **10% happiness**.

#### 100% — Total War

> The supplied amendment mistakenly labels this threshold “world war”. The correct threshold name is **“Total War”**. It does **not** automatically define a world war; the Admin-managed `world_war` state is separate.

Once when the threshold is reached:

- all countries lose **3 factories**;
- all countries receive **+1 military factory**;
- all countries receive **−20% happiness**.

While Global Tension is at least 100, countries may declare wars without a *casus belli*.

**Bot relevance:** Global Tension is a global numeric variable. One-time resource consequences have persisted “already fired” state; if one change crosses multiple new thresholds, all must fire. Mandatory losses clamp resources at zero. Cost and political rules depend on current tension, so they turn off below their threshold and reactivate when it rises again. `world_war` is a separate Admin-managed global flag.

## X. Major Crises

Certain decisions or a high level of Global Tension may trigger a **Major Crisis**, putting the world on the brink of a major war.

Representatives of the countries then gather at the designated Major Crisis location. They may sign up for a speaker list, with priority given to the country whose actions caused the crisis.

- speaking time per speaker: **2 minutes**;
- default total crisis duration: **10 minutes**;
- it may be extended to **20 minutes** if **two thirds of the countries** listed for the crisis vote in favor.

**Bot relevance:** human moderation. The bot should not organize or resolve a Major Crisis unless explicitly requested; it may only store/change related numeric state when useful.

## XI. Wars

When a country declares war on another country, it approaches the military Commander and reports:

- its land and naval strength;
- selected tactics;
- operational plans and overall strategy.

The other side does the same. The military situation is updated each turn according to the Commander's decision.

A country allocates troops among directions/cities and selects tactics for each group. A better tactic may win even with fewer troops. If the tactics are equal in strength, numerical superiority decides the outcome. A sufficiently large military-strength advantage may still overcome a worse tactic.

Base casualties:

- winner loses **20%** of its force;
- loser loses **40%** of its force;
- some tactics modify these values.

### Artificial war declarations

For a war that is neither triggered by a Control Decision nor an historical war, the declaring country must present a justification (**casus belli**) to the Chief Commander.

If the Chief Commander accepts the casus belli as sufficient:

- the country loses **20% happiness**;
- Global Tension rises by **10%**;
- the country may begin the war.

### War duration

If a specific war lasts for more than **3 turns**, then starting on the **4th turn of that war** and on every following turn, the relevant country receives **−7% happiness**.

**Bot relevance:** this penalty should be applied automatically; players/admins should not have to count it manually.

**Bot relevance:** **do not automate battle resolution**. The bot does not judge tactics, strategy, fronts, casus belli, or winners. After a military/Chief Commander has made a ruling, the bot may be instructed to apply the resulting casualties or other resource/state changes.

## XII. Battle tactics

> **Context only for the bot.** These rules are used by players and military Commanders. Do not turn them into a battle engine unless a task explicitly asks for that.

### Land tactics

#### Frontal attack

- Relies on numerical strength and a direct assault.
- Beats: trench defense.
- Loses to: flanking maneuver.
- Casualty modifier: all casualties +5%.

#### Flanking maneuver

- Attacks from the sides/rear.
- Beats: frontal attack.
- Loses to: defense in depth.

#### Defense in depth

- Reserves, fortifications, artillery behind the front.
- Beats: flanking maneuver.
- Loses to: mobile breakthrough.

#### Mobile breakthrough (blitzkrieg)

- Armored spearheads and rapid deep penetration.
- Beats: defense in depth.
- Loses to: partisan tactics.
- Casualty modifier: winner +5%, loser +10%.

#### Partisan tactics

- Ambushes, sabotage, attrition.
- Beats: mobile breakthrough.
- Loses to: frontal attack.
- Casualty modifier: all casualties -5%.

#### Artillery barrage / bombardment

- Massed strike before battle.
- Beats: frontal attack.
- Loses to: flanking maneuver.

#### Trench defense

- Fortifications and a static defensive line.
- Beats: partisan tactics.
- Loses to: frontal attack.

#### Forced march

- Map speed becomes **2**, allowing movement through two provinces.
- Troop effectiveness **-50%**.

### Naval tactics

#### Line battle

- Classic “battleship versus battleship” engagement.
- Strong against: submarine warfare.
- Weak against: carrier attack.

#### Submarine warfare (wolf packs)

- Submarine attacks against convoys and heavy ships.
- Strong against: convoy/blockade.
- Weak against: line battle.

#### Carrier attack

- Air strikes launched from the sea.
- Strong against: line battle.
- Weak against: submarine warfare.
- Casualty modifier: all casualties +5%.

#### Convoy / blockade

- Escorting trade routes or cutting them off.
- Strong against: carrier attack.
- Weak against: submarine warfare.

## XIII. Commanders and moderation

The game includes Commanders who run and moderate play.

- The Chief and Vice Commanders announce events at the end of each turn and handle primary moderation.
- Military Commanders help countries conduct wars.
- Other Commanders help players with the rules.

The moderation team and Commanders may make operational changes to the rules to keep the game comfortable and to rebalance it in critical situations.

**The Chief Commander's ruling takes precedence over the written game rules and cannot be appealed.**

**Bot relevance:** do not try to replace human judgment with exhaustive automation. The bot is an accounting/management tool, not the final arbiter of the game.

## XIV. Resource development

A country may spend **100, 200, or 500 finances** in an attempt to develop resources in its territory. The amount of resource obtained is decided by the Commanders and depends on:

- the amount of finances invested;
- the specific country.

The outcome may yield a large or small amount of resources.

**Bot relevance:** the bot may deduct the investment and, after a Commander's ruling, record the resource gained. The bot should not determine the development result itself unless an explicit formalized algorithm is introduced.
