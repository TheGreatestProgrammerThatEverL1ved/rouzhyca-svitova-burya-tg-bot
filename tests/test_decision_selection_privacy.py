"""Selection must not become an oracle for foreign conditions or strict payments."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.decision_history import count, uses
from bot.domain.state_changes import condition_failures, projection_has_negative
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.i18n import I18nManager
from bot.telegram import decisions


def resource(country, name="tokens"):
    return {"resource": {"country": country, "name": name}}


def compare(left, op=">=", right=None):
    return {"compare": {"left": left, "op": op, "right": right or {"number": 5}}}


def effect(value, target="acting", name="money", kind="add_resource"):
    return {"type": kind, "target": target, "resource": name, "value": value}


FOREIGN = compare(resource({"fixed": "Bravo"}))
LOCAL_TRUE = compare(resource("acting", "money"))
LOCAL_FALSE = compare(resource("acting", "money"), ">", {"number": 10})
CONDITIONS = ["Bravo.tokens >= 5", FOREIGN,
              compare(resource("acting", "money"), "<=", resource({"fixed": "Bravo"})),
              {"all": [LOCAL_TRUE, FOREIGN]},
              {"any": [LOCAL_FALSE, FOREIGN]}, {"not": FOREIGN}]


def world(tmp_path, foreign=0):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    for country in ("Alpha", "Bravo"):
        db.create_country(country, {
            "name": country, "resources": {"money": 10, "factories": 0,
                "military_factories": 0, "shipyards": 0, "divisions": 0, "ships": 0},
            "extra_resources": {"tokens": foreign if country == "Bravo" else 10},
            "modifiers": {}, "players": [], "disabled_resources": [], "deals": [],
        })
    db.register_player(1, name="Player")
    db.assign_player(1, "Alpha")
    return db


def set_foreign(db, value):
    db.commit(lambda s: s["countries"]["Bravo"]["extra_resources"].update(tokens=value))


@pytest.mark.parametrize("condition", CONDITIONS)
def test_foreign_comparisons_have_identical_selection_checks_and_response(tmp_path, condition):
    db = world(tmp_path)
    definition = db.upsert_control_decision("Alpha", {
        "number": 1, "name": "Conditional", "conditions": [condition],
        "resource_changes": {"money": -2},
    })
    results = []
    for balance in (0, 37):
        set_foreign(db, balance)
        state = db.snapshot()
        before = deepcopy(state)
        results.append((condition_failures(definition, state, "Alpha", selection=True),
                        projection_has_negative(state, "Alpha", definition, selection=True),
                        DecisionWarService(db).select_decision(country="Alpha", number=1)))
        assert state == before
    assert results[0] == results[1]
    assert results[0][0] == (False, True)
    assert results[0][2].status == "saved"


@pytest.mark.parametrize("tree,expected", [
    ({"all": [LOCAL_FALSE, FOREIGN]}, False),
    ({"all": [LOCAL_TRUE, FOREIGN]}, None),
    ({"any": [LOCAL_TRUE, FOREIGN]}, True),
    ({"any": [LOCAL_FALSE, FOREIGN]}, None),
    ({"not": FOREIGN}, None),
    ({"not": {"all": [LOCAL_FALSE, FOREIGN]}}, True),
    ({"not": {"any": [LOCAL_TRUE, FOREIGN]}}, False),
    ({"all": [{"not": FOREIGN}, LOCAL_TRUE]}, None),
    ({"any": [{"not": FOREIGN}, LOCAL_FALSE]}, None),
])
def test_three_valued_boolean_selection_does_not_reject_unknown(tmp_path, tree, expected):
    db = world(tmp_path)
    db.upsert_control_decision("Alpha", {"number": 1, "name": "Boolean", "conditions": [tree]})
    for balance in (0, 37):
        set_foreign(db, balance)
        assert evaluate_tree(tree, db.snapshot(), EvaluationContext("Alpha", 1), selection=True) is expected
        result = DecisionWarService(db).select_decision(country="Alpha", number=1)
        assert result.status == ("conditions_not_met" if expected is False else "saved")


def test_bound_and_self_comparisons_use_resolved_country_identity(tmp_path):
    db = world(tmp_path)
    tree = {"not": compare(resource({"binding": "recipient"}, {"binding": "pool"}))}
    for balance in (0, 37):
        set_foreign(db, balance)
        context = EvaluationContext("Alpha", 1, target_bindings={"recipient": "bRaVo"},
                                    resource_bindings={"pool": "tokens"})
        assert evaluate_tree(tree, db.snapshot(), context, selection=True) is None
        assert evaluate_tree(tree, db.snapshot(), context) is (balance < 5)
    self_context = EvaluationContext("Alpha", 1, target_bindings={"recipient": "aLpHa"},
                                     resource_bindings={"pool": "tokens"})
    assert evaluate_tree(tree, db.snapshot(), self_context, selection=True) is False
    assert condition_failures({"conditions": ["aLpHa.money > 10"]}, db.snapshot(),
                              "Alpha", selection=True) == (True, False)


@pytest.mark.parametrize("tree,low_success,high_success", [
    ({"all": [LOCAL_TRUE, FOREIGN]}, False, True),
    ({"any": [LOCAL_FALSE, FOREIGN]}, False, True),
    ({"any": [LOCAL_TRUE, FOREIGN]}, True, True),
    ({"all": [LOCAL_TRUE, {"not": FOREIGN}]}, True, False),
    ({"not": {"all": [LOCAL_FALSE, FOREIGN]}}, True, True),
])
@pytest.mark.parametrize("balance", [0, 37])
def test_mixed_conditions_are_authoritative_at_consumption(tmp_path, tree, low_success, high_success, balance):
    db = world(tmp_path, balance)
    db.upsert_control_decision("Alpha", {"number": 1, "name": "Mixed", "conditions": [tree],
                                         "resource_changes": {"money": 3}})
    assert DecisionWarService(db).select_decision(country="Alpha", number=1).status == "saved"
    result = MoveService(db).progress(caps={}, expected_move=1)
    success = low_success if balance == 0 else high_success
    assert ("Alpha" in result.applied_decisions) is success
    assert count(db.snapshot(), "Alpha", 1) == int(success)
    assert db.snapshot()["countries"]["Alpha"]["resources"]["money"] == (13 if success else 10)


@pytest.mark.parametrize("condition", ["Bravo.tokens >= 5", FOREIGN])
@pytest.mark.parametrize("start,latest,success", [(0, 37, True), (37, 0, False)])
def test_move_checks_latest_committed_condition_after_selection_and_reload(
        tmp_path, condition, start, latest, success):
    db = world(tmp_path, start)
    saved = db.upsert_control_decision("Alpha", {
        "number": 1, "name": "Conditional", "conditions": [condition],
        "resource_changes": {"money": 3}, "global_changes": {"tension": 1},
    })
    assert DecisionWarService(db).select_decision(country="Alpha", number=1).status == "saved"
    db = Database(path=db.path, remote_mirror=None)
    assert db.list_control_decisions("Alpha") == [saved]
    original_commit = db.commit

    def commit_after_foreign_writer(mutator, **kwargs):
        db.commit = original_commit
        set_foreign(db, latest)
        return original_commit(mutator, **kwargs)

    db.commit = commit_after_foreign_writer
    result = MoveService(db).progress(caps={}, expected_move=1)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert ("Alpha" in result.applied_decisions) is success
    assert ("Alpha" in result.failed_decisions) is not success
    assert count(state, "Alpha", 1) == int(success)
    assert state["countries"]["Alpha"]["resources"]["money"] == (13 if success else 10)
    assert state["global_variables"]["tension"] == int(success)
    assert state["control_decision_choices"] == {}
    assert len(uses(state, country="Alpha")) == int(success)
    assert bool([f for f in state["event_facts"].values()
                    if f["source"]["kind"] == "decision_used"]) is success


@pytest.mark.parametrize("payment", [
    {"country_resource_changes": {"Bravo": {"money": -20}}},
    {"effects": [dict(effect(-5, {"fixed": "Bravo"}, "tokens"), clamp_at_zero=False)]},
    {"effects": [effect(-5, {"fixed": "Bravo"}, "money")]},
    {"effects": [effect(-5, {"fixed": "Bravo"}, "divisions", "add_cap_exempt")]},
])
def test_foreign_payments_are_hidden_at_selection_and_atomic_at_consumption(tmp_path, payment):
    db = world(tmp_path)
    db.commit(lambda s: s["countries"]["Bravo"]["resources"].update(money=0))
    saved = db.upsert_control_decision("Alpha", {
        "number": 1, "name": "Payment", "resource_changes": {"money": 3},
        "global_changes": {"tension": 1}, **payment,
    })
    state = db.snapshot()
    assert projection_has_negative(state, "Alpha", saved) is True
    assert projection_has_negative(state, "Alpha", saved, selection=True) is False
    assert DecisionWarService(db).select_decision(country="Alpha", number=1).status == "saved"
    result = MoveService(db).progress(caps={}, expected_move=1)
    reloaded = Database(path=db.path, remote_mirror=None).snapshot()
    money_payment = "country_resource_changes" in payment or payment["effects"][0]["resource"] == "money"
    assert bool(result.applied_decisions) is money_payment
    assert bool(result.failed_decisions) is not money_payment
    assert reloaded["global_variables"]["tension"] == int(money_payment)
    assert count(reloaded, "Alpha", 1) == int(money_payment)
    if money_payment:
        assert reloaded["countries"]["Alpha"]["resources"]["money"] == 13
        assert reloaded["countries"]["Bravo"]["resources"]["money"] == (-20 if "country_resource_changes" in payment else -5)
    else:
        assert reloaded["countries"] == state["countries"]
    assert any(f["source"]["kind"] == "decision_used" for f in reloaded["event_facts"].values()) is money_payment


@pytest.mark.parametrize("balance,success", [(0, False), (37, True)])
def test_foreign_strict_payment_uses_latest_state_and_preserves_accepted_history(tmp_path, balance, success):
    db = world(tmp_path, 37 if not success else 0)
    db.upsert_control_decision("Alpha", {"number": 2, "name": "Earlier", "resource_changes": {"money": 1}})
    DecisionWarService(db).select_decision(country="Alpha", number=2)
    MoveService(db).progress(caps={}, expected_move=1)
    history = deepcopy(db.snapshot()["control_decision_history"])
    db.upsert_control_decision("Alpha", {"number": 1, "name": "Payment", "effects": [
        effect(3), dict(effect(-5, {"fixed": "Bravo"}, "tokens"), clamp_at_zero=False)]})
    assert DecisionWarService(db).select_decision(country="Alpha", number=1).status == "saved"
    set_foreign(db, balance)
    db = Database(path=db.path, remote_mirror=None)
    MoveService(db).progress(caps={}, expected_move=2)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert count(state, "Alpha", 1) == int(success)
    assert state["countries"]["Alpha"]["resources"]["money"] == (14 if success else 11)
    assert state["countries"]["Bravo"]["extra_resources"]["tokens"] == (32 if success else 0)
    assert state["control_decision_history"]["uses"][:1] == history["uses"]


def test_strict_foreign_payment_save_failure_rolls_back_and_retry_consumes_once(tmp_path):
    db = world(tmp_path, 37)
    db.upsert_control_decision("Alpha", {"number": 1, "name": "Payment", "effects": [
        effect(3), dict(effect(-5, {"fixed": "Bravo"}, "tokens"), clamp_at_zero=False)]})
    DecisionWarService(db).select_decision(country="Alpha", number=1)
    before, disk, save = db.snapshot(), db.path.read_bytes(), db._store.save
    db._store.save = Mock(side_effect=OSError("save failed"))
    with pytest.raises(OSError, match="save failed"):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db._store.save = save
    MoveService(db).progress(caps={}, expected_move=1)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert count(state, "Alpha", 1) == 1
    assert state["countries"]["Bravo"]["extra_resources"]["tokens"] == 32
    assert state["countries"]["Alpha"]["resources"]["money"] == 13


@pytest.mark.parametrize("local", [
    {"conditions": ["money > 10"]},
    {"resource_changes": {"money": -11}},
    {"country_resource_changes": {"Alpha": {"money": -11}}},
    {"effects": [effect(-5, {"fixed": "Bravo"}, "money"), effect(-11)]},
    {"effects": [effect(-11), effect(-5, {"fixed": "Bravo"}, "money")]},
    {"effects": [effect(-11, {"fixed": "aLpHa"})]},
])
def test_local_conditions_block_but_money_payments_allow_selection_with_hidden_foreign_failure(tmp_path, local):
    db = world(tmp_path)
    for balance in (0, 37):
        db.commit(lambda s: s["countries"]["Bravo"]["resources"].update(money=balance))
        db.upsert_control_decision("Alpha", {"number": 1, "name": "Local", **local})
        expected = "conditions_not_met" if "conditions" in local else "saved"
        assert DecisionWarService(db).select_decision(country="Alpha", number=1).status == expected
        assert bool(db.snapshot()["control_decision_choices"]) is (expected == "saved")


def test_selection_projection_preserves_legacy_typed_order_and_assignment(tmp_path):
    db = world(tmp_path)
    for operations, expected in [
        ([effect(0, kind="set_resource"), effect(-1)], True),
        ([effect(5), effect(-5)], False),
    ]:
        definition = {"resource_changes": {"money": -10},
                      "effects": [effect(-5, {"fixed": "Bravo"}, "money"), *operations]}
        state = db.snapshot()
        before = deepcopy(state)
        assert projection_has_negative(state, "Alpha", definition, selection=True) is expected
        assert state == before


def test_permissions_enabled_use_limits_and_current_definition_remain_authoritative(tmp_path):
    db = world(tmp_path)
    service = DecisionWarService(db)
    saved = db.upsert_control_decision("Alpha", {"number": 1, "name": "Decision", "conditions": [FOREIGN]})
    assert service.toggle_decision_for_player(actor_user_id=2, country="Alpha", number=1).status == "unauthorized"
    assert service.select_decision(country="Alpha", number=1).status == "saved"
    revised = db.upsert_control_decision("Alpha", {**saved, "conditions": ["money > 10"]})
    assert revised["revision"] == 2
    assert service.select_decision(country="Alpha", number=1).status == "conditions_not_met"
    MoveService(db).progress(caps={}, expected_move=1)
    assert count(db.snapshot(), "Alpha", 1) == 0
    db.upsert_control_decision("Alpha", {"number": 1, "name": "Decision", "enabled": False})
    assert service.select_decision(country="Alpha", number=1).status == "disabled"
    db.upsert_control_decision("Alpha", {"number": 1, "name": "Decision", "enabled": True, "conditions": []})
    assert service.select_decision(country="Alpha", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=2)
    assert service.select_decision(country="Alpha", number=1).status == "already_used"


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("condition", ["Bravo.tokens >= 5", {"all": [LOCAL_TRUE, {"not": FOREIGN}]}])
@pytest.mark.parametrize("local_payment", [-2, -11])
async def test_player_views_previews_and_callback_responses_are_foreign_balance_independent(
        tmp_path, language, condition, local_payment):
    db = world(tmp_path)
    db.set_player_language(1, language)
    saved = db.upsert_control_decision("Alpha", {"number": 1, "name": "Private condition",
        "resource_changes": {"money": local_payment},
        "conditions": [condition], "effects": [
            dict(effect(-5, {"fixed": "Bravo"}, "tokens"), clamp_at_zero=False)],
        "target_slots": [{"kind": "country", "bindings": ["recipient"],
                          "min": 1, "max": 1, "allow_self": False}],
        "player_branch": {"options": [
            {"id": "yes", "label": {"en": "Yes", "uk": "Так"},
             "effects": [effect(-5, {"binding": "recipient"}, "money")]},
            {"id": "no", "label": {"en": "No", "uk": "Ні"}, "effects": []}]},
        "approval_stages": [{"id": "approval", "kind": "country_approval", "country": "Bravo",
                             "accept_effects": [effect(-5, {"fixed": "Bravo"}, "money")],
                             "decline_effects": []}],
    })
    config = BotConfig(bot_token="123:test", enable_i18n=True, admins=[99])
    followup = TriggerService(db, config=config).save(actor_user_id=99, candidate={
        "name": "Followup", "enabled": True, "delay_moves": 3,
        "source": {"kind": "decision_used", "country": "Alpha", "decision_id": saved["id"]},
        "conditions": [FOREIGN], "action": {"kind": "effects", "effects": [
            dict(effect(-5, {"fixed": "Bravo"}, "tokens"), clamp_at_zero=False)]}})
    assert followup.status == "created"
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "db": db, "config": config, "i18n": I18nManager(config), "resource_emojis": {}}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    observed = []
    for balance in (0, 37):
        set_foreign(db, balance)
        DecisionWarService(db).select_decision(country="Alpha", number=None)
        query = SimpleNamespace(from_user=SimpleNamespace(id=1), answer=AsyncMock(),
            message=SimpleNamespace(chat_id=1, message_id=1), edit_message_text=AsyncMock())
        kwargs = dict(country_view=None, country_name="Alpha", flow_token="flow")
        await decisions.show_country_decisions(query, context, config, db, **kwargs)
        initial = query.edit_message_text.await_args
        await decisions.select_country_decision(query, "1", context, config, db, **kwargs)
        assert db.snapshot()["control_decision_choices"]["Alpha"]["number"] == 1
        observed.append((initial, query.edit_message_text.await_args, query.answer.await_args_list))
        text = initial.args[0]
        assert "Bravo" in text and "Tokens" in text and "&gt;= 5" in text
        assert "37" not in text
        buttons = [b for row in initial.kwargs["reply_markup"].inline_keyboard for b in row]
        assert any(b.text.startswith("⚪️")
                   for b in buttons if ":decision_select:" in b.callback_data)
        assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
        assert len(text) <= 4096
        assert all(len(call.args[0]) <= 200 for call in query.answer.await_args_list)
    assert observed[0] == observed[1]
    expected = ("Decision saved for the current move." if language == "en" else
                "Рішення збережено для поточного ходу.")
    assert observed[0][2][0].args[0] == expected
