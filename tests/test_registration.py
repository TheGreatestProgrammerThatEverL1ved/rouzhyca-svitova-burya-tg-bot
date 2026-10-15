import importlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
database_module = importlib.import_module("bot.database")
main = importlib.import_module("bot.main")
i18n_module = importlib.import_module("bot.i18n")
telegram_common = importlib.import_module("bot.telegram.common")


Database = database_module.Database
BotConfig = config_module.BotConfig
CountryConfig = config_module.CountryConfig
PlayerSeed = config_module.PlayerSeed
I18nManager = i18n_module.I18nManager


class DummyMessage:
    def __init__(self, text: str = "") -> None:
        self.replies = []
        self.text = text
        self.entities = None
        self.caption_entities = None

    async def reply_text(self, text: str, **kwargs):
        self.replies.append({"text": text, "kwargs": kwargs})


def _make_update(user_id: int = 1, full_name: str = "Test User", message=None):
    user = SimpleNamespace(id=user_id, full_name=full_name)
    message = message or DummyMessage()
    return SimpleNamespace(
        effective_user=user,
        effective_message=message,
        message=message,
        callback_query=None,
    )


def _make_context(config, db, *, args=None):
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={"config": config, "db": db}),
        user_data={},
        args=list(args or []),
    )


@pytest.fixture()
def db(tmp_path):
    return Database(path=tmp_path / "database.json")


@pytest.fixture()
def config():
    return BotConfig(bot_token="token", admins=[], registration_password="Secret")


@pytest.fixture()
def anyio_backend():
    return "asyncio"


@pytest.fixture()
def translate(config):
    manager = I18nManager(config)
    return manager.get_translator()


@pytest.mark.anyio("asyncio")
async def test_start_instructs_unregistered_users(db, config):
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db)

    await main.start(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    assert str(update.effective_user.id) not in snapshot.get("players", {})
    assert message.replies, "Expected a greeting reply"
    assert "/password" in message.replies[0]["text"]


@pytest.mark.anyio("asyncio")
async def test_start_preserves_welcome_fallbacks_for_empty_translations(
    db, config, monkeypatch
):
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db)
    monkeypatch.setattr(
        main.registration_workflow,
        "get_translator",
        lambda *_args, **_kwargs: lambda *_args, **_kwargs: "",
    )

    await main.start(update, context)  # type: ignore[attr-defined]

    assert message.replies[0]["text"] == (
        f"{telegram_common.WELCOME_INTRO}\n\n"
        f"{telegram_common.WELCOME_REGISTRATION_HINT}"
    )


@pytest.mark.anyio("asyncio")
async def test_start_autoregisters_admins(db, config):
    admin_id = 99
    config.admins = [admin_id]
    save = Mock(wraps=db._store.save)
    db._store.save = save
    message = DummyMessage()
    update = _make_update(user_id=admin_id, full_name="Admin User", message=message)
    context = _make_context(config, db)

    await main.start(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    player = snapshot.get("players", {}).get(str(admin_id))
    assert player and player.get("user_id") == admin_id
    assert player.get("name") == "Admin User"
    assert admin_id in snapshot.get("admins", [])
    assert save.call_count == 1
    assert message.replies, "Expected a greeting reply"
    assert "/password" not in message.replies[0]["text"]
    assert message.replies[0]["kwargs"].get("reply_markup") is not None


@pytest.mark.anyio("asyncio")
async def test_password_rejects_incorrect_token(db, config, translate):
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db, args=["Wrong"])

    await main.password(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    assert str(update.effective_user.id) not in snapshot.get("players", {})
    stored = snapshot.get("settings", {}).get("registration_password")
    assert stored == "Secret"
    expected = translate("registration", "incorrect_password")
    assert expected in message.replies[-1]["text"]


@pytest.mark.anyio("asyncio")
async def test_password_registers_on_correct_token(db, config, translate):
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db, args=["Secret"])

    await main.password(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    player = snapshot.get("players", {}).get(str(update.effective_user.id))
    assert player and player.get("user_id") == update.effective_user.id
    expected = translate("registration", "success")
    assert expected in message.replies[-1]["text"]


@pytest.mark.anyio("asyncio")
async def test_reverse_only_reservation_still_requires_password(tmp_path, config):
    path = tmp_path / "database.json"
    path.write_text(
        json.dumps(
            {
                "countries": {"Reserved": {"name": "Reserved", "players": [1]}},
                "players": {},
            }
        ),
        encoding="utf-8",
    )
    database = Database(path=path, remote_mirror=None)
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, database)

    await main.start(update, context)  # type: ignore[attr-defined]

    assert database.is_player_registered(1) is False
    assert "/password" in message.replies[-1]["text"]

    context.args = ["Secret"]
    await main.password(update, context)  # type: ignore[attr-defined]

    assert database.is_player_registered(1) is True
    assert database.get_player_countries(1) == ["Reserved"]


@pytest.mark.anyio("asyncio")
async def test_configured_seed_reservation_opens_registered_start_flow(tmp_path):
    path = tmp_path / "database.json"
    path.write_text(
        json.dumps(
            {
                "countries": {"Reserved": {"name": "Reserved", "players": [1]}},
                "players": {},
            }
        ),
        encoding="utf-8",
    )
    database = Database(path=path, remote_mirror=None)
    config = BotConfig(
        bot_token="token",
        registration_password="Secret",
        countries=[CountryConfig(name="Reserved", flag="", resources={})],
        seed_players=[PlayerSeed(user_id=1, name="Seeded", country="Reserved")],
    )
    database_module.initialise_from_config(config, database)
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, database)

    await main.start(update, context)  # type: ignore[attr-defined]

    assert database.is_player_registered(1) is True
    assert database.get_player_countries(1) == ["Reserved"]
    assert "/password" not in message.replies[-1]["text"]
    assert message.replies[-1]["kwargs"].get("reply_markup") is not None


@pytest.mark.anyio("asyncio")
async def test_password_handles_already_registered_user(db, config, translate):
    db.register_player(1, name="Existing")
    db.set_registration_password("Secret")

    message = DummyMessage()
    update = _make_update(full_name="Updated", message=message)
    context = _make_context(config, db, args=["Secret"])

    await main.password(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    player = snapshot.get("players", {}).get(str(update.effective_user.id))
    assert player and player.get("name") == "Updated"
    expected = translate("registration", "already_registered")
    assert expected in message.replies[-1]["text"]


@pytest.mark.anyio("asyncio")
async def test_admin_change_password_updates_database(
    tmp_path, config, translate, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REGISTRATION_PASSWORD", raising=False)

    db = Database(path=tmp_path / "database.json")
    db.set_registration_password("Secret")

    admin_id = 123
    config.admins = [admin_id]
    context = _make_context(config, db)
    context.application.bot_data["registration_password"] = "Secret"

    query = SimpleNamespace(
        from_user=SimpleNamespace(id=admin_id),
        message=SimpleNamespace(chat_id=1, message_id=99),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )

    await main.handle_admin_actions(  # type: ignore[attr-defined]
        query, "change_password", context, config, db
    )

    awaiting = context.user_data.get("awaiting_input")
    assert awaiting and awaiting["handler"] == "registration_password"

    message = DummyMessage(text="NewSecret")
    update = _make_update(user_id=admin_id, message=message)
    await main.handle_text_message(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    assert snapshot.get("settings", {}).get("registration_password") == "NewSecret"
    assert context.application.bot_data.get("registration_password") == "NewSecret"
    assert config.registration_password == "NewSecret"
    assert os.environ.get("REGISTRATION_PASSWORD") is None

    expected = translate("admin_password", "updated")
    assert any(expected in reply["text"] for reply in message.replies)
