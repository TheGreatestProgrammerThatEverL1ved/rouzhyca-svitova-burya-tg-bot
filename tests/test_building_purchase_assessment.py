"""G8: explicit expected prices/statuses, transactional parity and private UI."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application.countries import CountryService
from bot.config import BotConfig
from bot.database import Database, fresh_country_record
from bot.domain.building_purchase import assess_building_purchase
from bot.presentation import describe_building_purchases
from bot.utils import build_country
from bot.telegram import country as ui
from bot.telegram.common import PURCHASABLE_BUILDINGS, _building_label_parts
from capability_test_support import callback_query, telegram_context
from telegram_html_assertions import assert_telegram_html

BUILDINGS = [(resource, meta['modifier_key']) for resource, meta in PURCHASABLE_BUILDINGS.items()]


def world(tmp_path, *, money=1000, amount=0, caps=None, overrides=None, wt=0):
    db = Database(path=tmp_path / 'purchase.json', remote_mirror=None)
    db.replace_data({'countries': {'A': fresh_country_record({
        'name': 'A', 'resources': {'money': money, 'steel': 10,
            **{resource: amount for resource, _ in BUILDINGS}},
        'resource_caps': overrides or {},
    })}, 'players': {'1': {'user_id': 1, 'registered': True, 'countries': ['A']}},
        'resource_caps': caps or {}, 'global_variables': {'move_number': 1, 'tension': wt},
        'campaign_state_seen': True})
    return db


def preview(db, resource='factories', key='factory_cost_multiplier', base=200, factor=1):
    return assess_building_purchase(db.snapshot(), 'A', resource, {resource: base},
                                    {resource: factor}, key)


def buy(db, resource='factories', key='factory_cost_multiplier', base=200, factor=1):
    return CountryService(db).purchase_building_for_player(actor_user_id=1, country='A',
        resource=resource, base_prices={resource: base}, global_modifiers={resource: factor},
        modifier_key=key)


@pytest.mark.parametrize('resource,key', BUILDINGS)
@pytest.mark.parametrize('base,factor,static,wt,expected', [
    (200, 1, 1, 0, 200), (250, 1.2, .5, 50, 180),
    (201, .5, .5, 0, 51), (0, 1, 1, 0, 0), (200, 0, 1, 50, 0),
    (200, 1, 0, 0, 0), (0, 1, 1, 50, 50),
    (250, 1e-200, 1e-200, 0, 1),
])
def test_assessed_prices_all_buildings_and_execution(tmp_path, resource, key, base, factor, static, wt, expected):
    db = world(tmp_path, wt=wt)
    db.commit(lambda s: s['countries']['A']['modifiers'].update({key: static}))
    before, disk = db.snapshot(), db.path.read_bytes()
    item = preview(db, resource, key, base, factor)
    assert (item.status, item.unit_price, item.money, item.current) == ('available', expected, 1000, 0)
    assert (item.base_price, item.wt_surcharge) == (base, 50 if wt >= 50 else 0)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    result = buy(db, resource, key, base, factor)
    assert (result.status, result.cost, result.after) == (
        'success', expected, {'money': 1000 - expected, resource: 1})


@pytest.mark.parametrize('resource,key', BUILDINGS)
def test_spirit_conditional_country_global_and_live_wt_compose_before_rounding(tmp_path, resource, key):
    db = world(tmp_path, wt=60)
    db.commit(lambda s: (s['countries']['A']['modifiers'].update({key: .5}),
        s.update(spirits={'s': dict(id='s', revision=1, name='Synthetic', description='',
            country='A', active=True, modifiers={key: .5})},
        campaign_modifiers=[dict(id='c', name='Synthetic', enabled=True, target_mode='one',
            target_countries=['A'], modifier_key=key, multiplier=.5,
            conditions=['money >= 900'])])))
    # (250 + 50) * 1.2 * .5 * .5 * .5 = 45; no WT receipt needed.
    assert not db.snapshot()['wt_threshold_receipts']
    assert preview(db, resource, key, 250, 1.2).unit_price == 45
    db.commit(lambda s: s['countries']['A']['resources'].update(money=800))
    assert preview(db, resource, key, 250, 1.2).unit_price == 90
    db.commit(lambda s: s['spirits']['s'].update(active=False))
    assert preview(db, resource, key, 250, 1.2).unit_price == 180
    db.commit(lambda s: s['global_variables'].update(tension=49))
    assert preview(db, resource, key, 250, 1.2).unit_price == 150
    assert buy(db, resource, key, 250, 1.2).cost == 150


@pytest.mark.parametrize('resource,key', BUILDINGS)
@pytest.mark.parametrize('value', [-1, float('nan'), float('inf'), -float('inf'),
    'bad', None, True, '1e-999', 10 ** 400])
@pytest.mark.parametrize('location', ['base', 'global', 'country'])
def test_invalid_prices_are_safe_unavailable_and_rejections_never_write(tmp_path, resource, key, value, location):
    db = world(tmp_path)
    base, factor = 200, 1
    if location == 'base':
        base = value
    elif location == 'global':
        factor = value
    else:
        db.commit(lambda s: s['countries']['A']['modifiers'].update({key: value}))
    disk = db.path.read_bytes()
    # Compare serialized state too: NaN does not have ordinary equality semantics.
    before = repr(db.snapshot())
    write = Mock(side_effect=AssertionError('rejection wrote a file'))
    db._write = write
    item = preview(db, resource, key, base, factor)
    assert (item.status, item.unit_price) == ('unavailable', None)
    assert buy(db, resource, key, base, factor).status == 'unavailable'
    assert repr(db.snapshot()) == before and db.path.read_bytes() == disk
    write.assert_not_called()


@pytest.mark.parametrize('resource,key', BUILDINGS)
def test_missing_and_overflowing_prices(tmp_path, resource, key):
    db = world(tmp_path)
    assert assess_building_purchase(db.snapshot(), 'A', resource, {}, {}, key).status == 'unavailable'
    assert preview(db, resource, key, 1e308, 2).status == 'unavailable'
    db.commit(lambda s: s['countries']['A']['modifiers'].update({key: 1e200}))
    assert preview(db, resource, key, 1, 1e200).status == 'unavailable'


# Each expected result is independent of the helper/service implementation.
CASES = [
    # money, saved amount, globals, override, disabled, base, status, purchase ceiling
    (1000, 0, {}, {}, False, 200, 'available', None),
    (200, 0, {}, {}, False, 200, 'available', None),
    (199, 0, {}, {}, False, 200, 'insufficient', None),
    (1000, 2, {'max': 3}, {}, False, 200, 'available', 3),
    (1000, 3, {'max': 3}, {}, False, 200, 'capped', 3),
    (1000, 4, {'max': 3}, {}, False, 200, 'capped', 3),
    (1000, 0, {'max': 0}, {}, False, 0, 'capped', 0),
    (0, 0, {}, {}, False, 0, 'available', None),
    (1000, 2, {'max': 0}, {'max': 3}, False, 200, 'available', 3),
    (1000, 3, {'max': 10}, {'max': 3}, False, 200, 'capped', 3),
    (1000, 9, {'per_resource': {'steel': 1}}, {}, False, 200, 'available', 10),
    (1000, 10, {'per_resource': {'steel': 1}}, {}, False, 200, 'capped', 10),
    # Deducting 200 leaves money=800: the ceiling is 8, not the static 10.
    (1000, 8, {'per_resource': {'money': .01}}, {}, False, 200, 'capped', 8),
    (1000, 7, {'per_resource': {'money': .01}}, {}, False, 200, 'available', 8),
    (0, 0, {'max': 0}, {}, False, 200, 'insufficient', None),
    (0, 0, {'max': 0}, {}, False, -1, 'unavailable', None),
    (0, 0, {'max': 0}, {}, True, -1, 'disabled', None),
    # Minimum enforcement can also prevent the exact requested output surviving.
    (1000, 0, {'min': 3}, {}, False, 200, 'capped', None),
]


@pytest.mark.parametrize('resource,key', BUILDINGS)
@pytest.mark.parametrize('money,amount,cap,override,disabled,base,status,ceiling', CASES)
def test_availability_precedence_projection_and_service_parity(tmp_path, resource, key, money,
        amount, cap, override, disabled, base, status, ceiling):
    db = world(tmp_path, money=money, amount=amount,
               caps={resource: cap, 'money': {'max': 100}},
               overrides={resource: override} if override else {})
    if disabled:
        db.commit(lambda s: s['countries']['A'].update(disabled_resources=[resource]))
    before, disk = db.snapshot(), db.path.read_bytes()
    item = preview(db, resource, key, base)
    assert (item.status, item.ceiling) == (status, ceiling)
    assert item.headroom == (None if ceiling is None else max(0, ceiling - amount))
    assert db.snapshot() == before and db.path.read_bytes() == disk
    result = buy(db, resource, key, base)
    assert result.status == ('success' if status == 'available' else status)
    if status == 'available':
        after = db.snapshot()
        assert result.cost == item.unit_price
        assert result.after == {'money': money - item.cost, resource: amount + 1}
        facts = list(after['event_facts'].values())
        assert [f['kind'] for f in facts] == (['resource_changed'] * (1 if item.cost == 0 else 2)
                                             + ['construction_completed'])
        assert facts[-1]['payload'] == {'resource': resource, 'quantity': 1}
        assert Database(path=db.path, remote_mirror=None).snapshot() == after
    else:
        assert db.snapshot() == before and db.path.read_bytes() == disk


def test_read_only_legacy_maps_and_concurrent_previews_do_not_reserve_purchase(tmp_path):
    db = world(tmp_path, caps={'factories': {'max': 1}})
    state = db.snapshot()
    state['countries']['A'].pop('extra_resources')
    state['countries']['A']['resources'].pop('factories')
    before = deepcopy(state)
    assert assess_building_purchase(state, 'A', 'factories', {'factories': 0}, {},
                                    'factory_cost_multiplier').status == 'available'
    assert state == before
    barrier = Barrier(2)
    def race(_):
        assert preview(db).status == 'available'
        barrier.wait()
        return buy(db).status
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(race, range(2))) == ['capped', 'success']
    assert db.snapshot()['countries']['A']['resources']['money'] == 800
    assert len(db.snapshot()['event_facts']) == 3


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('status', ['available', 'free', 'disabled', 'capped', 'insufficient', 'unavailable'])
async def test_country_text_buttons_labels_overrides_and_unrelated_actions(tmp_path, language, status):
    db = world(tmp_path, money=180 if status == 'insufficient' else 1000)
    db.set_player_language(1, language)
    def setup(state):
        country = state['countries']['A']
        if status == 'disabled':
            country['disabled_resources'] = list(PURCHASABLE_BUILDINGS)
        if status == 'capped':
            country['resource_caps'] = {r: {'max': 0} for r in PURCHASABLE_BUILDINGS}
        if status == 'unavailable':
            country['modifiers'] = {key: 'bad' for _, key in BUILDINGS}
        country['deals'] = [{'id': 'steel', 'label': 'Steel', 'resource': 'steel',
                              'price_per_unit': 10, 'max_per_move': 5}]
    db.commit(setup)
    db.upsert_control_decision('A', {'number': 1, 'name': 'Wait', 'enabled': True})
    config = BotConfig(bot_token='fake', enable_i18n=True,
        purchase_prices={r: 0 if status == 'free' else 200 for r in PURCHASABLE_BUILDINGS})
    context = telegram_context(db, config)
    context.application.bot_data['resource_emojis'] = {
        'factories': '🛠', 'military_factories': '🏭', 'shipyards': '⚓'}
    query = callback_query(1)
    query.message.reply_text = AsyncMock()
    before, disk = db.snapshot(), db.path.read_bytes()
    await ui.show_country_view(query, context, config, db)
    call = query.edit_message_text.await_args
    visible = assert_telegram_html(call.args[0], limit=3500)
    buttons = [b for row in call.kwargs['reply_markup'].inline_keyboard for b in row]
    buys = [b for b in buttons if ':buy:' in b.callback_data]
    assert len(buys) == (3 if status in {'available', 'free'} else 0)
    translate = context.application.bot_data['i18n'].get_translator(language)
    key = {'free': 'available', 'unavailable': 'unpriced', 'capped': 'cap_reached'}.get(status, status)
    assert translate('country_purchase', key, money=180, current=0, maximum=0) in visible
    for resource in PURCHASABLE_BUILDINGS:
        emoji, name = _building_label_parts(resource, context.application.bot_data['resource_emojis'], translator=translate)
        assert f'{emoji} {name}' in visible
    assert any(':deal:' in b.callback_data for b in buttons)
    for action in (':decisions', ':wars:0', ':back', 'menu:main'):
        assert any(b.callback_data.endswith(action) for b in buttons)
    assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db.set_locale_override(language, 'country_purchase', 'heading', '<Purchase & preview>')
    await ui.show_country_view(query, context, config, db)
    assert '<Purchase & preview>' in assert_telegram_html(query.edit_message_text.await_args.args[0])
    assert '&lt;Purchase &amp; preview&gt;' in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('change,status', [('funds', 'insufficient'), ('cap', 'capped'),
    ('disabled', 'disabled'), ('price', 'unavailable'), ('wt', 'insufficient'),
    ('ownership', 'unauthorized')])
async def test_render_then_change_rechecks_live_state_and_refreshes(tmp_path, language, change, status):
    db = world(tmp_path, money=200)
    db.set_player_language(1, language)
    config = BotConfig(bot_token='fake', enable_i18n=True)
    context, query = telegram_context(db, config), callback_query(1)
    query.message.reply_text = AsyncMock()
    await ui.show_country_view(query, context, config, db)
    button = next(b.callback_data for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                  for b in row if b.callback_data.endswith(':buy:factories'))
    def mutate(state):
        record = state['countries']['A']
        if change == 'funds':
            record['resources']['money'] = 0
        elif change == 'cap':
            record['resource_caps'] = {'factories': {'max': 0}}
        elif change == 'disabled':
            record['disabled_resources'] = ['factories']
        elif change == 'price':
            record['modifiers']['factory_cost_multiplier'] = 'bad'
        elif change == 'wt':
            state['global_variables']['tension'] = 50
        else:
            state['players']['1']['countries'] = []
    db.commit(mutate)
    before, disk = db.snapshot(), db.path.read_bytes()
    query.edit_message_text.reset_mock()
    await ui.handle_country_actions(query, button.split(':')[1:], context, config, db, menu_handler=None)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    answer = query.answer.await_args
    assert answer.kwargs['show_alert'] is True and len(answer.args[0]) <= 200
    if status == 'unauthorized':
        query.edit_message_text.assert_not_awaited()
    else:
        assert query.edit_message_text.await_count == 1
        assert not any(b.callback_data.endswith(':buy:factories')
            for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for b in row)


def test_actual_synthetic_wt_examples(tmp_path):
    db = world(tmp_path, money=180, amount=3, caps={'shipyards': {'max': 3}}, wt=50)
    # Factory costs 125 and is available; military costs 300; shipyard costs 150
    # and is capped. Funds win over caps whenever both prevent purchasing.
    config = BotConfig(bot_token='fake', enable_i18n=True,
        purchase_price_modifiers={'factories': .5, 'shipyards': .5})
    context = telegram_context(db, config)
    items = ui._country_purchase_assessments(config,
        build_country(db.snapshot()['countries']['A']),
        snapshot=db.snapshot())
    assert [(x.status, x.unit_price) for x in items.values()] == [
        ('available', 125), ('insufficient', 300), ('capped', 150)]
    for language in ('en', 'uk'):
        translate = context.application.bot_data['i18n'].get_translator(language)
        labels = {r: ' '.join(_building_label_parts(r, translator=translate)) for r in items}
        rendered = describe_building_purchases(list(items.values()), labels, translate)
        visible = assert_telegram_html(rendered)
        assert '200' in visible and '250' in visible and '50' in visible
        assert '125' in visible and '300' in visible and '150' in visible and '3 / 3' in visible
        assert translate('country_purchase', 'insufficient', money=180) in visible


@pytest.mark.parametrize('kind', ['spirit', 'conditional'])
@pytest.mark.parametrize('value', [-1, float('nan'), float('inf'), 'bad', None, True, '1e-999', 10 ** 400])
def test_invalid_dynamic_price_assessment_preserves_rejection_order(tmp_path, kind, value):
    db = world(tmp_path, money=0, caps={'factories': {'max': 0}})
    def configure(state):
        if kind == 'spirit':
            state['spirits'] = {'s': dict(id='s', revision=1, name='Synthetic',
                description='', country='A', active=True, modifiers={'factory_cost_multiplier': value})}
        else:
            state['campaign_modifiers'] = [dict(id='c', name='Synthetic', enabled=True,
                target_mode='one', target_countries=['A'], modifier_key='factory_cost_multiplier',
                multiplier=value, conditions=[])]
    db.commit(configure)
    before, disk = repr(db.snapshot()), db.path.read_bytes()
    assert preview(db, base=0).status == 'unavailable'
    assert buy(db, base=0).status == 'unavailable'
    assert repr(db.snapshot()) == before and db.path.read_bytes() == disk


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_wt_base_display_preserves_significant_digits(tmp_path, language):
    db = world(tmp_path, wt=50)
    item = preview(db, base=2000001)
    translate = telegram_context(db, BotConfig(bot_token='fake', enable_i18n=True)).application.bot_data[
        'i18n'].get_translator(language)
    visible = assert_telegram_html(describe_building_purchases([item], {'factories': 'Factory'}, translate))
    assert '2000001' in visible and '2000051' in visible
