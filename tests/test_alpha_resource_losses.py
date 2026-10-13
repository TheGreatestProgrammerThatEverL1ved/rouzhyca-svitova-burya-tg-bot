"""Zero-floored imposed losses without weakening purchases or accepted history."""
from copy import deepcopy
import asyncio
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService, ResolutionService
from bot.database import Database
from bot.domain.effects import apply_effects, EffectError
from bot.domain.structured_conditions import EvaluationContext
from bot.domain.state_changes import projection_has_negative
from bot.domain.resources import BASE_RESOURCES
from bot.telegram.resolutions import broadcast_control_decision_outcome
from test_alpha_campaign_display import context
from test_production_1910 import production_campaign_bytes, config, db, funded, COUNTRY, request, use, respond, reload
from test_resolutions import world, _create, _respond, _stage


@pytest.mark.parametrize('support', [0, 1, 2, 3])
@pytest.mark.parametrize('option_index,target,resource', [
    (0, 'poland', 'elite_support'), (1, 'unr', 'political_power'),
])
def test_real_galicia_both_branches_pending_reload_actual_deltas(db, config, support, option_index, target, resource):
    funded(db)
    use(db, 'austria-hungary', 1)
    r = request(db, 'austria-hungary', 1)
    option = r['stages'][0]['options'][option_index]
    assert all('clamp_at_zero' not in effect for effect in option['effects'])
    target_name = COUNTRY[target]
    db.commit(lambda state: state['countries'][target_name]['extra_resources'].update({resource: support}))
    accepted = deepcopy(db.snapshot()['resolutions'])
    history = deepcopy(db.snapshot()['control_decision_history'])
    facts = deepcopy(db.snapshot()['event_facts'])
    # Ordinary startup reload, with no reset, bootstrap rerun or request migration.
    db = reload(db)
    assert db.snapshot()['resolutions'] == accepted
    assert db.snapshot()['control_decision_history'] == history
    assert db.snapshot()['event_facts'] == facts
    before = db.snapshot()['countries']
    expected = deepcopy(before)
    for effect in option['effects']:
        country = COUNTRY['austria-hungary'] if effect['target'] == 'acting' else effect['target']['fixed']
        field = 'resources' if effect['resource'] in BASE_RESOURCES else 'extra_resources'
        expected[country][field][effect['resource']] = max(0, expected[country][field][effect['resource']] + effect['value'])
    if option_index == 1:
        # Poland's existing happiness-gain Trigger produces two support rewards.
        expected[COUNTRY['poland']]['extra_resources']['elite_support'] += 2
    result = respond(db, r, option['id'], 2)
    assert result.status == 'resolved'
    state = db.snapshot()
    assert state['countries'] == expected
    assert state['countries'][target_name]['extra_resources'][resource] == 0
    assert state['control_decision_history'] == history
    for key, value in facts.items():
        assert state['event_facts'][key] == value
    terminal = result.resolution
    for key in ('source', 'stages', 'target_bindings', 'available_move'):
        assert terminal[key] == r[key]
    applied = next(e for e in terminal['outcome']['effects'] if e.get('resource') == resource and e['country'] == target_name)
    assert applied['before'] == support and applied['after'] == 0
    fact = next(f for f in state['event_facts'].values() if f['cause_id'] == r['id'] and f['payload'].get('resource') == resource)
    assert fact['payload']['requested_delta'] == -3
    assert fact['payload']['applied_delta'] == -support
    ctx = context(db, config)
    asyncio.run(broadcast_control_decision_outcome(ctx, db, terminal))
    texts = [c.kwargs['text'] for c in ctx.bot.send_message.await_args_list]
    assert texts
    label = 'Elite support' if resource == 'elite_support' else 'Political power'
    assert any(label + (' −' + str(support) if support else ' +0') in text for text in texts)
    assert respond(db, r, option['id'], 2).status == 'already_resolved'
    assert reload(db).snapshot() == state


def effect(resource, value, target=None, **flags):
    return {'type': 'add_resource', 'target': target or 'acting',
            'resource': resource, 'value': value, **flags}


@pytest.mark.parametrize('legacy', [False, True])
@pytest.mark.parametrize('resource', ['happiness', 'support'])
def test_foreign_loss_preview_commit_facts_and_legacy_agree(resource, legacy):
    state = {'countries': {
        'A': {'resources': {'money': 10}, 'extra_resources': {}},
        'B': {'resources': {'happiness': 1}, 'extra_resources': {'support': 1}}},
        'global_variables': {'move_number': 1}}
    definition = ({'country_resource_changes': {'B': {resource: -3}}, 'resource_changes': {'money': -2}}
        if legacy else {'effects': [effect(resource, -3, {'fixed': 'B'}), effect('money', -2)]})
    assert projection_has_negative(state, 'A', definition) is False
    outcomes = apply_effects(state, definition, EvaluationContext('A', 1),
                            source_kind='control_decision', source_id='penalty', cause_id='use')
    loss = next(e for e in outcomes if e['country'] == 'B')
    assert loss['before'] == 1 and loss['after'] == 0
    assert state['countries']['A']['resources']['money'] == 8
    fact = next(f for f in state['event_facts'].values() if f['country'] == 'B')
    assert fact['payload']['requested_delta'] == -3 and fact['payload']['applied_delta'] == -1


@pytest.mark.parametrize('resource', ['happiness', 'support'])
def test_imposed_loss_does_not_relax_acting_cost_or_explicit_false(resource):
    state = {'countries': {
        'A': {'resources': {'happiness': 1}, 'extra_resources': {'support': 1}},
        'B': {'resources': {'happiness': 1}, 'extra_resources': {'support': 1}}},
        'global_variables': {'move_number': 1}}
    original = deepcopy(state)
    for cost in (effect(resource, -3),
                 effect(resource, -3, {'fixed': 'B'}, clamp_at_zero=False),
                 effect(resource, -3, {'fixed': 'a'})):
        definition = {'effects': [effect(resource, -3, {'fixed': 'B'}), cost]}
        assert projection_has_negative(state, 'A', definition)
        with pytest.raises(EffectError):
            apply_effects(state, definition, EvaluationContext('A', 1),
                          source_kind='control_decision', source_id='cost', cause_id='use')
        assert state == original


@pytest.mark.parametrize('invalid', [
    {'type': 'set_resource', 'target': 'acting', 'resource': 'money', 'value': -1},
    effect('money', -11),
    effect('money', 2, {'fixed': 'missing'}),
])
def test_clamped_penalty_invalid_sibling_rolls_back_everything(invalid):
    state = {'countries': {
        'A': {'resources': {'money': 10}, 'extra_resources': {}},
        'B': {'resources': {'happiness': 1}, 'extra_resources': {'support': 1}}},
        'global_variables': {'move_number': 1}}
    original = deepcopy(state)
    with pytest.raises(EffectError):
        apply_effects(state, {'effects': [effect('support', -3, {'fixed': 'B'}), invalid]},
                      EvaluationContext('A', 1), source_kind='resolution', source_id='r', cause_id='r')
    assert state == original


@pytest.mark.parametrize('kind', ['choice', 'country_approval', 'admin_approval'])
def test_resolver_penalty_all_stage_types_atomic_save_failure_and_retry(world, kind):
    db, service = world
    db.commit(lambda state: state['countries']['B']['extra_resources'].update(support=1))
    stage = _stage(kind=kind, country='A', options=[
        {'id': 'yes', 'label': 'Apply', 'result': 'success', 'effects': [
            effect('support', -3, {'fixed': 'B'}), effect('money', 2)]}])
    r = _create(service, stages=[stage])
    before, disk = db.snapshot(), db.path.read_bytes()
    save = db._store.save
    db._store.save = Mock(side_effect=OSError('disk failed'))
    with pytest.raises(OSError):
        _respond(service, r, actor=90 if kind == 'admin_approval' else 11)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db._store.save = save
    assert _respond(service, r, actor=90 if kind == 'admin_approval' else 11).status == 'resolved'
    assert db.snapshot()['countries']['B']['extra_resources']['support'] == 0
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.parametrize('military', ['divisions', 'ships'])
@pytest.mark.parametrize('loss,regular,exempt', [(-2, 0, 3), (-4, 0, 1), (-9, 0, 0)])
def test_explicit_mandatory_military_loss_uses_regular_then_exempt(military, loss, regular, exempt):
    state = {'countries': {'A': {'resources': {military: 2},
                                'extra_resources': {}, 'cap_exempt': {military: 3}}},
             'global_variables': {'move_number': 1}}
    outcomes = apply_effects(state, {'effects': [effect(military, loss, clamp_at_zero=True)]},
                            EvaluationContext('A', 1), source_kind='trigger_occurrence', source_id='t', cause_id='t')
    assert state['countries']['A']['resources'][military] == regular
    assert state['countries']['A']['cap_exempt'][military] == exempt
    assert outcomes[0]['after'] == regular + exempt
    fact = state['event_facts']['event:1']
    assert fact['payload']['applied_delta'] == regular + exempt - 5
    strict = deepcopy(state)
    with pytest.raises(EffectError):
        apply_effects(state, {'effects': [effect(military, -10, clamp_at_zero=False)]},
                      EvaluationContext('A', 1))
    assert state == strict


@pytest.mark.parametrize('path', ['immediate', 'scheduled', 'trigger_effect', 'trigger_resolution'])
def test_foreign_support_loss_across_execution_paths(world, path):
    from bot.application.triggers import TriggerService
    db, service = world
    db.add_admin(90)
    db.commit(lambda state: state['countries']['B']['extra_resources'].update(support=1))
    effects = [effect('support', -3, {'fixed': 'B'}), effect('money', 2)]
    if path == 'immediate':
        db.upsert_control_decision('A', {'number': 1, 'name': 'Consequence', 'effects': effects})
        assert DecisionWarService(db).select_decision(country='A', number=1).status == 'saved'
    elif path == 'scheduled':
        db.create_scheduled_effect({'id': 'loss', 'name': 'Loss', 'scope': 'country',
            'target_mode': 'one', 'target_countries': ['A'], 'start_move': 1,
            'every_moves': 1, 'effects': effects})
    else:
        action = ({'kind': 'effects', 'effects': effects} if path == 'trigger_effect' else
                  {'kind': 'resolution', 'title': 'Imposed consequence', 'description': '',
                   'stages': [_stage(options=[{'id': 'yes', 'label': 'Apply', 'result': 'success', 'effects': effects}])]})
        assert TriggerService(db).save(actor_user_id=90, candidate={
            'name': 'Loss', 'enabled': True, 'conditions': [],
            'source': {'kind': 'opening_move', 'country': 'A', 'move': 2}, 'action': action}).status == 'created'
    MoveService(db).progress(caps={}, expected_move=1)
    if path == 'trigger_resolution':
        r = service.list_pending()[0]
        accepted = service.get(r['id'])
        assert _respond(service, accepted).status == 'resolved'
    assert db.snapshot()['countries']['B']['extra_resources']['support'] == 0
    assert db.snapshot()['countries']['A']['resources']['money'] == 12
    assert reload(db).snapshot() == db.snapshot()
