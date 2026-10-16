"""Quantity prompts have independent cancellation identities through real routes."""
from copy import deepcopy

import pytest
from telegram import Update

from bot.telegram import player_router
from test_private_chat_boundary import routed, _update, _stored


def update(env, *, actor=11, callback=None, text=None, message_id=10, **kwargs):
    payload = _update(env.app, actor=actor, callback=callback, text=text, **kwargs).to_dict()
    message = payload['callback_query']['message'] if callback else payload['message']
    message['message_id'] = message_id
    return Update.de_json(payload, env.app.bot)


async def open_prompt(env, language='en'):
    db = env.manager.active
    db.set_player_language(11, language)
    db.update(lambda state: state['countries']['Sentinel'].update(
        resources={**state['countries']['Sentinel']['resources'], 'money': 1000},
        deals=[{'id': 'exchange', 'label': 'Exchange', 'revision': 1,
                'inputs': {'money': 75}, 'outputs': {'influence': 1}, 'max_per_move': 0}]))
    counter = 100

    async def sent(*args, **kwargs):
        nonlocal counter
        counter += 1
        return update(env, actor=kwargs['chat_id'], text=kwargs['text'], message_id=counter).message

    env.transport['send_message'].side_effect = sent
    await env.app.process_update(update(env, callback='menu:my_country'))
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    deal = next(b.callback_data for row in markup.inline_keyboard for b in row if ':deal:' in b.callback_data)
    await env.app.process_update(update(env, callback=deal))
    pending = deepcopy(env.app.user_data[11]['deal_purchase'])
    sent_kwargs = env.transport['send_message'].await_args.kwargs
    button, = sent_kwargs['reply_markup'].inline_keyboard[0]
    assert pending['prompt_message_id'] != 10
    assert len(button.callback_data.encode()) <= 64
    return deal, button, pending


@pytest.mark.core
@pytest.mark.anyio
@pytest.mark.parametrize('language,label', [('en', '❌ Cancel'), ('uk', '❌ Скасувати')])
@pytest.mark.parametrize('invalid', [None, 'wrong', '0', '-2'])
async def test_cancel_quantity_prompt_and_restore_normal_handling(routed, language, label, invalid):
    env = routed
    _, button, pending = await open_prompt(env, language)
    assert button.text == label
    before = _stored(env)
    data = env.app.user_data[11]
    data['unrelated'] = {'keep': True}
    if invalid is not None:
        await env.app.process_update(update(env, text=invalid))
        assert data['deal_purchase'] == pending
    await env.app.process_update(update(env, callback=button.callback_data,
                                        message_id=pending['prompt_message_id']))
    assert 'awaiting_input' not in data and 'deal_purchase' not in data
    assert data['unrelated'] == {'keep': True}
    assert _stored(env) == before
    response = env.transport['edit_message_text'].await_args.kwargs
    assert response['text'] == env.manager.runtime.i18n.translate(
        'country_deals', 'purchase_cancelled', language=language)
    back = response['reply_markup'].inline_keyboard[0][0].callback_data
    await env.app.process_update(update(env, callback=back, message_id=pending['prompt_message_id']))
    assert '<b>Sentinel</b>' in env.transport['edit_message_text'].await_args.kwargs['text']
    # The ordinary player text route no longer consumes input as a quantity.
    from telegram.ext import CallbackContext
    context = CallbackContext.from_update(update(env, text='hello'), env.app)
    assert not await player_router.handle_text(update(env, text='hello'), context)
    await env.app.process_update(update(env, text='3'))
    assert _stored(env) == before
    await env.app.process_update(update(env, callback=button.callback_data,
                                        message_id=pending['prompt_message_id']))
    assert _stored(env) == before and 'deal_purchase' not in data


@pytest.mark.anyio
@pytest.mark.parametrize('attack', ['token', 'extra', 'original_message', 'other_message',
                                  'user', 'chat', 'group', 'country', 'unregistered', 'other_flow'])
async def test_cancel_rejects_forged_context_without_clearing_pending(routed, attack):
    env = routed
    _, button, pending = await open_prompt(env)
    callback, actor, message_id = button.callback_data, 11, pending['prompt_message_id']
    kwargs = {}
    if attack == 'token':
        callback = 'country:deal_cancel:forged'
    elif attack == 'extra':
        callback += ':forged'
    elif attack == 'original_message':
        message_id = 10
    elif attack == 'other_message':
        message_id += 1
    elif attack == 'user':
        actor = 100
    elif attack == 'chat':
        kwargs['chat_id'] = 100
    elif attack == 'group':
        kwargs['chat_type'] = 'group'
    elif attack == 'country':
        env.manager.active.remove_player_country(11, 'Sentinel')
    elif attack == 'unregistered':
        env.manager.active.update(lambda s: s['players']['11'].update(registered=False))
    else:
        env.app.user_data[11]['awaiting_input'] = {'flow': 'another'}
    before = _stored(env)
    state = deepcopy(dict(env.app.user_data[11]))
    await env.app.process_update(update(env, actor=actor, callback=callback, message_id=message_id, **kwargs))
    assert dict(env.app.user_data[11]) == state
    assert _stored(env) == before


@pytest.mark.core
@pytest.mark.anyio
async def test_repeated_prompt_old_cancel_cannot_cancel_new_or_other_country(routed):
    env = routed
    deal, old_button, old = await open_prompt(env)
    await env.app.process_update(update(env, callback=deal))
    current = deepcopy(env.app.user_data[11]['deal_purchase'])
    assert current['cancel_token'] != old['cancel_token']
    assert current['prompt_message_id'] != old['prompt_message_id']
    before = _stored(env)
    for message_id in (old['prompt_message_id'], current['prompt_message_id']):
        await env.app.process_update(update(env, callback=old_button.callback_data, message_id=message_id))
        assert env.app.user_data[11]['deal_purchase'] == current
    # Even the same actor's different country cannot be reached via the old prompt.
    db = env.manager.active
    db.create_country('Other', {'name': 'Other', 'resources': {'money': 1000},
        'deals': db.snapshot()['countries']['Sentinel']['deals']})
    db.add_player_country(11, 'Other')
    await env.app.process_update(update(env, callback='menu:my_country'))
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    choose = next(b.callback_data for row in markup.inline_keyboard for b in row if b.text == 'Other')
    await env.app.process_update(update(env, callback=choose))
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    other_deal = next(b.callback_data for row in markup.inline_keyboard for b in row if ':deal:' in b.callback_data)
    await env.app.process_update(update(env, callback=other_deal))
    latest = deepcopy(env.app.user_data[11]['deal_purchase'])
    await env.app.process_update(update(env, callback=old_button.callback_data, message_id=old['prompt_message_id']))
    assert env.app.user_data[11]['deal_purchase'] == latest
    before = _stored(env)
    await env.app.process_update(update(env, callback=f"country:deal_cancel:{latest['cancel_token']}",
                                        message_id=latest['prompt_message_id']))
    assert 'deal_purchase' not in env.app.user_data[11] and _stored(env) == before


@pytest.mark.anyio
async def test_cancel_cannot_cross_database_generation(routed):
    env = routed
    _, button, old = await open_prompt(env)
    env.manager.switch(env.app, mode='testing', actor_user_id=200)
    env.manager.switch(env.app, mode='normal', actor_user_id=200)
    _, _, current = await open_prompt(env)
    before = _stored(env)
    await env.app.process_update(update(env, callback=button.callback_data, message_id=old['prompt_message_id']))
    assert env.app.user_data[11]['deal_purchase'] == current and _stored(env) == before


@pytest.mark.core
@pytest.mark.anyio
async def test_quantity_success_invalid_retry_and_old_cancel_remain_safe(routed):
    env = routed
    deal, button, pending = await open_prompt(env)
    await env.app.process_update(update(env, text='invalid'))
    await env.app.process_update(update(env, text='3'))
    db = env.manager.active
    state = db.snapshot()
    assert state['countries']['Sentinel']['resources']['money'] == 775
    assert state['countries']['Sentinel']['extra_resources']['influence'] == 3
    assert state['deal_purchases']['Sentinel']['1']['exchange'] == 3
    assert 'deal_purchase' not in env.app.user_data[11]
    await env.app.process_update(update(env, callback=deal))
    current = deepcopy(env.app.user_data[11]['deal_purchase'])
    await env.app.process_update(update(env, callback=button.callback_data, message_id=pending['prompt_message_id']))
    assert env.app.user_data[11]['deal_purchase'] == current
    assert db.snapshot() == state
