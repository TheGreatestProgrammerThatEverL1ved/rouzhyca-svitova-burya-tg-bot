"""F4: finite authoring, calculated safety and atomic global cap edits."""
from copy import deepcopy
from decimal import Decimal
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import MoveService
from bot.application.resource_caps import GlobalResourceCapService
from bot.config import BotConfig, ResourceCapConfig, parse_resource_caps, resource_caps_to_dict
from bot.database import Database
from bot.domain.economy import ResourceCapValueError, enforce_caps
from bot.main import handle_admin_actions, handle_text_message
from bot.i18n import I18nManager


INVALID = [float('nan'), float('inf'), float('-inf'), 'nan', 'inf', '-inf', '1e309',
           10**400, Decimal('1e400')]
CAP = {'per_resource': {'steel': 1.0}}


def world(tmp_path):
    db = Database(path=tmp_path / 'db.json', remote_mirror=None)
    db.set_resource_cap('divisions', CAP)
    for name, steel in [('A', 10), ('B', 20), ('C', 30)]:
        db.create_country(name, {'name': name, 'flag': '🏳️',
            'resources': {'steel': steel, 'oil': 10, 'divisions': 100, 'ships': 40,
                          'happiness': 50, 'money': 1000, 'factories': 0,
                          'military_factories': 1, 'shipyards': 1},
            'extra_resources': {}, 'disabled_resources': [], 'modifiers': {},
            'players': [], 'cap_exempt': {'divisions': 50, 'ships': 60}})
    return db


def unchanged(db, before, disk):
    assert db.snapshot() == before
    assert db.path.read_bytes() == disk


@pytest.mark.parametrize('value', INVALID, ids=str)
def test_canonical_numeric_and_flattened_ratio_boundaries(value):
    with pytest.raises(ValueError):
        ResourceCapConfig(per_resource={'steel': value})
    for raw in [{'divisions': {'per_resource': {'steel': value}}},
                {'divisions_per_steel': value},
                {'divisions': {'max': 30}, 'divisions_per_steel': value}]:
        with pytest.raises(ValueError):
            parse_resource_caps(raw)
        with pytest.raises(ValueError):
            BotConfig(bot_token='offline', resource_caps=raw)


@pytest.mark.parametrize('value', INVALID, ids=str)
def test_database_api_and_commit_reject_invalid_ratios_without_changes(tmp_path, value):
    db = world(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError):
        db.set_resource_cap('divisions', {'per_resource': {'steel': value}})
    unchanged(db, before, disk)
    with pytest.raises(ValueError):
        db.commit(lambda state: state['resource_caps'].update(
            divisions={'per_resource': {'steel': value}}))
    unchanged(db, before, disk)
    MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()['global_variables']['move_number'] == 2


@pytest.mark.parametrize('shape', ['nested', 'flattened', 'top_level'])
@pytest.mark.parametrize('value', ['nan', 'inf', '-inf', '1e309', 'bad'])
def test_load_and_import_fail_explicitly_without_rewriting_legacy_data(tmp_path, shape, value):
    db = world(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    damaged = deepcopy(before)
    if shape == 'nested':
        damaged['resource_caps']['divisions'] = {'per_resource': {'steel': value}}
    elif shape == 'flattened':
        damaged['resource_caps']['divisions_per_steel'] = value
    else:
        damaged['divisions_per_steel'] = value
    with pytest.raises(ValueError):
        db.replace_data(damaged, event_mode='recovery')
    unchanged(db, before, disk)
    legacy = tmp_path / 'legacy.json'
    legacy.write_text(json.dumps(damaged))
    legacy_bytes = legacy.read_bytes()
    with pytest.raises(ValueError):
        Database(path=legacy, remote_mirror=None)
    assert legacy.read_bytes() == legacy_bytes


def test_mutated_and_constructed_cap_models_cannot_bypass_serialization_validation():
    cap = ResourceCapConfig(per_resource={'steel': 1})
    cap.per_resource['steel'] = float('inf')
    for raw in [cap, ResourceCapConfig.construct(per_resource={'steel': float('nan')})]:
        with pytest.raises(ValueError):
            resource_caps_to_dict({'divisions': raw})
        with pytest.raises(ValueError):
            parse_resource_caps({'divisions': raw})


@pytest.mark.parametrize('ratio', [0, -2, .25, 1e300])
def test_valid_flattened_ratios_preserve_bounds_and_round_trip(tmp_path, ratio):
    db = world(tmp_path)
    snapshot = db.snapshot()
    snapshot['resource_caps'] = {'divisions': {'min': 0, 'max': 200},
                                  'divisions_per_steel': ratio}
    db.replace_data(snapshot)
    assert db.get_resource_caps()['divisions'] == {
        'min': 0, 'max': 200, 'per_resource': {'steel': ratio}}
    assert db.snapshot()['countries'] == snapshot['countries']
    assert db.snapshot()['event_facts'] == snapshot['event_facts']
    saved = db.snapshot()
    assert Database(path=db.path, remote_mirror=None).snapshot() == saved


@pytest.mark.parametrize('kind', ['base_product', 'modifier_product', 'huge_base',
                                  'negative_product'])
def test_finite_ratio_computed_overflow_rejects_policy_api_service_and_import(tmp_path, kind):
    db = world(tmp_path)
    ratio = 1e308
    if kind == 'modifier_product':
        ratio = 1e306
        db.commit(lambda s: s['countries']['C']['modifiers'].update(division_cap_multiplier=10))
    elif kind == 'huge_base':
        ratio = 1.0
        # Without a dynamic cap this is a supported integer balance.
        db.delete_resource_cap('divisions')
        db.commit(lambda s: s['countries']['C']['resources'].update(steel=10**400))
    elif kind == 'negative_product':
        ratio = -1e308
    cap = {'max': 5, 'per_resource': {'steel': ratio}}
    before, disk = db.snapshot(), db.path.read_bytes()
    for edit in [lambda: db.set_resource_cap('divisions', cap),
                 lambda: GlobalResourceCapService(db).edit(resource='divisions', cap=cap),
                 lambda: db.replace_data({**before, 'resource_caps': {'divisions': cap}})]:
        with pytest.raises(ResourceCapValueError):
            edit()
        unchanged(db, before, disk)


@pytest.mark.parametrize('ratio,expected', [(0, [0, 0, 0]), (-2, [0, 0, 0]),
                                          (1.5, [15, 30, 45])])
def test_valid_global_policy_and_enforcement_save_once_with_recovery_semantics(tmp_path, monkeypatch, ratio, expected):
    db = world(tmp_path)
    save = Mock(wraps=db._store.save)
    monkeypatch.setattr(db._store, 'save', save)
    facts = db.snapshot()['event_facts']
    GlobalResourceCapService(db).edit(resource='divisions', cap={'per_resource': {'steel': ratio}})
    assert save.call_count == 1
    state = db.snapshot()
    assert [s['resources']['divisions'] for s in state['countries'].values()] == expected
    assert all(s['cap_exempt'] == {'divisions': 50, 'ships': 60} for s in state['countries'].values())
    assert state['event_facts'] == facts
    assert state['event_fact_coverage']['status'] == 'incomplete_before_cutover'
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


def test_effective_modifiers_and_country_fixed_overrides_survive_atomic_global_edit(tmp_path):
    db = world(tmp_path)
    db.commit(lambda s: s['countries']['B'].update(resource_caps={'steel': {'max': 8},
                         'divisions': {'max': 10}}, modifiers={'division_cap_multiplier': .5}))
    db.commit(lambda s: s['countries']['C']['modifiers'].update(division_cap_multiplier=2))
    # A live campaign modifier is composed with static B's multiplier.
    db.commit(lambda s: s['campaign_modifiers'].append({
        'id': 'boost', 'revision': 1, 'name': 'Boost', 'enabled': True,
        'target_mode': 'selected', 'target_countries': ['B'],
        'modifier_key': 'division_cap_multiplier', 'multiplier': 2,
        'conditions': []}))
    GlobalResourceCapService(db).edit(resource='divisions', cap={'per_resource': {'steel': 1.5}})
    state = db.snapshot()
    assert [s['resources']['divisions'] for s in state['countries'].values()] == [15, 10, 90]
    assert state['countries']['B']['resources']['steel'] == 8
    assert state['countries']['B']['resource_caps'] == {'steel': {'max': 8}, 'divisions': {'max': 10}}
    assert state['countries']['B']['modifiers']['division_cap_multiplier'] == .5


@pytest.mark.parametrize('failure', ['enforcement', 'save'])
@pytest.mark.parametrize('operation', ['add', 'bound', 'clear_bound', 'ratio', 'remove_ratio', 'delete'])
def test_every_global_edit_rolls_back_policy_balances_coverage_and_disk(tmp_path, monkeypatch, failure, operation):
    db = world(tmp_path)
    db.set_resource_cap('happiness', {'min': 0, 'max': 40})
    proposals = {'add': ('ships', {'per_resource': {'oil': 2}}),
                 'bound': ('divisions', {**CAP, 'max': 5}),
                 'clear_bound': ('happiness', {'min': 0}),
                 'ratio': ('divisions', {'per_resource': {'steel': .5}}),
                 'remove_ratio': ('divisions', {}), 'delete': ('divisions', None)}
    before, disk = db.snapshot(), db.path.read_bytes()
    if failure == 'save':
        monkeypatch.setattr(db._store, 'save', Mock(side_effect=OSError('disk full')))
    else:
        from bot.application import admin_resources
        real = admin_resources.enforce_caps
        count = 0
        def fail_second(*args, **kwargs):
            nonlocal count
            count += 1
            real(*args, **kwargs)
            if count == 2:
                raise ResourceCapValueError('injected later-country failure')
        monkeypatch.setattr(admin_resources, 'enforce_caps', fail_second)
    resource, cap = proposals[operation]
    with pytest.raises((OSError, ResourceCapValueError)):
        GlobalResourceCapService(db).edit(resource=resource, cap=cap)
    unchanged(db, before, disk)


def make_ui(db, language):
    config = BotConfig(bot_token='offline', admins=[10], enable_i18n=True, default_language=language)
    db.register_player(10)
    db.set_player_language(10, language)
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={
        'db': db, 'config': config, 'i18n': I18nManager(config), 'resource_emojis': {},
        'resource_caps': db.get_resource_caps()}), bot=SimpleNamespace(edit_message_text=AsyncMock()))
    query = SimpleNamespace(from_user=SimpleNamespace(id=10), message=SimpleNamespace(chat_id=10, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    return config, context, query


async def click(ui, db, callback):
    config, context, query = ui
    await handle_admin_actions(query, callback.removeprefix('admin:'), context, config, db)


def callback(mock, prefix):
    return next(b.callback_data for row in mock.call_args.kwargs['reply_markup'].inline_keyboard
                for b in row if b.callback_data.startswith(prefix))


async def open_ratio(ui, db, operation):
    config, context, query = ui
    await click(ui, db, 'resource_caps')
    await click(ui, db, callback(query.edit_message_text, 'admin:resource_caps:select:'))
    if operation == 'add':
        await click(ui, db, 'resource_caps:ratio:add')
    else:
        await click(ui, db, callback(query.edit_message_text, 'admin:resource_caps:ratio:select:'))
        await click(ui, db, 'resource_caps:ratio:edit')


async def text(ui, value):
    message = SimpleNamespace(text=value, entities=None, caption_entities=None, reply_text=AsyncMock(),
                              date=datetime.now(timezone.utc) + timedelta(seconds=1))
    user = SimpleNamespace(id=10)
    await handle_text_message(SimpleNamespace(effective_user=user, message=message,
        effective_message=message, callback_query=None), ui[1])
    return message


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('operation', ['add', 'update'])
@pytest.mark.parametrize('value', ['nan', 'inf', '-inf', '1e309', '1e308'])
async def test_real_admin_ratio_rejection_is_localized_retryable_and_gameplay_continues(tmp_path, language, operation, value):
    db = world(tmp_path)
    ui = make_ui(db, language)
    await open_ratio(ui, db, operation)
    before, disk = db.snapshot(), db.path.read_bytes()
    cache = deepcopy(ui[1].application.bot_data['resource_caps'])
    awaiting = deepcopy(ui[1].user_data['awaiting_input'])
    message = await text(ui, f'steel {value}' if operation == 'add' else value)
    unchanged(db, before, disk)
    assert ui[1].application.bot_data['resource_caps'] == cache
    assert ui[1].user_data['awaiting_input'] == awaiting
    expected = ('Use a finite ratio' if language == 'en' else 'Вкажіть скінченне співвідношення')
    assert expected in message.reply_text.call_args.args[0]
    MoveService(db).progress(caps={}, expected_move=1)
    await text(ui, 'steel 1.5' if operation == 'add' else '1.5')
    assert db.get_resource_caps()['divisions']['per_resource']['steel'] == 1.5
    assert ui[1].application.bot_data['resource_caps'] == db.get_resource_caps()
    assert 'awaiting_input' not in ui[1].user_data
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.anyio
@pytest.mark.parametrize('failure', ['save', 'enforcement'])
@pytest.mark.parametrize('operation', ['add', 'update'])
async def test_real_admin_failure_does_not_publish_cache_or_clear_retry_input(tmp_path, monkeypatch, failure, operation):
    db = world(tmp_path)
    ui = make_ui(db, 'en')
    await open_ratio(ui, db, operation)
    before, disk = db.snapshot(), db.path.read_bytes()
    cache = deepcopy(ui[1].application.bot_data['resource_caps'])
    awaiting = deepcopy(ui[1].user_data['awaiting_input'])
    if failure == 'save':
        with monkeypatch.context() as patch:
            patch.setattr(db._store, 'save', Mock(side_effect=OSError('disk full')))
            with pytest.raises(OSError):
                await text(ui, 'steel .5' if operation == 'add' else '.5')
    else:
        from bot.application import admin_resources
        real = admin_resources.enforce_caps
        count = 0
        def fail_second(*args, **kwargs):
            nonlocal count
            count += 1
            real(*args, **kwargs)
            if count == 2:
                raise ResourceCapValueError('injected later-country failure')
        with monkeypatch.context() as patch:
            patch.setattr(admin_resources, 'enforce_caps', fail_second)
            await text(ui, 'steel .5' if operation == 'add' else '.5')
    unchanged(db, before, disk)
    assert ui[1].application.bot_data['resource_caps'] == cache
    assert ui[1].user_data['awaiting_input'] == awaiting
    await text(ui, 'steel .5' if operation == 'add' else '.5')
    assert db.get_resource_caps()['divisions']['per_resource']['steel'] == .5


@pytest.mark.anyio
@pytest.mark.parametrize('mode', ['normal', 'testing', 'showcase'])
async def test_real_active_mode_admin_edit_isolates_all_other_database_bytes(tmp_path, mode):
    from test_test_mode import _environment
    manager, app, _ = _environment(tmp_path)
    for target in ['testing', 'showcase', 'normal']:
        manager.switch(app, mode=target, actor_user_id=91)
    if mode != 'normal':
        manager.switch(app, mode=mode, actor_user_id=91)
    db = manager.active
    db.set_resource_cap('divisions', CAP)
    # Use the actual active runtime so authoring reads the manager-owned DB.
    config, context, query = make_ui(db, 'en')
    context.application = app
    db.add_admin(10)
    manager.refresh_session(context)
    await open_ratio((app.bot_data['config'], context, query), db, 'add')
    assert context.user_data['awaiting_input']['handler'] == 'resource_caps_ratio_add'
    databases = [manager.normal, manager.testing, manager.showcase]
    originals = {d.path: (d.snapshot(), d.path.read_bytes()) for d in databases}
    await text((config, context, query), 'steel 1e309')
    for other in databases:
        unchanged(other, *originals[other.path])
    await text((config, context, query), 'steel .5')
    assert db.get_resource_caps()['divisions']['per_resource']['steel'] == .5
    for other in databases:
        if other is not db:
            unchanged(other, *originals[other.path])


@pytest.mark.parametrize('modifier', [float('nan'), float('inf'), float('-inf'), 10**400])
def test_domain_limit_guard_rejects_nonfinite_modifier_without_int_overflow(modifier):
    record = {'resources': {'steel': 20, 'divisions': 100}, 'modifiers': {}, 'extra_resources': {}}
    with pytest.raises(ResourceCapValueError):
        enforce_caps(record, {'divisions': {'per_resource': {'steel': 0}}},
                     {'division_cap_multiplier': modifier})


@pytest.mark.parametrize('failure', ['save', 'enforcement'])
@pytest.mark.parametrize('operation', ['add', 'bound', 'clear_min', 'clear_max', 'remove_ratio', 'delete'])
@pytest.mark.anyio
async def test_other_real_global_admin_routes_rollback_and_retry(tmp_path, monkeypatch, failure, operation):
    db = world(tmp_path)
    db.set_resource_cap('divisions', {'min': 0, 'max': 200, **CAP})
    ui = make_ui(db, 'en')
    config, context, query = ui
    if operation == 'add':
        await click(ui, db, 'resource_caps:add')
    else:
        await click(ui, db, 'resource_caps')
        await click(ui, db, callback(query.edit_message_text, 'admin:resource_caps:select:'))
        if operation == 'bound':
            await click(ui, db, 'resource_caps:set_max')
        elif operation == 'remove_ratio':
            await click(ui, db, callback(query.edit_message_text, 'admin:resource_caps:ratio:select:'))
    before, disk = db.snapshot(), db.path.read_bytes()
    cache = deepcopy(context.application.bot_data['resource_caps'])
    async def edit():
        if operation in ['add', 'bound']:
            await text(ui, 'ships' if operation == 'add' else '5')
        else:
            await click(ui, db, 'resource_caps:ratio:remove' if operation == 'remove_ratio'
                        else f'resource_caps:{operation}')
    with monkeypatch.context() as patch:
        if failure == 'save':
            patch.setattr(db._store, 'save', Mock(side_effect=OSError('disk full')))
            error = OSError
        else:
            from bot.application import admin_resources
            real = admin_resources.enforce_caps
            count = 0
            def fail_second(*args, **kwargs):
                nonlocal count
                count += 1
                real(*args, **kwargs)
                if count == 2:
                    raise ResourceCapValueError('injected later-country failure')
            patch.setattr(admin_resources, 'enforce_caps', fail_second)
            error = ResourceCapValueError
        with pytest.raises(error):
            await edit()
    unchanged(db, before, disk)
    assert context.application.bot_data['resource_caps'] == cache
    await edit()
    assert db.snapshot() != before
    assert context.application.bot_data['resource_caps'] == db.get_resource_caps()
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


def test_unsafe_computed_import_and_load_preserve_all_original_bytes(tmp_path):
    db = world(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    unsafe = deepcopy(before)
    unsafe['resource_caps']['divisions']['per_resource']['steel'] = 1e308
    with pytest.raises(ResourceCapValueError):
        db.replace_data(unsafe)
    unchanged(db, before, disk)
    path = tmp_path / 'unsafe.json'
    path.write_text(json.dumps(unsafe))
    saved = path.read_bytes()
    with pytest.raises(ResourceCapValueError):
        Database(path=path, remote_mirror=None)
    assert path.read_bytes() == saved


@pytest.mark.parametrize('ratios', [[], 'invalid', {'steel': 'invalid'}, {'steel': '1e309'}])
def test_malformed_ratio_policy_is_rejected_in_parser_serializer_and_import(tmp_path, ratios):
    policy = {'divisions': {'max': 40, 'per_resource': ratios}}
    with pytest.raises(ValueError):
        parse_resource_caps(policy)
    with pytest.raises(ValueError):
        resource_caps_to_dict(policy)
    db = world(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError):
        db.replace_data({**before, 'resource_caps': policy})
    unchanged(db, before, disk)


def test_global_policy_edit_preserves_prior_gameplay_facts_at_recovery_cutover(tmp_path):
    from bot.application.admin_resources import AdminResourceService
    db = world(tmp_path)
    AdminResourceService(db).adjust_single(country='A', resource='happiness', delta=5, actor_id=10)
    before = db.snapshot()
    assert before['event_facts']
    GlobalResourceCapService(db).edit(resource='divisions', cap={'per_resource': {'steel': .5}})
    state = db.snapshot()
    assert state['event_facts'] == before['event_facts']
    assert state['sequence'] == before['sequence']
    assert state['control_decision_history'] == before['control_decision_history']
    assert state['completed_trades'] == before['completed_trades']
    assert state['event_fact_coverage'] == {
        'status': 'incomplete_before_cutover', 'cutover_move': 1,
        'cutover_sequence': before['sequence']['event_fact_id']}
