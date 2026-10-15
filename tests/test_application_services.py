from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import Mock

import pytest

from bot.application import CountryService, DecisionWarService, MoveService, TradeService
from bot.database import Database
from bot.domain.decision_history import count as decision_use_count
from bot.models import Trade
from bot.utils import trade_to_record


def _country(name: str, *, money: int = 0, oil: int = 0, players=None, deals=None):
    return {
        "name": name,
        "resources": {"money": money, "oil": oil, "steel": 0, "factories": 0, "military_factories": 0, "shipyards": 0, "divisions": 0, "ships": 0, "happiness": 0},
        "extra_resources": {}, "disabled_resources": [], "modifiers": {},
        "players": players or [], "deals": deals or [],
    }


def test_country_service_coordinates_building_and_limited_deal_purchases(tmp_path):
    db = Database(path=tmp_path / "database.json")
    deal = {"id": "oil", "resource": "oil", "price_per_unit": 10, "max_per_move": 2}
    db.create_country("A", _country("A", money=100, deals=[deal]))
    service = CountryService(db)

    building = service.purchase_building(
        country="A",
        resource="factories",
        base_prices={"factories": 30},
        global_modifiers={},
        modifier_key="factory_cost_multiplier",
    )
    deal_result = service.purchase_deal(country="A", deal_id="oil", quantity=2, move=1)
    rejected = service.purchase_deal(country="A", deal_id="oil", quantity=1, move=1)

    assert (building.status, deal_result.status, rejected.status) == ("success", "success", "limit")
    resources = db.snapshot()["countries"]["A"]["resources"]
    assert {key: resources[key] for key in ("money", "factories", "oil")} == {"money": 50, "factories": 1, "oil": 2}


@pytest.mark.parametrize(
    ("change", "quantity", "expected"),
    [
        ({"price_per_unit": 0}, 1, "unavailable"),
        ({"price_per_unit": -1}, 1, "unavailable"),
        ({"price_per_unit": "bad"}, 1, "unavailable"),
        ({"price_per_unit": "²"}, 1, "unavailable"),
        ({"price_per_unit": 1.5}, 1, "unavailable"),
        ({"price_per_unit": True}, 1, "unavailable"),
        ({"resource": ""}, 1, "unavailable"),
        ({"resource": "  "}, 1, "unavailable"),
        ({"resource": " oil "}, 1, "unavailable"),
        ({"max_per_move": -1}, 1, "unavailable"),
        ({"max_per_move": "bad"}, 1, "unavailable"),
        ({}, 0, "invalid"),
    ],
)
def test_player_deal_rejects_invalid_live_definition_without_mutation(
    tmp_path, change, quantity, expected
):
    db = Database(path=tmp_path / "database.json")
    deal = {"id": "oil", "resource": "oil", "price_per_unit": 10,
            "max_per_move": 2}
    deal.update(change)
    db.create_country("A", _country("A", money=100, deals=[deal]))
    db.register_player(1, name="Player")
    db.add_player_country(1, "A")
    before = db.snapshot()

    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="oil", quantity=quantity
    )

    assert result.status == expected
    assert db.snapshot() == before


def test_player_deal_checks_live_limit_balance_disabled_resource_and_price(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A", money=50, deals=[
        {"id": "oil", "label": "Current oil", "resource": "oil",
         "price_per_unit": "20", "max_per_move": 1}
    ]))
    db.register_player(1, name="Player")
    db.add_player_country(1, "A")
    service = CountryService(db)
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="oil", quantity=2
    ).status == "limit"
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="oil", quantity=1
    ).status == "success"
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="oil", quantity=1
    ).status == "limit"
    db.update(lambda state: state["countries"]["A"]["deals"][0].update(
        max_per_move=0, price_per_unit=40
    ))
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="oil", quantity=1
    ).status == "insufficient"
    db.update(lambda state: state["countries"]["A"].update(
        disabled_resources=["oil"]
    ))
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="oil", quantity=1
    ).status == "disabled"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 30


def test_player_deal_rejects_ambiguous_id_and_accounts_for_money_resource(tmp_path):
    db = Database(path=tmp_path / "database.json")
    deal = {"id": "cash", "resource": "money", "price_per_unit": 2,
            "max_per_move": 0}
    db.create_country("A", _country("A", money=10, deals=[deal]))
    db.register_player(1, name="Player")
    db.add_player_country(1, "A")
    service = CountryService(db)
    result = service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="cash", quantity=1
    )
    assert result.status == "success"
    assert result.before == {"money": 10}
    assert result.after == {"money": 9}
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 9

    db.update(lambda state: state["countries"]["A"]["deals"].append(dict(deal)))
    before = db.snapshot()
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="cash", quantity=1
    ).status == "unavailable"
    assert db.snapshot() == before


def test_trade_service_has_one_commit_and_returns_audit_and_notification_data(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A", money=50))
    db.create_country("B", _country("B", oil=5))
    trade = Trade("1", "A", "B", {"money": 20}, {"oil": 2}, {"A": {1: True}, "B": {2: True}}, 1.0, 2.0, trade_type="standard")
    db.upsert_trade("1", trade_to_record(trade))
    save = Mock(wraps=db._store.save)
    db._store.save = save

    result = TradeService(db).execute(trade, caps={})

    assert save.call_count == 1
    assert result.status == "success"
    assert result.before["A"]["money"] == 50
    assert result.after["A"]["money"] == 30
    assert db.snapshot()["settings"]["pending_trade_broadcasts"][0]["trade_id"] == "1"


def test_trade_service_owns_creation_signatures_and_expiry(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A"))
    db.create_country("B", _country("B"))
    db.register_player(1, name="One")
    db.register_player(2, name="Two")
    db.assign_player(1, "A")
    db.assign_player(2, "B")
    now = [10.0]
    service = TradeService(db, clock=lambda: now[0])

    trade = service.create(from_country="A", to_country="B", offer_from={"money": 1}, offer_to={}, trade_type="silent", timeout_seconds=30)
    signed = service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    now[0] = 41.0
    expired = service.expire(trade.trade_id)

    assert trade.created_at == 10.0 and trade.expires_at == 40.0
    assert signed.status == "signed" and signed.trade.signatures["A"][1] is True
    assert expired.trade_id == trade.trade_id
    assert trade.trade_id not in db.snapshot()["trades"]


def test_decision_war_service_uses_domain_validation_and_injected_clock(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A", money=10))
    db.create_country("B", _country("B"))
    db.commit(lambda state: state["control_decisions"].update({"A": [{"number": 1, "enabled": True, "max_uses": 1, "conditions": ["money >= 10"], "resource_changes": {"money": -5}}]}))
    service = DecisionWarService(db, clock=lambda: 123.0)

    assert service.select_decision(country="A", number=1).status == "saved"
    war = service.start_war("A", "B", actor_id=7, include_decisions=True)
    ended = service.end_war("A", "B", actor_id=8, reason="test")

    assert war["started_at"] == 123.0
    assert war["start_decisions"]["A"]["number"] == 1
    assert ended["ended_at"] == 123.0


def test_control_decision_named_war_condition_remains_compatible(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A"))
    db.create_country("B", _country("B"))
    service = DecisionWarService(db)
    service.start_war("A", "B")
    db.commit(
        lambda state: state["control_decisions"].update(
            {
                "A": [
                    {
                        "number": 1,
                        "enabled": True,
                        "max_uses": 1,
                        "conditions": ["at war with b"],
                        "resource_changes": {"money": 1},
                    }
                ]
            }
        )
    )

    assert service.select_decision(country="A", number=1).status == "saved"

    result = MoveService(db).progress(caps={}, expected_move=1)

    assert result.applied_decisions["A"]["number"] == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1


def test_decision_selection_defers_foreign_failure_until_move_resolution(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A", money=10))
    db.create_country("B", _country("B", money=5, oil=2))
    db.commit(
        lambda state: state["control_decisions"].update(
            {
                "A": [
                    {
                        "number": 1,
                        "enabled": True,
                        "max_uses": 1,
                        "conditions": ["B.money >= 10"],
                        "resource_changes": {"money": 1},
                        "country_resource_changes": {"B": {"oil": -1}},
                    }
                ]
            }
        )
    )

    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"

    result = MoveService(db).progress(caps={}, expected_move=1)
    snapshot = db.snapshot()
    assert result.failed_decisions["A"]["number"] == 1
    assert snapshot["countries"]["A"]["resources"]["money"] == 10
    assert snapshot["countries"]["B"]["resources"]["oil"] == 2
    assert snapshot["control_decision_choices"] == {}
    assert snapshot["control_decision_history"].get("A") is None


def test_decision_selection_defers_negative_cross_country_projection_to_consumption(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", _country("A", money=10))
    db.create_country("B", _country("B", oil=1))
    db.commit(
        lambda state: state["control_decisions"].update(
            {
                "A": [
                    {
                        "number": 1,
                        "resource_changes": {"money": -5},
                        "country_resource_changes": {"B": {"oil": -2}},
                    }
                ]
            }
        )
    )

    result = DecisionWarService(db).select_decision(country="A", number=1)

    assert result.status == "saved"
    assert db.snapshot()["control_decision_choices"]["A"] == {"number": 1, "move": 1}
    result = MoveService(db).progress(caps={}, expected_move=1)
    snapshot = db.snapshot()
    assert result.failed_decisions["A"]["number"] == 1
    assert not result.applied_decisions
    assert snapshot["countries"]["A"]["resources"]["money"] == 10
    assert snapshot["countries"]["B"]["resources"]["oil"] == 1
    assert snapshot["control_decision_history"]["uses"] == []
    assert db.snapshot()["control_decision_choices"] == {}


def test_move_service_resolves_and_commits_once(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A", money=1))
    db.create_country("B", _country("B", oil=1))

    def select_decision(state):
        state["control_decisions"]["A"] = [
            {
                "number": 1,
                "conditions": ["B.oil == 1"],
                "resource_changes": {"money": 3},
                "country_resource_changes": {"B": {"oil": 2}},
                "global_changes": {"tension": 2},
            }
        ]
        state["control_decision_choices"]["A"] = {"number": 1, "move": 1}

    db.commit(select_decision)
    save = Mock(wraps=db._store.save)
    db._store.save = save

    result = MoveService(db).progress(caps={}, expected_move=1)

    assert save.call_count == 1
    assert result.move_number == 1
    snapshot = db.snapshot()
    assert snapshot["countries"]["A"]["resources"]["money"] == 4
    assert snapshot["countries"]["B"]["resources"]["oil"] == 3
    assert snapshot["global_variables"] == {"move_number": 2, "tension": 2}
    assert decision_use_count(snapshot, "A", 1) == 1
    assert snapshot["control_decision_choices"] == {}


def test_application_layer_has_no_telegram_imports():
    root = Path(__file__).parents[1] / "bot" / "application"
    forbidden = {"telegram", "bot.main"}
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imports = {
            alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
        } | {
            node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
        }
        assert not any(name == blocked or name.startswith(f"{blocked}.") for name in imports for blocked in forbidden)
