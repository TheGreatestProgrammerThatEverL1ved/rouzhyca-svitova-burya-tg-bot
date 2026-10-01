# Phase 9 — production initialization HOLD

Checkpoint: `13b9764b8b1e4ebc0ec5c6eaa84e54654f3185d8`.
The country fixed-cap prerequisite and Greece lifecycle are independently accepted.
This HOLD is a newly verified **production initialization boundary**, not a
reopening of those accepted gameplay primitives. Production import remains 0/18.

## Required safety gate

The current Phase 9 user task explicitly says:

> If seeding/import semantics around “first campaign initialization vs existing campaign” are not already safe enough for a real 18-country production definition, stop and HOLD rather than silently resetting live data.

It also requires that initialization create all 18 entries, remain idempotent,
and avoid unexpectedly restoring Admin-removed/edited runtime policy.
That combination is not satisfied by the current startup seed path.

## Authoritative repository evidence

| Boundary | Current behavior and consequence |
| --- | --- |
| `bot/main.py:build_application` | Calls `RuntimeConfig.initialise`, then `initialise_from_config` on every startup. |
| `bot/database.py:_requires_initialisation` | A missing configured seed country triggers initialization regardless of current move, other countries or prior successful country seeding. |
| `bot/database.py:initialise_from_config` | Adds every missing seed country. There is no country/campaign initialization receipt or tombstone distinguishing never created from deliberately deleted. |
| `bot/database.py:delete_country` | Removes the country and related ownership/trades/wars; does not record a seed suppression marker. A subsequent startup recreates the seed with original policy. |
| `bot/config.py:CountryConfig` / `BotConfig` | Config has country resources, caps, Deals and modifiers, but no declared national goal, starting exempt pools or campaign Decision/Spirit/Trigger collections. Pydantic ignores those extra input fields. |
| `bot/database.py:country_record_from_template` | Assigns zero exempt pools and gets a national goal from a template dictionary whose model has already dropped the field; cannot create complete campaign definitions. |
| `bot/database_schema.py:DatabaseNormalizer` | Preserves separate persisted Decision, Spirit and Trigger collections. Normalization does not import config definitions or create a first-campaign receipt. |
| `bot/application/triggers.py:TriggerService.initialize_campaign` | Explicit authorized opening-move-1 fact/dispatch only; does not load country/Decision/Spirit/Trigger definitions. Its move-1 fact is not a dataset-import receipt. |
| `README.md`, `example_database.json`, `Procfile` | Manual copying of the executable sample is documented; the normal process is `python -m bot.main`. No alternative automatic, complete campaign import boundary was found. Replacing an existing database with a seed snapshot would reset runtime state. |

Existing-country policy edits **are** preserved; ordinary repeat seeding is
idempotent. The problem is first-campaign identity and absent entries, not wholesale
startup overwrite. No live reset was attempted. No new country mechanic was
classified manual, and no missing gameplay primitive is claimed by this finding.

## Hermetic reproduction

Run from the repository root. This uses only a temporary path and an explicitly
disabled remote mirror; no Telegram, dotenv/config loader or active DB is used.

```sh
.venv/bin/python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from bot.config import BotConfig, CountryConfig
from bot.database import Database, initialise_from_config

with TemporaryDirectory(prefix='phase9-seed-safety-') as directory:
    db = Database(path=Path(directory) / 'database.json', remote_mirror=None)
    config = BotConfig(bot_token='offline-test', countries=[CountryConfig(
        name='Seedland', flag='🏳️', resources={'money': 100},
        resource_caps={'steel': {'max': 85}}, can_trade=False,
    )], seed_countries=['Seedland'])
    initialise_from_config(config, db)
    initial = db.snapshot()
    initialise_from_config(config, db)
    assert db.snapshot() == initial
    db.update(lambda state: state['countries']['Seedland'].update(
        resource_caps={}, can_trade=True))
    initialise_from_config(config, db)
    assert db.snapshot()['countries']['Seedland']['resource_caps'] == {}
    assert db.snapshot()['countries']['Seedland']['can_trade'] is True

    db.delete_country('Seedland')
    db = Database(path=db.path, remote_mirror=None)
    assert 'Seedland' not in db.snapshot()['countries']
    initialise_from_config(config, db)
    restored = db.snapshot()['countries']['Seedland']
    assert restored['resource_caps'] == {'steel': {'max': 85}}
    assert restored['can_trade'] is False
    print('Deleted seed recreated with original policy after reload/startup')

    db.delete_country('Seedland')
    db.create_country('Existing campaign', {
        'name': 'Existing campaign', 'resources': {'money': 321}})
    db.update(lambda state: state['global_variables'].update(move_number=7))
    initialise_from_config(config, db)
    assert set(db.snapshot()['countries']) == {'Existing campaign', 'Seedland'}
    print('Seed added to unrelated existing move-7 campaign')

    parsed = BotConfig(bot_token='offline-test', countries=[dict(
        name='Dossier', flag='🏳️', resources={}, national_goal='Full goal',
        cap_exempt={'divisions': 30, 'ships': 0})], seed_countries=['Dossier'],
        control_decisions={'Dossier': []}, spirits={}, trigger_definitions={})
    assert not hasattr(parsed.countries[0], 'national_goal')
    assert not hasattr(parsed.countries[0], 'cap_exempt')
    assert not hasattr(parsed, 'control_decisions')
    assert not hasattr(parsed, 'spirits')
    assert not hasattr(parsed, 'trigger_definitions')
    print('Complete campaign fields are dropped by config models')
PY
```

All assertions completed successfully against the accepted checkpoint. Existing
startup/persistence/caps/ownership/runtime tests: 91 passed in 1.18s.
Full hermetic baseline: 1090 passed in 16.98s. These prove the accepted baseline
and the observed safety gap, not a passing import. No Phase 9 imported-definition
simulation/rendering/source-completeness gates have run because there is no dataset.

## Concrete prerequisite proposed for authorization

Add one bounded, generic **first-campaign bootstrap** capability at the existing
config/database boundary, before resuming the full data import:

- Carry complete initial country goals/exempt pools and the actual persisted
  Decision/Spirit/Trigger definitions in human-readable checked-in configuration.
  Reuse their accepted validators and normalizers; add no gameplay executor or
  country-specific Python.
- Distinguish a fresh campaign from any existing campaign using persisted evidence.
  Bootstrap only a genuinely fresh state; install the full definition bundle and
  a durable dataset receipt atomically. Runtime settings/bootstrap roles alone
  must not prevent ordinary fresh initialization.
- A receipt makes later startup a no-op for dataset definitions, including when
  an Admin removed/edited them. Never refill a removed definition, recreate a
  deleted campaign country, or append the 1910 dataset to an existing campaign.
- Preserve the existing legacy optional seed semantics for configurations that
  do not opt into full campaign bootstrap. Do not change an accepted legacy
  caller's behavior as a side effect of the 1910 import.
- Test fresh initialization, existing campaign refusal/no-op, reload/reload,
  Admin removal/edit preservation, invalid bundle rollback, failed-save retry,
  duplicate startup and no gameplay gains from import. Keep explicit move-1
  opening dispatch consistent with accepted Phase 8 semantics.

A manual classification cannot satisfy production initialization. Manual copying
of a full database cannot meet the requested automatic production path, and
unconditionally replacing a runtime snapshot would be unsafe. The proposed
bootstrap changes initialization policy and therefore requires the decision at
the explicit HOLD boundary before implementation. No proposed code is implemented.

After separate validation/acceptance of this prerequisite, resume the original
18/18 import and its complete source, persistence, behavior, UX and regression
matrix. Do not proceed to Phase 10 or later program work.
