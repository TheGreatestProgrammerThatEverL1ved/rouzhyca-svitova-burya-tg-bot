"""Tracked player snapshot reproducibility and real offline My Country access."""
from copy import deepcopy
import importlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.domain.ownership import player_controls_country
from bot.i18n import I18nManager
from scripts.build_1910_players import ASSIGNMENTS, DESTINATION, INITIAL_OPERATORS, ROOT, SOURCE, build_populated_database
from telegram_html_assertions import assert_telegram_html

main = importlib.import_module("bot.main")


def test_populated_snapshot_reproduces_preserves_all_other_fields_and_reloads(tmp_path, monkeypatch):
    discovery = Mock(side_effect=AssertionError("Remote discovery forbidden"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discovery)
    source_bytes = SOURCE.read_bytes()
    artifact_bytes = DESTINATION.read_bytes()
    baseline = json.loads(source_bytes)
    populated = json.loads(artifact_bytes)
    assert build_populated_database() == populated == build_populated_database()
    assert artifact_bytes == (json.dumps(populated, ensure_ascii=False, indent=2) + "\n").encode()
    assert len(populated["players"]) == 33
    assert populated["admins"] == populated["sysadmins"] == [934702427, 5641868146, 1889552167]
    assert populated["admins"] == INITIAL_OPERATORS
    assert populated["settings"]["registration_password_required"] is False
    assert populated["settings"]["registration_password"] == ""
    assert sum(len(roster) for roster in ASSIGNMENTS.values()) == 33
    restored = deepcopy(populated)
    restored["players"] = {}
    for key in ("admins", "sysadmins"):
        restored[key] = baseline[key]
    for key in ("registration_password", "registration_password_required"):
        restored["settings"][key] = baseline["settings"][key]
    for country, record in restored["countries"].items():
        assert record["players"] == sorted(ASSIGNMENTS.get(country, ()))
        record["players"] = []
    assert restored == baseline
    path = tmp_path / "players.json"
    path.write_bytes(artifact_bytes)
    db = Database(path=path, remote_mirror=None)
    assert db.snapshot() == populated and path.read_bytes() == artifact_bytes
    for country, roster in ASSIGNMENTS.items():
        for user_id in roster:
            assert db.snapshot()["players"][str(user_id)] == {
                "user_id": user_id, "countries": [country], "registered": True,
                "language": baseline["settings"]["default_language"],
            }
            assert db.is_player_registered(user_id)
            assert db.get_player_countries(user_id) == [country]
            assert db.get_player_country(user_id) == country
            for candidate in populated["countries"]:
                assert player_controls_country(db.snapshot(), user_id, candidate) == (candidate == country)
    assert SOURCE.read_bytes() == source_bytes and DESTINATION.read_bytes() == artifact_bytes
    discovery.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_every_populated_player_can_open_actual_country_menu(tmp_path, language):
    raw = json.loads((ROOT / "config.json").read_text())
    raw.update(bot_token="123:offline", admins=[], sysadmins=[], registration_password=None,
               seed_players=[], default_language=language)
    config = BotConfig.parse_obj(raw)
    artifact_bytes = DESTINATION.read_bytes()
    path = tmp_path / "players.json"
    path.write_bytes(artifact_bytes)
    db = Database(path=path, remote_mirror=None)
    # Exercise stored per-player EN/UK preferences only in this temporary copy.
    with db.batch_update():
        for user_id in db.snapshot()["players"]:
            db.set_player_language(int(user_id), language)
    before = db.snapshot()
    persisted = path.read_bytes()
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config), "resource_emojis": {},
    }), user_data={})

    async def validate_edit(text, **kwargs):
        assert_telegram_html(text, limit=4096)
        for row in kwargs["reply_markup"].inline_keyboard:
            for button in row:
                assert len(button.callback_data.encode()) <= 64

    for country, roster in ASSIGNMENTS.items():
        for user_id in roster:
            context.user_data = {}
            query = SimpleNamespace(from_user=SimpleNamespace(id=user_id), data="menu:my_country",
                message=SimpleNamespace(message_id=1, chat=SimpleNamespace(id=user_id)),
                answer=AsyncMock(), edit_message_text=AsyncMock(side_effect=validate_edit))
            await main.handle_callback(SimpleNamespace(callback_query=query), context)
            label = context.application.bot_data["i18n"].translate(
                "countries", country, language=language, default=country)
            assert f"<b>{label}</b>" in query.edit_message_text.await_args.args[0]
            assert {flow["country"] for flow in context.user_data["player_country_flows"].values()} == {country}
            buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            assert any(button.text == context.application.bot_data["i18n"].translate(
                "country_view", "back_button", language=language) for row in buttons for button in row)
    assert db.snapshot() == before and path.read_bytes() == persisted
    assert DESTINATION.read_bytes() == artifact_bytes
