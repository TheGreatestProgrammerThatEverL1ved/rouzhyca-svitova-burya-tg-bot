# Telegram Strategy Bot

A feature-rich Telegram bot for running a multiplayer grand-strategy economy game. The bot is implemented with the [`python-telegram-bot`](https://python-telegram-bot.org/) framework and stores its state in a human-friendly JSON database.

## Features

- **Country management** – Track national resources, supported base modifiers, and global variables via inline menus.
- **Player assignments** – Multiple players can cooperate on the same country; admins can reassign them on the fly.
- **Inline trade workflow** – Build trade offers with inline buttons, collect signatures from both countries, and automatically enforce resource limits. Offers expire automatically if not fully signed in five minutes.
- **Admin control panel** – Create/remove countries, manage players, adjust resources, edit base country modifiers, manage Scheduled Campaign Effects and Conditional Campaign Modifiers, and trigger the global "next move" production tick.
- **Inline admin workflows** – Paginated selectors, numeric keypads, and quick mass actions keep country management fast and entirely button-driven.
- **Stable bootstrap configuration** – `config.json` defines economy defaults, supported base country modifiers, and optional seed data; environment variables bootstrap privileged roles and secrets.
- **Durable storage** – Game state lives in `data/database.json`. Writes commit atomically to the local file and can converge
  asynchronously to an R2 mirror when credentials are provided.

## Project layout

```
.
├── bot/
│   ├── application/        # State-changing use-case services
│   ├── domain/             # Pure game rules and move resolution
│   ├── telegram/           # Player, admin, and sysadmin workflows
│   ├── storage/            # Optional R2 remote mirror
│   ├── config.py           # Pydantic configuration and environment loading
│   ├── database.py         # JSON game-state aggregate operations
│   ├── database_schema.py  # Compatibility normalization and migrations
│   ├── persistence.py      # Atomic local JSON store and mirror boundary
│   ├── presentation.py     # Country and trade rendering
│   └── main.py             # Composition, top-level routing, and startup
├── config.json             # Gameplay defaults and seed templates
├── example_database.json   # Tracked example database
├── requirements.txt        # Python dependencies
└── README.md               # This file
```

## Getting started

The supported runtime is Python 3.12, declared in `.python-version` for local tooling and Heroku.

1. **Create the virtual environment**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows use .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   > ⚠️ If dependency installation fails in restricted environments, try again on a machine with direct internet access.

2. **Configure the bot**

   - Edit `config.json` for stable defaults and bootstrap/seed configuration: resource caps and labels, purchase prices, default country resources, supported static base modifiers, and optional country/player/global seeds. Secrets and bootstrap roles are sourced from environment variables: set the required `BOT_TOKEN` and, as needed, `ADMIN_IDS`, `SYSADMIN_IDS`, and `REGISTRATION_PASSWORD` in a local `.env` file so they stay out of version control.
   - Environment variables declared in `.env` are loaded automatically. `ADMIN_IDS` and `SYSADMIN_IDS` accept either comma-separated or space-separated Telegram user IDs (for example `12345,67890` or `12345 67890`).
   - Building purchases are configured through `purchase_prices` (base costs of 200 for civilian factories, 250 for military factories, and 250 for shipyards) and `purchase_price_modifiers` (global multipliers, defaulting to `1.0`). Per-country cost tweaks live beside other modifiers using keys such as `factory_cost_multiplier`, `military_factory_cost_multiplier`, and `shipyard_cost_multiplier` (all defaulting to `1.0`).
   - Authorized admins create and manage session-specific Scheduled Campaign Effects and Conditional Campaign Modifiers through their dedicated Telegram Admin Panel workflows. These definitions are persisted in the JSON database; they are not configured or seeded through `config.json`.

3. **Prepare the database (optional)**

   - The bot creates the ignored runtime file `data/database.json` when needed. For an isolated test database, copy `example_database.json` there; its sample Spirit is inactive and Trigger disabled. This existing example campaign is not a fresh 1910 bootstrap. Alternatively, list selected `config.json` country templates in `seed_countries`; initialization adds only missing seeded entries and preserves persisted values.
   - JSON remains the human-readable persistence, export, and recovery representation. Use the authorized Telegram admin workflows for normal campaign setup and ongoing changes rather than editing database JSON by hand.

4. **Run the bot**

   The entrypoint automatically chooses a startup mode:

   - **Polling (default for local development):** If neither `USE_WEBHOOK=true` nor `WEBHOOK_URL` is present, the bot polls Telegram for updates. `BOT_TOKEN` must be set; role IDs and the registration password are optional bootstrap settings.
   - **PC mode (local override):** Set `PC_MODE=true` in your `.env` file to force polling and ignore any webhook settings. This is useful when you occasionally run the bot locally without exposing a public endpoint.
   - **Webhook (for Heroku/public hosts):** Supplying `WEBHOOK_URL` (or setting `USE_WEBHOOK=true`) switches to webhook mode. In this case `WEBHOOK_URL` is mandatory and should already be reachable from Telegram.

   **Polling example (.env):**

   ```env
   BOT_TOKEN=123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
   ADMIN_IDS=12345,67890
   REGISTRATION_PASSWORD=choose-a-secret
   PC_MODE=true  # Optional; forces polling locally even if webhook vars exist.
   ```

   Run with:

   ```bash
   python -m bot.main
   ```

   **Webhook example (.env):**

   ```env
   BOT_TOKEN=123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
   WEBHOOK_URL=https://<your-public-host>/<path>
   PORT=8443  # Optional; defaults to 8443. Heroku injects PORT automatically.
   USE_WEBHOOK=true  # Optional when WEBHOOK_URL is set, required to force webhook without it.
   ```

   The bot binds the webhook listener to `PORT` on `0.0.0.0` and registers `WEBHOOK_URL/<bot_token>` with Telegram. Installing `requirements.txt` includes the `rate-limiter`, `job-queue`, and `webhooks` extras required by the composed application. Startup fails early when `BOT_TOKEN` is missing. Game progress persists to the ignored `data/database.json`; back it up or configure R2 if it must survive loss of the local filesystem.

For complete first-campaign definitions, use the opt-in
[campaign bootstrap](docs/configuration/CAMPAIGN_BOOTSTRAP.md). It installs once
with a durable dataset receipt and protects existing campaigns and later Admin
edits/deletions. Legacy optional seeds keep their existing behavior.

## Deploying to Heroku

1. **Set config vars**

- `BOT_TOKEN` – your Telegram bot token. Secrets are no longer pulled from `config.json`, so this variable is required.
- `REGISTRATION_PASSWORD` – optional bootstrap value for the registration password; the persisted requirement can be toggled by a sysadmin.
- `ADMIN_IDS` – an optional comma-separated or space-separated list of bootstrap admins (for example `12345,67890`).
- `SYSADMIN_IDS` – an optional list of bootstrap sysadmins with operational access.
- `WEBHOOK_URL` – the public HTTPS endpoint exposed by your dyno (e.g., `https://<app>.herokuapp.com`). The bot appends the bot token to this base when registering the webhook. Add it as a Heroku config var alongside `BOT_TOKEN`.
- Stable defaults and bootstrap/seed configuration live in `config.json`; check it into the repo or attach it during deployment. Static base country modifiers are supported in configuration and persisted country state. Scheduled Campaign Effects and Conditional Campaign Modifiers live in the persisted database and are managed through the authorized Telegram admin workflows. Local `.env` files are ignored on Heroku, so ensure the config vars are set in the dashboard or via the CLI.

2. **Choose the dyno type**

   - Deploy the bot as a **web** dyno so Heroku's router keeps it alive to receive Telegram webhook calls. The process is started via the `Procfile` entry `web: python -m bot.main`.

3. **Database path expectations**

   - Game state is stored in `data/database.json`. Heroku’s filesystem is ephemeral, so changes reset on dyno restart unless you enable R2 syncing (see below). Locally, this file is written next to the repo and will persist between runs (including when secrets are loaded from `.env`). The bot creates the `data/` directory when needed.

### Optional R2 backup/restore

R2 credentials let the bot mirror its critical files to S3-compatible storage without changing local behavior. Set the following config vars on Heroku (or in your local `.env`) to enable the sync layer:

- `R2_ACCOUNT_ID` – Cloudflare account ID hosting the bucket.
- `R2_ACCESS_KEY_ID` – access key ID for the R2 bucket.
- `R2_SECRET_ACCESS_KEY` – secret access key for the R2 bucket.
- `R2_BUCKET` – bucket name.
- `R2_ENDPOINT_URL` – optional override for the S3 endpoint URL.
- `R2_REGION` – optional region override (defaults to `auto` when unset).
- `R2_PREFIX` – optional object-key prefix for isolating this deployment within a bucket.

When the required variables are present, the bot will:

- Restore `data/database.json` from R2 before startup completes if the object exists. Each later mutation is normalized/validated and atomically written, flushed, and replaced locally before an immutable snapshot is queued for background upload to `data/database.json`.
- Coalesce rapid database commits to the newest pending snapshot. Uploads are serialized, so an older generation cannot finish after and overwrite a newer uploaded generation. Intermediate burst states may never be uploaded; the latest committed local state is the convergence target.
- Continue writing gameplay audit events immediately to the rotating local `data/audit.log`, while immutable snapshots of the current log file are mirrored to `logs/audit.log` on the existing timed cadence and after rotation. R2 network work runs outside the Telegram/event-loop caller.

If `R2_PREFIX` is set, it is prepended to both keys. All R2 requests use a 3-second connect timeout, a 10-second read timeout, and standard-mode retries capped at three total attempts. A dirty background snapshot is retried with capped backoff, without growing a per-change queue. Remote restore and upload are best-effort: unavailable objects, credentials, or connectivity never roll back or prevent use of the authoritative local human-editable JSON file.

The R2 helper detects missing credentials, unknown buckets, or 403 *AccessDenied* responses and logs why remote sync was skipped before continuing with local files. This means:

- **Heroku:** The JSON database is read from R2 during startup and later local commits converge asynchronously. Normal PTB shutdown stops new mirror work and gives the latest database and audit snapshots a bounded drain attempt of up to 10 seconds per mirror. A forced crash/SIGKILL or dyno loss before convergence can still lose local-only changes because Heroku's filesystem is ephemeral; the bot does not claim otherwise. If the bucket is missing or permissions are denied, state resets with each dyno cycle because only the local filesystem is available.
- **Local development:** The bot keeps `data/database.json` on disk as before and mirrors to R2 when credentials exist. If the bucket is unreachable or credentials are wrong, the failure is logged and the app continues using only local persistence.

## Game loop highlights

- Every "Next move" adds production based on factory counts and enforces division/ship caps derived from steel/oil (and supported base/conditional modifiers).
- Scheduled Campaign Effects apply configured resource or global-variable deltas on their move schedules; Conditional Campaign Modifiers apply only supported production, construction-cost, or cap multipliers while their conditions match.
- Trades only transfer resources from the configurable tradable resource list (by default `money`, `steel`, `oil`, `divisions`, and `ships`). Non-tradable resources remain untouched and can be toggled at runtime from the admin panel.
- All trade participants receive real-time notifications listing signatures, with the ability to sign or revoke directly from the inline buttons.

## Extending the bot

- Implement stable gameplay behavior in `bot/domain/`, with orchestration in `bot/application/` when a state-changing use case needs it.
- Extend admin workflows in the focused `bot/telegram/admin_*.py` module and add compatible buttons in `bot/keyboards.py`.
- Consider integrating a richer UI (e.g., web dashboards) by building atop the JSON database.

## Testing

Run the complete test suite from the repository root:

```bash
.venv/bin/python -m pytest -q
```

The suite isolates itself from local `.env` credentials and uses fakes for remote storage and Telegram startup paths, so it does not require network access.

Run the deterministic whole-game simulation and benchmark independently of pytest:

```bash
.venv/bin/python scripts/run_game_simulation.py
```

The command copies `tests/data/e2e_game_initial.json` into a temporary working directory, explicitly disables remote mirroring even when R2 credentials are present, exercises the real application and Telegram routing boundaries with a fake transport, and prints correctness plus timing and operation-count results. Pass `--json` for the structured report or `--work-directory PATH` to retain the isolated working database for inspection.

The core combines a 25-country / 50-player load trajectory, a rich four-country campaign and WT/war accounting (15 moves total). SysAdmin **Test Performance** runs the same core after confirmation, off the event loop. See [coverage, limitations, reports and fresh-country defaults](docs/diagnostics/WHOLE_SYSTEM_COVERAGE.md). Run `.venv/bin/python scripts/phase3_benchmark.py` for the independent benchmark baseline.
