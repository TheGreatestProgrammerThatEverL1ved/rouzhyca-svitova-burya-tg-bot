"""G11-Sb: retained Trigger facts through the shared worker, never live services."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import hashlib
import time
from unittest.mock import Mock

import pytest

from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.notification_worker import SendFailure
from bot.application.spirits import SpiritService
from bot.domain.notification_delivery import DeliveryConflict
from bot.domain.private_notifications import validate_extension
from bot.notification_runtime import NotificationBusy
from test_notification_worker import world, tick, rows, expectation, BlockedSend
from test_production_notification_delivery import advance, restart, gameplay, production, ValidHTML
from test_production_notification_capture import activate as activate_production
from test_trigger_notification_capture import activate, trigger, effect, spirit, notices
from test_trigger_counters import resource_source

pytestmark = pytest.mark.core


@pytest.fixture
def triggered(world):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    activate(env.db)
    trigger(env.db)
    MoveService(env.db).progress(caps={}, expected_move=1)
    env.clock.now = max(env.clock.now, notices(env.db)[0]['content']['created_at'])
    return env


def delivery(env):
    return rows(env.db)[0][2]


def long_pages(env):
    env.db.commit(lambda s: s.update(locale_overrides={lang: {'private_trigger': {
        'applied': ('Actual <&> effects. ' if lang == 'en' else 'Наслідки <&>. ') * 260}}
        for lang in ('en', 'uk')}))
    async def virtual_sleep(delay):
        if delay >= 30:
            await asyncio.Event().wait()
        env.mono.now += delay
        await asyncio.sleep(0)
    env.worker.sleep = virtual_sleep
    return env.adapter.render(notices(env.db)[0]['content'], env.db, 101)


def verified(env, kind='spirit_changed'):
    spirit(env.db, active=False)
    source = dict(kind=kind, country='A', spirit_id='s:opaque')
    source.update(dict(anchor='activation', first_move=0, interval_moves=1)
                  if kind == 'spirit_tick' else dict(active=True))
    trigger(env.db, source)
    activate(env.db)
    SpiritService(env.db).set_active(actor_user_id=901, spirit_id='s:opaque', active=True, expected_revision=1)
    env.clock.now = max(env.clock.now, notices(env.db)[0]['content']['created_at'])


@pytest.mark.anyio
@pytest.mark.parametrize('language,heading', [('en', 'Applied event effects'), ('uk', 'Застосовані наслідки події')])
async def test_generic_actual_effects_localized_confirmed_reload_does_not_replay(triggered, language, heading):
    env = triggered
    env.db.set_player_language(101, language)
    before = gameplay(env.db)
    frozen = deepcopy(notices(env.db)[0]['content'])
    await tick(env)
    assert env.calls[0]['chat_id'] == 101 and heading in env.calls[0]['text']
    assert '+7' in env.calls[0]['text'] and 'A' in env.calls[0]['text'] and '2' in env.calls[0]['text']
    assert 'Private Trigger' not in env.calls[0]['text']
    assert delivery(env)['status'] == 'confirmed'
    restart(env)
    await advance(env)
    assert len(env.calls) == 1 and gameplay(env.db) == before
    assert notices(env.db)[0]['content'] == frozen


@pytest.mark.parametrize('kind', ['spirit_changed', 'spirit_tick'])
@pytest.mark.parametrize('current', ['unchanged', 'renamed', 'inactive', 'missing', 'foreign', 'malformed'])
@pytest.mark.parametrize('language', ['en', 'uk'])
def test_verified_frozen_spirit_requires_current_own_source(world, kind, current, language):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    verified(env, kind)
    frozen = deepcopy(notices(env.db)[0]['content'])
    env.db.set_player_language(101, language)
    def change(s):
        source = s['spirits']['s:opaque']
        if current == 'renamed':
            source.update(name='New private name', revision=3)
        elif current == 'inactive':
            source['active'] = False
        elif current == 'missing':
            del s['spirits']['s:opaque']
        elif current == 'foreign':
            source['country'] = 'B'
        elif current == 'malformed':
            source['revision'] = 'broken'
    # Read-time visibility must fail closed even on retained/corrupt source data.
    change(env.db._data)
    text = '\n'.join(env.adapter.render(frozen, env.db, 101))
    assert ('&lt;Spirit &amp; name&gt;' in text) == (current in {'unchanged', 'renamed', 'inactive'})
    assert 'New private name' not in text and 'PRIVATE description' not in text
    assert frozen == notices(env.db)[0]['content']


@pytest.mark.parametrize('damage', ['attribution', 'witness', 'relationship', 'late', 'revision'])
def test_invalid_spirit_evidence_renders_generic_even_with_live_source(world, damage):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    verified(env)
    content = deepcopy(notices(env.db)[0]['content'])
    metadata = content['source_metadata']
    if damage == 'attribution':
        metadata['attribution'] = 'trigger'
    elif damage == 'witness':
        metadata['spirit']['evidence_fact_id'] = 'event:999999'
    elif damage == 'revision':
        metadata['spirit']['revision'] += 1
    elif damage == 'late':
        content['fact_ids'] = [metadata['spirit']['evidence_fact_id']]
    else:
        env.db._data['trigger_occurrences'][content['cause_id']]['source']['country'] = 'B'
    assert 'Spirit &amp; name' not in '\n'.join(env.adapter.render(content, env.db, 101))


@pytest.mark.anyio
@pytest.mark.parametrize('timing', ['direct', 'delayed', 'recurring'])
async def test_source_timing_decision_parent_exclusion_and_recurring_moves(world, timing):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    activate(env.db)
    if timing == 'recurring':
        spirit(env.db)
        trigger(env.db, dict(kind='spirit_tick', country='A', spirit_id='s:opaque',
                             anchor='campaign', first_move=2, interval_moves=1))
    else:
        decision = env.db.upsert_control_decision('A', dict(number=1, name='PRIVATE Decision', resource_changes={'money': 11}))
        if timing == 'delayed':
            trigger(env.db, dict(kind='decision_used', country='A', decision_id=decision['id']), delay_moves=2)
        else:
            trigger(env.db)
        DecisionWarService(env.db).select_decision(country='A', number=1)
    MoveService(env.db).progress(caps={}, expected_move=1)
    if timing == 'delayed':
        assert not notices(env.db)
    MoveService(env.db).progress(caps={}, expected_move=2)
    expected = 2 if timing == 'recurring' else 1
    assert len(notices(env.db)) == expected
    before = gameplay(env.db)
    for _ in range(expected):
        await advance(env)
    texts = [call['text'] for call in env.calls]
    assert len(texts) == expected and all('+7' in text and '+11' not in text for text in texts)
    phrase = {'direct': 'source event’s move', 'delayed': 'after a delay', 'recurring': 'recurring event'}[timing]
    assert all(phrase in text for text in texts)
    assert all('PRIVATE Decision' not in text for text in texts)
    assert gameplay(env.db) == before


@pytest.mark.anyio
async def test_chains_foreign_effects_own_rows_pools_caps_and_hidden_metadata(world):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    activate(env.db)
    spirit(env.db, active=False)
    env.db.commit(lambda s: [s['countries'][c]['resources'].update(money=30) for c in ('A', 'B')])
    env.db.commit(lambda s: s['countries']['A'].update(resource_caps={'steel': {'max': 30}}))
    parent = trigger(env.db, dict(kind='spirit_changed', country='A', spirit_id='s:opaque', active=True),
        [effect(100, resource='steel'), effect(20), effect(-20), effect(4, resource='divisions'),
         effect(3, resource='divisions', kind='add_cap_exempt'), effect(9, target={'fixed': 'B'})],
        conditions=['B.money > 0'])
    trigger(env.db, resource_source(resource='money', source_kinds=['trigger_occurrence'], threshold=20),
            [effect(5, resource='oil')])
    SpiritService(env.db).set_active(actor_user_id=901, spirit_id='s:opaque', active=True, expected_revision=1)
    captured = deepcopy([g['content'] for g in notices(env.db)])
    assert captured, [(o['status'], o['result']) for o in env.db.snapshot()['trigger_occurrences'].values()]
    before = gameplay(env.db)
    for _ in range(3):
        await advance(env)
    assert len(env.calls) == 3
    own = next(c['text'] for c in env.calls if c['chat_id'] == 101 and '+4' in c['text'])
    foreign = next(c['text'] for c in env.calls if c['chat_id'] == 102)
    assert all(amount in own for amount in ('+30', '+20', '-20', '+4', '+3'))
    assert '+100' not in own and 'Adjusted by resource limits' in own
    assert 'cap-exempt pool' in own and 'Spirit &amp; name' in own
    assert '+9' in foreign and 'Country: B' in foreign
    assert 'Spirit &amp; name' not in foreign and '+20' not in foreign and '+4' not in foreign
    for call in env.calls:
        assert all(secret not in call['text'] for secret in
                   ('Private Trigger', 'B.money', parent['id'], 's:opaque', 'trigger_occurrence', 'PRIVATE description'))
    assert [g['content'] for g in notices(env.db)] == captured and gameplay(env.db) == before


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_en_uk_html_pagination_and_private_metadata_allowlist(triggered, language):
    env = triggered
    env.db.set_player_language(101, language)
    long_pages(env)
    content = deepcopy(notices(env.db)[0]['content'])
    content['country'] = '<b>A & 🏭</b>'
    content['source_metadata'].update(label='SECRET Trigger', conditions='SECRET predicate',
                                      bindings='SECRET resources', foreign='SECRET balance')
    pages = env.adapter.render(content, env.db, 101)
    assert len(pages) > 1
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
@pytest.mark.parametrize('failure', [SendFailure('ambiguous', 'timeout'),
    SendFailure('temporary', 'network_unavailable'), SendFailure('permanent', 'bot_blocked')])
async def test_trigger_durable_outcomes_and_ambiguous_retry(triggered, failure):
    env = triggered
    before = gameplay(env.db)
    send = env.worker.send
    async def fail(**kwargs):
        env.calls.append(kwargs)  # Acceptance may precede an ambiguous timeout.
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
async def test_partial_pages_keep_ids_and_retry_entire_group_in_current_language(triggered):
    env = triggered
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
    assert delivery(env)['attempt_history'][0]['message_ids'] == [1]
    assert gameplay(env.db) == before
    env.db.set_player_language(101, 'uk')
    env.worker.send = send
    await advance(env, 5)
    assert 'Сповіщення' in env.calls[1]['text']
    assert delivery(env)['status'] == 'confirmed' and delivery(env)['ambiguous_delivery']
    assert len(delivery(env)['message_ids']) == len(env.calls)
    assert notices(env.db)[0]['content'] == frozen


@pytest.mark.anyio
@pytest.mark.parametrize('stage', ['claim', 'ack'])
async def test_save_failures_and_abandoned_claim_recovery_never_replay_gameplay(triggered, stage, monkeypatch):
    env = triggered
    save = env.db._store.save
    before = gameplay(env.db)
    def fail(state):
        row = next(iter(state['private_notifications']['groups'].values()))['transport']['recipients']['101']
        if row['status'] == ('claimed' if stage == 'claim' else 'confirmed'):
            raise OSError('local fault')
        return save(state)
    monkeypatch.setattr(env.db._store, 'save', fail)
    await tick(env)
    assert delivery(env)['status'] == ('pending' if stage == 'claim' else 'claimed')
    assert len(env.calls) == (0 if stage == 'claim' else 1)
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
@pytest.mark.parametrize('between_pages', [False, True])
async def test_ownership_loss_never_retargets_frozen_recipient(triggered, between_pages):
    env = triggered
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
async def test_visibility_loss_between_pages_stops_frozen_label_then_retries_generic(world):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    verified(env)
    long_pages(env)
    frozen = deepcopy(notices(env.db)[0]['content'])
    sleep = env.worker.sleep
    async def hide(delay):
        if delay < 30:
            env.db._data['spirits']['s:opaque']['country'] = 'B'
        await sleep(delay)
    env.worker.sleep = hide
    await tick(env)
    assert len(env.calls) == 1 and delivery(env)['status'] == 'retry_wait'
    assert 'Spirit &amp; name' in env.calls[0]['text']
    env.worker.sleep = sleep
    await advance(env, 5)
    assert delivery(env)['status'] == 'confirmed'
    assert all('Spirit &amp; name' not in call['text'] for call in env.calls[1:])
    assert notices(env.db)[0]['content'] == frozen


@pytest.mark.anyio
@pytest.mark.parametrize('operation', ['switch', 'transfer', 'replace'])
async def test_inflight_trigger_drains_before_runtime_publication(triggered, operation):
    env = triggered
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
async def test_normal_testing_showcase_independent_trigger_queues(triggered):
    env = triggered
    normal = env.db
    disk = normal.path.read_bytes()
    for mode in ('testing', 'showcase'):
        async with env.manager.notifications.control():
            env.manager.switch(env.app, actor_user_id=900, mode=mode)
        db = env.manager.active
        db.create_country('A', {'resources': {}, 'players': []})
        db.register_player(103)
        db.add_player_country(103, 'A')
        db.set_enable_i18n(True)
        db.set_player_language(103, 'uk')
        db.add_admin(901)
        trigger(db, dict(kind='world_war_changed', country='A', to=1))
        activate(db)
        from bot.application.wt_rules import WtRuleService
        WtRuleService(db).set_world_war(actor_user_id=900, expected=0, value=1)
        await advance(env)
        assert env.calls[-1]['chat_id'] == 103 and 'Застосовані наслідки події' in env.calls[-1]['text']
        assert normal.path.read_bytes() == disk and notices(db)[0]['content']['mode'] == mode
    async with env.manager.notifications.control():
        env.manager.switch(env.app, actor_user_id=900, mode='normal')
    await advance(env)
    assert env.calls[-1]['chat_id'] == 101 and 'Applied event effects' in env.calls[-1]['text']


@pytest.mark.anyio
async def test_three_families_chronological_order_shared_rate_and_retry_fairness(world):
    env = world
    activate_production(env.db)
    activate(env.db)
    trigger(env.db)
    production(env.db)
    env.db.update_global({'tension': 75})
    expected = [(c['family'], c['id'], user) for c, user, _ in rows(env.db)]
    render = Mock(wraps=env.worker.render)
    env.worker.render = render
    env.worker.settings = replace(env.worker.settings, scan_limit=1)
    for _ in expected:
        await advance(env)
    assert [(call.args[0]['family'], call.args[0]['id'], call.args[2]) for call in render.call_args_list] == expected
    assert {x[0] for x in expected} == {'wt', 'production', 'trigger'}
    assert all(r['status'] == 'confirmed' for _, _, r in rows(env.db))
    # Trigger-specific rate hold fences every family; ordinary failure yields.
    trigger(env.db, dict(kind='opening_move', country='A', move=3))
    production(env.db)
    initial = env.worker.send
    async def rate(**kwargs):
        if 'Applied event effects' in kwargs['text']:
            raise SendFailure('rate', 'rate_limited', 7200)
        return await initial(**kwargs)
    env.worker.send = rate
    await advance(env)  # Production precedes the opening Trigger.
    await advance(env)  # Trigger rate limit must fence subsequent WT work too.
    assert next(r for c, _, r in rows(env.db) if c['family'] == 'trigger' and c['move'] == 3)['status'] == 'retry_wait'
    env.db.update_global({'tension': 100})
    calls = len(env.calls)
    await advance(env, 100)
    assert len(env.calls) == calls
    assert any(r['next_attempt_at'] == env.clock.now + 7100 for _, _, r in rows(env.db) if r['status'] == 'retry_wait')
    env.worker.send = initial
    await advance(env, 7200)
    assert len(env.calls) > calls


@pytest.mark.anyio
@pytest.mark.parametrize('size', [2, 10])
@pytest.mark.parametrize('first_family', ['wt', 'production', 'trigger'])
async def test_bounded_growing_trigger_event_history_one_sender_one_ack(tmp_path, size, first_family):
    from scripts.measure_notification_worker import fixture
    db, manager, adapter, now = fixture(tmp_path, size, production_moves=size, trigger_moves=size)
    try:
        state = db.snapshot()
        groups = state['private_notifications']['groups']
        assert len(groups) == size * 30
        assert len(state['trigger_occurrences']) == size * 10
        assert len(state['event_facts']) >= size * 70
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
        from bot.application.notification_worker import NotificationWorker
        render = Mock(wraps=adapter.render)
        worker = NotificationWorker(manager, send=send, render=render, clock=lambda: now,
            sleep=virtual_sleep, random_source=lambda: 0)
        began = time.monotonic()
        await worker.scan()
        await asyncio.wait_for(send.entered.wait(), 5)
        claim_seconds = time.monotonic() - began
        assert claim_seconds < 5  # Generous bounded local probe, not a production SLA.
        assert save.call_count == 1 and render.call_args.args[0]['family'] == first_family
        for _ in range(3):
            await worker.scan()
        assert save.call_count == 1 and len(send.calls) == 1 and len(manager.notifications.tasks) == 1
        async with asyncio.timeout(1):
            async with manager.lock:
                assert worker.inspect()['pending_groups'] == size * 30
        send.release.set()
        await asyncio.gather(*(task for _, task in list(manager.notifications.tasks.values())))
        await asyncio.sleep(0)
        assert save.call_count == 2 and not manager.notifications.tasks
        assert len(send.calls) == 2 and gameplay(db) == before
        assert sum(row['status'] == 'confirmed' for _, _, row in rows(db)) == 1
        assert all(len(call['text'].encode('utf-16-le')) // 2 <= 4096 for call in send.calls)
        print(f'groups={size*30} facts={len(state["event_facts"])} '
              f'bytes={db.path.stat().st_size} first={first_family} claim_s={claim_seconds:.3f}')
    finally:
        tasks = [task for _, task in list(manager.notifications.tasks.values())]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        db._process_ownership.close()


@pytest.mark.anyio
@pytest.mark.parametrize('decision_source', [False, True])
async def test_terminal_resolution_effects_have_no_duplicate_but_child_grant_delivers(world, decision_source):
    from bot.application.resolutions import ResolutionService
    from test_trigger_sources import _choice
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    action = _choice()
    action['stages'][0]['options'][0]['effects'] = [effect(12)]
    if decision_source:
        decision = env.db.upsert_control_decision('A', dict(number=1, name='Decision', resource_changes={'money': 3}))
        trigger(env.db, dict(kind='decision_used', country='A', decision_id=decision['id']), delay_moves=1, action=action)
        DecisionWarService(env.db).select_decision(country='A', number=1)
    else:
        trigger(env.db, action=action)
    trigger(env.db, resource_source(resource='money', source_kinds=['resolution'], threshold=12), [effect(5)])
    activate(env.db)
    MoveService(env.db).progress(caps={}, expected_move=1)
    assert not notices(env.db)
    await advance(env)
    assert not env.calls
    request, = env.db.snapshot()['resolutions'].values()
    result = ResolutionService(env.db).respond(resolution_id=request['id'], expected_revision=1,
        stage_id='choice', expected_stage_revision=1, option_id='yes', actor_user_id=101)
    assert result.status == 'resolved'
    before = gameplay(env.db)
    await advance(env)
    assert len(env.calls) == 1 and '+5' in env.calls[0]['text']
    assert '+12' not in env.calls[0]['text'] and '+3' not in env.calls[0]['text']
    assert gameplay(env.db) == before


@pytest.mark.anyio
async def test_import_archives_trigger_history_and_activation_remains_prospective(triggered):
    env = triggered
    incoming = env.db.snapshot()
    env.db.replace_data(incoming, event_mode='recovery')
    before = gameplay(env.db)
    await tick(env)
    assert not env.calls
    activate(env.db)
    await advance(env)
    assert not env.calls and gameplay(env.db) == before
    trigger(env.db, dict(kind='opening_move', country='A', move=3))
    MoveService(env.db).progress(caps={}, expected_move=2)
    await advance(env)
    assert len(env.calls) == 1 and notices(env.db)[0]['content']['move'] == 3
    assert env.db.snapshot()['private_notification_archives'][-1]['original_extension'] == incoming['private_notifications']


@pytest.mark.anyio
async def test_temporary_trigger_retry_yields_to_due_production_and_wt(world):
    env = world
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    verified(env)
    activate_production(env.db)
    from test_private_notification_capture import _activate
    _activate(env.db)
    env.db.update_global({'tension': 50})
    production(env.db)
    send = env.worker.send
    async def fail_trigger(**kwargs):
        if 'Applied event effects' in kwargs['text']:
            raise SendFailure('temporary', 'network_unavailable')
        return await send(**kwargs)
    env.worker.send = fail_trigger
    await advance(env)
    row = next(r for c, _, r in rows(env.db) if c['family'] == 'trigger')
    assert row['status'] == 'retry_wait' and row['next_attempt_at'] == env.clock.now + 5
    due_others = sum(c['family'] != 'trigger' for c, _, r in rows(env.db))
    for _ in range(due_others):
        # All other work should complete before this Trigger's retry is due.
        env.mono.now += 1
        await tick(env)
    assert all(r['status'] == 'confirmed' for c, _, r in rows(env.db) if c['family'] != 'trigger')
    assert next(r for c, _, r in rows(env.db) if c['family'] == 'trigger') == row
    env.worker.send = send
    await advance(env, 5)
    assert next(r for c, _, r in rows(env.db) if c['family'] == 'trigger')['status'] == 'confirmed'
