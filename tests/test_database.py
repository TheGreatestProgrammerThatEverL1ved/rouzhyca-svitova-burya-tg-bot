import importlib
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
database_module = importlib.import_module("bot.database")

Database = database_module.Database
initialise_from_config = database_module.initialise_from_config

BotConfig = config_module.BotConfig
CountryConfig = config_module.CountryConfig
CountryModifiers = config_module.CountryModifiers
PlayerSeed = config_module.PlayerSeed


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    return Database(path=tmp_path / "database.json")


def test_delete_country_purges_related_trades(db: Database) -> None:
    def seed(data):
        data["countries"].update({"A": {}, "B": {}})
        data["players"]["1"] = {"user_id": 1, "countries": ["A"], "registered": True}
        data["players"]["2"] = {"user_id": 2, "countries": ["B"], "registered": True}
        data["trades"].update(
            {
                "t1": {"from_country": "A", "to_country": "B"},
                "t2": {"from_country": "B", "to_country": "A"},
                "t3": {"from_country": "B", "to_country": "C"},
            }
        )

    db.update(seed)

    db.delete_country("A")

    snapshot = db.snapshot()

    assert "A" not in snapshot["countries"]
    assert snapshot["players"]["1"]["countries"] == []
    assert set(snapshot["trades"].keys()) == {"t3"}


def test_unassign_player_retains_entry(db: Database) -> None:
    db.create_country("A", {"name": "A", "players": []})
    db.assign_player(1, "A")

    db.unassign_player(1)

    snapshot = db.snapshot()
    assert snapshot["players"]["1"]["countries"] == []
    assert 1 not in snapshot["countries"].get("A", {}).get("players", [])


def test_register_player_creates_entry(db: Database) -> None:
    db.register_player(10, name="Test User")

    snapshot = db.snapshot()
    assert snapshot["players"]["10"]["user_id"] == 10
    assert snapshot["players"]["10"].get("name") == "Test User"
    assert "country" not in snapshot["players"]["10"]


def test_register_player_preserves_existing_country(db: Database) -> None:
    def seed(data):
        data["countries"]["Example"] = {"players": [10]}
        data["players"]["10"] = {
            "user_id": 10,
            "countries": ["Example"],
            "registered": True,
            "name": "Old",
        }

    db.update(seed)

    db.register_player(10, name="New Name")

    snapshot = db.snapshot()
    assert snapshot["players"]["10"]["countries"] == ["Example"]
    assert snapshot["players"]["10"]["name"] == "New Name"
    assert 10 in snapshot["countries"]["Example"].get("players", [])


def test_initialise_database_seeds_missing_entries(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    db = Database(path=db_path)

    config = BotConfig(
        bot_token="token",
        admins=[],
        countries=[
            CountryConfig(
                name="Seedland",
                flag="🏳️",
                resources={"money": 100},
                modifiers=CountryModifiers(
                    factory_production=1.1,
                    military_factory_production=1.2,
                    shipyard_production=0.9,
                ),
            )
        ],
        seed_countries=["Seedland"],
        seed_players=[PlayerSeed(user_id=1, name="Alice", country="Seedland")],
        seed_global_variables={"tension": 5},
    )

    initialise_from_config(config, db)

    snapshot = db.snapshot()
    assert "Seedland" in snapshot["countries"]
    assert snapshot["countries"]["Seedland"]["flag"] == "🏳️"
    assert snapshot["countries"]["Seedland"]["modifiers"] == {
        "factory_production": 1.1,
        "military_factory_production": 1.2,
        "shipyard_production": 0.9,
        "division_cap_multiplier": 1.0,
        "ship_cap_multiplier": 1.0,
        "factory_cost_multiplier": 1.0,
        "military_factory_cost_multiplier": 1.0,
        "shipyard_cost_multiplier": 1.0,
    }
    assert snapshot["countries"]["Seedland"]["players"] == [1]
    assert snapshot["players"]["1"]["countries"] == ["Seedland"]
    assert snapshot["players"]["1"]["name"] == "Alice"
    assert snapshot["global_variables"]["tension"] == 5


def test_initialise_database_preserves_existing_values(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    db = Database(path=db_path)

    def seed(data):
        data["countries"]["Seedland"] = {
            "name": "Seedland",
            "flag": "🏴",
            "resources": {"money": 500},
            "extra_resources": {},
            "disabled_resources": [],
            "modifiers": {"factory_production": 2.0},
            "players": [1],
        }
        data["players"]["1"] = {
            "user_id": 1,
            "countries": ["Seedland"],
            "registered": True,
            "name": "Custom",
        }
        data["global_variables"]["tension"] = 3

    db.update(seed)

    config = BotConfig(
        bot_token="token",
        admins=[],
        countries=[
            CountryConfig(
                name="Seedland",
                flag="🏳️",
                resources={"money": 100},
            )
        ],
        seed_countries=["Seedland"],
        seed_players=[PlayerSeed(user_id=1, name="Alice", country="Seedland")],
        seed_global_variables={"tension": 5},
    )

    initialise_from_config(config, db)

    snapshot = db.snapshot()
    assert snapshot["countries"]["Seedland"]["flag"] == "🏴"
    assert snapshot["countries"]["Seedland"]["players"] == [1]
    assert snapshot["players"]["1"]["name"] == "Custom"
    assert snapshot["players"]["1"]["countries"] == ["Seedland"]
    assert snapshot["global_variables"]["tension"] == 3


def test_initialise_database_seeds_registration_password(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    db = Database(path=db_path)

    config = BotConfig(
        bot_token="token",
        admins=[],
        registration_password="Secret",
        countries=[],
        seed_countries=[],
        seed_players=[],
        seed_global_variables={},
    )

    initialise_from_config(config, db)

    snapshot = db.snapshot()
    assert snapshot.get("settings", {}).get("registration_password") == "Secret"


def test_example_database_has_safe_current_campaign_structure() -> None:
    example = json.loads((PROJECT_ROOT / "example_database.json").read_text())

    assert example["scheduled_campaign_effects"] == []
    assert example["campaign_modifiers"] == []
    assert example["settings"]["registration_password_required"] is True
    assert all(
        "country" not in player and isinstance(player.get("countries"), list)
        for player in example["players"].values()
    )


def test_database_preserves_legacy_campaign_fields_as_inert_data(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    legacy_rules = {
        "double_money_on_full_happiness": {
            "enabled": True,
            "modifiers": {"multiplier": 3.0},
        }
    }
    legacy_effects = [
        {
            "id": "legacy",
            "enabled": True,
            "per_resource": {"happiness": 0.1},
            "per_building": {"factories": 2.0},
        }
    ]
    db_path.write_text(
        json.dumps({"rules": legacy_rules, "passive_effects": legacy_effects})
    )

    snapshot = Database(path=db_path).snapshot()

    assert snapshot["rules"] == legacy_rules
    assert snapshot["passive_effects"] == legacy_effects


def test_database_migrates_legacy_registration_password(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    legacy = {
        "global_variables": {"registration_password": "Legacy"},
        "countries": {},
        "players": {},
        "trades": {},
        "sequence": {"trade_id": 1},
        "admins": [],
        "tradable_resources": [],
    }
    db_path.write_text(json.dumps(legacy))

    db = Database(path=db_path)

    snapshot = db.snapshot()
    assert snapshot.get("settings", {}).get("registration_password") == "Legacy"
    assert "registration_password" not in snapshot.get("global_variables", {})


def test_registration_password_persists_between_instances(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    db = Database(path=db_path)
    db.set_registration_password("Persisted")

    db2 = Database(path=db_path)
    snapshot = db2.snapshot()
    assert snapshot.get("settings", {}).get("registration_password") == "Persisted"


def test_get_player_language_defaults_to_config(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    db_path.write_text(
        json.dumps(
            {
                "players": {"1": {"user_id": 1, "name": "Test"}},
                "countries": {},
            }
        )
    )
    db = Database(path=db_path, default_language="uk")
    assert db.get_player_language(1) == "uk"
    snapshot = db.snapshot()
    assert snapshot["players"]["1"]["language"] == "uk"


def test_set_player_language_persists_choice(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    db = Database(path=db_path, default_language="en")
    db.register_player(5, name="User")
    stored = db.set_player_language(5, "uk")
    assert stored == "uk"
    assert db.get_player_language(5) == "uk"
    snapshot = db.snapshot()
    assert snapshot["players"]["5"]["language"] == "uk"


def test_set_player_language_ignores_unknown_player(tmp_path: Path) -> None:
    db_path = tmp_path / "database.json"
    db = Database(path=db_path, default_language="en")

    stored = db.set_player_language(999, "uk")

    assert stored == "en"
    snapshot = db.snapshot()
    assert "999" not in snapshot.get("players", {})
