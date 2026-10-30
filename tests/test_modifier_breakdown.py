"""G15b: authoritative products, conservative disclosure and live private views."""
from copy import deepcopy
from fractions import Fraction

import pytest

from bot.database import Database
from bot.domain.campaign_modifiers import (
    PURCHASE_MODIFIER_KEYS, SUPPORTED_MODIFIER_KEYS, resolve_all_effective_modifiers,
    resolve_effective_modifiers, resolve_purchase_modifier,
)
from bot.domain.modifier_breakdown import assess_modifier_breakdown
from bot.domain.pricing import pricing_product
from bot.i18n import I18nManager
from bot.modifier_presentation import describe_modifier_breakdown
from bot.presentation import modifier_label, paginate_html
from bot.telegram import country as workflow
from capability_test_support import make_world, own, telegram_context, callback_query
from telegram_html_assertions import assert_telegram_html

pytestmark = pytest.mark.core


def modifier(ident='factor', key='factory_production', **changes):
    return dict(dict(id=ident, name=f'Factor {ident}', revision=1, enabled=True,
                     target_mode='one', target_countries=['Beta'], modifier_key=key,
                     multiplier=1.5, conditions=[]), **changes)


def spirit(ident='spirit', key='factory_production', **changes):
    return dict(dict(id=ident, name=f'Spirit {ident}', revision=1, country='Beta',
                     active=True, description='', modifiers={key: 2}), **changes)


def world(tmp_path):
    db, config = make_world(tmp_path / 'world.json')
    own(db)
    return db, config


def values(state, country='Beta'):
    return {item.key: item for item in assess_modifier_breakdown(state, country)}


def product(item, *, production=False):
    factors = [item.base] + [entry.multiplier for entry in item.contributors
        if entry.status == 'active' or (entry.status == 'core_duplicate' and not production)]
    if item.key in PURCHASE_MODIFIER_KEYS:
        return pricing_product(factors)
    result = factors[0]
    for factor in factors[1:]:
        result *= factor
    return result


@pytest.mark.parametrize('key', SUPPORTED_MODIFIER_KEYS)
def test_every_product_matches_authority_including_order_aliases_and_multiple_sources(tmp_path, key):
    db, config = world(tmp_path)
    state = db.snapshot()
    state['countries']['Beta']['modifiers'] = {key: 1.25, 'income_multiplier': 9, 'unknown': 700}
    # Deliberately insert in reverse order. This protects float composition order.
    state['campaign_modifiers'] = [modifier('z', key, multiplier=1.3), modifier('a', key, multiplier=1.1)]
    state['spirits'] = {'z': spirit('z', key, modifiers={key: 1.7}),
                        'a': spirit('a', key, modifiers={key: 1.4})}
    before = deepcopy(state)
    item = values(state, 'beta')[key]
    assert [entry.name for entry in item.contributors] == ['Factor a', 'Factor z', 'Spirit a', 'Spirit z']
    expected = (resolve_purchase_modifier(state, 'Beta', key) if key in PURCHASE_MODIFIER_KEYS
                else resolve_effective_modifiers(state, 'Beta')[key])
    translate = I18nManager(config).get_translator('en')
    rendered = describe_modifier_breakdown(state, 'Beta', translate, include_neutral=True)
    section = rendered.split(f'<b>{modifier_label(key, translate)}</b>\n', 1)[1].split('\n\n')[0]
    assert f'Configured contributor product: 1.25 × 1.1 × 1.3 × 1.4 × 1.7 = ×{str(expected).removesuffix(".0")}' in section
    assert item.base == 1.25
    assert item.effective == product(item) == expected
    assert item.production is None if key in PURCHASE_MODIFIER_KEYS else (
        item.production == product(item, production=True) == resolve_all_effective_modifiers(
            state, for_production=True)['Beta'][key])
    assert state == before
    assert assess_modifier_breakdown(state, 'missing') == ()


@pytest.mark.parametrize('base,expected,source', [
    ({'income_multiplier': 1.3}, 1.3, 'base_alias'),
    ({'income_multiplier': 9, 'factory_production': 1.2}, 1.2, 'base_canonical'),
    ({'factory_production': 'broken'}, 1, 'base'),
    ({}, 1, 'base'),
])
def test_static_alias_precedence_and_fallback(tmp_path, base, expected, source):
    db, _ = world(tmp_path)
    state = db.snapshot()
    state['countries']['Beta']['modifiers'] = base
    item = values(state)['factory_production']
    assert (item.base, item.effective, item.base_source) == (expected, expected, source)


@pytest.mark.parametrize('happiness', [99, 100, 101])
@pytest.mark.parametrize('guard', [
    'happiness == 100', 'happiness >= 100', 'happiness > 99', '100 <= happiness',
    'Beta.happiness == 100',
    {'compare': {'left': {'resource': {'country': 'acting', 'name': 'happiness'}},
                 'op': '==', 'right': {'number': 100}}},
    {'any': [ {'compare': {'left': {'number': 100}, 'op': '<=',
                          'right': {'resource': {'country': {'fixed': 'Beta'}, 'name': 'happiness'}}}}]},
])
def test_core_happiness_copies_are_explained_but_never_counted_twice(tmp_path, happiness, guard):
    db, config = world(tmp_path)
    state = db.snapshot()
    state['countries']['Beta']['resources']['happiness'] = happiness
    state['countries']['Alpha']['resources']['happiness'] = 100
    state['countries']['Beta']['modifiers']['factory_production'] = 1.25
    state['campaign_modifiers'] = [modifier('copy1', multiplier=2, conditions=[guard]),
                                    modifier('copy2', multiplier=2, conditions=[guard]),
                                    modifier('distinct', multiplier=1.5),
                                    modifier('foreign', multiplier=2, conditions=['Alpha.happiness == 100']),
                                    modifier('compound', multiplier=2, conditions=['happiness >= 100', 'money > 0'])]
    state['spirits'] = {'s': spirit('s')}
    item = values(state)['factory_production']
    assert item.effective == product(item) == resolve_effective_modifiers(state, 'Beta')['factory_production']
    assert item.production == product(item, production=True) == resolve_all_effective_modifiers(
        state, for_production=True)['Beta']['factory_production']
    copies = [entry for entry in item.contributors if entry.name in {'Factor copy1', 'Factor copy2'}]
    assert all(entry.status == 'core_duplicate' for entry in copies) == (happiness == 100)
    assert item.happiness == (2 if happiness == 100 else 1)
    if happiness == 100:
        assert item.production == 1.25 * 1.5 * 2 * 2 * 2
        text = describe_modifier_breakdown(state, 'Beta', I18nManager(config).get_translator('en'))
        assert 'final production multiplier ×30' in text
        assert 'copy of the core happiness bonus' in text


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_inactive_reasons_hide_foreign_definitions_predicates_and_values(tmp_path, language):
    db, config = world(tmp_path)
    state = db.snapshot()
    state['countries']['Alpha']['resources']['oil'] = 987654321
    state['campaign_modifiers'] = [
        modifier('disabled', enabled=False),
        modifier('foreign-target', target_countries=['Alpha'], name='PRIVATE FOREIGN TITLE'),
        modifier('unmet', conditions=['Alpha.oil > 999999999']),
        modifier('missing', conditions=['Missing.oil > 0']),
        modifier('missing-target', target_countries=['Missing']),
        modifier('invalid', multiplier=-1),
    ]
    state['spirits'] = {'own': spirit('own', active=False),
                        'foreign': spirit('foreign', country='Alpha', name='PRIVATE FOREIGN SPIRIT'),
                        'broken': spirit('different-id')}
    translate = I18nManager(config).get_translator(language)
    before = deepcopy(state)
    item = values(state)['factory_production']
    assert [entry.status for entry in item.contributors] == [
        'disabled', 'wrong_target', 'invalid', 'invalid', 'conditions', 'invalid', 'invalid', 'disabled']
    text = describe_modifier_breakdown(state, 'Beta', translate)
    for status in ('disabled', 'wrong_target', 'conditions', 'invalid'):
        assert translate('modifier_breakdown', status) in text
    for secret in ('987654321', '999999999', 'Missing.oil', 'Alpha.oil', 'PRIVATE FOREIGN', 'unknown country'):
        assert secret not in text
    assert item.effective == product(item) == 1
    assert state == before


@pytest.mark.parametrize('structured', [False, True])
def test_invalid_references_never_advertise_a_partial_effective_value(tmp_path, structured):
    db, config = world(tmp_path)
    state = db.snapshot()
    condition = ({'spirit': {'id': 'hidden-missing-spirit', 'state': 'active'}} if structured else
                 {'compare': {'left': {'resource': {'country': {'fixed': 'hidden-missing-country'}, 'name': 'oil'}},
                              'op': '>', 'right': {'number': 987654321}}})
    state['campaign_modifiers'] = [modifier(conditions=[condition])]
    item = values(state)['factory_production']
    assert item.effective is None and item.production is None
    assert item.contributors[0].status == 'invalid'
    with pytest.raises(ValueError):
        resolve_effective_modifiers(state, 'Beta')
    text = describe_modifier_breakdown(state, 'Beta', I18nManager(config).get_translator('en'))
    assert 'Effective value unavailable' in text
    assert 'hidden-missing' not in text and '987654321' not in text


@pytest.mark.parametrize('base,conditional,spirit_factor,expected', [
    (1.25, .5, 2, 1.25), (2, 0, 3, 0), (0, 2, 3, 0),
    (1e-300, 1e-100, 1e300, None),
])
def test_purchase_factors_preserve_zero_and_exact_underflow(tmp_path, base, conditional, spirit_factor, expected):
    db, _ = world(tmp_path)
    state = db.snapshot()
    key = 'factory_cost_multiplier'
    state['countries']['Beta']['modifiers'][key] = base
    state['campaign_modifiers'] = [modifier(key=key, multiplier=conditional)]
    state['spirits'] = {'s': spirit('s', key, modifiers={key: spirit_factor})}
    item = values(state)[key]
    assert item.effective == product(item) == resolve_purchase_modifier(state, 'Beta', key)
    if expected is not None:
        assert item.effective == expected
    else:
        assert isinstance(item.effective, Fraction) and item.effective > 0


@pytest.mark.parametrize('bad_source', ['base', 'campaign', 'malformed_id', 'spirit'])
def test_invalid_purchase_factor_stays_unavailable(tmp_path, bad_source):
    db, _ = world(tmp_path)
    state = db.snapshot()
    key = 'factory_cost_multiplier'
    if bad_source == 'base':
        state['countries']['Beta']['modifiers'][key] = -2
    elif bad_source in {'campaign', 'malformed_id'}:
        state['campaign_modifiers'] = [modifier(
            key=key, multiplier=-2, id=['malformed'] if bad_source == 'malformed_id' else 'factor')]
    else:
        state['spirits'] = {'s': spirit('s', key, modifiers={key: -2})}
    assert values(state)[key].effective is None
    with pytest.raises(ValueError):
        resolve_purchase_modifier(state, 'Beta', key)


def test_duplicate_ids_follow_each_authoritative_resolvers_scope(tmp_path):
    db, _ = world(tmp_path)
    state = db.snapshot()
    state['campaign_modifiers'] = [modifier('same'), modifier('same', 'factory_cost_multiplier', multiplier=3),
                                    modifier('same', multiplier=9)]
    for item in values(state).values():
        expected = (resolve_purchase_modifier(state, 'Beta', item.key) if item.key in PURCHASE_MODIFIER_KEYS
                    else resolve_effective_modifiers(state, 'Beta')[item.key])
        assert item.effective == product(item) == expected


async def country_pages(db, config, context, query, country='Beta'):
    visible = []
    page = 0
    while True:
        await workflow.show_country_view(query, context, config, db, country_name=country, page=page)
        visible.append(assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500))
        buttons = [b for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for b in row]
        if not any(b.callback_data.endswith(f':page:{page + 1}') for b in buttons):
            return '\n'.join(visible)
        page += 1
        assert page < 100


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_player_live_edits_reload_overrides_and_readonly_pages(tmp_path, language):
    db, config = world(tmp_path)
    db.set_player_language(22, language)
    db.upsert_campaign_modifier(modifier(multiplier=1.5))
    context, query = telegram_context(db, config), callback_query(22)

    async def view(expected):
        before, disk = db.snapshot(), db.path.read_bytes()
        text = await country_pages(db, config, context, query)
        translate = context.application.bot_data['i18n'].get_translator(language)
        assert translate('modifier_breakdown', 'heading') in text
        assert translate('modifier_breakdown', 'product', factors=f'{expected} × 1.5', value=str(expected * 1.5).removesuffix('.0')) in text
        assert before == db.snapshot() and disk == db.path.read_bytes()

    await view(1)
    db.commit(lambda state: state['countries']['Beta']['modifiers'].update(factory_production=2))
    await view(2)
    db = Database(path=db.path, remote_mirror=None, enable_i18n=True)
    context.application.bot_data['db'] = db
    await view(2)
    db.set_locale_override(language, 'modifier_breakdown', 'heading', '<Saved & breakdown>')
    text = await country_pages(db, config, context, query)
    assert '<Saved & breakdown>' in text
    # Ownership checks reject the explicitly selected foreign country.
    foreign_query = callback_query(11)
    await workflow.show_country_view(foreign_query, context, config, db, country_name='Beta')
    assert 'Factor factor' not in foreign_query.edit_message_text.await_args.args[0]


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_long_html_and_localization_placeholder_contract(tmp_path, language):
    db, config = world(tmp_path)
    state = db.snapshot()
    state['campaign_modifiers'] = [modifier(str(i), name=f'Factor {i} <&> 😀 ' + 'x' * 160)
                                    for i in range(80)]
    translate = I18nManager(config).get_translator(language)
    rendered = describe_modifier_breakdown(state, 'Beta', translate)
    pages = paginate_html(rendered)
    assert len(pages) > 4
    visible = ''.join(assert_telegram_html(page, limit=3500) for page in pages)
    for i in range(80):
        assert f'Factor {i} <&> 😀' in visible
    custom = lambda ctx, key, **kw: I18nManager(config).translate(ctx, key, language=language,
        overrides={language: {'modifier_breakdown': {'product': '<Product> {factors} = {value}'}}}, **kw)
    assert '&lt;Product&gt;' in describe_modifier_breakdown(state, 'Beta', custom)
    import json
    import string
    from pathlib import Path
    en = json.loads(Path('bot/locales/en.json').read_text())['modifier_breakdown']
    uk = json.loads(Path('bot/locales/uk.json').read_text())['modifier_breakdown']
    assert en.keys() == uk.keys()
    placeholders = lambda value: {name for _, name, _, _ in string.Formatter().parse(value) if name}
    assert {key: placeholders(value) for key, value in en.items()} == {
        key: placeholders(value) for key, value in uk.items()}


@pytest.mark.anyio
async def test_broken_guard_country_view_stays_readonly_and_displays_safe_rejection(tmp_path):
    db, config = world(tmp_path)
    db.upsert_campaign_modifier(modifier(conditions=[{'spirit': {'id': 'private-missing', 'state': 'active'}}]))
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    text = await country_pages(db, config, context, query)
    assert 'Effective value unavailable' in text and 'invalid definition or reference' in text
    assert 'private-missing' not in text
    assert db.snapshot() == before and db.path.read_bytes() == disk
    buttons = [b.callback_data for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for b in row]
    assert not any(':buy:' in value for value in buttons)


@pytest.mark.anyio
async def test_live_spirit_conditions_and_admin_back_refresh_from_saved_state(tmp_path):
    from bot.telegram.admin_router import handle_admin_actions
    db, config = world(tmp_path)
    db.upsert_campaign_modifier(modifier(conditions=['money >= 200']))
    db.commit(lambda state: state['spirits'].update({'s': spirit('s')}))
    context, query = telegram_context(db, config), callback_query(22)
    assert '1 × 1.5 × 2 = ×3' in await country_pages(db, config, context, query)
    db.commit(lambda state: state['spirits']['s'].update(active=False))
    assert '1 × 1.5 = ×1.5' in await country_pages(db, config, context, query)
    db.commit(lambda state: state['countries']['Beta']['resources'].update(money=100))
    text = await country_pages(db, config, context, query)
    assert 'conditions unmet' in text and 'Configured contributor product: 1 = ×1' in text
    db.set_campaign_modifier_enabled('factor', False)
    db.commit(lambda state: state['spirits']['s'].update(active=True, modifiers={'factory_production': 4}))
    assert '1 × 4 = ×4' in await country_pages(db, config, context, query)
    admin = callback_query(100)
    await handle_admin_actions(admin, 'modifiers', context, config, db)
    token = next(token for token, name in context.user_data['admin_state']['keyboard_tokens'][
        'admin:modifiers:country']['values'].items() if name == 'Beta')
    await handle_admin_actions(admin, f'modifiers:country:select:{token}', context, config, db)
    db.commit(lambda state: state['countries']['Beta']['modifiers'].update(factory_production=3))
    before, disk = db.snapshot(), db.path.read_bytes()
    await handle_admin_actions(admin, 'modifiers:breakdown:0', context, config, db)
    assert '3 × 4 = ×12' in admin.edit_message_text.await_args.args[0]
    await handle_admin_actions(admin, 'modifiers:modifier:back', context, config, db)
    assert context.user_data['admin_state']['modifier_values']['factory_production'] == 3
    assert db.snapshot() == before and db.path.read_bytes() == disk
