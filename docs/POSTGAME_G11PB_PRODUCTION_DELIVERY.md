# G11-Pb — Private production notification delivery

Current delivery: [G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) now admits captured
Trigger effects through the shared worker, with live own-Spirit visibility checks.
Capture-only/delivery-exclusion statements below describe the original phase gate.

Implemented on `post-2026-1910-refinement` from
`258a39c0f9b559380a221fdccdfe692bfb218a87`. Stop for independent review.
No live database access, production cutover, Telegram run, deployment or merge was
performed. [G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) subsequently adds Trigger
capture only; Trigger delivery remains separately authorized future work.

[G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) owns prospective production capture.
[G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md) and
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) retain the approved Q4 B delivery
policy, Q7 frozen recipients, Q8 explicit cutovers, Q9 one writer, Q10 archive/disable
imports and Q11 defaults. No gameplay, capture, fact or persisted schema changes
are introduced here. Existing Pa pending records can now use their established
production cutover; no second marker, automatic activation or history scan is added.

## Rendering and shared worker

The existing `PrivateWtTelegramAdapter` retains its module/class name for caller
compatibility. Its renderer dispatches only WT and production to their own formatters;
transport remains the same single-call adapter. WT text is unchanged. Production
uses new EN/UK `private_production` templates with current per-player language,
mode defaults/overrides, existing resource labels and HTML escaping. The summary
shows country, move, and Factory → money, Military Factory → divisions and Shipyard
→ ships. Rows show signed **actual applied** amounts copied from immutable content.
When requested and applied differ, a separate localized line explicitly identifies
both amounts and the resource-limit adjustment. No historical amount is recalculated
from today's infrastructure, happiness, modifiers or balances. There is no inferred
Spirit attribution or hidden source metadata in the message.

Both formatters share existing HTML pagination, a stable 12-hex notice reference
and localized part labels. The body uses the existing 3,500-unit pagination budget;
the worker rejects pages over Telegram's 4,096 UTF-16-unit limit. Production military
rows describe the ordinary production pool recorded by Pa; exempt balances are not
added again. Zero-applied rows remain omitted by capture.

The domain delivery allowlist contains exactly `wt` and `production`, independently
of capture/schema support. Worker extension admission, scans and aggregate backlog
metrics use it. Each runtime permit requires the addressed group's own family to
be admitted and have its explicit cutover. A production-only instance therefore
works without a WT marker. Unsupported/malformed extensions remain inert.

Both families share the original chronological due queue: due time, group allocation
sequence, then recipient ID. There is no family priority or separate sender.
Temporary retries move to their durable future schedule so other due work proceeds;
server rate-limit cooldowns apply across both families. Scans retain the 50-candidate
limit and make at most one claim/recovery/revocation save; one live sender occupies
the shared coordinator. Q11 remains 2-second scans, 30-second request deadline,
120-second lease/30-second renewal, 1-second recipient pacing, capped/jittered
ordinary retries and no temporary-retry exhaustion. No inner retry loop is added.

## Persistence, authority and lifecycle

The existing CAS service/reducer, process ownership, runtime-generation fencing,
registered-controller checks before every page, two-stage drain and acknowledgement
paths are unchanged. Claims save before requests. Every page is reauthorized against
the active object/instance/mode/generation/country/frozen recipient/token. Ownership
loss revokes historical recipients; newly appointed controllers do not inherit old
notices. No privilege or reverse-roster fallback grants send authority.

All pages must succeed before confirmation. Partial-page failures retain successful
IDs and schedule a whole-group retry, which may repeat pages or use a changed current
language. Claim-save failure sends nothing. Acknowledgement-save failure or restart
can retry ambiguously after proven abandoned-lease recovery; no false confirmation
or gameplay replay occurs. Confirmed groups do not resend. Pending Pa content stays
immutable through all transport transitions and reloads.

Normal, Testing and Showcase remain independent; inactive queues are dormant.
Switch/replace/identity controls drain live production requests before publication.
Imports retain incoming/destination queues as inert archives and create a fresh
disabled instance requiring prospective activation. Startup still activates nothing,
and never backfills old facts or executes gameplay.

## Validation and bounded workload

[Executed checks](TESTING.md#private-production-delivery-g11-pb) include all existing
G10/Pa capture, transport, worker and i18n regressions plus 28 new delivery cases.
Pa's four earlier worker-isolation cases now assert the expressly authorized shared
production delivery/recovery/cooldown behavior; their immutable-content and capture
assertions remain. No capture safety regression was removed.

The extended offline probe runs with:

```bash
.venv/bin/python scripts/measure_notification_worker.py --mixed
```

It generates temporary actual WT and production facts for ten synthetic countries,
two recipients each, retains one failed attempt per row, and uses fake Telegram,
virtual pacing, real local JSON/fsync and long EN/UK overrides. Synthetic retry due
times exercise both formatters. Three attempts are measured at each size; these
local measurements are observations, not production performance guarantees.

| Groups (half production) / retained attempts | Snapshot bytes | Claim scan median | Attempt median | Largest event-loop gap |
| --- | --- | --- | --- | --- |
| 200 / 400 | 1,551,833 | 121.32 ms | 285.71 ms | 32.43 ms |
| 1,000 / 2,000 | 7,652,442 | 621.41 ms | 1,379.76 ms | 49.28 ms |
| 1,000 / 2,000, extra 50 ms/save | 7,652,442 | 692.44 ms | 1,460.06 ms | 45.41 ms |

Each probe rendered both families, sent six pages, confirmed three recipient/group
attempts and observed at most one live sender. Permanent deterministic tests hold
requests against a 200-group/400-recipient mixed queue, prove repeated scans reserve
no additional claim/save, acquire the runtime lock while network I/O is blocked,
and verify exactly one claim plus one whole-group acknowledgement save. They run
with both WT and production selected first.

## Remaining risks and boundary

Q4 B permits duplicate messages after ambiguous acceptance, partial sends or lost
acknowledgements. Telegram may deliver a previously accepted request after a local
drain or revocation. Whole-JSON snapshots and retained facts/groups/attempts grow
without pruning; storage latency can delay other operations while an atomic write
holds the lock, and large chronological backlogs delay either family. Exclusive
ownership is local to one writer, not distributed coordination. Asynchronous remote
snapshot lag can lose intents/acknowledgements or duplicate restored sends; no
stronger disaster-recovery guarantee is claimed. No live smoke test was run.

G11-Sa now captures applied Trigger/verified Spirit effects. Their delivery,
non-Decision terminal Resolution capture and scheduled-effect notices remain
unimplemented. G11-Pb authorizes no deployment, activation, new families or follow-up
phase. Stop for independent review.

## Changed files

| Area | Files |
| --- | --- |
| Shared delivery admission/runtime | `bot/application/notification_worker.py`, `bot/domain/notification_delivery.py`, `bot/notification_runtime.py` |
| Presentation | `bot/telegram/private_wt_notifications.py`, `bot/locales/en.json`, `bot/locales/uk.json` |
| Verification and workload probe | `tests/test_production_notification_delivery.py`, `tests/test_production_notification_capture.py`, `tests/test_i18n_contract.py`, `scripts/measure_notification_worker.py` |
| Current documentation | `docs/POSTGAME_G11PB_PRODUCTION_DELIVERY.md`, `docs/POSTGAME_IMPLEMENTATION_PLAN.md`, `docs/POSTGAME_BACKLOG.md`, `docs/TESTING.md`, `docs/README.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE.md`, `docs/FEATURES.md`, `docs/OPERATIONS.md` |
| Prior-contract status pointers | `docs/POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md`, `docs/POSTGAME_G10B2_NOTIFICATION_WORKER.md`, `docs/POSTGAME_G11PA_PRODUCTION_CAPTURE.md` |
