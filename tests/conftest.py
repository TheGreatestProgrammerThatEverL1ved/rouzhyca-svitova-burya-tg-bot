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
