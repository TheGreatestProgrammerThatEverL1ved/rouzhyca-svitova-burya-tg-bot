"""G11-Pb exercises the shared real worker with local state and fake Telegram."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import hashlib
from html.parser import HTMLParser
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application.moves import MoveService
from bot.application.notification_worker import NotificationWorker, SendFailure
from bot.database import Database
from bot.domain.notification_delivery import DeliveryConflict
from bot.domain.private_notifications import validate_extension
from bot.i18n import I18nManager
from bot.notification_runtime import NotificationBusy
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from test_notification_worker import world, tick, rows, expectation, BlockedSend
from test_production_notification_capture import activate, groups

pytestmark = pytest.mark.core


def production(db, *, country='A', move=None):
    db.commit(lambda s: s['countries'][country]['resources'].update(
        money=30, happiness=100, factories=2, military_factories=1, shipyards=1, steel=100, oil=100))
    MoveService(db).progress(caps={}, expected_move=move or db.snapshot()['global_variables']['move_number'])


@pytest.fixture
def produced(world):
    env = world
    # Fresh instance, production cutover only; the incoming WT queue stays archived.
    env.db.replace_data(env.db.snapshot(), event_mode='recovery')
    env.db.commit(lambda s: s.update(resource_caps={
        'money': {'max': 80}, 'divisions': {'max': 14}, 'ships': {'max': 6}}))
    activate(env.db)
    production(env.db)
    env.clock.now = max(env.clock.now, groups(env.db)[0]['content']['created_at'])
    return env


def delivery(env):
    return rows(env.db)[0][2]


def gameplay(db):
    state = db.snapshot()
    state.pop('private_notifications', None)
    return state


async def advance(env, seconds=1000):
    env.clock.now += seconds
    env.mono.now += seconds
    await tick(env)


def restart(env):
    env.db._process_ownership.close()
    db = Database(path=env.db.path, remote_mirror=None, process_owned=True)
    manager = RuntimeDatabaseManager(db, env.manager.bootstrap_config, RuntimeConfig(
        env.manager.runtime.config, db, I18nManager(env.manager.runtime.config)))
    worker = NotificationWorker(manager, send=env.worker.send, render=env.adapter.render,
        clock=env.clock, monotonic=env.mono, random_source=lambda: 0)
    env.db, env.manager, env.worker = db, manager, worker
    env.app.bot_data.update(db=db, database_manager=manager)


def long_pages(env):
    # Real localized pagination of a retained summary, not fabricated extra facts.
    env.db.commit(lambda s: s.update(locale_overrides={lang: {'private_production': {
        'applied': ('Actual <&> production. ' if lang == 'en' else 'Виробництво <&>. ') * 220}}
        for lang in ('en', 'uk')}))
    async def virtual_sleep(delay):
        if delay >= 30:
            await asyncio.Event().wait()
        env.mono.now += delay
        await asyncio.sleep(0)
    env.worker.sleep = virtual_sleep
    content = groups(env.db)[0]['content']
    return env.adapter.render(content, env.db, 101)


@pytest.mark.anyio
@pytest.mark.parametrize('language,heading,labels', [
    ('en', 'Production results', ['Factories', 'Money', 'Military factories', 'Divisions', 'Shipyards', 'Ships']),
    ('uk', 'Результати виробництва', ['Фабрики', 'Фінанси', 'Військові заводи', 'Дивізії', 'Верфі', 'Кораблі'])])
async def test_actual_capped_production_delivered_localized_once_and_reload_safe(produced, language, heading, labels):
    env = produced
    env.db.set_player_language(101, language)
    # Current infrastructure/modifiers no longer describe the retained production.
    env.db.commit(lambda s: s['countries']['A'].update(modifiers={'factory_production': 99}))
    before = gameplay(env.db)
    content = deepcopy(groups(env.db)[0]['content'])
    await tick(env)
    text = env.calls[0]['text']
    assert heading in text and all(label.lower() in text.lower() for label in labels)
    assert '1' in text and 'A' in text
    assert '+50' in text and '+4' in text and '+3' in text
    assert '+200' in text and '+10' in text  # Explicit requested/actual distinction.
    assert ('Requested +200; applied +50' in text if language == 'en' else 'Запитано +200; застосовано +50' in text)
    assert 'threshold' not in text and 'Spirit' not in text and 'дух' not in text.lower()
    assert env.calls[0]['chat_id'] == 101
    assert delivery(env)['status'] == 'confirmed' and delivery(env)['message_ids'] == [1]
    assert gameplay(env.db) == before and groups(env.db)[0]['content'] == content
    restart(env)
    await advance(env)
    assert len(env.calls) == 1 and gameplay(env.db) == before


@pytest.mark.anyio
@pytest.mark.parametrize('failure', [SendFailure('ambiguous', 'timeout'),
    SendFailure('temporary', 'network_unavailable'), SendFailure('permanent', 'bot_blocked')])
async def test_production_transport_outcomes_reuse_existing_cas(produced, failure):
    env = produced
    before = gameplay(env.db)
    original_send = env.worker.send
    async def fail(**kwargs):
        raise failure
    env.worker.send = fail
    await tick(env)
    status = 'permanent_failed' if failure.kind == 'permanent' else 'retry_wait'
    assert delivery(env)['status'] == status and delivery(env)['attempt_count'] == 1
    assert delivery(env)['message_ids'] == []
    if status == 'retry_wait':
        assert delivery(env)['next_attempt_at'] == env.clock.now + 5
        env.worker.send = original_send
        restart(env)
        await advance(env, 5)
        assert delivery(env)['status'] == 'confirmed' and delivery(env)['attempt_count'] == 2
    else:
        await advance(env)
        assert delivery(env)['attempt_count'] == 1
    assert gameplay(env.db) == before


@pytest.mark.anyio
async def test_partial_real_pages_retry_whole_group_with_language_change_and_frozen_content(produced):
    env = produced
    pages = long_pages(env)
    assert len(pages) >= 2
    before = gameplay(env.db)
    content = deepcopy(groups(env.db)[0]['content'])
    calls = []
    async def fail_second(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise SendFailure('ambiguous', 'timeout')
        return 501
    env.worker.send = fail_second
    await tick(env)
    assert delivery(env)['status'] == 'retry_wait' and delivery(env)['message_ids'] == [501]
    assert delivery(env)['confirmed_at'] is None
    assert delivery(env)['attempt_history'][0]['message_ids'] == [501]
    assert gameplay(env.db) == before
    env.db.set_player_language(101, 'uk')
    new_pages = env.adapter.render(content, env.db, 101)
    assert len(new_pages) > 1 and 'Сповіщення' in new_pages[0]
    env.worker.send = env.adapter.send
    # Use the same shared adapter but its transport is an explicit fake.
    env.app.bot.send_message = AsyncMock(side_effect=[type('Message', (), {'message_id': 600+n})()
                                                       for n in range(len(new_pages))])
    await advance(env, 5)
    assert delivery(env)['status'] == 'confirmed'
    assert delivery(env)['message_ids'] == [501] + [600+n for n in range(len(new_pages))]
    assert env.app.bot.send_message.await_count == len(new_pages)
    assert env.app.bot.send_message.call_args_list[0].kwargs['text'] == new_pages[0]
    assert groups(env.db)[0]['content'] == content
    assert delivery(env)['ambiguous_delivery'] is True


@pytest.mark.anyio
@pytest.mark.parametrize('stage', ['claim', 'acknowledgement'])
async def test_production_save_failure_cannot_send_before_claim_or_false_ack(produced, monkeypatch, stage):
    env = produced
    original = env.db._store.save
    before = gameplay(env.db)
    def save(state):
        status = next(iter(state['private_notifications']['groups'].values()))['transport']['recipients']['101']['status']
        if status == ('claimed' if stage == 'claim' else 'confirmed'):
            raise OSError('temporary save failure')
        return original(state)
    monkeypatch.setattr(env.db._store, 'save', save)
    await tick(env)
    assert delivery(env)['status'] == ('pending' if stage == 'claim' else 'claimed')
    assert len(env.calls) == (0 if stage == 'claim' else 1)
    assert gameplay(env.db) == before
    monkeypatch.setattr(env.db._store, 'save', original)
    restart(env)
    if stage == 'acknowledgement':
        await advance(env, 120)
        assert delivery(env)['status'] == 'retry_wait'
        await advance(env, 5)
    else:
        await tick(env)
    assert delivery(env)['status'] == 'confirmed'
    assert len(env.calls) == (1 if stage == 'claim' else 2)
    assert gameplay(env.db) == before


@pytest.mark.anyio
@pytest.mark.parametrize('accepted', [False, True])
async def test_restart_recovers_production_claim_only_after_expiry_without_replaying(produced, accepted):
    env = produced
    old = env.worker._service(env.db, 0).claim(expectation(env), lease_seconds=120).expectation
    if accepted:
        env.calls.append({'chat_id': 101, 'text': 'hypothetically accepted'})
    before = gameplay(env.db)
    restart(env)
    await tick(env)
    assert delivery(env)['status'] == 'claimed' and len(env.calls) == int(accepted)
    await advance(env, 120)
    assert delivery(env)['status'] == 'retry_wait'
    with pytest.raises(DeliveryConflict):
        env.worker._service(env.db, 0).confirm(old, message_ids=(999,))
    await advance(env, 5)
    assert delivery(env)['status'] == 'confirmed' and len(env.calls) == 1 + int(accepted)
    assert gameplay(env.db) == before


@pytest.mark.anyio
@pytest.mark.parametrize('change', ['unregister', 'transfer', 'recreate'])
async def test_removed_recipient_never_retargets_or_revives(produced, change):
    env = produced
    frozen = deepcopy(groups(env.db)[0]['content'])
    if change == 'unregister':
        env.db.commit(lambda s: s['players']['101'].update(registered=False))
    elif change == 'transfer':
        env.db.replace_player_countries(101, ['B'])
    else:
        old = env.db.snapshot()['countries']['A']
        old['players'] = []
        with env.db.batch_update():
            env.db.delete_country('A')
            env.db.create_country('A', old)
            env.db.add_player_country(101, 'A')
    env.db.register_player(103)
    env.db.add_player_country(103, 'A')
    await tick(env)
    assert not env.calls and delivery(env)['status'] == 'revoked'
    assert groups(env.db)[0]['content'] == frozen
    env.db.register_player(101)
    env.db.add_player_country(101, 'A')
    await advance(env)
    assert not env.calls and delivery(env)['status'] == 'revoked'


@pytest.mark.anyio
async def test_authorization_rechecked_between_real_pages(produced):
    env = produced
    assert len(long_pages(env)) > 1
    original_sleep = env.worker.sleep
    async def remove_between_pages(delay):
        if delay < 30:
            # Simulates authority lost immediately before a request. Normal
            # controls drain the group first; the page fence must still hold.
            env.db._data['players']['101']['registered'] = False
        await original_sleep(delay)
    env.worker.sleep = remove_between_pages
    await tick(env)
    assert len(env.calls) == 1 and delivery(env)['status'] == 'retry_wait'
    assert delivery(env)['confirmed_at'] is None
    await advance(env)
    assert delivery(env)['status'] == 'revoked' and len(env.calls) == 1


@pytest.mark.anyio
@pytest.mark.parametrize('operation', ['switch', 'transfer', 'replace'])
async def test_production_inflight_control_drains_before_publication(produced, operation):
    env = produced
    send = BlockedSend()
    env.worker.send = send
    await env.worker.scan()
    await asyncio.wait_for(send.entered.wait(), timeout=2)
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
        assert send.cancelled.is_set()
        mutate()
    assert len(send.calls) == 1 and not env.manager.notifications.tasks
    if operation == 'transfer':
        assert delivery(env)['status'] == 'revoked'
    if operation == 'replace':
        assert env.db.snapshot()['private_notifications']['groups'] == {}
    if operation == 'switch':
        assert env.manager.mode == 'testing'
        before = env.db.path.read_bytes()
        await tick(env)
        assert env.db.path.read_bytes() == before and len(send.calls) == 1


@pytest.mark.anyio
async def test_normal_testing_showcase_queues_and_language_remain_independent(produced):
    env = produced
    normal = env.db
    normal_bytes = normal.path.read_bytes()
    for mode in ('testing', 'showcase'):
        async with env.manager.notifications.control():
            env.manager.switch(env.app, actor_user_id=900, mode=mode)
        sandbox = env.manager.active
        sandbox.create_country('Synthetic', {'resources': {}, 'players': []})
        sandbox.register_player(103)
        sandbox.add_player_country(103, 'Synthetic')
        sandbox.set_enable_i18n(True)
        sandbox.set_player_language(103, 'uk')
        activate(sandbox)
        production(sandbox, country='Synthetic')
        env.clock.now = max(env.clock.now, groups(sandbox)[0]['content']['created_at'])
        await advance(env)
        assert env.calls[-1]['chat_id'] == 103 and 'Результати виробництва' in env.calls[-1]['text']
        assert normal.path.read_bytes() == normal_bytes
        assert sandbox.database_mode == mode and groups(sandbox)[0]['content']['mode'] == mode
    async with env.manager.notifications.control():
        env.manager.switch(env.app, actor_user_id=900, mode='normal')
    await advance(env)
    assert env.calls[-1]['chat_id'] == 101 and 'Production results' in env.calls[-1]['text']
    assert groups(normal)[0]['content']['mode'] == 'normal'


@pytest.mark.anyio
async def test_prospective_cutover_and_import_archives_never_backfill(produced):
    env = produced
    incoming = env.db.snapshot()
    env.db.replace_data(incoming, event_mode='recovery')
    before = gameplay(env.db)
    await tick(env)
    assert not env.calls
    activate(env.db)
    await tick(env)
    assert not env.calls and gameplay(env.db) == before
    production(env.db, move=2)
    await advance(env)
    assert len(env.calls) == 1 and groups(env.db)[0]['content']['move'] == 2
    archives = env.db.snapshot()['private_notification_archives']
    assert archives[-1]['original_extension'] == incoming['private_notifications']


@pytest.mark.anyio
async def test_mixed_family_due_order_retries_and_later_groups_are_fair(world):
    env = world
    activate(env.db)
    production(env.db)
    env.db.update_global({'tension': 75})  # More WT groups after production.
    expected = [(content['family'], content['id'], user) for content, user, _ in rows(env.db)]
    env.worker.settings = replace(env.worker.settings, scan_limit=1)
    rendered = []
    original = env.worker.render
    def render(content, db, recipient):
        rendered.append((content['family'], content['id'], recipient))
        return original(content, db, recipient)
    env.worker.render = render
    for _ in expected:
        await advance(env)
    assert rendered == expected
    assert {x[0] for x in rendered} == {'wt', 'production'}
    assert all(row['status'] == 'confirmed' for _, _, row in rows(env.db))
    assert env.worker.inspect()['pending_groups'] == 0
    # Confirmed mixed groups stay terminal after reload.
    restart(env)
    await advance(env)
    assert rendered == expected


@pytest.mark.anyio
async def test_retrying_production_does_not_block_due_wt_and_rate_limit_is_shared(world):
    env = world
    activate(env.db)
    production(env.db)
    initial = env.worker.send
    async def rate_on_production(**kwargs):
        if 'Production results' in kwargs['text']:
            raise SendFailure('rate', 'rate_limited', 7200)
        return await initial(**kwargs)
    env.worker.send = rate_on_production
    for _ in range(3):
        await advance(env)
    prod_row = next(row for content, _, row in rows(env.db) if content['family'] == 'production')
    assert prod_row['status'] == 'retry_wait'
    env.db.update_global({'tension': 75})
    calls = len(env.calls)
    await advance(env, 100)
    assert len(env.calls) == calls  # Server cooldown applies across both families.
    env.worker.send = initial
    await advance(env, 7200)
    assert len(env.calls) > calls


class ValidHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
    def handle_starttag(self, tag, attrs):
        self.stack.append(tag)
    def handle_endtag(self, tag):
        assert self.stack.pop() == tag


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_rendering_escapes_labels_overrides_and_paginates_utf16_without_private_metadata(produced, language):
    env = produced
    env.db.set_player_language(101, language)
    long_pages(env)
    content = deepcopy(groups(env.db)[0]['content'])
    content['country'] = '<b>A & 🏭</b>'
    content['source_metadata']['spirit'] = 'secret-source'
    content['source_metadata']['conditions'] = 'hidden predicate'
    pages = env.adapter.render(content, env.db, 101)
    assert len(pages) > 1
    reference = hashlib.sha256(content['id'].encode()).hexdigest()[:12]
    for page in pages:
        assert len(page.encode('utf-16-le')) // 2 <= 4096
        assert reference in page and ('Part' if language == 'en' else 'Частина') in page
        assert 'secret-source' not in page and 'hidden predicate' not in page
        assert 'cause_id' not in page and 'requested_delta' not in page
        parser = ValidHTML()
        parser.feed(page)
        assert parser.stack == []
    assert '&lt;b&gt;A &amp;' in pages[0]
    assert '&lt;&amp;&gt;' in ''.join(pages)


@pytest.mark.anyio
async def test_temporary_production_retry_yields_to_other_due_work(world):
    env = world
    activate(env.db)
    production(env.db)
    original = env.worker.send
    async def fail_production(**kwargs):
        if 'Production results' in kwargs['text']:
            raise SendFailure('temporary', 'network_unavailable')
        return await original(**kwargs)
    env.worker.send = fail_production
    for _ in range(3):
        await advance(env)
    prod = next(row for content, _, row in rows(env.db) if content['family'] == 'production')
    assert prod['status'] == 'retry_wait' and prod['attempt_count'] == 1
    env.db.update_global({'tension': 75})
    for _ in range(3):
        await advance(env, 1)
    assert len(env.calls) == 5
    assert next(row for content, _, row in rows(env.db) if content['family'] == 'production') == prod
    env.worker.send = original
    await advance(env, 10)
    assert groups(env.db)[0]['transport']['recipients']['101']['status'] == 'confirmed'


@pytest.mark.anyio
@pytest.mark.parametrize('first_family', ['wt', 'production'])
async def test_bounded_mixed_workload_has_one_claim_and_live_sender(tmp_path, first_family):
    from scripts.measure_notification_worker import fixture
    db, manager, adapter, now = fixture(tmp_path, 10, production_moves=10)
    try:
        state = db.snapshot()
        for group in state['private_notifications']['groups'].values():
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
        await worker.scan()
        await asyncio.wait_for(send.entered.wait(), timeout=2)
        assert len(manager.notifications.tasks) == 1 and save.call_count == 1
        assert render.call_args.args[0]['family'] == first_family
        # No additional claims/writes, regardless of a 400-recipient mixed backlog.
        for _ in range(3):
            await worker.scan()
        assert save.call_count == 1 and len(send.calls) == 1
        async with asyncio.timeout(1):
            async with manager.lock:
                assert worker.inspect()['pending_groups'] == 200
        send.release.set()
        await asyncio.gather(*(task for _, task in list(manager.notifications.tasks.values())))
        await asyncio.sleep(0)
        assert save.call_count == 2 and not manager.notifications.tasks
        assert worker.inspect()['maximum_attempts'] == 2  # One retained + one new attempt.
        assert len(send.calls) == 2  # Real two-page group, one whole-group acknowledgement.
        assert all(len(call['text'].encode('utf-16-le')) // 2 <= 4096 for call in send.calls)
        assert gameplay(db) == before
    finally:
        for _, task in list(manager.notifications.tasks.values()):
            task.cancel()
        await asyncio.gather(*(task for _, task in list(manager.notifications.tasks.values())), return_exceptions=True)
        db._process_ownership.close()


@pytest.mark.anyio
async def test_multi_country_controller_gets_only_frozen_country_summaries(produced):
    env = produced
    env.db.add_player_country(101, 'B')
    env.db.commit(lambda s: s['countries']['B']['resources'].update(factories=1))
    MoveService(env.db).progress(caps={}, expected_move=2)
    before = gameplay(env.db)
    for _ in range(3):
        await advance(env)
    assert [call['chat_id'] for call in env.calls] == [101, 101, 102]
    assert 'Country: A' in env.calls[0]['text'] and 'Country: B' in env.calls[1]['text']
    assert all('Production results' in call['text'] for call in env.calls)
    assert gameplay(env.db) == before
    assert all(row['status'] == 'confirmed' for _, _, row in rows(env.db))


def test_unknown_family_has_no_renderer_or_worker_admission(produced):
    env = produced
    content = deepcopy(groups(env.db)[0]['content'])
    content['family'] = 'unsupported'
    with pytest.raises(ValueError, match='unsupported'):
        env.adapter.render(content, env.db, 101)
    state = env.db.snapshot()
    next(iter(state['private_notifications']['groups'].values()))['content']['family'] = 'unsupported'
    env.db._data = state  # Corrupt input must remain inert; never a new delivery family.
    assert env.worker._prepare_claim() is None
    assert env.worker.diagnostics['unsupported_or_malformed'] == 1
    assert env.calls == []
