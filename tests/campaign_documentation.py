"""Read-only rendering of configured Decision accounting for the canonical dossier.

This supplements complete source prose; it must never generate or replace rules.
"""
from html import unescape
import re

from bot.config import BotConfig
from bot.domain.effects import _legacy_operations
from bot.i18n import I18nManager
from bot.player_presentation import player_condition_text, player_effects_html


def accounting_context(payload):
    bundle = payload['campaign_bootstrap']
    state = {**bundle, 'countries': {c['name']: c for c in bundle['countries']},
             'global_variables': {'tension': 0, 'move_number': 1}}
    tr = I18nManager(BotConfig(bot_token='offline-test', **payload)).get_translator('uk')
    return state, tr


def decision_accounting(definition, country, state, tr):
    """All configured conditions, outcomes, recipients, targets and use limits."""
    allowed = {'id', 'revision', 'number', 'name', 'description', 'manual_action',
               'max_uses', 'enabled', 'conditions', 'effects', 'approval_stages',
               'player_branch', 'target_slots', 'resolution_effects',
               'country_resource_changes', 'resource_changes', 'global_changes'}
    assert not set(definition) - allowed, 'New fields need documentation review'
    assert definition['enabled']
    lines = ['#### Облік у боті', '']
    limit = definition['max_uses']
    lines.append('Ліміт: ' + (f'{limit} використання за гру.' if limit else 'необмежено, не більше одного вибору за хід.'))
    if definition['conditions']:
        lines += ['', 'Автоматичні умови (усі): ' + '; '.join(
            player_condition_text(c, country, state, tr) for c in definition['conditions']) + '.']
    else:
        lines += ['', 'Автоматичних умов вибору немає; людські умови з повного тексту зберігаються.']

    def effects(label, values):
        text = unescape(re.sub(r'</?(?:b|i|code)>', '', player_effects_html(values, country, state, tr)))
        lines.extend(['', label + (':\n\n' + text if text else ': немає автоматичних змін.')])

    effects('Автоматично при використанні', [*_legacy_operations(definition), *definition['effects']])
    for slot in definition.get('target_slots', []):
        assert set(slot) <= {'kind', 'bindings', 'min', 'max', 'allow_self'}
        lines += ['', f"Відкладений вибір цілі: {slot['min']}–{slot['max']} країн; "
                  + ('власну країну можна обрати.' if slot['allow_self'] else 'власну країну обирати не можна.')]
    for option in definition.get('player_branch', {}).get('options', []):
        effects('Вибір гравця — ' + option['label']['uk'], option['effects'])
    for stage in definition.get('approval_stages', []):
        approver = stage.get('country', 'один SysAdmin (Адмінське схвалення)')
        effects('Після схвалення — ' + approver, stage['accept_effects'])
        effects('При відмові — ' + approver, stage['decline_effects'])
    if 'resolution_effects' in definition:
        effects('Після підтвердження цілі', definition['resolution_effects'])
    if any(definition.get(k) for k in ('target_slots', 'player_branch', 'approval_stages')):
        lines += ['', 'Ціль/вибір/схвалення доступні на наступному ході після використання; '
                  'відмова не повертає використане рішення. Негайні ефекти вище не повторюються.']
    for trigger in state['trigger_definitions'].values():
        source = trigger['source']
        if source.get('decision_id') == definition['id']:
            lines += ['', f"Через {trigger['delay_moves']} ходи після рішення, якщо " + '; '.join(
                player_condition_text(c, country, state, tr) for c in trigger['conditions']) + ':']
            effects('Відкладений автоматичний наслідок', trigger['action']['effects'])
    return '\n'.join(lines)
