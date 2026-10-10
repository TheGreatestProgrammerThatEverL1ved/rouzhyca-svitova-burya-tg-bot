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
    timing = [r for r in approved if '; R3 refinement: ' in r['superseding_correction']]
    assert [(r['country'], r['heading'], r['superseding_correction']) for r in timing] == [
        ('Країни на бурю 1910', '# Країни на бурю 1910',
         'none; R3 refinement: foreign contribution timing')]
    # R3's accounting and timing introduction do not replace historical prose
    # or any of the seven earlier accepted source corrections.
    automation = [r for r in approved if '; R5.1 automation: ' in r['superseding_correction']]
    assert [(r['country'], r['heading']) for r in automation] == [
        ('Італія', '### 7. Італійський футуризм')]
    fleet = [r for r in approved if '; R5.2 user-confirmed one-time exchange: ' in r['superseding_correction']]
    assert [(r['country'], r['heading'], r['superseding_correction']) for r in fleet] == [
        ('Великобританія', '### 2. Реконструкція флоту',
         'none; R5.2 user-confirmed one-time exchange: britain-decision-02')]
    source_corrections = [{**r, 'superseding_correction':
                          r['superseding_correction'].split('; R3 user-confirmed eligibility condition: ')[0]
                          .split('; R3 refinement: ')[0]
                          .split('; R5.1 automation: ')[0]
                          .split('; R5.2 user-confirmed one-time exchange: ')[0]}
                         for r in approved]
    changed = [r for r in source_corrections if r['superseding_correction'] != 'none']
    assert len(changed) == 7
    earlier = [r for r in changed if r['superseding_correction'].startswith('474e4ed:')]
    assert len(earlier) == 5
    approved_corrections = {(r['country'], r['heading']): r['superseding_correction']
                            for r in changed if r not in earlier}
    assert approved_corrections == {
        ('Повстанці', '### «Мир-народам!»'):
            'user-approved after 525afc3: regular tradeable army; steel x999; manual factory ban retained',
        ('Румунія', '### 10. Чорноморський рейд'):
            'user-approved after 525afc3: target loses 25 ships; Romania receives none',
    }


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
    ('Повстанці', '### «Мир-народам!»', 'Ви не обмежені в кількості солдат.'),
    ('Румунія', '### 10. Чорноморський рейд', 'Виберіть країну, у якої вкрадете 25 кораблів.'),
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
