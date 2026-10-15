"""Deferred source prerequisites use accepted snapshots and current atomic state."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from bot.i18n import I18nManager

main = importlib.import_module("bot.main")


def resource(country="acting", name="money"):
    return {"resource": {"country": country, "name": name}}


def compare(left, op=">=", right=None):
    return {"compare": {"left": left, "op": op, "right": right or {"number": 5}}}


FOREIGN = compare(resource({"fixed": "B"}))
LOCAL_TRUE = compare(resource())
LOCAL_FALSE = compare(resource(), ">", {"number": 10})


def effect(value=3, resource="money", target="acting"):
    return {"type": "add_resource", "target": target, "resource": resource, "value": value}


def world(tmp_path):
    db = Database(path=tmp_path / "state.json", remote_mirror=None)
    for country in ("A", "B"):
        db.create_country(country, {"name": country,
            "resources": {"money": 10, "happiness": 0, "factories": 0,
                          "military_factories": 0, "shipyards": 0, "divisions": 0, "ships": 0},
            "extra_resources": {"tokens": 10}, "modifiers": {}, "players": [], "deals": []})
    for actor, country in ((11, "A"), (12, "A"), (21, "B")):
        db.register_player(actor)
        db.add_player_country(actor, country)
    db.add_admin(90)
    config = BotConfig(bot_token="123:test", admins=[90], sysadmins=[91], enable_i18n=True)
    return db, config


def set_money(db, value, country="B"):
    db.commit(lambda state: state["countries"][country]["resources"].update(money=value))


def branch(effects=None):
    return {"options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"},
                         "effects": effects if effects is not None else [effect()]},
                        {"id": "other", "label": "Other", "effects": []}]}


def consume(db, conditions=None, **definition):
    saved = db.upsert_control_decision("A", {
        "number": 1, "name": "Deferred", "description": "Accepted source",
        "max_uses": 1, "conditions": conditions or [], "player_branch": branch(), **definition})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.applied_decisions.keys() == {"A"}
    record = db.snapshot()["resolutions"][result.created_resolution_ids[0]]
    assert record["source"]["definition"] == saved
    assert len(uses(db.snapshot(), country="A")) == 1
    return record


def respond(service, record, option="yes", actor=11, **overrides):
    args = {"resolution_id": record["id"], "expected_revision": record["revision"],
            "stage_id": record["stages"][record["current_stage"]]["id"],
            "expected_stage_revision": record["stage_revision"],
            "option_id": option, "actor_user_id": actor, **overrides}
    return service.respond(**args)


def assert_blocked(db, service, record, **response):
    before = db.snapshot()
    reloaded_before = Database(path=db.path, remote_mirror=None).snapshot()
    persisted = db.path.read_bytes()
    # An aborted transaction must not even attempt persistence or remote dispatch.
    save = db._store.save
    db._store.save = Mock(side_effect=AssertionError("blocked response saved"))
    try:
        result = respond(service, record, **response)
    finally:
        db._store.save = save
    assert result.status == "prerequisites_unavailable"
    assert result.resolution == record
    assert db.snapshot() == before
    assert db.path.read_bytes() == persisted
    assert Database(path=db.path, remote_mirror=None).snapshot() == reloaded_before
    return result


@pytest.mark.parametrize("condition", ["B.money >= 5", FOREIGN])
@pytest.mark.parametrize("selected_balance", [0, 10])
def test_selection_consumption_finalization_reload_retry_once(tmp_path, condition, selected_balance):
    db, config = world(tmp_path)
    set_money(db, selected_balance)
    saved = db.upsert_control_decision("A", {
        "number": 1, "name": "Deferred", "conditions": [condition], "max_uses": 1,
        "resource_changes": {"money": 2}, "player_branch": branch([
            effect(-2), effect(1, "factories"), effect(2, target={"fixed": "B"}),
            {"type": "add_global", "name": "tension", "value": 25}])})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    set_money(db, 10)
    moved = MoveService(db).progress(caps={}, expected_move=1)
    record = db.snapshot()["resolutions"][moved.created_resolution_ids[0]]
    assert record["source"]["definition"] == saved
    history = deepcopy(db.snapshot()["control_decision_history"])
    set_money(db, 0)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record)
    assert_blocked(db, service, record)  # identical callback stays retryable
    set_money(db, 10)
    # Live source edits and deletion cannot remove the accepted prerequisite/effects.
    db.upsert_control_decision("A", {"number": 1, "id": saved["id"], "conditions": [],
                                     "player_branch": branch([effect(999)])}, expected_revision=1)
    assert db.delete_control_decision("A", 1)
    set_money(db, 0)
    assert_blocked(db, service, record)
    set_money(db, 10)
    assert respond(service, record).status == "resolved"
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["factories"] == 1
    assert state["global_variables"]["tension"] == 25
    assert state["wt_threshold_receipts"]
    assert state["control_decision_history"] == history
    assert state["resolutions"][record["id"]]["source"] == record["source"]
    assert respond(service, record).status == "already_resolved"
    assert db.snapshot() == state


@pytest.mark.parametrize("condition,start,latest,expected", [
    ("5 <= b.money", 10, 0, False),
    ("money <= B.money", 10, 0, False),
    ("A.money >= 5", 10, 0, True),
    ("global.tension <= 0.5", 10, 0, True),
    ({"all": [LOCAL_TRUE, FOREIGN]}, 10, 0, False),
    ({"any": [LOCAL_FALSE, FOREIGN]}, 10, 0, False),
    ({"any": [LOCAL_TRUE, FOREIGN]}, 10, 0, True),
    ({"not": FOREIGN}, 0, 10, False),
    ({"not": {"all": [LOCAL_FALSE, FOREIGN]}}, 10, 0, True),
    ({"not": {"any": [LOCAL_FALSE, FOREIGN]}}, 0, 10, False),
    ({"all": [LOCAL_TRUE, {"any": [LOCAL_FALSE, FOREIGN]}]}, 10, 0, False),
    ({"any": [{"not": FOREIGN}, LOCAL_TRUE]}, 10, 0, True),
    (compare(resource(), "<=", resource({"fixed": "B"})), 10, 0, False),
])
def test_mixed_boolean_expressions_are_checked_whole(tmp_path, condition, start, latest, expected):
    db, config = world(tmp_path)
    set_money(db, start)
    record = consume(db, [condition])
    set_money(db, latest)
    service = ResolutionService(db, config=config)
    if expected:
        assert respond(service, record).status == "resolved"
    else:
        assert_blocked(db, service, record)


def test_separate_local_prerequisites_are_not_rechecked(tmp_path):
    db, config = world(tmp_path)
    record = consume(db, [FOREIGN, "money >= 10", compare(resource(), ">=", {"number": 10})],
                     resource_changes={"money": -8})
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 2
    assert respond(ResolutionService(db, config=config), record).status == "resolved"


@pytest.mark.parametrize("kind,option", [("country_approval", "accept"),
                                         ("admin_approval", "accept"),
                                         ("country_approval", "decline"),
                                         ("admin_approval", "decline")])
def test_staged_approval_success_and_explicit_failure_are_guarded(tmp_path, kind, option):
    db, config = world(tmp_path)
    approval = {"id": "approval", "kind": kind,
                **({"country": "B"} if kind == "country_approval" else {}),
                "accept_effects": [effect(4)], "decline_effects": [effect(-2)]}
    record = consume(db, [FOREIGN], approval_stages=[approval])
    service = ResolutionService(db, config=config)
    set_money(db, 0)
    advanced = respond(service, record)
    assert advanced.status == "advanced"  # continuation does not run its held effects
    record = advanced.resolution
    assert len(record["responses"]) == 1
    actor = 21 if kind == "country_approval" else 91
    assert_blocked(db, service, record, option=option, actor=actor)
    set_money(db, 10)
    result = respond(service, record, option=option, actor=actor)
    assert result.status == "resolved"
    assert result.resolution["responses"][:1] == record["responses"]
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == (17 if option == "accept" else 8)
    assert len(uses(db.snapshot(), country="A")) == 1


def test_no_effect_decline_drops_held_branch_without_foreign_gate(tmp_path):
    db, config = world(tmp_path)
    record = consume(db, [FOREIGN], approval_stages=[{
        "id": "approval", "kind": "admin_approval", "accept_effects": [], "decline_effects": []}])
    service = ResolutionService(db, config=config)
    record = respond(service, record).resolution
    set_money(db, 0)
    before = db.snapshot()
    result = respond(service, record, option="decline", actor=91)
    assert result.status == "resolved"
    assert result.resolution["outcome"] == {"status": "failure", "effects": []}
    assert db.snapshot()["countries"] == before["countries"]
    assert db.snapshot()["event_facts"] == before["event_facts"]
    assert len(uses(db.snapshot(), country="A")) == 1


@pytest.mark.parametrize("binding_country", ["B", "A"])
def test_accepted_country_and_resource_bindings_and_current_source_moves(tmp_path, binding_country):
    db, config = world(tmp_path)
    service = ResolutionService(db, config=config)
    # Real persisted service API also supports bound predicates/resource contexts.
    record = service.create(source_kind="decision", source_id="bound", source_country="A",
        source_use_id="bound-use", source_move=1, available_move=1,
        source_definition={"conditions": [{"all": [
            compare(resource({"binding": "recipient"}, {"binding": "pool"})),
            compare({"move": "source"}, "==", {"number": 1}),
            compare({"move": "current"}, "==", {"number": 3}),
            compare({"move": "since_source"}, ">=", {"number": 1})]}]},
        title="Bound", description="Accepted",
        target_bindings={"countries": {"recipient": binding_country}, "resources": {"pool": "money"}},
        stages=[{"id": "choice", "kind": "choice", "scope": {"kind": "country", "country": "A"},
                 "options": [{"id": "yes", "label": "Yes", "result": "success", "effects": [effect()]}]}]
    ).resolution
    db.commit(lambda state: state["global_variables"].update(move_number=3))
    set_money(db, 0)
    if binding_country == "B":
        assert_blocked(db, service, record)
        set_money(db, 10)
    assert respond(service, record).status == "resolved"
    assert service.get(record["id"])["target_bindings"] == record["target_bindings"]


@pytest.mark.parametrize("source_kind", ["decision_used", "opening_move"])
@pytest.mark.parametrize("explicit_condition", [True, False])
def test_trigger_occurrence_prerequisites_do_not_replay_source_decision(tmp_path, source_kind, explicit_condition):
    db, config = world(tmp_path)
    decision = db.upsert_control_decision("A", {
        "number": 1, "name": "Source", "conditions": ["B.money >= 5"]})
    source = ({"kind": "decision_used", "country": "A", "decision_id": decision["id"]}
              if source_kind == "decision_used" else {"kind": "opening_move", "country": "A", "move": 2})
    trigger_service = TriggerService(db)
    definition = trigger_service.save(actor_user_id=90, candidate={
        "name": "Follow-up", "enabled": True, "source": source,
        **({"delay_moves": 1} if source_kind == "decision_used" else {}),
        "conditions": [FOREIGN] if explicit_condition else [],
        "action": {"kind": "resolution", "title": "Accepted trigger", "description": "Choose",
                   "stages": [{"id": "choice", "kind": "choice",
                               "scope": {"kind": "country", "country": "A"},
                               "options": [{"id": "yes", "label": "Yes", "result": "success",
                                            "effects": [effect()]}]}]}}).definition
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    occurrence = record["source"]["definition"]
    assert record["source"]["kind"] == "trigger"
    assert record["source"]["id"] == definition["id"]
    assert record["source"]["use_id"] == occurrence["id"]
    assert occurrence["source"]["kind"] == source_kind
    if source_kind == "decision_used":
        assert occurrence["source"]["decision_id"] == decision["id"]
        assert occurrence["source"]["use_id"] == uses(db.snapshot(), country="A")[0]["id"]
    changed = trigger_service.save(actor_user_id=90, candidate={**definition,
        "enabled": False, "conditions": [], "name": "Edited"}, expected_revision=1)
    assert changed.status == "updated"
    assert db.delete_control_decision("A", 1)
    set_money(db, 0)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    if explicit_condition:
        assert_blocked(db, service, record)
        set_money(db, 10)
    assert respond(service, record).status == "resolved"
    assert service.get(record["id"])["source"] == record["source"]
    assert db.snapshot()["trigger_occurrences"][occurrence["id"]]["status"] == "dispatched"
    assert len(db.snapshot()["trigger_occurrences"]) == 1
    assert len(uses(db.snapshot(), country="A")) == 1


def test_revalidation_is_inside_commit_with_authority_revision_and_race_checks(tmp_path):
    db, config = world(tmp_path)
    record = consume(db, [FOREIGN])
    service = ResolutionService(db, config=config)
    original_commit = db.commit

    def foreign_writer_before_lock(mutator, **kwargs):
        db.commit = original_commit
        set_money(db, 0)
        return original_commit(mutator, **kwargs)

    db.commit = foreign_writer_before_lock
    assert respond(service, record).status == "prerequisites_unavailable"
    before = db.snapshot()
    assert respond(service, record, actor=99).status == "unauthorized"
    assert respond(service, record, expected_revision=9).status == "stale_revision"
    assert respond(service, record, expected_stage_revision=9).status == "stale_stage"
    assert db.snapshot() == before
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda actor: respond(service, record, actor=actor), (11, 12)))
    assert [result.status for result in results] == ["prerequisites_unavailable"] * 2
    assert db.snapshot() == before
    set_money(db, 10)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda actor: respond(service, record, actor=actor), (11, 12)))
    assert sorted(result.status for result in results) == ["already_resolved", "resolved"]
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 13
    assert len(uses(db.snapshot(), country="A")) == 1


def test_retry_still_preserves_strict_affordability_and_disk_rollback(tmp_path):
    db, config = world(tmp_path)
    record = consume(db, [FOREIGN], player_branch=branch([effect(2), effect(-20, target={"fixed": "B"})]))
    service = ResolutionService(db, config=config)
    set_money(db, 0)
    assert_blocked(db, service, record)
    set_money(db, 10)
    before = db.snapshot()
    with pytest.raises(EffectError, match="negative resource"):
        respond(service, record)
    assert db.snapshot() == before
    set_money(db, 30)
    before = db.snapshot()
    save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError, match="disk failure"):
        respond(service, record)
    db._store.save = save
    assert db.snapshot() == before
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    assert respond(service, record).status == "resolved"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 12
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == 10


async def route(context, actor, data):
    query = SimpleNamespace(data=data, from_user=SimpleNamespace(id=actor),
        message=SimpleNamespace(chat_id=actor, message_id=1, chat=SimpleNamespace(id=actor), delete=AsyncMock()),
        answer=AsyncMock(), edit_message_text=AsyncMock())
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    return query


def buttons(query):
    return [button for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row]


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("approval", [False, True])
async def test_routed_generic_retry_feedback_without_terminal_notifications(tmp_path, language, approval):
    db, config = world(tmp_path)
    db.set_player_language(11, language)
    record = consume(db, [FOREIGN], **({"approval_stages": [{"id": "approval",
        "kind": "country_approval", "country": "A", "accept_effects": [], "decline_effects": []}]}
        if approval else {}))
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"db": db, "config": config,
        "i18n": I18nManager(config), "resource_emojis": {}, "resource_caps": {}}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    if approval:
        record = respond(ResolutionService(db, config=config), record).resolution
    detail = await route(context, 11, f"r:v:{record['id']}")
    option = "accept" if approval else "yes"
    callback = next(button.callback_data for button in buttons(detail) if f":{option}:" in button.callback_data)
    texts = []
    for balance in (0, 1):
        set_money(db, balance)
        before = db.snapshot()
        detail = await route(context, 11, f"r:v:{record['id']}")
        texts.append(detail.edit_message_text.await_args.args[0])
        blocked = await route(context, 11, callback)
        expected = I18nManager(config).get_translator(language)("resolution", "prerequisites_unavailable")
        assert blocked.answer.await_args.args[0] == expected
        assert blocked.answer.await_args.kwargs["show_alert"] is True
        assert len(expected) <= 200
        assert "B" not in expected and "money" not in expected
        assert db.snapshot() == before
        blocked.edit_message_text.assert_not_awaited()
        context.bot.send_message.assert_not_awaited()
    assert texts[0] == texts[1]
    set_money(db, 10)
    await route(context, 11, callback)
    assert db.snapshot()["resolutions"][record["id"]]["status"] == "resolved"
    assert context.bot.send_message.await_count > 0
    notices = context.bot.send_message.await_count
    await route(context, 11, callback)
    assert context.bot.send_message.await_count == notices


def test_foreign_expression_is_not_skipped_when_local_branch_used_to_suffice(tmp_path):
    db, config = world(tmp_path)
    record = consume(db, [{"any": [LOCAL_TRUE, FOREIGN]}])
    set_money(db, 0, "A")
    set_money(db, 0)
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record)
    set_money(db, 10)
    assert respond(service, record).status == "resolved"


@pytest.mark.parametrize("approval", [False, True])
def test_bound_proposal_and_accepted_targets_survive_blocked_terminal(tmp_path, approval):
    db, config = world(tmp_path)
    record = consume(db, [FOREIGN], player_branch=branch([effect(target={"binding": "recipient"})]),
        target_slots=[{"kind": "country", "bindings": ["recipient"], "min": 1, "max": 1, "allow_self": False}],
        **({"approval_stages": [{"id": "approval", "kind": "admin_approval",
                                "accept_effects": [], "decline_effects": []}]} if approval else {}))
    service = ResolutionService(db, config=config)
    record = service.edit_proposal(resolution_id=record["id"], expected_revision=record["revision"],
                                   actor_user_id=11, slot_binding="recipient", target_country="B").resolution
    record = service.edit_proposal(resolution_id=record["id"], expected_revision=record["revision"],
                                   actor_user_id=11, option_id="yes").resolution
    if approval:
        record = respond(service, record).resolution
        assert record["responses"][0]["target_bindings"] == record["target_bindings"]
    set_money(db, 0)
    assert_blocked(db, service, record, option="accept" if approval else "yes", actor=91 if approval else 11)
    set_money(db, 10)
    assert respond(service, record, option="accept" if approval else "yes", actor=91 if approval else 11).status == "resolved"
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == 13


def test_multiple_choice_stages_hold_all_previous_responses_on_blocked_terminal(tmp_path):
    db, config = world(tmp_path)
    action = {"kind": "resolution", "title": "Stages", "description": "Choose",
        "stages": [{"id": f"choice{index}", "kind": "choice",
                    "scope": {"kind": "country", "country": "A"},
                    "options": [{"id": "yes", "label": "Yes",
                                 "result": "success" if index == 2 else "continue",
                                 "effects": [] if index == 2 else [effect(index + 1)]}]}
                   for index in range(3)]}
    TriggerService(db).save(actor_user_id=90, candidate={"name": "Multi-stage", "enabled": True,
        "source": {"kind": "opening_move", "country": "A", "move": 2},
        "conditions": [FOREIGN], "action": action})
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    service = ResolutionService(db, config=config)
    set_money(db, 0)
    for _ in range(2):
        result = respond(service, record)
        assert result.status == "advanced"
        record = result.resolution
    assert len(record["responses"]) == 2
    assert_blocked(db, service, record)  # empty final option still releases held effects
    set_money(db, 10)
    assert respond(service, record).status == "resolved"
    assert service.get(record["id"])["responses"][:2] == record["responses"]
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 13


@pytest.mark.parametrize("condition", ["at war with B",
    {"war": {"country": "acting", "with": {"fixed": "B"}}},
    {"war": {"country": {"fixed": "B"}}},
    {"war_duration": {"country": {"fixed": "B"}, "op": ">=", "moves": 1}}])
def test_explicit_foreign_war_conditions_are_rechecked_without_source_replay(tmp_path, condition):
    db, config = world(tmp_path)
    war = db.start_war("A", "B")
    record = consume(db, [condition])
    db.end_war("A", "B", occurrence_id=war["id"])
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record)
    db.start_war("A", "B")
    assert respond(service, record).status == "resolved"


@pytest.mark.parametrize("test", ["not_used", "total_count", "count"])
def test_foreign_decision_history_predicates_are_rechecked(tmp_path, test):
    db, config = world(tmp_path)
    db.upsert_control_decision("B", {"number": 1, "name": "Other"})
    predicate = {"country": {"fixed": "B"}, "test": test,
                 **({"number": 1} if test != "total_count" else {}),
                 **({"op": "==", "value": 0} if test != "not_used" else {})}
    record = consume(db, [{"decision": predicate}])
    assert DecisionWarService(db).select_decision(country="B", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=2)
    assert_blocked(db, ResolutionService(db, config=config), record)


@pytest.mark.parametrize("foreign_country", [True, False])
def test_foreign_trade_country_or_counterparty_prerequisites_are_rechecked(tmp_path, foreign_country):
    from bot.application import TradeService

    db, config = world(tmp_path)
    predicate = {"country": {"fixed": "B"} if foreign_country else "acting", "op": "==", "value": 0,
                 **({} if foreign_country else {"counterparty": {"fixed": "B"}})}
    record = consume(db, [{"completed_trade_count": predicate}])
    trades = TradeService(db, clock=lambda: 100)
    trade = trades.create(from_country="A", to_country="B", offer_from={"money": 1},
                          offer_to={}, trade_type="silent", timeout_seconds=100, actor_user_id=11)
    for actor in (11, 12, 21):
        result = trades.set_signature(trade_id=trade.trade_id, user_id=actor, signed=True, caps={})
    assert result.execution.status == "success"
    assert_blocked(db, ResolutionService(db, config=config), record)


@pytest.mark.parametrize("owner", ["A", "B"])
def test_explicit_spirit_prerequisite_uses_foreign_owner_without_rechecking_local_spirit(tmp_path, owner):
    from bot.application.spirits import SpiritService

    db, config = world(tmp_path)
    spirits = SpiritService(db)
    spirit = spirits.save(actor_user_id=90, candidate={"id": "prerequisite", "country": owner,
        "name": "Prerequisite", "description": "", "active": True, "modifiers": {}}).spirit
    record = consume(db, [{"spirit": {"id": spirit["id"], "state": "active"}}])
    changed = spirits.set_active(actor_user_id=90, spirit_id=spirit["id"], active=False, expected_revision=1)
    assert changed.status == "updated"
    service = ResolutionService(db, config=config)
    if owner == "B":
        assert_blocked(db, service, record)
        assert spirits.set_active(actor_user_id=90, spirit_id=spirit["id"], active=True,
                                  expected_revision=2).status == "updated"
    assert respond(service, record).status == "resolved"
