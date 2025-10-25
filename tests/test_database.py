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
    assert "1" not in snapshot["players"]
    assert set(snapshot["trades"].keys()) == {"t3"}
