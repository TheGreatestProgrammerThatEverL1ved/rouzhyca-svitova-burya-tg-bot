"""Public options belong to an exact consumed Decision use, not a country."""
from copy import deepcopy
from dataclasses import replace

import pytest

from bot.application import DecisionWarService, MoveService, ResolutionService, TriggerService
from bot.domain.resolutions import localized
from bot.domain.triggers import normalize_occurrence
from bot.telegram.admin_moves import perform_next_move
from bot.telegram import resolutions
from telegram_html_assertions import assert_telegram_html
from test_p0_safety_and_details import setup, query
from test_alpha_campaign_display import context
from test_production_1910 import production_campaign_bytes, config, db, funded, advance, decision, COUNTRY


def action(country='A'):
    return {'kind': 'resolution', 'title': 'Independent Trigger', 'description': 'Independent source',
            'stages': [{'id': 'choice', 'kind': 'choice', 'scope': {'kind': 'country', 'country': country},
                        'options': [
                            {'id': 'yes', 'label': {'en': 'Unrelated cost', 'uk': 'Стороння втрата'},
                             'result': 'success', 'effects': [
                                 {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 919}]},
                            {'id': 'no', 'label': {'en': 'Unrelated alternative', 'uk': 'Сторонній варіант'},
                             'result': 'failure', 'effects': []}]}]}


def save_trigger(db, config, *, source, resolution=None, actor=100):
    candidate = {'name': 'Independent Trigger', 'enabled': True, 'source': source,
                 'conditions': [], 'action': resolution or action(source['country'])}
    if source['kind'] == 'decision_used':
        candidate['delay_moves'] = 3
    result = TriggerService(db, config=config).save(actor_user_id=actor, candidate=candidate,
                                                   expected_revision=0)
    assert result.status == 'created'
    return result.definition


def public_text(ctx, actor):
    calls = [call.kwargs for call in ctx.bot.send_message.await_args_list if call.kwargs['chat_id'] == actor]
    for call in calls:
        if call.get('parse_mode') == 'HTML':
            assert_telegram_html(call['text'])
        if call.get('reply_markup'):
            assert all(len(button.callback_data.encode()) <= 64
                       for row in call['reply_markup'].inline_keyboard for button in row)
    return '\n'.join(call['text'] for call in calls)


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_ordinary_decision_does_not_adopt_same_country_opening_resolution(tmp_path, language):
    cfg, database, ctx, definition = setup(tmp_path, language)
    definition = database.upsert_control_decision('A', {**definition, 'description': 'Ordinary description'})
    unrelated = save_trigger(database, cfg, source={'kind': 'opening_move', 'country': 'A', 'move': 2})
    assert DecisionWarService(database).select_decision(country='A', number=1).status == 'saved'
    await perform_next_move(ctx, cfg, database, expected_move=1)
    occurrence = next(o for o in database.snapshot()['trigger_occurrences'].values()
                      if o['trigger']['id'] == unrelated['id'])
    assert occurrence['source']['kind'] == 'opening_move' and occurrence['status'] == 'dispatched'
    text = public_text(ctx, 11)
    assert 'Exact &lt;Decision&gt;' in text and 'Ordinary description' in text
    assert ('Money +7' if language == 'en' else 'Фінанси +7') in text
    assert ('Options:' if language == 'en' else 'Варіанти:') not in text
    assert localized(action()['stages'][0]['options'][0]['label'], language) not in text
    assert localized(action()['stages'][0]['options'][1]['label'], language) not in text
    assert '+919' not in text
    # The independent Resolution remains available through its own private workflow.
    q = query(11)
    await resolutions.show_detail(q, ctx, cfg, database, occurrence['resolution_id'])
    assert localized(action()['stages'][0]['options'][0]['label'], language) in q.edit_message_text.await_args.args[0]
    assert '+919' in q.edit_message_text.await_args.args[0]
    assert_telegram_html(q.edit_message_text.await_args.args[0])


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_ah1_options_exclude_unrelated_same_country_opening_resolution(db, config, language):
    funded(db)
    db.set_player_language(18, language)
    country = COUNTRY['austria-hungary']
    unrelated = save_trigger(db, config, actor=90,
        source={'kind': 'opening_move', 'country': country, 'move': 2})
    assert DecisionWarService(db).select_decision(country=country, number=1).status == 'saved'
    ctx = context(db, config)
    await perform_next_move(ctx, config, db, expected_move=1)
    occurrence = next(o for o in db.snapshot()['trigger_occurrences'].values()
                      if o['trigger']['id'] == unrelated['id'])
    assert occurrence['source']['kind'] == 'opening_move'
    text = public_text(ctx, 18)
    original = decision('austria-hungary', 1)
    assert original['name'] in text and original['description'] in text
    for option in original['player_branch']['options']:
        assert localized(option['label'], language) in text
    for option in action(country)['stages'][0]['options']:
        assert localized(option['label'], language) not in text
    for effect in ('−25', '+25', '−20', '+3', '−3', '+919'):
        assert effect not in text


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_production_ottoman_spirit_resolutions_stay_separate_from_ordinary_decision(db, config, language):
    funded(db)
    advance(db, 3)
    db.set_player_language(4, language)
    country = COUNTRY['ottomans']
    original = decision('ottomans', 7)
    assert DecisionWarService(db).select_decision(country=country, number=7).status == 'saved'
    ctx = context(db, config)
    await perform_next_move(ctx, config, db, expected_move=3)
    state = db.snapshot()
    tick = next(o for o in state['trigger_occurrences'].values()
                if o['trigger']['id'] == 'ottomans-shackles-choice')
    transition = next(o for o in state['trigger_occurrences'].values()
                      if o['trigger']['id'] == 'ottomans-shackles-removal')
    assert tick['source']['kind'] == 'spirit_tick' and tick['source']['move'] == 4
    assert transition['source']['kind'] == 'spirit_changed' and transition['source']['move'] == 4
    assert tick['status'] == transition['status'] == 'dispatched'
    text = public_text(ctx, 4)
    assert original['name'] in text and original['description'] in text
    assert ('Money −175' if language == 'en' else 'Фінанси −175') in text
    assert ('Options:' if language == 'en' else 'Варіанти:') not in text
    for occurrence in (tick, transition):
        for stage in occurrence['action']['stages']:
            for option in stage['options']:
                assert '• ' + localized(option['label'], language) not in text
        assert ResolutionService(db).get(occurrence['resolution_id'])['source']['kind'] == 'trigger'


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('selected', [1, 2])
async def test_decision_trigger_binds_only_stable_id_despite_identical_names(tmp_path, selected):
    cfg, database, ctx, first = setup(tmp_path)
    second = database.upsert_control_decision('A', {'number': 2, 'name': first['name'],
        'description': 'Second definition', 'resource_changes': {'money': 8}})
    assert first['id'] != second['id']
    save_trigger(database, cfg,
        source={'kind': 'decision_used', 'country': 'A', 'decision_id': second['id']})
    assert DecisionWarService(database).select_decision(country='A', number=selected).status == 'saved'
    await perform_next_move(ctx, cfg, database, expected_move=1)
    text = public_text(ctx, 11)
    assert 'Exact &lt;Decision&gt;' in text
    if selected == 1:
        assert 'Money +7' in text and 'Unrelated cost' not in text
        assert database.snapshot()['trigger_occurrences'] == {}
    else:
        assert 'Unrelated cost' in text and 'Unrelated alternative' in text
        assert '+8' not in text and '+919' not in text
        occurrence = next(iter(database.snapshot()['trigger_occurrences'].values()))
        use = database.snapshot()['control_decision_history']['uses'][-1]
        assert occurrence['source']['decision_id'] == use['definition_id'] == second['id']
        assert occurrence['source']['use_id'] == use['id']
        assert occurrence['source']['decision_revision'] == use['revision']


@pytest.mark.anyio('asyncio')
@pytest.mark.parametrize('field,value', [('decision_id', 'different-stable-id'), ('use_id', 'earlier-use'),
                                        ('decision_revision', 99), ('use_move', 2)])
async def test_public_association_rejects_inconsistent_immutable_use_identity(tmp_path, monkeypatch, field, value):
    cfg, database, ctx, definition = setup(tmp_path)
    save_trigger(database, cfg,
        source={'kind': 'decision_used', 'country': 'A', 'decision_id': definition['id']})
    assert DecisionWarService(database).select_decision(country='A', number=1).status == 'saved'
    progress = MoveService.progress
    def mismatched_snapshot(service, **kwargs):
        result = progress(service, **kwargs)
        # Exercise the broadcaster's identity boundary without altering persisted gameplay.
        snapshot = deepcopy(result.state)
        occurrence = snapshot['trigger_occurrences'][result.created_trigger_ids[0]]
        occurrence['source'][field] = value
        if field == 'use_move':
            occurrence['context']['source_move'] = value
        assert normalize_occurrence(occurrence) == occurrence
        # A later definition disable cannot replace the immutable use association.
        snapshot['trigger_definitions'][occurrence['trigger']['id']]['enabled'] = False
        return replace(result, state=snapshot)
    monkeypatch.setattr(MoveService, 'progress', mismatched_snapshot)
    await perform_next_move(ctx, cfg, database, expected_move=1)
    text = public_text(ctx, 11)
    assert 'Money +7' in text
    assert 'Unrelated cost' not in text and 'Unrelated alternative' not in text
    actual = next(iter(database.snapshot()['trigger_occurrences'].values()))
    assert actual['source'][field] != value


def test_move_result_exposes_consumed_receipt_without_extending_persisted_state(tmp_path):
    _, database, _, definition = setup(tmp_path)
    assert DecisionWarService(database).select_decision(country='A', number=1).status == 'saved'
    result = MoveService(database).progress(caps={}, expected_move=1)
    use = database.snapshot()['control_decision_history']['uses'][-1]
    assert result.applied_decision_uses == {'A': use}
    assert use['definition_id'] == definition['id'] and use['source_move'] == 1
    assert result.applied_decision_uses['A'] is not result.state['control_decision_history']['uses'][-1]
    assert 'applied_decision_uses' not in database.snapshot()
