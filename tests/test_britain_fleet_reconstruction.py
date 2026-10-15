"""R5.2 through the real 1910 Decision, move, Resolution and atomic store."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest

from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from bot.domain.resources import total_military_strength
from bot.telegram import decisions, resolutions
from test_alpha_campaign_display import context, query
from campaign_fixture import production_campaign_bytes, COUNTRY, advance, config, db, decision, reload, request, respond

BRITAIN = COUNTRY['britain']


def provision(db, regular=0, exempt=0):
    # Remove production only from temporary state so exchanges can be measured
    # independently of normal next-move income, without changing definitions.
    def mutate(state):
        country = state['countries'][BRITAIN]
        country['resources'].update(ships=regular, money=100, oil=1000,
                                    factories=0, military_factories=0, shipyards=0)
        country['cap_exempt']['ships'] = exempt
    db.commit(mutate)


def balances(db):
    country = db.snapshot()['countries'][BRITAIN]
    return total_military_strength(country, 'ships'), country['resources']['money']


def consume(db):
    move = db.snapshot()['global_variables']['move_number']
    assert DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=6, country=BRITAIN, number=2).status == 'saved'
    return MoveService(db).progress(caps={}, expected_move=move)


def fleet_requests(db):
    return [r for r in db.snapshot()['resolutions'].values()
            if r['source']['id'] == 'britain-decision-02']


def facts(db, record):
    return [f for f in db.snapshot()['event_facts'].values() if f['cause_id'] == record['id']]


def test_definition_has_only_one_strict_deferred_exchange():
    definition = decision('britain', 2)
    assert definition['id'] == 'britain-decision-02'
    assert definition['revision'] == definition['max_uses'] == 1
    assert definition['enabled'] is True
    assert definition['conditions'] == definition['effects'] == []
    assert not any(definition.get(k) for k in ('manual_action', 'approval_stages', 'target_slots',
                                              'resource_changes', 'country_resource_changes'))
    options = definition['player_branch']['options']
    assert [o['id'] for o in options] == ['exchange', 'skip']
    assert options[0]['effects'] == [
        {'type': 'add_resource', 'target': 'acting', 'resource': 'ships',
         'value': -20, 'clamp_at_zero': False},
        {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 50}]
    assert options[1]['effects'] == []


def test_unfunded_selection_and_consumption_create_one_next_move_request(db):
    provision(db)
    service = DecisionWarService(db)
    assert service.toggle_decision_for_player(actor_user_id=6, country=BRITAIN, number=2).status == 'saved'
    assert balances(db) == (0, 100)
    assert not db.snapshot()['resolutions']
    assert not uses(db.snapshot(), country=BRITAIN)
    result = MoveService(db).progress(caps={}, expected_move=1)
    record = request(db, 'britain', 2)
    assert balances(db) == (0, 100)
    assert result.created_resolution_ids == [record['id']]
    assert len(fleet_requests(db)) == 1
    assert record['available_move'] == record['source']['move'] + 1 == 2
    assert record['status'] == 'pending' and record['responses'] == []
    assert len(record['stages']) == 1 and record['stages'][0]['kind'] == 'choice'
    assert record['stages'][0]['scope'] == {'kind': 'country', 'country': BRITAIN}
    assert len(uses(db.snapshot(), country=BRITAIN)) == 1
    assert service.select_decision(country=BRITAIN, number=2).status == 'already_used'
    advance(db, 4)
    assert len(fleet_requests(db)) == 1
    assert ResolutionService(db).get(record['id']) == record
    assert reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('regular,exempt,expected', [
    (20, 0, (0, 0)), (40, 0, (20, 0)), (60, 0, (40, 0)), (100, 0, (80, 0)),
    (25, 10, (5, 10)), (10, 15, (0, 5)), (0, 20, (0, 0))])
def test_one_acceptance_pays_exactly_twenty_aggregate_ships(db, regular, exempt, expected):
    provision(db, regular, exempt)
    consume(db)
    db = reload(db)
    record = request(db, 'britain', 2)
    before = balances(db)
    history = db.snapshot()['control_decision_history']
    assert respond(db, record, 'exchange', 6).status == 'resolved'
    assert balances(db) == (before[0] - 20, before[1] + 50)
    country = db.snapshot()['countries'][BRITAIN]
    assert (country['resources']['ships'], country['cap_exempt']['ships']) == expected
    assert [(f['payload']['resource'], f['payload']['requested_delta'], f['payload']['applied_delta'])
            for f in facts(db, record)] == [('ships', -20, -20), ('money', 50, 50)]
    assert facts(db, record)[0]['payload']['pool'] == 'aggregate'
    terminal = db.snapshot()
    for option in ('exchange', 'skip'):
        assert respond(db, record, option, 6).status == 'already_resolved'
        assert db.snapshot() == terminal
    assert DecisionWarService(db).select_decision(country=BRITAIN, number=2).status == 'already_used'
    advance(db, 3)
    assert balances(db) == (before[0] - 20, before[1] + 50)
    assert db.snapshot()['control_decision_history'] == history
    assert len(fleet_requests(db)) == 1
    assert reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('regular,exempt', [(0, 0), (19, 0), (9, 10)])
def test_shortage_rolls_back_entire_request_then_later_funding_succeeds(db, regular, exempt):
    provision(db, regular, exempt)
    consume(db)
    db = reload(db)
    record = request(db, 'britain', 2)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert respond(db, record, 'exchange', 6).status == 'prerequisites_unavailable'
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert not facts(db, record)
    advance(db, 4)
    db = reload(db)
    assert ResolutionService(db).get(record['id']) == record
    db.commit(lambda state: state['countries'][BRITAIN]['resources'].update(ships=20))
    ships, money = balances(db)
    assert respond(db, record, 'exchange', 6).status == 'resolved'
    assert balances(db) == (ships - 20, money + 50)
    assert len(facts(db, record)) == 2
    assert len(uses(db.snapshot(), country=BRITAIN)) == 1
    assert reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('ships', [0, 60])
def test_skip_permanently_consumes_opportunity_without_effects(db, ships):
    provision(db, ships)
    consume(db)
    record = request(db, 'britain', 2)
    before = balances(db)
    assert respond(db, record, 'skip', 6).status == 'resolved'
    assert balances(db) == before and not facts(db, record)
    assert ResolutionService(db).get(record['id'])['outcome']['effects'] == []
    db = reload(db)
    assert respond(db, record, 'exchange', 6).status == 'already_resolved'
    assert DecisionWarService(db).select_decision(country=BRITAIN, number=2).status == 'already_used'
    advance(db, 3)
    assert balances(db) == before
    assert len(fleet_requests(db)) == 1


def test_stale_unauthorized_and_early_responses_preserve_pending(db):
    provision(db, 40)
    consume(db)
    record = request(db, 'britain', 2)
    service = ResolutionService(db)
    args = dict(resolution_id=record['id'], expected_revision=record['revision'],
                stage_id='choice', expected_stage_revision=record['stage_revision'],
                option_id='exchange', actor_user_id=6)
    before = db.snapshot()
    for change, status in [({'expected_revision': 99}, 'stale_revision'),
                           ({'expected_stage_revision': 99}, 'stale_stage'),
                           ({'actor_user_id': 1}, 'unauthorized')]:
        assert service.respond(**{**args, **change}).status == status
        assert db.snapshot() == before
    # Use the real consumed record with a clock before its next-move availability.
    db.commit(lambda state: state['global_variables'].update(move_number=1))
    before = db.snapshot()
    assert service.respond(**args).status == 'unavailable'
    assert db.snapshot() == before
    db.commit(lambda state: state['global_variables'].update(move_number=2))
    assert service.respond(**args).status == 'resolved'
    assert balances(db) == (20, 150)


@pytest.mark.parametrize('options', [('exchange', 'exchange'), ('exchange', 'skip')])
def test_competing_responses_complete_once(db, options):
    provision(db, 60)
    consume(db)
    db = reload(db)
    record = request(db, 'britain', 2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda option: respond(db, record, option, 6), options))
    assert sorted(r.status for r in results) == ['already_resolved', 'resolved']
    winner = ResolutionService(db).get(record['id'])['responses'][0]['option_id']
    assert balances(db) == ((40, 150) if winner == 'exchange' else (60, 100))
    assert len(facts(db, record)) == (2 if winner == 'exchange' else 0)
    assert len(uses(db.snapshot(), country=BRITAIN)) == 1
    assert reload(db).snapshot() == db.snapshot()


def test_failed_move_save_does_not_consume_or_create_request(db):
    provision(db)
    assert DecisionWarService(db).select_decision(country=BRITAIN, number=2).status == 'saved'
    before, disk = db.snapshot(), db.path.read_bytes()
    with patch.object(db._store, 'save', side_effect=OSError('save failed')):
        with pytest.raises(OSError, match='save failed'):
            MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db = reload(db)
    assert db.snapshot() == before
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert len(result.created_resolution_ids) == len(db.snapshot()['resolutions']) == 1
    assert len(uses(db.snapshot(), country=BRITAIN)) == 1
    assert balances(db) == (0, 100)


@pytest.mark.parametrize('option', ['exchange', 'skip'])
def test_atomic_replace_failure_rolls_back_response_and_retry(db, option):
    provision(db, 20)
    consume(db)
    record = request(db, 'britain', 2)
    before, disk = db.snapshot(), db.path.read_bytes()
    with patch('pathlib.Path.replace', side_effect=OSError('replace failed')):
        with pytest.raises(OSError, match='replace failed'):
            respond(db, record, option, 6)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db = reload(db)
    assert ResolutionService(db).get(record['id']) == record
    assert respond(db, record, option, 6).status == 'resolved'
    assert balances(db) == ((0, 150) if option == 'exchange' else (20, 100))
    terminal = db.snapshot()
    assert respond(db, record, option, 6).status == 'already_resolved'
    assert db.snapshot() == terminal == reload(db).snapshot()


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_player_preview_request_shortage_and_terminal_callback(db, config, language):
    provision(db)
    db.set_player_language(6, language)
    ctx, q = context(db, config), query(6)
    asyncio.run(decisions.show_country_decisions(q, ctx, config, db, country_view=None,
                                                country_name=BRITAIN, flow_token='fleet'))
    definition = decision('britain', 2)
    exchange, skip = [o['label'][language] for o in definition['player_branch']['options']]
    preview = q.edit_message_text.await_args.args[0]
    assert exchange in preview and skip in preview
    assert ('next move' if language == 'en' else 'наступного ходу') in preview
    assert '−20' in preview and '+50' in preview
    assert not any(s in preview for s in ('Report the reconstruction', 'Повідомте Адміну про реконструкцію'))
    consume(db)
    record = request(db, 'britain', 2)
    asyncio.run(resolutions.show_detail(q, ctx, config, db, record['id']))
    detail = q.edit_message_text.await_args.args[0]
    assert exchange in detail and skip in detail and '−20' in detail and '+50' in detail
    markup = q.edit_message_text.await_args.kwargs['reply_markup']
    buttons = [b for row in markup.inline_keyboard for b in row]
    button = next(b for b in buttons if ':exchange:' in b.callback_data)
    assert ('once' if language == 'en' else 'один раз') in button.text
    assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
    parts = button.callback_data.split(':')[1:]
    before, disk = db.snapshot(), db.path.read_bytes()
    asyncio.run(resolutions.handle_actions(q, parts, ctx, config, db))
    feedback = q.answer.await_args.args[0]
    assert feedback == ctx.application.bot_data['i18n'].translate(
        'resolution', 'prerequisites_unavailable', language=language)
    assert len(feedback) <= 200 and q.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert not ctx.bot.send_message.await_args_list
    db.commit(lambda state: state['countries'][BRITAIN]['resources'].update(ships=20))
    asyncio.run(resolutions.handle_actions(q, parts, ctx, config, db))
    assert balances(db) == (0, 150)
    assert '−20' in q.edit_message_text.await_args.args[0]
    assert '+50' in q.edit_message_text.await_args.args[0]
    assert len(q.edit_message_text.await_args.args[0]) <= 4096
    sent = ctx.bot.send_message.await_count
    asyncio.run(resolutions.handle_actions(q, parts, ctx, config, db))
    assert balances(db) == (0, 150) and ctx.bot.send_message.await_count == sent
