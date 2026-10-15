"""Shared real-artifact fixture for remaining country suites pending R15-B2.

Only immutable template bytes are shared; each test loads an isolated Database.
New capability tests use capability_test_support instead.
"""
import json
from pathlib import Path
import pytest
from bot.application import DecisionWarService, MoveService, ResolutionService
from bot.config import BotConfig
from bot.database import Database, initialise_from_config

ROOT = Path(__file__).resolve().parents[1]


NAMES = ('Німецька імперія', 'Австро-Угорщина', 'Російська імперія', 'Османська імперія',
         'Франція', 'Великобританія', 'США', 'Болгарія', 'Румунія', 'Сербія', 'Греція',
         'Бельгія', 'УНР', 'Угорщина', 'Польща', 'Італія', 'Португалія', 'Повстанці')


SLUGS = ('germany', 'austria-hungary', 'russia', 'ottomans', 'france', 'britain', 'usa',
         'bulgaria', 'romania', 'serbia', 'greece', 'belgium', 'unr', 'hungary', 'poland',
         'italy', 'portugal', 'insurgents')


COUNTRY = dict(zip(SLUGS, NAMES))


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


def decision(slug, number):
    return payload()['campaign_bootstrap']['control_decisions'][COUNTRY[slug]][number-1]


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
