"""Stage-local payment prerequisites, mandatory consequences and held execution."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import MoveService, TriggerService
from bot.application.resolutions import ResolutionService
from bot.database import Database
from bot.domain.decision_branches import normalize_player_branch
from bot.domain.effects import EffectError, apply_effects
from bot.domain.structured_conditions import EvaluationContext
from bot.i18n import I18nManager
from bot.telegram import admin_decision_branches, admin_triggers
from bot.telegram.resolutions import show_detail
from test_resolution_foreign_conditions import world, consume, respond, branch, assert_blocked
from test_strict_payments import addition, requirement, balance, set_balance


def payment_branch():
    options = branch([addition('tokens', -5, clamp_at_zero=False), addition('money', 3)])
    options['options'][0]['conditions'] = [requirement('tokens', 5)]
    options['options'][1]['conditions'] = [requirement('money', 7)]
    options['options'][1]['effects'] = [addition('money', -7, clamp_at_zero=False), addition('tokens', 2)]
    return options


@pytest.mark.parametrize('initial', [0, 3, 5, 8])
def test_alternative_payment_checks_only_chosen_option_and_retries_after_reload(tmp_path, initial):
    db, config = world(tmp_path)
    set_balance(db, 'A', 'tokens', initial)
    record = consume(db, player_branch=payment_branch())
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    assert record['stages'][0]['options'][0]['conditions'] == [requirement('tokens', 5)]
    before = db.snapshot()
    if initial < 5:
        assert_blocked(db, service, record)
        assert_blocked(db, service, record)
        # The unrelated alternative is still affordable and does not check tokens.
        assert respond(service, record, option='other').status == 'resolved'
        assert balance(db.snapshot(), 'A', 'tokens') == initial + 2
        assert balance(db.snapshot(), 'A', 'money') == 3
    else:
        assert respond(service, record).status == 'resolved'
        assert balance(db.snapshot(), 'A', 'tokens') == initial - 5
        assert balance(db.snapshot(), 'A', 'money') == 13
    state = db.snapshot()
    facts = [f for f in state['event_facts'].values() if f['cause_id'] == record['id']]
    assert len(facts) == 2
    assert len(state['event_facts']) == len(before['event_facts']) + 2
    assert respond(service, record).status == 'already_resolved'
    assert db.snapshot() == state == Database(path=db.path, remote_mirror=None).snapshot()


def two_approvals(service):
    stages = []
    for country, final in [('A', False), ('B', True)]:
        target = {'fixed': country}
        stages.append({'id': country, 'kind': 'country_approval',
            'scope': {'kind': 'country', 'country': country},
            'options': [{'id': 'yes', 'label': 'Accept', 'result': 'success' if final else 'continue',
                'conditions': [requirement('tokens', 5, target)],
                'effects': ([addition('tokens', -5, {'fixed': 'A'}, clamp_at_zero=False),
                             addition('tokens', -5, {'fixed': 'B'}, clamp_at_zero=False),
                             addition('happiness', -10, {'fixed': 'A'}, clamp_at_zero=True),
                             addition('happiness', -10, {'fixed': 'B'}, clamp_at_zero=True),
                             addition('money', 3)] if final else [])},
                {'id': 'no', 'label': 'Decline', 'result': 'failure', 'effects': []}]})
    result = service.create(source_kind='trigger', source_id='joint', source_country='A',
        source_use_id='joint:1', source_move=1, available_move=1,
        source_definition={}, title='Joint funding', description='Contribute after approval', stages=stages)
    assert result.status == 'created'
    return result.resolution


@pytest.mark.parametrize('decline', [False, True])
def test_foreign_contributions_check_each_acceptance_and_final_recheck(tmp_path, decline):
    db, config = world(tmp_path)
    for country in ('A', 'B'):
        set_balance(db, country, 'tokens', 0)
    service = ResolutionService(db, config=config)
    record = two_approvals(service)
    if decline:
        assert respond(service, record, option='no').status == 'resolved'
        assert balance(db.snapshot(), 'A', 'money') == 10
        return
    assert_blocked(db, service, record)
    set_balance(db, 'A', 'tokens', 5)
    advanced = respond(service, record)
    assert advanced.status == 'advanced'
    record = advanced.resolution
    # A's approval holds all effects, so no funds have been deducted yet.
    assert balance(db.snapshot(), 'A', 'tokens') == 5
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record, actor=21)
    set_balance(db, 'B', 'tokens', 5)
    set_balance(db, 'A', 'tokens', 4)
    assert_blocked(db, service, record, actor=21)
    set_balance(db, 'A', 'tokens', 5)
    assert respond(service, record, actor=21).status == 'resolved'
    assert all(balance(db.snapshot(), country, 'tokens') == 0 for country in ('A', 'B'))
    assert all(balance(db.snapshot(), country, 'happiness') == 0 for country in ('A', 'B'))
    assert balance(db.snapshot(), 'A', 'money') == 13
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


def test_held_local_branch_rechecks_before_admin_success_but_not_rejection(tmp_path):
    db, config = world(tmp_path)
    record = consume(db, player_branch=payment_branch(), approval_stages=[{
        'id': 'approve', 'kind': 'admin_approval', 'accept_effects': [],
        'decline_effects': [addition('money', -100, clamp_at_zero=True)]}])
    service = ResolutionService(db, config=config)
    record = respond(service, record).resolution
    set_balance(db, 'A', 'tokens', 0)
    assert_blocked(db, service, record, option='accept', actor=91)
    result = respond(service, record, option='decline', actor=91)
    assert result.status == 'resolved' and result.resolution['outcome']['status'] == 'failure'
    assert balance(db.snapshot(), 'A', 'money') == 0
    assert balance(db.snapshot(), 'A', 'tokens') == 0
    assert len([f for f in db.snapshot()['event_facts'].values() if f['cause_id'] == record['id']]) == 1


@pytest.mark.parametrize('initial', [0, 3, 5, 8])
@pytest.mark.parametrize('resource', ['money', 'divisions', 'tokens'])
def test_forced_trigger_loss_resolves_and_records_requested_and_actual_delta(tmp_path, initial, resource):
    db, config = world(tmp_path)
    set_balance(db, 'A', resource, initial)
    trigger = TriggerService(db, config=config).save(actor_user_id=90, candidate={
        'name': 'Mandatory', 'enabled': True, 'source': {'kind': 'opening_move', 'country': 'A', 'move': 2},
        'action': {'kind': 'effects', 'effects': [addition(resource, -5, clamp_at_zero=True)]}})
    assert trigger.status == 'created'
    MoveService(db).progress(caps={}, expected_move=1)
    state = db.snapshot()
    occurrence = next(iter(state['trigger_occurrences'].values()))
    assert occurrence['status'] == 'applied'
    assert balance(state, 'A', resource) == max(0, initial - 5)
    facts = [f for f in state['event_facts'].values()
             if f['source']['kind'] == 'trigger_occurrence' and f['country'] == 'A']
    assert len(facts) == 1
    assert facts[0]['payload']['requested_delta'] == -5
    assert facts[0]['payload']['applied_delta'] == -min(initial, 5)
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot() == state
    MoveService(db).progress(caps={}, expected_move=2)
    assert len(db.snapshot()['trigger_occurrences']) == 1
    assert len([f for f in db.snapshot()['event_facts'].values()
                if f['source']['kind'] == 'trigger_occurrence']) == 1


@pytest.mark.parametrize('bad', [{'compare': {}}, {'all': 'invalid'}, 123])
def test_option_condition_schema_rejects_invalid_predicates(bad):
    definition = payment_branch()
    definition['options'][0]['conditions'] = [bad]
    with pytest.raises(ValueError):
        normalize_player_branch(definition)


def test_option_gates_preserve_atomic_disk_failure_authority_and_strict_effects(tmp_path):
    db, config = world(tmp_path)
    record = consume(db, player_branch=payment_branch())
    service = ResolutionService(db, config=config)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert respond(service, record, actor=21).status == 'unauthorized'
    assert respond(service, record, expected_revision=9).status == 'stale_revision'
    real_save = db._store.save
    db._store.save = Mock(side_effect=OSError('atomic failure'))
    with pytest.raises(OSError):
        respond(service, record)
    db._store.save = real_save
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert respond(service, record).status == 'resolved'
    # A missing prerequisite in an old snapshot never turns the payment into a floor.
    state = deepcopy(before)
    state['countries']['A']['extra_resources']['tokens'] = 0
    frozen = deepcopy(state)
    with pytest.raises(EffectError):
        apply_effects(state, {'effects': record['stages'][0]['options'][0]['effects']}, EvaluationContext('A', 2))
    assert state == frozen


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_option_conditions_visible_and_editable_with_existing_localized_grammar(tmp_path, language, monkeypatch):
    from test_decision_branches import _context, _query
    db, config = world(tmp_path)
    db.set_player_language(11, language)
    record = consume(db, player_branch=payment_branch())
    ctx = _context(db, config)
    translate = I18nManager(config).get_translator(language)
    q = _query(11, '')
    asyncio.run(show_detail(q, ctx, config, db, record['id']))
    text = q.edit_message_text.await_args.args[0]
    assert '&gt;= 5' in text and '&gt;= 7' in text
    state = {'translator': translate, 'pending_decision': {'player_branch': payment_branch()}}
    ctx.user_data['admin_state'] = state
    q = _query(90, '')
    asyncio.run(admin_decision_branches._handle_control_decision_branch(q, ['conditions', 'yes'], ctx, db, state))
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    asyncio.run(admin_decision_branches._apply_control_decision_branch_conditions(
        ctx, db, 'tokens >= 6', message))
    assert state['pending_decision']['player_branch']['options'][0]['conditions'] == ['tokens >= 6']
    assert not ctx.user_data.get('awaiting_input')
    # Trigger options use the same authoring grammar without editing effects.
    option = {'id': 'yes', 'effects': [], 'conditions': []}
    state.update(trigger_draft={'action': {'stages': [{'options': [option]}]}}, trigger_option=(0, 'yes'))
    ctx.user_data['awaiting_input'] = {'field': 'option_conditions'}
    monkeypatch.setattr(admin_triggers, '_editor', AsyncMock())
    asyncio.run(admin_triggers.apply_trigger_input(ctx, db, 'tokens >= 9', message))
    assert option['conditions'] == ['tokens >= 9'] and option['effects'] == []


@pytest.mark.parametrize('tokens,divisions', [(0, 5), (5, 0), (4, 5), (5, 4), (5, 5), (8, 8)])
def test_multi_resource_foreign_payment_requires_every_input_before_benefit(tmp_path, tokens, divisions):
    db, config = world(tmp_path)
    set_balance(db, 'B', 'tokens', 0)
    set_balance(db, 'B', 'divisions', 0)
    requirements = [requirement(r, 5, {'fixed': 'B'}) for r in ('tokens', 'divisions')]
    record = consume(db, requirements, player_branch=None, approval_stages=[{
        'id': 'fund', 'kind': 'country_approval', 'country': 'B',
        'accept_effects': [addition('money', 3),
            addition('tokens', -5, {'fixed': 'B'}, clamp_at_zero=False),
            addition('divisions', -5, {'fixed': 'B'}, clamp_at_zero=False)], 'decline_effects': []}])
    set_balance(db, 'B', 'tokens', tokens)
    set_balance(db, 'B', 'divisions', divisions)
    service = ResolutionService(db, config=config)
    if min(tokens, divisions) < 5:
        assert_blocked(db, service, record, option='accept', actor=21)
        set_balance(db, 'B', 'tokens', 5)
        set_balance(db, 'B', 'divisions', 5)
        tokens = divisions = 5
    assert respond(service, record, option='accept', actor=21).status == 'resolved'
    assert balance(db.snapshot(), 'B', 'tokens') == tokens - 5
    assert balance(db.snapshot(), 'B', 'divisions') == divisions - 5
    assert balance(db.snapshot(), 'A', 'money') == 13


@pytest.mark.parametrize('chosen', ['yes', 'other'])
def test_unavoidable_choice_penalties_resolve_at_zero_without_affordability_gate(tmp_path, chosen):
    db, config = world(tmp_path)
    set_balance(db, 'A', 'money', 0)
    options = branch([addition('money', -50, clamp_at_zero=True)])
    options['options'][1]['effects'] = [addition('happiness', -5, clamp_at_zero=True)]
    record = consume(db, player_branch=options)
    service = ResolutionService(db, config=config)
    result = respond(service, record, option=chosen)
    assert result.status == 'resolved'
    receipt = result.resolution['outcome']['effects'][0]
    assert receipt['before'] == receipt['after'] == 0
    assert balance(db.snapshot(), 'A', 'money') == 0
    assert balance(db.snapshot(), 'A', 'happiness') == 0


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_routed_branch_condition_editor_keeps_draft_back_and_checks_live_authority(tmp_path, language):
    from test_decision_branches import _context, _route
    from bot.telegram.text_router import handle_text_message
    db, config = world(tmp_path)
    config.admins = []  # This actor's current authority comes only from the persisted role.
    db.set_player_language(90, language)
    ctx = _context(db, config)
    state = {'flow': 'control_decisions', 'country': 'A',
             'pending_decision': {'number': 1, 'name': 'Funding', 'player_branch': payment_branch()}}
    ctx.user_data['admin_state'] = state
    listed = await _route(ctx, 90, 'admin:control_decisions:branch:list')
    buttons = [b for row in listed.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for b in row]
    callback = next(b.callback_data for b in buttons if ':conditions:yes' in b.callback_data)
    assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
    frozen = deepcopy(state['pending_decision'])
    await _route(ctx, 90, callback)
    assert ctx.user_data['awaiting_input']['handler'] == 'control_decision_branch_conditions'
    await _route(ctx, 90, 'admin:control_decisions:branch:list')
    assert state['pending_decision'] == frozen and not ctx.user_data.get('awaiting_input')
    await _route(ctx, 90, callback)
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), text='tokens >= 9',
                              entities=None, caption_entities=None, reply_text=AsyncMock())
    update = SimpleNamespace(effective_user=message.from_user, message=message)
    await handle_text_message(update, ctx)
    assert state['pending_decision']['player_branch']['options'][0]['conditions'] == ['tokens >= 9']
    await _route(ctx, 90, callback)
    db.commit(lambda current: current['admins'].remove(90))
    # Removing the only current grant must reject the text submission.
    await handle_text_message(update, ctx)
    assert message.reply_text.await_count == 1
    assert not ctx.user_data.get('awaiting_input')
    assert db.list_control_decisions('A') == []
