import pytest


R2_ENVIRONMENT_VARIABLES = (
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET",
    "R2_ENDPOINT_URL",
    "R2_REGION",
    "R2_PREFIX",
)


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def isolate_tests_from_developer_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in R2_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(variable, raising=False)

    monkeypatch.setattr("bot.config.load_dotenv", lambda: False)


@pytest.fixture(autouse=True)
def isolate_gameplay_audit_log(tmp_path, monkeypatch):
    from bot import logging_utils

    path = tmp_path / "audit.log"
    monkeypatch.setattr(logging_utils, "DEFAULT_AUDIT_LOG_PATH", path)
    monkeypatch.setattr("bot.telegram.sysadmin_logs.DEFAULT_AUDIT_LOG_PATH", path)
    logger = logging_utils.get_game_logger()
    previous_handlers = list(logger.handlers)
    previous_level, previous_propagate = logger.level, logger.propagate
    for handler in previous_handlers:
        logger.removeHandler(handler)
    yield
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        if handler not in previous_handlers:
            handler.close()
    for handler in previous_handlers:
        logger.addHandler(handler)
    logger.setLevel(previous_level)
    logger.propagate = previous_propagate
