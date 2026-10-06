"""Both languages can navigate every grouped Admin action via real routing."""
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database, fresh_country_record
from bot.i18n import I18nManager
from bot.keyboards import ADMIN_GROUPS

main = importlib.import_module("bot.main")


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_admin_groups_back_and_every_old_action_route(tmp_path, language):
    db = Database(path=tmp_path / "game.json", remote_mirror=None, default_language=language)
    db.create_country("A", fresh_country_record({"name": "A"}))
    db.add_admin(90)
    db.register_player(90)
    db.set_player_language(90, language)
    config = BotConfig(bot_token="123:test", enable_i18n=True, default_language=language)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"db": db, "config": config,
                              "i18n": I18nManager(config)}), user_data={},
                              bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    query = SimpleNamespace(from_user=SimpleNamespace(id=90),
                            message=SimpleNamespace(chat_id=90, message_id=1),
                            answer=AsyncMock(), edit_message_text=AsyncMock())
    async def route(data):
        query.data = data
        await main.handle_callback(SimpleNamespace(callback_query=query), context)
    await route("menu:admin")
    root = query.edit_message_text.await_args.kwargs["reply_markup"]
    assert "admin:next_move:1" in {button.callback_data for row in root.inline_keyboard for button in row}
    for group, entries in ADMIN_GROUPS.items():
        context.user_data["admin_state"] = {"old_draft": True}
        await route("admin:group:" + group)
        assert "old_draft" not in context.user_data["admin_state"]
        text = query.edit_message_text.await_args.args[0]
        assert text == I18nManager(config).translate("admin_panel", "group_" + group, language=language)
        buttons = [button for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row]
        assert buttons[-1].callback_data == "admin:panel"
        for button in buttons:
            assert len(button.callback_data.encode()) <= 64
        for _, action in entries:
            query.edit_message_text.reset_mock()
            context.bot.send_message.reset_mock()
            await route("admin:" + action)
            assert query.edit_message_text.await_count or context.bot.send_message.await_count, action
        await route("admin:panel")
        assert query.edit_message_text.await_args.kwargs["reply_markup"] == root
    before = db.snapshot()
    query.from_user.id = 999
    await route("admin:group:economy")
    assert db.snapshot() == before
    assert query.edit_message_text.await_args.kwargs.get("reply_markup") is None
