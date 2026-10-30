import ast
import importlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler

from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.telegram import country, decisions, trades


main = importlib.import_module("bot.main")


def _config():
    return BotConfig(bot_token="123:test", admins=[], sysadmins=[], enable_i18n=True)


def _context(config, db, *, user_data=None):
    async def send_message(*, chat_id, **_kwargs):
        return SimpleNamespace(chat=SimpleNamespace(id=chat_id), message_id=chat_id + 100)

    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": db,
                "i18n": I18nManager(config),
                "resource_emojis": {},
                "resource_caps": {},
            }
        ),
        user_data=user_data or {},
        bot=SimpleNamespace(
            send_message=AsyncMock(side_effect=send_message),
            edit_message_text=AsyncMock(),
        ),
        job_queue=SimpleNamespace(run_once=Mock()),
    )


def test_composed_handlers_commands_and_sequential_updates_are_unchanged(
    tmp_path, monkeypatch
):
    database = Database(path=tmp_path / "database.json")
    monkeypatch.setattr(main, "Database", lambda **_kwargs: database)

    _, application = main.build_application(_config())

    assert isinstance(application.bot_data["runtime_config"], RuntimeConfig)
    assert application.concurrent_updates == 1
    assert application.post_shutdown is main.post_shutdown
    assert not {
        "resource_caps",
        "tradable_resources",
        "registration_password",
        "resource_emojis",
        "locale_overrides",
    }.intersection(application.bot_data)

    handlers = application.handlers[0]
    assert [type(handler) for handler in handlers] == [
        CommandHandler,
        CommandHandler,
        CommandHandler,
        CallbackQueryHandler,
        MessageHandler,
        MessageHandler,
    ]
    assert [sorted(handler.commands) for handler in handlers[:3]] == [
        ["start"],
        ["language"],
        ["password"],
    ]
    assert [handler.callback for handler in handlers[3:]] == [
        main.handle_callback,
        main.handle_document_message,
        main.handle_text_message,
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("callback_data", "target", "expected"),
    [
        ("menu:trades", "menu", "trades"),
        ("country:buy:factories", "country", ["buy", "factories"]),
        ("language:set:uk", "language", ["language", "set", "uk"]),
        ("trade:start", "trade", ["start"]),
        ("sysadmin:panel", "sysadmin", "panel"),
        ("admin:panel", "admin", "panel"),
    ],
)
async def test_callback_prefixes_keep_routing_precedence(
    tmp_path, monkeypatch, callback_data, target, expected
):
    config = _config()
    db = Database(path=tmp_path / "database.json")
    context = _context(config, db)
    query = SimpleNamespace(
        data=callback_data,
        from_user=SimpleNamespace(id=1),
        answer=AsyncMock(),
    )
    update = SimpleNamespace(callback_query=query)
    menu = AsyncMock()
    country_handler = AsyncMock()
    language_handler = AsyncMock()
    trade_handler = AsyncMock()
    sysadmin_handler = AsyncMock()
    admin_handler = AsyncMock()
    monkeypatch.setattr(main, "handle_menu_actions", menu)
    monkeypatch.setattr(country, "handle_country_actions", country_handler)
    monkeypatch.setattr(main.registration_workflow, "handle_language_callback", language_handler)
    monkeypatch.setattr(trades, "handle_trade_actions", trade_handler)
    monkeypatch.setattr(main, "handle_sysadmin_actions", sysadmin_handler)
    monkeypatch.setattr(main, "handle_admin_actions", admin_handler)

    await main.handle_callback(update, context)

    targets = {
        "menu": menu,
        "country": country_handler,
        "language": language_handler,
        "trade": trade_handler,
        "sysadmin": sysadmin_handler,
        "admin": admin_handler,
    }
    assert targets[target].await_count == 1
    assert targets[target].await_args.args[1] == expected
    assert sum(mock.await_count for mock in targets.values()) == 1
    query.answer.assert_awaited_once_with()


@pytest.mark.anyio
async def test_player_decision_selection_and_clearing_through_adapter(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_country(
        "Alpha",
        {
            "name": "Alpha",
            "flag": "🏳️",
                "players": [],
            "resources": {"money": 10},
            "extra_resources": {},
            "disabled_resources": [],
            "modifiers": {},
        },
    )
    db.register_player(1, name="Player")
    db.assign_player(1, "Alpha")
    db.upsert_control_decision(
        "Alpha",
        {"number": 1, "name": "Wait", "description": "Hold", "enabled": True},
    )
    context = _context(config, db)
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=1),
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    country_view = AsyncMock()

    await decisions.select_country_decision(
        query,
        "1",
        context,
        config,
        db,
        country_view=country_view,
        country_name="Alpha",
        flow_token="test-flow",
    )
    assert db.snapshot()["control_decision_choices"]["Alpha"]["number"] == 1

    await decisions.select_country_decision(
        query,
        "1",
        context,
        config,
        db,
        country_view=country_view,
        country_name="Alpha",
        flow_token="test-flow",
    )
    assert "Alpha" not in db.snapshot().get("control_decision_choices", {})


@pytest.mark.anyio
async def test_trade_draft_signing_execution_expiry_and_navigation(tmp_path, monkeypatch):
    config = _config()
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    for name, player_id, money in (("Alpha", 1, 10), ("Bravo", 2, 0)):
        db.create_country(
            name,
            {
                "name": name,
                "flag": "🏳️",
                "players": [],
                "resources": {"money": money},
                "extra_resources": {},
                "disabled_resources": [],
                "modifiers": {},
            },
        )
        db.register_player(player_id, name=f"Player {player_id}")
        db.assign_player(player_id, name)
    context = _context(config, db)
    message = SimpleNamespace(chat_id=10, message_id=20)

    def query(player_id=1):
        return SimpleNamespace(
            from_user=SimpleNamespace(
                id=player_id, full_name=f"Player {player_id}", username=None
            ),
            message=message,
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
        )

    def draft_parts(action):
        ui = context.user_data["trade_ui"]
        index = next(key for key, value in ui["actions"].items() if value == action)
        return ["draft", ui["token"], index]

    origin_query = query()
    await trades.handle_trade_actions(
        origin_query, ["start"], context, config, db
    )
    target_callback = origin_query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
    await trades.handle_trade_actions(
        origin_query, target_callback.split(":")[1:], context, config, db
    )
    await trades.handle_trade_actions(
        origin_query, ["resource", "from", "money"], context, config, db
    )
    amount_message = SimpleNamespace(
        text="4", reply_text=AsyncMock(), from_user=origin_query.from_user
    )
    await trades.handle_trade_amount_input(
        SimpleNamespace(effective_user=origin_query.from_user, message=amount_message),
        context,
    )
    await trades.handle_trade_actions(
        origin_query, draft_parts(["type"]), context, config, db
    )
    assert context.user_data["trade_draft"]["type"] == "standard"

    await trades.handle_trade_actions(
        origin_query, draft_parts(["send"]), context, config, db
    )
    snapshot = db.snapshot()
    trade_id = next(iter(snapshot["trades"]))
    assert "trade_draft" not in context.user_data
    assert context.job_queue.run_once.call_count == 1

    first_query = query(1)
    second_query = query(2)
    await trades.set_trade_signature(first_query, context, config, db, trade_id, signed=True)
    assert db.snapshot()["trades"][trade_id]["signatures"]["Alpha"]["1"] is True
    await trades.set_trade_signature(second_query, context, config, db, trade_id, signed=True)
    assert trade_id not in db.snapshot()["trades"]
    assert db.snapshot()["countries"]["Alpha"]["resources"]["money"] == 6
    assert db.snapshot()["countries"]["Bravo"]["resources"]["money"] == 4

    expiring = trades.TradeService(db).create(
        from_country="Alpha",
        to_country="Bravo",
        offer_from={"money": 1},
        offer_to={},
        trade_type="silent",
        timeout_seconds=30,
    )
    expiring.notifications.append({"chat_id": 1, "message_id": 999})
    db.upsert_trade(expiring.trade_id, trades.trade_to_record(expiring))
    db.commit(lambda state: state["trades"][expiring.trade_id].update(expires_at=0))
    edits_before_expiry = context.bot.edit_message_text.await_count
    timeout_context = SimpleNamespace(
        application=context.application,
        bot=context.bot,
        job=SimpleNamespace(data={"trade_id": expiring.trade_id}),
    )
    await trades.trade_timeout_job(timeout_context)
    assert expiring.trade_id not in db.snapshot()["trades"]
    assert context.bot.edit_message_text.await_count == edits_before_expiry + 1

    context.user_data["trade_draft"] = trades.ensure_trade_draft(
        context, 1, "Alpha"
    )
    await trades.handle_trade_actions(
        origin_query, ["cancel"], context, config, db
    )
    assert "trade_draft" not in context.user_data
    cancel_markup = origin_query.edit_message_text.await_args.kwargs["reply_markup"]
    assert cancel_markup.inline_keyboard[-1][0].callback_data == "menu:main"


def test_player_adapters_do_not_import_monolithic_main():
    root = Path(country.__file__).parent
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
        assert not any(name == "bot.main" or name.endswith(".main") for name in imports)
