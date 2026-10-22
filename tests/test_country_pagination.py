"""Synthetic Markdown country rendering through real callback navigation."""
import importlib
from types import SimpleNamespace

import pytest
from telegram.constants import ParseMode

from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.wt_rules import global_values
from bot.presentation import describe_building_purchases, describe_country, paginate_html, paginate_markdown_html
from bot.telegram.country import _active_spirits, _country_purchase_assessments
from bot.telegram.common import PURCHASABLE_BUILDINGS, _building_label_parts
from bot.utils import build_country
from capability_test_support import make_world, own, telegram_context, callback_query
from telegram_html_assertions import assert_telegram_html

main = importlib.import_module('bot.main')
COUNTRY = 'Beta'
ACTOR = 22
ROWS = ((17, 'Copper & <alloy>'), (29, '🧭 Маршрут'), (43, '😀 Reserve'))
DESCRIPTION = '''## Synthetic ledger 🧭

**Bold & visible**; *italic <detail>*; `value < 5 & ready`.

| Quantity | Cargo |
| --- | --- |
''' + '\n'.join(f'| {quantity} | {label} |' for quantity, label in ROWS) + '''

> A quoted instruction & literal <notice>.

- First item 😀
- Second item — Україна

[Reference](https://example.invalid/guide?q=1&x=2)

```
<record> & 😀
```

<strong>Literal source HTML</strong>
'''


@pytest.fixture
def game(tmp_path):
    db, config = make_world(tmp_path / 'pagination.json')
    own(db)
    db.set_country_description(COUNTRY, DESCRIPTION)
    db.set_resource_cap('divisions', {'per_resource': {'steel': 1}})
    db.set_resource_cap('influence', {'min': 0, 'max': 8})
    db.commit(lambda state: state['countries']['Beta'].update(
        cap_exempt={'divisions': 120, 'ships': 0}, resource_caps={'influence': {'max': 6}}))
    return db, config


def assert_table(visible):
    for quantity, label in ROWS:
        assert f'• Quantity: {quantity}\nCargo: {label}' in visible


def callbacks(query):
    return [button for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
            for button in row]


def setup_route(db, config, language):
    db.set_player_language(ACTOR, language)
    return telegram_context(db, config), callback_query(ACTOR)


async def route(context, query, data=None):
    if data is not None:
        query.data = data
    await main.handle_callback(SimpleNamespace(callback_query=query), context)


def expected_country(db, context, language):
    state = db.snapshot()
    country = build_country(state['countries'][COUNTRY], active_spirits=_active_spirits(state, COUNTRY))
    translate = context.application.bot_data['i18n'].get_translator(language)
    labels = {r: ' '.join(_building_label_parts(r, translator=translate)) for r in PURCHASABLE_BUILDINGS}
    purchases = _country_purchase_assessments(context.application.bot_data['config'], country, snapshot=state)
    return describe_country(
        build_country(state['countries'][COUNTRY], active_spirits=_active_spirits(state, COUNTRY)),
        global_values(state), global_caps=state.get('resource_caps', {}), effective_modifiers=resolve_effective_modifiers(state, COUNTRY),
        translator=translate) + '\n\n' + describe_building_purchases(list(purchases.values()), labels, translate)


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_markdown_tables_and_country_details_are_telegram_safe(game, language):
    db, config = game
    context, _ = setup_route(db, config, language)
    state, disk = db.snapshot(), db.path.read_bytes()
    rendered = expected_country(db, context, language)
    visible = ''.join(assert_telegram_html(page, limit=3500) for page in paginate_html(rendered))
    assert_table(visible)
    markdown_visible = ''.join(assert_telegram_html(page, limit=1800)
                               for page in paginate_markdown_html(DESCRIPTION))
    assert_table(markdown_visible)
    for fragment in ('Bold & visible', 'italic <detail>', 'value < 5 & ready',
                     'quoted instruction & literal <notice>', 'Україна',
                     '<record> & 😀', '<strong>Literal source HTML</strong>'):
        assert fragment in visible and fragment in markdown_visible
    assert '<b>Bold &amp; visible</b>' in rendered
    assert '<i>italic &lt;detail&gt;</i>' in rendered
    assert '<code>value &lt; 5 &amp; ready</code>' in rendered
    assert '<a href=' in rendered and 'example.invalid' in rendered
    assert db.snapshot() == state and db.path.read_bytes() == disk


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('selector', [False, True])
async def test_my_country_and_paginated_multi_country_selection(game, language, selector):
    db, config = game
    if selector:
        # Seven owned countries are the minimum for the six-item selector to page.
        db.add_player_country(ACTOR, 'Alpha')
        for index in range(5):
            name = f'0 Peer {index} <&> 🧭'
            db.create_country(name, {'flag': '🧭', 'resources': {}})
            db.add_player_country(ACTOR, name)
    context, query = setup_route(db, config, language)
    before, disk = db.snapshot(), db.path.read_bytes()
    translate = context.application.bot_data['i18n'].get_translator(language)
    await route(context, query)
    if selector:
        first = query.edit_message_text.await_args.args[0]
        assert not any(button.text == COUNTRY for button in callbacks(query))
        next_button = next(button.callback_data for button in callbacks(query)
                           if button.text == translate('admin_list_navigation', 'next'))
        await route(context, query, next_button)
        previous = next(button.callback_data for button in callbacks(query)
                        if button.text == translate('admin_list_navigation', 'prev'))
        await route(context, query, previous)
        assert query.edit_message_text.await_args.args[0] == first
        next_button = next(button.callback_data for button in callbacks(query)
                           if button.text == translate('admin_list_navigation', 'next'))
        await route(context, query, next_button)
        selected = next(button.callback_data for button in callbacks(query) if button.text == COUNTRY)
        assert selected.startswith('country:choose:')
        await route(context, query, selected)
    call = query.edit_message_text.await_args
    assert call.kwargs['parse_mode'] == ParseMode.HTML
    assert_table(assert_telegram_html(call.args[0], limit=3500))
    assert {flow['country'] for flow in context.user_data['player_country_flows'].values()
            if flow['country'] is not None} == {COUNTRY}
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_complete_country_pages_previous_next_and_stale_authority(game, language):
    db, config = game
    paragraphs = [f'\n\n**Segment {index:02}** ' + '🧭 & <visible cell> ' * 8 for index in range(40)]
    db.set_country_description(COUNTRY, DESCRIPTION + ''.join(paragraphs) + '\nFINAL-SENTINEL')
    context, query = setup_route(db, config, language)
    before, disk = db.snapshot(), db.path.read_bytes()
    expected = assert_telegram_html(expected_country(db, context, language), limit=20000)
    translate = context.application.bot_data['i18n'].get_translator(language)
    await route(context, query)
    pages = []
    while True:
        pages.append(assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500))
        next_button = next((button.callback_data for button in callbacks(query)
                            if ':page:' in button.callback_data and
                            button.text == translate('admin_list_navigation', 'next')), None)
        if next_button is None:
            break
        await route(context, query, next_button)
    assert len(pages) >= 3
    assert ''.join(pages) == expected
    assert translate('country_purchase', 'heading') in ''.join(pages)
    assert translate('country', 'limits_heading') in expected
    assert translate('country', 'limits_pools', exempt=120, total=130) in expected
    assert ''.join(pages).count('FINAL-SENTINEL') == 1
    assert_table(''.join(pages))
    assert db.snapshot() == before and db.path.read_bytes() == disk
    previous = next(button.callback_data for button in callbacks(query)
                    if ':page:' in button.callback_data and
                    button.text == translate('admin_list_navigation', 'prev'))
    await route(context, query, previous)
    assert assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500) == pages[-2]
    forward = next(button.callback_data for button in callbacks(query)
                   if ':page:' in button.callback_data and
                   button.text == translate('admin_list_navigation', 'next'))
    await route(context, query, forward)
    assert assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500) == pages[-1]
    assert db.snapshot() == before and db.path.read_bytes() == disk

    # A stolen token and an expired session are rejected without redrawing or writing.
    query.from_user.id = 11
    query.edit_message_text.reset_mock()
    await route(context, query, forward)
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs['show_alert'] is True
    query.from_user.id = ACTOR
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db.remove_player_country(ACTOR, COUNTRY)
    revoked, revoked_disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, forward)
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs['show_alert'] is True
    assert db.snapshot() == revoked and db.path.read_bytes() == revoked_disk
    db.add_player_country(ACTOR, COUNTRY)
    context.user_data.clear()
    restored, restored_disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, forward)
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs['show_alert'] is True
    assert db.snapshot() == restored and db.path.read_bytes() == restored_disk
