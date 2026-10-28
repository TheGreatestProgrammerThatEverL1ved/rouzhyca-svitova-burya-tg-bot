# Database, definitions and persistence

## Runtime storage and source artifacts

Paths below are relative to the repository root. `Database.DATA_PATH` resolves
Normal to an absolute repository path, independent of the process working
directory. Runtime sandbox paths are siblings of that Normal path.

| Path | Purpose | Git / remote policy |
| --- | --- | --- |
| `data/database.json` | Normal / Production state | Ignored; existing Normal R2 restore and asynchronous mirror |
| `data/testing_database.json` | Independent persistent 1910 testing state | Ignored; local-only |
| `data/showcase_database.json` | Independent persistent fictional demonstration state | Ignored; local-only |
| `data/testing_baseline.json` | Runtime copy of validated Testing seed for reset inspection | Ignored; local-only |
| `data/showcase_baseline.json` | Validated pristine fictional definitions for Showcase reset | Ignored; local-only |
| `data/testing_backups/` | Full pre-reset Testing snapshots, unique timestamp/UUID names | Ignored; local-only |
| `data/showcase_backups/` | Full pre-reset Showcase snapshots, unique timestamp/UUID names | Ignored; local-only |
| `data/seeds/testing.json` | Versioned strictly player-free accepted 1910 source | Explicitly tracked; never progressing state |
| `data/seeds/showcase.json` | Versioned pristine fictional source, independent of 1910/config | Explicitly tracked; never progressing state |
| `docs/Games/Third-Svitova-Burya-1910/database.json` | Reproducible clean 1910 campaign baseline | Explicitly tracked; never an automatic live backup |
| `docs/Games/Third-Svitova-Burya-1910/database_with_players.json` | Separate 1910 snapshot with 35 registered players in 18 countries | Explicitly tracked; offline review artifact, no runtime import |

Normal is the runtime mode, not evidence of a finalized Production import or
release. Final Goal D / R12 generation and live cutover remain separate tasks.

Startup always chooses Normal. Testing and Showcase load lazily; subsequent
entry and local restart retain each database's own progress, ownership, roles,
language preferences and overrides. Testing initializes from the validated
committed `data/seeds/testing.json`; Showcase initializes from its validated
fictional source.
Neither copies Normal. Switching uses one serialized update lock, invalidates
sessions/buttons, clears derived caches, refreshes i18n and replaces trade timers
with the active generation. Each mode/reset confirmation has a single-use token,
actor and generation check. Database deletion additionally binds its confirmation
to the active database identity. Mode/reset mutation rechecks current SysAdmin
authority. All storage paths are checked for aliasing, including symlinks,
hard links and backup collisions, before switching/resetting.

Admin/SysAdmin edits in Testing or Showcase commit only to that sandbox's role
lists; they never synchronize `ADMIN_IDS`, `SYSADMIN_IDS` or `.env`. Normal role
edits retain deployment configuration synchronization. Configured/locked SysAdmin
access and the authorized switching actor's sandbox access remain available.

Constructing the runtime manager does not create either sandbox JSON or its
baseline. On the first confirmed switch to Testing, if its file does not exist,
the manager validates the committed Testing seed, saves the independent runtime
baseline and atomically writes a **real separate JSON
file** at `data/testing_database.json` on the runtime filesystem. It starts with
no player accounts or country assignments; the switching SysAdmin is recorded in
its SysAdmin list. Normal accounts, pending work and progression are never cloned.
Bootstrap `seed_players`, role IDs and passwords never enter this fresh snapshot.
The first authorized switching SysAdmin receives runtime access after validation;
that actor ID is never embedded in the committed seed. The persisted seed settings
start with an empty password and password requirement enabled; a SysAdmin can
configure Testing registration through the normal controls.
Later switches load the existing Testing file, retaining its own test accounts.
No existing Testing file is automatically replaced or campaign-migrated, even if
the seed changes. Missing/corrupt seeds fail initialization/reset safely; an
existing Testing session can still load without the seed.
Tests use temporary sibling paths and prove disk creation, reload, definition
and nested-state isolation in `test_test_mode.py`.

A sandbox reset first saves its own full backup, then replaces only that sandbox
with freshly validated committed seed state, retaining current SysAdmins.
The runtime baseline is a separate ignored copy, not a trusted reset input;
manual edits to it cannot introduce players or secrets into a reset.
Backup/baseline/replacement save failures leave active state and generation unchanged. Loading/bootstrap do
not initialize opening effects. Mode controls offer EN/UK Help and export the
active database as `database.json`, `testing_database.json` or
`showcase_database.json`. Upload/recovery targets the active database; successful
replacement also invalidates sessions and reschedules timers. General database
**Delete** still clears game data; use the mode-specific **Reset** to restore a
pristine campaign.

Sandbox creation does not copy, overwrite or migrate existing runtime files.
Normal R2 restore validates a private candidate before replacement; invalid remote
state requires a verified local fallback or startup fails. See
[OPERATIONS](OPERATIONS.md) for the byte-preserving recovery policy. Sandbox databases, baselines and backups always
use `remote_mirror=None`, so no R2 discovery, restore or worker is created for
them. Shared audit events explicitly identify `normal`, `testing` or `showcase`;
audit logs may still mirror to their separate existing R2 log object.

`example_database.json` remains an executable existing sample, not a fresh 1910
bundle. The small [bootstrap fixture](../tests/fixtures/campaign_bootstrap.json)
demonstrates generic engine definitions. The fictional source and walkthrough
are described in [SHOWCASE](SHOWCASE.md).

## 1910 baseline provenance and safety

The tracked campaign baseline is generated offline from the accepted current
`config.json` bootstrap through an isolated temporary
`Database(..., remote_mirror=None)` and the ordinary one-time initialization
boundary. Generation reads no dotenv, environment credentials or live storage.
It removes role IDs, seed players and registration credentials from the candidate.
The `18/202/38/17/10` country/Decision/Spirit/Trigger/Deal inventory, accepted stable
IDs/revisions, canonical definitions and current 1910 corrections are preserved.

The pristine file has no controllers/accounts, trades/signatures, completed
Decisions, wars, facts, occurrences, WT receipts or opening history. Its campaign
receipt prevents bootstrap reimport, while move 1 opening initialization remains
an explicit authorized Admin operation. Counter progress is pristine with complete
coverage from campaign start. Byte-reproducible generation/check commands:

```bash
.venv/bin/python scripts/build_1910_baseline.py
# Only after reviewing a deliberate accepted bootstrap change:
.venv/bin/python scripts/build_1910_baseline.py --write
```

The default command checks the tracked file. `--write` changes only that fixed
Git artifact and refuses linked runtime destinations. Baseline SHA-256:
`eb68c4389abf3099d9b881f5d1ae77bf1b93d93ccc47584b465f19ac7a15f91b`.
This includes the accepted Insurgents `division_cap_multiplier = 999.0` correction
at `224c79f` and R3's 22 source-explicit payment eligibility conditions; effects
and starting state are unchanged by R3. R5.1 adds the single
`italy-futurism-deadline` opening-move Trigger and removes Decision 7’s obsolete
manual-penalty instructions. R5.2 adds Britain Decision 2’s one-time next-move
20 Ships → 50 Finances / permanent Skip choice, with strict payment, and removes
its obsolete manual-exchange instructions. The resource-loss review classifies
all 299 negative typed effects, corrects confirmed forced losses and adds full
payment prerequisites without changing source amounts, recipients or execution
timing. `scripts/check_1910_underflow.py` verifies the inventory, four balance
boundaries and resource receipts; `test_testing_seed.py` checks pristine source
reproduction and isolation.
This is a reproducible campaign template, not live Production, not an automatically
synchronized backup and not authorization to replace Normal. Production cutover,
player import and any later final Goal D work require their separate tasks. See
[OPERATIONS](OPERATIONS.md) for authorization, archival and R2 precautions.

## Testing seed generation and operation

The six primary artifacts are the three mutable runtime databases and their three
version-controlled source datasets: Normal's tracked 1910 template, Testing's
1910 seed and Showcase's fictional seed. Testing and Normal currently have equal
pristine source bytes, but independent source paths and mutable runtime state.
The ignored reset baselines/backups are additional runtime artifacts.

Generate Testing's source only from accepted `config.json` campaign definitions,
using the shared offline `build_campaign_baseline` initialization boundary:

```bash
# Verify schema, player-free pristine state and byte reproduction:
.venv/bin/python scripts/build_testing_seed.py
# Deliberately update only the committed seed after accepting definition changes:
.venv/bin/python scripts/build_testing_seed.py --write
```

Neither command reads dotenv, live databases or environment credentials. Validation
rejects accounts/controllers, roles, passwords, unknown settings/schema extensions,
non-pristine histories/progression, noncanonical definitions and invalid references;
the verifier also checks every starting value against the accepted bootstrap.
The seed includes the campaign receipt, pristine counters and starting move 1,
without fabricated opening facts or consumed Decisions.

Initialize through a confirmed SysAdmin switch to Testing when its runtime file
is absent. For an existing Testing session, switch normally to resume it. Use
Testing **Reset** only after its confirmation: the full test session is backed up
under `data/testing_backups/`, seed definitions/settings are restored, test players,
controllers, Admins and progress are removed, and established SysAdmins retained.
SysAdmin database download exports the visible active mode; verify it says Testing
and privately keep `testing_database.json`. Upload/recovery similarly targets the
active database. Runtime state, baselines and backups are Git-ignored; on an
ephemeral host they require private exports/backups outside that filesystem.

## Git tracking safety

`.gitignore` changes only Git's inclusion rules; it never changes runtime storage,
loading or retention, and never deletes a file. All `data/` runtime files and
backups are ignored except the two explicitly allowed Testing/Showcase seeds.
JSON exports are ignored by default, with an exact allowlist for config, locales,
established test fixtures, the sample, the three pristine campaign sources and
the separate player snapshot. Named backup/export folders
are ignored as well. This protects exports even if saved outside `data/`.
Already tracked files remain tracked despite ignore rules; review the staged diff
and `git ls-files` before every data-related commit. Never force-add live snapshots,
accounts, credentials or history. Keep real Production backups in private operator
storage with their own retention policy, separately from this Git template.

Creating an ignored runtime file locally or on a host does not publish it to
GitHub. The three committed pristine source datasets and the separate player-populated
artifact listed above are visible there; none is an active runtime database.
The 35 IDs in that separately authorized artifact are intentional; do not commit
further private player exports under that exception.

## Aggregate layout

`bot/database.py:DEFAULT_DB` defines the empty state; `DatabaseNormalizer` defines
load compatibility. JSON uses string object keys for user IDs; timestamp fields
use Unix seconds. Base resource amounts and formal effect values are integers.

| Collections / fields | Persisted responsibility |
| --- | --- |
| `countries`, `players` | Country records and canonical multi-country ownership, with consistent reverse player index |
| `trades`, `trade_history`, `completed_trades`, `completed_trade_coverage` | Pending offers, display history, authoritative committed trades/zero-resource peace and legacy coverage/cutover |
| `terminated_peace_offers` (optional) | Durable rejected/withdrawn Peace identities, parties, actor and commit timestamp; separate from completion history |
| `deal_purchases` | Country → move string → Deal ID → purchased quantity |
| `global_variables`, `world_war` | Numeric globals including tension/move; separate top-level World War 0/1 |
| `resource_caps`, `wt_thresholds`, `wt_threshold_receipts` | Global caps and configured once-only WT consequences/receipts |
| `control_decisions`, `control_decision_choices`, `control_decision_history` | Country-grouped definitions, selected move/number and immutable use records plus legacy counts |
| `spirits`, `retired_spirit_ids`, `spirit_timer_anchors` | Named definitions/state, retired identity protection and activation timers |
| `trigger_definitions`, `trigger_occurrences`, `trigger_counter_progress` | Editable sources/actions, accepted immutable occurrence work/results and durable counter cursors |
| `resolutions` | Accepted requests, stages, available move, target proposals/bindings, responses/outcomes and revisions |
| `scheduled_campaign_effects`, `campaign_modifiers` | Scheduled changes and live conditional multipliers, separately managed from static modifiers |
| `wars`, `long_war_penalty_receipts` | Stable war occurrences/start/end moves and country/move penalty idempotency |
| `private_notifications` (optional) | Version 1 instance/mode, explicit prospective WT/production/Trigger cutovers, immutable applied-content groups and validated recipient transport; absent means disabled |
| `private_notification_archives` (optional) | Inert original delivery extensions retained by ordinary import/replacement, including unknown versions |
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

## Separate 1910 player snapshot

The separately authorized [player-populated snapshot](Games/Third-Svitova-Burya-1910/database_with_players.json)
is regenerated from the current accepted player-free baseline, including the
resource-loss/payment and National Spirit corrections. Gameplay fields exactly
match that baseline; ownership, initial operator roles and registration defaults
are the only overlay.

The roster has 35 registered IDs across all 18 countries. Romania replaces
`5600347564` with `796518065`; `5600347564` remains registered without countries.
`5641868146` controls both Portugal and Insurgents and retains its existing
Admin/SysAdmin roles. All other ownership edges remain unchanged. Records omit
personal names/usernames and use the canonical language default (`uk`). Canonical
country lists and reverse rosters are sorted and survive reload.

This is a **complete fresh-game snapshot**, suitable for manual SysAdmin →
Database Upload, rather than an ownership overlay for a progressed campaign.
Its initial `sysadmins` remain `[934702427, 5641868146, 1889552167]`.
Initial `admins` contain those three operators plus the seven regular Admins
`[1048394283, 1031319976, 5119736401, 6636306898, 1601650025, 5313223609, 1420533698]`.
These seven role entries do not register players or assign countries; normal `/start`
registration still applies. The registration password requirement is `false`
and password is empty. These are JSON-owned defaults that the operator can change
through existing bot controls. The player builder does not write the pristine `database.json`.

Reproduce or check it offline from the repository root:

```bash
.venv/bin/python scripts/build_1910_players.py --write
.venv/bin/python scripts/build_1910_players.py
.venv/bin/python -m pytest -q tests/test_player_snapshots.py tests/test_database_upload.py tests/test_artifact_schema.py
```

The builder uses the existing registration/ownership APIs on temporary files with
`remote_mirror=None`, verifies all fields except the explicitly listed ownership,
role and registration-control changes, plus reload/access,
and writes only the fixed separate documentation artifact when `--write` is
specified. It never selects, initializes or replaces Normal, Testing or Showcase.
This artifact does not authorize live import, R2 upload, deployment or merge.

Upload retrieves the document with up to three attempts for transient Telegram
network failures (30-second read, 10-second connect/pool timeouts; 0.5/1-second
retry delays). Permanent BadRequest errors are not retried. JSON parsing and
`replace_data(..., event_mode="recovery")` run once after download. Recovery
changes fact coverage/counter cutovers as documented above; it does not initialize
opening effects or replay gameplay. A failed download or replacement reports that
the active database is unchanged; malformed JSON is rejected. These failures retain
the upload session. After commit,
the upload session is consumed before runtime refresh or Telegram delivery.
Publication invalidates old sessions/caches and timer generations before its
i18n refresh; later refresh/timer failures report **applied and saved**, with a
do-not-upload-again instruction. Response failure attempts one plain status
fallback; a total Telegram outage can prevent delivery even though import is saved.
Logs include stage, committed status and exception class without exception text,
imported values, file IDs or credentials.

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
ratio-key normalization. Ratios must be representable finite numbers; zero and
negative ratios retain their existing accounting semantics. Malformed or nonfinite
ratios fail validation, including flattened legacy keys, rather than dropping a
policy during load/import. Proposed policies and loaded/imported caps are checked
against copied country balances and effective modifiers; an overflowing calculated
limit is rejected without applying balances or generating history. Direct cap API
edits validate policy safety. Global Admin cap edits commit the policy and all
resulting balance enforcement in one database batch, with one local save and cache
refresh after success. Calculation/save failure restores the previous policy,
balances and coverage; successful balance adjustments retain the recovery cutover
without minting gameplay rewards.
Country overrides accept unconditional fixed min/max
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
bot display prose and conditions, legacy deltas, typed effects and optional targets,
player branches, approval stages and terminal resolution effects. Normal capacity
is one selected Decision per country per move. Consumption history stores the
accepted definition/use identity; later edits or deletion do not erase that use.

Decision `target_slots` and Trigger Resolution-action `target_slots` accept optional
`labels` presentation metadata, keyed by an existing binding ID:

```json
{"kind":"countries","bindings":["t1","t2"],"min":1,"max":2,"allow_self":false,
 "labels":{"t1":{"en":"Recipient","uk":"Отримувач"},"t2":{"en":"Optional ally"}}}
```

Each EN/UK translation is independently optional, nonempty, one line and at most
80 characters. Other languages and undeclared binding keys are rejected. Labels
may repeat; they never identify countries, effects or selections. A missing
translation uses a localized numbered country-role fallback. Legacy slots without
`labels` normalize and reload without added metadata. Removing the final label
through the editor omits the metadata again. There is no migration or backfill.

G17b Admin forms edit EN/UK independently, Apply into the unsaved parent draft,
then use the existing definition Save/revision checks. Back retains the form;
Discard resets only unapplied label edits. Labels are copied through the existing
source/slot snapshots for new occurrences and requests. Editing a definition does
not change existing pending/accepted Resolutions, occurrences or historical choices.
Cardinality remains 1–8, with distinct countries within each slot group; positions
above its minimum are optional. Read-only binding previews use the authoritative
slot/effect validators and optional-effect selector, without executing gameplay.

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
The guided G17 source form is session-only and adds no persisted fields. Final
Save uses the same source normalization and service as advanced JSON. An actual
counter source change replaces current progress with a prospective cutover at
the then-current fact/trade sequences; unchanged sources preserve progress with
the new definition revision. Earlier facts/trades, occurrence receipts and
accepted pending requests are never rewritten or backfilled by editing.

Resolutions persist source snapshots, availability, staged choices/approvals,
bindings/proposals, responses, status/outcome and stage/record revisions. Old
pending work remains independently answerable after source edits/deactivation.
Terminal effects revalidate applicable foreign-dependent conditions in the accepted source
snapshot, using current state and accepted bindings. A blocked attempt leaves
the pending record and file unchanged; restoring the prerequisite permits retry
without another source use. No source-snapshot migration or rewriting of accepted
requests is required. See [ARCHITECTURE](ARCHITECTURE.md#resolutions-and-human-responses)
for effect/decline scope and Trigger source boundaries.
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

A G6a white peace uses the existing `trades` and `completed_trades` formats:
`trade_type: "peace"`, `offer_from: {}`, `offer_to: {}`. Explicit object offers are
required when reading Peace; missing, list or null offers cannot become empty
agreements. Identity-only legacy non-Peace reads retain their defaults but still cannot
complete an empty exchange; non-object offers are rejected for every type.
Valid committed entries retain the trade ID, both countries, move/time, provenance
and completion sequence across reload. They count in peace/counterparty predicates
and provide one ordinary `trade_completed` source. Legacy migration still accepts
only proven nonempty Standard trades; it does not turn old empty records into
committed peace. G6a itself introduced no terminal-action storage.
Empty completion changes no balances or exchange-related caps/facts. Configured
Trigger effects remain separate sources with their existing accounting behavior.

G6b creates optional `terminated_peace_offers` only on the first successful Reject
or Withdraw. Each trade-ID-keyed receipt contains `trade_id`, `from_country`,
`to_country`, `status` (`rejected` / `withdrawn`), `actor_user_id` and `terminated_at`
(Unix seconds). Removal from `trades` and receipt creation share one local atomic
commit. No `Trade` model/serialization change is needed: existing pending records
and deadlines load unchanged, and missing receipts mean an empty collection.
Load/import and commit validate receipt structure and prohibit overlap with pending
or completed IDs. Creation skips terminal IDs even if the trade sequence was reset.
Receipts retain historical parties/actor even if ownership changes or a country is
later deleted. They are neither completion facts nor a notification outbox; load
and startup create no rewards, Trigger sources or delivery attempts. Timers scan
only pending trades; already queued terminal-offer timers are harmless no-ops.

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

Payment balance requirements belong in Decision or selected-option conditions; conditions do not
spend resources. Only an explicitly configured effect deducts them. Preserve
the source's stated amount, target and immediate/deferred spending time. Do not
invent a deduction just because a balance prerequisite exists. For a typed
deduction classified as a payment, supply `clamp_at_zero: false` explicitly. The compatibility
default for foreign extra resources cannot distinguish support from a custom
currency: an unflagged −5 currency addition at balance 1 deducts only 1 and can
grant all sibling benefits. An explicit strict flag rejects that entire bundle;
`true` deliberately applies a mandatory penalty and records requested −5/applied
−1. Conditions and strict effect affordability are separate defenses in the same
transaction. Foreign conditions stay private at selection. Ordinary prerequisites
are checked at consumption and, using the accepted snapshot, on deferred terminal
application. A balance matching the approving foreign country's accept-only
contribution is checked at its acceptance and final execution; it does not block
request creation or decline. This requires matching actual identities, scope and
full stated amount, with no immediate/decline deduction in that pool. Mixed
OR/NOT timing remains unchanged pending clarification. Matched unflagged
contributions execute strictly through a temporary effect copy; stored effects,
snapshots and existing explicit flags are never rewritten.
Player-branch and Resolution options may contain an optional `conditions` list
using the same grammar. It is checked only for the selected option, inside the
response transaction; final success also rechecks earlier selected options whose
effects are held. Failure checks only its own option, so decline need not afford
an accept-only contribution. Missing fields in old snapshots stay absent. Admins
can edit these conditions through the branch and Trigger option editors; `none`
clears the list. Definition/source snapshots remain immutable after acceptance.
Do not classify a deduction by its resource name or target alone.
See the campaign [economic inventory](Games/Third-Svitova-Burya-1910/OPEN_QUESTIONS.md#economic-inventory-and-explicit-payment-authoring)
for approved penalties and unresolved historical losses.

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
capability, a finite multiplier and country conditions; no schedule. Construction
cost multipliers allow explicit zero; other capabilities require positive values.
Effective multipliers remain separate from base values. Use authorized Admin
workflows; inspect the normalizers for exact current fields rather than copying
an entire schema from documentation.

Building purchases follow the approved **G3b / Q1 Option B** policy. Base prices
and global/static/conditional/active Spirit construction multipliers must be
finite and nonnegative. Explicit zero supports free construction. The live WT
increment is added to the base before multiplying, so a zero base with WT +50
still costs 50 at neutral multipliers. A zero applicable multiplier makes that
purchase free. Ordinary positive prices retain the existing float operation
order and round upward per building; any mathematically positive result costs
at least 1 finance. Positive products entering the subnormal range use exact
binary fractions through the remaining calculation, including recovery by later
large factors. Nonfinite inputs or overflowing intermediate/final values make
the purchase unavailable.

The country keyboard and transactional service use the same pricing policy;
execution recalculates current conditions, Spirits and WT under the database
lock. Invalid pricing rejects without writing, changing balances or producing
facts/occurrences. Malformed legacy construction modifier definitions are retained
for validation rather than silently dropped or repaired. No historical records
are migrated. Successful explicit free purchases retain quantity, ownership,
disabled-resource and global/country cap checks, construction facts and Triggers;
a zero debit creates no money-change fact.

## One-time bootstrap

The configured dataset `svitova-burya-1910:v1` contains **18 countries, 202
Decisions, 38 Spirits (36 dossier Spirits plus two recurring unique mechanics),
17 Triggers and 10 Deals**. A bundle accepts country templates with full goals,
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
[OPERATIONS](OPERATIONS.md). Template generation never performs that operation.

## Save and reload boundaries

`Database` snapshots isolate readers; its RLock covers mutation/save and batches.
`JsonStore` dumps, flushes/fsyncs and atomically replaces the local file. Save
failure preserves the old state. Load normalization preserves supported legacy
formats/defaults, ownership and unknown extensions, validates invariants, and
performs no gameplay dispatch. Local state is authoritative; optional R2 restore
and background latest-snapshot convergence are detailed in OPERATIONS.

G10a [durable WT capture](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) saves eligible
new WT facts and pending notification intents in the same local replacement as
gameplay. Nested batches and `defer_sync=True` retain an unsaved baseline: only the
outer flush projects final reconciled facts. A later ordinary or compatibility
finalizer includes pending gameplay; a failure at that boundary rolls back unsaved
state. Raw `_write` rejects unfinalized gameplay without losing it. Passive/load
writes without pending gameplay never create notices. Unflushed state
cannot be overwritten by replacement or activation.

Each notification capture family requires explicit internal SysAdmin maintenance activation,
bound to the target path/mode and expected instance/cutover. Legacy absence stays disabled;
load creates no cutover/backlog. Supported identities survive restart/export.
Malformed/unsupported extensions are preserved inert with diagnostics and block
eligible capture until explicit resolution, without changing event-fact/receipt schemas.
Normal/Testing/Showcase modes are bound before load. Ordinary replacements archive
both incoming and existing notification state, allocate a fresh disabled target
instance and require new activation, even with `event_mode="preserve"`. Existing
archives and unknown imported root fields survive. This is not an exact-instance
disaster-restore API; that remains future explicit maintenance. Existing Normal R2
snapshot restore/mirroring semantics are unchanged and provide no acknowledgement
ledger. [G10b1 transport persistence](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md)
accepts pending/claimed/retry_wait/confirmed/permanent_failed/suspended/revoked/
quarantined with strict lease/attempt/evidence/audit validation. Internal finite
CAS operations modify only the addressed transport row, under the aggregate lock,
validate and atomically save before publishing. They reject active/unflushed
gameplay and never call the gameplay pipeline. Reload and ordinary import/archive
preserve all supported delivery states and compatible unknown fields.
[G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) implements the private sender,
scheduler and runtime/process fences. Production composition acquires a local
`flock` on `.bot-instance.lock` in the storage directory before database load or
remote restore, covering all modes/backups as one ownership domain. Never unlink
this file while a process may own it. OS descriptor closure releases ownership;
independent hosts/Heroku instances remain unsupported. Standalone hermetic
Database usage remains available; operational writers must use exclusive ownership.
Runtime-bound controller/registration/country identity losses revoke historical
recipient rows in the same atomic save, including deletion/recreation or removal/
re-addition inside a batch. Synchronous conflicting mutations fail before saving
when a request is live. Imports still archive and disable; retries never backfill
or reapply gameplay. No database has been activated by this implementation.

[G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) extends the same compatible version 1
extension with an independent `production` cutover and country/move groups of final
production facts. [G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) adds delivery through
the existing worker; it changes no schema, capture or migration behavior. Pending Pa
records can use their explicit production marker, without a WT cutover or new
activation side effect. Transport transitions preserve content/facts/recipients;
confirmed records remain terminal, and inactive/imported queues remain dormant.
[G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) adds optional `cutovers.trigger` and
`family = trigger` under the same version 1 extension. Groups retain exact applied
occurrence facts and minimal verified source metadata. Explicit activation remains
prospective and per family/mode; import archives/disables Trigger state too.
[G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) admits Trigger records to the shared
worker without a schema change or new marker. Content remains immutable; current
source visibility can reduce Spirit attribution at delivery time.
[G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md) adds optional `cutovers.resolution`
and `family = resolution`, capturing only final non-Decision terminal resource
facts after exact accepted-path verification. Public Decision-classified outcomes
are excluded. Resolution source ID/revision identify the terminal Resolution itself;
metadata contains only generic attribution, origin kind and null label/Spirit.
Independent child Trigger effects keep their own family. The delivery allowlist
now includes WT/production/Trigger/Resolution through
[G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md). This delivery upgrade adds no
schema/marker or capture change: existing pending Resolution content uses its
established cutover, current ownership and shared transport/runtime fences.
The same prospective activation, atomic rollback, frozen recipients and import/mode
isolation apply without a load migration or historical backfill.

`RuntimeDatabaseManager` always starts with Normal. Confirmed SysAdmin switch
publishes one active DB to all handlers, RuntimeConfig and i18n; clears sessions
and caches; changes generation; invalidates stale callbacks and trade timers.
Second-resolution Telegram timestamps can expire messages from the switch second;
reopen the menu or `/start`.

The three runtime modes, pristine sources, independent reset backups and active
import/export routing are specified in the storage table above. All are independent
on a retained local disk; sandbox state requires private exports to survive an
ephemeral filesystem replacement. Audit metadata identifies the active mode.

### Italy Futurism deadline (R5.1)

Fresh campaigns include `italy-futurism-deadline` (revision 1), an enabled
`opening_move` Trigger for Italy at move 5. Its structured `decision.not_used`
predicate binds number 7 to `italy-decision-07`, independent of name/revision.
Retained uses of that exact ID suppress the consequence, including after edits
or deletion; legacy number-only counts and another identity at number 7 remain
separate under the existing history contract. Selection is not consumption.
The ordinary effects deduct 1 `factories` and 15 `happiness`, both explicitly
`clamp_at_zero: true`; immutable action snapshots retain requested amounts,
resource facts retain requested/applied deltas, and outcome receipts retain
actual before/after balances. Move 4 consumption precedes move 5 opening dispatch
in the same atomic transaction. Failed persistence rolls back both effects and occurrence state.
Occurrence snapshots remain immutable; reload and later moves do not replay an
opening, and adding a definition after move 5 does not catch up. The existing
bootstrap receipt is unchanged: this definition does not migrate installed
Normal/Testing campaigns. Decision 7’s move window, rewards and lifetime limit
are unchanged.
