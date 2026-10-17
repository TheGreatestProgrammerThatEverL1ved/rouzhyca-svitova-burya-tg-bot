"""Alpha infrastructure losses, legacy recovery and the real Next Move route."""
from copy import deepcopy
import importlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import CountryService, DecisionWarService, MoveService, TriggerService
from bot.application.admin_resources import AdminResourceService
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig, CountryConfig, CountryModifiers
from bot.database import Database, country_record_from_template, fresh_country_record
from bot.domain.effects import EffectError, apply_effects
from bot.domain.moves import resolve_move
from bot.domain.resources import INFRASTRUCTURE_RESOURCES, ResourceBalanceError, apply_resource_change
from bot.domain.structured_conditions import EvaluationContext
from bot.domain.state_changes import projection_has_negative
from bot.i18n import I18nManager


main = importlib.import_module("bot.main")
BUILDINGS = sorted(INFRASTRUCTURE_RESOURCES)


def _world(tmp_path, language="en"):
    db = Database(path=tmp_path / "game.json", remote_mirror=None, default_language=language)
    db.create_country("A", fresh_country_record({"name": "A", "resources": {
        "factories": 1, "military_factories": 1, "shipyards": 1,
        "money": 500, "happiness": 50, "steel": 100, "oil": 100,
    }}))
    db.register_player(11)
    db.add_player_country(11, "A")
    db.add_admin(90)
    db.register_player(90)
    db.set_player_language(90, language)
    db.set_enable_i18n(True)
    config = BotConfig(bot_token="123:test", enable_i18n=True, default_language=language)
    return db, config


def _loss(resource, target="acting"):
    return {"type": "add_resource", "target": target, "resource": resource, "value": -2}


@pytest.mark.parametrize("resource", BUILDINGS)
@pytest.mark.parametrize("flag", [None, True])
def test_shared_loss_clamps_and_reports_requested_and_applied_facts(tmp_path, resource, flag):
    db, _ = _world(tmp_path)
    state = db.snapshot()
    assert apply_resource_change(deepcopy(state["countries"]["A"]), resource, -2) == 0
    loss = _loss(resource)
    if flag is not None:
        loss["clamp_at_zero"] = flag
    assert not projection_has_negative(state, "A", {"effects": [loss]})
    outcomes = apply_effects(state, {"effects": [loss]}, EvaluationContext("A", 1),
                            source_kind="scheduled_effect", source_id="loss", cause_id="loss")
    assert outcomes == [{"type": "add_resource", "country": "A", "resource": resource,
                         "before": 1, "after": 0}]
    fact = list(state["event_facts"].values())[-1]
    assert fact["payload"]["requested_delta"] == -2
    assert fact["payload"]["applied_delta"] == -1
    assert state["countries"]["A"]["resources"][resource] == 0


@pytest.mark.parametrize("resource", BUILDINGS)
def test_legacy_local_and_foreign_infrastructure_reductions_keep_loss_default(tmp_path, resource):
    db, _ = _world(tmp_path)
    state = db.snapshot()
    state["countries"]["B"] = deepcopy(state["countries"]["A"])
    definition = {"resource_changes": {resource: -2},
                  "country_resource_changes": {"B": {resource: -2}}}
    assert not projection_has_negative(state, "A", definition)
    outcomes = apply_effects(state, definition, EvaluationContext("A", 1))
    assert [(outcome["country"], outcome["before"], outcome["after"]) for outcome in outcomes] == [
        ("A", 1, 0), ("B", 1, 0)]


@pytest.mark.parametrize("resource", BUILDINGS)
@pytest.mark.parametrize("balance", [2, 3])
def test_explicit_infrastructure_cost_is_paid_in_full(tmp_path, resource, balance):
    db, _ = _world(tmp_path)
    state = db.snapshot()
    state["countries"]["A"]["resources"][resource] = balance
    cost = dict(_loss(resource), clamp_at_zero=False)
    bundle = {"effects": [cost, {"type": "add_resource", "target": "acting", "resource": "money", "value": 7}]}
    assert not projection_has_negative(state, "A", bundle)
    apply_effects(state, bundle, EvaluationContext("A", 1),
                  source_kind="resolution", source_id="cost", cause_id="cost")
    assert state["countries"]["A"]["resources"][resource] == balance - 2
    assert state["countries"]["A"]["resources"]["money"] == 507
    fact = next(fact for fact in state["event_facts"].values() if fact["payload"]["resource"] == resource)
    assert fact["payload"]["requested_delta"] == fact["payload"]["applied_delta"] == -2


@pytest.mark.parametrize("resource", BUILDINGS)
@pytest.mark.parametrize("target", ["acting", {"fixed": "A"}, {"binding": "payer"}])
def test_explicit_infrastructure_cost_rejects_before_mutation_and_rolls_back_bundle(tmp_path, resource, target, monkeypatch):
    db, _ = _world(tmp_path)
    state = db.snapshot()
    cost = dict(_loss(resource, target), clamp_at_zero=False)
    bundle = {"effects": [
        {"type": "add_resource", "target": "acting", "resource": "money", "value": 7}, cost,
        {"type": "add_resource", "target": "acting", "resource": "steel", "value": 1}]}
    context = EvaluationContext("A", 1, target_bindings={"payer": "A"})
    if not isinstance(target, dict) or "binding" not in target:
        assert projection_has_negative(state, "A", bundle)
    original, disk = deepcopy(state), db.path.read_bytes()
    serialized = json.dumps(state, sort_keys=True)
    store_change = Mock(wraps=apply_resource_change)
    monkeypatch.setattr("bot.domain.effects.apply_resource_change", store_change)
    def apply(candidate):
        apply_effects(candidate, bundle, context,
                      source_kind="resolution", source_id="cost", cause_id="cost")
    with pytest.raises(EffectError, match=f"negative resource: A.{resource}"):
        apply(state)
    assert state == original and json.dumps(state, sort_keys=True) == serialized
    assert not any(call.args[1] == resource for call in store_change.call_args_list)
    with pytest.raises(EffectError, match="negative resource"):
        db.commit(apply)
    assert db.snapshot() == original and db.path.read_bytes() == disk
    assert db.snapshot()["event_facts"] == original["event_facts"]


@pytest.mark.parametrize("resource", BUILDINGS)
def test_staged_resolution_strict_cost_keeps_prior_and_sibling_rewards_atomic(tmp_path, resource):
    db, config = _world(tmp_path)
    service = ResolutionService(db, config=config)
    pending = service.create(source_kind="decision", source_id="strict", source_country="A",
        source_use_id="strict-use", source_move=1, available_move=1,
        source_definition={"id":"strict", "description":"Pay for a reward"},
        title="Strict cost", description="Pay the full infrastructure cost",
        stages=[{"id":"proposal", "kind":"choice", "scope":{"kind":"country", "country":"A"},
            "options":[{"id":"next", "label":"Next", "result":"continue", "effects":[
                {"type":"add_resource", "target":"acting", "resource":"money", "value":7}]}]},
            {"id":"payment", "kind":"choice", "scope":{"kind":"country", "country":"A"},
             "options":[{"id":"pay", "label":"Pay", "result":"success", "effects":[
                 dict(_loss(resource), clamp_at_zero=False),
                 {"type":"add_resource", "target":"acting", "resource":"steel", "value":1}]}]}]).resolution
    def respond(record, option):
        return service.respond(resolution_id=record["id"], expected_revision=record["revision"],
            stage_id=record["stages"][record["current_stage"]]["id"],
            expected_stage_revision=record["stage_revision"], option_id=option, actor_user_id=11)
    advanced = respond(pending, "next")
    assert advanced.status == "advanced"
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError, match="negative resource"):
        respond(advanced.resolution, "pay")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert service.get(pending["id"])["status"] == "pending"
    db.commit(lambda state: state["countries"]["A"]["resources"].update({resource:2}))
    assert respond(advanced.resolution, "pay").status == "resolved"
    resources = db.snapshot()["countries"]["A"]["resources"]
    assert resources[resource] == 0 and resources["money"] == 507 and resources["steel"] == 101


@pytest.mark.parametrize("resource", BUILDINGS)
@pytest.mark.parametrize("typed", [False, True])
def test_decision_and_scheduled_mandatory_losses_continue_move(tmp_path, resource, typed):
    db, _ = _world(tmp_path)
    change = {"effects": [_loss(resource)]} if typed else {"resource_changes": {resource: -2}}
    db.upsert_control_decision("A", {"number": 1, "name": "Loss", **change})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    db.create_scheduled_effect({"id": "loss", "name": "Later loss", "enabled": True,
                               "scope": "country", "target_mode": "one", "target_countries": ["A"],
                               "start_move": 1, "every_moves": 1, **change})
    db.create_scheduled_effect({"id": "after", "name": "Still applies", "enabled": True,
                               "scope": "country", "target_mode": "all", "target_countries": [],
                               "start_move": 1, "every_moves": 1, "resource_changes": {"money": 7}})
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert "A" in result.applied_decisions
    assert [entry["name"] for entry in result.applied_scheduled_effects] == ["Later loss", "Still applies"]
    assert db.snapshot()["countries"]["A"]["resources"][resource] == 0
    # A removed factory earns no income; the other building losses leave it active.
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == (507 if resource == "factories" else 557)
    assert db.snapshot()["global_variables"]["move_number"] == 2


@pytest.mark.parametrize("resource", BUILDINGS)
def test_admin_single_and_all_losses_clamp(tmp_path, resource):
    db, _ = _world(tmp_path)
    service = AdminResourceService(db)
    assert service.adjust_single(country="A", resource=resource, delta=-2) == {"A": (1, 0)}
    db.commit(lambda state: state["countries"]["A"]["resources"].update({resource: 1}))
    changes, applied, total = service.adjust_many(resource=resource, delta=-2)
    assert changes == {"A": (1, 0)} and applied == total == 1
    assert Database(path=db.path, remote_mirror=None).snapshot()["countries"]["A"]["resources"][resource] == 0


@pytest.mark.parametrize("resource", BUILDINGS)
@pytest.mark.parametrize("negative", [-2, -0.5, "-0.5"])
def test_load_and_recovery_repair_only_infrastructure(tmp_path, resource, negative):
    db, _ = _world(tmp_path)
    legacy = db.snapshot()
    legacy["countries"]["A"]["resources"].update({resource: negative, "money": -50})
    db.path.write_text(json.dumps(legacy), encoding="utf-8")
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot()["countries"]["A"]["resources"][resource] == 0
    assert reloaded.snapshot()["countries"]["A"]["resources"]["money"] == -50
    assert json.loads(db.path.read_text())["countries"]["A"]["resources"][resource] == 0
    reloaded.replace_data(legacy, event_mode="recovery")
    assert reloaded.snapshot()["countries"]["A"]["resources"][resource] == 0
    MoveService(reloaded).progress(caps={}, expected_move=1)
    assert reloaded.snapshot()["global_variables"]["move_number"] == 2
    direct = resolve_move(legacy, caps={})
    assert direct.state["countries"]["A"]["resources"][resource] == 0
    assert legacy["countries"]["A"]["resources"][resource] == negative
    with pytest.raises(ResourceBalanceError, match="negative infrastructure"):
        reloaded.commit(lambda state: state["countries"]["A"]["resources"].update({resource: negative}))


@pytest.mark.parametrize("resource", BUILDINGS)
def test_fresh_template_repairs_legacy_config_and_direct_negative_assignment_rejects(tmp_path, resource):
    template = CountryConfig(name="Legacy", resources={resource: -2}, flag="🏳️")
    assert country_record_from_template(template, CountryModifiers())["resources"][resource] == 0
    db, _ = _world(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ResourceBalanceError, match="negative infrastructure"):
        db.commit(lambda state: state["countries"]["A"]["resources"].update({resource: -2}))
    assert db.snapshot() == before and db.path.read_bytes() == disk
    with pytest.raises(EffectError, match="negative resource"):
        apply_effects(before, {"effects": [{"type": "set_resource", "target": "acting",
                                           "resource": resource, "value": -2}]}, EvaluationContext("A", 1))
    assert db.snapshot() == before


@pytest.mark.parametrize("resource", ["money", *BUILDINGS])
def test_insufficient_deal_cost_remains_atomic(tmp_path, resource):
    db, _ = _world(tmp_path)
    def setup(state):
        record = state["countries"]["A"]
        record["resources"][resource] = 50 if resource == "money" else 1
        record["deals"] = [{"id": "cost", "label": "Full cost", "inputs": {
            resource: 100 if resource == "money" else 2}, "outputs": {"oil": 1}, "max_per_move": 0}]
    db.commit(setup)
    before = db.snapshot()
    result = CountryService(db).purchase_deal_for_player(actor_user_id=11, country="A", deal_id="cost", quantity=1)
    assert result.status == "insufficient"
    assert db.snapshot() == before


@pytest.mark.parametrize("resource", BUILDINGS)
def test_trigger_and_resolution_effects_share_mandatory_loss_policy(tmp_path, resource):
    db, config = _world(tmp_path)
    decision = db.upsert_control_decision("A", {"number": 1, "name": "Trigger loss"})
    saved = TriggerService(db).save(actor_user_id=90, candidate={
        "name": "Mandatory loss", "enabled": True, "delay_moves": 1, "conditions": [],
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "action": {"kind": "effects", "effects": [_loss(resource)]}})
    assert saved.status == "created"
    DecisionWarService(db).select_decision(country="A", number=1)
    move = MoveService(db).progress(caps={}, expected_move=1)
    assert move.applied_triggers and db.snapshot()["countries"]["A"]["resources"][resource] == 0
    service = ResolutionService(db, config=config)
    created = service.create(source_kind="decision", source_id="resolution-loss", source_country="A",
                             source_use_id="use-loss", source_move=2, available_move=2,
                             source_definition={"id": "resolution-loss", "description": "Loss"},
                             title={"en": "Loss", "uk": "Втрата"}, description={"en": "Loss", "uk": "Втрата"},
                             stages=[{"id": "choice", "kind": "choice", "scope": {"kind": "country", "country": "A"},
                                      "options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"},
                                                   "result": "success", "effects": [_loss(resource)]}]}]).resolution
    response = service.respond(resolution_id=created["id"], expected_revision=created["revision"],
                               stage_id="choice", expected_stage_revision=created["stage_revision"],
                               option_id="yes", actor_user_id=11)
    assert response.status == "resolved"
    assert db.snapshot()["countries"]["A"]["resources"][resource] == 0


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.anyio
async def test_admin_next_move_alpha_crash_commits_once_and_broadcasts(tmp_path, language, monkeypatch):
    db, config = _world(tmp_path, language)
    legacy = db.snapshot()
    legacy["countries"]["A"]["resources"].update({resource: -2 for resource in BUILDINGS})
    db.path.write_text(json.dumps(legacy), encoding="utf-8")
    db = Database(path=db.path, remote_mirror=None, default_language=language)
    db.create_scheduled_effect({"id": "loss", "name": "More mandatory loss", "enabled": True,
                               "scope": "country", "target_mode": "all", "target_countries": [],
                               "start_move": 1, "every_moves": 1,
                               "resource_changes": {resource: -2 for resource in BUILDINGS}})
    db.create_scheduled_effect({"id": "after", "name": "Still applies", "enabled": True,
                               "scope": "country", "target_mode": "all", "target_countries": [],
                               "start_move": 1, "every_moves": 1, "resource_changes": {"money": 7}})
    writes = Mock(wraps=db._write)
    monkeypatch.setattr(db, "_write", writes)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"db": db, "config": config,
                              "i18n": I18nManager(config)}), user_data={},
                              bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    query = SimpleNamespace(data="admin:next_move:1", from_user=SimpleNamespace(id=90),
                            message=SimpleNamespace(chat_id=90, delete=AsyncMock()),
                            answer=AsyncMock(), edit_message_text=AsyncMock())
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    writes.assert_not_called()
    query.data = next(button.callback_data
                      for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
                      for button in row if button.callback_data.startswith("admin:next_move:confirm:"))
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    writes.assert_called_once()
    state = db.snapshot()
    assert state["global_variables"]["move_number"] == 2
    assert all(state["countries"]["A"]["resources"][resource] == 0 for resource in BUILDINGS)
    assert state["countries"]["A"]["resources"]["money"] == 507
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
    texts = [call.kwargs["text"] for call in context.bot.send_message.await_args_list]
    assert any(("Next move executed" if language == "en" else "Наступний хід") in text for text in texts)
    assert any(call.kwargs["chat_id"] == 11 for call in context.bot.send_message.await_args_list)
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    writes.assert_called_once()
    assert db.snapshot() == state


def test_move_save_failure_rolls_back_all_loss_and_subsequent_effects(tmp_path, monkeypatch):
    db, _ = _world(tmp_path)
    db.create_scheduled_effect({"id": "loss", "name": "Loss", "scope": "country", "enabled": True,
                               "target_mode": "all", "target_countries": [], "start_move": 1,
                               "every_moves": 1, "resource_changes": {"factories": -2, "money": 7}})
    before, disk = db.snapshot(), db.path.read_bytes()
    monkeypatch.setattr(db, "_write", Mock(side_effect=OSError("disk failed")))
    with pytest.raises(OSError, match="disk failed"):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("resource", BUILDINGS)
def test_wt_loss_clamps_and_typed_sibling_failure_is_atomic(tmp_path, resource):
    db, _ = _world(tmp_path)
    state = db.snapshot()
    original = deepcopy(state)
    with pytest.raises(EffectError, match="negative resource"):
        apply_effects(state, {"effects": [_loss(resource), {
            "type": "add_resource", "target": "acting", "resource": "money", "value": -1000}]},
            EvaluationContext("A", 1))
    assert state == original
    db.commit(lambda data: data["wt_thresholds"].update({
        "1": {"revision": 1, "effects": {resource: -2}}}))
    db.update_global({"tension": 1})
    assert db.snapshot()["countries"]["A"]["resources"][resource] == 0
    facts = list(db.snapshot()["event_facts"].values())
    assert any(fact["payload"].get("requested_delta") == -2
               and fact["payload"].get("applied_delta") == -1 for fact in facts)


def test_recovery_repairs_negative_infrastructure_in_extra_storage(tmp_path):
    db, _ = _world(tmp_path)
    legacy = db.snapshot()
    legacy["countries"]["A"]["extra_resources"].update({resource: -2 for resource in BUILDINGS})
    db.replace_data(legacy, event_mode="recovery")
    assert all(value == 0 for value in db.snapshot()["countries"]["A"]["extra_resources"].values())
    assert all(value == -2 for value in legacy["countries"]["A"]["extra_resources"].values())
