# Telegram Strategy Bot

A Telegram bot for the resource accounting of a multiplayer grand-strategy game.
It tracks countries, players, production, construction, trades and formalized
campaign effects in human-editable JSON. Commanders run diplomacy, combat and the
map. **Third Svitova Burya, 1910** is the completed campaign preserved here.
Current development is the generic postgame program on
`post-2026-1910-refinement`; the next campaign's rules are not yet defined.

All interactive commands, messages and callbacks require a private chat with
the acting user; group, channel and inline origins are silently ignored.

Players can control multiple countries, select Control Decisions, purchase
buildings and Deals, sign trades and respond to branches or approvals. Admins
manage countries, resources, Spirits, Triggers, schedules, modifiers and world
state. SysAdmins also manage access, database recovery, isolated Testing/Showcase modes and
Test Performance. Player and operator interfaces support Ukrainian and English.
See the [current capability map](docs/FEATURES.md).

Postgame functionality through G19 is implemented on the feature branch. This
does not establish independent acceptance, inclusion in `main`, deployment or
production activation. See the [current status and release boundaries](docs/POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
and [postgame backlog](docs/POSTGAME_BACKLOG.md). G20 updates documentation only
and stops for independent review; later goals require separate authorization.

## Local setup

Use Python **3.12**, as declared in `.python-version`.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create an ignored `.env` using [.env.example](.env.example) as a reference. Set
`BOT_TOKEN`; optional `ADMIN_IDS`, `SYSADMIN_IDS` and `REGISTRATION_PASSWORD`
bootstrap access. Role IDs accept comma- or space-separated Telegram user IDs.
Set `PC_MODE=true` to force local polling. Stable defaults and the one-time
campaign definition bundle live in [config.json](config.json).

```bash
python -m bot.main
```

The bot creates the ignored `data/database.json` when necessary. A configured
campaign bundle installs only into fresh state; it never replaces an existing
campaign. Use authorized bot workflows for ongoing administration. See
[database and bootstrap safety](docs/DATABASE.md) before preparing storage.
`example_database.json` is an existing sample campaign for isolated experiments.
A clean [1910 campaign baseline](docs/Games/Third-Svitova-Burya-1910/database.json)
is tracked for preparation. A separate [player-populated snapshot](docs/Games/Third-Svitova-Burya-1910/database_with_players.json)
contains 35 registered IDs across 18 countries. Neither artifact is the active Normal
DB or loaded into Normal automatically.
[Testing’s player-free seed](data/seeds/testing.json) initializes a separate local
1910 sandbox; verify it with `scripts/build_testing_seed.py`.
[Showcase](docs/SHOWCASE.md) provides an independent fictional demonstration world.
Live initialization/replacement and player import require separate authorization.

## Validation

Install developer requirements for pytest and optional process workers:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python scripts/check_documentation.py
.venv/bin/python -m pytest -q
.venv/bin/python scripts/run_game_simulation.py
```

Tests and simulation use local temporary databases and fake services. See
[TESTING](docs/TESTING.md) for focused checks, diagnostics and manual alpha testing.

## Documentation

Start with the [documentation index and authority hierarchy](docs/README.md).

- [AGENTS](AGENTS.md): repository engineering and change constraints.
- [Architecture](docs/ARCHITECTURE.md): layers, transactions and runtime boundaries.
- [Features](docs/FEATURES.md): implemented capabilities and deferred work.
- [Database](docs/DATABASE.md): persisted state, bootstrap, Normal, Testing and Showcase DBs.
- [Testing](docs/TESTING.md): hermetic checks and Test Performance coverage.
- [Operations](docs/OPERATIONS.md): hosting, R2, recovery and logs.
- [Postgame plan](docs/POSTGAME_IMPLEMENTATION_PLAN.md): branch status, phase evidence and release boundaries.
- [Postgame backlog](docs/POSTGAME_BACKLOG.md): generic reports, completed work and separately scoped gaps.
- [UX status](docs/UX_BACKLOG.md): UX-01–UX-13 implementations through G19.
- [1910 Ukrainian country rulebook](docs/Games/Third-Svitova-Burya-1910/COUNTRIES_HUMAN.md): complete rules for players and human game administrators.
- [1910 technical country reference](docs/Games/Third-Svitova-Burya-1910/COUNTRIES.md): full rules and accounting for agents and administrators.
- [1910 campaign](docs/Games/Third-Svitova-Burya-1910/README.md): rules, countries,
  operator responsibilities and open questions.
