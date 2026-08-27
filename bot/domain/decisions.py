from __future__ import annotations

import operator
import re
from typing import Any, Mapping, Optional

from .resources import apply_resource_change, resource_value

_OPERATORS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq, "!=": operator.ne}
_EXPRESSION = re.compile(r"^(.+?)\s*(>=|<=|==|!=|>|<)\s*(.+)$")
_WAR = re.compile(r"^at\s+war(?:\s+with\s+(.+))?$", re.IGNORECASE)


def condition_key(token: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_\s-]", "", token.lower()).replace("-", " ")
    return re.sub(r"\s+", "_", cleaned).strip("_")


def conditions(value: Any) -> list[str]:
    entries = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [str(entry).strip() for entry in entries if entry is not None and str(entry).strip()]


def match_country(state: Mapping[str, Any], name: str) -> Optional[str]:
    countries = state.get("countries", {})
    for candidate in countries:
        if str(candidate).casefold() == str(name).casefold():
            return candidate
    return None


def country_at_war(state: Mapping[str, Any], country: str, opponent: Optional[str] = None) -> bool:
    country = match_country(state, country) or ""
    opponent = match_country(state, opponent) if opponent else None
    if not country:
        return False
    for war in state.get("wars", {}).values():
        if war.get("ended_at") is not None:
            continue
        participants = [str(item) for item in war.get("countries", [])]
        if country in participants and (opponent is None or opponent in participants):
            return True
    return False


def _named_value(values: Mapping[str, Any], name: str) -> Optional[float]:
    normalized = condition_key(name)
    for key, value in values.items():
        if condition_key(str(key)) == normalized:
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    return None


def operand(token: str, state: Mapping[str, Any], country: str) -> Optional[float]:
    raw = token.strip()
    try:
        return float(raw)
    except ValueError:
        pass
    global_match = re.match(r"^global[\s.-]+(.+)$", raw, re.IGNORECASE)
    if global_match:
        return _named_value(state.get("global_variables", {}), global_match.group(1))
    target = country
    resource = raw
    if "." in raw:
        target, resource = raw.split(".", 1)
        target = match_country(state, target.strip()) or ""
    info = state.get("countries", {}).get(target, {})
    for values in (info.get("resources", {}), info.get("extra_resources", {})):
        found = _named_value(values, resource)
        if found is not None:
            return found
    return None


def condition_passes(condition: str, state: Mapping[str, Any], country: str) -> bool:
    war = _WAR.match(condition.strip())
    if war:
        return country_at_war(state, country, war.group(1).strip() if war.group(1) else None)
    expression = _EXPRESSION.match(condition.strip())
    if not expression:
        return False
    left, operation, right = expression.groups()
    left_value, right_value = operand(left, state, country), operand(right, state, country)
    return left_value is not None and right_value is not None and _OPERATORS[operation](left_value, right_value)


def condition_failures(decision: Mapping[str, Any], state: Mapping[str, Any], country: str) -> tuple[bool, bool]:
    local_failed = foreign_failed = False
    for entry in conditions(decision.get("conditions")):
        if condition_passes(entry, state, country):
            continue
        expression = _EXPRESSION.match(entry)
        foreign = False
        if expression:
            for token in (expression.group(1), expression.group(3)):
                if "." in token and token.split(".", 1)[0].strip().casefold() != "global":
                    target = match_country(state, token.split(".", 1)[0].strip())
                    foreign = foreign or bool(target and target != country)
        foreign_failed = foreign_failed or foreign
        local_failed = local_failed or not foreign
    return local_failed, foreign_failed


def conditions_pass(decision: Mapping[str, Any], state: Mapping[str, Any], country: str) -> bool:
    return not any(condition_failures(decision, state, country))


def country_changes(raw: Any) -> dict[str, dict[str, int]]:
    if not isinstance(raw, Mapping):
        return {}
    result = {}
    for country, values in raw.items():
        if not isinstance(values, Mapping):
            continue
        parsed = {}
        for resource, delta in values.items():
            try:
                parsed[str(resource)] = int(delta)
            except (TypeError, ValueError):
                continue
        if parsed:
            result[str(country)] = parsed
    return result


def projection_has_negative(state: Mapping[str, Any], country: str, decision: Mapping[str, Any]) -> bool:
    changes = {country: dict(decision.get("resource_changes", {}))}
    for target, values in country_changes(decision.get("country_resource_changes")).items():
        combined = changes.setdefault(target, {})
        for resource, delta in values.items():
            combined[resource] = int(combined.get(resource, 0)) + delta
    for target, values in changes.items():
        info = state.get("countries", {}).get(target, {})
        if any(resource_value(info, resource) + int(delta) < 0 for resource, delta in values.items()):
            return True
    return False


def apply_decision(state: dict[str, Any], country: str, decision: Mapping[str, Any]) -> None:
    for resource, delta in decision.get("resource_changes", {}).items():
        apply_resource_change(state["countries"][country], resource, int(delta))
    for target, values in country_changes(decision.get("country_resource_changes")).items():
        if target not in state["countries"]:
            continue
        for resource, delta in values.items():
            apply_resource_change(state["countries"][target], resource, delta)
    globals_map = state.setdefault("global_variables", {})
    for name, delta in decision.get("global_changes", {}).items():
        globals_map[name] = int(globals_map.get(name, 0)) + int(delta)
