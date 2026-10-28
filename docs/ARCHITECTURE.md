# Current architecture

The bot is a JSON-backed game-state aggregate with pure domain logic,
transactional application services and Telegram adapters. There is one game
mutation/persistence path and one Trigger/Resolution engine.

## Layers and composition

| Boundary | Responsibility / entrypoints |
| --- | --- |
| `bot/domain` | Economy, resources, caps, effects, predicates, ownership, Deals/trades, histories, Spirits, wars, WT and Trigger/Resolution state semantics; no Telegram or file/network I/O |
| `bot/application` | Use-case services: authorization/current-state checks, atomic bundles, move progression, source dispatch and deferred responses |
| `bot/telegram` | Registration, player/Admin/SysAdmin menus, text/callback parsing, drafts, Help, rendering and delivery |
| `bot/main.py` | Load configuration, compose Database/RuntimeConfig/i18n/runtime manager, register commands and routers, startup/shutdown, polling/webhook selection |
| `bot/database.py` | RLock-protected aggregate snapshots, commits/batches, compatibility APIs and initialization |
| `bot/database_schema.py` | Load/import normalization, ownership migration, validation/defaulting and coverage cutovers |
| `bot/persistence.py`, `bot/storage/r2.py` | Atomic local JSON and optional latest-snapshot background remote mirror |

A handler resolves the current active DB, then calls a service. A service
validates live state and commits domain changes, authoritative facts and receipts
together. Notifications follow the committed result; a delivery failure must not
reexecute gameplay. Snapshots isolate callers; save failure rolls back memory and
preserves the previous local file. Local serialization is synchronous; remote
network work is outside gameplay handlers. Do not remove rollback/history copies
or move commits to workers without an ordering/concurrency design.

G10a adds [durable WT capture](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) at the
outer local persistence boundary, after existing WT/Trigger/cap finalization.
`bot/application/private_notifications.py` projects final source-owned facts;
`bot/domain/private_notifications.py` validates immutable content separately from
validated transport state. The aggregate retains a baseline across batches
and deferred writes, and explicit compatibility flushes finalize that same boundary.
Raw `_write` refuses unfinalized gameplay; it never projects notifications.
`NotificationMaintenanceService` alone establishes an explicit prospective family
cutover under current SysAdmin/target/expected-state checks; load never activates
capture. [G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) adds the pure
`bot/domain/notification_delivery.py` finite state reducer and internal
`NotificationDeliveryService`: exact identity/state/attempt/token CAS under the
aggregate RLock, detached candidate validation/save before publication, no gameplay
pipeline. Active commits (including mutators), batches and deferred gameplay reject
transport writes. [G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) supplies the
manager-owned worker, private Telegram adapter, lifetime local process ownership,
live-task permits and two-stage runtime drain. Whole-snapshot delivery operations
run off the event loop; their actual thread termination precedes lock release.
The worker never activates capture, dispatches gameplay or scans inactive modes.

[G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) captures ordinary production at that
same outer boundary. [G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) adds its formatter
to the existing adapter and admits WT/production into one chronological due queue.
The delivery-family allowlist is distinct from capture support; runtime send permits
require each group's own explicit family cutover. CAS, current authority checks,
Q11 defaults, process ownership and lifecycle/drain mechanics remain shared.
[G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) projects final applied Trigger facts
through that same atomic boundary, with exact accepted occurrence provenance and
conservative Spirit attribution. [G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md)
projects non-Decision terminal Resolution facts under an independent prospective
cutover, verifies exact accepted paths and shares the existing public Decision
classification to avoid duplicates.
[G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md) adds a generic EN/UK Resolution
formatter and admits the family through the shared allowlist used by the worker,
CAS and runtime permits. Chronological scheduling, acknowledgement, retry/recovery
and per-page current ownership checks remain shared across all four families.
[G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) admits
`trigger` into the shared worker and renders EN/UK actual effects. Frozen Spirit
names require valid retained evidence and current own-source visibility, rechecked
before every page. Each family retains its independent explicit cutover.

Telegram operation is exclusively private-chat-only. `build_application` registers
the blocking `require_private_user_chat` update handler in group `-1`, before all
interactive handlers in group `0`. The originating message (or callback message)
must have Telegram's private chat type and a chat ID matching the non-bot acting
user. Group/supergroup/channel origins, inline callbacks and missing identity/chat
context stop dispatch silently before workflow routing or runtime session refresh.
Callback data and stored drafts never establish chat identity. Scheduled jobs,
internal services and bot-to-user notifications do not pass through this ingress
guard. Keep every interactive handler after the guard.

## R10 correction boundaries

The F1–F5 and K1/K2 corrections preserve these implemented boundaries:

| Boundary | Implementation | Regression evidence |
| --- | --- | --- |
| Sandbox roles never change shared deployment authority | `bot/telegram/sysadmin_roles.py` | `tests/test_sandbox_role_isolation.py` |
| Admin selectors cannot reuse an old token for another identity | `bot/telegram/admin_common.py`, `bot/telegram/admin_decisions.py` | `tests/test_admin_selector_identity.py` |
| Interactive ingress requires the acting user's private chat | `bot/telegram/chat_scope.py`, `bot/main.py` | `tests/test_private_chat_boundary.py` |
| Cap ratios and computed limits are safe; policy and balance enforcement commit together | `bot/domain/economy.py`, `bot/application/resource_caps.py` | `tests/test_resource_cap_safety.py` |
| Restart restores pending trade deadlines without replaying transfers | `bot/main.py`, `bot/telegram/trades.py` | `tests/test_trade_startup.py` |
| K1: Delete aborts unless its complete backup is prepared and delivered | `bot/telegram/sysadmin_database.py` | `tests/test_database_delete_backup.py` |
| K2: R2 candidates validate before atomic local replacement | `bot/persistence.py`, `bot/database.py` | `tests/test_r2_recovery.py` |

Selector tokens use process-wide issuance, with only current namespace mappings
retained. Resetting a selector/panel cannot make an old token name a new object.
Decision edit/remove choices retain the stable ID and revision, rather than using
the display number alone. Runtime guards reject pre-startup/old-mode callbacks;
mutation-time authority and definition checks remain required.

## Runtime databases and initialization

`RuntimeDatabaseManager` owns Normal, lazily loaded Testing/Showcase and the active DB.
Registered updates and trade timers serialize with switches, including awaited
notifications. Private worker requests run outside that lock. Potential identity/
replacement controls close worker admission, release the lock, cancel-and-await sends,
then reacquire it for existing authorization/token/generation checks. Synchronous
identity mutations reject live sends; finalization atomically revokes lost historical
electorates, including remove/re-add within a batch. Services are built per request.
Publishing a DB also updates
`RuntimeConfig.database`, refreshes i18n, clears derived caches/sessions and
increments a generation. Old callbacks and generation-bound timers fail safely;
active pending trades are rescheduled. Every restart selects Normal. The shared
polling/webhook `post_init` hook restores its persisted pending trade timers using
their original deadlines, with overdue trades queued for immediate processing.
Scheduling only reads state; the generation-guarded timeout service removes each
expired trade once and updates its saved notifications.
Trade timeout jobs allow late execution so updater startup delays cannot discard
an overdue expiry through the scheduler's default misfire grace period.

Normal uses `data/database.json`, optionally restored/mirrored by R2. Testing is
persistent local-only storage beside it, with an independent baseline and reset
backups. First activation and confirmed SysAdmin reset load its validated committed
`data/seeds/testing.json`, retain runtime SysAdmin access and replace only Testing.
Existing Testing state is never reinitialized; configured players/roles/passwords
do not enter a fresh Testing snapshot.
Showcase loads its own validated fictional seed and has its own baseline/backups.
Both sandbox modes have no R2 discovery/worker and cannot overwrite the Normal
remote object; storage aliases are rejected. Active exports/imports name/use the
selected database. Successful replacement invalidates sessions and timers.
Details and compatibility policy are in [DATABASE](DATABASE.md).

`campaign_bootstrap.py` validates and atomically installs a complete definition
bundle plus dataset receipt only into genuinely fresh state. Matching receipts
prevent reimport after Admin edits/deletions; mismatches and existing campaigns
are left intact. Legacy optional seeds retain their separate behavior. Bootstrap
and reload emit no gameplay sources; opening move 1 is an explicit authorized
Trigger initialization operation.

## Ownership and resource accounting

A player's canonical `countries` list may contain multiple countries. The country
`players` reverse index is maintained consistently. Country-sensitive player
flows resolve an explicit country and recheck current ownership at mutation time.
One controller can respond to a branch/Country Approval; trades require their
separate controller signatures. A shared controller's sign action covers both
controlled sides atomically.

Base/extra resources are distinct from `cap_exempt.divisions/ships`. Total
military strength is derived as regular + exempt, never a third persisted balance.
Only regular units charge iron/oil caps and can be traded. Global min/max/ratio
caps and unconditional country fixed overrides use shared calculations. Disabled
resources are excluded from relevant UI/production. Infrastructure never becomes
negative. Mandatory infrastructure losses clamp at zero; explicit strict costs,
Deals and trades must be fully affordable or fail atomically.

### Read-only effective limits (G7)

`bot/domain/economy.py::assess_resource_limits` returns immutable `ResourceLimit`
and `RatioLimit` values from current country state, global caps and effective
modifiers. It shares `_cap_entries` and `_calculate_resource_limit` with
`enforce_caps`; it does not call enforcement or mutate saved resource maps. Only
private map copies project preceding bounds for later ratio bases. No persistence,
normalization, event facts, rewards or exemption changes occur while viewing.

Each country `min`/`max` replaces only its matching global fixed bound; an absent,
null or empty bound inherits. Global `per_resource` ratios survive fixed overrides.
Fixed bounds use `int(float(value))`; balances use `resource_value` before the
same float/int conversion. Every ratio must be finite. Its base is converted to
float, multiplied by the ratio, checked for overflow, floored at zero, multiplied
by the effective division/ship cap multiplier when applicable, checked again and
truncated with `int`. The tightest ratio and fixed maximum combine. Enforcement
applies minimum, then maximum, then the infrastructure zero floor. Assessment
retains configured bounds separately from the resulting effective floor/ceiling;
headroom is `max(0, ceiling - saved_regular_balance)`, or absent if unbounded.
Errors and rounding retain enforcement semantics, including legacy negative ratios.

With country overrides present, fixed-only entries run before ratio entries;
otherwise saved insertion order remains authoritative. Thus a later ratio may use
a base already limited by an earlier entry. The display shows both saved and
projected base values when they differ, without changing the saved balance.
Disabled resources still have saved limits; their status is labeled. Military
ceilings count only regular units; exempt and total strength are shown separately.

`show_country_view` supplies caps from the same active snapshot as the owned
country and effective modifiers. `describe_country` opts into the cap section only
when passed `global_caps`; existing HTML pagination and private ownership/session
checks apply. Resource labels/emojis and all new text use EN/UK and stored overrides.
No callback routes or Admin capabilities change. Limits describe current accounting
constraints; G8's separate purchase assessment uses the projected post-payment
state rather than treating current headroom as permission to buy.

### Read-only building purchase assessment (G8)

`bot/domain/building_purchase.py::assess_building_purchase` returns an immutable
`BuildingPurchaseAssessment` for one unit by default. It contains resource,
status (the safe explanation category), valid unit price, money/current building
balance, base/WT components and, when the cap gate is reached, the selected
purchase ceiling/headroom. Disabled and invalid-price gates short-circuit without
claiming a price; insufficient funds short-circuit before cap evaluation.

The helper calls the existing `purchase_cost`, preserving validated nonnegative
pricing, explicit zero, positive underflow protection, ceil/minimum-one rounding
and overflow rejection. `building_base_increment` supplies current WT additions
before multiplication; `resolve_purchase_modifier` preserves country, Spirit and
Conditional factors. No threshold receipt is needed for continuing WT pricing.
Effective cap modifiers retain their original pre-purchase evaluation timing.

For an affordable purchase it deep-copies only the country, deducts the full
price and adds the requested output. Both `assess_resource_limits` and
`enforce_caps` select only that output. The new optional `resources` selection on
limit assessment skips unrelated caps, exactly as selected enforcement does;
G7's default whole-country projection is unchanged. The purchase must survive
unchanged. A money-derived ceiling therefore uses post-payment money, without
reconciling unrelated saved balances. No saved data is normalized, repaired,
written, rewarded or given facts/receipts by assessment.

`CountryService._purchase_building` retains player ownership checks first and
runs this helper inside the existing atomic commit. Quantity/country, disabled,
price, funds and output-cap rejection order and the normal `success` result stay
unchanged. Rejection aborts before persistence, source dispatch or facts;
success retains the existing resource and construction facts/counter processing.
Authorization, prices, WT, modifiers, funds and caps are evaluated again from
committed state on every callback, including old buttons.

The private `show_country_view` uses one owned active snapshot and one assessment
set for escaped EN/UK presentation and Buy buttons, appending the section before
existing HTML pagination. Forbidden options are plain text; no informational
callback or new workflow is added. Disabled and invalid-price callback failures
have distinct localized reasons and refresh the screen, as do funds/cap failures.
Ownership/session/mode rejection still prevents private redraw. This is an
informational one-building assessment, with no reservation, foreign predicate
values, new manual-rule adjudication or change to Deals. See
[G8 verification](TESTING.md#building-purchase-availability-g8).

Static country modifiers, active Spirit modifiers and enabled conditional
modifiers compose into effective multipliers for production, caps and construction
costs. Effective values are not written over base modifiers. WT's live base-price
increment is applied before configured multipliers with the shared rounding.

## Conditions, effects and Decisions

Simple numeric/global/foreign-resource/war predicates coexist with structured
all/any/not trees, Decision history, completed trades, Spirit state and war age.
Resource-adjustment arithmetic has a separate parser; it is not arbitrary
arithmetic in Decision conditions. G14 bulk previews run the existing two-pass
Admin resource calculation on a detached snapshot, without facts or persistence.
Confirmation checks database identity, a conservative full-snapshot comparison,
effective caps and live Admin authority inside `Database.commit`, then uses the
same calculation and checks it against the reviewed country balances. Telegram
also binds the session token to the actor, inputs and runtime generation. Single
adjustments capture their direct before/after balances and limit assessment within
the mutation, before downstream Trigger rewards. The service preserves gameplay
facts versus explicit recovery cutovers; preview is neither gameplay nor recovery.
No preview or new receipt is persisted, and the existing runtime switch lock and
session invalidation continue to fence Normal/Testing/Showcase.

The shared effect engine handles ordinary add/set, foreign or runtime-bound
country/resource references, exempt add/set, global deltas, Spirit activation and
`can_trade`. Legacy deltas precede typed effects; typed operations run in list
order. Exact military totals preserve exemptions where possible; exact zero
clears both pools. Costs, sibling rewards and facts publish only when the entire
bundle succeeds. Negative infrastructure additions with absent/true
`clamp_at_zero` are losses; false declares a strict cost. Configured negative
non-infrastructure additions can opt into a mandatory zero clamp.

Payment balances are ordinary Decision/option conditions, with no separate payment
field. Checking a balance never spends it; configured effects own deductions
and their timing. Deferred and nonfinancial strict payment effects use `clamp_at_zero: false`;
immediate Decision money payments with false apply in full, including into debt.
Mandatory penalties may use `true`, and existing unflagged loss defaults remain
compatible.

Player-branch and Resolution options accept optional conditions in the existing
grammar. A response checks the chosen option inside the transaction. Terminal
success rechecks all previously selected options before applying their held
bundle; failure checks only its own option. These checks never deduct resources.
Legacy options without conditions preserve their accepted snapshots and behavior.
This supports stage-specific payments without moving effects or requiring an
accept-only contribution before its country can respond or decline.

A country normally selects one Control Decision per move. Lifetime uses and
immutable use records are separate from display numbers and pending selections.
Selection treats foreign predicates as unknown using three-valued AND/OR/NOT
logic, and checks only local resource affordability. Player previews show defined
conditions/effects without foreign balances or their current truth/affordability.
At Next Move, after current Admin/expected-move checks and infrastructure repair,
all selected Decisions' ordinary prerequisites use one complete S0 snapshot before
any use/effect. Enabled state, current identity/revision, uses and whole predicate
trees are frozen at that boundary. Same-phase effects cannot revoke or create
ordinary eligibility. Settlement then uses evolving balances in existing order.
An explicit `EffectExecutionPolicy` permits only immediate Decision money additions
to create/deepen debt or repay it partially. Selection/status and immediate branch
preview use the same policy; explicit money prerequisites still apply. The policy
is never persisted or placed in reusable evaluation context, and no source ID
confers it. Nonfinancial failures retain atomic non-consumption without sibling
benefits. Deferred effects, Triggers, schedules, construction, trades and Deals
keep their existing strict checks. Existing WT/true-clamp/mandatory-loss floors
and configured money minima can still raise debt; cap reconciliation retains its
existing attribution limitations. Admin debt management remains manual through
existing tools. See the [G4b contract](POSTGAME_G4A_DEBT_DESIGN.md) for limitations
and the permanent transition matrix.
An inclusive positive literal balance prerequisite can instead belong to a
foreign country's accept-only contribution: its actual country/resource must
match the country-approval scope and the complete negative accept amount (per
stage or across that country's stages). Explicit clamped losses, same-pool
immediate operations, assignments and decline deductions do not establish this
match. Matching reads identities, not balances. Only conjunction leaves are
separated; OR/NOT expressions retain their original eligibility gate.
`MoveService.progress` checks the expected move and atomically resolves selections,
production, schedules, long-war penalties, Trigger dispatch and final caps.
All countries' immediate Control Decision effects resolve before any country's
production. Ordinary conditions use S0; settlement precedes production, whose
signed income offsets remaining debt normally.
Production uses the resulting infrastructure and one effective-modifier snapshot
computed after all Decisions. Scheduled effects, deferred responses and later
Trigger effects do not receive an extra production pass. Regression coverage is
in `tests/test_move_decision_production.py` and `tests/test_frozen_decision_debt.py`.
Skipped/failed paths retain their defined history/consumption behavior.

G5 keeps private consumption diagnostics in `MoveResult.decision_failures`,
separate from historical public `failed_decisions`. The compact enum/identity
contract contains no conditions, balances or exception details. S0 failures,
strict nonfinancial settlement failures and configuration/scheduling failures
are recorded at the actual rejection point. Invalid negative assignments use a
typed effect error distinct from payment shortfalls; Boolean projection callers
retain their existing behavior. Number-based selections still use the current
definition after edits/replacement; missing selected definitions get a safe
unavailable identity, without inventing an immutable selection snapshot.

Selection callbacks explain visible local rejection without reading foreign
truth values. After durable move progression, `decision_notifications` privately
notifies current registered controllers using canonical ownership, per-player
language/overrides and escaped paginated HTML. It rechecks ownership and active DB
generation before each page; routed updates retain runtime switch serialization.
One delivery operation deduplicates by country, move and controller. Telegram
failure neither rolls back gameplay nor prevents other recipients or pending
Resolution notices. Public move summaries retain their exact prior scope and
copy. Successful consumption with a pending or retryable deferred Resolution is
not an immediate failure. No persistent delivery state, retry or replay exists;
transport/crash exactly-once delivery remains outside G5.

## Resolutions and human responses

`resolutions` persists accepted source snapshots, source use/occurrence, available
move, ordered stages, current/stage revisions, target proposals/bindings,
responses and terminal outcomes. Decision branches/approvals become available in
N+1 after consumption in N. Trigger requests specify their own availability;
opening Spirit choices do not acquire an extra Decision delay.

Current ownership authorizes country choices/approvals. One SysAdmin is fallback
only when that country has zero controllers. **Admin Approval** is answered by
one SysAdmin; there is no separate Commander bot role. Expected identity,
revision, stage and proposal checks serialize competing answers. Success effects
are held until terminal success; decline applies only the explicit failure bundle
or nothing. It never restores the source Decision. Failed effects preserve the
pending request. Runtime target slots validate cardinality/self-target rules and
bind stable countries/resources before final confirmation.

Before any terminal nonempty effect bundle (success or explicit failure), the
same transaction rechecks ordinary foreign-dependent prerequisites from the immutable
source snapshot against current state. Legacy conditions and whole mixed
AND/OR/NOT trees use the existing evaluators with the accepted country/resource
bindings, source move/occurrence and current move. Separate local-only conditions
are not rechecked. Trigger requests use only explicit occurrence conditions;
their source event, scheduling eligibility and associated Decision are not replayed.
An unmet or unresolved applicable prerequisite aborts before effects, facts,
receipts, dispatch or persistence. The service returns `prerequisites_unavailable`;
EN/UK feedback is generic and emits no terminal notifications. The request keeps
its revision, stage, proposal, bindings and earlier responses for retry without
another Decision use. No-effect declines remain available.

Matched foreign contributions are checked against live state when their country
accepts, including intermediate acceptance, and again when final success releases
all held effects. Decline discards held accept effects and does not check those
contribution balances. Remaining local leaves of a previously mixed AND tree
retain their R2 terminal revalidation; separate local-only conditions retain
their original consumption-only gate. Execution copies of matched unflagged
deductions use the existing strict flag, so even several deductions cannot
partially pay while granting full benefits. Explicit flags and immutable stored
snapshots remain unchanged. Insufficiency aborts the same retryable transaction.
Trigger occurrence prerequisites retain their original R2 behavior.

Admin deletion requires a session-bound confirmation of the exact definition;
identity/revision/content and current authority are checked inside the commit.
Move confirmation displays N → N+1 and informational persisted pending-work counts;
transaction-time authority and expected-move checks allow at most one advancement.
Opening-source initialization has its own confirmation and retains the service's
move-1/once-only checks. Cancel commits nothing.

Deferred Decision move announcements show the description and option labels only.
This also covers Decision-sourced Trigger Resolutions, using occurrence snapshots.
Their public options require `decision_used` source kind and an exact match to the
consumed-use receipt's country, stable Decision ID, revision, use ID and source move.
`MoveResult.applied_decision_uses` carries that receipt internally; it adds no persisted
schema. Other same-country Trigger Resolutions remain separate workflows.
Immediate effects still run at consumption. Private responders retain their effect
previews. Only terminal resolution broadcasts show the chosen response path and
applied receipts, with capped resource receipts aligned to reconciled event facts.
Trigger/Occurrence and Resolution details reuse `paginate_html` within one
navigable message; page callbacks recheck authorization and definition evidence
or Resolution revision. Back keeps the existing destination.

Country-origin Resolution screens use `bot/telegram/resolution_context.py` to
bind existing callback actions to short opaque session tokens. They retain the
originating `player_country_context` token, inbox page and detail page, including
Help/target selectors and post-response rendering. Country context supplies
actor/message/chat and live registration/ownership checks; G12 additionally checks
the stored database identity/generation without changing other country workflows. The shared detail paginator transforms markup only after adding its page
buttons. Resolution mutations keep their existing service authorization and CAS;
tokens never enter persisted requests, proposals or IDs. A later responding
country cannot replace the original country return destination. Global/SysAdmin
callbacks and private notification entry points remain independent.

## Spirits, Triggers and recurring definitions

National Spirits have stable IDs, revisions, full text, active state and supported
modifiers. Inactive is different from deleted; reference checks/retired IDs protect
history. State transitions and timer anchors are durable.

One dispatcher handles delayed Decision-use sources and modern opening-move,
Spirit tick/transition, World War/war/WT sources and resource/construction/trade
counters. Definitions create immutable occurrences with source revisions,
conditions and actions: direct effects or reusable Resolutions. Once-only sources
remain consumed even when skipped/failed. Accepted pending requests survive source
edits/deactivation; inactive sources stop future ticks, not older responses.
Cycle/dependency limits bound in-transaction source cascades.

Counters persist progress/cursors and cutovers. Positive resource gain can watch
requested or applied deltas, selected cause kinds and regular/aggregate/exempt
pools; resource remainders reset per move. Construction counts only actual building
purchases; Deals/grants/assignments/bootstrap do not count. Committed trades,
including zero-resource peace agreements, count once; drafts/signatures/broadcasts
and human political treaties outside the trade workflow do not.

`bot/telegram/trigger_source_editor.py` adds a session-only source form to the
existing Trigger editor. It uses `normalize_source`, current selector membership
and the unchanged `TriggerService.save` reference/revision/transaction boundary.
Country/Spirit/resource/WT identities remain stored values in token payloads;
optional fields remain absent unless explicitly selected. Parent identity/content,
saved record/revision, active input and Database identity guard the form. Mode
publication clears sessions. Back retains the form; Cancel discards it. Apply
changes only the parent draft; advanced JSON keeps its existing continuation.

The preview reads a snapshot, reuses source eligibility and existing counter
explanations, and never dispatches evidence. It shows current timing/active state,
coverage, progress, prospective sequences and retained occurrence/once identities.
Changing a counter source uses the service's existing fresh-progress cutover;
unchanged sources retain cursors and remainders. History and accepted occurrences/
requests are never edited. No schema, gameplay or runtime switching change is
introduced; [G17 validation](TESTING.md#guided-trigger-source-and-counter-editor-g17)
covers the routed forms and immutable-history boundary.

Scheduled Effects use inclusive start/end and intervals anchored at start;
country one/selected/all targets or global numeric effects. Conditional Modifiers
multiply one of eight supported capabilities while current conditions pass;
they have no independent schedule. Both have authorized Telegram authoring,
revision/draft checks and their own persisted collections. Do not attach both a
schedule and Trigger to execute one campaign mechanic twice.

## Wars, tension and World War

War records have stable occurrence IDs, start/end moves and preserved timestamps.
Repeated active starts do not reset age; restart after peace creates a new
occurrence. Start counts as active move 1. From active move 4, qualifying countries
lose 7 happiness once per move; overlapping wars do not stack that country penalty.
The literal `Non-player country` can be an opponent without a playable record.

WT is numeric `global_variables.tension`. Increasing it applies all newly met
unfired thresholds in ascending order in the same transaction. Persisted receipts
prevent replay after drops/re-crossings; mandatory losses clamp. Construction
inflation and political permissions follow current WT, not historical receipts.
Top-level `world_war` is an independent Admin-managed 0/1 flag. Effects cannot set
it, and WT 100 does not imply World War. Combat/political adjudication stays human.

## Localization and evidence

`I18nManager` combines EN/UK locale files, per-player language, active runtime
settings and overrides; `international.json` supplies shared values. Fresh 1910
configuration enables Ukrainian, while existing database preferences survive.
Presentation/keyboard and routed tests enforce placeholders and Telegram limits.

Structured rotating audit logs describe gameplay/operator actions and delivery;
All events explicitly identify Normal, Testing or Showcase mode. Persisted `event_facts` record
stable cause/source identities, move, resource pool and requested/applied deltas.
Decision-use history, committed trades, WT receipts and war metadata are typed
sources, not inferred snapshot diffs. Load/recovery uses explicit coverage/cutover
policy and never fabricates historical gameplay. Diagnostics suppress only their
synthetic audit events and use isolated local storage. See [TESTING](TESTING.md).

## Zero-resource peace through trades (G6a)

`domain.trades.valid_trade_offers` shares the exact-type/explicit-mapping/positive
quantity contract across draft Send, creation and active validation. Only explicit
`peace` permits both mappings empty. Legacy resource-only domain callers still
default to Silent. `utils.trade_from_record` requires explicit object offers for
Peace and rejects non-object offers for every type. Identity-only legacy non-Peace reads
retain their defaults and cannot complete as empty trades. The committed-ledger validator
accepts empty peace only with valid committed provenance/move/time/sequence;
legacy standard-only migration remains conservative.

The final signature still enters `TradeService._execute_in_state` inside one
`Database.commit`: electorate/live authority/access validation, optional exchange,
war ending, ledger sequence, completion source and removal of the pending trade.
With no exchange resources, transfer and exchange cap enforcement are skipped;
no resource facts are emitted. Completion dispatch still runs configured Triggers
with their existing validation, cap and rollback boundaries. Paid trades retain
their regular/exempt accounting and cap behavior. No active war is required;
`end_war` is a no-op when none exists. The original signing, retraction, unsent
draft cancellation, expiry, notification and restart paths are shared.

G6b implements Q6 Option B in `TradeService.terminate_peace_offer`: one live
receiving/proposing controller can respectively Reject/Withdraw a pending Peace
offer. Checks for pending identity, Peace type, original deadline, both countries
and current canonical registered ownership run inside `Database.commit`. Historical
signatures and `can_trade` do not grant or block terminal authority. The operation
removes the offer and stores a separate `terminated_peace_offers` receipt atomically;
it never calls the exchange/war/completion engine. The shared lock serializes it
against final signing and expiry. Direct Peace execution also checks the deadline.
The normalizer and transaction boundary reject terminal-ID overlap with pending or
completed records; ID allocation skips terminal receipts.

Existing private notifications and keyboard rendering expose side-specific actions;
new controllers can list/open Peace without joining its original electorate. A
controller owning both parties gets both explicit buttons. On success, stored offer
messages show the localized terminal outcome and lose all actions. Oversized terminal
notices retain the outcome before a bounded plain-text summary; callback answers
are bounded too. Delivery remains best effort, with no durable retries or startup
replay. Runtime generation checks, private ingress and the shared mode-switch lock
are unchanged. Standard/Silent have no terminal actions. See
[validation](TESTING.md#terminal-peace-offers-g6b).


## Guided condition authoring

`bot/telegram/condition_editor.py` extends the shared Admin condition text prompt
with a session-only workspace. The legacy outer list remains a conjunction;
`all`, `any` and `not` nodes retain their exact order and structure. Guided forms
edit the existing predicate schema, including fixed and bound references, without
reading resource values or evaluating predicates. `normalize_conditions` remains
the authoritative validator, including global-only contexts and depth/node limits.
Transient empty groups never reach the parent draft until valid.

Current render tokens, parent object/content, committed definition revision and
active Database identity guard callbacks and text submissions. Runtime publication
still clears all sessions. Apply calls the original Decision/branch/Trigger/option/
Campaign Effect/Modifier field handler; final saves keep their existing CAS,
permissions and transactions. No gameplay or persisted format is introduced.
Large condition prompts and continuations use bounded read-only pages; the guided
inspector exposes complete authored JSON without substituting evaluated values.

`bot/telegram/effect_editor.py` uses the same session-only authoring pattern for
ordered typed operations. No operation is converted to a legacy delta, sorted or
coalesced. Form validation retains the distinction between absent, false and true
`clamp_at_zero`, with existing scope and delayed-binding restrictions. Apply calls
the original typed-field continuation; final saves remain unchanged. Pending
operation forms survive Back/Help and list reorder with their index adjusted;
Apply requires keeping or explicitly discarding the form. `option_editor.py`
adds tokenized reorder/condition-omission and independent branch label/effect
entry controls against the current parent draft and saved definition. Neither
workspace holds or edits accepted gameplay records. All reference lists display
identities, without reading foreign balances or Spirit state into presentation.
