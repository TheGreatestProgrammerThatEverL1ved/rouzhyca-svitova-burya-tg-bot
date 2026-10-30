# G11-Rb — Private Resolution notification delivery

Implemented on `post-2026-1910-refinement` from
`3328a159d952dc7432605ef158252497e7a81117`. Stop for independent review; G11b
is not part of this task. No live database access, production activation, issue
#223 edit, deployment or merge is performed.

[G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md) retains capture/provenance, the
independent prospective `resolution` cutover and immutable affected-country groups.
[G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md),
[G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md),
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md),
[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) and
[G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) retain the shared transport, recipient,
runtime and retry contracts. There is no schema migration, new capture family,
new maintenance marker, automatic activation or history scan. Existing captured
pending Resolution records use their own explicit marker after this delivery upgrade.

## Generic presentation

The existing `PrivateWtTelegramAdapter` dispatches `resolution` to concise EN/UK
`private_resolution` templates. The heading and neutral resolved-request wording
cover both successful paths and successfully applied decline bundles, without
claiming the human outcome was success. Messages show affected country, execution
move and ordered signed actual applied resource deltas from immutable content.
Opposing changes stay separate. Military aggregate/exempt pools are labelled using
the existing localized pool descriptions; aggregate strength is never added again.
Requested/applied differences receive a resource-limit adjustment explanation.
Amounts are never recomputed from today's balances, modifiers or definitions.

Resolution presentation uses generic source wording unconditionally. It does not
read or disclose Trigger/Spirit names, request titles/descriptions, selected options,
response actors, origin IDs, predicates, private bindings or foreign balances.
There is no source visibility join or named attribution fallback. Each affected
country's own group and frozen registered controllers determine its envelope.
Empty no-controller envelopes have nothing to send. Capture's shared public-outcome
classifier still excludes Control Decisions and Decision-sourced Trigger Resolutions;
independently generated child Trigger grants retain their own notifications.

The formatter reuses HTML escaping, resource labels/emojis, campaign localization,
3,500-unit body pagination, 12-hex notice references and localized part labels.
The worker enforces Telegram's 4,096 UTF-16-unit limit. Current player language,
mode defaults and locale overrides are resolved on every attempt, including retries.

## Shared admission, scheduling and recovery

The single delivery allowlist now contains `wt`, `production`, `trigger`,
`resolution`. Existing worker scans, backlog accounting, CAS claims and runtime
send permits all use this same set and require the addressed family's cutover.
A Resolution-only instance works without WT/production/Trigger activation. The
scheduler still orders due time, allocation sequence and recipient ID, with no
family priority or separate worker. A server rate limit from any family holds all
four; ordinary temporary retries yield to other due work.

Q11 remains unchanged: 2-second scans, at most 50 selected candidates/one persisted
transition per scan, 30-second request deadline, 120-second lease with 30-second
renewal, one-second recipient pacing and bounded/jittered ordinary backoff without
temporary-retry exhaustion. One sender holds the runtime coordinator. Requests and
task drains occur outside aggregate/runtime locks; whole-snapshot writes keep the
existing off-event-loop cancel-and-wait behavior.

All pages must succeed before whole-group acknowledgement. Partial successful IDs
remain durable on failure; the next attempt renders and retries the entire group.
Q4 B permits duplicates after ambiguous acceptance or lost acknowledgement. Restart
recovers expired claims only after process ownership and dead-task proof; stale
claim tokens cannot acknowledge a newer attempt. Delivery never executes Resolution
or Trigger effects. Frozen content and already confirmed groups do not replay.

Every page rechecks the frozen recipient's current registration/ownership and exact
DB object, instance, mode, generation and claim. Ownership loss revokes the old
recipient without retargeting to a new controller. Identity changes, import/reset,
mode switches and shutdown retain existing admission/drain fences. Normal, Testing
and Showcase remain independent. Ordinary imports archive incoming/destination
queues and leave a fresh disabled instance; prospective reactivation never backfills.

## Verification and limits

[Permanent tests](../tests/test_resolution_notification_delivery.py) exercise
EN/UK rendering/escaping, generic privacy, success/decline paths, foreign/multiple
controllers and empty envelopes, caps/opposing deltas/pools, long pages/whole-group
retry/current language, ambiguous/temporary/permanent outcomes, claim/ack save
faults, both crash windows/restart/stale tokens, ownership checks between pages,
identity/mode drains, all-mode queues, import archives/no backfill, public duplicate
exclusion, independent child grants, four-family chronological ordering, shared
server cooldown and ordinary retry fairness. Ra's former delivery-exclusion cases
now assert authorized delivery/recovery with unchanged frozen content; its capture
provenance/rollback/import/privacy assertions remain intact.

Eight bounded growth cases use the temporary offline fixture with 80/400 groups,
20/100 accepted terminal Resolutions, 20/100 Trigger occurrences, growing event
facts and 160/800 retained prior recipient attempts. Each family is selected first
at each size. They assert claim-to-request under five seconds, one live sender and
claim save, no extra scan writes while sending, an available runtime lock, two real
localized pages, one whole-group acknowledgement save and no gameplay changes.
These bounds are local regression evidence, not a production SLA or capacity claim.

See [executed validation](TESTING.md#private-resolution-delivery-g11-rb).
Whole-JSON snapshots and unbounded accepted/history retention still increase copy,
validation and save costs. Ambiguous retries can duplicate messages; accepted pages
cannot be retracted after later ownership loss. Local locks do not support multiple
hosts/writers. Asynchronous remote snapshot lag can lose intents/acknowledgements
or duplicate delivery after restore. No stronger recovery guarantee or live
Telegram/production smoke test is claimed. Activation/deployment/merge require
separate authorization. Stop after G11-Rb for independent review; do not begin G11b.
