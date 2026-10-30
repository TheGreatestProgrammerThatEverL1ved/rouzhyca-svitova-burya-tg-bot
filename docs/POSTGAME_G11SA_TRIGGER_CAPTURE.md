# G11-Sa — Durable Trigger/Spirit effect capture

Current delivery: [G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) now admits captured
Trigger effects through the shared worker, with live own-Spirit visibility checks.
Capture-only/delivery-exclusion statements below describe the original phase gate.

Implemented on `post-2026-1910-refinement` from
`d4df6efa4b60576d2dfd70ab9a30b7d9fa4bef72`. Stop for independent review.
This phase captures pending records only. No live database access, activation,
Telegram run, deployment or merge is authorized or performed.

[G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md),
[G10a](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) and
[G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) retain the existing atomic projector,
prospective cutover, frozen registered recipients, mode and import contracts.
[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) still delivers only WT/production.

## Capture and source evidence

The compatible version 1 extension adds optional `cutovers.trigger` and
`content.family = trigger`. `NotificationMaintenanceService.activate_trigger`
uses the same explicit current SysAdmin, path/mode, expected instance and full
family-cutover CAS checks as the other families. It rejects pending gameplay,
preserves other families and never scans history. No startup or Telegram caller
activates it. Missing legacy extensions remain disabled; import archives incoming
and destination state and creates a disabled target-mode instance. Normal,
Testing and Showcase retain independent identities and markers.

The existing outer durable projector selects only new `resource_changed` facts
with `source.kind = trigger_occurrence` after final cap reconciliation. It reads
actual requested/applied payloads rather than comparing balances or replaying
rules. Each fact must match an applied accepted occurrence: exact cause/occurrence
ID, execution move, accepted operation's complete ID `<occurrence>:<index>`,
affected country, resource and pool. Opaque IDs are never split. Previously
applied occurrences cannot acquire new facts; pending accepted bundles cannot be
rewritten during execution. Invalid provenance fails the whole save closed.

Groups split by move, affected country, occurrence and cause. Ordered nonzero
facts remain separate rows, including opposing deltas, repeated resources and
aggregate/exempt military pools. Zero-applied rows create no notice. Skipped,
failed, pending and dispatched-only occurrences produce none. Successful siblings
and child occurrences keep their own groups. Country-floor credits and ceiling
haircuts use exactly the allocation retained in final facts; unattributed global
floor repairs do not become invented source income.

`source` stores kind `trigger_occurrence`, accepted Trigger definition ID/revision
and occurrence ID; `cause_id` is the occurrence ID; `receipt` is null. Metadata
contains `origin_kind`, `timing` (`direct`, `delayed` or `recurring`), a null Trigger
label and attribution `trigger`, `decision_trigger` or verified `own_spirit`.
No conditions, descriptions, bound targets/resources, foreign balances, counter
predicates or private Trigger names are copied. Each affected country's own
resource facts and final registered controllers determine its envelope, including
empty envelopes for countries without controllers. Later ownership never retargets
immutable content.

Direct applied Decision-sourced Trigger bundles use `decision_trigger`: they are
separate grants from the original publicly announced Decision. Direct Decision
facts (`decision_used`) and all terminal Resolution facts (`resolution`) are
excluded. Public direct-Decision and Decision-sourced Trigger Resolution terminal
outcomes therefore gain no duplicate capture. A child Trigger caused by a
Resolution resource fact remains an independent eligible occurrence.

## Conservative Spirit attribution

Accepted occurrences retain the Spirit relationship but no Spirit name/revision
snapshot. A same-country `spirit_tick` or `spirit_changed` relationship is necessary
but insufficient to copy today's name. Capture also requires a valid own-country
Spirit and a retained `admin_spirit_save`/`admin_spirit_state` transition whose exact
`<Spirit ID>:<revision>` source matches that live revision. The witness must precede
the occurrence's first included effect fact. For a change source it must be the
exact accepted event ID/move; for a tick its active witness must occur at or before
the tick's source move and its identity must equal
`spirit:<Spirit ID>:move:<move>`. Execution must occur in that source move.

The minimal frozen Spirit object stores ID, revision, label and `evidence_fact_id`.
Reload validates the relationship against retained occurrence/event evidence,
without joining a later live Spirit name. Later rename/deactivation cannot rewrite
an old notice. Missing revision evidence, a late revision, effect-generated
transitions lacking revision evidence, once-policy sources without an exact event,
foreign effects and a Spirit mentioned only in a condition all retain generic
attribution. Modifier-only Spirit changes produce no extra resource notice.
Future delivery must escape frozen labels and recheck current own-source visibility;
capture evidence alone never authorizes disclosure or sending.

## Atomicity and delivery boundary

Gameplay, occurrences, facts, all groups and the allocator share the existing
single atomic local JSON save. Projection, serialization, fsync and replacement
failures restore memory, IDs and file bytes. Inner/deferred changes remain
unpublished until their final save; final cap facts and registered ownership win.
Reload creates no rewards, intents or attempts. Compatible unknown fields survive;
malformed extensions remain intact/inert and eligible new capture fails closed.
Remote mirroring remains asynchronous and best effort.

The delivery allowlist remains exactly `wt` and `production`. Trigger groups do
not enter worker scans, claims/recovery, cooldown accounting, backlog metrics,
rendering or runtime send permits. Transport CAS also explicitly rejects a Trigger
claim. New recipient rows stay pending with zero attempts; the existing runtime
identity-loss guard may revoke historical recipients as before. No Trigger renderer
or delivery activation is added.

## Validation and remaining tasks

[Permanent tests](../tests/test_trigger_notification_capture.py) exercise all
Trigger source kinds, delayed accepted revisions, recurring ticks, chains, foreign
and no-controller effects, mixed pools/opposing rows, skipped/failed/zero/dispatched
occurrences, private metadata, verified/unverified Spirit labels, caps and final
batch ownership, local failure rollback, deferred saves, concurrent cutover/events,
legacy reload, modes/imports, unknown/malformed state and WT/production coexistence.
See [executed checks](TESTING.md#durable-trigger-capture-g11-sa).

The separately reviewed delivery phase must implement EN/UK generic/verified-source
rendering, safe pagination, current source visibility, explicit family admission
and fake-transport retry/recovery/ack/controller/mode/drain coverage. Existing
Trigger pending records must not be backfilled or replayed; Q4 B still permits
ambiguous-send duplicates once delivery is authorized. Production activation,
deployment and merge require separate authorization.

Non-Decision terminal Resolution effects require their own capture logic and remain
separately tracked. Scheduled effects and long-war losses remain outside G11-Sa.
Stop after G11-Sa for independent review.
