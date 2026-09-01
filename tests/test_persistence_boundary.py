import json
import threading

import pytest

from bot.database import DEFAULT_DB, Database, R2_DB_KEY
from bot.database_schema import DatabaseNormalizer
from bot.persistence import JsonStore


class FakeMirror:
    def __init__(self, *, restored=None, restore_error=None, upload_error=None, upload_result=True):
        self.restored = restored
        self.restore_error = restore_error
        self.upload_error = upload_error
        self.upload_result = upload_result
        self.downloads = []
        self.uploads = []
        self.uploaded = threading.Event()

    def download_to_file(self, key, path):
        self.downloads.append((key, path))
        if self.restore_error:
            raise self.restore_error
        if self.restored is None:
            return False
        path.write_text(json.dumps(self.restored), encoding="utf-8")
        return True

    def upload_file(self, path, key):
        self.uploads.append((json.loads(path.read_text(encoding="utf-8")), key))
        self.uploaded.set()
        if self.upload_error:
            raise self.upload_error
        return self.upload_result


def test_json_store_load_and_save_are_independent_of_database(tmp_path):
    path = tmp_path / "state.json"
    store = JsonStore(path, remote_key=R2_DB_KEY)

    assert store.load() is None
    store.save({"custom": {"value": 1}})

    assert store.load() == {"custom": {"value": 1}}
    assert list(tmp_path.glob("*.tmp")) == []


def test_schema_normalization_is_independent_and_idempotent():
    normalizer = DatabaseNormalizer(DEFAULT_DB, default_language="uk")
    legacy = {
        "countries": {"A": {"custom": "kept"}},
        "players": {"7": {"user_id": 7}},
        "global_variables": {"registration_password": "secret", "move_number": "2"},
        "custom_top_level": {"kept": True},
    }

    first, first_changed, _ = normalizer.normalize(legacy)
    second, second_changed, _ = normalizer.normalize(json.loads(json.dumps(first)))

    assert first_changed is True
    assert second_changed is False
    assert second == first
    assert first["settings"]["registration_password"] == "secret"
    assert first["players"]["7"]["language"] == "uk"
    assert first["countries"]["A"]["custom"] == "kept"
    assert first["custom_top_level"] == {"kept": True}


@pytest.mark.parametrize("upload_result", [False, True])
def test_local_commit_survives_remote_upload_result(tmp_path, upload_result):
    mirror = FakeMirror(upload_result=upload_result)
    path = tmp_path / "state.json"
    store = JsonStore(path, remote_mirror=mirror, remote_key=R2_DB_KEY)

    store.save({"committed": True})

    assert json.loads(path.read_text(encoding="utf-8")) == {"committed": True}
    assert mirror.uploaded.wait(1)
    assert mirror.uploads[0] == ({"committed": True}, R2_DB_KEY)
    assert store.shutdown_remote(1) is upload_result


def test_local_commit_survives_remote_upload_exception(tmp_path):
    path = tmp_path / "state.json"
    mirror = FakeMirror(upload_error=RuntimeError("offline"))

    store = JsonStore(path, remote_mirror=mirror, remote_key=R2_DB_KEY)
    store.save({"committed": True})

    assert json.loads(path.read_text(encoding="utf-8")) == {"committed": True}
    assert mirror.uploaded.wait(1)
    assert store.shutdown_remote(1) is False


def test_failed_serialization_preserves_previous_atomic_file(tmp_path):
    path = tmp_path / "state.json"
    store = JsonStore(path, remote_key=R2_DB_KEY)
    store.save({"version": 1})

    with pytest.raises(TypeError):
        store.save({"invalid": object()})

    assert store.load() == {"version": 1}


def test_restore_failure_preserves_existing_local_file(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"local": true}', encoding="utf-8")
    mirror = FakeMirror(restore_error=RuntimeError("offline"))
    store = JsonStore(path, remote_mirror=mirror, remote_key=R2_DB_KEY)

    assert store.restore() is False
    assert store.load() == {"local": True}


def test_failed_transition_does_not_change_memory_or_disk(tmp_path):
    path = tmp_path / "database.json"
    database = Database(path=path)
    database.commit(lambda data: data["global_variables"].update({"marker": 1}))
    before = database.snapshot()
    before_disk = path.read_text(encoding="utf-8")

    def fail(data):
        data["global_variables"]["marker"] = 2
        raise RuntimeError("abort")

    with pytest.raises(RuntimeError, match="abort"):
        database.commit(fail)

    assert database.snapshot() == before
    assert path.read_text(encoding="utf-8") == before_disk


def test_failed_batch_rolls_back_all_transitions(tmp_path):
    database = Database(path=tmp_path / "database.json")
    database.commit(lambda data: data["global_variables"].update({"marker": 1}))
    before = database.snapshot()

    with pytest.raises(RuntimeError, match="abort"):
        with database.batch_update():
            database.commit(lambda data: data["global_variables"].update({"marker": 2}))
            raise RuntimeError("abort")

    assert database.snapshot() == before
