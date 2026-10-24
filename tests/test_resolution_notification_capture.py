"""G11-Ra: capture terminal applied facts, never admit Resolution delivery."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

import bot.application.private_notifications as capture
from bot.application.notification_maintenance import NotificationMaintenanceService
from bot.application.resolutions import ResolutionService
from bot.domain.event_facts import reconcile_caps, resource_change
from bot.domain.notification_delivery import DELIVERY_FAMILIES, DeliveryConflict
from bot.domain.private_notifications import NotificationValidationError, validate_extension
from bot.telegram.private_wt_notifications import notification_pages
from test_private_notification_capture import _activate, _reload, _assert_original
from test_production_notification_capture import _world, activate as activate_production, groups, produce
from test_trigger_notification_capture import activate as activate_trigger, effect, trigger
from test_trigger_counters import resource_source
from test_trigger_sources import _choice
from test_resolutions import _create, _respond, _stage
from test_notification_worker import world, tick

pytestmark = pytest.mark.core


def activate(db, **overrides):
    ext = db.snapshot().get('private_notifications')
    args = dict(actor_user_id=900, target_path=db.path, target_mode=db.database_mode,
                expected_instance_id=ext['instance_id'] if ext else None,
                expected_cutover=deepcopy(ext['cutovers'].get('resolution')) if ext else None)
    args.update(overrides)
    return NotificationMaintenanceService(db).activate_resolution(**args)


def notices(db):
    return groups(db, 'resolution')


def request(db, effects=None, **overrides):
    return _create(ResolutionService(db), source_kind='trigger', source_id='source:opaque:0',
                   stages=[_stage(stage_id='stage:opaque:0', options=[dict(
                       id='option:opaque:0', label='PRIVATE option', result='success',
                       effects=effects if effects is not None else [effect()])])], **overrides)


def resolve(db, record):
    return _respond(ResolutionService(db), record, actor=101, option=record['stages'][record['current_stage']]['options'][0]['id'])


def assert_capture(db, deltas=(7,)):
    group, = notices(db)
    content = group['content']
    assert [c['applied_delta'] for c in content['changes']] == list(deltas)
    assert content['recipient_ids'] == [101, 103]
    assert content['source_metadata'] == dict(attribution='resolution', origin_kind='trigger', label=None, spirit=None)
    record = db.snapshot()['resolutions'][content['cause_id']]
    assert content['source'] == dict(kind='resolution', id=record['id'],
                                    occurrence_id=record['id'], revision=record['revision'])
    for change in content['changes']:
        assert {k: v for k, v in change.items() if k != 'fact_id'} == db.snapshot()['event_facts'][change['fact_id']]['payload']
    assert all(row['status'] == 'pending' and row['attempt_count'] == 0 for row in group['transport']['recipients'].values())
    validate_extension(db.snapshot(), mode=db.database_mode)
    assert _reload(db).snapshot() == db.snapshot()
    return content


def test_terminal_opaque_identity_opposing_zero_pools_reload_and_once(tmp_path):
    db = _world(tmp_path)
    activate(db)
    record = request(db, [effect(7), effect(-7), effect(0), effect(4, resource='divisions'),
                         effect(2, resource='ships', kind='add_cap_exempt')])
    assert notices(db) == []
    assert resolve(db, record).status == 'resolved'
    content = assert_capture(db, (7, -7, 4, 2))
    assert [c['pool'] for c in content['changes']] == ['regular', 'regular', 'aggregate', 'cap_exempt']
    assert resolve(db, record).status == 'already_resolved'
    assert notices(db)[0]['content'] == content
    assert not any(word in json.dumps(content) for word in ('PRIVATE', 'target_bindings', 'conditions', 'responses'))


@pytest.mark.parametrize('outcome', ['success', 'failure'])
def test_continue_holds_prior_effects_terminal_failure_applies_only_decline(tmp_path, outcome):
    db = _world(tmp_path)
    activate(db)
    service = ResolutionService(db)
    stages = [_stage(options=[dict(id='next', label='Next', result='continue', effects=[effect(5)])]),
              _stage(stage_id='terminal', options=[dict(id='end', label='End', result=outcome, effects=[effect(-2)])])]
    record = _create(service, source_kind='trigger', stages=stages)
    advanced = _respond(service, record, actor=101, option='next')
    assert advanced.status == 'advanced' and notices(db) == []
    assert _reload(db).snapshot() == db.snapshot()
    assert _respond(service, advanced.resolution, actor=101, option='end').status == 'resolved'
    assert_capture(db, (5, -2) if outcome == 'success' else (-2,))


@pytest.mark.parametrize('case', ['zero', 'unauthorized', 'stale', 'unavailable', 'prerequisite', 'execution'])
def test_no_notice_for_pending_rejected_failed_execution_or_zero(tmp_path, case):
    db = _world(tmp_path)
    activate(db)
    service = ResolutionService(db)
    stages = [_stage(options=[dict(id='yes', label='Yes', result='success', effects=[effect(0 if case == 'zero' else -99999 if case == 'execution' else 7)],
                                  **({'conditions': [{'compare': {'left': {'resource': {'country': 'acting', 'name': 'money'}}, 'op': '>=', 'right': {'number': 99999}}}]} if case == 'prerequisite' else {}))])]
    record = _create(service, source_kind='trigger', stages=stages, available_move=2 if case == 'unavailable' else 1)
    before, disk = db.snapshot(), db.path.read_bytes()
    if case == 'execution':
        with pytest.raises(ValueError):
            _respond(service, record, actor=101)
        _assert_original(db, before, disk)
    else:
        result = _respond(service, record, actor=102 if case == 'unauthorized' else 101,
                          expected_revision=99 if case == 'stale' else 1)
        assert result.status == {'zero': 'resolved', 'unauthorized': 'unauthorized', 'stale': 'stale_revision',
                                 'unavailable': 'unavailable', 'prerequisite': 'prerequisites_unavailable'}[case]
    assert notices(db) == []


@pytest.mark.parametrize('decision_source', [False, True])
def test_real_trigger_resolution_public_classification_and_independent_child(tmp_path, decision_source):
    from bot.application.decisions import DecisionWarService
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
    activate_trigger(db)
    produce(db)
    assert notices(db) == []
    record, = db.snapshot()['resolutions'].values()
    assert _respond(ResolutionService(db), record, actor=101).status == 'resolved'
    assert len(notices(db)) == (0 if decision_source else 1)
    child, = groups(db, 'trigger')
    assert [c['applied_delta'] for c in child['content']['changes']] == [5]
    assert child['content']['cause_id'] != record['id']


@pytest.mark.parametrize('kind,origin,eligible', [('control_decision', None, False), ('trigger', 'decision_used', False),
    ('trigger', 'spirit_tick', True), ('trigger', 'opening_move', True), ('decision', None, True)])
def test_exact_public_source_classification_without_ancestry_guessing(tmp_path, kind, origin, eligible):
    db = _world(tmp_path)
    activate(db)
    record = _create(ResolutionService(db), source_kind=kind,
                     source_definition={'source': {'kind': origin}} if origin else {})
    assert _respond(ResolutionService(db), record, actor=101).status == 'resolved'
    assert len(notices(db)) == int(eligible)


def test_foreign_binding_effects_only_own_facts_and_frozen_registered_controllers(tmp_path):
    db = _world(tmp_path)
    activate(db)
    record = request(db, [effect(7), effect(9, {'binding': 'private_target'}), effect(2, {'fixed': 'C'})],
                     target_bindings={'countries': {'private_target': 'B'}, 'resources': {}},
                     source_definition={'conditions': ['PRIVATE hidden predicate']})
    with db.batch_update():
        assert resolve(db, record).status == 'resolved'
        assert notices(db) == []
        db.remove_player_country(101, 'A')
        db.register_player(106)
        db.add_player_country(106, 'A')
    content = {g['content']['country']: g['content'] for g in notices(db)}
    assert {c: r['recipient_ids'] for c, r in content.items()} == {'A': [103, 106], 'B': [102, 103], 'C': []}
    for country, row in content.items():
        assert all(db.snapshot()['event_facts'][f]['country'] == country for f in row['fact_ids'])
        assert not any(word in json.dumps(row) for word in ('PRIVATE', 'private_target', 'target_bindings'))
    db.remove_player_country(106, 'A')
    db.add_player_country(101, 'A')
    assert {g['content']['country']: g['content'] for g in notices(_reload(db))} == content


@pytest.mark.parametrize('cap,delta,expected', [({'max': 35}, 10, (5,)), ({'max': 30}, 10, ()), ({'min': 25}, -10, (-5,))])
def test_country_caps_capture_final_actual_facts(tmp_path, cap, delta, expected):
    db = _world(tmp_path)
    db.commit(lambda s: s['countries']['A'].update(resource_caps={'money': cap}))
    activate(db)
    assert resolve(db, request(db, [effect(delta)])).status == 'resolved'
    if expected:
        content = assert_capture(db, expected)
        assert content['changes'][0]['requested_delta'] == delta
    else:
        assert notices(db) == []


@pytest.mark.parametrize('cap_kind', ['fixed', 'ratio'])
def test_final_outer_reconciliation_military_exempt_and_set_operations(tmp_path, cap_kind):
    db = _world(tmp_path)
    activate(db)
    record = request(db, [effect(20, resource='divisions', kind='set_resource'),
                         effect(7, resource='divisions', kind='add_cap_exempt')])
    before = db.snapshot()['sequence']['event_fact_id']
    with db.batch_update():
        resolve(db, record)
        assert notices(db) == []
        def reconcile(s):
            from bot.domain.economy import enforce_caps
            caps = {'divisions': {'max': 5} if cap_kind == 'fixed' else {'per_resource': {'steel': .05}}}
            enforce_caps(s['countries']['A'], caps, {})
            reconcile_caps(s, since_sequence=before, haircuts={('A', 'divisions'): 15})
        db.commit(reconcile)
    content = assert_capture(db, (5, 7))
    assert [c['pool'] for c in content['changes']] == ['aggregate', 'cap_exempt']


@pytest.mark.parametrize('failure', ['projection', 'save', 'serialization', 'fsync', 'replace'])
def test_atomic_failures_restore_resolution_facts_groups_allocator_and_bytes(tmp_path, monkeypatch, failure):
    db = _world(tmp_path)
    activate(db)
    record = request(db)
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
            resolve(db, record)
    _assert_original(db, before, disk)
    assert _reload(db).snapshot() == before
    resolve(db, record)
    assert assert_capture(db)['id'].endswith(':1')


def test_cutover_is_independent_prospective_authorized_atomic_and_cas(tmp_path, monkeypatch):
    db = _world(tmp_path)
    resolve(db, request(db))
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
    assert ext['cutovers']['resolution']['after_event_fact_sequence'] == before['sequence']['event_fact_id']
    assert ext['groups'] == {} and set(ext['cutovers']) == {'resolution'}
    assert activate(db) == ext
    with pytest.raises(ValueError, match='stale'):
        activate(db, expected_instance_id=None, expected_cutover=None)
    db.commit(lambda s: None)
    assert notices(db) == []
    _activate(db)
    activate_production(db)
    activate_trigger(db)
    record = request(db, source_use_id='next')
    with db.batch_update():
        resolve(db, record)
        trigger(db)
        db.commit(lambda s: s['countries']['A']['resources'].update(factories=1, happiness=80))
        produce(db)
        db.update_global({'tension': 25})
        assert notices(db) == []
    assert {g['content']['family'] for g in db.snapshot()['private_notifications']['groups'].values()} == {'resolution', 'wt', 'production', 'trigger'}
    assert set(db.snapshot()['private_notifications']['cutovers']) == {'wt', 'production', 'trigger', 'resolution'}


@pytest.mark.parametrize('mode', ['normal', 'testing', 'showcase'])
@pytest.mark.parametrize('event_mode', ['recovery', 'preserve'])
def test_mode_reload_and_import_archive_disables_without_backfill(tmp_path, mode, event_mode):
    db = _world(tmp_path / 'source', mode)
    activate(db)
    resolve(db, request(db))
    assert_capture(db)
    wrong_mode = 'testing' if mode == 'normal' else 'normal'
    wrong = _reload(db, mode=wrong_mode)
    pending = request(wrong, source_use_id='next')
    before, disk = wrong.snapshot(), wrong.path.read_bytes()
    with pytest.raises(NotificationValidationError, match='mode'):
        resolve(wrong, pending)
    _assert_original(wrong, before, disk)
    target = _world(tmp_path / 'target', wrong_mode)
    activate(target)
    old_extension = target.snapshot()['private_notifications']
    target.replace_data(db.snapshot(), event_mode=event_mode)
    state = target.snapshot()
    assert {json.dumps(a['original_extension'], sort_keys=True) for a in state['private_notification_archives']} >= {
        json.dumps(db.snapshot()['private_notifications'], sort_keys=True), json.dumps(old_extension, sort_keys=True)}
    assert state['private_notifications']['cutovers'] == state['private_notifications']['groups'] == {}
    activate(target)
    assert notices(target) == []
    resolve(target, request(target, source_use_id='next'))
    assert_capture(target)


@pytest.mark.parametrize('damage', ['cause', 'source', 'move', 'country', 'resource', 'pool', 'request', 'status', 'option', 'accepted', 'public_source'])
def test_forged_new_fact_or_accepted_request_rolls_back(tmp_path, damage):
    db = _world(tmp_path)
    activate(db)
    record = request(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError):
        with db.batch_update():
            resolve(db, record)
            def corrupt(s):
                fact = next(f for f in s['event_facts'].values() if f['source']['kind'] == 'resolution')
                if damage == 'cause': fact['cause_id'] = 'missing'
                elif damage == 'source': fact['source']['id'] += ':0'
                elif damage == 'move': fact['move'] = 2
                elif damage == 'country': fact['country'] = 'B'
                elif damage == 'resource': fact['payload']['resource'] = 'oil'
                elif damage == 'pool': fact['payload']['pool'] = 'cap_exempt'
                elif damage == 'request': fact['payload']['requested_delta'] = 99
                elif damage == 'status': s['resolutions'][record['id']]['status'] = 'pending'
                elif damage == 'option': s['resolutions'][record['id']]['responses'][-1]['option_id'] = 'missing'
                elif damage == 'public_source': s['resolutions'][record['id']]['source']['kind'] = 'control_decision'
                else: s['resolutions'][record['id']]['source']['title'] = {'en': 'Changed accepted source'}
            db.commit(corrupt)
    _assert_original(db, before, disk)


def test_previously_resolved_request_cannot_acquire_new_facts(tmp_path):
    db = _world(tmp_path)
    record = request(db)
    resolve(db, record)
    activate(db)
    fact = next(f for f in db.snapshot()['event_facts'].values() if f['source']['kind'] == 'resolution')
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError, match='accepted'):
        db.commit(lambda s: resource_change(s, source_kind='resolution', source_id=fact['source']['id'], cause_id=record['id'],
            country='A', resource='money', before=37, requested_delta=7, after=44))
    _assert_original(db, before, disk)


@pytest.mark.parametrize('damage', ['revision', 'source', 'metadata', 'change'])
def test_malformed_persisted_content_preserved_inert_and_capture_fails_closed(tmp_path, damage):
    db = _world(tmp_path)
    activate(db)
    resolve(db, request(db))
    state = db.snapshot()
    content = next(iter(state['private_notifications']['groups'].values()))['content']
    if damage == 'revision': content['source']['revision'] = True
    elif damage == 'source': content['source']['id'] = 'missing'
    elif damage == 'metadata': content['source_metadata']['spirit'] = {'label': 'PRIVATE'}
    else: content['changes'][0]['applied_delta'] = 999
    db.path.write_text(json.dumps(state))
    db = _reload(db)
    assert db.snapshot()['private_notifications'] == state['private_notifications']
    db.commit(lambda s: s['countries']['A'].update(goal='Unrelated edit'))
    record = request(db, source_use_id='next')
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError):
        resolve(db, record)
    _assert_original(db, before, disk)


def test_compatible_unknown_fields_survive_reload(tmp_path):
    db = _world(tmp_path)
    activate(db)
    resolve(db, request(db))
    state = db.snapshot()
    ext = state['private_notifications']
    group = next(iter(ext['groups'].values()))
    for obj in (ext, ext['cutovers']['resolution'], group, group['content'], group['content']['source'],
                group['content']['source_metadata'], group['transport']['recipients']['101']):
        obj['future'] = {'retained': True}
    db.path.write_text(json.dumps(state))
    restored = _reload(db)
    validate_extension(restored.snapshot(), mode=db.database_mode)
    restored.commit(lambda s: None)
    assert restored.snapshot() == state


def test_concurrent_activation_and_finalizers_capture_once(tmp_path):
    db = _world(tmp_path)
    def establish(_):
        try:
            return activate(db, expected_instance_id=None, expected_cutover=None)
        except ValueError:
            return 'stale'
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(establish, range(2)))
    assert sum(isinstance(r, dict) for r in results) == 1
    record = request(db)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: resolve(db, record).status, range(2)))
    assert sorted(results) == ['already_resolved', 'resolved']
    assert_capture(db)


@pytest.mark.anyio
@pytest.mark.parametrize('mixed', [False, True])
@pytest.mark.parametrize('status', ['pending', 'claimed', 'rate_limited'])
async def test_worker_cas_renderer_and_runtime_leave_resolution_capture_only(world, mixed, status):
    from bot.application.notification_delivery import DeliveryExpectation
    env = world
    if not mixed:
        env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    activate(env.db)
    record = request(env.db)
    resolve(env.db, record)
    if mixed:
        activate_production(env.db)
        activate_trigger(env.db)
        trigger(env.db)
        env.db.commit(lambda s: s['countries']['A']['resources'].update(factories=1, happiness=80))
        produce(env.db)
    captured = deepcopy(notices(env.db))
    content = captured[0]['content']
    service = env.worker._service(env.db, env.manager.generation)
    expected = DeliveryExpectation(instance_id=content['instance_id'], mode=content['mode'], generation=env.manager.generation,
        group_id=content['id'], recipient_id=101, status='pending', attempt_count=0, claim_token=None)
    with pytest.raises(DeliveryConflict):
        service.claim(expected, lease_seconds=30)
    with pytest.raises(ValueError, match='unsupported'):
        notification_pages(content, env.db.snapshot(), Mock(), {})
    if status != 'pending':
        # Synthetic persisted future/corrupt-writer transport states must never
        # enter recovery or the shared server cooldown, either.
        from bot.domain.notification_delivery import DeliveryOperation, transition_delivery
        state = env.db.snapshot()
        group = state['private_notifications']['groups'][content['id']]
        now = content['created_at']
        args = dict(now=now, worker_boot_id='boot:' + 'a' * 32, generation=env.manager.generation,
                    instance_id=content['instance_id'], mode=content['mode'], token='attempt:' + 'b' * 32)
        row = transition_delivery(group['transport']['recipients']['101'], operation=DeliveryOperation.CLAIM,
                                  duration=1, **args)
        if status == 'rate_limited':
            row = transition_delivery(row, operation=DeliveryOperation.RATE_LIMIT, duration=100000,
                                      error_code='rate_limited', **args)
        group['transport']['recipients']['101'] = row
        validate_extension(state, mode=env.db.database_mode)
        with env.db._lock:
            env.db._store.save(state)
            env.db._data = state
        captured = deepcopy(notices(env.db))
    env.worker.settings = replace(env.worker.settings, scan_limit=1)
    env.worker.render = Mock(wraps=env.worker.render)
    for _ in range(10):
        env.clock.now += 1000
        env.mono.now += 1000
        await tick(env)
    assert notices(env.db) == captured
    assert DELIVERY_FAMILIES == {'wt', 'production', 'trigger'}
    assert env.worker.inspect()['pending_groups'] == 0
    assert {call.args[0]['family'] for call in env.worker.render.call_args_list} == ({'wt', 'production', 'trigger'} if mixed else set())
    if not mixed:
        assert env.calls == []


def test_pending_before_cutover_is_prospective_and_capture_does_not_change_gameplay(tmp_path):
    db = _world(tmp_path / 'enabled')
    record = request(db, [effect(7), effect(-3), effect(2, {'fixed': 'B'})])
    disabled = _world(tmp_path / 'disabled')
    disabled.path.write_bytes(db.path.read_bytes())
    disabled = _reload(disabled)
    activate(db)
    for target in (db, disabled):
        result = _respond(ResolutionService(target, clock=lambda: 2000000000), record,
                          actor=101, option='option:opaque:0')
        assert result.status == 'resolved'
    enabled_state = db.snapshot()
    enabled_state.pop('private_notifications')
    assert enabled_state == disabled.snapshot()
    assert len(notices(db)) == 2


def test_deferred_outer_boundary_and_activation_do_not_flush_or_freeze_early(tmp_path):
    db = _world(tmp_path)
    activate(db)
    record = request(db)
    disk = db.path.read_bytes()
    db.commit(lambda s: s['countries']['A'].update(goal='Deferred'), defer_sync=True)
    with pytest.raises(ValueError, match='durable'):
        activate(db)
    assert db.path.read_bytes() == disk
    resolve(db, record)
    assert_capture(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError, match='durable'):
        with db.batch_update():
            resolve(db, request(db, source_use_id='next'))
            activate(db)
    _assert_original(db, before, disk)


def test_accepted_optional_target_slots_keep_operation_indices_and_private_bindings(tmp_path):
    db = _world(tmp_path)
    activate(db)
    slots = [dict(kind='countries', bindings=['t1', 't2'], min=1, max=2, allow_self=False)]
    record = request(db, [effect(9, {'binding': 't2'}), effect(5, {'binding': 't1'}), effect(7)],
                     target_slots=slots, target_bindings={'countries': {'t1': 'B'}, 'resources': {}})
    assert resolve(db, record).status == 'resolved'
    content = {g['content']['country']: g['content'] for g in notices(db)}
    assert set(content) == {'A', 'B'}
    assert content['B']['changes'][0]['applied_delta'] == 5
    fact_id = content['B']['fact_ids'][0]
    assert db.snapshot()['event_facts'][fact_id]['source']['id'].endswith(':option:opaque:0:0')
    assert 'target_bindings' not in json.dumps(content)


@pytest.mark.anyio
async def test_runtime_send_permit_explicitly_rejects_resolution_family(world):
    import asyncio
    from bot.application.notification_delivery import DeliveryExpectation
    from bot.notification_runtime import SendPermit
    env = world
    activate(env.db)
    resolve(env.db, request(env.db))
    content = notices(env.db)[0]['content']
    permit = SendPermit(env.db, content['instance_id'], content['mode'], env.manager.generation,
                        'A', 101, 'token:synthetic')
    expected = DeliveryExpectation(content['instance_id'], content['mode'], env.manager.generation,
                                   content['id'], 101, 'claimed', 1, permit.claim_token)
    task = asyncio.current_task()
    env.manager.notifications.register(permit, task)
    try:
        with pytest.raises(DeliveryConflict, match='group'):
            env.manager.notifications.validate(permit, expected, task=task)
    finally:
        env.manager.notifications.tasks.pop(permit.claim_token)


def test_duplicate_operation_cannot_invent_an_additional_applied_effect(tmp_path):
    db = _world(tmp_path)
    activate(db)
    record = request(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError, match='duplicate'):
        with db.batch_update():
            resolve(db, record)
            fact = next(f for f in db.snapshot()['event_facts'].values() if f['source']['kind'] == 'resolution')
            db.commit(lambda s: resource_change(s, source_kind='resolution', source_id=fact['source']['id'],
                cause_id=record['id'], country='A', resource='money', before=37, requested_delta=7, after=44))
    _assert_original(db, before, disk)
