"""Harry Potter campaign fidelity and actual EN/UK Telegram presentation."""
from copy import deepcopy
from html import unescape
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.campaign_localization import campaign_text
from bot.database import Database
from bot.showcase import load_showcase_seed
from bot.telegram.common import get_translator
from bot.telegram import admin_campaign_effects, admin_campaign_modifiers
from test_test_mode import _environment, _query, _route, _callbacks, main
from telegram_html_assertions import assert_telegram_html

FACTIONS = {'Gryffindor': 'Ґрифіндор', 'Slytherin': 'Слизерин', 'Ravenclaw': 'Рейвенклов',
            'Hufflepuff': 'Гафелпаф', 'Ministry of Magic': 'Міністерство магії', 'Death Eaters': 'Смертежери'}

LOCALES = {language: json.loads((Path(__file__).resolve().parents[1] / 'bot' / 'locales' /
                               f'{language}.json').read_text()) for language in ('en', 'uk')}


def _assert_resource_labels(text, language, keys):
    extra = load_showcase_seed()['locale_overrides'][language]['resources']
    for key in keys:
        expected = LOCALES[language]['resources'].get(key, extra.get(key))
        assert expected in text, (key, expected, text)



async def _advance_move(context, query):
    db = context.application.bot_data['db']
    move = db.snapshot()['global_variables']['move_number']
    await _route(context, query, f'admin:next_move:{move}')
    confirm = next(c for c in _callbacks(query) if c.startswith('admin:next_move:confirm:'))
    await _route(context, query, confirm)

def _validate(text, kwargs):
    if kwargs.get('parse_mode') == 'HTML':
        assert_telegram_html(text)
    else:
        assert len(text.encode('utf-16-le')) // 2 <= 4096
    markup = kwargs.get('reply_markup')
    if markup:
        for row in markup.inline_keyboard:
            for button in row:
                if button.callback_data:
                    assert len(button.callback_data.encode()) <= 64


def _record(query, context):
    rendered = []
    async def edit(text, **kwargs):
        _validate(text, kwargs)
        rendered.append(text)
        markup = kwargs.get('reply_markup')
        if markup:
            rendered.extend(button.text for row in markup.inline_keyboard for button in row)
    async def send(**kwargs):
        _validate(kwargs['text'], kwargs)
        return SimpleNamespace(chat=SimpleNamespace(id=kwargs['chat_id']), message_id=1)
    async def answer(text='', **kwargs):
        assert len(text) <= 200
        rendered.append(text)
    query.message.reply_text = AsyncMock(side_effect=edit)
    query.edit_message_text.side_effect = edit
    query.answer.side_effect = answer
    context.bot.send_message.side_effect = send
    return rendered


def _assert_language(rendered, language, payload):
    text = unescape('\n'.join(rendered))
    if language == 'en':
        assert not re.search('[А-Яа-яІіЇїЄєҐґ]', text), text
    else:
        # Technical IDs/source JSON in Admin code spans remain canonical.
        text = re.sub(r'<code>.*?</code>', '', text, flags=re.S)
        # Display labels outside those explicit technical spans must be localized.
        for value in [*FACTIONS, *payload['locale_overrides']['en']['campaign'].values()]:
            assert value not in text, value
    return text


def _environment_showcase(tmp_path, language):
    manager, app, contexts = _environment(tmp_path)
    manager.switch(app, mode='showcase', actor_user_id=91)
    db = manager.active
    for actor in (11, 91):
        db.register_player(actor)
        db.set_player_language(actor, language)
    return manager, app, contexts


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('faction', FACTIONS)
async def test_every_faction_country_decisions_spirits_deals_and_language_switch(tmp_path, language, faction):
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db, context = manager.active, contexts[11]
    db.add_player_country(11, faction)
    query = _query(actor=11)
    rendered = _record(query, context)
    payload = load_showcase_seed()
    for current in [language, 'uk' if language == 'en' else 'en']:
        await _route(context, query, 'language:set:' + current)
        rendered.clear()
        await _route(context, query, 'menu:my_country')
        country_callbacks = _callbacks(query)
        for callback in country_callbacks:
            if ':page:' in callback:
                await _route(context, query, callback)
        text = _assert_language(rendered, current, payload)
        record = payload['countries'][faction]
        _assert_resource_labels(text, current, [*record['resources'], *record['extra_resources']])
        for resource, building in [('factories', 'factory'), ('military_factories', 'military_factory'),
                                   ('shipyards', 'shipyard')]:
            if resource not in record['disabled_resources']:
                assert LOCALES[current]['buildings'][building] in text
        assert payload['locale_overrides'][current]['countries'][faction] in text
        for field in ['description', 'national_goal']:
            assert payload['locale_overrides'][current]['campaign'][f'country:{faction}.{field}'] in text
        for deal in payload['countries'][faction]['deals']:
            assert payload['locale_overrides'][current]['campaign'][f"deal:{deal['id']}.label"] in text
        rendered.clear()
        await _route(context, query, next(c for c in country_callbacks if c.endswith(':decisions')))
        text = _assert_language(rendered, current, payload)
        for decision in payload['control_decisions'][faction]:
            _assert_resource_labels(text, current, [*decision.get('resource_changes', {}),
                *(effect['resource'] for effect in decision.get('effects', []) if 'resource' in effect)])
        for decision in payload['control_decisions'][faction]:
            for field in ['name', 'description']:
                assert payload['locale_overrides'][current]['campaign'][f"decision:{decision['id']}.{field}"] in text
        selected = next(c for c in _callbacks(query) if ':decision_select:' in c)
        await _route(context, query, selected)
        assert db.snapshot()['control_decision_choices'][faction]['number'] == 1
        await _route(context, query, selected)  # Clear before testing other screens.
        rendered.clear()
        await _route(context, query, next(c for c in country_callbacks if ':spirits:' in c))
        detail = next(c for c in _callbacks(query) if ':spirit:' in c)
        await _route(context, query, detail)
        text = _assert_language(rendered, current, payload)
        spirit = next(s for s in payload['spirits'].values() if s['country'] == faction and s['active'])
        for field in ['name', 'description']:
            assert payload['locale_overrides'][current]['campaign'][f"spirit:{spirit['id']}.{field}"] in text
        for callback in (c for c in country_callbacks if ':deal:' in c):
            rendered.clear()
            await _route(context, query, callback)
            text = _assert_language(rendered, current, payload)
            deal = payload['countries'][faction]['deals'][int(callback.split(':deal:')[1])]
            _assert_resource_labels(text, current, [*deal['inputs'], *deal['outputs'],
                                                   *deal.get('cap_exempt_outputs', {})])
    assert db.get_player_countries(11) == [faction]
    assert manager.normal.snapshot()['countries']['Normal']['resources']['money'] == 50


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_registration_and_all_country_selection_buttons(tmp_path, language):
    manager, app, contexts = _environment(tmp_path)
    manager.switch(app, mode='showcase', actor_user_id=91)
    context, db = contexts[11], manager.active
    message = SimpleNamespace(reply_text=AsyncMock())
    user = SimpleNamespace(id=11, full_name='Participant', username=None, first_name='Participant', last_name=None)
    await main.start(SimpleNamespace(effective_user=user, message=message, callback_query=None), context)
    assert db.is_player_registered(11) and not db.get_player_countries(11)
    db.set_player_language(11, language)
    for faction in FACTIONS:
        db.add_player_country(11, faction)
    query = _query(actor=11)
    rendered = _record(query, context)
    await _route(context, query, 'menu:my_country')
    text = _assert_language(rendered, language, load_showcase_seed())
    for en, uk in FACTIONS.items():
        assert (en if language == 'en' else uk) in text
    callback = next(c for c in _callbacks(query) if c.endswith(':0'))
    await _route(context, query, callback)
    assert set(db.get_player_countries(11)) == set(FACTIONS)


def test_catalogue_resolves_every_field_and_preserves_admin_edits_and_other_modes(tmp_path):
    manager, app, contexts = _environment_showcase(tmp_path, 'uk')
    db = manager.active
    seed = load_showcase_seed()
    translate = get_translator(contexts[11], 11)
    for key, source in seed['locale_overrides']['en']['campaign'].items():
        assert campaign_text(source, translate) == seed['locale_overrides']['uk']['campaign'][key]
    assert campaign_text('An Admin wrote new lore', translate) == 'An Admin wrote new lore'
    manager.switch(app, mode='normal', actor_user_id=91)
    translate = get_translator(contexts[11], 11)
    assert campaign_text('Gryffindor', translate) == 'Gryffindor'
    assert campaign_text('Франція', translate) == 'Франція'
    assert campaign_text(seed['countries']['Gryffindor']['description'], translate) == seed['countries']['Gryffindor']['description']
    manager.switch(app, mode='testing', actor_user_id=91)
    assert not manager.active.get_locale_overrides()
    assert manager.showcase.snapshot() == db.snapshot()


@pytest.mark.parametrize('corruption', ['missing_language', 'missing_field', 'unknown_field', 'ui_override', 'credentials', 'players', 'source_drift', 'native_language', 'resource_language'])
def test_localized_seed_keeps_pristine_credential_and_translation_validation(tmp_path, monkeypatch, corruption):
    seed = load_showcase_seed()
    if corruption == 'missing_language':del seed['locale_overrides']['uk']
    elif corruption == 'missing_field':seed['locale_overrides']['uk']['campaign'].pop(next(iter(seed['locale_overrides']['uk']['campaign'])))
    elif corruption == 'unknown_field':seed['locale_overrides']['uk']['campaign']['unknown']= 'Зайве'
    elif corruption == 'ui_override':seed['locale_overrides']['uk']['menu']={'admin':'Зайве'}
    elif corruption == 'credentials':seed['settings']['registration_password']='forbidden-fixture-password'
    elif corruption == 'players':seed['countries']['Gryffindor']['players']=[123]
    elif corruption == 'native_language':del seed['trigger_definitions']['ravenclaw-distress-owl']['action']['title']['uk']
    elif corruption == 'resource_language':del seed['locale_overrides']['uk']['resources']['mana']
    else:seed['countries']['Gryffindor']['description']='untranslated drift'
    path = tmp_path / 'bad-seed.json';path.write_text(json.dumps(seed))
    monkeypatch.setattr('bot.showcase.SHOWCASE_SEED', path)
    with pytest.raises(ValueError):load_showcase_seed()


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('faction', ['Gryffindor', 'Slytherin', 'Ravenclaw'])
async def test_delayed_choices_approvals_targets_notifications_reload_and_language_change(tmp_path, language, faction):
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db, context = manager.active, contexts[11]
    for country in (faction, 'Ravenclaw'):
        db.add_player_country(11, country)
    query = _query(actor=11)
    rendered = _record(query, context)
    notifications = []
    async def send(**kwargs):
        _validate(kwargs['text'], kwargs)
        notifications.append(kwargs['text'])
    context.bot.send_message.side_effect = send
    assert DecisionWarService(db).select_decision(country=faction, number=3).status == 'saved'
    await _advance_move(contexts[91], _query())
    assert notifications
    _assert_language(notifications, language, load_showcase_seed())
    resolution = next(r for r in db.snapshot()['resolutions'].values() if r['source']['country'] == faction)
    assert Database(path=db.path, remote_mirror=None).snapshot()['resolutions'][resolution['id']] == resolution
    for current in [language, 'uk' if language == 'en' else 'en']:
        await _route(context, query, 'language:set:' + current)
        rendered.clear()
        await _route(context, query, 'r:i')
        await _route(context, query, 'r:v:' + resolution['id'])
        text = _assert_language(rendered, current, load_showcase_seed())
        decision = load_showcase_seed()['control_decisions'][faction][2]
        assert load_showcase_seed()['locale_overrides'][current]['campaign'][f"decision:{decision['id']}.name"] in text
    # All viewers now use the current language before testing a public outcome.
    db.set_player_language(91, current)
    notifications.clear()
    if faction == 'Ravenclaw':
        selector = next(c for c in _callbacks(query) if c.startswith('r:x:'))
        await _route(context, query, selector)
        rendered.clear()
        target = next(c for c in _callbacks(query) if ':s:' in c)
        await _route(context, query, target)
        _assert_language(rendered, current, load_showcase_seed())
    respond = next(c for c in _callbacks(query) if c.startswith('r:p:'))
    rendered.clear()
    await _route(context, query, respond)
    if faction == 'Slytherin':
        assert db.snapshot()['resolutions'][resolution['id']]['status'] == 'pending'
        admin_query = _query(actor=91)
        admin_rendered = _record(admin_query, contexts[91])
        await _route(contexts[91], admin_query, 'r:v:' + resolution['id'])
        _assert_language(admin_rendered, current, load_showcase_seed())
        accept = next(c for c in _callbacks(admin_query) if c.startswith('r:p:') and ':accept:' in c)
        await _route(contexts[91], admin_query, accept)
    assert db.snapshot()['resolutions'][resolution['id']]['status'] == 'resolved'
    _assert_language(rendered, current, load_showcase_seed())
    before = db.snapshot()
    await _route(context, query, respond)
    assert db.snapshot() == before


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_admin_definition_country_views_and_dormant_spirit(tmp_path, language):
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db, context = manager.active, contexts[91]
    query = _query(actor=91)
    rendered = _record(query, context)
    seed = load_showcase_seed()
    for menu in ['national_goal', 'country_description', 'control_decisions', 'spirits']:
        await _route(context, query, 'admin:' + menu)
        # Spirits has its own country-list entry button.
        if menu == 'spirits':
            root_callbacks = _callbacks(query)
            country_menu = next(c for c in root_callbacks if ':countries' in c)
            await _route(context, query, country_menu)
        for index, faction in enumerate(sorted(FACTIONS)):
            selectors = [c for c in _callbacks(query) if ':select:' in c]
            rendered.clear()
            await _route(context, query, selectors[index])
            if menu == 'spirits':
                spirit_callback = next(c for c in _callbacks(query) if ':select:' in c)
                await _route(context, query, spirit_callback)
                description = next(c for c in _callbacks(query) if ':description:0:' in c)
                await _route(context, query, description)
            text = _assert_language(rendered, language, seed)
            if menu in ['national_goal', 'country_description']:
                field = 'national_goal' if menu == 'national_goal' else 'description'
                assert seed['locale_overrides'][language]['campaign'][f'country:{faction}.{field}'] in text
            elif menu == 'control_decisions':
                for decision in seed['control_decisions'][faction]:
                    assert seed['locale_overrides'][language]['campaign'][f"decision:{decision['id']}.name"] in text
            await _route(context, query, 'admin:' + menu)
            if menu == 'spirits':
                await _route(context, query, next(c for c in _callbacks(query) if ':countries' in c))
    rendered.clear()
    await _route(context, query, 'admin:countries_table')
    text = _assert_language(rendered, language, seed)
    for faction in FACTIONS:
        assert seed['locale_overrides'][language]['countries'][faction] in text
    _assert_resource_labels(text, language, seed['countries']['Gryffindor']['resources'])
    # All authored Trigger names through the actual paginated Admin list.
    rendered.clear()
    await _route(context, query, 'admin:triggers')
    await _route(context, query, next(c for c in _callbacks(query) if ':definitions' in c))
    next_page = next(c for c in _callbacks(query) if ':page:' in c)
    await _route(context, query, next_page)
    text = _assert_language(rendered, language, seed)
    for trigger in seed['trigger_definitions'].values():
        assert seed['locale_overrides'][language]['campaign'][f"trigger:{trigger['id']}.name"] in text
    rendered.clear()
    owl = next(c for c in _callbacks(query) if ':select:' in c)
    await _route(context, query, owl)
    _assert_language(rendered, language, seed)
    assert seed['trigger_definitions']['ravenclaw-distress-owl']['action']['description'][language] in '\n'.join(rendered)
    translate = get_translator(context, 91)
    for collection, renderer in [('scheduled_campaign_effects', admin_campaign_effects._effect_text),
                                 ('campaign_modifiers', admin_campaign_modifiers._modifier_text)]:
        record = seed[collection][0]
        rendered.clear()
        route = 'campaign_effects' if collection == 'scheduled_campaign_effects' else 'campaign_modifiers'
        await _route(context, query, 'admin:' + route)
        await _route(context, query, next(c for c in _callbacks(query) if ':select:' in c))
        assert seed['locale_overrides'][language]['campaign'][f"{collection}:{record['id']}.name"] in '\n'.join(rendered)
        _assert_language(rendered, language, seed)
        text = renderer(record, translate)
        assert_telegram_html(text)
        _assert_language([text], language, seed)
        assert seed['locale_overrides'][language]['campaign'][f"{collection}:{record['id']}.name"] in text
    # Turn on the dormant Spirit through the real World War service, then view it as a player.
    from bot.application.wt_rules import WtRuleService
    assert WtRuleService(db).set_world_war(actor_user_id=91, expected=0, value=1) == 'updated'
    db.add_player_country(11, 'Ministry of Magic')
    query = _query(actor=11);rendered = _record(query, contexts[11])
    await _route(contexts[11], query, 'menu:my_country')
    await _route(contexts[11], query, next(c for c in _callbacks(query) if ':spirits:' in c))
    spirit_callbacks = [c for c in _callbacks(query) if ':spirit:' in c]
    for callback in spirit_callbacks:
        await _route(contexts[11], query, callback)
    text = _assert_language(rendered, language, seed)
    for field in ['name', 'description']:
        assert seed['locale_overrides'][language]['campaign'][f'spirit:ministry-emergency.{field}'] in text


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_trigger_definition_editors_and_immutable_occurrence_history(tmp_path, language):
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db, context = manager.active, contexts[91]
    query = _query(actor=91)
    rendered = _record(query, context)
    seed = load_showcase_seed()

    async def select(kind, identity):
        await _route(context, query, f'admin:triggers:{kind}')
        namespace = f'admin:triggers:{kind}'
        for page in range(2):
            values = context.user_data['admin_state']['keyboard_tokens'][namespace]['values']
            token = next((token for token, value in values.items() if value == identity), None)
            if token is not None:
                callback = next(c for c in _callbacks(query) if c.endswith(':select:' + token))
                await _route(context, query, callback)
                return
            next_page = next(c for c in _callbacks(query) if c == namespace + ':page:1')
            await _route(context, query, next_page)
        pytest.fail(f'No emitted selector for {identity}')

    await _route(context, query, 'admin:triggers')
    for trigger in seed['trigger_definitions'].values():
        rendered.clear()
        await select('definitions', trigger['id'])
        text = _assert_language(rendered, language, seed)
        assert seed['locale_overrides'][language]['campaign'][f"trigger:{trigger['id']}.name"] in text
        await _route(context, query, 'admin:triggers:edit')
        _assert_language(rendered, language, seed)
        if trigger['action']['kind'] == 'resolution':
            await _route(context, query, 'admin:triggers:stages')
            _assert_language(rendered, language, seed)

    assert DecisionWarService(db).select_decision(country='Hufflepuff', number=3).status == 'saved'
    await _advance_move(context, query)
    occurrence = next(r for r in db.snapshot()['trigger_occurrences'].values()
                      if r['source']['kind'] == 'decision_used')
    saved_source = deepcopy(occurrence['source'])
    for current in [language, 'uk' if language == 'en' else 'en']:
        await _route(context, query, 'language:set:' + current)
        rendered.clear()
        await select('occurrences', occurrence['id'])
        text = _assert_language(rendered, current, seed)
        assert seed['locale_overrides'][current]['campaign']['decision:hufflepuff-decision-3.name'] in text
        rendered.clear()
        await _route(context, query, 'admin:triggers:facts')
        text = _assert_language(rendered, current, seed)
        assert seed['locale_overrides'][current]['countries']['Hufflepuff'] in text
    assert db.snapshot()['trigger_occurrences'][occurrence['id']]['source'] == saved_source
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_trigger_notification_and_human_crisis_choices(tmp_path, language):
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db, context = manager.active, contexts[11]
    db.add_player_country(11, 'Ravenclaw')
    notifications = []
    async def send(**kwargs):
        _validate(kwargs['text'], kwargs)
        notifications.append(kwargs['text'])
    context.bot.send_message.side_effect = send
    await _advance_move(contexts[91], _query())
    notifications.clear()
    await _advance_move(contexts[91], _query())
    text = _assert_language(notifications, language, load_showcase_seed())
    title = 'The Library Alarm' if language == 'en' else 'Тривога бібліотеки'
    assert title in text
    record = next(r for r in db.snapshot()['resolutions'].values() if r['source']['kind'] == 'trigger')
    assert record['source']['id'] == 'ravenclaw-distress-owl'
    query = _query(actor=11);rendered = _record(query, context)
    await _route(context, query, 'r:v:' + record['id'])
    action = load_showcase_seed()['trigger_definitions']['ravenclaw-distress-owl']['action']
    text = _assert_language(rendered, language, load_showcase_seed())
    assert action['description'][language] in text
    for option in action['stages'][0]['options']:
        assert option['label'][language] in text
    before = db.snapshot()['countries']['Ravenclaw']['resources']
    callback = next(c for c in _callbacks(query) if ':briefing:' in c)
    await _route(context, query, callback)
    after = db.snapshot()['countries']['Ravenclaw']['resources']
    assert after['money'] == before['money'] - 30 and after['happiness'] == before['happiness'] + 4
    assert not db.snapshot()['wars'] and db.snapshot()['world_war'] == 0
    state = db.snapshot()
    await _route(context, query, callback)
    assert db.snapshot() == state
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_trade_signatures_wars_globals_and_admin_assignment(tmp_path, language):
    from bot.application import TradeService
    from bot.presentation import format_trade_summary
    from bot.telegram.trades import _trade_draft_description
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db, context = manager.active, contexts[91]
    query = _query(actor=91);rendered = _record(query, context)
    # Assign the registered participant using current Admin-emitted tokens.
    await _route(context, query, 'admin:add_player')
    desired = 'Hufflepuff' if language == 'en' else 'Гафелпаф'
    callback = next(b.callback_data for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                    for b in row if desired in b.text)
    await _route(context, query, callback)
    await _route(context, query, next(c for c in _callbacks(query) if c.endswith(':select:11')))
    await _route(context, query, next(c for c in _callbacks(query) if ':add:' in c))
    assert db.get_player_countries(11) == ['Hufflepuff']
    _assert_language(rendered, language, load_showcase_seed())
    db.add_player_country(91, 'Ministry of Magic')
    service = TradeService(db)
    trade = service.create(from_country='Hufflepuff', to_country='Ministry of Magic', offer_from={'steel':2},
                           offer_to={'oil':1}, trade_type='standard', timeout_seconds=300, actor_user_id=11)
    translate = get_translator(contexts[11], 11)
    text = format_trade_summary(trade, translator=translate)
    _assert_language([text], language, load_showcase_seed())
    _assert_resource_labels(text, language, ['steel', 'oil'])
    draft = {'origin':'Hufflepuff','target':'Ministry of Magic','type':'standard','offer_from':{'steel':2},'offer_to':{'oil':1}}
    text = _trade_draft_description(contexts[11], draft, translate)
    assert_telegram_html(text)
    _assert_language([text], language, load_showcase_seed())
    _assert_resource_labels(text, language, ['steel', 'oil'])
    query = _query(actor=11);rendered = _record(query, contexts[11])
    await _route(contexts[11], query, 'trade:list')
    await _route(contexts[11], query, next(c for c in _callbacks(query) if ':open:' in c))
    _assert_language(rendered, language, load_showcase_seed())
    _assert_resource_labels(contexts[11].bot.send_message.await_args.kwargs['text'], language, ['steel', 'oil'])
    sign = next(b.callback_data for row in contexts[11].bot.send_message.await_args.kwargs['reply_markup'].inline_keyboard
                for b in row if ':sign:' in (b.callback_data or ''))
    await _route(contexts[11], query, sign)
    assert db.snapshot()['trades'][trade.trade_id]['signatures']['Hufflepuff']['11'] is True
    admin_query = _query(actor=91);admin_rendered = _record(admin_query, context)
    await _route(context, admin_query, 'trade:list')
    await _route(context, admin_query, next(c for c in _callbacks(admin_query) if ':open:' in c))
    sign = next(b.callback_data for row in context.bot.send_message.await_args.kwargs['reply_markup'].inline_keyboard
                for b in row if ':sign:' in (b.callback_data or ''))
    await _route(context, admin_query, sign)
    assert not db.snapshot()['trades']
    assert db.snapshot()['countries']['Hufflepuff']['extra_resources']['influence'] == 11
    _assert_language(admin_rendered, language, load_showcase_seed())
    db.add_player_country(11, 'Death Eaters')
    rendered.clear()
    await _route(contexts[11], query, 'trade:start')
    blocked = next(b.callback_data for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                   for b in row if ('Death Eaters' if language == 'en' else 'Смертежери') in b.text)
    await _route(contexts[11], query, blocked)
    _assert_language(rendered, language, load_showcase_seed())
    assert DecisionWarService(db).start_war('Hufflepuff', 'Death Eaters', actor_id=91)
    rendered.clear()
    await _route(context, admin_query, 'admin:wars')
    _assert_language(admin_rendered, language, load_showcase_seed())
    await _advance_move(context, _query())
    assert db.snapshot()['world_war'] == 0
    rendered.clear()
    await _route(contexts[11], query, 'menu:my_country')
    # Multi-country selector; choose Hufflepuff to display the opponent.
    choose = next(b.callback_data for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                  for b in row if ('Hufflepuff' if language == 'en' else 'Гафелпаф') == b.text)
    await _route(contexts[11], query, choose)
    text = _assert_language(rendered, language, load_showcase_seed())
    assert ('Death Eaters' if language == 'en' else 'Смертежери') in text


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_existing_generic_session_survives_seed_update_and_confirmed_reset_backs_it_up(tmp_path, language):
    from bot.database import DEFAULT_DB, fresh_country_record
    from test_showcase_mode import _confirm_mode
    manager, app, contexts = _environment(tmp_path, language)
    old = deepcopy(DEFAULT_DB)
    old['campaign_bootstrap_receipt'] = {'dataset_id':'wizarding-showcase:v1'}
    old['countries'] = {'Aurorian Crown': fresh_country_record({'name':'Aurorian Crown', 'flag':'🌅',
                               'resources':{'money':321}, 'description':'Previous campaign / Попередня кампанія'})}
    old['sysadmins'] = [91]
    legacy = Database(path=manager.showcase_path, remote_mirror=None)
    legacy.replace_data(old)
    legacy.register_player(11)
    legacy.add_player_country(11, 'Aurorian Crown')
    before = legacy.snapshot(); content = legacy.path.read_bytes()
    manager.switch(app, mode='showcase', actor_user_id=91)
    assert manager.active.snapshot() == before and manager.active.path.read_bytes() == content
    assert not manager.showcase_baseline_path.exists()
    manager.switch(app, mode='normal', actor_user_id=91)
    manager.switch(app, mode='showcase', actor_user_id=91)
    assert manager.active.snapshot() == before
    normal_content = manager.normal.path.read_bytes()
    query = _query(actor=91)
    _record(query, contexts[91])
    await _confirm_mode(contexts[91], query, 'reset')
    backups = list(manager.showcase_backups.glob('*.json'))
    assert len(backups) == 1 and json.loads(backups[0].read_text()) == before
    expected = load_showcase_seed();expected['sysadmins'] = [91]
    assert manager.active.snapshot() == expected
    assert manager.normal.path.read_bytes() == normal_content
    assert not manager.testing_path.exists()


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_manual_action_explanation_uses_native_language_without_changing_accounting(tmp_path, language):
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db = manager.active;db.add_player_country(11, 'Gryffindor')
    decision = db.list_control_decisions('Gryffindor')[1]
    decision['manual_action'] = {'en':'Ask a human Commander to place the protective wards on the map.',
                               'uk':'Попросіть командира розмістити захисні обереги на карті.'}
    saved = db.upsert_control_decision('Gryffindor', decision)
    before = db.snapshot()
    query = _query(actor=11);rendered = _record(query, contexts[11])
    await _route(contexts[11], query, 'menu:my_country')
    await _route(contexts[11], query, next(c for c in _callbacks(query) if c.endswith(':decisions')))
    text = _assert_language(rendered, language, load_showcase_seed())
    assert decision['manual_action'][language] in text
    assert decision['manual_action']['uk' if language == 'en' else 'en'] not in text
    assert db.snapshot() == before


@pytest.mark.parametrize('faction,number,expected', [
    ('Gryffindor',1, {'money':1040,'mana':14,'exempt_divisions':8}),
    ('Gryffindor',2, {'money':1100,'mana':10,'steel':40,'happiness':82}),
    ('Slytherin',1, {'money':1410,'influence':26}),
    ('Slytherin',2, {'money':1570,'mana':10,'influence':14,'oil':22}),
    ('Ravenclaw',1, {'money':1264,'mana':40}),
    ('Ravenclaw',2, {'money':1214,'mana':20,'factories':5}),
    ('Hufflepuff',1, {'money':1470,'mana':16,'happiness':90}),
    ('Hufflepuff',2, {'money':1320,'mana':14,'oil':36,'exempt_ships':3}),
    ('Ministry of Magic',1, {'money':1550,'influence':25,'happiness':66}),
    ('Ministry of Magic',2, {'money':1490,'influence':22,'steel':40,'exempt_divisions':6}),
    ('Death Eaters',1, {'money':905,'mana':46,'happiness':43}),
    ('Death Eaters',2, {'money':890,'mana':26,'steel':46,'exempt_divisions':7}),
])
def test_all_immediate_faction_decisions_have_distinct_executable_costs_and_rewards(tmp_path, faction, number, expected):
    manager, app, contexts = _environment_showcase(tmp_path, 'en')
    db = manager.active;db.add_player_country(11, faction)
    service = DecisionWarService(db)
    assert service.select_decision(country=faction, number=number).status == 'saved'
    result = MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
    assert result.applied_decisions[faction]['id'] == db.list_control_decisions(faction)[number-1]['id']
    record = db.snapshot()['countries'][faction]
    balances = {**record['resources'], **record['extra_resources'],
                **{f'exempt_{key}':value for key,value in record['cap_exempt'].items()}}
    for key,value in expected.items():assert balances[key] == value, (key, balances)
    assert service.select_decision(country=faction, number=number).status == ('saved' if number == 1 else 'already_used')
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.parametrize('faction', FACTIONS)
@pytest.mark.parametrize('number', [1,2])
def test_immediate_faction_decisions_reject_unfunded_selection_without_state_changes(tmp_path, faction, number):
    manager, app, contexts = _environment_showcase(tmp_path, 'en')
    db = manager.active;db.add_player_country(11, faction)
    db.commit(lambda state: (state['countries'][faction]['resources'].update(money=0,happiness=0),
                             state['countries'][faction]['extra_resources'].update(mana=0,influence=0)))
    before = db.snapshot()
    assert DecisionWarService(db).select_decision(country=faction, number=number).status == 'conditions_not_met'
    assert db.snapshot() == before


def test_standard_resource_and_building_labels_come_from_authoritative_locales(tmp_path):
    manager, app, contexts = _environment_showcase(tmp_path, 'en')
    seed = load_showcase_seed()
    for language in ('en', 'uk'):
        overrides = seed['locale_overrides'][language]
        assert set(overrides['resources']) == {'mana', 'influence'}
        assert 'buildings' not in overrides
        manager.active.set_player_language(11, language)
        translate = get_translator(contexts[11], 11)
        for context in ('resources', 'buildings'):
            for key, label in LOCALES[language][context].items():
                assert translate(context, key) == label
        assert translate('resources', 'mana') == ('Mana' if language == 'en' else 'Мана')
        assert translate('resources', 'influence') == ('Influence' if language == 'en' else 'Вплив')
    for mode in ('normal', 'testing'):
        manager.switch(app, mode=mode, actor_user_id=91)
        for language in ('en', 'uk'):
            manager.active.register_player(11)
            manager.active.set_player_language(11, language)
            translate = get_translator(contexts[11], 11)
            for context in ('resources', 'buildings'):
                for key, label in LOCALES[language][context].items():
                    assert translate(context, key) == label


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('context,key', [('resources', 'money'), ('resources', 'factories'),
                                         ('buildings', 'factory')])
def test_seed_rejects_reintroduced_standard_resource_or_building_overrides(tmp_path, monkeypatch, language, context, key):
    seed = load_showcase_seed()
    seed['locale_overrides'][language].setdefault(context, {})[key] = 'Forbidden magical alias'
    path = tmp_path / 'aliased-seed.json'
    path.write_text(json.dumps(seed))
    monkeypatch.setattr('bot.showcase.SHOWCASE_SEED', path)
    with pytest.raises(ValueError):
        load_showcase_seed()


def test_terminology_refinement_preserves_entire_mechanical_dataset():
    seed = load_showcase_seed()
    # Fingerprint of d86357eeed92, ignoring only the removed standard aliases
    # and description fields reviewed for resource wording in this refinement.
    # Other EN/UK campaign prose, names and stable catalogue keys stay protected.
    for contexts in seed['locale_overrides'].values():
        contexts.pop('buildings', None)
        contexts['resources'] = {key: value for key, value in contexts['resources'].items()
                                 if key not in LOCALES['en']['resources']}
        contexts['campaign'] = {key: value for key, value in contexts['campaign'].items()
            if not (key.startswith(('decision:', 'spirit:')) and key.endswith('.description'))}
    for decisions in seed['control_decisions'].values():
        for decision in decisions:
            del decision['description']
    for spirit in seed['spirits'].values():
        del spirit['description']
    for trigger in seed['trigger_definitions'].values():
        if trigger['action']['kind'] == 'resolution':
            del trigger['action']['description']
    canonical = json.dumps(seed, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    assert hashlib.sha256(canonical).hexdigest() == '65e9d4e000bde68c608c29c86ce7a4e6fb191d18c5e9cd8c31060ef172c296f6'


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('resource,building', [('factories', 'factory'),
    ('military_factories', 'military_factory'), ('shipyards', 'shipyard')])
async def test_standard_building_buttons_prices_and_purchase_confirmation_after_language_switch(tmp_path, language, resource, building):
    manager, app, contexts = _environment_showcase(tmp_path, language)
    db, context = manager.active, contexts[11]
    db.add_player_country(11, 'Gryffindor')
    query = _query(actor=11)
    rendered = _record(query, context)
    for current in (language, 'uk' if language == 'en' else 'en'):
        await _route(context, query, 'language:set:' + current)
        rendered.clear()
        await _route(context, query, 'menu:my_country')
        button = next(button for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                      for button in row if (button.callback_data or '').endswith(':buy:' + resource))
        cost = context.application.bot_data['config'].purchase_prices.dict()[resource]
        assert LOCALES[current]['buildings'][building] in button.text
        assert str(cost) in button.text
        before = db.snapshot()['countries']['Gryffindor']['resources']
        await _route(context, query, button.callback_data)
        confirmation = query.message.reply_text.await_args.args[0]
        _assert_resource_labels(confirmation, current, [resource, 'money'])
        assert str(cost) in confirmation
        _assert_language(rendered, current, load_showcase_seed())
        after = db.snapshot()['countries']['Gryffindor']['resources']
        expected = dict(before)
        expected['money'] -= cost
        expected[resource] += 1
        assert after == expected
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_existing_showcase_aliases_survive_switch_and_reset_preserves_exact_backup(tmp_path, language):
    from test_showcase_mode import _confirm_mode
    manager, app, contexts = _environment(tmp_path, language)
    previous = load_showcase_seed()
    previous['sysadmins'] = [91]
    previous['locale_overrides']['en']['resources']['money'] = 'Galleons'
    previous['locale_overrides']['uk']['resources']['money'] = 'Ґалеони'
    legacy = Database(path=manager.showcase_path, remote_mirror=None)
    legacy.replace_data(previous)
    legacy.register_player(11)
    legacy.add_player_country(11, 'Gryffindor')
    legacy.set_player_language(11, language)
    before, content = legacy.snapshot(), legacy.path.read_bytes()
    normal = manager.normal.path.read_bytes()
    manager.switch(app, mode='showcase', actor_user_id=91)
    assert manager.active.snapshot() == before and manager.active.path.read_bytes() == content
    assert get_translator(contexts[11], 11)('resources', 'money') == ('Galleons' if language == 'en' else 'Ґалеони')
    query = _query(actor=91)
    _record(query, contexts[91])
    await _confirm_mode(contexts[91], query, 'reset')
    backup = next(manager.showcase_backups.glob('*.json'))
    assert json.loads(backup.read_text()) == before
    expected = load_showcase_seed()
    expected['sysadmins'] = [91]
    assert manager.active.snapshot() == expected
    assert manager.normal.path.read_bytes() == normal and not manager.testing_path.exists()
    manager.active.register_player(11)
    manager.active.set_player_language(11, language)
    assert get_translator(contexts[11], 11)('resources', 'money') == LOCALES[language]['resources']['money']
