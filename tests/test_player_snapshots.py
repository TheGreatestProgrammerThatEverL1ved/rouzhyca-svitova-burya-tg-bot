"""Reproducible snapshots, canonical ownership and representative country UI."""
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from bot.campaign_baseline import build_campaign_baseline
from bot.config import BotConfig, PlayerSeed
from bot.database import DEFAULT_DB, Database
from bot.telegram.auth import is_admin, is_sysadmin
from database_upload_support import (
    ADMIN, LANGUAGES, OPERATORS, OWNERS, assert_population, open_upload,
    populated_snapshot, snapshot_bytes, snapshot_config, upload, upload_env,
)
from test_private_chat_boundary import _update


def test_snapshot_generation_is_reproducible_sanitized_and_importable(tmp_path, monkeypatch):
    discovery = Mock(side_effect=AssertionError("Remote discovery forbidden"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discovery)
    config = snapshot_config()
    # A dirty in-memory bootstrap copy must be sanitized without altering it.
    config.seed_players = [PlayerSeed(user_id=777)]
    before = config.dict()
    generated = build_campaign_baseline(config)
    assert generated == build_campaign_baseline(config)
    assert config.dict() == before
    assert generated["admins"] == generated["sysadmins"] == []
    assert generated["players"] == {} and all(not c["players"] for c in generated["countries"].values())
    assert generated["settings"]["registration_password"] == ""
    for field in ("event_facts", "trigger_occurrences", "resolutions", "trades", "completed_trades",
                  "control_decision_history", "sequence", "global_variables", "event_fact_coverage"):
        assert generated[field] == DEFAULT_DB[field], field
    assert generated["countries"]["Alpha"]["resources"]["oil"] == 3
    progress = generated["trigger_counter_progress"]["counter"]
    assert progress["total"] == progress["remainder"] == 0 and progress["move"] is None
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(generated), encoding="utf-8")
    content = path.read_bytes()
    db = Database(path=path, remote_mirror=None)
    assert db.snapshot() == generated and path.read_bytes() == content
    target = Database(path=tmp_path / "import.json", remote_mirror=None)
    target.replace_data(generated)
    assert Database(path=target.path, remote_mirror=None).snapshot() == generated
    discovery.assert_not_called()


def test_population_is_canonical_preserves_gameplay_roles_and_reloads(tmp_path):
    path = tmp_path / "population.json"
    state = populated_snapshot(path)
    content = path.read_bytes()
    second = tmp_path / "second.json"
    assert populated_snapshot(second) == state and second.read_bytes() == content
    db = Database(path=path, remote_mirror=None)
    assert db.snapshot() == state and path.read_bytes() == content
    assert_population(db, OWNERS, LANGUAGES)
    assert state["admins"] == [ADMIN] and state["sysadmins"] == list(OPERATORS)
    config = BotConfig(bot_token="offline", admins=[], sysadmins=[])
    assert is_admin(ADMIN, config, db) and not is_sysadmin(ADMIN, config, db)
    for actor in OPERATORS:
        assert is_admin(actor, config, db) and is_sysadmin(actor, config, db)
    for actor in OWNERS:
        assert not is_admin(actor, config, db) and not is_sysadmin(actor, config, db)
    assert db.get_registration_password() == "" and not db.get_registration_password_required()
    baseline = build_campaign_baseline(snapshot_config())
    restored = deepcopy(state)
    for field in ("players", "admins", "sysadmins"):
        restored[field] = baseline[field]
    for field in ("registration_password", "registration_password_required"):
        restored["settings"][field] = baseline["settings"][field]
    for record in restored["countries"].values():
        record["players"] = []
    assert restored == baseline


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_single_and_multiple_country_menus_respect_preferences_and_ownership(upload_env, language):
    env = upload_env
    await open_upload(env)
    await upload(env)
    db = env.db
    with db.batch_update():
        for actor in (11, 12):
            db.set_player_language(actor, language)
    before, content = db.snapshot(), db.path.read_bytes()
    translate = env.manager.runtime.i18n.get_translator(language)
    # One single-country screen and one two-country selector, through real routing.
    await env.app.process_update(_update(env.app, actor=12, callback="menu:my_country"))
    response = env.transport["edit_message_text"].await_args.kwargs
    assert "<b>Alpha</b>" in response["text"]
    assert {flow["country"] for flow in env.app.user_data[12]["player_country_flows"].values()} == {"Alpha"}
    assert any(button.text == translate("country_view", "back_button")
               for row in response["reply_markup"].inline_keyboard for button in row)
    await env.app.process_update(_update(env.app, actor=11, callback="menu:my_country"))
    response = env.transport["edit_message_text"].await_args.kwargs
    assert response["text"] == translate("country_view", "choose_country")
    buttons = [button for row in response["reply_markup"].inline_keyboard for button in row]
    assert [button.text for button in buttons[:-1]] == ["Alpha", "Beta"]
    await env.app.process_update(_update(env.app, actor=11, callback=buttons[1].callback_data))
    assert "<b>Beta</b>" in env.transport["edit_message_text"].await_args.kwargs["text"]
    assert any(flow["country"] == "Beta" for flow in env.app.user_data[11]["player_country_flows"].values())
    assert db.snapshot() == before and db.path.read_bytes() == content
