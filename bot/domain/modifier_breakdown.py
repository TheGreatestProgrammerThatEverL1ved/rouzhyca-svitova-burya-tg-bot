"""Read-only explanation of existing modifier resolution, without predicate operands."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Mapping

from .campaign_modifiers import (
    PURCHASE_MODIFIER_KEYS, SUPPORTED_MODIFIER_KEYS, _modifier_models,
    _resolve_effective_modifiers_from_models, _static_base, modifier_targets_country,
    resolve_effective_modifiers, resolve_purchase_modifier,
)
from .pricing import pricing_number
from .spirits import spirit_from_state
from .state_changes import conditions_pass, match_country, strict_conditions_pass
from .structured_conditions import EvaluationContext


@dataclass(frozen=True)
class ModifierContributor:
    source: str
    name: str | None
    multiplier: float | Fraction | None
    status: str


@dataclass(frozen=True)
class ModifierBreakdown:
    key: str
    base: float | Fraction | None
    base_source: str
    contributors: tuple[ModifierContributor, ...]
    effective: float | Fraction | None
    production: float | None
    happiness: int


def assess_modifier_breakdown(state: Mapping[str, Any], country: str) -> tuple[ModifierBreakdown, ...]:
    resolved = match_country(state, country)
    if resolved is None:
        return ()
    record = state['countries'][resolved]
    static = record.get('modifiers', {})
    raw_definitions = state.get('campaign_modifiers', [])
    definitions = raw_definitions if isinstance(raw_definitions, list) else []
    models = _modifier_models(definitions)
    try:
        effective_values = resolve_effective_modifiers(state, resolved)
        production_values = _resolve_effective_modifiers_from_models(
            state, resolved, static, models, for_production=True)
    except (ValueError, TypeError, OverflowError):
        effective_values = production_values = {}
    result = []
    for key in SUPPORTED_MODIFIER_KEYS:
        entries = []
        key_definitions = [raw for raw in definitions
                           if isinstance(raw, Mapping) and raw.get('modifier_key') == key]
        key_models = (_modifier_models(key_definitions) if key in PURCHASE_MODIFIER_KEYS else
                      [model for model in models if model.modifier_key == key])
        for model in sorted(key_models, key=lambda item: item.id):
            # Foreign-target definitions have no player-visible name or factor.
            if not modifier_targets_country(model, state, resolved):
                status = ('invalid' if all(match_country(state, name) is None
                                          for name in model.target_countries) else 'wrong_target')
                entries.append(ModifierContributor('campaign', None, None, status))
                continue
            status = 'active'
            if not model.enabled:
                status = 'disabled'
            else:
                try:
                    if not conditions_pass(model.to_dict(), state, resolved):
                        status = 'conditions'
                        # Legacy conditions fail closed on missing operands. Use
                        # the strict evaluator only to classify that failure.
                        context = EvaluationContext(
                            resolved, int(state.get('global_variables', {}).get('move_number', 1)))
                        strict_conditions_pass(model.to_dict(), state, context)
                except (ValueError, TypeError, OverflowError):
                    status = 'invalid'
            if status == 'active' and key == 'factory_production':
                # Ask the production resolver whether this factor is a copy of
                # its core bonus. Do not maintain a second happiness grammar.
                isolated = {**state, 'spirits': {}}
                factor = _resolve_effective_modifiers_from_models(
                    isolated, resolved, {}, [model], for_production=True)[key]
                if factor != model.multiplier:
                    status = 'core_duplicate'
            entries.append(ModifierContributor('campaign', model.name, model.multiplier, status))
        valid_ids = {model.id for model in key_models}
        for raw in key_definitions:
            if str(raw.get('id') or '').strip() not in valid_ids:
                entries.append(ModifierContributor('campaign', None, None, 'invalid'))
        spirits = state.get('spirits', {})
        if isinstance(spirits, Mapping):
            for ident in sorted(ident for ident in spirits if isinstance(ident, str)):
                raw = spirits[ident]
                if not isinstance(raw, Mapping) or raw.get('country') != resolved:
                    continue
                modifiers = raw.get('modifiers', {})
                if isinstance(modifiers, Mapping) and key not in modifiers:
                    continue
                try:
                    spirit = spirit_from_state(state, ident)
                    entries.append(ModifierContributor('spirit', spirit['name'], spirit['modifiers'][key],
                                                       'active' if spirit['active'] else 'disabled'))
                except (ValueError, TypeError, KeyError):
                    entries.append(ModifierContributor('spirit', None, None, 'invalid'))
        base_source = 'base'
        if key == 'factory_production' and isinstance(static, Mapping) and 'income_multiplier' in static:
            base_source = 'base_canonical' if key in static else 'base_alias'
        base = _static_base(static, key)
        effective = production = None
        if key in PURCHASE_MODIFIER_KEYS:
            try:
                base = pricing_number(static.get(key, 1.0))
            except (ValueError, TypeError, AttributeError):
                base = None
            try:
                effective = resolve_purchase_modifier(state, resolved, key)
            except (ValueError, TypeError, OverflowError):
                pass
        else:
            # A broken reference can reject the entire authoritative resolution.
            # Never advertise a partial product as an executable effective value.
            effective = effective_values.get(key)
            production = production_values.get(key)
        happiness = 2 if key == 'factory_production' and record.get('resources', {}).get('happiness') == 100 else 1
        result.append(ModifierBreakdown(key, base, base_source, tuple(entries), effective, production, happiness))
    return tuple(result)
