# Database, definitions and persistence

## Four different artifacts

| Artifact | Purpose |
| --- | --- |
| Campaign definitions | `config.json` defaults and `campaign_bootstrap` bundle describe initial countries/Decisions/Spirits/Triggers/Deals; they are not progressing game state |
| Initialized game database | Normal `data/database.json` owns balances, controllers, settings, editable definitions, progression and history after installation |
| Testing DB | Local `data/testing_database.json` is an independent mutable campaign for alpha testing; reset uses captured bootstrap configuration, not a copy of live Normal progression |
| Goal D production database | Future final production `database.json`, to be constructed/validated from the canonical [1910 campaign](Games/Third-Svitova-Burya-1910/README.md) in a separate task |

`example_database.json` is an executable existing sample (inactive Spirit,
disabled Trigger), not a fresh 1910 bundle. The small
[bootstrap fixture](../tests/fixtures/campaign_bootstrap.json) demonstrates generic
engine definitions. Neither is the Goal D deliverable.

## Aggregate layout

`bot/database.py:DEFAULT_DB` defines the empty state; `DatabaseNormalizer` defines
load compatibility. JSON uses string object keys for user IDs; timestamp fields
use Unix seconds. Base resource amounts and formal effect values are integers.

| Collections / fields | Persisted responsibility |
| --- | --- |
| `countries`, `players` | Country records and canonical multi-country ownership, with consistent reverse player index |
| `trades`, `trade_history`, `completed_trades`, `completed_trade_coverage` | Pending offers, display history, authoritative committed transfers and legacy coverage/cutover |
| `deal_purchases` | Country → move string → Deal ID → purchased quantity |
| `global_variables`, `world_war` | Numeric globals including tension/move; separate top-level World War 0/1 |
| `resource_caps`, `wt_thresholds`, `wt_threshold_receipts` | Global caps and configured once-only WT consequences/receipts |
| `control_decisions`, `control_decision_choices`, `control_decision_history` | Country-grouped definitions, selected move/number and immutable use records plus legacy counts |
| `spirits`, `retired_spirit_ids`, `spirit_timer_anchors` | Named definitions/state, retired identity protection and activation timers |
| `trigger_definitions`, `trigger_occurrences`, `trigger_counter_progress` | Editable sources/actions, accepted immutable occurrence work/results and durable counter cursors |
| `resolutions` | Accepted requests, stages, available move, target proposals/bindings, responses/outcomes and revisions |
| `scheduled_campaign_effects`, `campaign_modifiers` | Scheduled changes and live conditional multipliers, separately managed from static modifiers |
| `wars`, `long_war_penalty_receipts` | Stable war occurrences/start/end moves and country/move penalty idempotency |
| `event_facts`, `event_fact_coverage` | Typed source/cause facts, requested/applied deltas, pools and explicit historical coverage/cutover |
| `sequence` | Monotonic allocation of trade, war, completion and event-fact identities |
| `admins`, `sysadmins`, `settings` | Persisted roles, registration password/requirement, i18n/default language and pending broadcasts |
| `text_overrides`, `locale_overrides`, `seed_metadata` | Language → context → key text overlays and legacy seed bookkeeping |
| `campaign_bootstrap_receipt`, `campaign_state_seen` | Optional initialization identity and retained evidence against accidentally reinitializing a legacy campaign |

Unknown top-level/country/resource/global/locale extension keys survive supported
normalization/round trips. This does not make arbitrary extension mechanics
executable. Malformed gameplay definitions and contradictory ownership are
validated according to their collection's compatibility rules; do not assume
normalization is a universal repair tool.

## Countries and ownership

A country stores `name`, `flag`, `description`, `national_goal`, base `resources`,
`extra_resources`, `disabled_resources`, `can_trade`, `resource_caps`, `deals`,
`modifiers`, `cap_exempt` and reverse `players`. Fresh-country construction fills
missing base resources with zero; exempt pools with zero; trade access true;
collections empty; description/goal empty; all eight static multipliers neutral
**1.0**. Explicit template/configured overrides survive. Existing records use the
compatibility loader rather than being rebuilt as fresh countries.

Base keys: `money`, `happiness`, `factories`, `military_factories`, `shipyards`,
`divisions`, `ships`, `steel`, `oil`. Extras include campaign currencies such as
Political Power, Elite Support, Imperial Influence and Church Approval. Internal
`steel` can be displayed as iron. Exempt soldiers/ships live only under
`cap_exempt`; total strength is derived. They bypass regular caps, cannot be traded
or used as ordinary Deal inputs, and appear separately when nonzero.

Players contain identity/name/optional username, language and canonical
`countries` list. Legacy singular `country` is migrated; it is not a competing
ownership authority. Country reverse indexes agree with current players.
Registration and country assignment are separate. Pending country responses use
live ownership, without rewriting accepted request snapshots.

Global caps may contain fixed min/max and `per_resource` ratios, including legacy
ratio-key normalization. Country overrides accept unconditional fixed min/max
only; empty overrides mean global policy. The 1910 political UNR/Hungary steel
limits were explicitly removed. Infrastructure is nonnegative; load/import repairs
legacy negative infrastructure, and commits reject direct negative assignments.
Caps constrain regular units and preserve exempt units. Ordinary military losses
consume regular units first, then exempt units, and cannot exceed aggregate strength. Exact military total sets
retain exempt strength where possible; exact zero clears both pools.

Static supported keys are `factory_production`, `military_factory_production`,
`shipyard_production`, `division_cap_multiplier`, `ship_cap_multiplier`,
`factory_cost_multiplier`, `military_factory_cost_multiplier`,
`shipyard_cost_multiplier`. Persisted `income_multiplier` is a legacy alias of
factory production; the canonical key wins when both exist. Unknown legacy
modifier keys may survive but are inert.

## Definitions, identities and history

Decision `number` is a display selector; stable `id` and positive `revision`
protect references. `max_uses: 0` is unlimited; default is one. Definitions carry
full narrative and conditions, legacy deltas, typed effects and optional targets,
player branches, approval stages and terminal resolution effects. Normal capacity
is one selected Decision per country per move. Consumption history stores the
accepted definition/use identity; later edits or deletion do not erase that use.

Spirits are keyed by stable ID and carry country, text, revision, active state and
supported modifiers. Decisions and Spirits may also carry optional `manual_action`: an
object with nonempty `uk` and `en` instructions (up to 2000 characters each).
It is presentation metadata, never an executable effect. Existing definitions
without it remain valid; accepted Decision snapshots preserve it across edits
and reloads. Admin editors accept `uk: ...` and `en: ...` lines (multiline text
is supported); `clear` or `none` removes the field. Back returns to the retained
draft, and Save uses the normal authorization/revision checks.

Recovery treats malformed optional `manual_action` as absent, like invalid locale
presentation overrides, while retaining the parent Decision/Spirit mechanics.
Valid text survives unchanged. Historical source snapshots remain immutable;
presentation ignores malformed manual metadata in them. Admin authoring and
campaign bootstrap still reject invalid metadata rather than installing it.

Trigger definitions carry stable ID/revision, enabled state,
source/conditions and either an effect or Resolution action. Occurrences retain
accepted source/action evidence and pending/terminal status; counter progress
retains source cutover/cursor/remainder. Changing an unrelated display field must
not reset counters. Reactivation must not replay once-only consumed transitions.

Resolutions persist source snapshots, availability, staged choices/approvals,
bindings/proposals, responses, status/outcome and stage/record revisions. Old
pending work remains independently answerable after source edits/deactivation.
Use expected revisions and atomic transactions; never repurpose IDs to make old
accepted work refer to a new mechanic. In this campaign Belgium's visible Decision
13 retains `belgium-decision-14`; numbering changes do not rewrite semantic IDs.

War records retain countries, stable occurrence ID, start/end moves, timestamps,
actors, Decision markers and peace metadata. A new war after peace has a new ID
and age; starting an already active war preserves age. Legacy timestamps remain
for audit while deterministic timing uses move metadata. Missing, unusable or future
legacy start moves normalize to the current move, without timestamp inference.

Persisted `event_facts` are gameplay evidence, distinct from delivery/audit logs.
They record cause/source identity, country, move, related identity and payload,
including requested/applied deltas and pool. Completed trades count authoritative
commits, not notifications. Normalization/import/recovery produces no artificial
gameplay gains; incomplete historical ledgers use explicit coverage and cutovers,
not invented retroactive facts. Preserve those markers during export/reload.

## Representative authoring formats

Simple conditions use comparisons (`>=`, `<=`, `==`, `!=`, `>`, `<`), local or
foreign resources, `global.<name>`, `at war` and `at war with <country>`. Names
normalize case/spaces/hyphens. A line list means AND; `tree:` plus JSON supports
structured all/any/not/history/Spirit/trade/war predicates. Global Scheduled
conditions restrict nonnumeric operands to globals. Resource-adjustment arithmetic
is a distinct grammar; Help must match the actual input parser.

Typed effects support add/set ordinary resources, cap-exempt pools, global deltas,
Spirit activation/deactivation and country `can_trade`. For example:

```json
{"effects": [
  {"type": "set_resource", "target": "acting", "resource": "money", "value": 0},
  {"type": "add_cap_exempt", "target": "acting", "resource": "divisions", "value": 20}
]}
```

Legacy deltas run first, then typed operations in list order. Negative
infrastructure additions absent/true `clamp_at_zero` are mandatory losses;
foreign happiness and extra-resource support losses also floor at zero when the
flag is absent. This applies to resolved fixed/bound targets other than the acting
country, including legacy foreign deltas. The 1910 extra resources are political
power, influence, elite/church support and national loyalties. Explicit `false`
always declares a strict cost, including foreign extra-resource payments. Acting
country costs and monetary/material/military additions retain full affordability;
other mandatory losses can use explicit `true`. Exact assignments remain
nonnegative and military losses consume regular units before exempt units.
Typed preview and execution use the same engine; legacy projections share the
default loss policy. No accepted request, occurrence or
receipt is migrated: an already-pending Galicia branch works after ordinary
reload, and its terminal receipts/facts show the actual loss (1 to 0 is −1,
requested −3). Strict costs, failed effects and sibling rewards/facts are atomic.
Generic effects cannot change `world_war`.

Deals use positive integer `inputs` and ordinary `outputs` bundles, optional
military-only `cap_exempt_outputs`, stable ID, label, revision and `max_per_move`.
At least one output pool and ordinary input are required. Quantity scales bundles;
0 limit means unlimited. Legacy `resource`/`price_per_unit` normalizes to ordinary
bundles; do not mix formats. A representative exempt-only Deal:

```json
{"id": "military-exchange", "label": "Military exchange", "revision": 1,
 "inputs": {"happiness": 20, "money": 100}, "outputs": {},
 "cap_exempt_outputs": {"divisions": 20}, "max_per_move": 0}
```

Admin input: `money:100, happiness:20 -> cap-exempt: divisions:20`;
mixed pools: `money:100 -> oil:1 ; cap-exempt: ships:5`. A failed limit,
affordability or regular-output cap check changes no balances, counts or facts.

Scheduled Effects have stable ID/name/enabled, country/global scope, target mode
one/selected/all, inclusive start/end and `every_moves` relative to start.
Global scope has no country targets/resource effects and cannot change move number.
Conditional Modifiers have target selection, enabled/name/ID, one supported
capability, a positive finite multiplier and country conditions; no schedule.
Effective multipliers remain separate from base values. Use authorized Admin
workflows; inspect the normalizers for exact current fields rather than copying
an entire schema from documentation.

## One-time bootstrap

The configured dataset `svitova-burya-1910:v1` contains **18 countries, 202
Decisions, 38 Spirits (36 dossier Spirits plus two recurring unique mechanics),
15 Triggers and 9 Deals**. A bundle accepts country templates with full goals,
text, resources/extras/exempt pools, disabled resources/access/caps/modifiers/Deals,
plus country-grouped Decisions and keyed Spirits/Triggers. The existing validators
check raw allowed fields, types, positive revisions, unique IDs/Decision numbers
and references before installation. Bootstrap base modifiers require canonical
supported names, not the legacy income alias; opaque text/resource names remain data.

Do not combine bundle mode with `seed_countries`, `seed_players` or
`seed_global_variables`. Legacy templates are not imported in bundle mode. Without
a bundle, optional legacy seeds retain their prior behavior, including recreation
of missing seeded countries. Registration password/global cap defaults can still
bootstrap settings; runtime settings and role defaults do not make a fresh campaign
ineligible.

Definitions, empty counter progress/cutovers and
`campaign_bootstrap_receipt: {"dataset_id": "svitova-burya-1910:v1"}` save together.
Failure rolls back memory/local file; retry is safe. Initialization results:

| Result | Meaning |
| --- | --- |
| `applied` | Fresh state installed atomically |
| `already_applied` | Matching receipt; preserve all subsequent Admin edits/deletions |
| `dataset_mismatch` | Different receipt; no replacement/migration/append |
| `existing_campaign` | Gameplay evidence without receipt; no installation |

Freshness depends on persisted evidence, not file existence. Countries, players,
progression/nondefault globals/sequences, histories, definitions, occurrences,
counters, effects/modifiers/wars/receipts and incomplete ledger coverage block it.
Unknown nonempty extensions also block it. Settings/roles/caps/tradable resources,
translations and ordinary seed metadata are benign, except pending broadcasts.
`campaign_state_seen: true` retains observed legacy campaign evidence even after
its last country is deleted. Never clear that flag/receipt as a reset technique.
Lost historical evidence cannot be reconstructed from timestamps.

Bootstrap emits no opening facts, gains or construction. After installation,
Admin → Triggers → Initialize campaign explicitly opens move 1 once. Reloads and
repeated initialization must not replay it. To start fresh storage deliberately,
stop the bot, archive the full database and use a separate empty storage location;
first verify remote restore cannot reintroduce the old campaign. See
[OPERATIONS](OPERATIONS.md). Goal C does not perform that operation.

## Save, reload, Normal and Testing

`Database` snapshots isolate readers; its RLock covers mutation/save and batches.
`JsonStore` dumps, flushes/fsyncs and atomically replaces the local file. Save
failure preserves the old state. Load normalization preserves supported legacy
formats/defaults, ownership and unknown extensions, validates invariants, and
performs no gameplay dispatch. Local state is authoritative; optional R2 restore
and background latest-snapshot convergence are detailed in OPERATIONS.

`RuntimeDatabaseManager` always starts with Normal. Confirmed SysAdmin switch
publishes one active DB to all handlers, RuntimeConfig and i18n; clears sessions
and caches; changes generation; invalidates stale callbacks and trade timers.
Second-resolution Telegram timestamps can expire messages from the switch second;
reopen the menu or `/start`.

Testing lazily loads `testing_database.json` or initializes from pristine captured
campaign configuration, using explicit `remote_mirror=None`. Its baseline
`testing_baseline.json` and timestamped `testing_backups/` stay local. Normal and
Testing paths cannot alias. Reset is available only while Testing is active:
backup current Testing, rebuild pristine campaign, retain existing SysAdmins plus
the initiating SysAdmin, replace only Testing and remain in Test Mode. It discards
Testing players, assignments, progress and preferences. Normal settings/overrides
and bytes are untouched. Switching retains Testing edits across local restarts;
the mode itself resets to Normal. Active export exports the current DB. Testing
storage is not durable across an ephemeral-host filesystem replacement without
an exported copy. Testing gameplay audit records are tagged `database_mode: testing`.
