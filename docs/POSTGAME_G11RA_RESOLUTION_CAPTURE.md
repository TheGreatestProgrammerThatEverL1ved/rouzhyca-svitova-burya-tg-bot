# G11-Ra — Durable non-Decision Resolution capture

Current delivery: [G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md) now admits
Resolution records through the shared worker with generic EN/UK wording. Capture
and content remain unchanged. Capture-only/exclusion statements below record
the original Ra gate.

Implemented on `post-2026-1910-refinement` from
`1d43e8f3640bead436d168d545c6eae5b7e3e3b1`. **Capture only; stop for independent
review.** No live database access, activation, Telegram run, deployment or merge.

[G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md),
[G10a](POSTGAME_G10A_NOTIFICATION_CAPTURE.md),
[G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) and
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) retain their atomic persistence,
frozen registered recipients, import/mode isolation and transport contracts.
[G11-Pa/Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) and
[G11-Sa/Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) remain independent source families.

## Eligible facts and exact execution evidence

The compatible version 1 extension adds optional `cutovers.resolution` and
`content.family = resolution`. `NotificationMaintenanceService.activate_resolution`
is an internal maintenance API, with no startup or Telegram caller. It uses current
SysAdmin authority, target path/mode and expected instance/full family-cutover CAS.
It rejects unflushed gameplay, preserves the other cutovers and establishes an
exclusive current fact sequence. It never scans history or activates another family.
A request pending before cutover can produce a future terminal effect; an already
resolved request cannot acquire new effect facts or be backfilled.

The existing outer durable projector selects new `resource_changed` facts with
`source.kind = resolution`, after existing final cap reconciliation. The read-only
[provenance helper](../bot/domain/resolution_notifications.py) joins the exact
Resolution key/ID and cause, resolved status, execution move and final accepted
response/audit. It enumerates complete operation IDs
`<Resolution ID>:<terminal stage ID>:<terminal option ID>:<operation index>`;
opaque IDs are never split. It checks the selected successful path, or only the
terminal decline option on failure, accepted target/resource bindings, affected
country, resource, military pool and requested additions. Optional unselected slot
effects are filtered exactly as at execution. Previously accepted source/stages,
availability, responses and committed target choices cannot be rewritten to
manufacture provenance. Repeated operation facts are rejected.

Successfully committed decline bundles are eligible even when the human outcome
is `failure`. Pending/continued requests, failed prerequisites, unauthorized/stale
responses and failed effect execution produce no grant notice. No effects are
executed by capture. Final facts, rather than outcome receipts or balance differences,
own the actual amounts, including cap ceilings/floors and later outer reconciliation.
Zero-applied rows are omitted. Opposing and repeated-resource operations remain
ordered separate rows; they are never netted. Groups split by execution move,
affected country, exact Resolution and cause.

The public classifier `has_public_decision_outcome` is shared with
`broadcast_control_decision_outcome` without changing its audience or presentation:
exclude `source.kind = control_decision`, and `source.kind = trigger` whose accepted
`source.definition.source.kind = decision_used`. Other Trigger ancestries are not
suppressed. Independently generated child Trigger grants retain their own
`trigger` groups/cutover, including children of publicly announced Resolutions.

## Minimal content and persistence

`source.kind` is `resolution`; `source.id` and `occurrence_id` identify the exact
Resolution, and `source.revision` is its accepted terminal record revision, rather
than an inferred live Trigger/Decision definition revision. `cause_id` is that
Resolution ID; `receipt` is null. Metadata contains only `attribution = resolution`,
the accepted `origin_kind`, null label and null Spirit. There are no copied titles,
option labels, responses, hidden predicates, descriptions, private bindings or
foreign balances. Each group contains only its affected country's final facts.
Registered canonical controllers are frozen from the final outer candidate;
privilege/reverse rosters do not grant recipients. No-controller envelopes stay empty.
Later ownership changes never retarget immutable content.

Gameplay, resolutions, child occurrences, facts, groups and sequence allocation
share the existing single atomic local JSON save. Projection/validation,
serialization, fsync and replacement failures restore memory and exact old bytes.
Inner/deferred writes do not publish content or freeze ownership early. Reload
performs no capture or reward replay. Unknown compatible fields survive;
malformed/unsupported extensions remain intact/inert and new effect capture fails
closed. Normal/Testing/Showcase retain independent identities and markers. Ordinary
imports archive incoming and destination extensions and create a fresh disabled
instance, including `event_mode = preserve`. Remote mirroring remains asynchronous
and best effort; unbounded whole-JSON/history growth and snapshot lag remain.

## Capture-only gate and G11-Rb requirements

The delivery allowlist stays exactly `wt`, `production`, `trigger`. Resolution
rows do not enter worker scans, due ordering, abandoned-claim recovery, server
cooldowns, backlog accounting, rendering or runtime send permits. Transport CAS
rejects Resolution claims. New rows remain pending with zero attempts. The existing
runtime identity-loss guard may revoke historical recipients, as for other families.
There is no Resolution renderer, sender, new callback, i18n text or delivery claim.

G11-Rb requires separate review/authorization: EN/UK generic privacy-safe wording
for actual gains/losses and cap adjustments; HTML/UTF-16 pagination; explicit shared
worker/CAS/runtime family admission; current registered ownership before each page;
fake-transport partial/ambiguous/temporary/permanent outcomes, retry/ack-save/crash
recovery, import/mode/drain and all-family coexistence tests. Any proposed named
source attribution needs its own frozen evidence and live visibility checks.
Preserve Q4 B possible duplicates, frozen recipients, no backfill and no gameplay
replay. Production activation, deployment and merge remain separate tasks.

See [permanent tests](../tests/test_resolution_notification_capture.py) and
[executed validation](TESTING.md#durable-resolution-capture-g11-ra).
