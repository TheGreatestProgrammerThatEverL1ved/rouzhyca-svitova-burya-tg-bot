import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager


main = importlib.import_module("bot.main")
sysadmin_roles = importlib.import_module("bot.telegram.sysadmin_roles")
sysadmin_logs = importlib.import_module("bot.telegram.sysadmin_logs")


def _context(config, db):
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"config": config, "db": db, "i18n": I18nManager(config)}
        ),
        user_data={},
    )


def _query(user_id):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id, full_name=str(user_id), username=None),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


@pytest.mark.anyio
async def test_non_admin_cannot_enter_admin_workflow(tmp_path):
    config = BotConfig(bot_token="123:test", admins=[], sysadmins=[])
    db = Database(path=tmp_path / "database.json")
    context = _context(config, db)
    query = _query(100)

    await main.handle_admin_actions(query, "panel", context, config, db)

    query.edit_message_text.assert_awaited_once()
    assert "admin_state" not in context.user_data


@pytest.mark.anyio
async def test_admin_cannot_enter_sysadmin_workflow(tmp_path):
    config = BotConfig(bot_token="123:test", admins=[100], sysadmins=[])
    db = Database(path=tmp_path / "database.json")
    db.add_admin(100)
    context = _context(config, db)
    query = _query(100)

    await main.handle_sysadmin_actions(query, "panel", context, config, db)

    query.edit_message_text.assert_awaited_once()
    assert set(context.user_data["sysadmin_state"]) == {"translator"}


@pytest.mark.anyio
async def test_database_delete_first_renders_explicit_confirmation(tmp_path):
    config = BotConfig(bot_token="123:test", admins=[], sysadmins=[200])
    db = Database(path=tmp_path / "database.json")
    db.add_sysadmin(200)
    db.create_country("Preserved", {"name": "Preserved"})
    context = _context(config, db)
    query = _query(200)

    await main.handle_sysadmin_actions(query, "database_delete", context, config, db)

    assert "Preserved" in db.snapshot()["countries"]
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    callbacks = [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
    ]
    assert callbacks[0].startswith("sysadmin:database_delete:confirm:")
    assert len(callbacks[0].encode()) <= 64
    assert callbacks[1:] == ["sysadmin:panel"]


@pytest.mark.anyio
async def test_configured_role_cannot_be_removed(tmp_path):
    config = BotConfig(bot_token="123:test", admins=[300], sysadmins=[])
    db = Database(path=tmp_path / "database.json")
    db.add_admin(300)
    context = _context(config, db)

    changed, _ = await sysadmin_roles._update_role_membership(
        context,
        config,
        db,
        "admin",
        300,
        actor_user=SimpleNamespace(id=200, full_name="Sysadmin", username=None),
    )

    assert changed is False
    assert 300 in db.list_admins()


@pytest.mark.anyio
async def test_missing_log_views_return_to_sysadmin_panel(tmp_path, monkeypatch):
    config = BotConfig(bot_token="123:test", admins=[], sysadmins=[200])
    db = Database(path=tmp_path / "database.json")
    db.add_sysadmin(200)
    context = _context(config, db)

    monkeypatch.setattr(
        sysadmin_logs, "DEFAULT_AUDIT_LOG_PATH", tmp_path / "missing-audit.log"
    )
    audit_query = _query(200)
    await main.handle_sysadmin_actions(audit_query, "logs", context, config, db)
    assert audit_query.edit_message_text.await_args.kwargs["reply_markup"]

    monkeypatch.setattr(sysadmin_logs, "_read_application_logs", lambda: (None, []))
    app_query = _query(200)
    await main.handle_sysadmin_actions(app_query, "app_logs", context, config, db)
    assert app_query.edit_message_text.await_args.kwargs["reply_markup"]
