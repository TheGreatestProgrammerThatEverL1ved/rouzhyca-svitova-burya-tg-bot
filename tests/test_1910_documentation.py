"""Complete source prose and executable accounting are separate fidelity gates."""
import csv
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import pytest

from campaign_documentation import accounting_context, decision_accounting
from test_production_1910 import NAMES, COUNTS, source_sections, source_display

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = ROOT / 'docs/Games/Third-Svitova-Burya-1910'


def digest(text):
    # Layout-only whitespace changes do not remove a rule.
    return hashlib.sha256(re.sub(r'\s+', ' ', text).strip().encode()).hexdigest()


def sections(text):
    matches = list(re.finditer(r'^(#{1,3} .+)\n', text, re.M))
    country = ''
    result = {}
    for index, match in enumerate(matches):
        heading = match[1]
        if heading.startswith('# '):
            country = heading[2:]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        key = country, heading
        assert key not in result
        result[key] = text[match.end():end].strip()
    return result


def approved_sections():
    with (ROOT / 'tests/fixtures/1910_source_fidelity.csv').open() as stream:
        return list(csv.DictReader(stream))


def test_every_full_source_section_survives():
    current = sections((CAMPAIGN / 'COUNTRIES.md').read_text())
    approved = approved_sections()
    assert list(current) == [(r['country'], r['heading']) for r in approved]
    assert len(approved) == 354
    assert sum(bool(re.match(r'### \d+\.', r['heading'])) for r in approved) == 202
    assert sum(r['heading'] == '## Національна мета' for r in approved) == 18
    assert sum(r['heading'] == '## Стартові ресурси' for r in approved) == 18
    for row in approved:
        key = row['country'], row['heading']
        assert digest(current[key]) == row['canonical_sha256'], (
            key, 'Full narrative/conditions/outcomes changed; review source and supersession before updating the ledger',
            row['historical_lines'], row['superseding_correction'])
    changed = [r for r in approved if r['superseding_correction'] != 'none']
    assert len(changed) == 5
    assert all(r['superseding_correction'].startswith('474e4ed:') for r in changed)


def test_all_202_accounting_blocks_match_config_and_tracked_baseline():
    payload = json.loads((ROOT / 'config.json').read_text())
    state, tr = accounting_context(payload)
    source = source_sections()
    baseline = json.loads((CAMPAIGN / 'database.json').read_text())
    count = 0
    for name, expected_count in zip(NAMES, COUNTS):
        ds = re.split(r'^### (\d+)\. (.+)\n', source[name].split('## Контрольні рішення', 1)[1], flags=re.M)
        definitions = state['control_decisions'][name]
        assert len(definitions) == expected_count == len(ds[1::3])
        for d, text, stored in zip(definitions, ds[3::3], baseline['control_decisions'][name]):
            notes = '#### Облік у боті' + text.split('#### Облік у боті', 1)[1]
            expected = decision_accounting(d, name, state, tr)
            assert notes.strip() == expected.strip(), d['id']
            assert decision_accounting(stored, name, state, tr) == expected, d['id']
            _, manual = source_display(text)
            assert manual == d.get('manual_action', {}) == stored.get('manual_action', {})
            count += 1
    assert count == 202


@pytest.mark.parametrize('country,heading,removed', [
    ('Німецька імперія', '### 3. Розвиток підводних човнів', '−200 фінансів'),
    ('Франція', '### Імперія кохання', 'мінімум 5 провінцій'),
    ('Франція', '### Основні правила', 'Позика повинна бути погашена через 3 ходи.'),
])
def test_content_gate_detects_meaningful_loss_with_all_headings_intact(country, heading, removed):
    original = sections((CAMPAIGN / 'COUNTRIES.md').read_text())[country, heading]
    assert removed in original
    changed = original.replace(removed, '', 1)
    row = next(r for r in approved_sections() if (r['country'], r['heading']) == (country, heading))
    assert digest(original) == row['canonical_sha256']
    assert digest(changed) != row['canonical_sha256']


def anchors(text):
    counts = {}
    result = set()
    for heading in re.findall(r'^#{1,6} (.+)$', text, re.M):
        heading = re.sub(r'[*`]', '', heading).lower()
        slug = ''.join(c for c in heading if unicodedata.category(c)[0] in 'LNM' or c in ' -_')
        slug = slug.replace(' ', '-')
        number = counts.get(slug, 0)
        counts[slug] = number + 1
        result.add(slug + (f'-{number}' if number else ''))
    return result


def test_campaign_markdown_links_and_heading_structure():
    for path in CAMPAIGN.glob('*.md'):
        text = path.read_text()
        for target in re.findall(r'(?<!!)\[[^\]]+\]\(([^)]+)\)', text):
            if '://' in target:
                continue
            file, _, fragment = target.partition('#')
            destination = path.parent / file if file else path
            assert destination.is_file(), (path.name, target)
            if fragment:
                assert fragment in anchors(destination.read_text()), (path.name, target)
    text = (CAMPAIGN / 'COUNTRIES.md').read_text()
    assert re.findall(r'^# (.+)$', text, re.M)[1:] == list(NAMES)
    assert len(re.findall(r'^#### Облік у боті$', text, re.M)) == 202
    assert not re.search(r'^#{1,4} .+\n\S', text, re.M)


def test_general_rulebooks_retain_all_numeric_rules_and_tactics():
    uk = (CAMPAIGN / 'RULES_UK.md').read_text()
    en = (CAMPAIGN / 'RULES_EN.md').read_text()
    # Both rulebooks have 14 chapters, 5 WT bands and 8 land / 4 sea tactics.
    for text in (uk, en):
        assert len(re.findall(r'^## [IVX]+\.', text, re.M)) == 14
        assert len(re.findall(r'^#### ', text, re.M)) == 17
    # Protect whole rulebooks, including nonnumeric diplomacy/moderation rules.
    with (ROOT / 'tests/fixtures/1910_rulebooks_fidelity.csv').open() as stream:
        for row in csv.DictReader(stream):
            assert digest((CAMPAIGN / row['file']).read_text()) == row['sha256']


def test_reported_insurgent_unlimited_army_conflict_is_reproducible(tmp_path):
    """Characterize the existing discrepancy; do not silently fix campaign rules."""
    from bot.application.moves import MoveService
    from bot.config import BotConfig, resource_caps_to_dict
    from bot.database import Database, initialise_from_config

    config = BotConfig(bot_token='offline-test', **json.loads((ROOT / 'config.json').read_text()))
    database = Database(path=tmp_path / 'isolated.json', remote_mirror=None)
    initialise_from_config(config, database)
    before = database.snapshot()['countries']['Повстанці']
    assert before['resources']['divisions'] == 60 and before['resources']['steel'] == 30
    assert before['cap_exempt']['divisions'] == 0
    MoveService(database).progress(caps=resource_caps_to_dict(config.resource_caps), expected_move=1)
    after = database.snapshot()['countries']['Повстанці']
    assert after['resources']['divisions'] == 30 and after['cap_exempt']['divisions'] == 0
    question = (CAMPAIGN / 'OPEN_QUESTIONS.md').read_text()
    assert '60 regular soldiers / 30 steel / 0 exempt soldiers' in question
    assert 'insurgents-spirit-01' in question
