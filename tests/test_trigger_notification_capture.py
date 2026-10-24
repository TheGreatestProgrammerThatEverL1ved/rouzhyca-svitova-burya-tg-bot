"""G11-Sa: real source dispatch and durable capture, temporary files only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

import bot.application.private_notifications as capture
from bot.application.admin_resources import AdminResourceService
from bot.application.countries import CountryService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.notification_delivery import DeliveryExpectation
from bot.application.notification_maintenance import NotificationMaintenanceService
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.domain.event_facts import reconcile_caps
from bot.domain.notification_delivery import DELIVERY_FAMILIES, DeliveryConflict
from bot.domain.private_notifications import NotificationValidationError, validate_extension
from test_private_notification_capture import _activate, _reload, _assert_original
from test_production_notification_capture import _world, activate as activate_production, groups, produce
from test_notification_worker import world, tick
from test_trigger_counters import resource_source, execute_trade
from test_trigger_sources import _choice

pytestmark = pytest.mark.core


def activate(db, **overrides):
    ext = db.snapshot().get('private_notifications')
    args = dict(actor_user_id=900, target_path=db.path, target_mode=db.database_mode,
                expected_instance_id=ext['instance_id'] if ext else None,
                expected_cutover=deepcopy(ext['cutovers'].get('trigger')) if ext else None)
    args.update(overrides)
    return NotificationMaintenanceService(db).activate_trigger(**args)


def notices(db):
    return groups(db, 'trigger')


def effect(value=7, target='acting', resource='money', kind='add_resource'):
    return dict(type=kind, target=target, resource=resource, value=value)


def trigger(db, source=None, effects=None, **overrides):
    candidate = dict(name='Private Trigger name', enabled=True,
                     source=source or dict(kind='opening_move', country='A', move=2),
                     conditions=[], action=dict(kind='effects', effects=effects or [effect()]))
    candidate.update(overrides)
    result = TriggerService(db).save(actor_user_id=901, candidate=candidate)
    assert result.status == 'created'
    return result.definition


def spirit(db, active=True):
    result = SpiritService(db).save(actor_user_id=901, candidate=dict(
        id='s:opaque', country='A', name='<Spirit & name>', description='PRIVATE description',
        active=active, modifiers=dict(factory_production=2)))
    assert result.status == 'created'
    return result.spirit


def assert_capture(db, expected=7):
    group, = notices(db)
    content = group['content']
    assert [c['applied_delta'] for c in content['changes']] == [expected]
    state = db.snapshot()
    occurrence = state['trigger_occurrences'][content['cause_id']]
    assert occurrence['status'] == 'applied'
    assert content['source'] == dict(kind='trigger_occurrence', id=occurrence['trigger']['id'],
        occurrence_id=occurrence['id'], revision=occurrence['trigger']['revision'])
    for change in content['changes']:
        assert {k: v for k, v in change.items() if k != 'fact_id'} == state['event_facts'][change['fact_id']]['payload']
    assert all(row['status'] == 'pending' and row['attempt_count'] == 0
               for row in group['transport']['recipients'].values())
    validate_extension(state, mode=db.database_mode)
    assert _reload(db).snapshot() == state
    return content


@pytest.mark.parametrize('kind', ['opening_move', 'world_war_changed', 'war_started', 'war_ended',
    'world_war_war_active', 'war_duration', 'wt_threshold_fired', 'resource_gain',
    'construction_count', 'completed_trade_count'])
def test_source_types_capture_only_applied_reward_facts(tmp_path, kind):
    db = _world(tmp_path)
    source = dict(kind=kind, country='A')
    source.update({
        'opening_move': dict(move=2), 'world_war_changed': dict(to=1),
        'war_duration': dict(minimum_moves=1, repeat='once_per_war'),
        'wt_threshold_fired': dict(threshold='25'),
        'resource_gain': {k: v for k, v in resource_source().items() if k not in {'kind', 'country'}},
        'construction_count': dict(types=['factories'], threshold=1, repeat='each_threshold'),
        'completed_trade_count': dict(types=['silent'], threshold=1, repeat='each_threshold'),
    }.get(kind, {}))
    trigger(db, source)
    activate(db)
    if kind == 'opening_move':
        produce(db)
    elif kind in {'world_war_changed', 'world_war_war_active'}:
        if kind == 'world_war_war_active':
            db.start_war('A', 'B')
        WtRuleService(db).set_world_war(actor_user_id=901, expected=0, value=1)
    elif kind in {'war_started', 'war_ended', 'war_duration'}:
        war = db.start_war('A', 'B')
        if kind == 'war_ended':
            db.end_war('A', 'B', occurrence_id=war['id'])
    elif kind == 'wt_threshold_fired':
        db.update_global(dict(tension=25))
    elif kind == 'resource_gain':
        AdminResourceService(db).adjust_single(country='A', resource='happiness', delta=10)
    elif kind == 'construction_count':
        assert CountryService(db).purchase_building(country='A', resource='factories', quantity=1,
            base_prices={'factories': 10}, global_modifiers={}, modifier_key=None).status == 'success'
    else:
        assert execute_trade(db, 'one').status == 'success'
    content = assert_capture(db)
    assert content['source_metadata'] == dict(attribution='trigger', origin_kind=kind,
        timing='direct', label=None, spirit=None)
    assert {db.snapshot()['event_facts'][f]['source']['kind'] for f in content['fact_ids']} == {'trigger_occurrence'}


def test_delayed_decision_trigger_uses_accepted_revision_and_never_copies_parent(tmp_path):
    db = _world(tmp_path)
    decision = db.upsert_control_decision('A', dict(number=1, name='Decision', resource_changes={'money': 11}))
    definition = trigger(db, dict(kind='decision_used', country='A', decision_id=decision['id']),
                         delay_moves=2, id='opaque:definition:0')
    activate(db)
    DecisionWarService(db).select_decision(country='A', number=1)
    produce(db)
    assert notices(db) == []
    TriggerService(db).save(actor_user_id=901, candidate={**definition, 'name': 'Edited',
        'action': dict(kind='effects', effects=[effect(999)])}, expected_revision=1)
    db = _reload(db)
    produce(db, 2)
    content = assert_capture(db)
    assert content['source']['revision'] == 1
    assert content['source_metadata'] == dict(attribution='decision_trigger', origin_kind='decision_used',
        timing='delayed', label=None, spirit=None)
    assert len(content['fact_ids']) == 1
    assert any(f['source']['kind'] == 'decision_used' for f in db.snapshot()['event_facts'].values())


@pytest.mark.parametrize('kind', ['spirit_tick', 'spirit_changed'])
def test_verified_own_spirit_uses_exact_revision_witness_and_freezes_name(tmp_path, kind):
    db = _world(tmp_path)
    spirit(db, active=False)
    source = dict(kind=kind, country='A', spirit_id='s:opaque')
    source.update(dict(anchor='activation', first_move=0, interval_moves=1) if kind == 'spirit_tick' else dict(active=True))
    trigger(db, source)
    activate(db)
    SpiritService(db).set_active(actor_user_id=901, spirit_id='s:opaque', active=True, expected_revision=1)
    content = assert_capture(db)
    metadata = content['source_metadata']
    assert metadata['attribution'] == 'own_spirit'
    assert metadata['timing'] == ('recurring' if kind == 'spirit_tick' else 'direct')
    assert metadata['spirit']['label'] == '<Spirit & name>' and metadata['spirit']['revision'] == 2
    current = db.snapshot()['spirits']['s:opaque']
    SpiritService(db).save(actor_user_id=901, candidate={**current, 'name': 'New name'}, expected_revision=2)
    assert notices(db)[0]['content'] == content
    assert _reload(db).snapshot() == db.snapshot()
    if kind == 'spirit_tick':
        produce(db)
        # Rename has no retained revision event: a later name cannot be guessed.
        assert notices(db)[-1]['content']['source_metadata']['spirit'] is None


@pytest.mark.parametrize('evidence', ['missing', 'foreign', 'late-revision', 'condition-only', 'once'])
def test_uncertain_or_foreign_spirit_is_generic_without_private_metadata(tmp_path, evidence):
    db = _world(tmp_path)
    spirit(db, active=False)
    source = dict(kind='spirit_tick', country='A', spirit_id='s:opaque', anchor='campaign', first_move=2, interval_moves=1)
    effects = [effect(target={'fixed': 'B'})] if evidence == 'foreign' else [effect()]
    if evidence == 'condition-only':
        source = dict(kind='opening_move', country='A', move=2)
    if evidence == 'once':
        source = dict(kind='spirit_changed', country='A', spirit_id='s:opaque', active=True, repeat='once')
    trigger(db, source, effects, conditions=['money > 0'])
    activate(db)
    if evidence == 'missing':
        # Simulate a compatible legacy active Spirit with no revision-bearing transition.
        db.commit(lambda s: s['spirits']['s:opaque'].update(active=True))
        produce(db)
    elif evidence == 'late-revision':
        SpiritService(db).set_active(actor_user_id=901, spirit_id='s:opaque', active=True, expected_revision=1)
        with db.batch_update():
            produce(db)
            SpiritService(db).set_active(actor_user_id=901, spirit_id='s:opaque', active=False, expected_revision=2)
            SpiritService(db).set_active(actor_user_id=901, spirit_id='s:opaque', active=True, expected_revision=3)
    else:
        SpiritService(db).set_active(actor_user_id=901, spirit_id='s:opaque', active=True, expected_revision=1)
        if evidence != 'once':
            produce(db)
    content = assert_capture(db)
    assert content['source_metadata']['spirit'] is None
    assert content['source_metadata']['attribution'] == 'trigger'
    assert content['country'] == ('B' if evidence == 'foreign' else 'A')
    assert 'PRIVATE' not in json.dumps(content) and '<Spirit' not in json.dumps(content)
    assert 'conditions' not in content and 'context' not in content


def test_recurring_ticks_are_separate_and_modifier_only_spirit_produces_no_notice(tmp_path):
    db = _world(tmp_path)
    activate(db)
    spirit(db)
    assert notices(db) == []
    trigger(db, dict(kind='spirit_tick', country='A', spirit_id='s:opaque', anchor='campaign', first_move=2, interval_moves=1))
    produce(db)
    db = _reload(db)
    produce(db, 2)
    assert [g['content']['move'] for g in notices(db)] == [2, 3]
    assert len({g['content']['source']['occurrence_id'] for g in notices(db)}) == 2
    assert all(g['content']['source_metadata']['attribution'] == 'own_spirit' for g in notices(db))


def test_chain_grouping_foreign_privacy_pools_and_opposing_deltas(tmp_path):
    db = _world(tmp_path)
    parent = trigger(db, effects=[effect(20), effect(-20), effect(4, resource='divisions'),
        effect(3, resource='divisions', kind='add_cap_exempt'), effect(9, target={'fixed': 'B'}),
        effect(2, target={'fixed': 'C'})], conditions=['B.money > 0'], id='parent:0')
    child = trigger(db, resource_source(resource='money', source_kinds=['trigger_occurrence'], threshold=20),
                    [effect(5, resource='oil')], id='parent:0:0')
    activate(db)
    produce(db)
    captured = [g['content'] for g in notices(db)]
    assert len(captured) == 4
    own = next(c for c in captured if c['source']['id'] == parent['id'] and c['country'] == 'A')
    assert [c['applied_delta'] for c in own['changes']] == [20, -20, 4, 3]
    assert [c['pool'] for c in own['changes']] == ['regular', 'regular', 'aggregate', 'cap_exempt']
    assert own['recipient_ids'] == [101, 103]
    assert next(c for c in captured if c['country'] == 'B')['recipient_ids'] == [102, 103]
    assert next(c for c in captured if c['country'] == 'C')['recipient_ids'] == []
    descendant = next(c for c in captured if c['source']['id'] == child['id'])
    assert descendant['cause_id'] != own['cause_id']
    assert [c['applied_delta'] for c in descendant['changes']] == [5]
    assert len({f for c in captured for f in c['fact_ids']}) == sum(len(c['fact_ids']) for c in captured)
    for content in captured:
        assert content['source_metadata']['label'] is None
        assert 'B.money' not in json.dumps(content) and 'Private Trigger name' not in json.dumps(content)
    assert _reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('status', ['skipped', 'failed', 'dispatched', 'zero'])
def test_unapplied_or_zero_occurrences_do_not_create_groups_but_successful_sibling_does(tmp_path, status):
    db = _world(tmp_path)
    options = dict(conditions=['money > 99999']) if status == 'skipped' else {}
    if status == 'dispatched':
        options['action'] = _choice()
    bad = trigger(db, effects=[effect(-99999)] if status == 'failed' else [effect(0)], **options)
    good = trigger(db, effects=[effect(6)])
    activate(db)
    produce(db)
    content = assert_capture(db, 6)
    assert content['source']['id'] == good['id']
    assert next(o for o in db.snapshot()['trigger_occurrences'].values() if o['trigger']['id'] == bad['id'])['status'] == (
        'applied' if status == 'zero' else status)


@pytest.mark.parametrize('decision_source', [False, True])
def test_resolution_terminal_effects_are_separate_but_child_trigger_grants_are_captured(tmp_path, decision_source):
    db = _world(tmp_path)
    action = _choice()
    action['stages'][0]['options'][0]['effects'] = [effect(12)]
    if decision_source:
        decision = db.upsert_control_decision('A', dict(number=1, name='Decision', resource_changes={'money': 3}))
        trigger(db, dict(kind='decision_used', country='A', decision_id=decision['id']), delay_moves=1, action=action)
        DecisionWarService(db).select_decision(country='A', number=1)
    else:
        trigger(db, action=action)
    trigger(db, resource_source(resource='money', source_kinds=['resolution'], threshold=12), [effect(5)])
    activate(db)
    produce(db)
    assert notices(db) == []
    request, = db.snapshot()['resolutions'].values()
    result = ResolutionService(db).respond(resolution_id=request['id'], expected_revision=1,
        stage_id='choice', expected_stage_revision=1, option_id='yes', actor_user_id=101)
    assert result.status == 'resolved'
    content = assert_capture(db, 5)
    assert all(db.snapshot()['event_facts'][f]['source']['kind'] == 'trigger_occurrence' for f in content['fact_ids'])


@pytest.mark.parametrize('caps,expected', [({'money': {'max': 35}}, [5]),
    ({'money': {'max': 30}}, []), ({'money': {'min': 60}}, [-10, 10])])
def test_final_caps_keep_actual_allocation_and_omit_zero(tmp_path, caps, expected):
    db = _world(tmp_path)
    db.commit(lambda s: s['countries']['A'].update(resource_caps=caps))
    value = -10 if 'min' in caps['money'] else 10
    trigger(db, effects=[effect(value), effect(value)])
    activate(db)
    MoveService(db).progress(caps=caps, expected_move=1, actor_user_id=901)
    changes = [c for g in notices(db) for c in g['content']['changes']]
    assert [c['applied_delta'] for c in changes] == expected
    if changes:
        assert all(c['requested_delta'] == value for c in changes)


def test_outer_batch_freezes_final_reconciliation_and_registered_electorate(tmp_path):
    db = _world(tmp_path)
    trigger(db, effects=[effect(20)])
    activate(db)
    before = db.snapshot()
    with db.batch_update():
        produce(db)
        def final(s):
            s['countries']['A']['resources']['money'] -= 5
            reconcile_caps(s, since_sequence=before['sequence']['event_fact_id'], haircuts={('A', 'money'): 5})
            s['players']['101']['registered'] = False
        db.commit(final)
        db.register_player(106)
        db.add_player_country(106, 'A')
        assert notices(db) == []
    content = assert_capture(db, 15)
    assert content['recipient_ids'] == [103, 106]
    db.remove_player_country(106, 'A')
    db.register_player(107)
    db.add_player_country(107, 'A')
    assert notices(db)[0]['content'] == content


@pytest.mark.parametrize('failure', ['projection', 'save', 'serialization', 'fsync', 'replace'])
def test_failures_restore_gameplay_occurrences_facts_groups_and_allocator(tmp_path, monkeypatch, failure):
    db = _world(tmp_path)
    trigger(db)
    activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        if failure == 'projection':
            real = capture.project_notifications
            def fail(*args, **kwargs):
                real(*args, **kwargs)
                assert args[0]['private_notifications']['groups']
                raise RuntimeError('projection')
            patch.setattr(capture, 'project_notifications', fail)
        elif failure == 'save':
            patch.setattr(db._store, 'save', Mock(side_effect=OSError('save')))
        elif failure == 'serialization':
            patch.setattr('bot.persistence.json.dump', Mock(side_effect=TypeError('serialization')))
        elif failure == 'fsync':
            patch.setattr('bot.persistence.os.fsync', Mock(side_effect=OSError('fsync')))
        else:
            patch.setattr(Path, 'replace', Mock(side_effect=OSError('replace')))
        with pytest.raises((OSError, TypeError, RuntimeError)):
            produce(db)
    _assert_original(db, before, disk)
    assert _reload(db).snapshot() == before
    produce(db)
    assert assert_capture(db)['id'].endswith(':1')


def test_legacy_cutover_is_independent_prospective_authorized_cas_and_atomic(tmp_path, monkeypatch):
    db = _world(tmp_path)
    trigger(db, dict(kind='world_war_changed', country='A', to=1))
    WtRuleService(db).set_world_war(actor_user_id=901, expected=0, value=1)
    assert 'private_notifications' not in _reload(db).snapshot()
    before, disk = db.snapshot(), db.path.read_bytes()
    for actor in (101, 901, True):
        with pytest.raises(PermissionError):
            activate(db, actor_user_id=actor)
    for overrides in ({'target_mode': 'testing'}, {'target_path': tmp_path / 'other'}):
        with pytest.raises(ValueError, match='target'):
            activate(db, **overrides)
    with monkeypatch.context() as patch:
        patch.setattr(db._store, 'save', Mock(side_effect=OSError('save')))
        with pytest.raises(OSError):
            activate(db)
    _assert_original(db, before, disk)
    ext = activate(db)
    assert ext['cutovers']['trigger']['after_event_fact_sequence'] == before['sequence']['event_fact_id']
    assert ext['groups'] == {} and set(ext['cutovers']) == {'trigger'}
    assert activate(db) == ext
    with pytest.raises(ValueError, match='stale'):
        activate(db, expected_instance_id=None, expected_cutover=None)
    db.commit(lambda s: None)
    assert notices(db) == []
    _activate(db)
    activate_production(db)
    trigger(db)
    produce(db)
    assert len(notices(db)) == 1
    assert set(db.snapshot()['private_notifications']['cutovers']) == {'wt', 'production', 'trigger'}


@pytest.mark.parametrize('mode', ['normal', 'testing', 'showcase'])
def test_reload_mode_isolation_import_archives_and_disables_without_backfill(tmp_path, mode):
    db = _world(tmp_path / 'source', mode)
    trigger(db, dict(kind='war_started', country='A'))
    activate(db)
    db.start_war('A', 'B')
    content = assert_capture(db)
    assert content['mode'] == mode
    wrong_mode = 'testing' if mode == 'normal' else 'normal'
    wrong = _reload(db, mode=wrong_mode)
    before, disk = wrong.snapshot(), wrong.path.read_bytes()
    with pytest.raises(NotificationValidationError, match='mode'):
        wrong.start_war('A', 'C')
    _assert_original(wrong, before, disk)
    target = _world(tmp_path / 'target', wrong_mode)
    target.replace_data(db.snapshot(), event_mode='recovery')
    state = target.snapshot()
    assert state['private_notification_archives'][-1]['original_extension'] == db.snapshot()['private_notifications']
    assert state['private_notifications']['cutovers'] == state['private_notifications']['groups'] == {}
    target.start_war('A', 'C')
    activate(target)
    assert notices(target) == []
    target.end_war('A', 'C')
    target.start_war('A', 'C')
    assert len(notices(target)) == 1


@pytest.mark.parametrize('damage', [
    lambda c: c['source'].update(id='other'), lambda c: c['source'].update(revision=99),
    lambda c: c.update(cause_id='other'), lambda c: c['source_metadata'].update(attribution='own_spirit'),
    lambda c: c['source_metadata'].update(origin_kind='decision_used'),
    lambda c: c['changes'][0].update(applied_delta=999),
    lambda c: c['source_metadata'].update(spirit=dict(id='foreign', revision=1, label='Secret', evidence_fact_id='event:1')),
])
def test_malformed_capture_stays_intact_inert_and_future_capture_fails_closed(tmp_path, damage):
    db = _world(tmp_path)
    trigger(db, dict(kind='war_started', country='A'))
    activate(db)
    db.start_war('A', 'B')
    state = db.snapshot()
    damage(next(iter(state['private_notifications']['groups'].values()))['content'])
    db.path.write_text(json.dumps(state))
    db = _reload(db)
    assert db.snapshot()['private_notifications'] == state['private_notifications']
    db.commit(lambda s: s['countries']['A'].update(goal='Unrelated edit'))
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError):
        db.start_war('A', 'C')
    _assert_original(db, before, disk)


@pytest.mark.anyio
@pytest.mark.parametrize('mixed', [False, True])
async def test_capture_only_trigger_cannot_claim_render_send_or_consume_worker_scan(world, mixed):
    env = world
    if not mixed:
        env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    trigger(env.db)
    activate(env.db)
    if mixed:
        activate_production(env.db)
        env.db.commit(lambda s: s['countries']['A']['resources'].update(factories=1, happiness=80))
    produce(env.db)
    captured = notices(env.db)
    content = captured[0]['content']
    expected = DeliveryExpectation(content['instance_id'], content['mode'], env.manager.generation,
                                   content['id'], 101, 'pending', 0, None)
    before, disk = env.db.snapshot(), env.db.path.read_bytes()
    with pytest.raises(DeliveryConflict, match='capture-only'):
        env.worker._service(env.db, env.manager.generation).claim(expected, lease_seconds=120)
    _assert_original(env.db, before, disk)
    env.worker.settings = replace(env.worker.settings, scan_limit=1)
    env.worker.render = Mock(wraps=env.worker.render)
    for _ in range(5):
        env.clock.now += 1000
        env.mono.now += 1000
        await tick(env)
    assert notices(env.db) == captured
    assert DELIVERY_FAMILIES == {'wt', 'production'}
    assert env.worker.inspect()['pending_groups'] == 0
    assert {call.args[0]['family'] for call in env.worker.render.call_args_list} == (
        {'wt', 'production'} if mixed else set())
    assert bool(env.calls) == mixed
    with pytest.raises(ValueError):
        env.adapter.render(content, env.db, 101)


def test_deferred_boundary_and_activation_reject_pending_gameplay(tmp_path):
    from bot.domain.effects import apply_effects
    from bot.domain.structured_conditions import EvaluationContext
    db = _world(tmp_path)
    trigger(db, resource_source(resource='money', threshold=10), [effect(7, resource='oil')])
    activate(db)
    disk = db.path.read_bytes()
    db.commit(lambda s: apply_effects(s, {'effects': [effect(10)]}, EvaluationContext('A', 1),
        source_kind='admin_resource', source_id='deferred', cause_id='deferred'), defer_sync=True)
    assert notices(db) == [] and db.path.read_bytes() == disk
    with pytest.raises(ValueError, match='durable'):
        activate(db)
    db.commit(lambda s: None)
    assert_capture(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError, match='durable'):
        with db.batch_update():
            produce(db)
            activate(db)
    _assert_original(db, before, disk)


def test_concurrent_cutover_and_event_delivery_are_idempotent(tmp_path):
    db = _world(tmp_path)
    trigger(db, dict(kind='world_war_changed', country='A', to=1))
    def establish(_):
        try:
            return activate(db, expected_instance_id=None, expected_cutover=None)
        except ValueError:
            return 'stale'
    with ThreadPoolExecutor(max_workers=2) as pool:
        established = list(pool.map(establish, range(2)))
    assert sum(isinstance(result, dict) for result in established) == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: WtRuleService(db).set_world_war(
            actor_user_id=901, expected=0, value=1), range(2)))
    assert results.count('updated') == 1
    assert_capture(db)
    db.commit(lambda s: None)
    assert len(notices(db)) == 1


@pytest.mark.parametrize('cap_kind', ['fixed', 'ratio'])
def test_military_caps_preserve_exempt_and_aggregate_facts(tmp_path, cap_kind):
    db = _world(tmp_path)
    db.commit(lambda s: s['countries']['A'].update(cap_exempt={'divisions': 7}))
    trigger(db, effects=[effect(20, resource='divisions')])
    activate(db)
    caps = {'divisions': {'max': 5} if cap_kind == 'fixed' else {'per_resource': {'steel': .05}}}
    MoveService(db).progress(caps=caps, expected_move=1, actor_user_id=901)
    content = assert_capture(db, 5)
    assert content['changes'][0]['pool'] == 'aggregate'
    assert content['changes'][0]['before'] == 7 and content['changes'][0]['after'] == 12
    assert content['changes'][0]['requested_delta'] == 20
    assert db.snapshot()['countries']['A']['cap_exempt']['divisions'] == 7


def test_capture_does_not_change_gameplay_and_preserves_compatible_unknown_fields(tmp_path):
    disabled = _world(tmp_path / 'disabled')
    enabled = _world(tmp_path / 'enabled')
    for db in (disabled, enabled):
        trigger(db, id='same-trigger', effects=[effect(9), effect(2, target={'fixed': 'B'})])
    activate(enabled)
    state = enabled.snapshot()
    state['private_notifications']['compatible_future_field'] = {'keep': True}
    enabled.path.write_text(json.dumps(state))
    enabled = _reload(enabled)
    for db in (disabled, enabled):
        produce(db)
    for key in ('countries', 'sequence', 'event_facts', 'trigger_occurrences', 'wt_threshold_receipts'):
        assert disabled.snapshot()[key] == enabled.snapshot()[key]
    assert enabled.snapshot()['private_notifications']['compatible_future_field'] == {'keep': True}
    assert _reload(enabled).snapshot() == enabled.snapshot()


@pytest.mark.parametrize('damage', ['suffix', 'cause', 'country', 'status'])
def test_unverifiable_new_trigger_fact_rolls_back_instead_of_guessing_source(tmp_path, monkeypatch, damage):
    db = _world(tmp_path)
    trigger(db)
    activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    project = capture.project_notifications
    def corrupt(candidate, original, **kwargs):
        fact = next(f for f in candidate['event_facts'].values() if f['source']['kind'] == 'trigger_occurrence')
        if damage == 'suffix':
            fact['source']['id'] += ':0'
        elif damage == 'cause':
            fact['cause_id'] = 'unrelated'
        elif damage == 'country':
            fact['country'] = 'B'
        else:
            candidate['trigger_occurrences'][fact['cause_id']]['status'] = 'skipped'
        project(candidate, original, **kwargs)
    monkeypatch.setattr(capture, 'project_notifications', corrupt)
    with pytest.raises(NotificationValidationError):
        produce(db)
    _assert_original(db, before, disk)
