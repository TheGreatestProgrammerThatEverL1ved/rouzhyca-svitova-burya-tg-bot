# G9 — Durable private notification delivery design

Current delivery: [G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) now admits captured
Trigger effects through the shared worker, with live own-Spirit visibility checks.
Capture-only/delivery-exclusion statements below describe the original phase gate.

Status: **accepted G9 design** (2026-10-23). The separately authorized
[G10a implementation](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) supplies durable WT
capture only. The later [G10b1 foundation](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md)
implements transport-state persistence/CAS. [G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md)
now implements WT worker/delivery and runtime/process fencing on the feature branch;
[G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) now adds ordinary production capture
only. [G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) now implements production
delivery through that same worker. [G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md)
adds Trigger/verified Spirit effect capture; [G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md)
now delivers those records. [G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md) adds
non-Decision terminal Resolution capture.
[G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md) now delivers these records with
generic wording through the same shared worker and runtime fences.
The design and historical
G9 validation below retain their original scope; current behavior is in those
implementation contracts.
Approved follow-up decisions: Q7 A frozen registered electorate, Q8 A explicit
SysAdmin maintenance activation, Q9 A single writer, Q10 A archive/disable ordinary
imports. Those decisions supersede the corresponding review questions below;
Q11 approves the initial numeric defaults in section 7.1. These decisions are
settled. The original review questions below are historical design context, not
requests to reopen the approved choices. Current implementation is linked above.
This is a documentation-only specification against branch
`post-2026-1910-refinement`, starting at
`c3f60cd088c196f75dca83fe87b98ac3cf30e9f0`. Nothing here implements an outbox,
worker, migration, callback or message. Implementation parts require separate authorization;
merge, deployment and production cutover are excluded.

Engineering authority: [AGENTS](../AGENTS.md), [documentation hierarchy](README.md),
[architecture](ARCHITECTURE.md), [database](DATABASE.md), [testing](TESTING.md),
[implementation plan](POSTGAME_IMPLEMENTATION_PLAN.md) and
[backlog](POSTGAME_BACKLOG.md). Campaign context is the
[English rules](Games/Third-Svitova-Burya-1910/RULES_EN.md); this design changes no
campaign rule, effect, permission or human adjudication boundary.

## 1. Approved contract and limits

**Q4 Option B is approved: automatic retry with possible duplicate messages.**
Persist eligible notification intent in the same local JSON replacement as the
successful gameplay transition. Automatically retry unacknowledged sends,
including timeouts and interrupted claims after restart. Delivery never invokes a
gameplay service, reapplies an effect, dispatches a Trigger or advances a move.
A durably confirmed recipient delivery is never retried automatically.

Telegram acceptance and local JSON acknowledgement cannot commit atomically.
A timeout, or a crash after acceptance before the acknowledgement save, can mean
that a message arrived even though the record remains retryable. Retry it anyway;
duplicates are permitted by Option B. This is **at-least-once delivery policy,
not exactly-once delivery**. Eventual delivery is conditional on retained durable
state, continued authorization, an active mode, a functioning transport and the
absence of an explicit suspension/permanent failure. Blocking the bot or losing
ownership cannot be overcome by retrying.

Existing gameplay atomicity/idempotency remains independent: once-only WT
receipts, accepted Decision uses, occurrence identities, Resolution revisions and
trade completion ledgers prevent their own replay at existing commit boundaries.
This design adds no global exactly-once guarantee to arbitrary operations (a
second intentional purchase can be another valid purchase). A delivery retry only
updates transport state, so it cannot apply the original gameplay change twice.

**Prospective cutover is approved.** Loading/importing old facts, receipts,
balances or histories creates no notification backlog and executes no gameplay.
Enabling G11 later must not scan G10-era historical facts for new source notices.

## 2. Verified current interfaces and entrypoint inventory

The following is observed in repository source, rather than a claim that a new
system was tested. Existing tests cited below were inspected as coverage evidence;
no implementation tests were run for G9. Names identify current interfaces; all
new record/API names in later sections are proposals.

### 2.1 Commit and persistence boundaries

- [Database](../bot/database.py), `commit`: under an RLock, copy previous state,
  invoke the mutator, validate, apply any remaining increasing-WT transition,
  dispatch committed sources, validate country/pool invariants, then publish/save.
  The dispatcher consumes `_trigger_source_refs` and `_trigger_dispatch_progress`;
  neither is a durable notification interface. Save failure restores memory.
- `update` is a compatibility alias for `commit`. `batch_update` keeps the outer
  original state and RLock, defers inner saves and writes once on successful exit;
  failure restores the outer state. A returned inner result is not durable success.
  `defer_sync=True` also defers a write; repository search found no production
  caller supplying it, but `end_war` exposes the compatibility argument.
- `replace_data` normalizes and writes directly, bypassing `commit`/dispatch.
  Recovery replacement marks fact/counter coverage. Constructors, load repairs,
  a few settings getters, and initialization also reach `_write`/`JsonStore.save`.
  Therefore a hook in `_write` or `JsonStore` would be too broad and too late to
  establish semantic notification intent safely.
- [DatabaseNormalizer](../bot/database_schema.py), `normalize`, preserves unknown
  top-level extensions while normalizing supported collections. Existing fact
  validation is strict. Notification fields must live in a separate extension;
  do not extend or reinterpret event facts or gameplay receipts.
- [JsonStore](../bot/persistence.py), `save`, serializes a temporary sibling,
  flushes/fsyncs its file and atomically replaces the local path. Mirror submission
  follows replacement and is best effort. This is the existing local durability
  boundary; it is not a distributed transaction or a promise beyond filesystem
  guarantees (directory fsync/power-loss hardening is outside G9).

### 2.2 Mutation inventory

All rows feed the shared finalization boundary proposed in section 3, even where
existing direct messages mean the parent effect is filtered from G10/G11 notices.
Notifications select the **fact's affected country**, including foreign targets.

| Actual ingress / current interface | Authoritative evidence and timing | G10/G11 treatment |
| --- | --- | --- |
| Admin global WT edit: [AdminGlobalService.set_value](../bot/application/admin_globals.py), `Database.update_global`; generic committed WT increase | [fire_threshold / apply_wt_transition](../bot/domain/wt_rules.py) record per-country resource facts plus one receipt per threshold. `commit` is a fallback for other writers; receipts suppress re-crossing. | G10 captures actual WT facts from every writer, not just move results. Falling WT changes live price rules without a new one-shot loss. |
| Manual Fire once: [WtRuleService.fire](../bot/application/wt_rules.py), [Admin WT UI](../bot/telegram/admin_wt_rules.py) | Live Admin/revision/receipt checks; `source: manual` receipt and Admin cause. A new receipt alone is not a resource delta. | Same G10 capture; no duplicate on already-fired/stale/rejected calls. |
| Next Move: [MoveService.progress](../bot/application/moves.py), [resolve_move](../bot/domain/moves.py) | Expected move/authority; immediate Decisions, production, schedules, war penalties, caps, opening and due Trigger dispatch. MoveService performs additional cap reconciliation and marks dispatch progress; `commit` can still dispatch remaining sources. | Capture only final facts after all these stages; G10 WT and G11 eligible sources can coexist in one transaction. No generic production alerts added. |
| Immediate Control Decisions | Immutable `control_decision_history.uses`; facts `decision_used`, cause = use ID; [effect engine](../bot/domain/effects.py) adds operation suffixes to fact source IDs. Failed bundles do not publish staged facts. | Preserve existing public Decision announcements; no private copy of parent Decision outcomes. Independently caused WT or eligible child Trigger effects remain eligible. |
| Terminal branch, Country/Admin Approval, explicit decline effects: [ResolutionService.respond](../bot/application/resolutions.py) | Live actor/stage/revision/prerequisite checks; terminal `outcome.effects` and `resource_changed` facts, source `resolution`, base source ID `resolution:stage:option`, cause = Resolution ID. Intermediate responses hold effects. | G11 adds only non-Decision-source applied effects; no pending/advanced prompt as an effect, no failed prerequisite notice as success. An explicit decline bundle can apply successfully despite the human outcome being “failure.” |
| Admin Spirit create/edit/activate/deactivate/delete: [SpiritService](../bot/application/spirits.py) | `spirit_changed` facts on actual transitions, retired IDs/reference safety; source dispatch may immediately grant resources or create requests. | Transition alone is not a grant. G11 captures downstream actual resource effects; modifier changes alone get no numeric grant notice. |
| Immediate, delayed and recurring Triggers: [dispatch_committed_sources / dispatch_due_occurrences](../bot/application/triggers.py), [occurrences](../bot/domain/triggers.py) | Immutable occurrence action/conditions/source context; `pending`, `applied`, `skipped`, `failed`, `dispatched`. Direct effects use occurrence cause/operation IDs; dispatched requests defer application to a Resolution. Chained facts reenter the bounded source queue. | G11 handles actual effects once committed, including counters and opening/Spirit ticks. Scheduling, `dispatched`, skipped and failed states are not execution. |
| Building purchase: [CountryService._purchase_building](../bot/application/countries.py) | Transactional live assessment/ownership; `building_purchase` debit/output facts and `construction_completed`. Rejection aborts before dispatch/save. | Existing Buy response stays. Construction/resource counters can grant another country resources; those child facts are G11 eligible. |
| Deal purchase: `CountryService._purchase_deal` | Staged strict bundle/caps, purchase count and `deal_purchase` facts, separate regular/exempt output facts. No building-construction fact. | Existing Deal response stays; eligible counter effects are captured without inventing construction events. |
| Trade final signature / explicit execute: [TradeService](../bot/application/trades.py), `_execute_in_state` | Live electorate/access/funds; exchange/caps, `completed_trade` facts, `completed_trades` receipt/sequence, removal and completion source share one commit. Empty peace emits no exchange facts but can dispatch completion counters. | Preserve trade audiences/status broadcasts. G11 captures child effects, even for zero-resource peace; no phantom exchange. Draft/signature/expiry/reject/withdraw is not completion. |
| Admin single/bulk/exempt/extra adjustments: [AdminResourceService](../bot/application/admin_resources.py), [Admin UI](../bot/telegram/admin_countries.py) | Source-aware `admin_resource` / `admin_extra_resource` facts after applicable caps; gameplay=False and some repairs call `mark_recovery_cutover` without gameplay facts. | Existing direct adjustment notices stay; downstream Triggers/WT are captured. Recovery changes never become inferred grants. |
| Global/country cap edits: [cap services](../bot/application/resource_caps.py) | Global policy and enforcement use an outer batch. Country enforcement is one commit. Balance repair marks recovery coverage without manufacturing rewards/facts. | No new cap-policy repair notice inferred from balance differences; capture only actual eligible gameplay facts if a future supported operation also emits them. |
| War start/end, World War toggle, campaign opening initialization | [DecisionWarService](../bot/application/decisions.py), `Database.start_war/end_war`, `WtRuleService.set_world_war`, `TriggerService.initialize_campaign`; stable war receipts/transition refs and explicit opening fact. Long-war penalties have their own facts in [wars](../bot/domain/wars.py). | No new generic war/World War/init announcement. Capture eligible descendant effects. Initialization is explicit; load/bootstrap never substitutes for it. |
| Ownership/registration/definition/settings edits, bootstrap, import/reset | [OwnershipService](../bot/application/ownership.py), Database compatibility APIs, [upload/delete](../bot/telegram/sysadmin_database.py), [runtime manager](../bot/runtime_database.py). | No balance-snapshot detection. Ownership changes govern authorization; replacement/cutover has a separate maintenance path, never ordinary gameplay capture. |

Facts are not a complete balance journal. Cap reconciliation assigns supported
haircuts to positive operations (latest first), can credit a configured floor to
the final operation, and leaves unattributable normalization without gameplay
facts. Admin and trade cap handling can also change unrelated balances without
corresponding resource facts. Preserve these established semantics; never fill
coverage gaps using a before/after whole-country diff. A truthful notification
reports the authoritative fact allocation, not a new explanation for every final
balance. See [event_facts](../bot/domain/event_facts.py), `reconcile_caps`, and
[G4 debt limitations](POSTGAME_G4A_DEBT_DESIGN.md).

## 3. One authoritative capture integration

Recommend a small Telegram-independent application projector, called by Database
**once per outer durable gameplay transaction**, immediately before local save,
after successful mutation, existing WT/Trigger dispatch, all applicable cap
reconciliation and validation. It modifies only the new notification extension.
It does not enforce additional caps or dispatch sources. Keep Telegram rendering,
transport and recipient delivery in a separate adapter/worker.

For a normal commit, retain the pre-mutation fact high-water mark; after the
existing pipeline completes, read the final new fact records, project intents,
validate the extension, and save the full aggregate once. For an outer batch,
retain its original mark, leave inner dispatch unchanged, defer projection until
outer successful exit, then project from the final state and save once. Do not
freeze early inner facts: a later inner operation may reconcile them. Any
projection/serialization/save error aborts the entire gameplay transaction and
restores the prior state/file, including all sequence allocation and intents.
There is no send before this save succeeds. Worker wakeups are hints after save;
a restart scan of durable pending state supplies reliability if a hint is lost.

Conceptual boundary (future API names, not existing methods):

```text
under Database RLock:
    original = outer transaction baseline
    candidate = run existing mutation / validation / WT / Trigger pipeline
    # all inner batch commits have finished; no more fact reconciliation
    if this is outer durable gameplay exit:
        intents = project(final new facts, authoritative ledgers, cutover, policy)
        append intents to candidate; validate notification invariants
        atomically save candidate       # gameplay + facts + intents together
        publish success
on any error: restore original; no send, no sequence advancement
```

The candidate may already be held in `_data` during a batch, but the RLock hides
it from snapshot readers. Projection exceptions at the outer exit must enter the
same rollback path as save failures. Capture reads `(outer_start, final_sequence]`,
intersected with the enabled family's cutover, rather than a global scan or a
current balance comparison. Validate contiguous new facts and that pre-existing
facts have not been rewritten by this transaction. Ordinary retry bookkeeping
must not consume historical facts. If a future transaction legitimately rewrites
older facts, its notification semantics need separate review rather than replay.

`defer_sync=True` outside a batch needs explicit handling in G10: retain an
original-state/fact-range pending transaction until the next actual flush, include
it in capture and rollback, and refuse worker claims while it is unflushed. An
ordinary intervening commit must flush the whole pending boundary. Do not treat
its return as durable success, silently drop it from capture, or remove the
compatibility parameter. A passive `_write` reached while this boundary is pending
must refuse the flush unless outer finalization has run; otherwise a settings
getter could persist gameplay without its intent. Replacement must resolve or
abort the unflushed boundary explicitly, never overwrite it accidentally. The simpler supported calling convention is a batch;
retain compatibility and test the exposed deferred path even though no current
production caller supplies it.

No capture on load, normalization, `_write`, `replace_data`, bootstrap, remote
restore or transport-only state transitions. Replacement follows section 8.
Provide an internal transport transaction with its own narrow validation/save/
rollback path: it can edit only transport state and operational audit, validates
the expected instance/record/token, and cannot call `Database.commit`'s gameplay
WT/Trigger pipeline. It rejects attempted changes to facts, resources, occurrences
or receipts. Do not let delivery code pass a general gameplay mutator.

The capture boundary observes **all** new resource facts. A small explicit policy
selects new notification families: G10 = WT consequences; G11 = direct
Trigger effects (including Decision-sourced direct executions) and non-Decision
Resolution effects, including verified Spirit links. Exclude Decision-sourced
terminal Resolution effects only when the exact source classification matches
`broadcast_control_decision_outcome`; do not suppress every Trigger descended
from a Decision. Existing parent Decision, purchase, Deal, trade, Admin-adjustment,
production, scheduled-effect and war notices are not generically duplicated.
Their eligible WT/Trigger descendants are included regardless of original ingress.
The current move adapter has no dedicated applied-scheduled-effect notification;
this is a coverage gap, not an existing message claimed as implemented here.
Direct scheduled-effect/production notices beyond these families require separate
product scope; the capture architecture does not silently enable them. Unknown
source kind = no inferred message plus operator-visible diagnostic, not a guess.

## 4. Versioned durable record contract

Propose one optional top-level `private_notifications` JSON object. Absence means
**disabled / no cutover**, not “start from event zero.” This is a future schema
addition confined to G10/G11; G9 changes no schema. Gameplay fact/receipt contracts and persisted payload semantics remain unchanged. Example IDs/names/users are synthetic.

```json
{
  "private_notifications": {
    "schema_version": 1,
    "instance_id": "db:9d6c3be4559a4cad8b40945511e96b19",
    "mode": "normal",
    "next_group_sequence": 2,
    "cutovers": {
      "wt": {
        "schema_version": 1,
        "epoch_id": "cut:2f472b63b02d48d8bad4171f11c40cb3",
        "established_at": 1792742400,
        "move": 6,
        "after_event_fact_sequence": 120,
        "actor_user_id": 9001
      }
    },
    "groups": {
      "notice:9d6c3be4559a4cad8b40945511e96b19:1": {
        "content": {
          "schema_version": 1,
          "id": "notice:9d6c3be4559a4cad8b40945511e96b19:1",
          "instance_id": "db:9d6c3be4559a4cad8b40945511e96b19",
          "mode": "normal",
          "cutover_epoch": "cut:2f472b63b02d48d8bad4171f11c40cb3",
          "family": "wt",
          "created_at": 1792742460,
          "move": 6,
          "country": "Example A",
          "source": {
            "kind": "wt_threshold",
            "id": "25",
            "occurrence_id": "wt_threshold:25",
            "revision": 1
          },
          "cause_id": "admin_global:9001:example-operation",
          "fact_ids": ["event:121"],
          "changes": [
            {"fact_id": "event:121", "resource": "money", "pool": "regular",
             "before": 30, "after": 0, "requested_delta": -100, "applied_delta": -30}
          ],
          "source_metadata": {
            "attribution": "wt",
            "threshold": 25,
            "firing": "automatic",
            "tension_at_firing": 26,
            "building_base_increment_at_firing": 0,
            "label": null,
            "spirit": null
          },
          "recipient_ids": [10101]
        },
        "transport": {
          "recipients": {
            "10101": {
              "status": "pending",
              "attempt_count": 0,
              "created_at": 1792742460,
              "updated_at": 1792742460,
              "last_attempt_at": null,
              "next_attempt_at": 1792742460,
              "retry_eligible": true,
              "lease": null,
              "confirmed_at": null,
              "message_ids": [],
              "last_error": null,
              "attempt_history": [],
              "operator_actions": []
            }
          }
        }
      }
    }
  }
}
```

This example is the persisted result of a committed loss, not a record made by
reading an old receipt. Per-family cutover for `sources` is added only on explicit
G11 activation, at that activation's current fact sequence. Its marker has the
same shape. Existing WT cutover is retained.

### 4.1 Ownership, uniqueness and validation

| Field / invariant | Owner and semantics |
| --- | --- |
| `schema_version` | Notification module owns version 1 at root/content/cutover. Unknown versions preserve their payload and disable sends; never coerce to empty state or recreate IDs. |
| `instance_id`, `mode` | Explicit maintenance activation allocates UUID4 for the database instance; mode must match its runtime storage identity. Stable across ordinary restart/switch/export. Replacement/copy rules are in section 8. A file path, runtime generation or move is not a persistent instance ID. |
| `cutovers` | Maintenance creates durable immutable per-family markers before eligible gameplay. Existing ledgers are not delivery acknowledgements. Actor is a currently authorized SysAdmin; timestamps are UTC Unix seconds, integer, nonnegative. |
| `next_group_sequence`, `content.id` | Capture allocates monotonically under the aggregate lock, includes instance UUID, never reuses a committed ID. Save rollback may reuse an uncommitted number because it was never sent. Sequence must exceed all stored group numbers. |
| Semantic uniqueness | Within instance/family/epoch, one group per `(move, affected country, source kind, exact execution occurrence, cause_id)`. A fact belongs to at most one content group per family. Compare actual tuple fields, not an ambiguous concatenated key or language-dependent label. Validate duplicate fact IDs/group identities as corruption. |
| `source` | Capture joins exact authoritative execution identity. Stable definition ID/revision and occurrence/use/Resolution identity are distinct; display number/name is never the key. Nullable revision/occurrence is allowed only where the existing source contract has no such evidence; never invent it. |
| `cause_id`, `move`, `country` | Copy fact values. Split groups if facts disagree. Country is the canonical current repository country key, not a display translation; rename/recreation needs explicit recovery fencing since the repository has no separate stable country UUID. |
| `fact_ids`, `changes` | Ordered, unique new fact IDs, with exact final payload copies. Integers exclude booleans; `after-before == applied_delta`; valid pool/resource/country; move positive. Omit zero-applied rows from player content; keep original facts intact. No group if no nonzero rows. |
| `source_metadata` | Capture copies only minimal verified attribution evidence, revision and safe label/threshold fields. No whole conditions, predicates, response details, foreign balances, hidden targets or raw exception strings. `null` means unavailable. Immutable even if a definition is edited/deleted. |
| `recipient_ids` | Capture freezes sorted unique positive Telegram user IDs for **registered current controllers** in the final candidate state using `player_controls_country`. Never use callback chat IDs, reverse roster alone, Admin status or SysAdmin fallback. Empty list retains an inspectable no-recipient group with no sends. |
| `transport.recipients` | Exactly the immutable recipient set, keyed by decimal user ID; private chat ID is derived from that ID, never user-configured. One record per country/group/user; a multi-country controller can receive separate country groups. |
| Status / attempts / lease | Delivery service alone owns mutable state, CAS token, count, UTC timestamps, bounded error code and append-only attempt/operator audit. `attempt_count` increments when claiming and persists before I/O; it counts reserved attempts, including crash-before-send. Never reset it on recovery. |
| `retry_eligible`, `next_attempt_at` | Validated redundant schedule fields: true with due timestamp only for pending/retry_wait; false and null for claimed/confirmed/revoked/permanent_failed/suspended/quarantined. Claimed recovery is governed by lease, not this flag. Invalid combinations cannot send. |

Content is immutable after the aggregate save. Transport cannot replace content
or add recipients. Validate internal IDs, family/cutover consistency, bounds and
field types on creation/load/import and every transport CAS. Preserve unknown
fields at every notification object level and other legacy root fields. Unsupported
or malformed notification extensions must be retained for inspection and disable
delivery, without repairing them into a new queue. Gameplay receipts/facts retain
their own existing validators; do not weaken those to accept a damaged outbox.

Malformed new capture aborts the transaction rather than losing an eligible intent.
A previously damaged extension blocks newly eligible gameplay until explicit
repair/disable is chosen; unrelated gameplay may proceed with capture disabled and
an explicit operator diagnostic, never silently pretending delivery succeeded.
The operator must approve any gap and a new prospective cutover; no later backfill.

### 4.2 Additional concrete records

A verified Spirit tick can carry the following **content source/metadata**, with
ordinary group fields, final change facts and recipient envelope as above:

```json
{
  "source": {"kind": "trigger_occurrence", "id": "spirit-income-trigger",
             "occurrence_id": "example-accepted-occurrence-id", "revision": 3},
  "cause_id": "example-accepted-occurrence-id",
  "source_metadata": {
    "attribution": "own_spirit",
    "label": {"en": "Example income", "uk": "Приклад доходу"},
    "spirit": {"id": "example-spirit", "revision": 2,
               "label": {"en": "Example Spirit", "uk": "Приклад духу"}},
    "timing": "recurring"
  }
}
```

Only use that Spirit relationship when the accepted occurrence's `source.kind`
and `related_id`, plus retained source evidence, establish it. Missing Spirit
revision/name evidence yields generic attribution, never a join by country/name.
An immutable internal Trigger label may be retained for audit, but player rendering
uses a safe generic label unless the visibility checks in section 6 allow it.

After a timeout, a recipient record has `status: retry_wait`,
`retry_eligible: true`, a future `next_attempt_at`, `lease: null`, and, for example:

```json
{
  "attempt_count": 1,
  "last_attempt_at": 1792742470,
  "last_error": {"code": "timeout", "ambiguous": true, "at": 1792742490},
  "attempt_history": [
    {"attempt": 1, "token": "attempt:unique-uuid", "started_at": 1792742470,
     "finished_at": 1792742490, "outcome": "ambiguous", "message_ids": []}
  ]
}
```

An active `lease` is `{token, worker_boot_id, claimed_generation, expires_at}`.
Successful acknowledgement stores `status: confirmed`, `confirmed_at`, all returned
`message_ids`, closes the attempt history, clears lease/schedule and sets
`retry_eligible: false`. Telegram message IDs identify evidence, not an idempotency
key. An acknowledgement-save failure leaves the durable claim unconfirmed.

## 5. Grouping and truthful attribution

Use [resource_changed payloads](../bot/domain/event_facts.py), not requested effect
text or a `MoveResult.before_resources` diff. Preserve rows in event sequence order
and source execution/cause boundaries. The effect engine uses operation-suffixed
source IDs; resolve them by enumerating exact expected IDs from the authoritative
occurrence/Decision use/Resolution bundle and matching the cause and kind. Do not
split opaque IDs on a colon or assume a definition ID is an execution ID. If a
match is unavailable, retain the fact's exact source ID and safe generic metadata;
splitting into smaller groups is preferable to false merging/attribution.

Within one group, show multiple same-resource operations in order, or show signed
positive subtotal and signed negative subtotal plus the net. Never hide opposing
changes in a net zero. Collapse to a before→after range only if adjacent rows in
the same resource **and pool** form a verified chain; otherwise show applied deltas
without claiming continuous balances. Combining groups into one message keeps
separate source/cause headings. Do not group across countries, moves, occurrences,
recipient sets, privacy classes or independently committed transactions.

| Required example | Final evidence and permitted report |
| --- | --- |
| WT floor | Money 30, requested −100, final fact 30→0, applied −30: report −30 at WT 25. Never say −100 was lost. Applied zero creates no resource notice. |
| Several thresholds in one move | WT 24→100 can fire 25/50/75/100 in ascending order. Each receipt/threshold remains its own group and exact cause. One recipient envelope may paginate them, but never turn them into one unnamed total loss. |
| Ratio/fixed caps | Requested divisions +20, regular iron/fixed headroom permits +5: use reconciled +5. A latest-positive haircut can make one source +0; exclude that row. A configured floor may credit the last operation; preserve the final fact's allocation and mark adjusted-by-limits where requested differs. Do not claim the source rule promised the floor credit. Unattributed repair gets no invented notice. |
| Multiple same-resource effects | One occurrence adds +10 then +7: preserve the two fact IDs; +17 summary is allowed only within that execution/pool and with the underlying rows retained. |
| Opposing changes | +50 then −20 in the same execution: show +50 and −20 (net +30). +20 and −20 must not disappear as “nothing happened.” Separate causes always retain separate headings. |
| Trigger chained from Trigger | Child occurrence has its own cause/identity, facts and group. Join its source reference to the parent fact only with exact retained evidence. Parent and child are not two reports of one grant, and their effects are not merged. |
| Verified Spirit link | `spirit_tick` / `spirit_changed` occurrence `related_id` identifies that Spirit; exact accepted evidence supplies the label if visible to this country. Report the occurrence's applied +50 as Spirit-linked. A production multiplier or a condition mentioning a Spirit alone proves no grant relationship. |
| Skipped/failed/dispatched Trigger | No successfully applied resource facts for that occurrence = no grant/loss notice. A dispatched Resolution is a responder prompt, not an applied reward. Earlier successful siblings in the same committed transaction remain eligible. |
| Purchase/trade counters | Preserve the paid purchase or trade status reply. Construction/trade completion can dispatch a counter reward to country B while A acts; notify B's eligible controllers from B's reward facts. Zero-resource peace can still cause a reward. Failed purchase/trade or a signature alone creates no reward notice. |

`regular` military facts mean the ordinary pool, `cap_exempt` the exempt pool,
`aggregate` total military strength. An aggregate operation already represents
regular-plus-exempt effect: do not add it again to pool rows or infer a regular/
exempt split from current balances. With mixed pools, render labelled individual
rows; calculate a combined total only if disjoint evidence proves no double count.
Regular and exempt changes sharing the resource name cannot be merged blindly.
Own before/after values may be shown; foreign balances may never be included.

WT text distinguishes one-time applied consequences from current ongoing building
base-price increments. The immutable receipt identifies the firing; at delivery,
read current WT/validated pricing rules and label the surcharge **current at
sending**, since it can change after the event. Do not describe WT 100 as World
War; `world_war` remains the independent Admin-managed flag. Never promise manual
narrative effects, political permissions or combat outcomes were applied by the bot.

## 6. Recipients, privacy and runtime fencing

### 6.1 Creation and send authorization

Capture uses final candidate registered ownership, not the actor or an old roster.
At each send, retry and page, re-read the active database and require the fixed
recipient to remain registered and control the affected canonical country through
`player_controls_country`. A removed/unregistered recipient becomes **revoked**,
not a transient network error. It is not automatically revived by later ownership
reassignment. Newly appointed controllers receive future groups only; pending
records are not retargeted or cloned to them. This conservative frozen-electorate
recommendation needs product approval before implementation (section 11).
No-controller groups remain inspectable; no fallback to Admin/SysAdmin, trade
signatories, the former actor or a newly supplied chat ID.

Recipient identity is the stable Telegram user ID, never username/name/chat data
from a callback. The country key must still exist. Deletion or rename/recreation
revokes affected pending deliveries before a replacement key can receive them.
Revalidate the registration/country edge even if the ID appears in a reverse roster.
Forwarded/stale callbacks grant no notification authority; new notices need no
callbacks. Existing [private ingress](../bot/telegram/chat_scope.py) remains.
The worker itself must enforce `chat_id == recipient user ID > 0`; it does not
inherit ingress protection from an update and must never target a group/channel.

Resolve current per-player language, active mode defaults/overrides and localized
resource labels at delivery through the existing translation/pagination helpers.
Immutable content preserves source meaning, not rendered language. Escape labels,
retain EN/UK key/placeholder parity, stay within 4096 characters, and preserve
200-character callback answers / 64-byte callback data for existing workflows.
Generic attribution is the default. Never render raw predicates, bound target
lists, counter remainder/threshold conditions, foreign before/after balances or
exception text. An own-Spirit label requires verified own-country source evidence
and current authorization to see it; a foreign/hidden/uncertain source becomes
“Gameplay effect” in the recipient's language. Own source evidence at capture is
an upper bound on later disclosure, not permission to expose it after revocation.

### 6.2 Send admission and switch barrier

**Current limitation:** [RuntimeDatabaseManager](../bot/runtime_database.py) has
one asyncio update lock. `serialized_database_update` retains it through awaited
handler notifications; `_publish` is synchronous and assumes that serialization.
There is no existing worker send permit, drain barrier or process-shared CAS.
Merely checking `generation` before/after `await send_message` leaves a switch
race. G10 must add the following bounded lifecycle integration.

Use one manager-owned notification coordinator, with one in-flight network send
by default, an admission gate and a registry of live attempt tasks. A send permit
binds `(Database object, instance_id, mode, runtime generation, recipient, country,
claim token)`. Acquire/validate it with a short runtime-lock section and a durable
transport CAS; no Telegram request holds that lock. Ordinary gameplay may continue
while a send is in progress.

A switch, replacement/reset/delete, shutdown, registration revocation or ownership/
country-identity mutation must close admission and drain admitted sends **before**
publishing the conflicting state. Current serialized control workflows therefore
need a deliberate two-stage wrapper: close admission under the lock, release it,
drain/cancel-and-await bounded send tasks, then reacquire, reauthorize and recheck
confirmation/generation/current ownership before mutation/publication. Serialize
competing control operations using a separate short control-operation guard.
Do not wait for worker completion while holding the update lock it needs to ack.
If drain cannot establish a terminated local send task, keep admission closed and
refuse/defer publication; elapsed time is not proof of cancellation.

Worker completion persists the result against the exact claimed instance/token
before releasing its send permit. The drain waits outside the update lock so this
ack can acquire it. Save failure still releases a terminated send task's permit;
its durable claim later retries ambiguously. Control-operation failure reopens
admission only for the still-active instance/generation.

Synchronous ownership/registration/country APIs and `replace_data` must also
participate: before persistence, detect an identity/authorization change and
require the coordinator's drained control token, or reject busy/stale direct
calls while a relevant send is admitted. No handler-by-handler notification
construction is needed. A direct caller cannot bypass the fence by using
`Database.commit`. This is proposed safety plumbing, not a current capability.
Acquire locks in order runtime coordinator → Database; never await under the
Database RLock. Never introduce a blocking wait in a synchronous mutator.

After publication, pending records of an inactive database stay dormant. Do not
scan the other loaded modes for sends, bind their language settings or write
Testing/Showcase transport state to Normal. Reactivating the same instance can
resume its pending work under a new generation and fresh authorization checks.
A runtime generation is ephemeral, so restart does not invalidate persisted
content: Normal alone starts active; fresh boot IDs fence old attempts.

A Telegram request admitted while authorized/active may already have reached the
server and can arrive after local drain/publication or revocation; the bot cannot
retract it or control network delivery time. The guarantee is no request initiated
for an inactive/revoked identity and no such request knowingly continuing locally
through publication, not prevention of delayed arrival at Telegram. On cancellation
or timeout, retain ambiguity and retry only when that instance is active and the
recipient is still authorized. Never claim that a generation check can unsend.

### 6.3 Duplicate workers and process ownership

Within one process all workers share the same Database object/RLock, manager gate
and live-task registry. A durable CAS from eligible to claimed allows exactly one
owner token per attempt. A second task cannot send with the same record/token.
Expiry does not steal a known-live send: cancel-and-await it first. Deadline/lease
renewal and the registry prevent intentional overlap with an expired live task.
A stale token cannot acknowledge or overwrite a newer claim.

Independent Database objects/processes have independent RLocks and stale snapshots;
JSON provides no cross-process CAS. G10 must enforce a single writable bot process
per database set, with an exclusive local lifetime lock acquired before load/restore
and before Telegram activity. A second local process fails closed. No parallel
deployments sharing a Telegram bot/remote snapshot are supported; a filesystem
lock does not coordinate separate hosts. Multi-host delivery requires a separate
shared-lock/storage design and authorization. This is a deployment constraint,
not a guarantee secretly supplied by `commit` or remote mirroring.

## 7. At-least-once state machine and worker algorithm

States belong to each immutable recipient/group. Initial committed `pending`
means intent exists durably. A claimed send can be in progress without an
additional mandatory “sending” save: crash-before-send and crash-after-send are
both deliberately recoverable unconfirmed claims.

```mermaid
stateDiagram-v2
    [*] --> pending: gameplay and intent saved
    pending --> claimed: due + authorized + durable CAS lease
    retry_wait --> claimed: due + authorized + durable CAS lease
    claimed --> confirmed: Telegram success + durable ack
    claimed --> retry_wait: temporary error / timeout / expired abandoned lease
    claimed --> permanent_failed: blocked / invalid private destination
    pending --> revoked: ownership or registration revoked
    retry_wait --> revoked: ownership or registration revoked
    claimed --> revoked: pre-send revalidation fails
    pending --> suspended: operator hold / invalid rendering
    retry_wait --> suspended: operator hold / invalid rendering
    permanent_failed --> retry_wait: audited operator recovery
    suspended --> retry_wait: audited operator recovery
    confirmed --> [*]
    revoked --> [*]
```

Inactive mode/gate closure is an eligibility hold, not a failure or a consumed
attempt. `quarantined` is an additional no-send state for invalid/unsupported data;
it is repaired only by version-aware operator maintenance. It has no automated
transition. A claimed task invalidated before any request can return to pending
with its claim audit marked `not_sent`; it still retains its reserved attempt count.

| Situation / transition | Durable result | Permitted delivery |
| --- | --- | --- |
| Gameplay+intent save succeeds | pending, due now | Worker may claim only after outer save. |
| Claim/save fails | Original pending/retry_wait; no durable token | No send. Retry claim later. |
| Claim succeeds | claimed, attempt+1, lease/token/boot/generation and audit saved | One local task may attempt; revalidate gate/auth before every request. |
| Process crashes before send | claimed persists | After restart/abandonment recovery, retry; first actual send may be later. |
| Telegram returns success and ack saves | confirmed, IDs/time, no schedule/lease | No automatic resend, including restart/operator “retry all.” |
| Telegram accepted, then process/ack save fails | Unconfirmed claimed, or retry_wait after recovery | Automatic retry may duplicate. Never replay gameplay to regenerate content. |
| Timeout, connection reset or ambiguous 5xx | retry_wait with ambiguity/error/time and cleared lease | Automatically retry after backoff; possible duplicates. |
| Known temporary API/network failure | retry_wait with classified bounded error | Automatically retry; no content/effect change. |
| Rate limit | retry_wait until server retry-after plus bounded jitter | No sleep under a lock or live claim; honor cooldown and shared limiter. |
| Duplicate worker / stale ack | CAS fails; latest state unchanged | Losing task cannot send; stale acknowledgement cannot confirm another attempt. |
| Lease abandoned / restart | Close abandoned audit as unknown; retry_wait | Retry after lease expiry and proof no local task survives; foreign boot's task is dead under exclusive process ownership. |
| Missing/deleted country, unregistered/removed owner | revoked, schedule cleared, reason retained | No send or automatic revival; not a transport retry. |
| User blocks bot / proven invalid private destination | permanent_failed, evidence code, schedule cleared | No endless retry; operator may recover after access is restored and authority rechecked. |
| Malformed HTML/content, unknown API error | suspended after classification, diagnostic retained | Fix renderer/operator recovery; no silent drop or broad “blocked user” classification. |
| Global bot credential/transport configuration failure | Suspend worker admission, retain records | Resolve deployment configuration; do not mark every user permanently unreachable. |
| Operator suspend / resume | Append actor/time/reason/expected-state action | Resume pending undelivered record only; possible duplicate explained for ambiguous attempts. |

### 7.1 Concrete retry defaults

These initial settings were subsequently approved by Q11 for G10b2:

- One sender, due scan every 2 seconds plus post-commit wakeup, at most 50 due
  candidates per scan. Recheck eligibility before claiming each; do not lease a
  batch waiting on rate limits. This limits task/memory growth and JSON rewrite
  bursts while keeping gameplay latency independent of Telegram I/O.
- Temporary/ambiguous backoff after failed attempt `n`:
  `min(3600, 5 * 2**min(n-1, 10))` seconds, with random 0–20% positive jitter,
  capped at 3600 seconds total. Persist `next_attempt_at`; use a monotonic local
  wait only as an optimization. Bounded delay avoids hot retries and still retries
  during long outages. No attempt-count exhaustion for temporary/ambiguous errors:
  continue automatically indefinitely at capped delay. A finite discard/exhaustion
  policy would conflict with the approved eventual-delivery priority.
- Rate-limit errors use `max(backoff, retry_after)` plus 0–1 second jitter; the
  server's retry-after overrides the one-hour backoff cap. Do not clamp it shorter.
  Keep the existing PTB limiter, add a conservative one message/second per private
  recipient. Do the initial pacing wait before claiming; for later pages, wait
  outside the runtime lock, retain/renew the live group lease, and recheck
  recipient/instance/admission before each page. Cancel the group on drain even
  during pacing. Explicit server rate limiting always releases the claim for
  durable scheduling. Do not rely on undocumented API quotas.
- Per-request end-to-end deadline 30 seconds, lease 120 seconds, renewal at 30
  seconds if needed while the owning group task is live, including between pages.
  Initial rate-limiter waits happen before claim; explicit rate-limit responses
  release it. A bounded request deadline leaves time for
  persistence/drain before expiry; expiry alone never authorizes stealing a live
  task. Slow local saves require monitoring and reconsidering these margins.
- After 10 failures or an oldest pending age over 24 hours, expose an operational
  incident (deduplicated/throttled local diagnostic); retain automatic temporary
  retries. No new SysAdmin chat alert or callback is authorized by G9. No automatic
  pruning/TTL of pending, failed, revoked, quarantined or confirmed dedupe records.
  Whole-snapshot growth/retention needs measurements and later approval.

Unknown outcomes do not become permanent failures merely because the attempt
count is high. Operator suspension is explicit and visible; pending records remain
exportable/inspectable with age, attempt count, next retry and safe error reason.
An operator retry requires current SysAdmin authority, active instance, expected
record/status/token and renewed recipient authorization. It never resets content,
recipients, attempts or gameplay receipts. Confirmed records cannot be automatically
or casually manually retried; deliberate resend would be a separately authorized
new communication action. Revoked recipients cannot be retargeted through recovery.

### 7.2 Pages, crash recovery and pseudocode

Keep acknowledgement at the **whole recipient/group** level. On each attempt,
resolve current localization and paginate that group's content with part numbers
and a visible short stable notice reference. Ack only if all pages succeed.
If page 2 fails, a retry may repeat page 1; Option B permits this and avoids
incorrect page offsets if language/overrides changed. Record returned message IDs
for the attempt as evidence, not as proof that a timed-out page was not delivered.
Never re-send a confirmed group while retrying a different group in a combined
screen; simplest implementation sends one group at a time. No hidden inner
transient retry loop: one transport call per page per claimed attempt; an error
returns to the durable scheduler. PTB implicit retry behavior must be verified
and bounded during implementation.

```text
tick(active manager):
    if admission closed, instance unsupported, or mode inactive: return
    inspect due pending/retry_wait; observe recipient cooldown before claim
    under short runtime lock + transport transaction:
        recheck active object/instance/mode/generation and current ownership
        revoke if unauthorized; otherwise CAS eligible -> claimed with fresh lease
        register one live task/send permit; if save failed, do not send
    outside runtime lock:
        for each freshly localized page:
            revalidate permit/token and live recipient authorization
            send with bounded transport deadline
        classify all-pages success, temporary, ambiguous or permanent outcome
    under short runtime lock + transport-only CAS on the same instance/token:
        durably confirm or schedule retry / suspend / revoke
    finally unregister terminated task; release permit

restart:
    select Normal, exclusive process ownership, no generation reuse
    validate extension; preserve confirmed/revoked/failed/suspended records
    recover dead-boot claims at lease expiry; schedule ambiguous retry
    scan durable eligible records only; never scan gameplay history to backfill
```

Claim registration/save is one serialized critical section; a save failure removes
the unstarted registry entry. Cancellation uses the same outcome/finally path;
uncertain acknowledgement is never recorded as confirmed. Wall-clock jumps affect
persistent schedules/leases: use monotonic deadlines for live tasks, rescan at
boot, reject impossible timestamps and expose clock anomalies. Do not rewrite
historical content to “repair” clocks. Operational time synchronization is required.

## 8. Cutover, import, backup, remote recovery and rollback

Cutover is an explicit maintenance operation in a separately authorized G10/G11
activation, never a side effect of load/bootstrap. While delivery admission is
closed, validate the target mode/storage, current authority and version; allocate
instance identity if absent, write the family marker at the current fact sequence,
and save durably without gameplay dispatch. Only after success can new committed
facts greater than that marker create intents. Activation failure leaves capture
and worker disabled. A separate maintenance write before the first gameplay
transaction avoids ambiguously including or excluding that transaction's facts.
No new user-facing activation command is implied; its exact authorized control
surface must be agreed before implementation. Capture remains disabled until then.

| Operation | Required notification behavior |
| --- | --- |
| Load legacy DB / bootstrap / legacy import | No extension means disabled, no delivery queue. Normalize existing gameplay as today; do not project old receipts/facts. Explicit later cutover excludes all current facts, even unfired-looking historic state. |
| Ordinary restart with supported extension | Same instance/mode, content/cutovers preserved; recover unconfirmed attempts only. Confirmed groups stay confirmed. Normal alone starts active. |
| Export / backup | Include complete extension/content/transport as part of the same private snapshot; no redaction masquerading as a restorable backup. Protect it like existing private gameplay/player data. Export causes no sends or acknowledgements. |
| Ordinary uploaded replacement (`event_mode=recovery`) | Drain worker first. Validate extension but do not activate its pending sends. Keep imported extension as an inert archive in a notification-owned recovery archive, create a fresh instance with capture disabled and zero active groups in the same replacement, then invalidate generation. Preserve old content/status for inspection. Explicit prospective activation is required; do not automatically send imported pending or historical facts. |
| Copy to another mode / another campaign | Same replacement rule; new instance and mode binding, archived old delivery data, no inherited active electorate. Never rewrite old content to pretend it belonged to the target mode. |
| Exact same-instance disaster recovery | Separately authorized restore can preserve a supported matching-mode instance and delivery records after stopping other writers/senders. Resume pending, recover interrupted claims; confirmed remain confirmed in that snapshot. A stale backup can lack a later ack and cause duplicates. Do not reconstruct absent intents from gameplay receipts. |
| Normal startup R2 restore | Current `JsonStore.restore` may install a valid remote snapshot before load, even when local data exists; remote mirroring is asynchronous/latest-snapshot, not an ack ledger. A supported same-mode instance restores its own delivery records under exclusive single-writer ownership. If the snapshot is older, its pending claims can retry and duplicate; intents absent from it are lost with that snapshot. Version/identity/mode mismatch disables delivery pending operator recovery. No history synthesis. |
| Invalid remote snapshot / local fallback | Preserve current validated-local fallback/fail-startup policy. Notification validation must not let a malformed record create sends; unsupported notification versions remain inert. No special production R2 reads for design/testing. |
| Sandbox reset / general Delete | Existing full pre-reset backup remains mandatory. Drain first; new state has no active historical delivery records, new instance on later activation, no borrowed Normal marker. Normal deletion likewise requires its existing backup authorization. This design authorizes no deletion. |
| Mode switch | Drain before publication; retain each database's extension independently. Paused pending records resume only on reactivation of that exact instance, with renewed claims/auth and its own i18n. |
| Source definition edit/deletion | Preserve pending immutable content; fresh ownership/visibility can reduce attribution. Never recalculate amounts or reexecute a stored occurrence. |

The proposed inert import archive preserves unknown notification data and original
identities under `private_notification_archives` entries `{archive_id, archived_at,
reason, original_extension}`. Archives are maintenance-owned, excluded from capture
and worker scans, and survive export/reload. Do not delete unrelated unknown root
fields. Recovery/reset choices do not change accepted gameplay receipts, source
IDs, occurrences, fact coverage or the existing Trigger recovery cutovers.
`replace_data(event_mode="preserve")` is not sufficient proof of exact recovery:
normal app replacements still require the explicit notification import policy.

Local atomic replacement is authoritative. Remote upload lag never rolls back a
local gameplay/intent/ack commit; worker success does not wait for R2. Each
subsequent full snapshot includes current notification state, so latest-only
coalescing remains compatible. Testing/Showcase keep `remote_mirror=None` and
separate files/keys/backups; no new remote notification queue is proposed.
Remote disaster recovery cannot guarantee delivery of records lost with a newer
local snapshot. Strengthening that recovery-point guarantee would require separate
storage/operational approval, not an exactly-once claim.

Upgrade sequence: backup/export, stop competing bot processes, install a version
that preserves the extension and enforces worker/capture fencing, validate in
isolated fake storage, then separately authorize prospective family activation.
Rollback: close/drain worker before reverting; retain a complete private export of
notification extensions and unknown fields. Old code at the inspected HEAD
preserves unknown top-level data but cannot capture new intents or recover sends;
rollback therefore leaves a notification-coverage gap. On re-upgrade do not infer
missing events: review the gap, preserve old pending/confirmed records, establish
a new prospective epoch for future capture. No automatic destructive downgrade,
schema stripping or delivery backfill. Schema/retention revisions need their own
compatibility proof.

## 9. Existing notification compatibility

| Current path | Verified behavior to preserve | New behavior allowed by G10/G11 |
| --- | --- | --- |
| [admin_moves.perform_next_move](../bot/telegram/admin_moves.py) | All-player Decision summary and war status, existing order/wording, deferred options; sends follow `MoveService.progress`. `send_html_pages` has bounded transient retry for some existing broadcasts. | Separate affected-controller WT and eligible source deltas. Do not copy public Decision outcomes into private notices or move existing broadcasts into this queue. |
| [decision_notifications.notify_decision_failures](../bot/telegram/decision_notifications.py) | G5 best effort private diagnostics to current registered controllers, page-by-page ownership/generation checks; public historical local silence/foreign failure wording preserved. No durable G5 receipts. | No failure converted to successful effect; no retries/backfill of G5 notices through this design. |
| [resolution_notifications.notify_resolution](../bot/telegram/resolution_notifications.py) | Private actionable pending prompts to current eligible actors, including existing SysAdmin fallback; rechecks stage/availability/actor. | No prompt for already scheduled/dispatched work added by G10/G11. Private resource notices use controller-only authority, independently of responder fallback. |
| [resolutions.broadcast_control_decision_outcome](../bot/telegram/resolutions.py) | Public terminal direct Decision and Decision-sourced Trigger Resolution outcome, selected response path and applied receipt formatting. Non-Decision Trigger requests are not broadcast through this function. | G11 fills non-Decision Resolution resource gaps. Direct Decision and Decision-sourced terminal outcomes are excluded; separate eligible child effects remain separately attributable. |
| [trade workflow](../bot/telegram/trades.py) | Offers/signature prompts, stored message edits, terminal/expiry notices; Standard broadcasts queued for Next Move, Silent/Peace recipients and war-end messages follow their existing paths. | No new broadcast/status duplicate; only eligible completion/counter descendants. Existing broadcast bookkeeping is not private delivery acknowledgement. |
| [Admin resource adjustment](../bot/telegram/admin_countries.py), country purchase views | Direct adjustment before→after private messages and existing purchase/Deal callback/screen feedback occur after service commits. | Preserve recipients/visibility exactly; report eligible separate WT/Trigger effects that those replies do not cover. |

Current [send_html_pages](../bot/telegram/common.py) retries are presentation
behavior, not durable notification delivery. Do not change their recipients,
message content, retry behavior or startup behavior incidentally. The new worker
must use the durable scheduler rather than layering unbounded retries over these
helpers. No existing gameplay notification is replayed at startup by G10/G11.

## 10. Implementation test and failure-injection matrix

Future implementation only: temporary paths, explicit `remote_mirror=None`, fake
Telegram transport/clock/random source and fake mirrors for restore tests. Never
load developer/live databases or credentials. Inject process death by discarding
the worker and reloading persisted bytes; inject persistence failure both before
replacement and on acknowledgement. Inspect gameplay state, file bytes, facts,
receipts, transport state and fake accepted messages separately. A successful
message assertion alone cannot prove atomic gameplay/capture.

| Case / fault injection | Expected durable state | Permitted transport / required assertion |
| --- | --- | --- |
| Successful WT/manual/Admin/global/move commits | Effects/facts/receipts and all eligible groups saved together | Sends begin only after outer save; affected foreign countries included. |
| Capture validation, serialization or gameplay save fails | Original file/state, no new groups/sequence/receipts | Zero send; retry gameplay only through its ordinary authorized operation. |
| Nested batch success/failure, later fact reconciliation, deferred flush | One projection/save on outer success; rollback all on failure; unflushed states unclaimable | No early send, no stale payload copy, exposed `defer_sync` cannot lose intents. |
| Skipped/failed Trigger, invalid Resolution prerequisite, rejected purchase/trade, no-effect decline | No groups for unapplied changes; pending request/status remains per current contract | No numeric success message. Explicit applied decline effects are distinct. |
| Multiple sources/thresholds/countries per transaction | Unique groups with ordered final fact rows and immutable source/cause boundaries | Correct affected controllers; no same-move source conflation. |
| Fixed/ratio caps, zero floor, floor credit, opposing effects, military pools | Group payload equals final authoritative fact; unsupported repairs remain unnotified | Applied −30 rather than requested −100; no aggregate/exempt double count. |
| Immediate/delayed/recurring/child Trigger, Spirit tick and modifier-only change | Actual executed occurrence groups only; exact Spirit evidence or generic label | Scheduling/skips/grants/production multipliers remain distinct. |
| Building/Deal/trade/white-peace counters, cross-country targets | Parent history/counters/effects once; child groups from actual child facts | Parent UI/status unchanged; child recipient B rather than actor A. |
| Claim-save failure / crash before request | Pending unchanged on failure, or claimed abandoned on crash | No send without durable claim; dead claim eventually retries. |
| Telegram accepted, kill before ack / ack-save error | Unconfirmed claim; recovered retry_wait after lease | Duplicate is allowed/expected; gameplay/facts/occurrences byte-equivalent across delivery retries. |
| Timeout before or after fake acceptance; connection reset/5xx | retry_wait, ambiguity retained, attempt audit/count/time | Automatic retry in both cases; no false confirmed status. |
| Rate-limit response / slow limiter / long retry-after | Due timestamp honors server delay, no lease while waiting | No lock held/network hot loop; recheck active DB/auth after cooldown. |
| Two worker tasks claim simultaneously; stale token ack | Only one durable token; stale CAS leaves newer state untouched | One knowingly active local attempt; confirmed never automatically retried. |
| Live send exceeds lease; cancel race; dead process lease recovery | Live registry blocks steal; terminated task or dead boot makes claim recoverable | No known concurrent send; crash ambiguity still permits duplicate later. |
| Second process/Database object writer | Exclusive writer guard fails before restore/send | No unsupported cross-process CAS assumption; no remote multi-writer rollout. |
| Confirmed reload / temporary retry restart / permanent failure | Respective confirmed / retry_wait / permanent_failed preserved | No confirmed resend; temporary resumes; blocked waits for audited operator recovery. |
| Remove/reassign/unregister before claim, between retries, between pages, during request | Revoke/due hold or drain authorization mutation before it commits | No next-page send to former owner; permitted already-accepted delayed arrival documented. New owner gets future groups only. |
| No registered controllers, reserved/unregistered player, deleted/recreated country | Empty-recipient group or revoked recipients; no implicit fallback | Never notify Admin or former roster by default; country-key reuse fenced. |
| Hidden foreign predicates/targets, malicious labels, edited/deleted source | Minimal immutable source metadata, generic rendering where necessary | No foreign balance/truth/target leakage; HTML escaped; callback forgery grants nothing. |
| EN/UK, changed language/override between retries, >4096 content | Same content; per-attempt whole-group state/audit, confirmed only after all pages | Valid localized pages, same stable reference; page-prefix duplication allowed after failure. |
| All six mode switches, in-flight send, queued permit, import/reset/delete | Gate drains before publication; inactive pending unchanged; new generation/instance rejects old claims | No initiated send from inactive mode; runtime lock demonstrably acquirable while fake network is blocked. |
| Shutdown/startup Normal plus inactive sandbox pending | Pending preserved, interrupted claims recover; only Normal scanned | No cross-mode sends/paths/mirror calls; startup never executes effects. |
| Legacy load/import with many historical receipts/facts | No cutover/no active groups until explicit maintenance activation | Zero messages/effects; only later committed facts eligible. |
| Enable G11 after G10 gameplay | New sources-family cutover at current sequence | No G10-era source backfill; WT confirmed/pending records preserved. |
| Export/import copy, exact restore, stale R2 ack, malformed/unknown extension | Archive/new disabled instance for imports; exact restore preserves states; malformed/unknown no-send evidence retained | Import sends nothing; authorized stale exact restore may duplicate; no invented missing events. |
| Operator inspect/suspend/resume, unauthorized/stale recovery | Audited expected-state transition only; attempts retained | No automatic revival of revoked recipients or replay of confirmed groups. |
| Clock jumps, repeated outages, growing backlog | No TTL/discard; explicit anomaly/incident, bounded retry schedule | Continued eligible retries without gameplay repeats; resource/latency limits measured. |
| Downgrade/re-upgrade | Extension retained, explicit gap/cutover, no synthetic records | No replay, no false claim that downtime effects were notified. |

Existing inspected coverage provides starting points, not G9 test execution:
[WT tests](../tests/test_wt_rules.py) cover clamping, concurrent crossing and several
writers; [source tests](../tests/test_trigger_sources.py) and
[counter tests](../tests/test_trigger_counters.py) cover chains, cap reconciliation,
cutovers and save rollback; [persistence tests](../tests/test_persistence_boundary.py)
cover local failure/batches; [delivery tests](../tests/test_action_delivery.py) cover
current paging/retries; [mode tests](../tests/test_showcase_mode.py) cover switches,
imports and existing awaited-notification serialization. Extend these boundaries
with meaningful new failure assertions in G10/G11. Run focused tests during those
implementations, then the appropriate Core/full hermetic gates in [TESTING](TESTING.md).

## 11. Small implementation sequence and review decisions

1. **G10, separately authorized:** resolve the review decisions below; implement
   notification extension/validation, explicit WT cutover, outer transaction
   projector and transport-only CAS persistence. Prove rollback/batch/deferred/
   import compatibility before connecting Telegram. Do not change fact/receipt
   contracts or cap/WT mechanics.
2. In that G10 scope, implement the single sender, retry/lease recovery, private
   localization and manager admission/drain/ownership/process fences. Wire startup/
   shutdown and all replacement controls. Enable only prospective WT notices,
   verify the matrix and existing notification parity, stop for independent review.
   A partial worker without mode/authorization fencing is not releasable.
3. **G11, separately authorized after G10 review:** add a new prospective sources
   cutover and exact occurrence/Resolution/Spirit attribution projections. Reuse
   delivery unchanged; extend source/privacy/counter tests and preserve Decision/
   prompt/trade behavior. Stop for review. G11b world overview is separate work.

Remaining decisions/risks requiring review or authorization before implementation:

- **Recipient timing:** recommend the frozen creation-time registered controller
  electorate, intersected with current authorization on every send, permanent
  revocation, no delivery to later appointees. Product wording could instead intend
  pending notices to transfer; that would need an explicit privacy/retargeting
  policy. G9 does not assume that additional authorization.
- **Operational defaults/control:** approve the numeric backoff/lease/deadline/
  scan/rate defaults, indefinite temporary retries, inspection/recovery interface
  and explicit activation surface. These are recommendations, not an alternative
  to approved automatic ambiguous retry. New commands/chat alerts require scope.
- **Runtime scope:** the current synchronous `_publish` and serialized handlers
  cannot supply the outside-lock fence unchanged. G10 must include the two-stage
  drain protocol and synchronous identity-mutation guard, with no lock inversion.
  Approve single-writer lifetime locking/deployment constraints; multi-host is
  unsupported and needs another design if required.
- **Recovery/import:** approve archive-and-disable for ordinary uploads, explicit
  exact-restore selection and the acknowledgement recovery-point limitation of
  asynchronous R2. Stale valid snapshots may duplicate; lost snapshots cannot be
  repaired from gameplay receipts. No production migration/inspection authorized.
- **Fact attribution:** existing cap/floor allocation and missing repair facts
  limit explanations. Report final fact truth; do not silently “fix” mechanics or
  invent Spirit relationships. Source visibility lacks a general public/private
  metadata flag, so default generic attribution is required.
- **Growth and throughput:** whole-JSON capture/claim/ack writes and retained
  attempts/groups can grow storage/latency. Measure synthetic worst cases in G10;
  no silent retention expiry. Any archival/pruning or broader storage change needs
  separate compatibility/dedupe and authorization review.

## 12. G9 validation and scope evidence

Reviewed actual interfaces listed above, including bypass persistence paths,
Trigger/effect reconciliation, recipient predicates and the runtime publication
race. This is design validation by source inspection, not an implemented-worker
correctness claim. The design intentionally identifies required future interfaces
rather than describing them as already present.

Documentation acceptance performed with `.venv/bin/python scripts/check_documentation.py`:
**PASS**, 28 Markdown files, 328 internal links/anchors and 156 source references,
including this staged new document. `git diff --check` and
`git diff --cached --check`: **PASS**. Staged inventory: exactly the three G9
documentation files. Policy search found no remaining approved at-most-once
recommendation in the postgame documents. G9 changes only this design and minimal plan/backlog
policy/status links. Existing uncommitted country-rulebook/manual edits are outside
G9 and are excluded from its commit. No application code, database schema, tests,
locales, fixtures, configuration or production data are changed by G9. No new
implementation tests or full suite are run. The final delivery reports the actual
check outputs and pushed documentation commit. Stop after G9 independent review;
At that G9 gate, G10/G11 remained unimplemented; current G10a status is linked above.
