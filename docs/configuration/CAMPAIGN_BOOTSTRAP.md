# One-time campaign bootstrap

`config.json` opts into `campaign_bootstrap` with the production dataset
`svitova-burya-1910:v1`: 18 countries/factions, 202 Decisions, 38 named Spirits
(36 dossier Spirits and two recurring unique mechanics), 14 Triggers and 9 Deals.
It installs only into fresh campaign storage; the checked-in configuration does
not replace an existing campaign. See the current Phase 9 acceptance status in
[STATUS](../tasks/1910-features/STATUS.md).

```json
{
  "campaign_bootstrap": {
    "dataset_id": "my-campaign:v1",
    "countries": [
      {
        "name": "Example",
        "flag": "🏳️",
        "description": "Full manual narrative",
        "national_goal": "Campaign goal",
        "resources": {"money": 100, "divisions": 10},
        "cap_exempt": {"divisions": 3, "ships": 0},
        "extra_resources": {},
        "disabled_resources": [],
        "can_trade": true,
        "resource_caps": {"steel": {"max": 85}},
        "deals": []
      }
    ],
    "control_decisions": {},
    "spirits": {},
    "trigger_definitions": {}
  }
}
```

Countries use `CountryConfig`, with raw field validation at the bootstrap boundary.
Only `name`, `flag`, `resources`, `description`, `national_goal`, `cap_exempt`,
`extra_resources`, `disabled_resources`, `can_trade`, `resource_caps`, `modifiers`
and `deals` are accepted. Unknown country, modifier and Deal fields fail before
legacy normalization can discard them, through both `BotConfig` and `load_config`;
the latter preserves an invalid bootstrap config file. Legacy country templates
and seeds retain their existing compatibility behavior.

Optional base `modifiers` must use the canonical supported modifier names;
`income_multiplier` is a legacy alias and is not accepted in bootstrap countries.
Omitted modifiers use `default_modifiers`. Deals retain both canonical
`inputs`/`outputs` and compatibility `resource`/`price_per_unit` formats, with
shared `id`, `label`, `max_per_move` and `revision` fields; formats cannot be mixed.
Canonical Deals also accept optional `cap_exempt_outputs`, a separate positive
integer bundle restricted to `divisions` and `ships`. Ordinary inputs are required;
at least one ordinary or exempt output is required. For exempt-only Deals,
`outputs` may be empty or omitted. See [Deal schema](../../formatting.md) for JSON
and Admin authoring examples. Unknown/typo fields, nonmilitary exempt keys and
malformed amounts fail validation before bootstrap. Legacy Deals keep their
existing format, and receipt/freshness behavior is unchanged.
Resource/currency names and description/national-goal text remain opaque data.
Country caps accept fixed min/max only.
Decisions are grouped by exact country name, with the persisted fields accepted
by the Admin authoring normalizer plus explicit stable `id` and positive
`revision`. Numbers must be positive and unique within a country; Decision IDs
must be unique across the bundle. Structured conditions, effects, branches,
approvals, target slots and resolution effects use the existing engine formats.
For a mandatory loss, a negative `add_resource` effect may opt into
`"clamp_at_zero": true`. It deducts the available amount and allows sibling
effects to continue, while recording both requested and applied losses. Without
this option, insufficient balances still reject the atomic action. Admins can
author it through the existing `effects: JSON` input; it is restricted to
negative resource additions, not assignments, globals or cap-exempt-only effects.
Spirits and Triggers are dictionaries keyed by their persisted `id`, carrying
complete persisted definitions including `revision`. See the small executable
[generic fixture](../../tests/fixtures/campaign_bootstrap.json) for all three
collections. It is test data, not a production campaign.

Do not combine this bundle with `seed_countries`, `seed_players` or
`seed_global_variables`; clear those collections when opting in. Legacy
`countries` are templates and are not imported in bundle mode. Without a bundle,
all legacy seeding behavior remains, including recreation of missing seeds.
Registration password and global cap defaults can still bootstrap fresh settings.

## Installation and receipt

Startup validates the entire bundle and its country/Decision/Spirit references,
then installs it through the existing atomic JSON save. The top-level database
receipt is `"campaign_bootstrap_receipt": {"dataset_id": "my-campaign:v1"}`.
Definitions and receipt commit together; save failure rolls back memory and
leaves the previous local file intact, so retry is safe. Normal asynchronous R2
mirroring retains its existing local-commit/convergence semantics.

A matching receipt makes later initialization a no-op, including after Admin
edits or deletions. Configuration is an initializer; persisted balances, caps,
access flags, definitions and policy become authoritative. Changing dataset ID
returns/logs `dataset_mismatch` without migration, replacement or append. An
existing campaign without a receipt returns/logs `existing_campaign` and imports
nothing. Successful installation returns `applied`; a matching receipt returns
`already_applied`.

Freshness uses persisted state, never file existence. Settings, roles, tradable
resources, global caps, translations and ordinary seed metadata are benign.
Countries, players, progression/nondefault globals, history, definitions,
occurrences, counters, effects, modifiers, wars, gameplay receipts, nondefault
sequences and incomplete ledger coverage block bootstrap. Unknown nonempty schema
extensions also block it. `campaign_state_seen: true` retains campaign evidence
when a legacy campaign is observed on load or commit, even if its last country
is subsequently deleted. It is a safety/evidence guard, not a gameplay mechanic.
Neither it nor the dataset receipt should be manually used as political or game state.
Historical snapshots that already lost all evidence cannot be reconstructed;
bootstrap never guesses missing history from timestamps.

Bootstrap emits no gameplay facts and does not open move 1. Use the existing
explicit Admin campaign initialization (`TriggerService.initialize_campaign`)
for the opening action after installation.

Counter Triggers receive the same empty progress/cutover records as Admin
authoring, atomically with definitions and receipt. Reload/startup does not reset
their progress or count bootstrap resources as gains/construction/trades.

World War is available in Admin Global Variables and conditions as
`global.world_war == 0` / `== 1`. It remains a separate Admin-controlled 0/1 flag,
independent of tension. Its existing top-level persisted field remains canonical;
the Global Variables view does not duplicate it or require campaign migration.

## Intentionally starting a fresh campaign

Stop the bot and archive the full existing database, including its receipt and
history. Provision an intentionally empty campaign storage location: both the
local JSON location and the configured R2 database key/prefix must be empty (or
use a separate R2 prefix for the new campaign), otherwise startup restores the old
campaign. Configure and validate the new bundle, then start the bot normally.
This is an operator-controlled campaign reset, not a dataset-ID upgrade. Deleting
countries or changing the checked-in ID alone never resets an existing campaign.
No running campaign is reset by this feature.
