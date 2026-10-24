# G11-Pa — Durable production notification capture

Implemented on `post-2026-1910-refinement` from
`a5a37bf99b36a18637d4b0d7523bec92d1eed9ab`. Independent review is next.
[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) now implements delivery through the
shared worker; later G11 Trigger/Spirit work remains separately gated. The Pa-only
worker isolation and next gate below describe the original accepted capture phase.
No production database access, live cutover, Telegram delivery, deployment or merge
is part of this change.

[G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md) and
[G10a](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) retain their transaction, frozen
registered-recipient, mode and import contracts.
[G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) transport validation/CAS and
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) WT delivery remain supported.
Ordinary factory income previously appeared only in gameplay facts/audit logging,
without a player notification. Military Factory and Shipyard production had the
same gap. Capturing it does not attribute all production to a Spirit.

## Capture and persisted content

`Database` calls the application `project_notifications` once at the existing
outer durable boundary. The projector selects only newly committed
`resource_changed` facts whose `source.kind` is `production`. Existing move,
modifier, happiness, building-disable, Trigger and cap phases are unchanged.
Final facts supply actual applied amounts after cap reconciliation, including the
existing allocation of cap haircuts/floor credits. No balance comparison, historical
fact scan, reward, event replay or extra cap enforcement occurs.

The compatible version 1 extension gains optional `cutovers.production` and
`content.family = "production"`. Existing WT content requires no migration.
One summary contains the ordered nonzero money/divisions/ships facts for one
country and move. Zero-applied rows are omitted; an entirely zero production pass
creates no group. A country without registered controllers still has an inspectable
group with an empty recipient envelope. Multiple moves in one outer batch remain
separate summaries.

Production content uses source ID `<move>:<country>`, occurrence ID
`production:<move>:<country>`, cause `move:<move>`, null revision and null receipt.
These identify ordinary move production, not a definition or a fabricated receipt.
Each referenced fact must have its original exact source ID
`<move>:<country>:<resource>`, null related ID and regular pool. Military production
facts describe the regular pool; WT military facts keep their aggregate-pool
contract. Changes copy final before/after/requested/applied payloads verbatim.
Metadata contains only `attribution: production`, null label and null Spirit.
No source predicates or inferred Spirit relationship are retained.

The shared envelope allocator freezes canonical registered controllers from the
final candidate, with sorted unique IDs and registration evidence, and creates
pending transport rows. Later ownership never retargets content. Validation checks
family/cutover, exact fact provenance/payloads, ordering, uniqueness and one
production summary per country/move. Compatible unknown fields survive.
Unsupported/malformed state remains intact and inert; eligible capture fails
closed. Content and already durable facts cannot be rewritten by gameplay.

Gameplay, facts, groups and sequence allocation use one atomic JSON save.
Projection, validation, serialization, fsync or replacement failure restores the
original memory and local bytes. Inner/deferred commits do not freeze content;
final reconciliation happens before projection. Local persistence remains
authoritative and remote mirroring remains asynchronous/best effort.

## Explicit prospective activation and isolation

`NotificationMaintenanceService.activate_production` is an internal maintenance
API with the same live SysAdmin, target path/mode, expected instance and full
expected family-cutover checks as `activate_wt`. It requires a durable, quiescent
boundary. It saves a marker at the current fact sequence without dispatching
anything. An exact repeated expectation is idempotent; stale initial expectations
fail. It preserves WT cutovers/groups and does not enable WT. WT activation likewise
preserves production state. No startup, menu or automatic activation caller exists.
Only temporary hermetic databases were activated during validation.

Reload preserves identities/content without capture or gameplay. Normal, Testing
and Showcase retain independent mode-bound state. Ordinary replacement archives
incoming/destination extensions and creates a fresh disabled instance, including
for production records; new prospective activation is required. No historical
backfill is permitted after activation, import or upgrade.

The WT worker filters `family == wt` **before** due selection, claim/recovery,
rate-limit accounting and backlog metrics. Production pending/retry/claimed rows
cannot consume its scan limit, stall WT with a cooldown, be recovered or reach its
renderer/sender. Existing WT localization, retries and delivery are unchanged.
Shared transport CAS and runtime identity-revocation plumbing remain generic;
they do not enable an automatic production sender.

## Validation and next gate

[Regression commands/results](TESTING.md#durable-production-capture-g11-pa)
cover normal production, modifiers, exact 100% happiness, each disabled building,
fixed/country/ratio caps and exempt pools, zero output, frozen multi-country
ownership, atomic failures, batch/deferred boundaries, concurrent/stale moves,
reload/cutover/import/mode isolation, malformed/compatible data, and WT coexistence.
Existing WT capture/transport/worker and production gameplay suites also run.
All tests use temporary paths, fake transports and `remote_mirror=None`.

**At the Pa gate, G11-Pb remained:** implement EN/UK production rendering and safe pagination of
actual applied amounts, explicitly admit this family to delivery, and extend fake
transport retry/recovery/ack, ownership, runtime mode/drain, localization/override
and WT coexistence coverage. Preserve frozen recipients, no historical backfill,
no gameplay replay and Q4 B possible duplicates for ambiguous sends. No live
activation or deployment is authorized. Stop after G11-Pa for independent review.

## Changed files

| Area | Files |
| --- | --- |
| Capture, cutover, validation and worker isolation | `bot/application/private_notifications.py`, `bot/application/notification_maintenance.py`, `bot/application/notification_worker.py`, `bot/domain/private_notifications.py`, `bot/database.py` |
| Permanent verification | `tests/test_production_notification_capture.py`; existing projector instrumentation in `tests/test_private_notification_capture.py`, `tests/test_notification_delivery.py` |
| Documentation | `docs/POSTGAME_G11PA_PRODUCTION_CAPTURE.md`, `docs/POSTGAME_IMPLEMENTATION_PLAN.md`, `docs/POSTGAME_BACKLOG.md`, `docs/TESTING.md`, `docs/README.md`, `docs/FEATURES.md`; current-status pointers in `docs/POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md`, `docs/POSTGAME_G10B2_NOTIFICATION_WORKER.md` |
