# G11-Sb — Private Trigger/Spirit notification delivery

Current Resolution boundary: [G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md) now
captures non-Decision terminal effects. [G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md)
now admits them through the same worker with generic EN/UK wording, alongside
WT/production/Trigger.

Implemented on `post-2026-1910-refinement` from
`9dadf2ec91a6e5e7ef26b203e01316dd805063f4`. Stop for independent review.
No live database access, activation, Telegram run, deployment or merge is authorized.

[G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) owns immutable Trigger capture and
verified Spirit evidence. [G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md),
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) and
[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) retain the shared transport,
Q4 B ambiguous retries, frozen recipients, prospective cutovers and Q11 defaults.
This phase changes no gameplay, capture family, schema or activation workflow.
Already captured pending Trigger records use their existing family cutover.
There is no new marker, history backfill or automatic activation.

## Presentation and visibility

The existing adapter dispatches `trigger` to EN/UK `private_trigger` templates.
Messages show affected country, execution move, ordered actual applied signed
resource changes, military pools and resource-limit adjustment wording. Opposing
rows remain distinct; exempt units are not added to aggregate units a second time.
Timing distinguishes execution in the source move, execution after a delay, and a
recurring event's current move. Generic wording avoids private Trigger/Decision
names, origin IDs, predicates, bindings, foreign balances and conditions. Capture
metadata is never dumped into a message. Frozen country/resource amounts are never
recalculated from today's infrastructure, definitions or balances.

A frozen Spirit name requires Sa's exact retained revision witness and accepted
own-country source relationship, plus a currently valid same-country Spirit.
The current player country views expose both active and inactive own Spirits;
deactivation therefore preserves name eligibility. Renaming retains the frozen
historical label; it never substitutes today's name. Missing, foreign or malformed
current sources render generically. No condition-only or foreign attribution is
inferred. Labels/templates are escaped and campaign localization is preserved.

The worker binds its disclosure decision and rendering to one aggregate read lock.
Immediately before each request, it rechecks the existing runtime/controller permit
and any disclosed Spirit's evidence/current source visibility. If visibility is
lost after rendering, the attempt stops, retains earlier successful IDs and retries
the whole group; the next attempt renders generic text. Already accepted Telegram
messages cannot be retracted. The guard does not turn source metadata into a new
permission role or a general visibility engine.

The formatter reuses existing HTML pagination, 3,500-unit body budget, stable
12-hex notice reference and localized part labels. The shared worker enforces
Telegram's 4,096 UTF-16-unit limit. Current player language, target-mode defaults
and overrides are resolved on each attempt, including retries.

## Shared scheduling and delivery boundary

The explicit delivery allowlist is now exactly `wt`, `production`, `trigger`.
One chronological due queue, sender, CAS service, cooldown and runtime coordinator
serve all three. Ordering remains due time, allocation sequence, recipient ID;
no family priority is introduced. Each family's own prospective marker is required.
WT and production formatting, Q11 settings, process ownership, durable retry/lease
recovery, whole-group confirmation, page-by-page authority and mode/generation/
instance fencing remain shared. Visibility rechecks use direct source/witness
lookups rather than searching retained Trigger/event history.

All pages must succeed before confirmation. Partial sends, lost acknowledgements
and ambiguous acceptance can duplicate earlier pages under Q4 B; successful IDs
and durable attempts remain inspectable. Confirmed records never automatically
resend. Ownership loss revokes old recipients without retargeting notices to new
controllers. Normal/Testing/Showcase queues and settings remain independent;
controls drain live requests before publication, and imports archive/disable them.

Direct Decision facts and all terminal Resolution facts remain excluded by Sa.
Thus existing Decision and Decision-sourced Resolution outcomes gain no duplicate
private notice. Independent child Trigger grants remain eligible. Non-Decision
terminal Resolution capture, scheduled-effect notices and long-war penalty notices
remain separate tasks. Modifier-only Spirit changes produce no separate grant.

## Verification and growth

[Permanent delivery tests](../tests/test_trigger_notification_delivery.py) cover
EN/UK generic/verified rendering, current visibility/evidence failures, foreign
and chained effects, pools/caps/opposing rows, direct/delayed/recurring timing,
private metadata, HTML/UTF-16 pagination, ambiguous/temporary/permanent outcomes,
partial sends/current-language retries, claim/ack save failure, abandoned claims,
ownership/source loss between pages, runtime drains, mode isolation, imports,
Decision/Resolution duplicate exclusion and mixed chronological delivery.
Sa's former capture-only exclusion test now protects expressly authorized delivery
while asserting immutable captured content. The unsupported-family renderer test
uses an actually unsupported family. Existing capture and transport assertions
remain intact.

The bounded performance cases use 60 and 300 groups across all three families,
20 and 100 Trigger occurrences, growing retained facts and attempts, real temporary
JSON/fsync and fake transports. Each family is selected first at each size. They
bound claim-to-request time at five seconds, hold a live request while proving
one claim/sender, no extra scan saves and an available runtime lock, then require
one whole-group acknowledgement for two real pages. This is a generous hermetic
regression bound, not a production capacity guarantee.

The offline probe extends the existing script:

```bash
.venv/bin/python scripts/measure_notification_worker.py --triggers
```

It measures three-family queues with ten synthetic countries/two recipients,
recurring Spirit sources, retained failed attempts, long EN/UK pages, real local
writes, virtual pacing and fake Telegram. Results and executed acceptance are
recorded in [TESTING](TESTING.md#private-trigger-delivery-g11-sb).
Whole JSON and unbounded retained history still grow; disk latency can delay
aggregate operations. Local ownership is not distributed coordination. Remote
snapshot lag can lose intents/acks or cause duplicates after restore. No live
smoke test or stronger delivery/disaster-recovery guarantee is claimed.

Stop after G11-Sb for independent review. No next phase is authorized.
