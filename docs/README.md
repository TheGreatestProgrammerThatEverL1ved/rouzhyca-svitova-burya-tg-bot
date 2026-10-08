# Documentation and sources of truth

## Repository engineering

[AGENTS.md](../AGENTS.md) defines engineering constraints. The current system is
explained by [ARCHITECTURE](ARCHITECTURE.md), [FEATURES](FEATURES.md),
[DATABASE](DATABASE.md) and [TESTING](TESTING.md). [OPERATIONS](OPERATIONS.md)
covers hosting/recovery; [SHOWCASE](SHOWCASE.md) describes the fictional demo; [UX_BACKLOG](UX_BACKLOG.md) lists remaining usability
work, not implemented behavior. [The root README](../README.md) is the setup and
project overview.

## Campaign

[Third Svitova Burya — 1910](Games/Third-Svitova-Burya-1910/README.md) has one
canonical home:

| Document | Authority |
| --- | --- |
| [RULES_UK](Games/Third-Svitova-Burya-1910/RULES_UK.md) | Authoritative Ukrainian general game rules |
| [RULES_EN](Games/Third-Svitova-Burya-1910/RULES_EN.md) | Faithful English equivalent of the same rules |
| [COUNTRIES_HUMAN](Games/Third-Svitova-Burya-1910/COUNTRIES_HUMAN.md) | Complete Ukrainian country rulebook for players and human game administrators |
| [COUNTRIES](Games/Third-Svitova-Burya-1910/COUNTRIES.md) | Complete technical country reference for agents and administrators, including accounting and manual boundaries |
| [MANUAL](Games/Third-Svitova-Burya-1910/MANUAL.md) | Current human/operator responsibilities and automation boundary |
| [OPEN_QUESTIONS](Games/Third-Svitova-Burya-1910/OPEN_QUESTIONS.md) | Sole list of unresolved campaign-rule meanings; recommendations are not rulings |

Both country documents describe the same accepted rules. Future accepted campaign-rule
changes must update **both COUNTRIES_HUMAN.md and COUNTRIES.md** in the same change,
with reviewed fidelity evidence and the relevant config/baseline checks.
The dossiers' explicit country exceptions supplement the general rules. Do not
silently resolve contradictions or treat human-only rules as automation requests.

## Machine data

Code, persisted runtime definitions and [config.json](../config.json) describe
what the bot executes. Documentation describes intended rules and the current
architecture; it cannot migrate a running game. Configuration supplies fresh
campaign definitions, then persisted state owns later edits and progression.
Source-fidelity tests check the mirrored campaign display text and accepted
mechanics. The tracked [1910 baseline](Games/Third-Svitova-Burya-1910/database.json)
is generated offline from the accepted bootstrap, without players/progression.
Testing has its own committed [player-free 1910 seed](../data/seeds/testing.json);
Showcase has its own [fictional seed](../data/seeds/showcase.json). Their three
mutable runtime databases are independent and Git-ignored; see DATABASE for paths.
The 1910 template does not authorize or automatically perform a Normal replacement.
Live data initialization and any further Goal D work remain separately authorized.

## Documentation migration

Goal B was independently accepted (**PASS**) at
`ce0e81203d4f24678bc1dac2e2453c1a15e9e96b`. Goal C started with clean local HEAD
and the live remote branch both exactly at that checkpoint, with no later commits.

All 32 existing Markdown files were inventoried before migration. Root overview
and agent constraints were retained/reworked; the two rulebooks and dossier moved
here; database/bootstrap and diagnostic references merged into DATABASE and
TESTING. Current manual boundaries, corrections and deferred work moved into the
campaign documents, FEATURES, UX_BACKLOG and AGENTS. Superseded task trees,
audit classifications, reconciliation, source-correction ledgers and phase
reports were removed after their durable facts were migrated. Git retains their
provenance. Campaign text corrections are mirrored only in display fields;
numeric definitions, IDs, revisions and runtime mechanics retain Goal B behavior.

Validation: the full hermetic suite passed (1,591 tests), as did focused campaign,
bootstrap, Test Mode, architecture, i18n and callback checks. Two deterministic
simulations and the Test Performance worker returned PASS with identical final
state hashes and no remote I/O. All tracked JSON parsed, configuration loaded
offline without mutation, compileall passed, and documentation links/references
were checked. The campaign inventory remains **18/202/38/15/9**. No final production
database was generated during that documentation migration. A later authorized
Showcase/baseline task adds the clean tracked template described in DATABASE;
Production cutover remains separate.
