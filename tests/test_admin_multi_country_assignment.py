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
from bot.telegram.admin_help import admin_help_text
from bot.telegram.registration import start as registration_start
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


def _player_callback(query, user_id):
    return next(callback.removeprefix("admin:") for callback in _callbacks(query)
                if callback.endswith(f":select:{user_id}"))


def _manual_callback(query):
    return next(callback.removeprefix("admin:") for callback in _callbacks(query)
                if callback.endswith(":manual"))


@pytest.mark.anyio
async def test_button_add_replace_and_remove_one_or_all_round_trip(tmp_path):
    config, db, context, query, path = _setup(tmp_path)
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
    action = next(c for c in _callbacks(query) if ":action:add:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert context.user_data["admin_state"]["stage"] == "confirm"
    confirm = next(c for c in _callbacks(query) if ":action:confirm:" in c)
    await handle_admin_actions(query, confirm.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ["A", "B"]

    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "C"), context, config, db)
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
    action = next(c for c in _callbacks(query) if ":action:replace:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert context.user_data["admin_state"]["stage"] == "confirm"
    confirm = next(c for c in _callbacks(query) if ":action:confirm:" in c)
    await handle_admin_actions(query, confirm.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["C"]
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ["C"]

    db.add_player_country(1, "A")
    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
    action = next(c for c in _callbacks(query) if ":one:0:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["C"]
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ["C"]

    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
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
    generation = context.user_data["admin_state"]["player_generation"]
    await handle_admin_actions(query, f"add_player:player:{generation}:select:999", context, config, db)
    assert db.snapshot()["players"].get("999") is None
    await handle_admin_actions(query, _manual_callback(query), context, config, db)
    message = SimpleNamespace(from_user=query.from_user, reply_text=AsyncMock())
    await _apply_player_assignment(context, config, db, 1, message)
    assert db.get_player_countries(1) == ["A"]
    assert context.user_data["admin_state"].get("stage") == "action"
    action = next(c for c in [button.callback_data for row in context.bot.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row] if ":action:add:" in c)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert context.user_data["admin_state"]["stage"] == "confirm"
    confirm = next(c for c in _callbacks(query) if ":action:confirm:" in c)
    await handle_admin_actions(query, confirm.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, stale_country, context, config, db)
    assert context.user_data["admin_state"].get("country") is None


@pytest.mark.anyio
async def test_manual_id_assigns_unknown_user_through_canonical_ownership(tmp_path):
    config, db, context, query, path = _setup(tmp_path)
    db.set_registration_password("Secret")
    assert "999" not in db.snapshot()["players"]
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, _manual_callback(query), context, config, db)
    message = SimpleNamespace(from_user=query.from_user, reply_text=AsyncMock())
    await _apply_player_assignment(context, config, db, 999, message)
    assert "999" not in db.snapshot()["players"]
    action_markup = context.bot.edit_message_text.await_args.kwargs["reply_markup"]
    action = next(button.callback_data for row in action_markup.inline_keyboard
                  for button in row if ":action:add:" in button.callback_data)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert context.user_data["admin_state"]["stage"] == "confirm"
    confirm = next(c for c in _callbacks(query) if ":action:confirm:" in c)
    await handle_admin_actions(query, confirm.removeprefix("admin:"), context, config, db)

    player = db.snapshot()["players"]["999"]
    assert player["countries"] == ["B"]
    assert player["registered"] is True  # Explicit Admin assignment preserves the prior registration path.
    assert db.snapshot()["countries"]["B"]["players"] == [999]
    assert Database(path=path, remote_mirror=None).get_player_countries(999) == ["B"]
    assert "1000" not in db.snapshot()["players"]


@pytest.mark.anyio
async def test_manual_id_preserves_unregistered_reservation(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    db.set_registration_password("Secret")
    db.update(lambda data: data["players"].update({"998": {
        "user_id": 998, "countries": [], "registered": False,
    }}))
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, _manual_callback(query), context, config, db)
    message = SimpleNamespace(from_user=query.from_user, reply_text=AsyncMock())
    await _apply_player_assignment(context, config, db, 998, message)
    action_markup = context.bot.edit_message_text.await_args.kwargs["reply_markup"]
    action = next(button.callback_data for row in action_markup.inline_keyboard
                  for button in row if ":action:add:" in button.callback_data)
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)
    assert context.user_data["admin_state"]["stage"] == "confirm"
    confirm = next(c for c in _callbacks(query) if ":action:confirm:" in c)
    await handle_admin_actions(query, confirm.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(998) == ["B"]
    assert db.is_player_registered(998) is False
    reserved_user = SimpleNamespace(id=998, full_name="Reserved")
    welcome = SimpleNamespace(reply_text=AsyncMock())
    update = SimpleNamespace(effective_user=reserved_user, message=welcome, callback_query=None)
    await registration_start(update, context)
    assert db.is_player_registered(998) is False
    assert "/password" in welcome.reply_text.await_args.args[0]


@pytest.mark.anyio
async def test_old_player_screen_cannot_retarget_a_new_country_flow(tmp_path):
    config, db, context, old_query, _ = _setup(tmp_path)
    new_query = SimpleNamespace(
        from_user=old_query.from_user,
        message=SimpleNamespace(chat_id=100, message_id=3),
        edit_message_text=AsyncMock(), answer=AsyncMock(),
    )
    await handle_admin_actions(old_query, "add_player", context, config, db)
    await handle_admin_actions(old_query, _country_callback(old_query, "A"), context, config, db)
    old_player_button = _player_callback(old_query, 1)
    old_manual_button = _manual_callback(old_query)
    assert all(len(callback.encode()) <= 64 for callback in _callbacks(old_query))

    await handle_admin_actions(new_query, "add_player", context, config, db)
    await handle_admin_actions(new_query, _country_callback(new_query, "B"), context, config, db)
    current_button = _player_callback(new_query, 1)
    assert old_player_button != current_button
    await handle_admin_actions(old_query, old_player_button, context, config, db)
    await handle_admin_actions(old_query, old_manual_button, context, config, db)
    assert old_query.answer.await_count == 2
    assert context.user_data["admin_state"]["country"] == "B"
    assert context.user_data["admin_state"]["stage"] == "player"
    assert "selected_player" not in context.user_data["admin_state"]

    await handle_admin_actions(new_query, current_button, context, config, db)
    action = next(callback for callback in _callbacks(new_query) if ":action:add:" in callback)
    await handle_admin_actions(new_query, action.removeprefix("admin:"), context, config, db)
    assert context.user_data["admin_state"]["stage"] == "confirm"
    confirm = next(c for c in _callbacks(new_query) if ":action:confirm:" in c)
    await handle_admin_actions(new_query, confirm.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A", "B"]


@pytest.mark.anyio
async def test_unauthorized_manual_continuation_and_stale_remove_choice(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, _manual_callback(query), context, config, db)
    outsider = SimpleNamespace(from_user=SimpleNamespace(id=999, full_name="Outsider", username=None), reply_text=AsyncMock())
    await _apply_player_assignment(context, config, db, 1, outsider)
    assert db.get_player_countries(1) == ["A"]
    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
    stale = next(c for c in _callbacks(query) if ":all:" in c)
    await handle_admin_actions(query, "remove_player", context, config, db)
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
    await handle_admin_actions(query, stale.removeprefix("admin:"), context, config, db)
    assert db.get_player_countries(1) == ["A"]


@pytest.mark.anyio
async def test_country_deleted_after_selection_cannot_be_assigned(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    await handle_admin_actions(query, "add_player", context, config, db)
    await handle_admin_actions(query, _country_callback(query, "B"), context, config, db)
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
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


def test_help_names_the_two_actual_country_records(tmp_path):
    config, _, context, _, _ = _setup(tmp_path)
    manager = context.application.bot_data["i18n"]
    assert "Austria-Hungary and Hungary" in admin_help_text(
        manager.get_translator("en"), "control_decisions"
    )
    assert "Австро-Угорщиною та Угорщиною" in admin_help_text(
        manager.get_translator("uk"), "control_decisions"
    )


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
    await handle_admin_actions(query, _player_callback(query, 1), context, config, db)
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
