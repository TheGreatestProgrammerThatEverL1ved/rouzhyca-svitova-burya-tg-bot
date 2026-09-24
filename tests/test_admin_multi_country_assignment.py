from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.application.countries import CountryService
from bot.database import Database
from bot.i18n import I18nManager
from bot.models import Trade
from bot.telegram.admin_countries import _apply_player_assignment
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.admin_entities import _build_player_keyboard
from bot.telegram.sysadmin_roles import _role_assignment_keyboard
from bot.utils import trade_to_record


def _setup(tmp_path):
    config = BotConfig(bot_token="123:test", admins=[100], enable_i18n=True, default_language="en")
    path = tmp_path / "game.json"
    db = Database(path=path, remote_mirror=None)
    for country in ("A", "B", "C"):
        db.create_country(country, {"name": country, "resources": {"money": 100}, "players": []})
    db.register_player(1, "Player")
    db.add_player_country(1, "A")
    user = SimpleNamespace(id=100, full_name="Admin", username=None)
    context = SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data={"config": config, "db": db, "i18n": I18nManager(config)}),
        bot=SimpleNamespace(get_chat=AsyncMock(return_value=SimpleNamespace(full_name="Player")), edit_message_text=AsyncMock()),
    )
    query = SimpleNamespace(from_user=user, message=SimpleNamespace(chat_id=100, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    return config, db, context, query, path


def _callbacks(query):
    return [button.callback_data for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row]


def _country_callback(query, name):
    return next(button.callback_data.removeprefix("admin:")
                for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
                for button in row if button.text.endswith(" " + name))


@pytest.mark.anyio
async def test_button_add_replace_and_remove_one_or_all_round_trip(tmp_path):
    config, db, context, query, path = _setup(tmp_path)
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, "add_player:player:select:1", context, config, db)
    action = next(c for c in _callbacks(query) if ":action:add:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ["A", "B"]

    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "C"), context, config, db)
    await handle_admin_actions(query, "add_player:player:select:1", context, config, db)
    action = next(c for c in _callbacks(query) if ":action:replace:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["C"]
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ["C"]

    db.add_player_country(1, "A")
    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, "remove_player:select:1", context, config, db)
    action = next(c for c in _callbacks(query) if ":one:0:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["C"]
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ["C"]

    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, "remove_player:select:1", context, config, db)
    action = next(c for c in _callbacks(query) if ":all:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == []
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == []


@pytest.mark.anyio
async def test_manual_and_stale_action_or_missing_player(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    await handle_admin_actions(query, "add_player", context, config, db)
    stale_country = _country_callback(query, "C")
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, "add_player:player:select:999", context, config, db)
    assert db.snapshot()["players"].get("999") is None
    await handle_admin_actions(query, "add_player:player:manual", context, config, db)
    message = SimpleNamespace(from_user=query.from_user, reply_text=AsyncMock())
    await _apply_player_assignment(context, config, db, 1, message)
    assert db.get_player_countries(1) == ["A"]
    assert context.user_data["admin_state"].get("stage") == "action"
    action = next(c for c in [button.callback_data for row in context.bot.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row] if ":action:add:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, stale_country, context, config, db)
    assert context.user_data["admin_state"].get("country") is None


@pytest.mark.anyio
async def test_unauthorized_manual_continuation_and_stale_remove_choice(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, "add_player:player:manual", context, config, db)
    outsider = SimpleNamespace(from_user=SimpleNamespace(id=999, full_name="Outsider", username=None), reply_text=AsyncMock())
    await _apply_player_assignment(context, config, db, 1, outsider)
    assert db.get_player_countries(1) == ["A"]
    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, "remove_player:select:1", context, config, db)
    stale = next(c for c in _callbacks(query) if ":all:" in c)
    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, "remove_player:select:1", context, config, db)
    await handle_admin_actions(query, stale.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A"]


@pytest.mark.anyio
async def test_country_deleted_after_selection_cannot_be_assigned(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, "add_player:player:select:1", context, config, db)
    action = next(c for c in _callbacks(query) if ":action:add:" in c)
    db.delete_country("B")
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A"]


def test_admin_and_role_selectors_list_every_country(tmp_path):
    config, db, context, _, _ = _setup(tmp_path)
    db.add_player_country(1, "B")
    players = [db.snapshot()["players"]["1"]]
    translator = context.application.bot_data["i18n"].get_translator("en")
    admin = _build_player_keyboard(players, 0, "admin:test", "admin:panel", False, translate=translator)
    roles = _role_assignment_keyboard(context, translator, players, "admin", page=0, active_ids=set(), locked_ids=set())
    assert "A, B" in admin.inline_keyboard[0][0].text
    assert "A, B" in roles.inline_keyboard[0][0].text


@pytest.mark.anyio
async def test_admin_removal_refreshes_former_controller_trade_button(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    db.register_player(2, "Other")
    db.add_player_country(2, "B")
    trade = Trade(
        trade_id="7", from_country="A", to_country="B",
        offer_from={"money": 1}, offer_to={},
        signatures={"A": {1: False}, "B": {2: False}},
        created_at=0.0, expires_at=100.0,
        notifications=[{"chat_id": 1, "message_id": 7}],
    )
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, "remove_player:select:1", context, config, db)
    action = next(c for c in _callbacks(query) if ":one:0:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    markup = context.bot.edit_message_text.await_args.kwargs["reply_markup"]
    assert all(not button.callback_data.startswith("trade:sign:")
               for row in markup.inline_keyboard for button in row)


def test_removal_and_purchase_recheck_ownership_in_one_commit(tmp_path):
    config, db, _, _, _ = _setup(tmp_path)
    gate = Barrier(3)

    def remove():
        gate.wait()
        return db.remove_player_country(1, "A")

    def buy():
        gate.wait()
        return CountryService(db).purchase_building_for_player(
            actor_user_id=1, country="A", resource="factories",
            base_prices={"factories": 10}, global_modifiers={}, modifier_key=None,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        removed = pool.submit(remove)
        purchased = pool.submit(buy)
        gate.wait()
        removed.result()
        result = purchased.result()
    resources = db.snapshot()["countries"]["A"]["resources"]
    assert result.status in {"success", "unauthorized"}
    assert resources["money"] == (90 if result.status == "success" else 100)
    assert db.get_player_countries(1) == []
