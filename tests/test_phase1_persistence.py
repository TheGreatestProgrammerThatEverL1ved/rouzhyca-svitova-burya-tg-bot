import json
from pathlib import Path
from types import SimpleNamespace

from bot.config import BotConfig, CountryConfig
from bot.database import Database, R2_DB_KEY, initialise_from_config


FIXTURES = Path(__file__).parent / "fixtures"


class FakeStorage:
    def __init__(self, restored_payload=None):
        self.config = SimpleNamespace(bucket="test-bucket")
        self.restored_payload = restored_payload
        self.downloads = []
        self.uploads = []

    def download_to_file(self, key, path):
        self.downloads.append((key, Path(path)))
        if self.restored_payload is None:
            return False
        Path(path).write_text(json.dumps(self.restored_payload), encoding="utf-8")
        return True

    def upload_file(self, path, key):
        self.uploads.append((json.loads(Path(path).read_text(encoding="utf-8")), key))
        return True


def _copy_fixture(tmp_path: Path, name: str) -> Path:
    target = tmp_path / "database.json"
    target.write_text((FIXTURES / name).read_text(encoding="utf-8"), encoding="utf-8")
    return target


def test_current_snapshot_round_trip_preserves_custom_keys(tmp_path):
    path = _copy_fixture(tmp_path, "database_current.json")
    original = json.loads(path.read_text(encoding="utf-8"))

    database = Database(path=path)
    restored = Database(path=tmp_path / "round-trip.json")
    restored.replace_data(database.snapshot())
    snapshot = restored.snapshot()

    assert snapshot["campaign_extension"] == original["campaign_extension"]
    assert snapshot["countries"]["Atlas"]["campaign_note"] == "preserve me"
    assert snapshot["countries"]["Atlas"]["extra_resources"]["custom_crystal"] == 7
    assert snapshot["global_variables"]["custom_clock"] == 9


def test_legacy_snapshot_migration_is_idempotent_and_preserves_extensions(tmp_path):
    path = _copy_fixture(tmp_path, "database_legacy.json")

    first = Database(path=path, default_language="uk").snapshot()
    second = Database(path=path, default_language="uk").snapshot()

    assert first == second
    assert first["settings"]["registration_password"] == "legacy-secret"
    assert "registration_password" not in first["global_variables"]
    assert first["global_variables"]["move_number"] == 2
    assert first["players"]["5"]["language"] == "uk"
    assert first["players"]["5"]["countries"] == ["Legacy"]
    assert first["players"]["5"]["registered"] is True
    assert "country" not in first["players"]["5"]
    assert first["resource_caps"]["divisions"]["per_resource"] == {"steel": 3.0}
    assert first["resource_caps"]["ships"]["per_resource"] == {"oil": 2.0}
    assert first["countries"]["Legacy"]["resources"]["unknown_fuel"] == 6
    assert first["custom_top_level"] == {"kept": "yes"}


def test_initialisation_seeds_missing_values_without_overwriting_persisted_values(tmp_path):
    path = _copy_fixture(tmp_path, "database_current.json")
    database = Database(path=path)
    config = BotConfig(
        bot_token="token",
        admins=[],
        countries=[
            CountryConfig(name="Atlas", flag="🏳️", resources={"money": 999}),
            CountryConfig(name="Newland", flag="🏳️", resources={"money": 25, "custom_seed": 3}),
        ],
        seed_countries=["Atlas", "Newland"],
        seed_global_variables={"tension": 99, "new_global": 4},
    )

    initialise_from_config(config, database)
    snapshot = database.snapshot()

    assert snapshot["countries"]["Atlas"]["resources"]["money"] == 100
    assert snapshot["global_variables"]["tension"] == 3
    assert snapshot["countries"]["Newland"]["resources"]["custom_seed"] == 3
    assert snapshot["global_variables"]["new_global"] == 4


def test_database_uses_injected_storage_for_restore_and_sync(tmp_path):
    remote_payload = {"countries": {}, "players": {}, "global_variables": {"move_number": 7}}
    storage = FakeStorage(remote_payload)
    path = tmp_path / "database.json"

    database = Database(path=path, remote_mirror=storage)
    database.update_global({"tension": 2})

    assert len(storage.downloads) == 1
    key, candidate = storage.downloads[0]
    assert key == R2_DB_KEY
    assert candidate != path and candidate.parent.parent == path.parent
    assert not candidate.parent.exists()
    assert database.wait_for_remote(1)
    assert storage.uploads[-1][0]["global_variables"]["tension"] == 2
    assert storage.uploads[-1][1] == R2_DB_KEY
    assert database.snapshot()["global_variables"]["move_number"] == 7
    assert database.shutdown_remote(1)
