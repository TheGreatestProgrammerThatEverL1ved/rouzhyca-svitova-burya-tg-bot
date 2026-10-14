"""Generic actionable notices and move delivery through isolated local state."""
import asyncio
from copy import deepcopy
from html import escape
import re
from unittest.mock import AsyncMock

import pytest
from telegram.error import BadRequest, NetworkError, RetryAfter

from bot.application import DecisionWarService, MoveService, ResolutionService, TriggerService
from bot.presentation import paginate_html
from bot.telegram import admin_moves, resolutions, common
from bot.telegram.resolution_notifications import notify_resolution, notification_html
from bot.telegram.common import get_translator
from capability_test_support import (
    advance, consume, effect, make_world, own, respond,
    telegram_context, callback_query,
)
from telegram_html_assertions import assert_telegram_html, assert_telegram_message


@pytest.fixture
def game(tmp_path):
    db, config = make_world(tmp_path / 'delivery.json')
    own(db)
    return db, config


def choice():
    return {'options': [
        {'id': 'yes', 'label': {'en': 'Continue', 'uk': 'Продовжити'},
         'effects': [effect('money', 7)]},
        {'id': 'no', 'label': {'en': 'Skip', 'uk': 'Пропустити'}, 'effects': []},
    ]}


def approval(kind):
    return {'id': 'approve', 'kind': kind,
            **({'country': 'Beta'} if kind == 'country_approval' else {}),
            'accept_effects': [effect('money', 7)], 'decline_effects': []}


def calls(ctx, actor):
    return [c.kwargs for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id'] == actor]


def notice(ctx, actor):
    return [c for c in calls(ctx, actor) if c.get('reply_markup')]


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('kind,actor', [('choice', 11), ('country_approval', 22), ('admin_approval', 200)])
def test_direct_action_identity_and_current_scope(game, language, kind, actor):
    db, config = game
    definition = ({'player_branch': choice()} if kind == 'choice' else
                  {'approval_stages': [approval(kind)]})
    _, pending = consume(db, name='Accepted <Decision> & 😀', **definition)
    original = deepcopy(pending)
    db.upsert_control_decision('Alpha', {'number': 1, 'name': 'Edited afterwards'})
    db.register_player(actor)
    db.set_player_language(actor, language)
    ctx = telegram_context(db, config)
    service = ResolutionService(db, config=config)
    asyncio.run(notify_resolution(ctx, config, db, pending['id']))
    view = service.view(pending['id'], language=language)
    assert view['stage']['kind'] == kind
    assert set(view['eligible_actor_ids']) == {actor}
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {actor}
    msg = notice(ctx, actor)[0]
    text = assert_telegram_html(msg['text'])
    assert ('🔔 Your action is required' if language == 'en' else '🔔 Потрібна ваша дія') in text
    assert ('Control Decision #' if language == 'en' else 'Контрольне рішення #') + '1' in text
    assert original['source']['definition']['name'] in text
    assert '&lt;Decision&gt; &amp;' in msg['text']
    assert 'Edited afterwards' not in text
    assert ('Available in move 2.' if language == 'en' else 'Доступно в ході 2.') in text
    assert '→' in text
    if kind == 'admin_approval':
        assert ('SysAdmin' if language == 'en' else 'Сисадмін') in text
    else:
        assert db.snapshot()['countries'][view['stage']['scope']['country']]['flag'] in text
    button = msg['reply_markup'].inline_keyboard[0][0]
    assert button.callback_data == 'r:v:' + pending['id']
    assert len(button.callback_data.encode()) <= 64
    assert button.text == ('Open and respond' if language == 'en' else 'Відкрити та відповісти')
    assert service.get(pending['id']) == original


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('decision_used', [False, True])
def test_trigger_source_identity_and_escaping(game, language, decision_used):
    db, config = game
    name = 'Original <request> & 😀'
    definition = db.upsert_control_decision('Alpha', {
        'number': 1, 'name': 'Accepted <source> & 😀', 'effects': [effect('money', 1)]})
    source = ({'kind': 'decision_used', 'country': 'Alpha', 'decision_id': definition['id']}
              if decision_used else {'kind': 'opening_move', 'country': 'Alpha', 'move': 2})
    action = {'kind': 'resolution', 'title': name, 'description': 'Private effect preview',
              'stages': [{'id': 'choice', 'kind': 'choice',
                          'scope': {'kind': 'country', 'country': 'Alpha'},
                          'options': [{'id': 'yes', 'label': 'Apply', 'result': 'success',
                                       'effects': [effect('money', 919)]}]}]}
    saved = TriggerService(db, config=config).save(actor_user_id=100, candidate={
        'name': 'Synthetic trigger', 'enabled': True, 'source': source,
        **({'delay_moves': 3} if decision_used else {}), 'conditions': [], 'action': action})
    assert saved.status == 'created'
    if decision_used:
        assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    advance(db, 4 if decision_used else 2)
    pending = next(r for r in db.snapshot()['resolutions'].values() if r['source']['id'] == saved.definition['id'])
    accepted = deepcopy(pending)
    db.upsert_control_decision('Alpha', {**definition, 'name': 'Edited source'})
    candidate = {**saved.definition, 'action': {**action, 'title': 'Edited trigger'}}
    assert TriggerService(db, config=config).save(
        actor_user_id=100, candidate=candidate, expected_revision=1).status == 'updated'
    db.set_player_language(11, language)
    ctx = telegram_context(db, config)
    asyncio.run(notify_resolution(ctx, config, db, pending['id']))
    msg = notice(ctx, 11)[0]
    visible = assert_telegram_html(msg['text'])
    if decision_used:
        assert '#1 — ' + definition['name'] in visible
        assert name not in visible
        assert '&lt;source&gt; &amp;' in msg['text']
    else:
        assert name in visible
        assert ('Trigger request' if language == 'en' else 'Запит Тригера') in visible
        assert 'Control Decision' not in visible and 'Контрольне рішення' not in visible
        assert '&lt;request&gt; &amp;' in msg['text']
    assert '+919' not in visible
    assert 'Edited source' not in visible and 'Edited trigger' not in visible
    assert ResolutionService(db).get(pending['id']) == accepted


def test_next_stage_notices_share_formatter_and_live_authority(game):
    db, config = game
    _, pending = consume(db, player_branch=choice(), approval_stages=[approval('admin_approval')])
    ctx = telegram_context(db, config)
    stage = pending['stages'][0]
    asyncio.run(resolutions.handle_actions(callback_query(11),
        ['p', pending['id'], 'yes', str(pending['revision']), str(pending['stage_revision']), stage['id']],
        ctx, config, db))
    view = ResolutionService(db, config=config).view(pending['id'])
    assert view['stage']['kind'] == 'admin_approval'
    expected = notification_html(view, db.snapshot(), get_translator(ctx, 200))
    assert notice(ctx, 200)[0]['text'] == expected
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {200}
    second = db.upsert_control_decision('Alpha', {
        'number': 2, 'name': 'Another choice', 'player_branch': choice()})
    assert DecisionWarService(db).select_decision(country='Alpha', number=2).status == 'saved'
    advance(db, 3)
    pending = next(r for r in db.snapshot()['resolutions'].values()
                   if r['source']['definition']['id'] == second['id'])
    db.remove_player_country(11, 'Alpha')
    db.register_player(99)
    db.add_player_country(99, 'Alpha')
    db.register_player(101)
    db.add_player_country(101, 'Alpha')
    original = deepcopy(pending)
    ctx.bot.send_message.reset_mock()
    async def revoke_later_responder(**kwargs):
        assert_telegram_message(**kwargs)
        if kwargs['chat_id'] == 99:
            db.remove_player_country(101, 'Alpha')
    ctx.bot.send_message.side_effect = revoke_later_responder
    asyncio.run(notify_resolution(ctx, config, db, pending['id']))
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {99}
    assert ResolutionService(db).get(pending['id']) == original


@pytest.mark.parametrize('long', [False, True])
@pytest.mark.parametrize('language', ['en', 'uk'])
def test_full_move_preserves_country_sections_and_order(game, long, language):
    db, config = game
    descriptions = {}
    for actor in (11, 22):
        db.set_player_language(actor, language)
    db.start_war('Beta', 'Alpha')
    db.commit(lambda state: state['global_variables'].update(tension=11))
    db.commit(lambda state: state.update(countries=dict(reversed(list(state['countries'].items())))))
    assert list(db.snapshot()['countries']) == ['Beta', 'Alpha']
    # Insert in reverse order so the sorted announcement contract is observable.
    for country in ('Beta', 'Alpha'):
        description = f'{country}: 😀 <source> & distinct description.'
        if long:
            description += '\n' + ('😀 <source> & long prose. ' * 180) + ' END-' + country
        descriptions[country] = description
        db.upsert_control_decision(country, {'number': 1, 'name': country + ' choice',
            'description': description, 'player_branch': choice()})
        assert DecisionWarService(db).select_decision(country=country, number=1).status == 'saved'
    ctx = telegram_context(db, config)
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    for actor in (11, 22):
        messages = [c['text'] for c in calls(ctx, actor) if 'Part ' in c['text'] or 'Частина ' in c['text']]
        assert len(messages) > 1 if long else len(messages) == 1
        content = []
        for index, text in enumerate(messages, 1):
            visible = assert_telegram_html(text)
            assert f'{index}/{len(messages)}' in visible.split('\n')[0]
            content.append(visible.split('\n\n', 1)[1])
        whole = ''.join(content)
        assert all(whole.count(description) == 1 for description in descriptions.values())
        positions = [whole.index(descriptions[c]) for c in sorted(descriptions)]
        assert positions == sorted(positions)
        assert notice(ctx, actor) and calls(ctx, actor)[-1] == notice(ctx, actor)[0]
    assert len(db.snapshot()['control_decision_history']['uses']) == 2


def test_paginator_content_order_and_markups_survive_numbered_envelope(game):
    db, config = game
    ctx = telegram_context(db, config)
    body = '\n'.join('<b>Section ' + str(i) + '</b> <i>' + escape('😀 <>& ' * 700) + '</i>'
                     for i in range(3))
    asyncio.run(common.send_html_pages(ctx, 11, body,
        page_heading=lambda current, total: f'Move 3 Control Decisions · Part {current}/{total}'))
    messages = calls(ctx, 11)
    # Cross 9→10 in the numbered envelope without the original 18 huge sections.
    assert len(messages) >= 10
    content = ''.join(assert_telegram_html(c['text']).split('\n\n', 1)[1] for c in messages)
    expected = ''.join(assert_telegram_html(p) for p in paginate_html(body))
    assert content == expected
    assert all(f'Part {index}/{len(messages)}' in msg['text'] for index, msg in enumerate(messages, 1))


@pytest.mark.parametrize('failure', [RetryAfter(0), NetworkError('temporary')])
def test_transient_retry_delivers_same_page_and_does_not_repeat_move(game, monkeypatch, failure):
    db, config = game
    db.upsert_control_decision('Alpha', {'number': 1, 'name': 'Choose',
        'effects': [effect('money', 1)], 'player_branch': choice()})
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    ctx = telegram_context(db, config)
    sleep = AsyncMock()
    monkeypatch.setattr(common.asyncio, 'sleep', sleep)
    deliveries = []
    raised = False
    async def send(**kwargs):
        nonlocal raised
        assert_telegram_message(**kwargs)
        if 'Part ' in kwargs['text'] and not raised:
            raised = True
            raise failure
        deliveries.append(kwargs)
    ctx.bot.send_message.side_effect = send
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert sleep.await_count == 1
    state = db.snapshot()
    assert state['global_variables']['move_number'] == 2
    assert state['countries']['Alpha']['resources']['money'] == 401
    assert len([u for u in state['control_decision_history']['uses'] if u['country'] == 'Alpha']) == 1
    assert len([f for f in state['event_facts'].values() if f['source']['kind'] == 'decision_used']) == 1
    attempts = ctx.bot.send_message.await_args_list
    assert attempts[0].kwargs == attempts[1].kwargs
    assert {d['chat_id'] for d in deliveries if 'Part ' in d['text']} == {11, 22}
    assert notice(ctx, 11)


def test_middle_page_failure_is_incomplete_other_players_and_actions_continue(game, monkeypatch, caplog):
    db, config = game
    db.upsert_control_decision('Alpha', {'number': 1, 'name': 'Choose',
        'description': '😀 long <source> & ' * 500, 'player_branch': choice()})
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    ctx = telegram_context(db, config)
    deliveries = []
    async def send(**kwargs):
        assert_telegram_message(**kwargs)
        if kwargs['chat_id'] == 11 and re.search(r'Part 2/\d+', kwargs['text']):
            raise BadRequest('permanent page failure')
        deliveries.append(kwargs)
    ctx.bot.send_message.side_effect = send
    db.start_war('Alpha', 'Beta')
    async def trades(context, database, state):
        for actor in (11, 22):
            await context.bot.send_message(chat_id=actor, text='STANDARD TRADES')
    monkeypatch.setattr(admin_moves.trade_workflow, 'broadcast_standard_trades', trades)
    broadcast = admin_moves._broadcast_to_all_players
    delivered_counts = {}
    async def count_broadcast(*args, label):
        result = await broadcast(*args, label=label)
        delivered_counts[label] = result
        return result
    monkeypatch.setattr(admin_moves, '_broadcast_to_all_players', count_broadcast)
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert 'Incomplete HTML delivery to 11: page 2/' in caplog.text
    assert 'Failed to broadcast move decisions to player 11' in caplog.text
    assert any(c['chat_id'] == 11 and re.search(r'Part 3/\d+', c['text']) for c in deliveries)
    assert {c['chat_id'] for c in deliveries if 'Part 2/' in c['text']} == {22}
    mine = [c for c in deliveries if c['chat_id'] == 11]
    assert mine[-1]['reply_markup'].inline_keyboard[0][0].callback_data.startswith('r:v:')
    assert mine[-2]['text'] == 'STANDARD TRADES'
    assert any('⚔' in c['text'] for c in mine[:-2])
    assert delivered_counts == {'move decisions': 1, 'war status': 2}
    assert db.snapshot()['global_variables']['move_number'] == 2


def test_retry_exhaustion_and_long_retry_after_are_bounded(game, monkeypatch, caplog):
    db, config = game
    ctx = telegram_context(db, config)
    sleep = AsyncMock()
    monkeypatch.setattr(common.asyncio, 'sleep', sleep)
    ctx.bot.send_message.side_effect = NetworkError('offline')
    with pytest.raises(RuntimeError, match=r'failed pages \[1\] of 1'):
        asyncio.run(common.send_html_pages(ctx, 11, 'body', retry_transient=True))
    assert ctx.bot.send_message.await_count == 3 and sleep.await_count == 2
    assert 'failed after 3 attempt(s)' in caplog.text
    ctx.bot.send_message.reset_mock()
    sleep.reset_mock()
    ctx.bot.send_message.side_effect = RetryAfter(600)
    with pytest.raises(RuntimeError, match=r'failed pages \[1\] of 1'):
        asyncio.run(common.send_html_pages(ctx, 11, 'body', retry_transient=True))
    assert ctx.bot.send_message.await_count == 1 and sleep.await_count == 0
    assert 'failed after 1 attempt(s)' in caplog.text


def test_trade_broadcast_failure_still_notifies_pending_action(game, monkeypatch):
    db, config = game
    db.upsert_control_decision('Alpha', {'number': 1, 'name': 'Choose', 'player_branch': choice()})
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    ctx = telegram_context(db, config)
    monkeypatch.setattr(admin_moves.trade_workflow, 'broadcast_standard_trades',
                        AsyncMock(side_effect=OSError('trade announcement persistence failed')))
    with pytest.raises(OSError, match='trade announcement persistence failed'):
        asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert notice(ctx, 11)
    assert calls(ctx, 11)[-1] == notice(ctx, 11)[0]
    assert db.snapshot()['global_variables']['move_number'] == 2


def test_notices_unavailable_resolved_and_country_without_controllers(game):
    db, config = game
    _, pending = consume(db, player_branch=choice())
    # The same immutable request can be inspected before its availability boundary.
    db.commit(lambda state: state['global_variables'].update(move_number=1))
    ctx = telegram_context(db, config)
    asyncio.run(notify_resolution(ctx, config, db, pending['id']))
    ctx.bot.send_message.assert_not_awaited()
    db.commit(lambda state: state['global_variables'].update(move_number=2))
    db.remove_player_country(11, 'Alpha')
    asyncio.run(notify_resolution(ctx, config, db, pending['id']))
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {200}
    assert 'no controllers' in notice(ctx, 200)[0]['text']
    assert respond(db, pending, 'yes', actor=200).status == 'resolved'
    ctx.bot.send_message.reset_mock()
    asyncio.run(notify_resolution(ctx, config, db, pending['id']))
    ctx.bot.send_message.assert_not_awaited()
    asyncio.run(notify_resolution(ctx, config, db, 'missing-request'))
    ctx.bot.send_message.assert_not_awaited()
