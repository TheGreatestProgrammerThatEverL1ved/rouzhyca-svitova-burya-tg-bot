"""Complete campaign prose and read-only discovery of active/inactive Spirits."""
from copy import deepcopy
from html import unescape
import re
import xml.etree.ElementTree as ET

import pytest

from bot.application import CountryService, DecisionWarService, MoveService, TradeService
from bot.application.moves import StaleMoveError
from bot.application.spirits import SpiritService
from bot.database import Database, initialise_from_config
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.presentation import render_markdown_html
from bot.telegram import country
from test_alpha_campaign_display import context, query
from test_player_country_flows import _callbacks, _press
from campaign_fixture import production_campaign_bytes, config, db, COUNTRY


# Reviewed clauses from the accepted dossiers, keyed by stable definition ID.
# Include conditions, choices and exceptions, rather than checking nonempty text.
RULE_CLAUSES = {
    'germany-spirit-01': ['+50%', 'Через 3 ходи', 'на 10% кожен', '75%', 'швидкість військ на мапі=2', 'комендант'],
    'germany-spirit-02': ['фабрики в заводи і навпаки', 'не більше двох за хід', 'вручну'],
    'austria-hungary-spirit-01': ['≈ 40%', 'половину від всього заліза'],
    'austria-hungary-spirit-02': ['пліч-о-пліч з Німеччиною', '50 фінансів і 10%', 'на ваш розсуд', '150 фінансів за кожні 3 політичні і 5 торговельних', 'Німеччина отримає 10%', 'ручного'],
    'russia-spirit-01': ['більше двох будь-яких об’єктів', '1 фабрику і 1 верф', 'не перевіряє', 'не інших обмінів'],
    'russia-spirit-02': ['- 15 солдат', '50%', 'перші три ходи ви не можете атакувати', 'з п’ятого активного ходу війни', 'вручну', 'на нулі'],
    'russia-spirit-03': ['мирну угоду на вигідних', 'частини бажаних територій', '+ 20% щастя', '+1 військовий завод і +1 фабрику', 'вручну'],
    'ottomans-spirit-01': ['На 4 хід', '- 10 солдатів', '-50 фінансів або - 5%', 'На 8 хід включно', '- 2 фабрики і -2 військові заводи', 'Рішення 1 саме по собі не знімає', 'вже отримані запити', 'спочатку Франції, потім Британії', 'по 200 фінансів', 'Відмова не знімає', 'перед остаточним виконанням', 'не скасовує наслідок'],
    'ottomans-spirit-02': ['втрати солдат в бою сягають лише 50%', 'кожний виконаний фрагмент', '20% щастя', 'Захист Стамбулу і проток не враховується', 'відкритим питанням', 'вручну'],
    'france-spirit-01': ['з 3-го ходу включно', 'На початку кожного ходу', '+50 фінансів', 'не втратила жодної', '50% і більше', 'мінімум 5 провінцій', '+ 1 фабрику та 10%', 'Ельзас з Лотарингією', '+ 25%', 'відкритим питанням', 'вручну'],
    'france-spirit-02': ['10 солдатів кожен хід', 'окуповує наші території', 'партизан', 'ручного'],
    'britain-spirit-01': ['не +10, а +20', 'за хід', 'за 200 фінансів, а не за 250'],
    'usa-spirit-01': ['не 50, а 100', '+10 сталі та +10 нафти', 'за кожну фабрику', 'вручну'],
    'usa-spirit-02': ['ходів 1 та 2', 'на початку 3-го ходу', 'серйозна причина', 'до 6-го ходу', 'обов’язково маєте вийти переможцем', 'війна продовжується — ви програли', 'як пропонувати, так і приймати', 'після завершення 6-го ходу — на початку 7-го', 'Рішення №6 може припинити його дію раніше'],
    'bulgaria-spirit-01': ['кожну нову отриману територію', '+1 військовий завод', 'вручну'],
    'romania-spirit-01': ['не у війні', 'політичний договір', 'ОДНУ винагороду', '+50 фінансів, +5 щастя або +10 солдатів', 'Максимум 2 рази за хід', 'не є політичним договором', 'ручного'],
    'romania-spirit-02': ['будь-якого вашого сусіда', 'окрім рос. ім., та ваших союзників', 'менше солдатів ніж у вас', '+ 5% щастя кожен хід', 'щастя=100%', '+ 10 солдатів кожен хід', 'вручну'],
    'serbia-spirit-01': ['вам оголосили війну', '150% перші 2 ходи', '+30 солдат або 1 військовий завод', '100 фін.', 'просто вторгаються', 'Албанія', 'вручну'],
    'serbia-spirit-02': ['ВИ підвищуєте глобальну напругу', '+ 10 солдат або 50 фін.', 'розв’язала світову війну', 'перестаєте отримувати штрафи від ГН', '110% назавжди', 'вручну'],
    'serbia-spirit-03': ['20% щастя і 100 фін.', '20 солдатів', '50%', 'не йдуть в рахунок заліза', 'без ліміту за хід або за гру', 'повну ціну', 'не можна продавати', 'комендант'],
    'greece-spirit-01': ['Програвши битву', 'точну кількість військ', 'Вигравши битву', '+10 солдат або +10 флоту. або + 5% щастя', 'ручного'],
    'greece-spirit-02': ['активується з початком світової війни', 'нейтралітет і не перебуваєте у війні', 'кожні 2 ходи', '+125 фін. або +10%', 'світова війна триває і Греція перебуває у війні', '+20 заліза та +25 солдатів', 'припиняє діяти', 'вручну', 'бот'],
    'belgium-spirit-01': ['2 військові заводи або 2 фабрики', '20 солдатів', 'не йдуть в рахунок заліза', '- 25 солдатів', 'Регіон мав/має бути під вашим контролем', 'вручну'],
    'belgium-spirit-02': ['200 фін', '2 контрольні рішення в один хід', 'У боті оберіть лише одне', 'Технічному коменданту', 'вручну'],
    'unr-spirit-01': ['4 і більше політичних партій', 'кожну наступну', '+ 150 фін.', 'ручного'],
    'unr-spirit-02': ['не можете будувати інфраструктуру', 'незалежність чи автономію', 'вручну', 'саме по собі не проголошує'],
    'unr-spirit-03': ['50 фін. і - 10 щастя', 'контролює території населені українцями', '+ 100 фін. і + 5 щастя', 'замість щастя', '+ 15 солдат', 'вручну'],
    'hungary-spirit-01': ['Францом Йосифом I', 'в цей хід Австро-Угорщина', 'Угорщина втрачає можливість', 'не можете будувати інфраструктуру', 'максимум 1 військовий завод', 'Відень втрачає контроль', 'припиняє діяти', 'вручну скасовує угорський вибір', 'Політичних меж запасу заліза немає'],
    'hungary-spirit-02': ['в цей хід', 'прогресу у виконанні нац. мети чи має величезний успіх', 'головного коменданта', '+ 10% щастя або + 150 фін.', 'Австро-Угорщина отримає + 10% прихильності вибраному народу', 'вручну'],
    'poland-spirit-01': ['власної держави чи автономії', 'не можете будувати фабрик, військових заводів та верфів', 'держави, яка контролює польські території', 'головному коменданту', 'на певній території припиняє діяти', 'вручну'],
    'poland-spirit-02': ['головному коменданту', 'Польщі/Речі Посполитої', '+200 фін. або +20 солдат і +7 заліза', 'двох варіантів', 'ручного'],
    'italy-spirit-01': ['Кожна друга збудована фабрика', '+50 фінансів', 'контрольні рішення, не враховуються', 'придбані через будівництво', 'переноситься між ходами', 'подіями чи Адміном', 'на старті', 'безпосередню зміну'],
    'italy-spirit-02': ['Не отримуєте жодних штрафів', 'пактів та договорів', 'вручну'],
    'portugal-spirit-01': ['кожний другий торговельний договір', '+ 50 фін.', 'ручного'],
    'insurgents-spirit-01': ['не можете мати військових заводів', 'заліза ×999', 'При 0 заліза ліміт — 0', 'при 1 — 999', '29 970', 'Стартові 60 солдатів', 'придатними до торгівлі', 'залізом теж можна торгувати', 'припинення духу повертає звичайний ліміт', 'не війська поза лімітом', 'вручну'],
    'insurgents-spirit-02': ['кожну завойовану провінцію', '+ 15 солдат', 'втратили провінцію, втрачаєте 10 солдат', 'вручну'],
    'britain-imperial-balance': ['Унікальна механіка', '50/100', '200 фінансів', '10 очок впливу', 'окрім щастя', '1:1', 'за верфи лише 5', 'без окремого ліміту', '90-100', '+50 фінансів щоходу', '+5% щастя', '40-89', '70>', 'відкритим питанням', '0-39', '−75 фінансів', 'ІВ <30', '−5% щастя', '30–39 не спричиняє', 'на нулі', 'комендант'],
    'poland-elite-support': ['Унікальна механіка', 'ПЕ = 0', 'на 10%', '1 ПЕ', '75 фін.', 'будь-які 2 інфраструктури', 'разом придбані фабрики, військові заводи та верфи', 'переноситься між ходами', 'призначені додатні прирости', 'поточний хід', 'фактично зросло менше', 'Нульові та від’ємні', 'не переноситься на наступний хід', 'імпорт бази не дають'],
}


@pytest.mark.parametrize('spirit_id', RULE_CLAUSES)
def test_all_38_spirits_retain_accepted_rule_clauses(config, spirit_id):
    spirits = config.campaign_bootstrap.spirits
    assert set(spirits) == set(RULE_CLAUSES)
    text = spirits[spirit_id]['description']
    for clause in RULE_CLAUSES[spirit_id]:
        assert clause in text, (spirit_id, clause)


def test_overviews_keep_independent_rules_and_link_represented_unique_mechanics(config):
    countries = {c.name: c.description for c in config.campaign_bootstrap.countries}
    assert all('## Національний дух' not in text for text in countries.values())
    for name, mechanic in [('Великобританія', 'Імперська рівновага'), ('Польща', 'Підтримка еліти')]:
        assert mechanic in countries[name] and 'Повні правила читайте в його деталях' in countries[name]
    assert '−75 фінансів щоходу' not in countries['Великобританія']
    assert 'неповний залишок' not in countries['Польща']
    for name, mechanic in [('Австро-Угорщина', 'Брати по короні'), ('Франція', 'Світовий лихвар'),
                           ('Греція', 'Національний розкол'), ('Бельгія', 'Країна-мурашник'),
                           ('УНР', 'Політична сила'), ('Італія', 'Святий престол')]:
        assert mechanic in countries[name]


def text(q):
    return q.edit_message_text.await_args.args[0]


def button(q, suffix):
    return next(cb for _, cb in _callbacks(q) if cb.endswith(suffix))


@pytest.mark.core
@pytest.mark.anyio
@pytest.mark.parametrize('language,active,inactive', [('en', '🟢 Active', '⚪ Inactive'), ('uk', '🟢 Активний', '⚪ Неактивний')])
async def test_greece_move_one_both_readable_status_changes_are_live(db, config, language, active, inactive):
    db.set_player_language(11, language)
    ctx, q = context(db, config), query(11)
    before = db.snapshot()
    assert before['global_variables']['move_number'] == 1
    await country.show_country_view(q, ctx, config, db)
    assert 'За нами Зевс!' in text(q) and active in text(q)
    assert 'Діти Ерени' in text(q) and inactive in text(q)
    assert 'Національний розкол' in text(q)
    assert '+125' not in text(q) and 'Програвши битву' not in text(q)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    labels = [label for label, _ in _callbacks(q)]
    assert any('За нами Зевс!' in label and active in label and '🟡' in label for label in labels)
    assert any('Діти Ерени' in label and inactive in label and '🟡' in label for label in labels)
    detail = next(cb for label, cb in _callbacks(q) if 'Діти Ерени' in label)
    await _press(q, detail, ctx, config, db)
    assert inactive in text(q) and '+125' in text(q) and '+25' in text(q)
    assert ('Manual action required' if language == 'en' else 'Потрібна ручна дія') in text(q)
    assert db.snapshot() == before  # Reading inactive rules never creates gameplay events.
    for enabled in (True, False):
        current = db.snapshot()['spirits']['greece-spirit-02']
        result = SpiritService(db, config=config).set_active(actor_user_id=90,
            spirit_id=current['id'], active=enabled, expected_revision=current['revision'])
        assert result.status == 'updated'
        await _press(q, detail, ctx, config, db)
        assert (active if enabled else inactive) in text(q)
        saved = db.snapshot()['spirits'][current['id']]
        assert {k:v for k,v in saved.items() if k not in ('active','revision')} == {
            k:v for k,v in current.items() if k not in ('active','revision')}
        assert db.snapshot()['countries'] == before['countries']
        assert db.snapshot()['trigger_definitions'] == before['trigger_definitions']
        await _press(q, button(q, ':spirits:0'), ctx, config, db)
        assert any('Діти Ерени' in label and (active if enabled else inactive) in label for label, _ in _callbacks(q))
        await country.show_country_view(q, ctx, config, db)
        irene_line = next(line for line in text(q).splitlines() if 'Діти Ерени' in line)
        assert (active if enabled else inactive) in irene_line
        await _press(q, detail, ctx, config, db)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    zeus = next(cb for label, cb in _callbacks(q) if 'За нами Зевс!' in label)
    await _press(q, zeus, ctx, config, db)
    assert active in text(q) and 'точну кількість військ' in text(q)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    await _press(q, button(q, ':spirits_back'), ctx, config, db)
    assert inactive in text(q) and 'Національний розкол' in text(q)


@pytest.mark.anyio
async def test_all_inactive_country_menu_and_other_initially_inactive_spirit(db, config):
    ctx, q = context(db, config), query(4)
    await country.show_country_view(q, ctx, config, db)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    cb = next(cb for label, cb in _callbacks(q) if 'Шовкові кайдани' in label and '⚪' in label)
    await _press(q, cb, ctx, config, db)
    assert 'На 4 хід' in text(q) and '⚪' in text(q)
    for sid in ('ottomans-spirit-01', 'ottomans-spirit-02'):
        s = db.snapshot()['spirits'][sid]
        if s['active']:
            SpiritService(db).set_active(actor_user_id=90, spirit_id=sid, active=False, expected_revision=s['revision'])
    await country.show_country_view(q, ctx, config, db)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    assert len([label for label, _ in _callbacks(q) if '⚪' in label]) == 2
    assert not db.snapshot()['spirits']['ottomans-spirit-01']['active']


@pytest.mark.anyio
@pytest.mark.parametrize('failure', ['owner_removed', 'wrong_actor', 'wrong_message', 'missing_token', 'deleted', 'moved_country', 'bad_index'])
async def test_inactive_detail_rejects_stale_and_foreign_callbacks(db, config, failure):
    ctx, q = context(db, config), query(11)
    await country.show_country_view(q, ctx, config, db)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    cb = next(cb for label, cb in _callbacks(q) if 'Діти Ерени' in label)
    if failure == 'owner_removed':
        db.remove_player_country(11, COUNTRY['greece'])
    elif failure == 'wrong_actor':
        q.from_user.id = 1
    elif failure == 'wrong_message':
        q.message.message_id = 42
    elif failure == 'missing_token':
        ctx.user_data.clear()
    elif failure == 'deleted':
        db.commit(lambda state: state['spirits'].pop('greece-spirit-02'))
    elif failure == 'moved_country':
        db.commit(lambda state: state['spirits']['greece-spirit-02'].update(country=COUNTRY['germany']))
    else:
        cb = cb.rsplit(':', 2)[0] + ':999:0'
    q.edit_message_text.reset_mock()
    before = db.snapshot()
    await _press(q, cb, ctx, config, db)
    assert not q.edit_message_text.await_count
    assert q.answer.await_args.kwargs['show_alert']
    assert db.snapshot() == before


@pytest.mark.anyio
async def test_paginated_rules_manual_text_html_back_and_stable_identity(db, config):
    db.set_player_language(11, 'uk')
    sid = 'greece-spirit-02'
    current = db.snapshot()['spirits'][sid]
    description = '**<rules & facts>** 🇺🇦 ' * 450
    manual = dict(uk='Повідомте Адміну <вибір & наслідки>.', en='Report <choice & consequences> to the Admin.')
    service = SpiritService(db)
    service.save(actor_user_id=90, candidate={**current, 'name':'Z <Irene & peace>',
        'description':description, 'manual_action':manual}, expected_revision=current['revision'])
    # Force list pagination with eight additional inactive definitions.
    for n in range(8):
        service.save(actor_user_id=90, candidate={**current, 'id':f'extra-{n}', 'name':f'A {n}'})
    ctx, q = context(db, config), query(11)
    await country.show_country_view(q, ctx, config, db)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    await _press(q, button(q, ':spirits:1'), ctx, config, db)
    cb = next(cb for label, cb in _callbacks(q) if '<Irene & peace>' in label)
    await _press(q, cb, ctx, config, db)
    pages = []
    while True:
        rendered = text(q)
        assert '⚪ Неактивний' in rendered and '&lt;Irene &amp; peace&gt;' in rendered
        assert len(rendered.encode('utf-16-le')) // 2 <= 4096
        ET.fromstring('<root>'+rendered+'</root>')
        assert all(len(c.encode()) <= 64 for _, c in _callbacks(q))
        pages.append(rendered.split('\n\n', 1)[1])
        next_cb = [c for _, c in _callbacks(q) if ':spirit:' in c and int(c.rsplit(':',1)[1]) == len(pages)]
        if not next_cb:
            break
        await _press(q, next_cb[0], ctx, config, db)
    assert len(pages) > 3
    plain = unescape(re.sub('<[^>]*>', '', ''.join(pages)))
    assert plain.count('<rules & facts>') == 450
    assert manual['uk'] in plain
    await _press(q, button(q, ':spirits:1'), ctx, config, db)
    assert any('<Irene & peace>' in label for label, _ in _callbacks(q))


@pytest.mark.anyio
async def test_inactive_visibility_does_not_enable_production_ticks_or_rewards(db, config):
    service = SpiritService(db)
    # Italy's purchase counter, USA's production bonus and Britain's recurring
    # effects all require active Spirits, independently of being readable.
    for sid in ('usa-spirit-01', 'britain-imperial-balance', 'italy-spirit-01'):
        current = db.snapshot()['spirits'][sid]
        service.set_active(actor_user_id=90, spirit_id=sid, active=False, expected_revision=current['revision'])
    db.commit(lambda state: state['countries'][COUNTRY['britain']]['extra_resources'].update(imperial_influence=95))
    before = db.snapshot()
    for actor in (4, 7, 6, 16, 11):
        ctx, q = context(db, config), query(actor)
        await country.show_country_view(q, ctx, config, db)
        await _press(q, button(q, ':spirits:0'), ctx, config, db)
    assert db.snapshot() == before
    assert resolve_effective_modifiers(before, COUNTRY['usa'])['factory_production'] == 1
    advanced = MoveService(db).progress(caps=config.resource_caps, expected_move=1).state
    usa = advanced['countries'][COUNTRY['usa']]
    assert usa['resources']['money'] == before['countries'][COUNTRY['usa']]['resources']['money'] + 50 * usa['resources']['factories']
    britain = advanced['countries'][COUNTRY['britain']]
    assert britain['resources']['money'] == before['countries'][COUNTRY['britain']]['resources']['money'] + 50 * britain['resources']['factories']
    assert britain['resources']['happiness'] == before['countries'][COUNTRY['britain']]['resources']['happiness']
    assert not advanced['spirits']['greece-spirit-02']['active']
    assert not advanced['spirits']['ottomans-spirit-01']['active']
    for occurrence in advanced['trigger_occurrences'].values():
        assert occurrence['trigger']['id'] not in ('britain-golden-age', 'britain-imperial-crisis')
    italy = COUNTRY['italy']
    db.commit(lambda state: state['countries'][italy]['resources'].update(money=1000))
    for _ in range(2):
        assert CountryService(db).purchase_building(country=italy, resource='factories',
            base_prices=config.purchase_prices.dict(), global_modifiers=config.purchase_price_modifiers.dict(),
            modifier_key='factory_cost_multiplier').status == 'success'
    assert db.snapshot()['countries'][italy]['resources']['money'] == 600
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.snapshot() == db.snapshot()


def visible_text(rendered):
    return unescape(re.sub('<[^>]*>', '', rendered))


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
async def test_every_configured_spirit_complete_detail_and_manual_fallback(db, config, language):
    before = db.snapshot()
    count = 0
    for actor, name in enumerate(COUNTRY.values(), 1):
        db.set_player_language(actor, language)
        ctx, q = context(db, config), query(actor)
        await country.show_country_view(q, ctx, config, db)
        await _press(q, button(q, ':spirits:0'), ctx, config, db)
        callbacks = [cb for _, cb in _callbacks(q) if ':spirit:' in cb]
        expected = sorted((s for s in before['spirits'].values() if s['country'] == name),
                          key=lambda s: (s['name'].casefold(), s['id']))
        assert len(callbacks) == len(expected)
        for cb, spirit in zip(callbacks, expected):
            await _press(q, cb, ctx, config, db)
            bodies = []
            page = 0
            while True:
                rendered = text(q)
                ET.fromstring('<root>' + rendered + '</root>')
                assert len(rendered.encode('utf-16-le')) // 2 <= 4096
                assert all(len(c.encode()) <= 64 for _, c in _callbacks(q))
                bodies.append(rendered.split('\n\n', 1)[1])
                page += 1
                next_cb = [c for _, c in _callbacks(q) if ':spirit:' in c and c.endswith(f':{page}')]
                if not next_cb:
                    break
                await _press(q, next_cb[0], ctx, config, db)
            body = visible_text(''.join(bodies))
            rules = visible_text(render_markdown_html(spirit['description']))
            assert rules in body, spirit['id']
            if spirit.get('manual_action'):
                assert spirit['manual_action'][language] in body
                assert body.index(rules) < body.index(spirit['manual_action'][language])
            count += 1
    assert count == 38
    after = db.snapshot()
    for key in ('spirits', 'countries', 'event_facts', 'trigger_occurrences', 'resolutions'):
        assert before[key] == after[key]


@pytest.mark.anyio
async def test_campaign_text_override_and_changed_prose_falls_back(db, config):
    db.set_player_language(11, 'en')
    db.set_locale_override('en', 'campaign', 'Діти Ерени', 'Eirene display name')
    current = db.snapshot()['spirits']['greece-spirit-02']
    db.set_locale_override('en', 'campaign', current['description'], 'Authored campaign translation.')
    ctx, q = context(db, config), query(11)
    await country.show_country_view(q, ctx, config, db)
    assert 'Eirene display name' in text(q)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    detail = next(cb for label, cb in _callbacks(q) if 'Eirene display name' in label)
    await _press(q, detail, ctx, config, db)
    assert 'Eirene display name' in text(q) and 'Authored campaign translation.' in text(q)
    SpiritService(db).save(actor_user_id=90, candidate={**current, 'description':'Змінені авторські правила.'},
                           expected_revision=current['revision'])
    await _press(q, detail, ctx, config, db)
    assert 'Змінені авторські правила.' in text(q)
    assert 'Authored campaign translation.' not in text(q)


@pytest.mark.core
def test_usa_trade_opens_on_move_three_once_and_rule_text_permits_war_on_six(db, config):
    usa = COUNTRY['usa']
    spirit = db.snapshot()['spirits']['usa-spirit-02']
    assert 'до 6-го ходу' in spirit['description']
    assert 'до 7-го ходу' not in spirit['description']
    assert db.snapshot()['trigger_definitions']['usa-trade-unlock']['source'] == {
        'kind': 'opening_move', 'country': usa, 'move': 3}

    def offer(database, outgoing):
        return TradeService(database).create(actor_user_id=7 if outgoing else 1,
            from_country=usa if outgoing else COUNTRY['germany'],
            to_country=COUNTRY['germany'] if outgoing else usa,
            offer_from={'money':1}, offer_to={}, trade_type='silent', timeout_seconds=300)

    for move in (1, 2):
        assert db.snapshot()['global_variables']['move_number'] == move
        for outgoing in (True, False):
            with pytest.raises(ValueError, match='trade_blocked'):
                offer(db, outgoing)
        db = Database(path=db.path, remote_mirror=None)
        assert not db.snapshot()['countries'][usa]['can_trade']
        MoveService(db).progress(caps=config.resource_caps, expected_move=move)
    assert db.snapshot()['countries'][usa]['can_trade']
    for outgoing in (True, False):
        assert offer(db, outgoing).from_country == (usa if outgoing else COUNTRY['germany'])
    occurrences = {key:value for key,value in db.snapshot()['trigger_occurrences'].items()
                   if value['trigger']['id'] == 'usa-trade-unlock'}
    assert len(occurrences) == 1
    # A later manual access change is not overwritten by reload or move 4.
    assert CountryService(db).set_trade_access(country=usa, expected=True, enabled=False) == 'updated'
    db = Database(path=db.path, remote_mirror=None)
    MoveService(db).progress(caps=config.resource_caps, expected_move=3)
    assert not db.snapshot()['countries'][usa]['can_trade']
    assert {key:value for key,value in db.snapshot()['trigger_occurrences'].items()
            if value['trigger']['id'] == 'usa-trade-unlock'} == occurrences


def expiry_occurrences(db):
    return {key: value for key, value in db.snapshot()['trigger_occurrences'].items()
            if value['trigger']['id'] == 'usa-isolation-expiry'}


def advance_to(db, config, move):
    while (current := db.snapshot()['global_variables']['move_number']) < move:
        MoveService(db).progress(caps=config.resource_caps, expected_move=current)


@pytest.mark.core
@pytest.mark.anyio
@pytest.mark.parametrize('language,status', [('en', '⚪ Inactive'), ('uk', '⚪ Неактивний')])
async def test_usa_spirit_expires_after_move_six_and_remains_readable(db, config, language, status):
    db.set_player_language(7, language)
    original = deepcopy(db.snapshot()['spirits']['usa-spirit-02'])
    # Every opening through move 6 leaves this Spirit active; only 6→7 expires it.
    for move in range(1, 7):
        advance_to(db, config, move)
        assert db.snapshot()['spirits']['usa-spirit-02'] == original
        assert not expiry_occurrences(db)
    ctx, q = context(db, config), query(7)
    await country.show_country_view(q, ctx, config, db)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    detail = next(cb for label, cb in _callbacks(q) if 'За океаном' in label)
    db = Database(path=db.path, remote_mirror=None)
    ctx.application.bot_data['db'] = db
    advance_to(db, config, 7)
    saved = db.snapshot()['spirits']['usa-spirit-02']
    assert saved == {**original, 'active': False, 'revision': original['revision'] + 1}
    assert db.snapshot()['countries'][COUNTRY['usa']]['can_trade']
    assert db.snapshot()['spirits']['usa-spirit-01']['active']
    occurrences = expiry_occurrences(db)
    assert len(occurrences) == 1
    occurrence = next(iter(occurrences.values()))
    assert occurrence['status'] == 'applied'
    assert occurrence['action']['effects'] == [
        {'type':'deactivate_spirit', 'spirit_id':'usa-spirit-02'}]
    # The old player callback reads current state and retains the complete definition.
    await _press(q, detail, ctx, config, db)
    assert status in text(q) and 'За океаном' in text(q)
    await country.show_country_view(q, ctx, config, db)
    assert status in next(line for line in text(q).splitlines() if 'За океаном' in line)
    await _press(q, button(q, ':spirits:0'), ctx, config, db)
    assert any(status in label and 'За океаном' in label for label, _ in _callbacks(q))
    before = db.snapshot()
    db = Database(path=db.path, remote_mirror=None)
    assert initialise_from_config(config, db) == 'already_applied'
    assert db.snapshot() == before
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps=config.resource_caps, expected_move=6)
    assert db.snapshot() == before
    advance_to(db, config, 8)
    assert expiry_occurrences(db) == occurrences
    assert db.snapshot()['spirits']['usa-spirit-02'] == saved


def test_usa_decision_six_still_removes_spirit_early_without_second_deactivation(db, config):
    usa = COUNTRY['usa']
    decisions = deepcopy(db.snapshot()['control_decisions'][usa])
    assert DecisionWarService(db).select_decision(country=usa, number=6).status == 'saved'
    advance_to(db, config, 2)
    removed = deepcopy(db.snapshot()['spirits']['usa-spirit-02'])
    assert not removed['active']
    assert not db.snapshot()['countries'][usa]['can_trade']
    advance_to(db, config, 7)
    assert db.snapshot()['spirits']['usa-spirit-02'] == removed
    assert db.snapshot()['countries'][usa]['can_trade']
    assert db.snapshot()['control_decisions'][usa] == decisions
    occurrence = next(iter(expiry_occurrences(db).values()))
    assert occurrence['status'] == 'skipped'
    changes = [fact for fact in db.snapshot()['event_facts'].values()
               if fact['kind'] == 'spirit_changed' and fact.get('related_id') == 'usa-spirit-02']
    assert len(changes) == 1 and changes[0]['payload']['active'] is False


@pytest.mark.core
def test_usa_expiry_failed_save_preserves_active_state_and_retries_once(db, config, monkeypatch):
    advance_to(db, config, 6)
    before, content = db.snapshot(), db.path.read_bytes()

    def fail_save(*args, **kwargs):
        raise OSError('isolated expiry save failure')

    with monkeypatch.context() as patch:
        patch.setattr(db._store, 'save', fail_save)
        with pytest.raises(OSError, match='isolated expiry save failure'):
            MoveService(db).progress(caps=config.resource_caps, expected_move=6)
    assert db.snapshot() == before and db.path.read_bytes() == content
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot() == before
    assert not expiry_occurrences(db)
    advance_to(db, config, 7)
    assert not db.snapshot()['spirits']['usa-spirit-02']['active']
    assert len(expiry_occurrences(db)) == 1
    assert db.snapshot()['spirits']['usa-spirit-02']['revision'] == before['spirits']['usa-spirit-02']['revision'] + 1
