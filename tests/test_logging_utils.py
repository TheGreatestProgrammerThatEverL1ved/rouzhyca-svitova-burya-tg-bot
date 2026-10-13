import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot import logging_utils


def test_default_gameplay_logger_writes_only_to_the_isolated_test_path(tmp_path):
    logger = logging_utils.configure_game_logger()
    handler = next(handler for handler in logger.handlers
                   if isinstance(handler, logging_utils.RotatingFileHandler))
    assert handler.baseFilename == str(tmp_path / "audit.log")
    logging_utils.log_game_event("isolated-test", logger=logger)
    payload = json.loads((tmp_path / "audit.log").read_text())
    assert payload["action"] == "isolated-test"


def test_structured_audit_formatter_renders_stable_json():
    formatter = logging_utils.StructuredAuditFormatter()
    record = logging.LogRecord(
        name="bot.gameplay",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="attack",
        args=(),
        exc_info=None,
    )
    record.created = 0
    record.event = {"action": "battle", "actor": {"type": "player"}}

    rendered = formatter.format(record)
    payload = json.loads(rendered)

    assert payload["action"] == "battle"
    assert payload["actor"] == {"type": "player"}
    assert payload["timestamp"] == "1970-01-01T00:00:00Z"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "bot.gameplay"

    expected = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    assert rendered == expected


def test_structured_audit_formatter_falls_back_to_message():
    formatter = logging_utils.StructuredAuditFormatter()
    record = logging.LogRecord(
        name="bot.gameplay",
        level=logging.WARNING,
        pathname=__file__,
        lineno=20,
        msg="warning",
        args=(),
        exc_info=None,
    )
    record.created = 0

    payload = json.loads(formatter.format(record))

    assert payload["message"] == "warning"
    assert payload["action"] == "warning"
    assert payload["level"] == "WARNING"


def test_configure_game_logger_attaches_rotating_handler(tmp_path, monkeypatch):
    monkeypatch.setattr(logging_utils.R2Storage, "from_env", mock.Mock(return_value=None))

    logger = logging.getLogger("test.audit")
    logger.handlers.clear()
    logger.setLevel(logging.WARNING)

    log_path = tmp_path / "audit.log"
    configured = logging_utils.configure_game_logger(log_path=log_path, logger=logger)

    assert configured is logger
    assert logger.level == logging.INFO
    assert logger.propagate is False
    assert any(
        isinstance(handler, logging_utils.RotatingFileHandler)
        and handler.baseFilename == str(log_path)
        for handler in logger.handlers
    )
    assert all(handler.level == logging.INFO for handler in logger.handlers)


def test_configure_game_logger_mirrors_to_audit_key(tmp_path):
    storage = mock.Mock()
    uploads = []

    def upload(path, key):
        uploads.append((path.read_text(encoding="utf-8"), key))
        return True

    storage.upload_file.side_effect = upload
    logger = logging.getLogger("test.remote-audit")
    logger.handlers.clear()
    log_path = tmp_path / "audit.log"

    logging_utils.configure_game_logger(
        log_path=log_path,
        logger=logger,
        remote_mirror=storage,
        upload_interval_seconds=1,
    )
    logger.info("event")

    handler = next(
        handler
        for handler in logger.handlers
        if isinstance(handler, logging_utils.R2LogHandler)
    )
    assert handler.wait_for_remote(1)
    assert uploads[0][1] == logging_utils.R2_AUDIT_LOG_KEY
    assert json.loads(uploads[0][0])["message"] == "event"
    assert handler.shutdown_remote(1)


def test_actor_helpers_return_consistent_structures():
    user = SimpleNamespace(
        id=1,
        username="player",
        full_name="Player One",
        first_name="Player",
        last_name="One",
        is_bot=False,
    )

    actor = logging_utils.actor_from_user(user)

    assert actor == {
        "type": "player",
        "id": 1,
        "username": "player",
        "full_name": "Player One",
        "first_name": "Player",
        "last_name": "One",
        "is_bot": False,
    }
    assert logging_utils.actor_from_user(None) == {"type": "player"}
    assert logging_utils.system_actor("scheduler") == {"type": "system", "source": "scheduler"}


def test_log_game_event_populates_extra_fields():
    logger = mock.Mock()

    logging_utils.log_game_event(
        "upgrade",
        actor={"type": "player", "id": 3},
        target_country="Alpha",
        resources_before={"gold": 1},
        resources_after={"gold": 2},
        metadata={"note": "ok"},
        timestamp=0,
        logger=logger,
    )

    logger.info.assert_called_once()
    args, kwargs = logger.info.call_args
    assert args == ("upgrade",)
    payload = kwargs["extra"]["event"]

    assert payload == {
        "action": "upgrade",
        "timestamp": "1970-01-01T00:00:00Z",
        "actor": {"type": "player", "id": 3},
        "target_country": "Alpha",
        "resources_before": {"gold": 1},
        "resources_after": {"gold": 2},
        "metadata": {"note": "ok", "database_mode": "normal"},
    }


def test_normalise_helpers_sanitize_nested_values():
    class Weird:
        def __str__(self):
            return "weird"

    values = {
        1: True,
        "nested": {"count": 2, "flags": (False, True)},
        "items": ["a", 3.5],
        "weird": Weird(),
    }

    normalised = logging_utils._normalise_mapping(values)

    assert normalised == {
        "1": True,
        "nested": {"count": 2, "flags": [False, True]},
        "items": ["a", 3.5],
        "weird": "weird",
    }


def test_isoformat_returns_iso_and_handles_none():
    assert logging_utils._isoformat(0) == "1970-01-01T00:00:00Z"

    generated = logging_utils._isoformat(None)
    assert generated.endswith("Z")
