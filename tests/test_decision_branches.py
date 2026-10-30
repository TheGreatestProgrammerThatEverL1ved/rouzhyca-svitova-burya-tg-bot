from __future__ import annotations

import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.moves import StaleMoveError
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from bot.domain.decision_branches import normalize_player_branch
from bot.i18n import I18nManager
from bot.telegram import admin_moves
from bot.telegram.admin_decision_branches import (_apply_control_decision_branch_effects,
                                                  _apply_control_decision_branch_name)
from bot.telegram.admin_decisions import _apply_control_decision_uses
from bot.telegram.admin_primitives import parse_branch_effects
from bot.telegram.admin_help import admin_help_text, validation_text
from bot.telegram.branch_presentation import branch_summary
from bot.telegram.resolutions import show_detail


main = importlib.import_module("bot.main")


def _country(money=10):
    return {"name": "A", "resources": {"money": money, "factories": 0, "military_factories": 0,
                          "happiness": 0, "divisions": 0, "ships": 0},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {},
            "players": [], "deals": []}


def _branch():
    return {"options": [
        {"id": "factory", "label": {"en": "Factory <one>", "uk": "Фабрика <одна>"},
         "effects": [{"type": "add_resource", "target": "acting",
                      "resource": "factories", "value": 1}]},
        {"id": "military", "label": {"en": "Military factory", "uk": "Військова фабрика"},
         "effects": [{"type": "add_resource", "target": "acting",
                      "resource": "money", "value": -5},
                     {"type": "add_resource", "target": "acting",
                      "resource": "military_factories", "value": 1}]},
    ]}


def _binding_branch(kind):
    branch = _branch()
    effect = branch["options"][0]["effects"][0]
    if kind == "country":
        effect["target"] = {"binding": "recipient"}
    else:
        effect["resource"] = {"binding": "chosen_resource"}
    return branch


def _world(tmp_path, *, money=10):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.create_country("A", _country(money))
    for actor in (11, 12):
        db.register_player(actor)
        db.add_player_country(actor, "A")
    config = BotConfig(bot_token="123:test", admins=[90], sysadmins=[91], enable_i18n=True)
    return db, config


def _decision(db):
    return db.upsert_control_decision("A", {
        "number": 1, "name": "Build", "description": "Choose later <safe>",
        "resource_changes": {"money": 2},
        "effects": [{"type": "add_resource", "target": "acting",
                     "resource": "happiness", "value": 3}],
        "player_branch": _branch(),
    })


def _context(db, config):
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={"db": db, "config": config,
                                              "i18n": I18nManager(config),
                                              "resource_emojis": {}, "resource_caps": {}}),
        user_data={},
        bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()),
    )


def _query(actor, data):
    message = SimpleNamespace(chat_id=actor, message_id=1,
                              chat=SimpleNamespace(id=actor), delete=AsyncMock())
    return SimpleNamespace(data=data, from_user=SimpleNamespace(id=actor),
                           message=message, answer=AsyncMock(),
                           edit_message_text=AsyncMock())


async def _route(context, actor, data):
    query = _query(actor, data)
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    return query


async def _confirm_next_move(context):
    before = context.application.bot_data["db"].snapshot()
    query = await _route(context, 90, "admin:next_move:1")
    assert context.application.bot_data["db"].snapshot() == before
    confirm = next(button.callback_data for button in _buttons(query)
                   if button.callback_data.startswith("admin:next_move:confirm:"))
    return await _route(context, 90, confirm)


def _buttons(query):
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    return [button for row in markup.inline_keyboard for button in row]


def test_definition_reload_partial_edit_and_legacy_compatibility(tmp_path):
    db, _ = _world(tmp_path)
    saved = db.upsert_control_decision("A", {
        "number": 1, "name": "Build", "description": "Choose later",
        "resource_changes": {"money": 2}, "conditions": ["money >= 0"],
        "effects": parse_branch_effects("set factories=0"),
        "player_branch": _branch(),
    })
    original = deepcopy(saved["player_branch"])
    assert db.list_control_decisions("A")[0]["player_branch"] == original
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.list_control_decisions("A")[0]["player_branch"] == original
    edited = reloaded.upsert_control_decision("A", {"number": 1, "name": "Renamed", "id": saved["id"]},
                                             expected_revision=1)
    assert edited["id"] == saved["id"] and edited["revision"] == 2
    assert edited["player_branch"] == original
    assert edited["resource_changes"] == saved["resource_changes"]
    assert edited["conditions"] == saved["conditions"]
    assert edited["effects"] == saved["effects"]
    branch_edit = reloaded.upsert_control_decision("A", {
        "number": 1, "id": saved["id"], "player_branch": _branch()}, expected_revision=2)
    assert branch_edit["name"] == "Renamed"
    assert branch_edit["resource_changes"] == saved["resource_changes"]
    assert branch_edit["conditions"] == saved["conditions"]
    assert branch_edit["effects"] == saved["effects"]
    with pytest.raises(ValueError, match="changed by another Admin"):
        reloaded.upsert_control_decision("A", dict(edited, name="Stale"), expected_revision=2)
    unbranched = reloaded.upsert_control_decision("A", {"number": 2, "name": "Legacy",
                                                   "resource_changes": {"money": 3}})
    assert "player_branch" not in unbranched
    assert "player_branch" not in Database(path=db.path, remote_mirror=None).list_control_decisions("A")[1]
    cleared = reloaded.upsert_control_decision("A", {"number": 1, "player_branch": None},
                                               expected_revision=3)
    assert "player_branch" not in cleared


@pytest.mark.parametrize("kind", ["country", "resource"])
def test_upsert_rejects_runtime_branch_bindings_but_phase2_keeps_them(tmp_path, kind):
    db, _ = _world(tmp_path)
    branch = _binding_branch(kind)
    with pytest.raises(ValueError, match="runtime .* selection"):
        db.upsert_control_decision("A", {"number": 1, "name": "Unsupported",
                                         "player_branch": branch})
    assert db.list_control_decisions("A") == []
    # Phase 2 typed effects remain source-neutral for later workflows.
    from bot.domain.effects import normalize_effects
    assert normalize_effects(branch["options"][0]["effects"])


def test_self_contained_acting_fixed_and_global_branch_effects_round_trip(tmp_path):
    db, config = _world(tmp_path)
    country_b = _country(10)
    country_b["name"] = "B"
    db.create_country("B", country_b)
    branch = _branch()
    branch["options"][0]["effects"] = [
        {"type": "add_resource", "target": "acting", "resource": "factories", "value": 1},
        {"type": "add_resource", "target": {"fixed": "B"}, "resource": "money", "value": 4},
        {"type": "add_global", "name": "tension", "value": 2},
    ]
    saved = db.upsert_control_decision("A", {"number": 1, "name": "Choose",
                                               "player_branch": branch})
    restored = Database(path=db.path, remote_mirror=None)
    assert restored.list_control_decisions("A")[0]["player_branch"] == saved["player_branch"]
    DecisionWarService(restored).select_decision(country="A", number=1)
    MoveService(restored).progress(caps={}, expected_move=1)
    record = next(iter(restored.snapshot()["resolutions"].values()))
    assert record["available_move"] == 2
    assert record["target_bindings"] == {"countries": {}, "resources": {}}
    assert all(effect["target"] == "acting" or "fixed" in effect["target"]
               for option in record["stages"][0]["options"] for effect in option["effects"]
               if effect["type"] != "add_global")
    assert restored.snapshot()["countries"]["B"]["resources"]["money"] == 10
    response = ResolutionService(restored, config=config).respond(
        resolution_id=record["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="factory", actor_user_id=11)
    assert response.status == "resolved"
    state = restored.snapshot()
    assert state["countries"]["A"]["resources"]["factories"] == 1
    assert state["countries"]["B"]["resources"]["money"] == 14
    assert state["global_variables"]["tension"] == 2


def test_consumption_timing_replay_reload_and_fresh_decision(tmp_path):
    db, config = _world(tmp_path)
    saved = _decision(db)
    db.upsert_control_decision("A", {"number": 2, "name": "Ordinary", "resource_changes": {"money": 3}})
    selector = DecisionWarService(db)
    assert selector.select_decision(country="A", number=1).status == "saved"
    assert selector.select_decision(country="A", number=2).status == "saved"
    assert selector.select_decision(country="A", number=1).status == "saved"
    assert db.snapshot()["resolutions"] == {}
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.applied_decisions["A"]["branch_pending"] is True
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == 12
    assert state["countries"]["A"]["resources"]["happiness"] == 3
    assert state["countries"]["A"]["resources"]["factories"] == 0
    assert len(result.created_resolution_ids) == len(state["resolutions"]) == 1
    use = uses(state, country="A")[0]
    record = next(iter(state["resolutions"].values()))
    assert record["source"]["use_id"] == use["id"]
    assert record["source"]["id"] == saved["id"]
    assert record["source"]["definition"] == saved
    assert record["available_move"] == 2
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert len(db.snapshot()["resolutions"]) == len(uses(db.snapshot(), country="A")) == 1
    restored = Database(path=db.path, remote_mirror=None)
    assert ResolutionService(restored, config=config).view(record["id"])["available"]
    assert DecisionWarService(restored).select_decision(country="A", number=2).status == "saved"
    assert restored.snapshot()["control_decision_choices"]["A"]["move"] == 2
    assert ResolutionService(restored, config=config).respond(
        resolution_id=record["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="military", actor_user_id=11).status == "resolved"
    assert restored.snapshot()["countries"]["A"]["resources"]["money"] == 7
    assert restored.snapshot()["countries"]["A"]["resources"]["military_factories"] == 1
    MoveService(restored).progress(caps={}, expected_move=2)
    assert restored.snapshot()["countries"]["A"]["resources"]["money"] == 10
    assert len(uses(restored.snapshot(), country="A")) == 2
    assert len(restored.snapshot()["resolutions"]) == 1


@pytest.mark.parametrize("mutate", [
    lambda branch: branch["options"].pop(),
    lambda branch: branch["options"][1].update(id="factory"),
    lambda branch: branch["options"][0].update(effects=[{"type": "eval", "value": "money + 1"}]),
    lambda branch: branch["options"][0].update(label={"en": "Factory"}),
    lambda branch: branch["options"][0].update(effects=[
        {"type": "add_resource", "target": "acting", "resource": "money", "value": 1}
        for _ in range(9)]),
])
def test_invalid_branch_definitions_are_rejected(tmp_path, mutate):
    db, _ = _world(tmp_path)
    branch = _branch()
    mutate(branch)
    with pytest.raises(ValueError):
        normalize_player_branch(branch)
    with pytest.raises(ValueError):
        db.upsert_control_decision("A", {"number": 1, "name": "Invalid",
                                         "player_branch": branch})
    assert db.list_control_decisions("A") == []


def test_failed_branched_source_eligibility_creates_no_request(tmp_path):
    db, _ = _world(tmp_path)
    db.upsert_control_decision("A", {"number": 1, "name": "Needs money",
                                     "conditions": ["money >= 10"],
                                     "player_branch": _branch()})
    DecisionWarService(db).select_decision(country="A", number=1)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=0))
    MoveService(db).progress(caps={}, expected_move=1)
    assert uses(db.snapshot(), country="A") == []
    assert db.snapshot()["resolutions"] == {}


@pytest.mark.parametrize("bad_branch", [
    _binding_branch("country"),
    _binding_branch("resource"),
    {"options": "not a list"},
    {"options": [
        {"id": "fixed", "label": {"en": "Fixed", "uk": "Задана"},
         "effects": [{"type": "add_resource", "target": {"fixed": "Missing"},
                      "resource": "money", "value": 1}]},
        {"id": "other", "label": {"en": "Other", "uk": "Інший"}, "effects": []},
    ]},
])
def test_persisted_bad_branch_skips_only_its_decision_and_keeps_other_country(tmp_path, bad_branch):
    db, _ = _world(tmp_path)
    country_b = _country(7)
    country_b["name"] = "B"
    country_b["resources"]["factories"] = 1
    db.create_country("B", country_b)
    _decision(db)
    db.upsert_control_decision("B", {"number": 1, "name": "Valid",
                                     "resource_changes": {"money": 3}})
    DecisionWarService(db).select_decision(country="A", number=1)
    DecisionWarService(db).select_decision(country="B", number=1)
    db.commit(lambda state: state["control_decisions"]["A"][0].update(
        player_branch=deepcopy(bad_branch)))
    restored = Database(path=db.path, remote_mirror=None)
    persisted = restored.list_control_decisions("A")[0]
    assert persisted["name"] == "Build"
    assert persisted["resource_changes"] == {"money": 2}
    assert persisted["effects"][0]["resource"] == "happiness"
    assert persisted["player_branch"] == bad_branch
    translate = I18nManager(BotConfig(bot_token="123:test", enable_i18n=True)).get_translator("en")
    summary = branch_summary(persisted["player_branch"], "en", translate)
    assert "invalid" in summary or "Missing.money" in summary
    result = MoveService(restored).progress(caps={}, expected_move=1)
    state = restored.snapshot()
    assert result.failed_decisions["A"]["reason"] == "invalid_branch"
    assert result.failed_decisions["A"]["detail"]
    assert result.applied_decisions["B"]["number"] == 1
    assert state["countries"]["A"]["resources"]["money"] == 10
    assert state["countries"]["A"]["resources"]["happiness"] == 0
    assert state["countries"]["A"]["resources"]["factories"] == 0
    assert state["countries"]["B"]["resources"]["money"] == 60
    assert state["countries"]["B"]["resources"]["factories"] == 1
    assert uses(state, country="A") == []
    assert len(uses(state, country="B")) == 1
    assert state["resolutions"] == {}
    assert state["global_variables"]["move_number"] == 2
    repaired = restored.upsert_control_decision(
        "A", {"number": 1, "player_branch": None}, expected_revision=persisted["revision"])
    assert "player_branch" not in repaired
    assert repaired["resource_changes"] == {"money": 2}
    assert repaired["effects"][0]["resource"] == "happiness"


@pytest.mark.parametrize("branched", [False, True])
def test_disabling_selected_decision_before_close_prevents_consumption(tmp_path, branched):
    db, _ = _world(tmp_path)
    definition = {"number": 1, "name": "Can disable",
                  "resource_changes": {"money": 2}}
    if branched:
        definition["player_branch"] = _branch()
    db.upsert_control_decision("A", definition)
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    db.upsert_control_decision("A", {"number": 1, "enabled": False}, expected_revision=1)
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert "A" not in result.applied_decisions
    assert uses(db.snapshot(), country="A") == []
    assert db.snapshot()["resolutions"] == {}
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 10


@pytest.mark.anyio("asyncio")
async def test_routed_next_move_reports_bad_branch_and_still_commits_other_country(tmp_path):
    db, config = _world(tmp_path)
    country_b = _country(7)
    country_b["name"] = "B"
    country_b["resources"]["factories"] = 1
    db.create_country("B", country_b)
    _decision(db)
    db.upsert_control_decision("B", {"number": 1, "name": "Valid",
                                     "resource_changes": {"money": 3}})
    DecisionWarService(db).select_decision(country="A", number=1)
    DecisionWarService(db).select_decision(country="B", number=1)
    db.commit(lambda state: state["control_decisions"]["A"][0].update(
        player_branch=_binding_branch("country")))
    context = _context(db, config)
    await _confirm_next_move(context)
    state = db.snapshot()
    assert state["global_variables"]["move_number"] == 2
    assert state["countries"]["A"]["resources"]["money"] == 10
    assert state["countries"]["B"]["resources"]["money"] == 60
    assert uses(state, country="A") == [] and len(uses(state, country="B")) == 1
    assert state["resolutions"] == {}
    assert any("player choice is misconfigured" in call.kwargs["text"]
               for call in context.bot.send_message.await_args_list)


def test_cleared_selection_and_ordinary_decision_keep_legacy_path(tmp_path):
    db, config = _world(tmp_path)
    _decision(db)
    ordinary = db.upsert_control_decision("A", {"number": 2, "name": "Ordinary",
                                                   "resource_changes": {"money": 3}})
    selector = DecisionWarService(db)
    assert selector.select_decision(country="A", number=1).status == "saved"
    assert selector.select_decision(country="A", number=None).status == "cleared"
    assert selector.select_decision(country="A", number=2).status == "saved"
    context = _context(db, config)
    import asyncio
    asyncio.run(admin_moves.perform_next_move(context, config, db, expected_move=1))
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == 13
    assert state["resolutions"] == {}
    assert [use["definition_id"] for use in uses(state, country="A")] == [ordinary["id"]]
    broadcasts = [call.kwargs["text"] for call in context.bot.send_message.await_args_list]
    assert any("#2 Ordinary" in text for text in broadcasts)
    assert not any("player choice available next move" in text for text in broadcasts)


def test_save_failure_and_resolution_cost_failure_keep_source_use(tmp_path):
    db, config = _world(tmp_path, money=0)
    db.upsert_control_decision("A", {"number": 1, "name": "Cost later",
                                     "player_branch": _branch()})
    DecisionWarService(db).select_decision(country="A", number=1)
    save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failed"))
    with pytest.raises(OSError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()["resolutions"] == {}
    assert uses(db.snapshot(), country="A") == []
    db._store.save = save
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    with pytest.raises(EffectError, match="negative resource"):
        ResolutionService(db, config=config).respond(
            resolution_id=record["id"], expected_revision=1, stage_id="choice",
            expected_stage_revision=1, option_id="military", actor_user_id=11)
    assert len(uses(db.snapshot(), country="A")) == 1
    assert db.snapshot()["resolutions"][record["id"]]["status"] == "pending"
    assert db.snapshot()["countries"]["A"]["resources"]["military_factories"] == 0


def test_decision_request_unavailable_in_source_move_and_reloaded_pending(tmp_path):
    db, config = _world(tmp_path)
    _decision(db)
    DecisionWarService(db).select_decision(country="A", number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    db.commit(lambda state: state["global_variables"].update(move_number=1))
    restored = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(restored, config=config)
    assert service.view(record["id"])["available"] is False
    assert service.respond(resolution_id=record["id"], expected_revision=1,
                           stage_id="choice", expected_stage_revision=1,
                           option_id="factory", actor_user_id=11).status == "unavailable"
    assert restored.snapshot()["resolutions"][record["id"]]["status"] == "pending"
    restored.commit(lambda state: state["global_variables"].update(move_number=2))
    assert ResolutionService(Database(path=db.path, remote_mirror=None), config=config).view(
        record["id"])["available"] is True


def test_two_controllers_racing_one_outcome(tmp_path):
    db, config = _world(tmp_path)
    _decision(db)
    DecisionWarService(db).select_decision(country="A", number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    service = ResolutionService(db, config=config)
    def respond(pair):
        actor, option = pair
        return service.respond(resolution_id=record["id"], expected_revision=1,
                               stage_id="choice", expected_stage_revision=1,
                               option_id=option, actor_user_id=actor).status
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(respond, [(11, "factory"), (12, "military")]))
    assert sorted(statuses) == ["already_resolved", "resolved"]
    assert len(db.snapshot()["resolutions"][record["id"]]["responses"]) == 1


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_routed_telegram_selection_move_inbox_response_and_stale_buttons(tmp_path, language):
    db, config = _world(tmp_path)
    for actor in (11, 12):
        db.set_player_language(actor, language)
    _decision(db)
    context = _context(db, config)
    country = await _route(context, 11, "menu:my_country")
    country_button = next(button.callback_data for button in _buttons(country)
                          if button.callback_data.endswith(":decisions"))
    selector = await _route(context, 11, country_button)
    label = "Factory &lt;one&gt;" if language == "en" else "Фабрика &lt;одна&gt;"
    assert label in selector.edit_message_text.await_args.args[0]
    selected = next(button.callback_data for button in _buttons(selector)
                    if ":decision_select:1:" in button.callback_data)
    await _route(context, 11, selected)
    assert db.snapshot()["resolutions"] == {}
    await _confirm_next_move(context)
    record = next(iter(db.snapshot()["resolutions"].values()))
    stale_move = await _route(context, 90, "admin:next_move:1")
    assert stale_move.answer.await_args.kwargs["show_alert"] is True
    assert len(uses(db.snapshot(), country="A")) == len(db.snapshot()["resolutions"]) == 1
    assert any(call.kwargs.get("reply_markup") for call in context.bot.send_message.await_args_list)
    move_texts = [call.kwargs["text"] for call in context.bot.send_message.await_args_list]
    assert any("#1 Build" in text and label in text and
               ("Options:" if language == "en" else "Варіанти:") in text
               for text in move_texts)
    assert not any(("Factories +1" if language == "en" else "Фабрики +1") in text for text in move_texts)
    inbox = await _route(context, 11, "r:i")
    detail_button = next(button.callback_data for button in _buttons(inbox)
                         if button.callback_data.startswith("r:v:"))
    detail = await _route(context, 11, detail_button)
    assert label in detail.edit_message_text.await_args.args[0]
    response = next(button.callback_data for button in _buttons(detail)
                    if ":factory:" in button.callback_data)
    assert len(response.encode()) <= 64
    outcome = await _route(context, 11, response)
    assert ("Factories +1" if language == "en" else "Фабрики +1") in outcome.edit_message_text.await_args.args[0]
    assert db.snapshot()["resolutions"][record["id"]]["status"] == "resolved"
    assert db.snapshot()["countries"]["A"]["resources"]["factories"] == 1
    duplicate = await _route(context, 12, response)
    assert duplicate.answer.await_args.kwargs["show_alert"] is True
    forged = await _route(context, 12, response.replace(":1:1:choice", ":999:1:choice"))
    assert forged.answer.await_args.kwargs["show_alert"] is True


@pytest.mark.anyio("asyncio")
async def test_routed_live_ownership_fallback_notification_failure_and_reload(tmp_path):
    db, config = _world(tmp_path)
    _decision(db)
    DecisionWarService(db).select_decision(country="A", number=1)
    context = _context(db, config)
    context.bot.send_message.side_effect = OSError("network down")
    await admin_moves.perform_next_move(context, config, db, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    db = Database(path=db.path, remote_mirror=None)
    context = _context(db, config)
    db.remove_player_country(11, "A")
    denied = await _route(context, 11, f"r:v:{record['id']}")
    assert denied.answer.await_args.kwargs["show_alert"] is True
    db.remove_player_country(12, "A")
    fallback = await _route(context, 91, "r:i")
    assert any(button.callback_data == f"r:v:{record['id']}" for button in _buttons(fallback))
    db.register_player(13)
    db.add_player_country(13, "A")
    gone = await _route(context, 91, "r:i")
    assert not any(button.callback_data == f"r:v:{record['id']}" for button in _buttons(gone))
    detail = await _route(context, 13, f"r:v:{record['id']}")
    response = next(button.callback_data for button in _buttons(detail)
                    if ":factory:" in button.callback_data)
    await _route(context, 13, response)
    assert db.snapshot()["resolutions"][record["id"]]["responses"][0]["actor_id"] == 13


@pytest.mark.anyio("asyncio")
async def test_routed_sysadmin_fallback_and_forged_response_buttons(tmp_path):
    db, config = _world(tmp_path)
    _decision(db)
    DecisionWarService(db).select_decision(country="A", number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    context = _context(db, config)
    wrong_actor = await _route(context, 99, f"r:v:{record['id']}")
    assert wrong_actor.answer.await_args.kwargs["show_alert"] is True
    detail = await _route(context, 11, f"r:v:{record['id']}")
    response = next(button.callback_data for button in _buttons(detail)
                    if ":factory:" in button.callback_data)
    for forged in (response.replace(":1:1:choice", ":1:9:choice"),
                   response.replace(":factory:", ":unknown:"),
                   response.replace(record["id"], "0" * 32)):
        rejected = await _route(context, 11, forged)
        assert rejected.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot()["resolutions"][record["id"]]["status"] == "pending"
    db.remove_player_country(11, "A")
    db.remove_player_country(12, "A")
    fallback = await _route(context, 91, "r:i")
    assert any(button.callback_data == f"r:v:{record['id']}" for button in _buttons(fallback))
    sysadmin_detail = await _route(context, 91, f"r:v:{record['id']}")
    answer = next(button.callback_data for button in _buttons(sysadmin_detail)
                  if ":factory:" in button.callback_data)
    await _route(context, 91, answer)
    response_record = db.snapshot()["resolutions"][record["id"]]["responses"][0]
    assert response_record["actor_id"] == 91
    assert response_record["actor_role"] == "sysadmin"


@pytest.mark.anyio("asyncio")
async def test_ukrainian_player_choice_rendering_and_html_safety(tmp_path):
    db, config = _world(tmp_path)
    _decision(db)
    db.set_player_language(11, "uk")
    context = _context(db, config)
    selector = await _route(context, 11, "menu:my_country")
    decision_button = next(button.callback_data for button in _buttons(selector)
                           if button.callback_data.endswith(":decisions"))
    decisions = await _route(context, 11, decision_button)
    text = decisions.edit_message_text.await_args.args[0]
    assert "Фабрика &lt;одна&gt;" in text and "Choice available next move" not in text
    DecisionWarService(db).select_decision(country="A", number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    detail = await _route(context, 11, f"r:v:{record['id']}")
    text = detail.edit_message_text.await_args.args[0]
    assert "Фабрика &lt;одна&gt;" in text
    assert "<одна>" not in text


@pytest.mark.anyio("asyncio")
async def test_admin_branch_draft_effects_and_help_back(tmp_path):
    db, config = _world(tmp_path)
    translate = I18nManager(config).get_translator("en")
    context = _context(db, config)
    context.user_data["admin_state"] = {"flow": "control_decisions", "country": "A",
                                        "translator": translate,
                                        "pending_decision": {"number": 1, "name": "Build"}}
    query = _query(90, "admin:control_decisions:branch:add")
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_branch_name"
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await _apply_control_decision_branch_name(context, db, "Factory <a> | Фабрика <a>", message)
    await _apply_control_decision_branch_effects(context, db, "add factories:1", message)
    draft = context.user_data["admin_state"]["pending_decision"]
    assert draft["player_branch"]["options"][0]["effects"] == parse_branch_effects("add factories:1")
    branch_markup = context.bot.edit_message_text.await_args.kwargs["reply_markup"]
    assert all(len(button.callback_data.encode()) <= 64
               for row in branch_markup.inline_keyboard for button in row)
    branch_help = admin_help_text(translate, "decision_branches")
    assert "N+1" in branch_help and "SysAdmin" in branch_help and "factory" in branch_help
    await _route(context, 90, "admin:control_decisions:help:branch")
    await _route(context, 90, "admin:control_decisions:branch:list")
    assert context.user_data["admin_state"]["pending_decision"] == draft
    draft["player_branch"]["options"].append({"id": "military", "label": {"en": "Military", "uk": "Військова"},
                                                  "effects": parse_branch_effects("add money:-5\nadd military_factories:1")})
    await _apply_control_decision_uses(context, db, 1, message)
    assert Database(path=db.path, remote_mirror=None).list_control_decisions("A")[0]["player_branch"]


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("option_count", [2, 3])
async def test_routed_admin_branch_removal_updates_draft_and_survives_help_and_save(
    tmp_path, option_count,
):
    db, config = _world(tmp_path)
    branch = _branch()
    if option_count == 3:
        branch["options"].append({
            "id": "global", "label": {"en": "Global", "uk": "Глобально"},
            "effects": [{"type": "add_global", "name": "tension", "value": 1}],
        })
    db.upsert_control_decision("A", {"number": 1, "name": "Build",
                                     "player_branch": branch})
    original = db.list_control_decisions("A")[0]
    context = _context(db, config)
    context.user_data["admin_state"] = {
        "flow": "control_decisions", "country": "A",
        "translator": I18nManager(config).get_translator("en"),
        "pending_decision": deepcopy(original),
    }
    await _route(context, 90, "admin:control_decisions:branch:list")
    removed_id = "factory" if option_count == 2 else "military"
    remaining = [option for option in original["player_branch"]["options"]
                 if option["id"] != removed_id]
    deleted = await _route(context, 90, f"admin:control_decisions:branch:remove:{removed_id}")
    draft = context.user_data["admin_state"]["pending_decision"]
    assert draft["player_branch"]["options"] == remaining
    assert removed_id not in deleted.edit_message_text.await_args.args[0]
    assert all(removed_id not in button.callback_data for button in _buttons(deleted))
    assert [option["id"] for option in draft["player_branch"]["options"]] == [
        option["id"] for option in remaining]

    stale_before = deepcopy(draft)
    stale = await _route(context, 90, f"admin:control_decisions:branch:remove:{removed_id}")
    assert stale.answer.await_args.kwargs["show_alert"] is True
    assert context.user_data["admin_state"]["pending_decision"] == stale_before
    assert stale.edit_message_text.await_count == 0
    await _route(context, 90, "admin:control_decisions:help:branch")
    back = await _route(context, 90, "admin:control_decisions:branch:list")
    assert context.user_data["admin_state"]["pending_decision"] == stale_before
    assert all(removed_id not in button.callback_data for button in _buttons(back))

    if option_count == 3:
        message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
        await _apply_control_decision_uses(context, db, 1, message)
        restored = Database(path=db.path, remote_mirror=None)
        assert restored.list_control_decisions("A")[0]["player_branch"]["options"] == remaining
    else:
        last_id = remaining[0]["id"]
        await _route(context, 90, f"admin:control_decisions:branch:remove:{last_id}")
        assert context.user_data["admin_state"]["pending_decision"]["player_branch"] is None


@pytest.mark.anyio("asyncio")
async def test_routed_admin_invalid_branch_stays_clearable_and_valid_option_editable(tmp_path):
    db, config = _world(tmp_path)
    context = _context(db, config)
    context.user_data["admin_state"] = {
        "flow": "control_decisions", "country": "A",
        "translator": I18nManager(config).get_translator("en"),
        "pending_decision": {"number": 1, "name": "Build",
                             "player_branch": {"options": "invalid"}},
    }
    listing = await _route(context, 90, "admin:control_decisions:branch:list")
    assert "invalid" in listing.edit_message_text.await_args.args[0]
    assert any(button.callback_data.endswith("branch:clear") for button in _buttons(listing))
    assert not any(":branch:edit:" in button.callback_data for button in _buttons(listing))
    rejected = await _route(context, 90, "admin:control_decisions:branch:edit:factory")
    assert rejected.answer.await_args.kwargs["show_alert"] is True
    assert context.user_data["admin_state"]["pending_decision"]["player_branch"] == {
        "options": "invalid"}
    await _route(context, 90, "admin:control_decisions:branch:clear")
    assert context.user_data["admin_state"]["pending_decision"]["player_branch"] is None

    context.user_data["admin_state"]["pending_decision"]["player_branch"] = {
        "options": [deepcopy(_branch()["options"][0]), None]}
    malformed_list = await _route(context, 90, "admin:control_decisions:branch:list")
    assert not any(button.callback_data.endswith("branch:add")
                   for button in _buttons(malformed_list))
    rejected_add = await _route(context, 90, "admin:control_decisions:branch:add")
    assert rejected_add.answer.await_args.kwargs["show_alert"] is True
    await _route(context, 90, "admin:control_decisions:branch:clear")
    context.user_data["admin_state"]["pending_decision"]["player_branch"] = _branch()
    edited = await _route(context, 90, "admin:control_decisions:branch:edit:factory")
    assert edited.edit_message_text.await_count == 1
    assert context.user_data["admin_state"]["branch_option_id"] == "factory"
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await _apply_control_decision_branch_name(context, db, "Updated | Оновлено", message)
    await _apply_control_decision_branch_effects(context, db, "add factories:2", message)
    options = context.user_data["admin_state"]["pending_decision"]["player_branch"]["options"]
    assert [option["id"] for option in options] == ["factory", "military"]
    assert options[0]["label"] == {"en": "Updated", "uk": "Оновлено"}
    assert options[0]["effects"] == parse_branch_effects("add factories:2")


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("kind", ["country", "resource"])
async def test_admin_effects_json_rejects_bindings_and_keeps_draft(tmp_path, kind):
    db, config = _world(tmp_path)
    translate = I18nManager(config).get_translator("en")
    context = _context(db, config)
    context.user_data["admin_state"] = {"flow": "control_decisions", "country": "A",
                                        "translator": translate,
                                        "pending_decision": {"number": 1, "name": "Build"}}
    await _route(context, 90, "admin:control_decisions:branch:add")
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await _apply_control_decision_branch_name(context, db, "Option | Варіант", message)
    before = deepcopy(context.user_data["admin_state"]["pending_decision"])
    effect = _binding_branch(kind)["options"][0]["effects"]
    await _apply_control_decision_branch_effects(
        context, db, "effects: " + json.dumps(effect), message)
    assert context.user_data["admin_state"]["pending_decision"] == before
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_branch_effects"
    assert message.reply_text.await_args.args[0] == validation_text(context.user_data["admin_state"]["translator"], "effects")
    assert "fixed-country" in admin_help_text(translate, "decision_branches")
    await _route(context, 90, "admin:control_decisions:help:branch")
    await _route(context, 90, "admin:control_decisions:branch:list")
    assert context.user_data["admin_state"]["pending_decision"] == before
