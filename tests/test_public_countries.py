"""Public discovery shares Spirit rendering without sharing private capabilities."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
import xml.etree.ElementTree as ET

import pytest

from bot.database import Database
from bot.main import handle_menu_actions
from bot.telegram import country, public_countries as public
from test_alpha_campaign_display import context, query
from test_player_country_flows import _callbacks
from campaign_fixture import production_campaign_bytes, config, db, COUNTRY

pytestmark = [pytest.mark.anyio, pytest.mark.core]


async def press(q, callback, ctx, database):
    await public.handle(q, callback.split(':')[1:], ctx, database)


def callback(q, fragment):
    return next(cb for _, cb in _callbacks(q) if fragment in cb)


async def choose(q, ctx, database, name):
    await public.show(q, ctx, database)
    for page in range(10):
        buttons = _callbacks(q)
        match = [cb for label, cb in buttons if name in label]
        if match:
            await press(q, match[0], ctx, database)
            return
        next_page = [cb for _, cb in buttons if cb.endswith(f':page:{page + 1}')]
        assert next_page, (name, buttons)
        await press(q, next_page[0], ctx, database)


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('owns', [False, True])
async def test_public_discovery_full_greece_and_private_boundary(db, config, language, owns):
    actor = 1 if owns else 100
    if not owns:
        db.register_player(actor)
    db.set_player_language(actor, language)
    ctx, q = context(db, config), query(actor)
    before, raw = db.snapshot(), db.path.read_bytes()
    await handle_menu_actions(q, 'main', ctx, config, db)
    assert ('🌍 View Countries' if language == 'en' else '🌍 Переглянути країни',
            'menu:view_countries') in _callbacks(q)
    await handle_menu_actions(q, 'view_countries', ctx, config, db)
    seen = []
    token = callback(q, ':choose:').split(':')[1]
    for page in range(3):
        await public.show(q, ctx, db, token=token, page=page)
        seen += [cb for _, cb in _callbacks(q) if ':choose:' in cb]
    assert len(set(seen)) == len(before['countries'])
    await choose(q, ctx, db, 'Greece' if language == 'en' else 'Греція')
    buttons = _callbacks(q)
    spirits = [(label, cb) for label, cb in buttons if ':spirit:' in cb]
    assert len(spirits) == 2
    label, detail = next((label, cb) for label, cb in spirits if 'Діти Ерени' in label)
    assert '🟡' in label and ('⚪ Inactive' if language == 'en' else '⚪ Неактивний') in label
    await press(q, detail, ctx, db)
    body = q.edit_message_text.await_args.args[0]
    ET.fromstring('<root>' + body + '</root>')
    assert '+125' in body and '+20' in body
    from bot.telegram.common import get_translator
    assert get_translator(ctx, actor)('campaign_display', 'manual_heading') in body
    assert 'menu:main' in [cb for _, cb in _callbacks(q)]
    # Neither private callbacks with a public token nor private actions in the
    # public namespace can grant the private country capability.
    child = detail.split(':')[1]
    for forged in (f'countries:{child}:decisions', f'countries:{child}:pending',
                   f'countries:{child}:buy:factories', f'countries:{child}:page:0'):
        q.edit_message_text.reset_mock()
        await press(q, forged, ctx, db)
        assert not q.edit_message_text.await_count
    await country.handle_country_actions(q, [child, 'page', '0'], ctx, config, db,
                                         menu_handler=AsyncMock())
    assert not q.edit_message_text.await_count
    assert db.snapshot() == before and db.path.read_bytes() == raw


@pytest.mark.parametrize('failure', ['actor', 'message', 'chat', 'missing', 'unregistered', 'country', 'database'])
async def test_callback_identity_and_live_registration(db, config, failure, tmp_path):
    ctx, q = context(db, config), query(1)
    q.message.chat = SimpleNamespace(id=1)
    await choose(q, ctx, db, 'Greece')
    cb = callback(q, ':spirit:')
    if failure == 'actor':
        q.from_user.id = 2
    elif failure == 'message':
        q.message.message_id += 1
    elif failure == 'chat':
        q.message.chat.id = 2
    elif failure == 'missing':
        ctx.user_data.clear()
    elif failure == 'unregistered':
        db.commit(lambda s: s['players'].pop('1'))
    elif failure == 'country':
        db.delete_country(COUNTRY['greece'])
    else:
        db = Database(path=tmp_path / 'other.json', remote_mirror=None)
    before = db.snapshot()
    q.edit_message_text.reset_mock()
    await press(q, cb, ctx, db)
    assert not q.edit_message_text.await_count
    assert q.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == before


@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_live_spirits_long_html_pagination_back_and_empty(db, config, language):
    db.set_player_language(1, language)
    ctx, q = context(db, config), query(1)
    await choose(q, ctx, db, 'Greece' if language == 'en' else 'Греція')
    detail = next(cb for label, cb in _callbacks(q) if 'Діти Ерени' in label)
    sid = 'greece-spirit-02'
    description = '**<public & rules>** 🇺🇦 ' * 450
    def edit(s):
        s['spirits'][sid].update(name='Z <renamed & public>', description=description, active=True)
    db.commit(edit)
    await press(q, detail, ctx, db)
    pages = []
    while True:
        body = q.edit_message_text.await_args.args[0]
        assert '&lt;renamed &amp; public&gt;' in body and '🟢' in body and '🟡' in body
        ET.fromstring('<root>'+body+'</root>')
        assert len(body.encode('utf-16-le')) // 2 <= 4096
        assert all(len(cb.encode()) <= 64 for _, cb in _callbacks(q))
        pages.append(body)
        nxt = [cb for _, cb in _callbacks(q) if ':spirit:' in cb and cb.endswith(':'+str(len(pages)))]
        if not nxt:
            break
        await press(q, nxt[0], ctx, db)
    assert len(pages) > 1
    await press(q, callback(q, ':spirits:'), ctx, db)
    back = callback(q, ':spirits_back')
    await press(q, back, ctx, db)
    assert ':choose:' in callback(q, ':choose:')
    db.commit(lambda s: s['spirits'].pop(sid))
    q.edit_message_text.reset_mock()
    await press(q, detail, ctx, db)
    assert not q.edit_message_text.await_count
    db.commit(lambda s: s['spirits'].pop('greece-spirit-01'))
    await choose(q, ctx, db, 'Greece' if language == 'en' else 'Греція')
    assert not any(':spirit:' in cb for _, cb in _callbacks(q))


@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_routed_modes_use_current_records_and_invalidate_tokens(tmp_path, language):
    from datetime import datetime, timedelta, timezone
    from test_test_mode import _environment, _query, _route
    manager, app, contexts = _environment(tmp_path, language)
    ctx = contexts[91]
    previous = None
    for mode in ('normal', 'testing', 'showcase'):
        if mode != 'normal':
            manager.switch(app, mode=mode, actor_user_id=91)
        database = manager.active
        database.register_player(91)
        database.set_player_language(91, language)
        name = f'{mode} public sentinel'
        from bot.database import fresh_country_record
        database.create_country(name, fresh_country_record({'name': name, 'flag': '🏳️'}))
        database.commit(lambda s: s['spirits'].update({f'{mode}-public': dict(
            id=f'{mode}-public', country=name, name=f'{mode} Spirit', description=f'{mode} public rules',
            active=False, modifiers={}, revision=1)}))
        snapshots = [(d, d.snapshot(), d.path.read_bytes()) for d in
                     (manager.normal, manager.testing, manager.showcase) if d is not None]
        q = _query(date=datetime.now(timezone.utc) + timedelta(seconds=10))
        await _route(ctx, q, 'menu:view_countries')
        token = callback(q, ':choose:').split(':')[1]
        flow = ctx.user_data[public._KEY][token]
        assert set(flow['countries']) == set(database.snapshot()['countries'])
        index = flow['countries'].index(name)
        await _route(ctx, q, f'countries:{token}:choose:{index}:0')
        detail = callback(q, ':spirit:')
        await _route(ctx, q, detail)
        assert f'{mode} public rules' in q.edit_message_text.await_args.args[0]
        if previous:
            q.edit_message_text.reset_mock()
            await _route(ctx, q, previous)
            assert not q.edit_message_text.await_count
        previous = detail
        for d, snapshot, raw in snapshots:
            assert d.snapshot() == snapshot and d.path.read_bytes() == raw


@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_public_projection_excludes_private_fields(db, config, language, monkeypatch):
    db.set_player_language(1, language)
    def contaminate(state):
        record = state['countries'][COUNTRY['greece']]
        record['resources']['money'] = 987654321
        record['extra_resources']['PRIVATE_BALANCE'] = 876543210
        record['description'] = 'PRIVATE_OVERVIEW'
        record['goal'] = 'PRIVATE_GOAL'
        state['control_decisions'][COUNTRY['greece']][0]['name'] = 'PRIVATE_DECISION'
    db.commit(contaminate)
    monkeypatch.setattr(country, 'describe_country', lambda *a, **k: pytest.fail('private overview used'))
    monkeypatch.setattr(country, 'show_country_view', AsyncMock(side_effect=AssertionError('private route used')))
    ctx, q = context(db, config), query(1)
    before, raw = db.snapshot(), db.path.read_bytes()
    await choose(q, ctx, db, 'Greece' if language == 'en' else 'Греція')
    details = [cb for _, cb in _callbacks(q) if ':spirit:' in cb]
    for cb in details:
        await press(q, cb, ctx, db)
    for call in q.edit_message_text.await_args_list:
        rendered = call.args[0] + str(call.kwargs.get('reply_markup'))
        for forbidden in ('987654321', '876543210', 'PRIVATE_BALANCE', 'PRIVATE_OVERVIEW',
                          'PRIVATE_GOAL', 'PRIVATE_DECISION', ':decisions', ':pending', ':buy:',
                          'trade:', 'controllers', 'player_id', 'sysadmin:', 'admin:'):
            assert forbidden not in rendered
    assert before == db.snapshot() and raw == db.path.read_bytes()


async def test_public_spirit_list_pagination_and_unregistered_entry(db, config):
    ctx, q = context(db, config), query(999)
    await public.show(q, ctx, db)
    assert not q.edit_message_text.await_count
    q = query(1)
    template = db.snapshot()['spirits']['greece-spirit-02']
    def add(state):
        for i in range(8):
            state['spirits'][f'public-extra-{i}'] = {
                **template, 'id': f'public-extra-{i}', 'name': f'A Spirit {i}'}
    db.commit(add)
    await choose(q, ctx, db, 'Greece')
    assert len([cb for _, cb in _callbacks(q) if ':spirit:' in cb]) == 6
    await press(q, callback(q, ':spirits:1'), ctx, db)
    details = [cb for _, cb in _callbacks(q) if ':spirit:' in cb]
    assert len(details) == 4
    await press(q, details[-1], ctx, db)
    await press(q, callback(q, ':spirits:1'), ctx, db)
    await press(q, callback(q, ':spirits:0'), ctx, db)
    assert len([cb for _, cb in _callbacks(q) if ':spirit:' in cb]) == 6
