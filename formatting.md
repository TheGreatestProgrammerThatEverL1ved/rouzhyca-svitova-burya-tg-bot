# Database formatting reference

This repository uses a JSON database stored at `data/database.json`. The format below documents persisted game structures and initialization safety metadata used by the bot.

The local file remains the primary human-readable persistence and export representation. When R2 is configured, the same JSON document is restored from and mirrored to `data/database.json`, optionally beneath `R2_PREFIX`; remote failures fall back to the local file without changing this format. Authorized Telegram admin workflows are the normal control plane for Scheduled Campaign Effects and Conditional Campaign Modifiers; manual JSON editing is not required for campaign setup.

## Conventions

- **IDs**: player/user IDs are stored as strings in object keys (e.g., `"players": {"12345": {...}}`).
- **Timestamps**: `created_at`, `expires_at`, `started_at`, `ended_at`, `broadcasted_at` are Unix epoch seconds (float).
- **Resources**: base resources include `money`, `happiness`, `factories`, `military_factories`, `shipyards`, `divisions`, `ships`, `steel`, `oil`, but extra keys are allowed.
- **Extensions**: normalization and round trips preserve unknown top-level, country, resource, global, and locale keys.
- **Conditions** (control decisions, Scheduled Campaign Effects, and Conditional Campaign Modifiers):
  - Operators: `>=`, `<=`, `==`, `!=`, `>`, `<`
  - Country-scoped conditions may use local resource names, `global.<name>`, `<country>.<resource>`, `at war`, or `at war with <country>`.
  - Global Scheduled Campaign Effects accept only comparisons whose nonnumeric operands are `global.<name>` references.
  - Resource names are case-insensitive; spaces/hyphens normalize to underscores.

---

## Top-level structure

```json
{
  "countries": {},
  "players": {},
  "trades": {},
  "global_variables": {},
  "sequence": {},
  "admins": [],
  "sysadmins": [],
  "tradable_resources": [],
  "settings": {},
  "trade_history": [],
  "deal_purchases": {},
  "resource_caps": {},
  "control_decisions": {},
  "control_decision_choices": {},
  "control_decision_history": {},
  "scheduled_campaign_effects": [],
  "campaign_modifiers": [],
  "wars": {},
  "text_overrides": {},
  "locale_overrides": {},
  "seed_metadata": {},
  "campaign_bootstrap_receipt": {"dataset_id": "my-campaign:v1"},
  "campaign_state_seen": true
}
```

***

## Campaign initialization metadata (optional top-level keys)

`campaign_bootstrap_receipt` identifies the one-time installed dataset. Its only
field is `dataset_id`, the installed bootstrap bundle's stable nonempty identifier.
Definitions and receipt are saved atomically. A matching receipt makes
later initialization a no-op, preserving edits and deletions; a different dataset
ID does not replace or append campaign data. The receipt is absent before a bundle
is installed, including in ordinary legacy campaigns.

`campaign_state_seen: true` is a safety/evidence guard retained when campaign state
is observed on load or commit without a bootstrap receipt. It prevents deleting
the last country from making an observed legacy campaign eligible for bootstrap.
It is not a gameplay mechanic. Neither key should be manually used as political
or game state, or cleared to reset a campaign. See
[CAMPAIGN_BOOTSTRAP.md](docs/configuration/CAMPAIGN_BOOTSTRAP.md) for intentional
fresh-storage setup.

***

## `countries` (map: country name → country record)

```json
"countries": {
  "CountryName": {
    "name": "CountryName",
    "flag": "🏳️",
    "resources": { "money": 0, "steel": 0, "...": 0 },
    "description": "Markdown text",
    "extra_resources": { "aluminum": 5 },
    "disabled_resources": ["oil"],
    "deals": [
      {
        "id": "steel-export",
        "label": "Steel export",
        "resource": "steel",
        "price_per_unit": 20,
        "max_per_move": 5
      }
    ],
    "modifiers": {
      "factory_production": 1.0,
      "military_factory_production": 1.0,
      "shipyard_production": 1.0,
      "division_cap_multiplier": 1.0,
      "ship_cap_multiplier": 1.0,
      "factory_cost_multiplier": 1.0,
      "military_factory_cost_multiplier": 1.0,
      "shipyard_cost_multiplier": 1.0
    },
    "national_goal": "Text",
    "players": [11111111, 22222222]
  }
}
```

Notes:

* `resources` is the primary resource map.
* `extra_resources` holds non-base resources.
* `disabled_resources` hides selected resources from UI flows and ignores them in production.
* `players` is a list of player IDs assigned to the country.
* `deals` lists per-country deals for players to purchase resources.
* `modifiers` contains static/base country multipliers. The supported canonical keys are `factory_production`, `military_factory_production`, `shipyard_production`, `division_cap_multiplier`, `ship_cap_multiplier`, `factory_cost_multiplier`, `military_factory_cost_multiplier`, and `shipyard_cost_multiplier`.
* Persisted `income_multiplier` is a compatibility alias for `factory_production` only. `factory_production` wins when both keys exist. Unknown legacy modifier keys may remain preserved in JSON, but they are inert and are not presented as supported capabilities.

Deals normalize the legacy `resource` / `price_per_unit` form to fixed ordinary
`inputs` and `outputs` bundles. A separate optional `cap_exempt_outputs` bundle
grants only `divisions` and `ships` into the existing `cap_exempt` military pool:

```json
{
  "id": "military-exchange",
  "label": "Military exchange",
  "inputs": {"happiness": 20, "money": 100},
  "outputs": {},
  "cap_exempt_outputs": {"divisions": 20},
  "max_per_move": 0,
  "revision": 1
}
```

Every bundle amount is a positive integer. Inputs must be nonempty and spend
ordinary balances only. At least one output pool must be nonempty; `outputs` may
be omitted for an exempt-only Deal. Empty exempt output bundles are omitted from
persisted definitions, keeping ordinary Deal records unchanged. Quantity scales
all bundles; `max_per_move: 0` means unlimited. A failed limit, affordability or
regular-output cap check rejects the whole purchase without costs, gains, counts
or facts. Exempt gains bypass regular military caps. Successful changes emit
`deal_purchase` facts with separate `regular` and `cap_exempt` pools; exempt
requested and applied deltas equal the configured amount times quantity.

Admin **Add exchange** accepts
`money:100, happiness:20 -> cap-exempt: divisions:20`. To combine pools, use
`money:100 -> oil:1 ; cap-exempt: ships:5`. The existing editor, Help and purchase
summaries show exempt units explicitly. Deals do not make those units tradable.

***

## `players` (map: user_id string → player record)

```json
"players": {
  "11111111": {
    "user_id": 11111111,
    "name": "Alice Example",
    "username": "alice", 
    "country": "CountryName",
    "language": "en"
  }
}
```

Notes:

* `username` is optional.
* `country` is optional/nullable.

***

## `trades` (map: trade_id → trade record)

```json
"trades": {
  "1": {
    "trade_id": "1",
    "from_country": "A",
    "to_country": "B",
    "offer_from": { "steel": 5, "money": 100 },
    "offer_to": { "oil": 3 },
    "signatures": {
      "A": { "11111111": true },
      "B": { "22222222": false }
    },
    "created_at": 1710000000.0,
    "expires_at": 1710003600.0,
    "trade_type": "standard", 
    "notifications": [{ "chat_id": 11111111, "message_id": 1001 }],
    "broadcasted_at": 1710001000.0
  }
}
```

`trade_type` values:

* `silent` (default)
* `standard`
* `peace`

***

## `trade_history` (list of trade records)

A historical archive of trades with the **same schema** as `trades`.

***

## `deal_purchases`

Tracks country deal purchases per move.

```json
"deal_purchases": {
  "CountryName": {
    "3": {
      "steel-export": 2
    }
  }
}
```

* Keys are country names, then move numbers (as strings), then deal IDs.
* Values are total units purchased for that move.

***

## `global_variables`

```json
"global_variables": {
  "tension": 0,
  "move_number": 1,
  "custom_variable": 42
}
```

***

## `scheduled_campaign_effects`

Scheduled Campaign Effects apply integer resource or global-variable deltas on a move schedule. They are normally created and managed through the authorized **Scheduled effects** Telegram workflow.

```json
"scheduled_campaign_effects": [
  {
    "id": "quarterly-aid",
    "name": "Quarterly aid",
    "enabled": true,
    "scope": "country",
    "target_mode": "selected",
    "target_countries": ["CountryName", "OtherCountry"],
    "start_move": 2,
    "end_move": 8,
    "every_moves": 2,
    "conditions": ["money < 500", "global.tension >= 2"],
    "resource_changes": { "money": 100 },
    "global_changes": {}
  },
  {
    "id": "tension-rise",
    "name": "Tension rise",
    "enabled": true,
    "scope": "global",
    "target_mode": null,
    "target_countries": [],
    "start_move": 1,
    "end_move": null,
    "every_moves": 1,
    "conditions": ["global.tension < 10"],
    "resource_changes": {},
    "global_changes": { "tension": 1 }
  }
]
```

* `id` is a nonempty stable identifier (up to 64 characters); admin-created entries use UUIDs. `name` is nonempty and at most 200 characters. `enabled` is boolean.
* `scope` is `country` or `global`. Country effects contain nonzero integer `resource_changes` and no `global_changes`; global effects contain nonzero integer `global_changes` and no `resource_changes`. A global effect cannot change `move_number`.
* Country `target_mode` is `one`, `selected`, or `all`. `one` requires exactly one target, `selected` requires at least one, and `all` requires an empty `target_countries` list. Global effects use `target_mode: null` and an empty target list.
* `start_move` and `every_moves` are integers of at least 1. `end_move` is `null` or an integer no earlier than `start_move`; both endpoints are inclusive.
* `conditions` uses the condition vocabulary documented above. Country effects may use all country-scoped forms. Global effects may use only numeric and `global.<name>` comparison operands.

***

## `campaign_modifiers`

Conditional Campaign Modifiers multiply one supported calculation capability while their country-scoped conditions pass. They are normally created and managed through the authorized **Conditional modifiers** Telegram workflow.

```json
"campaign_modifiers": [
  {
    "id": "high-morale-production",
    "name": "High-morale production",
    "enabled": true,
    "target_mode": "all",
    "target_countries": [],
    "modifier_key": "factory_production",
    "multiplier": 2.0,
    "conditions": ["happiness >= 100"]
  }
]
```

* `id` is a nonempty stable identifier (up to 64 characters); admin-created entries use UUIDs. `name` is nonempty and at most 200 characters. `enabled` is boolean.
* `target_mode` is `one`, `selected`, or `all`, with the same `target_countries` cardinality rules as country Scheduled Campaign Effects.
* `modifier_key` must be one of `factory_production`, `military_factory_production`, `shipyard_production`, `division_cap_multiplier`, `ship_cap_multiplier`, `factory_cost_multiplier`, `military_factory_cost_multiplier`, or `shipyard_cost_multiplier`. The static compatibility alias `income_multiplier` is not a valid Campaign Modifier key.
* `multiplier` is a positive finite number. `conditions` uses the country-scoped condition vocabulary documented above. Campaign Modifiers do not have schedules.

### Static modifiers, Scheduled Effects, and Campaign Modifiers

| Mechanic | Stored at | Behavior | Normal control plane |
| --- | --- | --- | --- |
| Static/base country modifier | `countries.<name>.modifiers` | Always forms the base multiplier for a supported calculation | **Base country modifiers** admin workflow or stable seed configuration |
| Scheduled Campaign Effect | `scheduled_campaign_effects` | Applies resource or global-variable deltas on eligible moves | **Scheduled effects** admin workflow |
| Conditional Campaign Modifier | `campaign_modifiers` | Transiently multiplies a supported calculation while conditions pass; it is not written into the static modifier map | **Conditional modifiers** admin workflow |

***

## `sequence`

```json
"sequence": { "trade_id": 1 }
```

***

## `admins` / `sysadmins`

```json
"admins": [11111111],
"sysadmins": [99999999]
```

***

## `tradable_resources`

```json
"tradable_resources": ["money", "steel", "oil", "divisions", "ships"]
```

***

## `settings`

```json
"settings": {
  "registration_password": "secret",
  "registration_password_required": true,
  "enable_i18n": false,
  "default_language": "en",
  "pending_trade_broadcasts": [
    { "...trade record..." }
  ]
}
```

`pending_trade_broadcasts` entries are trade records (same format as `trades`).

`registration_password_required` controls whether unregistered users must supply the persisted registration password. Environment configuration can bootstrap the password, while the persisted setting remains mutable at runtime.

***

## `resource_caps`

```json
"resource_caps": {
  "divisions": {
    "min": 0,
    "max": 200,
    "per_resource": { "steel": 2.0 }
  },
  "ships": {
    "max": 50,
    "per_resource": { "oil": 1.5 }
  }
}
```

Notes:

* `min`/`max` are optional.
* `per_resource` is a map of base resource → ratio (float).
* Legacy keys like `divisions_per_steel` or `ships_per_oil` are normalized to `per_resource` on load.

***

## `control_decisions`

```json
"control_decisions": {
  "CountryName": [
    {
      "number": 1,
      "name": "Mobilize factories",
      "description": "Increase production.",
      "enabled": true,
      "max_uses": 1,
      "resource_changes": { "military_factories": 1 },
      "global_changes": { "tension": 1 },
      "country_resource_changes": {
        "OtherCountry": { "oil": -2 }
      },
      "conditions": [
        "factories >= 3",
        "global.tension >= 2",
        "at war with OtherCountry"
      ]
    }
  ]
}
```

* `max_uses = 0` means unlimited.
* `conditions` are evaluated per country.

***

## `control_decision_choices`

```json
"control_decision_choices": {
  "CountryName": { "number": 1, "move": 3 }
}
```

***

## `control_decision_history`

```json
"control_decision_history": {
  "CountryName": { "1": 2, "3": 1 }
}
```

***

## `wars`

```json
"wars": {
  "A|B": {
    "countries": ["A", "B"],
    "started_at": 1710000000.0,
    "ended_at": null,
    "started_by": 11111111,
    "ended_by": null,
    "start_decisions": { "A": { "number": 1, "move": 3 } },
    "end_decisions": {},
    "end_reason": null,
    "end_metadata": {}
  }
}
```

***

## `text_overrides` and `locale_overrides`

```json
"text_overrides": {
  "en": {
    "menu": {
      "trades": "🔁 Trades (custom)"
    }
  }
},
"locale_overrides": {
  "uk": {
    "menu": {
      "trades": "🔁 Угоди (custom)"
    }
  }
}
```

* Structure: `language → context → key → string`

***

## `seed_metadata`

Used to track seeded globals/settings:

```json
"seed_metadata": {
  "global_variables": { "tension": 0, "move_number": 1 },
  "settings": { "registration_password": "secret" }
}
```
