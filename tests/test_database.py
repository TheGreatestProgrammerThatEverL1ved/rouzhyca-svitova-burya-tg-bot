from importlib import util
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATABASE_PATH = PROJECT_ROOT / "bot" / "database.py"

spec = util.spec_from_file_location("bot.database", DATABASE_PATH)
assert spec and spec.loader
database_module = util.module_from_spec(spec)
spec.loader.exec_module(database_module)

Database = database_module.Database


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    return Database(path=tmp_path / "database.json")


def test_delete_country_purges_related_trades(db: Database) -> None:
    def seed(data):
        data["countries"].update({"A": {}, "B": {}})
        data["players"]["1"] = {"user_id": 1, "country": "A"}
        data["players"]["2"] = {"user_id": 2, "country": "B"}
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
    assert snapshot["players"]["1"]["country"] is None
    assert set(snapshot["trades"].keys()) == {"t3"}


def test_unassign_player_retains_entry(db: Database) -> None:
    db.create_country("A", {"name": "A", "players": []})
    db.assign_player(1, "A")

    db.unassign_player(1)

    snapshot = db.snapshot()
    assert snapshot["players"]["1"]["country"] is None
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
        data["players"]["10"] = {"user_id": 10, "country": "Example", "name": "Old"}

    db.update(seed)

    db.register_player(10, name="New Name")

    snapshot = db.snapshot()
    assert snapshot["players"]["10"]["country"] == "Example"
    assert snapshot["players"]["10"]["name"] == "New Name"
    assert 10 in snapshot["countries"]["Example"].get("players", [])
