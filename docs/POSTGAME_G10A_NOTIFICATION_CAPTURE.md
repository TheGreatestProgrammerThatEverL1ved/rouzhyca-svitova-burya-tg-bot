# G10a — Durable WT notification capture

G9 is the **accepted design** in [the delivery specification](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md).
G10a implements only durable capture on `post-2026-1910-refinement`, from
`d272923216f9f927536c4e179ee199d9d1325f9f`.
The later [G10b1 transport foundation](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md)
extends the initial-state validator and adds internal CAS methods.
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) now implements worker/delivery and
runtime/process fences on this branch. [G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md)
now adds Trigger/verified Spirit capture only; source delivery remains separately
gated.
The remainder of this document describes the original G10a-only capture boundary. No deployment,
live activation, Telegram menu, sender, worker, retry scheduler, claims, leases,
acknowledgements or runtime send/drain fences were introduced by G10a itself.

Approved decisions: Q4 B accepts at-least-once future delivery with automatic
ambiguous-send retries and possible duplicates; Q7 A freezes registered controllers
at commit and requires current ownership checks on every future attempt; Q8 A
requires explicit SysAdmin maintenance activation; Q9 A permits one bot/writer
process only; Q10 A archives/disables ordinary imported delivery state. All cutovers
are prospective, with no historical backfill.

## Authoritative transaction boundary

`Database.commit` retains its existing order: mutator, validation, remaining WT
transition, Trigger dispatch, country/pool/cap validation. Move and Trigger cap
reconciliation remain at their existing gameplay phases. WT creates source-owned
`resource_changed` facts and once-only threshold receipts; those schemas are unchanged.
The new [projector](../bot/application/private_notifications.py) reads final facts,
not balance differences, handler replies or historical receipts.

The database retains the original state across inner commits and `defer_sync=True`.
At the actual outer write it copies the candidate, projects once, validates the
extension, then calls `JsonStore.save` once. Gameplay, facts, Trigger results,
receipts, groups and notification sequence share the same JSON serialization,
file fsync and atomic local replacement. Only successful persistence publishes
the projected candidate. Capture/validation/serialization/local I/O failure rolls
back memory and ID allocation; the old local bytes remain authoritative. Remote
mirroring remains asynchronous and best effort after local replacement.

A successful inner commit or deferred return is not durable success and contains
no new groups. Later operations may reconcile those pending facts before projection.
An ordinary commit flushes the entire deferred boundary. Known compatibility
writers explicitly use the same outer finalizer and defer inside a batch. Raw
`_write` is a guarded persistence leaf: it refuses pending/unfinalized gameplay
without discarding it. A passive/load write with no pending gameplay does not project.
An aborted outer batch restores its entry state, retaining any earlier explicitly
deferred boundary; a failed outer save rolls back the whole unsaved boundary.
Nested batches share the outer transaction, rather than creating savepoints.
Replacement and maintenance activation reject unflushed gameplay instead of
silently saving or discarding it. No existing cap or Trigger phase has moved.

## Version 1 persistence contract

The optional `private_notifications` object contains:

| Field | Meaning |
| --- | --- |
| `schema_version` | Exactly integer 1; boolean values are invalid |
| `instance_id`, `mode` | Stable `db:<UUID>` identity, bound to normal/testing/showcase storage mode |
| `cutovers.wt` | Version, unique epoch, UTC establishment time, actor, move and exclusive `after_event_fact_sequence` |
| `next_group_sequence` | Monotonic allocator; group IDs include the instance and sequence |
| `groups[id].content` | Immutable versioned identity, country/move/source/occurrence/revision/cause, receipt provenance, ordered facts and applied changes, minimal WT metadata and frozen recipients |
| `groups[id].transport.recipients` | Exactly the frozen electorate, with only initial `pending` state supported by G10a |

Each change copies the final resource/pool/before/after/requested/applied fact.
Military resources use the aggregate pool, including exemptions once. Zero-applied
rows produce no notice. Groups split on move, affected country, threshold execution
and cause; facts cannot appear twice. Receipt fields are copied explicitly, without
private predicates or arbitrary metadata. Threshold revision comes from the receipt.
The threshold's configured building increment is copied only when its current
revision still matches; otherwise it is unavailable (`null`). It is not a promise
of the current purchase price.

`recipient_ids` uses canonical `player_controls_country`, never reverse rosters,
privilege or actor fallbacks. `recipient_evidence` stores only registered=true and
the affected country for each frozen ID. No-controller groups have empty envelopes.
Later ownership changes neither rewrite nor retarget content; frozen evidence is
historical and grants no current delivery authority.

G10a initial transport includes attempt count 0, creation/update/due timestamps,
retry eligibility, null attempt/lease/confirmation/error fields, empty message IDs,
attempt history and operator audit. These fields reserve future bookkeeping; no
transition API existed in G10a. G10b1 now extends validation and supplies internal
CAS operations, as described in its linked contract.
General gameplay commits cannot edit the notification extension.

[Validation](../bot/domain/private_notifications.py) checks IDs, sequences, cutovers,
mode/instance, semantic uniqueness, ordered references and exact fact payloads,
receipt/source provenance, integer deltas/pools, frozen electorate evidence and
initial transport consistency. Unknown compatible fields survive at every level.
Malformed/unsupported extensions remain intact, with a load diagnostic. They never
become empty active queues. Newly eligible WT facts fail closed until separately
authorized repair/disable; unrelated gameplay can continue with existing damage
inert. A previously valid extension cannot be damaged by an ordinary transaction.
Already durable facts cannot be rewritten under active capture.

## Explicit activation and compatibility

[NotificationMaintenanceService.activate_wt](../bot/application/notification_maintenance.py)
is internal, with no runtime/startup/Telegram caller. It takes a target path and
mode, the expected instance ID and full expected WT cutover. It checks current
SysAdmin authority under the aggregate lock. First activation expects no instance
and no cutover; replacement supplies a fresh disabled instance. The marker uses
the current fact sequence without scanning historical facts or executing gameplay.
It saves atomically, then publishes the instance/marker. Failure leaves state/bytes
unchanged. An exact already-active expectation is idempotent without another save;
replaying an old absent-state expectation is stale. This service has only been
invoked against temporary test databases.

Absence of the extension remains disabled across legacy load/bootstrap. Reload
preserves supported identities and pending content without capture or Telegram
activity. `Database` receives its mode before loading; the runtime manager supplies
Testing/Showcase explicitly. A foreign-mode extension is retained inert and cannot
capture WT. Exports/backups preserve the complete extension.

Every ordinary `replace_data` operation, including `event_mode="preserve"`, archives
incoming and destination notification extensions under `private_notification_archives`
with archive ID, timestamp, reason and original extension. Existing archives and
unrelated imported root fields survive. Even malformed/unsupported extensions can
be archived intact. A fresh target-mode instance has empty groups/cutovers; future
capture requires new prospective activation. Replacement failures restore the prior
instance and archive state. Existing gameplay recovery coverage and Trigger counter
cutovers keep their existing meanings.

G10a adds no exact-instance disaster-restore operation. A future explicit operation
must verify mode/instance and authorization, stop competing writers/senders, retain
immutable content/attempt evidence and account for stale acknowledgements. Existing
Normal startup `JsonStore.restore` remains unchanged: it may install its supported
same-mode snapshot; malformed/foreign-mode notification data stays inert. Snapshot
lag can lose intents or later acknowledgements. Do not reconstruct missing notices
from receipts or claim a stronger remote recovery guarantee.

## Regression evidence and remaining boundary

[Permanent regression tests](../tests/test_private_notification_capture.py) cover
legacy/activation/reload, unsupported data and unknown fields; all WT writers,
multiple countries/thresholds, zero/floor/cap/aggregate outcomes, Trigger descendants,
frozen ownership and source/cause separation; nested/deferred/passive persistence,
concurrency and projection/save/serialization/fsync/replace failures; archive/import,
exports and runtime mode isolation. They use temporary files, synthetic facts,
`remote_mirror=None`, fake runtime services and no real Telegram.

Synthetic examples include requested −100 money with 30 available → applied −30;
requested +100 with final max 60 and starting balances 30/40/50 → applied +30/+20/+10;
requested −100 divisions with 10 regular + 5 exempt → one aggregate −15 fact.
Enabled/disabled projection runs produce identical gameplay/facts/receipts.
Validation commands and actual results are recorded in [TESTING](TESTING.md#durable-wt-capture-g10a).

One active bot/writer process is an explicit operational constraint. The in-process
RLock is not exclusive process ownership or deployment safety. G10b still needs
process ownership, runtime admission/drain/identity and live-recipient fences,
transport CAS/attempts/acknowledgements, retry/recovery scheduling, localization and
safe delivery. Country keys have no separate lifetime UUID; G10b must fence
deletion/recreation rather than trusting a reused name. At-least-once ambiguity
permits duplicates. Storage growth remains
unbounded with whole-JSON snapshots; no retention/pruning policy is introduced.
G11 needs a separately activated `sources` cutover at its own current sequence,
without consuming G10-era historical facts. Stop after G10a for independent review.

## G10b2 integration clarification

Capture content/IDs/cutovers and import isolation remain unchanged. Runtime-bound
identity losses now revoke old recipient transport rows at the outer save, after
capture, through the same finite reducer. The runtime guard tracks losses across
inner/deferred commits so a removed/recreated country or returned controller cannot
revive historical pending content. Standalone aggregate behavior is retained.
Loading/bootstrap still creates no rewards, intents, attempts or activation.
