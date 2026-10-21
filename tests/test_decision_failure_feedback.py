"""Private G5 diagnostics use actual consumption, live ownership and no hidden values."""
import asyncio
from dataclasses import asdict
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.moves import StaleMoveError
from bot.domain.decision_failures import DecisionFailure, DecisionFailureReason as Reason
from bot.domain.decision_history import count, append_use
from bot.domain.effects import EffectError
from bot.domain.moves import MoveResult, resolve_move
from bot.telegram import admin_moves, decisions
from bot.telegram.decision_notifications import notify_decision_failures, notification_html
from bot.telegram.common import get_translator
from capability_test_support import make_world, own, telegram_context, effect, callback_query, respond
from telegram_html_assertions import assert_telegram_html
from test_decision_failure_public_compatibility import public_world
from test_frozen_decision_debt import world, decision, effect as fixed_effect

pytestmark = pytest.mark.core


def notices(context):
    return [call.kwargs for call in context.bot.send_message.await_args_list
            if 'was not executed in move' in call.kwargs['text'] or 'не виконано в ході' in call.kwargs['text']]


@pytest.mark.parametrize('case,reason,public', [
    ('local', Reason.LOCAL_REQUIREMENTS, False), ('foreign', Reason.HIDDEN_REQUIREMENTS, True),
    ('payment', Reason.NONFINANCIAL_PAYMENT, True), ('branch', Reason.CONFIGURATION, True),
    ('approval', Reason.CONFIGURATION, True), ('target', Reason.CONFIGURATION, True),
    ('scheduling', Reason.SCHEDULING, True),
])
def test_failures_are_compact_atomic_and_separate_from_public(tmp_path, case, reason, public):
    db, _ = public_world(tmp_path / 'game.json', case, 'en')
    before = db.snapshot()
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.decision_failures == {'Alpha': DecisionFailure(reason, 4, 'Chosen <Decision> & example')}
    assert bool(result.failed_decisions) is public
    assert not result.applied_decisions and not result.applied_decision_uses
    assert not result.created_trigger_ids and not result.created_resolution_ids
    assert count(result.state, 'Alpha', 4) == 0
    assert not [f for f in result.state['event_facts'].values() if f['source']['kind'] == 'decision_used']
    assert result.state['countries']['Alpha']['resources'] == before['countries']['Alpha']['resources']
    assert 'decision_failures' not in db.path.read_text()
    assert set(asdict(result.decision_failures['Alpha'])) == {'reason', 'number', 'name'}


@pytest.mark.parametrize('case,reason', [('disabled', Reason.DISABLED), ('exhausted', Reason.EXHAUSTED),
                                       ('removed', Reason.UNAVAILABLE), ('invalid', Reason.UNAVAILABLE)])
def test_selected_definition_no_longer_available(tmp_path, case, reason):
    db, _ = public_world(tmp_path / 'game.json', 'success', 'en')
    def change(state):
        definition = state['control_decisions']['Alpha'][0]
        if case == 'disabled':
            definition['enabled'] = False
        elif case == 'exhausted':
            append_use(state, 'Alpha', definition, 1)
        elif case == 'removed':
            state['control_decisions']['Alpha'].clear()
        else:
            state['control_decision_choices']['Alpha']['number'] = 'broken'
    db.commit(change)
    result = MoveService(db).progress(caps={}, expected_move=1)
    failure = result.decision_failures['Alpha']
    assert failure.reason == reason
    assert failure.number == (None if case == 'invalid' else 4)
    assert failure.name == (None if case in {'removed', 'invalid'} else 'Chosen <Decision> & example')
    assert not result.failed_decisions and not result.applied_decisions


@pytest.mark.parametrize('replace', [False, True])
@pytest.mark.parametrize('eligible', [False, True])
def test_edit_or_replacement_keeps_current_number_based_execution(tmp_path, replace, eligible):
    db, _ = public_world(tmp_path / 'game.json', 'success', 'en')
    old = db.list_control_decisions('Alpha')[0]
    if replace:
        db.commit(lambda s: s['control_decisions']['Alpha'].clear())
    current = db.upsert_control_decision('Alpha', {'number': 4, 'name': 'Current name',
        'conditions': [] if eligible else ['money > 9999'], 'effects': [effect('money', -999)]})
    assert (current['id'] != old['id']) is replace
    result = MoveService(db).progress(caps={}, expected_move=1)
    if eligible:
        assert not result.decision_failures
        assert result.applied_decision_uses['Alpha']['definition_id'] == current['id']
        assert result.state['countries']['Alpha']['resources']['money'] == -599
    else:
        assert result.decision_failures['Alpha'] == DecisionFailure(Reason.LOCAL_REQUIREMENTS, 4, 'Current name')


@pytest.mark.parametrize('order', ['AB', 'BA'])
@pytest.mark.parametrize('initially_eligible', [False, True])
def test_s0_diagnostics_never_use_settlement_or_production_state(order, initially_eligible):
    state = world(order, {'B': 100 if initially_eligible else 0}, {
        'A': decision(fixed_effect('B', 'money', -150 if initially_eligible else 150)),
        'B': decision(fixed_effect('B', 'money', -100), conditions=['money >= 100'])})
    result = resolve_move(state, caps={})
    assert ('B' in result.applied_decisions) is initially_eligible
    assert ('B' in result.decision_failures) is not initially_eligible
    if not initially_eligible:
        assert result.decision_failures['B'].reason == Reason.LOCAL_REQUIREMENTS
        assert result.state['countries']['B']['resources']['money'] == 150


def comparison(target, amount):
    return {'compare': {'left': {'resource': {'country': target, 'name': 'money'}},
                        'op': '>=', 'right': {'number': amount}}}


@pytest.mark.parametrize('tree', [
    comparison({'fixed': 'B'}, 100),
    {'all': [comparison('acting', 50), comparison({'fixed': 'B'}, 100)]},
    {'any': [comparison('acting', 50), comparison({'fixed': 'B'}, 100)]},
    {'not': comparison({'fixed': 'B'}, -100)},
])
def test_structured_and_mixed_failure_has_no_predicate_payload(tree):
    result = resolve_move(world(decisions={'A': decision(conditions=[tree])}), caps={})
    assert result.decision_failures['A'] == DecisionFailure(Reason.HIDDEN_REQUIREMENTS, 1, 'Synthetic')


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('reason', list(Reason))
def test_localized_private_copy_identity_action_and_escaping(tmp_path, language, reason):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    db.set_player_language(11, language)
    db.commit(lambda s: s['global_variables'].update(move_number=8))
    ctx = telegram_context(db, config)
    failure = DecisionFailure(reason, 4, 'Name <Decision> & 😀')
    result = MoveResult(db.snapshot(), 7, decision_failures={'Alpha': failure})
    asyncio.run(notify_decision_failures(ctx, db, result))
    assert [c['chat_id'] for c in notices(ctx)] == [11]
    message = notices(ctx)[0]['text']
    text = assert_telegram_html(message)
    assert ('Control Decision #4' if language == 'en' else 'Контрольне рішення #4') in text
    assert 'Name <Decision> & 😀' in text and 'Alpha' in text
    assert '&lt;Decision&gt; &amp;' in message
    assert ('in move 7.' if language == 'en' else 'в ході 7.') in text
    assert ('for move 8.' if language == 'en' else 'для ходу 8.') in text
    assert 'Beta' not in text and '400' not in text and '100' not in text


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_hidden_foreign_and_mixed_failures_have_identical_safe_messages(tmp_path, language):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    db.set_player_language(11, language)
    seen = []
    for balance in (0, 37):
        db.commit(lambda s: s['countries']['Beta']['resources'].update(money=balance))
        failure = DecisionFailure(Reason.HIDDEN_REQUIREMENTS, 4, 'Conditional')
        seen.append(notification_html('Alpha', failure, 7, db.snapshot(), get_translator(telegram_context(db, config), 11)))
    assert seen[0] == seen[1]
    assert 'Beta' not in seen[0] and '37' not in seen[0]


def test_live_canonical_ownership_multiple_countries_and_partial_delivery(tmp_path, caplog):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    for actor in (12, 13, 14, 15, 16):
        db.register_player(actor)
        db.add_player_country(actor, 'Alpha')
    db.add_player_country(11, 'Beta')
    db.remove_player_country(14, 'Alpha')
    db.commit(lambda s: s['players']['15'].update(registered=False))
    db.commit(lambda s: s['players'].pop('16'))
    # A stale reverse roster cannot grant ownership.
    db.commit(lambda s: s['countries']['Alpha']['players'].append(22))
    ctx = telegram_context(db, config)
    failure = DecisionFailure(Reason.LOCAL_REQUIREMENTS, 4, 'Chosen')
    result = MoveResult(db.snapshot(), 1, decision_failures={'Alpha': failure, 'Beta': failure})
    sent = []
    async def send(**kwargs):
        sent.append(kwargs)
        if kwargs['chat_id'] == 11 and 'Alpha' in kwargs['text']:
            db.remove_player_country(12, 'Alpha')
            raise OSError('private transport details')
    ctx.bot.send_message.side_effect = send
    asyncio.run(notify_decision_failures(ctx, db, result))
    assert [(m['chat_id'], 'Alpha' in m['text']) for m in sent] == [(11, True), (13, True), (11, False), (22, False)]
    assert 'Failed to notify Decision failure' in caplog.text
    assert 'private transport details' not in caplog.text


def test_oversized_private_message_preserves_content(tmp_path):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    ctx = telegram_context(db, config)
    name = '😀 <name> & ' * 900
    failure = DecisionFailure(Reason.LOCAL_REQUIREMENTS, 4, name)
    asyncio.run(notify_decision_failures(ctx, db, MoveResult(db.snapshot(), 1, decision_failures={'Alpha': failure})))
    messages = [c.kwargs for c in ctx.bot.send_message.await_args_list]
    assert len(messages) > 1 and {m['chat_id'] for m in messages} == {11}
    joined = ''.join(assert_telegram_html(m['text']) for m in messages)
    assert name in joined and 'for move 2.' in joined


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('kind', ['conditions', 'resources', 'disabled', 'exhausted'])
def test_selection_callback_accurate_copy_and_clear_still_available(tmp_path, language, kind):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    db.set_player_language(11, language)
    entry = db.upsert_control_decision('Alpha', {'number': 4, 'name': 'Selected'})
    assert DecisionWarService(db).select_decision(country='Alpha', number=4).status == 'saved'
    def change(s):
        current = s['control_decisions']['Alpha'][0]
        if kind == 'conditions': current['conditions'] = ['money > 9999']
        if kind == 'resources': current['effects'] = [effect('steel', -101, clamp_at_zero=False)]
        if kind == 'disabled': current['enabled'] = False
        if kind == 'exhausted': append_use(s, 'Alpha', current, 1)
    db.commit(change)
    ctx = telegram_context(db, config)
    query = callback_query(11)
    args = dict(country_view=None, country_name='Alpha', flow_token='token')
    asyncio.run(decisions.select_country_decision(query, '4', ctx, config, db, **args))
    assert query.answer.await_args.args[0] == get_translator(ctx, 11)('control_decisions', 'selection_cleared')
    asyncio.run(decisions.select_country_decision(query, '4', ctx, config, db, **args))
    key = {'conditions': 'conditions_not_met', 'resources': 'resources_not_met',
           'disabled': 'decision_disabled', 'exhausted': 'max_uses_reached'}[kind]
    assert query.answer.await_args.args[0] == get_translator(ctx, 11)('control_decisions', key)
    assert query.answer.await_args.kwargs['show_alert']


def test_failed_commit_and_repeated_next_move_do_not_deliver(tmp_path):
    db, config = public_world(tmp_path / 'game.json', 'local', 'en')
    ctx = telegram_context(db, config)
    before, disk = db.snapshot(), db.path.read_bytes()
    save = db._store.save
    db._store.save = Mock(side_effect=OSError('disk failure'))
    with pytest.raises(OSError):
        asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    ctx.bot.send_message.assert_not_awaited()
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db._store.save = save
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert len(notices(ctx)) == 1
    count_sent = ctx.bot.send_message.await_count
    with pytest.raises(StaleMoveError):
        asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert ctx.bot.send_message.await_count == count_sent


def test_pending_and_retryable_deferred_failure_are_not_move_failures(tmp_path):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    db.upsert_control_decision('Alpha', {'number': 1, 'name': 'Approval',
        'effects': [effect('money', -500)], 'approval_stages': [{'id': 'approve',
        'kind': 'country_approval', 'country': 'Beta',
        'accept_effects': [effect('money', -1, clamp_at_zero=False)], 'decline_effects': []}]})
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert not result.decision_failures and count(db.snapshot(), 'Alpha', 1) == 1
    pending = db.snapshot()['resolutions'][result.created_resolution_ids[0]]
    ctx = telegram_context(db, config)
    before = db.snapshot()
    with pytest.raises(EffectError):
        respond(db, pending)
    assert db.snapshot() == before and not result.decision_failures
    asyncio.run(notify_decision_failures(ctx, db, result))
    ctx.bot.send_message.assert_not_awaited()
    db.commit(lambda s: s['countries']['Alpha']['resources'].update(money=1))
    assert respond(db, pending).status == 'resolved'


@pytest.mark.parametrize('case', ['success', 'unselected', 'pending'])
def test_success_unselected_pending_have_no_private_failure(tmp_path, case):
    db, config = public_world(tmp_path / 'game.json', case, 'en')
    ctx = telegram_context(db, config)
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert not notices(ctx)


def test_public_and_trade_delivery_failure_do_not_prevent_private_or_resolutions(tmp_path, monkeypatch):
    db, config = public_world(tmp_path / 'game.json', 'local', 'en')
    db.upsert_control_decision('Beta', {'number': 1, 'name': 'Choice', 'player_branch': {'options': [
        {'id': 'yes', 'label': 'Continue', 'effects': []}, {'id': 'no', 'label': 'Skip', 'effects': []}]}})
    DecisionWarService(db).select_decision(country='Beta', number=1)
    ctx = telegram_context(db, config)
    async def send(**kwargs):
        if ' · Part ' in kwargs['text']:
            raise OSError('public failure')
    ctx.bot.send_message.side_effect = send
    monkeypatch.setattr(admin_moves.trade_workflow, 'broadcast_standard_trades', AsyncMock(side_effect=OSError('trade failure')))
    with pytest.raises(OSError, match='trade failure'):
        asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    assert len(notices(ctx)) == 1
    assert any(c.kwargs.get('reply_markup') for c in ctx.bot.send_message.await_args_list)
    assert db.snapshot()['global_variables']['move_number'] == 2


@pytest.mark.parametrize('mode', ['normal', 'testing', 'showcase'])
def test_delivery_uses_only_committed_active_mode_and_its_preferences(tmp_path, mode):
    from test_test_mode import _environment
    manager, app, contexts = _environment(tmp_path)
    ctx = contexts[91]
    if mode != 'normal':
        manager.switch(app, mode=mode, actor_user_id=91)
    db = manager.active
    db.create_country('Affected <country> & 😀', {'resources': {'money': 0}})
    db.register_player(333)
    db.add_player_country(333, 'Affected <country> & 😀')
    db.set_default_language('uk')
    db.set_player_language(333, 'en')
    db.set_locale_override('en', 'control_decisions', 'failure_local_requirements', 'Custom private reason.')
    db.upsert_control_decision('Affected <country> & 😀', {'number': 4, 'name': 'Mode choice'})
    DecisionWarService(db).select_decision(country='Affected <country> & 😀', number=4)
    db.commit(lambda s: s['control_decisions']['Affected <country> & 😀'][0].update(conditions=['money >= 1']))
    before_normal = manager.normal.path.read_bytes()
    asyncio.run(admin_moves.perform_next_move(ctx, app.bot_data['config'], db, expected_move=1))
    messages = notices(ctx)
    assert len(messages) == 1 and messages[0]['chat_id'] == 333
    assert 'Custom private reason.' in messages[0]['text']
    assert 'Affected &lt;country&gt; &amp; 😀' in messages[0]['text']
    assert 'for move 2.' in messages[0]['text']
    assert not any(m['chat_id'] == 11 for m in messages)
    if mode != 'normal':
        assert manager.normal.path.read_bytes() == before_normal
    old_result = MoveResult(db.snapshot(), 1, decision_failures={
        'Affected <country> & 😀': DecisionFailure(Reason.LOCAL_REQUIREMENTS, 4, 'Old')})
    manager.switch(app, mode='testing' if mode == 'normal' else 'normal', actor_user_id=91)
    ctx.bot.send_message.reset_mock()
    asyncio.run(notify_decision_failures(ctx, db, old_result))
    ctx.bot.send_message.assert_not_awaited()


def test_new_owner_before_delivery_gets_notice_instead_of_previous_controller(tmp_path):
    db, config = public_world(tmp_path / 'game.json', 'local', 'en')
    result = MoveService(db).progress(caps={}, expected_move=1)
    db.remove_player_country(11, 'Alpha')
    db.add_player_country(22, 'Alpha')
    ctx = telegram_context(db, config)
    asyncio.run(notify_decision_failures(ctx, db, result))
    assert [m['chat_id'] for m in notices(ctx)] == [22]


@pytest.mark.parametrize('local', [False, True])
def test_strict_foreign_payment_failure_never_names_foreign_country_or_balance(tmp_path, local):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    definition = db.upsert_control_decision('Alpha', {'number': 4, 'name': 'Strict payment'})
    DecisionWarService(db).select_decision(country='Alpha', number=4)
    db.upsert_control_decision('Alpha', {**definition, 'effects': [
        effect('steel', -101, target='acting' if local else {'fixed': 'Beta'}, clamp_at_zero=False),
        effect('money', 5)]})
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.decision_failures['Alpha'].reason == Reason.NONFINANCIAL_PAYMENT
    ctx = telegram_context(db, config)
    asyncio.run(notify_decision_failures(ctx, db, result))
    message = notices(ctx)[0]['text']
    assert 'Beta' not in message and '101' not in message and '100' not in message
    assert 'nonfinancial payment' in message


@pytest.mark.parametrize('condition', ['Beta.money >= 10000', comparison({'fixed': 'Beta'}, 10000),
    {'all': [comparison('acting', 10000), comparison({'fixed': 'Beta'}, 10000)]}])
def test_hidden_consumption_diagnostics_and_notice_do_not_expose_varying_foreign_state(tmp_path, condition):
    rendered = []
    for balance in (13, 347):
        db, config = make_world(tmp_path / f'{balance}.json')
        own(db)
        definition = db.upsert_control_decision('Alpha', {'number': 4, 'name': 'Hidden'})
        DecisionWarService(db).select_decision(country='Alpha', number=4)
        db.upsert_control_decision('Alpha', {**definition, 'conditions': [condition]})
        db.commit(lambda s: s['countries']['Beta']['resources'].update(money=balance))
        ctx = telegram_context(db, config)
        asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
        assert [m['chat_id'] for m in notices(ctx)] == [11]
        rendered.append(notices(ctx)[0]['text'])
    assert rendered[0] == rendered[1]
    assert 'Beta' not in rendered[0] and '10000' not in rendered[0]
    assert '13' not in rendered[0] and '347' not in rendered[0]


def test_failed_authorization_emits_no_notice(tmp_path):
    db, config = public_world(tmp_path / 'game.json', 'local', 'en')
    ctx = telegram_context(db, config)
    before = db.path.read_bytes()
    with pytest.raises(PermissionError):
        asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1, actor_user_id=11))
    assert db.path.read_bytes() == before
    ctx.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize('resource', ['money', 'steel'])
def test_invalid_negative_assignment_is_configuration_without_changing_rejection(tmp_path, resource):
    from bot.domain.state_changes import projection_has_negative
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    definition = db.upsert_control_decision('Alpha', {'number': 4, 'name': 'Assignment'})
    DecisionWarService(db).select_decision(country='Alpha', number=4)
    definition = db.upsert_control_decision('Alpha', {**definition, 'effects': [
        {'type': 'set_resource', 'target': 'acting', 'resource': resource, 'value': -1}]})
    assert projection_has_negative(db.snapshot(), 'Alpha', definition)
    rejected = DecisionWarService(db).select_decision(country='Alpha', number=4)
    assert rejected.status == 'conditions_not_met' and rejected.reason == Reason.CONFIGURATION
    ctx = telegram_context(db, config)
    query = callback_query(11)
    asyncio.run(decisions.select_country_decision(query, '4', ctx, config, db,
        country_view=None, country_name='Alpha', flow_token='token'))
    assert query.answer.await_args.args[0] == get_translator(ctx, 11)('control_decisions', 'selection_cleared')
    asyncio.run(decisions.select_country_decision(query, '4', ctx, config, db,
        country_view=None, country_name='Alpha', flow_token='token'))
    text = get_translator(ctx, 11)('control_decisions', 'configuration_not_met')
    assert query.answer.await_args.args[0] == text
    assert text in assert_telegram_html(query.edit_message_text.await_args.args[0])
    # Restore the existing number-based selection to inspect move rejection.
    db.commit(lambda s: s['control_decision_choices'].update(Alpha={'number': 4, 'move': 1}))
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.decision_failures['Alpha'].reason == Reason.CONFIGURATION
    assert not result.applied_decisions and count(result.state, 'Alpha', 4) == 0
    asyncio.run(notify_decision_failures(ctx, db, result))
    assert 'nonfinancial payment' not in notices(ctx)[0]['text']


@pytest.mark.parametrize('structured', [False, True])
def test_mixed_failure_copy_does_not_reveal_whether_foreign_predicate_passed(tmp_path, structured):
    rendered = []
    for balance in (0, 37):
        db, config = make_world(tmp_path / f'{balance}.json')
        own(db)
        definition = db.upsert_control_decision('Alpha', {'number': 4, 'name': 'Mixed'})
        DecisionWarService(db).select_decision(country='Alpha', number=4)
        conditions = ([{'all': [comparison('acting', 9999), comparison({'fixed': 'Beta'}, 20)]}]
                      if structured else ['money >= 9999', 'Beta.money >= 20'])
        db.upsert_control_decision('Alpha', {**definition, 'conditions': conditions})
        db.commit(lambda s: s['countries']['Beta']['resources'].update(money=balance))
        result = MoveService(db).progress(caps={}, expected_move=1)
        assert result.decision_failures['Alpha'].reason == Reason.HIDDEN_REQUIREMENTS
        ctx = telegram_context(db, config)
        asyncio.run(notify_decision_failures(ctx, db, result))
        rendered.append(notices(ctx)[0]['text'])
    assert rendered[0] == rendered[1]
    assert 'Beta' not in rendered[0] and '37' not in rendered[0] and '9999' not in rendered[0]


def test_s0_eligible_nonfinancial_conflict_is_a_settlement_failure():
    state = world(decisions={
        'A': decision(fixed_effect('B', 'steel', -1)),
        'B': decision(fixed_effect('B', 'steel', -1, clamp_at_zero=False),
                      fixed_effect('B', 'money', 100), conditions=['steel >= 1'])})
    state['countries']['B']['resources']['steel'] = 1
    result = resolve_move(state, caps={})
    assert set(result.applied_decisions) == {'A'}
    assert result.decision_failures['B'].reason == Reason.NONFINANCIAL_PAYMENT
    assert count(result.state, 'B', 1) == 0
    assert result.state['countries']['B']['resources']['money'] == 0
