"""G11-Rb: generic Resolution effects through real persistence and fake Telegram."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import hashlib
import time
from unittest.mock import Mock

import pytest

from bot.application.resolutions import ResolutionService
from bot.application.notification_worker import NotificationWorker, SendFailure
from bot.domain.notification_delivery import DeliveryConflict
from bot.domain.private_notifications import validate_extension
from bot.notification_runtime import NotificationBusy
from test_notification_worker import world, tick, rows, expectation, BlockedSend
from test_production_notification_delivery import advance, restart, gameplay, production, ValidHTML
from test_production_notification_capture import activate as activate_production
from test_resolution_notification_capture import activate, request, resolve, notices
from test_resolutions import _create, _respond, _stage
from test_trigger_notification_capture import activate as activate_trigger, trigger, effect
from test_trigger_counters import resource_source

pytestmark = pytest.mark.core


@pytest.fixture
def resolved(world):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    activate(env.db)
    resolve(env.db, request(env.db))
    env.clock.now = max(env.clock.now, notices(env.db)[0]['content']['created_at'])
    return env


def delivery(env):
    return notices(env.db)[0]['transport']['recipients']['101']


def long_pages(env):
    env.db.commit(lambda s: s.update(locale_overrides={lang: {'private_resolution': {
        'applied': ('Actual <&> effects. ' if lang == 'en' else 'Наслідки <&>. ') * 260}}
        for lang in ('en', 'uk')}))
    async def virtual_sleep(delay):
        if delay >= 30:
            await asyncio.Event().wait()
        env.mono.now += delay
        await asyncio.sleep(0)
    env.worker.sleep = virtual_sleep
    return env.adapter.render(notices(env.db)[0]['content'], env.db, 101)


@pytest.mark.anyio
@pytest.mark.parametrize('language,heading', [('en', 'Applied Resolution effects'), ('uk', 'Наслідки завершеного запиту')])
async def test_generic_localized_delivery_confirmed_and_reload_never_replays(resolved, language, heading):
    env = resolved
    env.db.set_player_language(101, language)
    before = gameplay(env.db)
    content = deepcopy(notices(env.db)[0]['content'])
    await tick(env)
    assert len(env.calls) == 1 and env.calls[0]['chat_id'] == 101
    text = env.calls[0]['text']
    assert heading in text and '+7' in text and 'A' in text and '1' in text
    assert 'PRIVATE' not in text and content['cause_id'] not in text
    assert delivery(env)['status'] == 'confirmed' and delivery(env)['message_ids'] == [1]
    restart(env)
    await advance(env)
    assert len(env.calls) == 1 and gameplay(env.db) == before
    assert notices(env.db)[0]['content'] == content


@pytest.mark.anyio
@pytest.mark.parametrize('outcome', ['success', 'failure'])
async def test_terminal_success_and_applied_decline_use_neutral_wording_without_choice_leaks(world, outcome):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    env.db.commit(lambda s: s['countries']['A']['resources'].update(money=30))
    activate(env.db)
    service = ResolutionService(env.db)
    stages = [_stage(options=[dict(id='next', label='SECRET early choice', result='continue', effects=[effect(5)])]),
              _stage(stage_id='end', options=[dict(id='finish', label='SECRET final option', result=outcome, effects=[effect(-2)])])]
    record = _create(service, source_kind='trigger', stages=stages)
    advanced = _respond(service, record, actor=101, option='next')
    await advance(env)
    assert env.calls == []
    assert _respond(service, advanced.resolution, actor=101, option='finish').status == 'resolved'
    before = gameplay(env.db)
    await advance(env)
    text = env.calls[0]['text']
    assert '-2' in text and ('+5' in text) == (outcome == 'success')
    assert all(s not in text for s in ('SECRET', 'success', 'failure', 'finish', 'decision-1'))
    assert 'resolved request' in text and gameplay(env.db) == before


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_en_uk_pagination_escaping_and_strict_rendering_field_allowlist(resolved, language):
    env = resolved
    env.db.set_player_language(101, language)
    assert len(long_pages(env)) > 1
    content = deepcopy(notices(env.db)[0]['content'])
    content['country'] = '<b>A & 🏭</b>'
    content['source_metadata'].update(label='SECRET source', spirit={'label': 'SECRET Spirit'},
                                     conditions='SECRET predicate', bindings='SECRET bindings', foreign='SECRET balance')
    content['choice'] = 'SECRET option'
    # Generic presentation must not join the full accepted source or current definitions.
    env.db._data['resolutions'][content['cause_id']]['source']['title'] = {'en': 'SECRET live source'}
    pages = env.adapter.render(content, env.db, 101)
    reference = hashlib.sha256(content['id'].encode()).hexdigest()[:12]
    for page in pages:
        assert len(page.encode('utf-16-le')) // 2 <= 4096 and reference in page
        assert ('Part' if language == 'en' else 'Частина') in page
        assert 'SECRET' not in page and 'cause_id' not in page
        parser = ValidHTML()
        parser.feed(page)
        assert parser.stack == []
    assert '&lt;b&gt;A &amp;' in pages[0] and '&lt;&amp;&gt;' in ''.join(pages)


@pytest.mark.anyio
async def test_foreign_multi_controller_and_empty_envelopes_actual_caps_opposing_and_pools(world):
    env = world
    db = env.db
    db.replace_data(db.snapshot(), event_mode='recovery')
    db.create_country('C', {'resources': {'money': 0}, 'players': []})
    db.register_player(103)
    db.add_player_country(103, 'A')
    db.add_player_country(103, 'B')
    db.commit(lambda s: [s['countries'][c]['resources'].update(money=30, steel=0) for c in ('A', 'B')])
    db.commit(lambda s: s['countries']['A'].update(resource_caps={'steel': {'max': 30}}))
    activate(db)
    record = request(db, [effect(100, resource='steel'), effect(20), effect(-20), effect(4, resource='divisions'),
                          effect(3, resource='divisions', kind='add_cap_exempt'), effect(9, {'binding': 'secret_target'}),
                          effect(2, {'fixed': 'C'})],
                     target_bindings={'countries': {'secret_target': 'B'}, 'resources': {}},
                     source_definition={'conditions': ['B.money > 0'], 'name': 'SECRET Trigger'})
    assert resolve(db, record).status == 'resolved'
    content = deepcopy([g['content'] for g in notices(db)])
    before = gameplay(db)
    for _ in range(4):
        await advance(env)
    assert len(env.calls) == 4
    own = next(c['text'] for c in env.calls if c['chat_id'] == 101)
    foreign = next(c['text'] for c in env.calls if c['chat_id'] == 102)
    assert all(amount in own for amount in ('+30', '+20', '-20', '+4', '+3'))
    assert '+100' not in own and 'Adjusted by resource limits' in own
    assert 'cap-exempt pool' in own and 'total military strength' in own
    assert '+9' in foreign and 'Country: B' in foreign and '+20' not in foreign and '+4' not in foreign
    for call in env.calls:
        assert all(secret not in call['text'] for secret in ('SECRET', 'secret_target', 'B.money', record['id'], 'source:opaque'))
    empty = next(g for g in notices(db) if g['content']['country'] == 'C')
    assert empty['transport']['recipients'] == {}
    assert [g['content'] for g in notices(db)] == content and gameplay(db) == before


@pytest.mark.anyio
@pytest.mark.parametrize('failure', [SendFailure('ambiguous', 'timeout'), SendFailure('temporary', 'network_unavailable'),
                                     SendFailure('permanent', 'bot_blocked')])
async def test_resolution_transport_outcomes_and_restart_retry(resolved, failure):
    env = resolved
    before = gameplay(env.db)
    send = env.worker.send
    async def fail(**kwargs):
        env.calls.append(kwargs)
        raise failure
    env.worker.send = fail
    await tick(env)
    status = 'permanent_failed' if failure.kind == 'permanent' else 'retry_wait'
    assert delivery(env)['status'] == status and delivery(env)['attempt_count'] == 1
    assert delivery(env)['confirmed_at'] is None
    restart(env)
    env.worker.send = send
    await advance(env, 5)
    assert len(env.calls) == (1 if status == 'permanent_failed' else 2)
    assert delivery(env)['status'] == ('permanent_failed' if status == 'permanent_failed' else 'confirmed')
    assert gameplay(env.db) == before


@pytest.mark.anyio
async def test_partial_pages_keep_ids_and_retry_whole_group_in_current_language(resolved):
    env = resolved
    assert len(long_pages(env)) > 1
    frozen = deepcopy(notices(env.db)[0]['content'])
    before = gameplay(env.db)
    send = env.worker.send
    async def fail_second(**kwargs):
        if len(env.calls) == 1:
            raise SendFailure('ambiguous', 'timeout')
        return await send(**kwargs)
    env.worker.send = fail_second
    await tick(env)
    assert delivery(env)['status'] == 'retry_wait' and delivery(env)['message_ids'] == [1]
    assert delivery(env)['attempt_history'][0]['message_ids'] == [1] and gameplay(env.db) == before
    env.db.set_player_language(101, 'uk')
    env.worker.send = send
    await advance(env, 5)
    assert 'Сповіщення' in env.calls[1]['text']
    assert delivery(env)['status'] == 'confirmed' and delivery(env)['ambiguous_delivery']
    assert len(delivery(env)['message_ids']) == len(env.calls)
    assert notices(env.db)[0]['content'] == frozen


@pytest.mark.anyio
@pytest.mark.parametrize('stage', ['claim', 'ack'])
async def test_claim_ack_save_failure_and_abandoned_recovery_do_not_replay(resolved, stage, monkeypatch):
    env = resolved
    save = env.db._store.save
    before = gameplay(env.db)
    disk = env.db.path.read_bytes()
    def fail(state):
        row = next(iter(state['private_notifications']['groups'].values()))['transport']['recipients']['101']
        if row['status'] == ('claimed' if stage == 'claim' else 'confirmed'):
            raise OSError('local fault')
        return save(state)
    monkeypatch.setattr(env.db._store, 'save', fail)
    await tick(env)
    assert delivery(env)['status'] == ('pending' if stage == 'claim' else 'claimed')
    assert len(env.calls) == (0 if stage == 'claim' else 1)
    if stage == 'claim':
        assert env.db.path.read_bytes() == disk
    old = expectation(env)
    monkeypatch.setattr(env.db._store, 'save', save)
    restart(env)
    if stage == 'ack':
        await advance(env, 120)
        assert delivery(env)['status'] == 'retry_wait'
        with pytest.raises(DeliveryConflict):
            env.worker._service(env.db, 0).confirm(old, message_ids=(999,))
    await advance(env, 5)
    assert delivery(env)['status'] == 'confirmed' and gameplay(env.db) == before
    assert len(env.calls) == (1 if stage == 'claim' else 2)


@pytest.mark.anyio
@pytest.mark.parametrize('accepted', [False, True])
async def test_both_crash_windows_recover_without_reapplying_resolution(resolved, accepted):
    from bot.application.notification_delivery import DeliveryExpectation
    env = resolved
    content = notices(env.db)[0]['content']
    expected = DeliveryExpectation(content['instance_id'], content['mode'], env.manager.generation,
                                   content['id'], 101, 'pending', 0, None)
    old = env.worker._service(env.db, env.manager.generation).claim(expected, lease_seconds=120).expectation
    before = gameplay(env.db)
    if accepted:
        await env.worker.send(chat_id=101, text='Hypothetical accepted page, acknowledgement lost')
    restart(env)
    await advance(env, 120)
    assert delivery(env)['status'] == 'retry_wait' and delivery(env)['ambiguous_delivery']
    with pytest.raises(DeliveryConflict):
        env.worker._service(env.db, 0).confirm(old, message_ids=(999,))
    await advance(env, 5)
    assert delivery(env)['status'] == 'confirmed' and len(env.calls) == (2 if accepted else 1)
    assert gameplay(env.db) == before


@pytest.mark.anyio
@pytest.mark.parametrize('between_pages', [False, True])
async def test_ownership_loss_before_each_page_and_new_owner_never_retargets(resolved, between_pages):
    env = resolved
    frozen = deepcopy(notices(env.db)[0]['content'])
    if between_pages:
        long_pages(env)
        sleep = env.worker.sleep
        async def remove(delay):
            if delay < 30:
                env.db._data['players']['101']['registered'] = False
            await sleep(delay)
        env.worker.sleep = remove
        await tick(env)
        assert len(env.calls) == 1 and delivery(env)['confirmed_at'] is None
    else:
        env.db.replace_player_countries(101, ['B'])
    env.db.register_player(103)
    env.db.add_player_country(103, 'A')
    await advance(env)
    assert delivery(env)['status'] == 'revoked' and len(env.calls) == int(between_pages)
    assert notices(env.db)[0]['content'] == frozen


@pytest.mark.anyio
@pytest.mark.parametrize('operation', ['switch', 'transfer', 'replace'])
async def test_inflight_resolution_drains_before_identity_or_mode_publication(resolved, operation):
    env = resolved
    blocked = BlockedSend()
    env.worker.send = blocked
    await env.worker.scan()
    await asyncio.wait_for(blocked.entered.wait(), 2)
    def mutate():
        if operation == 'switch':
            env.manager.switch(env.app, actor_user_id=900, mode='testing')
        elif operation == 'transfer':
            env.db.replace_player_countries(101, ['B'])
        else:
            env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    with pytest.raises(NotificationBusy):
        mutate()
    async with env.manager.notifications.control():
        assert blocked.cancelled.is_set()
        mutate()
    assert len(blocked.calls) == 1 and not env.manager.notifications.tasks
    if operation == 'switch':
        disk = env.db.path.read_bytes()
        await advance(env)
        assert env.manager.mode == 'testing' and env.db.path.read_bytes() == disk
    elif operation == 'transfer':
        assert delivery(env)['status'] == 'revoked'
    else:
        assert not notices(env.db)


@pytest.mark.anyio
async def test_normal_testing_showcase_keep_independent_queues_languages_and_instances(resolved):
    env = resolved
    normal = env.db
    disk = normal.path.read_bytes()
    identities = {notices(normal)[0]['content']['instance_id']}
    for mode in ('testing', 'showcase'):
        async with env.manager.notifications.control():
            env.manager.switch(env.app, actor_user_id=900, mode=mode)
        db = env.manager.active
        db.create_country('A', {'resources': {'money': 30}, 'players': []})
        db.register_player(103)
        db.add_player_country(103, 'A')
        db.set_enable_i18n(True)
        db.set_player_language(103, 'uk')
        activate(db)
        record = request(db)
        assert _respond(ResolutionService(db), record, actor=103, option='option:opaque:0').status == 'resolved'
        await advance(env)
        assert env.calls[-1]['chat_id'] == 103 and 'Наслідки завершеного запиту' in env.calls[-1]['text']
        assert normal.path.read_bytes() == disk and notices(db)[0]['content']['mode'] == mode
        identities.add(notices(db)[0]['content']['instance_id'])
    assert len(identities) == 3
    async with env.manager.notifications.control():
        env.manager.switch(env.app, actor_user_id=900, mode='normal')
    await advance(env)
    assert env.calls[-1]['chat_id'] == 101 and 'Applied Resolution effects' in env.calls[-1]['text']


@pytest.mark.anyio
@pytest.mark.parametrize('event_mode', ['recovery', 'preserve'])
async def test_import_archives_old_queue_and_reactivation_is_prospective(resolved, event_mode):
    env = resolved
    incoming = env.db.snapshot()
    env.db.replace_data(incoming, event_mode=event_mode)
    before = gameplay(env.db)
    await tick(env)
    assert not env.calls
    activate(env.db)
    await advance(env)
    assert not env.calls and gameplay(env.db) == before
    resolve(env.db, request(env.db, source_use_id='future'))
    await advance(env)
    assert len(env.calls) == 1
    assert env.db.snapshot()['private_notification_archives'][-1]['original_extension'] == incoming['private_notifications']


@pytest.mark.anyio
async def test_four_families_share_chronological_queue_without_family_priority(world):
    env = world
    activate(env.db)
    resolve(env.db, request(env.db))
    activate_production(env.db)
    activate_trigger(env.db)
    trigger(env.db)
    production(env.db)
    env.db.update_global({'tension': 75})
    expected = [(c['family'], c['id'], user) for c, user, _ in rows(env.db)]
    env.worker.render = Mock(wraps=env.worker.render)
    env.worker.settings = replace(env.worker.settings, scan_limit=1)
    for _ in expected:
        await advance(env)
    assert [(call.args[0]['family'], call.args[0]['id'], call.args[2]) for call in env.worker.render.call_args_list] == expected
    assert {x[0] for x in expected} == {'wt', 'production', 'trigger', 'resolution'}
    assert all(r['status'] == 'confirmed' for _, _, r in rows(env.db))


@pytest.mark.anyio
@pytest.mark.parametrize('kind', ['temporary', 'rate'])
async def test_resolution_retry_fairness_and_rate_cooldown_cross_all_families(world, kind):
    from test_private_notification_capture import _activate
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    activate(env.db)
    resolve(env.db, request(env.db))
    _activate(env.db)
    activate_trigger(env.db)
    activate_production(env.db)
    trigger(env.db)
    production(env.db)
    env.db.update_global({'tension': 50})
    env.clock.now = max(c['created_at'] for c, _, _ in rows(env.db))
    send = env.worker.send
    async def fail_resolution(**kwargs):
        if 'Applied Resolution effects' in kwargs['text']:
            raise SendFailure(kind, 'rate_limited' if kind == 'rate' else 'network_unavailable', 7200 if kind == 'rate' else 0)
        return await send(**kwargs)
    env.worker.send = fail_resolution
    await tick(env)
    assert delivery(env)['status'] == 'retry_wait'
    others = sum(c['family'] != 'resolution' for c, _, _ in rows(env.db))
    for _ in range(others):
        env.mono.now += 1
        await tick(env)
    if kind == 'rate':
        assert not env.calls and delivery(env)['next_attempt_at'] == env.clock.now + 7200
    else:
        assert delivery(env)['next_attempt_at'] == env.clock.now + 5
        assert all(r['status'] == 'confirmed' for c, _, r in rows(env.db) if c['family'] != 'resolution')
    env.worker.send = send
    for _ in range(others + 1):
        await advance(env, 7200)
    assert all(r['status'] == 'confirmed' for _, _, r in rows(env.db))


@pytest.mark.anyio
@pytest.mark.parametrize('origin', ['control_decision', 'decision_trigger', 'event_trigger'])
async def test_public_terminal_outcomes_never_duplicate_but_independent_child_delivers(world, origin):
    from bot.application.decisions import DecisionWarService
    from test_trigger_sources import _choice
    env = world
    db = env.db
    db.replace_data(db.snapshot(), event_mode='recovery')
    activate(db)
    activate_trigger(db)
    action = _choice()
    action['stages'][0]['options'][0]['effects'] = [effect(12)]
    if origin == 'control_decision':
        record = _create(ResolutionService(db), source_kind='control_decision', stages=action['stages'])
    else:
        if origin == 'decision_trigger':
            decision = db.upsert_control_decision('A', dict(number=1, name='SECRET Decision', resource_changes={'money': 3}))
            trigger(db, dict(kind='decision_used', country='A', decision_id=decision['id']), delay_moves=1, action=action)
            DecisionWarService(db).select_decision(country='A', number=1)
        else:
            trigger(db, action=action)
        from bot.application.moves import MoveService
        MoveService(db).progress(caps={}, expected_move=1)
        record, = db.snapshot()['resolutions'].values()
    trigger(db, resource_source(resource='money', source_kinds=['resolution'], threshold=12), [effect(5)])
    await advance(env)
    assert not env.calls
    assert _respond(ResolutionService(db), record, actor=101).status == 'resolved'
    before = gameplay(db)
    for _ in range(2):
        await advance(env)
    assert len(env.calls) == (2 if origin == 'event_trigger' else 1)
    assert sum('+12' in c['text'] for c in env.calls) == (1 if origin == 'event_trigger' else 0)
    assert sum('+5' in c['text'] for c in env.calls) == 1
    assert all('SECRET' not in c['text'] for c in env.calls) and gameplay(db) == before


@pytest.mark.anyio
@pytest.mark.parametrize('size', [2, 10])
@pytest.mark.parametrize('first_family', ['wt', 'production', 'trigger', 'resolution'])
async def test_bounded_four_family_growth_preserves_one_sender_and_whole_group_ack(tmp_path, size, first_family):
    from scripts.measure_notification_worker import fixture
    db, manager, adapter, now = fixture(tmp_path, size, production_moves=size, trigger_moves=size, resolution_moves=size)
    try:
        state = db.snapshot()
        groups = state['private_notifications']['groups']
        assert len(groups) == size * 40
        assert len(state['trigger_occurrences']) == len(state['resolutions']) == size * 10
        assert len(state['event_facts']) >= size * 80
        assert sum(len(r['attempt_history']) for g in groups.values() for r in g['transport']['recipients'].values()) == size * 80
        for group in groups.values():
            if group['content']['family'] != first_family:
                for row in group['transport']['recipients'].values():
                    row['next_attempt_at'] = now + 10000
        validate_extension(state, mode='normal')
        db._store.save(state)
        db._data = state
        before = gameplay(db)
        save = Mock(wraps=db._store.save)
        db._store.save = save
        send = BlockedSend()
        async def virtual_sleep(delay):
            if delay >= 30:
                await asyncio.Event().wait()
            await asyncio.sleep(0)
        render = Mock(wraps=adapter.render)
        worker = NotificationWorker(manager, send=send, render=render, clock=lambda: now,
            sleep=virtual_sleep, random_source=lambda: 0)
        began = time.monotonic()
        await worker.scan()
        await asyncio.wait_for(send.entered.wait(), 5)
        claim_seconds = time.monotonic() - began
        assert claim_seconds < 5  # Bounded local regression, not a production SLA.
        assert save.call_count == 1 and render.call_args.args[0]['family'] == first_family
        for _ in range(3):
            await worker.scan()
        assert save.call_count == 1 and len(send.calls) == 1 and len(manager.notifications.tasks) == 1
        async with asyncio.timeout(2):
            async with manager.lock:
                assert worker.inspect()['pending_groups'] == size * 40
        send.release.set()
        await asyncio.gather(*(task for _, task in list(manager.notifications.tasks.values())))
        await asyncio.sleep(0)
        assert save.call_count == 2 and not manager.notifications.tasks
        assert len(send.calls) == 2 and gameplay(db) == before
        assert sum(row['status'] == 'confirmed' for _, _, row in rows(db)) == 1
        assert all(len(call['text'].encode('utf-16-le')) // 2 <= 4096 for call in send.calls)
        print(f'groups={size*40} facts={len(state["event_facts"])} bytes={db.path.stat().st_size} '
              f'first={first_family} claim_s={claim_seconds:.3f}')
    finally:
        tasks = [task for _, task in list(manager.notifications.tasks.values())]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        db._process_ownership.close()
