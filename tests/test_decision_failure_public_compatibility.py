"""Public messages frozen from da1a5f3 before G5; private feedback is separate."""
import asyncio
import json
from pathlib import Path

import pytest

from bot.application import DecisionWarService, TriggerService
from bot.telegram import admin_moves
from capability_test_support import make_world, own, telegram_context, effect

pytestmark = pytest.mark.core
CASES = ['success', 'local', 'foreign', 'payment', 'branch', 'approval', 'target',
         'scheduling', 'unselected', 'pending']


def public_world(path, case, language):
    db, config = make_world(path)
    own(db)
    db.register_player(33)  # Existing public audience includes unassigned players.
    for actor in (11, 22, 33):
        db.set_player_language(actor, language)
    definition = db.upsert_control_decision('Alpha', {
        'number': 4, 'name': 'Chosen <Decision> & example', 'description': 'Public description',
        'effects': [effect('money', 5)]})
    if case != 'unselected':
        assert DecisionWarService(db).select_decision(country='Alpha', number=4).status == 'saved'
    if case in {'local', 'foreign'}:
        db.upsert_control_decision('Alpha', {**definition,
            'conditions': ['money > 9999' if case == 'local' else 'Beta.money > 9999']})
    elif case == 'payment':
        db.upsert_control_decision('Alpha', {**definition,
            'effects': [effect('steel', -101, clamp_at_zero=False), effect('money', 5)]})
    elif case in {'branch', 'approval', 'target'}:
        broken = {'branch': {'player_branch': {'options': []}},
                  'approval': {'approval_stages': [{'id': 'approve', 'kind': 'country_approval',
                      'country': 'Missing', 'accept_effects': [], 'decline_effects': []}]},
                  'target': {'target_slots': []}}[case]
        # Simulate an unavailable persisted definition without normalizing it away.
        db.commit(lambda s: s['control_decisions']['Alpha'][0].update(broken))
    elif case == 'pending':
        db.upsert_control_decision('Alpha', {**definition, 'player_branch': {'options': [
            {'id': 'yes', 'label': 'Continue', 'effects': [effect('money', 3)]},
            {'id': 'no', 'label': 'Skip', 'effects': []}]}})
    elif case == 'scheduling':
        candidate = {'name': 'Follow-up', 'enabled': True,
            'source': {'kind': 'decision_used', 'country': 'Alpha', 'decision_id': definition['id']},
            'delay_moves': 1, 'conditions': [],
            'action': {'kind': 'effects', 'effects': [effect('money', 3)]}}
        assert TriggerService(db).save(actor_user_id=100, candidate=candidate).status == 'created'
        db.commit(lambda s: s.update(trigger_occurrences=['unavailable']))
    return db, config


def public_messages(ctx):
    return [call.kwargs for call in ctx.bot.send_message.await_args_list
            if ' · Part ' in call.kwargs['text'] or ' · Частина ' in call.kwargs['text']]


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('case', CASES)
def test_public_output_matches_pre_g5(tmp_path, case, language):
    db, config = public_world(tmp_path / 'public.json', case, language)
    ctx = telegram_context(db, config)
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    expected = json.loads((Path(__file__).parent / 'data/g5_public_move_broadcasts.json').read_text())
    actual = sorted(public_messages(ctx), key=lambda message: message['chat_id'])
    assert actual == expected[f'{case}:{language}']
    assert {message['chat_id'] for message in actual} == {11, 22, 33}
