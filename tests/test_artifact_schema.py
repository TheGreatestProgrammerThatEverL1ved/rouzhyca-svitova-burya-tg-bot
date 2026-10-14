"""One deployment-bundle parse/import/restart smoke; no country rule oracle."""
from pathlib import Path

from bot.config import load_config
from bot.database import Database, initialise_from_config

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
