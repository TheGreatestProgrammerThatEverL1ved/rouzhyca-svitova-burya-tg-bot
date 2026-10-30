"""G11-Pa capture regressions and G11-Pb shared-worker coexistence."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json

import bot.application.private_notifications as capture
from pathlib import Path
from unittest.mock import Mock

import pytest

from bot.application.decisions import DecisionWarService
from bot.application.notification_delivery import DeliveryExpectation
from bot.application.moves import MoveService, StaleMoveError
from bot.application.notification_maintenance import NotificationMaintenanceService
from bot.domain.campaign_effects import normalize_scheduled_effects
from bot.domain.event_facts import reconcile_caps, resource_change
from bot.domain.private_notifications import NotificationValidationError, validate_extension
from test_private_notification_capture import _world as _wt_world, _activate, _reload, _assert_original
from test_notification_worker import world, tick, rows

pytestmark = pytest.mark.core


def _world(tmp_path, mode='normal'):
    # The WT fixture deliberately has stale reverse ownership and a legacy player.
    # Normalize that unrelated compatibility data before whole-snapshot reload checks.
    db = _reload(_wt_world(tmp_path, mode))
    db.commit(lambda s: None)
    return db


def activate(db, **overrides):
    ext = db.snapshot().get('private_notifications')
    args = dict(actor_user_id=900, target_path=db.path, target_mode=db.database_mode,
                expected_instance_id=ext['instance_id'] if ext else None,
                expected_cutover=deepcopy(ext['cutovers'].get('production')) if ext else None)
    args.update(overrides)
    return NotificationMaintenanceService(db).activate_production(**args)


def groups(db, family='production'):
    return [g for g in db.snapshot()['private_notifications']['groups'].values()
            if g['content']['family'] == family]


def produce(db, move=1):
    return MoveService(db).progress(caps={}, expected_move=move, actor_user_id=901)


def buildings(db, **updates):
    db.commit(lambda s: s['countries']['A']['resources'].update(
        factories=1, military_factories=1, shipyards=1, **updates))


@pytest.mark.parametrize('happiness,multiplier,expected', [(80, 1, (50, 10, 10)),
    (100, 1, (100, 10, 10)), (100, 1.5, (150, 20, 30)), (99, 1.5, (75, 20, 30))])
def test_normal_modifiers_and_full_happiness_capture_exact_final_facts(tmp_path, happiness, multiplier, expected):
    db = _world(tmp_path)
    buildings(db, happiness=happiness)
    def configure(s):
        s['countries']['A']['modifiers'] = {'factory_production': multiplier,
            'military_factory_production': 2 if multiplier == 1.5 else 1,
            'shipyard_production': 3 if multiplier == 1.5 else 1}
    db.commit(configure)
    activate(db)
    produce(db)
    group, = groups(db)
    content = group['content']
    assert (content['move'], content['country'], content['cause_id']) == (1, 'A', 'move:1')
    assert [c['applied_delta'] for c in content['changes']] == list(expected)
    assert [c['resource'] for c in content['changes']] == ['money', 'divisions', 'ships']
    for change in content['changes']:
        assert change['pool'] == 'regular'
        assert {k: v for k, v in change.items() if k != 'fact_id'} == db.snapshot()['event_facts'][change['fact_id']]['payload']
    assert all(row['status'] == 'pending' and row['attempt_count'] == 0
               for row in group['transport']['recipients'].values())
    validate_extension(db.snapshot(), mode='normal')
    assert _reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('disabled', [['factories'], ['military_factories'], ['shipyards'],
                                     ['factories', 'military_factories', 'shipyards']])
def test_disabled_buildings_emit_only_actual_production(tmp_path, disabled):
    db = _world(tmp_path)
    buildings(db)
    db.commit(lambda s: s['countries']['A'].update(disabled_resources=disabled))
    activate(db)
    produce(db)
    expected = {resource for building, resource in [('factories', 'money'),
        ('military_factories', 'divisions'), ('shipyards', 'ships')] if building not in disabled}
    assert {c['resource'] for g in groups(db) for c in g['content']['changes']} == expected
    assert len(groups(db)) == bool(expected)


@pytest.mark.parametrize('kind', ['no-buildings', 'zero-modifiers', 'fully-capped'])
def test_zero_applied_production_creates_no_summary(tmp_path, kind):
    db = _world(tmp_path)
    if kind != 'no-buildings':
        buildings(db)
    def configure(s):
        if kind == 'zero-modifiers':
            s['countries']['A']['modifiers'] = dict(factory_production=0,
                military_factory_production=0, shipyard_production=0)
        if kind == 'fully-capped':
            s['resource_caps'] = {'money': {'max': 30}, 'divisions': {'max': 0}, 'ships': {'max': 0}}
    db.commit(configure)
    activate(db)
    produce(db)
    assert groups(db) == []
    assert db.snapshot()['private_notifications']['next_group_sequence'] == 1


@pytest.mark.parametrize('cap_kind', ['global-fixed', 'country-fixed', 'ratio'])
def test_caps_capture_applied_not_requested_with_exempt_pool_unchanged(tmp_path, cap_kind):
    db = _world(tmp_path)
    buildings(db)
    def configure(s):
        country = s['countries']['A']
        country['cap_exempt'] = {'divisions': 7, 'ships': 8}
        caps = {'money': {'max': 42}, 'divisions': {'max': 4}, 'ships': {'max': 6}}
        if cap_kind == 'country-fixed':
            country['resource_caps'] = caps
        else:
            if cap_kind == 'ratio':
                caps.update(divisions={'per_resource': {'steel': .04}},
                            ships={'per_resource': {'oil': .06}})
            s['resource_caps'] = caps
    db.commit(configure)
    activate(db)
    produce(db)
    content = groups(db)[0]['content']
    assert [c['requested_delta'] for c in content['changes']] == [50, 10, 10]
    assert [c['applied_delta'] for c in content['changes']] == [12, 4, 6]
    assert db.snapshot()['countries']['A']['cap_exempt'] == {'divisions': 7, 'ships': 8}


def test_registered_electorate_frozen_per_country_at_outer_save(tmp_path):
    db = _world(tmp_path)
    buildings(db)
    db.commit(lambda s: [s['countries'][name]['resources'].update(factories=1) for name in ('B', 'C')])
    activate(db)
    with db.batch_update():
        produce(db)
        db.commit(lambda s: s['players']['101'].update(registered=False))
        db.register_player(106)
        db.add_player_country(106, 'A')
        assert groups(db) == []
    captured = groups(db)
    assert [(g['content']['country'], g['content']['recipient_ids']) for g in captured] == [
        ('A', [103, 106]), ('B', [102, 103]), ('C', [])]
    assert captured[2]['transport']['recipients'] == {}
    db.remove_player_country(106, 'A')
    db.register_player(107)
    db.add_player_country(107, 'A')
    assert groups(db) == captured
    produce(db, 2)
    assert groups(db)[3]['content']['recipient_ids'] == [103, 107]


def test_prospective_independent_cutover_preserves_wt_and_never_replays_history(tmp_path, monkeypatch):
    db = _world(tmp_path)
    buildings(db)
    _activate(db)
    db.update_global({'tension': 25})
    produce(db)
    assert groups(db) == []
    old = db.snapshot()
    disk = db.path.read_bytes()
    for actor in (101, 901, True):
        with pytest.raises(PermissionError):
            activate(db, actor_user_id=actor)
    _assert_original(db, old, disk)
    ext = activate(db)
    assert ext['cutovers']['production']['after_event_fact_sequence'] == old['sequence']['event_fact_id']
    assert groups(db, 'wt') == list(old['private_notifications']['groups'].values())
    assert {k: v for k, v in db.snapshot().items() if k != 'private_notifications'} == {
        k: v for k, v in old.items() if k != 'private_notifications'}
    save = Mock(wraps=db._store.save)
    monkeypatch.setattr(db._store, 'save', save)
    assert activate(db) == ext
    save.assert_not_called()
    with pytest.raises(ValueError, match='stale'):
        activate(db, expected_instance_id=None, expected_cutover=None)
    produce(db, 2)
    group, = groups(db)
    assert group['content']['move'] == 2
    assert all(int(f[6:]) > ext['cutovers']['production']['after_event_fact_sequence'] for f in group['content']['fact_ids'])
    before, disk = db.snapshot(), db.path.read_bytes()
    assert _reload(db).snapshot() == before
    with pytest.raises(StaleMoveError):
        produce(db, 2)
    _assert_original(db, before, disk)


@pytest.mark.parametrize('failure', ['projection', 'save', 'serialization', 'fsync', 'replace'])
def test_atomic_failures_restore_gameplay_facts_groups_sequence_and_bytes(tmp_path, monkeypatch, failure):
    db = _world(tmp_path)
    buildings(db)
    activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        if failure == 'projection':
            real = capture.project_notifications
            def fail(*args, **kwargs):
                real(*args, **kwargs)
                assert args[0]['private_notifications']['groups']
                raise RuntimeError('projection')
            patch.setattr('bot.application.private_notifications.project_notifications', fail)
        elif failure == 'save':
            patch.setattr(db._store, 'save', Mock(side_effect=OSError('save')))
        elif failure == 'serialization':
            patch.setattr('bot.persistence.json.dump', Mock(side_effect=TypeError('serialize')))
        elif failure == 'fsync':
            patch.setattr('bot.persistence.os.fsync', Mock(side_effect=OSError('fsync')))
        else:
            patch.setattr(Path, 'replace', Mock(side_effect=OSError('replace')))
        with pytest.raises((OSError, TypeError, RuntimeError)):
            produce(db)
    _assert_original(db, before, disk)
    assert _reload(db).snapshot() == before
    produce(db)
    assert groups(db)[0]['content']['id'].endswith(':1')


def test_outer_batch_uses_final_reconciled_facts_and_rolls_back_all_moves(tmp_path):
    db = _world(tmp_path)
    buildings(db)
    activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(RuntimeError, match='abort'):
        with db.batch_update():
            produce(db)
            raise RuntimeError('abort')
    _assert_original(db, before, disk)
    with db.batch_update():
        produce(db)
        def haircut(s):
            s['countries']['A']['resources']['money'] -= 20
            reconcile_caps(s, since_sequence=before['sequence']['event_fact_id'], haircuts={('A', 'money'): 20})
        db.commit(haircut)
        assert groups(db) == []
    assert groups(db)[0]['content']['changes'][0]['applied_delta'] == 30
    with db.batch_update():
        produce(db, 2)
        produce(db, 3)
    assert [g['content']['move'] for g in groups(db)] == [1, 2, 3]


def test_concurrent_move_has_one_capture_and_reload_produces_only_next_move(tmp_path):
    db = _world(tmp_path)
    buildings(db)
    activate(db)
    def progress(_):
        try:
            produce(db)
            return 'saved'
        except StaleMoveError:
            return 'stale'
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(progress, range(2))) == ['saved', 'stale']
    assert len(groups(db)) == 1
    db = _reload(db)
    produce(db, 2)
    assert [g['content']['move'] for g in groups(db)] == [1, 2]


@pytest.mark.parametrize('mode', ['normal', 'testing', 'showcase'])
def test_mode_identity_reload_and_import_archive_disable_capture(tmp_path, mode):
    db = _world(tmp_path / 'source', mode)
    buildings(db)
    activate(db)
    produce(db)
    assert groups(db)[0]['content']['mode'] == mode
    assert _reload(db).snapshot() == db.snapshot()
    other = 'testing' if mode == 'normal' else 'normal'
    wrong = _reload(db, mode=other)
    before, disk = wrong.snapshot(), wrong.path.read_bytes()
    with pytest.raises(NotificationValidationError, match='mode'):
        produce(wrong, 2)
    _assert_original(wrong, before, disk)
    target = _world(tmp_path / 'target', other)
    target.replace_data(db.snapshot(), event_mode='recovery')
    state = target.snapshot()
    assert state['private_notification_archives'][-1]['original_extension'] == db.snapshot()['private_notifications']
    assert state['private_notifications']['cutovers'] == state['private_notifications']['groups'] == {}
    produce(target, 2)
    assert groups(target) == []
    activate(target)
    produce(target, 3)
    assert [g['content']['move'] for g in groups(target)] == [3]


@pytest.mark.parametrize('failure', ['save', 'serialization'])
def test_activation_failure_and_pending_boundary_are_atomic(tmp_path, monkeypatch, failure):
    db = _world(tmp_path)
    buildings(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        if failure == 'save':
            patch.setattr(db._store, 'save', Mock(side_effect=OSError('save')))
        else:
            patch.setattr('bot.persistence.json.dump', Mock(side_effect=TypeError('serialize')))
        with pytest.raises((OSError, TypeError)):
            activate(db)
    _assert_original(db, before, disk)
    with pytest.raises(ValueError, match='durable'):
        with db.batch_update():
            produce(db)
            activate(db)
    _assert_original(db, before, disk)
    for args in ({'target_mode': 'testing'}, {'target_path': tmp_path / 'wrong.json'}):
        with pytest.raises(ValueError, match='target'):
            activate(db, **args)
    _assert_original(db, before, disk)


@pytest.mark.parametrize('damage', [
    lambda c: c['source'].update(id='wrong'),
    lambda c: c['source'].update(revision=1),
    lambda c: c.update(cause_id='other'),
    lambda c: c.update(receipt={}),
    lambda c: c['source_metadata'].update(attribution='spirit'),
    lambda c: c['changes'][0].update(applied_delta=999),
    lambda c: c['changes'][1].update(pool='aggregate'),
    lambda c: c.update(cutover_epoch='cut:' + '0' * 32),
])
def test_malformed_production_stays_inert_without_repair_or_gameplay_loss(tmp_path, damage):
    db = _world(tmp_path)
    buildings(db)
    activate(db)
    produce(db)
    state = db.snapshot()
    damage(next(iter(state['private_notifications']['groups'].values()))['content'])
    db.path.write_text(json.dumps(state), encoding='utf-8')
    db = _reload(db)
    assert db.snapshot()['private_notifications'] == state['private_notifications']
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError):
        produce(db, 2)
    _assert_original(db, before, disk)


@pytest.mark.anyio
@pytest.mark.parametrize("production_status", ["pending", "claimed", "rate-limited"])
async def test_shared_worker_handles_production_states_alongside_wt(world, production_status):
    env = world
    buildings(env.db)
    env.db.commit(lambda s: [c['resources'].update(happiness=80) for c in s['countries'].values()])
    activate(env.db)
    produce(env.db)
    if production_status != 'pending':
        content = groups(env.db)[0]['content']
        env.clock.now = max(env.clock.now, content['created_at'])
        service = env.worker._service(env.db, env.manager.generation)
        expected = DeliveryExpectation(content['instance_id'], content['mode'], env.manager.generation,
                                       content['id'], 101, 'pending', 0, None)
        claimed = service.claim(expected, lease_seconds=1).expectation
        if production_status == 'rate-limited':
            service.rate_limit(claimed, retry_after_seconds=100000)
    production = groups(env.db)
    render = Mock(wraps=env.worker.render)
    env.worker.render = render
    env.worker.settings = replace(env.worker.settings, scan_limit=1)
    for _ in range(5):
        env.clock.now += 100001
        env.mono.now += 1000
        await tick(env)
    assert len(env.calls) == 3
    assert [g["content"] for g in groups(env.db)] == [g["content"] for g in production]
    assert env.worker.inspect()['pending_groups'] == 0
    assert {call.args[0]['family'] for call in render.call_args_list} == {'wt', 'production'}
    # Both families finish with the original one-candidate scan limit.
    env.db.update_global({'tension': 50})
    for _ in range(4):
        env.clock.now += 100001
        env.mono.now += 1000
        await tick(env)
    assert len(env.calls) == 5
    assert [g["content"] for g in groups(env.db)] == [g["content"] for g in production]
    assert all(row['status'] == 'confirmed' for _, _, row in rows(env.db))


@pytest.mark.anyio
async def test_production_only_queue_delivers_without_wt_cutover(world):
    env = world
    # Ordinary import creates a fresh disabled instance with old WT as archive.
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    buildings(env.db)
    activate(env.db)
    produce(env.db)
    env.clock.now = max(env.clock.now, groups(env.db)[0]['content']['created_at'])
    before = env.db.snapshot()
    env.worker.render = Mock(wraps=env.worker.render)
    for _ in range(3):
        await tick(env)
    after = env.db.snapshot()
    before.pop('private_notifications')
    after.pop('private_notifications')
    assert after == before
    assert len(env.calls) == 1 and env.calls[0]['chat_id'] == 101
    assert groups(env.db)[0]['transport']['recipients']['101']['status'] == 'confirmed'
    env.worker.render.assert_called_once()


def test_same_move_wt_and_production_coexist_without_copying_other_effects(tmp_path):
    db = _world(tmp_path)
    buildings(db)
    _activate(db)
    activate(db)
    db.upsert_control_decision('A', {'number': 1, 'name': 'Grant and WT',
        'resource_changes': {'money': 7}, 'global_changes': {'tension': 25}})
    DecisionWarService(db).select_decision(country='A', number=1)
    db.commit(lambda s: s.update(scheduled_campaign_effects=normalize_scheduled_effects([{
        'id': 'schedule', 'name': 'Scheduled', 'enabled': True, 'start_move': 1, 'end_move': 1,
        'every_moves': 1, 'scope': 'country', 'target_mode': 'one', 'target_countries': ['A'],
        'resource_changes': {'money': 13}, 'global_changes': {}, 'per_building': {}}])))
    produce(db)
    assert len(groups(db, 'wt')) == 3
    content, = [g['content'] for g in groups(db)]
    assert [c['applied_delta'] for c in content['changes']] == [50, 10, 10]
    state = db.snapshot()
    assert {state['event_facts'][f]['source']['kind'] for f in content['fact_ids']} == {'production'}
    assert {'decision_used', 'scheduled_effect', 'wt_threshold', 'production'} <= {
        f['source']['kind'] for f in state['event_facts'].values() if f['kind'] == 'resource_changed'}
    assert _reload(db).snapshot() == state


def test_deferred_production_is_frozen_only_at_final_flush(tmp_path):
    db = _world(tmp_path)
    activate(db)
    disk = db.path.read_bytes()
    def production(s):
        resource_change(s, source_kind='production', source_id='1:A:money', cause_id='move:1',
                        country='A', resource='money', before=30, after=80, requested_delta=50)
        s['countries']['A']['resources']['money'] = 80
    db.commit(production, defer_sync=True)
    assert groups(db) == [] and db.path.read_bytes() == disk
    with pytest.raises(ValueError, match='durable'):
        activate(db)
    def haircut(s):
        s['countries']['A']['resources']['money'] = 60
        reconcile_caps(s, since_sequence=0, haircuts={('A', 'money'): 20})
    db.commit(haircut)
    assert groups(db)[0]['content']['changes'][0]['applied_delta'] == 30


def test_production_activation_does_not_enable_wt_and_wt_activation_keeps_production(tmp_path):
    db = _world(tmp_path)
    buildings(db)
    activate(db)
    db.update_global({'tension': 25})
    produce(db)
    assert groups(db, 'wt') == []
    before = groups(db)
    ext = _activate(db)
    assert set(ext['cutovers']) == {'wt', 'production'}
    assert groups(db) == before
    db.update_global({'tension': 50})
    assert len(groups(db, 'wt')) == 3


def test_disabled_legacy_capture_and_enabled_capture_have_identical_gameplay(tmp_path):
    disabled = _world(tmp_path / 'disabled')
    buildings(disabled)
    enabled = _world(tmp_path / 'enabled')
    buildings(enabled)
    produce(disabled)
    assert 'private_notifications' not in disabled.snapshot()
    activate(enabled)
    produce(enabled)
    state = enabled.snapshot()
    state.pop('private_notifications')
    assert state == disabled.snapshot()


def test_unknown_fields_survive_and_duplicate_country_move_or_rewritten_facts_fail(tmp_path):
    db = _world(tmp_path)
    buildings(db)
    activate(db)
    produce(db)
    state = db.snapshot()
    group = next(iter(state['private_notifications']['groups'].values()))
    group['content']['source']['future'] = {'keep': True}
    state['private_notifications']['cutovers']['production']['future'] = True
    db.path.write_text(json.dumps(state), encoding='utf-8')
    db = _reload(db)
    produce(db, 2)
    assert groups(db)[0] == group
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError):
        db.commit(lambda s: s['event_facts']['event:1']['payload'].update(before=0, after=50))
    _assert_original(db, before, disk)
    ext = state['private_notifications']
    duplicate = deepcopy(group)
    number = ext['next_group_sequence']
    group_id = f"notice:{ext['instance_id'][3:]}:{number}"
    duplicate['content']['id'] = group_id
    ext['groups'][group_id] = duplicate
    ext['next_group_sequence'] += 1
    with pytest.raises(NotificationValidationError, match='duplicate'):
        validate_extension(state, mode='normal')
