"""G4b: S0 eligibility and ordered, immediate money debt inside real move transactions."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import permutations
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.application.countries import CountryService
from bot.application.moves import StaleMoveError
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig
from bot.database import DEFAULT_DB, Database, fresh_country_record
from bot.domain.decision_history import count, uses
from bot.domain.effect_policy import EffectExecutionPolicy
from bot.domain.effects import EffectError, apply_effects
from bot.domain.event_facts import valid_fact
from bot.domain.moves import resolve_move
from bot.domain.state_changes import projection_has_negative
from bot.domain.structured_conditions import EvaluationContext
from bot.domain.trades import validate_trade
from bot.i18n import I18nManager
from bot.models import Trade
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram.sysadmin_database import _database_snapshot_document


pytestmark = pytest.mark.core


def effect(target, resource, value, **flags):
    return dict(type='add_resource', target={'fixed': target}, resource=resource, value=value, **flags)


def decision(*effects, conditions=(), **fields):
    return dict(number=1, name='Synthetic', description='', enabled=True, max_uses=1,
                conditions=list(conditions), effects=list(effects), **fields)


def world(order='AB', money=None, decisions=None):
    state = deepcopy(DEFAULT_DB)
    state['countries'] = {n: fresh_country_record({'name': n, 'resources': {
        'money': (money or {}).get(n, 0), 'steel': 0, 'oil': 0, 'happiness': 50,
        'factories': 0, 'military_factories': 0, 'shipyards': 0}}) for n in order}
    state['control_decisions'] = {n: [d] for n, d in (decisions or {}).items()}
    state['control_decision_choices'] = {n: {'number': 1, 'move': 1} for n in (decisions or {})}
    return state


def database(tmp_path, state):
    db = Database(tmp_path / 'state.json', remote_mirror=None)
    db.replace_data(state)
    return Database(db.path, remote_mirror=None)


def balances(state, resource='money'):
    return tuple(state['countries'][n]['resources'][resource] for n in 'AB')


def money_facts(state, source_kind=None):
    return [f for f in state['event_facts'].values() if f['kind'] == 'resource_changed'
            and f['payload']['resource'] == 'money'
            and (source_kind is None or f['source']['kind'] == source_kind)]


# The ten approved design rows, with each declared operation still separate.
MATRIX = [
    ({'A': 0, 'B': 100}, {'A': decision(effect('B', 'money', -100)),
        'B': decision(effect('B', 'steel', 1), conditions=['money >= 100'])}, 'AB', (0, 0), (0, 1)),
    ({'A': 0, 'B': 100}, {'A': decision(effect('B', 'money', -150)),
        'B': decision(effect('B', 'money', -100), effect('B', 'steel', 1), conditions=['money >= 100'])}, 'AB', (0, -150), (0, 1)),
    ({'A': 0, 'B': 100}, {'A': decision(effect('A', 'money', -100), effect('A', 'steel', 1)),
        'B': decision(effect('B', 'money', -100), effect('A', 'money', 100))}, 'AB', (0, 0), (1, 0)),
    ({'A': 0, 'B': 50}, {'A': decision(effect('A', 'money', -100), effect('A', 'steel', 1)),
        'B': decision(effect('B', 'money', -50), effect('A', 'money', 50))}, 'AB', (-50, 0), (1, 0)),
    ({'A': 0, 'B': 100}, {'A': decision(effect('A', 'money', -100), effect('A', 'steel', 1), conditions=['money >= 100']),
        'B': decision(effect('B', 'money', -100), effect('A', 'money', 100))}, 'B', (100, 0), (0, 0)),
    ({'A': 0, 'B': 100}, {'A': decision(effect('B', 'money', -100)),
        'B': decision(effect('B', 'money', -100))}, 'AB', (0, -100), (0, 0)),
    ({'A': 0, 'B': 0}, {'A': decision({'type': 'add_global', 'name': 'tension', 'value': 1}),
        'B': decision(effect('B', 'steel', 1), conditions=['global.tension < 10'])}, 'AB', (0, 0), (0, 1)),
    ({'A': 0, 'B': 0}, {'A': decision(effect('A', 'steel', -1), effect('A', 'money', 100))}, '', (0, 0), (0, 0)),
    ({'A': 30, 'B': 0}, {'A': decision(effect('A', 'money', -100, clamp_at_zero=True)),
        'B': decision(effect('A', 'money', -100))}, 'AB', None, (0, 0)),
    ({'A': -50, 'B': 0}, {'A': decision(effect('A', 'money', -100), effect('A', 'steel', 1)),
        'B': decision(effect('B', 'steel', 1), conditions=['A.money >= 0'])}, 'A', (-100, 0), (1, 0)),
]


def legacy(definition):
    result = deepcopy(definition)
    effects = result.pop('effects')
    for e in effects:
        if e['type'] == 'add_global':
            result.setdefault('global_changes', {})[e['name']] = e['value']
        elif 'clamp_at_zero' in e:
            result.setdefault('effects', []).append(e)
        else:
            result.setdefault('country_resource_changes', {}).setdefault(e['target']['fixed'], {})[e['resource']] = e['value']
    return result


@pytest.mark.parametrize('order', ['AB', 'BA'])
@pytest.mark.parametrize('format', ['typed', 'legacy', 'mixed'])
@pytest.mark.parametrize('row', range(10), ids=lambda n: f'row-{n + 1}')
def test_approved_state_transition_matrix(row, format, order):
    money, definitions, consumed, expected, steel = MATRIX[row]
    definitions = deepcopy(definitions)
    if format != 'typed':
        definitions = {n: legacy(d) for n, d in definitions.items()}
        if format == 'mixed':
            for n, d in definitions.items():
                d.setdefault('effects', []).append(effect(n, 'money', -7))
                # Ordered additive repayment leaves all matrix balances unchanged.
                d['effects'].append(effect(n, 'money', 7))
    s = world(order, money, definitions)
    if row == 6:
        s['global_variables']['tension'] = 9
    if row == 9:
        s['countries']['A']['resources']['factories'] = 1
    original = deepcopy(s)
    r = resolve_move(s, caps={})
    assert s == original
    assert set(r.applied_decisions) == set(consumed)
    if row == 8:
        expected = (-100, 0) if order == 'AB' else (0, 0)
    assert balances(r.state) == expected
    assert balances(r.state, 'steel') == steel
    assert r.state['global_variables']['move_number'] == 2
    assert r.state['control_decision_choices'] == {}
    for n in 'AB':
        assert count(r.state, n, 1) == int(n in consumed)
    assert all(valid_fact(f) for f in r.state['event_facts'].values())
    facts = money_facts(r.state, 'decision_used')
    for f in facts:
        p = f['payload']
        assert f['cause_id'] in {u['id'] for u in r.applied_decision_uses.values()}
        if row != 8:
            assert p['requested_delta'] == p['applied_delta']
    if row == 6:
        assert r.state['global_variables']['tension'] == 10
    if row == 9:
        for move, expected_money in [(2, -50), (3, 0)]:
            r = resolve_move(r.state, caps={})
            assert r.move_number == move
            assert balances(r.state) == (expected_money, 0)


@pytest.mark.parametrize('order', [''.join(p) for p in permutations('ABC')])
def test_three_competing_full_payments(order):
    s = world(order, {'B': 100}, {n: decision(effect('B', 'money', -100, clamp_at_zero=False)) for n in 'ABC'})
    r = resolve_move(s, caps={})
    assert set(r.applied_decisions) == set('ABC')
    assert r.state['countries']['B']['resources']['money'] == -200
    assert [(f['payload']['before'], f['payload']['after']) for f in money_facts(r.state)] == [(100, 0), (0, -100), (-100, -200)]
    assert [r.applied_decision_uses[n]['id'] for n in order] == [f['cause_id'] for f in money_facts(r.state)]


def compare(country, resource, op, value):
    return {'compare': {'left': {'resource': {'country': {'fixed': country}, 'name': resource}},
                        'op': op, 'right': {'number': value}}}


@pytest.mark.parametrize('order', ['AB', 'BA'])
@pytest.mark.parametrize('condition', [
    'money >= 100', 'B.money >= 100', compare('B', 'money', '>=', 100),
    {'all': [compare('B', 'money', '>=', 100), {'not': compare('B', 'money', '<', 100)}]},
    {'any': [compare('B', 'money', '>', 100), compare('B', 'money', '==', 100)]},
])
def test_local_foreign_whole_boolean_prerequisites_are_frozen(order, condition):
    s = world(order, {'B': 100}, {'A': decision(effect('B', 'money', -150)),
        'B': decision(effect('B', 'steel', 1), conditions=[condition])})
    assert set(resolve_move(s, caps={}).applied_decisions) == set('AB')


@pytest.mark.parametrize('order', ['AB', 'BA'])
@pytest.mark.parametrize('active', [False, True])
def test_spirit_eligibility_frozen_but_production_modifiers_live(order, active):
    s = world(order, decisions={'A': decision({'type': 'deactivate_spirit' if active else 'activate_spirit', 'spirit_id': 's'}),
        'B': decision(effect('B', 'steel', 1), conditions=[{'spirit': {'id': 's', 'state': 'active'}}])})
    s['spirits'] = {'s': {'id': 's', 'revision': 1, 'name': 'Spirit', 'description': '',
        'country': 'B', 'active': active, 'modifiers': {'factory_production': 2}}}
    s['countries']['B']['resources']['factories'] = 1
    r = resolve_move(s, caps={})
    assert set(r.applied_decisions) == (set('AB') if active else {'A'})
    assert balances(r.state) == (0, 50 if active else 100)
    assert r.state['spirits']['s']['active'] is not active


@pytest.mark.parametrize('order', ['AB', 'BA'])
@pytest.mark.parametrize('test,extras,eligible', [
    ('used', {}, False), ('not_used', {}, True),
    ('count', {'op': '==', 'value': 0}, True),
    ('total_count', {'op': '>=', 'value': 1}, False),
    ('used_in_move', {'move': {'number': 1}}, False),
])
def test_history_does_not_see_earlier_same_phase_use(order, test, extras, eligible):
    predicate = {'country': {'fixed': 'A'}, 'test': test, **extras}
    if test != 'total_count':
        predicate['number'] = 1
    s = world(order, decisions={'A': decision(), 'B': decision(effect('B', 'steel', 1), conditions=[{'decision': predicate}])})
    r = resolve_move(s, caps={})
    assert ('B' in r.applied_decisions) is eligible
    assert count(r.state, 'A', 1) == 1


@pytest.mark.parametrize('order', ['AB', 'BA'])
def test_post_decision_debt_enables_production_modifier(order):
    s = world(order, decisions={'A': decision(effect('A', 'money', -100))})
    s['countries']['A']['resources']['factories'] = 1
    s['campaign_modifiers'] = [{'id': 'debt-income', 'name': 'Income', 'enabled': True,
        'target_mode': 'one', 'target_countries': ['A'], 'modifier_key': 'factory_production',
        'multiplier': 2, 'conditions': ['money < 0']}]
    r = resolve_move(s, caps={})
    assert balances(r.state) == (0, 0)
    assert [(f['source']['kind'], f['payload']['applied_delta']) for f in money_facts(r.state)] == [('decision_used', -100), ('production', 100)]


@pytest.mark.parametrize('order', ['AB', 'BA'])
def test_exact_assignment_keeps_set_and_add_order(order):
    s = world(order, decisions={'A': decision(dict(effect('B', 'money', 200), type='set_resource')),
        'B': decision(effect('B', 'money', -100))})
    r = resolve_move(s, caps={})
    assert balances(r.state) == (0, 100 if order == 'AB' else 200)
    assert [(f['payload']['before'], f['payload']['after']) for f in money_facts(r.state)] == (
        [(0, 200), (200, 100)] if order == 'AB' else [(0, -100), (-100, 200)])


@pytest.mark.parametrize('operations,expected', [
    ([effect('A', 'money', -100), effect('A', 'money', 50)], [-100, -50]),
    ([dict(effect('A', 'money', 200), type='set_resource'), effect('A', 'money', -100)], [200, 100]),
    ([effect('A', 'money', -100), dict(effect('A', 'money', 0), type='set_resource')], [-100, 0]),
])
def test_mixed_legacy_typed_order_and_actual_facts(operations, expected):
    s = world(decisions={'A': decision(*operations, resource_changes={'money': -10},
                                       country_resource_changes={'A': {'money': 10}})})
    r = resolve_move(s, caps={})
    assert [f['payload']['after'] for f in money_facts(r.state)] == [-10, 0, *expected]
    assert all(f['payload']['requested_delta'] == f['payload']['applied_delta'] for f in money_facts(r.state))


@pytest.mark.parametrize('resource', ['steel', 'oil', 'happiness', 'factories', 'military_factories', 'shipyards', 'divisions', 'ships', 'tokens'])
def test_strict_nonfinancial_failure_has_no_use_or_sibling_benefit(resource):
    s = world(decisions={'A': decision(effect('A', 'money', 100), effect('A', resource, -1, clamp_at_zero=False))})
    s['countries']['A']['resources']['happiness'] = 0
    s['countries']['A']['extra_resources']['tokens'] = 0
    r = resolve_move(s, caps={})
    assert not r.applied_decisions and count(r.state, 'A', 1) == 0
    assert balances(r.state) == (0, 0)
    assert not money_facts(r.state)


@pytest.mark.parametrize('order', ['AB', 'BA'])
def test_nonfinancial_contention_keeps_existing_failure_handling(order):
    s = world(order, decisions={'A': decision(effect('B', 'steel', -1)),
        'B': decision(effect('B', 'steel', -1, clamp_at_zero=False), effect('B', 'money', 100), conditions=['steel >= 1'])})
    s['countries']['B']['resources']['steel'] = 1
    r = resolve_move(s, caps={})
    assert set(r.applied_decisions) == {order[0]}
    assert balances(r.state) == (0, 100 if order == 'BA' else 0)


@pytest.mark.parametrize('resource', ['divisions', 'ships'])
@pytest.mark.parametrize('amount', [3, 4, 5])
def test_regular_and_exempt_pool_payments(resource, amount):
    s = world(decisions={'A': decision(effect('A', 'money', -100), effect('A', resource, -amount, clamp_at_zero=False))})
    s['countries']['A']['resources'][resource] = 2
    s['countries']['A']['cap_exempt'] = {resource: 2}
    r = resolve_move(s, caps={})
    c = r.state['countries']['A']
    assert bool(r.applied_decisions) is (amount <= 4)
    assert c['resources'][resource] == (0 if amount <= 4 else 2)
    assert c['cap_exempt'][resource] == (4 - amount if amount <= 4 else 2)
    assert balances(r.state) == (-100 if amount <= 4 else 0, 0)


@pytest.mark.parametrize('bad', [
    effect('A', 'unknown', -1), dict(effect('A', 'money', -1), type='set_resource'),
    dict(effect('A', 'divisions', -1), type='add_cap_exempt'),
])
def test_invalid_or_negative_assignment_and_exempt_payments_remain_atomic(tmp_path, bad):
    db = database(tmp_path, world(decisions={'A': decision(effect('A', 'money', 100), bad)}))
    before, disk = db.snapshot(), db.path.read_bytes()
    if bad['resource'] == 'unknown':
        with pytest.raises(EffectError):
            MoveService(db).progress(caps={}, expected_move=1)
        assert db.snapshot() == before and db.path.read_bytes() == disk
    else:
        r = MoveService(db).progress(caps={}, expected_move=1)
        assert not r.applied_decisions and not money_facts(r.state)
        assert r.state['countries'] == before['countries']
        assert not uses(r.state)


def test_disabled_money_stays_invalid(tmp_path):
    s = world(decisions={'A': decision(effect('A', 'money', -100))})
    s['countries']['A']['disabled_resources'] = ['money']
    db = database(tmp_path, s)
    before = db.snapshot()
    with pytest.raises(EffectError, match='disabled resource'):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before


@pytest.mark.parametrize('order', ['AB', 'BA'])
@pytest.mark.parametrize('initial', [30, -75])
def test_wt_floor_on_negative_input_keeps_current_once_only_behavior(order, initial):
    s = world(order, {'A': initial, 'B': 100}, {
        'A': decision({'type': 'add_global', 'name': 'tension', 'value': 1}),
        'B': decision(effect('B', 'steel', 1), conditions=['global.tension < 25', 'money >= 100'])})
    s['global_variables']['tension'] = 24
    r = resolve_move(s, caps={})
    assert set(r.applied_decisions) == set('AB')
    assert balances(r.state) == (0, 0)
    facts = money_facts(r.state, 'wt_threshold')
    a_fact = next(f for f in facts if f['country'] == 'A')
    assert a_fact['payload'] == dict(resource='money', pool='regular', before=initial,
                                    after=0, requested_delta=-100, applied_delta=-initial)
    again = resolve_move(r.state, caps={})
    assert again.state['wt_threshold_receipts'] == r.state['wt_threshold_receipts']
    assert money_facts(again.state, 'wt_threshold') == facts


@pytest.mark.parametrize('country_min', [False, True])
@pytest.mark.parametrize('caps,expected', [({'money': {'max': 1000}}, -100),
    ({'money': {'min': 0}}, 0), ({'money': {'min': -75}}, -75)])
def test_existing_configured_money_floor_and_reconciliation_limitations(country_min, caps, expected):
    s = world(decisions={'A': decision(effect('A', 'money', -100))})
    if country_min:
        s['countries']['A']['resource_caps'] = deepcopy(caps)
    r = resolve_move(s, caps={} if country_min else caps)
    assert balances(r.state) == (expected, 0)
    payload = money_facts(r.state)[0]['payload']
    # Existing country overrides credit a configured floor to the final fact;
    # global-only floor corrections have no attributed fact. Do not redesign here.
    assert payload['requested_delta'] == -100
    assert payload['applied_delta'] == (expected if country_min else -100)
    assert all(valid_fact(f) for f in r.state['event_facts'].values())


def respond(service, record, option):
    stage = record['stages'][record['current_stage']]
    return service.respond(resolution_id=record['id'], expected_revision=record['revision'],
        stage_id=stage['id'], expected_stage_revision=record['stage_revision'],
        option_id=option, actor_user_id=91)


@pytest.mark.parametrize('kind', ['player_branch', 'approval_stages', 'target_slots'])
def test_immediate_debt_survives_branch_preview_but_terminal_payment_stays_strict(tmp_path, kind):
    held = [effect('A', 'money', -5, clamp_at_zero=False), effect('A', 'steel', 1)]
    fields = {
        'player_branch': {'player_branch': {'options': [
            {'id': 'pay', 'label': 'Pay', 'effects': held}, {'id': 'no', 'label': 'No', 'effects': []}]}},
        'approval_stages': {'approval_stages': [{'id': 'admin', 'kind': 'admin_approval',
            'accept_effects': held, 'decline_effects': []}]},
        'target_slots': {'target_slots': [{'kind': 'country', 'bindings': ['t'],
            'min': 1, 'max': 1, 'allow_self': False}], 'resolution_effects': held},
    }[kind]
    db = database(tmp_path, world())
    saved = db.upsert_control_decision('A', decision(effect('A', 'money', -100, clamp_at_zero=False), **fields))
    assert DecisionWarService(db).select_decision(country='A', number=1).status == 'saved'
    r = MoveService(db).progress(caps={}, expected_move=1)
    assert set(r.applied_decisions) == {'A'} and len(r.created_resolution_ids) == 1
    record = r.state['resolutions'][r.created_resolution_ids[0]]
    assert record['source']['definition'] == saved
    assert balances(r.state) == (-100, 0) and count(r.state, 'A', 1) == 1
    db = Database(db.path, remote_mirror=None)
    service = ResolutionService(db, config=BotConfig(bot_token='123:test', sysadmins=[91]))
    if kind == 'target_slots':
        result = service.edit_proposal(resolution_id=record['id'], expected_revision=record['revision'],
                                       actor_user_id=91, slot_binding='t', target_country='B')
        record = result.resolution
    option = {'player_branch': 'pay', 'approval_stages': 'accept', 'target_slots': 'confirm'}[kind]
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError, match='negative resource'):
        respond(service, record, option)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db.commit(lambda state: state['countries']['A']['resources'].update(money=5))
    assert respond(service, record, option).status == 'resolved'
    assert balances(db.snapshot()) == (0, 0)
    assert db.snapshot()['countries']['A']['resources']['steel'] == 1
    assert count(db.snapshot(), 'A', 1) == 1
    assert respond(service, record, option).status == 'already_resolved'


@pytest.mark.parametrize('order', ['AB', 'BA'])
def test_approval_partition_freezes_ordinary_conditions_and_defers_live_contribution(tmp_path, order):
    s = world(order, {'B': 100})
    db = database(tmp_path, s)
    db.upsert_control_decision('A', decision(effect('B', 'money', -150)))
    saved = db.upsert_control_decision('B', decision(effect('B', 'money', -100),
        conditions=['money >= 100', 'A.money >= 5'], approval_stages=[{
            'id': 'pay', 'kind': 'country_approval', 'country': 'A',
            'accept_effects': [effect('A', 'money', -5), effect('B', 'steel', 1)], 'decline_effects': []}]))
    for country in 'AB':
        assert DecisionWarService(db).select_decision(country=country, number=1).status == 'saved'
    r = MoveService(db).progress(caps={}, expected_move=1)
    assert set(r.applied_decisions) == set('AB')
    record = r.state['resolutions'][r.created_resolution_ids[0]]
    assert record['source']['definition'] == saved
    assert balances(r.state) == (0, -150)
    service = ResolutionService(db, config=BotConfig(bot_token='123:test', sysadmins=[91]))
    before = db.snapshot()
    assert respond(service, record, 'accept').status == 'prerequisites_unavailable'
    assert db.snapshot() == before
    db.commit(lambda state: state['countries']['A']['resources'].update(money=5))
    assert respond(service, record, 'accept').status == 'resolved'
    assert balances(db.snapshot()) == (0, -150)


@pytest.mark.parametrize('value,explicit_false', [(-1, False), (-1, True), (25, False)])
def test_deferred_context_or_decision_source_alone_never_authorizes_debt(value, explicit_false):
    s = world(money={'A': -100})
    definition = decision(effect('A', 'money', value, **({'clamp_at_zero': False} if explicit_false else {})))
    original = deepcopy(s)
    assert projection_has_negative(s, 'A', definition)
    with pytest.raises(EffectError, match='negative resource'):
        apply_effects(s, definition, EvaluationContext('A', 1, source_move=1,
            source_occurrence_id='accepted-decision-use'), source_kind='decision_used',
            source_id='accepted-decision-use', cause_id='accepted-decision-use')
    assert s == original
    assert not projection_has_negative(s, 'A', definition,
        policy=EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT)


@pytest.mark.parametrize('typed', [False, True])
def test_scheduled_money_effect_does_not_inherit_immediate_debt_policy(typed):
    s = world(decisions={'A': decision(effect('A', 'money', -100))})
    s['scheduled_campaign_effects'] = [{
        'id': 'later', 'name': 'Later payment', 'enabled': True, 'scope': 'country',
        'target_mode': 'one', 'target_countries': ['A'], 'start_move': 1, 'end_move': 1,
        'every_moves': 1, 'conditions': [], 'global_changes': {},
        'resource_changes': {} if typed else {'money': -1},
        'effects': [effect('A', 'money', -1)] if typed else [],
    }]
    r = resolve_move(s, caps={})
    assert balances(r.state) == (-100, 0)
    assert len(r.skipped_scheduled_effects) == 1 and not r.applied_scheduled_effects
    assert len(money_facts(r.state)) == 1


@pytest.mark.parametrize('value', [-1, 25])
def test_decision_sourced_trigger_stays_strict_after_immediate_debt(tmp_path, value):
    db = database(tmp_path, world())
    db.add_admin(10)
    d = db.upsert_control_decision('A', decision(effect('A', 'money', -100)))
    created = TriggerService(db).save(actor_user_id=10, candidate={
        'name': 'Followup', 'enabled': True, 'delay_moves': 1,
        'source': {'kind': 'decision_used', 'country': 'A', 'decision_id': d['id']},
        'conditions': [], 'action': {'kind': 'effects', 'effects': [effect('A', 'money', value)]}})
    assert created.status == 'created'
    DecisionWarService(db).select_decision(country='A', number=1)
    r = MoveService(db).progress(caps={}, expected_move=1)
    assert balances(r.state) == (-100, 0)
    assert len(r.failed_triggers) == 1 and not r.applied_triggers
    assert len(money_facts(r.state)) == 1


@pytest.mark.parametrize('accumulation', ['positive_applied_per_move', 'positive_requested_per_move'])
def test_incoming_gain_counts_while_balance_remains_negative(tmp_path, accumulation):
    from test_trigger_counters import counter, resource_source
    db = database(tmp_path, world(decisions={'A': decision(effect('A', 'money', -100), effect('A', 'money', 50))}))
    db.add_admin(10)
    d = counter(db, resource_source(resource='money', source_kinds=['decision_used'],
        threshold=25, accumulation=accumulation), reward='steel')
    r = MoveService(db).progress(caps={}, expected_move=1)
    assert balances(r.state) == (-50, 0)
    assert r.state['trigger_counter_progress'][d['id']]['total'] == 2
    assert r.state['countries']['A']['resources']['steel'] == 2
    assert len(r.applied_triggers) == 2
    assert [f['payload']['applied_delta'] for f in money_facts(r.state)] == [-100, 50]


@pytest.mark.parametrize('starting', [0, -100])
def test_construction_trade_and_deal_have_no_credit_spending(tmp_path, starting):
    s = world(money={'A': starting})
    s['countries']['A']['deals'] = [{'id': 'oil', 'resource': 'oil', 'price_per_unit': 10, 'max_per_move': 2}]
    db = database(tmp_path, s)
    service = CountryService(db)
    assert service.purchase_building(country='A', resource='factories', base_prices={'factories': 200},
        global_modifiers={}, modifier_key=None).status == 'insufficient'
    assert service.purchase_deal(country='A', deal_id='oil', quantity=1, move=1).status == 'insufficient'
    assert validate_trade(db.snapshot(), Trade('t', 'A', 'B', {'money': 1}, {}, {}, 0, 1)) == 'insufficient_resources'
    assert balances(db.snapshot()) == (starting, 0)


def test_debt_reload_export_import_and_mode_switch_preserve_balances_and_facts(tmp_path):
    db = database(tmp_path, world(decisions={'A': decision(effect('A', 'money', -100))}))
    db.add_sysadmin(91)
    MoveService(db).progress(caps={}, expected_move=1)
    before = db.snapshot()
    db = Database(db.path, remote_mirror=None)
    assert db.snapshot() == before
    exported = json.loads(_database_snapshot_document(db).input_file_content)
    imported = Database(tmp_path / 'import.json', remote_mirror=None)
    imported.replace_data(exported, event_mode='recovery')
    assert balances(imported.snapshot()) == (-100, 0)
    assert imported.snapshot()['event_facts'] == before['event_facts']
    assert imported.snapshot()['control_decision_history'] == before['control_decision_history']
    config = BotConfig(bot_token='123:test')
    runtime = RuntimeConfig(config, db, I18nManager(config))
    runtime.initialise()
    manager = RuntimeDatabaseManager(db, config, runtime)
    testing = Database(manager.testing_path, remote_mirror=None)
    testing.replace_data(world(money={'A': -25}))
    app = SimpleNamespace(bot_data={}, user_data={91: {'draft': 'stale'}})
    disk = db.path.read_bytes()
    manager.switch(app, actor_user_id=91, mode='testing')
    assert balances(manager.active.snapshot()) == (-25, 0)
    manager.switch(app, actor_user_id=91, mode='normal')
    assert balances(manager.active.snapshot()) == (-100, 0)
    assert manager.active.snapshot()['event_facts'] == before['event_facts']
    assert manager.generation == 2 and app.user_data[91] == {}
    assert db.path.read_bytes() == disk


def test_failed_write_and_competing_next_moves_commit_debt_and_production_once(tmp_path):
    s = world(decisions={'A': decision(effect('A', 'money', -100))})
    s['countries']['A']['resources']['factories'] = 1
    db = database(tmp_path, s)
    before, disk, save = db.snapshot(), db.path.read_bytes(), db._store.save
    db._store.save = Mock(side_effect=OSError('disk failed'))
    with pytest.raises(OSError, match='disk failed'):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert Database(db.path, remote_mirror=None).snapshot() == before
    db._store.save = Mock(wraps=save)
    def progress():
        try:
            MoveService(db).progress(caps={}, expected_move=1)
            return 'applied'
        except StaleMoveError:
            return 'stale'
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: progress(), range(2))) == ['applied', 'stale']
    assert db._store.save.call_count == 1
    assert balances(db.snapshot()) == (-50, 0)
    assert count(db.snapshot(), 'A', 1) == 1
    assert [f['payload']['applied_delta'] for f in money_facts(db.snapshot())] == [-100, 50]
    assert Database(db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.parametrize('change,expected', [
    ({'enabled': False}, False), ({'conditions': ['money >= 100']}, False),
    ({'effects': [effect('A', 'money', -125)]}, True),
])
def test_selection_revalidates_current_definition_at_transaction_time(tmp_path, change, expected):
    db = database(tmp_path, world())
    saved = db.upsert_control_decision('A', decision(effect('A', 'money', -100)))
    assert DecisionWarService(db).select_decision(country='A', number=1).status == 'saved'
    edited = db.upsert_control_decision('A', {**saved, **change})
    r = MoveService(db).progress(caps={}, expected_move=1)
    assert bool(r.applied_decisions) is expected
    assert count(r.state, 'A', 1) == int(expected)
    if expected:
        assert balances(r.state) == (-125, 0)
        assert r.applied_decision_uses['A']['revision'] == edited['revision']
        assert r.applied_decision_uses['A']['definition_id'] == edited['id']


@pytest.mark.parametrize('order', ['AB', 'BA'])
@pytest.mark.parametrize('initial,eligible', [(9, True), (10, False)])
def test_global_false_prerequisite_cannot_be_enabled_by_earlier_effect(order, initial, eligible):
    s = world(order, decisions={'A': decision({'type': 'add_global', 'name': 'tension', 'value': -1}),
        'B': decision(effect('B', 'steel', 1), conditions=['global.tension < 10'])})
    s['global_variables']['tension'] = initial
    r = resolve_move(s, caps={})
    assert ('B' in r.applied_decisions) is eligible


@pytest.mark.parametrize('order', ['AB', 'BA'])
def test_trade_and_war_conditions_use_transaction_s0(order):
    s = world(order, decisions={'A': decision(effect('B', 'money', -100)),
        'B': decision(effect('B', 'steel', 1), conditions=[
            {'war': {'country': 'acting', 'with': {'fixed': 'A'}}},
            {'completed_trade_count': {'country': 'acting', 'op': '==', 'value': 0}},
            {'all': [compare('B', 'money', '>=', 0), {'not': compare('B', 'money', '<', 0)}]},
        ])})
    s['wars'] = {'war': {'countries': ['A', 'B'], 'ended_at': None}}
    r = resolve_move(s, caps={})
    assert set(r.applied_decisions) == set('AB')
    assert balances(r.state) == (0, -100)


def test_s0_is_after_infrastructure_repair():
    s = world(decisions={'A': decision(effect('A', 'steel', 1), conditions=['factories >= 0'])})
    s['countries']['A']['resources']['factories'] = -3
    r = resolve_move(s, caps={})
    assert set(r.applied_decisions) == {'A'}
    assert r.state['countries']['A']['resources']['factories'] == 0
    assert r.state['countries']['A']['resources']['steel'] == 1


@pytest.mark.parametrize('target', ['A', 'B'])
@pytest.mark.parametrize('format', ['legacy', 'typed'])
def test_legacy_money_in_extras_keeps_storage_and_existing_mandatory_loss_floor(target, format):
    # Historical shadow storage is not a schema migration. Foreign extras retain
    # the established imposed-support floor, even for a legacy money spelling.
    d = decision(effect(target, 'money', -100))
    if format == 'legacy':
        d = legacy(d)
    s = world(decisions={'A': d})
    s['countries'][target]['resources'].pop('money')
    s['countries'][target]['extra_resources']['money'] = 0
    r = resolve_move(s, caps={})
    assert set(r.applied_decisions) == {'A'}
    c = r.state['countries'][target]
    assert c['extra_resources']['money'] == (-100 if target == 'A' else 0)
    assert 'money' not in c['resources']
    f = money_facts(r.state)[0]['payload']
    assert (f['requested_delta'], f['applied_delta']) == (-100, -100 if target == 'A' else 0)


def test_negative_money_ratio_base_keeps_existing_cap_semantics():
    s = world(decisions={'A': decision(effect('A', 'money', -100))})
    s['countries']['A']['resources']['divisions'] = 10
    s['countries']['A']['cap_exempt'] = {'divisions': 2}
    r = resolve_move(s, caps={'divisions': {'per_resource': {'money': 1}}})
    assert balances(r.state) == (-100, 0)
    assert r.state['countries']['A']['resources']['divisions'] == 0
    assert r.state['countries']['A']['cap_exempt']['divisions'] == 2


def test_default_negative_assignment_validation_also_applies_with_immediate_policy():
    s = world()
    before = deepcopy(s)
    with pytest.raises(EffectError, match='negative resource'):
        apply_effects(s, {'effects': [dict(effect('A', 'money', -1), type='set_resource')]},
            EvaluationContext('A', 1), policy=EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT)
    assert s == before
