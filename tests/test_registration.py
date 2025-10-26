import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))
BOT_ROOT = PROJECT_ROOT / "bot"
if str(BOT_ROOT) not in sys.path:
    sys.path.append(str(BOT_ROOT))

MODULE_PATH = BOT_ROOT / "main.py"
DATABASE_PATH = BOT_ROOT / "database.py"
CONFIG_PATH = BOT_ROOT / "config.py"


config_spec = importlib.util.spec_from_file_location("config", CONFIG_PATH)
assert config_spec and config_spec.loader
config_module = importlib.util.module_from_spec(config_spec)
sys.modules["config"] = config_module
config_spec.loader.exec_module(config_module)

database_spec = importlib.util.spec_from_file_location("database", DATABASE_PATH)
assert database_spec and database_spec.loader
database_module = importlib.util.module_from_spec(database_spec)
sys.modules["database"] = database_module
database_spec.loader.exec_module(database_module)

main_spec = importlib.util.spec_from_file_location("bot.main", MODULE_PATH)
assert main_spec and main_spec.loader
main = importlib.util.module_from_spec(main_spec)
sys.modules["bot.main"] = main
main_spec.loader.exec_module(main)


Database = database_module.Database
BotConfig = config_module.BotConfig


class DummyMessage:
    def __init__(self, text: str = "") -> None:
        self.replies = []
        self.text = text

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
async def test_password_rejects_incorrect_token(db, config):
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db, args=["Wrong"])

    await main.password(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    assert str(update.effective_user.id) not in snapshot.get("players", {})
    stored = snapshot.get("settings", {}).get("registration_password")
    assert stored == "Secret"
    assert "Incorrect" in message.replies[-1]["text"]


@pytest.mark.anyio("asyncio")
async def test_password_registers_on_correct_token(db, config):
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db, args=["Secret"])

    await main.password(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    player = snapshot.get("players", {}).get(str(update.effective_user.id))
    assert player and player.get("user_id") == update.effective_user.id
    assert "Registration successful" in message.replies[-1]["text"]


@pytest.mark.anyio("asyncio")
async def test_password_handles_already_registered_user(db, config):
    db.register_player(1, name="Existing")
    db.set_registration_password("Secret")

    message = DummyMessage()
    update = _make_update(full_name="Updated", message=message)
    context = _make_context(config, db, args=["Secret"])

    await main.password(update, context)  # type: ignore[attr-defined]

    snapshot = db.snapshot()
    player = snapshot.get("players", {}).get(str(update.effective_user.id))
    assert player and player.get("name") == "Updated"
    assert "already registered" in message.replies[-1]["text"].lower()


@pytest.mark.anyio("asyncio")
async def test_admin_change_password_updates_database(tmp_path, config):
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
    assert any("updated" in reply["text"].lower() for reply in message.replies)
