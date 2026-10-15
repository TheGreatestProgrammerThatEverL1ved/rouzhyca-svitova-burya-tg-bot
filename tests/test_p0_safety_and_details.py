"""Routed P0 confirmations and complete, stale-safe detail navigation."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application import DecisionWarService, MoveService, ResolutionService, TriggerService
from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram import resolutions
from telegram_html_assertions import assert_telegram_html


def setup(tmp_path, language='en'):
    config = BotConfig(bot_token='offline', admins=[100], sysadmins=[100],
                       default_language=language, enable_i18n=True)
    db = Database(path=tmp_path / 'state.json', default_language=language, remote_mirror=None)
    for country in ('A', 'B'):
        db.create_country(country, {'resources': {'money': 100, 'factories': 1},
                                    'players': [], 'modifiers': {}})
    for actor, country in ((11, 'A'), (12, 'B')):
        db.register_player(actor)
        db.add_player_country(actor, country)
        db.set_player_language(actor, language)
    decision = db.upsert_control_decision('A', {'number': 1, 'name': 'Exact <Decision>',
                                              'resource_changes': {'money': 7}})
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        'config': config, 'db': db, 'i18n': I18nManager(config), 'resource_emojis': {}}),
        user_data={'admin_state': {'flow': 'control_decisions', 'country': 'A'}},
        bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    return config, db, context, decision


def query(actor=100):
    return SimpleNamespace(from_user=SimpleNamespace(id=actor),
        message=SimpleNamespace(chat_id=actor, message_id=5, delete=AsyncMock()),
        edit_message_text=AsyncMock(), answer=AsyncMock())


async def route(env, action, actor=100):
    config, db, ctx, _ = env
    q = query(actor)
    await handle_admin_actions(q, action.removeprefix('admin:'), ctx, config, db)
    return q


def buttons(q):
    result = [b for row in q.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for b in row]
    assert all(len(b.callback_data.encode()) <= 64 for b in result)
    return result


def callback(q, prefix):
    return next(b.callback_data for b in buttons(q) if b.callback_data.startswith(prefix))


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_delete_open_cancel_confirm_and_replacement_retry(tmp_path, language):
    env = setup(tmp_path, language)
    _, db, _, decision = env
    DecisionWarService(db).select_decision(country='A', number=1)
    before = db.snapshot()
    q = await route(env, 'control_decisions:delete:1')
    screen = assert_telegram_html(q.edit_message_text.await_args.args[0])
    assert 'A' in screen and '1' in screen and decision['name'] in screen
    assert ('permanently' in screen.lower()) if language == 'en' else 'Назавжди' in screen
    confirm = callback(q, 'admin:control_decisions:delete_confirm:')
    assert db.snapshot() == before
    await route(env, callback(q, 'admin:control_decisions:list'))
    assert db.snapshot() == before
    await route(env, confirm)
    assert db.snapshot() == before
    q = await route(env, 'control_decisions:delete:1')
    confirm = callback(q, 'admin:control_decisions:delete_confirm:')
    await route(env, confirm)
    assert db.list_control_decisions('A') == []
    assert 'A' not in db.snapshot()['control_decision_choices']
    replacement = db.upsert_control_decision('A', {'number': 1, 'name': 'Replacement'})
    await route(env, confirm)
    assert db.list_control_decisions('A') == [replacement]
    assert Database(path=db.path, remote_mirror=None).list_control_decisions('A') == [replacement]


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('change', ['revision', 'identity', 'renumber', 'delete', 'raw_edit'])
async def test_delete_rejects_every_stale_definition(tmp_path, change):
    env = setup(tmp_path)
    _, db, _, definition = env
    q = await route(env, 'control_decisions:delete:1')
    confirm = callback(q, 'admin:control_decisions:delete_confirm:')
    if change == 'revision':
        db.upsert_control_decision('A', {**definition, 'name': 'Edited'})
    elif change == 'delete':
        db.delete_control_decision('A', 1)
    else:
        field, value = {'identity': ('id', 'b' * 32), 'renumber': ('number', 2),
                        'raw_edit': ('description', 'Human JSON edit')}[change]
        db.commit(lambda state: state['control_decisions']['A'][0].update({field: value}))
    before = db.snapshot()
    q = await route(env, confirm)
    assert q.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == before


@pytest.mark.anyio('asyncio')
async def test_delete_permission_rechecked_inside_atomic_commit(tmp_path):
    env = setup(tmp_path)
    config, db, _, _ = env
    q = await route(env, 'control_decisions:delete:1')
    confirm = callback(q, 'admin:control_decisions:delete_confirm:')
    before = db.snapshot()
    denied = await route(env, confirm, actor=999)
    assert denied.edit_message_text.await_args
    assert db.snapshot() == before
    original = db.commit
    def revoke_then_commit(mutator, **kwargs):
        config.admins.clear()
        config.sysadmins.clear()
        return original(mutator, **kwargs)
    db.commit = revoke_then_commit
    q = await route(env, confirm)
    assert q.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == before


def trigger(env, *, opening=True, action=None, name='Opening'):
    config, db, _, decision = env
    source = ({'kind': 'opening_move', 'country': 'A', 'move': 1} if opening else
              {'kind': 'decision_used', 'country': 'A', 'decision_id': decision['id']})
    candidate = {'name': name, 'enabled': True, 'source': source, 'conditions': [],
                 'action': action or {'kind': 'effects', 'effects': [
                     {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 3}]}}
    if not opening:
        candidate['delay_moves'] = 3
    result = TriggerService(db, config=config).save(actor_user_id=100, candidate=candidate, expected_revision=0)
    assert result.status == 'created'
    return result.definition


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_move_open_cancel_summary_confirm_only_once(tmp_path, language):
    env = setup(tmp_path, language)
    _, db, ctx, _ = env
    trigger(env, opening=False)
    DecisionWarService(db).select_decision(country='A', number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    # A pending occurrence plus a player choice and a country approval.
    for index, kind in enumerate(('choice', 'country_approval')):
        ResolutionService(db).create(source_kind='trigger', source_id=f'trigger-{index}',
            source_country='A', source_use_id=f'use-{index}', source_move=1, available_move=2,
            source_definition={}, title='Pending', description='', stages=[{
                'id': 'stage', 'kind': kind, 'scope': {'kind': 'country', 'country': 'A'},
                'options': [{'id': 'yes', 'label': 'Yes', 'result': 'success', 'effects': []}]}])
    definition = db.upsert_control_decision('A', {'number': 2, 'name': 'Now', 'resource_changes': {'money': 7}})
    DecisionWarService(db).select_decision(country='A', number=definition['number'])
    before = db.snapshot()
    q = await route(env, 'next_move:2')
    visible = assert_telegram_html(q.edit_message_text.await_args.args[0])
    assert ('Move 2 → Move 3' if language == 'en' else 'Хід 2 → Хід 3') in visible
    for label in ('Countries with a current Decision: 1', 'Countries without one: 1',
                  'Pending player choices: 1', 'Pending approvals: 1', 'Pending Trigger occurrences: 1') if language == 'en' else (
                  'Країни з поточним рішенням: 1', 'Країни без нього: 1', 'Очікувані вибори гравців: 1',
                  'Очікувані погодження: 1', 'Очікувані спрацювання тригерів: 1'):
        assert label in visible
    confirm = callback(q, 'admin:next_move:confirm:')
    assert db.snapshot() == before
    ctx.bot.send_message.assert_not_awaited()
    await route(env, callback(q, 'admin:panel'))
    await route(env, confirm)
    assert db.snapshot() == before
    q = await route(env, 'next_move:2')
    confirm = callback(q, 'admin:next_move:confirm:')
    await route(env, confirm)
    assert db.snapshot()['global_variables']['move_number'] == 3
    assert db.snapshot()['countries']['A']['resources']['money'] == before['countries']['A']['resources']['money'] + 57
    assert ctx.bot.send_message.await_count > 0
    after, count = db.snapshot(), ctx.bot.send_message.await_count
    await route(env, confirm)
    assert db.snapshot() == after and ctx.bot.send_message.await_count == count


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('action', ['next_move:1', 'triggers:initialize'])
async def test_confirm_rechecks_authority_and_move_eligibility(tmp_path, action):
    env = setup(tmp_path)
    config, db, ctx, _ = env
    q = await route(env, action)
    prefix = 'admin:next_move:confirm:' if action.startswith('next_move') else 'admin:triggers:initialize_confirm:'
    confirm = callback(q, prefix)
    before = db.snapshot()
    await route(env, confirm, actor=999)
    assert db.snapshot() == before
    MoveService(db).progress(caps={}, expected_move=1)
    before = db.snapshot()
    q = await route(env, confirm)
    assert q.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == before
    ctx.bot.send_message.assert_not_awaited()


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_initialize_open_cancel_once_reload_and_repeated_callback(tmp_path, language):
    env = setup(tmp_path, language)
    _, db, _, _ = env
    trigger(env)
    before = db.snapshot()
    q = await route(env, 'triggers:initialize')
    visible = assert_telegram_html(q.edit_message_text.await_args.args[0])
    assert ('designed to happen once' if language == 'en' else 'одноразового виконання') in visible
    confirm = callback(q, 'admin:triggers:initialize_confirm:')
    assert db.snapshot() == before
    await route(env, callback(q, 'admin:triggers:home'))
    await route(env, confirm)
    assert db.snapshot() == before
    q = await route(env, 'triggers:initialize')
    await route(env, callback(q, 'admin:triggers:initialize_confirm:'))
    after = db.snapshot()
    assert after['countries']['A']['resources']['money'] == 103
    assert len(after['trigger_occurrences']) == 1
    assert len([fact for fact in after['event_facts'].values() if fact['kind'] == 'move_opened']) == 1
    await route(env, callback(q, 'admin:triggers:initialize_confirm:'))
    assert db.snapshot() == after
    assert Database(path=db.path, remote_mirror=None).snapshot() == after
    q = await route(env, 'triggers:initialize')
    await route(env, callback(q, 'admin:triggers:initialize_confirm:'))
    assert db.snapshot() == after


async def select_trigger(env, collection):
    q = await route(env, f'triggers:{collection}')
    return await route(env, callback(q, f'admin:triggers:{collection}:select:'))


async def read_all_admin(env, q):
    texts = []
    while True:
        visible = assert_telegram_html(q.edit_message_text.await_args.args[0])
        texts.append(visible.split('\n\n', 1)[1])
        nav = [b for b in buttons(q) if ':read:' in b.callback_data]
        nxt = next((b for b in nav if b.text in ('Next ➡️', 'Далі ➡️')), None)
        if not nxt:
            break
        q = await route(env, nxt.callback_data)
    return ''.join(texts), q


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('collection', ['definitions', 'occurrences'])
async def test_long_trigger_and_occurrence_complete_pages_back_stale_and_denied(tmp_path, language, collection):
    env = setup(tmp_path, language)
    _, db, ctx, _ = env
    detail = 'Rule & <evidence> 🇦🇹 ' * 500 + 'END OF FULL SOURCE'
    action = {'kind': 'resolution', 'title': {'en': 'Choice', 'uk': 'Вибір'},
              'description': {'en': detail, 'uk': detail}, 'stages': [{
                  'id': 'choice', 'kind': 'choice', 'scope': {'kind': 'country', 'country': 'A'},
                  'options': [{'id': 'yes', 'label': {'en': 'Complete option', 'uk': 'Повний варіант'},
                              'result': 'success', 'effects': [
                                  {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 17}]}]}]}
    definition = trigger(env, opening=False, action=action)
    DecisionWarService(db).select_decision(country='A', number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    q = await select_trigger(env, collection)
    old_nav = callback(q, 'admin:triggers:read:')
    complete, last = await read_all_admin(env, q)
    assert 'END OF FULL SOURCE' in complete and complete.count('Rule & <evidence> 🇦🇹') == 500
    assert ('Complete option' if language == 'en' else 'Повний варіант') in complete
    assert '17' in complete
    previous = callback(last, 'admin:triggers:read:')
    q = await route(env, previous)
    assert ':read:' in callback(q, 'admin:triggers:read:')
    back = callback(q, f'admin:triggers:{collection}')
    denied = await route(env, old_nav, actor=999)
    assert denied.edit_message_text.await_args and 'Rule' not in denied.edit_message_text.await_args.args[0]
    key = definition['id'] if collection == 'definitions' else next(iter(db.snapshot()['trigger_occurrences']))
    db.commit(lambda state: state['trigger_' + collection].pop(key))
    q = await route(env, old_nav)
    assert q.answer.await_args.kwargs['show_alert']
    await route(env, back)
    q = await route(env, old_nav)
    assert q.answer.await_args.kwargs['show_alert']
    ctx.bot.send_message.assert_not_awaited()


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_long_resolution_complete_pages_back_and_revision_authority(tmp_path, language):
    env = setup(tmp_path, language)
    config, db, ctx, _ = env
    full = 'Private rule & <meaning> 🇺🇦 ' * 500 + 'FINAL RESOLUTION EVIDENCE'
    result = ResolutionService(db).create(source_kind='control_decision', source_id='source',
        source_country='A', source_use_id='use', source_move=1, available_move=1,
        source_definition={'number': 1}, title='Long choice', description=full,
        stages=[{'id': 'choice', 'kind': 'choice', 'scope': {'kind': 'country', 'country': 'A'},
                 'options': [{'id': 'yes', 'label': 'Apply actual', 'result': 'success', 'effects': []}]}])
    assert result.status == 'created'
    record = result.resolution
    async def run(parts, actor=11):
        q = query(actor)
        await resolutions.handle_actions(q, parts, ctx, config, db)
        return q
    q = await run(['v', record['id']])
    old = callback(q, 'r:d:')
    pages = []
    while True:
        visible = assert_telegram_html(q.edit_message_text.await_args.args[0])
        pages.append(visible.split('\n\n', 1)[1])
        nxt = next((b for b in buttons(q) if b.callback_data.startswith('r:d:') and b.text in ('Next ➡️', 'Далі ➡️')), None)
        if not nxt:
            break
        q = await run(nxt.callback_data.split(':')[1:])
    full_text = ''.join(pages)
    assert full_text.count('Private rule & <meaning> 🇺🇦') == 500
    assert 'FINAL RESOLUTION EVIDENCE' in full_text and 'Apply actual' in full_text
    assert callback(q, 'r:i') == 'r:i'
    denied = await run(old.split(':')[1:], actor=999)
    assert denied.answer.await_args.kwargs['show_alert'] and not denied.edit_message_text.await_count
    db.remove_player_country(11, 'A')
    denied = await run(old.split(':')[1:])
    assert denied.answer.await_args.kwargs['show_alert']
    db.add_player_country(11, 'A')
    ResolutionService(db, config=config).respond(resolution_id=record['id'], expected_revision=1,
        stage_id='choice', expected_stage_revision=1, option_id='yes', actor_user_id=11)
    stale = await run(old.split(':')[1:])
    assert stale.answer.await_args.kwargs['show_alert'] and not stale.edit_message_text.await_count
    ctx.bot.send_message.assert_not_awaited()


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('terminal', ['accept', 'decline'])
async def test_deferred_mixed_languages_held_path_actual_clamp_and_effectless_outcome(tmp_path, terminal):
    env = setup(tmp_path)
    config, db, ctx, definition = env
    db.set_player_language(12, 'uk')
    db.commit(lambda state: state['countries']['A']['resources'].update(happiness=99))
    db.commit(lambda state: state['countries']['A'].update(resource_caps={'happiness': {'max': 100}}))
    definition = db.upsert_control_decision('A', {**definition, 'description': 'Describe the choice',
        'player_branch': {'options': [
            {'id': 'chosen', 'label': {'en': 'Chosen path', 'uk': 'Обраний шлях'}, 'effects': [
                {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 11}]},
            {'id': 'other', 'label': {'en': 'Other path', 'uk': 'Інший шлях'}, 'effects': [
                {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 999}]}]},
        'approval_stages': [{'id': 'approve', 'kind': 'admin_approval', 'accept_effects': [
            {'type': 'add_resource', 'target': 'acting', 'resource': 'happiness', 'value': 20}],
            'decline_effects': []}]})
    DecisionWarService(db).select_decision(country='A', number=1)
    await route(env, 'next_move:1')
    token = ctx.user_data['admin_state']['move_confirmation']['token']
    await route(env, f'next_move:confirm:1:{token}')
    assert db.snapshot()['countries']['A']['resources']['money'] == 157
    for actor in (11, 12):
        text = '\n'.join(c.kwargs['text'] for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id'] == actor)
        assert 'Describe the choice' in text
        assert ('Chosen path' if actor == 11 else 'Обраний шлях') in text
        for forbidden in ('+7', '+11', '+20', '+999', 'add_resource', '<code>'):
            assert forbidden not in text
    record = next(iter(db.snapshot()['resolutions'].values()))
    ctx.bot.send_message.reset_mock()
    q = query(11)
    await resolutions.handle_actions(q, ['p', record['id'], 'chosen', '1', '1', 'choice'], ctx, config, db)
    assert db.snapshot()['countries']['A']['resources']['money'] == 157
    assert db.snapshot()['resolutions'][record['id']]['status'] == 'pending'
    assert not any(c.kwargs['chat_id'] in (11, 12) for c in ctx.bot.send_message.await_args_list)
    record = db.snapshot()['resolutions'][record['id']]
    ctx.bot.send_message.reset_mock()
    parts = ['p', record['id'], terminal, str(record['revision']), str(record['stage_revision']), 'approve']
    await resolutions.handle_actions(query(100), parts, ctx, config, db)
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {11, 12}
    final = db.snapshot()
    for call in ctx.bot.send_message.await_args_list:
        text = call.kwargs['text']
        assert_telegram_html(text)
        en = call.kwargs['chat_id'] == 11
        assert ('Chosen path' if en else 'Обраний шлях') in text
        assert ('Other path' if en else 'Інший шлях') not in text
        assert '+999' not in text and '+20' not in text and '+7' not in text
        if terminal == 'accept':
            assert ('Accept' if en else 'Прийняти') in text
            assert ('Money +11' if en else 'Фінанси +11') in text
            assert ('Happiness +1' if en else 'Щастя +1') in text
        else:
            assert ('Decline' if en else 'Відхилити') in text
            assert ('No numeric effects.' if en else 'Числових ефектів немає.') in text
            assert '+11' not in text
    assert final['countries']['A']['resources']['money'] == (168 if terminal == 'accept' else 157)
    count = ctx.bot.send_message.await_count
    await resolutions.handle_actions(query(100), parts, ctx, config, db)
    assert ctx.bot.send_message.await_count == count and db.snapshot() == final


@pytest.mark.anyio('asyncio')
async def test_ordinary_decision_keeps_public_semantic_effects(tmp_path):
    env = setup(tmp_path)
    _, db, ctx, _ = env
    DecisionWarService(db).select_decision(country='A', number=1)
    q = await route(env, 'next_move:1')
    await route(env, callback(q, 'admin:next_move:confirm:'))
    for actor in (11, 12):
        text = '\n'.join(c.kwargs['text'] for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id'] == actor)
        assert 'Exact &lt;Decision&gt;' in text and 'Money +7' in text
        assert 'add_resource' not in text and '<code>' not in text


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('action,prefix', [
    ('next_move:1', 'admin:next_move:confirm:'),
    ('triggers:initialize', 'admin:triggers:initialize_confirm:'),
    ('control_decisions:delete:1', 'admin:control_decisions:delete_confirm:')])
async def test_confirmation_cannot_cross_database_switch(tmp_path, action, prefix):
    env = setup(tmp_path)
    config, _, ctx, _ = env
    q = await route(env, action)
    confirm = callback(q, prefix)
    other = Database(path=tmp_path / 'other.json', remote_mirror=None)
    before = other.snapshot()
    await handle_admin_actions(query(), confirm.removeprefix('admin:'), ctx, config, other)
    assert other.snapshot() == before


@pytest.mark.anyio('asyncio')
async def test_move_confirm_rechecks_authority_at_commit(tmp_path):
    env = setup(tmp_path)
    config, db, ctx, _ = env
    q = await route(env, 'next_move:1')
    confirm = callback(q, 'admin:next_move:confirm:')
    before = db.snapshot()
    original = db.commit
    def revoke(mutator, **kwargs):
        config.admins.clear()
        config.sysadmins.clear()
        return original(mutator, **kwargs)
    db.commit = revoke
    q = await route(env, confirm)
    assert q.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == before
    ctx.bot.send_message.assert_not_awaited()


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('delay', [1, 3])
async def test_decision_trigger_resolution_uses_same_deferred_public_contract(tmp_path, delay):
    env = setup(tmp_path)
    config, db, ctx, definition = env
    db.set_player_language(12, 'uk')
    action = {'kind': 'resolution', 'title': 'Internal follow-up title', 'description': 'Responder detail',
        'stages': [{'id': 'choice', 'kind': 'choice', 'scope': {'kind': 'country', 'country': 'A'},
            'options': [
                {'id': 'yes', 'label': {'en': 'Choose outcome', 'uk': 'Обрати наслідок'},
                 'result': 'success', 'effects': [
                     {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 13}]},
                {'id': 'no', 'label': {'en': 'Other outcome', 'uk': 'Інший наслідок'},
                 'result': 'failure', 'effects': [
                     {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 919}]}]}]}
    followup = trigger(env, opening=False, action=action)
    TriggerService(db, config=config).save(actor_user_id=100,
        candidate={**followup, 'delay_moves': delay}, expected_revision=followup['revision'])
    DecisionWarService(db).select_decision(country='A', number=1)
    q = await route(env, 'next_move:1')
    await route(env, callback(q, 'admin:next_move:confirm:'))
    for actor in (11, 12):
        text = '\n'.join(c.kwargs['text'] for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id'] == actor)
        assert 'Exact &lt;Decision&gt;' in text
        assert ('Choose outcome' if actor == 11 else 'Обрати наслідок') in text
        assert '+7' not in text and '+13' not in text and '+919' not in text
    for move in range(2, delay + 1):
        MoveService(db).progress(caps={}, expected_move=move)
    record = next(iter(db.snapshot()['resolutions'].values()))
    ctx.bot.send_message.reset_mock()
    parts = ['p', record['id'], 'yes', str(record['revision']), str(record['stage_revision']), 'choice']
    await resolutions.handle_actions(query(11), parts, ctx, config, db)
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {11, 12}
    for call in ctx.bot.send_message.await_args_list:
        text = call.kwargs['text']
        assert 'Exact &lt;Decision&gt;' in text and 'Internal follow-up title' not in text
        assert '+13' in text and '+919' not in text and 'Other outcome' not in text and 'Інший наслідок' not in text
    count, before = ctx.bot.send_message.await_count, db.snapshot()
    await resolutions.handle_actions(query(11), parts, ctx, config, db)
    assert ctx.bot.send_message.await_count == count and db.snapshot() == before
