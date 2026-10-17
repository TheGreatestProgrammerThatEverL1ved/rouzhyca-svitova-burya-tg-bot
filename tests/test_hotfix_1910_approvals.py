"""Real persisted 1910 Decisions through selection, notifications and routed inboxes."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from bot.telegram import admin_moves
from test_decision_approvals import _buttons, _context, _respond, _route
from database_upload_support import snapshot_bytes, upload_env
from test_private_chat_boundary import _update

pytestmark = pytest.mark.core
BASELINE = Path(__file__).resolve().parents[1] / 'docs/Games/Third-Svitova-Burya-1910/database.json'
GERMANY = 'Німецька імперія'
OTTOMANS = 'Османська імперія'


@pytest.fixture
def campaign(tmp_path, monkeypatch):
    for key in ('ADMIN_IDS', 'SYSADMIN_IDS'):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / 'normal.json'
    path.write_bytes(BASELINE.read_bytes())
    db = Database(path=path, remote_mirror=None)
    db.add_sysadmin(91)
    db.add_sysadmin(92)
    db.add_admin(90)
    for actor, country in ((11, GERMANY), (12, OTTOMANS)):
        db.register_player(actor)
        db.add_player_country(actor, country)
    config = BotConfig(bot_token='123:offline', admins=[], sysadmins=[],
                       enable_i18n=True, default_language='en')
    return db, config


def _consume(db, country=GERMANY, number=4, actor=11):
    before = db.snapshot()
    assert DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=actor, country=country, number=number).status == 'saved'
    move = before['global_variables']['move_number']
    result = MoveService(db).progress(caps=before['resource_caps'], expected_move=move)
    assert country in result.applied_decisions, result.failed_decisions
    record = ResolutionService(db).get(result.created_resolution_ids[0])
    assert record['source']['definition'] == next(d for d in before['control_decisions'][country]
                                                if d['number'] == number)
    assert record['source']['move'] == move and record['available_move'] == move + 1
    return record


@pytest.mark.anyio
@pytest.mark.parametrize('language,label', [('en', '⏳ Awaiting Decisions'), ('uk', '⏳ Очікують рішення')])
@pytest.mark.parametrize('option', ['accept', 'decline'])
async def test_real_1910_selection_move_notification_reload_panel_inbox_response(campaign, language, label, option):
    db, config = campaign
    db.register_player(91)
    db.set_player_language(91, language)
    before = db.snapshot()['countries'][GERMANY]['resources']
    assert DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=11, country=GERMANY, number=4).status == 'saved'
    context = _context(db, config)
    await admin_moves.perform_next_move(context, config, db, expected_move=1)
    record, = db.snapshot()['resolutions'].values()
    assert record['source']['id'] == 'germany-decision-04'
    assert not record['responses'] and record['status'] == 'pending'
    # Germany has two starting factories; no deferred chemical-weapon losses yet.
    resources = db.snapshot()['countries'][GERMANY]['resources']
    assert resources['money'] == before['money'] + 100
    assert resources['divisions'] == before['divisions'] + before['military_factories'] * 10
    sent = [call.kwargs for call in context.bot.send_message.await_args_list
            if call.kwargs.get('reply_markup') and any(
                b.callback_data == f"r:v:{record['id']}"
                for row in call.kwargs['reply_markup'].inline_keyboard for b in row)]
    assert {call['chat_id'] for call in sent} == {91, 92}
    assert any('#4' in call['text'] for call in sent)
    db = Database(path=db.path, remote_mirror=None)
    context = _context(db, config)
    panel = await _route(context, 91, 'sysadmin:panel')
    assert _buttons(panel)[0].text == label and _buttons(panel)[0].callback_data == 'r:i'
    inbox = await _route(context, 91, _buttons(panel)[0].callback_data)
    text = inbox.edit_message_text.await_args.args[0]
    assert '#4' in text and ('German Empire' if language == 'en' else GERMANY) in text
    assert ('stage 1/1' if language == 'en' else 'етап 1/1') in text
    assert ('Available now' if language == 'en' else 'Доступно зараз') in text
    assert _buttons(inbox)[-1].callback_data == 'sysadmin:panel'
    detail = await _route(context, 91, f"r:v:{record['id']}")
    response = next(b.callback_data for b in _buttons(detail) if f':{option}:' in b.callback_data)
    assert all(len(b.callback_data.encode()) <= 64 for b in _buttons(detail))
    before_response = db.snapshot()['countries'][GERMANY]['resources']
    assert db.get_player_countries(91) == []
    for unauthorized in (90, 11, 777):
        rejected = await _route(context, unauthorized, response)
        assert rejected.answer.await_args.kwargs['show_alert']
        assert db.snapshot()['resolutions'][record['id']]['status'] == 'pending'
    await _route(context, 91, response)
    final = db.snapshot()['countries'][GERMANY]['resources']
    assert final['money'] == before_response['money'] - (50 if option == 'accept' else 0)
    assert final['divisions'] == before_response['divisions'] - (30 if option == 'accept' else 0)
    resolved = db.snapshot()['resolutions'][record['id']]
    assert resolved['outcome']['status'] == ('success' if option == 'accept' else 'failure')
    assert len(resolved['responses']) == 1 and resolved['responses'][0]['actor_role'] == 'sysadmin'
    snapshot = db.snapshot()
    duplicate = await _route(context, 92, response)
    assert duplicate.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == snapshot
    restored = Database(path=db.path, remote_mirror=None)
    assert restored.snapshot() == snapshot
    assert len(uses(snapshot, country=GERMANY)) == 1


@pytest.mark.anyio
async def test_future_requests_visible_without_buttons_and_paginated_back(campaign):
    db, config = campaign
    record = _consume(db)
    service = ResolutionService(db, config=config)
    # Model a persisted future request using the same accepted source and stage.
    def populate(state):
        state['resolutions'][record['id']]['available_move'] = 3
        for number in range(8):
            copy = deepcopy(record)
            copy['id'] = f'{number + 1:032x}'
            state['resolutions'][copy['id']] = copy
    db.commit(populate)
    context = _context(db, config)
    inbox = await _route(context, 91, 'r:i:1')
    assert 'Available from move 3' in inbox.edit_message_text.await_args.args[0]
    assert any(b.callback_data == 'r:i:0' for b in _buttons(inbox))
    detail = await _route(context, 91, f"r:v:{record['id']}")
    assert not any(':accept:' in b.callback_data for b in _buttons(detail))
    assert _buttons(detail)[-1].callback_data == 'r:i:1'
    assert _respond(service, service.get(record['id']), 'accept', 91).status == 'unavailable'
    MoveService(db).progress(caps={}, expected_move=2)
    assert service.view(record['id'])['available']
    assert _respond(service, service.get(record['id']), 'accept', 91).status == 'resolved'


def test_real_1910_simultaneous_sysadmins_apply_one_outcome(campaign):
    db, config = campaign
    record = _consume(db)
    service = ResolutionService(db, config=config)
    before = db.snapshot()['countries'][GERMANY]['resources']['money']
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda pair: _respond(service, record, *pair).status,
                                 [('accept', 91), ('decline', 92)]))
    assert sorted(statuses) == ['already_resolved', 'resolved']
    persisted = Database(path=db.path, remote_mirror=None).snapshot()
    resolved = persisted['resolutions'][record['id']]
    assert len(resolved['responses']) == 1
    assert persisted['countries'][GERMANY]['resources']['money'] == before - (
        50 if resolved['outcome']['status'] == 'success' else 0)


def test_real_1910_approval_remains_pending_after_unaffordable_effect_or_save_failure(campaign, monkeypatch):
    db, config = campaign
    record = _consume(db)
    service = ResolutionService(db, config=config)
    db.commit(lambda s: s['countries'][GERMANY]['resources'].update(money=49))
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError):
        _respond(service, record, 'accept', 91)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db.commit(lambda s: s['countries'][GERMANY]['resources'].update(money=50))
    before, disk = db.snapshot(), db.path.read_bytes()
    save = db._store.save
    monkeypatch.setattr(db._store, 'save', Mock(side_effect=OSError('disk full')))
    with pytest.raises(OSError):
        _respond(service, record, 'accept', 91)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    monkeypatch.setattr(db._store, 'save', save)
    restored = Database(path=db.path, remote_mirror=None)
    assert ResolutionService(restored, config=config).list_pending()[0]['id'] == record['id']
    assert _respond(ResolutionService(restored, config=config), record, 'accept', 92).status == 'resolved'


def test_real_choice_to_sysadmin_approval_preserves_deferred_payment(campaign):
    db, config = campaign
    britain = 'Великобританія'
    db.register_player(13)
    db.add_player_country(13, britain)
    db.commit(lambda s: s['countries'][britain]['resources'].update(money=500))
    record = _consume(db, britain, 9, 13)
    service = ResolutionService(db, config=config)
    before = db.snapshot()['countries'][britain]['resources']['money']
    assert _respond(service, record, 'arab', 13).status == 'advanced'
    pending = service.get(record['id'])
    assert pending['stages'][pending['current_stage']]['kind'] == 'admin_approval'
    assert db.snapshot()['countries'][britain]['resources']['money'] == before
    assert _respond(service, pending, 'accept', 91).status == 'resolved'
    assert db.snapshot()['countries'][britain]['resources']['money'] == before - 300


@pytest.mark.parametrize('happiness', [55, 90])
@pytest.mark.parametrize('active,money,expected', [(True, 150, False), (False, 149, False),
                                                  (False, 150, True), (False, 500, True)])
def test_ottoman_11_actual_spirit_finances_manual_deactivation_reload_and_progression(
    campaign, active, money, expected, happiness,
):
    db, config = campaign
    spirit_id = 'ottomans-spirit-01'
    definition = next(d for d in db.snapshot()['control_decisions'][OTTOMANS] if d['number'] == 11)
    assert definition['id'] == 'ottomans-decision-11' and 'approval_stages' not in definition
    db.commit(lambda s: s['countries'][OTTOMANS]['resources'].update(money=money, happiness=happiness))
    SpiritService(db, config=config).set_active(actor_user_id=90, spirit_id=spirit_id,
        active=True, expected_revision=db.snapshot()['spirits'][spirit_id]['revision'])
    if not active:
        spirit = db.snapshot()['spirits'][spirit_id]
        assert SpiritService(db, config=config).set_active(actor_user_id=90, spirit_id=spirit_id,
            active=False, expected_revision=spirit['revision']).status == 'updated'
    db = Database(path=db.path, remote_mirror=None)
    service = DecisionWarService(db)
    result = service.toggle_decision_for_player(actor_user_id=12, country=OTTOMANS, number=11)
    assert result.status == ('saved' if expected else 'conditions_not_met')
    before = db.snapshot()['countries'][OTTOMANS]['resources']
    progressed = MoveService(db).progress(caps=db.snapshot()['resource_caps'], expected_move=1)
    assert (OTTOMANS in progressed.applied_decisions) == expected
    after = db.snapshot()['countries'][OTTOMANS]['resources']
    if expected:
        assert after['factories'] == before['factories'] + 2
        assert after['money'] == money - 150 + (before['factories'] + 2) * (
            100 if happiness == 90 else 50)
    assert not any(r['source']['id'] == 'ottomans-decision-11'
                   for r in db.snapshot()['resolutions'].values())
    assert db.snapshot()['spirits'][spirit_id]['active'] is active
    restored = Database(path=db.path, remote_mirror=None)
    assert restored.snapshot() == db.snapshot()
    assert restored.snapshot()['control_decisions'][OTTOMANS] == db.snapshot()['control_decisions'][OTTOMANS]


@pytest.mark.parametrize('change', ['reactivate', 'spend'])
def test_ottoman_11_rechecks_conditions_after_selection(campaign, change):
    db, config = campaign
    spirit_id = 'ottomans-spirit-01'
    db.commit(lambda s: s['countries'][OTTOMANS]['resources'].update(money=150))
    SpiritService(db, config=config).set_active(actor_user_id=90, spirit_id=spirit_id,
        active=False, expected_revision=db.snapshot()['spirits'][spirit_id]['revision'])
    assert DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=12, country=OTTOMANS, number=11).status == 'saved'
    if change == 'spend':
        db.commit(lambda s: s['countries'][OTTOMANS]['resources'].update(money=149))
    else:
        SpiritService(db, config=config).set_active(actor_user_id=90, spirit_id=spirit_id,
            active=True, expected_revision=db.snapshot()['spirits'][spirit_id]['revision'])
    db = Database(path=db.path, remote_mirror=None)
    before = db.snapshot()['countries'][OTTOMANS]['resources']['factories']
    result = MoveService(db).progress(caps=db.snapshot()['resource_caps'], expected_move=1)
    assert OTTOMANS not in result.applied_decisions
    assert not uses(db.snapshot(), country=OTTOMANS)
    assert db.snapshot()['countries'][OTTOMANS]['resources']['factories'] == before


def test_real_1910_changed_foreign_prerequisite_preserves_pending_request(campaign):
    db, config = campaign
    russia = 'Російська імперія'
    db.commit(lambda s: (s['countries'][GERMANY]['resources'].update(money=500),
                         s['countries'][russia]['resources'].update(happiness=20)))
    record = _consume(db, number=9)
    service = ResolutionService(db, config=config)
    db.commit(lambda s: s['countries'][russia]['resources'].update(happiness=30))
    before, disk = db.snapshot(), db.path.read_bytes()
    assert _respond(service, record, 'accept', 91).status == 'prerequisites_unavailable'
    assert db.snapshot() == before and db.path.read_bytes() == disk
    restored = Database(path=db.path, remote_mirror=None)
    assert ResolutionService(restored, config=config).view(record['id'])['status'] == 'pending'
    assert _respond(ResolutionService(restored, config=config), record, 'decline', 92).status == 'resolved'


# Use the composed dispatcher/ingress and actual mode manager as well as the
# focused route tests above. The fixture forbids remote discovery and I/O.
@pytest.mark.anyio
async def test_real_inbox_composed_dispatcher_mode_isolation_and_stale_message(upload_env, campaign):
    env = upload_env
    db, config = campaign
    record = _consume(db)
    env.db.replace_data(db.snapshot())
    before, disk = env.db.snapshot(), env.db.path.read_bytes()
    await env.app.process_update(_update(env.app, actor=91, callback='sysadmin:panel'))
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    assert markup.inline_keyboard[0][0].callback_data == 'r:i'
    await env.app.process_update(_update(env.app, actor=91, callback='r:i'))
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    assert any(b.callback_data == f"r:v:{record['id']}" for row in markup.inline_keyboard for b in row)
    await env.app.process_update(_update(env.app, actor=91, callback=f"r:v:{record['id']}"))
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    accept = next(b.callback_data for row in markup.inline_keyboard for b in row if ':accept:' in b.callback_data)
    # A group-origin copy never passes the ingress boundary.
    await env.app.process_update(_update(env.app, actor=91, callback=accept, chat_type='group'))
    assert env.db.snapshot() == before
    stale_update = _update(env.app, actor=91, callback=accept)
    # Arrange a previous-generation message before switching the active database.
    object.__setattr__(stale_update.callback_query.message, 'date', datetime.now(timezone.utc) - timedelta(seconds=5))
    env.manager.switch(env.app, mode='testing', actor_user_id=91)
    testing = env.manager.active
    test_before = testing.snapshot()
    await env.app.process_update(stale_update)
    assert testing.snapshot() == test_before
    await env.app.process_update(_update(env.app, actor=91, callback=accept))
    assert testing.snapshot() == test_before
    assert env.db.snapshot() == before and env.db.path.read_bytes() == disk
    env.manager.switch(env.app, mode='normal', actor_user_id=91)
    await env.app.process_update(stale_update)
    assert env.db.snapshot() == before
    await env.app.process_update(_update(env.app, actor=91, callback=accept))
    assert env.db.snapshot()['resolutions'][record['id']]['status'] == 'resolved'
    assert testing.snapshot() == test_before


def test_existing_initialized_normal_1910_snapshot_gets_recurring_bonus_and_retains_request(campaign):
    db, config = campaign
    record = _consume(db)
    db.commit(lambda s: s['countries'][GERMANY]['resources'].update(happiness=100))
    before, disk = db.snapshot(), db.path.read_bytes()
    assert before['campaign_bootstrap_receipt'] and not before['campaign_modifiers']
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    MoveService(db).progress(caps=before['resource_caps'], expected_move=2)
    after = db.snapshot()
    assert after['countries'][GERMANY]['resources']['money'] == before['countries'][GERMANY]['resources']['money'] + 200
    for field in ('players', 'control_decisions', 'control_decision_history', 'campaign_bootstrap_receipt'):
        assert after[field] == before[field]
    assert after['resolutions'][record['id']] == before['resolutions'][record['id']]
    assert ResolutionService(db, config=config).view(record['id'])['available']
    persisted = db.path.read_bytes()
    restored = Database(path=db.path, remote_mirror=None)
    assert restored.snapshot() == after and restored.path.read_bytes() == persisted
