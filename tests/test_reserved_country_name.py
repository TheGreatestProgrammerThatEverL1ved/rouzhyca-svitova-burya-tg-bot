"""The war-only participant label cannot become a playable country."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from bot.application import MoveService
from bot.config import BotConfig, CountryConfig, PlayerSeed, load_config
from bot.database import Database, initialise_from_config
from bot.domain.state_changes import country_at_war
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.domain.wars import NON_PLAYER_COUNTRY, ReservedCountryNameError
from bot.i18n import I18nManager
from bot.telegram.admin_countries import _admin_create_country, _handle_custom_country_input


def _country(name: str) -> dict:
    return {"name": name, "resources": {"happiness": 30}, "players": []}


@pytest.mark.parametrize("key, record_name", [
    (NON_PLAYER_COUNTRY, NON_PLAYER_COUNTRY),
    ("non-player country", "non-player country"),
    ("A", " NON-PLAYER COUNTRY "),
])
def test_database_rejects_reserved_country_creation(tmp_path, key, record_name):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    before = db.snapshot()
    with pytest.raises(ReservedCountryNameError, match="reserved as a war participant"):
        db.create_country(key, _country(record_name))
    assert db.snapshot() == before
    db.create_country("A", _country("A"))
    assert "A" in db.snapshot()["countries"]


def test_direct_state_write_and_replace_cannot_bypass_reservation(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", _country("A"))
    before = db.snapshot()
    before_bytes = db.path.read_bytes()
    with pytest.raises(ReservedCountryNameError):
        db.commit(lambda state: state["countries"].update({"non-player country": _country("A")}))
    conflicting = db.snapshot()
    conflicting["countries"]["A"]["name"] = NON_PLAYER_COUNTRY
    with pytest.raises(ReservedCountryNameError):
        db.replace_data(conflicting)
    assert db.snapshot() == before
    assert db.path.read_bytes() == before_bytes


@pytest.mark.parametrize("key, record_name", [
    (NON_PLAYER_COUNTRY, NON_PLAYER_COUNTRY),
    ("non-player country", "non-player country"),
    ("A", "NON-PLAYER COUNTRY"),
])
def test_persisted_country_collision_fails_load_without_rewrite(tmp_path, key, record_name):
    path = tmp_path / "database.json"
    db = Database(path=path, remote_mirror=None)
    db.create_country("A", _country("A"))
    state = db.snapshot()
    state["countries"][key] = _country(record_name)
    path.write_text(json.dumps(state), encoding="utf-8")
    before_bytes = path.read_bytes()
    with pytest.raises(ReservedCountryNameError, match="not a playable country"):
        Database(path=path, remote_mirror=None)
    assert path.read_bytes() == before_bytes


@pytest.mark.parametrize("candidate", [NON_PLAYER_COUNTRY, "non-player country"])
def test_config_templates_and_seed_references_reject_reserved_name(candidate):
    with pytest.raises(ValidationError, match="reserved as a war participant"):
        CountryConfig(name=candidate, flag="🏳️", resources={"money": 1})
    with pytest.raises(ValidationError, match="reserved as a war participant"):
        BotConfig(bot_token="token", seed_countries=[candidate])
    with pytest.raises(ValidationError, match="reserved as a war participant"):
        PlayerSeed(user_id=1, countries=[candidate])
    with pytest.raises(ValidationError, match="reserved as a war participant"):
        PlayerSeed(user_id=1, country=candidate)


@pytest.mark.parametrize("payload", [
    {"countries": [{"name": NON_PLAYER_COUNTRY, "flag": "🏳️", "resources": {}}]},
    {"seed_countries": ["non-player country"]},
    {"seed_players": [{"user_id": 1, "country": NON_PLAYER_COUNTRY}]},
])
def test_config_file_with_reserved_name_fails_without_default_replacement(tmp_path, monkeypatch, payload):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    original = path.read_bytes()
    monkeypatch.setenv("BOT_TOKEN", "token")
    with pytest.raises(ReservedCountryNameError):
        load_config(path)
    assert path.read_bytes() == original


def test_bootstrap_preflight_rejects_mutated_config_before_any_write(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", _country("A"))
    config = BotConfig(bot_token="token", countries=[
        CountryConfig(name="B", flag="🏳️", resources={"money": 1}),
    ], seed_countries=["B"])
    config.countries[0].name = "non-player country"
    config.seed_countries[0] = "non-player country"
    before = db.path.read_bytes()
    with pytest.raises(ReservedCountryNameError):
        initialise_from_config(config, db)
    assert db.path.read_bytes() == before
    assert set(db.snapshot()["countries"]) == {"A"}


def _admin_context(db: Database, language: str):
    config = BotConfig(bot_token="token", admins=[100], enable_i18n=True,
                       default_language=language)
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={
            "config": config, "db": db, "i18n": I18nManager(config),
        }),
        user_data={}, bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )
    return config, context, I18nManager(config).get_translator(language)


def _admin_message(text: str):
    user = SimpleNamespace(id=100, full_name="Admin", username=None)
    message = SimpleNamespace(text=text, entities=None, caption_entities=None,
                              from_user=user, reply_text=AsyncMock())
    return SimpleNamespace(message=message, effective_user=user)


@pytest.mark.anyio
@pytest.mark.parametrize("language, fragment", [
    ("en", "reserved for war participation"),
    ("uk", "зарезервовано для учасника війни"),
])
async def test_admin_custom_creation_rejects_reserved_name_in_both_languages(
    tmp_path, language, fragment,
):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    config, context, translate = _admin_context(db, language)
    state = {"flow": "create_country", "custom_stage": "name", "custom_data": {}}
    context.user_data["admin_state"] = state
    update = _admin_message(" non-player country ")
    await _handle_custom_country_input(update, context, state, translate, config, db)
    assert fragment in update.message.reply_text.await_args.args[0]
    assert state["custom_stage"] == "name"
    assert db.snapshot()["countries"] == {}

    state.update(custom_stage="flag", custom_data={"name": NON_PLAYER_COUNTRY})
    update = _admin_message("🏳️")
    await _handle_custom_country_input(update, context, state, translate, config, db)
    assert fragment in update.message.reply_text.await_args.args[0]
    assert state["custom_stage"] == "name"
    assert db.snapshot()["countries"] == {}


@pytest.mark.anyio
async def test_admin_mutated_template_rejects_reserved_name_cleanly(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    config, context, _ = _admin_context(db, "en")
    config.countries.append(CountryConfig(name="B", flag="🏳️", resources={"money": 1}))
    config.countries[0].name = NON_PLAYER_COUNTRY
    query = SimpleNamespace(from_user=SimpleNamespace(id=100),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    await _admin_create_country(query, [], context, config, db)
    token = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data.split(":")[-1]
    await _admin_create_country(query, ["template", token], context, config, db)
    assert "reserved for war participation" in query.answer.await_args.args[0]
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot()["countries"] == {}


def test_non_player_war_predicates_and_penalty_remain_intact(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", _country("A"))
    war = db.start_war("A", NON_PLAYER_COUNTRY)
    assert war["id"] == "war 0"
    assert set(db.snapshot()["countries"]) == {"A"}
    assert country_at_war(db.snapshot(), "A", "non-player country")
    assert evaluate_tree(
        {"war": {"country": "acting", "with": {"fixed": NON_PLAYER_COUNTRY}}},
        db.snapshot(), EvaluationContext("A", 1),
    ) is True
    for move in (1, 2, 3):
        MoveService(db).progress(caps={}, expected_move=move)
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 23
    assert db.snapshot()["long_war_penalty_receipts"]["4"] == ["A"]
    assert set(db.snapshot()["countries"]) == {"A"}
