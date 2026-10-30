# Running and recovering the bot

## Authorization and release status

This is an operator reference, not authorization to run a procedure. Current
postgame capabilities through G19 are implemented on `post-2026-1910-refinement`;
[the program status](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
separates branch implementation, independent review, current `main`, deployment
and live activation. Neither branch commits nor hermetic results prove what is
running in production. G20 changes documentation only and stops for independent
review; no merge, deployment, migration, import or activation is included.

Normal, Testing and Showcase use separate mutable databases. Testing/Showcase
never replace Normal or supply its remote snapshot. Restart selects Normal;
check the visible mode before every export/import/reset and preserve the active
DB/runtime-manager serialization and generation fences. The single-writer,
remote-restore, backup and explicit prospective notification-cutover boundaries
below still apply. Historical 1910 baseline preparation and player-import steps
remain available for separately authorized work; the completed campaign and its
parked Step: Last proposals do not schedule another cutover.

The [player-import readiness audit](PLAYER_IMPORT_READINESS.md) records the offline
preflight evidence, remaining import decisions and the separately authorized
Production procedure. Its HOLD does not authorize an import or live replacement.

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

## Private notification worker operating boundary

[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) implements WT delivery and
[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) adds production to the same worker.
[G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md) adds Resolution capture
with a separate explicit prospective maintenance cutover.
[G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md) admits this family to the same
worker with generic EN/UK wording. Existing captured pending records use their
established marker without a new activation/migration side effect. No live cutover
is performed by implementation/testing.
[G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) also admits captured Trigger effects,
with verified/currently visible own-Spirit attribution or generic wording.
No deployment or production cutover is implied. Startup does not activate
notifications. Existing Normal/Testing/Showcase databases require explicit supported
SysAdmin maintenance cutover; ordinary imports archive and disable delivery.

Production startup exclusively locks `.bot-instance.lock` in the database storage
directory before loading/restoring state or configuring the audit writer. Never
unlink or replace this file while an owner may exist. A competing local process
fails closed. The lock covers every mode and related storage, and is released after
orderly send termination/remote drains or OS process termination. Other operational
writers must obtain the same ownership; standalone unowned Database usage is for
isolated callers/tests, not concurrent production access.

Run only one bot/writer instance. **Independent simultaneous Heroku dynos/hosts or
containers with separate filesystems are unsupported**, even if they share a remote
snapshot or bot token. A local lock cannot coordinate those hosts. Do not use an
overlapping multi-instance rollout; stop the old writer before a future separately
authorized startup. No distributed locking is implemented.

The worker logs fixed incident codes, throttled per code for five minutes; internal
`inspect()` reports safe backlog/state/age/attempt/ownership counters. Invalid bot
credentials suspend admission until configuration is corrected and the process is
restarted. Rendering/permanent recipient holds require separately authorized
maintenance recovery; there is no new Telegram menu. If a request cannot be proved
terminated within a drain observation, conflicting publication is refused and
admission stays closed. Investigate rather than forcing a mode/import/identity
change through the barrier. Accepted Telegram messages cannot be retracted and may
arrive after cancellation. Unconfirmed/ambiguous retries may duplicate messages;
confirmed groups never automatically resend. Whole-JSON growth and remote snapshot
lag remain operating limits; see the G10b2 measurements and recovery contract.

## R2 restore and convergence

Required: `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`.
Optional: `R2_ENDPOINT_URL`, `R2_REGION` (default `auto`), `R2_PREFIX` for deployment
isolation. Normal database key is `data/database.json`; audit key is
`logs/audit.log`, each beneath the prefix if supplied.

Normal startup attempts remote restore if configured/object exists. It downloads
into private temporary storage on the local filesystem and checks JSON/object
shape plus the existing Database load normalization/validation before atomic
replacement. Supported legacy migrations still apply; validation never executes
gameplay effects. Prefix handling and the legacy leading-slash object-key fallback
are retained.

An invalid remote snapshot (including malformed JSON or rejected database state)
is discarded. If the local database passes the same load validation, startup
continues from it and preserves its bytes, including formatting. Load repairs
remain in memory and startup skips configuration/role bootstrap writes for that
recovery. If no valid local database exists, startup fails clearly rather than
initializing an empty campaign. A failed atomic installation similarly requires a
verified local fallback. Missing objects, access/network failures and disabled R2
retain the existing local fallback and legitimate fresh initialization behavior.
Temporary downloads are cleaned up on success, failure and handled interruption;
linked restore targets are rejected. Forced process termination can leave an
unused temporary directory, but cannot install partially downloaded bytes.

Recovery decisions are logged without database contents. Restore and its local
legacy migration do not upload or repair the remote database object. The next
ordinary gameplay/admin commit still uses the existing asynchronous mirror;
there is no new freshness arbitration or historical backup policy.

Each later local atomic commit queues an immutable snapshot for asynchronous upload.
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

Testing/Showcase DBs, baselines, backups and diagnostic databases are local-only and never
supply data to the Normal R2 key. Already queued Normal uploads can finish while
a sandbox is active. Sandbox *gameplay audit events* remain in the common audit
stream with a mode tag; database isolation is not a separate audit-log policy.

## Recovery and starting a campaign

SysAdmin download exports the **active** DB; check the visible mode first.
Authorized upload validates/replaces that active snapshot through existing atomic
boundaries. Database deletion requires confirmation bound to the active database and a
complete backup successfully prepared and delivered before clearing state. A
backup failure aborts deletion; retry requires a new confirmation. Preserve the full
snapshot: definitions, ownership, histories, coverage, receipts and counters are
part of state, not disposable balances. Do not clear initialization metadata to
force a campaign import. Recovery/import cutovers prevent repairs from becoming
new gameplay gains.

For a deliberately fresh campaign, stop the bot, archive the existing complete
DB, arrange fresh local storage and a separate R2 prefix/object or disable remote
restore before startup. Otherwise R2 can restore the archived campaign. Verify
bootstrap receipt/inventory, operator access and settings, then explicitly
initialize opening move 1 in Admin Triggers. These are operator actions requiring
appropriate current authorization. The tracked 1910 baseline is described below.

Testing and Showcase are shared by the entire running bot, not private player
sandboxes. Mode-switch/reset confirmation is SysAdmin-only. Coordinate with
participants before a demonstration. Restart always selects Normal; sandbox edits
survive only while the same local disk survives. Heroku filesystem replacement
can discard all local-only sandboxes and their local backups. Export privately
before replacement and explicitly import into the intended active sandbox later.
Neither sandbox restores from R2. First Testing activation loads the validated
committed `data/seeds/testing.json`, grants the authorized switching SysAdmin
runtime access and writes `data/testing_database.json` plus the separate ignored
`data/testing_baseline.json`. Bootstrap player/role/password values are not copied.
Existing Testing files retain their own state without replacement or migration;
a missing/invalid seed fails fresh initialization/reset instead of falling back to
Normal. Testing Reset backs up the active test session, validates the committed
seed again, removes test players/progress and retains SysAdmins. Export Testing
through SysAdmin database download while the visible active mode is Testing.
Verify the source independently with `scripts/build_testing_seed.py`; use `--write`
only to regenerate the committed seed from deliberately accepted definitions.
The three version-controlled sources and three distinct ignored runtime databases
are listed in DATABASE; source datasets cannot recover private runtime progress.
See [DATABASE](DATABASE.md) for every path and
[SHOWCASE](SHOWCASE.md) for the fictional demonstration.

## Preparing Normal from the tracked 1910 baseline

The tracked `docs/Games/Third-Svitova-Burya-1910/database.json` was generated
without live data; it is a pristine campaign template. It cannot recover existing
players, histories or progress. Use a complete private live backup for that.
Checking or generating the template performs no live restoration, deployment
or player import. The separate `database_with_players.json` contains registered
assignments; it also remains an offline artifact until a separately authorized cutover.

For a separately authorized fresh initialization or destructive campaign restart:

1. Obtain explicit current authorization for the exact Normal replacement and
   decide whether this is a new campaign or recovery of an existing one. Replacing
   an existing campaign with a pristine template discards its progression.
2. Stop bot writes and archive the complete current Normal local snapshot and
   current R2 object privately, with timestamp, checksum, deployment prefix and
   recorded mode. Verify the backups can be parsed/reloaded offline. Do not commit
   them, scrub their history, or substitute the Git template for a live backup.
3. Check the tracked template using `scripts/build_1910_baseline.py` and the
   documented schema/import tests and human source review. Review roles/registration
   settings: the
   template intentionally has no IDs/passwords. Arrange operator bootstrap through
   the deployment's authorized environment; do not add IDs to the tracked file.
4. Prepare a separate local candidate using `Database(..., remote_mirror=None)`.
   Arrange a fresh R2 prefix/object or disable remote restore before any startup
   using it. Normal startup attempts R2 restore even when a local file exists:
   an older remote object can replace a newer local candidate. A local upload does
   not disable the next startup's R2 restoration.
5. Only under that separate authorization, atomically install the validated
   candidate at `data/database.json` while the bot is stopped, or use the authorized
   active **Normal** import workflow. Preserve the campaign receipt and all state
   fields; do not clear metadata to force bootstrap. R2 changes and key replacement
   also require explicit authorization. Document the chosen mirror/restore policy.
6. Start in Normal and verify inventory, receipt, mode, operator access and
   registration settings before accepting players. Opening move 1 is not fabricated
   in the template: initialize it once through Admin Triggers when authorized.
   Verify mirror convergence and a fresh private backup before relying on the host.
   Keep the archived snapshot/R2 object for an explicitly authorized rollback.

R2 currently mirrors one latest Normal object; it is not a versioned backup
catalog and the bot provides no historical restore selector. Coalescing can skip
intermediate states. R2 may lag the last local commit, and restart restoration can
therefore restore stale progress. The repository does not establish whether live
bucket versioning, external retention or persistent disks exist. Maintain private
operator exports/backups independently, verify remote convergence before planned
restarts, and inspect both sources before recovery. A missing/unavailable R2 object
and missing local file can lead to fresh bootstrap; that is not evidence of a
successful live recovery.

## Trade deadlines after restart

Startup always selects Normal and restores pending trades from its loaded state,
including a validated R2 restore or local fallback. The shared polling/webhook
`post_init` hook schedules each original `expires_at` deadline; overdue offers
are queued immediately. Delayed JobQueue startup does not discard those jobs.
Scheduling transfers no resources and creates no gameplay facts. The normal
serialized, generation-guarded expiry service removes each offer once and updates
its saved notifications; stale jobs cannot expire another mode's trade.
Testing/Showcase pending trades resume when that mode is selected. Reopening a
sandbox does not extend its deadlines. See `tests/test_trade_startup.py` and
`tests/test_showcase_trades.py` for hermetic startup/reload/mode coverage.

## Logs and diagnostics

Use the [canonical sanitized incident intake](POSTGAME_G3_FINDINGS.md#incident-capture-checklist-canonical-sanitized-intake)
for SHA/mode/timezone, source/cause IDs and requested/applied-fact correlation.
The [sanitized 1910 evidence](POSTGAME_EVIDENCE.md) preserves snapshot/log timing
limits; it is not a complete application log or proof of a deployed version.
Do not commit private runtime exports, raw player payloads or credentials.

Gameplay audit JSON lines rotate in `data/audit.log`; application logs are
separate. Supported application-log path environment overrides are `APP_LOG_PATH`,
`APPLICATION_LOG_PATH`, `APP_LOG_FILE`. SysAdmin log/export workflows are for
privileged operational inspection. Telegram notification/audit delivery is not the
persisted event-fact ledger used by Triggers.

Unhandled-error SysAdmin alerts retain exception messages and recent traceback
locations, prioritizing bot code and marking omitted detail. Recognized Telegram
network/rate-limit failures use a concise alert without a traceback; failed
operations are not retried by the error handler. Bad requests and computation
timeouts retain ordinary exception diagnostics. Alerts use each SysAdmin's EN/UK
preference and stay below 4000 UTF-16 units.

These diagnostics log complete sanitized exception stacks/chains even when alert
duplicates are suppressed for five minutes. They omit source lines, locals, update
text, usernames, button labels and callback payloads; context includes numeric
chat/user/message IDs, fixed route vocabulary, keyboard counts and matched button
positions. Known configured/environment credentials, current input, token
patterns and URLs are redacted before logging or sending. Alert-send failures
use the same sanitizer; if no recipient receives an alert, the next occurrence
can alert again. Partial delivery keeps duplicate suppression. This protection
is scoped to unhandled-error reporting and alert delivery, not all application
logging. Arbitrary private values unrelated to known credentials or current input
cannot be identified reliably; avoid putting private values in exception messages.

SysAdmin **Test Performance** runs the isolated simulator after confirmation; it
does not mutate the active campaign. A PASS validates diagnostic fixture
invariants, not hosting, production readiness or real Telegram/R2 delivery.
See [TESTING](TESTING.md) for commands, result interpretation and coverage.
