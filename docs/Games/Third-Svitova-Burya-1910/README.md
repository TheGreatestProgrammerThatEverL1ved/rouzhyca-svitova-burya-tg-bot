# Third Svitova Burya — 1910

**Третя Світова Буря** is the completed military-political campaign that began in
1910. Each move represents three months; moves 1–4 cover the starting year.
This home preserves its accepted rules, source provenance, manual responsibilities
and offline artifacts. It does not define the next campaign or authorize further
1910 automation. Current generic work is tracked in the
[postgame plan](../../POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries).

| Canonical document | Use |
| --- | --- |
| [RULES_UK](RULES_UK.md) | Authoritative Ukrainian general rules |
| [RULES_EN](RULES_EN.md) | Equivalent English general rules |
| [COUNTRIES_HUMAN](COUNTRIES_HUMAN.md) | Complete Ukrainian rulebook for players and human game administrators: all country rules and narrative |
| [COUNTRIES](COUNTRIES.md) | Complete technical reference for agents and administrators: the same full rules plus detailed accounting |
| [MANUAL](MANUAL.md) | Scannable human/operator responsibilities |
| [OPEN_QUESTIONS](OPEN_QUESTIONS.md) | Unresolved source meanings; no recommended interpretation is an adopted rule |
| [RECONCILIATION](RECONCILIATION.md) | Full-source restoration evidence, country/Decision coverage and current conflicts |

Future accepted campaign-rule changes must update **both COUNTRIES_HUMAN.md and
COUNTRIES.md** together. Review the original prose and correction inventory before
changing their fidelity evidence; compact bot text cannot replace either dossier.

Current configured inventory: **18 countries/factions, 202 Control Decisions,
38 Spirits, 17 Triggers and 10 Deals**. The Spirit count includes 36 dossier Spirits
and two recurring unique mechanics. The dossier preserves all campaign flavor
and manual consequences; an entry's presence does not imply that every clause is
automatic. The bot manages resources/formalized state and reusable responses;
humans decide combat, map, diplomacy, independence and other contextual outcomes.

Accepted sign/cap corrections have been applied directly to the dossier. The
complete historical prose, with later confirmed corrections, is preserved beside
labelled current accounting notes for every Decision. Compact configured display
text is checked separately from complete rulebook content. The runtime bundle
is an initializer, not a second editable rulebook.

A validated pristine [database baseline](database.json) is now generated from the
accepted bootstrap as an offline preparation artifact. A separate
[player-populated snapshot](database_with_players.json) adds 35 registered
IDs in 18 countries; it is an offline artifact, distinct from ignored Normal state.
The clean baseline preserves the current
inventory, stable IDs and one-time initialization semantics, with no players,
credentials or fabricated history. Provenance and reproducible validation are in
[DATABASE](../../DATABASE.md); separately authorized initialization/recovery and
R2 precautions are in [OPERATIONS](../../OPERATIONS.md). It never automatically
replaces Normal. Live Production cutover/player import, later final Goal D work,
and the combined Markdown export require separate authorization. The three
historical Step: Last automation proposals remain parked, as does the old
pre-merge audit; neither is an active implementation task.
