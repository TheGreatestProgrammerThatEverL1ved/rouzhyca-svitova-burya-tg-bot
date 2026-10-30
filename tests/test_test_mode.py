"""Whole-bot active ownership, confirmed mode UX and local-only campaign reset."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.config import BotConfig, CountryConfig
from bot.application import MoveService
from bot.database import Database, fresh_country_record
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram import trades
from bot.telegram.common import get_translator

main = importlib.import_module("bot.main")
ROOT = Path(__file__).resolve().parents[1]


def _environment(tmp_path, language="en", *, accepted=False, mirror=None):
    if accepted:
        payload = json.loads((ROOT / "config.json").read_text())
        payload["bot_token"] = "123:test"
        bootstrap = BotConfig.parse_obj(payload)
    else:
        bootstrap = BotConfig(bot_token="123:test", enable_i18n=True, default_language="uk",
                              countries=[CountryConfig(name="Testing", flag="🏳️", resources={"money": 100})],
                              seed_countries=["Testing"])
    config = bootstrap.copy(deep=True)
    normal = Database(path=tmp_path / "database.json", remote_mirror=mirror, enable_i18n=True)
    normal.set_default_language(language)
    normal.create_country("Normal", fresh_country_record({"name": "Normal", "resources": {"money": 50}}))
    normal.add_sysadmin(91)
    normal.add_admin(90)
    for actor in (11, 91):
        normal.register_player(actor)
        normal.set_player_language(actor, language)
    normal.add_player_country(11, "Normal")
    runtime = RuntimeConfig(config, normal, I18nManager(config))
    runtime.initialise()
    manager = RuntimeDatabaseManager(normal, bootstrap, runtime)
    application = SimpleNamespace(bot_data={"db": normal, "config": config, "runtime_config": runtime,
                                  "i18n": runtime.i18n, "database_manager": manager},
                                  user_data={11: {}, 91: {}})
    bot = SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock())
    job_queue = SimpleNamespace(run_once=Mock(), jobs=Mock(return_value=()),
                                scheduler=SimpleNamespace(timezone=timezone.utc))
    contexts = {actor: SimpleNamespace(application=application, user_data=session,
                                      bot=bot, job_queue=job_queue)
                for actor, session in application.user_data.items()}
    return manager, application, contexts


def _query(actor=91, message_id=1, *, date=None):
    return SimpleNamespace(from_user=SimpleNamespace(id=actor),
                           message=SimpleNamespace(chat_id=actor, message_id=message_id,
                               date=date or datetime.now(timezone.utc) + timedelta(seconds=1),
                               edit_date=None, delete=AsyncMock()),
                           answer=AsyncMock(), edit_message_text=AsyncMock())


async def _route(context, query, data):
    query.data = data
    await main.handle_callback(SimpleNamespace(callback_query=query), context)


async def _open_move_confirmation(context, query):
    before = context.application.bot_data["db"].snapshot()
    await _route(context, query, "admin:next_move:1")
    assert context.application.bot_data["db"].snapshot() == before
    return next(callback for callback in _callbacks(query)
                if callback.startswith("admin:next_move:confirm:"))


async def _advance_move(context, query):
    confirm = await _open_move_confirmation(context, query)
    await _route(context, query, confirm)


def _callbacks(query):
    return [button.callback_data for row in query.edit_message_text.await_args.kwargs[
        "reply_markup"].inline_keyboard for button in row]


async def _confirm(context, query, action):
    await _route(context, query, "sysadmin:test_mode:" + action)
    callback = next(value for value in _callbacks(query) if value.startswith("sysadmin:test_mode:confirm:"))
    await _route(context, query, callback)
    return callback


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_mode_root_confirmations_switch_both_ways_and_no_normal_writes(tmp_path, language):
    manager, app, contexts = _environment(tmp_path, language)
    context, query = contexts[91], _query()
    original, disk = manager.normal.snapshot(), manager.normal.path.read_bytes()
    await _route(context, query, "menu:sysadmin")
    await _route(context, query, "sysadmin:group:diagnostics")
    labels = [button.text for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row]
    assert I18nManager(app.bot_data["config"]).translate("test_mode", "status_off", language=language) in labels
    await _route(context, query, "sysadmin:test_mode:testing")
    assert not manager.is_testing
    assert ("whole bot" if language == "en" else "весь бот") in query.edit_message_text.await_args.args[0]
    await _route(context, query, "sysadmin:test_mode")  # Cancel
    assert not manager.is_testing
    await _confirm(context, query, "testing")
    assert manager.is_testing and app.bot_data["db"] is manager.testing
    assert manager.runtime.database is manager.testing
    assert app.bot_data["config"].default_language == "uk"
    assert manager.testing.get_enable_i18n() is True
    assert len(manager.testing.snapshot()["countries"]) == 18
    assert "Normal" not in manager.testing.snapshot()["countries"]
    assert 91 in manager.testing.list_sysadmins()
    manager.testing.register_player(91)
    manager.testing.set_player_language(91, language)
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=1)
    callback = await _confirm(context, query, "normal")
    assert not manager.is_testing and app.bot_data["db"] is manager.normal
    assert app.bot_data["config"].default_language == language
    assert manager.normal.snapshot() == original and manager.normal.path.read_bytes() == disk
    await _route(context, query, callback)  # consumed confirmation cannot toggle twice
    assert not manager.is_testing


def test_restart_defaults_normal_and_retains_testing_data(tmp_path):
    manager, app, _ = _environment(tmp_path)
    manager.switch(app, testing=True, actor_user_id=91)
    manager.testing.commit(lambda state: state["countries"]["Великобританія"]["resources"].update(money=777))
    restarted_normal = Database(path=manager.normal.path, remote_mirror=None)
    config = manager.bootstrap_config.copy(deep=True)
    runtime = RuntimeConfig(config, restarted_normal, I18nManager(config))
    runtime.initialise()
    restarted = RuntimeDatabaseManager(restarted_normal, manager.bootstrap_config, runtime)
    app.bot_data["database_manager"] = restarted
    assert not restarted.is_testing and restarted.active is restarted_normal
    restarted.switch(app, testing=True, actor_user_id=91)
    assert restarted.testing.snapshot()["countries"]["Великобританія"]["resources"]["money"] == 777


def test_testing_first_switch_creates_real_file_without_normal_players_or_shared_state(tmp_path):
    manager, app, _ = _environment(tmp_path, accepted=True)
    before, disk = manager.normal.snapshot(), manager.normal.path.read_bytes()
    assert before['players'] and before['countries']['Normal']['players']
    assert manager.testing is None
    assert not manager.testing_path.exists() and not manager.baseline_path.exists()
    assert not manager.showcase_path.exists()
    captured = manager.bootstrap_config.copy(deep=True)
    manager.switch(app, mode='testing', actor_user_id=91)
    testing = manager.testing
    assert testing.path == tmp_path / 'testing_database.json'
    assert testing.path.is_file() and manager.baseline_path.is_file()
    fresh = json.loads(testing.path.read_text())
    assert fresh == testing.snapshot()
    assert fresh['players'] == {}
    assert all(not c['players'] for c in fresh['countries'].values())
    assert fresh['sysadmins'] == [91]
    assert fresh['event_facts'] == fresh['trigger_occurrences'] == {}
    assert testing.remote_mirror is None and testing._store._remote_worker is None
    testing.register_player(123)
    testing.add_player_country(123, 'Великобританія')
    testing.upsert_control_decision('Великобританія', {'number': 1, 'description': 'Testing-only edit'})
    testing.commit(lambda state: state['countries']['Великобританія']['resources'].update(money=777))
    assert manager.normal.snapshot() == before and manager.normal.path.read_bytes() == disk
    assert manager.bootstrap_config == captured
    manager.switch(app, mode='normal', actor_user_id=91)
    manager.normal.commit(lambda state: state['countries']['Normal']['resources'].update(money=999))
    assert testing.snapshot()['countries']['Великобританія']['resources']['money'] == 777
    reloaded = Database(path=testing.path, remote_mirror=None)
    assert reloaded.snapshot() == testing.snapshot()
    assert reloaded.snapshot()['control_decisions']['Великобританія'][0]['description'] == 'Testing-only edit'
    assert not manager.showcase_path.exists()


def test_isolated_storage_never_discovers_or_uploads_to_normal_remote(tmp_path, monkeypatch):
    mirror = SimpleNamespace(download_to_file=Mock(return_value=False), upload_file=Mock(return_value=True))
    manager, app, _ = _environment(tmp_path, mirror=mirror)
    assert manager.normal.wait_for_remote(2)
    mirror.upload_file.reset_mock()
    monkeypatch.setattr("bot.database.R2Storage.from_env", Mock(side_effect=AssertionError("live discovery")))
    normal_bytes = manager.normal.path.read_bytes()
    manager.switch(app, testing=True, actor_user_id=91)
    manager.testing.commit(lambda state: state["countries"]["Великобританія"]["resources"].update(money=999))
    backup = manager.reset_testing(app, actor_user_id=91)
    assert backup.exists()
    assert manager.testing.remote_mirror is None
    assert manager.testing._store.remote_key == "data/testing_database.json"
    assert manager.testing._store._remote_worker is None
    mirror.upload_file.assert_not_called()
    assert manager.normal.path.read_bytes() == normal_bytes
    assert manager.normal.shutdown_remote(2)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_accepted_pristine_reset_confirmation_backup_access_and_only_testing(tmp_path, language):
    manager, app, contexts = _environment(tmp_path, language, accepted=True)
    context, query = contexts[91], _query()
    normal_bytes = manager.normal.path.read_bytes()
    await _confirm(context, query, "testing")
    baseline = manager.testing.snapshot()
    assert len(baseline["countries"]) == 18
    assert len(baseline["spirits"]) == 38 and len(baseline["trigger_definitions"]) == 17
    assert sum(len(entries) for entries in baseline["control_decisions"].values()) == 202
    for country in baseline["countries"].values():
        assert {"factories", "military_factories", "shipyards", "money", "oil", "steel", "divisions", "ships", "happiness"} <= country["resources"].keys()
        assert {"cap_exempt", "resource_caps", "deals", "can_trade", "disabled_resources", "players", "description", "national_goal"} <= country.keys()
    britain = baseline["countries"]["Великобританія"]
    assert britain["resources"]["money"] == 150 and britain["resources"]["factories"] == 2
    assert britain["extra_resources"]["imperial_influence"] == 50
    assert baseline["trigger_definitions"]["usa-trade-unlock"]["source"] == {
        "kind": "opening_move", "country": "США", "move": 3}
    assert baseline["countries"]["США"]["can_trade"] is False
    assert baseline["control_decisions"]["Греція"][-1]["name"] == "Кумедні й лихі пригоди Алексіса Зорбаса"
    belgium = baseline["control_decisions"]["Бельгія"]
    assert [(d["number"], d["name"]) for d in belgium[-2:]] == [
        (12, "Всесвітня виставка в Брюсселі"), (13, "«Сила слова»")]
    assert baseline["spirits"]["italy-spirit-01"]["name"] == "Італійська індустріалізація"
    assert baseline["trigger_counter_progress"]["italy-industrialization"]["remainder"] == 0
    assert baseline["trigger_definitions"]["italy-industrialization"]["source"] == {
        "kind": "construction_count", "country": "Італія", "types": ["factories"],
        "threshold": 2, "repeat": "each_threshold"}
    assert baseline["event_facts"] == baseline["trigger_occurrences"] == {}
    assert baseline["settings"]["enable_i18n"] is True and baseline["settings"]["default_language"] == "uk"
    manager.testing.register_player(91)
    manager.testing.set_player_language(91, language)
    for move in range(1, 4):
        MoveService(manager.testing).progress(caps={}, expected_move=move)
    changed = manager.testing.snapshot()
    assert changed["countries"]["США"]["can_trade"] is True
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=1)
    await _route(context, query, "sysadmin:test_mode:reset")
    assert manager.testing.snapshot() == changed
    assert ("only Testing DB" if language == "en" else "лише тестову БД") in query.edit_message_text.await_args.args[0]
    assert not list((tmp_path / "testing_backups").glob("*.json"))
    confirm = next(callback for callback in _callbacks(query) if ":confirm:" in callback)
    await _route(context, query, confirm)
    assert manager.is_testing and 91 in manager.testing.list_sysadmins()
    restored = manager.testing.snapshot()
    assert restored["countries"] == baseline["countries"]
    assert restored["control_decisions"] == baseline["control_decisions"]
    assert restored["spirits"] == baseline["spirits"]
    assert restored["trigger_definitions"] == baseline["trigger_definitions"]
    assert restored["trigger_counter_progress"] == baseline["trigger_counter_progress"]
    assert restored["global_variables"]["move_number"] == 1
    backups = list((tmp_path / "testing_backups").glob("*.json"))
    assert len(backups) == 1 and json.loads(backups[0].read_text()) == changed
    assert manager.baseline_path.exists()
    assert manager.normal.path.read_bytes() == normal_bytes
    await _route(context, query, confirm)
    assert len(list((tmp_path / "testing_backups").glob("*.json"))) == 1
    manager.switch(app, testing=False, actor_user_id=91)
    with pytest.raises(ValueError, match="only in Test Mode"):
        manager.reset_testing(app, actor_user_id=91)
    assert manager.normal.path.read_bytes() == normal_bytes


@pytest.mark.anyio
async def test_only_sysadmin_can_switch_or_reset_and_forged_confirmation_fails(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    context, query = contexts[91], _query(actor=90)
    for action in ("testing", "normal", "reset", "confirm:forged"):
        await _route(context, query, "sysadmin:test_mode:" + action)
        assert not manager.is_testing
        assert "not an administrator" in query.edit_message_text.await_args.args[0]
    query.from_user.id = 91
    await _route(context, query, "sysadmin:test_mode:confirm:forged")
    assert not manager.is_testing
    await _route(context, query, "sysadmin:test_mode:reset")
    assert not manager.is_testing and manager.testing is None


@pytest.mark.anyio
async def test_switch_invalidates_all_editor_player_sessions_callbacks_text_and_timers(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    for context in contexts.values():
        context.user_data.update(_database_generation=manager.generation,
                                 admin_state={"trigger_draft": {"name": "old"}},
                                 sysadmin_state={"flow": "database_upload"},
                                 country_view={"country": "Normal"}, trade_draft={"origin": "Normal"},
                                 awaiting_input={"flow": "admin", "handler": "country_goal"})
    app.bot_data.update(resource_caps={"stale": {}}, locale_overrides={"uk": {"stale": {}}},
                        tradable_resources=["stale"], resource_emojis={"stale": "X"})
    old_query = _query(actor=91, message_id=2, date=datetime.now(timezone.utc) - timedelta(seconds=10))
    context, query = contexts[91], _query()
    await _confirm(context, query, "testing")
    assert contexts[11].user_data == {}
    assert not {"trade_draft", "country_view", "awaiting_input", "admin_state"} & context.user_data.keys()
    assert not {"resource_caps", "tradable_resources", "resource_emojis"} & app.bot_data.keys()
    assert app.bot_data.get("locale_overrides", {}) == manager.testing.get_locale_overrides()
    old_query.data = "admin:next_move:1"
    before = manager.active.snapshot()
    await main.handle_callback(SimpleNamespace(callback_query=old_query), context)
    assert manager.active.snapshot() == before
    assert old_query.answer.await_args.kwargs["show_alert"] is True
    assert "Old buttons" in old_query.answer.await_args.args[0] or "Старі кнопки" in old_query.answer.await_args.args[0]
    # A queued callback from the same message ID still has the old message date.
    old_query.message.message_id = query.message.message_id
    await main.handle_callback(SimpleNamespace(callback_query=old_query), context)
    assert manager.active.snapshot() == before
    old_message = SimpleNamespace(date=datetime.now(timezone.utc) - timedelta(seconds=10), edit_date=None,
                                  reply_text=AsyncMock(), text="stale input")
    await main.handle_text_message(SimpleNamespace(effective_user=SimpleNamespace(id=91), message=old_message), context)
    await main.handle_document_message(SimpleNamespace(effective_user=SimpleNamespace(id=91), message=old_message), context)
    assert old_message.reply_text.await_count == 2
    timer = SimpleNamespace(application=app, user_data=None,
                            job=SimpleNamespace(data={"trade_id": "1", "database_generation": manager.generation - 1}))
    await trades.trade_timeout_job(timer)
    assert manager.active.snapshot() == before


def test_switch_uses_each_databases_i18n_overrides_caps_and_preferences(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    manager.normal.set_enable_i18n(False)
    manager.normal.set_default_language("en")
    manager.normal.set_locale_override("en", "welcome", "intro", "NORMAL")
    manager.normal.set_resource_cap("money", {"max": 60})
    manager.normal.set_tradable_resources(["steel"])
    manager.runtime.refresh_i18n()
    disk = manager.normal.path.read_bytes()
    manager.switch(app, testing=True, actor_user_id=91)
    manager.testing.set_locale_override("uk", "welcome", "intro", "ТЕСТ")
    seed_caps = manager.testing.get_resource_caps()
    manager.testing.set_resource_cap("money", {"max": 75})
    manager.testing.set_tradable_resources(["oil"])
    assert get_translator(contexts[91], 91)("welcome", "intro") == "ТЕСТ"
    assert manager.runtime.resource_caps == {**seed_caps, "money": {"max": 75}}
    assert manager.runtime.tradable_resources == ["oil"]
    assert app.bot_data["config"].enable_i18n is True
    manager.switch(app, testing=False, actor_user_id=91)
    assert get_translator(contexts[91], 91)("welcome", "intro") == "NORMAL"
    assert manager.runtime.resource_caps == {"money": {"max": 60}}
    assert manager.runtime.tradable_resources == ["steel"]
    assert app.bot_data["config"].enable_i18n is False and app.bot_data["config"].default_language == "en"
    assert manager.normal.path.read_bytes() == disk


@pytest.mark.anyio
async def test_player_and_admin_real_routes_commit_to_active_database_only(tmp_path, monkeypatch):
    manager, app, contexts = _environment(tmp_path)
    disk = manager.normal.path.read_bytes()
    manager.switch(app, testing=True, actor_user_id=91)
    manager.testing.create_country("Testing", fresh_country_record({"name": "Testing", "resources": {"money": 100}}))
    manager.testing.register_player(11)
    manager.testing.add_player_country(11, "Testing")
    manager.testing.upsert_control_decision("Testing", {"number": 1, "name": "Test decision", "resource_changes": {"money": 7}})
    player_query, admin_query = _query(actor=11), _query()
    await _route(contexts[11], player_query, "menu:my_country")
    assert "Testing" in player_query.edit_message_text.await_args.args[0]
    decision_menu = next(callback for callback in _callbacks(player_query) if callback.endswith(":decisions"))
    await _route(contexts[11], player_query, decision_menu)
    select = next(callback for callback in _callbacks(player_query) if ":decision_select:" in callback)
    await _route(contexts[11], player_query, select)
    assert manager.testing.snapshot()["control_decision_choices"]
    audit = Mock()
    monkeypatch.setattr("bot.telegram.admin_moves.game_logger", audit)
    await _advance_move(contexts[91], admin_query)
    assert audit.info.call_args.kwargs["extra"]["event"]["metadata"]["database_mode"] == "testing"
    assert manager.testing.snapshot()["global_variables"]["move_number"] == 2
    assert manager.testing.snapshot()["countries"]["Testing"]["resources"]["money"] == 107
    assert manager.normal.path.read_bytes() == disk
    await _route(contexts[11], player_query, "trade:start")
    assert contexts[11].user_data["trade_draft"]["origin"] == "Testing"


def test_reset_save_failure_retains_active_state_and_normal_bytes(tmp_path, monkeypatch):
    manager, app, _ = _environment(tmp_path)
    manager.switch(app, testing=True, actor_user_id=91)
    for move in range(1, 4):
        MoveService(manager.testing).progress(caps={}, expected_move=move)
    before, normal_disk = manager.testing.snapshot(), manager.normal.path.read_bytes()
    generation = manager.generation
    monkeypatch.setattr(manager.testing._store, "save", Mock(side_effect=OSError("failed")))
    with pytest.raises(OSError, match="failed"):
        manager.reset_testing(app, actor_user_id=91)
    assert manager.is_testing and manager.generation == generation
    assert manager.testing.snapshot() == before
    assert manager.normal.path.read_bytes() == normal_disk
    assert list((tmp_path / "testing_backups").glob("*.json"))


@pytest.mark.anyio
async def test_switch_waits_for_inflight_handler_and_notifications(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    context, query = contexts[91], _query()
    entered, release = asyncio.Event(), asyncio.Event()
    async def send_message(**kwargs):
        entered.set()
        await release.wait()
    confirm = await _open_move_confirmation(context, query)
    context.bot.send_message.side_effect = send_message
    advancing = asyncio.create_task(_route(context, query, confirm))
    await entered.wait()
    switch_query = _query(message_id=2)
    switching = asyncio.create_task(_confirm(context, switch_query, "testing"))
    await asyncio.sleep(0)
    assert not manager.is_testing and not switching.done()
    release.set()
    await advancing
    await switching
    assert manager.is_testing
    assert manager.normal.snapshot()["global_variables"]["move_number"] == 2
    assert manager.testing.snapshot()["global_variables"]["move_number"] == 1


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_player_spirits_conditional_prices_scheduled_outcome_and_trigger_choice(tmp_path, language):
    from bot.application import SpiritService, TriggerService
    manager, app, contexts = _environment(tmp_path)
    disk = manager.normal.path.read_bytes()
    manager.switch(app, testing=True, actor_user_id=91)
    db, context = manager.testing, contexts[11]
    db.create_country("Testing", fresh_country_record({"name": "Testing", "resources": {"money": 100}}))
    db.register_player(11)
    db.set_player_language(11, language)
    db.add_player_country(11, "Testing")
    SpiritService(db).save(actor_user_id=91, candidate={
        "id": "alpha-spirit", "country": "Testing", "name": "Campaign spirit",
        "description": "Accepted campaign description", "active": True,
        "modifiers": {"factory_production": 1.5},
    })
    db.create_campaign_modifier({"name": "Conditional price", "enabled": True,
        "target_mode": "one", "target_countries": ["Testing"],
        "modifier_key": "factory_cost_multiplier", "multiplier": 0.5,
        "conditions": ["money >= 100"]})
    db.create_scheduled_effect({"name": "Scheduled aid", "enabled": True,
        "scope": "country", "target_mode": "one", "target_countries": ["Testing"],
        "start_move": 1, "end_move": 1, "every_moves": 1,
        "conditions": [], "resource_changes": {"money": 5}, "global_changes": {}})
    decision = db.upsert_control_decision("Testing", {"number": 1, "name": "Choice source"})
    TriggerService(db).save(actor_user_id=91, candidate={
        "name": "Player choice", "enabled": True, "delay_moves": 1,
        "source": {"kind": "decision_used", "country": "Testing", "decision_id": decision["id"]},
        "conditions": [], "action": {"kind": "resolution",
            "title": {"en": "Aid choice", "uk": "Вибір допомоги"}, "description": "Campaign choice",
            "stages": [{"id": "choice", "kind": "choice",
                "scope": {"kind": "country", "country": "Testing"},
                "options": [{"id": "yes", "label": {"en": "Accept aid", "uk": "Прийняти допомогу"},
                    "result": "success", "effects": [{"type": "add_resource", "target": "acting",
                                                         "resource": "money", "value": 3}]}]}]}})
    query = _query(actor=11)
    await _route(context, query, "menu:my_country")
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    purchase = next(button for row in markup.inline_keyboard for button in row if ":buy:factories" in button.callback_data)
    assert "100" in purchase.text  # Conditional pricing halves the default 200 cost.
    spirit_menu = next(callback for callback in _callbacks(query) if ":spirits:" in callback)
    decision_menu = next(callback for callback in _callbacks(query) if callback.endswith(":decisions"))
    await _route(context, query, spirit_menu)
    translate = get_translator(context, 11)
    assert translate("country_view", "spirits_heading") in query.edit_message_text.await_args.args[0]
    detail = next(callback for callback in _callbacks(query) if ":spirit:" in callback)
    await _route(context, query, detail)
    assert translate("modifiers", "factory_production") in query.edit_message_text.await_args.args[0]
    await _route(context, query, decision_menu)
    select = next(callback for callback in _callbacks(query) if ":decision_select:" in callback)
    await _route(context, query, select)
    await _advance_move(contexts[91], _query())
    assert db.snapshot()["countries"]["Testing"]["resources"]["money"] == 105
    await _route(context, query, "menu:my_country")
    assert "105" in query.edit_message_text.await_args.args[0]
    await _route(context, query, "r:i")
    assert translate("resolution", "inbox_heading") in query.edit_message_text.await_args.args[0]
    assert ("Aid choice" if language == "en" else "Вибір допомоги") in query.edit_message_text.await_args.args[0]
    view = next(callback for callback in _callbacks(query) if callback.startswith("r:v:"))
    await _route(context, query, view)
    assert ("Accept aid" if language == "en" else "Прийняти допомогу") in query.edit_message_text.await_args.args[0]
    response = next(callback for callback in _callbacks(query) if ":yes:" in callback)
    await _route(context, query, response)
    assert db.snapshot()["countries"]["Testing"]["resources"]["money"] == 108
    assert next(iter(db.snapshot()["resolutions"].values()))["status"] == "resolved"
    assert manager.normal.path.read_bytes() == disk


def test_trade_timers_are_replaced_and_bound_to_active_generation(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    context = contexts[91]
    old_job = SimpleNamespace(data={"trade_id": "same-id", "database_generation": 0}, schedule_removal=Mock())
    unrelated = SimpleNamespace(data={"other": True}, schedule_removal=Mock())
    context.job_queue.jobs.return_value = (old_job, unrelated)
    manager.switch(app, testing=True, actor_user_id=91)
    # A colliding ID must acquire the Testing generation, never retain the Normal timer.
    manager.testing.commit(lambda state: state["trades"].update({"same-id": {
        "trade_id": "same-id", "from_country": "A", "to_country": "B", "expires_at": 0,
        "offer_from": {}, "offer_to": {}, "trade_type": "peace",
    }}))
    trades.reschedule_trade_timeouts(context)
    old_job.schedule_removal.assert_called_once()
    unrelated.schedule_removal.assert_not_called()
    assert context.job_queue.run_once.call_args.kwargs["data"] == {
        "trade_id": "same-id", "database_generation": manager.generation}
    assert context.job_queue.run_once.call_args.kwargs["when"] == 0


@pytest.mark.parametrize("existing", [False, True])
def test_composition_bootstraps_current_defaults_and_preserves_existing_settings(tmp_path, monkeypatch, existing):
    payload = json.loads((ROOT / "config.json").read_text())
    payload["bot_token"] = "123:test"
    config = BotConfig.parse_obj(payload)
    path = tmp_path / "database.json"
    if existing:
        db = Database(path=path, remote_mirror=None, default_language="en", enable_i18n=False)
    else:
        db = Database(path=path, remote_mirror=None, default_language=config.default_language,
                      enable_i18n=config.enable_i18n)
    monkeypatch.setattr(main, "Database", lambda **kwargs: db)
    _, app = main.build_application(config)
    assert db.get_enable_i18n() is (not existing)
    assert config.default_language == ("en" if existing else "uk")
    assert app.bot_data["database_manager"].active is db
