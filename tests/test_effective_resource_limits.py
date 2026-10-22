"""G7 read-only assessment, authoritative arithmetic and private live rendering."""
from copy import deepcopy

import pytest

from bot.application.resource_caps import CountryResourceCapService, GlobalResourceCapService
from bot.database import Database
from bot.domain.economy import ResourceCapValueError, assess_resource_limits, enforce_caps
from bot.domain.resources import resource_value
from bot.presentation import describe_country, describe_resource_limits, paginate_html
from bot.telegram import country as workflow
from bot.utils import build_country
from capability_test_support import make_world, own, telegram_context, callback_query
from telegram_html_assertions import assert_telegram_html


def record(**changes):
    value = dict(resources={'happiness': 75, 'steel': 60, 'oil': 40,
                            'divisions': 50, 'ships': 30, 'factories': 2},
                 extra_resources={'influence': 9}, resource_caps={}, modifiers={},
                 cap_exempt={'divisions': 20, 'ships': 15}, disabled_resources=[])
    value.update(changes)
    return value


# Explicit expectations independently protect the extracted arithmetic; parity
# additionally checks the actual mutating entry point on isolated copies.
@pytest.mark.parametrize('caps,changes,mods,resource,minimum,maximum,bounded', [
    ({'happiness': {'min': 0, 'max': 100}}, {}, {}, 'happiness', 0, 100, 75),
    ({'happiness': {'min': 80, 'max': 100}}, {}, {}, 'happiness', 80, 100, 80),
    ({'steel': {'min': 10, 'max': 100}}, {'resource_caps': {'steel': {'max': 50}}}, {}, 'steel', 10, 50, 50),
    ({'steel': {'min': 10, 'max': 100}}, {'resource_caps': {'steel': {'min': 70}}}, {}, 'steel', 70, 100, 70),
    ({'steel': {'min': 10, 'max': 100}}, {'resource_caps': {'steel': {'min': None, 'max': ''}}}, {}, 'steel', 10, 100, 60),
    ({'divisions': {'max': 100, 'per_resource': {'steel': 1}}}, {'resource_caps': {'divisions': {'max': 80}}}, {}, 'divisions', None, 60, 50),
    ({'divisions': {'max': 45, 'per_resource': {'steel': 1}}}, {}, {}, 'divisions', None, 45, 45),
    ({'divisions': {'per_resource': {'steel': 1, 'oil': .75}}}, {}, {}, 'divisions', None, 30, 30),
    ({'divisions': {'per_resource': {'steel': 1}}}, {}, {'division_cap_multiplier': 2}, 'divisions', None, 120, 50),
    ({'ships': {'per_resource': {'oil': 1}}}, {}, {'ship_cap_multiplier': .5}, 'ships', None, 20, 20),
    ({'ships': {'per_resource': {'oil': 1}}}, {}, {'ship_cap_multiplier': 0}, 'ships', None, 0, 0),
    ({'divisions': {'per_resource': {'steel': 0}}}, {}, {}, 'divisions', None, 0, 0),
    ({'divisions': {'per_resource': {'steel': -2}}}, {}, {}, 'divisions', None, 0, 0),
    ({'divisions': {'per_resource': {'steel': 1}}}, {}, {'division_cap_multiplier': -1}, 'divisions', None, -60, -60),
    ({'influence': {'min': 0, 'max': 8}}, {}, {}, 'influence', 0, 8, 8),
    ({'influence': {'min': 12}}, {}, {}, 'influence', 12, None, 12),
    ({'ships': {'max': 40}}, {}, {}, 'ships', None, 40, 30),
    ({'divisions': {'min': 5, 'per_resource': {'steel': 0}}}, {}, {}, 'divisions', 5, 0, 0),
    ({'divisions': {'per_resource': {'steel': .3333333333333333}}}, {}, {}, 'divisions', None, 20, 20),
    ({'divisions': {'per_resource': {'steel': .49999999999999994}}}, {}, {}, 'divisions', None, 29, 29),
    ({'divisions': {'per_resource': {'steel': 1e300}}}, {}, {}, 'divisions', None, int(60 * 1e300), 50),
    ({'steel': {'min': '-2.9', 'max': '45.9'}}, {}, {}, 'steel', -2, 45, 45),
])
def test_explicit_arithmetic_and_enforcement_parity(caps, changes, mods, resource, minimum, maximum, bounded):
    source = record(**changes)
    before = deepcopy(source)
    result = {item.resource: item for item in assess_resource_limits(source, caps, mods)}
    limit = result[resource]
    assert (limit.minimum, limit.maximum, limit.bounded) == (minimum, maximum, bounded)
    assert limit.current == resource_value(source, resource)
    assert limit.headroom == (None if maximum is None else max(0, maximum - limit.current))
    enforced = deepcopy(source)
    enforce_caps(enforced, caps, mods)
    assert resource_value(enforced, resource) == bounded
    assert source == before and enforced['cap_exempt'] == source['cap_exempt']
    for item in result.values():
        assert resource_value(enforced, item.resource) == item.bounded
        if item.maximum is not None:
            assert item.bounded <= item.ceiling


@pytest.mark.parametrize('resource,base', [('divisions', 'steel'), ('ships', 'oil')])
def test_zero_base_zero_regular_nonzero_exempt_and_disabled(resource, base):
    source = record()
    source['resources'].update({base: 0, resource: 0})
    source['disabled_resources'] = [resource]
    limit, = assess_resource_limits(source, {resource: {'per_resource': {base: 1}}})
    assert (limit.current, limit.maximum, limit.headroom) == (0, 0, 0)
    text = describe_resource_limits(build_country({'name': 'A', 'flag': '', **source}),
                                    {resource: {'per_resource': {base: 1}}}, {}, {}, None)
    assert 'Regular: 0' in text and 'Resource disabled' in text
    assert f"total strength: {source['cap_exempt'][resource]}" in text


@pytest.mark.parametrize('overrides,expected', [({}, 60), ({'steel': {'max': 25}}, 25)])
def test_preceding_base_caps_and_insertion_order_are_preserved(overrides, expected):
    caps = {'divisions': {'per_resource': {'steel': 1}}, 'steel': {'max': 40}}
    source = record(resource_caps=overrides)
    before = deepcopy(source)
    assessed = {item.resource: item for item in assess_resource_limits(source, caps)}
    assert assessed['divisions'].maximum == expected
    assert assessed['divisions'].ratios[0].balance == expected
    enforced = deepcopy(source)
    enforce_caps(enforced, caps)
    assert enforced['resources']['divisions'] == min(50, expected)
    assert source == before
    if overrides:
        text = describe_resource_limits(build_country({'name': 'A', 'flag': '', **source}), caps, {}, {}, None)
        assert 'saved balance 60; ratio uses 25 after preceding limits' in text


def test_uncapped_absent_and_reserved_entries_are_not_a_resource_inventory():
    source = record()
    caps = {'steel': {}, 'absent': {'max': 2}, 'cap_exempt.divisions': {'max': 0}, 'oil': None}
    assert assess_resource_limits(source, caps) == ()
    assert describe_resource_limits(build_country({'name': 'A', 'flag': '', **source}), caps, {}, {}, None) == ''
    assert assess_resource_limits({}, {}) == ()


@pytest.mark.parametrize('ratio,base,multiplier', [
    ('bad', 1, 1), ('inf', 1, 1), (float('nan'), 1, 1),
    (1e308, 60, 1), (1, 10**400, 1), (1e306, 60, 10), (1, 60, float('inf')),
])
def test_overflow_and_invalid_conversion_match_enforcement_without_writes(ratio, base, multiplier):
    source = record()
    source['resources']['steel'] = base
    caps = {'divisions': {'per_resource': {'steel': ratio}}}
    modifiers = {'division_cap_multiplier': multiplier}
    before = deepcopy(source)
    with pytest.raises(ResourceCapValueError):
        assess_resource_limits(source, caps, modifiers)
    with pytest.raises(ResourceCapValueError):
        enforce_caps(deepcopy(source), caps, modifiers)
    assert source == before


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_localized_pools_origins_unbounded_above_and_escaped_overrides(tmp_path, language):
    db, config = make_world(tmp_path / 'render.json')
    source = record(resource_caps={'steel': {'max': 55}, 'ships': {'min': 1}},
                    disabled_resources=['ships'])
    country = build_country({'name': 'A<&>', 'flag': '🏳️', **source})
    caps = {'happiness': {'max': 100}, 'steel': {'min': 0, 'max': 100},
            'divisions': {'per_resource': {'steel': 1}}, 'ships': {'max': 40},
            'influence': {'min': 0}}
    from bot.i18n import I18nManager
    manager = I18nManager(config)
    translate = manager.get_translator(language)
    text = describe_country(country, {}, global_caps=caps, effective_modifiers={},
                            translator=translate, resource_emojis={'divisions': '🧭'})
    visible = ''.join(assert_telegram_html(page, limit=3500) for page in paginate_html(text))
    assert translate('country', 'limits_heading') in visible
    assert translate('country', 'limits_override') in visible
    assert translate('country', 'limits_country') in visible
    assert translate('country', 'limits_global') in visible
    assert translate('country', 'limits_unbounded') in visible
    assert translate('country', 'limits_above', value=5) in visible
    assert translate('country', 'limits_regular', current=50) in visible
    assert translate('country', 'limits_pools', exempt=20, total=70) in visible
    assert translate('country', 'limits_regular_headroom', value=5) in visible
    assert translate('country', 'limits_disabled') in visible
    assert '🧭' in visible
    overrides = {language: {'country': {'limits_heading': '<Caps & {raw}>',
                                       'limits_balance': '<balance> {current}'},
                            'resources': {'steel': 'Iron <&> {literal}'}}}
    def custom(context, key, **kwargs):
        return manager.translate(context, key, language=language, overrides=overrides, **kwargs)
    rendered = describe_resource_limits(country, caps, {}, {}, custom)
    assert '&lt;Caps &amp; {raw}&gt;' in rendered
    assert '&lt;balance&gt; 60' in rendered
    assert 'Iron &lt;&amp;&gt; {literal}' in rendered
    assert '<balance>' not in rendered
    assert_telegram_html(rendered, limit=10000)
    # Supplying caps is private-view opt-in; public callers retain their contract.
    assert translate('country', 'limits_heading') not in describe_country(country, {}, translator=translate)


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_live_edits_modifiers_reload_and_view_has_no_side_effects(tmp_path, language):
    db, config = make_world(tmp_path / 'live.json')
    own(db)
    db.set_player_language(22, language)
    db.set_resource_cap('divisions', {'per_resource': {'steel': 1}, 'max': 90})
    context, query = telegram_context(db, config), callback_query(22)
    # The runtime cache is deliberately stale: the view must read saved policy.
    context.application.bot_data['resource_caps'] = {'divisions': {'max': 999}}

    async def view(maximum):
        before, disk = db.snapshot(), db.path.read_bytes()
        await workflow.show_country_view(query, context, config, db)
        text = query.edit_message_text.await_args.args[0]
        translate = context.application.bot_data['i18n'].get_translator(language)
        assert translate('country', 'limits_range', minimum=translate('country', 'limits_unbounded'), maximum=maximum) in text
        assert db.snapshot() == before and db.path.read_bytes() == disk

    await view(90)
    GlobalResourceCapService(db).edit(resource='divisions', cap={'per_resource': {'steel': .5}, 'max': 90})
    await view(50)
    state = db.snapshot()
    assert CountryResourceCapService(db, config).edit(country='Beta', resource='divisions', bounds={'max': 40},
        actor_user_id=100, expected_overrides=state['countries']['Beta']['resource_caps'],
        expected_defaults=state['resource_caps']) == 'updated'
    await view(40)
    state = db.snapshot()
    assert CountryResourceCapService(db, config).edit(country='Beta', resource='divisions', bounds=None,
        actor_user_id=100, expected_overrides=state['countries']['Beta']['resource_caps'],
        expected_defaults=state['resource_caps']) == 'updated'
    await view(50)
    db.commit(lambda state: state['countries']['Beta']['resources'].update(steel=80))
    await view(40)
    db.commit(lambda state: state['campaign_modifiers'].append({
        'id': 'cap-boost', 'revision': 1, 'name': 'Synthetic boost', 'enabled': True,
        'target_mode': 'selected', 'target_countries': ['Beta'],
        'modifier_key': 'division_cap_multiplier', 'multiplier': 2, 'conditions': []}))
    await view(80)
    db = Database(path=db.path, remote_mirror=None, enable_i18n=True)
    context.application.bot_data['db'] = db
    await view(80)
    db.set_locale_override(language, 'country', 'limits_heading', '<Saved & cap>')
    before, disk = db.snapshot(), db.path.read_bytes()
    await workflow.show_country_view(query, context, config, db)
    assert '&lt;Saved &amp; cap&gt;' in query.edit_message_text.await_args.args[0]
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize('maximum', [-2, 0, 1])
def test_infrastructure_zero_floor_follows_configured_upper_bound(maximum):
    source = record()
    caps = {'factories': {'max': maximum}}
    item, = assess_resource_limits(source, caps)
    enforced = deepcopy(source)
    enforce_caps(enforced, caps)
    assert item.maximum == maximum and item.ceiling == max(0, maximum)
    assert item.bounded == enforced['resources']['factories'] == max(0, maximum)
    text = describe_resource_limits(build_country({'name': 'A', 'flag': '', **source}), caps, {}, {}, None)
    assert f'current ceiling: {max(0, maximum)}' in text
    assert 'built-in zero floor' in text
    assert item.floor == 0
    assert 'Effective minimum: 0' in text


def test_extra_resource_ratio_base_and_minimum_ceiling_conflict():
    source = record()
    caps = {'ships': {'min': 20, 'per_resource': {'influence': 1.5}}}
    item, = assess_resource_limits(source, caps)
    assert (item.minimum, item.maximum, item.bounded, item.headroom) == (20, 13, 13, 0)
    enforced = deepcopy(source)
    enforce_caps(enforced, caps)
    assert enforced['resources']['ships'] == 13
    text = describe_resource_limits(build_country({'name': 'A', 'flag': '', **source}), caps, {}, {}, None)
    assert item.floor == 13
    assert 'Effective minimum: 13; current ceiling: 13' in text
    assert 'ceiling is tighter than the minimum' in text
    assert 'Saved balance exceeds the current ceiling by 17' in text
