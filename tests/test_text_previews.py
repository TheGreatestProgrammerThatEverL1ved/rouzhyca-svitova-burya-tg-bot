"""G19 authoring UI: hermetic routing, synthetic rendering and stale-session fences."""
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.main import handle_callback, handle_text_message
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram import admin_localization as editor
from bot.telegram.text_preview import compatible_template, preview_guidance, render_example

pytestmark = pytest.mark.core
ACTOR = 201


def translator(language):
    return I18nManager(BotConfig(bot_token='test', enable_i18n=True)).get_translator(language)


class HtmlCheck(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []

    def handle_starttag(self, tag, attrs):
        assert tag in {'b', 'code', 'pre'}
        self.tags.append(tag)

    def handle_endtag(self, tag):
        assert self.tags.pop() == tag


def check_message(text, markup=None):
    assert len(text.encode('utf-16-le')) // 2 <= 4096
    parser = HtmlCheck()
    parser.feed(text)
    assert parser.tags == []
    if markup:
        for row in markup.inline_keyboard:
            for button in row:
                assert len(button.callback_data.encode()) <= 64


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('template', [
    'Hello {player}', '{{literal}} {amount:.2f} {count:03d}',
    '{value!r} / {value!s}', 'No placeholders', '{{{name}}}',
])
def test_synthetic_examples_and_escaped_braces(language, template):
    tr = translator(language)
    labels, result = render_example(template, tr)
    if 'player' in template:
        assert tr('edit_texts', 'synthetic_value', name='player') in result
        assert labels == '{player}'
    if 'amount' in template:
        assert result == '{literal} 12.50 012'
        assert '{amount:.2f}' in labels
    if template == '{{{name}}}':
        assert result == '{' + tr('edit_texts', 'synthetic_value', name='name') + '}'
    assert compatible_template(template, template, tr)
    text = preview_guidance(tr, language, 'test', template, None)
    assert tr('edit_texts', 'example_heading') in text
    assert '{{' in tr('edit_texts', 'preview_help') and '}}' in tr('edit_texts', 'preview_help')
    check_message(text)


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('bad', [
    '{', '}', '{missing}', '{}', '{0}', '{name.attr}', '{name[x]}',
    '{name!z}', '{name:bad}', '{name:{width}}', '{name:999999999d}',
    '{name:201d}', '{name:.999999999f}', '{name!r}'])
def test_missing_malformed_and_incompatible_placeholders(language, bad):
    tr = translator(language)
    assert not compatible_template(bad, 'Hello {name}', tr)
    result = preview_guidance(tr, language, 'key', 'Hello {name}', bad)
    assert tr('edit_texts', 'placeholder_problem') in result
    assert 'ValueError' not in result and 'Traceback' not in result
    check_message(result)


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_long_html_unicode_and_literal_templates_are_bounded(language):
    template = '<b>' + '😀<&' * 8000 + '</b> {name}'
    text = preview_guidance(translator(language), language, '🦊<&' * 1000, template, template)
    assert '&lt;b&gt;' in text
    assert '…' in text
    check_message(text)


def environment(tmp_path, language='en', mode='normal'):
    config = BotConfig(bot_token='test', sysadmins=[ACTOR], enable_i18n=True, default_language=language)
    db = Database(path=tmp_path / 'normal.json', remote_mirror=None, enable_i18n=True, default_language=language)
    db.add_sysadmin(ACTOR)
    manager_i18n = I18nManager(config)
    runtime = RuntimeConfig(config, db, manager_i18n)
    runtime.initialise()
    manager = RuntimeDatabaseManager(db, config, runtime)
    app = SimpleNamespace(bot_data={'db': db, 'config': config, 'i18n': manager_i18n,
                                    'runtime_config': runtime, 'database_manager': manager}, user_data={})
    context = SimpleNamespace(application=app, user_data={},
                              bot=SimpleNamespace(edit_message_text=AsyncMock(), send_message=AsyncMock()))
    app.user_data[ACTOR] = context.user_data
    if mode != 'normal':
        manager.switch(app, mode=mode, actor_user_id=ACTOR)
    db = manager.active
    db.register_player(ACTOR, name='PRIVATE PLAYER NAME')
    db.set_player_language(ACTOR, language)
    return context, db, manager


async def dispatch(context, data, actor=ACTOR):
    query = SimpleNamespace(data=data, from_user=SimpleNamespace(id=actor),
                            message=SimpleNamespace(chat_id=actor, message_id=10,
                                date=datetime.now(timezone.utc) + timedelta(seconds=1)),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    await handle_callback(SimpleNamespace(callback_query=query), context)
    if query.edit_message_text.await_count:
        call = query.edit_message_text.await_args
        check_message(call.args[0], call.kwargs.get('reply_markup'))
    for call in query.answer.await_args_list:
        if call.args:
            assert len(call.args[0].encode('utf-16-le')) // 2 <= 200
    return query


def action(query, prefix):
    return next(button.callback_data for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                for button in row if button.callback_data.startswith(prefix))


async def send(context, text, actor=ACTOR):
    message = SimpleNamespace(text=text, entities=None, caption_entities=None,
                              from_user=SimpleNamespace(id=actor), reply_text=AsyncMock(),
                              date=datetime.now(timezone.utc) + timedelta(seconds=1))
    await handle_text_message(SimpleNamespace(message=message, effective_user=message.from_user), context)
    return message


async def open_key(context, key='g19_sample'):
    await dispatch(context, 'admin:edit_texts')
    query = await dispatch(context, 'admin:edit_texts:category:general')
    # Use the same selector token store as the paginated UI; locate arbitrary test key.
    state = context.user_data['admin_state']
    keys = editor.list_editable_locale_keys(editor._edit_texts_translations(context, state['edit_texts_language']),
        editor._edit_texts_overrides(context, context.application.bot_data['db'], state['edit_texts_language']), 'general')
    page = keys.index(key) // editor.ADMIN_EDIT_TEXTS_PAGE_SIZE + 1
    query = await dispatch(context, f'admin:edit_texts:page:{page}')
    token = next(token for token, value in state['keyboard_tokens']['admin:edit_texts:key:general']['values'].items() if value == key)
    return await dispatch(context, f'admin:edit_texts:text:{token}')


def install_template(context, language, template='Hello {name}; {amount:.2f} {{literal}}'):
    i18n = context.application.bot_data['i18n']
    i18n._translations[language]['general']['g19_sample'] = template


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('mode', ['normal', 'testing', 'showcase'])
async def test_edit_help_back_cancel_save_remove_reload_and_privacy(tmp_path, language, mode):
    context, db, manager = environment(tmp_path, language, mode)
    install_template(context, language)
    db.set_locale_override(language, 'general', 'g19_sample', 'Override {name}; {amount:.2f} {{literal}}')
    initial = db.path.read_bytes()
    query = await open_key(context)
    text = query.edit_message_text.await_args.args[0]
    assert 'Hello {name}' in text and 'Override {name}' in text
    assert '12.50 {literal}' in text
    assert 'PRIVATE PLAYER NAME' not in text
    assert db.path.read_bytes() == initial
    old_remove = action(query, 'admin:edit_texts:remove:')
    query = await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    awaiting = dict(context.user_data['awaiting_input'])
    header = context.user_data['admin_state']['input_header']
    query = await dispatch(context, action(query, 'admin:edit_texts:help:'))
    assert context.user_data['awaiting_input'] == awaiting
    query = await dispatch(context, action(query, 'admin:edit_texts:resume:'))
    assert context.user_data['admin_state']['input_header'] == header
    assert context.user_data['awaiting_input'] == awaiting
    for navigation in ('admin:edit_texts', 'admin:edit_texts:back'):
        await dispatch(context, navigation)
        assert 'awaiting_input' not in context.user_data
        assert db.path.read_bytes() == initial
        rejected = await dispatch(context, old_remove)
        assert rejected.answer.await_args.kwargs['show_alert']
    query = await open_key(context)
    await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    message = await send(context, 'Missing {name}')
    assert message.reply_text.await_args.args[0] == translator(language)('edit_texts', 'invalid_template')
    assert db.path.read_bytes() == initial
    replacement = 'Saved {name}; {amount:.2f} {{literal}}'
    await send(context, replacement)
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.get_locale_overrides(language)['general']['g19_sample'] == replacement
    assert 'awaiting_input' not in context.user_data
    query = await open_key(context)
    await dispatch(context, action(query, 'admin:edit_texts:remove:'))
    assert 'g19_sample' not in Database(path=db.path, remote_mirror=None).get_locale_overrides(language).get('general', {})
    await dispatch(context, old_remove)
    assert 'g19_sample' not in db.get_locale_overrides(language).get('general', {})


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_add_existing_key_context_resolution_and_new_override(tmp_path, language):
    context, db, _ = environment(tmp_path, language)
    install_template(context, language)
    query = await dispatch(context, 'admin:edit_texts:add')
    query = await dispatch(context, action(query, 'admin:edit_texts:help:'))
    await dispatch(context, action(query, 'admin:edit_texts:resume:'))
    await send(context, 'general')
    await send(context, 'g19_sample')
    assert context.user_data['admin_state']['edit_texts_context'] == 'general'
    assert 'awaiting_input' not in context.user_data
    await dispatch(context, 'admin:edit_texts:add')
    await send(context, 'general')
    await send(context, 'new_g19_key')
    await send(context, 'New {name} {{braces}}')
    # Existing Add workflow places brand-new keys in the first category context.
    assert db.get_locale_overrides(language)['welcome']['new_g19_key'] == 'New {name} {{braces}}'
    assert Database(path=db.path, remote_mirror=None).get_locale_overrides() == db.get_locale_overrides()


@pytest.mark.anyio
@pytest.mark.parametrize('change', ['override', 'language', 'authority', 'database', 'actor', 'selection'])
@pytest.mark.parametrize('mutation', ['save', 'remove'])
async def test_stale_or_unauthorized_mutations_are_rejected(tmp_path, change, mutation):
    context, db, _ = environment(tmp_path)
    install_template(context, 'en', 'Hello {name}')
    db.set_locale_override('en', 'general', 'g19_sample', 'Override {name}')
    query = await open_key(context)
    remove = action(query, 'admin:edit_texts:remove:')
    if mutation == 'save':
        await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    actor = ACTOR
    if change == 'override':
        db.set_locale_override('en', 'general', 'g19_sample', 'Changed {name}')
    elif change == 'language':
        db.set_player_language(ACTOR, 'uk')
    elif change == 'authority':
        context.application.bot_data['config'].sysadmins = []
        db.remove_sysadmin(ACTOR)
    elif change == 'database':
        context.application.bot_data['db'] = Database(path=tmp_path / 'other.json', remote_mirror=None)
    elif change == 'actor':
        actor = ACTOR + 1
    elif change == 'selection':
        context.user_data['admin_state']['edit_texts_key'] = 'other'
    before = db.path.read_bytes()
    if mutation == 'save':
        await send(context, 'Saved {name}', actor)
    else:
        await dispatch(context, remove, actor)
    assert db.path.read_bytes() == before


@pytest.mark.anyio
@pytest.mark.parametrize('source,target', [(a,b) for a in ('normal','testing','showcase') for b in ('normal','testing','showcase') if a != b])
async def test_all_mode_transitions_and_switch_back_invalidate_editor(tmp_path, source, target):
    context, db, manager = environment(tmp_path, mode=source)
    install_template(context, 'en', 'Hello {name}')
    db.set_locale_override('en', 'general', 'g19_sample', 'Override {name}')
    query = await open_key(context)
    remove = action(query, 'admin:edit_texts:remove:')
    await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    manager.switch(context.application, mode=target, actor_user_id=ACTOR)
    manager.switch(context.application, mode=source, actor_user_id=ACTOR)
    before = db.path.read_bytes()
    await dispatch(context, remove)
    await send(context, 'Stale {name}')
    assert db.path.read_bytes() == before


@pytest.mark.anyio
@pytest.mark.parametrize('bad', ['Broken {', 'Missing {other}', '{name:999999999d}'])
async def test_existing_bad_override_is_shown_without_rewrite_and_can_be_repaired(tmp_path, bad):
    context, db, _ = environment(tmp_path)
    install_template(context, 'en', 'Hello {name}')
    db.set_locale_override('en', 'general', 'g19_sample', bad)
    initial = db.path.read_bytes()
    query = await open_key(context)
    assert translator('en')('edit_texts', 'placeholder_problem') in query.edit_message_text.await_args.args[0]
    assert db.path.read_bytes() == initial
    await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    await send(context, 'Repaired {name}')
    assert Database(path=db.path, remote_mirror=None).get_locale_overrides('en')['general']['g19_sample'] == 'Repaired {name}'


@pytest.mark.anyio
async def test_fallback_default_and_override_precedence(tmp_path):
    context, db, _ = environment(tmp_path, 'uk')
    install_template(context, 'en', 'English fallback {name}')
    db.set_locale_override('uk', 'general', 'g19_sample', 'Українська {name}')
    query = await open_key(context)
    text = query.edit_message_text.await_args.args[0]
    assert 'English fallback {name}' in text and 'Українська {name}' in text
    i18n = context.application.bot_data['i18n']
    assert i18n.translate('general', 'g19_sample', language='uk', overrides=db.get_locale_overrides(), name='x') == 'Українська x'
    await dispatch(context, action(query, 'admin:edit_texts:remove:'))
    assert i18n.translate('general', 'g19_sample', language='uk', overrides=db.get_locale_overrides(), name='x') == 'English fallback x'


@pytest.mark.parametrize('template,kwargs', [('{name.missing}', {'name':'safe'}), ('{name:d}', {'name':'safe'}), ('{name[4]}', {'name':1}), ('{', {})])
def test_runtime_bad_override_keeps_literal_and_fallback_contract(template, kwargs):
    manager = I18nManager(BotConfig(bot_token='test', enable_i18n=True))
    override = {'uk': {'general': {'g19': template}}}
    assert manager.translate('general','g19',language='uk',overrides=override, **kwargs) == template
    assert override['uk']['general']['g19'] == template


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('mutation', ['save', 'remove'])
async def test_atomic_persistence_failure_retains_retry_without_error_internals(tmp_path, monkeypatch, language, mutation):
    context, db, _ = environment(tmp_path, language)
    install_template(context, language, 'Hello {name}')
    db.set_locale_override(language, 'general', 'g19_sample', 'Override {name}')
    query = await open_key(context)
    remove = action(query, 'admin:edit_texts:remove:')
    if mutation == 'save':
        await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    before = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError('/private/secret/storage failure')
        patch.setattr(db._store, 'save', fail)
        if mutation == 'save':
            message = await send(context, 'Saved {name}')
            result = message.reply_text.await_args.args[0]
            assert context.user_data['awaiting_input']['handler'] == 'edit_texts_value'
        else:
            rejected = await dispatch(context, remove)
            result = rejected.answer.await_args.args[0]
        assert result == translator(language)('edit_texts', 'save_failed')
    assert (db.snapshot(), db.path.read_bytes()) == before
    if mutation == 'save':
        await send(context, 'Saved {name}')
        assert db.get_locale_overrides(language)['general']['g19_sample'] == 'Saved {name}'
    else:
        await dispatch(context, remove)
        assert 'g19_sample' not in db.get_locale_overrides(language).get('general', {})


@pytest.mark.anyio
@pytest.mark.parametrize('enabled,preferred,default,expected', [
    (True, None, 'uk', 'uk'), (True, 'uk', 'en', 'uk'),
    (False, 'uk', 'uk', 'en'), (True, 'es', 'uk', 'uk')])
async def test_editor_language_defaults_and_i18n_disabled(tmp_path, enabled, preferred, default, expected):
    context, db, _ = environment(tmp_path, default)
    db.set_enable_i18n(enabled)
    context.application.bot_data['runtime_config'].refresh_i18n()
    db.set_player_language(ACTOR, preferred)
    install_template(context, expected, 'Hello {name}')
    query = await open_key(context)
    assert context.user_data['admin_state']['edit_texts_language'] == expected
    assert translator(expected)('edit_texts', 'example_heading') in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio
async def test_ordinary_admin_can_edit_but_player_cannot(tmp_path):
    context, db, _ = environment(tmp_path)
    context.application.bot_data['config'].sysadmins = []
    db.remove_sysadmin(ACTOR)
    db.add_admin(ACTOR)
    install_template(context, 'en', 'Hello {name}')
    query = await open_key(context)
    await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    await send(context, 'Admin {name}')
    assert db.get_locale_overrides('en')['general']['g19_sample'] == 'Admin {name}'
    db.remove_admin(ACTOR)
    before = db.path.read_bytes()
    query = await dispatch(context, 'admin:edit_texts:add')
    assert 'administrator' in query.edit_message_text.await_args.args[0]
    await send(context, 'Unauthorized text')
    assert db.path.read_bytes() == before


@pytest.mark.anyio
async def test_reopened_editor_reads_current_override_without_runtime_cache(tmp_path):
    context, db, _ = environment(tmp_path)
    context.application.bot_data.pop('runtime_config')
    install_template(context, 'en', 'Default {name}')
    db.set_locale_override('en', 'general', 'g19_sample', 'First {name}')
    await open_key(context)
    db.set_locale_override('en', 'general', 'g19_sample', 'Latest {name}')
    query = await open_key(context)
    assert 'Latest {name}' in query.edit_message_text.await_args.args[0]
    assert 'First {name}' not in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio
async def test_help_callbacks_require_the_current_text_input(tmp_path):
    context, db, _ = environment(tmp_path)
    install_template(context, 'en', 'Hello {name}')
    query = await open_key(context)
    token = action(query, 'admin:edit_texts:edit:').split(':')[-1]
    for route in ('help', 'resume'):
        rejected = await dispatch(context, f'admin:edit_texts:{route}:{token}')
        assert rejected.answer.await_args.kwargs['show_alert']
    await dispatch(context, action(query, 'admin:edit_texts:edit:'))
    context.user_data.pop('awaiting_input')
    rejected = await dispatch(context, f'admin:edit_texts:help:{token}')
    assert rejected.answer.await_args.kwargs['show_alert']
