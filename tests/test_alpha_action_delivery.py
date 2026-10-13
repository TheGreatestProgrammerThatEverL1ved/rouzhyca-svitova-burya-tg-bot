"""Hermetic regressions for actionable notices and move-wide page delivery."""
import asyncio
from copy import deepcopy
from html import escape
import re
from unittest.mock import AsyncMock

import pytest
from telegram.error import BadRequest, NetworkError, RetryAfter

from bot.application import DecisionWarService, MoveService, ResolutionService
from bot.database import Database
from bot.presentation import paginate_html
from bot.telegram import admin_moves, resolutions, common
from bot.telegram.resolution_notifications import notify_resolution, notification_html
from bot.telegram.common import get_translator
from telegram_html_assertions import assert_telegram_html
from test_alpha_campaign_display import context, query
from test_production_1910 import production_campaign_bytes, config, db, funded, COUNTRY, NAMES, decision, request, use
from test_deferred_decision_association import save_trigger, action


def calls(ctx, actor):
    return [c.kwargs for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id'] == actor]


def notice(ctx, actor):
    return [c for c in calls(ctx, actor) if c.get('reply_markup')]


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('slug,number,actor,kind', [
    ('austria-hungary', 1, 2, 'choice'),
    ('austria-hungary', 10, 1, 'country_approval'),
    ('germany', 4, 91, 'admin_approval'),
])
def test_direct_action_identity_and_current_scope(db, config, language, slug, number, actor, kind):
    funded(db)
    use(db, slug, number)
    r = request(db, slug, number)
    service = ResolutionService(db, config=config)
    # Current definitions and source titles on unrelated requests cannot replace history.
    original = deepcopy(r)
    db.upsert_control_decision(COUNTRY[slug], {'number': number, 'name': 'Edited afterwards'})
    db.register_player(actor)
    db.set_player_language(actor, language)
    ctx = context(db, config)
    asyncio.run(notify_resolution(ctx, config, db, r['id']))
    view = service.view(r['id'], language=language)
    assert view['stage']['kind'] == kind
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == set(view['eligible_actor_ids'])
    msg = notice(ctx, actor)[0]
    text = assert_telegram_html(msg['text'])
    assert ('🔔 Your action is required' if language == 'en' else '🔔 Потрібна ваша дія') in text
    assert ('Control Decision #' if language == 'en' else 'Контрольне рішення #') + str(number) in text
    assert original['source']['definition']['name'] in text
    assert 'Edited afterwards' not in text
    assert ('Available in move 2.' if language == 'en' else 'Доступно в ході 2.') in text
    assert '→' in text
    if kind == 'admin_approval':
        assert ('SysAdmin' if language == 'en' else 'Сисадмін') in text
    else:
        assert db.snapshot()['countries'][view['stage']['scope']['country']]['flag'] in text
    button = msg['reply_markup'].inline_keyboard[0][0]
    assert button.callback_data == 'r:v:' + r['id']
    assert len(button.callback_data.encode()) <= 64
    assert button.text == ('Open and respond' if language == 'en' else 'Відкрити та відповісти')
    assert service.get(r['id']) == original


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('decision_used', [False, True])
def test_trigger_source_identity_and_escaping(db, config, language, decision_used):
    funded(db)
    name = 'Original <request> & 😀'
    country = COUNTRY['austria-hungary']
    source = ({'kind': 'decision_used', 'country': country, 'decision_id': decision('austria-hungary', 1)['id']}
              if decision_used else {'kind': 'opening_move', 'country': country, 'move': 2})
    candidate_action = action(country)
    candidate_action['title'] = name
    trigger = save_trigger(db, config, source=source, resolution=candidate_action, actor=90)
    if decision_used:
        use(db, 'austria-hungary', 1)
        while db.snapshot()['global_variables']['move_number'] < 4:
            MoveService(db).progress(caps={}, expected_move=db.snapshot()['global_variables']['move_number'])
    else:
        MoveService(db).progress(caps={}, expected_move=1)
    r = next(r for r in db.snapshot()['resolutions'].values() if r['source']['id'] == trigger['id'])
    db.set_player_language(2, language)
    ctx = context(db, config)
    asyncio.run(notify_resolution(ctx, config, db, r['id']))
    msg = notice(ctx, 2)[0]
    visible = assert_telegram_html(msg['text'])
    if decision_used:
        assert '#1 — Галицьке питання' in visible
        assert name not in visible
    else:
        assert name in visible
        assert ('Trigger request' if language == 'en' else 'Запит Тригера') in visible
        assert 'Control Decision' not in visible and 'Контрольне рішення' not in visible
        assert '&lt;request&gt; &amp;' in msg['text']
    assert '+919' not in visible


def test_next_stage_notices_share_formatter_and_live_authority(db, config):
    funded(db)
    use(db, 'britain', 9)
    r = request(db, 'britain', 9)
    # A choice unlocks SysAdmin approval; this uses the same send path as Next Move.
    ctx = context(db, config)
    stage = r['stages'][0]
    option = stage['options'][0]['id']
    asyncio.run(resolutions.handle_actions(query(6),
        ['p', r['id'], option, str(r['revision']), str(r['stage_revision']), stage['id']], ctx, config, db))
    view = ResolutionService(db, config=config).view(r['id'])
    assert view['stage']['kind'] == 'admin_approval'
    expected = notification_html(view, db.snapshot(), get_translator(ctx, 91))
    assert notice(ctx, 91)[0]['text'] == expected
    assert set(c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list) == {91}
    # A reassignment invalidates former responders without modifying the request.
    use(db, 'austria-hungary', 1)
    r = request(db, 'austria-hungary', 1)
    db.remove_player_country(2, COUNTRY['austria-hungary'])
    db.register_player(99)
    db.add_player_country(99, COUNTRY['austria-hungary'])
    ctx.bot.send_message.reset_mock()
    asyncio.run(notify_resolution(ctx, config, db, r['id']))
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {99}


@pytest.mark.parametrize('long', [False, True])
@pytest.mark.parametrize('language', ['en', 'uk'])
def test_real_full_move_and_all_country_oversized_pages(db, config, long, language):
    funded(db)
    descriptions = {}
    for actor in range(1, 19):
        db.set_player_language(actor, language)
    db.start_war(COUNTRY['russia'], COUNTRY['germany'])
    db.commit(lambda state: state['global_variables'].update(tension=11))
    for country in NAMES:
        original = db.list_control_decisions(country)[0]
        description = original['description']
        if long:
            description += '\n' + ('😀 <source> & long country prose. ' * 200) + ' END-' + country
        descriptions[country] = description
        db.upsert_control_decision(country, {**original, 'description': description})
        assert DecisionWarService(db).select_decision(country=country, number=1).status == 'saved'
    ctx = context(db, config)
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    for actor in range(1, 19):
        messages = [c['text'] for c in calls(ctx, actor) if 'Part ' in c['text'] or 'Частина ' in c['text']]
        assert len(messages) > 1
        content = []
        for index, text in enumerate(messages, 1):
            visible = assert_telegram_html(text)
            assert f'{index}/{len(messages)}' in visible.split('\n')[0]
            content.append(visible.split('\n\n', 1)[1])
        whole = ''.join(content)
        for country, description in descriptions.items():
            assert description in whole
        # Oversized country bodies are split, retained fully and in country order.
        positions = [whole.index(descriptions[c]) for c in sorted(NAMES) if descriptions[c]]
        assert positions == sorted(positions)
    assert len(db.snapshot()['control_decision_history']['uses']) == 18


def test_paginator_content_order_and_markups_survive_numbered_envelope(db, config):
    ctx = context(db, config)
    body = '\n'.join('<b>Country ' + str(i) + '</b> <i>' + escape('😀 <>& ' * 1200) + '</i>'
                     for i in range(18))
    asyncio.run(common.send_html_pages(ctx, 1, body,
        page_heading=lambda current, total: f'Move 3 Control Decisions · Part {current}/{total}'))
    msgs = calls(ctx, 1)
    assert len(msgs) > 18
    content = ''.join(assert_telegram_html(c['text']).split('\n\n', 1)[1] for c in msgs)
    expected = ''.join(assert_telegram_html(p) for p in paginate_html(body))
    assert content == expected


@pytest.mark.parametrize('failure', [RetryAfter(0), NetworkError('temporary')])
def test_transient_retry_delivers_same_page_and_does_not_repeat_move(db, config, monkeypatch, failure):
    funded(db)
    use_country = COUNTRY['austria-hungary']
    assert DecisionWarService(db).select_decision(country=use_country, number=1).status == 'saved'
    ctx = context(db, config)
    sleep = AsyncMock()
    monkeypatch.setattr(common.asyncio, 'sleep', sleep)
    deliveries = []
    raised = False
    async def send(**kwargs):
        nonlocal raised
        if 'Part ' in kwargs['text'] and not raised:
            raised = True
            raise failure
        deliveries.append(kwargs)
    ctx.bot.send_message.side_effect = send
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert sleep.await_count == 1
    state = db.snapshot()
    assert state['global_variables']['move_number'] == 2
    assert len([u for u in state['control_decision_history']['uses'] if u['country'] == use_country]) == 1
    assert len([f for f in state['event_facts'].values() if f['source']['kind'] == 'decision_used']) == 1
    attempts = ctx.bot.send_message.await_args_list
    assert attempts[0].kwargs == attempts[1].kwargs
    assert {d['chat_id'] for d in deliveries if 'Part ' in d['text']} == set(range(1, 19))


def test_middle_page_failure_is_incomplete_other_players_and_actions_continue(db, config, monkeypatch, caplog):
    funded(db)
    country = COUNTRY['austria-hungary']
    original = db.list_control_decisions(country)[0]
    db.upsert_control_decision(country, {**original, 'description': '😀 long ' * 2500})
    assert DecisionWarService(db).select_decision(country=country, number=1).status == 'saved'
    ctx = context(db, config)
    deliveries = []
    async def send(**kwargs):
        if kwargs['chat_id'] == 2 and re.search(r'Part 2/\d+', kwargs['text']):
            raise BadRequest('permanent page failure')
        deliveries.append(kwargs)
    ctx.bot.send_message.side_effect = send
    # Include each other informational category and prove both precede the request.
    db.start_war(COUNTRY['germany'], COUNTRY['france'])
    async def trades(context, database, state):
        for actor in range(1, 19):
            await context.bot.send_message(chat_id=actor, text='STANDARD TRADES')
    monkeypatch.setattr(admin_moves.trade_workflow, 'broadcast_standard_trades', trades)
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert 'Incomplete HTML delivery to 2: page 2/' in caplog.text
    assert 'Failed to broadcast move decisions to player 2' in caplog.text
    assert any(c['chat_id'] == 2 and re.search(r'Part 3/\d+', c['text']) for c in deliveries)
    assert {c['chat_id'] for c in deliveries if 'Part 2/' in c['text']} == set(range(1, 19)) - {2}
    mine = [c for c in deliveries if c['chat_id'] == 2]
    assert mine[-1]['reply_markup'].inline_keyboard[0][0].callback_data.startswith('r:v:')
    assert mine[-2]['text'] == 'STANDARD TRADES'
    assert any('⚔' in c['text'] for c in mine[:-2])
    assert db.snapshot()['global_variables']['move_number'] == 2


def test_retry_exhaustion_and_long_retry_after_are_bounded(db, config, monkeypatch, caplog):
    ctx = context(db, config)
    sleep = AsyncMock()
    monkeypatch.setattr(common.asyncio, 'sleep', sleep)
    ctx.bot.send_message.side_effect = NetworkError('offline')
    with pytest.raises(RuntimeError, match='Incomplete HTML delivery'):
        asyncio.run(common.send_html_pages(ctx, 1, 'body', retry_transient=True))
    assert ctx.bot.send_message.await_count == 3 and sleep.await_count == 2
    ctx.bot.send_message.reset_mock()
    sleep.reset_mock()
    ctx.bot.send_message.side_effect = RetryAfter(600)
    with pytest.raises(RuntimeError, match='Incomplete HTML delivery'):
        asyncio.run(common.send_html_pages(ctx, 1, 'body', retry_transient=True))
    assert ctx.bot.send_message.await_count == 1 and sleep.await_count == 0


def test_trade_broadcast_failure_still_notifies_pending_action(db, config, monkeypatch):
    funded(db)
    assert DecisionWarService(db).select_decision(country=COUNTRY['austria-hungary'], number=1).status == 'saved'
    ctx = context(db, config)
    monkeypatch.setattr(admin_moves.trade_workflow, 'broadcast_standard_trades',
                        AsyncMock(side_effect=OSError('trade announcement persistence failed')))
    with pytest.raises(OSError):
        asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert notice(ctx, 2)
    assert calls(ctx, 2)[-1] == notice(ctx, 2)[0]
    assert db.snapshot()['global_variables']['move_number'] == 2


def test_notices_unavailable_resolved_and_country_without_controllers(db, config):
    funded(db)
    use(db, 'austria-hungary', 1)
    r = request(db, 'austria-hungary', 1)
    db.remove_player_country(2, COUNTRY['austria-hungary'])
    ctx = context(db, config)
    asyncio.run(notify_resolution(ctx, config, db, r['id']))
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == {91}
    assert 'no controllers' in notice(ctx, 91)[0]['text']
    # Authorization is the service's existing SysAdmin fallback.
    service = ResolutionService(db, config=config)
    current = service.get(r['id'])
    service.respond(resolution_id=r['id'], expected_revision=current['revision'],
                    stage_id=current['stages'][0]['id'], expected_stage_revision=current['stage_revision'],
                    option_id=current['stages'][0]['options'][0]['id'], actor_user_id=91)
    ctx.bot.send_message.reset_mock()
    asyncio.run(notify_resolution(ctx, config, db, r['id']))
    assert ctx.bot.send_message.await_count == 0
