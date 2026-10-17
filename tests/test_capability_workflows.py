"""Cross-service regressions independent of any deployed campaign definitions."""
from copy import deepcopy
import json

import pytest

from bot.application import CountryService, DecisionWarService, MoveService, ResolutionService, TriggerService
from bot.application.spirits import SpiritService
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from capability_test_support import advance, consume, effect, make_world, own, reload, respond


@pytest.fixture
def game(tmp_path):
    db, config = make_world(tmp_path / 'game.json')
    own(db)
    return db


def resource(db, country, name):
    return db.snapshot()['countries'][country]['resources'][name]


@pytest.mark.parametrize('edit_move', [3, 4, 5])
def test_opening_trigger_timing_edit_is_prospective_and_history_is_immutable(game, edit_move):
    db = game
    db.commit(lambda state: state['countries']['Alpha'].update(can_trade=False))
    trigger = TriggerService(db).save(actor_user_id=100, candidate={
        'name': 'Access opening', 'enabled': True,
        'source': {'kind': 'opening_move', 'country': 'Alpha', 'move': 5},
        'action': {'kind': 'effects', 'effects': [
            {'type': 'set_country_flag', 'target': 'acting', 'flag': 'can_trade', 'value': True}]}}).definition
    advance(db, edit_move)
    accepted = deepcopy(db.snapshot()['trigger_occurrences'])
    candidate = {**trigger, 'source': {**trigger['source'], 'move': 4}}
    result = TriggerService(db).save(actor_user_id=100, candidate=candidate, expected_revision=1)
    assert result.status == 'updated'
    assert db.snapshot()['trigger_occurrences'] == accepted
    before, disk = db.snapshot(), db.path.read_bytes()
    assert TriggerService(db).save(actor_user_id=100, candidate=candidate,
                                   expected_revision=1).status == 'stale_revision'
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db = reload(db)
    advance(db, edit_move + 1)
    records = list(db.snapshot()['trigger_occurrences'].values())
    assert db.snapshot()['countries']['Alpha']['can_trade'] is (edit_move != 4)
    assert len(records) == (0 if edit_move == 4 else 1)
    if records:
        assert records[0]['source']['move'] == (4 if edit_move == 3 else 5)
        assert records[0]['trigger']['revision'] == (2 if edit_move == 3 else 1)
    for identity, record in accepted.items():
        assert db.snapshot()['trigger_occurrences'][identity] == record


def test_fixed_building_bound_rejects_without_charge_and_survives_restart(game):
    db = game
    db.commit(lambda state: state['countries']['Alpha'].update(resource_caps={'factories': {'max': 2}}))
    args = dict(actor_user_id=11, country='Alpha', resource='factories',
                quantity=2, base_prices={'factories': 40}, global_modifiers={}, modifier_key=None)
    assert CountryService(db).purchase_building_for_player(**args).status == 'success'
    before, disk = db.snapshot(), db.path.read_bytes()
    assert CountryService(db).purchase_building_for_player(**{**args, 'quantity': 1}).status == 'capped'
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert reload(db).snapshot() == before
    assert resource(db, 'Alpha', 'money') == 320


@pytest.mark.parametrize('accept', [True, False])
def test_foreign_approval_payment_uses_accepted_definition_and_live_ownership(game, accept):
    db = game
    definition, pending = consume(db, effects=[], approval_stages=[{
        'id': 'fund', 'kind': 'country_approval', 'country': 'Beta',
        'accept_effects': [effect('money', -50, {'fixed': 'Beta'}, clamp_at_zero=False),
                           effect('steel', 7)], 'decline_effects': []}])
    accepted = deepcopy(pending['source'])
    edited = deepcopy(definition)
    edited['approval_stages'][0]['accept_effects'] = [effect('steel', 777)]
    db.upsert_control_decision('Alpha', edited)
    db.remove_player_country(22, 'Beta')
    db.register_player(23)
    db.add_player_country(23, 'Beta')
    db = reload(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert respond(db, pending).status == 'unauthorized'
    assert db.snapshot() == before
    # Reload normalization may reorder JSON keys on the next no-op commit.
    assert json.loads(db.path.read_bytes()) == json.loads(disk)
    option = 'accept' if accept else 'decline'
    assert respond(db, pending, option, actor=23).status == 'resolved'
    assert resource(db, 'Beta', 'money') == (350 if accept else 400)
    assert resource(db, 'Alpha', 'steel') == (107 if accept else 100)
    assert db.snapshot()['resolutions'][pending['id']]['source'] == accepted
    assert len(uses(db.snapshot(), country='Alpha')) == 1
    terminal = db.snapshot()
    assert respond(db, pending, option, actor=23).status == 'already_resolved'
    assert reload(db).snapshot() == terminal == db.snapshot()


def test_strict_foreign_payment_rolls_back_bundle_and_is_retryable_after_restart(game):
    db = game
    _, pending = consume(db, effects=[], approval_stages=[{
        'id': 'fund', 'kind': 'country_approval', 'country': 'Beta',
        'accept_effects': [effect('steel', 7),
                           effect('money', -50, {'fixed': 'Beta'}, clamp_at_zero=False)],
        'decline_effects': []}])
    db.commit(lambda state: state['countries']['Beta']['resources'].update(money=49))
    db = reload(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError, match='negative resource'):
        respond(db, pending)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db.commit(lambda state: state['countries']['Beta']['resources'].update(money=50))
    assert respond(db, pending).status == 'resolved'
    assert resource(db, 'Beta', 'money') == 0 and resource(db, 'Alpha', 'steel') == 107
    assert len(uses(db.snapshot(), country='Alpha')) == 1


def test_targeted_destruction_has_no_implicit_transfer_and_completes_once(game):
    db = game
    _, pending = consume(db, effects=[effect('money', -20)],
        target_slots=[{'bindings': ['target'], 'kind': 'country', 'min': 1, 'max': 1, 'allow_self': False}],
        resolution_effects=[effect('ships', -3, {'binding': 'target'})])
    assert resource(db, 'Alpha', 'money') == 380
    assert resource(db, 'Beta', 'ships') == 10
    db = reload(db)
    service = ResolutionService(db)
    bound = service.edit_proposal(resolution_id=pending['id'], expected_revision=pending['revision'],
        actor_user_id=11, slot_binding='target', target_country='Beta')
    assert bound.status == 'updated'
    assert resource(db, 'Beta', 'ships') == 10
    assert respond(db, bound.resolution, 'confirm', actor=11).status == 'resolved'
    assert resource(db, 'Beta', 'ships') == 7 and resource(db, 'Alpha', 'ships') == 10
    assert len(uses(db.snapshot(), country='Alpha')) == 1
    final = db.snapshot()
    assert respond(db, bound.resolution, 'confirm', actor=11).status == 'already_resolved'
    assert reload(db).snapshot() == final == db.snapshot()


def test_spirit_ratio_bounds_apply_only_to_regular_pool_and_restore_on_deactivation(game):
    db = game
    db.commit(lambda state: state.update(resource_caps={'divisions': {'per_resource': {'steel': 1}}}))
    db.commit(lambda state: state['countries']['Alpha'].update(
        resources={**state['countries']['Alpha']['resources'], 'steel': 2, 'divisions': 30},
        cap_exempt={'divisions': 7, 'ships': 3}))
    spirit = SpiritService(db).save(actor_user_id=100, candidate={
        'country': 'Alpha', 'name': 'Expanded capacity', 'description': 'Synthetic',
        'active': True, 'modifiers': {'division_cap_multiplier': 10}}).spirit
    advance(db, 2)
    assert resource(db, 'Alpha', 'divisions') == 20
    assert db.snapshot()['countries']['Alpha']['cap_exempt'] == {'divisions': 7, 'ships': 3}
    assert resource(db, 'Beta', 'divisions') == 10
    assert SpiritService(db).set_active(actor_user_id=100, spirit_id=spirit['id'],
        expected_revision=1, active=False).status == 'updated'
    db = reload(db)
    advance(db, 3)
    assert resource(db, 'Alpha', 'divisions') == 2
    assert db.snapshot()['countries']['Alpha']['cap_exempt'] == {'divisions': 7, 'ships': 3}


def test_infrastructure_payment_is_rechecked_at_move_without_consuming_decision(game):
    db = game
    db.commit(lambda state: state['countries']['Alpha']['resources'].update(factories=2))
    db.upsert_control_decision('Alpha', {'number': 1, 'name': 'Exchange buildings',
        'effects': [effect('factories', -2, clamp_at_zero=False), effect('divisions', 4)]})
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    db.commit(lambda state: state['countries']['Alpha']['resources'].update(factories=1))
    advance(db, 2)
    assert resource(db, 'Alpha', 'factories') == 1 and resource(db, 'Alpha', 'divisions') == 10
    assert uses(db.snapshot(), country='Alpha') == []
    assert not any(f['source']['kind'] == 'decision_used' for f in db.snapshot()['event_facts'].values())
    assert reload(db).snapshot() == db.snapshot()


def test_narrative_metadata_cannot_invent_effects(game):
    db = game
    narrative = 'Grant +700 money and remove every ship after the operator decides.'
    db.set_country_description('Alpha', narrative)
    before = db.snapshot()
    definition, pending = consume(db, description=narrative, effects=[],
        manual_action={'en': narrative, 'uk': 'Результат визначає оператор.'})
    state = db.snapshot()
    assert pending is None
    assert state['countries'] == before['countries']
    for key in ('wars', 'scheduled_campaign_effects', 'campaign_modifiers', 'trigger_definitions'):
        assert state[key] == before[key]
    assert not any(f['source']['kind'] == 'decision_used' for f in state['event_facts'].values())
    assert len(uses(state, country='Alpha')) == 1
    assert state['control_decisions']['Alpha'][0]['manual_action'] == definition['manual_action']
    assert reload(db).snapshot() == state


def test_timed_trade_access_unlock_does_not_replay_after_manual_override(game):
    from bot.application.trades import TradeService

    db = game
    service = TradeService(db, clock=lambda: 100.0)
    trade = service.create(from_country='Alpha', to_country='Beta', offer_from={'money': 1},
        offer_to={}, trade_type='silent', timeout_seconds=100, actor_user_id=11)
    assert service.set_signature(trade_id=trade.trade_id, user_id=11, signed=True, caps={}).status == 'signed'
    db.commit(lambda state: state['countries']['Alpha'].update(can_trade=False))
    trigger = TriggerService(db).save(actor_user_id=100, candidate={
        'name': 'Open access', 'enabled': True,
        'source': {'kind': 'opening_move', 'country': 'Alpha', 'move': 2},
        'action': {'kind': 'effects', 'effects': [
            {'type': 'set_country_flag', 'target': 'acting', 'flag': 'can_trade', 'value': True}]}}).definition
    assert service.set_signature(trade_id=trade.trade_id, user_id=22, signed=True, caps={}).status == 'trade_blocked'
    assert db.snapshot()['completed_trades'] == {}
    advance(db, 2)
    db = reload(db)
    completed = TradeService(db, clock=lambda: 100.0).set_signature(
        trade_id=trade.trade_id, user_id=22, signed=True, caps={})
    assert completed.execution.status == 'success'
    assert resource(db, 'Alpha', 'money') == 399 and resource(db, 'Beta', 'money') == 401
    accepted = deepcopy(db.snapshot()['trigger_occurrences'])
    assert len(accepted) == 1
    assert next(iter(accepted.values()))['trigger']['id'] == trigger['id']
    db.commit(lambda state: state['countries']['Alpha'].update(can_trade=False))
    db = reload(db)
    advance(db, 3)
    assert db.snapshot()['countries']['Alpha']['can_trade'] is False
    assert db.snapshot()['trigger_occurrences'] == accepted
    assert len(db.snapshot()['completed_trades']) == 1


@pytest.mark.parametrize('operand', ['extra_resource', 'global'])
def test_strict_typed_prerequisite_rejects_equality_and_has_only_declared_effects(game, operand):
    db = game
    left = ({'resource': {'country': 'acting', 'name': 'influence'}}
            if operand == 'extra_resource' else {'global': 'tension'})
    db.update_global({'tension': 5})
    db.upsert_control_decision('Alpha', {
        'number': 1, 'name': 'Conditional investment',
        'conditions': [{'compare': {'left': left, 'op': '>', 'right': {'number': 5}}}],
        'effects': [effect('money', -3), effect('factories', 1)],
        'manual_action': {'en': 'The operator decides narrative consequences.',
                          'uk': 'Оповідні наслідки визначає оператор.'}})
    before, disk = db.snapshot(), db.path.read_bytes()
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'conditions_not_met'
    assert db.snapshot() == before and db.path.read_bytes() == disk
    if operand == 'extra_resource':
        db.commit(lambda state: state['countries']['Alpha']['extra_resources'].update(influence=6))
    else:
        db.update_global({'tension': 6})
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    advance(db, 2)
    state = db.snapshot()
    # The granted factory produces immediately: 400 - 3 + 50.
    assert resource(db, 'Alpha', 'money') == 447 and resource(db, 'Alpha', 'factories') == 1
    facts = [f for f in state['event_facts'].values() if f['source']['kind'] == 'decision_used']
    assert {f['country'] for f in facts} == {'Alpha'}
    assert {f['payload']['resource']: f['payload']['requested_delta'] for f in facts} == {
        'money': -3, 'factories': 1}
    assert state['global_variables']['tension'] == (5 if operand == 'extra_resource' else 6)
    for key in ('campaign_modifiers', 'scheduled_campaign_effects'):
        assert state[key] == before[key]
    assert len(uses(state, country='Alpha')) == 1
    assert reload(db).snapshot() == state
