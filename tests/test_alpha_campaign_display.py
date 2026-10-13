"""Alpha Patch 1: player semantics, manual boundaries and public outcomes."""
from copy import deepcopy
import asyncio
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock
import xml.etree.ElementTree as ET

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.database import Database
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.manual_actions import normalize_manual_action, parse_manual_action
from bot.i18n import I18nManager
from bot.player_presentation import (country_label, decision_effects_html, decision_followups_html,
                                     manual_action_html, player_condition_text, player_effects_html)
from bot.presentation import describe_country, paginate_html
from bot.telegram import admin_moves, decisions, resolutions, country as country_ui
from bot.telegram.admin_primitives import render_effects_html
from bot.telegram.approval_presentation import approval_summary
from bot.telegram.branch_presentation import branch_summary, target_summary
from bot.telegram.common import get_translator
from bot.utils import build_country
from test_production_1910 import production_campaign_bytes, config, db, funded, decision, COUNTRY, NAMES, payload


def context(db, config):
    return SimpleNamespace(application=SimpleNamespace(bot_data={
        'db': db, 'config': config, 'i18n': I18nManager(config), 'resource_emojis': {}}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))


def query(actor):
    return SimpleNamespace(from_user=SimpleNamespace(id=actor), answer=AsyncMock(),
                           message=SimpleNamespace(chat_id=actor, message_id=1), edit_message_text=AsyncMock())


def player_text(text):
    for forbidden in ('add_resource', 'acting country', 'global.', '.money', 'political_power',
                      'elite_support', '<code>', "{'type'", 'spirit_id'):
        assert forbidden not in text


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_ah_player_semantics_manual_status_and_country_labels(db, config, language):
    db.set_player_language(2, language)
    ctx = context(db, config)
    tr = get_translator(ctx, 2)
    q = query(2)
    asyncio.run(decisions.show_country_decisions(q, ctx, config, db, country_view=None,
        country_name=COUNTRY['austria-hungary'], flow_token='flow'))
    text = q.edit_message_text.await_args.args[0]
    player_text(text)
    assert ('🇦🇹 Austria-Hungary' if language == 'en' else '🇦🇹 Австро-Угорщина') in text
    assert ('🇵🇱 Poland' if language == 'en' else '🇵🇱 Польща') in text
    assert ('🇺🇦 UNR' if language == 'en' else '🇺🇦 УНР') in text
    assert ('💰 Money −25' if language == 'en' else '💰 Фінанси −25') in text
    assert ('⚙️ Political power +3' if language == 'en' else '⚙️ Політична сила +3') in text
    assert ('⚙️ Elite support −3' if language == 'en' else '⚙️ Підтримка еліт −3') in text
    assert ('Galicia belongs to Ukraine!' if language == 'en' else 'Галичина — Україна!') in text
    assert '• <b>Galicia' not in text and '• <b>Галичина' not in text
    assert render_effects_html(decision('austria-hungary', 1)['effects'], tr).find('<code>') >= 0
    asyncio.run(decisions.show_country_decisions(q, ctx, config, db, page=1, country_view=None,
        country_name=COUNTRY['austria-hungary'], flow_token='flow'))
    text = q.edit_message_text.await_args.args[0]
    assert '#8' in text and '🟡' in text and '−50' in text
    assert ('which 2 loyalties receive −10' if language == 'en' else 'які дві прихильності отримують −10') in text
    button = next(b for row in q.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for b in row
                  if ':decision_select:8:' in b.callback_data)
    assert button.text.startswith('⚪️') and '🟡' in button.text
    assert not any(k in decision('austria-hungary', 8) for k in ('player_branch', 'target_slots'))


@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('option', ['accept', 'decline'])
def test_ah10_public_options_actual_resolution_and_no_stale_rebroadcast(db, config, language, option):
    funded(db)
    for actor in range(1, 19):
        db.set_player_language(actor, language)
    ctx = context(db, config)
    assert DecisionWarService(db).select_decision(country=COUNTRY['austria-hungary'], number=10).status == 'saved'
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    for actor in range(1, 19):
        texts = '\n'.join(c.kwargs['text'] for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id'] == actor)
        assert '#10 Компроміс зерна і сталі' in texts
        assert ('German Empire' if language == 'en' else 'Німецька імперія') in texts
        assert ('Accept' if language == 'en' else 'Прийняти') in texts
        assert ('Decline' if language == 'en' else 'Відхилити') in texts
        for value in ('+75', '−75', '−10', '+125'):
            assert value not in texts
        assert decision('austria-hungary', 10)['description'] in texts
        player_text(texts)
    request = next(r for r in db.snapshot()['resolutions'].values() if r['source']['kind'] == 'control_decision')
    # Reload and editing the current definition must not rewrite the consumed public request.
    reloaded = Database(path=db.path, remote_mirror=None)
    request_before = deepcopy(request)
    reloaded.upsert_control_decision(COUNTRY['austria-hungary'], {'number':10, 'name':'Changed later', 'description':'new'})
    assert reloaded.snapshot()['resolutions'][request['id']] == request_before
    ctx.application.bot_data['db'] = reloaded
    ctx.bot.send_message.reset_mock()
    parts = ['p', request['id'], option, str(request['revision']), str(request['stage_revision']), 'approve']
    q = query(1)
    asyncio.run(resolutions.handle_actions(q, parts, ctx, config, reloaded))
    receipt = reloaded.snapshot()['resolutions'][request['id']]
    assert receipt['status'] == 'resolved'
    messages = ctx.bot.send_message.await_args_list
    assert {c.kwargs['chat_id'] for c in messages} == set(range(1, 19))
    for call in messages:
        text = call.kwargs['text']
        assert '#10' in text and 'Changed later' not in text
        player_text(text)
        if option == 'accept':
            assert 'Money +125' in text if language == 'en' else 'Фінанси +125' in text
        else:
            assert '+125' not in text
    count = len(messages)
    asyncio.run(resolutions.handle_actions(q, parts, ctx, config, reloaded))
    assert len(ctx.bot.send_message.await_args_list) == count
    assert q.answer.await_args.kwargs['show_alert'] is True


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_global_custom_condition_labels_and_effect_receipts(db, config, language):
    ctx = context(db, config)
    db.set_player_language(1, language)
    db.set_locale_override(language, 'global_variables', 'tension', 'Localized <world>')
    tr = get_translator(ctx, 1)
    state = db.snapshot()
    condition = {'all': [
        {'compare': {'left': {'global':'tension'}, 'op':'>', 'right':{'number':10}}},
        {'compare': {'left': {'resource':{'country':{'fixed':COUNTRY['poland']}, 'name':'elite_support'}},
                     'op':'>', 'right':{'number':3}}}]}
    text = player_condition_text(condition, COUNTRY['germany'], state, tr)
    assert 'Localized <world>' in text
    assert ('🇵🇱 Poland' if language == 'en' else '🇵🇱 Польща') in text
    assert ('Elite support' if language == 'en' else 'Підтримка еліт') in text
    player_text(text)
    receipts = [ {'type':'add_global','name':'tension','before':10,'after':13},
        {'type':'add_resource','country':COUNTRY['germany'],'resource':'happiness','before':99,'after':100}]
    rendered = player_effects_html(receipts, COUNTRY['germany'], state, tr, outcomes=True)
    assert 'Localized &lt;world&gt; +3' in rendered and '+1' in rendered
    player_text(rendered)
    ET.fromstring('<root>'+rendered+'</root>')


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_country_displays_effective_spirit_conditional_and_hides_neutral(db, config, language):
    state = db.snapshot()
    name = COUNTRY['usa']
    state['countries'][name]['modifiers']['factory_production'] = 1.5
    state['campaign_modifiers'] = [{'id':'conditional','name':'Conditional','enabled':True,
        'target_mode':'one','target_countries':[name], 'modifier_key':'factory_production',
        'multiplier':0.5, 'conditions':[]}]
    before = deepcopy(state)
    values = resolve_effective_modifiers(state, name)
    assert values['factory_production'] == 1.5  # 1.5 base × 2 Spirit × 0.5 Conditional.
    tr = I18nManager(config).get_translator(language)
    text = describe_country(build_country(state['countries'][name]), state['global_variables'],
                            translator=tr, effective_modifiers=values)
    assert '×1.5' in text and '×1\n' not in text
    state['campaign_modifiers'][0]['multiplier'] = 1/3
    neutral = resolve_effective_modifiers(state, name)
    assert all(value == 1 for value in neutral.values())
    text = describe_country(build_country(state['countries'][name]), {}, translator=tr, effective_modifiers=neutral)
    assert ('Modifiers' if language == 'en' else 'Модифікатори') not in text
    assert before['countries'] == state['countries']
    # Verify the routed country UI receives effective values too.
    db.set_player_language(7, language)
    q = query(7)
    ctx = context(db, config)
    asyncio.run(country_ui.show_country_view(q, ctx, config, db))
    rendered = q.edit_message_text.await_args.args[0]
    assert '×2' in rendered


def test_manual_metadata_validated_reload_and_no_bootstrap_rewards(db, config):
    manual = {'uk':'Повідомте Адміну <обраний ресурс>.', 'en':'Tell the Admin <chosen resource>.'}
    before = db.snapshot()
    saved = db.upsert_control_decision(COUNTRY['germany'], {'number':18,'name':'Manual','manual_action':manual})
    candidate = dict(db.snapshot()['spirits']['germany-spirit-02'])
    candidate['manual_action'] = manual
    result = SpiritService(db, config=config).save(actor_user_id=90, candidate=candidate, expected_revision=candidate['revision'])
    assert result.status == 'updated'
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.list_control_decisions(COUNTRY['germany'])[-1]['manual_action'] == manual
    assert loaded.snapshot()['spirits'][candidate['id']]['manual_action'] == manual
    for field in ('countries', 'resolutions'):
        assert loaded.snapshot()[field] == before[field]
    assert parse_manual_action('uk: Звітуйте\nen: Report') == {'uk':'Звітуйте','en':'Report'}
    assert parse_manual_action('clear') == {}
    with pytest.raises(ValueError):
        normalize_manual_action({'uk':'only Ukrainian'})
    assert saved['id']


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_all_campaign_presentations_bounded_html_and_structured_followups(db, config, language):
    state = db.snapshot()
    tr = I18nManager(config).get_translator(language)
    for owner, entries in state['control_decisions'].items():
        for definition in entries:
            text = '\n\n'.join([
                decision_effects_html(definition, owner, state, tr),
                branch_summary(definition.get('player_branch'), language, tr, acting=owner,state=state,
                               allow_country_bindings=bool(definition.get('target_slots'))),
                approval_summary(definition.get('approval_stages'), tr, acting=owner,state=state,
                                 allow_country_bindings=bool(definition.get('target_slots'))),
                target_summary(definition, owner, state, tr),
                manual_action_html(definition, language, tr),
                decision_followups_html(definition, owner,state,tr)])
            player_text(text)
            for page in paginate_html(text):
                assert len(page) <= 3500
                ET.fromstring('<root>'+page+'</root>')
    followup = decision_followups_html(decision('russia',2),COUNTRY['russia'],state,tr)
    assert '3' in followup and '−30' in followup
    assert '−30' not in decision('russia',2)['description']
    for name in NAMES:
        assert country_label(name,state,tr).startswith(state['countries'][name]['flag'])
    assert country_label('Unknown',state,tr) == '🏳️ Unknown'
    long = player_effects_html([{'type':'add_resource','target':'acting','resource':'money','value':1}]*500,
                               COUNTRY['germany'], state,tr)
    pages = paginate_html(long)
    assert len(pages)>1
    for page in pages:
        assert len(page) <= 3500
        ET.fromstring('<root>'+page+'</root>')


def mechanic_projection(bundle):
    value = deepcopy(bundle)
    for c in value['countries']:
        c.pop('description', None)
    for entries in value['control_decisions'].values():
        for d in entries:
            d.pop('description',None)
            d.pop('manual_action',None)
            if d['id']=='austria-hungary-decision-01':
                for option in d['player_branch']['options']:
                    option.pop('label')
    for s in value['spirits'].values():
        s.pop('description',None)
        s.pop('manual_action',None)
    return value


def test_campaign_mechanics_exactly_match_authorized_start():
    from test_strict_payments import PAYMENT_BALANCES, requirement

    value = mechanic_projection(payload()['campaign_bootstrap'])
    reviewed = set()
    for entries in value['control_decisions'].values():
        for definition in entries:
            identity = definition['id']
            if identity not in PAYMENT_BALANCES:
                continue
            target = {'fixed': COUNTRY['britain']} if identity == 'greece-decision-12' else 'acting'
            added = [requirement(resource, amount, target)
                     for resource, amount in PAYMENT_BALANCES[identity]]
            if identity in {'ottomans-decision-01', 'britain-decision-03'}:
                added = [{'any': added}]
            assert definition['conditions'][-len(added):] == added
            del definition['conditions'][-len(added):]
            reviewed.add(identity)
    assert reviewed == PAYMENT_BALANCES.keys()
    britain = next(c for c in value['countries'] if c['name'] == COUNTRY['britain'])
    assert (britain['resources']['money'], britain['resources']['factories']) == (150, 2)
    belgium = next(d for d in value['control_decisions'][COUNTRY['belgium']]
                   if d['id'] == 'belgium-decision-10')
    assert belgium['name'] == 'Горіть у пеклі, смертливі Боші!'
    unlock = value['trigger_definitions']['usa-trade-unlock']
    assert unlock['source'] == {'kind': 'opening_move', 'country': COUNTRY['usa'], 'move': 4}
    insurgents = value['spirits']['insurgents-spirit-01']
    assert insurgents['modifiers'] == {'division_cap_multiplier': 999.0}
    deadline = value['trigger_definitions'].pop('italy-futurism-deadline')
    assert deadline == {
        'id': 'italy-futurism-deadline', 'revision': 1, 'name': 'italy-futurism-deadline',
        'enabled': True, 'source': {'kind': 'opening_move', 'country': COUNTRY['italy'], 'move': 5},
        'conditions': [{'decision': {'country': 'acting', 'number': 7,
                                    'definition_id': 'italy-decision-07', 'test': 'not_used'}}],
        'action': {'kind': 'effects', 'effects': [
            {'type': 'add_resource', 'target': 'acting', 'resource': 'factories',
             'value': -1, 'clamp_at_zero': True},
            {'type': 'add_resource', 'target': 'acting', 'resource': 'happiness',
             'value': -15, 'clamp_at_zero': True}]},
    }
    fleet = next(d for d in value['control_decisions'][COUNTRY['britain']]
                 if d['id'] == 'britain-decision-02')
    assert fleet.pop('player_branch') == {'options': [
        {'id': 'exchange', 'label': {
            'en': 'Exchange once: 20 Ships → 50 Finances (no further batches)',
            'uk': 'Обміняти один раз: 20 кораблів → 50 фінансів (без додаткових обмінів)'},
         'effects': [
             {'type': 'add_resource', 'target': 'acting', 'resource': 'ships',
              'value': -20, 'clamp_at_zero': False},
             {'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': 50}]},
        {'id': 'skip', 'label': {'en': 'Skip permanently (no exchange)',
                                'uk': 'Пропустити назавжди (без обміну)'}, 'effects': []}]}
    # Reverse only the exact R5.2 branch, R5.1 Trigger and R3 conditions asserted
    # above, the four earlier confirmed fields and the user-approved Insurgents
    # modifier in this comparison copy. Keep the complete historical fingerprint
    # to detect unrelated definition drift.
    insurgents['modifiers'] = {}
    britain['resources'].update(money=125, factories=1)
    belgium['name'] = 'Горіть у пеклі, спердливі Боші!'
    unlock['source']['move'] = 5
    digest = hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    assert digest == '7b845b30c72b35f5f763ed7cfbb8f5e5638b8fcafcd65b1418b44c3567deae61'


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_public_player_branch_is_generic_and_applies_actual_country(db, config, language):
    funded(db)
    db.set_player_language(2, language)
    db.set_player_language(18, language)
    ctx = context(db, config)
    assert DecisionWarService(db).select_decision(country=COUNTRY['austria-hungary'], number=1).status == 'saved'
    asyncio.run(admin_moves.perform_next_move(ctx, config, db, expected_move=1))
    public = '\n'.join(c.kwargs['text'] for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id'] == 18)
    for label in ('Galicia belongs to Ukraine!', 'Galicia belongs to Poland!') if language == 'en' else ('Галичина — Україна!', 'Галичина — Польща!'):
        assert label in public
    assert decision('austria-hungary', 1)['name'] in public
    assert decision('austria-hungary', 1)['description'] in public
    for value in ('−25', '+25', '−20', '+3', '−3'):
        assert value not in public
    record = next(r for r in db.snapshot()['resolutions'].values() if r['source']['kind']=='control_decision')
    ctx.bot.send_message.reset_mock()
    asyncio.run(resolutions.handle_actions(query(2), ['p', record['id'], 'unr', str(record['revision']),
        str(record['stage_revision']), 'choice'], ctx, config, db))
    assert db.snapshot()['resolutions'][record['id']]['status']=='resolved'
    assert {c.kwargs['chat_id'] for c in ctx.bot.send_message.await_args_list} == set(range(1,19))
    public = next(c.kwargs['text'] for c in ctx.bot.send_message.await_args_list if c.kwargs['chat_id']==18)
    assert ('Galicia belongs to Ukraine!' if language=='en' else 'Галичина — Україна!') in public
    assert ('🇺🇦 UNR' if language=='en' else '🇺🇦 УНР') in public and '+25' in public
    player_text(public)


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_admin_global_override_is_used_by_overview_button_and_detail(db, config, language):
    from bot.telegram.admin_router import handle_admin_actions
    db.set_default_language(language)
    db.set_player_language(90, language)
    db.set_locale_override(language, 'global_variables', 'tension', 'Localized <world>')
    ctx = context(db, config)
    q = query(90)
    asyncio.run(handle_admin_actions(q, 'globals', ctx, config, db))
    assert 'Localized &lt;world&gt;' in q.edit_message_text.await_args.args[0]
    button = next(b for row in q.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for b in row
                  if b.text.startswith('Localized <world>'))
    asyncio.run(handle_admin_actions(q, button.callback_data.removeprefix('admin:'), ctx, config, db))
    assert 'Localized &lt;world&gt;' in q.edit_message_text.await_args.args[0]


@pytest.mark.parametrize('language', ['en', 'uk'])
def test_unselected_recipients_stay_separate_and_relative_moves_are_localized(db, config, language):
    state=db.snapshot()
    tr=I18nManager(config).get_translator(language)
    effects=[{'type':'add_resource','target':{'binding':binding},'resource':'happiness','value':10}
             for binding in ('private_target_a','private_target_b')]
    text=player_effects_html(effects,COUNTRY['greece'],state,tr)
    assert ('Selected country 1' if language=='en' else 'Обрана країна 1') in text
    assert ('Selected country 2' if language=='en' else 'Обрана країна 2') in text
    assert 'private_target' not in text
    for move in ('source','since_source'):
        condition={'compare':{'left':{'move':move},'op':'>=','right':{'number':3}}}
        text=player_condition_text(condition,COUNTRY['greece'],state,tr)
        assert 'since_source' not in text
        if language=='uk':assert 'source' not in text
