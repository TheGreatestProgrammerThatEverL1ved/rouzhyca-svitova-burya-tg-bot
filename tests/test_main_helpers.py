import importlib
import logging
import sys
import traceback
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

    signature = error_alerts._exception_signature(error)
    assert signature.startswith("ValueError:")
    assert "boom" not in signature
    assert signature == error_alerts._exception_signature(ValueError("boom"))
    assert signature != error_alerts._exception_signature(ValueError("other"))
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

    assert "callback: [route omitted] (bytes=3; payload omitted)" in summary
    assert "user_id=42" in summary
    assert "alice" not in summary
    assert "chat_id=123" in summary
    assert "message_id=456" in summary
    assert "rows=1 buttons=2 matched=1:1" in summary
    assert '"position": "1:2"' in summary
    assert "Yes" not in summary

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
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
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

    alert = send_message.await_args.kwargs["text"]
    assert alert.startswith("Сталася помилка\n\nЗведення про оновлення:")
    assert "user_id=42 chat_id=-100 message_id=7" in alert
    assert "buttons=1 matched=1:1" in alert
    assert alert.endswith("RuntimeError: boom")
    assert "confirm:42" not in alert
    assert "Confirm" not in alert
    assert "alice" not in alert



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


# Error diagnostics use synthetic stacks and fake transports only.
def _diagnostic_error(error=None, *, deep=False):
    error = error or ValueError("actionable failure at the tail")
    namespace = {"failure": error}
    exec(compile("def failure_site():\n    raise failure\n", "/framework/failure_site.py", "exec"), namespace)
    next_call = namespace["failure_site"]
    count = 70 if deep else 1
    for index in range(count):
        name = f"framework_{index}"
        # This app frame is deliberately followed by many framework frames.
        filename = str(PROJECT_ROOT / "bot" / "application" / "actionable.py") if index == 30 else f"/framework/dispatch_{index}.py"
        scope = {"next_call": next_call}
        exec(compile(f"def {name}():\n    return next_call()\n", filename, "exec"), scope)
        next_call = scope[name]
    try:
        next_call()
    except Exception as caught:
        return caught
    raise AssertionError("synthetic failure did not raise")


def _diagnostic_context(tmp_path, error, *, language="en", sysadmins=(77,)):
    config = main.BotConfig(bot_token="test-bot-credential", sysadmins=list(sysadmins), enable_i18n=True)
    db = main.Database(path=tmp_path / "diagnostic.json", remote_mirror=None)
    for recipient in sysadmins:
        db.register_player(recipient, name="Operator")
        db.set_player_language(recipient, language)
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={"config": config, "db": db, "i18n": main.I18nManager(config)}),
        bot=SimpleNamespace(send_message=AsyncMock()), error=error,
    )


def _diagnostic_update(*, text=None, callback="admin:control_decisions:opaque-private-suffix", rows=1):
    button = SimpleNamespace(text="private button label", callback_data=callback)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=-100), message_id=123, text=text,
        caption="private caption", reply_markup=SimpleNamespace(inline_keyboard=[[button] * 8 for _ in range(rows)]),
    )
    user = SimpleNamespace(id=42, username="private_username")
    return SimpleNamespace(
        effective_message=message, effective_user=user,
        callback_query=SimpleNamespace(data=callback, from_user=user, message=message),
    )


@pytest.mark.parametrize("deep", [False, True])
def test_exception_frames_and_tail_are_preserved(deep):
    error = _diagnostic_error(deep=deep)
    full = error_alerts._format_exception_details(error)
    alert = error_alerts._format_exception_details(error, limit=2400)
    assert "ValueError: actionable failure at the tail" in alert
    assert 'in failure_site' in alert
    assert 'Traceback (most recent call last)' in full
    if deep:
        assert 'in framework_30' in alert  # bot frame, despite a long framework tail
        assert 'in framework_69' not in alert
        assert '[diagnostic details omitted]' in alert
        # No server-side stack truncation, including frames omitted from the alert.
        assert all(f'in framework_{i}\n' in full for i in range(70))
    else:
        assert "diagnostic details omitted" not in alert
    assert len(alert.encode("utf-16-le")) // 2 <= 2400


@pytest.mark.parametrize("explicit", [True, False])
@pytest.mark.parametrize("long", [True, False])
def test_exception_chain_keeps_failure_and_cause(explicit, long):
    try:
        try:
            raise _diagnostic_error(KeyError("root cause"), deep=long)
        except KeyError as cause:
            if explicit:
                raise RuntimeError("outer failure " + "x" * (5000 if long else 1)) from cause
            raise RuntimeError("outer failure " + "x" * (5000 if long else 1))
    except RuntimeError as error:
        full = error_alerts._format_exception_details(error)
        alert = error_alerts._format_exception_details(error, limit=2400)
    assert "RuntimeError: outer failure" in alert
    assert "KeyError: 'root cause'" in alert
    assert "direct cause" in full if explicit else "During handling" in full
    if long:
        assert "Caused by:" in alert if explicit else "During handling of:" in alert
        assert "in framework_30" in alert
        assert "omitted" in alert
    assert len(alert.encode("utf-16-le")) // 2 <= 2400


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("kind", ["timeout", "network", "rate", "value", "builtin_timeout", "bad_request", "programming", "wrapped"])
async def test_application_error_classification_context_and_logging(tmp_path, caplog, language, kind):
    from telegram.error import BadRequest, NetworkError, RetryAfter, TimedOut
    failures = {
        "timeout": TimedOut(), "network": NetworkError("connection reset"),
        "rate": RetryAfter(12), "value": ValueError("calculation timeout"),
        "builtin_timeout": TimeoutError("compute deadline"), "bad_request": BadRequest("invalid callback"),
        "programming": AttributeError("missing calculation field"), "wrapped": RuntimeError("business failure"),
    }
    error = _diagnostic_error(failures[kind], deep=True)
    if kind == "wrapped":
        error.__cause__ = TimedOut()
    context = _diagnostic_context(tmp_path, error, language=language)
    update = _diagnostic_update()
    error_alerts._LAST_ERROR_ALERTS.clear()
    with caplog.at_level(logging.ERROR):
        # The exception was caught earlier: no active except block here.
        await error_alerts.handle_application_error(update, context)
    alert = context.bot.send_message.await_args.kwargs["text"]
    assert ("There's an error" if language == "en" else "Сталася помилка") in alert
    assert ("Update summary:" if language == "en" else "Зведення про оновлення:") in alert
    assert "user_id=42 chat_id=-100 message_id=123" in alert
    assert "admin:control_decisions" in alert
    assert "matched=1:1,1:2,1:3,1:4" in alert
    assert type(error).__name__ + ":" in alert
    assert "private" not in alert
    assert len(alert.encode("utf-16-le")) // 2 <= 4096
    if kind in {"timeout", "network", "rate"}:
        assert "File " not in alert
        assert "Traceback" not in alert
        assert "framework_30" not in alert
        assert ("may be incomplete" if language == "en" else "могло бути не завершено") in alert
    else:
        assert "framework_30" in alert
        assert "failure_site" in alert
    assert "Traceback (most recent call last)" in caplog.text
    assert 'in framework_69' in caplog.text
    assert type(error).__name__ + ":" in caplog.text
    assert "NoneType: None" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("separator", [" ", "\t"])
async def test_error_alerts_redact_credentials_input_and_source(tmp_path, monkeypatch, caplog, separator):
    from urllib.parse import quote
    from bot.telegram.sysadmin_logs import _BufferingLogHandler
    from bot.telegram.error_diagnostics import DiagnosticRedactor
    secret = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789"
    password = "unlabelled stored password"
    input_text = f"/password{separator}wrong submitted credential"
    update = _diagnostic_update(text=input_text)
    context = _diagnostic_context(tmp_path, None)
    context.application.bot_data["db"].set_registration_password(password)
    monkeypatch.setenv("G2_API_KEY", " environment-credential ")
    payload = "\n".join([
        secret, password, input_text, "wrong submitted credential", "private caption", "private button label",
        update.callback_query.data, "test-bot-credential", "environment-credential",
        quote(password), "https://user:pass@example.test/path?secret=private-query",
        "password='multi word unknown credential'", 'secret="another unknown credential"',
        "Authorization: Bearer unknown-bearer", "api_key=unknown-key",
    ])
    scope = {}
    # Literal source must never be rendered, even if the message itself is safe.
    source = "def literal_failure():\n    raise ValueError('literal source credential')\n"
    source_path = tmp_path / "literal.py"
    source_path.write_text(source)
    exec(compile(source, str(source_path), "exec"), scope)
    try:
        scope["literal_failure"]()
    except ValueError as error:
        error.args = (payload,)
        context.error = error
    assert "raise ValueError('literal source credential')" in "".join(traceback.format_exception(context.error))
    buffer = deque()
    handler = _BufferingLogHandler(buffer)
    logging.getLogger().addHandler(handler)
    error_alerts._LAST_ERROR_ALERTS.clear()
    try:
        await error_alerts.handle_application_error(update, context)
    finally:
        logging.getLogger().removeHandler(handler)
    alert = context.bot.send_message.await_args.kwargs["text"]
    combined = alert + caplog.text + "\n".join(buffer)
    for private in [secret, password, input_text, "wrong submitted credential", "private caption",
                    "private button label", "opaque-private-suffix", "private_username", "test-bot-credential",
                    "environment-credential", quote(password), "user:pass", "private-query",
                    "multi word unknown credential", "another unknown credential", "unknown-bearer",
                    "unknown-key", "literal source credential"]:
        assert private not in combined
    assert "ValueError:" in combined
    assert "literal_failure" in combined
    assert "[REDACTED]" in combined
    assert '"text"' not in combined
    assert DiagnosticRedactor()('redis://name:password@host/0') == '[REDACTED_URL]'
    assert all("opaque-private-suffix" not in key for key in error_alerts._LAST_ERROR_ALERTS)


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_oversized_emoji_keyboard_callback_and_exception_stay_bounded(tmp_path, language):
    update = _diagnostic_update(callback="admin:control_decisions:" + "🔒" * 8000, rows=200)
    error = _diagnostic_error(ValueError("message beginning " + "🔥" * 12000 + " actionable ending"), deep=True)
    context = _diagnostic_context(tmp_path, error, language=language)
    error_alerts._LAST_ERROR_ALERTS.clear()
    await error_alerts.handle_application_error(update, context)
    alert = context.bot.send_message.await_args.kwargs["text"]
    assert "user_id=42 chat_id=-100 message_id=123" in alert
    assert "rows=200 buttons=1600" in alert
    assert "ValueError: message beginning" in alert
    assert "actionable ending" in alert
    assert "framework_30" in alert
    assert "failure_site" in alert
    assert ("details omitted" if language == "en" else "частину діагностики пропущено") in alert
    assert "🔒" not in alert
    assert len(alert.encode("utf-16-le")) // 2 <= 4000


@pytest.mark.anyio("asyncio")
async def test_duplicates_still_log_and_only_alert_sysadmins(tmp_path, caplog, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(error_alerts.time, "monotonic", lambda: clock[0])
    context = _diagnostic_context(tmp_path, _diagnostic_error(), sysadmins=(77, 78))
    context.application.bot_data["config"].admins = [99]
    error_alerts._LAST_ERROR_ALERTS.clear()
    for _ in range(2):
        await error_alerts.handle_application_error(None, context)
    assert {call.kwargs['chat_id'] for call in context.bot.send_message.await_args_list} == {77, 78}
    assert context.bot.send_message.await_count == 2
    assert caplog.text.count("Unhandled application exception") == 2
    clock[0] += error_alerts.ERROR_ALERT_SUPPRESSION_SECONDS + 1
    await error_alerts.handle_application_error(None, context)
    assert context.bot.send_message.await_count == 4


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("failure_scope", ["all", "partial", "wrapper"])
async def test_error_alert_send_failures_are_sanitized_and_recover(tmp_path, caplog, monkeypatch, failure_scope):
    from telegram.error import NetworkError
    context = _diagnostic_context(tmp_path, _diagnostic_error(), sysadmins=(77, 78))
    update = _diagnostic_update(text="sensitive submitted input")
    failure = NetworkError("send failed https://token:credential@example.test/ sensitive submitted input")
    real_alert = error_alerts._alert_sysadmins
    if failure_scope == "wrapper":
        monkeypatch.setattr(error_alerts, "_alert_sysadmins", AsyncMock(side_effect=failure))
    elif failure_scope == "partial":
        context.bot.send_message.side_effect = [failure, None]
    else:
        context.bot.send_message.side_effect = failure
    error_alerts._LAST_ERROR_ALERTS.clear()
    await error_alerts.handle_application_error(update, context)
    assert "token:credential" not in caplog.text
    assert "sensitive submitted input" not in caplog.text
    assert "NetworkError: send failed" in caplog.text
    assert "Failed to" in caplog.text
    assert bool(error_alerts._LAST_ERROR_ALERTS) == (failure_scope == "partial")
    monkeypatch.setattr(error_alerts, "_alert_sysadmins", real_alert)
    context.bot.send_message.reset_mock(side_effect=True)
    await error_alerts.handle_application_error(update, context)
    assert context.bot.send_message.await_count == (0 if failure_scope == "partial" else 2)


@pytest.mark.anyio("asyncio")
async def test_benign_not_modified_stays_quiet(tmp_path, caplog):
    from telegram.error import BadRequest
    context = _diagnostic_context(tmp_path, BadRequest("Message is not modified"))
    error_alerts._LAST_ERROR_ALERTS.clear()
    with caplog.at_level(logging.INFO):
        await error_alerts.handle_application_error(_diagnostic_update(), context)
    context.bot.send_message.assert_not_awaited()
    assert "Ignoring BadRequest" in caplog.text
    assert "Traceback" not in caplog.text
    assert not error_alerts._LAST_ERROR_ALERTS


@pytest.mark.anyio("asyncio")
async def test_message_input_context_without_callback_excludes_draft(tmp_path):
    update = _diagnostic_update(text="private draft input")
    update.callback_query = None
    update.effective_message.reply_markup = None
    context = _diagnostic_context(tmp_path, ValueError("private draft input"))
    context.user_data = {
        "menu_history": ["main", "sysadmin:change_password:private-menu-suffix"],
        "awaiting_input": {"flow": "sysadmin", "handler": "registration_password", "draft": "private draft input"},
        "sysadmin_state": {"new_password": "private draft password"},
    }
    error_alerts._LAST_ERROR_ALERTS.clear()
    await error_alerts.handle_application_error(update, context)
    alert = context.bot.send_message.await_args.kwargs["text"]
    assert "user_id=42 chat_id=-100 message_id=123" in alert
    assert "menu: sysadmin:change_password" in alert
    assert "input_flow=sysadmin" in alert
    assert "private" not in alert
    assert "callback: -" in alert


def test_chains_beyond_alert_budget_and_suppressed_context():
    error = ValueError("oldest diagnostic")
    for index in range(8):
        outer = RuntimeError(f"layer {index} " + "x" * 1500)
        outer.__cause__ = error
        error = outer
    full = error_alerts._format_exception_details(error)
    alert = error_alerts._format_exception_details(error, limit=2400)
    assert "RuntimeError: layer 7" in alert
    assert "RuntimeError: layer 6" in alert
    assert "oldest diagnostic" not in alert
    assert "oldest diagnostic" in full
    assert "diagnostic details omitted" in alert
    assert len(alert.encode("utf-16-le")) // 2 <= 2400
    error.__cause__ = None
    error.__context__ = ValueError("suppressed context")
    error.__suppress_context__ = True
    assert "suppressed context" not in error_alerts._format_exception_details(error)


def test_selected_button_outside_keyboard_sample_and_hostile_routes():
    update = _diagnostic_update(callback="password=private-credential", rows=30)
    for row in update.effective_message.reply_markup.inline_keyboard:
        row[:] = [SimpleNamespace(text="secret label", callback_data="other-private-payload")]
    update.effective_message.reply_markup.inline_keyboard[-1] = [
        SimpleNamespace(text="selected secret label", callback_data=update.callback_query.data),
    ]
    summary = error_alerts._summarize_update_for_alert(update)
    assert "rows=30 buttons=30 matched=30:1" in summary
    assert "[route omitted]" in summary
    assert "private" not in summary
    assert "secret label" not in summary
    assert "additional context omitted" in summary
    assert len(summary.encode("utf-16-le")) // 2 <= 1200


@pytest.mark.anyio("asyncio")
async def test_absent_sysadmins_does_not_suppress_future_alert(tmp_path):
    context = _diagnostic_context(tmp_path, ValueError("operator unavailable"), sysadmins=())
    error_alerts._LAST_ERROR_ALERTS.clear()
    await error_alerts.handle_application_error(None, context)
    context.bot.send_message.assert_not_awaited()
    assert not error_alerts._LAST_ERROR_ALERTS
    context.application.bot_data['config'].sysadmins = [77]
    await error_alerts.handle_application_error(None, context)
    context.bot.send_message.assert_awaited_once()
