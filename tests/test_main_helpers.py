import importlib
import logging
import sys
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

main = importlib.import_module("bot.main")
sysadmin_logs = importlib.import_module("bot.telegram.sysadmin_logs")
error_alerts = importlib.import_module("bot.telegram.error_alerts")
admin_common = importlib.import_module("bot.telegram.admin_common")
admin_decisions = importlib.import_module("bot.telegram.admin_decisions")
admin_economy = importlib.import_module("bot.telegram.admin_economy")
telegram_common = importlib.import_module("bot.telegram.common")


def _translate(context: str, key: str, **kwargs) -> str:
    default = kwargs.get("default", "")
    try:
        return default.format(**{k: v for k, v in kwargs.items() if k != "default"})
    except Exception:
        return default


def test_ensure_app_log_handler_adds_once(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_logger = Mock(spec=logging.Logger)
    monkeypatch.setattr(sysadmin_logs.logging, "getLogger", lambda *args, **kwargs: mock_logger)
    monkeypatch.setattr(sysadmin_logs, "_APP_LOG_HANDLER", None)

    sysadmin_logs._ensure_app_log_handler()
    sysadmin_logs._ensure_app_log_handler()

    assert mock_logger.addHandler.call_count == 1
    assert sysadmin_logs._APP_LOG_HANDLER is not None


def test_application_log_candidates_unique(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    candidate = tmp_path / "app.log"
    monkeypatch.setenv("APP_LOG_PATH", str(candidate))
    monkeypatch.setenv("APP_LOG_FILE", str(candidate))

    paths = sysadmin_logs._application_log_candidates()

    assert paths[0] == candidate
    assert paths.count(candidate) == 1
    assert Path("application.log") in paths


def test_read_application_logs_from_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_path = tmp_path / "application.log"
    log_path.write_text("line1\nline2\n", encoding="utf-8")
    monkeypatch.setenv("APP_LOG_PATH", str(log_path))

    path, lines = sysadmin_logs._read_application_logs()

    assert path == log_path
    assert lines == ["line1", "line2"]


def test_read_application_logs_falls_back_to_buffer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    missing_path = tmp_path / "missing.log"
    monkeypatch.setenv("APP_LOG_PATH", str(missing_path))
    monkeypatch.setattr(sysadmin_logs, "APP_LOG_BUFFER", deque(["cached log"]))

    path, lines = sysadmin_logs._read_application_logs()

    assert path is None
    assert lines == ["cached log"]


def test_exception_helpers() -> None:
    error = ValueError("boom")

    assert error_alerts._exception_signature(error) == "ValueError:boom"
    assert error_alerts._exception_signature(None) == "unknown"

    formatted = error_alerts._format_exception_details(error)
    assert "ValueError" in formatted
    assert "boom" in formatted
    assert error_alerts._format_exception_details(None) == "No exception information available."


def test_error_alert_suppressed(monkeypatch: pytest.MonkeyPatch) -> None:
    times = iter(
        [
            100.0,
            101.0,
            100.0 + error_alerts.ERROR_ALERT_SUPPRESSION_SECONDS + 1,
        ]
    )
    monkeypatch.setattr(error_alerts.time, "monotonic", lambda: next(times))
    error_alerts._LAST_ERROR_ALERTS.clear()

    assert error_alerts._error_alert_suppressed("boom") is False
    assert error_alerts._error_alert_suppressed("boom") is True
    assert error_alerts._error_alert_suppressed("boom") is False


def test_summarize_update_for_alert() -> None:
    button_yes = SimpleNamespace(text="Yes", callback_data="yes")
    button_no = SimpleNamespace(text="No", callback_data="no")
    reply_markup = SimpleNamespace(inline_keyboard=[[button_yes, button_no]])
    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        message_id=456,
        reply_markup=reply_markup,
    )
    user = SimpleNamespace(id=42, username="alice")
    callback_query = SimpleNamespace(data="yes", from_user=user, message=message)
    update = SimpleNamespace(
        callback_query=callback_query,
        effective_user=user,
        effective_message=message,
    )

    summary = error_alerts._summarize_update_for_alert(update)

    assert "callback_data: yes" in summary
    assert "from_user: 42 (@alice)" in summary
    assert "chat_id=123" in summary
    assert "message_id=456" in summary
    assert '"text": "Yes"' in summary
    assert '"callback_data": "no"' in summary

    uk_translate = main.I18nManager(
        main.BotConfig(bot_token="token", enable_i18n=True)
    ).get_translator("uk")
    assert error_alerts._summarize_update_for_alert(None, uk_translate) == (
        "Зведення про оновлення: недоступне"
    )


@pytest.mark.anyio("asyncio")
async def test_application_error_wrapper_uses_sysadmin_language(tmp_path: Path) -> None:
    sysadmin_id = 77
    config = main.BotConfig(
        bot_token="token",
        sysadmins=[sysadmin_id],
        enable_i18n=True,
        default_language="en",
    )
    db = main.Database(path=tmp_path / "db.json")
    db.register_player(sysadmin_id, name="Сисадмін")
    db.set_player_language(sysadmin_id, "uk")
    send_message = AsyncMock()
    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": db,
                "i18n": main.I18nManager(config),
            }
        ),
        bot=SimpleNamespace(send_message=send_message),
        error=RuntimeError("boom"),
    )
    button = SimpleNamespace(text="Confirm", callback_data="confirm:42")
    reply_markup = SimpleNamespace(inline_keyboard=[[button]])
    message = SimpleNamespace(
        chat=SimpleNamespace(id=-100),
        message_id=7,
        reply_markup=reply_markup,
    )
    user = SimpleNamespace(id=42, username="alice")
    callback_query = SimpleNamespace(
        data="confirm:42",
        from_user=user,
        message=message,
    )
    update = SimpleNamespace(
        callback_query=callback_query,
        effective_user=user,
        effective_message=message,
    )
    error_alerts._LAST_ERROR_ALERTS.clear()

    await error_alerts.handle_application_error(update, context)

    assert send_message.await_args.kwargs["text"] == (
        "Сталася помилка\n\n"
        "Зведення про оновлення:\n"
        "callback_data: confirm:42\n"
        "from_user: 42 (@alice)\n"
        "message: chat_id=-100 message_id=7\n"
        'reply_markup: [[{"text": "Confirm", "callback_data": "confirm:42"}]]'
        "\n\nRuntimeError: boom"
    )


def test_keyboard_token_helpers() -> None:
    state = {}
    token_one = admin_common._register_keyboard_token(state, "admin:test", "alpha", prefix="x")
    token_two = admin_common._register_keyboard_token(state, "admin:test", "beta", prefix="x")

    assert token_one.startswith("x_")
    assert token_two.startswith("x_")
    assert token_one != token_two

    context = SimpleNamespace(user_data={"admin_state": state})
    assert admin_common._resolve_keyboard_token(context, "admin:test", token_two) == "beta"

    admin_common._reset_keyboard_tokens(state, "admin:test")
    assert admin_common._resolve_keyboard_token(context, "admin:test", token_two) is None


def test_paginate_clamps_pages() -> None:
    items = list(range(7))

    page_items, total_pages, current_page = telegram_common._paginate(items, page=-1, per_page=3)
    assert page_items == [0, 1, 2]
    assert total_pages == 3
    assert current_page == 0

    page_items, total_pages, current_page = telegram_common._paginate(items, page=5, per_page=3)
    assert page_items == [6]
    assert total_pages == 3
    assert current_page == 2

    page_items, total_pages, current_page = telegram_common._paginate([], page=0, per_page=3)
    assert page_items == []
    assert total_pages == 1
    assert current_page == 0


def test_parse_resource_changes() -> None:
    parsed = admin_decisions._parse_resource_changes("Oil: 1.5, steel:-2\nweird name: 3")

    assert parsed == {
        "resources": {"oil": 1, "steel": -2, "weird_name": 3},
        "globals": {},
    }
    assert admin_decisions._parse_resource_changes("global.tension: 2") == {
        "resources": {},
        "globals": {"tension": 2},
    }
    assert admin_decisions._parse_resource_changes("oil 2") is None
    assert admin_decisions._parse_resource_changes("money:not-a-number") is None
    assert admin_decisions._parse_resource_changes("global.tension:nope") is None
    assert admin_decisions._parse_resource_changes("") == {"resources": {}, "globals": {}}


def test_resource_cap_formatting_helpers() -> None:
    assert admin_economy._format_ratio_value(1.5) == "1.5"
    assert admin_economy._format_ratio_value(2) == "2"
    assert admin_economy._format_ratio_value("nope") == "?"

    line = admin_economy._resource_cap_summary_line(
        "oil",
        {"min": 0, "max": 100, "per_resource": {"steel": 1.5}},
        {"oil": "🛢️", "steel": "🔩"},
        _translate,
    )

    assert "🛢️" in line
    assert "min <code>0</code>" in line
    assert "max <code>100</code>" in line
    assert "ratios:" in line
    assert "🔩" in line
    assert "1.5" in line
