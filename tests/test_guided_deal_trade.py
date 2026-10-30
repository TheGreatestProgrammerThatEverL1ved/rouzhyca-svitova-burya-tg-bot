"""G18b routed authoring, privacy, reviewed persistence and mode isolation."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import permutations

import pytest

from bot.application import CountryService
from bot.application.deals import DealDefinitionService, StaleDeal
from bot.database import Database
from bot.domain.deals import normalize_deal
from bot.telegram import deal_editor, trades
from test_private_chat_boundary import routed, _stored
from test_deal_quantity_cancel import update, open_prompt

pytestmark = [pytest.mark.core, pytest.mark.anyio]
MODES = ('normal', 'testing', 'showcase')
LEGACY = {'id': 'deal', 'label': 'Old oil', 'resource': 'oil', 'price_per_unit': 20,
          'max_per_move': 3, 'revision': 1}
BUNDLE = {'id': 'deal', 'label': 'Fleet', 'inputs': {'money': 20, 'steel': 2},
          'outputs': {'oil': 3}, 'cap_exempt_outputs': {'ships': 2},
          'max_per_move': 3, 'revision': 1}


def rendered(env):
    call = env.transport['edit_message_text'].await_args
    text = call.kwargs['text']
    assert len(text.encode('utf-16-le')) // 2 <= 4096
    buttons = [b for row in call.kwargs['reply_markup'].inline_keyboard for b in row]
    assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
    return text, buttons


async def callback(env, data, *, actor=100, message_id=10):
    await env.app.process_update(update(env, actor=actor, callback=data, message_id=message_id))


async def text(env, value, *, actor=100):
    await env.app.process_update(update(env, actor=actor, text=value))


def action_callback(env, action, *, actor=100):
    data = env.app.user_data[actor]
    if actor == 100:
        editor = data['admin_state']['deal_editor']
        index = next(k for k, v in editor['actions'].items() if v == action)
        result = f"admin:deals:guided:{editor['token']}:{index}"
    else:
        ui = data['trade_ui']
        index = next(k for k, v in ui['actions'].items() if v == list(action))
        result = f"trade:draft:{ui['token']}:{index}"
    assert result in [b.callback_data for b in rendered(env)[1]]
    return result


async def act(env, action, *, actor=100):
    if action[0] == 'amount':
        editor = env.app.user_data[100]['admin_state']['deal_editor']
        for page in range(10):
            if action in editor['actions'].values():
                break
            await callback(env, action_callback(env, ('resources', action[1], page + 1)))
    await callback(env, action_callback(env, action, actor=actor), actor=actor)


async def open_editor(env, *, language='en', deal=None):
    db = env.manager.active
    db.set_player_language(100, language)
    if deal is not None:
        db.update(lambda s: s['countries']['Sentinel'].update(deals=[deepcopy(deal)]))
    await callback(env, 'admin:deals')
    # Country selectors are state-bound by the shared selector implementation.
    country = next(b.callback_data for b in rendered(env)[1] if 'Sentinel' in b.text)
    await callback(env, country)
    await callback(env, 'admin:deals:edit')
    select = next(b.callback_data for b in rendered(env)[1] if ':select:' in b.callback_data)
    await callback(env, select)
    return env.app.user_data[100]['admin_state']['deal_editor']


@pytest.mark.parametrize('mode', MODES)
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('original', [LEGACY, BUNDLE], ids=['legacy', 'bundled-exempt'])
async def test_independent_fields_preview_save_reload_and_all_stores(routed, mode, language, original):
    env = routed
    if env.manager.mode != mode:
        env.manager.switch(env.app, mode=mode, actor_user_id=200)
    editor = await open_editor(env, language=language, deal=original)
    before = _stored(env)
    expected = normalize_deal(original)
    await act(env, ('field', 'label'))
    await text(env, 'New <& label')
    expected['label'] = 'New <& label'
    assert editor['draft'] == expected
    await act(env, ('field', 'max_per_move'))
    await text(env, '0')
    expected['max_per_move'] = 0
    assert editor['draft'] == expected
    # Edit one resource without overwriting another field or bundle.
    await act(env, ('field', 'inputs'))
    await act(env, ('amount', 'inputs', 'money'))
    await text(env, '25')
    expected['inputs']['money'] = 25
    assert editor['draft'] == expected
    await act(env, ('back',))
    await act(env, ('preview',))
    summary = rendered(env)[0]
    tr = env.manager.runtime.i18n.get_translator(language)
    assert tr('deal_editor', 'current') in summary and tr('deal_editor', 'proposed') in summary
    assert tr('deal_editor', 'unlimited') in summary
    for field in deal_editor.BUNDLES:
        assert tr('deal_editor', field) in summary
    assert 'New &lt;&amp; label' in summary
    assert _stored(env) == before
    save = action_callback(env, ('save',))
    await callback(env, save)
    saved = env.manager.active.snapshot()['countries']['Sentinel']['deals'][0]
    expected['revision'] = 2
    assert saved == expected
    reloaded = Database(path=env.manager.active.path, remote_mirror=None).snapshot()
    assert reloaded == env.manager.active.snapshot()
    after = _stored(env)
    assert all(after[m] == before[m] for m in MODES if m != mode)
    await callback(env, save)
    assert _stored(env) == after


@pytest.mark.parametrize('field,resource', [('inputs', 'steel'), ('outputs', 'oil'), ('cap_exempt_outputs', 'ships')])
async def test_bundle_remove_back_help_invalid_and_cancel_preserve_unsaved_draft(routed, field, resource):
    env = routed
    editor = await open_editor(env, deal=BUNDLE)
    before = _stored(env)
    await act(env, ('field', field))
    await act(env, ('amount', field, resource))
    stale = action_callback(env, ('back',))
    await act(env, ('help',))
    await act(env, ('back',))
    assert env.app.user_data[100]['awaiting_input']['handler'] == 'deal_guided'
    await text(env, '-5')
    assert editor['draft'] == BUNDLE
    await text(env, '0')
    assert resource not in editor['draft'][field]
    assert _stored(env) == before
    draft = deepcopy(editor['draft'])
    await callback(env, stale)
    assert editor['draft'] == draft
    await act(env, ('back',))
    await act(env, ('cancel',))
    assert 'deal_editor' not in env.app.user_data[100]['admin_state']
    assert _stored(env) == before


@pytest.mark.parametrize('attack', ['revision', 'definition', 'draft', 'country', 'permission', 'db', 'generation', 'message', 'actor'])
async def test_save_revalidates_current_definition_authority_and_context(routed, attack):
    env = routed
    await open_editor(env, deal=BUNDLE)
    await act(env, ('preview',))
    save = action_callback(env, ('save',))
    db = env.manager.active
    if attack == 'revision':
        db.update(lambda s: s['countries']['Sentinel']['deals'][0].update(revision=2))
    elif attack == 'definition':
        db.update(lambda s: s['countries']['Sentinel']['deals'][0]['inputs'].update(money=999))
    elif attack == 'draft':
        env.app.user_data[100]['admin_state']['deal_editor']['draft']['label'] = 'Unreviewed'
    elif attack == 'country':
        db.delete_country('Sentinel')
    elif attack == 'permission':
        db.remove_admin(100)
        # The offline config also owns Admin 100; revoke both sources.
        env.app.bot_data['config'].admins = []
    elif attack in {'db', 'generation'}:
        env.manager.switch(env.app, mode='testing', actor_user_id=200)
        if attack == 'generation':
            env.manager.switch(env.app, mode='normal', actor_user_id=200)
    before = _stored(env)
    await callback(env, save, actor=11 if attack == 'actor' else 100,
                   message_id=11 if attack == 'message' else 10)
    assert _stored(env) == before


async def test_atomic_save_failure_retains_preview_and_retry(routed, monkeypatch):
    env = routed
    await open_editor(env, deal=BUNDLE)
    await act(env, ('field', 'label'))
    await text(env, 'Retried')
    await act(env, ('preview',))
    save = action_callback(env, ('save',))
    db = env.manager.active
    before = _stored(env)
    with monkeypatch.context() as patch:
        patch.setattr(db._store, 'save', lambda *a, **kw: (_ for _ in ()).throw(OSError('offline failure')))
        await callback(env, save)
    assert _stored(env) == before
    assert env.app.user_data[100]['admin_state']['deal_editor']['view'] == 'preview'
    await callback(env, save)
    assert db.snapshot()['countries']['Sentinel']['deals'][0]['label'] == 'Retried'


async def test_reviewed_service_serializes_competing_saves_and_preserves_unrelated_data(routed):
    env = routed
    db = env.manager.active
    await open_editor(env, deal=BUNDLE)
    before = db.snapshot()
    service = DealDefinitionService(db, env.app.bot_data['config'])
    expected = deepcopy(BUNDLE)
    def save(label):
        try:
            service.save(actor_id=100, country='Sentinel', proposed={**BUNDLE, 'label': label},
                         expected=expected, session_current=lambda: True)
            return 'saved'
        except StaleDeal:
            return 'stale'
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, ['First', 'Second'])) == ['saved', 'stale']
    after = db.snapshot()
    old_country, new_country = before['countries']['Sentinel'], after['countries']['Sentinel']
    assert {k: v for k, v in old_country.items() if k != 'deals'} == {k: v for k, v in new_country.items() if k != 'deals'}
    assert after['event_facts'] == before['event_facts']
    assert after.get('deal_purchases') == before.get('deal_purchases')
    assert after['countries']['Sentinel']['deals'][0]['revision'] == 2


async def open_trade(env, language='en'):
    db = env.manager.active
    db.set_player_language(11, language)
    db.create_country('Receiver', {'name': 'Receiver', 'resources': {'money': 987654321}})
    db.register_player(12, name='Receiver player')
    db.add_player_country(12, 'Receiver')
    await callback(env, 'trade:start', actor=11)
    choose = next(b.callback_data for b in rendered(env)[1] if 'Receiver' in b.text)
    await callback(env, choose, actor=11)
    return env.app.user_data[11]['trade_draft']


@pytest.mark.parametrize('mode', MODES)
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_existing_trade_picker_add_edit_remove_both_sides_send(routed, mode, language):
    env = routed
    if env.manager.mode != mode:
        env.manager.switch(env.app, mode=mode, actor_user_id=200)
    draft = await open_trade(env, language)
    before = _stored(env)
    for side in ('from', 'to'):
        await act(env, ('add', side), actor=11)
        await act(env, ('resource', side, 'money'), actor=11)
        summary = rendered(env)[0]
        assert '987654321' not in summary
        await text(env, '5', actor=11)
        # The text continuation renders through edit_message_text too.
        await act(env, ('add', side), actor=11)
        assert any(': 5' in b.text for b in rendered(env)[1])
        await act(env, ('resource', side, 'money'), actor=11)
        await text(env, '7', actor=11)
        assert draft['offer_from' if side == 'from' else 'offer_to'] == {'money': 7}
        await act(env, ('add', side), actor=11)
        await act(env, ('resource', side, 'money'), actor=11)
        await act(env, ('remove', side, 'money'), actor=11)
        assert draft['offer_from' if side == 'from' else 'offer_to'] == {}
    assert _stored(env) == before
    # Explicit empty/empty is allowed only after switching to Peace.
    await act(env, ('type',), actor=11)
    assert draft['type'] == 'standard' and not trades._trade_send_enabled(draft)
    await act(env, ('type',), actor=11)
    assert draft['type'] == 'peace' and trades._trade_send_enabled(draft)
    old_remove_ui = deepcopy(env.app.user_data[11]['trade_ui'])
    await act(env, ('send',), actor=11)
    record = next(iter(env.manager.active.snapshot()['trades'].values()))
    assert record['offer_from'] == record['offer_to'] == {} and record['trade_type'] == 'peace'
    assert 'trade_draft' not in env.app.user_data[11]
    after = _stored(env)
    assert all(after[m] == before[m] for m in MODES if m != mode)
    await callback(env, f"trade:draft:{old_remove_ui['token']}:0", actor=11)
    assert _stored(env) == after


@pytest.mark.parametrize('attack', ['owner', 'unregistered', 'blocked', 'resource', 'draft', 'db'])
async def test_amount_input_revalidates_live_permission_state_and_draft(routed, attack):
    env = routed
    draft = await open_trade(env)
    await act(env, ('add', 'to'), actor=11)
    await act(env, ('resource', 'to', 'money'), actor=11)
    db = env.manager.active
    if attack == 'owner':
        db.remove_player_country(11, 'Sentinel')
    elif attack == 'unregistered':
        db.update(lambda s: s['players']['11'].update(registered=False))
    elif attack == 'blocked':
        db.update(lambda s: s['countries']['Receiver'].update(can_trade=False))
    elif attack == 'resource':
        db.set_tradable_resources(['steel'])
    elif attack == 'draft':
        draft['target'] = 'Sentinel'
    else:
        env.manager.switch(env.app, mode='testing', actor_user_id=200)
    before = _stored(env)
    await text(env, '5', actor=11)
    assert draft['offer_to'] == {} and _stored(env) == before


@pytest.mark.parametrize('source,target', list(permutations(MODES, 2)))
@pytest.mark.parametrize('flow', ['deal', 'trade'])
async def test_all_mode_transitions_and_switch_back_fence_old_callbacks(routed, source, target, flow):
    env = routed
    if env.manager.mode != source:
        env.manager.switch(env.app, mode=source, actor_user_id=200)
    if flow == 'deal':
        await open_editor(env, deal=BUNDLE)
        await act(env, ('preview',))
        old = action_callback(env, ('save',))
        actor = 100
    else:
        await open_trade(env)
        old = action_callback(env, ('type',), actor=11)
        actor = 11
    env.manager.switch(env.app, mode=target, actor_user_id=200)
    if env.manager.mode != source:
        env.manager.switch(env.app, mode=source, actor_user_id=200)
    before = _stored(env)
    await callback(env, old, actor=actor)
    assert _stored(env) == before


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('mode', MODES)
async def test_quantity_samples_scale_regular_exempt_and_remaining_without_commit(routed, language, mode):
    env = routed
    if env.manager.mode != mode:
        env.manager.switch(env.app, mode=mode, actor_user_id=200)
    deal_callback, _, _ = await open_prompt(env, language)
    db = env.manager.active
    db.update(lambda s: s['countries']['Sentinel']['deals'][0].update(
        inputs={'money': 20, 'divisions': 2}, outputs={'oil': 3}, cap_exempt_outputs={'ships': 2}, max_per_move=3))
    db.update(lambda s: s['countries']['Sentinel']['resources'].update(divisions=2))
    db.update(lambda s: s['countries']['Sentinel'].update(cap_exempt={'divisions': 200, 'ships': 0}))
    assert CountryService(db).purchase_deal_for_player(actor_user_id=11, country='Sentinel', deal_id='exchange', quantity=1).status == 'success'
    await callback(env, deal_callback, actor=11)
    pending = env.app.user_data[11]['deal_purchase']
    before = _stored(env)
    sample = f"country:deal_preview:{pending['cancel_token']}:2"
    await callback(env, sample, actor=11, message_id=pending['prompt_message_id'])
    summary = rendered(env)[0]
    tr = env.manager.runtime.i18n.get_translator(language)
    assert tr('country_deals', 'quantity_guidance', quantity=2, remaining='2') in summary
    assert '40' in summary and '6' in summary and '4' in summary
    assert tr('deal_editor', 'outputs') in summary and tr('deal_editor', 'cap_exempt_outputs') in summary
    assert _stored(env) == before
    # Exempt divisions cannot pay the next regular cost, even after seeing a sample.
    await text(env, '2', actor=11)
    assert _stored(env) == before


@pytest.mark.parametrize('field,value', [
    ('label', 'Renamed'), ('max_per_move', '0'), ('inputs', '30'),
    ('outputs', '4'), ('cap_exempt_outputs', '5')])
async def test_single_field_save_changes_only_that_field(routed, field, value):
    env = routed
    await open_editor(env, deal=BUNDLE)
    expected = deepcopy(BUNDLE)
    await act(env, ('field', field))
    if field in deal_editor.BUNDLES:
        resource = next(iter(BUNDLE[field]))
        await act(env, ('amount', field, resource))
        expected[field][resource] = int(value)
    else:
        expected[field] = value if field == 'label' else int(value)
    await text(env, value)
    if field in deal_editor.BUNDLES:
        await act(env, ('back',))
    await act(env, ('preview',))
    await act(env, ('save',))
    expected['revision'] = 2
    assert env.manager.active.snapshot()['countries']['Sentinel']['deals'][0] == expected


@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_guided_creation_requires_complete_bundles_and_advanced_grammar_remains(routed, language):
    env = routed
    db = env.manager.active
    db.set_player_language(100, language)
    await callback(env, 'admin:deals')
    await callback(env, next(b.callback_data for b in rendered(env)[1] if 'Sentinel' in b.text))
    await callback(env, 'admin:deals:add')
    await text(env, 'New bundle')
    before = _stored(env)
    await act(env, ('preview',))
    assert _stored(env) == before
    for field, resource, amount in [('inputs', 'money', '10'), ('outputs', 'oil', '3'),
                                    ('cap_exempt_outputs', 'ships', '2')]:
        await act(env, ('field', field))
        await act(env, ('amount', field, resource))
        await text(env, amount)
        await act(env, ('back',))
    await act(env, ('field', 'advanced'))
    await text(env, 'money:10 -> oil:3 ; cap-exempt: ships:2')
    await act(env, ('preview',))
    await act(env, ('save',))
    definition = db.snapshot()['countries']['Sentinel']['deals'][0]
    assert definition['inputs'] == {'money': 10} and definition['outputs'] == {'oil': 3}
    assert definition['cap_exempt_outputs'] == {'ships': 2} and definition['max_per_move'] == 0
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


async def test_trade_stale_tokens_back_cancel_and_disabled_send_stay_usable(routed):
    env = routed
    draft = await open_trade(env)
    before = _stored(env)
    await act(env, ('send',), actor=11)  # Silent empty offer is rejected, retaining controls.
    assert _stored(env) == before
    await act(env, ('add', 'to'), actor=11)
    await act(env, ('resource', 'to', 'money'), actor=11)
    old_remove = action_callback(env, ('remove', 'to', 'money'), actor=11)
    await act(env, ('creation',), actor=11)
    assert 'awaiting_amount' not in env.app.user_data[11]
    await callback(env, old_remove, actor=11)
    assert draft['offer_to'] == {}
    await act(env, ('cancel',), actor=11)
    assert 'trade_draft' not in env.app.user_data[11]
    assert _stored(env) == before


async def test_quantity_preview_stale_revision_wrong_message_and_cap_rejection(routed):
    env = routed
    _, _, pending = await open_prompt(env)
    db = env.manager.active
    sample = f"country:deal_preview:{pending['cancel_token']}:2"
    before = _stored(env)
    await callback(env, sample, actor=11, message_id=10)
    assert _stored(env) == before
    db.update(lambda s: s['countries']['Sentinel']['deals'][0].update(revision=2))
    before = _stored(env)
    env.transport['edit_message_text'].reset_mock()
    await callback(env, sample, actor=11, message_id=pending['prompt_message_id'])
    assert _stored(env) == before and env.transport['edit_message_text'].await_count == 0
    # Reopen a quantity flow at the current revision; a cap failure remains atomic.
    _, _, pending = await open_prompt(env)
    db.update(lambda s: s['countries']['Sentinel'].update(resource_caps={'influence': {'max': 1}}))
    before = _stored(env)
    await text(env, '2', actor=11)
    assert _stored(env) == before


@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_long_unicode_previews_help_and_menus_are_bounded(routed, language):
    env = routed
    editor = await open_editor(env, language=language, deal=BUNDLE)
    await act(env, ('field', 'label'))
    label = ('Назва <& 🚢 ' * 300).strip()
    await text(env, label)
    await act(env, ('preview',))
    pages = [rendered(env)[0]]
    page = 1
    while ('page', page) in editor['actions'].values():
        await act(env, ('page', page))
        pages.append(rendered(env)[0])
        page += 1
    joined = ''.join(pages)
    assert joined.count('Назва') == 300 and '&lt;&amp;' in joined
    await act(env, ('save',))
    rendered(env)  # Returning to the saved Deal menu must also fit.
    assert env.manager.active.snapshot()['countries']['Sentinel']['deals'][0]['label'] == label
    await open_editor(env, language=language)
    await act(env, ('field', 'max_per_move'))
    await text(env, '-1')
    editor = env.app.user_data[100]['admin_state']['deal_editor']
    assert editor['view'] == 'input'
    # Oversized stored translation overrides remain bounded as callback answers.
    env.manager.active.set_locale_override(language, 'admin_deals', 'edit_stale', '🚢' * 500)
    await callback(env, 'admin:deals:guided:stale:0')
    answer = env.transport['answer_callback_query'].await_args.kwargs['text']
    assert len(answer.encode('utf-16-le')) // 2 <= 200


async def test_existing_trade_picker_handles_long_resource_keys_and_summary_pages(routed):
    env = routed
    draft = await open_trade(env)
    resource = 'custom:<&:' + '🚢' * 35
    db = env.manager.active
    db.set_tradable_resources(['money', resource])
    await act(env, ('add', 'to'), actor=11)
    await act(env, ('resource', 'to', resource), actor=11)
    await text(env, '3', actor=11)
    assert draft['offer_to'] == {resource: 3}
    assert '987654321' not in rendered(env)[0]
    # Review a large unsent bundle using pages; every displayed action is tokenized.
    draft['offer_from'] = {'resource_' + str(i) + '🚢' * 20: i + 1 for i in range(50)}
    from telegram.ext import CallbackContext
    query_update = update(env, actor=11, callback='trade:creation')
    context = CallbackContext.from_update(query_update, env.app)
    await trades.show_trade_creation(query_update.callback_query, context, draft)
    pages = [rendered(env)[0]]
    page = 1
    while ['page', str(page)] in env.app.user_data[11]['trade_ui']['actions'].values():
        await act(env, ('page', str(page)), actor=11)
        pages.append(rendered(env)[0])
        page += 1
    joined = ''.join(pages)
    assert len(pages) > 1
    from bot.utils import format_resource_label
    translate = env.manager.runtime.i18n.get_translator('en')
    assert all(format_resource_label(resource, translator=translate) in joined for resource in draft['offer_from'])


async def test_trade_amount_prompt_counts_utf16_and_malformed_pages_are_safe(routed):
    env = routed
    draft = await open_trade(env)
    draft['offer_from'] = {'🚢' * 2000: 1}
    before = _stored(env)
    env.transport['edit_message_text'].reset_mock()
    await callback(env, 'trade:resource:to:money', actor=11)
    assert env.transport['edit_message_text'].await_count == 0
    assert 'awaiting_amount' not in env.app.user_data[11]
    for route in ('trade:add:from:invalid', 'trade:page:invalid'):
        await callback(env, route, actor=11)
    assert _stored(env) == before


@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_quantity_keeps_existing_prompt_override_and_placeholder_contract(routed, language):
    env = routed
    db = env.manager.active
    db.set_locale_override(language, 'country_deals', 'bundle_quantity_prompt',
                           'CUSTOM {label}: {inputs} → {outputs}; {max_per_move}; {remaining}')
    await open_prompt(env, language)
    prompt = env.transport['send_message'].await_args.kwargs['text']
    assert 'CUSTOM Exchange:' in prompt and '75' in prompt and '→' in prompt
    assert '{inputs}' not in prompt and '{remaining}' not in prompt
