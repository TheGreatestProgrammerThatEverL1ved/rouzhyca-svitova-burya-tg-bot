import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.application import DecisionWarService
from bot.domain.decision_history import count as decision_use_count
from bot.domain.state_changes import condition_failures, conditions_pass, country_at_war
from bot.i18n import I18nManager
from bot.models import Trade
from bot.telegram import country as country_workflow
from bot.telegram import trades as trade_workflow
from bot.telegram import admin_moves
from bot.utils import trade_to_record


main = importlib.import_module("bot.main")


def _config(**overrides):
    values = {"bot_token": "token", "admins": [], "sysadmins": [], "enable_i18n": True}
    values.update(overrides)
    return BotConfig(**values)


def _context(config, database, *, user_data=None):
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": database,
                "i18n": I18nManager(config),
                "resource_emojis": {},
            }
        ),
        user_data=user_data or {},
        bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()),
    )


def _country(name, *, money=0, players=None, deals=None, resources=None):
    values = {
        "money": money,
        "steel": 0,
        "oil": 0,
        "factories": 0,
        "military_factories": 0,
        "shipyards": 0,
        "divisions": 0,
        "ships": 0,
        "happiness": 0,
    }
    values.update(resources or {})
    return {
        "name": name,
        "flag": "🏳️",
        "resources": values,
        "extra_resources": {},
        "disabled_resources": [],
        "modifiers": {},
        "players": players or [],
        "deals": deals or [],
    }


@pytest.mark.anyio("asyncio")
async def test_trade_execution_transfers_atomically_then_broadcasts_to_history(
    tmp_path, monkeypatch
):
    database = Database(path=tmp_path / "database.json")
    database.create_country("A", _country("A", money=100))
    database.create_country("B", _country("B", money=20, resources={"oil": 10}))
    database.register_player(1, name="A Player")
    database.register_player(2, name="B Player")
    database.assign_player(1, "A")
    database.assign_player(2, "B")
    trade = Trade(
        trade_id="7",
        from_country="A",
        to_country="B",
        offer_from={"money": 30},
        offer_to={"oil": 4},
        signatures={"A": {1: True}, "B": {2: True}},
        created_at=1.0,
        expires_at=2.0,
        trade_type="standard",
    )
    database.upsert_trade(trade.trade_id, trade_to_record(trade))
    config = _config()
    context = _context(config, database)
    monkeypatch.setattr(trade_workflow, "notify_trade_state", AsyncMock())
    save = Mock(wraps=database._store.save)
    monkeypatch.setattr(database._store, "save", save)

    await trade_workflow.execute_trade(context, config, database, trade)

    assert save.call_count == 1
    snapshot = database.snapshot()
    assert snapshot["countries"]["A"]["resources"]["money"] == 70
    assert snapshot["countries"]["A"]["resources"]["oil"] == 4
    assert snapshot["countries"]["B"]["resources"]["money"] == 50
    assert snapshot["countries"]["B"]["resources"]["oil"] == 6
    assert "7" not in snapshot["trades"]
    assert snapshot["settings"]["pending_trade_broadcasts"][0]["trade_id"] == "7"
    assert snapshot["completed_trades"]["7"]["offer_from"] == {"money": 30}
    assert snapshot["completed_trades"]["7"]["provenance"] == "committed"

    database = Database(path=database.path, remote_mirror=None)
    context = _context(config, database)
    await trade_workflow.broadcast_standard_trades(context, database, snapshot)
    archived = database.snapshot()
    assert archived["settings"]["pending_trade_broadcasts"] == []
    assert archived["trade_history"][0]["trade_id"] == "7"
    assert archived["trade_history"][0]["broadcasted_at"] is not None
    await trade_workflow.broadcast_standard_trades(context, database, snapshot)
    assert len(database.snapshot()["trade_history"]) == 1
    assert database.snapshot()["completed_trades"] == snapshot["completed_trades"]


@pytest.mark.anyio("asyncio")
async def test_trade_execution_transfers_configured_custom_resource(tmp_path, monkeypatch):
    database = Database(path=tmp_path / "database.json")
    origin = _country("A")
    origin["extra_resources"]["uranium"] = 7
    database.create_country("A", origin)
    database.create_country("B", _country("B"))
    database.set_resource_cap("uranium", {"max": 3})
    trade = Trade("8", "A", "B", {"uranium": 4}, {}, {"A": {1: True}, "B": {2: True}}, 1.0, 2.0)
    database.upsert_trade(trade.trade_id, trade_to_record(trade))
    config = _config(tradable_resources=["uranium"])
    context = _context(config, database)
    monkeypatch.setattr(trade_workflow, "notify_trade_state", AsyncMock())

    await trade_workflow.execute_trade(context, config, database, trade)

    countries = database.snapshot()["countries"]
    assert countries["A"]["extra_resources"]["uranium"] == 3
    assert countries["B"]["extra_resources"]["uranium"] == 3
    assert "uranium" not in countries["A"]["resources"]
    assert "uranium" not in countries["B"]["resources"]


@pytest.mark.anyio("asyncio")
async def test_trade_notification_failure_does_not_revert_committed_state(tmp_path, monkeypatch):
    database = Database(path=tmp_path / "database.json")
    database.create_country("A", _country("A", money=20))
    database.create_country("B", _country("B"))
    trade = Trade("9", "A", "B", {"money": 5}, {}, {"A": {1: True}, "B": {2: True}}, 1.0, 2.0)
    database.upsert_trade(trade.trade_id, trade_to_record(trade))
    context = _context(_config(), database)
    monkeypatch.setattr(
        trade_workflow,
        "notify_trade_state",
        AsyncMock(side_effect=RuntimeError("Telegram unavailable")),
    )

    with pytest.raises(RuntimeError, match="Telegram unavailable"):
        await trade_workflow.execute_trade(context, _config(), database, trade)

    snapshot = database.snapshot()
    assert snapshot["countries"]["A"]["resources"]["money"] == 15
    assert snapshot["countries"]["B"]["resources"]["money"] == 5
    assert "9" not in snapshot["trades"]


@pytest.mark.anyio("asyncio")
async def test_building_and_deal_purchases_update_balances_and_move_limit(
    tmp_path, monkeypatch
):
    database = Database(path=tmp_path / "database.json")
    deal = {"id": "steel-sale", "label": "Steel sale", "resource": "steel", "price_per_unit": 100, "max_per_move": 3}
    database.create_country("A", _country("A", money=1000, deals=[deal]))
    database.register_player(1, name="Player")
    database.assign_player(1, "A")
    config = _config()
    context = _context(config, database)
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=1, full_name="Player", username=None),
        answer=AsyncMock(),
        message=SimpleNamespace(reply_text=AsyncMock()),
        edit_message_text=AsyncMock(),
    )
    monkeypatch.setattr(country_workflow, "show_country_view", AsyncMock())

    await country_workflow._handle_country_purchase(
        query, "factories", context, config, database,
        country_name="A",
    )
    await country_workflow._process_country_deal_purchase(
        context,
        database,
        deal_id="steel-sale",
        country_name="A",
        quantity=2,
        query=query,
        config=config,
    )

    snapshot = database.snapshot()
    assert snapshot["countries"]["A"]["resources"]["money"] == 600
    assert snapshot["countries"]["A"]["resources"]["factories"] == 1
    assert snapshot["countries"]["A"]["resources"]["steel"] == 2
    assert snapshot["deal_purchases"]["A"]["1"]["steel-sale"] == 2

    await country_workflow._process_country_deal_purchase(
        context,
        database,
        deal_id="steel-sale",
        country_name="A",
        quantity=2,
        query=query,
        config=config,
    )
    assert database.snapshot()["countries"]["A"]["resources"]["money"] == 600
    assert query.answer.await_args.kwargs["show_alert"] is True


@pytest.mark.anyio("asyncio")
async def test_move_ignores_legacy_campaign_fields_and_keeps_core_order(
    tmp_path, monkeypatch
):
    database = Database(path=tmp_path / "database.json")
    database.create_country(
        "A", _country("A", resources={"factories": 1, "happiness": 100})
    )
    database.register_player(123, name="Гравець")
    database.set_player_language(123, "uk")

    def seed(data):
        data["resource_caps"] = {"money": {"min": None, "max": 70, "per_resource": {}}}
        data["control_decisions"] = {
            "A": [{
                "number": 1,
                "name": "Stimulus",
                "enabled": True,
                "max_uses": 1,
                "resource_changes": {"money": 10},
                "global_changes": {"tension": 2},
                "country_resource_changes": {},
                "conditions": ["money >= 0"],
            }]
        }
        data["control_decision_choices"] = {"A": {"number": 1, "move": 1}}
        data["rules"] = {
            "double_money_on_full_happiness": {"enabled": True},
            "broadcast_standard_trades": {"enabled": False},
        }
        data["passive_effects"] = [{
            "id": "grant",
            "enabled": True,
            "scope": "country",
            "interval": 1,
            "start_move": 1,
            "end_move": None,
            "countries": ["A"],
            "resource_changes": {"money": 5},
            "global_changes": {},
            "per_resource": {"happiness": 0.1},
            "per_building": {"factories": 2.0},
        }, {
            "id": "tension",
            "enabled": True,
            "scope": "global",
            "interval": 1,
            "start_move": 1,
            "end_move": None,
            "countries": [],
            "resource_changes": {},
            "global_changes": {"tension": 3},
            "per_building": {},
        }]

    database.update(seed)
    config = _config(default_language="uk")
    context = _context(config, database)
    broadcasts = {}

    async def capture_broadcast(_context, _database, sender, *, label):
        broadcasts[label] = sender

    monkeypatch.setattr(admin_moves, "_broadcast_to_all_players", capture_broadcast)
    broadcast_trades = AsyncMock()
    monkeypatch.setattr(trade_workflow, "broadcast_standard_trades", broadcast_trades)
    save = Mock(wraps=database._store.save)
    monkeypatch.setattr(database._store, "save", save)

    await admin_moves.perform_next_move(context, config, database, expected_move=1)

    assert save.call_count == 1
    snapshot = database.snapshot()
    # Core full-happiness income is 100 + immediate 10, capped at 70;
    # the preserved legacy rule/passive records still execute no effects.
    assert snapshot["countries"]["A"]["resources"]["money"] == 70
    assert snapshot["global_variables"]["tension"] == 2
    assert snapshot["global_variables"]["move_number"] == 2
    assert snapshot["control_decision_choices"] == {}
    assert decision_use_count(snapshot, "A", 1) == 1
    assert snapshot["rules"]["broadcast_standard_trades"]["enabled"] is False
    assert snapshot["passive_effects"][0]["per_building"] == {"factories": 2.0}
    await broadcasts["move decisions"](123)
    assert "#1 Stimulus" in context.bot.send_message.await_args.kwargs["text"]
    broadcast_trades.assert_awaited_once()


@pytest.mark.anyio("asyncio")
async def test_typed_only_decision_broadcast_and_audit_keep_exact_zero(tmp_path, monkeypatch):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    database.create_country("A", _country("A", money=10))
    effects = [{"type": "set_resource", "target": "acting", "resource": "money", "value": 0}]
    database.upsert_control_decision("A", {"number": 1, "name": "Reset", "effects": effects})
    assert DecisionWarService(database).select_decision(country="A", number=1).status == "saved"
    config = _config(default_language="en")
    context = _context(config, database)
    broadcasts = {}

    async def capture_broadcast(_context, _database, sender, *, label):
        broadcasts[label] = sender

    monkeypatch.setattr(admin_moves, "_broadcast_to_all_players", capture_broadcast)
    monkeypatch.setattr(trade_workflow, "broadcast_standard_trades", AsyncMock())
    audit = Mock()
    monkeypatch.setattr(admin_moves, "game_logger", audit)

    await admin_moves.perform_next_move(context, config, database, expected_move=1)
    await broadcasts["move decisions"](123)

    assert database.snapshot()["countries"]["A"]["resources"]["money"] == 0
    message = context.bot.send_message.await_args.kwargs["text"]
    assert "Money set to 0" in message
    assert "#1 Reset: None" not in message
    assert "{'type'" not in message
    applied = audit.info.call_args.kwargs["extra"]["event"]["metadata"]["applied_decision"]
    assert applied["effects"] == effects
    assert applied["resource_changes"] == {}


@pytest.mark.anyio("asyncio")
async def test_mixed_decision_broadcast_includes_legacy_foreign_and_global_effects(
    tmp_path, monkeypatch
):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    database.create_country("A", _country("A", money=10))
    database.create_country("B", _country("B", money=9))
    database.update(lambda state: state["global_variables"].update(tension=1))
    effects = [
        {"type": "add_resource", "target": "acting", "resource": "money", "value": 5},
        {"type": "set_resource", "target": {"fixed": "B"}, "resource": "money", "value": 0},
        {"type": "add_global", "name": "tension", "value": 3},
    ]
    database.upsert_control_decision("A", {
        "number": 1, "name": "Combined", "resource_changes": {"steel": 2},
        "effects": effects,
    })
    assert DecisionWarService(database).select_decision(country="A", number=1).status == "saved"
    config = _config(default_language="en")
    context = _context(config, database)
    broadcasts = {}

    async def capture_broadcast(_context, _database, sender, *, label):
        broadcasts[label] = sender

    monkeypatch.setattr(admin_moves, "_broadcast_to_all_players", capture_broadcast)
    monkeypatch.setattr(trade_workflow, "broadcast_standard_trades", AsyncMock())
    audit = Mock()
    monkeypatch.setattr(admin_moves, "game_logger", audit)

    await admin_moves.perform_next_move(context, config, database, expected_move=1)
    await broadcasts["move decisions"](123)

    snapshot = database.snapshot()
    assert snapshot["countries"]["A"]["resources"]["steel"] == 2
    assert snapshot["countries"]["A"]["resources"]["money"] == 15
    assert snapshot["countries"]["B"]["resources"]["money"] == 0
    assert snapshot["global_variables"]["tension"] == 4
    message = context.bot.send_message.await_args.kwargs["text"]
    assert "Steel +2" in message
    assert "Money +5" in message
    assert "Money set to 0" in message
    assert "Tension +3" in message
    assert "{'type'" not in message
    applied = next(call.kwargs["extra"]["event"]["metadata"]["applied_decision"]
                   for call in audit.info.call_args_list
                   if "applied_decision" in call.kwargs["extra"]["event"]["metadata"])
    assert applied["resource_changes"] == {"steel": 2}
    assert applied["effects"] == effects


def test_decision_conditions_wars_and_role_sources_are_characterized(tmp_path):
    database = Database(path=tmp_path / "database.json")
    database.create_country("A", _country("A", money=10))
    database.create_country("B", _country("B", money=20))
    database.start_war("B", "A", started_by=9, start_decisions={"A": {"number": 1, "move": 1}})
    snapshot = database.snapshot()

    decision = {"conditions": ["at war with B", "money >= 10", "B.money > A.money", "global.tension == 0"]}
    assert conditions_pass(decision, snapshot, "A") is True
    assert condition_failures(
        {"conditions": ["B.money < A.money"]}, snapshot, "A"
    ) == (False, True)

    ended = database.end_war("A", "B", ended_by=10, reason="test")
    assert ended["countries"] == ["A", "B"]
    assert ended["ended_at"] is not None
    assert country_at_war(database.snapshot(), "A") is False

    config = _config(admins=[1], sysadmins=[2])
    database.add_admin(3)
    database.add_sysadmin(4)
    assert main.is_admin(1, config, database)
    assert main.is_admin(3, config, database)
    assert main.is_admin(2, config, database)
    assert not main.is_admin(5, config, database)
    assert main.is_sysadmin(2, config, database)
    assert main.is_sysadmin(4, config, database)


@pytest.mark.parametrize(
    ("environment", "method"),
    [
        ({"PC_MODE": "true", "USE_WEBHOOK": "true", "WEBHOOK_URL": "https://bot.example"}, "run_polling"),
        ({"USE_WEBHOOK": "true", "WEBHOOK_URL": "https://bot.example", "PORT": "9000"}, "run_webhook"),
    ],
)
def test_startup_selects_polling_or_webhook_without_contacting_telegram(
    monkeypatch, environment, method
):
    config = _config()
    application = SimpleNamespace(run_polling=Mock(), run_webhook=Mock())
    monkeypatch.setattr(main, "load_config", lambda path=None: config)
    monkeypatch.setattr(main, "build_application", lambda value: (None, application))
    for name in ("PC_MODE", "USE_WEBHOOK", "WEBHOOK_URL", "PORT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    main.main()

    getattr(application, method).assert_called_once()
    other = "run_webhook" if method == "run_polling" else "run_polling"
    getattr(application, other).assert_not_called()
    if method == "run_webhook":
        kwargs = application.run_webhook.call_args.kwargs
        assert kwargs["port"] == 9000
        assert kwargs["url_path"] == "token"
        assert kwargs["webhook_url"] == "https://bot.example/token"
