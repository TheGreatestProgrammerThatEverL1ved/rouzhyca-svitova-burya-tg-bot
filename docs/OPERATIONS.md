# Running and recovering the bot

## Runtime and hosting

Python 3.12 and the pinned `requirements.txt` are the runtime contract. The
`python-telegram-bot` rate-limiter, job-queue and webhooks extras are included.
Start with `python -m bot.main`; `BOT_TOKEN` is mandatory and startup fails early
without it. Local `.env` loads automatically; do not commit credentials.

`PC_MODE=true` forces polling. Otherwise, `WEBHOOK_URL` or `USE_WEBHOOK=true`
selects webhook mode; a reachable `WEBHOOK_URL` is then required. Without either,
startup polls. Webhook binds `0.0.0.0` on `PORT` (default 8443) and registers
`WEBHOOK_URL/<bot_token>` with Telegram. Keep that token-bearing endpoint private.

Heroku starts the **web** dyno using `Procfile`. Configure secrets/role bootstrap
in Heroku config vars, not local `.env`. Its filesystem is ephemeral: local-only
game changes disappear when the filesystem is replaced. Keep database exports or
configure remote mirroring before relying on it for a running game.

`ADMIN_IDS`/`SYSADMIN_IDS` optionally seed privileged access; runtime role state and
registration settings are persisted. `REGISTRATION_PASSWORD` bootstraps a mutable
password; SysAdmin can toggle its requirement. Gameplay defaults/bundle are in
`config.json`; changing them does not overwrite installed campaign definitions.

## R2 restore and convergence

Required: `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`.
Optional: `R2_ENDPOINT_URL`, `R2_REGION` (default `auto`), `R2_PREFIX` for deployment
isolation. Normal database key is `data/database.json`; audit key is
`logs/audit.log`, each beneath the prefix if supplied.

Normal startup attempts remote restore if configured/object exists. Each later
local atomic commit queues an immutable snapshot for asynchronous upload.
Rapid commits coalesce to the latest pending snapshot; uploads serialize so an
older generation cannot overwrite a newer uploaded one. Intermediate burst states
may never upload. Dirty snapshots retry with capped backoff and bounded storage.
Audit snapshots upload on a timed cadence and after rotation. Network work does
not run inside Telegram gameplay callers; startup restore is synchronous.

Requests use 3-second connect / 10-second read timeouts and standard retries with
at most three total attempts. Missing credentials/bucket, AccessDenied and network
failure are logged; the bot continues with the local file. Remote availability
does not roll back local commits. Graceful PTB shutdown attempts bounded drain
(up to 10 seconds per database/audit mirror); failure is logged. Forced termination
or disk loss before convergence can lose local-only changes. An ephemeral host
with unavailable R2 has no persistence guarantee across filesystem replacement.

Testing DB/baselines/backups and diagnostic databases are local-only and never
supply data to the Normal R2 key. Already queued Normal uploads can finish while
Testing is active. Testing *gameplay audit events* remain in the common audit
stream with a mode tag; database isolation is not a separate audit-log policy.

## Recovery and starting a campaign

SysAdmin download exports the **active** DB; check the visible mode first.
Authorized upload validates/replaces that active snapshot through existing atomic
boundaries. Database deletion uses confirmation and backup. Preserve the full
snapshot: definitions, ownership, histories, coverage, receipts and counters are
part of state, not disposable balances. Do not clear initialization metadata to
force a campaign import. Recovery/import cutovers prevent repairs from becoming
new gameplay gains.

For a deliberately fresh campaign, stop the bot, archive the existing complete
DB, arrange fresh local storage and a separate R2 prefix/object or disable remote
restore before startup. Otherwise R2 can restore the archived campaign. Verify
bootstrap receipt/inventory, operator access and settings, then explicitly
initialize opening move 1 in Admin Triggers. These are operator actions requiring
appropriate session authorization; Goal C only documents them. The final 1910
production DB is reserved for Goal D.

Test Mode is shared by the entire running bot, not a private player sandbox.
Switch/reset confirmation is SysAdmin-only. Warn participants through the game's
normal human coordination before a manual alpha session. Restart always selects
Normal; Testing edits remain on the same local disk. See [DATABASE](DATABASE.md).

## Logs and diagnostics

Gameplay audit JSON lines rotate in `data/audit.log`; application logs are
separate. Supported application-log path environment overrides are `APP_LOG_PATH`,
`APPLICATION_LOG_PATH`, `APP_LOG_FILE`. SysAdmin log/export workflows are for
privileged operational inspection. Telegram notification/audit delivery is not the
persisted event-fact ledger used by Triggers.

SysAdmin **Test Performance** runs the isolated simulator after confirmation; it
does not mutate the active campaign. A PASS validates diagnostic fixture
invariants, not hosting, production readiness or real Telegram/R2 delivery.
See [TESTING](TESTING.md) for commands, result interpretation and coverage.
