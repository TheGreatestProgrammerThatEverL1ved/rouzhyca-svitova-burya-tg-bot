"""G18 operator navigation, reviewed ownership and runtime identity fences."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import escape
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application.ownership import OwnershipService, assignment_state
from bot.database import Database
from bot.keyboards import SYSADMIN_GROUPS
from bot.telegram.country_hub import ACTIONS, LABELS
from bot.telegram.common import get_translator
from bot.telegram.sysadmin_router import handle_sysadmin_actions
from test_admin_multi_country_assignment import _setup, _country_callback, _player_callback
from test_test_mode import _environment, _query, _route

pytestmark = [pytest.mark.core, pytest.mark.anyio]


def buttons(query):
    call = query.edit_message_text.await_args
    text = call.args[0] if call.args else call.kwargs['text']
    assert len(text.encode('utf-16-le')) // 2 <= 4096
    result = [b for row in call.kwargs['reply_markup'].inline_keyboard for b in row]
    assert all(len(b.callback_data.encode()) <= 64 for b in result)
    return result


def callback(query, fragment):
    return next(b.callback_data for b in buttons(query) if fragment in b.callback_data)


def label_callback(query, label):
    return next(b.callback_data for b in buttons(query) if b.text == label)


def tr(context, lang='en'):
    return context.application.bot_data['i18n'].get_translator(lang)


def unchanged(db, snapshot, disk):
    assert db.snapshot() == snapshot
    assert db.path.read_bytes() == disk


async def choose_country(context, query, country):
    await _route(context, query, 'admin:country_hub')
    await _route(context, query, label_callback(query, country))


async def preview(context, query, country='C', mode='add'):
    await _route(context, query, 'admin:add_player')
    await _route(context, query, 'admin:' + _country_callback(query, country))
    await _route(context, query, 'admin:' + _player_callback(query, 1))
    await _route(context, query, callback(query, ':action:' + mode + ':'))
    return callback(query, ':action:confirm:')


@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_sysadmin_purpose_groups_preserve_all_leaves_and_back(tmp_path, language):
    config, db, context, query, _ = _setup(tmp_path)
    db.add_sysadmin(100)
    db.register_player(100, 'Operator')
    db.set_player_language(100, language)
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, 'sysadmin:panel')
    root = buttons(query)
    assert root[0].callback_data == 'r:i'
    assert [b.callback_data for b in root[1:-1]] == ['sysadmin:group:' + g for g in SYSADMIN_GROUPS]
    for group, actions in SYSADMIN_GROUPS.items():
        await _route(context, query, 'sysadmin:group:' + group)
        assert [b.callback_data for b in buttons(query)[:-1]] == ['sysadmin:' + a for a in actions]
        assert query.edit_message_text.await_args.args[0].startswith(tr(context, language)('sysadmin_panel', 'group_' + group))
        await _route(context, query, 'sysadmin:panel')
        assert buttons(query) == root
    await _route(context, query, 'sysadmin:group:missing')
    assert query.answer.await_args.kwargs['show_alert']
    unchanged(db, before, disk)
    query.from_user.id = 999
    await handle_sysadmin_actions(query, 'group:access', context, config, db)
    unchanged(db, before, disk)
    assert 'reply_markup' not in query.edit_message_text.await_args.kwargs


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('country_count', [0, 1, 3])
@pytest.mark.parametrize('controller_count', [0, 1, 4])
async def test_hub_country_and_controller_cardinalities_and_back(tmp_path, language, country_count, controller_count):
    config, db, context, query, _ = _setup(tmp_path)
    db.register_player(100, 'Operator')
    db.set_player_language(100, language)
    db.unassign_player(1)
    for name in ('A', 'B', 'C')[country_count:]:
        db.delete_country(name)
    if country_count:
        for uid in range(1, controller_count + 1):
            db.register_player(uid, f'Controller {uid}')
            db.add_player_country(uid, 'A')
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, 'admin:country_hub')
    root = buttons(query)
    assert len(root) == country_count + 1
    if country_count:
        await _route(context, query, label_callback(query, 'A'))
        text = query.edit_message_text.await_args.args[0]
        assert tr(context, language)('country_hub', 'controllers') in text
        for uid in range(1, controller_count + 1):
            assert f'Controller {uid}' in text
        if not controller_count:
            assert tr(context, language)('country_hub', 'no_controllers') in text
        await _route(context, query, label_callback(query, tr(context, language)('country_hub', 'help')))
        assert tr(context, language)('country_hub', 'help_text') in query.edit_message_text.await_args.args[0]
        await _route(context, query, label_callback(query, tr(context, language)('general', 'back')))
        assert [b.text for b in buttons(query)] == [b.text for b in root]
    unchanged(db, before, disk)


@pytest.mark.parametrize('action', ACTIONS)
async def test_hub_opens_existing_form_with_exact_country(tmp_path, action):
    config, db, context, query, _ = _setup(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    await choose_country(context, query, 'B')
    await _route(context, query, label_callback(query, tr(context)('admin_panel', LABELS[action])))
    state = context.user_data['admin_state']
    if action == 'resource_caps':
        assert state['flow'] == 'country_resource_caps'
        assert any(a.get('country') == 'B' for a in state['country_cap_tokens'].values())
    else:
        assert state['flow'] == action
        assert state['country'] == 'B'
    buttons(query)
    unchanged(db, before, disk)


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('owned', [[], ['A'], ['A', 'B']])
@pytest.mark.parametrize('target', ['A', 'C'])
@pytest.mark.parametrize('mode', ['add', 'replace'])
async def test_assignment_review_diff_help_back_confirm_reload(tmp_path, language, owned, target, mode):
    config, db, context, query, path = _setup(tmp_path)
    db.replace_player_countries(1, owned)
    db.register_player(100, 'Operator')
    db.set_player_language(100, language)
    before, disk = db.snapshot(), db.path.read_bytes()
    confirm = await preview(context, query, target, mode)
    after = sorted(set(owned) | {target}) if mode == 'add' else [target]
    text = query.edit_message_text.await_args.args[0]
    translator = tr(context, language)
    for key, values in [('before', owned), ('after', after),
                        ('gained', [c for c in after if c not in owned]),
                        ('retained', [c for c in after if c in owned]),
                        ('removed', [c for c in owned if c not in after])]:
        names = ', '.join(values) or translator('general', 'none')
        assert translator('admin_assign_player', 'preview_' + key, countries=names) in text
    unchanged(db, before, disk)
    await _route(context, query, callback(query, ':action:help:'))
    assert translator('admin_assign_player', 'preview_help') in query.edit_message_text.await_args.args[0]
    await _route(context, query, callback(query, ':action:back:'))
    assert context.user_data['admin_state']['selected_player'] == 1
    assert context.user_data['admin_state']['country'] == target
    await _route(context, query, confirm)  # The prior confirmation was invalidated by Back.
    unchanged(db, before, disk)
    await _route(context, query, callback(query, ':action:' + mode + ':'))
    confirm = callback(query, ':action:confirm:')
    await _route(context, query, confirm)
    assert db.get_player_countries(1) == after
    saved, saved_disk = db.snapshot(), path.read_bytes()
    await _route(context, query, confirm)
    unchanged(db, saved, saved_disk)
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == after


@pytest.mark.parametrize('change', ['country', 'player', 'roster', 'permission', 'other_db', 'mode', 'new_flow'])
async def test_review_rejects_changed_identity_authority_and_state(tmp_path, change):
    config, db, context, query, _ = _setup(tmp_path)
    confirm = await preview(context, query)
    if change == 'country':
        db.delete_country('C')
    elif change == 'player':
        db.replace_player_countries(1, ['B'])
    elif change == 'roster':
        db.register_player(2, 'New controller')
        db.add_player_country(2, 'C')
    elif change == 'permission':
        config.admins.clear()
    elif change == 'other_db':
        context.application.bot_data['db'] = Database(path=tmp_path / 'other.json', remote_mirror=None)
    elif change == 'mode':
        db.database_mode = 'testing'
    else:
        await _route(context, query, 'admin:add_player')
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, confirm)
    unchanged(db, before, disk)


@pytest.mark.parametrize('stage', ['country', 'detail', 'controller'])
async def test_hub_rejects_old_selector_and_roster_actions(tmp_path, stage):
    config, db, context, query, _ = _setup(tmp_path)
    await _route(context, query, 'admin:country_hub')
    old = label_callback(query, 'A')
    if stage != 'country':
        await _route(context, query, old)
        old = label_callback(query, tr(context)('admin_panel', 'add_player'))
        if stage == 'controller':
            await _route(context, query, label_callback(query, tr(context)('admin_panel', 'remove_player')))
            old = label_callback(query, 'Player')
    db.register_player(2, 'Concurrent controller')
    db.add_player_country(2, 'A')
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, old)
    assert query.answer.await_args.kwargs['show_alert']
    unchanged(db, before, disk)


async def test_hub_controller_removal_preserves_other_controllers_and_rejects_race(tmp_path):
    config, db, context, query, path = _setup(tmp_path)
    db.register_player(2, 'Other')
    db.add_player_country(2, 'A')
    await choose_country(context, query, 'A')
    await _route(context, query, label_callback(query, tr(context)('admin_panel', 'remove_player')))
    await _route(context, query, label_callback(query, 'Player'))
    remove = callback(query, ':one:0:')
    db.add_player_country(1, 'B')
    before, disk = db.snapshot(), path.read_bytes()
    await _route(context, query, remove)
    unchanged(db, before, disk)
    await choose_country(context, query, 'A')
    await _route(context, query, label_callback(query, tr(context)('admin_panel', 'remove_player')))
    await _route(context, query, label_callback(query, 'Player'))
    await _route(context, query, callback(query, ':one:0:'))
    assert db.get_player_countries(1) == ['B']
    assert db.get_player_countries(2) == ['A']
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ['B']


async def test_confirmation_atomic_failure_and_retry(tmp_path, monkeypatch):
    config, db, context, query, path = _setup(tmp_path)
    confirm = await preview(context, query)
    before, disk = db.snapshot(), path.read_bytes()
    write = db._write
    monkeypatch.setattr(db, '_write', lambda *a, **kw: (_ for _ in ()).throw(OSError('disk full')))
    await _route(context, query, confirm)
    unchanged(db, before, disk)
    assert query.answer.await_args.kwargs['show_alert']
    assert len(query.answer.await_args.args[0]) <= 200
    retry = callback(query, ':action:confirm:')
    assert retry != confirm
    monkeypatch.setattr(db, '_write', write)
    await _route(context, query, retry)
    assert db.get_player_countries(1) == ['A', 'C']
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ['A', 'C']


@pytest.mark.parametrize('change', ['ownership', 'authority', 'cancel', 'back', 'duplicate'])
async def test_confirmation_revalidates_after_async_chat_lookup(tmp_path, change):
    config, db, context, query, _ = _setup(tmp_path)
    confirm = await preview(context, query)
    started, release = asyncio.Event(), asyncio.Event()
    async def chat(*args):
        started.set()
        await release.wait()
        return SimpleNamespace(full_name='Player')
    context.bot.get_chat = chat
    pending = asyncio.create_task(_route(context, query, confirm))
    await started.wait()
    if change == 'ownership':
        db.add_player_country(1, 'B')
    elif change == 'authority':
        config.admins.clear()
    elif change in {'cancel', 'back'}:
        await _route(context, query, callback(query, ':action:' + change + ':'))
    else:
        second = asyncio.create_task(_route(context, query, confirm))
        await asyncio.sleep(0)
    before, disk = db.snapshot(), db.path.read_bytes()
    release.set()
    await pending
    if change == 'duplicate':
        await second
        assert db.get_player_countries(1) == ['A', 'C']
    else:
        unchanged(db, before, disk)


@pytest.mark.parametrize('mode', ['add', 'replace'])
async def test_two_reviewed_ownership_commits_compare_inside_lock(tmp_path, mode):
    config, db, context, query, _ = _setup(tmp_path)
    expected = assignment_state(db.snapshot(), 1, 'C')
    barrier = Barrier(3)
    service = OwnershipService(db, can_manage=lambda actor: True)
    def assign():
        barrier.wait()
        if mode == 'add':
            return service.assign_one(actor_id=100, user_id=1, country='C', expected=expected)
        return service.replace_all(actor_id=100, user_id=1, countries=['C'], expected=expected)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(assign) for _ in range(2)]
        barrier.wait()
        results = [task.result().status for task in tasks]
    assert sorted(results) == sorted(['assigned' if mode == 'add' else 'replaced', 'stale'])
    assert db.get_player_countries(1) == (['A', 'C'] if mode == 'add' else ['C'])


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('mode', ['normal', 'testing', 'showcase'])
async def test_hub_and_review_use_only_active_database(tmp_path, language, mode):
    manager, app, contexts = _environment(tmp_path, language)
    context, query = contexts[91], _query()
    for warm in ('testing', 'showcase', mode):
        if manager.mode != warm:
            manager.switch(app, mode=warm, actor_user_id=91)
    db = manager.active
    for country in ('A', 'B', 'C'):
        db.create_country(country, {'name': country, 'players': [], 'resources': {'money': 10}})
    db.register_player(1, 'Player')
    db.add_player_country(1, 'A')
    db.register_player(91)
    db.set_player_language(91, language)
    context.bot.get_chat = AsyncMock(return_value=SimpleNamespace(full_name='Player'))
    inactive = {name: (candidate, candidate.snapshot(), candidate.path.read_bytes())
                for name in ('normal', 'testing', 'showcase')
                if (candidate := getattr(manager, name, None)) is not None and candidate is not db}
    await choose_country(context, query, 'B')
    await _route(context, query, label_callback(query, tr(context, language)('admin_panel', 'add_player')))
    await _route(context, query, 'admin:' + _player_callback(query, 1))
    await _route(context, query, callback(query, ':action:add:'))
    await _route(context, query, callback(query, ':action:confirm:'))
    assert db.get_player_countries(1) == ['A', 'B']
    assert Database(path=db.path, remote_mirror=None).get_player_countries(1) == ['A', 'B']
    for candidate, snapshot, disk in inactive.values():
        unchanged(candidate, snapshot, disk)


@pytest.mark.parametrize('source,target', [(a, b) for a in ('normal', 'testing', 'showcase')
                                            for b in ('normal', 'testing', 'showcase') if a != b])
@pytest.mark.parametrize('stage', ['hub_list', 'hub_detail', 'player', 'confirm', 'manual'])
async def test_every_mode_transition_invalidates_old_selection(tmp_path, source, target, stage):
    manager, app, contexts = _environment(tmp_path)
    context, query = contexts[91], _query()
    if source != 'normal':
        manager.switch(app, mode=source, actor_user_id=91)
    db = manager.active
    for country in ('A', 'B', 'C'):
        db.create_country(country, {'name': country, 'players': []})
    db.register_player(1, 'Player')
    db.add_player_country(1, 'A')
    if stage.startswith('hub'):
        await _route(context, query, 'admin:country_hub')
        old = label_callback(query, 'A')
        if stage == 'hub_detail':
            await _route(context, query, old)
            old = label_callback(query, get_translator(context, 91)('admin_panel', 'add_player'))
    else:
        confirm = await preview(context, query)
        if stage == 'confirm':
            old = confirm
        else:
            await _route(context, query, callback(query, ':action:back:'))
            await _route(context, query, callback(query, ':action:back:'))
            if stage == 'player':
                old = 'admin:' + _player_callback(query, 1)
            else:
                manual = callback(query, ':manual')
                await _route(context, query, manual)
                old = manual
    before, disk = db.snapshot(), db.path.read_bytes()
    manager.switch(app, mode=target, actor_user_id=91)
    active_before, active_disk = manager.active.snapshot(), manager.active.path.read_bytes()
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=2)
    await _route(context, query, old)
    if stage == 'manual':
        from bot.telegram.admin_countries import _apply_player_assignment
        message = SimpleNamespace(from_user=query.from_user, reply_text=AsyncMock())
        await _apply_player_assignment(context, app.bot_data['config'], manager.active, 1, message)
    unchanged(db, before, disk)
    unchanged(manager.active, active_before, active_disk)
    assert context.user_data.get('admin_state', {}).get('selected_player') is None


@pytest.mark.parametrize('point', ['action', 'confirm'])
async def test_cancel_discards_only_uncommitted_ownership_selection(tmp_path, point):
    config, db, context, query, _ = _setup(tmp_path)
    await preview(context, query)
    if point == 'action':
        await _route(context, query, callback(query, ':action:back:'))
    cancel = callback(query, ':action:cancel:')
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, cancel)
    assert not context.user_data.get('admin_state')
    await _route(context, query, cancel)
    unchanged(db, before, disk)


async def test_hub_list_pages_old_tokens_and_long_unicode_preview_pages(tmp_path):
    config, db, context, query, _ = _setup(tmp_path)
    # Country names remain stable opaque selection values; callbacks contain tokens.
    long_names = [f'{i:02d} <&' + '🌍' * 120 for i in range(18)]
    for name in long_names:
        db.create_country(name, {'name': name, 'players': [], 'resources': {}})
    db.replace_player_countries(1, long_names)
    db.register_player(2, '<Controller & ' + '🙂' * 900 + '>')
    db.add_player_country(2, 'C')
    await _route(context, query, 'admin:country_hub')
    old = buttons(query)[0].callback_data
    await _route(context, query, label_callback(query, '2'))
    await _route(context, query, old)
    assert query.answer.await_args.kwargs['show_alert']
    await _route(context, query, 'admin:country_hub')
    await _route(context, query, label_callback(query, '2'))
    await _route(context, query, label_callback(query, '3'))
    await _route(context, query, label_callback(query, 'C'))
    pages = [query.edit_message_text.await_args.args[0]]
    while any(b.text == str(len(pages) + 1) for b in buttons(query)):
        await _route(context, query, label_callback(query, str(len(pages) + 1)))
        pages.append(query.edit_message_text.await_args.args[0])
    assert len(pages) > 1
    assert '&lt;Controller &amp;' in ''.join(pages)
    await _route(context, query, 'admin:add_player')
    await _route(context, query, 'admin:add_player:country:page:2')
    await _route(context, query, 'admin:' + _country_callback(query, 'C'))
    await _route(context, query, 'admin:' + _player_callback(query, 1))
    await _route(context, query, callback(query, ':action:replace:'))
    confirm = callback(query, ':action:confirm:')
    first = query.edit_message_text.await_args.args[0]
    assert ':action:confirm:' in confirm
    pages = [first]
    page = 1
    while any(f':page_{page}:' in b.callback_data for b in buttons(query)):
        await _route(context, query, callback(query, f':page_{page}:'))
        pages.append(query.edit_message_text.await_args.args[0])
        page += 1
    assert len(pages) > 2
    assert escape(long_names[-1]) in ''.join(pages)
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, callback(query, ':action:cancel:'))
    unchanged(db, before, disk)


async def test_atomic_guard_rechecks_authority_in_commit(tmp_path, monkeypatch):
    config, db, context, query, _ = _setup(tmp_path)
    confirm = await preview(context, query)
    before, disk = db.snapshot(), db.path.read_bytes()
    update = db.update
    def revoke_then_update(mutator, **kwargs):
        config.admins.clear()
        return update(mutator, **kwargs)
    monkeypatch.setattr(db, 'update', revoke_then_update)
    await _route(context, query, confirm)
    unchanged(db, before, disk)


async def test_postcommit_notification_failure_does_not_claim_rollback(tmp_path, monkeypatch):
    from bot.telegram import admin_countries
    config, db, context, query, path = _setup(tmp_path)
    confirm = await preview(context, query)
    monkeypatch.setattr(admin_countries, '_refresh_player_trade_notifications',
                        AsyncMock(side_effect=OSError('transport failed after commit')))
    with pytest.raises(OSError, match='transport failed after commit'):
        await _route(context, query, confirm)
    assert db.get_player_countries(1) == ['A', 'C']
    assert Database(path=path, remote_mirror=None).get_player_countries(1) == ['A', 'C']
    assert all(not call.kwargs.get('show_alert') for call in query.answer.await_args_list)


async def test_hub_removal_failure_retains_reviewed_choice(tmp_path, monkeypatch):
    config, db, context, query, _ = _setup(tmp_path)
    await choose_country(context, query, 'A')
    await _route(context, query, label_callback(query, tr(context)('admin_panel', 'remove_player')))
    await _route(context, query, label_callback(query, 'Player'))
    remove = callback(query, ':one:0:')
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as failure:
        failure.setattr(db, '_write', lambda *a, **kw: (_ for _ in ()).throw(OSError('disk full')))
        await _route(context, query, remove)
    unchanged(db, before, disk)
    assert context.user_data['admin_state']['selected_player'] == 1
    await _route(context, query, remove)
    assert db.get_player_countries(1) == []
