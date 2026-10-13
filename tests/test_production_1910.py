"""Source fidelity and hermetic startup/behavior of the actual production bundle."""
from copy import deepcopy
import csv
import hashlib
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
COUNTS = (16, 11, 11, 12, 14, 12, 10, 12, 10, 10, 12, 13, 11, 10, 11, 13, 6, 8)
LOYALTIES = ('Прихильність австрійців', 'Прихильність Боснійців та Хорватів',
             'Прихильність Чехів', 'Прихильність Словаків', 'Прихильність Словенців')


def payload():
    return json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))


@pytest.fixture
def config():
    return BotConfig(bot_token='offline-test', **payload())


@pytest.fixture(scope='session')
def production_campaign_bytes(tmp_path_factory):
    # Build through the real APIs once. Share only immutable bytes; every test
    # loads its own file, Database, lock and fresh configuration.
    config = BotConfig(bot_token='offline-test', **payload())
    path = tmp_path_factory.mktemp('production-template') / 'production.json'
    database = Database(path=path, remote_mirror=None)
    assert initialise_from_config(config, database) == 'applied'
    database.add_admin(90)
    database.commit(lambda state: state['sysadmins'].append(91))
    for i, country in enumerate(NAMES, 1):
        database.register_player(i)
        database.add_player_country(i, country)
    return path.read_bytes()


@pytest.fixture
def db(tmp_path, config, production_campaign_bytes):
    path = tmp_path / 'production.json'
    path.write_bytes(production_campaign_bytes)
    return Database(path=path, remote_mirror=None)


def test_production_fixture_matches_fresh_setup_and_keeps_independent_state(
    tmp_path, config, db, production_campaign_bytes
):
    fresh = Database(path=tmp_path / 'fresh.json', remote_mirror=None)
    assert initialise_from_config(config, fresh) == 'applied'
    fresh.add_admin(90)
    fresh.commit(lambda state: state['sysadmins'].append(91))
    for actor, country in enumerate(NAMES, 1):
        fresh.register_player(actor)
        fresh.add_player_country(actor, country)
    assert db.snapshot() == fresh.snapshot()
    assert db.path.read_bytes() == fresh.path.read_bytes() == production_campaign_bytes
    db.update_global({'fixture_isolation_probe': 123})
    other_path = tmp_path / 'other.json'
    other_path.write_bytes(production_campaign_bytes)
    other = Database(path=other_path, remote_mirror=None)
    assert other.snapshot() == fresh.snapshot()
    assert other.path.read_bytes() == production_campaign_bytes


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
    source = (ROOT / 'docs/Games/Third-Svitova-Burya-1910/COUNTRIES.md').read_text(encoding='utf-8')
    parts = re.split(r'^# (.+)\n', source, flags=re.M)[3:]
    return dict(zip(parts[::2], parts[1::2]))



def source_display(text):
    text = text.split('#### Облік у боті', 1)[0]
    text = re.sub(r'^Облік у боті: .*\n?', '', text, flags=re.M)
    manual = {}
    for language, marker in (("uk", "Ручна дія (UK)"), ("en", "Manual action (EN)")):
        match = re.search(r'^\*\*' + re.escape(marker) + r':\*\* (.+)$', text, flags=re.M)
        if match:
            manual[language] = match[1]
    prose = re.sub(r'^\*\*(?:Ручна дія \(UK\)|Manual action \(EN\)):\*\* .*\n?', '', text, flags=re.M)
    return re.sub(r'\n{3,}', '\n\n', prose).strip(), manual


def assert_configured_display(kind, identity, description):
    # The full offline rules include mechanics rendered separately by the bot.
    # Preserve exact accepted UI text independently; completeness has its own
    # section-by-section provenance gate in test_1910_documentation.py.
    with (ROOT / 'tests/fixtures/1910_display_fidelity.csv').open() as stream:
        rows = {(r['kind'], r['id']): r['description_sha256'] for r in csv.DictReader(stream)}
    assert hashlib.sha256(description.encode()).hexdigest() == rows[kind, identity]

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
        for heading in ('Національна мета','Стартові ресурси'):
            intro = re.sub('## '+heading+r'\n.*?(?=\n## |\Z)','',intro,flags=re.S)
        assert_configured_display('country', name, country['description'])
        assert country['national_goal'] == body.split('## Національна мета\n', 1)[1].split('\n## ', 1)[0].strip()
        assert country['flag'] and country['cap_exempt'] == {'divisions': 0, 'ships': 0}
        assert country['can_trade'] is (slug != 'usa')
        assert country['disabled_resources'] == (['happiness'] if slug == 'austria-hungary' else [])
        headings = re.split(r'^### (\d+)\. (.+)\n', ds, flags=re.M)
        entries = bundle['control_decisions'][name]
        assert len(entries) == count
        assert len(headings[1::3]) == count
        assert [d['number'] for d in entries] == list(range(1, count + 1))
        for d, n, title, text in zip(entries, headings[1::3], headings[2::3], headings[3::3]):
            prose, manual = source_display(text)
            assert (d['number'], d['name']) == (int(n), title)
            assert_configured_display('decision', d['id'], d['description'])
            assert d.get('manual_action', {}) == manual
            expected_id = 'belgium-decision-14' if (slug, int(n)) == ('belgium', 13) else f'{slug}-decision-{int(n):02}'
            assert d['id'] == expected_id
            ids.append(d['id'])
        ss = body.split('## Національний дух\n', 1)[1].split('\n## ', 1)[0]
        headings = re.split(r'^### (.+)\n', ss, flags=re.M)
        for i, (title, text) in enumerate(zip(headings[1::2], headings[2::2]), 1):
            spirit = bundle['spirits'][f'{slug}-spirit-{i:02}']
            prose, manual = source_display(text)
            assert (spirit['country'], spirit['name']) == (name, title)
            assert_configured_display('spirit', spirit['id'], spirit['description'])
            assert spirit.get('manual_action', {}) == manual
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
    extras = {'britain': {'imperial_influence':50}, 'unr': {'political_power':0},
              'poland': {'elite_support':0}, 'italy': {'church_approval':50},
              'austria-hungary':dict(zip(LOYALTIES, (80,30,50,50,50)))}
    assert country['extra_resources'] == extras.get(slug, {})


def test_corrected_and_intentionally_manual_definitions():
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
    assert '100 фінансів І 10 імперського впливу' in decision('britain',10)['manual_action']['uk']
    assert 'кожна продана інфраструктура після шостої дає 150' in decision('romania',8)['manual_action']['uk']
    assert 'репресії' not in decision('romania',2)['description']
    assert decision('greece',5)['name'] == 'Французька військова місія'
    bundle = payload()['campaign_bootstrap']
    assert bundle['spirits']['poland-spirit-01']['name'] == 'Голос знизу'
    assert 'Технічному коменданту' in bundle['spirits']['belgium-spirit-02']['manual_action']['uk']
    assert '1:1.5' not in json.dumps(bundle, ensure_ascii=False)
    assert bundle['spirits']['russia-spirit-01']['modifiers'] == {}
    assert bundle['spirits']['serbia-spirit-01']['modifiers'] == {}
    assert bundle['spirits']['serbia-spirit-02']['modifiers'] == {}
    assert bundle['spirits']['insurgents-spirit-01']['modifiers'] == {'division_cap_multiplier': 999.0}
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
        assert d['manual_action']['uk'] and d['manual_action']['en'] and d['effects'] == []


def test_five_confirmed_corrections_preserve_numeric_and_manual_boundaries():
    waltz = decision('austria-hungary', 4)
    assert waltz['manual_action'] == {
        'uk': 'Повідомте Адміну 4 обрані європейські країни (Османів теж можна): кожна отримує +10 щастя.',
        'en': 'Tell the Admin which 4 European countries you invite (the Ottomans are allowed): each receives +10 happiness.',
    }
    assert waltz['effects'] == [add_resource('money', -150), add_resource(LOYALTIES[0], 15),
        *[add_resource(key, -10) for key in LOYALTIES[1:]],
        add_resource('happiness', 15, {'fixed': COUNTRY['hungary']})]
    belgium = decision('belgium', 10)
    assert belgium['name'] == 'Горіть у пеклі, смертливі Боші!'
    assert '200%' in belgium['description'] and '50%' in belgium['description']
    assert 'протягом трьох ходів' in belgium['description']
    for language, duration in [('uk', 'протягом трьох ходів'), ('en', 'for three moves')]:
        assert duration in belgium['manual_action'][language]
        assert '200%' in belgium['manual_action'][language] and '50%' in belgium['manual_action'][language]
    assert 'відступ на 2 провінції' in belgium['manual_action']['uk']
    assert 'burn all factories and military factories' in belgium['manual_action']['en']
    assert belgium['effects'] == [] and belgium['conditions'] == []
    bulgaria = decision('bulgaria', 9)
    assert 'Отримайте казус беллум на Сербію та Грецію' in bulgaria['description']
    assert 'казус беллум на Сербію та Грецію' in bulgaria['manual_action']['uk']
    assert 'casus belli against Serbia and Greece' in bulgaria['manual_action']['en']
    assert bulgaria['effects'] == [add_resource('happiness', 10), add_resource('money', 50),
        {'type': 'add_global', 'name': 'tension', 'value': 7}]
    bundle = payload()['campaign_bootstrap']
    for slug in ('belgium', 'bulgaria'):
        assert not any(t['source']['country'] == COUNTRY[slug]
                       for t in bundle['trigger_definitions'].values())
    ocean = bundle['spirits']['usa-spirit-02']
    assert 'ходів 1, 2 та 3' in ocean['description']
    assert 'на початку 4-го ходу' in ocean['description']
    assert 'США не можуть оголошувати війни до 7-го ходу' in ocean['description']
    assert 'opening of move 4' in ocean['manual_action']['en']
    assert 'before move 7' in ocean['manual_action']['en']
    assert ocean['active'] is True and ocean['modifiers'] == {}
    assert bundle['trigger_definitions']['usa-trade-unlock']['action'] == {
        'kind': 'effects', 'effects': [{'type': 'set_country_flag', 'target': 'acting',
                                      'flag': 'can_trade', 'value': True}]}


@pytest.mark.parametrize('slug,number,expected', [
    ('austria-hungary', 4, {'money': -150, **dict(zip(LOYALTIES, (15, -10, -10, -10, -10)))}),
    ('bulgaria', 9, {'happiness': 10, 'money': 50}),
    ('belgium', 10, {}),
])
def test_confirmed_manual_corrections_do_not_automate_outcomes(db, slug, number, expected):
    funded(db)
    before = db.snapshot()
    use(db, slug, number)
    state = db.snapshot()
    facts = [f for f in state['event_facts'].values()
             if f['source']['kind'] == 'decision_used' and f['country'] == COUNTRY[slug]]
    assert {f['payload']['resource']: f['payload']['requested_delta'] for f in facts} == expected
    if slug == 'austria-hungary':
        foreign = [f for f in state['event_facts'].values()
                   if f['source']['kind'] == 'decision_used' and f['country'] != COUNTRY[slug]]
        assert [(f['country'], f['payload']['resource'], f['payload']['requested_delta'])
                for f in foreign] == [(COUNTRY['hungary'], 'happiness', 15)]
    assert state['global_variables']['tension'] == (7 if slug == 'bulgaria' else 0)
    for key in ('wars', 'scheduled_campaign_effects', 'campaign_modifiers', 'trigger_definitions'):
        assert state[key] == before[key]
    history = uses(state, country=COUNTRY[slug])
    assert len(history) == 1 and history[0]['definition_id'] == decision(slug, number)['id']
    assert reload(db).snapshot() == state


def test_corrected_british_starting_balances_and_first_move_production(db):
    assert balance(db, 'britain', 'money') == 150
    assert balance(db, 'britain', 'factories') == 2
    advance(db, 2)
    assert balance(db, 'britain', 'money') == 250
    assert balance(db, 'britain', 'factories') == 2
    assert balance(db, 'britain', 'ships') == 60
    assert balance(db, 'britain', 'imperial_influence') == 50
    assert reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('edit_move', [3, 4, 5])
def test_existing_trade_trigger_timing_edit_is_prospective_and_preserves_history(db, edit_move):
    # Isolated old campaign: configuration is not a migration path.
    db.commit(lambda state: state['trigger_definitions']['usa-trade-unlock']['source'].update(move=5))
    advance(db, edit_move)
    old_occurrences = deepcopy(db.snapshot()['trigger_occurrences'])
    candidate = deepcopy(db.snapshot()['trigger_definitions']['usa-trade-unlock'])
    candidate['source']['move'] = 4
    result = TriggerService(db).save(actor_user_id=90, candidate=candidate, expected_revision=1)
    assert result.status == 'updated' and result.definition['revision'] == 2
    assert db.snapshot()['trigger_occurrences'] == old_occurrences
    assert db.snapshot()['countries'][COUNTRY['usa']]['can_trade'] is (edit_move == 5)
    state = db.snapshot()
    assert reload(db).snapshot() == state
    assert TriggerService(db).save(actor_user_id=90, candidate=candidate,
                                   expected_revision=1).status == 'stale_revision'
    assert db.snapshot() == state
    advance(db, edit_move + 1)
    assert db.snapshot()['countries'][COUNTRY['usa']]['can_trade'] is (edit_move != 4)
    usa = [o for o in db.snapshot()['trigger_occurrences'].values()
           if o['trigger']['id'] == 'usa-trade-unlock']
    assert len(usa) == (0 if edit_move == 4 else 1)
    if usa:
        assert usa[0]['source']['move'] == (4 if edit_move == 3 else 5)
        assert usa[0]['trigger']['revision'] == (2 if edit_move == 3 else 1)
    for key, value in old_occurrences.items():
        assert db.snapshot()['trigger_occurrences'][key] == value


def test_confirmed_bootstrap_corrections_do_not_migrate_installed_campaign(tmp_path, config):
    old_payload = payload()
    bundle = old_payload['campaign_bootstrap']
    bundle['countries'][5]['resources'].update(money=125, factories=1)
    bundle['trigger_definitions']['usa-trade-unlock']['source']['move'] = 5
    old = BotConfig(bot_token='offline-test', **old_payload)
    database = Database(path=tmp_path / 'old-campaign.json', remote_mirror=None)
    assert initialise_from_config(old, database) == 'applied'
    before, disk = database.snapshot(), database.path.read_bytes()
    assert initialise_from_config(config, reload(database)) == 'already_applied'
    assert reload(database).snapshot() == before and database.path.read_bytes() == disk
    advance(database, 3)
    database.set_country_description(COUNTRY['usa'], 'Operator narrative')
    database.commit(lambda state: state['countries'][COUNTRY['britain']]['resources'].update(money=987))
    before, disk = database.snapshot(), database.path.read_bytes()
    assert initialise_from_config(config, reload(database)) == 'already_applied'
    assert reload(database).snapshot() == before and database.path.read_bytes() == disk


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
    for move in (1, 2, 3):
        advance(db, move)
        assert db.snapshot()['countries'][COUNTRY['usa']]['can_trade'] is False
        assert TradeService(db,clock=lambda:12.5).execute(trade,caps={}).status == 'trade_blocked'
        assert not any(o['trigger']['id'] == 'usa-trade-unlock'
                       for o in db.snapshot()['trigger_occurrences'].values())
        before = db.snapshot()
        db = reload(db)
        assert db.snapshot() == before
    advance(db,4)
    db = reload(db)
    assert db.snapshot()['countries'][COUNTRY['usa']]['can_trade'] is True
    assert TradeService(db,clock=lambda:12.5).execute(trade,caps={}).status == 'success'
    accepted = deepcopy([o for o in db.snapshot()['trigger_occurrences'].values()
                         if o['trigger']['id'] == 'usa-trade-unlock'])
    assert len(accepted) == 1
    assert accepted[0]['source']['move'] == accepted[0]['due_move'] == 4
    assert accepted[0]['status'] == 'applied'
    # A later deliberate override must not be undone by the old move-5 timing.
    db.commit(lambda state: state['countries'][COUNTRY['usa']].update(can_trade=False))
    advance(db,5)
    db = reload(db)
    assert db.snapshot()['countries'][COUNTRY['usa']]['can_trade'] is False
    assert [o for o in db.snapshot()['trigger_occurrences'].values()
            if o['trigger']['id'] == 'usa-trade-unlock'] == accepted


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
        ('britain',2),('britain',3),('britain',9),('belgium',7))}
    actual = {(s,d['number']):len(d['player_branch']['options']) for s in SLUGS
              for d in bundle['control_decisions'][COUNTRY[s]] if d.get('player_branch')}
    assert actual == branches
    assert set(branches.values()) == {2,3}
    country_approvals = {('austria-hungary',10):'germany',('ottomans',8):'germany',
        ('france',6):'russia',('france',7):'usa',('britain',4):'italy',('britain',8):'france',
        ('bulgaria',11):'serbia',('romania',5):'russia',('serbia',5):'france',
        ('serbia',6):'russia',('greece',5):'france',('unr',5):'austria-hungary',
        ('poland',4):'austria-hungary',('poland',8):'austria-hungary',('poland',9):'unr',
        ('insurgents',2):'unr', ('greece',12):'britain'}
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
        ('britain',10):0,('usa',1):2,('romania',1):2,('belgium',4):2,('belgium',13):0,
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
        'ottomans-shackles-terminal','ottomans-shackles-removal','italy-industrialization',
        'italy-futurism-deadline'}
    assert triggers['russia-patriotism-expiry']['delay_moves']==3
    assert triggers['usa-trade-unlock']['source']=={'kind':'opening_move','country':'США','move':4}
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
    assert balance(db,'britain','money')==opening_money+150  # 2 factories + 50 Spirit income
    db = reload(db)
    AdminResourceService(db).adjust_single(country=COUNTRY['britain'],resource='imperial_influence',delta=-61)
    advance(db,3)
    assert balance(db,'britain','money')==opening_money+175  # another 100 production −75 crisis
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
    assert len(found) == 23
    strict = {path for path, effect in found if effect.get('clamp_at_zero') is False}
    assert strict == {
        ('control_decisions', COUNTRY['bulgaria'], 7, 'effects', 0),
        ('control_decisions', COUNTRY['insurgents'], 7, 'effects', 0),
        ('control_decisions', COUNTRY['ottomans'], 0, 'player_branch', 'options', 0, 'effects', 0),
        ('control_decisions', COUNTRY['ottomans'], 0, 'player_branch', 'options', 1, 'effects', 0),
    }
    for path, effect in found:
        if path[0] == 'control_decisions':
            acting = path[1]
        elif path[0] == 'trigger_definitions':
            acting = state[path[0]][path[1]]['source']['country']
        else:
            acting = state[path[0]][path[1]]['country']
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


def add_resource(resource, value, target='acting'):
    return {'type': 'add_resource', 'target': target, 'resource': resource, 'value': value}


def test_goal_b_exact_source_and_manual_boundaries():
    bundle = payload()['campaign_bootstrap']
    greece = decision('greece', 8)
    assert greece['name'] == 'Сила з небес'
    assert greece['conditions'] == [{'compare': {'left': {'global': 'tension'}, 'op': '>', 'right': {'number': 50}}}]
    assert greece['effects'] == [add_resource('happiness', -10)]
    assert 'інфраструктура працює на 50%' in greece['manual_action']['uk']
    assert 'Греція є винятком за умовою, що не у війні' in greece['manual_action']['uk']
    zorbas = decision('greece', 12)
    assert zorbas['name'] == 'Кумедні й лихі пригоди Алексіса Зорбаса'
    assert zorbas['effects'] == []
    assert zorbas['conditions'] == [{'compare': {
        'left': {'resource': {'country': {'fixed': COUNTRY['britain']}, 'name': 'money'}},
        'op': '>=', 'right': {'number': 150}}}]
    assert zorbas['approval_stages'] == [{'id': 'approve', 'kind': 'country_approval',
        'country': COUNTRY['britain'], 'accept_effects': [
            add_resource('money', -150, {'fixed': COUNTRY['britain']}),
            add_resource('steel', 15, {'fixed': COUNTRY['britain']}), add_resource('steel', 25)],
        'decline_effects': []}]
    romania = decision('romania', 10)
    assert (romania['name'], romania['id']) == ('Чорноморський рейд', 'romania-decision-10')
    assert romania['effects'] == [add_resource('money', -50)]
    assert romania['resolution_effects'] == [add_resource('ships', -25, {'binding': 'target'})]
    spirit = bundle['spirits']['romania-spirit-01']
    for text in ('не у війні', 'політичний договір', 'ОДНУ', '+50 фінансів', '+5 щастя', '+10 солдатів', '2 рази за хід'):
        assert text in spirit['manual_action']['uk']
    assert spirit['modifiers'] == {}
    phoenix = bundle['spirits']['bulgaria-spirit-01']
    assert '+1 військовий завод' in phoenix['manual_action']['uk'] and 'кожну нову отриману територію' in phoenix['manual_action']['uk']
    assert phoenix['modifiers'] == {}
    assert not any(t['source'].get('country') in (COUNTRY['romania'], COUNTRY['bulgaria'])
                   for t in bundle['trigger_definitions'].values())
    poland = decision('poland', 7)
    assert poland['conditions'] == [{'compare': {'left': {'resource': {'country': 'acting', 'name': 'elite_support'}},
                                                 'op': '>', 'right': {'number': 10}}}]
    assert poland['effects'] == [add_resource('elite_support', -8), add_resource('happiness', 30),
        add_resource('factories', 1), add_resource('military_factories', 1),
        {'type': 'deactivate_spirit', 'spirit_id': 'poland-spirit-01'}]
    britain = bundle['countries'][5]
    assert britain['resources'] == dict(money=150, happiness=70, factories=2, military_factories=1,
        shipyards=1, divisions=30, ships=40, steel=100, oil=160)
    assert britain['extra_resources'] == {'imperial_influence': 50}
    assert '60/100' not in json.dumps(bundle, ensure_ascii=False)
    for band in ('0-39', '40-89', '90-100'):
        assert band in britain['description']
    assert bundle['spirits']['italy-spirit-01']['name'] == 'Італійська індустріалізація'
    assert 'Тримати ногу у двох черевиках' not in json.dumps(bundle, ensure_ascii=False)
    trigger = bundle['trigger_definitions']['italy-industrialization']
    assert trigger['source'] == {'kind': 'construction_count', 'country': COUNTRY['italy'],
                                'types': ['factories'], 'threshold': 2, 'repeat': 'each_threshold'}
    assert trigger['conditions'] == [{'spirit': {'id': 'italy-spirit-01', 'state': 'active'}}]
    assert trigger['action'] == {'kind': 'effects', 'effects': [add_resource('money', 50)]}
    belgium = bundle['control_decisions'][COUNTRY['belgium']]
    assert [(d['number'], d['name']) for d in belgium[-2:]] == [
        (12, 'Всесвітня виставка в Брюсселі'), (13, '«Сила слова»')]
    assert [d['number'] for d in belgium] == list(range(1, 14))
    assert not any(d['id'] == 'belgium-decision-13' for d in belgium)
    assert belgium[-1]['id'] == 'belgium-decision-14'
    assert belgium[-2]['effects'] == [add_resource('money', -100), {'type': 'add_global', 'name': 'tension', 'value': -5}]
    assert 'кожна країна-учасниця' in belgium[-2]['manual_action']['uk'] and '+5 щастя' in belgium[-2]['manual_action']['uk']
    assert not belgium[-2].get('target_slots') and not belgium[-2].get('approval_stages')
    assert belgium[-1]['effects'] == [add_resource('money', -75), add_resource('happiness', -5),
                                    {'type': 'add_global', 'name': 'tension', 'value': -5}]
    assert belgium[-1]['max_uses'] == 0
    manual = (ROOT / 'docs/Games/Third-Svitova-Burya-1910/MANUAL.md').read_text()
    for text in ('winner 20%, loser 40%', 'at most twice per move', '+1 military factory',
                 'participants (no limit)', 'description-only', 'political independence'):
        assert text in manual
    questions = (ROOT / 'docs/Games/Third-Svitova-Burya-1910/OPEN_QUESTIONS.md').read_text()
    for text in ('percentage-point versus multiplicative', 'Greece-at-war'):
        assert text in questions


@pytest.mark.parametrize('slug,concepts', [
    ('italy', ('оборонну угоду', 'Австро-Угорщиною', 'Німеччиною', 'Троїстий союз', 'не зобов’язує', 'наступальну війну')),
    ('belgium', ('Великобританія', 'гарантує незалежність', 'нейтральний статус')),
    ('germany', ('очолює Троїстий союз', 'особливо тісні', 'взаємно гарантують', 'переміщувати війська', 'територію Австро-Угорщини')),
    ('austria-hungary', ('членом Троїстого союзу', 'особливо тісні', 'взаємно гарантують', 'переміщувати війська', 'територію Німеччини')),
    ('russia', ('угоду з Францією', 'вимагає вступу у війну', 'одна з цих двох держав')),
    ('france', ('угоду з Росією', 'вимагає вступу у війну', 'одна з цих двох держав')),
])
def test_goal_b_diplomacy_description_only(slug, concepts):
    country = next(c for c in payload()['campaign_bootstrap']['countries'] if c['name'] == COUNTRY[slug])
    text = country['description'].split('## Дипломатичні домовленості\n', 1)[1].split('\n## ', 1)[0]
    assert all(concept in text for concept in concepts)
    assert set(country) == {'name', 'flag', 'national_goal', 'description', 'resources', 'extra_resources',
        'resource_caps', 'disabled_resources', 'cap_exempt', 'can_trade', 'deals'} | (
            {'modifiers'} if slug == 'france' else set())


def test_goal_b_base_casualties_in_both_rulebooks():
    uk = (ROOT / 'docs/Games/Third-Svitova-Burya-1910/RULES_UK.md').read_text()
    en = (ROOT / 'docs/Games/Third-Svitova-Burya-1910/RULES_EN.md').read_text()
    assert 'переможець втрачає **20%** своєї сили' in uk
    assert 'переможений втрачає **40%** своєї сили' in uk
    assert 'winner loses **20%** of its force' in en
    assert 'loser loses **40%** of its force' in en


@pytest.mark.parametrize('accept', [True, False])
def test_production_zorbas_approval_atomic_effects_and_pending_reload(db, accept):
    before = db.snapshot()['countries']
    use(db, 'greece', 12)
    # Normal move production has happened, but the approval has no effects yet.
    assert balance(db, 'britain', 'steel') == before[COUNTRY['britain']]['resources']['steel']
    assert balance(db, 'greece', 'steel') == before[COUNTRY['greece']]['resources']['steel']
    pending = request(db, 'greece', 12)
    assert len(uses(db.snapshot(), country=COUNTRY['greece'])) == 1
    db = reload(db)
    assert db.snapshot()['resolutions'][pending['id']] == pending
    before = db.snapshot()['countries']
    assert respond(db, pending, 'accept' if accept else 'decline', 6).status == 'resolved'
    expected = deepcopy(before)
    if accept:
        expected[COUNTRY['britain']]['resources']['money'] -= 150
        expected[COUNTRY['britain']]['resources']['steel'] += 15
        expected[COUNTRY['greece']]['resources']['steel'] += 25
    assert db.snapshot()['countries'] == expected
    assert respond(db, pending, 'accept', 6).status == 'already_resolved'
    assert reload(db).snapshot() == db.snapshot()


def test_production_zorbas_insufficient_money_rolls_back_and_can_retry(db):
    use(db, 'greece', 12)
    pending = request(db, 'greece', 12)
    db.commit(lambda state: state['countries'][COUNTRY['britain']]['resources'].update(money=149))
    before, disk = db.snapshot(), db.path.read_bytes()
    assert respond(db, pending, 'accept', 6).status == 'prerequisites_unavailable'
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db = reload(db)
    AdminResourceService(db).adjust_single(country=COUNTRY['britain'], resource='money', delta=1)
    assert respond(db, pending, 'accept', 6).status == 'resolved'
    assert balance(db, 'britain', 'money') == 0


def test_production_zorbas_approval_uses_live_controllers(db):
    use(db, 'greece', 12)
    pending = request(db, 'greece', 12)
    db.remove_player_country(6, COUNTRY['britain'])
    db.register_player(99)
    db.add_player_country(99, COUNTRY['britain'])
    db.add_player_country(7, COUNTRY['britain'])
    db = reload(db)
    before = db.snapshot()
    for actor in (6, 11, 91):
        assert respond(db, pending, 'accept', actor).status == 'unauthorized'
        assert db.snapshot() == before
    assert respond(db, pending, 'accept', 99).status == 'resolved'
    assert respond(db, pending, 'decline', 7).status == 'already_resolved'


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_production_zorbas_approval_rendering_and_response(db, config, language):
    from bot.i18n import I18nManager
    main = importlib.import_module('bot.main')
    use(db, 'greece', 12)
    pending = request(db, 'greece', 12)
    db = reload(db)
    db.set_player_language(6, language)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={'db': db, 'config': config, 'i18n': I18nManager(config)}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))
    query = SimpleNamespace(data='r:v:' + pending['id'], from_user=SimpleNamespace(id=6),
        message=SimpleNamespace(chat_id=6, message_id=1), answer=AsyncMock(), edit_message_text=AsyncMock())
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    text = query.edit_message_text.await_args.args[0]
    assert len(text) <= 4096 and ('Great Britain' if language == 'en' else COUNTRY['britain']) in text
    assert 'Кумедні й лихі пригоди Алексіса Зорбаса' in text
    buttons = [button for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard for button in row]
    assert ('Accept' if language == 'en' else 'Прийняти') in [button.text for button in buttons]
    assert ('Decline' if language == 'en' else 'Відхилити') in [button.text for button in buttons]
    query.data = next(button.callback_data for button in buttons if ':accept:' in button.callback_data)
    assert len(query.data.encode()) <= 64
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert db.snapshot()['resolutions'][pending['id']]['status'] == 'resolved'


@pytest.mark.parametrize('support', [10, 11])
def test_production_poland_seven_strict_threshold_and_effects(db, support):
    db.commit(lambda state: state['countries'][COUNTRY['poland']]['extra_resources'].update(elite_support=support))
    before = db.snapshot()
    result = DecisionWarService(db).select_decision(country=COUNTRY['poland'], number=7)
    if support == 10:
        assert result.status == 'conditions_not_met' and db.snapshot() == before
        return
    assert result.status == 'saved'
    advance(db, 2)
    facts = [f['payload'] for f in db.snapshot()['event_facts'].values()
             if f['source']['kind'] == 'decision_used' and f['kind'] == 'resource_changed'
             and f['country'] == COUNTRY['poland']]
    assert {f['resource']: f['requested_delta'] for f in facts} == {
        'elite_support': -8, 'happiness': 30, 'factories': 1, 'military_factories': 1}
    assert not db.snapshot()['spirits']['poland-spirit-01']['active']
    assert db.snapshot()['trigger_counter_progress']['poland-construction-support']['total'] == 0
    assert reload(db).snapshot() == db.snapshot()


def factory_purchase(db, quantity=1, resource='factories'):
    result = CountryService(db).purchase_building(country=COUNTRY['italy'], resource=resource,
        quantity=quantity, base_prices={resource: 200}, global_modifiers={}, modifier_key=None)
    assert result.status == 'success'
    return result


def italy_progress(db):
    progress = db.snapshot()['trigger_counter_progress']['italy-industrialization']
    return progress['remainder'], progress['total']


def test_production_italy_pairs_across_moves_and_reload(db):
    funded(db)
    assert balance(db, 'italy', 'factories') == 1 and italy_progress(db) == (0, 0)
    for number in range(1, 5):
        before = balance(db, 'italy', 'money')
        purchase = factory_purchase(db)
        assert balance(db, 'italy', 'money') == before - purchase.cost + (50 if number % 2 == 0 else 0)
        assert italy_progress(db) == (number % 2, number // 2)
        if number == 1:
            db = reload(db)
            advance(db, 2)
            assert italy_progress(db) == (1, 0)
    occurrences = [o for o in db.snapshot()['trigger_occurrences'].values() if o['trigger']['id'] == 'italy-industrialization']
    assert len(occurrences) == 2 and all(o['status'] == 'applied' for o in occurrences)
    assert reload(db).snapshot() == db.snapshot()


def test_production_italy_batch_and_nonpurchase_grants(db):
    funded(db)
    assert italy_progress(db) == (0, 0)
    # The current Italy dossier has no factory-grant Decision; author one in this isolated campaign.
    db.upsert_control_decision(COUNTRY['italy'], {'number': 14, 'name': 'Factory grant',
        'description': '', 'effects': [add_resource('factories', 1)], 'conditions': []})
    use(db, 'italy', 14)
    assert balance(db, 'italy', 'factories') == 2 and italy_progress(db) == (0, 0)
    AdminResourceService(db).adjust_single(country=COUNTRY['italy'], resource='factories', delta=3)
    assert italy_progress(db) == (0, 0)
    for source, kind, value in [('trigger_occurrence', 'add_resource', 1), ('admin', 'set_resource', 10)]:
        db.commit(lambda state: apply_effects(state, {'effects': [
            {'type': kind, 'target': 'acting', 'resource': 'factories', 'value': value}]},
            EvaluationContext(COUNTRY['italy'], 2), source_kind=source, source_id='grant-'+source, cause_id='grant-'+source))
        assert italy_progress(db) == (0, 0)
    factory_purchase(db, resource='military_factories')
    factory_purchase(db, resource='shipyards')
    assert italy_progress(db) == (0, 0)
    before = balance(db, 'italy', 'money')
    purchase = factory_purchase(db, quantity=5)
    assert balance(db, 'italy', 'money') == before - purchase.cost + 100
    assert italy_progress(db) == (1, 2)
    db = reload(db)
    before = balance(db, 'italy', 'money')
    purchase = factory_purchase(db)
    assert balance(db, 'italy', 'money') == before - purchase.cost + 50
    assert italy_progress(db) == (0, 3)


@pytest.mark.parametrize('number,cost,happiness', [(12, 100, 0), (13, 75, -5)])
def test_production_belgium_final_decisions(db, number, cost, happiness):
    funded(db)
    db.commit(lambda state: state['global_variables'].update(tension=20))
    use(db, 'belgium', number)
    facts = [f for f in db.snapshot()['event_facts'].values() if f['source']['kind'] == 'decision_used']
    assert {f['country'] for f in facts} == {COUNTRY['belgium']}
    assert {f['payload']['resource']: f['payload']['requested_delta'] for f in facts} == {
        'money': -cost, **({'happiness': happiness} if happiness else {})}
    assert db.snapshot()['global_variables']['tension'] == 15
    assert uses(db.snapshot(), country=COUNTRY['belgium'])[0]['definition_id'] == decision('belgium', number)['id']
    assert reload(db).snapshot() == db.snapshot()


@pytest.mark.parametrize('tension', [50, 51])
def test_production_greece_eight_strict_tension_and_local_effect_only(db, tension):
    funded(db)
    db.commit(lambda state: state["global_variables"].update(tension=tension))
    before = db.snapshot()
    result = DecisionWarService(db).select_decision(country=COUNTRY['greece'], number=8)
    if tension == 50:
        assert result.status == 'conditions_not_met' and db.snapshot() == before
    else:
        assert result.status == 'saved'
        advance(db, 2)
        facts = [f for f in db.snapshot()['event_facts'].values() if f['source']['kind'] == 'decision_used']
        assert [(f['country'], f['payload']['resource'], f['payload']['requested_delta']) for f in facts] == [
            (COUNTRY['greece'], 'happiness', -10)]
        assert db.snapshot()['campaign_modifiers'] == before['campaign_modifiers']
        assert db.snapshot()['scheduled_campaign_effects'] == before['scheduled_campaign_effects']


def test_production_italy_unaffordable_purchase_does_not_count_or_reward(db):
    funded(db)
    factory_purchase(db)
    db.commit(lambda state: state['countries'][COUNTRY['italy']]['resources'].update(money=199))
    before = db.snapshot()
    result = CountryService(db).purchase_building(country=COUNTRY['italy'], resource='factories', quantity=1,
        base_prices={'factories': 200}, global_modifiers={}, modifier_key=None)
    assert result.status == 'insufficient'
    assert db.snapshot()['countries'] == before['countries']
    assert db.snapshot()['trigger_counter_progress'] == before['trigger_counter_progress']
    assert db.snapshot()['event_facts'] == before['event_facts']
    assert db.snapshot()['trigger_occurrences'] == before['trigger_occurrences']


def test_goal_b_bootstrap_never_rewrites_an_already_installed_pre_sync_campaign(tmp_path, config):
    old_payload = payload()
    bundle = old_payload['campaign_bootstrap']
    # Representative accepted pre-sync data with the same one-time dataset receipt.
    bundle['countries'][5]['resources'].update(money=150, factories=2)
    bundle['countries'][5]['extra_resources']['imperial_influence'] = 60
    bundle['control_decisions'][COUNTRY['greece']].pop()
    bundle['trigger_definitions'].pop('italy-industrialization')
    bundle['spirits']['italy-spirit-01'].update(name='Тримати ногу у двох черевиках')
    old = BotConfig(bot_token='offline-test', **old_payload)
    database = Database(path=tmp_path / 'installed.json', remote_mirror=None)
    assert initialise_from_config(old, database) == 'applied'
    before, disk = database.snapshot(), database.path.read_bytes()
    assert initialise_from_config(config, reload(database)) == 'already_applied'
    assert reload(database).snapshot() == before and database.path.read_bytes() == disk


def test_insurgents_first_move_preserves_starting_regular_army(db, config):
    from bot.config import resource_caps_to_dict
    from bot.domain.campaign_modifiers import resolve_effective_modifiers
    before = db.snapshot()['countries'][COUNTRY['insurgents']]
    assert (before['resources']['divisions'], before['resources']['steel']) == (60, 30)
    assert before['cap_exempt'] == {'divisions': 0, 'ships': 0}
    assert resolve_effective_modifiers(db.snapshot(), COUNTRY['insurgents'])['division_cap_multiplier'] == 999.0
    MoveService(db).progress(caps=resource_caps_to_dict(config.resource_caps), expected_move=1)
    after = reload(db).snapshot()['countries'][COUNTRY['insurgents']]
    assert (after['resources']['divisions'], after['resources']['steel']) == (60, 30)
    assert after['cap_exempt'] == before['cap_exempt']


@pytest.mark.parametrize('steel,soldiers,expected', [(1, 999, 999), (1, 1000, 999),
                                                    (0, 60, 0), (30, 30000, 29970)])
def test_insurgents_next_move_enforces_approved_cap_without_changing_exempt_pool(db, steel, soldiers, expected):
    db.commit(lambda state: state['countries'][COUNTRY['insurgents']].update(
        resources={**state['countries'][COUNTRY['insurgents']]['resources'],
                   'steel': steel, 'divisions': soldiers},
        cap_exempt={'divisions': 7, 'ships': 3}))
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
    country = reload(db).snapshot()['countries'][COUNTRY['insurgents']]
    assert country['resources']['divisions'] == expected
    assert country['cap_exempt'] == {'divisions': 7, 'ships': 3}


def test_insurgents_decision_and_gameplay_gains_remain_regular(db):
    from bot.application.trades import TradeService
    from bot.models import Trade
    from bot.utils import trade_to_record
    # Decision 8 exchanges the original two factories for 40 ordinary soldiers.
    use(db, 'insurgents', 8)
    assert balance(db, 'insurgents', 'divisions') == 100
    AdminResourceService(db).adjust_single(country=COUNTRY['insurgents'], resource='divisions',
                                          delta=15, actor_id=90, caps=db.get_resource_caps())
    assert balance(db, 'insurgents', 'divisions') == 115
    country = db.snapshot()['countries'][COUNTRY['insurgents']]
    assert country['cap_exempt'] == {'divisions': 0, 'ships': 0}
    target_before = balance(db, 'germany', 'divisions')
    trade = Trade('insurgent-volunteers', COUNTRY['insurgents'], COUNTRY['germany'],
                  {'divisions': 10, 'steel': 29}, {},
                  {COUNTRY['insurgents']: {18: True}, COUNTRY['germany']: {1: True}},
                  1.0, 100.0, trade_type='silent')
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    assert TradeService(db, clock=lambda: 12.5).execute(trade, caps=db.get_resource_caps()).status == 'success'
    assert balance(db, 'insurgents', 'divisions') == 105
    assert balance(db, 'insurgents', 'steel') == 1
    assert balance(db, 'germany', 'divisions') == target_before + 10
    # Steel loss affects the next ordinary cap pass, without creating an exemption.
    AdminResourceService(db).adjust_single(country=COUNTRY['insurgents'], resource='divisions', delta=1000,
                                          actor_id=90, caps=db.get_resource_caps())
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=2)
    assert balance(db, 'insurgents', 'divisions') == 999
    AdminResourceService(db).adjust_single(country=COUNTRY['insurgents'], resource='steel', delta=-1,
                                          actor_id=90, caps=db.get_resource_caps())
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=3)
    assert balance(db, 'insurgents', 'divisions') == 0
    assert reload(db).snapshot()['countries'][COUNTRY['insurgents']]['cap_exempt'] == country['cap_exempt']


def test_insurgents_spirit_deactivation_restores_normal_cap_and_other_countries_are_unchanged(db):
    from bot.application.spirits import SpiritService
    from bot.domain.campaign_modifiers import resolve_effective_modifiers
    def prepare(state):
        for country in state['countries'].values():
            country['resources'].update(steel=10, divisions=2000)
    db.commit(prepare)
    for slug in SLUGS:
        expected = 999.0 if slug == 'insurgents' else .5 if slug == 'austria-hungary' else 1.0
        assert resolve_effective_modifiers(db.snapshot(), COUNTRY[slug])['division_cap_multiplier'] == expected
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
    for slug in SLUGS:
        expected = 2000 if slug == 'insurgents' else 5 if slug == 'austria-hungary' else 10
        assert balance(db, slug, 'divisions') == expected
    spirit = db.snapshot()['spirits']['insurgents-spirit-01']
    assert SpiritService(db).set_active(actor_user_id=90, spirit_id=spirit['id'], active=False,
                                       expected_revision=spirit['revision']).status == 'updated'
    db = reload(db)
    assert resolve_effective_modifiers(db.snapshot(), COUNTRY['insurgents'])['division_cap_multiplier'] == 1.0
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=2)
    for slug in SLUGS:
        assert balance(db, slug, 'divisions') == (5 if slug == 'austria-hungary' else 10)
        assert db.snapshot()['countries'][COUNTRY[slug]]['cap_exempt'] == {'divisions': 0, 'ships': 0}


def test_updated_insurgent_bootstrap_does_not_migrate_existing_campaign(db, config):
    # Model an initialized campaign retaining the old definition and instruction.
    old = payload()['campaign_bootstrap']['spirits']['insurgents-spirit-01']
    old['modifiers'] = {}
    old['manual_action'] = {'uk': 'Попередня ручна інструкція', 'en': 'Previous manual instruction'}
    db.commit(lambda state: state['spirits'].update({old['id']: old}))
    db = reload(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert initialise_from_config(config, db) == 'already_applied'
    assert db.snapshot() == before and db.path.read_bytes() == disk


def test_romania_raid_destroys_target_ships_without_romanian_gain(db):
    def prepare(state):
        state['countries'][COUNTRY['romania']]['resources'].update(
            money=100, ships=20, shipyards=0, factories=0)
        state['countries'][COUNTRY['germany']]['resources'].update(ships=100, shipyards=0, oil=500)
    db.commit(prepare)
    assert DecisionWarService(db).select_decision(country=COUNTRY['romania'], number=10).status == 'saved'
    assert balance(db, 'romania', 'money') == 100
    assert balance(db, 'germany', 'ships') == 100
    advance(db, 2)
    assert balance(db, 'romania', 'money') == 50
    assert balance(db, 'romania', 'ships') == 20
    assert balance(db, 'germany', 'ships') == 100  # Deferred until target confirmation.
    db = reload(db)
    pending = request(db, 'romania', 10)
    binding = ResolutionService(db).edit_proposal(resolution_id=pending['id'],
        expected_revision=pending['revision'], actor_user_id=9,
        slot_binding='target', target_country=COUNTRY['germany'])
    assert binding.status == 'updated'
    assert balance(db, 'germany', 'ships') == 100
    assert respond(db, binding.resolution, 'confirm', 9).status == 'resolved'
    assert balance(db, 'germany', 'ships') == 75
    assert balance(db, 'romania', 'ships') == 20
    assert balance(db, 'romania', 'money') == 50
    assert len(uses(db.snapshot(), country=COUNTRY['romania'])) == 1
    after = db.snapshot()
    assert reload(db).snapshot() == after
    assert respond(db, binding.resolution, 'confirm', 9).status == 'already_resolved'
    assert db.snapshot() == after
