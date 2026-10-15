import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.telegram import announcements, sysadmin_database, sysadmin_router


def _context(config, db, *, user_data=None):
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
            send_document=AsyncMock(),
            send_message=AsyncMock(),
            edit_message_text=AsyncMock(),
        ),
    )


def _query(user_id=200):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id, full_name=str(user_id), username=None),
        message=SimpleNamespace(chat_id=user_id, message_id=10),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


@pytest.mark.anyio
async def test_sysadmin_database_export_sends_current_json(tmp_path):
    config = BotConfig(bot_token="123:test", sysadmins=[200])
    db = Database(path=tmp_path / "database.json")
    db.add_sysadmin(200)
    db.create_country("Exported", {"name": "Exported"})
    context = _context(config, db)
    query = _query()

    await sysadmin_router.handle_sysadmin_actions(
        query, "database", context, config, db
    )

    context.bot.send_document.assert_awaited_once()
    assert context.bot.send_document.await_args.kwargs["chat_id"] == 200
    query.edit_message_text.assert_awaited_once()


@pytest.mark.anyio
async def test_sysadmin_database_upload_replaces_snapshot(tmp_path):
    config = BotConfig(bot_token="123:test", sysadmins=[200])
    db = Database(path=tmp_path / "database.json")
    db.add_sysadmin(200)
    payload = db.snapshot()
    payload["countries"] = {"Imported": {"name": "Imported", "players": []}}
    user_data = {
        "awaiting_input": {"flow": "sysadmin", "handler": "database_upload"},
        "sysadmin_state": {"flow": "database_upload"},
    }
    context = _context(config, db, user_data=user_data)
    downloaded = json.dumps(payload).encode("utf-8")
    context.bot.get_file = AsyncMock(
        return_value=SimpleNamespace(
            download_as_bytearray=AsyncMock(return_value=bytearray(downloaded))
        )
    )
    message = SimpleNamespace(
        document=SimpleNamespace(file_id="upload"),
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=200),
        message=message,
    )

    await sysadmin_database.handle_document_message(update, context)

    assert "Imported" in db.snapshot()["countries"]
    assert db.snapshot()["event_fact_coverage"] == {
        "status": "incomplete_before_cutover", "cutover_move": 1,
        "cutover_sequence": 0,
    }
    assert db.snapshot()["event_facts"] == {}
    assert "sysadmin_state" not in context.user_data
    message.reply_text.assert_awaited_once()


@pytest.mark.anyio
async def test_default_announcement_targets_registered_players(tmp_path):
    config = BotConfig(bot_token="123:test", admins=[100], sysadmins=[200])
    db = Database(path=tmp_path / "database.json")
    db.register_player(1, name="One")
    db.register_player(2, name="Two")
    db.add_admin(100)
    db.add_sysadmin(200)
    context = _context(
        config,
        db,
        user_data={"sysadmin_state": {"announcement_roles": ["players"]}},
    )

    await announcements._apply_sysadmin_announcement(
        context,
        db,
        "Campaign update",
        lambda _context, _key, **kwargs: kwargs.get("default", ""),
    )

    recipients = {
        call.kwargs["chat_id"] for call in context.bot.send_message.await_args_list
    }
    assert recipients == {1, 2}


@pytest.mark.anyio
@pytest.mark.parametrize("actor", [100, 200])
async def test_environment_export_routes_only_allowed_configuration(tmp_path, monkeypatch, actor):
    config = BotConfig(bot_token="123:test", admins=[100], sysadmins=[200])
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    context = _context(config, db)
    query = _query(actor)
    monkeypatch.setenv("ADMIN_IDS", "100")
    monkeypatch.setenv("SYSADMIN_IDS", "200")
    monkeypatch.setenv("PC_MODE", "true")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "fake-secret-must-not-export")
    before = db.snapshot()
    await sysadmin_router.handle_sysadmin_actions(query, "env", context, config, db)
    text = query.edit_message_text.await_args.args[0]
    if actor == 200:
        assert "ADMIN_IDS=100" in text and "SYSADMIN_IDS=200" in text
        assert "PC_MODE=true" in text
    else:
        assert "ADMIN_IDS=" not in text
    assert "fake-secret-must-not-export" not in text
    assert "R2_SECRET_ACCESS_KEY" not in text
    assert db.snapshot() == before
    context.bot.send_document.assert_not_awaited()
