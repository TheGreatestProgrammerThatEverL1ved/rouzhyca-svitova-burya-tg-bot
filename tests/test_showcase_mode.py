"""Three-mode ownership, isolated persistence and real SysAdmin/player routing."""
from datetime import datetime, timedelta, timezone
from itertools import combinations, permutations
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import MoveService
from bot.database import Database
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.showcase import load_showcase_seed
from bot.telegram import sysadmin_database, trades
from bot.telegram.common import get_translator
from test_test_mode import _environment, _query, _route, _callbacks, _advance_move, main


async def _confirm_mode(context, query, target, *, route="showcase_mode"):
    await _route(context, query, f"sysadmin:{route}:{target}")
    confirmation = next(value for value in _callbacks(query) if ":confirm:" in value)
    await _route(context, query, confirmation)
    return confirmation


def _fresh_date():
    return datetime.now(timezone.utc) + timedelta(seconds=5)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("origin,target", list(permutations(("normal", "testing", "showcase"), 2)))
async def test_all_six_confirmed_transitions_and_mode_controls(tmp_path, language, origin, target):
    manager, app, contexts = _environment(tmp_path, language)
    context, query = contexts[91], _query(date=_fresh_date())
    if origin != "normal":
        manager.switch(app, mode=origin, actor_user_id=91)
    manager.active.register_player(91)
    manager.active.set_player_language(91, language)
    await _route(context, query, "sysadmin:panel")
    text = query.edit_message_text.await_args.args[0]
    assert origin.capitalize() in text
    await _route(context, query, "sysadmin:group:diagnostics")
    assert {"sysadmin:test_mode", "sysadmin:showcase_mode"} <= set(_callbacks(query))
    route = "test_mode" if target == "testing" else "showcase_mode"
    await _route(context, query, f"sysadmin:{route}:{target}")
    assert manager.mode == origin
    callback = next(value for value in _callbacks(query) if ":confirm:" in value)
    assert len(callback.encode()) <= 64
    await _route(context, query, f"sysadmin:{route}")  # Cancel consumes the proposal.
    await _route(context, query, callback)
    assert manager.mode == origin
    callback = await _confirm_mode(context, query, target, route=route)
    assert manager.mode == target and app.bot_data["db"] is manager.active
    assert manager.runtime.database is manager.active
    assert target.capitalize() in query.edit_message_text.await_args.args[0]
    generation = manager.generation
    await _route(context, query, callback)
    assert manager.generation == generation
    await _route(context, query, f"sysadmin:{route}:help")
    translate = get_translator(context, 91)
    assert translate("database_modes", "help_text") in query.edit_message_text.await_args.args[0]
    assert "sysadmin:panel" in _callbacks(query)


def test_three_databases_keep_progress_preferences_and_restart_normal(tmp_path, monkeypatch):
    manager, app, contexts = _environment(tmp_path, accepted=True)
    discover = Mock(side_effect=AssertionError("R2 discovery forbidden"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discover)
    expected = {}
    for index, mode in enumerate(("normal", "testing", "showcase")):
        if manager.mode != mode:
            manager.switch(app, mode=mode, actor_user_id=91)
        db = manager.active
        db.set_default_language("en" if mode != "testing" else "uk")
        db.set_enable_i18n(mode != "normal")
        db.set_locale_override("en", "welcome", "intro", mode.upper())
        db.set_resource_cap("money", {"max": 5000 + index})
        db.set_tradable_resources(["mana"] if mode == "showcase" else ["steel"])
        db.register_player(11)
        country = next(iter(db.snapshot()["countries"]))
        db.add_player_country(11, country)
        db.commit(lambda state: state["countries"][country]["resources"].update(money=700 + index))
        MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
        expected[mode] = (db.snapshot(), db.path.read_bytes())
        assert all(old.path.read_bytes() == expected[old_mode][1]
                   for old_mode, old in (("normal", manager.normal), ("testing", manager.testing),
                                        ("showcase", manager.showcase))
                   if old is not None and old_mode in expected)
    for mode in ("testing", "normal", "showcase", "normal"):
        manager.switch(app, mode=mode, actor_user_id=91)
        assert manager.active.snapshot() == expected[mode][0]
        assert manager.runtime.resource_caps == {**expected[mode][0]["resource_caps"]}
        assert manager.runtime.tradable_resources == expected[mode][0]["tradable_resources"]
    normal = Database(path=manager.normal.path, remote_mirror=None)
    config = manager.bootstrap_config.copy(deep=True)
    runtime = RuntimeConfig(config, normal, I18nManager(config))
    runtime.initialise()
    restarted = RuntimeDatabaseManager(normal, manager.bootstrap_config, runtime)
    assert restarted.mode == "normal"
    for mode in ("showcase", "testing", "normal"):
        restarted.switch(app, mode=mode, actor_user_id=91)
        assert restarted.active.snapshot() == expected[mode][0]
        assert restarted.active.path.read_bytes() == expected[mode][1]
        if mode != "normal":
            assert restarted.active.remote_mirror is None
            assert restarted.active._store._remote_worker is None
    discover.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_showcase_reset_backups_cancel_duplicate_and_other_modes_unchanged(tmp_path, language):
    manager, app, contexts = _environment(tmp_path, language)
    manager.switch(app, mode="testing", actor_user_id=91)
    manager.testing.commit(lambda state: state["global_variables"].update(tension=11))
    manager.switch(app, mode="showcase", actor_user_id=91)
    normal_disk, testing_disk = manager.normal.path.read_bytes(), manager.testing.path.read_bytes()
    db = manager.active
    db.register_player(91)
    db.set_player_language(91, language)
    db.register_player(11)
    db.add_player_country(11, "Gryffindor")
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
    progressed = db.snapshot()
    query, context = _query(date=_fresh_date()), contexts[91]
    await _route(context, query, "sysadmin:showcase_mode:reset")
    assert db.snapshot() == progressed and not manager.showcase_backups.exists()
    await _route(context, query, "sysadmin:showcase_mode")
    assert db.snapshot() == progressed
    callback = await _confirm_mode(context, query, "reset")
    pristine = load_showcase_seed()
    pristine["sysadmins"] = [91]
    assert db.snapshot() == pristine
    backups = list(manager.showcase_backups.glob("*.json"))
    assert len(backups) == 1 and json.loads(backups[0].read_text()) == progressed
    assert json.loads(manager.showcase_baseline_path.read_text()) == load_showcase_seed()
    assert manager.normal.path.read_bytes() == normal_disk
    assert manager.testing.path.read_bytes() == testing_disk
    await _route(context, query, callback)
    assert list(manager.showcase_backups.glob("*.json")) == backups
    assert manager.mode == "showcase"


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_active_export_and_recovery_upload_filename_routing_invalidation(tmp_path, mode):
    manager, app, contexts = _environment(tmp_path)
    if mode != "normal":
        manager.switch(app, mode=mode, actor_user_id=91)
    context, query = contexts[91], _query(date=_fresh_date())
    context.bot.send_document = AsyncMock()
    db = manager.active
    for persisted in (True, False):
        if not persisted:
            # Exercise fallback without removing an active file.
            original_path = db.path
            db.path = tmp_path / "missing-export.json"
        document, used_disk = sysadmin_database._database_export_document(db)
        assert document.filename == ("database.json" if mode == "normal" else f"{mode}_database.json")
        assert used_disk is persisted
        assert json.loads(document.input_file_content) == db.snapshot()
        if not persisted:
            db.path = original_path
    await _route(context, query, "sysadmin:database")
    assert mode.capitalize() in context.bot.send_document.await_args.kwargs["caption"]
    before = {item.path: item.path.read_bytes() for item in (manager.normal, manager.testing, manager.showcase)
              if item is not None and item is not db}
    payload = db.snapshot()
    country = next(iter(payload["countries"]))
    payload["countries"][country]["resources"]["money"] = 543
    await _route(context, query, "sysadmin:database_upload")
    assert mode.capitalize() in query.edit_message_text.await_args.args[0]
    context.bot.get_file = AsyncMock(return_value=SimpleNamespace(
        download_as_bytearray=AsyncMock(return_value=bytearray(json.dumps(payload).encode()))))
    message = SimpleNamespace(date=_fresh_date(), edit_date=None, document=SimpleNamespace(file_id="offline"),
                              reply_text=AsyncMock())
    update = SimpleNamespace(effective_user=SimpleNamespace(id=91), message=message)
    contexts[11].user_data["old_draft"] = True
    generation = manager.generation
    await main.handle_document_message(update, context)
    assert manager.active is db and db.snapshot()["countries"][country]["resources"]["money"] == 543
    assert manager.generation == generation + 1 and contexts[11].user_data == {}
    assert db.snapshot()["event_fact_coverage"]["status"] == "incomplete_before_cutover"
    for path, content in before.items():
        assert path.read_bytes() == content
    written = db.path.read_bytes()
    await main.handle_document_message(update, context)
    assert db.path.read_bytes() == written  # Duplicate upload has no live input session.
    trades.reschedule_trade_timeouts(context)


@pytest.mark.anyio
async def test_showcase_rejects_stale_revoked_and_unauthorized_mutations(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    context, query = contexts[91], _query(date=_fresh_date())
    for actor in (11, 90):
        query.from_user.id = actor
        for action in ("showcase", "reset", "confirm:forged"):
            await _route(context, query, "sysadmin:showcase_mode:" + action)
            assert manager.mode == "normal" and manager.showcase is None
    query.from_user.id = 91
    await _route(context, query, "sysadmin:showcase_mode:showcase")
    callback = next(value for value in _callbacks(query) if ":confirm:" in value)
    manager.normal.remove_sysadmin(91)
    await _route(context, query, callback)
    assert manager.showcase is None
    manager.normal.add_sysadmin(91)
    manager.switch(app, mode="showcase", actor_user_id=91)
    before = manager.active.snapshot()
    stale = _query(date=datetime.now(timezone.utc) - timedelta(seconds=10))
    await _route(context, stale, "sysadmin:showcase_mode:reset")
    assert manager.active.snapshot() == before and not manager.showcase_backups.exists()
    with pytest.raises(ValueError, match="authority"):
        manager.reset_sandbox(app, mode="showcase", actor_user_id=11)
    with pytest.raises(ValueError, match="authority"):
        manager.switch(app, mode="normal", actor_user_id=11)


@pytest.mark.parametrize("failure", ["backup", "baseline", "replacement"])
def test_failed_reset_is_atomic_and_restart_keeps_progress(tmp_path, monkeypatch, failure):
    from bot.persistence import JsonStore
    manager, app, _ = _environment(tmp_path)
    manager.switch(app, mode="showcase", actor_user_id=91)
    manager.active.commit(lambda state: state["global_variables"].update(tension=17))
    before, content, generation = manager.active.snapshot(), manager.active.path.read_bytes(), manager.generation
    other = manager.normal.path.read_bytes()
    save = JsonStore.save
    def failing_save(store, payload):
        if (failure == "backup" and store.path.parent == manager.showcase_backups
                or failure == "baseline" and store.path == manager.showcase_baseline_path
                or failure == "replacement" and store.path == manager.showcase_path):
            raise OSError("injected")
        return save(store, payload)
    monkeypatch.setattr(JsonStore, "save", failing_save)
    with pytest.raises(OSError, match="injected"):
        manager.reset_sandbox(app, mode="showcase", actor_user_id=91)
    assert manager.active.snapshot() == before and manager.generation == generation
    assert manager.active.path.read_bytes() == content and manager.normal.path.read_bytes() == other
    assert Database(path=manager.showcase_path, remote_mirror=None).snapshot() == before


@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
@pytest.mark.parametrize("left,right", list(combinations(("database.json", "testing_database.json", "testing_baseline.json",
                                                          "showcase_database.json", "showcase_baseline.json"), 2)))
def test_all_runtime_paths_reject_aliases_before_switch(tmp_path, left, right, link_kind):
    manager, app, _ = _environment(tmp_path)
    source, target = tmp_path / left, tmp_path / right
    if not source.exists():
        source.write_text('{"sentinel": true}')
    original = source.read_bytes()
    if link_kind == "symlink":
        target.symlink_to(source)
    else:
        target.hardlink_to(source)
    with pytest.raises(ValueError, match="separate|symlink"):
        manager.switch(app, mode="showcase", actor_user_id=91)
    assert source.read_bytes() == original and manager.mode == "normal"


def test_failed_first_switch_and_corrupt_existing_showcase_are_not_reinitialized(tmp_path, monkeypatch):
    from bot.persistence import JsonStore
    manager, app, _ = _environment(tmp_path)
    original_save = JsonStore.save
    def fail_initial_save(store, payload):
        if store.path == manager.showcase_path:
            raise OSError("initial save failed")
        return original_save(store, payload)
    monkeypatch.setattr(JsonStore, "save", fail_initial_save)
    with pytest.raises(OSError):
        manager.switch(app, mode="showcase", actor_user_id=91)
    assert manager.showcase is None and manager.mode == "normal" and not manager.showcase_path.exists()
    monkeypatch.setattr(JsonStore, "save", original_save)
    manager.showcase_path.write_text('{"corrupt":')
    with pytest.raises(ValueError):
        manager.switch(app, mode="showcase", actor_user_id=91)
    assert manager.showcase_path.read_text() == '{"corrupt":' and manager.mode == "normal"


@pytest.mark.anyio
async def test_showcase_real_player_decision_move_and_audit_use_only_active_database(tmp_path, monkeypatch):
    manager, app, contexts = _environment(tmp_path)
    original = manager.normal.path.read_bytes()
    manager.switch(app, mode="showcase", actor_user_id=91)
    db, context = manager.active, contexts[11]
    db.register_player(11)
    db.add_player_country(11, "Gryffindor")
    query = _query(actor=11, date=_fresh_date())
    await _route(context, query, "menu:my_country")
    decision_menu = next(callback for callback in _callbacks(query) if callback.endswith(":decisions"))
    await _route(context, query, decision_menu)
    select = next(callback for callback in _callbacks(query) if ":decision_select:" in callback)
    await _route(context, query, select)
    audit = Mock()
    monkeypatch.setattr("bot.telegram.admin_moves.game_logger", audit)
    await _advance_move(contexts[91], _query(date=_fresh_date()))
    assert db.snapshot()["countries"]["Gryffindor"]["extra_resources"]["mana"] == 14
    assert audit.info.call_args.kwargs["extra"]["event"]["metadata"]["database_mode"] == "showcase"
    assert manager.normal.path.read_bytes() == original


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["testing", "showcase"])
async def test_upload_save_failure_retains_disk_state_and_retry_session(tmp_path, monkeypatch, mode):
    manager, app, contexts = _environment(tmp_path)
    manager.switch(app, mode=mode, actor_user_id=91)
    db, context, query = manager.active, contexts[91], _query(date=_fresh_date())
    await _route(context, query, "sysadmin:database_upload")
    before, content, generation = db.snapshot(), db.path.read_bytes(), manager.generation
    payload = db.snapshot()
    payload["global_variables"]["tension"] = 7
    context.bot.get_file = AsyncMock(return_value=SimpleNamespace(
        download_as_bytearray=AsyncMock(return_value=bytearray(json.dumps(payload).encode()))))
    message = SimpleNamespace(date=_fresh_date(), edit_date=None, document=SimpleNamespace(file_id="offline"),
                              reply_text=AsyncMock())
    monkeypatch.setattr(db._store, "save", Mock(side_effect=OSError("save failed")))
    await main.handle_document_message(SimpleNamespace(effective_user=SimpleNamespace(id=91),message=message),context)
    assert db.snapshot() == before and db.path.read_bytes() == content and manager.generation == generation
    assert context.user_data["awaiting_input"]["handler"] == "database_upload"
    assert Database(path=db.path,remote_mirror=None).snapshot() == before


@pytest.mark.anyio
@pytest.mark.parametrize("origin,target", [("normal", "showcase"), ("showcase", "testing")])
async def test_showcase_switch_serializes_inflight_move_and_rebinds_timers(tmp_path, origin, target):
    import asyncio
    manager, app, contexts = _environment(tmp_path)
    if origin != "normal":
        manager.switch(app, mode=origin, actor_user_id=91)
        manager.active.register_player(11)
    context = contexts[91]
    entered, release = asyncio.Event(), asyncio.Event()
    async def send_message(**kwargs):
        entered.set()
        await release.wait()
    context.bot.send_message.side_effect = send_message
    advancing = asyncio.create_task(_advance_move(context, _query(date=_fresh_date())))
    await entered.wait()
    switching = asyncio.create_task(_confirm_mode(context, _query(date=_fresh_date()), target))
    await asyncio.sleep(0)
    assert manager.mode == origin and not switching.done()
    release.set()
    await advancing
    await switching
    assert manager.mode == target
    old = manager.normal if origin == "normal" else manager.showcase
    assert old.snapshot()["global_variables"]["move_number"] == 2
    assert manager.active.snapshot()["global_variables"]["move_number"] == 1
    old_job = SimpleNamespace(data={"trade_id":"same-id", "database_generation":manager.generation-1},
                              schedule_removal=Mock())
    context.job_queue.jobs.return_value = (old_job,)
    manager.active.commit(lambda state: state["trades"].update({"same-id": {
        "trade_id": "same-id", "from_country": "A", "to_country": "B", "expires_at": 0,
        "offer_from": {}, "offer_to": {}, "trade_type": "peace",
    }}))
    trades.reschedule_trade_timeouts(context)
    old_job.schedule_removal.assert_called_once()
    assert context.job_queue.run_once.call_args.kwargs["data"] == {
        "trade_id":"same-id", "database_generation":manager.generation}
    before = manager.active.snapshot()
    await trades.trade_timeout_job(SimpleNamespace(application=app,user_data=None,job=old_job))
    assert manager.active.snapshot() == before


def test_both_sandboxes_and_reset_backups_never_access_fake_normal_mirror(tmp_path, monkeypatch):
    mirror = SimpleNamespace(download_to_file=Mock(return_value=False), upload_file=Mock(return_value=True))
    manager, app, _ = _environment(tmp_path, accepted=True, mirror=mirror)
    assert manager.normal.wait_for_remote(2)
    mirror.download_to_file.reset_mock()
    mirror.upload_file.reset_mock()
    discovery = Mock(side_effect=AssertionError("R2 discovery forbidden"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discovery)
    original = manager.normal.path.read_bytes()
    for mode in ("showcase", "testing", "showcase", "testing"):
        manager.switch(app, mode=mode, actor_user_id=91)
        MoveService(manager.active).progress(caps=manager.active.get_resource_caps(),expected_move=1)
        backup = manager.reset_sandbox(app,mode=mode,actor_user_id=91)
        assert backup.parent == (manager.showcase_backups if mode == "showcase" else manager.testing_backups)
        assert manager.active.remote_mirror is None and manager.active._store._remote_worker is None
    assert len(list(manager.showcase_backups.glob("*.json"))) == 2
    assert len(list(manager.testing_backups.glob("*.json"))) == 2
    assert manager.normal.path.read_bytes() == original
    discovery.assert_not_called()
    mirror.download_to_file.assert_not_called()
    mirror.upload_file.assert_not_called()
    assert manager.normal.shutdown_remote(2)


@pytest.mark.parametrize("directory", ["testing_backups", "showcase_backups"])
def test_linked_backup_directories_or_files_are_rejected(tmp_path, directory):
    manager, app, _ = _environment(tmp_path)
    backup_directory = tmp_path / directory
    backup_directory.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError,match="symlink"):
        manager.switch(app,mode="showcase",actor_user_id=91)
    backup_directory.unlink()
    backup_directory.mkdir()
    (backup_directory / "unsafe.json").hardlink_to(manager.normal.path)
    with pytest.raises(ValueError,match="separate"):
        manager.switch(app,mode="showcase",actor_user_id=91)


@pytest.mark.anyio
async def test_database_delete_confirmation_cannot_be_forged_replayed_or_cross_modes(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    manager.switch(app,mode="showcase",actor_user_id=91)
    context, query = contexts[91], _query(date=_fresh_date())
    context.bot.send_document = AsyncMock()
    before = manager.active.snapshot()
    await _route(context,query,"sysadmin:database_delete:confirm")
    assert manager.active.snapshot() == before
    await _route(context,query,"sysadmin:database_delete")
    callback = next(value for value in _callbacks(query) if ":confirm:" in value)
    manager.switch(app,mode="testing",actor_user_id=91)
    testing = manager.active.snapshot()
    await _route(context,query,callback)
    assert manager.active.snapshot() == testing and manager.showcase.snapshot() == before
    await _route(context,query,"sysadmin:database_delete")
    callback = next(value for value in _callbacks(query) if ":confirm:" in value)
    await _route(context,query,callback)
    assert not manager.active.snapshot()["countries"]
    content = manager.active.path.read_bytes()
    await _route(context,query,callback)
    assert manager.active.path.read_bytes() == content
    assert manager.showcase.snapshot() == before


@pytest.mark.parametrize("accepted", [False, True])
def test_testing_ignores_configured_players_roles_and_registration_credentials(tmp_path, accepted):
    from bot.config import PlayerSeed
    from bot.testing_seed import load_testing_seed
    manager, app, _ = _environment(tmp_path, accepted=accepted)
    manager.bootstrap_config.seed_players = [PlayerSeed(user_id=77, countries=["Testing"])]
    manager.bootstrap_config.admins = [78]
    manager.bootstrap_config.sysadmins = [79]
    manager.bootstrap_config.registration_password = "fixture-password"
    manager.switch(app, mode="testing", actor_user_id=91)
    expected = load_testing_seed()
    expected["sysadmins"] = [91]
    assert manager.testing.snapshot() == expected
    assert json.loads(manager.baseline_path.read_text()) == load_testing_seed()
    manager.switch(app, mode="showcase", actor_user_id=91)
    assert not manager.showcase.is_player_registered(77)
    assert not manager.showcase.get_registration_password()
