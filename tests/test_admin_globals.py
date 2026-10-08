import asyncio
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

from bot.application.admin_globals import AdminGlobalService
from bot.telegram.admin_common import _register_keyboard_token
from bot.telegram.common import _set_awaiting_input

config_module = importlib.import_module("bot.config")
database_module = importlib.import_module("bot.database")
i18n_module = importlib.import_module("bot.i18n")
main = importlib.import_module("bot.main")

BotConfig = config_module.BotConfig
LanguageMetadata = config_module.LanguageMetadata
Database = database_module.Database
initialise_from_config = database_module.initialise_from_config
I18nManager = i18n_module.I18nManager


ADMIN_ID = 101
CHAT_ID = 555
MESSAGE_ID = 42


class DummyMessage:
    def __init__(self, text: str = "", user_id: int = ADMIN_ID) -> None:
        self.text = text
        self.entities = None
        self.caption_entities = None
        self.replies = []
        self.from_user = SimpleNamespace(id=user_id)

    async def reply_text(self, text: str, **kwargs) -> None:
        self.replies.append({"text": text, "kwargs": kwargs})


def _config() -> BotConfig:
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        enable_i18n=True,
        languages={
            "uk": LanguageMetadata(name="Українська", flag="🇺🇦"),
        },
    )


def _context(config: BotConfig, db: Database):
    bot_data = {
        "config": config,
        "db": db,
        "i18n": I18nManager(config),
    }
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data=bot_data),
        bot=SimpleNamespace(edit_message_text=AsyncMock(), send_message=AsyncMock()),
    )


def _query():
    return SimpleNamespace(
        from_user=SimpleNamespace(id=ADMIN_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


def _update(message: DummyMessage):
    user = SimpleNamespace(id=ADMIN_ID, full_name="Admin")
    return SimpleNamespace(
        effective_user=user,
        effective_message=message,
        message=message,
        callback_query=None,
    )


def _extract_variable_token(keyboard, name: str) -> str:
    for row in keyboard.inline_keyboard:
        for button in row:
            callback = getattr(button, "callback_data", "")
            text = getattr(button, "text", "")
            if callback and callback.startswith("admin:globals:select:"):
                import json
                labels = {name, *[json.loads((PROJECT_ROOT / "bot/locales" / f"{lang}.json").read_text())["global_variables"].get(name, name)
                                 for lang in ("uk", "en")]}
                if any(text.startswith(label) for label in labels):
                    return callback.split(":")[-1]
    raise AssertionError(f"Token for variable '{name}' not found")


def _button_texts(keyboard):
    return [getattr(button, "text", "") for row in keyboard.inline_keyboard for button in row]


def test_global_variables_menu_localizes_unset(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    db.update_global({"alert": None})

    context = _context(config, db)
    query = _query()

    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))

    text = query.edit_message_text.await_args.args[0]
    assert "<code>не встановлено</code>" in text
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    assert any("не встановлено" in label for label in _button_texts(keyboard))


def test_global_variable_updates_use_localized_tokens(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    db.update_global({"alert": False})

    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    token = _extract_variable_token(keyboard, "alert")

    select_query = _query()
    asyncio.run(
        main.handle_admin_actions(
            select_query, f"globals:select:{token}", context, config, db
        )
    )

    message = DummyMessage(text="none")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))

    assert message.replies
    confirmation = message.replies[-1]["text"]
    assert "не встановлено" in confirmation

    assert context.bot.edit_message_text.await_count >= 1
    edit_call = context.bot.edit_message_text.await_args_list[-1]
    updated_text = edit_call.kwargs["text"]
    updated_keyboard = edit_call.kwargs["reply_markup"]
    assert "<code>не встановлено</code>" in updated_text
    assert any("не встановлено" in label for label in _button_texts(updated_keyboard))

    snapshot = db.snapshot()
    assert snapshot.get("global_variables", {}).get("alert") is None


def test_global_variable_boolean_values_are_translated(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    db.update_global({"alert": None})

    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    token = _extract_variable_token(keyboard, "alert")

    select_query = _query()
    asyncio.run(
        main.handle_admin_actions(
            select_query, f"globals:select:{token}", context, config, db
        )
    )

    message = DummyMessage(text="true")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))

    assert message.replies
    confirmation = message.replies[-1]["text"]
    assert "так" in confirmation

    edit_call = context.bot.edit_message_text.await_args_list[-1]
    updated_text = edit_call.kwargs["text"]
    updated_keyboard = edit_call.kwargs["reply_markup"]
    assert "<code>так</code>" in updated_text
    assert any("так" in label for label in _button_texts(updated_keyboard))

    snapshot = db.snapshot()
    assert snapshot.get("global_variables", {}).get("alert") is True


@pytest.mark.parametrize("language,warning", [
    ("en", "Use Admin Next Move"),
    ("uk", "Наступний хід"),
])
def test_move_number_is_read_only_in_globals_and_forged_paths(tmp_path, language, warning):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, language)
    context = _context(config, db)
    query = _query()
    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))
    assert ("Move number" if language == "en" else "Номер ходу") in query.edit_message_text.await_args.args[0]
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    assert all("move_number" not in button.text for row in keyboard.inline_keyboard
               for button in row)
    assert "move_number" not in context.user_data["admin_state"]["keyboard_tokens"][
        "admin:globals:select"]["values"].values()
    before = db.snapshot()

    state = context.user_data["admin_state"]
    token = _register_keyboard_token(state, "admin:globals:select", "move_number", prefix="g")
    forged_select = _query()
    asyncio.run(main.handle_admin_actions(
        forged_select, f"globals:select:{token}", context, config, db))
    assert warning in forged_select.answer.await_args.args[0]
    assert forged_select.answer.await_args.kwargs["show_alert"] is True

    asyncio.run(main.handle_admin_actions(_query(), "globals:add", context, config, db))
    name_message = DummyMessage("move_number")
    asyncio.run(main.handle_text_message(_update(name_message), context))
    assert warning in name_message.replies[-1]["text"]

    state = context.user_data["admin_state"]
    state.update(flow="global_variables", stage="value", variable="move_number")
    for action in ("globals:value", "globals:delete"):
        forged_action = _query()
        asyncio.run(main.handle_admin_actions(forged_action, action, context, config, db))
        assert warning in forged_action.answer.await_args.args[0]
        assert forged_action.answer.await_args.kwargs["show_alert"] is True

    _set_awaiting_input(context, {"flow": "admin", "handler": "global_variable_value",
                                  "input_type": "string"})
    value_message = DummyMessage("42")
    asyncio.run(main.handle_text_message(_update(value_message), context))
    assert warning in value_message.replies[-1]["text"]
    assert db.snapshot() == before
    assert not any(fact["kind"] == "move_opened" for fact in db.snapshot()["event_facts"].values())


def test_move_number_rejected_by_global_application_and_database_methods(tmp_path):
    db = Database(path=tmp_path / "db.json")
    before = db.snapshot()
    with pytest.raises(ValueError, match="MoveService.progress"):
        AdminGlobalService(db).set_value("move_number", 2, actor_id=ADMIN_ID)
    with pytest.raises(ValueError, match="MoveService.progress"):
        db.update_global({"move_number": 2, "tension": 50})
    with pytest.raises(ValueError, match="MoveService.progress"):
        db.delete_global("move_number")
    assert db.snapshot() == before
    recovery = db.snapshot()
    recovery["global_variables"]["move_number"] = 7
    db.replace_data(recovery, event_mode="recovery")
    assert db.snapshot()["global_variables"]["move_number"] == 7
    assert db.snapshot()["event_facts"] == {}


def test_next_move_callback_emits_one_fact_and_stale_retry_does_not(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    context = _context(config, db)

    query = _query()
    before = db.snapshot()
    asyncio.run(main.handle_admin_actions(query, "next_move:1", context, config, db))
    assert db.snapshot() == before
    confirmation = next(button.callback_data.removeprefix("admin:")
                        for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
                        for button in row if button.callback_data.startswith("admin:next_move:confirm:"))
    asyncio.run(main.handle_admin_actions(query, confirmation, context, config, db))
    state = db.snapshot()
    assert state["global_variables"]["move_number"] == 2
    opened = [fact for fact in state["event_facts"].values()
              if fact["kind"] == "move_opened"]
    assert len(opened) == 1
    assert opened[0]["move"] == 2

    stale = _query()
    asyncio.run(main.handle_admin_actions(stale, "next_move:1", context, config, db))
    assert stale.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot() == state


def test_tension_stays_editable_through_globals_workflow(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    context = _context(config, db)
    query = _query()
    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))
    token = _extract_variable_token(query.edit_message_text.await_args.kwargs["reply_markup"],
                                    "tension")
    asyncio.run(main.handle_admin_actions(_query(), f"globals:select:{token}",
                                          context, config, db))
    message = DummyMessage("50")
    asyncio.run(main.handle_text_message(_update(message), context))
    state = db.snapshot()
    assert state["global_variables"]["tension"] == 50
    assert list(state["wt_threshold_receipts"]) == ["25", "50"]
    assert state["global_variables"]["move_number"] == 1
    assert not any(fact["kind"] == "move_opened" for fact in state["event_facts"].values())


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_world_war_editable_via_global_variables_without_duplicate_state(tmp_path, language):
    config = _config()
    db = Database(path=tmp_path/'db.json', remote_mirror=None)
    initialise_from_config(config,db)
    db.register_player(ADMIN_ID,name='Admin')
    db.set_player_language(ADMIN_ID,language)
    context = _context(config,db)
    query = _query()
    asyncio.run(main.handle_admin_actions(query,'globals',context,config,db))
    token = _extract_variable_token(query.edit_message_text.await_args.kwargs['reply_markup'],'world_war')
    asyncio.run(main.handle_admin_actions(_query(),f'globals:select:{token}',context,config,db))
    message = DummyMessage('1')
    asyncio.run(main.handle_text_message(_update(message),context))
    state = db.snapshot()
    assert state['world_war'] == 1 and 'world_war' not in state['global_variables']
    assert state['global_variables']['tension'] == 0
    facts = [f for f in state['event_facts'].values() if f['kind']=='world_war_changed']
    assert len(facts)==1 and facts[0]['payload']=={'before':0,'after':1}
    assert Database(path=db.path,remote_mirror=None).snapshot()==state
    assert message.replies
    query = _query()
    asyncio.run(main.handle_admin_actions(query,'globals',context,config,db))
    token = _extract_variable_token(query.edit_message_text.await_args.kwargs['reply_markup'],'world_war')
    asyncio.run(main.handle_admin_actions(_query(),f'globals:select:{token}',context,config,db))
    invalid = DummyMessage('2')
    asyncio.run(main.handle_text_message(_update(invalid),context))
    assert db.snapshot()==state
    assert invalid.replies
    deletion = _query()
    asyncio.run(main.handle_admin_actions(deletion,'globals:delete',context,config,db))
    assert db.snapshot()==state
    assert deletion.answer.await_args.kwargs['show_alert']


@pytest.mark.parametrize('value', [True, False, 2, -1, '1', None, 1.0])
def test_world_war_globals_reject_invalid_values_without_writes(tmp_path, value):
    db = Database(path=tmp_path/'db.json',remote_mirror=None)
    db.add_admin(ADMIN_ID)
    before = db.snapshot()
    with pytest.raises(ValueError,match='world_war must be'):
        AdminGlobalService(db).set_value('world_war',value,actor_id=ADMIN_ID)
    assert db.snapshot()==before


def test_world_war_globals_authorization_noop_and_independence(tmp_path):
    db = Database(path=tmp_path/'db.json',remote_mirror=None)
    db.add_admin(ADMIN_ID)
    service = AdminGlobalService(db)
    before = db.snapshot()
    for actor in (None,999):
        with pytest.raises(PermissionError):
            service.set_value('world_war',1,actor_id=actor)
        assert db.snapshot()==before
    service.set_value('world_war',0,actor_id=ADMIN_ID)
    assert db.snapshot()==before
    service.set_value('tension',100,actor_id=ADMIN_ID)
    assert db.snapshot()['world_war']==0
    service.set_value('world_war',1,actor_id=ADMIN_ID)
    assert db.snapshot()['global_variables']['tension']==100
    assert 'world_war' not in db.snapshot()['global_variables']
    with pytest.raises(ValueError,match='cannot be deleted'):
        db.delete_global('world_war')
