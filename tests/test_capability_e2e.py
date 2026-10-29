"""Connected synthetic gameplay through the composed bot and durable local DB."""
from copy import deepcopy
import importlib
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram import User
from telegram.ext import ExtBot

from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.domain.decision_history import uses
from capability_test_support import effect, make_world, reload
from test_private_chat_boundary import _update
from telegram_html_assertions import assert_telegram_html

main = importlib.import_module('bot.main')


@pytest.fixture
async def bot_world(tmp_path, monkeypatch):
    from bot.process_ownership import DatabaseSetOwnership
    db, config = make_world(tmp_path / 'database.json')
    db._process_ownership = DatabaseSetOwnership(db.path.parent)
    env = SimpleNamespace(db=db, config=config, errors=[], app=None, transport={})
    for name, value in (('ADMIN_IDS', '100'), ('SYSADMIN_IDS', '200'),
                        ('REGISTRATION_PASSWORD', 'offline-secret')):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(main, 'Database', lambda **kwargs: env.db)
    monkeypatch.setattr(main, '_ensure_app_log_handler', lambda: None)
    monkeypatch.setattr(main, 'configure_game_logger', lambda: logging.getLogger('offline-e2e'))

    async def initialize(bot):
        bot._bot_user = User(999, 'Offline bot', True, username='offline_bot')

    monkeypatch.setattr(ExtBot, 'initialize', initialize)
    monkeypatch.setattr(ExtBot, 'shutdown', AsyncMock())
    monkeypatch.setattr(ExtBot, 'get_me', AsyncMock(return_value=User(999, 'Offline bot', True, username='offline_bot')))
    for method in ('send_message', 'edit_message_text', 'answer_callback_query',
                   'send_document', 'delete_message'):
        env.transport[method] = AsyncMock()
        monkeypatch.setattr(ExtBot, method, env.transport[method])

    async def sent_message(*args, **kwargs):
        return _update(env.app, actor=kwargs.get('chat_id', 200), text=kwargs.get('text', '')).message

    env.transport['send_message'].side_effect = sent_message
    env.transport['edit_message_text'].side_effect = sent_message

    async def error_handler(update, context):
        env.errors.append(context.error)

    async def compose():
        _, env.app = main.build_application(config)
        env.app.remove_error_handler(main.handle_application_error)
        env.app.add_error_handler(error_handler)
        await env.app.initialize()
        await env.app.post_init(env.app)

    async def restart():
        await main.post_stop(env.app)
        await env.app.shutdown()
        await main.post_shutdown(env.app)
        env.db = reload(env.db)
        env.db._process_ownership = DatabaseSetOwnership(env.db.path.parent)
        await compose()

    env.restart = restart
    await compose()
    yield env
    await main.post_stop(env.app)
    await env.app.shutdown()
    await main.post_shutdown(env.app)
    assert env.errors == [], env.errors


async def route(env, actor, *, callback=None, text=None):
    await env.app.process_update(_update(env.app, actor=actor, callback=callback, text=text))


def button(env, fragment):
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    matches = [b.callback_data for row in markup.inline_keyboard for b in row
               if fragment in (b.callback_data or '')]
    assert len(matches) == 1, (fragment, matches)
    assert len(matches[0].encode()) <= 64
    return matches[0]


async def register_and_assign(env, language='en'):
    for actor, country in ((11, 'Alpha'), (22, 'Beta')):
        await route(env, actor, text='/start')
        assert not env.db.is_player_registered(actor)
        await route(env, actor, text='/password wrong')
        assert not env.db.is_player_registered(actor)
        await route(env, actor, text='/password offline-secret')
        assert env.db.is_player_registered(actor)
        env.db.add_player_country(actor, country)
        await route(env, actor, callback=f'language:set:{language}')
        assert env.db.get_player_countries(actor) == [country]
        assert env.db.get_player_language(actor) == language


def configure_mechanics(env, *, approval=True):
    SpiritService(env.db).save(actor_user_id=100, candidate={
        'id': 'productive', 'country': 'Alpha', 'name': 'Productive', 'description': 'Synthetic productivity',
        'active': True, 'modifiers': {'factory_production': 2}})
    definition = {
        'number': 1, 'name': 'Investment', 'description': 'Synthetic investment',
        'effects': [effect('money', -5)],
        'player_branch': {'options': [
            {'id': 'grant', 'label': {'en': 'Grant', 'uk': 'Грант'}, 'effects': [effect('money', 7)]},
            {'id': 'exchange', 'label': {'en': 'Exchange', 'uk': 'Обмін'},
             'effects': [effect('factories', -2, clamp_at_zero=False), effect('money', 80)]}]},
        'approval_stages': [{'id': 'fund', 'kind': 'country_approval', 'country': 'Beta',
            'accept_effects': [effect('money', -5, {'fixed': 'Beta'}, clamp_at_zero=False),
                               effect('steel', 3)], 'decline_effects': []}]}
    if not approval:
        del definition['approval_stages']
    decision = env.db.upsert_control_decision('Alpha', definition)
    result = TriggerService(env.db).save(actor_user_id=100, candidate={
        'name': 'Follow-up', 'enabled': True,
        'source': {'kind': 'decision_used', 'country': 'Alpha', 'decision_id': decision['id']},
        'delay_moves': 1, 'action': {'kind': 'effects', 'effects': [effect('influence', 2)]}})
    assert result.status == 'created'
    return decision


async def buy_and_select(env):
    await route(env, 11, callback='menu:my_country')
    await route(env, 11, callback=button(env, ':buy:factories'))
    assert env.db.snapshot()['countries']['Alpha']['resources']['factories'] == 1
    assert env.db.snapshot()['countries']['Alpha']['resources']['money'] == 360
    await route(env, 11, callback='menu:my_country')
    await route(env, 11, callback=button(env, ':decisions'))
    await route(env, 11, callback=button(env, ':decision_select:1'))
    assert env.db.snapshot()['control_decision_choices']['Alpha']['number'] == 1


async def move_confirmation(env):
    move = env.db.snapshot()['global_variables']['move_number']
    await route(env, 100, callback=f'admin:next_move:{move}')
    return button(env, ':confirm:')


async def resolution_button(env, actor, pending, option):
    await route(env, actor, callback='r:v:' + pending['id'])
    return button(env, ':' + option + ':')


def draft_button(env, actor, action):
    ui = env.app.user_data[actor]['trade_ui']
    index = next(key for key, value in ui['actions'].items() if value == action)
    return button(env, f"trade:draft:{ui['token']}:{index}")


async def trade_and_sign(env):
    await route(env, 11, callback='trade:start')
    await route(env, 11, callback=button(env, 'trade:target:'))
    await route(env, 11, callback=draft_button(env, 11, ['add', 'from']))
    await route(env, 11, callback=draft_button(env, 11, ['resource', 'from', 'money']))
    await route(env, 11, text='9')
    await route(env, 11, callback=draft_button(env, 11, ['send']))
    trade_id, = env.db.snapshot()['trades']
    assert any(job.data.get('trade_id') == trade_id for job in env.app.job_queue.jobs())
    await route(env, 11, callback='trade:sign:' + trade_id)
    assert env.db.snapshot()['trades'][trade_id]['signatures']['Alpha']['11'] is True
    pending = env.db.snapshot()['trades'][trade_id]
    await env.restart()
    assert env.db.snapshot()['trades'][trade_id] == pending
    jobs = [job for job in env.app.job_queue.jobs() if job.data.get('trade_id') == trade_id]
    assert len(jobs) == 1
    await route(env, 22, callback='trade:sign:' + trade_id)
    assert not env.db.snapshot()['trades']
    assert list(env.db.snapshot()['completed_trades']) == [trade_id]
    return trade_id


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_registration_economy_decision_approval_trade_notifications_and_restart(bot_world, language):
    env = bot_world
    await register_and_assign(env, language)
    decision = configure_mechanics(env)
    await buy_and_select(env)
    await route(env, 100, callback=await move_confirmation(env))
    state = env.db.snapshot()
    assert state['global_variables']['move_number'] == 2
    assert state['countries']['Alpha']['resources']['money'] == 455  # 360 - 5 + 100 production
    assert state['countries']['Alpha']['extra_resources']['influence'] == 7
    assert len(uses(state, country='Alpha')) == 1
    pending, = state['resolutions'].values()
    source = pending['source']
    # A restart and a live definition edit cannot rewrite the accepted request.
    edited = deepcopy(decision)
    edited['name'] = 'Changed'
    edited['player_branch']['options'][0]['effects'] = [effect('money', 777)]
    env.db.upsert_control_decision('Alpha', edited)
    await env.restart()
    assert env.db.snapshot()['resolutions'][pending['id']]['source'] == source
    await route(env, 11, callback=await resolution_button(env, 11, pending, 'grant'))
    pending = env.db.snapshot()['resolutions'][pending['id']]
    assert pending['current_stage'] == 1
    assert env.db.snapshot()['countries']['Alpha']['resources']['money'] == 455  # held until approval
    await route(env, 22, callback=await resolution_button(env, 22, pending, 'accept'))
    assert env.db.snapshot()['countries']['Alpha']['resources']['money'] == 462
    assert env.db.snapshot()['countries']['Beta']['resources']['money'] == 395
    assert env.db.snapshot()['countries']['Alpha']['resources']['steel'] == 103
    trade_id = await trade_and_sign(env)
    state = env.db.snapshot()
    assert state['countries']['Alpha']['resources']['money'] == 453
    assert state['countries']['Beta']['resources']['money'] == 404
    assert state['completed_trades'][trade_id]['from_country'] == 'Alpha'
    assert state['resolutions'][pending['id']]['status'] == 'resolved'
    assert len(uses(state, country='Alpha')) == 1
    assert any(f['source']['kind'] == 'completed_trade' for f in state['event_facts'].values())
    recipients = {c.kwargs['chat_id'] for c in env.transport['send_message'].await_args_list}
    assert {11, 22} <= recipients
    for call in env.transport['send_message'].await_args_list:
        assert call.kwargs['chat_id'] in {11, 22, 100, 200}
        if call.kwargs.get('parse_mode') == 'HTML':
            assert_telegram_html(call.kwargs['text'])
    before, disk = env.db.snapshot(), env.db.path.read_bytes()
    await env.restart()
    assert env.db.snapshot() == before and env.db.path.read_bytes() == disk
    for actor in (11, 22):
        assert env.db.get_player_language(actor) == language
        await route(env, actor, callback='menu:my_country')
    assert env.db.snapshot() == before


@pytest.mark.anyio
async def test_rejected_branch_and_atomic_move_failure_keep_retryable_durable_state(bot_world, monkeypatch):
    env = bot_world
    await register_and_assign(env)
    configure_mechanics(env, approval=False)
    await buy_and_select(env)
    confirmation = await move_confirmation(env)
    before, disk = env.db.snapshot(), env.db.path.read_bytes()
    env.transport['send_message'].reset_mock()
    with monkeypatch.context() as failure:
        def fail_save(state):
            raise OSError('offline save failure')
        failure.setattr(env.db._store, 'save', fail_save)
        await route(env, 100, callback=confirmation)
    assert len(env.errors) == 1 and isinstance(env.errors.pop(), OSError)
    assert env.db.snapshot() == before and env.db.path.read_bytes() == disk
    env.transport['send_message'].assert_not_awaited()
    await env.restart()
    assert env.db.snapshot() == before
    await route(env, 100, callback=await move_confirmation(env))
    pending, = env.db.snapshot()['resolutions'].values()
    rejected = await resolution_button(env, 11, pending, 'exchange')
    before, disk = env.db.snapshot(), env.db.path.read_bytes()
    env.transport['send_message'].reset_mock()
    await route(env, 11, callback=rejected)
    assert env.db.snapshot() == before and env.db.path.read_bytes() == disk
    assert env.transport['answer_callback_query'].await_args.kwargs['show_alert']
    env.transport['send_message'].assert_not_awaited()
    await route(env, 11, callback=await resolution_button(env, 11, pending, 'grant'))
    terminal = env.db.snapshot()
    assert terminal['countries']['Alpha']['resources']['money'] == 462
    assert terminal['countries']['Beta']['resources']['money'] == 400
    assert terminal['resolutions'][pending['id']]['outcome']['status'] == 'success'
    assert len(uses(terminal, country='Alpha')) == 1
    await env.restart()
    assert env.db.snapshot() == terminal
