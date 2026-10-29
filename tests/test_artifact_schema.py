"""Real configuration and populated-artifact import smokes."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from bot.config import load_config
from bot.database import Database, initialise_from_config
from bot.telegram.auth import is_admin, is_sysadmin
from database_upload_support import (
    assert_population, expected_import, open_upload, prepare_modes, snapshot_bytes,
    stored, upload, upload_env,
)
from scripts.build_1910_players import (
    DESTINATION, INITIAL_OPERATORS, REGULAR_ADMINS, SOURCE, build_populated_database,
)
from test_private_chat_boundary import _update

ROOT = Path(__file__).resolve().parents[1]


def test_real_configuration_import_is_pristine_idempotent_and_durable(tmp_path, monkeypatch):
    path = tmp_path / 'config.json'
    path.write_bytes((ROOT / 'config.json').read_bytes())
    for name in ('ADMIN_IDS', 'SYSADMIN_IDS', 'REGISTRATION_PASSWORD'):
        monkeypatch.setenv(name, '')
    monkeypatch.setenv('BOT_TOKEN', 'offline-test')
    config = load_config(path)
    db = Database(path=tmp_path / 'import.json', remote_mirror=None)
    assert initialise_from_config(config, db) == 'applied'
    state, disk = db.snapshot(), db.path.read_bytes()
    bundle = config.campaign_bootstrap
    assert set(state['countries']) == {c.name for c in bundle.countries}
    assert state['control_decisions'] and state['spirits'] and state['trigger_definitions']
    assert state['campaign_bootstrap_receipt'] == {'dataset_id': bundle.dataset_id}
    assert state['players'] == {} and state['admins'] == state['sysadmins'] == []
    assert all(c['players'] == [] for c in state['countries'].values())
    assert state['event_facts'] == state['trigger_occurrences'] == state['resolutions'] == {}
    assert state['control_decision_history']['uses'] == []
    assert state['global_variables']['move_number'] == 1
    restored = Database(path=db.path, remote_mirror=None)
    assert initialise_from_config(load_config(path), restored) == 'already_applied'
    assert restored.snapshot() == state and db.path.read_bytes() == disk
    assert path.read_bytes() == (ROOT / 'config.json').read_bytes()


@pytest.mark.anyio
async def test_populated_artifact_routed_upload_is_complete_isolated_and_durable(upload_env):
    env = upload_env
    source_bytes, artifact_bytes = SOURCE.read_bytes(), DESTINATION.read_bytes()
    baseline, artifact = json.loads(source_bytes), json.loads(artifact_bytes)
    generated = build_populated_database()
    assert artifact == generated
    assert artifact_bytes == (json.dumps(generated, ensure_ascii=False, indent=2) + "\n").encode()
    restored = deepcopy(generated)
    for field in ("players", "admins", "sysadmins"):
        restored[field] = baseline[field]
    for field in ("registration_password", "registration_password_required"):
        restored["settings"][field] = baseline["settings"][field]
    for record in restored["countries"].values():
        record["players"] = []
    assert restored == baseline

    env.actor = INITIAL_OPERATORS[0]
    env.db.add_sysadmin(env.actor)
    env.payload = artifact_bytes
    prepare_modes(env)
    await open_upload(env)
    before = stored(env)
    generation = env.manager.generation
    await upload(env)
    expected = expected_import(artifact_bytes)
    assert env.db.snapshot() == expected and env.manager.generation == generation + 1
    assert env.transport["send_message"].await_args.kwargs["text"] == env.manager.runtime.i18n.translate(
        "sysadmin_panel", "database_upload_success", language="en")
    content = env.db.path.read_bytes()
    reloaded = Database(path=env.db.path, remote_mirror=None)
    assert reloaded.snapshot() == expected and env.db.path.read_bytes() == content
    owners = {int(actor): record["countries"] for actor, record in artifact["players"].items()}
    assert len(owners) == 35
    assert owners[796518065] == ["Румунія"]
    assert owners[5600347564] == []
    assert owners[5641868146] == ["Повстанці", "Португалія"]
    assert len([c for c in artifact["countries"].values() if c["players"]]) == 18
    assert_population(reloaded, owners, {actor: baseline["settings"]["default_language"] for actor in owners})
    assert reloaded.list_admins() == [*INITIAL_OPERATORS, *REGULAR_ADMINS]
    assert reloaded.list_sysadmins() == INITIAL_OPERATORS
    assert REGULAR_ADMINS == [1048394283, 1031319976, 5119736401, 6636306898,
                             1601650025, 5313223609, 1420533698]
    assert sum(len(c["players"]) for c in artifact["countries"].values()) == 35
    for actor in REGULAR_ADMINS:
        assert str(actor) not in artifact["players"]
        assert is_admin(actor, env.app.bot_data["config"], reloaded)
        assert not is_sysadmin(actor, env.app.bot_data["config"], reloaded)
        await env.app.process_update(_update(env.app, actor=actor, callback="admin:panel"))
        response = env.transport["edit_message_text"].await_args.kwargs
        assert response["text"] == env.manager.runtime.i18n.translate(
            "admin_panel", "heading", language="uk")
        for callback in ("sysadmin:panel", "sysadmin:database_upload",
                         "sysadmin:password_required:toggle", "sysadmin:assign_roles"):
            await env.app.process_update(_update(env.app, actor=actor, callback=callback))
            assert env.transport["edit_message_text"].await_args.kwargs["text"] == env.manager.runtime.i18n.translate(
                "admin_panel", "not_admin", language="uk")
        assert not env.db.is_player_registered(actor)
    assert env.db.snapshot() == expected
    assert not reloaded.get_registration_password_required() and reloaded.get_registration_password() == ""
    config = env.app.bot_data["config"]
    assert config.admins == config.sysadmins == []
    for actor in INITIAL_OPERATORS:
        assert is_admin(actor, config, reloaded) and is_sysadmin(actor, config, reloaded)
        await env.app.process_update(_update(env.app, actor=actor, callback="sysadmin:panel"))
        await env.app.process_update(_update(env.app, actor=actor, callback="sysadmin:group:database"))
        assert any(button.callback_data == "sysadmin:database_upload"
                   for row in env.transport["edit_message_text"].await_args.kwargs["reply_markup"].inline_keyboard
                   for button in row)
    actor, (country,) = next((actor, countries) for actor, countries in owners.items() if len(countries) == 1)
    await env.app.process_update(_update(env.app, actor=actor, callback="menu:my_country"))
    label = env.manager.runtime.i18n.translate("countries", country,
                                             language=reloaded.get_player_language(actor), default=country)
    assert f"<b>{label}</b>" in env.transport["edit_message_text"].await_args.kwargs["text"]
    assert {flow["country"] for flow in env.app.user_data[actor]["player_country_flows"].values()} == {country}
    await env.app.process_update(_update(env.app, actor=5641868146, callback="menu:my_country"))
    response = env.transport["edit_message_text"].await_args.kwargs
    buttons = [button for row in response["reply_markup"].inline_keyboard for button in row]
    assert [button.text for button in buttons[:-1]] == ["Повстанці", "Португалія"]
    for button, country in zip(buttons[:-1], owners[5641868146]):
        await env.app.process_update(_update(env.app, actor=5641868146, callback=button.callback_data))
        assert any(flow["country"] == country for flow in env.app.user_data[5641868146]["player_country_flows"].values())
    assert env.db.snapshot() == expected
    await upload(env)  # A repeated document cannot replay recovery or rewards.
    assert env.db.snapshot() == expected and env.db.path.read_bytes() == content
    assert env.manager.generation == generation + 1
    for mode in ("testing", "showcase"):
        assert stored(env)[mode] == before[mode]
    assert SOURCE.read_bytes() == source_bytes and DESTINATION.read_bytes() == artifact_bytes
    for actor in REGULAR_ADMINS:
        await env.app.process_update(_update(env.app, actor=actor, text="/start"))
        assert env.db.is_player_registered(actor)
        assert env.db.get_player_countries(actor) == []
        assert not is_sysadmin(actor, config, env.db)
    registered = env.db.snapshot()
    assert len(registered["players"]) == 42
    assert registered["countries"] == expected["countries"]
    assert sorted(registered["admins"]) == sorted(expected["admins"])
    assert registered["sysadmins"] == expected["sysadmins"]
    assert DESTINATION.read_bytes() == artifact_bytes
