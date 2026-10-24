# G10b2 — Reliable private WT delivery

Implemented on `post-2026-1910-refinement`, from
`6051282ff85888d9fd4964437c08e58a993c1a20`. Independent review is next; stop here.
No merge, deployment, production database/remote-storage change, live bot run or
notification cutover was performed. At that gate, G11 had not started.
[G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) adds ordinary production capture.
[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) now enables that family through the
same worker/adapter/runtime fences. [G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md)
adds capture-only Trigger records, excluded from the WT/production worker. The
contract below records the original WT phase.

[G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md) is the accepted design.
[G10a](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) owns immutable durable WT capture;
[G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) owns transport validation/CAS.
G10b2 connects those interfaces to a worker, private Telegram adapter and runtime
fences. It changes no WT effects, gameplay, Decision/trade broadcasts or Resolution
prompts. The supported version 1 JSON format is retained without migration/pruning.

## Ownership and lifecycle

Production `build_application` constructs `Database(process_owned=True)`. Before
load, restore, bootstrap or Telegram initialization, `DatabaseSetOwnership` obtains
nonblocking exclusive POSIX `flock` on `.bot-instance.lock` in the storage directory.
One directory covers Normal, Testing, Showcase, baselines and related backups.
Symlink/hardlink mode-alias protections remain; production validates mode paths
before restore. Unsafe ownership files and competing local processes fail closed.
The lock file is never unlinked; its descriptor is close-on-exec. Orderly shutdown
closes it after send termination and existing remote drains; OS process termination
also releases it. Production writes check that the original ownership inode is
still held. Failed composition releases ownership. Temporary standalone Database
usage retains its original behavior; operational writers must acquire ownership.

This is a **local single-process contract**. Simultaneous independent Heroku
instances, independent writable database objects, separate hosts/containers with
separate filesystems and competing remote snapshot writers remain unsupported.
A filesystem lock is not distributed coordination. Do not scale independent bot
instances against the same Telegram credentials or remote snapshot.

`post_init` preserves trade timer restoration and starts one manager-owned
`NotificationWorker`; repeated initialization does not create a second worker.
The process ownership object and database runtime binding reject competing workers.
The worker remains inert for legacy/disabled/unsupported extensions. Startup never
calls maintenance activation. Normal alone is initially active. `post_stop` closes
admission and terminates sends before PTB transport shutdown; `post_shutdown` also
provides a fallback, then preserves database/audit remote draining and releases
ownership. The worker is an explicit lifecycle task, not a PTB task that would
make `Application.stop()` wait forever.

## Admission, mutation and privacy

`NotificationCoordinator` owns the control guard, admission gate and live group
registry. Each immutable send permit binds the exact Database object, persistent
instance, mode, runtime generation, country, frozen positive recipient and durable
claim token. Every page checks all of these, the current owned claim and canonical
registered controller immediately before the adapter call. No callback chat ID,
reverse roster, actor fallback or Admin privilege grants delivery authority.

The normal sequence is due inspection, live authorization, persisted claim, task/
permit registration, localized rendering, sequential requests outside the runtime
lock, durable outcome, then deregistration. Claims are never held in a batch while
waiting for recipient pacing. One scan inspects at most 50 selected due candidates
and makes at most one full-snapshot transition, including recovery/revocation.
Metadata validation/age accounting traverses the retained extension once; terminal
or not-yet-due records cause no writes. No inactive database is scanned for sending.

Potential ownership/registration/country controls, mode switches, upload, reset,
delete and shutdown use two stages: close admission under the runtime lock,
release it, cancel-and-await requests, reacquire it, then run the existing live
authority/session/token/generation checks and mutation. A separate control guard
serializes competing controls. Existing handler and trade-timer serialization is
preserved. Private WT requests do not hold the runtime lock across Telegram I/O.
No drain/network wait holds the aggregate RLock. A 35-second drain observation
limit refuses publication and leaves admission closed if termination is unproved;
it never treats timeout as successful cancellation. Repeated cancellation cannot
orphan a cancellation-resistant child request.

Direct synchronous conflicting mutations fail before persistence while a send is
live. Runtime-bound finalization atomically revokes lost historical recipients
through the existing finite reducer, after capture and before saving. Temporary
transaction-local retirement evidence survives inner/deferred operations and is
removed at outer finalization. Country deletion/recreation or controller removal/
re-addition within one batch cannot revive historical pending notices. Fresh groups captured at that same outer commit
still freeze the final eligible controllers. Save failure rolls
back that revocation together with the mutation. Later controllers receive only
newly captured groups. Standalone G10a/G10b1 behavior and tests remain unchanged.
Ordinary replacement still archives incoming/destination state and disables a
fresh instance; it is not exact-instance disaster recovery.

An already accepted Telegram message may arrive after cancellation/publication.
The bot cannot retract it. The guarantee concerns initiated/local in-flight
requests and current authorization, not Telegram's later delivery time.

## Defaults, failures and recovery

Approved Q11 settings are unchanged:

| Setting | Value |
| --- | --- |
| Concurrent senders | 1 |
| Scan interval / maximum selected candidates | 2 seconds / 50 |
| Initial retry / ordinary cap | 5 / 3,600 seconds |
| Positive ordinary jitter | 0–20%, total capped at 3,600 seconds |
| Temporary/ambiguous retry limit | None |
| End-to-end request deadline | 30 seconds, monotonic |
| Durable claim lease / renewal interval | 120 / 30 seconds |
| Per-recipient pacing | At most 1 request/second |
| Incident threshold | 10 attempts failing/unconfirmed or 24 hours pending |

Backoff after attempt n is `min(3600, 5 * 2**min(n-1, 10))`, followed by
positive jitter and the ordinary cap. Rate-limit scheduling uses the larger of
that delay and the rounded-up server retry-after, even beyond one hour. A retained
future rate-limit cooldown also holds other recipient admission, including after
restart. PTB `AIORateLimiter` remains; the installed PTB adapter's integer
`rate_limit_args=0` forbids its retry loop, leaving one call/page/attempt. Pacing
before the first claim is a due hold; later-page pacing retains the live lease.

Timeout and PTB network errors are ambiguous acceptance, not proof of non-delivery.
Explicit Telegram blocked/deactivated/not-found evidence alone permits permanent
recipient failure. HTML/rendering faults suspend the recipient; partial successful
IDs survive a later HTML failure. Unexpected errors retry ambiguously and produce
a safe incident. InvalidToken and unclassified Forbidden suspend global admission
while retaining work; resolve configuration and restart under ownership, rather
than marking all users permanently unreachable. No raw exception/payload or hidden
conditions enter logs or persisted classifications. Known temporary classifications
also retry indefinitely. Successful-page IDs, including a late successful result
during cancellation, are retained when the outcome save succeeds.

Confirmation requires every page to succeed. Partial failures retry the whole
group and can repeat earlier pages. Acknowledgement-save failure leaves a durable
unconfirmed claim, never false success. New processes use new boot IDs. Expired
claims recover only with explicit false liveness evidence; current live tasks and
unknown foreign ownership forbid recovery regardless of lease expiry. Foreign
boots are dead only under exclusive process ownership. Recovery closes the old
attempt ambiguously, schedules retry, and never invokes gameplay. Stale tokens
cannot acknowledge a newer attempt. Confirmed groups never automatically resend.
Persisted clocks use UTC integer seconds; regression holds work with a diagnostic
without rewriting chronology. In-process deadlines/pacing use monotonic time.

`inspect()` exposes bounded aggregate state counts, pending groups, oldest pending/
retry age, maximum attempts, fixed-code incident counts, worker/ownership state and
live-task count. Fixed-code logs are throttled to one per code per five minutes.
Rendering failures, malformed/unsupported extensions, clock anomalies, persistence
faults, global suspension, stopped worker and unavailable ownership are visible.
There are no new SysAdmin chat alerts, callbacks or activation menus.

## Presentation and synthetic examples

`PrivateWtTelegramAdapter` resolves the target database's current language/defaults/
overrides on each attempt. Rendering uses immutable actual applied rows, ordered
signed deltas, localized resources/emojis and labelled military pools. Opposing
changes remain separate; zeros do not fabricate losses. Templates and data are
escaped. HTML pagination reserves room for stable 12-hex notice references and
localized part numbers, conservatively within 4,096 UTF-16 units. Every page is
reauthorized. Current validated WT pricing is labelled separately; the uncertain
stored firing increment is never presented as verified historical pricing.
World War remains an independent Admin-managed state.

The following are actual rendered excerpts from temporary synthetic state. WT 25
requested −100 with 30 money available; manual WT 75 later granted military units.
Current WT was then 50. Notice references are synthetic instance hashes.

```text
EN
Notice a03753576c7d
🌍 World Tension threshold 25 fired
Move 1 · Country: Synthetic A
Fired automatically.
Applied threshold consequences:
• 💰 Money: -30
Adjusted by resource limits; the amount above is the actual change.
Current ongoing WT rule: +50 to the base price of 🏦 Factories.

UK
Сповіщення 09215b86b599
🌍 Спрацював поріг світової напруги 75
Хід 1 · Країна: Synthetic A
Адміністратор запустив поріг вручну.
Застосовані наслідки порога:
• 🪖 Дивізії · загальна військова сила (звичайна + поза лімітом, враховано один раз): +20
• 🚢 Кораблі · загальна військова сила (звичайна + поза лімітом, враховано один раз): +10
Поточне тривале правило WT: +50 до базової ціни 🏦 Фабрики.
```

Both complete messages additionally list Military Factory and Shipyard surcharges,
explain subsequent modifiers/rounding and explicitly separate World War state.

## Workload measurements and limits

[Offline measurement script](../scripts/measure_notification_worker.py) uses ten
countries, two recipients each, 10/50/100 thresholds, one retained failure per
recipient/group, real temporary JSON/fsync, no remote mirror and fake Telegram.
Long EN/UK overrides force two-page groups. Three attempts per size measure the
claim scan and whole group; virtual pacing avoids real one-second waits. These
are local measurements, not production latency or throughput guarantees.

| Groups / retained attempts | Snapshot bytes | Claim scan median | Whole group median | Largest event-loop gap |
| --- | --- | --- | --- | --- |
| 100 / 200 | 787,596 | 52.06 ms | 125.62 ms | 11.86 ms |
| 500 / 1,000 | 3,869,431 | 257.03 ms | 568.80 ms | 22.78 ms |
| 1,000 / 2,000 | 7,729,458 | 525.03 ms | 1,098.38 ms | 32.83 ms |
| 1,000 / 2,000, extra 50 ms/save | 7,729,458 | 577.40 ms | 1,221.15 ms | 31.60 ms |

Each success probe sent six pages, confirmed three recipients and retained the other
197/997/1,997 retry rows; observed maximum live sender count was one. With the
1,000-group dataset, three ambiguous outage attempts retained all 2,000 retry rows
(607.91 ms median claim scan, 1,239.57 ms median attempt, 33.74 ms largest event-loop
gap). A 7,200-second rate limit admitted just one request across three scans;
subsequent scans made no writes, retained all 2,000 rows and took about 65.65 ms
(median). The largest loop gap was 29.01 ms. Permanent deterministic tests additionally
verify indefinite retries and no writes for not-yet-eligible work. Initial synchronous processing produced up to
783 ms event-loop gaps. Delivery validation/rendering/CAS now runs in one awaited
thread operation at a time. Cancellation waits for its actual termination before
releasing the runtime lock; deterministic blocked-write tests protect this rule.
This changes no Q11 setting. Gameplay updates can wait behind an atomic claim or
ack (about 0.6 seconds in the largest sample), but Telegram waits do not hold the
update lock and unrelated event-loop work stays responsive.

At two-second scans, no-backoff single-page work has a ceiling of about 30 groups/
minute before persistence overhead; 2,000 recipient groups need at least about
67 minutes, longer with paging/pacing, slow storage or outages. Whole JSON and
unbounded retained histories continue to grow; no pruning, database engine or
storage guarantee was added. Very slow/nonterminating filesystem calls can defer
runtime publication; fail-closed behavior remains. Remote snapshot lag can lose
intents or acknowledgements and cause duplicates on restore; no history backfill
or stronger disaster-recovery guarantee is claimed.

Permanent coverage and executed acceptance gates are in
[TESTING](TESTING.md#private-wt-worker-g10b2). No live cutover is implied by tests.

## Changed-file inventory

All changes belong to G10b2; the complete commit can be inspected with `git show --stat`.

| Area | Files |
| --- | --- |
| Worker and transport foundations | `bot/application/notification_worker.py`, `bot/application/notification_delivery.py`, `bot/application/notification_maintenance.py` |
| Ownership, runtime and persistence | `bot/process_ownership.py`, `bot/notification_runtime.py`, `bot/runtime_database.py`, `bot/database.py`, `bot/main.py` |
| Presentation | `bot/telegram/private_wt_notifications.py`, `bot/locales/en.json`, `bot/locales/uk.json` |
| Permanent verification | `tests/test_notification_worker.py`, `tests/test_i18n_contract.py`, `tests/test_phase6_architecture.py`, `tests/test_trade_startup.py`, `tests/test_r2_recovery.py`, `tests/test_capability_e2e.py`, `tests/database_upload_support.py` |
| Offline workload probe | `scripts/measure_notification_worker.py` |
| Documentation | `docs/README.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/FEATURES.md`, `docs/OPERATIONS.md`, `docs/TESTING.md`, `docs/POSTGAME_IMPLEMENTATION_PLAN.md`, `docs/POSTGAME_BACKLOG.md`, `docs/POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md`, `docs/POSTGAME_G10A_NOTIFICATION_CAPTURE.md`, `docs/POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md`, `docs/POSTGAME_G10B2_NOTIFICATION_WORKER.md` |
