# G10b1 — Durable notification transport state

G9 remains the [accepted delivery design](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md).
[G10a](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) supplies durable WT capture. G10b1
adds Telegram-independent state validation and transport-only CAS persistence on
`post-2026-1910-refinement`, starting at `dd1ec1980e763adf17fba13e7aded9c0306771e9`.
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) now supplies actual WT delivery,
scheduling and runtime/process fencing on this branch.
[G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) now adds Trigger capture only; Trigger
claims and delivery remain disabled. This document records the original G10b1-only foundation: no
production caller, startup action, callback, activation, deployment or network
request was added by G10b1. Existing Decision/trade/Resolution flows are unchanged.

Approved Q4 B permits automatic ambiguous/unconfirmed retry with duplicates in
the future; Q7 A freezes the registered creation-time electorate; Q8 A requires
explicit SysAdmin activation; Q9 A requires one active bot/writer; Q10 A archives
and disables ordinary imports. Cutover remains prospective without backfill.
G10a still creates its original `pending` records only after explicit activation.
No campaign rules, WT, Trigger, receipt, fact, source or cap semantics change.

## Persisted contract

The version 1 extension, immutable content and frozen `recipient_ids` are retained.
The [validator](../bot/domain/private_notifications.py) now accepts all eight
supported states and rejects inconsistent chronology, schedule, attempt identity,
lease, classifications, successful-ID evidence, confirmation and operator audit.
A legacy G10a pending row validates unchanged; there is no load migration.
Unknown compatible fields survive. Unsupported/malformed records remain intact
and inert through G10a's diagnostic; they are never coerced into new pending work.
Archives are not queues and cannot be addressed through the transport service.

| Field | Contract |
| --- | --- |
| `attempt_count`, `last_attempt_at` | Count reserved durable attempts, including a crash before sending; never reset |
| `attempt_history` | Ordered numbered attempts with UUID token, boot, generation, instance/mode, start/finish, lease deadline, outcome, safe error and returned message IDs |
| `lease` | Only claimed: `token`, `worker_boot_id`, `claimed_generation`, `instance_id`, `mode`, `expires_at`; renew retains identity and cannot shorten expiry |
| `lease_evidence`, `previous_error` on closed attempts | Final lease and preceding error snapshots retain compatible unknown fields when clearing/replacing active bookkeeping |
| `retry_eligible`, `next_attempt_at` | True plus UTC due time only for pending/retry_wait; false/null otherwise |
| `ambiguous_delivery` | Added on first transport transition; cumulative historical ambiguity, retained even after eventual confirmation; missing defaults to false only when no attempt has been reserved |
| `message_ids` | Ordered unique positive successful Telegram IDs accumulated across attempts, exactly backed by attempt evidence; no message text |
| `confirmed_at` | Only on confirmed, matching the final successful attempt's finish time; confirmation requires at least one successful ID |
| `last_error` | Fixed classification code, ambiguity boolean and UTC time; no raw exception, message content or hidden predicate accepted by the API |
| `operator_actions` | Append-only SysAdmin ID/time/action/reason and expected status/attempt number; no free-text private error logs |

UTC timestamps are nonnegative integer Unix seconds, excluding booleans and values
beyond year 9999. Every method uses an injectable clock. A time earlier than the
recipient's durable `updated_at` raises `DeliveryClockError` without rewriting
history. Forward jumps can make schedules due but never bypass live-task checks.
This is a deterministic fail-closed policy; G10b2 needs clock incident visibility
and monotonic deadlines for running tasks. A persistently regressed wall clock
holds work until corrected; it is not silently clamped to invent elapsed time.

## Explicit methods and transitions

The [pure reducer](../bot/domain/notification_delivery.py) executes a finite set
of operations. The [internal service](../bot/application/notification_delivery.py)
accepts `DeliveryExpectation(instance_id, mode, generation, group_id, recipient_id,
status, attempt_count, claim_token)`. Success returns a detached `DeliveryResult`
with the durable row and next expectation. Rejection raises `DeliveryConflict`,
`PermissionError`, `DeliveryClockError` or validation/input errors; save failures
propagate. Rejected operations do not publish state. A replayed old claim or
completion fails CAS rather than reserving another attempt or acknowledging twice.

| Method | Allowed source → destination | Additional condition |
| --- | --- | --- |
| `claim` | pending/retry_wait → claimed | Due, current registered ownership, fresh UUID token, explicit positive lease interval |
| `renew` | claimed → claimed | Same boot, generation and token; no new attempt, expiry can extend after deadline if claim remains owned |
| `confirm` | claimed → confirmed | Same owner/token, complete successful-ID evidence supplied by caller |
| `temporary_failure` | claimed → retry_wait | network_unavailable/service_unavailable, explicit positive retry interval |
| `ambiguous_failure` | claimed → retry_wait | timeout/connection_lost/unknown_acceptance; ambiguity retained |
| `rate_limit` | claimed → retry_wait | Explicit server delay in seconds; never shorten it; no lease while waiting |
| `permanent_failure` | claimed → permanent_failed | Caller has proven bot_blocked/invalid_destination; unknown errors are rejected |
| `suspend` | pending/retry_wait/claimed → suspended | Audited current SysAdmin hold; owning claimed task can classify rendering_invalid/unknown_error without fabricating an operator |
| `revoke` | pending/retry_wait/claimed/suspended/permanent_failed → revoked | Current registered ownership absent; claimed operations retain owner/token checks |
| `recover_abandoned` | claimed → retry_wait | Expired lease AND explicit false from live-task ownership interface; ambiguity retained |
| `resume` | suspended/permanent_failed → retry_wait | Audited current SysAdmin, renewed registered ownership and explicit retry interval |
| `quarantine` | pending/retry_wait/suspended/permanent_failed → quarantined | Audited SysAdmin hold; no automatic exit/repair API |
| `release_not_sent` | claimed → pending | Owning caller guarantees no request began; reserved attempt ends as not_sent |

Confirmed, revoked and quarantined are never automatically retried. Revoked stays
terminal even if ownership returns. Quarantine can hold a supported envelope; it
cannot repair a malformed extension. Version-aware repair needs separate scope.
All closed attempts and previous operator actions survive recovery/retry. Partial
successful-page IDs can accompany a failure; these are retained and mark ambiguity.
A whole-group retry may repeat successful pages. IDs are evidence, not dedupe keys.
Neither lease expiry nor changed ownership invalidates evidence of an already
accepted request: the owning token can confirm until another transition wins.
The future worker, not this API, proves whole-group success and error classification.

## CAS and persistence boundary

The service runs under the existing Database RLock and checks the bound Database
object's mode, explicit instance/group/frozen recipient, generation, expected
state/attempt count and exact token. Owned lease operations additionally require
matching worker boot and claimed generation. An old boot cannot renew/confirm a
previous boot's claim. Recovery can address the old lease using the current
service generation and original token, with explicit liveness/expiry proof.
Two concurrent claims on the same Database object have one durable winner.
The attempt count also fences state ABA after a not_sent release or later retry.

Only a copied recipient transport row from the finite reducer is installed into
a deep copy of the aggregate. There is no caller-supplied mutator/content/recipient
patch. Validation precedes `JsonStore.save`; publication follows successful save.
The save uses existing temporary sibling serialization, flush/fsync and atomic
local replacement; failures before replacement preserve exact old file bytes and
leave memory untouched. Remote mirroring remains asynchronous, best effort and
after the authoritative local replacement. No new remote client/key is created.
This retains existing filesystem guarantees, not new directory-fsync/power-loss
hardening or cross-process CAS.

No `Database.commit`, capture projector, WT or Trigger hook is invoked. Active
batches, deferred unflushed gameplay and reentrant calls during a gameplay commit
are rejected. A small active-commit counter covers the mutator phase before the
existing pending-write marker is installed; gameplay order and projection are
otherwise unchanged. Balances, receipts, facts, Trigger state, content, other
recipients, cutovers, sequences, archives and unknown root fields remain exact copies.

## Recovery, privacy and future integration

Crash before request and crash after hypothetical acceptance leave the same
unconfirmed durable claim. A failed acknowledgement save also leaves that claim.
After expiry and proof of no surviving task, recovery closes it as `abandoned`,
sets an ambiguous safe error and schedules retry_wait without inventing success.
The next claim increments attempts and uses a new token. A delayed old ack cannot
overwrite that claim. This is the approved at-least-once policy; duplicates are
permitted and gameplay is never replayed. No worker currently performs recovery.

`LiveTaskOwnership.is_active(worker_boot_id, claim_token)` is the future ownership
interface. Only **False** proves absence; True or None rejects recovery, including
after lease expiry and for a foreign boot. The implementation must synchronize
registration/cancellation/termination with claim admission and avoid blocking or
DB mutation inside this query under the aggregate lock. Foreign-boot death can be
asserted only after exclusive writer ownership. No runtime task registry is
implemented in G10b1, and no permissive production default is supplied.

`is_currently_authorized` intersects the frozen electorate with current
`player_controls_country`: registered player, canonical ownership, country still
exists. Admin/SysAdmin privilege and reverse rosters grant no ownership. Claim and
operator resume require that check; revoke requires its failure. It returns a
point-in-time boolean, **not a send permit**. There is no retargeting/new-recipient
API and no foreign-country content returned through this authorization check.

G10b2 must independently implement and validate:

- Exclusive lifetime writer locking before load/restore/send; shared Database
  object and live-task registry; no multi-host coordination claim from JSON/RLock.
- Runtime-manager admission/permit and two-stage drain protocol for all mode
  switches, replacements, reset/delete, shutdown and ownership/registration/country
  identity mutations, including synchronous API bypasses. No await under RLock.
- Active Database object/instance/mode/generation and current ownership checks
  before every Telegram request/page, destination equal to frozen positive user
  ID, and task completion/ack/permit release ordering. Service-bound generation
  alone does not observe manager switches or establish active-mode authority.
- Real safe Telegram error classification, whole-group EN/UK rendering/paging,
  ambiguity after cancellation/timeouts, PTB retry limits, request deadlines,
  monotonic live-task timing, limiter/cooldowns, backoff/jitter, due scans and retry
  scheduling. Explicit intervals here do not approve G9's proposed numeric defaults.
- Operator inspection/incident reporting, controlled activation integration and
  version-aware quarantine repair; no production maintenance surface exists here.

Ordinary imports retain all eight states in inert archives and create a fresh
disabled instance. Same-mode reload preserves states without attempts or rewards.
Existing asynchronous remote snapshot lag can lose intents or acknowledgements;
stale snapshots can duplicate delivery. No new exact-instance restore API exists.
Country keys have no lifetime UUID: G10b2 must fence deletion/rename/recreation,
rather than trusting a reused key. Applied fact attribution retains G10a/G9's cap
allocation and unavailable-revision limitations; transport does not infer missing
facts, effects, labels or Spirit links. G11 needs its own future sources cutover.

Whole-JSON snapshots, deep copies, validation and retained histories grow without
retention. See [validation and measurements](TESTING.md#durable-transport-state-g10b1)
for hermetic measurements and evidence. No pruning or storage migration is added.
Stop after G10b1; G10b2 requires independent review and authorization.

## G10b2 integration clarification

The worker uses these exact transitions and immutable G10a content. `suspend` now
accepts optional successful-page IDs (already supported by the pure reducer), so
a later Telegram HTML error retains partial transport evidence. Transport and
maintenance saves additionally verify production process ownership. Runtime-bound
identity revocation uses the same reducer atomically with the authorized mutation;
standalone G10b1 services retain their tested behavior. Whole-snapshot worker calls
run off the event loop with cancel-and-wait protection, under the existing lock order.
The new coordinator supplies trustworthy live-task/boot evidence; foreign-boot
absence requires held exclusive local ownership. See G10b2 for defaults, drains,
classification, recovery tests and measured operating limits. No schema migration,
automatic activation, pruning or exact-instance disaster-restore API was added.
