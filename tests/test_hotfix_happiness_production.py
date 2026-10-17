"""Core full-happiness income, including existing campaigns and configured copies."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.moves import StaleMoveError
from bot.database import Database
from bot.domain.campaign_modifiers import resolve_all_effective_modifiers
from bot.domain.event_facts import valid_fact
from bot.domain.moves import resolve_move
from test_move_decision_production import _country, _select, _state

pytestmark = pytest.mark.core


def _world(happiness=100, factories=1):
    state = _state()
    state['countries']['A']['resources'].update(happiness=happiness, factories=factories)
    return state


def _modifier(conditions, **updates):
    return {'id': 'happy', 'name': 'Full happiness', 'enabled': True,
            'target_mode': 'all', 'target_countries': [], 'modifier_key': 'factory_production',
            'multiplier': 2, 'conditions': conditions, **updates}


def _production(state, country='A', resource='money'):
    return [fact for fact in state['event_facts'].values()
            if fact['source']['kind'] == 'production' and fact['country'] == country
            and fact['payload']['resource'] == resource]


@pytest.mark.parametrize('happiness', [0, 99, 100, 101])
@pytest.mark.parametrize('factories', [0, 1, 3])
def test_exact_happiness_and_factory_count(happiness, factories):
    state = _world(happiness, factories)
    result = resolve_move(state, caps={})
    expected = factories * (100 if happiness == 100 else 50)
    assert result.state['countries']['A']['resources']['money'] == expected
    if expected:
        fact, = _production(result.state)
        assert valid_fact(fact)
        assert fact['payload']['requested_delta'] == fact['payload']['applied_delta'] == expected


@pytest.mark.parametrize('order', [('A', 'B'), ('B', 'A')])
@pytest.mark.parametrize('before,after,expected', [(99, 100, 300), (100, 99, 150)])
def test_all_immediate_decisions_set_happiness_and_new_factories_before_income(order, before, after, expected):
    state = _state(order)
    state['countries']['B']['resources'].update(happiness=before, factories=1)
    _select(state, effects=[
        {'type': 'add_resource', 'target': {'fixed': 'B'}, 'resource': 'factories', 'value': 2},
        {'type': 'set_resource', 'target': {'fixed': 'B'}, 'resource': 'happiness', 'value': after},
    ])
    result = resolve_move(state, caps={})
    assert result.state['countries']['B']['resources']['money'] == expected
    assert result.state['countries']['B']['resources']['factories'] == 3


@pytest.mark.parametrize('disabled,cap,expected', [(False, None, 450), (True, None, 0), (False, 125, 125)])
def test_modifiers_disabled_factories_caps_and_final_facts(disabled, cap, expected):
    state = _world(factories=3)
    country = state['countries']['A']
    country['resources'].update(military_factories=1, shipyards=1)
    country['modifiers'] = {'factory_production': 1.5, 'military_factory_production': 2,
                            'shipyard_production': 3}
    country['disabled_resources'] = ['factories'] if disabled else []
    result = resolve_move(state, caps={'money': {'max': cap}} if cap else {})
    resources = result.state['countries']['A']['resources']
    assert (resources['money'], resources['divisions'], resources['ships']) == (expected, 20, 30)
    if not disabled:
        fact, = _production(result.state)
        assert fact['payload']['requested_delta'] == 450
        assert fact['payload']['applied_delta'] == expected


@pytest.mark.parametrize('conditions', [
    ['happiness == 100'], ['happiness >= 100'], ['happiness > 99'], ['100 <= happiness'],
    ['A.happiness == 100'],
    [{'compare': {'left': {'resource': {'country': 'acting', 'name': 'happiness'}},
                  'op': '==', 'right': {'number': 100}}}],
    [{'compare': {'left': {'number': 100}, 'op': '<=',
                  'right': {'resource': {'country': {'fixed': 'A'}, 'name': 'happiness'}}}}],
    [{'compare': {'left': {'resource': {'country': {'fixed': 'a'}, 'name': 'happiness'}},
                  'op': '==', 'right': {'number': 100}}}],
    [{'all': [{'compare': {'left': {'resource': {'country': 'acting', 'name': 'happiness'}},
                           'op': '>=', 'right': {'number': 100}}}]}],
])
def test_equivalent_configured_bonus_is_used_once_even_with_multiple_definitions(conditions):
    state = _world(factories=3)
    state['countries']['A']['modifiers'] = {'factory_production': 1.5}
    state['campaign_modifiers'] = [_modifier(conditions), _modifier(conditions, id='copy')]
    original = deepcopy(state)
    assert resolve_all_effective_modifiers(state)['A']['factory_production'] == 6
    result = resolve_move(state, caps={})
    assert result.state['countries']['A']['resources']['money'] == 450
    assert state == original
    assert result.state['campaign_modifiers'] == original['campaign_modifiers']


@pytest.mark.parametrize('conditions,updates,expected', [
    ([], {}, 200),  # An unconditional productivity bonus is independent.
    (['happiness >= 100', 'money >= 0'], {}, 200),  # A compound rule is independent.
    (['happiness >= 100'], {'multiplier': 1.5}, 150),
    (['happiness >= 100'], {'enabled': False}, 100),
    (['happiness >= 100'], {'target_mode': 'one', 'target_countries': ['B']}, 100),
    (['B.happiness >= 100'], {}, 200),  # Another country's happiness is independent.
])
def test_distinct_configured_production_bonuses_preserve_their_semantics(conditions, updates, expected):
    state = _world()
    state['countries']['B']['resources']['happiness'] = 100
    state['campaign_modifiers'] = [_modifier(conditions, **updates)]
    assert resolve_move(state, caps={}).state['countries']['A']['resources']['money'] == expected


def test_spirit_and_legacy_income_alias_multiply_once_without_legacy_rule_effects():
    state = _world()
    state['countries']['A']['modifiers'] = {'income_multiplier': 1.5}
    state['spirits'] = {'productive': {'id': 'productive', 'revision': 1, 'name': 'Productive',
        'country': 'A', 'description': '', 'active': True, 'modifiers': {'factory_production': 2}}}
    for enabled in (True, False):
        state['rules'] = {'double_money_on_full_happiness': {'enabled': enabled, 'multiplier': 99}}
        assert resolve_move(state, caps={}).state['countries']['A']['resources']['money'] == 300


def test_only_factory_income_doubles_not_decision_scheduled_or_trigger_money(tmp_path):
    db = Database(path=tmp_path / 'normal.json', remote_mirror=None)
    db.create_country('A', _country('A', happiness=100, factories=1, money=20))
    decision = db.upsert_control_decision('A', {'number': 1, 'name': 'Grant',
                                               'resource_changes': {'money': 7}})
    from bot.application import TriggerService
    db.add_admin(90)
    TriggerService(db).save(actor_user_id=90, candidate={
        'name': 'Trigger grant', 'enabled': True,
        'source': {'kind': 'decision_used', 'country': 'A', 'decision_id': decision['id']},
        'delay_moves': 1, 'action': {'kind': 'effects', 'effects': [
            {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 11}]}})
    db.commit(lambda s: s.update(scheduled_campaign_effects=[{
        'id': 'grant', 'name': 'Grant', 'enabled': True, 'start_move': 1,
        'end_move': 1, 'every_moves': 1, 'scope': 'country',
        'target_mode': 'one', 'target_countries': ['A'],
        'resource_changes': {'money': 13}, 'global_changes': {}, 'per_building': {}}]))
    DecisionWarService(db).select_decision(country='A', number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()['countries']['A']['resources']['money'] == 20 + 7 + 100 + 13 + 11
    assert _production(db.snapshot())[0]['payload']['applied_delta'] == 100


def test_existing_normal_snapshot_reload_recurring_bonus_retry_race_and_atomic_save_failure(tmp_path, monkeypatch):
    db = Database(path=tmp_path / 'normal.json', remote_mirror=None)
    db.create_country('A', _country('A', happiness=100, factories=3))
    before, disk = db.snapshot(), db.path.read_bytes()
    assert not before['campaign_modifiers']
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    save = db._store.save
    monkeypatch.setattr(db._store, 'save', Mock(side_effect=OSError('disk full')))
    with pytest.raises(OSError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    monkeypatch.setattr(db._store, 'save', save)

    def progress(_):
        try:
            MoveService(db).progress(caps={}, expected_move=1)
            return 'committed'
        except StaleMoveError:
            return 'stale'

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(progress, range(2))) == ['committed', 'stale']
    assert db.snapshot()['countries']['A']['resources']['money'] == 300
    db = Database(path=db.path, remote_mirror=None)
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()['countries']['A']['resources']['money'] == 300
    MoveService(db).progress(caps={}, expected_move=2)
    assert db.snapshot()['countries']['A']['resources']['money'] == 600
    assert [f['payload']['applied_delta'] for f in _production(db.snapshot())] == [300, 300]
