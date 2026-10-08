"""Optional manual instructions must not invalidate recovered game mechanics."""
import asyncio
from copy import deepcopy
import json

import pytest

from bot.application import DecisionWarService
from bot.application.spirits import SpiritService
from bot.config import BotConfig
from bot.database import Database, initialise_from_config
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.spirits import spirit_from_state
from bot.domain.manual_actions import parse_manual_action
from bot.player_presentation import manual_action_html, manual_marker
from bot.telegram import admin_moves, country, decisions, resolutions
from bot.telegram.admin_router import handle_admin_actions
from test_alpha_campaign_display import context, query
from test_production_1910 import payload


INVALID = [
    pytest.param('broken <instructions>', id='string'),
    pytest.param(['uk: broken', 'en: broken'], id='list'),
    pytest.param(True, id='boolean'),
    pytest.param({'uk': 'Лише українська'}, id='missing-language'),
    pytest.param({'uk': 'Текст', 'en': ['nested']}, id='non-string-text'),
    pytest.param({'uk': ' \n ', 'en': 'Text'}, id='blank-text'),
    pytest.param({'uk': 'Текст', 'en': 'Text', 'de': 'Text'}, id='extra-language'),
    pytest.param({'uk': 'Текст', 'en': 'x' * 2001}, id='oversized-text'),
]
MANUAL = {'uk': '  Звітуйте <вибір>.\n ', 'en': '  Report <choice>.\n '}


@pytest.fixture
def game(tmp_path):
    config = BotConfig(bot_token='offline-test', admins=[90], enable_i18n=True)
    db = Database(path=tmp_path / 'game.json', remote_mirror=None)
    db.add_admin(90)
    db.create_country('A', {'resources': {'money': 100, 'happiness': 50,
                                         'factories': 1, 'oil': 0}})
    db.register_player(1)
    db.add_player_country(1, 'A')
    db.upsert_control_decision('A', {
        'number': 1, 'name': 'Recovered Decision', 'description': 'Decision narrative',
        'max_uses': 0, 'conditions': ['money >= 0'], 'resource_changes': {'money': 3},
        'effects': [{'type': 'add_resource', 'target': 'acting', 'resource': 'happiness', 'value': 4}],
        'player_branch': {'options': [
            {'id': 'yes', 'label': {'en': 'Yes', 'uk': 'Так'}, 'effects': [
                {'type': 'add_resource', 'target': 'acting', 'resource': 'oil', 'value': 5}]},
            {'id': 'no', 'label': {'en': 'No', 'uk': 'Ні'}, 'effects': []}]},
        'manual_action': MANUAL,
    })
    result = SpiritService(db, config=config).save(actor_user_id=90, candidate={
        'id': 'spirit', 'country': 'A', 'name': 'Recovered Spirit',
        'description': 'Spirit narrative', 'active': True,
        'modifiers': {'factory_production': 2}, 'manual_action': MANUAL,
    })
    assert result.status == 'created'
    return config, db


def write_snapshot(db, state):
    db.path.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')


def reload(db):
    return Database(path=db.path, remote_mirror=None)


def callbacks(q):
    return [button.callback_data
            for row in q.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
            for button in row]


@pytest.mark.parametrize('bad', INVALID)
@pytest.mark.parametrize('language', ['en', 'uk'])
def test_persisted_metadata_recovery_preserves_parent_and_all_workflows(game, bad, language):
    config, db = game
    db.set_player_language(1, language)
    expected = db.snapshot()
    corrupted = deepcopy(expected)
    corrupted['control_decisions']['A'][0]['manual_action'] = deepcopy(bad)
    corrupted['spirits']['spirit']['manual_action'] = deepcopy(bad)
    write_snapshot(db, corrupted)
    recovered = reload(db)
    expected['control_decisions']['A'][0].pop('manual_action')
    expected['spirits']['spirit'].pop('manual_action')
    # Compare the whole state, including identities, revisions, effects and facts.
    assert recovered.snapshot() == expected
    assert json.loads(recovered.path.read_text()) == expected
    assert reload(recovered).snapshot() == expected
    imported = Database(path=db.path.parent / 'imported.json', remote_mirror=None)
    imported.replace_data(corrupted)
    assert reload(imported).snapshot() == expected
    assert spirit_from_state(expected, 'spirit') == expected['spirits']['spirit']
    assert resolve_effective_modifiers(expected, 'A')['factory_production'] == 2

    ctx, q = context(recovered, config), query(1)
    tr = ctx.application.bot_data['i18n'].get_translator(language)
    assert manual_action_html({'manual_action': bad}, language, tr) == ''
    assert manual_marker({'manual_action': bad}) == ''
    asyncio.run(decisions.show_country_decisions(q, ctx, config, recovered,
        country_view=None, country_name='A', flow_token='flow'))
    assert 'Recovered Decision' in q.edit_message_text.await_args.args[0]
    button = next(button for row in q.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                  for button in row if ':decision_select:1:' in button.callback_data)
    assert '🟡' not in button.text
    asyncio.run(country.show_country_view(q, ctx, config, recovered, country_name='A'))
    assert 'Recovered Spirit' in q.edit_message_text.await_args.args[0]
    token = next(value for value in callbacks(q) if ':spirits:' in value).split(':')[1]
    asyncio.run(country._show_spirit_list(q, ctx, recovered, 'A', token))
    assert '🟡' not in q.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard[0][0].text
    asyncio.run(country._show_spirit_detail(q, ctx, recovered, 'A', token, 0, 0))
    assert 'Spirit narrative' in q.edit_message_text.await_args.args[0]
    assert '×2' in q.edit_message_text.await_args.args[0]
    assert '🟡' not in q.edit_message_text.await_args.args[0]

    ctx.user_data['admin_state'] = {'flow': 'control_decisions', 'country': 'A'}
    admin = query(90)
    asyncio.run(handle_admin_actions(admin, 'control_decisions:edit:1', ctx, config, recovered))
    assert 'Recovered Decision' in admin.edit_message_text.await_args.args[0]
    asyncio.run(handle_admin_actions(admin, 'spirits:list', ctx, config, recovered))
    select = next(value for value in callbacks(admin) if ':list:select:' in value)
    asyncio.run(handle_admin_actions(admin, select.removeprefix('admin:'), ctx, config, recovered))
    assert 'Recovered Spirit' in admin.edit_message_text.await_args.args[0]

    assert DecisionWarService(recovered).select_decision(country='A', number=1).status == 'saved'
    asyncio.run(admin_moves.perform_next_move(ctx, config, recovered, expected_move=1))
    public = '\n'.join(call.kwargs['text'] for call in ctx.bot.send_message.await_args_list)
    assert 'Recovered Decision' in public and 'Decision narrative' in public
    assert ('Yes' if language == 'en' else 'Так') in public
    assert '+3' not in public and '+4' not in public
    assert '🟡' not in public
    after = recovered.snapshot()
    assert after['countries']['A']['resources']['happiness'] == 54
    # The Spirit still applies production as well as remaining visible.
    assert after['countries']['A']['resources']['money'] == 203
    request = next(iter(after['resolutions'].values()))
    assert request['source']['definition'] == expected['control_decisions']['A'][0]

    # Recovery must preserve accepted snapshots verbatim, including bad metadata.
    request['source']['definition']['manual_action'] = deepcopy(bad)
    write_snapshot(recovered, after)
    recovered = reload(recovered)
    assert recovered.snapshot()['resolutions'][request['id']] == request
    ctx = context(recovered, config)
    asyncio.run(resolutions.show_detail(q, ctx, config, recovered, request['id']))
    assert 'Recovered Decision' in q.edit_message_text.await_args.args[0]
    assert '🟡' not in q.edit_message_text.await_args.args[0]
    asyncio.run(resolutions.handle_actions(q, ['p', request['id'], 'yes',
        str(request['revision']), str(request['stage_revision']), 'choice'], ctx, config, recovered))
    resolved = recovered.snapshot()
    assert resolved['resolutions'][request['id']]['status'] == 'resolved'
    assert resolved['resolutions'][request['id']]['source'] == request['source']
    assert resolved['countries']['A']['resources']['oil'] == 5
    assert ctx.bot.send_message.await_count > 0
    assert reload(recovered).snapshot() == resolved


def test_valid_manual_text_round_trips_verbatim_in_definitions_and_snapshots(game):
    config, db = game
    assert db.snapshot()['control_decisions']['A'][0]['manual_action'] == MANUAL
    assert db.snapshot()['spirits']['spirit']['manual_action'] == MANUAL
    assert reload(db).snapshot() == db.snapshot()
    assert DecisionWarService(db).select_decision(country='A', number=1).status == 'saved'
    asyncio.run(admin_moves.perform_next_move(context(db, config), config, db, expected_move=1))
    state = db.snapshot()
    assert next(iter(state['resolutions'].values()))['source']['definition']['manual_action'] == MANUAL
    assert reload(db).snapshot() == state
    tr = context(db, config).application.bot_data['i18n'].get_translator('en')
    assert 'Report &lt;choice&gt;.' in manual_action_html({'manual_action': MANUAL}, 'en', tr)
    assert manual_marker({'manual_action': MANUAL}) == ' 🟡'
    assert parse_manual_action('uk:  Звіт\n друга лінія \n\nen: Report\n second line \n') == {
        'uk': 'Звіт\n друга лінія', 'en': 'Report\n second line'}


@pytest.mark.parametrize('bad', INVALID)
def test_invalid_authored_metadata_is_rejected_atomically(game, bad):
    config, db = game
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError, match='manual_action'):
        db.upsert_control_decision('A', {'number': 1, 'manual_action': bad})
    candidate = {**before['spirits']['spirit'], 'manual_action': bad}
    with pytest.raises(ValueError, match='manual_action'):
        SpiritService(db, config=config).save(actor_user_id=90, candidate=candidate,
                                              expected_revision=candidate['revision'])
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize('bad', INVALID)
@pytest.mark.parametrize('kind', ['decision', 'spirit'])
def test_invalid_production_bootstrap_metadata_has_zero_writes(tmp_path, monkeypatch, bad, kind):
    data = payload()
    bundle = data['campaign_bootstrap']
    if kind == 'decision':
        record = next(iter(bundle['control_decisions'].values()))[0]
    else:
        record = next(iter(bundle['spirits'].values()))
    record['manual_action'] = bad
    config = BotConfig(bot_token='offline-test', **data)
    db = Database(path=tmp_path / 'fresh.json', remote_mirror=None)
    db.commit(lambda state: None)
    before, disk = db.snapshot(), db.path.read_bytes()
    writes = []
    monkeypatch.setattr(db._store, 'save', lambda state: writes.append(state))
    with pytest.raises(ValueError, match='manual_action'):
        initialise_from_config(config, db)
    assert writes == []
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert 'campaign_bootstrap_receipt' not in before
