# Database formatting reference

This repository uses a JSON database stored at `data/database.json`. The format below covers **all keys and nested structures** used by the bot.

The local file remains the primary, human-editable representation. When R2 is configured, the same JSON document is restored from and mirrored to `data/database.json`, optionally beneath `R2_PREFIX`; remote failures fall back to the local file without changing this format.

## Conventions
- **IDs**: player/user IDs are stored as strings in object keys (e.g., `"players": {"12345": {...}}`).
- **Timestamps**: `created_at`, `expires_at`, `started_at`, `ended_at`, `broadcasted_at` are Unix epoch seconds (float).
- **Resources**: base resources include `money`, `happiness`, `factories`, `military_factories`, `shipyards`, `divisions`, `ships`, `steel`, `oil`, but extra keys are allowed.
- **Extensions**: normalization and round trips preserve unknown top-level, country, resource, global, and locale keys.
- **Conditions** (control decisions):
  - Operators: `>=`, `<=`, `==`, `!=`, `>`, `<`
  - Keywords: `at war`, `at war with <country>`
  - `global.<name>` references global variables.
  - `<country>.<resource>` references another country’s resources.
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
  "rules": {},
  "resource_caps": {},
  "passive_effects": [],
  "control_decisions": {},
  "control_decision_choices": {},
  "control_decision_history": {},
  "wars": {},
  "text_overrides": {},
  "locale_overrides": {},
  "seed_metadata": {}
}
```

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

## `rules`

```json
"rules": {
  "double_money_on_full_happiness": {
    "enabled": true,
    "modifiers": { "multiplier": 2 }
  }
}
```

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

## `passive_effects`

```json
"passive_effects": [
  {
    "id": "factory_wages",
    "enabled": true,
    "scope": "country",
    "countries": ["CountryName"],
    "interval": 1,
    "start_move": 1,
    "end_move": null,
    "resource_changes": { "money": -5 },
    "global_changes": {},
    "per_resource": {},
    "per_building": { "factories": 0.1 }
  }
]
```

* `scope` is `country` or `global`. A country effect can target every country or only the names in `countries`; a global effect applies only `global_changes`.
* `interval`, `start_move`, and optional `end_move` determine the moves on which the effect runs.
* Country `resource_changes` are direct deltas. Each `per_building` entry adds `int(current value × ratio)` back to the same named resource.
* `per_resource` is accepted, normalized, preserved, and editable for compatibility with existing JSON, but the current move resolver does not apply it.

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
