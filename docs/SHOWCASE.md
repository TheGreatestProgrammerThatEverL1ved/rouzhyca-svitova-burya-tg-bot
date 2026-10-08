# Fictional Showcase campaign

Showcase is a shared live demonstration mode for the whole bot. Its versioned
source is [data/seeds/showcase.json](../data/seeds/showcase.json), a complete
pristine snapshot independent of `config.json` and the 1910 campaign. Runtime
progress lives only in `data/showcase_database.json`. No fictional registered
players, real Telegram IDs, completed trades, Decisions, opening facts or wars
are planted in the source. Actual demonstrators register normally and Admins
assign their countries. Later entry retains progress; confirmed Showcase Reset
restores the pristine source, saves `data/showcase_backups/` and keeps SysAdmins.

## World and starting balance

Six independent societies negotiate around enchanted observatories, spell
engines, living libraries, harbours, archives and island beacons. Text is bilingual
EN/UK; the normal bot UI and Help use the user's language. Commanders retain
combat, maps, diplomacy/treaties, asylum and victory adjudication. The seed does
not claim its narrative goals are automatically checked.

| Faction | Identity and demonstration focus |
| --- | --- |
| Aurorian Crown 🌅 | Dawn academies; next-move civil/guardian branch, opening ceremony, war start/end Triggers |
| Ember Republic 🔥 | Spell forges; country → SysAdmin approval, construction counter, disabled shipyards |
| Verdant Concord 🌿 | Living libraries; select a foreign target, recurring Spirit mana, peace-time conditional production |
| Tidebound League 🌊 | Navigator guild; a delayed grant and completed standard-trade counter |
| Umbral Principality 🌘 | Sealed archives; trade initially blocked, Decision opens trade and deactivates Spirit |
| Lumen Free Isles ✨ | Beacon fellowship; WT threshold response, scheduled aid, dormant Spirit activated by World War |

Each starts with money 1200, happiness 70, factories 4, divisions 8, ships 3,
steel 30, oil 20, mana 20 and influence 10. Most have military factories 2 and
shipyards 1; Ember has 3/0 and Tidebound 1/2, preserving total industry. Each has
2 exempt divisions and 1 exempt ship. Happiness has fixed bounds 0–100; mana
0–60. Global regular-unit caps depend on steel/oil, while exempt units remain
separate. Active faction Spirits give a modest 1.1 production multiplier; Verdant
also has a 1.2 conditional factory multiplier while World War is 0. These are
illustrative starting budgets, not a claim of competitive playtesting.

## Operator walkthrough

1. SysAdmin → Showcase Mode → Switch to Showcase → Confirm. Check **Active
   database: Showcase**. The switch expires drafts/buttons and rebinds trade timers.
   Use Help to review whole-bot scope and local-only persistence. Normal and Testing
   keep their own state. No Showcase R2 restore/mirror exists.
2. Have real participants use `/start`, choose EN/UK and register. Assign factions
   through the ordinary Admin country assignment workflow. The source contains
   no preassigned players; a single demonstrator may control several factions.
3. Inspect My Country: bilingual lore/goals, mana/influence, fixed caps, separate
   exempt strength, effective Spirit/conditional modifiers and infrastructure.
   Purchase a building and a Deal. Every faction has a finite mana-crystal Deal
   (25 money → 5 mana, maximum two per move) and an unlimited volunteer Deal
   (40 money → 2 exempt divisions). Try the finite limit or mana cap and Ember's
   disabled shipyards; rejection must leave payment untouched.
4. Decision 1 for any faction spends 30 money and grants 5 mana/3 happiness; it
   is repeatable. Decision 2 requires and spends 10 mana to add one factory,
   once only. Select a Decision and advance the move through the usual Admin
   confirmation. “Immediate” top-level effects run at successful consumption,
   not when the selection button is pressed. Production uses ordinary engine
   rules; actual regular strength remains capped.
5. Select Aurorian Decision 3: on the next move choose civil observatories
   (+80 money) or volunteer guardians (+4 exempt divisions). One current
   controller response resolves it; repeat/stale buttons cannot pay twice.
6. Select Ember Decision 3: Verdant's current controller accepts or declines,
   then a SysAdmin accepts or declines the engine's `admin_approval` stage.
   Terminal acceptance grants Ember 6 steel and Verdant 3 mana. Admin approval
   in this engine is a SysAdmin response scope, not a new role. No treaty or
   combat outcome is adjudicated. Decline applies no rewards.
7. Select Verdant Decision 3: select one other faction in the pending request,
   then confirm. It spends 5 mana and gives the bound country 5 influence.
   Saved proposals survive navigation/reload; mutation checks targets and revision.
8. Select Tidebound Decision 3: gain 2 influence at consumption in move N; the
   Trigger's `delay_moves: 2` grants 40 money on entering N+2. For N=1, consumption
   enters move 2 with a pending occurrence; entering move 3 dispatches the grant.
   Loading never replays it. Verdant's active Spirit grants 2 mana on entering
   moves 2, 4, … . Lumen scheduled aid grants 2 mana when processing moves 2–4,
   every move, only while `global.world_war == 0`.
9. Try an Umbral trade while its ports are sealed: blocked. Consume Umbral
   Decision 3 to open ordinary trade, deactivate its archive Spirit and trigger
   +2 influence. Create a real standard Tidebound↔Lumen trade (for example steel
   for oil), obtain all current controller signatures and verify one authoritative
   completion and Tidebound +1 influence. No signature/transaction is prefilled.
   Standard/silent/peace trade workflows remain the ordinary engine workflows.
10. Purchase two actual factories/military factories for Ember to cross its
    construction counter and gain 2 influence. The counter counts purchases,
    not factories gained from Decisions, and does not impose a construction limit.
11. On a human-approved demonstration, Admin records an Aurorian–Umbral war:
    Aurorian gets 2 mana; recording peace grants 2 happiness. War age and the
    ordinary long-war penalty remain engine capabilities; Commanders decide
    combat and casus belli. Consume Lumen Decision 3 to raise WT by 25, fire the
    once-only −100 money threshold and grant Lumen 2 influence. WT does not set
    World War. Set World War separately through Admin Globals to activate Lumen's
    dormant emergency Spirit, disable peace-time Verdant production and suppress
    Lumen aid. Reverting the flag does not replay the once-only transition.
12. Export the active database: `showcase_database.json`, with mode in its caption.
    Switch directly to Testing or Normal with confirmation, then return and verify
    progress is retained. For replay, confirm Showcase Reset and retain its local
    backup. Authorized recovery upload applies only to the visible active DB and
    invalidates old workflows. Use mode Reset to restore definitions; general
    database Delete deliberately clears game data.

Opening move 1 is pristine/uninitialized. To demonstrate Aurorian's opening
ceremony (+2 mana), explicitly use Admin Triggers → Initialize campaign once
before advancing move 1. Entering Showcase, loading or resetting never fabricates
that event. No fabricated old wars, completions or historical rewards are needed.

## Validation and deployment limits

`load_showcase_seed` checks pristine current schema, stable identities/revisions,
normalized definitions/references, scheduled/modifier targets, WT references,
pristine counter cursors and lossless reload before installation/reset. Tests
execute representative flows using temporary files, synthetic test actors and
fake transports; those actors are never written into the versioned source.
See [TESTING](TESTING.md) for commands and [OPERATIONS](OPERATIONS.md) for recovery.

All modes are independent on a retained local disk; Testing/Showcase do not survive
an ephemeral filesystem replacement without a private export/import procedure.
The same audit stream identifies modes explicitly and may still mirror audit
logs through existing Normal logging infrastructure. No live Telegram/Heroku/R2
rehearsal, deployment or competitive balance session is claimed by these checks.
