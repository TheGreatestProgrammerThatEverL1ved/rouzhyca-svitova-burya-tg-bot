"""Foreign accept-only contributions are checked at approval, inside real commits."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.resolutions import ResolutionService
from bot.database import Database
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from bot.i18n import I18nManager
from test_resolution_foreign_conditions import (world, respond, assert_blocked, route, buttons,
                                                compare, resource, set_money)
from test_strict_payments import addition, requirement, balance, set_balance


PAYMENT = requirement("tokens", 5, {"fixed": "B"})


def approval(identity="pay", effects=None, decline=None, country="B"):
    return {"id": identity, "kind": "country_approval" if country else "admin_approval",
            **({"country": country} if country else {}),
            "accept_effects": effects if effects is not None else [
                addition("money", 3), addition("tokens", -5, {"fixed": "B"})],
            "decline_effects": decline or []}


def select(db, conditions=None, **definition):
    saved = db.upsert_control_decision("A", {"number": 1, "name": "Contribution",
        "description": "Foreign contribution", "max_uses": 1,
        "conditions": [PAYMENT] if conditions is None else conditions,
        "approval_stages": [approval()], **definition})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    return saved


def request(db):
    moved = MoveService(db).progress(caps={}, expected_move=1)
    assert moved.applied_decisions.keys() == {"A"}
    assert len(uses(db.snapshot(), country="A")) == 1
    return db.snapshot()["resolutions"][moved.created_resolution_ids[0]]


@pytest.mark.parametrize("condition", [PAYMENT, "B.tokens >= 5", "5 <= B.tokens",
    {"compare": {"left": {"number": 5}, "op": "<=", "right": resource({"fixed": "B"}, "tokens")}},
    {"all": [requirement("money", 5), {"all": [PAYMENT, compare(resource({"fixed": "B"}))]}]}])
@pytest.mark.parametrize("initial", [0, 10])
def test_payment_timing_live_state_reload_source_edits_and_exactly_once(tmp_path, condition, initial):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", initial)
    saved = select(db, [condition])
    record = request(db)
    assert record["source"]["definition"] == saved
    assert balance(db.snapshot(), "B", "tokens") == initial
    assert balance(db.snapshot(), "A", "money") == 10
    # Current definitions cannot rewrite the accepted conditions or bundles.
    db.upsert_control_decision("A", {"number": 1, "name": "Changed", "conditions": [],
                                     "approval_stages": [approval(effects=[])]})
    set_balance(db, "B", "tokens", 4)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record, option="accept", actor=21)
    assert_blocked(db, service, record, option="accept", actor=21)
    set_balance(db, "B", "tokens", 5)
    result = respond(service, record, option="accept", actor=21)
    assert result.status == "resolved"
    state = db.snapshot()
    assert balance(state, "B", "tokens") == 0 and balance(state, "A", "money") == 13
    assert result.resolution["source"] == record["source"]
    assert result.resolution["stages"] == record["stages"]
    fact = next(f for f in state["event_facts"].values()
                if f["cause_id"] == record["id"] and f["country"] == "B")
    assert fact["payload"]["requested_delta"] == fact["payload"]["applied_delta"] == -5
    assert respond(service, record, option="accept", actor=21).status == "already_resolved"
    assert db.snapshot() == state
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


@pytest.mark.parametrize("decline", [[], [addition("money", -2), addition("tokens", 1, {"fixed": "B"})]])
def test_decline_does_not_require_or_spend_accept_only_payment(tmp_path, decline):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    select(db, approval_stages=[approval(decline=decline)])
    record = request(db)
    service = ResolutionService(db, config=config)
    before = db.snapshot()
    assert respond(service, record, option="decline", actor=21).status == "resolved"
    state = db.snapshot()
    assert balance(state, "B", "tokens") == int(bool(decline))
    assert balance(state, "A", "money") == (8 if decline else 10)
    assert not any(f["payload"].get("requested_delta") == -5 for f in state["event_facts"].values())
    if not decline:
        assert state["event_facts"] == before["event_facts"]


@pytest.mark.parametrize("unrelated", ["B.money >= 5", {"any": [compare(resource({"fixed": "B"})),
                                       compare(resource(), ">", {"number": 100})]}])
def test_unrelated_foreign_gate_at_next_move(tmp_path, unrelated):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    set_money(db, 0)
    select(db, [{"all": [PAYMENT, unrelated]}] if isinstance(unrelated, dict) else [PAYMENT, unrelated])
    moved = MoveService(db).progress(caps={}, expected_move=1)
    assert not moved.applied_decisions and moved.failed_decisions.keys() == {"A"}
    assert not db.snapshot()["resolutions"] and not uses(db.snapshot(), country="A")


@pytest.mark.parametrize("case", ["no_approval", "admin", "wrong_country", "wrong_amount",
                                   "immediate", "decline_cost", "explicit_penalty"])
def test_only_demonstrably_matching_accept_only_contribution_is_deferred(tmp_path, case):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    definition = {}
    if case == "no_approval":
        db.upsert_control_decision("A", {"number": 1, "name": "No approval", "conditions": [PAYMENT],
                                         "effects": [addition("tokens", -5, {"fixed": "B"})]})
        assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    else:
        stage = approval(country=None if case == "admin" else "A" if case == "wrong_country" else "B")
        if case == "wrong_amount":
            stage["accept_effects"][-1]["value"] = -3
        elif case == "immediate":
            definition["effects"] = [addition("tokens", -1, {"fixed": "B"})]
        elif case == "decline_cost":
            stage["decline_effects"] = [addition("tokens", -5, {"fixed": "B"})]
        elif case == "explicit_penalty":
            stage["accept_effects"][-1]["clamp_at_zero"] = True
        select(db, approval_stages=[stage], **definition)
    moved = MoveService(db).progress(caps={}, expected_move=1)
    assert not moved.applied_decisions and not db.snapshot()["resolutions"]
    assert balance(db.snapshot(), "B", "tokens") == 0


def test_local_balance_conditions_still_gate_selection_and_next_move(tmp_path):
    db, config = world(tmp_path)
    set_money(db, 4, "A")
    db.upsert_control_decision("A", {"number": 1, "name": "Local", "conditions": ["money >= 5"],
                                     "approval_stages": [approval(country="A")]})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "conditions_not_met"
    set_money(db, 5, "A")
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    set_money(db, 4, "A")
    assert not MoveService(db).progress(caps={}, expected_move=1).applied_decisions


@pytest.mark.parametrize("condition", [{"any": [PAYMENT, compare(resource(), ">", {"number": 100})]},
                                       {"not": {"not": PAYMENT}}])
def test_ambiguous_or_not_stay_intact_at_next_move(tmp_path, condition):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    select(db, [condition])
    assert not MoveService(db).progress(caps={}, expected_move=1).applied_decisions
    assert not db.snapshot()["resolutions"]


@pytest.mark.parametrize("required", [5, 10])
def test_multiple_approvals_check_intermediate_and_final_held_contributions(tmp_path, required):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    select(db, [requirement("tokens", required, {"fixed": "B"})], approval_stages=[
        approval("first"), approval("second")])
    record = request(db)
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record, option="accept", actor=21)
    set_balance(db, "B", "tokens", required)
    advanced = respond(service, record, option="accept", actor=21)
    assert advanced.status == "advanced"
    record = advanced.resolution
    assert balance(db.snapshot(), "B", "tokens") == required
    assert balance(db.snapshot(), "A", "money") == 10
    set_balance(db, "B", "tokens", 5)
    assert_blocked(db, service, record, option="accept", actor=21)
    assert respond(service, record, option="decline", actor=21).status == "resolved"
    assert balance(db.snapshot(), "B", "tokens") == 5
    assert balance(db.snapshot(), "A", "money") == 10


@pytest.mark.parametrize("bundle", [
    [addition("tokens", -2, {"fixed": "B"}), addition("tokens", -3, {"fixed": "B"})],
    [addition("tokens", -5, {"fixed": "B"}), addition("happiness", -100, {"fixed": "B"})],
])
def test_multiple_deductions_and_ordinary_penalties_in_combined_bundle(tmp_path, bundle):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    select(db, approval_stages=[approval(effects=[addition("money", 3), *bundle])])
    record = request(db)
    service = ResolutionService(db, config=config)
    set_balance(db, "B", "tokens", 4)
    assert_blocked(db, service, record, option="accept", actor=21)
    set_balance(db, "B", "tokens", 5)
    assert respond(service, record, option="accept", actor=21).status == "resolved"
    assert balance(db.snapshot(), "B", "tokens") == 0
    assert balance(db.snapshot(), "B", "happiness") == 0
    assert balance(db.snapshot(), "A", "money") == 13


def test_engine_cannot_partially_pay_after_earlier_assignment(tmp_path):
    db, config = world(tmp_path)
    # A same-pool assignment is deliberately NOT classified as a contribution.
    # Its explicit strict flag still rejects the entire effect bundle.
    select(db, approval_stages=[approval(effects=[addition("money", 3),
        {"type": "set_resource", "target": {"fixed": "B"}, "resource": "tokens", "value": 0},
        addition("tokens", -5, {"fixed": "B"}, clamp_at_zero=False)])])
    record = request(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError, match="negative resource"):
        respond(ResolutionService(db, config=config), record, option="accept", actor=21)
    assert db.snapshot() == before and db.path.read_bytes() == disk


def test_save_failure_stale_authority_and_competing_responses(tmp_path):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    select(db)
    record = request(db)
    set_balance(db, "B", "tokens", 5)
    service = ResolutionService(db, config=config)
    before, disk, save = db.snapshot(), db.path.read_bytes(), db._store.save
    assert respond(service, record, option="accept", actor=11).status == "unauthorized"
    assert respond(service, record, option="accept", actor=21, expected_revision=9).status == "stale_revision"
    assert respond(service, record, option="accept", actor=21, expected_stage_revision=9).status == "stale_stage"
    assert db.snapshot() == before
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError, match="disk failure"):
        respond(service, record, option="accept", actor=21)
    db._store.save = save
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: respond(service, record, option="accept", actor=21), range(2)))
    assert sorted(r.status for r in results) == ["already_resolved", "resolved"]
    assert balance(db.snapshot(), "B", "tokens") == 0
    assert balance(db.snapshot(), "A", "money") == 13
    assert len(uses(db.snapshot(), country="A")) == 1


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_private_retry_feedback_and_no_notifications(tmp_path, language):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    db.set_player_language(21, language)
    select(db)
    record = request(db)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"db": db, "config": config,
        "i18n": I18nManager(config), "resource_emojis": {}, "resource_caps": {}}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    details = []
    for amount in (0, 4):
        set_balance(db, "B", "tokens", amount)
        detail = await route(context, 21, f"r:v:{record['id']}")
        details.append(detail.edit_message_text.await_args.args[0])
        callback = next(b.callback_data for b in buttons(detail) if ":accept:" in b.callback_data)
        before, disk = db.snapshot(), db.path.read_bytes()
        blocked = await route(context, 21, callback)
        expected = I18nManager(config).get_translator(language)("resolution", "prerequisites_unavailable")
        assert blocked.answer.await_args.args[0] == expected
        assert len(expected) <= 200
        assert db.snapshot() == before and db.path.read_bytes() == disk
        blocked.edit_message_text.assert_not_awaited()
        context.bot.send_message.assert_not_awaited()
    assert details[0] == details[1]


def test_previous_contribution_is_rechecked_at_final_other_country_approval(tmp_path):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    select(db, approval_stages=[approval("first"), approval("final", effects=[], country="A")])
    record = request(db)
    service = ResolutionService(db, config=config)
    set_balance(db, "B", "tokens", 5)
    record = respond(service, record, option="accept", actor=21).resolution
    set_balance(db, "B", "tokens", 4)
    assert_blocked(db, service, record, option="accept", actor=11)
    set_balance(db, "B", "tokens", 5)
    assert respond(service, record, option="accept", actor=11).status == "resolved"
    assert balance(db.snapshot(), "B", "tokens") == 0
    assert balance(db.snapshot(), "A", "money") == 13


def test_multiple_same_pool_stage_payments_are_full_and_atomic(tmp_path):
    db, config = world(tmp_path)
    select(db, approval_stages=[approval("first"), approval("second")])
    record = request(db)
    service = ResolutionService(db, config=config)
    record = respond(service, record, option="accept", actor=21).resolution
    set_balance(db, "B", "tokens", 5)
    assert_blocked(db, service, record, option="accept", actor=21)
    set_balance(db, "B", "tokens", 10)
    assert respond(service, record, option="accept", actor=21).status == "resolved"
    assert balance(db.snapshot(), "B", "tokens") == 0
    assert balance(db.snapshot(), "A", "money") == 16
    costs = [f["payload"] for f in db.snapshot()["event_facts"].values()
             if f["cause_id"] == record["id"] and f["country"] == "B"]
    assert len(costs) == 2 and all(p["requested_delta"] == p["applied_delta"] == -5 for p in costs)


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_unrelated_foreign_prerequisite_still_revalidates_terminal_paths(tmp_path, option):
    db, config = world(tmp_path)
    select(db, [PAYMENT, "B.money >= 5"], approval_stages=[approval(decline=[addition("money", -2)])])
    record = request(db)
    set_money(db, 0)
    set_balance(db, "B", "tokens", 0)
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record, option=option, actor=21)
    set_money(db, 5)
    if option == "accept":
        assert_blocked(db, service, record, option=option, actor=21)
        set_balance(db, "B", "tokens", 5)
    assert respond(service, record, option=option, actor=21).status == "resolved"


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_bound_proposal_accepted_identity_and_reload(tmp_path, option):
    db, config = world(tmp_path)
    select(db, target_slots=[{"kind": "country", "bindings": ["recipient"], "min": 1,
                             "max": 1, "allow_self": False}],
        approval_stages=[approval(effects=[addition("money", 3),
                                          addition("tokens", -5, {"binding": "recipient"})],
                                  decline=[addition("money", -2)])])
    record = request(db)
    service = ResolutionService(db, config=config)
    record = service.edit_proposal(resolution_id=record["id"], expected_revision=record["revision"],
        actor_user_id=11, slot_binding="recipient", target_country="B").resolution
    record = respond(service, record, option="confirm", actor=11).resolution
    assert record["responses"][0]["target_bindings"] == record["target_bindings"]
    set_balance(db, "B", "tokens", 1)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    if option == "accept":
        assert_blocked(db, service, record, option=option, actor=21)
        set_balance(db, "B", "tokens", 5)
    result = respond(service, record, option=option, actor=21)
    assert result.status == "resolved"
    assert result.resolution["target_bindings"] == record["target_bindings"]
    assert balance(db.snapshot(), "B", "tokens") == (0 if option == "accept" else 1)


def test_military_payment_uses_regular_and_cap_exempt_balance(tmp_path):
    db, config = world(tmp_path)
    select(db, [requirement("divisions", 5, {"fixed": "B"})],
           approval_stages=[approval(effects=[addition("money", 3),
                                             addition("divisions", -5, {"fixed": "B"})])])
    record = request(db)
    service = ResolutionService(db, config=config)
    set_balance(db, "B", "divisions", 4)
    assert_blocked(db, service, record, option="accept", actor=21)
    set_balance(db, "B", "divisions", 5)
    assert respond(service, record, option="accept", actor=21).status == "resolved"
    country = db.snapshot()["countries"]["B"]
    assert country["resources"]["divisions"] == country["cap_exempt"]["divisions"] == 0


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_trigger_occurrence_foreign_gate_is_not_a_decision_contribution(tmp_path, option):
    from bot.application import TriggerService

    db, config = world(tmp_path)
    TriggerService(db).save(actor_user_id=90, candidate={"name": "Trigger", "enabled": True,
        "source": {"kind": "opening_move", "country": "A", "move": 2}, "conditions": [PAYMENT],
        "action": {"kind": "resolution", "title": "Triggered", "description": "Choose",
            "stages": [{"id": "pay", "kind": "country_approval", "scope": {"kind": "country", "country": "B"},
                "options": [{"id": "accept", "label": "Accept", "result": "success",
                             "effects": approval()["accept_effects"]},
                            {"id": "decline", "label": "Decline", "result": "failure",
                             "effects": [addition("money", -2)]}]}]}})
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    assert record["source"]["kind"] == "trigger"
    set_balance(db, "B", "tokens", 0)
    assert_blocked(db, ResolutionService(db, config=config), record, option=option, actor=21)


@pytest.mark.parametrize("foreign_fail,local_fail,unaffordable", [
    (False, False, False), (False, False, True), (False, True, False), (False, True, True),
    (True, False, False), (True, False, True), (True, True, False), (True, True, True)])
def test_move_projection_is_computed_once_and_keeps_failure_reporting(tmp_path, monkeypatch,
                                                                     foreign_fail, local_fail, unaffordable):
    import bot.domain.moves as moves

    db, config = world(tmp_path)
    conditions = (["B.money >= 5"] if foreign_fail else []) + (["money >= 100"] if local_fail else [])
    if foreign_fail:
        set_money(db, 0)
    db.upsert_control_decision("A", {"number": 1, "name": "Projection", "conditions": []})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    db.upsert_control_decision("A", {"number": 1, "name": "Projection", "conditions": conditions})
    projection = Mock(return_value=moves.ProjectionFailure.PAYMENT if unaffordable else None)
    monkeypatch.setattr(moves, "projection_failure", projection)
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert projection.call_count == (0 if local_fail or foreign_fail else 1)
    assert bool(result.failed_decisions) == (foreign_fail or (not local_fail and unaffordable))
    assert bool(result.applied_decisions) == (not foreign_fail and not local_fail and not unaffordable)


@pytest.mark.parametrize("conditions,foreign_fail", [
    (["money >= 100"], False), (["B.money >= 5"], True),
    (["money >= 100", "B.money >= 5"], True)])
def test_ineligible_decision_never_runs_a_failing_affordability_projection(tmp_path, monkeypatch,
                                                                        conditions, foreign_fail):
    import bot.domain.moves as moves

    db, config = world(tmp_path)
    set_money(db, 0)
    db.upsert_control_decision("A", {"number": 1, "name": "Ineligible"})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    definition = db.upsert_control_decision("A", {"number": 1, "name": "Ineligible",
        "conditions": conditions, "effects": [addition("missing_pool", -1)]})
    # This valid operation shape references a missing resource: projecting it
    # would raise, but a failed prerequisite must keep execution away from it.
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError, match="unknown resource: A.missing_pool"):
        moves.projection_failure(before, "A", definition)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    projection = Mock(wraps=moves.projection_failure)
    monkeypatch.setattr(moves, "projection_failure", projection)
    result = MoveService(db).progress(caps={}, expected_move=1)
    projection.assert_not_called()
    assert not result.applied_decisions and not uses(db.snapshot(), country="A")
    assert result.failed_decisions == ({"A": {"number": 1, "name": "Ineligible"}} if foreign_fail else {})
    assert balance(db.snapshot(), "A", "money") == 10
    assert db.snapshot()["global_variables"]["move_number"] == 2
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_real_greece_12_unfunded_britain_gets_approval_opportunity(tmp_path, option):
    from campaign_fixture import COUNTRY, NAMES, payload
    from bot.config import BotConfig
    from bot.database import initialise_from_config

    db = Database(path=tmp_path / "1910.json", remote_mirror=None)
    config = BotConfig(bot_token="offline", **payload())
    assert initialise_from_config(config, db) == "applied"
    for actor, country in enumerate(NAMES, 1):
        db.register_player(actor)
        db.add_player_country(actor, country)
    db.commit(lambda state: state["countries"][COUNTRY["britain"]]["resources"].update(money=0))
    assert DecisionWarService(db).select_decision(country=COUNTRY["greece"], number=12).status == "saved"
    moved = MoveService(db).progress(caps={}, expected_move=1)
    assert COUNTRY["greece"] in moved.applied_decisions
    record = db.snapshot()["resolutions"][moved.created_resolution_ids[0]]
    assert balance(db.snapshot(), COUNTRY["britain"], "money") < 150
    service = ResolutionService(db, config=config)
    if option == "accept":
        assert_blocked(db, service, record, option="accept", actor=6)
        db.commit(lambda state: state["countries"][COUNTRY["britain"]]["resources"].update(money=150))
    before = db.snapshot()
    assert respond(service, record, option=option, actor=6).status == "resolved"
    state = db.snapshot()
    assert state["resolutions"][record["id"]]["source"] == record["source"]
    if option == "accept":
        assert balance(state, COUNTRY["britain"], "money") == 0
        assert balance(state, COUNTRY["greece"], "steel") == balance(before, COUNTRY["greece"], "steel") + 25
    else:
        assert state["countries"] == before["countries"]


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("option", ["accept", "decline"])
def test_separating_all_keeps_original_r2_local_revalidation_scope(tmp_path, nested, option):
    db, config = world(tmp_path)
    local = requirement("money", 5)
    select(db, [{"all": [local, PAYMENT]}] if nested else [local, PAYMENT],
           approval_stages=[approval(decline=[addition("money", 2)])])
    record = request(db)
    set_money(db, 4, "A")
    service = ResolutionService(db, config=config)
    if nested:
        assert_blocked(db, service, record, option=option, actor=21)
        set_money(db, 5, "A")
    assert respond(service, record, option=option, actor=21).status == "resolved"


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_accepted_resource_bindings_resolve_contribution_identity(tmp_path, option):
    db, config = world(tmp_path)
    service = ResolutionService(db, config=config)
    target, pool = {"binding": "contributor"}, {"binding": "pool"}
    record = service.create(source_kind="control_decision", source_id="bound", source_country="A",
        source_use_id="bound-use", source_move=1, available_move=1,
        source_definition={"conditions": [requirement(pool, 5, target)]}, title="Bound", description="Accepted",
        target_bindings={"countries": {"contributor": "B"}, "resources": {"pool": "tokens"}},
        stages=[{"id": "pay", "kind": "country_approval", "scope": {"kind": "country", "country": "B"},
            "options": [{"id": "accept", "label": "Accept", "result": "success",
                         "effects": [addition("money", 3), addition(pool, -5, target)]},
                        {"id": "decline", "label": "Decline", "result": "failure",
                         "effects": [addition("money", 2)]}]}]).resolution
    set_balance(db, "B", "tokens", 1)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    if option == "accept":
        assert_blocked(db, service, record, option=option, actor=21)
        set_balance(db, "B", "tokens", 5)
    result = respond(service, record, option=option, actor=21)
    assert result.status == "resolved"
    assert result.resolution["source"] == record["source"]
    assert result.resolution["target_bindings"] == record["target_bindings"]
    assert balance(db.snapshot(), "B", "tokens") == (0 if option == "accept" else 1)


def test_unresolved_mixed_prerequisite_aborts_retry_without_changes(tmp_path):
    db, config = world(tmp_path)
    service = ResolutionService(db, config=config)
    record = service.create(source_kind="control_decision", source_id="accepted", source_country="A",
        source_use_id="accepted-use", source_move=1, available_move=1,
        source_definition={"conditions": [{"all": [PAYMENT, requirement("money", 5, {"fixed": "Missing"})]}]},
        title="Accepted", description="Accepted",
        stages=[{"id": "pay", "kind": "country_approval", "scope": {"kind": "country", "country": "B"},
            "options": [{"id": "accept", "label": "Accept", "result": "success", "effects": approval()["accept_effects"]},
                        {"id": "decline", "label": "Decline", "result": "failure", "effects": [addition("money", 2)]}]}]).resolution
    assert_blocked(db, service, record, option="accept", actor=21)
    assert_blocked(db, service, record, option="decline", actor=21)


def test_no_effect_decline_retains_r2_escape_from_unresolved_source(tmp_path):
    db, config = world(tmp_path)
    service = ResolutionService(db, config=config)
    record = service.create(source_kind="control_decision", source_id="accepted", source_country="A",
        source_use_id="accepted-use", source_move=1, available_move=1,
        source_definition={"conditions": [{"all": [PAYMENT, requirement("money", 5, {"fixed": "Missing"})]}]},
        title="Accepted", description="Accepted",
        stages=[{"id": "pay", "kind": "country_approval", "scope": {"kind": "country", "country": "B"},
            "options": [{"id": "accept", "label": "Accept", "result": "success", "effects": approval()["accept_effects"]},
                        {"id": "decline", "label": "Decline", "result": "failure", "effects": []}]}]).resolution
    before = db.snapshot()
    assert respond(service, record, option="decline", actor=21).status == "resolved"
    assert db.snapshot()["countries"] == before["countries"]
    assert db.snapshot()["event_facts"] == before["event_facts"]


@pytest.mark.parametrize("option", ["accept", "decline"])
def test_unselected_optional_target_effect_is_not_in_accepted_contribution_bundle(tmp_path, option):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", 0)
    select(db, target_slots=[{"kind": "countries", "bindings": ["first", "optional"], "min": 1,
                             "max": 2, "allow_self": False}],
        approval_stages=[approval(effects=[*approval()["accept_effects"],
            addition("tokens", 1, {"binding": "optional"})], decline=[addition("money", 2)])])
    record = request(db)
    service = ResolutionService(db, config=config)
    record = service.edit_proposal(resolution_id=record["id"], expected_revision=record["revision"],
        actor_user_id=11, slot_binding="first", target_country="B").resolution
    record = respond(service, record, option="confirm", actor=11).resolution
    assert record["target_bindings"]["countries"] == {"first": "B"}
    set_balance(db, "B", "tokens", 0)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    if option == "accept":
        assert_blocked(db, service, record, option=option, actor=21)
        set_balance(db, "B", "tokens", 5)
    result = respond(service, record, option=option, actor=21)
    assert result.status == "resolved"
    assert result.resolution["stages"] == record["stages"]
    assert result.resolution["target_bindings"] == record["target_bindings"]
    assert balance(db.snapshot(), "B", "tokens") == 0
    assert balance(db.snapshot(), "A", "money") == (13 if option == "accept" else 12)
