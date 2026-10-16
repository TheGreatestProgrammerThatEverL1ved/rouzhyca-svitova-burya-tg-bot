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
    ASSIGNMENTS, DESTINATION, INITIAL_OPERATORS, SOURCE, build_populated_database,
)
from test_private_chat_boundary import _update

ROOT = Path(__file__).resolve().parents[1]


def assert_additive_accounting_guards(accepted, current):
    """Fresh guards may be added without rewriting the frozen source contract."""
    if isinstance(accepted, dict):
        assert accepted.keys() <= current.keys()
        assert current.keys() - accepted.keys() <= {'conditions', 'clamp_at_zero'}
        for key, value in accepted.items():
            if key == 'conditions':
                assert current[key][:len(value)] == value
            else:
                assert_additive_accounting_guards(value, current[key])
    elif isinstance(accepted, list):
        assert len(accepted) == len(current)
        for old, new in zip(accepted, current):
            assert_additive_accounting_guards(old, new)
    else:
        assert accepted == current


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
    # Fresh template corrections do not authorize regenerating the separately
    # accepted player snapshot. Verify the current builder's complete safe
    # overlay, then import the frozen artifact exactly as published below.
    generated = build_populated_database()
    assert artifact_bytes == (json.dumps(artifact, ensure_ascii=False, indent=2) + "\n").encode()
    restored = deepcopy(generated)
    for field in ("players", "admins", "sysadmins"):
        restored[field] = baseline[field]
    for field in ("registration_password", "registration_password_required"):
        restored["settings"][field] = baseline["settings"][field]
    for record in restored["countries"].values():
        record["players"] = []
    assert restored == baseline
    for field in ("players", "admins", "sysadmins"):
        assert generated[field] == artifact[field]
    assert generated["settings"] == artifact["settings"]
    # Fresh Spirit/country prose corrections leave the published snapshot
    # untouched. Compare every non-prose field, including IDs, revisions,
    # activation, modifiers, starting state and ownership.
    for field, prose_fields in (("countries", {"description"}),
                                ("spirits", {"description", "manual_action"})):
        assert generated[field].keys() == artifact[field].keys()
        for key, record in artifact[field].items():
            assert {k: v for k, v in generated[field][key].items() if k not in prose_fields} == {
                k: v for k, v in record.items() if k not in prose_fields}
    for field in baseline.keys() - {"countries", "spirits", "control_decisions", "trigger_definitions"}:
        assert generated[field] == artifact[field]
    assert_additive_accounting_guards(artifact['control_decisions'], generated['control_decisions'])
    accepted_triggers = deepcopy(artifact['trigger_definitions'])
    old_unlock = accepted_triggers['usa-trade-unlock']
    new_unlock = generated['trigger_definitions']['usa-trade-unlock']
    assert old_unlock['source'] == {'kind': 'opening_move', 'country': 'США', 'move': 4}
    assert new_unlock['source'] == {**old_unlock['source'], 'move': 3}
    old_unlock['source'] = new_unlock['source']
    accepted_triggers['usa-isolation-expiry'] = {
        'id': 'usa-isolation-expiry', 'revision': 1, 'name': 'usa-isolation-expiry', 'enabled': True,
        'source': {'country': 'США', 'kind': 'opening_move', 'move': 7},
        'conditions': [{'spirit': {'id': 'usa-spirit-02', 'state': 'active'}}],
        'action': {'kind': 'effects', 'effects': [
            {'type': 'deactivate_spirit', 'spirit_id': 'usa-spirit-02'}]},
    }
    assert_additive_accounting_guards(accepted_triggers, generated['trigger_definitions'])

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
    owners = {actor: [country] for country, roster in ASSIGNMENTS.items() for actor in roster}
    assert len(owners) == 33
    assert_population(reloaded, owners, {actor: baseline["settings"]["default_language"] for actor in owners})
    assert reloaded.list_admins() == reloaded.list_sysadmins() == INITIAL_OPERATORS
    assert not reloaded.get_registration_password_required() and reloaded.get_registration_password() == ""
    config = env.app.bot_data["config"]
    assert config.admins == config.sysadmins == []
    for actor in INITIAL_OPERATORS:
        assert is_admin(actor, config, reloaded) and is_sysadmin(actor, config, reloaded)
        await env.app.process_update(_update(env.app, actor=actor, callback="sysadmin:panel"))
        assert any(button.callback_data == "sysadmin:database_upload"
                   for row in env.transport["edit_message_text"].await_args.kwargs["reply_markup"].inline_keyboard
                   for button in row)
    actor, (country,) = next(iter(owners.items()))
    await env.app.process_update(_update(env.app, actor=actor, callback="menu:my_country"))
    label = env.manager.runtime.i18n.translate("countries", country,
                                             language=reloaded.get_player_language(actor), default=country)
    assert f"<b>{label}</b>" in env.transport["edit_message_text"].await_args.kwargs["text"]
    assert {flow["country"] for flow in env.app.user_data[actor]["player_country_flows"].values()} == {country}
    await upload(env)  # A repeated document cannot replay recovery or rewards.
    assert env.db.snapshot() == expected and env.db.path.read_bytes() == content
    assert env.manager.generation == generation + 1
    for mode in ("testing", "showcase"):
        assert stored(env)[mode] == before[mode]
    assert SOURCE.read_bytes() == source_bytes and DESTINATION.read_bytes() == artifact_bytes
