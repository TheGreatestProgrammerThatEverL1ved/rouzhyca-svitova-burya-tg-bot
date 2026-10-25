from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from bot.i18n import I18nManager
from bot.telegram import admin_moves
from bot.telegram.admin_decision_approvals import apply_effects as apply_approval_effects
from bot.telegram.admin_decisions import _apply_control_decision_uses


main = importlib.import_module("bot.main")


def _country(money=500, *, influence=False):
    return {"resources": {"money": money, "happiness": 0, "divisions": 10,
                          "military_factories": 2, "factories": 0, "ships": 0},
            "extra_resources": {"Imperial Influence": 20} if influence else {},
            "disabled_resources": [], "modifiers": {}, "players": [], "deals": []}


def _effect(resource, value, target="acting", kind="add_resource"):
    return {"type": kind, "target": target, "resource": resource, "value": value}


def _approval(stage_id, country=None, accept=None, decline=None):
    return {"id": stage_id,
            "kind": "country_approval" if country else "admin_approval",
            **({"country": country} if country else {}),
            "accept_effects": accept or [], "decline_effects": decline or []}


def _world(tmp_path, *, influence=False):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.create_country("Britain", {"name": "Britain", **_country(influence=influence)})
    db.create_country("Italy", {"name": "Italy", **_country()})
    db.create_country("France", {"name": "France", **_country()})
    for actor, country in ((11, "Britain"), (21, "Italy"), (22, "Italy"), (31, "France")):
        db.register_player(actor)
        db.add_player_country(actor, country)
    return db, BotConfig(bot_token="123:test", admins=[90], sysadmins=[91, 92])


def _consume(db, definition):
    saved = db.upsert_control_decision("Britain", {"number": 1, "name": "Decision",
                                                   "description": "Human outcomes remain manual.", **definition})
    assert DecisionWarService(db).select_decision(country="Britain", number=1).status == "saved"
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert len(result.created_resolution_ids) == 1
    record = db.snapshot()["resolutions"][result.created_resolution_ids[0]]
    assert record["source"]["definition"] == saved
    assert record["available_move"] == 2
    return record


def _respond(service, record, option, actor):
    stage = record["stages"][record["current_stage"]]
    return service.respond(resolution_id=record["id"], expected_revision=record["revision"],
                           stage_id=stage["id"], expected_stage_revision=record["stage_revision"],
                           option_id=option, actor_user_id=actor)


def _context(db, config):
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={"db": db, "config": config,
                                              "i18n": I18nManager(config),
                                              "resource_emojis": {}, "resource_caps": {}}),
        user_data={},
        bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()),
    )


async def _route(context, actor, data):
    message = SimpleNamespace(chat_id=actor, message_id=1,
                              chat=SimpleNamespace(id=actor), delete=AsyncMock())
    query = SimpleNamespace(data=data, from_user=SimpleNamespace(id=actor),
                            message=message, answer=AsyncMock(),
                            edit_message_text=AsyncMock())
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    return query


def _buttons(query):
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    return [button for row in markup.inline_keyboard for button in row]


@pytest.mark.parametrize("option,expected", [
    ("accept", (600, 600, 10, 20)),
    ("decline", (400, 500, 0, 10)),
])
def test_london_agreement_accept_and_explicit_failure(tmp_path, option, expected):
    db, config = _world(tmp_path, influence=True)
    definition = {"approval_stages": [_approval("italy", "Italy", accept=[
        _effect("money", 100), _effect("money", 100, {"fixed": "Italy"}),
        _effect("happiness", 10, {"fixed": "Italy"})], decline=[
        _effect("money", -100), _effect("Imperial Influence", -10)])]}
    record = _consume(db, definition)
    service = ResolutionService(Database(path=db.path, remote_mirror=None), config=config)
    assert service.view(record["id"])["stage"]["scope"]["country"] == "Italy"
    assert _respond(service, record, option, 21).status == "resolved"
    state = service._database.snapshot()
    assert state["resolutions"][record["id"]]["outcome"]["status"] == (
        "success" if option == "accept" else "failure")
    britain, italy = state["countries"]["Britain"], state["countries"]["Italy"]
    assert (britain["resources"]["money"], italy["resources"]["money"],
            italy["resources"]["happiness"],
            britain["extra_resources"]["Imperial Influence"]) == expected
    assert len(uses(state, country="Britain")) == 1
    assert _respond(service, record, option, 22).status == "already_resolved"
    assert Database(path=db.path, remote_mirror=None).snapshot()["resolutions"][record["id"]] == state["resolutions"][record["id"]]


@pytest.mark.parametrize("branch,cost", [("arab", 300), ("other", 400)])
def test_empty_promises_rejection_never_charges_branch_cost(tmp_path, branch, cost):
    db, config = _world(tmp_path)
    definition = {"player_branch": {"options": [
        {"id": "arab", "label": {"en": "Arab", "uk": "Арабське"},
         "effects": [_effect("money", -300)]},
        {"id": "other", "label": {"en": "Other", "uk": "Інше"},
         "effects": [_effect("money", -400)]}]},
        "approval_stages": [_approval("uprising")]}
    record = _consume(db, definition)
    service = ResolutionService(db, config=config)
    assert _respond(service, record, branch, 11).status == "advanced"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    pending = Database(path=db.path, remote_mirror=None).snapshot()["resolutions"][record["id"]]
    assert pending["available_move"] == 2
    assert pending["current_stage"] == 1
    assert pending["responses"][0]["option_id"] == branch
    assert _respond(service, pending, "decline", 90).status == "unauthorized"
    assert _respond(service, pending, "decline", 91).status == "resolved"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    assert len(uses(db.snapshot(), country="Britain")) == 1
    assert Database(path=db.path, remote_mirror=None).snapshot()["resolutions"][record["id"]]["outcome"]["status"] == "failure"


@pytest.mark.parametrize("branch,expected_money", [("arab", 200), ("other", 100)])
def test_empty_promises_accept_charges_selected_cost_once(tmp_path, branch, expected_money):
    db, config = _world(tmp_path)
    record = _consume(db, {"player_branch": {"options": [
        {"id": "arab", "label": "Arab", "effects": [_effect("money", -300)]},
        {"id": "other", "label": "Other", "effects": [_effect("money", -400)]}]},
        "approval_stages": [_approval("uprising")]})
    service = ResolutionService(db, config=config)
    assert _respond(service, record, branch, 11).status == "advanced"
    pending = service.get(record["id"])
    assert _respond(service, pending, "accept", 91).status == "resolved"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == expected_money
    assert _respond(service, pending, "accept", 92).status == "already_resolved"


def test_player_choice_country_then_admin_uses_one_available_move(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"player_branch": {"options": [
        {"id": "aid", "label": "Aid", "effects": [_effect("money", -20)]},
        {"id": "wait", "label": "Wait", "effects": []}]},
        "approval_stages": [
            _approval("italy", "Italy", accept=[_effect("money", 7)]),
            _approval("sys", accept=[_effect("money", 3)])]})
    service = ResolutionService(db, config=config)
    assert _respond(service, record, "aid", 11).status == "advanced"
    italy = service.get(record["id"])
    assert italy["available_move"] == 2
    assert _respond(service, italy, "accept", 21).status == "advanced"
    admin = service.get(record["id"])
    assert admin["available_move"] == 2
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    assert _respond(service, admin, "accept", 91).status == "resolved"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 490
    assert [response["stage_id"] for response in service.get(record["id"])["responses"]] == [
        "choice", "italy", "sys"]


def test_two_approvals_reload_and_later_failure_uses_only_failure_bundle(tmp_path):
    db, config = _world(tmp_path)
    definition = {"approval_stages": [
        _approval("italy", "Italy", accept=[_effect("money", 20)]),
        _approval("france", "France", accept=[_effect("money", 30)],
                  decline=[_effect("money", -1)])]}
    record = _consume(db, definition)
    service = ResolutionService(db, config=config)
    assert _respond(service, record, "accept", 21).status == "advanced"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    restored = Database(path=db.path, remote_mirror=None)
    pending = restored.snapshot()["resolutions"][record["id"]]
    assert pending["responses"][0]["stage_id"] == "italy"
    assert pending["available_move"] == 2
    assert ResolutionService(restored, config=config).respond(
        resolution_id=record["id"], expected_revision=pending["revision"],
        stage_id="italy", expected_stage_revision=1, option_id="accept",
        actor_user_id=21).status == "stale_stage"
    assert _respond(ResolutionService(restored, config=config), pending, "decline", 31).status == "resolved"
    assert restored.snapshot()["countries"]["Britain"]["resources"]["money"] == 499
    assert restored.snapshot()["countries"]["Britain"]["resources"]["happiness"] == 0
    assert len(uses(restored.snapshot(), country="Britain")) == 1


def test_two_approvals_success_and_live_ownership(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [
        _approval("italy", "Italy", accept=[_effect("money", 20)]),
        _approval("france", "France", accept=[_effect("money", 30)])]})
    service = ResolutionService(db, config=config)
    assert _respond(service, record, "accept", 11).status == "unauthorized"
    db.remove_player_country(21, "Italy")
    assert _respond(service, record, "accept", 21).status == "unauthorized"
    assert _respond(service, record, "accept", 22).status == "advanced"
    restored = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(restored, config=config)
    pending = service.get(record["id"])
    assert pending["available_move"] == 2
    assert pending["responses"][0]["actor_id"] == 22
    assert _respond(service, pending, "accept", 31).status == "resolved"
    assert restored.snapshot()["countries"]["Britain"]["resources"]["money"] == 550
    assert _respond(service, pending, "accept", 31).status == "already_resolved"
    assert restored.snapshot()["countries"]["Britain"]["resources"]["money"] == 550


def test_approval_round_trip_before_available_move(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy")]})
    db.commit(lambda state: state["global_variables"].update(move_number=1))
    restored = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(restored, config=config)
    assert service.view(record["id"])["available"] is False
    assert _respond(service, record, "accept", 21).status == "unavailable"
    assert service.get(record["id"])["responses"] == []
    restored.commit(lambda state: state["global_variables"].update(move_number=2))
    assert _respond(service, record, "accept", 21).status == "resolved"


def test_zero_controller_fallback_replaced_and_racing_responses(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy",
                                        accept=[_effect("money", 5)],
                                        decline=[_effect("money", -5)])]})
    service = ResolutionService(db, config=config)
    for actor in (21, 22):
        db.remove_player_country(actor, "Italy")
    assert 91 in service.view(record["id"])["eligible_actor_ids"]
    db.add_player_country(21, "Italy")
    assert 91 not in service.view(record["id"])["eligible_actor_ids"]
    assert _respond(service, record, "accept", 91).status == "unauthorized"
    db.add_player_country(22, "Italy")
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda pair: _respond(service, record, *pair).status,
                                 [("accept", 21), ("decline", 22)]))
    assert sorted(statuses) == ["already_resolved", "resolved"]
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] in {495, 505}


def test_zero_controller_sysadmin_fallback_and_multi_country_scope(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy")]})
    service = ResolutionService(db, config=config)
    db.add_player_country(11, "France")
    assert _respond(service, record, "accept", 11).status == "unauthorized"
    db.add_player_country(11, "Italy")
    assert _respond(service, record, "accept", 11).status == "resolved"
    assert service.get(record["id"])["responses"][0]["stage_id"] == "italy"
    db2, config2 = _world(tmp_path / "zero")
    record2 = _consume(db2, {"approval_stages": [_approval("italy", "Italy")]})
    for actor in (21, 22):
        db2.remove_player_country(actor, "Italy")
    assert _respond(ResolutionService(db2, config=config2), record2, "decline", 91).status == "resolved"
    assert db2.snapshot()["resolutions"][record2["id"]]["responses"][0]["actor_role"] == "sysadmin"


def test_admin_approval_two_sysadmins_race(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [_approval("sys", accept=[_effect("money", 9)],
                                                        decline=[_effect("money", -7)])]})
    service = ResolutionService(db, config=config)
    assert _respond(service, record, "accept", 90).status == "unauthorized"
    assert _respond(service, record, "accept", 11).status == "unauthorized"
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda pair: _respond(service, record, *pair).status,
                                 [("accept", 91), ("decline", 92)]))
    assert sorted(statuses) == ["already_resolved", "resolved"]
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] in {493, 509}


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_ultimatum_lenin_exact_set_and_default_decline(tmp_path, option):
    db, config = _world(tmp_path)
    db.create_country("UNR", _country())
    db.register_player(41)
    db.add_player_country(41, "UNR")
    definition = {"approval_stages": [_approval("unr", "UNR", accept=[
        _effect("divisions", 0, {"fixed": "UNR"}, "set_resource"),
        _effect("military_factories", 0, {"fixed": "UNR"}, "set_resource")])]}
    record = _consume(db, definition)
    before = deepcopy(db.snapshot()["countries"]["UNR"]["resources"])
    assert _respond(ResolutionService(db, config=config), record, option, 41).status == "resolved"
    assert db.snapshot()["countries"]["UNR"]["resources"]["divisions"] == (
        0 if option == "accept" else before["divisions"])
    assert db.snapshot()["countries"]["UNR"]["resources"]["military_factories"] == (
        0 if option == "accept" else before["military_factories"])


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("option,expected_britain,expected_italy", [
    ("accept", 600, 600), ("decline", 400, 500),
])
async def test_routed_london_country_inbox_and_stale_buttons(tmp_path, option, expected_britain, expected_italy):
    db, config = _world(tmp_path, influence=True)
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy",
                                        accept=[_effect("money", 100),
                                                _effect("money", 100, {"fixed": "Italy"}),
                                                _effect("happiness", 10, {"fixed": "Italy"})],
                                        decline=[_effect("money", -100),
                                                 _effect("Imperial Influence", -10)])]})
    context = _context(db, config)
    country = await _route(context, 21, "menu:my_country")
    pending = next(button.callback_data for button in _buttons(country)
                   if button.callback_data.endswith(":pending"))
    inbox = await _route(context, 21, pending)
    assert "Britain" in inbox.edit_message_text.await_args.args[0]
    detail_id = next(button.callback_data for button in _buttons(inbox)
                     if "#1" in button.text)
    assert detail_id.startswith("r:c:")
    detail = await _route(context, 21, detail_id)
    assert "Italy" in detail.edit_message_text.await_args.args[0]
    option_label = next(item["label"] for item in ResolutionService(db, config=config).view(
        record["id"])["stage"]["options"] if item["id"] == option)
    response = next(button.callback_data for button in _buttons(detail)
                    if button.text == option_label)
    assert len(response.encode()) <= 64
    outcome = await _route(context, 21, response)
    assert ("Success" if option == "accept" else "Failure") in outcome.edit_message_text.await_args.args[0]
    assert ("Money +100" if option == "accept" else "Money −100") in outcome.edit_message_text.await_args.args[0]
    assert db.snapshot()["countries"]["Italy"]["resources"]["money"] == expected_italy
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == expected_britain
    duplicate = await _route(context, 22, response)
    assert duplicate.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot()["resolutions"][record["id"]]["revision"] == 2


@pytest.mark.anyio("asyncio")
async def test_routed_uprising_choice_then_sysadmin_approval(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"player_branch": {"options": [
        {"id": "arab", "label": "Arab", "effects": [_effect("money", -300)]},
        {"id": "other", "label": "Other", "effects": [_effect("money", -400)]}]},
        "approval_stages": [_approval("sys")]})
    context = _context(db, config)
    first = await _route(context, 11, f"r:v:{record['id']}")
    assert "only if the final stage succeeds" in first.edit_message_text.await_args.args[0]
    branch = next(button.callback_data for button in _buttons(first)
                  if ":arab:" in button.callback_data)
    context.bot.send_message.side_effect = OSError("transport lost")
    advanced = await _route(context, 11, branch)
    assert "Arab" in advanced.edit_message_text.await_args.args[0]
    assert not any(":accept:" in button.callback_data for button in _buttons(advanced))
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    assert db.snapshot()["resolutions"][record["id"]]["current_stage"] == 1
    stale_choice = await _route(context, 11, branch)
    assert stale_choice.answer.await_args.kwargs["show_alert"] is True
    context = _context(Database(path=db.path, remote_mirror=None), config)
    sys_inbox = await _route(context, 91, "r:i")
    assert record["id"] in [button.callback_data.removeprefix("r:v:") for button in _buttons(sys_inbox)]
    detail = await _route(context, 91, f"r:v:{record['id']}")
    assert "Arab" in detail.edit_message_text.await_args.args[0]
    assert "Earlier stage effects are held" in detail.edit_message_text.await_args.args[0]
    decline = next(button.callback_data for button in _buttons(detail)
                   if ":decline:" in button.callback_data)
    outcome = await _route(context, 91, decline)
    assert "Failure" in outcome.edit_message_text.await_args.args[0]
    assert "were not applied" in outcome.edit_message_text.await_args.args[0]
    assert context.application.bot_data["db"].snapshot()["countries"]["Britain"]["resources"]["money"] == 500


@pytest.mark.anyio("asyncio")
async def test_routed_admin_authoring_country_selector_effects_help_and_save(tmp_path):
    db, config = _world(tmp_path)
    context = _context(db, config)
    draft = {"number": 1, "name": "Agreement", "description": "Numeric promises only",
             "resource_changes": {"money": 2}, "conditions": ["money >= 0"],
             "effects": [_effect("happiness", 1)],
             "player_branch": {"options": [
                 {"id": "aid", "label": {"en": "Aid", "uk": "Допомога"},
                  "effects": [_effect("money", -2)]},
                 {"id": "wait", "label": {"en": "Wait", "uk": "Чекати"}, "effects": []}]}}
    context.user_data["admin_state"] = {"flow": "control_decisions", "country": "Britain",
                                        "pending_decision": draft}
    editor = await _route(context, 90, "admin:control_decisions:approval:list")
    assert any("Country Approval" in button.text for button in _buttons(editor))
    await _route(context, 90, "admin:control_decisions:approval:addadmin")
    assert draft["approval_stages"][0]["kind"] == "admin_approval"
    selector = await _route(context, 90, "admin:control_decisions:approval:addcountry")
    italy = next(button.callback_data for button in _buttons(selector) if "Italy" in button.text)
    await _route(context, 90, italy)
    assert draft["approval_stages"][1]["country"] == "Italy"
    stale_target = await _route(context, 90, italy)
    assert stale_target.answer.await_args.kwargs["show_alert"] is True
    assert len(draft["approval_stages"]) == 2
    stage_id = draft["approval_stages"][1]["id"]
    target_selector = await _route(context, 90, f"admin:control_decisions:approval:target:{stage_id}")
    france = next(button.callback_data for button in _buttons(target_selector) if "France" in button.text)
    await _route(context, 90, france)
    assert draft["approval_stages"][1]["country"] == "France"
    await _route(context, 90, f"admin:control_decisions:approval:up:{stage_id}")
    assert draft["approval_stages"][0]["country"] == "France"
    effect_prompt = await _route(context, 90, f"admin:control_decisions:approval:effects:{stage_id}:accept")
    assert effect_prompt.edit_message_text.await_count == 1
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await apply_approval_effects(context, db, "add money:100", message)
    assert draft["approval_stages"][0]["accept_effects"] == [_effect("money", 100)]
    await _route(context, 90, "admin:control_decisions:help:approval")
    await _route(context, 90, "admin:control_decisions:approval:list")
    assert context.user_data["admin_state"]["pending_decision"] == draft
    await _apply_control_decision_uses(context, db, 1, message)
    saved = Database(path=db.path, remote_mirror=None).list_control_decisions("Britain")[0]
    assert saved["approval_stages"] == draft["approval_stages"]
    assert saved["player_branch"] == draft["player_branch"]
    assert saved["resource_changes"] == draft["resource_changes"]
    assert saved["conditions"] == draft["conditions"]
    assert saved["effects"] == draft["effects"]
    assert saved["revision"] == 1


@pytest.mark.anyio("asyncio")
async def test_approval_notification_loss_still_leaves_reopenable_request(tmp_path):
    db, config = _world(tmp_path)
    db.upsert_control_decision("Britain", {"number": 1, "name": "Agreement",
                                           "approval_stages": [_approval("italy", "Italy")]})
    DecisionWarService(db).select_decision(country="Britain", number=1)
    context = _context(db, config)
    context.bot.send_message.side_effect = OSError("transport lost")
    await admin_moves.perform_next_move(context, config, db, expected_move=1)
    state = db.snapshot()
    assert len(uses(state, country="Britain")) == len(state["resolutions"]) == 1
    reloaded = Database(path=db.path, remote_mirror=None)
    inbox = await _route(_context(reloaded, config), 21, "r:i")
    assert "Agreement" in inbox.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_admin_can_remove_and_repair_invalid_approval_draft(tmp_path):
    db, config = _world(tmp_path)
    saved = db.upsert_control_decision("Britain", {"number": 1, "name": "Repair",
                                                  "approval_stages": [_approval("italy", "Italy")]})
    db.commit(lambda state: state["control_decisions"]["Britain"][0]["approval_stages"][0].update(
        kind="broken"))
    reloaded = Database(path=db.path, remote_mirror=None)
    draft = deepcopy(reloaded.list_control_decisions("Britain")[0])
    context = _context(reloaded, config)
    context.user_data["admin_state"] = {"flow": "control_decisions", "country": "Britain",
                                        "pending_decision": draft}
    invalid = await _route(context, 90, "admin:control_decisions:approval:list")
    assert "Invalid approval configuration" in invalid.edit_message_text.await_args.args[0]
    await _route(context, 90, "admin:control_decisions:approval:clear")
    assert draft["approval_stages"] is None
    await _route(context, 90, "admin:control_decisions:approval:addadmin")
    stage_id = draft["approval_stages"][0]["id"]
    await _route(context, 90, f"admin:control_decisions:approval:remove:{stage_id}")
    assert draft["approval_stages"] is None
    await _route(context, 90, "admin:control_decisions:approval:addadmin")
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await _apply_control_decision_uses(context, reloaded, 1, message)
    repaired = Database(path=db.path, remote_mirror=None).list_control_decisions("Britain")[0]
    assert repaired["id"] == saved["id"] and repaired["revision"] == 2
    assert repaired["approval_stages"][0]["kind"] == "admin_approval"


def test_invalid_approval_skips_only_source_and_upsert_rejects_runtime_bindings(tmp_path):
    db, _ = _world(tmp_path)
    with pytest.raises(ValueError, match="runtime"):
        db.upsert_control_decision("Britain", {"number": 1, "name": "bad", "approval_stages": [
            _approval("italy", "Italy", accept=[_effect({"binding": "resource"}, 1)])]})
    saved = db.upsert_control_decision("Britain", {"number": 1, "name": "bad",
                                                 "resource_changes": {"money": 20},
                                                 "approval_stages": [_approval("italy", "Italy")]})
    db.upsert_control_decision("Italy", {"number": 1, "name": "good",
                                          "resource_changes": {"money": 7}})
    db.commit(lambda state: state["control_decisions"]["Britain"][0]["approval_stages"][0].update(country="Missing"))
    DecisionWarService(db).select_decision(country="Britain", number=1)
    DecisionWarService(db).select_decision(country="Italy", number=1)
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.failed_decisions["Britain"]["reason"] == "invalid_branch"
    assert "Missing" in result.failed_decisions["Britain"]["detail"]
    assert result.created_resolution_ids == []
    assert len(uses(db.snapshot(), country="Britain")) == 0
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    assert len(uses(db.snapshot(), country="Italy")) == 1
    assert db.snapshot()["control_decisions"]["Britain"][0]["id"] == saved["id"]
    assert Database(path=db.path, remote_mirror=None).snapshot()["control_decisions"]["Britain"][0]["approval_stages"][0]["country"] == "Missing"


def test_terminal_failure_bundle_rolls_back_on_effect_or_save_error(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy",
                                              decline=[_effect("money", -999)])]})
    service = ResolutionService(db, config=config)
    with pytest.raises(EffectError):
        _respond(service, record, "decline", 21)
    assert service.get(record["id"])["status"] == "pending"
    db.commit(lambda state: state["countries"]["Britain"]["resources"].update(money=1000))
    original_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failed"))
    with pytest.raises(OSError):
        _respond(service, record, "decline", 21)
    assert service.get(record["id"])["status"] == "pending"
    db._store.save = original_save
    assert _respond(service, record, "decline", 21).status == "resolved"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 1


def test_success_bundle_rolls_back_and_source_edits_do_not_change_request(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy",
                                              accept=[_effect("money", -999)])]})
    old_definition = deepcopy(record["source"]["definition"])
    db.upsert_control_decision("Britain", {"number": 1, "name": "Changed",
                                           "approval_stages": None}, expected_revision=1)
    assert db.delete_control_decision("Britain", 1)
    service = ResolutionService(db, config=config)
    assert service.get(record["id"])["source"]["definition"] == old_definition
    with pytest.raises(EffectError):
        _respond(service, record, "accept", 21)
    assert service.get(record["id"])["status"] == "pending"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    db.commit(lambda state: state["countries"]["Britain"]["resources"].update(money=1000))
    assert _respond(service, record, "accept", 21).status == "resolved"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 1


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_multi_effect_terminal_bundle_and_save_are_atomic(tmp_path, option):
    db, config = _world(tmp_path)
    bundle = [_effect("money", 10), _effect("money", -999)]
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy",
                    accept=bundle if option == "accept" else [],
                    decline=bundle if option == "decline" else [])]})
    service = ResolutionService(db, config=config)
    with pytest.raises(EffectError):
        _respond(service, record, option, 21)
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 500
    assert service.get(record["id"])["responses"] == []
    db.commit(lambda state: state["countries"]["Britain"]["resources"].update(money=1000))
    original_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failed"))
    with pytest.raises(OSError):
        _respond(service, record, option, 21)
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 1000
    assert service.get(record["id"])["responses"] == []
    db._store.save = original_save
    assert _respond(service, record, option, 21).status == "resolved"
    assert db.snapshot()["countries"]["Britain"]["resources"]["money"] == 11


def test_deleted_fixed_country_is_diagnosed_without_redirect(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, {"approval_stages": [_approval("italy", "Italy")]})
    db.delete_country("Italy")
    service = ResolutionService(db, config=config)
    view = service.view(record["id"])
    assert any("Italy" in issue for issue in view["issues"])
    assert 91 not in view["eligible_actor_ids"]
    assert _respond(service, record, "accept", 91).status == "invalid_configuration"
    assert service.get(record["id"])["status"] == "pending"
