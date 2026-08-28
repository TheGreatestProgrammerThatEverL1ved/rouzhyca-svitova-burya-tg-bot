# Telegram Strategy Bot

A feature-rich Telegram bot for running a multiplayer grand-strategy economy game. The bot is implemented with the [`python-telegram-bot`](https://python-telegram-bot.org/) framework and stores its state in a human-friendly JSON database.

## Features

- **Country management** – Track national resources, unique modifiers, and global variables via inline menus.
- **Player assignments** – Multiple players can cooperate on the same country; admins can reassign them on the fly.
- **Inline trade workflow** – Build trade offers with inline buttons, collect signatures from both countries, and automatically enforce resource limits. Offers expire automatically if not fully signed in five minutes.
- **Admin control panel** – Create/remove countries, manage players, adjust resources, tweak modifiers, and trigger the global "next move" production tick.
- **Inline admin workflows** – Paginated selectors, numeric keypads, and quick mass actions keep country management fast and entirely button-driven.
- **Configurable rules** – `config.json` controls rules, optional modifiers, resource defaults, and seed templates; environment variables bootstrap privileged roles and secrets.
- **Durable storage** – Game state lives in `data/database.json`. Writes are atomic to guard against corruption and can be
  mirrored to an R2 bucket when credentials are provided.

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

   - Edit `config.json` to adjust gameplay settings (resources, modifiers, rules, and seed templates). Secrets and bootstrap roles are sourced from environment variables: set the required `BOT_TOKEN` and, as needed, `ADMIN_IDS`, `SYSADMIN_IDS`, and `REGISTRATION_PASSWORD` in a local `.env` file so they stay out of version control.
   - Environment variables declared in `.env` are loaded automatically. `ADMIN_IDS` and `SYSADMIN_IDS` accept either comma-separated or space-separated Telegram user IDs (for example `12345,67890` or `12345 67890`).
   - Building purchases are configured through `purchase_prices` (base costs of 200 for civilian factories, 250 for military factories, and 250 for shipyards) and `purchase_price_modifiers` (global multipliers, defaulting to `1.0`). Per-country cost tweaks live beside other modifiers using keys such as `factory_cost_multiplier`, `military_factory_cost_multiplier`, and `shipyard_cost_multiplier` (all defaulting to `1.0`).
   - Optional rules (e.g., double income at 100% happiness) can be toggled in the same file.
   - Passive effects can be scheduled with `passive_effects`. Each entry defines `interval` (in moves), `start_move`, optional `end_move`, and direct `resource_changes` or `global_changes`. For country effects, `per_building` adds `current value × ratio` back to each named resource. The legacy `per_resource` map remains accepted and editable for JSON compatibility but is not applied by move resolution. Example:

     ```json
     "passive_effects": [
       {
         "id": "factory_wages",
         "enabled": true,
         "scope": "country",
         "interval": 1,
         "start_move": 1,
         "resource_changes": { "money": -5 }
       },
       {
         "id": "global_unrest",
         "enabled": true,
         "scope": "global",
         "interval": 2,
         "start_move": 2,
         "end_move": 10,
         "global_changes": { "tension": -1 }
       }
     ]
     ```

3. **Prepare the database (optional)**

   - The bot creates the ignored runtime file `data/database.json` when needed. To start from the tracked sample, copy `example_database.json` there and edit it for your campaign. Alternatively, list selected `config.json` country templates in `seed_countries`; initialization adds only missing seeded entries and preserves persisted values.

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

## Deploying to Heroku

1. **Set config vars**

- `BOT_TOKEN` – your Telegram bot token. Secrets are no longer pulled from `config.json`, so this variable is required.
- `REGISTRATION_PASSWORD` – optional bootstrap value for the registration password; the persisted requirement can be toggled by a sysadmin.
- `ADMIN_IDS` – an optional comma-separated or space-separated list of bootstrap admins (for example `12345,67890`).
- `SYSADMIN_IDS` – an optional list of bootstrap sysadmins with operational access.
- `WEBHOOK_URL` – the public HTTPS endpoint exposed by your dyno (e.g., `https://<app>.herokuapp.com`). The bot appends the bot token to this base when registering the webhook. Add it as a Heroku config var alongside `BOT_TOKEN`.
- Any other configuration (modifiers, rules) still lives in `config.json`. Check it into the repo or attach it during deployment. Local `.env` files are ignored on Heroku, so ensure the config vars are set in the dashboard or via the CLI.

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

- Restore `data/database.json` from R2 at startup if the object exists, then continue writing locally while uploading every change back to the R2 key `data/database.json`.
- Continue writing gameplay audit logs to `data/audit.log` with rotation, while also mirroring the current log file to the R2 key `logs/audit.log` at regular intervals.

If `R2_PREFIX` is set, it is prepended to both keys. Remote restore and upload are best-effort: unavailable objects, credentials, or connectivity never prevent the bot from using its local human-editable JSON file.

The R2 helper detects missing credentials, unknown buckets, or 403 *AccessDenied* responses and logs why remote sync was skipped before continuing with local files. This means:

- **Heroku:** The JSON database is read from R2 during startup and each write is pushed back. If the bucket is missing or permissions are denied, state resets with each dyno cycle because only the local file system is available.
- **Local development:** The bot keeps `data/database.json` on disk as before and mirrors to R2 when credentials exist. If the bucket is unreachable or credentials are wrong, the failure is logged and the app continues using only local persistence.

## Game loop highlights

- Every "Next move" adds production based on factory counts and enforces division/ship caps derived from steel/oil (and configurable modifiers).
- Trades only transfer resources from the configurable tradable resource list (by default `money`, `steel`, `oil`, `divisions`, and `ships`). Non-tradable resources remain untouched and can be toggled at runtime from the admin panel.
- All trade participants receive real-time notifications listing signatures, with the ability to sign or revoke directly from the inline buttons.

## Extending the bot

- Add new optional rules in `config.json` and implement their pure behavior in `bot/domain/`, with orchestration in `bot/application/` when a state-changing use case needs it.
- Extend admin workflows in the focused `bot/telegram/admin_*.py` module and add compatible buttons in `bot/keyboards.py`.
- Consider integrating a richer UI (e.g., web dashboards) by building atop the JSON database.

## Testing

Run the complete test suite from the repository root:

```bash
.venv/bin/python -m pytest -q
```

The suite isolates itself from local `.env` credentials and uses fakes for remote storage and Telegram startup paths, so it does not require network access.

Happy strategizing!
