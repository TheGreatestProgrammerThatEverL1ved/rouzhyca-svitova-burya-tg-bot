"""Source fidelity and hermetic startup/behavior of the actual production bundle."""
from copy import deepcopy
import importlib
import json
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application.admin_resources import AdminResourceService
from bot.application.countries import CountryService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.config import BotConfig, load_config
from bot.database import Database, initialise_from_config
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.domain.effects import EffectError, apply_effects
from bot.domain.resources import INFRASTRUCTURE_RESOURCES
from bot.domain.state_changes import projection_has_negative
from bot.domain.decision_history import uses
from bot.domain.triggers import RESOURCE_SOURCES

ROOT = Path(__file__).resolve().parents[1]
NAMES = ('Німецька імперія', 'Австро-Угорщина', 'Російська імперія', 'Османська імперія',
         'Франція', 'Великобританія', 'США', 'Болгарія', 'Румунія', 'Сербія', 'Греція',
         'Бельгія', 'УНР', 'Угорщина', 'Польща', 'Італія', 'Португалія', 'Повстанці')
SLUGS = ('germany', 'austria-hungary', 'russia', 'ottomans', 'france', 'britain', 'usa',
         'bulgaria', 'romania', 'serbia', 'greece', 'belgium', 'unr', 'hungary', 'poland',
         'italy', 'portugal', 'insurgents')
COUNTRY = dict(zip(SLUGS, NAMES))
COUNTS = (16, 11, 11, 12, 14, 12, 10, 12, 10, 10, 11, 14, 11, 10, 11, 13, 6, 8)
LOYALTIES = ('Прихильність австрійців', 'Прихильність Боснійців та Хорватів',
             'Прихильність Чехів', 'Прихильність Словаків', 'Прихильність Словенців')


def payload():
    return json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))


@pytest.fixture
def config():
    return BotConfig(bot_token='offline-test', **payload())


@pytest.fixture
def db(tmp_path, config):
    database = Database(path=tmp_path / 'production.json', remote_mirror=None)
    assert initialise_from_config(config, database) == 'applied'
    database.add_admin(90)
    database.commit(lambda state: state['sysadmins'].append(91))
    for i, country in enumerate(NAMES, 1):
        database.register_player(i)
        database.add_player_country(i, country)
    return database


def decision(slug, number):
    return payload()['campaign_bootstrap']['control_decisions'][COUNTRY[slug]][number-1]


def balance(db, slug, resource):
    c = db.snapshot()['countries'][COUNTRY[slug]]
    return c['extra_resources'].get(resource, c['resources'].get(resource))


def advance(db, through):
    while db.snapshot()['global_variables']['move_number'] < through:
        move = db.snapshot()['global_variables']['move_number']
        MoveService(db).progress(caps={}, expected_move=move)


def reload(db):
    return Database(path=db.path, remote_mirror=None)


def funded(db):
    # Supply costs without changing imported definitions or producing gameplay facts.
    def provision(state):
        for c in state['countries'].values():
            c['resources'].update(money=5000, steel=500, oil=500, divisions=200,
                                  ships=200, happiness=70)
            for key in c['extra_resources']:
                c['extra_resources'][key] = 50
    db.commit(provision)


def use(db, slug, number):
    assert DecisionWarService(db).select_decision(country=COUNTRY[slug], number=number).status == 'saved'
    advance(db, db.snapshot()['global_variables']['move_number'] + 1)


def request(db, slug, number):
    return next(r for r in db.snapshot()['resolutions'].values()
                if r['source']['country'] == COUNTRY[slug]
                and r['source']['definition']['id'] == decision(slug, number)['id'])


def respond(db, r, option, actor):
    stage = r['stages'][r['current_stage']]
    return ResolutionService(db).respond(resolution_id=r['id'], expected_revision=r['revision'],
        stage_id=stage['id'], expected_stage_revision=r['stage_revision'], option_id=option,
        actor_user_id=actor)


def source_sections():
    source = (ROOT / 'docs/game-rules/Svitova_Burya_Countries.md').read_text(encoding='utf-8')
    parts = re.split(r'^# (.+)\n', source, flags=re.M)[3:]
    return dict(zip(parts[::2], parts[1::2]))


def test_production_inventory_and_full_text():
    data = payload()
    bundle = data['campaign_bootstrap']
    assert bundle['dataset_id'] == 'svitova-burya-1910:v1'
    assert data['countries'] == data['seed_countries'] == data['seed_players'] == []
    assert data['seed_global_variables'] == {}
    assert tuple(c['name'] for c in bundle['countries']) == NAMES
    assert set(bundle['control_decisions']) == set(NAMES)
    assert 'Exampleland' not in json.dumps(bundle)
    source = source_sections()
    assert tuple(source) == NAMES
    ids = []
    for slug, name, count, country in zip(SLUGS, NAMES, COUNTS, bundle['countries']):
        body = source[name]
        intro, ds = body.split('## Контрольні рішення', 1)
        intro = intro.replace('25(45 max при Австро-Угорщині)(80 при незалежності)', '25')
        intro = intro.replace('20(45 max при Австро-Угорщині)(85 при незалежності)', '20')
        for heading in ('Національна мета','Стартові ресурси'):
            intro = re.sub('## '+heading+r'\n.*?(?=\n## |\Z)','',intro,flags=re.S)
        assert country['description'] == intro.strip()
        assert country['national_goal'] == body.split('## Національна мета\n', 1)[1].split('\n## ', 1)[0].strip()
        assert country['flag'] and country['cap_exempt'] == {'divisions': 0, 'ships': 0}
        assert country['can_trade'] is (slug != 'usa')
        assert country['disabled_resources'] == (['happiness'] if slug == 'austria-hungary' else [])
        headings = re.split(r'^### (\d+)\. (.+)\n', ds, flags=re.M)
        entries = bundle['control_decisions'][name]
        assert len(entries) == count
        for d, n, title, text in zip(entries, headings[1::3], headings[2::3], headings[3::3]):
            assert (d['number'], d['name'], d['description']) == (int(n), title, text.strip())
            assert d['id'] == f'{slug}-decision-{int(n):02}'
            ids.append(d['id'])
        ss = body.split('## Національний дух\n', 1)[1].split('\n## ', 1)[0]
        headings = re.split(r'^### (.+)\n', ss, flags=re.M)
        for i, (title, text) in enumerate(zip(headings[1::2], headings[2::2]), 1):
            spirit = bundle['spirits'][f'{slug}-spirit-{i:02}']
            assert (spirit['country'], spirit['name'], spirit['description']) == (name, title, text.strip())
    assert len(ids) == 202 and len(set(ids)) == 202
    for collection in ('spirits', 'trigger_definitions'):
        for id, d in bundle[collection].items():
            assert id == d['id'] and d['revision'] == 1
            assert re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', id)
            ids.append(id)
    for c in bundle['countries']:
        ids.extend(d['id'] for d in c['deals'])
    assert len(ids) == len(set(ids))
    assert len(bundle['spirits']) == 38
    assert bundle['spirits']['greece-spirit-02']['active'] is False
    assert bundle['spirits']['ottomans-spirit-01']['active'] is False
    assert all(s['active'] for id, s in bundle['spirits'].items()
               if id not in {'greece-spirit-02', 'ottomans-spirit-01'})


@pytest.mark.parametrize('slug,name', zip(SLUGS, NAMES))
def test_starting_resources_match_source(slug, name):
    country = next(c for c in payload()['campaign_bootstrap']['countries'] if c['name'] == name)
    starts = source_sections()[name].split('## Стартові ресурси\n', 1)[1].split('\n## ', 1)[0]
    labels = {'Фінанси':'money', 'Щастя':'happiness', 'Фабрики':'factories',
              'Військові заводи':'military_factories', 'Верфи':'shipyards',
              'Солдати (сухопутна сила)':'divisions', 'Кораблі (морська сила)':'ships',
              'Залізо':'steel', 'Нафта':'oil'}
    expected = {}
    for label, key in labels.items():
        match = re.search(re.escape(label) + r':\s*(\d+|-)', starts)
        expected[key] = int(match[1]) if match and match[1] != '-' else 0
    assert country['resources'] == expected
    caps = {'austria-hungary': {'steel': {'max': 200}}, 'belgium': {'steel': {'max':100}},
            'poland': {'steel': {'max':85}}, 'hungary': {'factories': {'max':2}}}
    assert country['resource_caps'] == caps.get(slug, {})
    extras = {'britain': {'imperial_influence':60}, 'unr': {'political_power':0},
              'poland': {'elite_support':0}, 'italy': {'church_approval':50},
              'austria-hungary':dict(zip(LOYALTIES, (80,30,50,50,50)))}
    assert country['extra_resources'] == extras.get(slug, {})


def test_corrected_and_intentionally_manual_definitions():
    for n in (12,13):
        d = decision('belgium', n)
        assert d['description'] == '' and d['effects'] == [] and d['conditions'] == []
        assert not d.get('approval_stages') and not d.get('player_branch')
    assert decision('hungary', 9)['effects'] == []
    assert decision('insurgents', 3)['effects'] == [
        {'type':'add_resource', 'target':'acting', 'resource':'money', 'value':-100}]
    assert 'approval_stages' not in decision('hungary', 1)
    assert 'Мадяризація' == decision('hungary', 1)['name']
    assert decision('hungary',1)['effects'] == [
        {'type':'add_resource','target':'acting','resource':'happiness','value':20},
        {'type':'add_resource','target':'acting','resource':'money','value':-50},
        *[{'type':'add_resource','target':{'fixed':COUNTRY['austria-hungary']},
           'resource':loyalty,'value':-10} for loyalty in LOYALTIES],
        {'type':'add_resource','target':{'fixed':COUNTRY['austria-hungary']},
         'resource':'money','value':-75}]
    assert 'Реконструкція флоту' == decision('britain', 2)['name']
    assert decision('britain', 10)['max_uses'] == 0
    assert '100 фін. **і** 10 імперського впливу' in decision('britain',10)['description']
    assert 'Кожна продана інфраструктура після шостої дає 150' in decision('romania',8)['description']
    assert 'репресії' not in decision('romania',2)['description']
    assert decision('greece',5)['name'] == 'Французька військова місія'
    bundle = payload()['campaign_bootstrap']
    assert bundle['spirits']['poland-spirit-01']['name'] == 'Голос знизу'
    assert 'Технічному коменданту' in bundle['spirits']['belgium-spirit-02']['description']
    assert '1:1.5' not in json.dumps(bundle, ensure_ascii=False)
    assert bundle['spirits']['russia-spirit-01']['modifiers'] == {}
    assert bundle['spirits']['serbia-spirit-01']['modifiers'] == {}
    assert bundle['spirits']['serbia-spirit-02']['modifiers'] == {}
    assert bundle['spirits']['insurgents-spirit-01']['modifiers'] == {}
    assert bundle['spirits']['austria-hungary-spirit-01']['modifiers'] == {'division_cap_multiplier':0.5}
    assert bundle['spirits']['britain-spirit-01']['modifiers'] == {'shipyard_production':2.0, 'shipyard_cost_multiplier':0.8}
    assert bundle['spirits']['usa-spirit-01']['modifiers'] == {'factory_production':2.0}
    france = bundle['countries'][4]
    assert france['modifiers'] == {'factory_cost_multiplier':1.25}
    assert decision('italy',7)['conditions'] == [
        {'compare': {'left': {'move':'current'}, 'op':'>=', 'right':{'number':1}}},
        {'compare': {'left': {'move':'current'}, 'op':'<', 'right':{'number':5}}}]
    assert decision('unr',5)['approval_stages'][0]['accept_effects'] == [
        {'type':'add_resource', 'target':'acting', 'resource':'divisions', 'value':40}]
    # Exceptions explicitly retain outside-bot effects rather than adding synthetic state.
    for slug, number in [('germany',13), ('romania',1), ('romania',8), ('serbia',10),
                         ('usa',1), ('usa',4), ('belgium',10), ('belgium',11)]:
        d = decision(slug,number)
        assert d['description'] and d['effects'] == []


def test_real_file_parser_and_bootstrap_idempotency(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.json'
    config_file.write_bytes((ROOT / 'config.json').read_bytes())
    monkeypatch.setenv('BOT_TOKEN','offline-test')
    monkeypatch.setattr('bot.config.load_dotenv', lambda *a, **k: None)
    config = load_config(config_file)
    db = Database(path=tmp_path / 'campaign.json', remote_mirror=None)
    assert initialise_from_config(config,db) == 'applied'
    state, disk = db.snapshot(), db.path.read_bytes()
    assert tuple(state['countries']) == NAMES
    assert state['campaign_bootstrap_receipt'] == {'dataset_id':'svitova-burya-1910:v1'}
    assert state['event_facts'] == state['trigger_occurrences'] == {}
    assert state['control_decision_history']['uses'] == []
    assert state['global_variables']['move_number'] == 1
    assert initialise_from_config(config,db) == 'already_applied'
    assert reload(db).snapshot() == state
    assert initialise_from_config(load_config(config_file),reload(db)) == 'already_applied'
    assert db.path.read_bytes() == disk
    db.add_admin(90)
    assert TriggerService(db).initialize_campaign(actor_user_id=90) == 'initialized'
    assert db.snapshot()['trigger_occurrences']
    accepted = db.snapshot()
    assert TriggerService(reload(db)).initialize_campaign(actor_user_id=90) == 'already_initialized'
    assert reload(db).snapshot() == accepted


@pytest.mark.parametrize('scenario', ['existing','mismatch','edits'])
def test_production_bootstrap_preserves_authoritative_campaign(tmp_path, config, scenario):
    db = Database(path=tmp_path / 'campaign.json', remote_mirror=None)
    if scenario == 'existing':
        db.create_country('Existing', {'resources': {'money':321}})
        expected = 'existing_campaign'
    else:
        initialise_from_config(config,db)
        if scenario == 'mismatch':
            data = payload()
            data['campaign_bootstrap']['dataset_id'] = 'different:v1'
            config = BotConfig(bot_token='offline-test',**data)
            expected = 'dataset_mismatch'
        else:
            db.delete_country(COUNTRY['portugal'])
            def edits(state):
                state['countries'][COUNTRY['usa']]['can_trade'] = True
                state['countries'][COUNTRY['hungary']]['resource_caps'] = {}
                state['countries'][COUNTRY['germany']]['resources']['money'] = 987
                state['control_decisions'][COUNTRY['germany']].pop()
                state['spirits'].pop('germany-spirit-02')
                state['trigger_definitions'].pop('usa-trade-unlock')
            db.commit(edits)
            expected = 'already_applied'
    state, disk = db.snapshot(), db.path.read_bytes()
    assert initialise_from_config(config,reload(db)) == expected
    assert reload(db).snapshot() == state and db.path.read_bytes() == disk


@pytest.mark.parametrize('slug,number,expected', [
    ('germany',3, {'money':-100,'ships':-30}),
    ('austria-hungary',3, {'money':175,'factories':1,'Прихильність Боснійців та Хорватів':-30}),
    ('ottomans',5, {'money':-50,'happiness':-10,'divisions':25}),
])
def test_corrected_immediate_production_effects(db, slug, number, expected):
    funded(db)
    # Snapshot just before the Decision: progress also performs normal production.
    from bot.domain.moves import resolve_move
    state = db.snapshot()
    assert DecisionWarService(db).select_decision(country=COUNTRY[slug],number=number).status == 'saved'
    chosen = db.snapshot()
    result = resolve_move(chosen, caps={})
    facts = [f for f in result.state['event_facts'].values()
             if f['source']['kind'] == 'decision_used' and f['country'] == COUNTRY[slug]]
    changes = {f['payload']['resource']:f['payload']['requested_delta'] for f in facts}
    assert changes == expected
    if slug == 'germany':
        for other, deltas in [('france',{'happiness':-15,'money':-200}),
                              ('britain',{'happiness':-15,'money':-200}),
                              ('usa',{'happiness':-10,'money':-50})]:
            assert {f['payload']['resource']:f['payload']['requested_delta']
                    for f in result.state['event_facts'].values()
                    if f['source']['kind']=='decision_used' and f['country']==COUNTRY[other]} == deltas
        assert result.state['global_variables']['tension'] == 10
    use_history = result.state['control_decision_history']['uses']
    assert use_history[-1]['definition_id'] == decision(slug,number)['id']


def test_austria_hungary_germany_approval_corrected_no_extra_bonuses(db):
    funded(db)
    use(db,'austria-hungary',10)
    r = request(db,'austria-hungary',10)
    db = reload(db)
    before = {s: {k:balance(db,s,k) for k in ('money','happiness')} for s in ('germany','hungary','austria-hungary')}
    assert respond(db,r,'accept',1).status == 'resolved'
    assert balance(db,'germany','money') == before['germany']['money'] + 125
    assert balance(db,'germany','happiness') == before['germany']['happiness']
    assert balance(db,'hungary','money') == before['hungary']['money'] - 75
    assert balance(db,'hungary','happiness') == before['hungary']['happiness'] - 10
    assert balance(db,'austria-hungary','money') == before['austria-hungary']['money'] + 75
    assert balance(db,'austria-hungary','happiness') == before['austria-hungary']['happiness']


@pytest.mark.parametrize('option,expected', [('factory', {'factories':1,'money':75,'happiness':10}),
                                          ('mobilize', {'military_factories':1,'divisions':20,'happiness':-15})])
def test_ottoman_refugee_corrected_branches_reload(db, option, expected):
    funded(db)
    use(db,'ottomans',6)
    db = reload(db)
    before = {key:balance(db,'ottomans',key) for key in expected}
    assert respond(db,request(db,'ottomans',6),option,4).status == 'resolved'
    assert {key:balance(db,'ottomans',key)-value for key,value in before.items()} == expected
    after = db.snapshot()
    assert reload(db).snapshot() == after


def test_russia_branch_unr_loss(db):
    funded(db)
    use(db,'russia',7)
    facts = [f for f in db.snapshot()['event_facts'].values()
             if f['source']['kind'] == 'decision_used' and f['country'] == COUNTRY['unr']]
    assert {f['payload']['resource']:f['payload']['requested_delta'] for f in facts} == {'happiness':-15,'money':-50}
    db = reload(db)
    before = balance(db,'russia','factories')
    assert respond(db,request(db,'russia',7),'factory',3).status == 'resolved'
    assert balance(db,'russia','factories') == before+1


def test_admin_approval_spirit_transition_and_rejection(db):
    funded(db)
    use(db,'germany',16)
    r = request(db,'germany',16)
    assert respond(db,r,'accept',1).status == 'unauthorized'
    before = balance(db,'unr','happiness')
    assert respond(db,r,'accept',91).status == 'resolved'
    assert balance(db,'unr','happiness') == before-15
    assert not db.snapshot()['spirits']['unr-spirit-02']['active']
    advance(db,3)
    use(db,'france',13)
    r = request(db,'france',13)
    before = db.snapshot()['countries'][COUNTRY['france']]
    assert respond(db,r,'decline',91).status == 'resolved'
    assert db.snapshot()['countries'][COUNTRY['france']] == before


def test_history_condition_and_unr_soldiers(db):
    funded(db)
    assert DecisionWarService(db).select_decision(country=COUNTRY['unr'],number=5).status == 'conditions_not_met'
    use(db,'unr',1)
    use(db,'unr',5)
    before = balance(db,'unr','divisions')
    assert respond(db,request(db,'unr',5),'accept',2).status == 'resolved'
    # Regular soldiers obey the real UNR iron cap.
    assert balance(db,'unr','divisions') == min(before+40,500)


@pytest.mark.parametrize('first', ['war','world_war'])
def test_greece_production_lifecycle_both_orders(db, first):
    funded(db)
    assert not db.snapshot()['spirits']['greece-spirit-02']['active']
    if first == 'war':
        db.start_war(COUNTRY['greece'],COUNTRY['france'])
    else:
        assert WtRuleService(db).set_world_war(actor_user_id=90,expected=0,value=1) == 'updated'
        assert db.snapshot()['spirits']['greece-spirit-02']['active']
    before = (balance(db,'greece','steel'), balance(db,'greece','divisions'))
    db = reload(db)
    if first == 'war':
        WtRuleService(db).set_world_war(actor_user_id=90,expected=0,value=1)
    else:
        db.start_war(COUNTRY['greece'],COUNTRY['france'])
    assert (balance(db,'greece','steel'), balance(db,'greece','divisions')) == (before[0]+20,before[1]+25)
    assert not db.snapshot()['spirits']['greece-spirit-02']['active']
    db.end_war(COUNTRY['greece'],COUNTRY['france'])
    db.start_war(COUNTRY['greece'],COUNTRY['france'])
    assert balance(db,'greece','divisions') == before[1]+25


def test_poland_requested_happiness_and_paid_construction(db):
    funded(db)
    admin = AdminResourceService(db)
    admin.adjust_single(country=COUNTRY['poland'],resource='happiness',delta=30)
    before = balance(db,'poland','elite_support')
    admin.adjust_single(country=COUNTRY['poland'],resource='happiness',delta=25)
    assert balance(db,'poland','happiness') == 100
    assert balance(db,'poland','elite_support') == before+2
    db = reload(db)
    admin = AdminResourceService(db)
    admin.adjust_single(country=COUNTRY['poland'],resource='happiness',delta=5)
    assert balance(db,'poland','elite_support') == before+3
    purchase = CountryService(db)
    before = balance(db,'poland','elite_support')
    for kind in ('factories','military_factories'):
        assert purchase.purchase_building(country=COUNTRY['poland'],resource=kind,quantity=1,
            base_prices={kind:10},global_modifiers={},modifier_key=None).status == 'success'
    assert balance(db,'poland','elite_support') == before+1
    source = payload()['campaign_bootstrap']['trigger_definitions']['poland-happiness-support']['source']
    assert set(source['source_kinds']) == RESOURCE_SOURCES


def test_cap_exempt_gain_and_unlimited_serbian_deal(db):
    funded(db)
    use(db,'germany',7)
    assert db.snapshot()['countries'][COUNTRY['germany']]['cap_exempt']['ships'] == 20
    service = CountryService(db)
    before = balance(db,'serbia','divisions')
    for _ in range(3):
        assert service.purchase_deal_for_player(actor_user_id=10,country=COUNTRY['serbia'],
            deal_id='serbia-mobilization',quantity=1).status == 'success'
    assert balance(db,'serbia','divisions') == before
    assert db.snapshot()['countries'][COUNTRY['serbia']]['cap_exempt']['divisions'] == 60
    assert reload(db).snapshot()['countries'][COUNTRY['serbia']]['cap_exempt']['divisions'] == 60


def test_exact_assignment_insurgent_ultimatum(db):
    funded(db)
    db.commit(lambda state: state['countries'][COUNTRY['unr']].update(cap_exempt={'divisions':17,'ships':0}))
    use(db,'insurgents',2)
    assert respond(db,request(db,'insurgents',2),'accept',13).status == 'resolved'
    assert balance(db,'unr','divisions') == balance(db,'unr','military_factories') == 0
    assert db.snapshot()['countries'][COUNTRY['unr']]['cap_exempt']['divisions'] == 0


def test_hungary_factory_cap_rejects_without_charge(db):
    funded(db)
    purchase = CountryService(db)
    args = dict(country=COUNTRY['hungary'],resource='factories',quantity=2,
                base_prices={'factories':200},global_modifiers={},modifier_key=None)
    assert purchase.purchase_building(**args).status == 'success'
    before = db.snapshot()['countries'][COUNTRY['hungary']]
    args['quantity'] = 1
    assert purchase.purchase_building(**args).status == 'capped'
    assert db.snapshot()['countries'][COUNTRY['hungary']] == before


@pytest.mark.parametrize('slug,maximum', [('austria-hungary',200),('belgium',100),('poland',85)])
def test_production_steel_caps(db, slug, maximum):
    AdminResourceService(db).adjust_single(country=COUNTRY[slug],resource='steel',delta=1000)
    assert balance(db,slug,'steel') == maximum
    assert reload(db).snapshot()['countries'][COUNTRY[slug]]['resource_caps'] == {'steel':{'max':maximum}}


def test_delayed_and_recurring_triggers_pending_reload(db):
    funded(db)
    db.start_war(COUNTRY['russia'],COUNTRY['germany'])
    use(db,'russia',2)
    assert not any(o['status']=='applied' for o in db.snapshot()['trigger_occurrences'].values()
                   if o['trigger']['id']=='russia-patriotism-expiry')
    advance(db,3)
    db = reload(db)
    advance(db,4)
    timers = [o for o in db.snapshot()['trigger_occurrences'].values()
              if o['trigger']['id']=='russia-patriotism-expiry']
    assert len(timers)==1 and timers[0]['status']=='applied'
    assert db.snapshot()['spirits']['ottomans-spirit-01']['active']
    requests = [r for r in db.snapshot()['resolutions'].values()
                if r['source']['id']=='ottomans-shackles-choice']
    assert len(requests)==1
    db = reload(db)
    assert respond(db,requests[0],'happiness',4).status == 'resolved'
    advance(db,5)
    assert len([r for r in db.snapshot()['resolutions'].values()
                if r['source']['id']=='ottomans-shackles-choice'])==2
    assert db.snapshot()['countries'][COUNTRY['usa']]['can_trade'] is True
    losses = [o for o in db.snapshot()['trigger_occurrences'].values()
              if o['trigger']['id']=='russia-prison-loss' and o['status']=='applied']
    assert len(losses)==1


def test_romania_committed_trades_and_usa_access(db):
    from bot.application.trades import TradeService
    from bot.models import Trade
    from bot.utils import trade_to_record
    funded(db)
    assert DecisionWarService(db).select_decision(country=COUNTRY['romania'],number=7).status == 'conditions_not_met'
    for n in range(5):
        trade = Trade(str(n),COUNTRY['romania'],COUNTRY['germany'],{'money':1},{},
                      {COUNTRY['romania']:{9:True},COUNTRY['germany']:{1:True}},1.0,100.0,trade_type='silent')
        db.upsert_trade(trade.trade_id,trade_to_record(trade))
        assert TradeService(db,clock=lambda:12.5).execute(trade,caps={}).status == 'success'
    assert DecisionWarService(reload(db)).select_decision(country=COUNTRY['romania'],number=7).status == 'saved'
    trade = Trade('usa',COUNTRY['usa'],COUNTRY['germany'],{'money':1},{},
                  {COUNTRY['usa']:{7:True},COUNTRY['germany']:{1:True}},1.0,100.0,trade_type='silent')
    db.upsert_trade(trade.trade_id,trade_to_record(trade))
    assert TradeService(db,clock=lambda:12.5).execute(trade,caps={}).status == 'trade_blocked'
    advance(db,5)
    db = reload(db)
    assert TradeService(db,clock=lambda:12.5).execute(trade,caps={}).status == 'success'


def test_world_war_condition_uses_independent_flag(db):
    from bot.domain.state_changes import condition_passes, global_condition_passes
    predicate = decision('usa',7)['conditions'][0]
    state = db.snapshot()
    for flag, tension in ((0,100),(1,0)):
        state['world_war'] = flag
        state['global_variables']['tension'] = tension
        assert evaluate_tree(predicate,state,EvaluationContext(COUNTRY['usa'],1)) is (flag==0)
        assert condition_passes('global.world_war == 0',state,COUNTRY['usa']) is (flag==0)
        assert global_condition_passes('global.world_war == 0',state) is (flag==0)
    WtRuleService(db).set_world_war(actor_user_id=90,expected=0,value=1)
    assert DecisionWarService(db).select_decision(country=COUNTRY['usa'],number=7).status == 'conditions_not_met'
    WtRuleService(db).set_world_war(actor_user_id=90,expected=1,value=0)
    assert DecisionWarService(db).select_decision(country=COUNTRY['usa'],number=7).status == 'saved'
    assert 'world_war' not in db.snapshot()['global_variables']


def test_production_rendering_player_admin_and_descriptions(db, config):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from bot.i18n import I18nManager
    from bot.telegram.country import show_country_view
    from bot.telegram.decisions import show_country_decisions
    from bot.telegram.admin_decisions import _render_control_decision_list
    from bot.presentation import paginate_markdown_html
    from bot.utils import build_country
    from bot.telegram.common import get_translator
    config.enable_i18n = True
    manager = I18nManager(config)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={'config':config,'db':db,
        'i18n':manager,'resource_caps':{},'resource_emojis':{}}),user_data={},
        bot=SimpleNamespace(edit_message_text=AsyncMock(),send_message=AsyncMock()))
    lengths = []
    async def check():
        for language in ('en','uk'):
            for actor,name in enumerate(NAMES,1):
                db.set_player_language(actor,language)
                query = SimpleNamespace(from_user=SimpleNamespace(id=actor),
                    message=SimpleNamespace(chat_id=actor,message_id=1),
                    edit_message_text=AsyncMock(),answer=AsyncMock())
                country = build_country(db.snapshot()['countries'][name])
                await show_country_view(query,context,config,db,country_name=name)
                lengths.append(('country',name,language,len(query.edit_message_text.await_args.args[0])))
                for page in range(COUNTS[actor-1]):
                    await show_country_decisions(query,context,config,db,page=page,
                        country_view=country,country_name=name,flow_token='test')
                    lengths.append(('decisions',name,language,len(query.edit_message_text.await_args.args[0])))
                seen = set()
                for page in range(COUNTS[actor-1]):
                    admin_state = {'translator':get_translator(context,actor), 'decision_page':page}
                    await _render_control_decision_list(context,admin_state,db,name,query=query)
                    text = query.edit_message_text.await_args.args[0]
                    seen.update(int(n) for n in re.findall(r'<b>#(\d+)</b>',text))
                    lengths.append(('admin',name,language,len(text)))
                assert seen == set(range(1,COUNTS[actor-1]+1))
                for call in query.edit_message_text.await_args_list:
                    for row in call.kwargs['reply_markup'].inline_keyboard:
                        for button in row:
                            assert len(button.callback_data.encode())<=64
        for collection in ('spirits','control_decisions'):
            values = db.snapshot()[collection].values()
            for records in values:
                for d in records if isinstance(records,list) else [records]:
                    assert all(len(p)<=2000 for p in paginate_markdown_html(d['description']))
    asyncio.run(check())
    oversized = [x for x in lengths if x[-1]>4096]
    assert not oversized, oversized


def test_production_branches_approvals_deals_and_trigger_inventory():
    bundle = payload()['campaign_bootstrap']
    branches = {(s,n):len(decision(s,n)['player_branch']['options']) for s,n in (
        ('austria-hungary',1),('russia',7),('ottomans',1),('ottomans',6),
        ('britain',3),('britain',9),('belgium',7))}
    actual = {(s,d['number']):len(d['player_branch']['options']) for s in SLUGS
              for d in bundle['control_decisions'][COUNTRY[s]] if d.get('player_branch')}
    assert actual == branches
    assert set(branches.values()) == {2,3}
    country_approvals = {('austria-hungary',10):'germany',('ottomans',8):'germany',
        ('france',6):'russia',('france',7):'usa',('britain',4):'italy',('britain',8):'france',
        ('bulgaria',11):'serbia',('romania',5):'russia',('serbia',5):'france',
        ('serbia',6):'russia',('greece',5):'france',('unr',5):'austria-hungary',
        ('poland',4):'austria-hungary',('poland',8):'austria-hungary',('poland',9):'unr',
        ('insurgents',2):'unr'}
    for (slug,n), target in country_approvals.items():
        assert decision(slug,n)['approval_stages'][0]['country'] == COUNTRY[target]
    admin_approvals = {('germany',4),('germany',9),('germany',11),('germany',16),
        ('ottomans',2),('france',10),('france',12),('france',13),('britain',6),('britain',9),
        ('usa',3),('serbia',1),('belgium',6),('unr',6),('unr',8),('unr',9),
        ('poland',2),('poland',6),('poland',10),('italy',9),('italy',11),('insurgents',7)}
    actual_admin = {(s,d['number']) for s in SLUGS for d in bundle['control_decisions'][COUNTRY[s]]
                    if any(a['kind']=='admin_approval' for a in d.get('approval_stages',[]))}
    assert actual_admin == admin_approvals
    repeats = {('germany',2):2,('austria-hungary',2):3,('russia',4):2,('britain',3):2,
        ('britain',10):0,('usa',1):2,('romania',1):2,('belgium',4):2,('belgium',14):0,
        ('hungary',3):2,('italy',3):3,('italy',6):2}
    for s in SLUGS:
        for d in bundle['control_decisions'][COUNTRY[s]]:
            assert d['max_uses']==repeats.get((s,d['number']),1)
    assert len(bundle['countries'][5]['deals'])==5
    assert bundle['countries'][9]['deals'][0]['cap_exempt_outputs']=={'divisions':20}
    assert bundle['countries'][9]['deals'][0]['inputs']=={'happiness':20,'money':100}
    assert bundle['countries'][14]['deals'][0]['inputs']=={'money':75}
    assert bundle['countries'][14]['deals'][0]['outputs']=={'elite_support':1}
    assert {d['id'] for d in bundle['countries'][15]['deals']}=={'italy-vatican-donation','italy-vatican-plunder'}
    assert sum(len(c['deals']) for c in bundle['countries'])==9
    assert all(d['max_per_move']==0 for c in bundle['countries'] for d in c['deals'])
    triggers = bundle['trigger_definitions']
    assert set(triggers)=={'russia-patriotism-expiry','russia-prison-loss','usa-trade-unlock',
        'greece-eirene-activation','greece-eirene-war-entry','britain-golden-age',
        'britain-imperial-crisis','poland-happiness-support','poland-construction-support',
        'ottomans-shackles-activation','ottomans-shackles-loss','ottomans-shackles-choice',
        'ottomans-shackles-terminal','ottomans-shackles-removal'}
    assert triggers['russia-patriotism-expiry']['delay_moves']==3
    assert triggers['usa-trade-unlock']['source']=={'kind':'opening_move','country':'США','move':5}
    assert triggers['poland-happiness-support']['source']['accumulation']=='positive_requested_per_move'
    assert triggers['poland-construction-support']['source']['types']==['factories','military_factories','shipyards']
    assert triggers['greece-eirene-war-entry']['source']['kind']=='world_war_war_active'
    assert all(d['conditions'][0]['compare']['op']=='<=' for k,d in triggers.items()
               if k in {'ottomans-shackles-choice','ottomans-shackles-loss'})
    assert all(e['type']!='deactivate_spirit' for o in decision('ottomans',1)['player_branch']['options'] for e in o['effects'])


@pytest.mark.parametrize('infrastructure', [0,1,5])
def test_britain_recurring_bands_and_ottoman_move_eight(db, infrastructure):
    funded(db)
    if infrastructure != 1:
        db.commit(lambda state: state['countries'][COUNTRY['ottomans']]['resources'].update(
            factories=infrastructure, military_factories=infrastructure))
    db.commit(lambda state: state['countries'][COUNTRY['britain']]['extra_resources'].update(imperial_influence=90))
    assert TriggerService(db).initialize_campaign(actor_user_id=90)=='initialized'
    opening_money = balance(db,'britain','money')
    assert opening_money==5050
    advance(db,2)
    assert balance(db,'britain','money')==opening_money+150  # 2 factories + Spirit tick
    db = reload(db)
    AdminResourceService(db).adjust_single(country=COUNTRY['britain'],resource='imperial_influence',delta=-61)
    advance(db,3)
    assert balance(db,'britain','money')==opening_money+175
    advance(db,8)
    state = db.snapshot()
    assert not state['spirits']['ottomans-spirit-01']['active']
    remaining = max(0,infrastructure-2)
    assert balance(db,'ottomans','factories')==balance(db,'ottomans','military_factories')==remaining
    terminal = next(o for o in state['trigger_occurrences'].values()
                    if o['trigger']['id']=='ottomans-shackles-terminal')
    assert terminal['status']=='applied'
    for resource in ('factories','military_factories'):
        fact = next(f['payload'] for f in state['event_facts'].values()
                    if f['source']['kind']=='trigger_occurrence'
                    and f['source']['id'].startswith(terminal['id']+':')
                    and f['kind']=='resource_changed' and f['payload']['resource']==resource)
        assert (fact['before'],fact['after'],fact['requested_delta'],fact['applied_delta'])==(
            infrastructure,remaining,-2,remaining-infrastructure)
    losses = [o for o in state['trigger_occurrences'].values() if o['trigger']['id']=='ottomans-shackles-loss']
    assert len(losses)==5 and all(o['status']=='applied' for o in losses)
    choices = [r for r in state['resolutions'].values() if r['source']['id']=='ottomans-shackles-choice']
    assert len(choices)==5
    db = reload(db)
    assert respond(db,choices[-1],'happiness',4).status=='resolved'
    advance(db,9)
    assert len([o for o in db.snapshot()['trigger_occurrences'].values() if o['trigger']['id']=='ottomans-shackles-loss'])==5
    assert len([o for o in db.snapshot()['trigger_occurrences'].values()
                if o['trigger']['id']=='ottomans-shackles-terminal'])==1


@pytest.mark.parametrize('decline_at', [None,'france','britain'])
def test_ottoman_approval_removal_requires_both_countries_and_survives_reload(db, decline_at):
    funded(db)
    advance(db,4)
    r = next(r for r in db.snapshot()['resolutions'].values()
             if r['source']['id']=='ottomans-shackles-removal')
    before = {s:(balance(db,s,'money'),balance(db,s,'happiness')) for s in ('france','britain')}
    assert respond(db,r,'no' if decline_at=='france' else 'yes',5).status == (
        'resolved' if decline_at=='france' else 'advanced')
    assert all((balance(db,s,'money'),balance(db,s,'happiness'))==v for s,v in before.items())
    db = reload(db)
    r = db.snapshot()['resolutions'][r['id']]
    if decline_at!='france':
        assert respond(db,r,'no' if decline_at=='britain' else 'yes',6).status=='resolved'
    assert db.snapshot()['spirits']['ottomans-spirit-01']['active'] is (decline_at is not None)
    for s,(money,happiness) in before.items():
        assert (balance(db,s,'money'),balance(db,s,'happiness')) == (
            money-(200 if decline_at is None else 0),happiness-(10 if decline_at is None else 0))
    if decline_at is None:
        advance(db,8)
        assert balance(db,'ottomans','factories')==balance(db,'ottomans','military_factories')==1
        terminal = next(o for o in db.snapshot()['trigger_occurrences'].values()
                        if o['trigger']['id']=='ottomans-shackles-terminal')
        assert terminal['status']=='skipped'


@pytest.mark.parametrize('accept', [True,False])
def test_britain_branch_then_admin_approval_charges_only_on_success(db, accept):
    funded(db)
    use(db,'britain',9)
    r = request(db,'britain',9)
    before = balance(db,'britain','money')
    assert respond(db,r,'arab',6).status=='advanced'
    assert balance(db,'britain','money')==before
    db = reload(db)
    r = db.snapshot()['resolutions'][r['id']]
    assert respond(db,r,'accept' if accept else 'decline',91).status=='resolved'
    assert balance(db,'britain','money')==before-(300 if accept else 0)


def test_all_imported_negative_infrastructure_effects_have_audited_semantics(db):
    def negative_effects(value, path=()):
        if isinstance(value, dict):
            if (value.get('type') == 'add_resource' and value.get('resource') in INFRASTRUCTURE_RESOURCES
                    and value['value'] < 0):
                yield path, value
            for key, item in value.items():
                yield from negative_effects(item, (*path, key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield from negative_effects(item, (*path, index))
    state = db.snapshot()
    definitions = {key: state[key] for key in ('control_decisions', 'trigger_definitions', 'spirits')}
    found = list(negative_effects(definitions))
    assert len(found) == 22
    strict = {path for path, effect in found if effect.get('clamp_at_zero') is False}
    assert strict == {
        ('control_decisions', COUNTRY['bulgaria'], 7, 'effects', 0),
        ('control_decisions', COUNTRY['insurgents'], 7, 'effects', 0),
        ('control_decisions', COUNTRY['ottomans'], 0, 'player_branch', 'options', 0, 'effects', 0),
        ('control_decisions', COUNTRY['ottomans'], 0, 'player_branch', 'options', 1, 'effects', 0),
    }
    for path, effect in found:
        acting = path[1] if path[0] == 'control_decisions' else COUNTRY['ottomans']
        trial = deepcopy(state)
        for country in trial['countries'].values():
            country['resources'].update({resource: 0 for resource in INFRASTRUCTURE_RESOURCES})
        original = deepcopy(trial)
        context = EvaluationContext(acting, 1, target_bindings={'target': COUNTRY['france']})
        if path in strict:
            with pytest.raises(EffectError, match='negative resource'):
                apply_effects(trial, {'effects': [effect]}, context)
            assert trial == original
        else:
            outcomes = apply_effects(trial, {'effects': [effect]}, context)
            assert outcomes[0]['after'] == 0


@pytest.mark.parametrize('slug,reward,amount', [('bulgaria','military_factories',2), ('insurgents','divisions',40)])
@pytest.mark.parametrize('factories', [0,1,2])
def test_production_infrastructure_exchange_requires_full_payment(db, slug, reward, amount, factories):
    funded(db)
    country = COUNTRY[slug]
    db.commit(lambda state: state['countries'][country]['resources'].update(factories=factories, military_factories=0))
    definition = db.list_control_decisions(country)[7]
    assert definition['effects'][0]['clamp_at_zero'] is False
    assert projection_has_negative(db.snapshot(), country, definition) is (factories < 2)
    before = db.snapshot()
    result = DecisionWarService(db).select_decision(country=country, number=8)
    if factories < 2:
        assert result.status == 'conditions_not_met'
        assert db.snapshot() == before
        # Recheck persisted selections at Next Move, including a revoked cost.
        db.commit(lambda state: state['control_decision_choices'].update({country: {'number':8, 'move':1}}))
    else:
        assert result.status == 'saved'
    MoveService(db).progress(caps={}, expected_move=1)
    assert balance(db, slug, 'factories') == (0 if factories == 2 else factories)
    assert balance(db, slug, reward) == before['countries'][country]['resources'][reward] + (amount if factories == 2 else 0)
    assert len(uses(db.snapshot(), country=country)) == (1 if factories == 2 else 0)
    decision_facts = [fact for fact in db.snapshot()['event_facts'].values()
                      if fact['source']['kind'] == 'decision_used' and fact['country'] == country]
    assert bool(decision_facts) is (factories == 2)
    assert reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('slug,reward', [('bulgaria','military_factories'), ('insurgents','divisions')])
def test_production_exchange_cost_revoked_after_selection_does_not_consume_or_reward(db, slug, reward):
    funded(db)
    country = COUNTRY[slug]
    db.commit(lambda state: state['countries'][country]['resources'].update(factories=2, military_factories=0))
    assert DecisionWarService(db).select_decision(country=country, number=8).status == 'saved'
    db.commit(lambda state: state['countries'][country]['resources'].update(factories=1))
    previous = balance(db, slug, reward)
    MoveService(db).progress(caps={}, expected_move=1)
    assert balance(db, slug, 'factories') == 1 and balance(db, slug, reward) == previous
    assert uses(db.snapshot(), country=country) == []


@pytest.mark.parametrize('option,resource', [('factory','factories'), ('military','military_factories')])
def test_production_ottoman_branch_pays_selected_building_in_full(db, option, resource):
    funded(db)
    db.commit(lambda state: state['countries'][COUNTRY['ottomans']]['resources'].update(
        factories=1 if option=='factory' else 0, military_factories=1 if option=='military' else 0))
    use(db, 'ottomans', 1)
    pending = request(db, 'ottomans', 1)
    db = reload(db)
    assert respond(db, pending, option, 4).status == 'resolved'
    assert balance(db, 'ottomans', resource) == 0
    assert len(uses(db.snapshot(), country=COUNTRY['ottomans'])) == 1
    effect = db.snapshot()['resolutions'][pending['id']]['outcome']['effects'][0]
    assert effect['before'] == 1 and effect['after'] == 0


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en','uk'])
@pytest.mark.parametrize('blocked,alternative', [('factory','military'), ('military','factory')])
async def test_production_ottoman_unaffordable_branch_keeps_affordable_alternative_routed(db, config, language, blocked, alternative):
    from bot.i18n import I18nManager
    from bot.telegram.common import get_translator
    main = importlib.import_module('bot.main')
    funded(db)
    db.set_player_language(4, language)
    db.commit(lambda state: state['countries'][COUNTRY['ottomans']]['resources'].update(
        factories=1 if alternative=='factory' else 0, military_factories=1 if alternative=='military' else 0))
    use(db, 'ottomans', 1)
    pending = request(db, 'ottomans', 1)
    db = reload(db)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={'db':db, 'config':config, 'i18n':I18nManager(config)}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    query = SimpleNamespace(data='r:v:'+pending['id'], from_user=SimpleNamespace(id=4),
        message=SimpleNamespace(chat_id=4, message_id=1), answer=AsyncMock(), edit_message_text=AsyncMock())
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    buttons = [button for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for button in row]
    callbacks = {option: next(button.callback_data for button in buttons if f':{option}:' in button.callback_data)
                 for option in (blocked, alternative)}
    assert all(len(callback.encode()) <= 64 for callback in callbacks.values())
    before, disk = db.snapshot(), db.path.read_bytes()
    query.data = callbacks[blocked]
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert query.answer.await_args.kwargs['show_alert'] is True
    assert query.answer.await_args.args[0] == get_translator(context,4)('resolution','effect_failure')
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert db.snapshot()['resolutions'][pending['id']]['status'] == 'pending'
    assert db.snapshot()['resolutions'][pending['id']]['responses'] == []
    query.data = callbacks[alternative]
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert db.snapshot()['resolutions'][pending['id']]['status'] == 'resolved'
    assert balance(db,'ottomans','factories') == balance(db,'ottomans','military_factories') == 0
    assert len(uses(db.snapshot(), country=COUNTRY['ottomans'])) == 1
