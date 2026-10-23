"""Normal startup recovery uses real storage boundaries and offline R2 clients."""
from copy import deepcopy
import importlib
import json
import logging
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from botocore.exceptions import EndpointConnectionError

from bot.application import DecisionWarService, MoveService, TradeService
from bot.config import BotConfig, CountryConfig
from bot.database import Database, DEFAULT_DB
from bot.models import Trade
from bot.persistence import RemoteRestoreError
from bot.utils import trade_to_record
from test_r2_storage import _client_error, _storage

main = importlib.import_module("bot.main")
FIXTURES = Path(__file__).parent / "fixtures"
INVALID = [
    b'{"private-marker":', b'[]', b'null', b'"private-marker"', b'\xff',
    b'{"sequence": []}', b'{"world_war": 2}',
    b'{"campaign_bootstrap_receipt": {"dataset_id": ""}}',
    b'{"event_facts": {"event:1": {}}}',
    b'{"completed_trade_coverage": {"status": "complete_from_start", "cutover_at": 1}}',
    b'{"countries": {"A": {"name": "A", "cap_exempt": {"money": -1}}}}',
    b'{"resource_caps": {"divisions": {"per_resource": {"steel": "nan"}}}}',
]


@pytest.fixture
def startup(tmp_path, monkeypatch):
    # Compose startup without initializing Telegram or discovering any credentials.
    path = tmp_path / "database.json"
    monkeypatch.setattr("bot.database.DATA_PATH", path)
    monkeypatch.setattr(main, "_ensure_app_log_handler", lambda: None)
    monkeypatch.setattr(main, "configure_game_logger", lambda: logging.getLogger("offline-k2"))
    for name in ("ADMIN_IDS", "SYSADMIN_IDS", "REGISTRATION_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    storage, client = _storage(monkeypatch)
    discovery = Mock(return_value=storage)
    monkeypatch.setattr("bot.database.R2Storage.from_env", discovery)
    config = BotConfig(bot_token="123:test")
    databases = []

    def build(payload=None, *, transfer=None, config_override=None):
        # A simulated restart now ends the previous lifetime writer ownership.
        for previous in databases:
            previous.shutdown_remote(1)
            previous._process_ownership.close()
        def download(_bucket, _key, target):
            Path(target).write_bytes(payload)
        client.download_file.side_effect = transfer or download
        db, app = main.build_application((config_override or config).copy(deep=True))
        databases.append(db)
        return db, app

    yield path, client, discovery, build
    for db in databases:
        assert db.shutdown_remote(1)
        db._process_ownership.close()


def _populated(path):
    db = Database(path=path, remote_mirror=None)
    for name in ("A", "B"):
        db.create_country(name, {"name": name, "resources": {"money": 100, "happiness": 20},
                                 "players": [], "extra_resources": {}, "modifiers": {}})
    db.register_player(7, name="Offline owner")
    db.add_player_country(7, "A")
    db.add_sysadmin(99)
    db.upsert_control_decision("A", {"number": 1, "name": "Recorded", "max_uses": 1})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    trade = Trade("1", "A", "B", {"money": 2}, {},
                  {"A": {7: True}, "B": {8: True}}, 1.0, 100.0, trade_type="silent")
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    assert TradeService(db, clock=lambda: 12.5).execute(trade, caps={}).status == "success"
    db.update_global({"tension": 25})
    db.commit(lambda state: state.update(campaign_bootstrap_receipt={"dataset_id": "offline-k2"}))
    # Normalize once before collecting authoritative preservation evidence.
    expected = Database(path=path, remote_mirror=None).snapshot()
    for key in ("players", "completed_trades", "event_facts", "wt_threshold_receipts"):
        assert expected[key]
    assert expected["control_decision_history"]["uses"]
    return expected


def _assert_clean(path):
    assert not list(path.parent.glob(".restore-*"))
    assert not list(path.parent.rglob(".r2-download-*"))
    assert not list(path.parent.rglob("*.tmp"))


def test_valid_remote_restores_full_state_before_startup_and_reloads(startup):
    path, client, _, build = startup
    expected = _populated(path)
    payload = path.read_bytes()
    path.write_text('{"local": "old"}')
    db, app = build(payload)
    assert not db.recovered_from_local
    assert db.snapshot() == expected
    assert path.read_bytes() == payload
    assert app.bot_data["database_manager"].mode == "normal"
    assert Database(path=path, remote_mirror=None).snapshot() == expected
    client.upload_file.assert_not_called()
    _assert_clean(path)


@pytest.mark.parametrize("payload", INVALID)
def test_invalid_remote_preserves_populated_local_and_repeated_startup(startup, payload, caplog):
    path, client, _, build = startup
    expected = _populated(path)
    # Byte preservation includes operator formatting, not just semantic equality.
    path.write_text(json.dumps(expected, ensure_ascii=False, separators=(",", ":")) + "\n\n")
    before = path.read_bytes()
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            db, _ = build(payload)
            assert db.recovered_from_local
            assert db.snapshot() == expected
            assert path.read_bytes() == before
            _assert_clean(path)
    assert "preserving verified local database" in caplog.text
    assert "private-marker" not in caplog.text
    client.upload_file.assert_not_called()


@pytest.mark.parametrize("local", [None, b'{', b'[]', b'{"world_war": 2}'])
@pytest.mark.parametrize("payload", INVALID)
def test_invalid_remote_without_valid_local_refuses_startup_repeatedly(startup, local, payload, caplog):
    path, client, _, build = startup
    if local is not None:
        path.write_bytes(local)
    for _ in range(2):
        with pytest.raises(RemoteRestoreError, match="no valid local database; refusing startup"):
            build(payload)
        assert path.read_bytes() == local if local is not None else not path.exists()
        _assert_clean(path)
    assert "refusing startup" in caplog.text
    assert "private-marker" not in caplog.text
    client.upload_file.assert_not_called()


def test_legacy_remote_migration_is_preserved_without_remote_writes(startup):
    path, client, _, build = startup
    payload = (FIXTURES / "database_legacy.json").read_bytes()
    db, _ = build(payload)
    expected = db.snapshot()
    assert expected["players"]["5"]["countries"] == ["Legacy"]
    assert expected["settings"]["registration_password"] == "legacy-secret"
    assert expected["global_variables"]["move_number"] == 2
    assert expected["resource_caps"]["divisions"]["per_resource"] == {"steel": 3.0}
    assert expected["custom_top_level"] == {"kept": "yes"}
    assert expected["event_facts"] == {} and expected["wt_threshold_receipts"] == {}
    assert expected["control_decision_history"]["uses"] == []
    assert path.read_bytes() != payload
    assert Database(path=path, remote_mirror=None).snapshot() == expected
    client.upload_file.assert_not_called()
    _assert_clean(path)


def test_invalid_remote_retains_legacy_local_bytes_even_with_bootstrap_defaults(startup):
    path, client, _, build = startup
    local = json.loads((FIXTURES / "database_legacy.json").read_text())
    local.pop("tradable_resources")
    before = json.dumps(local).encode()
    path.write_bytes(before)
    config = BotConfig(bot_token="123:test", sysadmins=[99], admins=[99],
                       tradable_resources=["oil"],
                       countries=[CountryConfig(name="New", flag="🏳️", resources={"money": 10})],
                       seed_countries=["New"], resource_caps={"money": {"max": 200}})
    for _ in range(2):
        db, _ = build(b'{', config_override=config)
        assert db.snapshot()["players"]["5"]["countries"] == ["Legacy"]
        assert db.snapshot()["settings"]["registration_password"] == "legacy-secret"
        assert "New" not in db.snapshot()["countries"]
        assert db.snapshot()["resource_caps"].get("money") is None
        assert path.read_bytes() == before
    client.upload_file.assert_not_called()
    _assert_clean(path)


@pytest.mark.parametrize("failure", ["missing", "forbidden", "network", "partial-network"])
@pytest.mark.parametrize("has_local", [False, True])
def test_unavailable_remote_retains_existing_fallback(startup, failure, has_local):
    path, client, _, build = startup
    expected = _populated(path) if has_local else deepcopy(DEFAULT_DB)
    if not has_local:
        expected["tradable_resources"] = BotConfig(bot_token="123:test").tradable_resources
    before = path.read_bytes() if has_local else None

    def transfer(_bucket, _key, target):
        if failure == "partial-network":
            Path(target).write_bytes(b'{"incomplete":')
        if failure in {"missing", "forbidden"}:
            raise _client_error("NoSuchKey" if failure == "missing" else "AccessDenied", "GetObject")
        raise EndpointConnectionError(endpoint_url="https://offline.invalid")

    db, _ = build(transfer=transfer)
    assert not db.recovered_from_local
    assert db.snapshot() == expected
    if has_local:
        assert path.read_bytes() == before
        client.upload_file.assert_not_called()
    else:
        assert json.loads(path.read_bytes()) == expected
        assert db.wait_for_remote(1)
        client.upload_file.assert_called()
    assert client.download_file.call_count == (2 if failure == "missing" else 1)
    _assert_clean(path)


@pytest.mark.parametrize("prefix", ["", "campaign"])
def test_startup_uses_prefixed_legacy_key_fallback(startup, monkeypatch, prefix):
    path, _, _, build = startup
    expected = _populated(path)
    payload = path.read_bytes()
    storage, client = _storage(monkeypatch, prefix=prefix)
    monkeypatch.setattr("bot.database.R2Storage.from_env", Mock(return_value=storage))
    key = f"{prefix}/data/database.json" if prefix else "data/database.json"

    def transfer(_bucket, remote_key, target):
        if remote_key == key:
            Path(target).write_bytes(b"partial")
            raise _client_error("NoSuchKey", "GetObject")
        Path(target).write_bytes(payload)

    client.download_file.side_effect = transfer
    # build configures the original client's transfer; the new client remains isolated.
    db, _ = build(payload)
    assert db.snapshot() == expected
    assert [call.args[1] for call in client.download_file.call_args_list] == [key, f"/{key}"]
    _assert_clean(path)


@pytest.mark.parametrize("stage", ["download-replace", "install", "fsync", "interrupt"])
def test_restore_io_failure_or_interruption_preserves_local(startup, monkeypatch, stage):
    path, client, _, build = startup
    expected = _populated(path)
    before = path.read_bytes()
    replace = Path.replace
    fsync = os.fsync

    def fail_replace(source, target):
        if (stage == "download-replace" and source.name == "download") or (
                stage == "install" and Path(target) == path):
            raise OSError("controlled atomic replacement failure")
        return replace(source, target)

    def fail_sync(fd):
        if stage == "fsync":
            raise OSError("controlled interrupted sync")
        return fsync(fd)

    def transfer(_bucket, _key, target):
        Path(target).write_bytes(before if stage != "interrupt" else b'{"partial":')
        if stage == "interrupt":
            raise KeyboardInterrupt("controlled download interruption")

    monkeypatch.setattr(Path, "replace", fail_replace)
    monkeypatch.setattr(os, "fsync", fail_sync)
    if stage == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            build(transfer=transfer)
    else:
        db, _ = build(transfer=transfer)
        assert db.snapshot() == expected
    assert path.read_bytes() == before
    client.upload_file.assert_not_called()
    _assert_clean(path)


def test_installation_failure_with_no_local_refuses_empty_startup(startup, monkeypatch):
    path, client, _, build = startup
    replace = Path.replace

    def fail_install(source, target):
        if Path(target) == path:
            raise OSError("controlled replacement failure")
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_install)
    with pytest.raises(RemoteRestoreError, match="installation failed and no valid local database"):
        build(json.dumps(DEFAULT_DB).encode())
    assert not path.exists()
    client.upload_file.assert_not_called()
    _assert_clean(path)


@pytest.mark.parametrize("alias", ["symlink", "hardlink", "dangling", "parent-symlink"])
def test_restore_rejects_destination_aliases_before_download(startup, alias):
    path, client, _, build = startup
    other = path.parent / "other.json"
    other.write_bytes(b"private-original")
    if alias == "symlink":
        path.symlink_to(other)
    elif alias == "dangling":
        path.symlink_to(path.parent / "missing.json")
    elif alias == "hardlink":
        os.link(other, path)
    else:
        linked = path.parent / "linked"
        linked.symlink_to(path.parent, target_is_directory=True)
        with pytest.raises(ValueError, match="symlinks"):
            Database(path=linked / path.name, remote_mirror=Mock())
        assert other.read_bytes() == b"private-original"
        return
    with pytest.raises(ValueError, match="Restore storage"):
        build(b'{}')
    client.download_file.assert_not_called()
    assert other.read_bytes() == b"private-original"
    _assert_clean(path)


def test_recovery_never_downloads_or_changes_existing_sandbox_databases(startup):
    path, client, discovery, build = startup
    expected = _populated(path)
    sandbox_paths = [path.with_name(f"{mode}_database.json") for mode in ("testing", "showcase")]
    sandbox_bytes = {}
    for index, sandbox in enumerate(sandbox_paths):
        state = deepcopy(expected)
        state["global_variables"]["move_number"] += index + 10
        sandbox.write_text(json.dumps(state))
        sandbox_bytes[sandbox] = sandbox.read_bytes()
    db, app = build(b'{')
    manager = app.bot_data["database_manager"]
    for mode in ("testing", "showcase", "normal"):
        manager.switch(app, mode=mode, actor_user_id=99)
    assert manager.active is db
    for sandbox, before in sandbox_bytes.items():
        assert sandbox.read_bytes() == before
    assert discovery.call_count == 1
    assert client.download_file.call_count == 1
    client.upload_file.assert_not_called()
    _assert_clean(path)


def test_later_deliberate_commit_still_mirrors_after_corruption_recovery(startup):
    path, client, _, build = startup
    _populated(path)
    db, _ = build(b'{')
    client.upload_file.assert_not_called()
    db.commit(lambda state: state["global_variables"].update(custom_marker=3))
    assert db.wait_for_remote(1)
    client.upload_file.assert_called_once()
    assert Database(path=path, remote_mirror=None).snapshot() == db.snapshot()


def test_unavailable_remote_still_allows_legitimate_seed_initialization(startup):
    path, _, _, build = startup
    config = BotConfig(bot_token="123:test", countries=[
        CountryConfig(name="Fresh", flag="🏳️", resources={"money": 37})], seed_countries=["Fresh"])
    def missing(*_):
        raise _client_error("NoSuchKey", "GetObject")

    db, _ = build(transfer=missing, config_override=config)
    assert db.snapshot()["countries"]["Fresh"]["resources"]["money"] == 37
    assert db.wait_for_remote(1)
    assert Database(path=path, remote_mirror=None).snapshot() == db.snapshot()
    _assert_clean(path)


@pytest.mark.parametrize("alias", ["symlink", "hardlink"])
def test_candidate_alias_cannot_be_installed_or_modify_linked_state(startup, alias):
    path, client, _, build = startup
    expected = _populated(path)
    before = path.read_bytes()

    def transfer(_bucket, _key, target):
        if alias == "symlink":
            Path(target).symlink_to(path)
        else:
            os.link(path, target)

    db, _ = build(transfer=transfer)
    assert db.snapshot() == expected
    assert path.read_bytes() == before
    assert path.stat().st_nlink == 1
    client.upload_file.assert_not_called()
    _assert_clean(path)


@pytest.mark.parametrize("local", [None, b'{', b'[]', b'{"world_war": 2}'])
def test_valid_remote_repairs_missing_or_invalid_local(startup, local):
    path, client, _, build = startup
    expected = _populated(path)
    payload = path.read_bytes()
    path.unlink()
    if local is not None:
        path.write_bytes(local)
    db, _ = build(payload)
    assert db.snapshot() == expected
    assert path.read_bytes() == payload
    client.upload_file.assert_not_called()
    _assert_clean(path)


def test_interrupted_legacy_migration_write_leaves_valid_remote_source(startup, monkeypatch):
    path, client, _, build = startup
    _populated(path)
    remote = (FIXTURES / "database_legacy.json").read_bytes()

    def partial_write(_payload, handle, **_kwargs):
        handle.write('{"partial":')
        raise OSError("controlled interrupted migration write")

    with monkeypatch.context() as patch:
        patch.setattr("bot.persistence.json.dump", partial_write)
        with pytest.raises(OSError, match="interrupted migration write"):
            build(remote)
    assert path.read_bytes() == remote
    assert Database(path=path, remote_mirror=None).snapshot()["players"]["5"]["countries"] == ["Legacy"]
    client.upload_file.assert_not_called()
    _assert_clean(path)


def test_rejected_candidate_migration_warnings_do_not_leak_private_state(startup, caplog):
    path, client, _, build = startup
    expected = _populated(path)
    candidate = deepcopy(expected)
    candidate["players"]["7"]["country"] = "private-country-marker"
    candidate["countries"]["A"]["resources"]["steel"] = 100
    candidate["resource_caps"] = {"divisions": {"per_resource": {"steel": 1e308}}}
    with caplog.at_level(logging.WARNING):
        db, _ = build(json.dumps(candidate).encode())
    assert db.recovered_from_local
    assert db.snapshot() == expected
    assert "private-country-marker" not in caplog.text
    client.upload_file.assert_not_called()
    _assert_clean(path)
