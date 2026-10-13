"""The player dossier preserves full accepted prose, not compact bot summaries.

Source provenance stays in the technical ledger. Only five explicitly reviewed
paragraph adaptations change that prose for the player audience; the second
ledger also protects complete player explanations, approvals and manual limits.
"""
import csv
import json
from pathlib import Path
import re

import pytest

from test_1910_documentation import approved_sections, digest, sections, anchors
from test_production_1910 import NAMES, COUNTS, SLUGS

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = ROOT / 'docs/Games/Third-Svitova-Burya-1910'
HUMAN = CAMPAIGN / 'COUNTRIES_HUMAN.md'
INTRO = ('Країни на бурю 1910', '# Країни на бурю 1910')


def ledger(name):
    with (ROOT / 'tests/fixtures' / name).open(encoding='utf-8', newline='') as stream:
        return list(csv.DictReader(stream))


def normalize(text):
    return re.sub(r'\s+', ' ', text).strip()


def source_prose(text, adaptations):
    text = text.split('#### Облік у боті', 1)[0]
    text = re.sub(r'^\*\*(?:Ручна дія \(UK\)|Manual action \(EN\)):\*\* .*\n?', '', text, flags=re.M)
    text = re.sub(r'^Облік у боті: .*\n?', '', text, flags=re.M)
    for row in adaptations:
        text = text.replace(row['technical_prose'], row['human_prose'])
    return text.strip()


def verify_full_human_text(text):
    human = sections(text)
    technical = sections((CAMPAIGN / 'COUNTRIES.md').read_text())
    provenance = approved_sections()
    approved = ledger('1910_human_fidelity.csv')
    # The same five read-only adaptations apply to every section. Read them
    # once per verification, including each independently mutated document.
    adaptations = ledger('1910_human_readability.csv')
    keys = [(r['country'], r['heading']) for r in approved]
    assert list(human) == list(technical) == keys
    assert keys == [(r['country'], r['heading']) for r in provenance]
    assert len(keys) == 354
    for row, source in zip(approved, provenance):
        key = row['country'], row['heading']
        # Reviewed original-source evidence remains independent of the human hashes.
        assert digest(technical[key]) == source['canonical_sha256'], key
        prose = '' if key == INTRO else source_prose(technical[key], adaptations)
        assert digest(prose) == row['source_prose_sha256'], key
        assert normalize(prose) in normalize(human[key]), (key, 'lost original prose')
        assert digest(human[key]) == row['human_sha256'], (key, 'changed complete player rule')


def test_all_354_sections_preserve_full_accepted_source_and_player_explanations():
    verify_full_human_text(HUMAN.read_text())
    adaptations = ledger('1910_human_readability.csv')
    assert len(adaptations) == 5
    technical = (CAMPAIGN / 'COUNTRIES.md').read_text()
    human = HUMAN.read_text()
    for row in adaptations:
        assert technical.count(row['technical_prose']) == 1
        assert human.count(row['human_prose']) == 1
        assert row['technical_prose'] not in human
        assert row['reviewed_reason']


def test_every_decision_identity_order_and_usage_limit_matches_both_documents_and_data():
    human = sections(HUMAN.read_text())
    technical = sections((CAMPAIGN / 'COUNTRIES.md').read_text())
    bundle = json.loads((ROOT / 'config.json').read_text())['campaign_bootstrap']
    baseline = json.loads((CAMPAIGN / 'database.json').read_text())
    assert re.findall(r'^# (.+)$', HUMAN.read_text(), re.M)[1:] == list(NAMES)
    actual = []
    for name, slug, count in zip(NAMES, SLUGS, COUNTS):
        keys = [k for k in human if k[0] == name and re.match(r'### \d+\.', k[1])]
        assert keys == [k for k in technical if k[0] == name and re.match(r'### \d+\.', k[1])]
        definitions = bundle['control_decisions'][name]
        assert len(keys) == len(definitions) == count
        for number, (key, definition, stored) in enumerate(zip(keys, definitions, baseline['control_decisions'][name]), 1):
            assert key[1] == f"### {number}. {definition['name']}"
            assert definition['number'] == stored['number'] == number
            expected_id = 'belgium-decision-14' if (slug, number) == ('belgium', 13) else f'{slug}-decision-{number:02}'
            assert definition['id'] == stored['id'] == expected_id
            assert definition['max_uses'] == stored['max_uses']
            limit = definition['max_uses']
            if limit == 0:
                assert re.search(r'необмежену|КОЖЕН ХІД', human[key])
            elif limit > 1:
                assert re.search(r'(?:використати|використовувати) '+str(limit)+r' раз', human[key], re.I)
            for stage in definition.get('approval_stages', []):
                if stage['kind'] == 'admin_approval':
                    assert 'Адмінськ' in human[key], key
                else:
                    assert stage['country'] in human[key], key
            if definition.get('target_slots') or definition.get('player_branch') or definition.get('approval_stages'):
                assert 'наступному ході' in human[key], key
            actual.append(expected_id)
    assert len(actual) == len(set(actual)) == 202


@pytest.mark.parametrize('name', NAMES)
def test_every_starting_balance_extra_resource_and_fixed_bound_matches_config_and_baseline(name):
    human = sections(HUMAN.read_text())
    start = human[name, '## Стартові ресурси']
    bundle = json.loads((ROOT / 'config.json').read_text())['campaign_bootstrap']
    country = next(c for c in bundle['countries'] if c['name'] == name)
    stored = json.loads((CAMPAIGN / 'database.json').read_text())['countries'][name]
    labels = {'Фінанси': 'money', 'Щастя': 'happiness', 'Фабрики': 'factories',
              'Військові заводи': 'military_factories', 'Верфи': 'shipyards',
              'Солдати (сухопутна сила)': 'divisions', 'Кораблі (морська сила)': 'ships',
              'Залізо': 'steel', 'Нафта': 'oil'}
    values = {}
    for label, resource in labels.items():
        match = re.search(re.escape(label) + r':\s*(\d+|-)', start)
        assert match or (name == 'Австро-Угорщина' and resource == 'happiness')
        values[resource] = int(match[1]) if match and match[1] != '-' else 0
    assert values == country['resources'] == stored['resources']
    assert country['extra_resources'] == stored['extra_resources']
    for resource, value in country['extra_resources'].items():
        if name == 'Австро-Угорщина':
            assert re.search(re.escape(resource) + r':? '+str(value)+r'%', start)
        else:
            label, heading = {
                'imperial_influence': ('Старт:', '### Головний ресурс: Імперський вплив'),
                'political_power': ('На старті ПС =', '## Унікальна механіка: Політична сила'),
                'elite_support': ('На старті ПЕ =', '## Унікальна механіка: Підтримка еліти'),
                'church_approval': ('Рівень ваших стосунків з Ватиканом на початку гри дорівнює', '## Унікальна механіка: Святий престол'),
            }[resource]
            assert f'{label} {value}' in human[name, heading]
    expected_caps = {'Австро-Угорщина': {'steel': {'max': 200}},
                     'Бельгія': {'steel': {'max': 100}}, 'Польща': {'steel': {'max': 85}},
                     'Угорщина': {'factories': {'max': 2}}}
    assert country['resource_caps'] == stored['resource_caps'] == expected_caps.get(name, {})
    for resource, bound in country['resource_caps'].items():
        label = next(k for k, v in labels.items() if v == resource)
        line = next(line for line in start.splitlines() if label+':' in line)
        assert re.search(r'\b'+str(bound['max'])+r'\b', line)


def test_spirits_manual_rules_and_all_unresolved_meanings_are_retained():
    human = sections(HUMAN.read_text())
    technical = sections((CAMPAIGN / 'COUNTRIES.md').read_text())
    names = []
    for country in NAMES:
        for doc in (human, technical):
            keys = list(doc)
            begin = keys.index((country, '## Національний дух'))+1
            spirits = []
            for key in keys[begin:]:
                if not key[1].startswith('### '):
                    break
                spirits.append(key)
            if doc is human:
                names.extend(spirits)
            else:
                assert spirits == [key for key in names if key[0] == country]
    assert len(names) == 36
    text = HUMAN.read_text()
    questions = (CAMPAIGN / 'OPEN_QUESTIONS.md').read_text()
    resolved = {'Romania Decision 10 — stolen ships and recipient',
                'Insurgents — unlimited army versus configured regular pool', 'Sweep classification'}
    for heading in re.findall(r'^## (.+)$', questions, re.M):
        if heading in resolved:
            continue
        slug = next(iter(anchors('## '+heading+'\n')))
        if heading == 'Tactic casualty modifiers':
            assert 'RULES_UK.md' in text  # General tactics are outside the country dossier.
        else:
            assert 'OPEN_QUESTIONS.md#'+slug in text, heading
    assert 'Усі наслідки цього рішення' in human['Сербія', '### 10. Покажемо їм свою стійкість!']
    assert 'не визначений правилами' in human['Повстанці', '### 3. Переворот у Фінляндії']
    assert 'не визначено' in human['Угорщина', '### 9. Все для фронту']


def test_human_readability_and_two_way_navigation_contract():
    text = HUMAN.read_text()
    # OPEN_QUESTIONS anchors use English Decision names, not internal identities.
    visible = re.sub(r'\]\([^)]+\)', ']', text)
    assert not re.search(r'Облік у боті|Ручна дія \(UK\)|Manual action \(EN\)|```|division_cap_multiplier|[a-z]+-(?:decision|spirit)-\d+|[a-f0-9]{40,64}', visible)
    assert not re.search(r'^#{4,6} |^#{1,3} .+\n\S', text, re.M)
    for path in (ROOT/'README.md', ROOT/'docs/README.md', CAMPAIGN/'README.md', CAMPAIGN/'MANUAL.md', CAMPAIGN/'COUNTRIES.md'):
        links = re.findall(r'(?<!!)\[[^\]]+\]\(([^)]+)\)', path.read_text())
        assert any((path.parent/link.split('#')[0]).resolve() == HUMAN for link in links if '://' not in link), path
    assert '[COUNTRIES](COUNTRIES.md)' in text
    for path in (ROOT/'AGENTS.md', ROOT/'docs/README.md', CAMPAIGN/'README.md'):
        assert 'COUNTRIES_HUMAN.md' in path.read_text() and 'COUNTRIES.md' in path.read_text()


DECISIONS = [(row['country'], row['heading']) for row in ledger('1910_human_fidelity.csv')
             if re.match(r'### \d+\.', row['heading'])]


@pytest.mark.parametrize('key', DECISIONS)
def test_content_gate_rejects_rule_deletion_in_every_decision_with_headings_intact(key):
    text = HUMAN.read_text()
    body = sections(text)[key]
    # Delete a rule-bearing first paragraph, including the pure narrative/manual Decisions.
    paragraph = body.split('\n\n', 1)[0]
    start = text.index(key[1]+'\n')+len(key[1])+1
    end = text.find('\n### ', start)
    if end < 0:
        end = len(text)
    changed = text[:start]+text[start:end].replace(paragraph, '', 1)+text[end:]
    assert list(sections(changed)) == list(sections(text))
    with pytest.raises(AssertionError):
        verify_full_human_text(changed)


@pytest.mark.parametrize('country,heading,old,new', [
    ('Великобританія', '## Стартові ресурси', 'Фінанси: 150', 'Фінанси: 125'),
    ('Великобританія', '## Стартові ресурси', 'Фабрики: 2', 'Фабрики: 1'),
    ('США', '### За океаном', '4-го ходу', '5-го ходу'),
    ('Бельгія', '### 10. Горіть у пеклі, смертливі Боші!', 'трьох ходів', 'двох ходів'),
    ('Повстанці', '### «Мир-народам!»', '×999', '×1'),
    ('Румунія', '### 10. Чорноморський рейд', 'Румунія не отримує жодного', 'Румунія отримує 25 кораблів'),
    ('Болгарія', '### Імперський фенікс', '+1 військовий завод', '+2 військових заводи'),
    ('Греція', '### 8. Сила з небес', 'лише на 50%', 'не працює'),
    ('Польща', '### 7. «Niech żyje Polska!»', 'більше 10', 'більше 8'),
])
def test_gate_rejects_superseded_numeric_rules(country, heading, old, new):
    text = HUMAN.read_text()
    body = sections(text)[country, heading]
    assert old in body
    changed_body = body.replace(old, new, 1)
    changed = text.replace(body, changed_body, 1)
    with pytest.raises(AssertionError):
        verify_full_human_text(changed)


# Concrete corrected outcomes complement the whole-prose hashes. The same
# excerpts must survive in both presentations; no automatic accounting prose is
# accepted as a substitute for the original country rule.
CORRECTIONS = [
    ('Німецька імперія', '### 3. Розвиток підводних човнів', ('−100 фін.', '−30 кораблів', '−200 фінансів', '−50 фінансів', 'ГН: + 10%')),
    ('Німецька імперія', '### 16. Гетьманат Скоропадського', ('УНР: −15% щастя', '+150 фін.', '«В чужій тіні» припиняє діяти')),
    ('Австро-Угорщина', '### 3. Пограбування Боснії', ('−30 прихильності Боснійців та Хорватів', '+175 фін.', '+1 фабрика')),
    ('Австро-Угорщина', '### 10. Компроміс зерна і сталі', ('Німеччина згодна', '**Угорщина:**\n- −75 фін.\n- −10 щастя', '**Австро-Угорщина:**\n- +75 фін.', '**Німеччина:**\n- +125 фін.')),
    ('Російська імперія', '### 7. Галицько-Буковинське генерал-губернаторство', ('**УНР:**\n\n- −15% щастя\n\n- −50 фін.', '+1 військовий завод або + 1 фабрика')),
    ('Османська імперія', '### Шовкові кайдани', ('Рішення 1 не знімає дух', 'зупиняються на нулі', 'дух припиняє діяти навіть за недостатньої кількості')),
    ('Османська імперія', '### 5. Переслідування неприборканих народів', ('−10 щастя', '−50 фін.', '+25 солдат')),
    ('Османська імперія', '### 6. Мусульманські біженці', ('**Відправити на фабрики:**\n\n- +1 фабрика\n- +75 фін.\n- +10% щастя', '**Мобілізувати:**\n\n- +1 військовий завод\n- +20 солдат\n- −15% щастя')),
    ('Великобританія', '## Стартові ресурси', ('Фінанси: 150', 'Фабрики: 2', 'Імперський Вплив 50/100')),
    ('Великобританія', '### Головний ресурс: Імперський вплив', ('Старт: 50/100', 'як 1:1')),
    ('Великобританія', '### 10. Розвиток розвід-агенств', ('необмежену кількість разів', 'Перші два використання коштують 150 фін. і 15', 'третього використання, ціна становить 100 фін. **і** 10')),
    ('США', '### За океаном', ('торгівля заборонена протягом ходів 1, 2 та 3', 'на початку 4-го ходу', 'до 7-го ходу')),
    ('Болгарія', '### Імперський фенікс', ('За кожну нову отриману територію отримайте +1 військовий завод',)),
    ('Болгарія', '### 9. Курс на велику Болгарію', ('казус беллум на Сербію та Грецію', 'ГН: + 7%', '+ 10% щастя', '+50 фін.')),
    ('Румунія', '### Сидіти на двох стільцях', ('не у війні', 'ОДНУ винагороду: +50 фінансів, +5 щастя або +10 солдатів', 'Максимум 2 рази за хід')),
    ('Румунія', '### 2. Карпатські володарі', ('+5% щастя',)),
    ('Румунія', '### 8. Війна війною, а гроші за розкладом', ('Кожна продана інфраструктура після шостої дає 150 фінансів, а не 100',)),
    ('Сербія', '### Всі сили для домовини!', ('20% щастя і 100 фін.', '20 солдатів', 'ефективністю 50%', 'не йдуть в рахунок заліза')),
    ('Греція', '### 5. Французька військова місія', ('Франція згодна', '−100 фін', '+1 військовий завод', '+25 солдат')),
    ('Греція', '### 8. Сила з небес', ('ГН > 50', '−10 щастя', 'лише на 50%', 'крім вас, за умовою, що ви не у війні')),
    ('Греція', '### 12. Кумедні й лихі пригоди Алексіса Зорбаса', ('Великобританія згодна', '**Великобританія:**\n- −150 фінансів.\n- +15 заліза.', '**Греція:**\n- +25 заліза.')),
    ('Бельгія', '### Ротація в уряді', ('200 фін', 'лише одне контрольне рішення', 'Технічному коменданту', 'вручну')),
    ('Бельгія', '### 10. Горіть у пеклі, смертливі Боші!', ('відступає на 2 провінції', 'всі свої фабрики і військові заводи', 'захисті= 200%', 'атаці= 50%', 'протягом трьох ходів')),
    ('Бельгія', '### 12. Всесвітня виставка в Брюсселі', ('Глобальна напруга:** −5', '−100 фінансів', 'Кожна країна-учасниця', '+5 щастя')),
    ('Бельгія', '### 13. «Сила слова»', ('−75 фін.', '−5% щастя', 'на 5%', 'КОЖЕН ХІД')),
    ('УНР', '### 5. Українські січові стрільці', ('Австро-Угорщина згодна', 'регулярне українське військо', '+40 солдат')),
    ('Угорщина', '### 1. Мадяризація', ('**Угорщина:**\n- +20% щастя\n- −50 фін.', '**Австро-Угорщина:**\n- −10% прихильності всім\n- −75 фін.')),
    ('Польща', '### 7. «Niech żyje Polska!»', ('Підтримка еліт більше 10', '−8 підтримки еліт', '+30 щастя', '+1 фабрика', '+1 військовий завод', '«Голос знизу» припиняє діяти')),
    ('Італія', '### Італійська індустріалізація', ('Кожна друга збудована фабрика дає +50 фінансів', 'Фабрики, отримані через контрольні рішення, не враховуються')),
    ('Італія', '### 7. Італійський футуризм', ('ходів 1–4 (до початку 5-го ходу)', '−1 фабрику та −15% щастя')),
]


@pytest.mark.parametrize('country,heading,outcomes', CORRECTIONS)
def test_confirmed_correction_outcomes_exist_in_both_full_rulebooks(country, heading, outcomes):
    for file in ('COUNTRIES_HUMAN.md', 'COUNTRIES.md'):
        body = sections((CAMPAIGN / file).read_text())[country, heading]
        for outcome in outcomes:
            # The player wording adds "сама по собі" without changing the rule.
            equivalent = normalize(body).replace('саме по собі ', '')
            assert normalize(outcome) in equivalent, (file, country, heading, outcome)


def test_resolved_army_and_raid_explanations_match_actual_accepted_definitions():
    human = sections(HUMAN.read_text())
    army = human['Повстанці', '### «Мир-народам!»']
    raid = human['Румунія', '### 10. Чорноморський рейд']
    for text in ('заліза ×999', 'при 1 — 999', 'при стартових 30 — 29 970',
                 'звичайними та придатними до торгівлі', 'При 0 заліза ліміт — 0',
                 'припинення духу повертає звичайний ліміт'):
        assert text in army
    assert 'Румунія не отримує жодного' in raid
    assert 'наступному ході — тоді вона втратить 25 кораблів' in raid
    config = json.loads((ROOT/'config.json').read_text())['campaign_bootstrap']
    baseline = json.loads((CAMPAIGN/'database.json').read_text())
    for data in (config, baseline):
        assert data['spirits']['insurgents-spirit-01']['modifiers']['division_cap_multiplier'] == 999
        d = data['control_decisions']['Румунія'][9]
        assert d['effects'] == [{'type': 'add_resource', 'target': 'acting', 'resource': 'money', 'value': -50}]
        assert d['resolution_effects'] == [{'type': 'add_resource', 'target': {'binding': 'target'}, 'resource': 'ships', 'value': -25}]


def test_superseded_rules_are_absent_in_the_relevant_human_sections():
    human = sections(HUMAN.read_text())
    assert 'Румунія чи Сербія' not in human['Австро-Угорщина', '### 4. Віденський вальс']
    assert 'репресії' not in human['Румунія', '### 2. Карпатські володарі']
    assert '40 солдат' not in human['Сербія', '### Всі сили для домовини!']
    assert 'згодна' not in human['Угорщина', '### 1. Мадяризація']
    text = HUMAN.read_text()
    for old in ('1:1.5', 'Тримати ногу у двох черевиках', 'Політичне мовчання', 'спердливі Боші', 'Голос з низу'):
        assert old not in text
    for name in ('УНР', 'Угорщина'):
        starts = human[name, '## Стартові ресурси']
        assert not re.search(r'(?:45|80|85)\s*(?:max|макс)', starts)
