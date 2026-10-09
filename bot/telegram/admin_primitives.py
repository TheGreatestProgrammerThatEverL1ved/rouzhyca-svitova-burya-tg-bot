"""Text authoring and presentation for validated Phase 2 primitives."""
from __future__ import annotations

from ..campaign_localization import campaign_text

import json
import re
from html import escape
from typing import Any, Mapping

from ..domain.effects import normalize_effects
from ..domain.decision_branches import normalize_player_branch_effects
from ..domain.structured_conditions import normalize_conditions
from ..i18n import Translator
from ..domain.spirits import SpiritError, spirit_from_state


def parse_conditions(
    text: str, *, global_only: bool = False
) -> list[str | dict[str, Any]]:
    raw = text.strip()
    if raw.casefold() in {"none", "clear"}:
        return []
    if raw.lower().startswith("tree:"):
        try:
            tree = json.loads(raw[5:].strip())
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid tree JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc
        return normalize_conditions(tree, global_only=global_only)
    return normalize_conditions(
        [entry.strip() for entry in re.split(r"[,\n]+", raw) if entry.strip()],
        global_only=global_only,
    )


_ASSIGNMENT = re.compile(r"^set\s+(.+?)\s*=\s*([+-]?\d+)\s*$", re.IGNORECASE)
_ADDITION = re.compile(r"^add\s+(.+?)\s*:\s*([+-]?\d+)\s*$", re.IGNORECASE)


def parse_assignments(text: str) -> list[dict[str, Any]]:
    """Parse exact assignments or a validated typed bundle; colons remain deltas."""
    if text.strip().casefold() in {"none", "clear"}:
        return []
    if text.strip().lower().startswith("effects:"):
        try:
            return normalize_effects(json.loads(text.strip()[8:].strip()))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid effects JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc
    result = []
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _ASSIGNMENT.fullmatch(line.strip())
        if not match:
            raise ValueError(
                "Use set resource=number or set Country.resource=number, one per line"
            )
        destination, value = match.groups()
        if destination.lower().startswith("exempt "):
            result.append({"type": "set_cap_exempt", "target": "acting",
                           "resource": destination[7:].strip(), "value": int(value)})
            continue
        if "." in destination:
            country, resource = (part.strip() for part in destination.split(".", 1))
            target: str | dict[str, str] = {"fixed": country}
        else:
            resource = destination.strip()
            target = "acting"
        result.append(
            {"type": "set_resource", "target": target,
             "resource": resource, "value": int(value)}
        )
    return normalize_effects(result)


def parse_branch_effects(text: str, *, allow_country_bindings: bool = False) -> list[dict[str, Any]]:
    """Use the Phase 2 typed operations with short add/set authoring syntax."""
    if text.strip().casefold() in {"none", "clear"} or text.strip().lower().startswith("effects:"):
        return normalize_player_branch_effects(parse_assignments(text),
                                               allow_country_bindings=allow_country_bindings)
    operations = []
    for line in text.splitlines():
        if not line.strip():
            continue
        addition = _ADDITION.fullmatch(line.strip())
        if addition:
            destination, value = addition.groups()
            if destination.startswith("global."):
                operations.append({"type": "add_global", "name": destination[7:].strip(),
                                   "value": int(value)})
                continue
            kind = "add_resource"
        else:
            assignment = _ASSIGNMENT.fullmatch(line.strip())
            if not assignment:
                raise ValueError("Use add money:-5, add global.tension:2, set money=0, or effects: JSON")
            destination, value = assignment.groups()
            kind = "set_resource"
        if "." in destination:
            country, resource = (part.strip() for part in destination.split(".", 1))
            target: str | dict[str, str] = {"fixed": country}
        elif destination.lower().startswith("exempt "):
            target, resource = "acting", destination[7:].strip()
            kind = "add_cap_exempt" if kind == "add_resource" else "set_cap_exempt"
        else:
            target, resource = "acting", destination.strip()
        operations.append({"type": kind, "target": target,
                           "resource": resource, "value": int(value)})
    return normalize_player_branch_effects(operations,
                                           allow_country_bindings=allow_country_bindings)


def _label(translate: Translator | None, key: str, default: str) -> str:
    return translate("admin_primitives", key, default=default) if translate else default


def spirit_names(snapshot: Mapping[str, Any]) -> dict[str, str]:
    records = snapshot.get("spirits", {})
    if not isinstance(records, Mapping):
        return {}
    result = {}
    for spirit_id in records:
        if not isinstance(spirit_id, str):
            continue
        try:
            result[spirit_id] = spirit_from_state(snapshot, spirit_id)["name"]
        except SpiritError:
            continue
    return result


def _spirit_name(spirit_id: str, names: Mapping[str, str] | None,
                 translate: Translator | None) -> str:
    label = names.get(spirit_id) if names else None
    if label:
        return f"{campaign_text(label, translate)} [{spirit_id}]"
    return f"{_label(translate, 'spirit', 'Spirit ID')} [{spirit_id}]"


def _country(ref: Any, translate: Translator | None) -> str:
    if ref == "acting":
        return _label(translate, "acting", "acting country")
    if "fixed" in ref:
        return campaign_text(str(ref["fixed"]), translate)
    return _label(translate, "target_binding", "target [{name}]").replace(
        "{name}", ref["binding"]
    )


def _resource(ref: Any) -> str:
    return str(ref) if isinstance(ref, str) else f"[{ref['binding']}]"


def _operand(spec: Mapping[str, Any], translate: Translator | None) -> str:
    tag, value = next(iter(spec.items()))
    if tag == "number":
        return str(value)
    if tag == "global":
        return f"global.{value}"
    if tag == "move":
        return _label(translate, f"move_{value}", value.replace("_", " ") + " move")
    return f"{_country(value['country'], translate)}.{_resource(value['name'])}"


def render_condition(
    condition: str | Mapping[str, Any], translate: Translator | None = None,
    names: Mapping[str, str] | None = None,
) -> str:
    if isinstance(condition, str):
        return condition
    tag, value = next(iter(condition.items()))
    if tag in {"all", "any"}:
        conjunction = "and" if tag == "all" else "or"
        joiner = f" {_label(translate, conjunction, conjunction.upper())} "
        return "(" + joiner.join(render_condition(child, translate, names) for child in value) + ")"
    if tag == "not":
        return _label(translate, "not", "NOT") + " " + render_condition(value, translate, names)
    if tag == "compare":
        return (
            f"{_operand(value['left'], translate)} {value['op']} "
            f"{_operand(value['right'], translate)}"
        )
    if tag == "war":
        result = f"{_country(value['country'], translate)} {_label(translate, 'at_war', 'at war')}"
        if "with" in value:
            result += f" {_label(translate, 'with', 'with')} {_country(value['with'], translate)}"
        return result
    if tag == "spirit":
        return (f"{_spirit_name(value['id'], names, translate)} "
                f"{_label(translate, 'spirit_' + value['state'], 'is ' + value['state'])}")
    if tag == "war_duration":
        result = f"{_country(value['country'], translate)} {_label(translate, 'war_duration', 'war duration')}"
        if "with" in value:
            result += f" {_label(translate, 'with', 'with')} {_country(value['with'], translate)}"
        return f"{result} {value['op']} {value['moves']} {_label(translate, 'moves', 'moves')}"
    if tag == "completed_trade_count":
        result = f"{_country(value['country'], translate)} {_label(translate, 'completed_trades', 'completed trades')}"
        if "counterparty" in value:
            result += f" {_label(translate, 'with', 'with')} {_country(value['counterparty'], translate)}"
        if "type" in value:
            result += f" ({value['type']})"
        return f"{result} {value['op']} {value['value']}"
    country = _country(value["country"], translate)
    number = value.get("number")
    reference = f" #{number}" if number is not None else ""
    if value.get("definition_id"):
        reference += f" [{value['definition_id']}]"
    test = value["test"]
    if test in {"count", "total_count"}:
        return f"{country}{reference} {_label(translate, 'uses', 'uses')} {value['op']} {value['value']}"
    if test == "used_in_move":
        return (
            f"{country}{reference} {_label(translate, 'used_in', 'used in')} "
            f"{_operand(value['move'], translate)}"
        )
    return f"{country}{reference} {_label(translate, test, test.replace('_', ' '))}"


def render_conditions_html(conditions: Any, translate: Translator | None = None,
                           names: Mapping[str, str] | None = None) -> str:
    return "\n".join(
        f"• <code>{escape(render_condition(item, translate, names))}</code>"
        for item in conditions
    )


def _effect_labels(effects: Any, translate: Translator | None,
                   names: Mapping[str, str] | None = None) -> list[str]:
    lines = []
    for item in effects:
        if item["type"] == "set_country_flag":
            status = _label(translate, "trade_open" if item["value"] else "trade_blocked",
                            "allowed" if item["value"] else "blocked")
            lines.append(f"{_country(item['target'], translate)}: "
                         f"{_label(translate, 'trade_access', 'trade access')} {status}")
            continue
        if item["type"] in {"activate_spirit", "deactivate_spirit"}:
            verb = "Activate Spirit" if item["type"] == "activate_spirit" else "Deactivate Spirit"
            lines.append(f"{_label(translate, item['type'], verb)} "
                         f"{_spirit_name(item['spirit_id'], names, translate)}")
            continue
        if item["type"] == "add_global":
            label = f"global.{item['name']}"
        else:
            label = f"{_country(item['target'], translate)}.{_resource(item['resource'])}"
        if item["type"] in {"add_cap_exempt", "set_cap_exempt"}:
            label += " (" + _label(translate, "cap_exempt", "cap-exempt") + ")"
        verb = "set" if item["type"] in {"set_resource", "set_cap_exempt"} else "add"
        action = _label(translate, verb, verb)
        line = f"{action} {label} = {item['value']}"
        if item.get("clamp_at_zero"):
            line += " (" + _label(translate, "clamp_at_zero", "stops at zero") + ")"
        lines.append(line)
    return lines


def render_effects_text(effects: Any, translate: Translator | None = None,
                        names: Mapping[str, str] | None = None) -> str:
    return ", ".join(_effect_labels(effects, translate, names))


def render_effects_html(effects: Any, translate: Translator | None = None,
                        names: Mapping[str, str] | None = None) -> str:
    return "\n".join(f"• <code>{escape(line)}</code>" for line in _effect_labels(effects, translate, names))
