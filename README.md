# Telegram Strategy Bot

A feature-rich Telegram bot for running a multiplayer grand-strategy economy game. The bot is implemented with the [`python-telegram-bot`](https://python-telegram-bot.org/) framework and stores its state in a human-friendly JSON database.

## Features

- **Country management** – Track national resources, unique modifiers, and global variables via inline menus.
- **Player assignments** – Multiple players can cooperate on the same country; admins can reassign them on the fly.
- **Inline trade workflow** – Build trade offers with inline buttons, collect signatures from both countries, and automatically enforce resource limits. Offers expire automatically if not fully signed in five minutes.
- **Admin control panel** – Create/remove countries, manage players, adjust resources, tweak modifiers, and trigger the global "next move" production tick.
- **Inline admin workflows** – Paginated selectors, numeric keypads, and quick mass actions keep country management fast and entirely button-driven.
- **Configurable rules** – A single `config.json` file controls rules, optional modifiers, default resources, and admin IDs.
- **Durable storage** – Game state lives in `data/database.json`. Writes are atomic to guard against corruption and can be
  mirrored to a CloudCube bucket when credentials are provided.

## Project layout

```
.
├── bot/
│   ├── __init__.py
│   ├── config.py           # Pydantic-powered configuration loader
│   ├── database.py         # Atomic JSON persistence layer
│   ├── keyboards.py        # Inline keyboard builders
│   ├── main.py             # Telegram bot entrypoint and handlers
│   ├── models.py           # Domain models (countries, trades, etc.)
│   └── utils.py            # Helper functions and calculations
├── config.json             # Main configuration (token, rules, modifiers)
├── data/
│   └── database.json       # Human-readable database
├── requirements.txt        # Python dependencies
└── README.md               # This file
```

## Getting started

1. **Create the virtual environment**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows use .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   > ⚠️ If dependency installation fails in restricted environments, try again on a machine with direct internet access.

2. **Configure the bot**

   - Edit `config.json` to set the Telegram bot token, admin IDs, default resource values, and any country-specific modifiers or unique resources you need.
   - Environment variables declared in a local `.env` file are loaded automatically; setting `BOT_TOKEN`, `WEBHOOK_URL`, and `ADMIN_IDS` there keeps secrets out of version control while still overriding `config.json` at runtime. `ADMIN_IDS` accepts either comma-separated or space-separated Telegram user IDs (for example `12345,67890` or `12345 67890`). Values from the environment are merged with the `admins` list in `config.json` and de-duplicated at startup.
   - Building purchases are configured through `purchase_prices` (base costs of 500 for civilian factories, 750 for military factories, and 900 for shipyards) and `purchase_price_modifiers` (global multipliers, defaulting to `1.0`). Per-country cost tweaks live beside other modifiers using keys such as `factory_cost_multiplier`, `military_factory_cost_multiplier`, and `shipyard_cost_multiplier` (all defaulting to `1.0`).
   - Optional rules (e.g., double income at 100% happiness) can be toggled in the same file.

3. **Seed the database (optional)**

   - `data/database.json` ships with an `Exampleland` entry. Adjust or replace it with your campaign's starting state. The structure mirrors what the bot expects, so it can be edited by hand.

4. **Run the bot**

   The entrypoint automatically chooses a startup mode:

   - **Polling (default for local development):** If neither `USE_WEBHOOK=true` nor `WEBHOOK_URL` is present, the bot polls Telegram for updates. Only `BOT_TOKEN` is required.
   - **PC mode (local override):** Set `PC_MODE=true` in your `.env` file to force polling and ignore any webhook settings. This is useful when you occasionally run the bot locally without exposing a public endpoint.
   - **Webhook (for Heroku/public hosts):** Supplying `WEBHOOK_URL` (or setting `USE_WEBHOOK=true`) switches to webhook mode. In this case `WEBHOOK_URL` is mandatory and should already be reachable from Telegram.

   **Polling example (.env):**

   ```env
   BOT_TOKEN=123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
   ADMIN_IDS=12345,67890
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

   The bot binds the webhook listener to `PORT` on `0.0.0.0` and registers `WEBHOOK_URL/<bot_token>` with Telegram. Installing dependencies via `requirements.txt` pulls in the [`rate-limiter` extra](https://docs.python-telegram-bot.org/en/stable/telegram.ext.aioratelimiter.html) needed by the default configuration. If you previously installed dependencies before this change, reinstall them so that `aiolimiter` is available. Running the command with the placeholder token from `config.json` (or without `BOT_TOKEN`) will exit early with an `InvalidToken` error until you provide a real bot token. Game progress persists to `data/database.json`; keep this file under version control or back it up if you want to preserve state between runs.

## Deploying to Heroku

1. **Set config vars**

- `BOT_TOKEN` – your Telegram bot token. Setting this Heroku config var allows `config.json` to omit the `token` entry entirely.
- `WEBHOOK_URL` – the public HTTPS endpoint exposed by your dyno (e.g., `https://<app>.herokuapp.com`). The bot appends the bot token to this base when registering the webhook. Add it as a Heroku config var alongside `BOT_TOKEN`.
- `ADMIN_IDS` – a comma-separated or space-separated list of Telegram user IDs who can access the admin panel (for example `12345,67890`). This merges with any `admins` listed in `config.json` and removes duplicates.
- Any other configuration (modifiers, rules) still lives in `config.json`. Check it into the repo or attach it during deployment. Local `.env` files are ignored on Heroku, so ensure the config vars are set in the dashboard or via the CLI.

2. **Choose the dyno type**

   - Deploy the bot as a **web** dyno so Heroku's router keeps it alive to receive Telegram webhook calls. The process is started via the `Procfile` entry `web: python -m bot.main`.

3. **Database path expectations**

   - Game state is stored in `data/database.json`. Heroku’s filesystem is ephemeral, so changes reset on dyno restart unless you enable CloudCube syncing (see below). Locally, this file is written next to the repo and will persist between runs (including when secrets are loaded from `.env`).
- Ensure the `data/` directory exists at deploy time so the bot can create or update `database.json` without permission issues.

### Optional CloudCube backup/restore

CloudCube credentials let the bot mirror its critical files to S3 without changing local behavior. Set the following config vars on Heroku (or in your local `.env`) to enable the sync layer:

- `CLOUDCUBE_URL` – the bucket URL provided by the add-on (for example `https://cloud-cube-eu.s3.amazonaws.com/abcd`). The first label of the host is treated as the bucket name (`cloud-cube-eu` in the example), and the path segment becomes the object prefix (`abcd`). Any extra prefix (for example to separate environments) is appended automatically.
- `CLOUDCUBE_ACCESS_KEY_ID` – access key from the CloudCube dashboard.
- `CLOUDCUBE_SECRET_ACCESS_KEY` – secret key from the CloudCube dashboard.

When all three variables are present, the bot will:

- Restore `data/database.json` from CloudCube at startup if the object exists, then continue writing locally while uploading every change back to the same key (`data/database.json`).
- Continue writing gameplay audit logs to `data/audit.log` with rotation, while also mirroring the current log file to `logs/audit.log` in the CloudCube bucket at regular intervals.

The CloudCube helper detects missing credentials, unknown buckets, or 403 *AccessDenied* responses and logs why remote sync was skipped before continuing with local files. This means:

- **Heroku:** The JSON database is read from CloudCube during startup and each write is pushed back. If the add-on is missing or permissions are denied, state resets with each dyno cycle because only the local file system is available.
- **Local development:** The bot keeps `data/database.json` on disk as before and mirrors to CloudCube when credentials exist. If the bucket is unreachable or credentials are wrong, the failure is logged and the app continues using only local persistence.

## Game loop highlights

- Every "Next move" adds production based on factory counts and enforces division/ship caps derived from steel/oil (and configurable modifiers).
- Trades only transfer resources from the configurable tradable resource list (by default `money`, `steel`, `oil`, `divisions`, and `ships`). Non-tradable resources remain untouched and can be toggled at runtime from the admin panel.
- All trade participants receive real-time notifications listing signatures, with the ability to sign or revoke directly from the inline buttons.

## Extending the bot

- Add new optional rules by expanding `config.json` and checking flags inside `bot/utils.py`.
- Extend the admin panel by creating new callback handlers in `bot/main.py` and adding buttons via `bot/keyboards.py`.
- Consider integrating a richer UI (e.g., web dashboards) by building atop the JSON database.

Happy strategizing!
