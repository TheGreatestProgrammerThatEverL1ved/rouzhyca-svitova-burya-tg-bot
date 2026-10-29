# Current bot capabilities

This map describes behavior implemented on `post-2026-1910-refinement`, including
postgame UX phases through G19 and the historical R10 corrections. It does not
establish independent review, inclusion in `main`, deployment or activation.
See [current status and release boundaries](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries),
[UX-01–UX-13 status](UX_BACKLOG.md) and [remaining generic gaps](POSTGAME_BACKLOG.md).
Production readiness and hands-on Telegram alpha require separate verification.
G20 changes documentation only and stops for independent review; later goals
require separate authorization.
The configured 1910 campaign
has 18 countries/factions, 202 Decisions, 38 Spirits, 17 Triggers and 10 Deals.

| Implemented block | Behavior available in this branch |
| --- | --- |
| Registration and ownership | Register with optional password; assign/add/replace/remove multiple countries per player; select the relevant country; multiple controllers per country; Admin Add/Remove Player supports the paginated list and manual Telegram ID entry, with unassignment preserving registration |
| Admin / SysAdmin | Grouped Admin and SysAdmin menus, selected-country management with controller rosters and reviewed Add/Replace ownership previews; privileged role/settings/announcements/logs and database recovery; private-chat-only interaction and live authorization checks; stale selectors retain definition identity |
| Runtime modes | SysAdmin-confirmed Normal/Testing/Showcase switches, sandbox role edits isolated from deployment authority, separate persistent local sandboxes, independent pristine reset/backups, session/timer invalidation, EN/UK mode/Help and active-DB export/recovery |
| Showcase | Six fictional wizarding factions; pristine versioned seed with working Decisions/branches/approvals/targets, Spirits, Triggers/counters, schedules/modifiers, Deals/caps/exemptions, trade access and war/WT examples; ordinary registration/assignment |
| Economy | View/adjust resources and extras, disable resources, purchase buildings, confirm move N → N+1 with informational pending-work counts and expected-move safety; base/effective multipliers; fixed country and global fixed/ratio caps with finite-ratio validation and atomic policy/balance edits; separate untradable cap-exempt military pools; private My Country effective limits, bound origins and current regular headroom; current one-building prices, availability reasons and eligible Buy buttons |
| Trades and access | Standard/silent/peace offers, including zero-resource peace; current ownership and all required controller signatures, retraction, unsent draft add/edit/remove through the existing resource picker and cancellation, terminal Peace rejection/withdrawal, expiry and committed history; pending expiry restored at restart from original deadlines; Admin `can_trade` blocks both sending and signing; explanatory blocked-state UI |
| Deals | Fixed positive input/output bundles, quantity scaling and per-move limits (0 unlimited); regular and cap-exempt military outputs; guided independent Admin field edits and reviewed Save with advanced text fallback; atomic affordability/cap checks; read-only scaled quantity samples and remaining bundle allowance; EN/UK quantity Cancel bound to the pending player/country, prompt and database session, with a return to the country menu |
| Control Decisions | Current-country selection/replacement, one normal slot per move, finite/unlimited lifetime uses, full descriptions/history; localized selection rejection reasons and private post-move failures for current registered controllers, preserving public summaries and foreign privacy; optional-field atomic Edit overview with explicit Save/discard; deletion confirmation bound to stable ID/revision and the exact reviewed definition |
| Conditions and effects | Simple comparisons/foreign war/resource checks and structured AND/OR/NOT, history, Spirit, trade-count and war-duration predicates; ordinary/global/foreign deltas, exact assignments, exemptions, Spirit/flag effects |
| Branches and approvals | Persistent next-move choices, Country Approval by one current controller, Admin Approval by one SysAdmin; zero-controller fallback; explicit decline bundles, atomic terminal effects with foreign source-prerequisite revalidation and reload-safe pending retries |
| Runtime targets | One/multiple country targets and own-resource selections; Admin-editable persistent EN/UK role labels with stable binding IDs, friendly fallbacks, minimum/maximum/distinct/self examples, read-only bound-effect previews and explicit optional-target skips; saved proposals and final confirmation |
| National Spirits | Create/edit/activate/deactivate, explicit saved activation and unsaved draft field labels; immediate activation retains draft fields until Save; supported modifiers and player descriptions; stable IDs/revisions/reference-safe deletion; timed behavior through Triggers |
| Triggers | One engine for Decision delays, opening moves, Spirit ticks/transitions, war/World War/WT events; direct effects or Resolutions; occurrences/facts/progress diagnostics and confirmed once-only campaign initialization; complete navigable Trigger/Occurrence details |
| Counter sources | Requested/applied positive resource gains with source/pool filters and per-move accumulation; cumulative actual construction and committed-trade counts; threshold repeats/once and durable cutovers |
| Scheduled Effects | Inclusive start/end/every schedule, country one/selected/all or global scope, conditions and effects; create/edit/toggle/delete and inline input examples |
| Conditional Modifiers | Live condition-based multiplication of eight production/cap/cost capabilities; separate from editable base modifiers; create/edit/toggle/delete |
| Wars | Admin start/end, stable occurrence identity and move age, peace integration; player Country view shows only active opponents, with a session-bound paginated My Wars history showing move-based details, while Admin war views retain timestamps; automatic flat country happiness penalty from active move 4, without overlapping-war stacking |
| WT / World War | Numeric tension, once-only threshold receipts and current-WT construction inflation; separately editable Admin 0/1 World War flag and manual political-rule guidance; read-only EN/UK World Overview directly from the main menu without country selection, with paginated configured consequences, firing history, live price surcharge and links to existing My Wars |
| Campaign bootstrap | Validated complete fresh-state installation with atomic dataset receipt, existing-campaign refusal and no resurrection of deleted/edited definitions |
| Diagnostics | Deterministic whole-system CLI and confirmed isolated SysAdmin Test Performance worker, same core/digest, timings/counts and remote activity checks |
| Campaign presentation | Semantic effects grouped by flagged/localized recipient and localized resources/globals; deferred consumed Decisions publish description and option labels without effects; terminal Decision resolutions (including Decision-sourced Triggers) publish only the chosen path and actual applied receipts to every player; ordinary Decisions retain public semantic effects; private responder detail retains effects and has safe HTML page navigation; Decisions/Spirits mark optional EN/UK manual instructions with 🟡; private country and Admin modifier views explain base × Conditional × Spirit products and safe exclusions |
| EN/UK | Player, Admin, SysAdmin and Help localization, individual language choice and persisted defaults/overrides; Admin literal default/override templates, placeholder guidance and clearly synthetic examples with safe validation; callback/placeholder/size contracts |

The Admin National Spirit editor (G13) shows current saved activation and revision
separately from the editor revision. Name, description, manual action and modifiers
are draft fields; each differing field is marked unsaved. Save writes them together.
For a new Spirit, Save creates it active. **Activate now / Deactivate now** commits
only activation immediately, using saved modifiers; it preserves every draft field
and updates the draft's revision after success. A stale editor displays current
saved activation without adopting its revision, and writes still require reopening.
Back/Cancel within input, description, modifiers and Help retains the draft. Back
to the list does not save it; opening a Spirit or New Spirit replaces it. Leaving
the Admin panel or switching modes clears the draft. Navigation never undoes an
immediate activation. EN/UK Help explains these boundaries. Service transactions,
effects and calculations are unchanged; [validation](TESTING.md#national-spirit-saved-and-draft-state-g13)
uses isolated JSON and fake Telegram only.

World Overview (`bot/telegram/world_overview.py`, G11b) is available to registered
players, including those without assigned countries. Current definitions and
receipt revisions are labelled separately: a receipt proves when a threshold fired,
not a country’s historical applied loss. Upcoming and reached-but-unfired effects
are previews. The ongoing construction base surcharge uses the same current-WT
helper as purchases, before modifiers, independently of receipts. World War is
shown from its separate Admin-managed flag. The overview reads only public global
data; political/combat adjudication remains with humans. My Wars opens the existing
private history directly for one controlled country or uses the existing paginated
country selector for several; Back returns to World Overview. With no assignment,
the existing assignment message/main menu remains available. Session controls bind
the user, message, chat and active database; runtime mode/import generation changes
invalidate them. There are no new writes, notifications or activation controls.
Unchanged Refresh/repeated page edits are harmless when Telegram reports
“Message is not modified”; other edit failures still propagate.
[Acceptance checks](TESTING.md#player-world-overview-g11b) use hermetic fake transports.

G10a implements [durable WT notification capture](POSTGAME_G10A_NOTIFICATION_CAPTURE.md)
as an internal persistence foundation. After separate explicit SysAdmin maintenance
activation, final new WT facts produce immutable affected-country content and
frozen registered-controller envelopes, initially pending, atomically with gameplay.
Legacy state remains disabled; ordinary imports archive delivery state and require
fresh prospective activation. [G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md)
provides durable delivery-state CAS. [G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md)
implements one runtime-managed private WT sender with EN/UK pagination, automatic
at-least-once retries/restart recovery, single-process local ownership and runtime
mode/controller fences on the feature branch. There is no new Telegram action or
automatic activation. This implementation does not establish a live production delivery cutover or deployment.
G11-Pa ordinary production capture is implemented; see the
[G11-Pa contract](POSTGAME_G11PA_PRODUCTION_CAPTURE.md).
[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) adds EN/UK production delivery through
the same sender/CAS/runtime fences, with actual cap-adjusted amounts.
[G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) adds durable Trigger/verified Spirit
effect capture under an independent prospective cutover.
[G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) adds private EN/UK delivery through the
same worker, using generic wording unless frozen Spirit evidence and current
own-source visibility permit its name.
[G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md) adds non-Decision terminal
Resolution capture under an independent prospective cutover.
[G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md) adds generic EN/UK messages with
actual applied deltas/pools/cap adjustments through the existing shared worker,
CAS and runtime permits. No source names, choices or hidden conditions are inferred.
G11b was separately implemented; these notification families still require explicit
prospective maintenance cutover in each intended database.

G14 adds contextual EN/UK Help for Admin adjustment integers, bulk arithmetic and
conditions, and single-country cap-exempt exact sets (`=N`). Single-country changes
apply immediately and report requested → applied deltas, pool balances and bounds.
Bulk changes first show a paginated, read-only preview of every affected/skipped
country, requested/applied deltas, regular/exempt totals and cap/floor reconciliation
(including reductions to other resources). Confirm appears on the final page;
Cancel discards the review. A confirmation is single-use, tied to its actor, inputs,
database and runtime generation. Any saved-state or effective-cap change requires
a fresh preview; Admin authority is checked again within the transaction. Previews
are session-only and do not create facts, rewards, receipts or writes. Existing
Trigger effects run separately on confirmation; displayed deltas describe the direct
adjustment and cap reconciliation. Existing notifications remain post-commit.
See [G14 validation](TESTING.md#resource-adjustment-guidance-and-preview-g14).
G15a adds read-only EN/UK Scheduled Effect and Conditional Modifier draft previews.
Scheduled samples include the start and an aligned end; no-end schedules show a
bounded prefix with an ellipsis. Current conditions, enabled/schedule eligibility,
missing countries and expected direct outcomes are distinct from execution.
Typed operations share the effect engine on an isolated copy, with WT cascades,
facts and receipt consumption excluded. Estimates follow configured target order from
the current snapshot, before move-boundary caps and other move
work. Foreign operations show configured instructions without foreign balances;
condition evaluation never prints private operands. Modifiers show their own
configured factor for currently eligible targets; G15b separately explains composed
contributor products in saved-country views. Previews paginate within Telegram limits and refresh from the
active database on navigation. Help returns to the named field and unsaved draft;
Help Back/Cancel resume, while the preview's Cancel discards the draft.
See [G15a validation](TESTING.md#schedule-and-conditional-previews-g15a).
G15b adds a private My Country **Effective modifier breakdown** and a read-only,
paginated view in **Admin → Modifiers → country**. Relevant country capabilities
show the saved base (including legacy alias precedence), named local Spirit and
applicable Campaign Modifier contributions in authoritative multiplication order,
configured product and effective value. Admins can also inspect neutral factors.
Disabled, wrong-target, unmet-condition and invalid-definition/reference exclusions
use generic EN/UK reasons. Foreign-target definitions have no displayed name or
factor; foreign Spirits, predicate text, operands and evaluator diagnostics remain
private. A reference that rejects authoritative resolution shows an unavailable
value, without presenting a partial product or enabling purchases on that view.
Factory production separately shows its deduplicated configured product and the
core happiness ×2 exactly once; distinct Spirit/other factors still multiply.
Construction factors use strict purchase resolution, including free/zero and exact
underflow arithmetic. Prices, WT surcharges, rounding and caps remain separate.
Every page refreshes from saved state, including edits, reload and mode changes;
existing country ownership, Admin authorization and runtime session fences apply.
No calculation, schema, reward, notification or mutation is added.
See [G15b validation](TESTING.md#effective-modifier-breakdown-g15b).
G16a adds **Guided condition editor** to existing condition input prompts for
Decisions, Decision branch options, Triggers, Trigger options, Scheduled Effects
and Campaign Modifiers. AND/OR/NOT groups support nested add, inspect, wrap,
operator edit and removal; predicate forms cover comparisons, wars/duration,
Spirit state, Decision history and completed trades. Comparison operands support
numbers, local/fixed/bound country resources, bound resource names, globals and
move references. Optional predicate fields can be added or omitted. Reference
selectors show identities, never current foreign balances or Spirit states.

The workspace is unsaved: Back keeps it; Cancel discards only condition edits;
Predicate-form Back also keeps a named draft with Resume/Discard controls.
Apply uses the existing field validator and continuation, leaving the parent
editor in control of saving. Original text and `tree:` JSON remain available.
Inspection and oversized prompts/continuations are paginated. Empty groups are
allowed only while drafting; applying still requires authoritative normalization,
nonempty groups, depth 12 and 128 total structured nodes. Existing Boolean shape,
ordering, stable IDs/bindings, global-scope limits and payment rules are preserved.
Callbacks bind to current tokens, parent identity/content, saved revision and
active database; normal Admin and runtime fences continue to apply.
See [G16a validation](TESTING.md#guided-boolean-condition-authoring-g16a).
G16b adds **Guided effect editor** to existing typed-effect prompts in Decisions,
branch options, approval accept/decline paths, standalone delayed effects,
Triggers, Trigger options and Scheduled Campaign Effects. Forms cover resource
add/set, cap-exempt divisions/ships, global adjustments, trade-access flags and
Spirit activation/deactivation. Selectors retain fixed identities and supported
runtime bindings. Delayed options allow declared country bindings only; direct
Trigger effects retain their existing unbound grammar and eight-operation limit.
Campaign scope restrictions remain. No new runtime target/resource selection is introduced.

The numbered operation list supports inspection, edit, explicit move up/down and
removal, retaining execution order after legacy changes. Negative ordinary adds
keep policy omission distinct from explicit strict cost (`false`) and zero clamp
(`true`). Back/Help retain the workspace and pending operation form; unfinished
forms must be kept or discarded before Apply. Apply returns to the parent draft
through its existing validator. Save still checks authority and revision.
Advanced `effects:` JSON and existing text input remain available.

Branch labels and effects can be edited independently. Branch and Trigger options
support reordering and omission of optional conditions, preserving IDs, bilingual
labels, effects and Trigger results. Existing conditions, result controls, Decision
overview and bound selectors remain available. Authoring edits definitions only;
accepted Resolution/Trigger snapshots and historical choices remain immutable.
See [G16b validation](TESTING.md#guided-typed-effects-and-option-controls-g16b).
G16c adds contextual Help for existing Admin workflows and text fields. Each page
covers one topic; nearby-topic buttons and a named Back destination preserve the
active input, unsaved definition, unfinished predicate/operation form and parent
editor. Closing Help keeps the draft. Help itself makes no gameplay writes.
Complete `tree:` / `effects:` and text examples use their actual field grammars;
global Campaign Effect Help shows only the applicable condition/effect examples.
Trigger Help retains opening, Spirit timer, transition and counter-source guidance
in separate pages, including requested-versus-applied accumulation and cutover.

EN/UK validation summaries explain fields to check without echoing rejected input,
foreign predicates or parser exceptions. Known saved-definition conflicts and
missing source references have safe localized summaries. Topic text and validation
remain editable through the existing localization system. Existing saved Help
text overrides remain supported and paginate safely; new topic overrides take
precedence for that topic. Help text is bounded to
1,400 UTF-16 units, including oversized saved overrides; callback summaries are
bounded to 200. Session tokens check the owning draft identity/content, active
input, database identity and saved snapshot. A saved state change conservatively
requires reopening Help. Original editor routes, parsers and save checks remain.
See [G16c validation](TESTING.md#contextual-admin-help-and-validation-g16c).
G16c ended at its independent review gate; G17 is separately authorized below.

G17 adds **Guided source / counter** in the existing Trigger editor for every
non-Decision source: opening move, Spirit change/tick, World War change,
war start/end/active/duration, WT threshold, resource gain, construction and
completed trades. EN/UK forms select current countries, country-owned Spirits,
resources, pools, source kinds, building/trade types and WT threshold IDs; timing,
thresholds, repeat and optional opponent/counterparty use the existing schema.
Changing a country/resource retains the other fields so invalid combinations can
be repaired explicitly. Switching source kind starts a form for that kind.
Advanced JSON and the original Decision-source selector remain available.
The G17 activation-offset refinement matches the existing timer schema: Spirit
`first_move` accepts 0 or greater with `anchor="activation"`; 0 means the
activation move itself. Campaign first moves, intervals, opening moves, war
durations and counter thresholds remain positive integers. Switching anchors
retains the entered value; a campaign timer retaining 0 must be repaired before
Apply. EN/UK prompts, errors, Help and previews explain the distinction.

Apply copies a valid source into the Trigger draft; the existing Save commits it.
Back retains the source form, Cancel discards it, and Help returns to its field.
Read-only, paginated previews explain counting/exclusions, inclusive timing,
current references/active state, coverage, existing progress and receipts. Changed
counter sources start after the current fact/trade sequence at Save, with fresh
progress; unchanged sources retain progress. Existing history, occurrences,
consumed identities and accepted pending requests are preserved. No source edit
replays old evidence or fires a reward. The preview is a snapshot, not a reserved
save point. Final Save keeps current authorization, references and revision checks.
See [G17 validation](TESTING.md#guided-trigger-source-and-counter-editor-g17).
G17b was separately implemented; see its section below.

G7 adds a live **Resource Limits** section to private My Country, using saved
global policy, country fixed overrides and effective modifiers. It distinguishes
inherited/overridden fixed bounds, inherited ratios, calculated ceilings,
unbounded sides, regular headroom and separate exempt/total military strength.
Saved balances above a ceiling are explained without adjustment; disabled resources
retain a labeled cap entry. Authorized Admin tools configure policy; deleting a
country override restores its global counterpart. No expiry or player editing is
implied. These describe current accounting limits; the separate purchase assessment
below checks affordability after payment. See [G7 validation](TESTING.md#effective-resource-limits-g7).

G8 adds **Buy one building** to private My Country for Factory, Military Factory
and Shipyard. Every type has an EN/UK explanation: available at its current price,
disabled by country configuration, invalid/missing price, insufficient funds with
current money, or a purchase prevented by resource limits. Only available types
have Buy buttons, including explicitly free construction. Disabled status takes
precedence over price, which precedes funds, which precede caps; the display does
not claim to list every simultaneous restriction.

Prices retain configured base + current WT building surcharge, followed by the
existing global and country/active Spirit/applicable Conditional factors and
rounding. Applicable WT additions appear separately from base and final price;
this continuing pricing rule needs no one-time threshold receipt. Purchase caps
use a private projection after payment, so their ceiling can differ from G7's
current headroom when money is a ratio base. Viewing never changes saved state.
The service checks ownership and current rules again inside its transaction;
a preview reserves neither price nor capacity. Manual construction restrictions
remain human responsibilities. Existing pagination, Country actions, Deals,
Decisions, Spirits, Wars, Back and Main Menu remain. See [G8 validation](TESTING.md#building-purchase-availability-g8).

G6a permits a Peace offer with two explicitly empty resource dictionaries through
the existing draft, Send, signing and completion flow. Both countries and “Nothing
offered” appear in EN/UK. Every captured required controller must sign under the
existing ownership/access checks; retraction and original expiry remain unchanged.
Completion records one agreement and its ordinary `trade_completed` Trigger source.
An active war between the parties ends once with `peace_deal` metadata; with no
active war the agreement still succeeds and invents no war ending. Empty peace
performs no resource transfer, exchange cap enforcement or resource-change facts;
independently configured Triggers retain their existing effects/cap rules. Empty
Standard/Silent and malformed offers remain invalid.

G6b implements approved Q6 Option B for both empty and paid Peace offers. One
currently registered receiving-country controller may **Reject**; one proposing-country
controller may **Withdraw**, regardless of historical signatures or blocked trade
access. A dual-country controller chooses either action explicitly. Replacement
controllers can find/open the pending offer without acquiring signature authority.
The first committed terminal action wins against final signing, competing terminal
actions and expiry. Atomic removal plus a durable terminal receipt prevent reuse;
there is no exchange, war ending, completion ledger entry or completion Trigger.
Private offer messages lose their buttons and show the localized outcome, with
best-effort delivery and no replay on startup. Standard/Silent retain their lifecycle.
PG-01 is implemented on this branch; independent review remains the next gate.

All selected Decisions' ordinary prerequisites use one common snapshot after
infrastructure repair and before consumption. Eligible immediate money payments
apply in full and may create debt, including explicit false-clamp deductions;
explicit balance prerequisites still apply. Immediate incoming money and
production offset debt arithmetically. Nonfinancial and deferred payments remain
strict. Existing WT, mandatory-loss/true-clamp floors and configured minima can
still raise debt to zero or a bound; Admins manage debt through existing tools.
No new ledger, notifications or automatic debt management is added. Details and
regressions: [G4b contract](POSTGAME_G4A_DEBT_DESIGN.md).

Factory income is `int(enabled_factories × 50 × effective_factory_production ×
happiness_factor)`, with `happiness_factor = 2` only at exactly 100 happiness,
otherwise 1. Every immediate Decision finishes before the shared production
snapshot. Static/legacy `income_multiplier`, active Spirit and distinct campaign
modifiers multiply normally; `factory_production` takes precedence over the legacy
alias. The legacy `rules.double_money_on_full_happiness` record stays inert.

For production only, enabled applicable configured ×2 factory modifiers guarded
solely by the acting country's full happiness represent the same core bonus and
are omitted from the configured product, even if several copies exist. Recognized
guards are `happiness == 100`, `happiness >= 100`, `happiness > 99`, reversed
comparisons, country-qualified equivalents and structured comparisons (including
AND/OR wrappers of those same guards). Additional predicates, other countries'
happiness, other multipliers and unconditional/Spirit productivity remain distinct
and multiply with the core bonus. Definitions are preserved; no live migration or
bootstrap is required. E.g. a separate ×1.5 productivity factor yields 150 per
factory at 100 happiness; the USA's ×2 Spirit yields 200. Resource caps still apply.
These semantics would apply to existing initialized campaigns after a separately
authorized code deployment; this description is not evidence of deployment.

My Country → **Pending player choices (count)** retains the selected country
and country page. The count and filtered inbox include future requests. Inbox
pagination, detail pages, country-target selection, Help and Back keep this context;
Back from the inbox returns to that country's overview. The filter follows the
current responding country, while each entry still identifies its source country.
After a response advances to another country, the original return destination stays
fixed and the original inbox is filtered again against current eligibility.
One eligible controller answers each country stage; Admin Approval or a country
with no controllers needs one SysAdmin. Trades retain their separate required
controller signatures. EN/UK Help explains this distinction.

Country navigation tokens live only in the session and bind the actor, chat,
message and active database generation. Ownership and registration are rechecked
on each press; service mutations still recheck live eligibility, availability,
stage and revision. Forwarded controls, restart/reload and mode/import changes
require reopening My Country. The global inbox, SysAdmin panel and notification
entry points keep their existing routes and recipients.

SysAdmin's first panel button **⏳ Awaiting Decisions / ⏳ Очікують рішення** opens
the existing `r:i` inbox, including future requests. Each entry identifies the
country, Decision, stage and whether it can be answered now. One current SysAdmin
may resolve an Admin Approval without controlling its source country; regular
Admins have no such authority. Effects remain deferred until terminal success.

Backup-required database deletion and validated R2 restore preserve recovery
safety; see [OPERATIONS](OPERATIONS.md).

Detailed state semantics: [ARCHITECTURE](ARCHITECTURE.md) and
[DATABASE](DATABASE.md). Human judgments and intentionally manual rewards belong
in the campaign [MANUAL](Games/Third-Svitova-Burya-1910/MANUAL.md).

Registered players can use **🌍 View Countries / 🌍 Переглянути країни** to browse
all countries in the active database, including countries they do not control.
This read-only menu shows localized names/flags and every National Spirit, with
live active/inactive status, full paginated rules and separate manual instructions.
It shares the private Spirit renderer but uses separate actor/message/database-bound
callbacks; resources, Decisions, trades, controllers and pending work remain private.

## Historical 1910-only deferred work — parked, not an active backlog

The completed 1910 game no longer requires these proposed Step: Last automations. The next campaign's rules are unknown, so **do not schedule or implement them** without new authorization. Retain these notes only as historical/manual context. The active task list is [POSTGAME_BACKLOG](POSTGAME_BACKLOG.md).

- Russia **Колос на глиняних ногах**: generic max-two construction purchases per
  move remains a preserved manual rule; the historical **Step: Last** proposal is
  parked. It is not a Deals limit.
- Serbia **Сербський націоналізм** and **Порохова бочка**: remain manual until
  a separately authorized reassessment under new scope/rules. Their historical
  **Step: Last** proposals are parked; combat remains human.
- Completed UX-01–UX-13 implementations through G19 are indexed in [UX_BACKLOG](UX_BACKLOG.md).
  Further usability work needs separate scope and authorization.
- Production cutover/player import and any later final Goal D changes remain separate tasks.
  A clean reproducible 1910 baseline is now tracked for safe preparation; see [DATABASE](DATABASE.md).

## Friendly target roles and previews (G17b)

Decision Targets and Trigger Resolution Targets offer **Role labels EN/UK** and
**Bound-effect preview**. Edit each binding’s EN and UK name independently; send
`-` in a label field to remove that language. Apply changes the definition draft;
its normal Save persists the labels. Back keeps the label form; Discard removes
only unapplied label edits. IDs such as `t1` remain visible beside roles in binding
selectors and previews, and remain the only effect references.

Admin and player views explain required and optional counts, distinct countries
within each group, selection order and whether the acting country is eligible,
with concrete Country A/B examples. Player Decision descriptions and Resolution
selectors show the translated roles. Resolution previews show each bound operation,
resource/flag and amount, the binding ID and selected country; an unselected extra
position above the minimum explicitly skips its effect. Definition previews show
that rule before any proposal exists. These previews do not execute effects or
promise a successful outcome; the existing resolution validation still applies.

Existing pending and accepted requests retain their own role/definition snapshots,
including legacy friendly fallbacks. No gameplay, recipients, usage rules, database
mode behavior or historical records change. See [metadata](DATABASE.md#definitions-identities-and-history)
and [validation](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b).
G17b ended at its independent review gate; G18 is separately authorized below.


## Operator menus and country management (G18)

SysAdmin navigation groups access/roles, communication/language, database/
configuration and modes/diagnostics. Awaiting Decisions stays first; every previous
direct action route remains available. The Admin Countries group includes a
selected-country hub with country information, the current controller roster and
shortcuts into existing country/ownership management forms. Country-table pages
retain their existing routes and behavior.

Add and Replace show Before → After plus gained, retained and removed countries,
then require explicit confirmation. Help explains the existing ownership rules;
Back keeps the selection and Cancel discards it. Country/player identity, current
authority, database/mode/generation and saved ownership records are revalidated.
The ownership service atomically rejects a stale preview or hub removal; async
name lookup cannot retarget or revive an old confirmation. Ownership mechanics,
registration semantics, persistence format and gameplay remain unchanged.

See [G18 validation](TESTING.md#operator-menus-and-country-management-g18).
G18 ended at its independent review gate; G18b was separately implemented below.


## Guided Deal and Trade authoring (G18b)

Admin Deal creation and editing use a session-only field workspace. Labels, input
bundles, regular outputs, cap-exempt outputs and max-per-move can change separately.
The paginated resource selector replaces one amount; 0 removes that draft entry.
Advanced fixed-exchange text keeps its existing grammar. A valid complete definition
must pass the existing normalizer before the localized current/proposed preview
opens. Only **Save reviewed Deal** commits; Back and Help retain the workspace and
Cancel discards it. Stable IDs, optimistic revisions and unrelated live metadata
remain. The save service checks current Admin authority and the exact reviewed
source within the existing atomic transaction; UI sessions also fence database,
mode, generation, country, actor, message and short action tokens.

Player Trade drafting extends the existing resource picker with current amounts,
positive replacement input and an explicit Remove button on either side. Back
returns to the unsent summary; Cancel discards the whole draft. Summaries retain
origin, recipient, type and both offers, with bounded pages for long drafts.
Recipient prompts explicitly state that private balances are unchecked. Only the
sender's own regular balance is read. Amount submission rechecks ownership,
registration, trade access, draft identity/content, resource availability and the
database session. Type switching, explicit empty Peace, invalid empty Standard/
Silent, signatures, Reject/Withdraw, expiry and execution remain unchanged.

The existing Deal quantity prompt now labels regular inputs/outputs and exempt
outputs separately, shows the current remaining allowance in complete bundle
units, and offers read-only quantity samples. Sample buttons never buy anything;
entering a positive quantity as text still submits the existing purchase. Quantity
Cancel retains its separate prompt identity and commits nothing. Live affordability,
regular-only costs, caps, reserved pools and revision checks still belong to the
existing purchase service. [Acceptance evidence](TESTING.md#guided-deal-and-trade-authoring-g18b)
uses temporary stores and fake transports. No schema migration, balancing, live
access, activation, deployment or merge is included. G19 was separately implemented
and adds safe synthetic text previews and consistent diagnostic naming as described
in the EN/UK and Diagnostics entries above. See [G19 validation](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19).
Stop after G20 documentation reconciliation for independent review; do not begin
G21 or another phase.
