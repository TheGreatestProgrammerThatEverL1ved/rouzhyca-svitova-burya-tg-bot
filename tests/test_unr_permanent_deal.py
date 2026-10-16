"""Accepted UNR exchange uses the existing atomic, quantity-scaled Deal engine."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from bot.application import CountryService
from bot.database import Database
from bot.i18n import I18nManager
from bot.config import BotConfig
from bot.campaign_localization import campaign_text

BASELINE = Path(__file__).resolve().parents[1] / 'docs/Games/Third-Svitova-Burya-1910/database.json'
DEAL = {'id': 'unr-political-power', 'label': 'Політична сила', 'revision': 1,
        'inputs': {'money': 75}, 'outputs': {'political_power': 1}, 'max_per_move': 0}


@pytest.fixture
def db(tmp_path):
    database = Database(path=tmp_path / 'db.json', remote_mirror=None)
    database.replace_data(json.loads(BASELINE.read_text()))
    database.register_player(1)
    database.add_player_country(1, 'УНР')
    return database


def buy(db, quantity=1, actor=1):
    return CountryService(db).purchase_deal_for_player(
        actor_user_id=actor, country='УНР', deal_id=DEAL['id'], quantity=quantity,
        expected_revision=1)


@pytest.mark.core
def test_initial_permanent_definition_and_poland_unchanged(db):
    state = db.snapshot()
    assert state['countries']['УНР']['deals'] == [DEAL]
    assert state['countries']['Польща']['deals'] == [{
        'id': 'poland-elite-donation', 'label': 'Підтримка еліти', 'revision': 1,
        'inputs': {'money': 75}, 'outputs': {'elite_support': 1}, 'max_per_move': 0}]
    assert not state['event_facts']
    for language, label in [('en', 'Political Power'), ('uk', 'Політична сила')]:
        translate = I18nManager(BotConfig(bot_token='offline', enable_i18n=True)).get_translator(language)
        assert campaign_text(DEAL['label'], translate) == label
    db.update(lambda s: s['countries']['УНР']['resources'].update(money=150))
    assert buy(db).status == buy(db).status == 'success'
    db.update(lambda s: s['global_variables'].update(move_number=20))
    db.update(lambda s: s['countries']['УНР']['resources'].update(money=75))
    assert buy(db).status == 'success'
    assert db.snapshot()['countries']['УНР']['extra_resources']['political_power'] == 3


@pytest.mark.core
@pytest.mark.parametrize('quantity', [1, 7])
@pytest.mark.parametrize('shortfall', [0, 1])
def test_exact_scaling_balance_accounting_and_persistence(db, quantity, shortfall):
    db.update(lambda s: s['countries']['УНР']['resources'].update(money=75 * quantity - shortfall))
    before, disk = db.snapshot(), db.path.read_bytes()
    result = buy(db, quantity)
    assert result.status == ('insufficient' if shortfall else 'success')
    if shortfall:
        assert db.snapshot() == before and db.path.read_bytes() == disk
    else:
        state = db.snapshot()
        assert state['countries']['УНР']['resources']['money'] == 0
        assert state['countries']['УНР']['extra_resources']['political_power'] == quantity
        assert state['deal_purchases']['УНР']['1'][DEAL['id']] == quantity
        facts = list(state['event_facts'].values())
        assert len(facts) == 2
        assert sorted(f['payload']['requested_delta'] for f in facts) == [-75 * quantity, quantity]
        assert all(f['source']['kind'] == 'deal_purchase' for f in facts)
        assert state['completed_trades'] == before['completed_trades']
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.parametrize('rejection', ['cap', 'disabled_input', 'disabled_output', 'unauthorized', 'save'])
def test_rejection_or_failed_commit_is_atomic(db, rejection):
    db.update(lambda s: s['countries']['УНР']['resources'].update(money=750))
    if rejection == 'cap':
        db.update(lambda s: s['countries']['УНР']['resource_caps'].update(political_power={'max': 2}))
    elif rejection.startswith('disabled'):
        db.update(lambda s: s['countries']['УНР'].update(disabled_resources=[
            'money' if rejection == 'disabled_input' else 'political_power']))
    before, disk = db.snapshot(), db.path.read_bytes()
    if rejection == 'save':
        db._store.save = Mock(side_effect=OSError('atomic failure'))
        with pytest.raises(OSError, match='atomic failure'):
            buy(db, 3)
    else:
        assert buy(db, 3, actor=2 if rejection == 'unauthorized' else 1).status == {
            'cap': 'capped', 'disabled_input': 'disabled', 'disabled_output': 'disabled',
            'unauthorized': 'unauthorized'}[rejection]
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
