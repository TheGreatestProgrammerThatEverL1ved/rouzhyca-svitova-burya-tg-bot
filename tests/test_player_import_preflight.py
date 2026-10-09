"""Offline preflight evidence, without implementing a CSV importer or live cutover."""
from copy import deepcopy
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from botocore.exceptions import ClientError

from bot.application import MoveService
from bot.application.ownership import OwnershipService
from bot.config import BotConfig
from bot.database import Database, initialise_from_config
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.storage.r2 import R2Storage
from bot.testing_seed import load_testing_seed
from bot.showcase import load_showcase_seed
from telegram_html_assertions import assert_telegram_html


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "docs/Games/Third-Svitova-Burya-1910/database.json"
main = importlib.import_module("bot.main")


def _config():
    raw = json.loads((ROOT / "config.json").read_text())
    raw.update(bot_token="123:offline", admins=[], sysadmins=[],
               registration_password=None, seed_players=[])
    return BotConfig.parse_obj(raw)


def _normal(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "database.json", remote_mirror=None,
                  default_language=config.default_language, enable_i18n=config.enable_i18n)
    RuntimeConfig(config, db, I18nManager(config)).initialise()
    assert initialise_from_config(config, db) == "applied"
    assert db.snapshot() == json.loads(BASELINE.read_text())
    return config, db


def _game_state(snapshot):
    """Every field except the explicitly permitted player/index ownership surface."""
    result = deepcopy(snapshot)
    result.pop("players")
    for record in result["countries"].values():
        record.pop("players")
    return result


def test_accepted_three_sources_initialize_isolate_reset_and_resume(tmp_path, monkeypatch):
    discovery = Mock(side_effect=AssertionError("R2 discovery forbidden"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discovery)
    sources = {path: path.read_bytes() for path in
               (BASELINE, ROOT / "data/seeds/testing.json", ROOT / "data/seeds/showcase.json")}
    config, normal = _normal(tmp_path)
    normal.add_sysadmin(91)
    normal.register_player(11, name="Synthetic Normal account")
    normal.add_player_country(11, "Франція")
    normal.set_registration_password("synthetic-normal-secret")
    runtime = RuntimeConfig(config, normal, I18nManager(config))
    manager = RuntimeDatabaseManager(normal, config, runtime)
    app = SimpleNamespace(bot_data={}, user_data={11: {"draft": "obsolete"}})
    expected_sources = {"testing": load_testing_seed(), "showcase": load_showcase_seed()}
    expected = {"normal": (normal.snapshot(), normal.path.read_bytes())}
    for mode, source in expected_sources.items():
        manager.switch(app, actor_user_id=91, mode=mode)
        pristine = deepcopy(source)
        pristine["sysadmins"] = [91]
        assert manager.active.snapshot() == pristine
        assert not pristine["players"] and not pristine["admins"]
        assert not pristine["settings"]["registration_password"]
        assert manager.active.remote_mirror is None
        assert manager.active._store._remote_worker is None
        manager.active.register_player(22)
        manager.active.add_player_country(22, next(iter(source["countries"])))
        MoveService(manager.active).progress(caps=manager.active.get_resource_caps(), expected_move=1)
        progressed = manager.active.snapshot()
        backup = manager.reset_sandbox(app, actor_user_id=91, mode=mode)
        assert json.loads(backup.read_text()) == progressed
        assert manager.active.snapshot() == pristine
        # Resume a real progressed session, including its private accounts.
        manager.active.replace_data(progressed)
        expected[mode] = (progressed, manager.active.path.read_bytes())
        for other_mode, (_, content) in expected.items():
            assert getattr(manager, other_mode).path.read_bytes() == content
    assert app.user_data[11] == {}
    generation = manager.generation
    restarted_normal = Database(path=normal.path, remote_mirror=None)
    assert initialise_from_config(config, restarted_normal) == "already_applied"
    restarted = RuntimeDatabaseManager(restarted_normal, config, runtime)
    assert restarted.mode == "normal" and generation > 0
    # Existing Testing must load even when its source is unavailable.
    monkeypatch.setattr("bot.runtime_database.load_testing_seed",
                        Mock(side_effect=AssertionError("Existing session needs no seed")))
    for mode in ("testing", "showcase", "normal"):
        restarted.switch(app, actor_user_id=91, mode=mode)
        assert restarted.active.snapshot() == expected[mode][0]
        assert restarted.active.path.read_bytes() == expected[mode][1]
    assert all(path.read_bytes() == original for path, original in sources.items())
    discovery.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("progressed", [False, True])
async def test_synthetic_many_to_many_assignment_preserves_state_and_actual_menu_access(
    tmp_path, language, progressed
):
    config, db = _normal(tmp_path)
    db.add_admin(90)
    db.add_sysadmin(91)
    db.register_player(11, name="Existing Telegram name")
    db.add_player_country(11, "Бельгія")
    db.set_player_language(11, language)
    if progressed:
        MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
        assert db.snapshot()["event_facts"]
    before = db.snapshot()
    service = OwnershipService(db, can_manage=lambda actor: actor in db.list_admins())
    # Names deliberately carry conflicting strings; the proposed update never uses them.
    rows = [("Франція", 11, "Ignore A"), ("УНР", 11, "Ignore B"),
            ("Франція", 12, "Ignore C"), ("Франція", 11, "Duplicate name differs")]
    with db.batch_update():
        for country, user_id, _ignored_name in rows:
            assert service.assign_one(actor_id=90, user_id=user_id, country=country).status == "assigned"
    after = db.snapshot()
    assert _game_state(after) == _game_state(before)
    assert after["players"]["11"] == {**before["players"]["11"],
                                      "countries": ["Бельгія", "УНР", "Франція"]}
    assert after["players"]["12"] == {"user_id": 12, "countries": ["Франція"],
                                      "registered": True, "language": config.default_language}
    assert after["countries"]["Франція"]["players"] == [11, 12]
    assert after["countries"]["УНР"]["players"] == [11]
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot() == after  # Actual normalizer and restart preserve the full snapshot.
    denied = OwnershipService(db, can_manage=lambda actor: actor in db.list_admins())
    assert denied.assign_one(actor_id=13, user_id=13, country="Франція").status == "forbidden"
    assert db.snapshot() == after
    config.default_language = language
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config), "resource_emojis": {}}), user_data={})

    async def validate_edit(text, **kwargs):
        assert_telegram_html(text, limit=4096)
        for row in kwargs["reply_markup"].inline_keyboard:
            for button in row:
                assert len(button.callback_data.encode()) <= 64

    def query(actor):
        return SimpleNamespace(from_user=SimpleNamespace(id=actor), data="menu:my_country",
                               message=SimpleNamespace(message_id=1, chat=SimpleNamespace(id=actor)),
                               answer=AsyncMock(), edit_message_text=AsyncMock(side_effect=validate_edit))

    multi = query(11)
    await main.handle_callback(SimpleNamespace(callback_query=multi), context)
    buttons = [button for row in multi.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
               for button in row]
    assert {button.text for button in buttons if button.callback_data.startswith("country:choose:")
            and not button.callback_data.endswith(":back")} == {"Бельгія", "УНР", "Франція"}
    multi.data = next(button.callback_data for button in buttons if button.text == "Франція")
    await main.handle_callback(SimpleNamespace(callback_query=multi), context)
    assert "Франція" in multi.edit_message_text.await_args.args[0]
    # One controller sees the shared country directly; an outsider cannot reuse the selector.
    single = query(12)
    await main.handle_callback(SimpleNamespace(callback_query=single), context)
    assert "Франція" in single.edit_message_text.await_args.args[0]
    outsider = query(13)
    outsider.data = multi.data
    await main.handle_callback(SimpleNamespace(callback_query=outsider), context)
    assert outsider.answer.await_args.kwargs["show_alert"] is True
    outsider.data = "menu:my_country"
    await main.handle_callback(SimpleNamespace(callback_query=outsider), context)
    assert "Франція" not in outsider.edit_message_text.await_args.args[0]
    assert db.snapshot() == after


@pytest.mark.anyio
async def test_existing_reservation_assignment_does_not_grant_menu_access_until_registration(tmp_path):
    config, db = _normal(tmp_path)
    payload = db.snapshot()
    payload["players"]["14"] = {"user_id": 14, "countries": ["Франція"],
                                 "registered": False, "language": "en"}
    db.replace_data(payload)
    db.add_player_country(14, "УНР")
    assert not db.is_player_registered(14)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config)}), user_data={})
    query = SimpleNamespace(from_user=SimpleNamespace(id=14), data="menu:my_country",
                            message=SimpleNamespace(message_id=1), answer=AsyncMock(), edit_message_text=AsyncMock())
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert "Франція" not in query.edit_message_text.await_args.args[0]
    db.register_player(14)  # Separate explicit promotion, no CSV name.
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert {button.text for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row} >= {"Франція", "УНР"}


@pytest.mark.anyio
@pytest.mark.parametrize("fallback", ["config", "environment"])
async def test_fresh_testing_registration_can_reintroduce_bootstrap_password(
    tmp_path, monkeypatch, fallback
):
    config, normal = _normal(tmp_path)
    normal.add_sysadmin(91)
    secret = "synthetic-registration-fallback"
    monkeypatch.delenv("REGISTRATION_PASSWORD", raising=False)
    if fallback == "config":
        config.registration_password = secret
    else:
        monkeypatch.setenv("REGISTRATION_PASSWORD", secret)
    runtime = RuntimeConfig(config, normal, I18nManager(config))
    manager = RuntimeDatabaseManager(normal, config, runtime)
    app = SimpleNamespace(bot_data={"config": config, "runtime_config": runtime,
                                  "database_manager": manager, "i18n": runtime.i18n}, user_data={})
    normal_state, normal_disk = normal.snapshot(), normal.path.read_bytes()
    manager.switch(app, actor_user_id=91, mode="testing")
    assert not manager.active.get_registration_password()
    assert not manager.active.snapshot()["players"]
    message = SimpleNamespace(reply_text=AsyncMock())
    user = SimpleNamespace(id=35, full_name="Synthetic Telegram user")
    context = SimpleNamespace(application=app, user_data={})
    await main.start(SimpleNamespace(effective_user=user, message=message, callback_query=None), context)
    assert manager.active.get_registration_password() == secret
    assert not manager.active.is_player_registered(35)
    assert normal.snapshot() == normal_state and normal.path.read_bytes() == normal_disk


@pytest.mark.parametrize("failure", ["country", "atomic_save"])
def test_assignment_batch_failure_preserves_complete_memory_and_disk(tmp_path, monkeypatch, failure):
    _, db = _normal(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    if failure == "atomic_save":
        replace = Path.replace

        def fail_candidate(path, target):
            if Path(target) == db.path:
                raise OSError("synthetic atomic replace failure")
            return replace(path, target)

        monkeypatch.setattr(Path, "replace", fail_candidate)
    with pytest.raises((ValueError, OSError)):
        with db.batch_update():
            db.add_player_country(11, "Франція")
            db.add_player_country(12, "France typo" if failure == "country" else "УНР")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    assert not list(tmp_path.glob(".*.tmp"))


def test_preserve_replacement_keeps_state_but_recovery_upload_changes_coverage(tmp_path):
    _, db = _normal(tmp_path)
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
    candidate = db.snapshot()
    db.replace_data(candidate, event_mode="preserve")
    assert db.snapshot() == candidate
    db.replace_data(candidate, event_mode="recovery")
    recovered = db.snapshot()
    assert recovered["event_fact_coverage"]["status"] == "incomplete_before_cutover"
    assert recovered["event_fact_coverage"] != candidate["event_fact_coverage"]
    assert recovered["trigger_counter_progress"] != candidate["trigger_counter_progress"]
    assert recovered["event_facts"] == candidate["event_facts"]


@pytest.fixture
def fake_r2(monkeypatch):
    client = Mock()
    client.head_bucket.return_value = {}
    session = Mock()
    session.client.return_value = client
    monkeypatch.setattr("boto3.session.Session", Mock(return_value=session))
    storage = R2Storage(account_id="offline", bucket="offline", access_key_id="fake",
                        secret_access_key="fake", prefix="preflight")
    return storage, client


@pytest.mark.parametrize("remote", ["stale", "corrupt", "missing", "forbidden", "network"])
def test_normal_startup_fake_r2_restore_has_no_freshness_or_schema_gate(tmp_path, fake_r2, remote):
    config, local = _normal(tmp_path)
    old = local.path.read_bytes()
    local.add_player_country(11, "Франція")
    local_state, new = local.snapshot(), local.path.read_bytes()
    storage, client = fake_r2

    def download(_bucket, _key, filename):
        if remote in {"missing", "forbidden"}:
            code = "NoSuchKey" if remote == "missing" else "AccessDenied"
            raise ClientError({"Error": {"Code": code, "Message": "offline"}}, "GetObject")
        if remote == "network":
            raise OSError("synthetic transport failure")
        Path(filename).write_bytes(old if remote == "stale" else b"{invalid-json")

    client.download_file.side_effect = download
    if remote == "corrupt":
        with pytest.raises(json.JSONDecodeError):
            Database(path=local.path, remote_mirror=storage)
        assert local.path.read_bytes() == b"{invalid-json"  # Download replaced good local bytes first.
        return
    restored = Database(path=local.path, remote_mirror=storage)
    try:
        assert initialise_from_config(config, restored) == "already_applied"
        if remote == "stale":
            assert restored.path.read_bytes() == old and not restored.snapshot()["players"]
        else:
            assert restored.path.read_bytes() == new and restored.snapshot() == local_state
        assert client.download_file.call_args_list[0].args[1] == "preflight/data/database.json"
        client.upload_file.assert_not_called()
    finally:
        assert restored.shutdown_remote(2)
