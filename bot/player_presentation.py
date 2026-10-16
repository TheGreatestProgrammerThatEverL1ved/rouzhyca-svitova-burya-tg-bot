"""Semantic campaign display; identifiers remain confined to authoring/state."""
from __future__ import annotations

from .campaign_localization import campaign_text

from html import escape
import re
from typing import Mapping

from .domain.effects import _legacy_operations
from .domain.manual_actions import recover_manual_action
from .domain.resolutions import localized
from .domain.state_changes import parse_condition_comparison, condition_key, match_country
from .utils import format_resource_label


def country_label(name, state, translate, *, flag=True):
    record = state.get('countries', {}).get(name, {})
    display = translate('countries', name, default=record.get('name', name))
    return f"{record.get('flag', '🏳️')} {display}" if flag else display


def global_label(name, translate):
    return translate('global_variables', name, default=name)


def manual_action_html(definition, language, translate):
    action = recover_manual_action(definition.get('manual_action'))
    if not action:
        return ''
    return (f"<b>{escape(translate('campaign_display', 'manual_heading', default='🟡 Manual action required'))}</b>\n"
            f"{escape(localized(action, language))}")


def manual_marker(definition):
    return ' 🟡' if recover_manual_action(definition.get('manual_action')) else ''


def spirit_status_label(active, translate=None):
    key = 'spirit_active' if active else 'spirit_inactive'
    default = '🟢 Active' if active else '⚪ Inactive'
    return translate('country_view', key, default=default) if translate else default


def _country_target(target, acting, bindings):
    if target == 'acting':
        return acting
    if isinstance(target, Mapping):
        if 'fixed' in target:
            return target['fixed']
        return bindings.get(target['binding'])
    return target


def _target_label(target, acting, state, translate, bindings):
    country = _country_target(target, acting, bindings)
    return (country_label(country, state, translate) if country else
            translate('campaign_display', 'selected_country', default='Selected country'))


def _signed(value):
    return f'+{value}' if value >= 0 else f'−{abs(value)}'


def player_effects_html(effects, acting, state, translate, resource_emojis=None, *, bindings=None,
                        outcomes=False):
    """Group human labels by recipient, preserving operation order within each group.

    Outcome receipts show actual deltas (including clamps), never requested rewards.
    """
    groups = {}
    bindings = bindings or {}
    unbound = {}
    for effect in effects or []:
        kind = effect['type']
        if kind in {'activate_spirit', 'deactivate_spirit'}:
            spirit = state.get('spirits', {}).get(effect['spirit_id'], {})
            heading = country_label(spirit.get('country', acting), state, translate)
            label = campaign_text(spirit.get('name'), translate) or translate('campaign_display', 'national_spirit', default='National Spirit')
            verb = translate('campaign_display', 'spirit_active' if kind == 'activate_spirit' else 'spirit_inactive',
                             default='Active' if kind == 'activate_spirit' else 'Inactive')
            if outcomes:
                before = translate('campaign_display', 'spirit_active' if effect['before'] else 'spirit_inactive',
                                   default='Active' if effect['before'] else 'Inactive')
                verb = f'{before} → {verb}'
            line = f'✨ {label}: {verb}'
        elif kind == 'add_global':
            heading = translate('campaign_display', 'global_heading', default='🌐 World')
            value = effect['after'] - effect['before'] if outcomes else effect['value']
            line = f"{global_label(effect['name'], translate)} {_signed(value)}"
        else:
            target = {'fixed': effect['country']} if outcomes else effect['target']
            heading = _target_label(target, acting, state, translate, bindings)
            if isinstance(target, Mapping) and "binding" in target and target["binding"] not in bindings:
                number = unbound.setdefault(target["binding"], len(unbound) + 1)
                heading = translate("campaign_display", "selected_country_numbered",
                                    default="Selected country {number}", number=number)
            if kind == 'set_country_flag':
                value = effect['after'] if outcomes else effect['value']
                line = translate('campaign_display', 'trade_allowed' if value else 'trade_blocked',
                                 default='🤝 Trade allowed' if value else '🤝 Trade blocked')
            else:
                resource = effect['resource']
                label = (format_resource_label(resource, resource_emojis, translator=translate)
                         if isinstance(resource, str) else
                         translate('campaign_display', 'selected_resource', default='Selected resource'))
                if kind in {'set_resource', 'set_cap_exempt'}:
                    value = effect['after'] if outcomes else effect['value']
                    change = translate('campaign_display', 'set_value', default='set to {value}', value=value)
                else:
                    value = effect['after'] - effect['before'] if outcomes else effect['value']
                    change = _signed(value)
                line = f'{label} {change}'
                if kind in {'add_cap_exempt', 'set_cap_exempt'}:
                    line += ' (' + translate('campaign_display', 'cap_exempt', default='cap-exempt') + ')'
                if effect.get('clamp_at_zero') and not outcomes:
                    line += ' (' + translate('campaign_display', 'stops_at_zero', default='stops at zero') + ')'
        groups.setdefault(heading, []).append(line)
    return '\n\n'.join(escape(heading) + '\n\n' + '\n'.join(escape(line) for line in lines)
                        for heading, lines in groups.items())


def decision_effects_html(definition, acting, state, translate, resource_emojis=None):
    return player_effects_html([*_legacy_operations(definition), *(definition.get('effects') or [])],
                               acting, state, translate, resource_emojis)


def player_condition_text(condition, acting, state, translate, resource_emojis=None):
    def tr(key, default):
        return translate('condition_display', key, default=default)

    def country(ref):
        return _target_label(ref, acting, state, translate, {})

    def operand(spec):
        tag, value = next(iter(spec.items()))
        if tag == 'number':
            return str(value)
        if tag == 'global':
            return global_label(value, translate)
        if tag == 'move':
            return tr('move_' + value, value.replace('_', ' ') + ' move')
        resource = (format_resource_label(value['name'], resource_emojis, translator=translate)
                    if isinstance(value['name'], str) else
                    translate('campaign_display', 'selected_resource', default='Selected resource'))
        return country(value['country']) + ' · ' + resource

    if isinstance(condition, str):
        comparison = parse_condition_comparison(condition)
        if not comparison:
            war = re.match(r'^at\s+war(?:\s+with\s+(.+))?$', condition.strip(), re.I)
            if war:
                return country('acting') + ' ' + tr('war', 'at war') + (
                    ' ' + tr('with', 'with') + ' ' + country({'fixed': war[1]}) if war[1] else '')
            return condition
        def legacy(token):
            token = token.strip()
            try:
                float(token)
                return token
            except ValueError:
                pass
            global_match = re.match(r'^global[\s.-]+(.+)$', token, re.I)
            if global_match:
                key = next((k for k in state.get('global_variables', {}) if condition_key(k) == condition_key(global_match[1])), global_match[1])
                return global_label(key, translate)
            target, resource = (token.split('.', 1) if '.' in token else (acting, token))
            target = match_country(state, target.strip()) or target.strip()
            record = state.get('countries', {}).get(target, {})
            key = next((k for k in {**record.get('resources', {}), **record.get('extra_resources', {})}
                        if condition_key(k) == condition_key(resource)), resource)
            return country({'fixed': target}) + ' · ' + format_resource_label(key, resource_emojis, translator=translate)
        left, op, right = comparison
        return f'{legacy(left)} {op} {legacy(right)}'
    tag, value = next(iter(condition.items()))
    if tag in {'all', 'any'}:
        joiner = ' ' + tr('and' if tag == 'all' else 'or', 'AND' if tag == 'all' else 'OR') + ' '
        return '(' + joiner.join(player_condition_text(c, acting, state, translate, resource_emojis) for c in value) + ')'
    if tag == 'not':
        return tr('not', 'NOT') + ' ' + player_condition_text(value, acting, state, translate, resource_emojis)
    if tag == 'compare':
        return f"{operand(value['left'])} {value['op']} {operand(value['right'])}"
    if tag == 'spirit':
        spirit = state.get('spirits', {}).get(value['id'], {})
        return (campaign_text(spirit.get('name'), translate) or tr('national_spirit', 'National Spirit')) + ' ' + tr('spirit_' + value['state'], value['state'])
    label = country(value['country'])
    if tag in {'war', 'war_duration', 'completed_trade_count'}:
        label += ' ' + tr(tag, {'war': 'at war', 'war_duration': 'war duration', 'completed_trade_count': 'completed trades'}[tag])
        other = value.get('with', value.get('counterparty'))
        if other:
            label += ' ' + tr('with', 'with') + ' ' + country(other)
        if tag == 'war':
            return label
        if value.get('type'):
            label += ' (' + translate('trade_summary', 'type_' + value['type'], default=value['type']) + ')'
        return f"{label} {value['op']} {value.get('moves', value.get('value'))}" + (' ' + tr('moves', 'moves') if tag == 'war_duration' else '')
    number = value.get('number')
    if number is None and value.get('definition_id'):
        definition = next((d for entries in state.get('control_decisions', {}).values() for d in entries
                           if d.get('id') == value['definition_id']), {})
        number = definition.get('number')
    label += ' · ' + tr('decision', 'Decision') + (f' #{number}' if number is not None else '')
    test = value['test']
    if test in {'count', 'total_count'}:
        return f"{label} {tr('uses', 'uses')} {value['op']} {value['value']}"
    if test == 'used_in_move':
        return label + ' ' + tr('used_in', 'used in') + ' ' + operand(value['move'])
    return label + ' ' + tr(test, test.replace('_', ' '))


def player_conditions_html(conditions, acting, state, translate, resource_emojis=None):
    if not conditions:
        return ""
    text = "; ".join(player_condition_text(c, acting, state, translate, resource_emojis)
                     for c in conditions)
    return escape(translate("control_decisions", "conditions_line", default="Conditions: {conditions}",
                            conditions=text))


def decision_followups_html(definition, acting, state, translate, resource_emojis=None, *, language='uk'):
    lines = []
    for trigger in state.get("trigger_definitions", {}).values():
        source = trigger.get("source", {})
        if (not trigger.get("enabled", True) or source.get("kind") != "decision_used"
                or source.get("country") != acting or source.get("decision_id") != definition.get("id")):
            continue
        lines.append(escape(translate("campaign_display", "delayed_heading", default="After {moves} moves:",
                                      moves=trigger.get("delay_moves", 0))))
        if trigger.get("conditions"):
            conditions = ", ".join(player_condition_text(c, acting, state, translate, resource_emojis)
                                   for c in trigger["conditions"])
            lines.append(escape(translate("control_decisions", "conditions_line", default="Conditions: {conditions}",
                                          conditions=conditions)))
        action = trigger["action"]
        if action["kind"] == "effects":
            lines.append(player_effects_html(action["effects"], acting, state, translate, resource_emojis))
        else:
            lines.append(escape(translate("resolution", "definition_heading", default="Choice available next move after this Decision is consumed:")))
            for stage in action["stages"]:
                for option in stage["options"]:
                    lines.append(f"<b>{escape(localized(option['label'], language))}</b>")
                    lines.append(player_conditions_html(option.get("conditions"), acting, state,
                                                        translate, resource_emojis))
                    lines.append(player_effects_html(option["effects"], acting, state, translate, resource_emojis))
    return "\n\n".join(lines)
