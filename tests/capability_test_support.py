"""Small synthetic worlds for current transactional and dispatcher workflows."""
from bot.application import DecisionWarService, MoveService, ResolutionService
from bot.config import BotConfig
from bot.database import Database


def effect(resource, value, target='acting', **flags):
    return {'type': 'add_resource', 'target': target, 'resource': resource,
            'value': value, **flags}


def make_world(path):
    config = BotConfig(bot_token='123:test', admins=[100], sysadmins=[200],
                       enable_i18n=True, registration_password='offline-secret',
                       purchase_prices={'factories': 40})
    db = Database(path=path, remote_mirror=None, enable_i18n=True)
    for name in ('Alpha', 'Beta'):
        db.create_country(name, {'flag': '🏳️', 'resources': {
            'money': 400, 'happiness': 50, 'steel': 100, 'oil': 100,
            'factories': 0, 'military_factories': 0, 'shipyards': 0,
            'divisions': 10, 'ships': 10}, 'extra_resources': {'influence': 5}})
    db.add_admin(100)
    db.commit(lambda state: state['sysadmins'].append(200))
    db.set_registration_password('offline-secret')
    return db, config


def own(db):
    for actor, country in ((11, 'Alpha'), (22, 'Beta')):
        db.register_player(actor)
        db.add_player_country(actor, country)


def advance(db, through):
    while db.snapshot()['global_variables']['move_number'] < through:
        MoveService(db).progress(caps=db.get_resource_caps(),
                                 expected_move=db.snapshot()['global_variables']['move_number'])


def reload(db):
    return Database(path=db.path, remote_mirror=None, enable_i18n=True)


def consume(db, **definition):
    decision = db.upsert_control_decision('Alpha', {
        'number': 1, 'name': 'Synthetic Decision', **definition})
    assert DecisionWarService(db).select_decision(country='Alpha', number=1).status == 'saved'
    advance(db, db.snapshot()['global_variables']['move_number'] + 1)
    pending = next((r for r in db.snapshot()['resolutions'].values()
                    if r['source']['definition'].get('id') == decision['id']), None)
    return decision, pending


def respond(db, pending, option='accept', actor=22):
    stage = pending['stages'][pending['current_stage']]
    return ResolutionService(db).respond(
        resolution_id=pending['id'], expected_revision=pending['revision'],
        stage_id=stage['id'], expected_stage_revision=pending['stage_revision'],
        option_id=option, actor_user_id=actor)


def telegram_context(db, config):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from bot.i18n import I18nManager
    from telegram_html_assertions import assert_telegram_message

    async def send(**kwargs):
        assert_telegram_message(**kwargs)

    return SimpleNamespace(
        application=SimpleNamespace(bot_data={
            'db': db, 'config': config, 'i18n': I18nManager(config), 'resource_emojis': {}}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(side_effect=send),
                                         edit_message_text=AsyncMock()))


def callback_query(actor, data='menu:my_country'):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from telegram_html_assertions import assert_telegram_message

    async def edit(text, **kwargs):
        assert_telegram_message(text, limit=3500, **kwargs)

    async def answer(text='', **kwargs):
        assert len(text) <= 200

    return SimpleNamespace(
        data=data, from_user=SimpleNamespace(id=actor), answer=AsyncMock(side_effect=answer),
        message=SimpleNamespace(chat_id=actor, message_id=1,
                                chat=SimpleNamespace(id=actor, type='private')),
        edit_message_text=AsyncMock(side_effect=edit))
