"""Validated, data-only predicates for decisions and campaign definitions.

``decision`` with ``definition_id`` refers to one stable Decision across edits;
without it, ``number`` retains the legacy visible-number history meaning.
``total_count`` omits ``number`` and counts every committed use for a country.
"""
from __future__ import annotations

import math
import operator
from copy import deepcopy
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping

from .decision_history import count, reference_exists, total_count, used, used_in_move
from .completed_trades import TRADE_TYPES, count_completed
from .resources import MILITARY_RESOURCES, total_military_strength
from .wars import NON_PLAYER_COUNTRY
from .wt_rules import global_values


MAX_DEPTH = 12
MAX_NODES = 128
_OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt,
        "<=": operator.le, "==": operator.eq, "!=": operator.ne}


class ConditionError(ValueError):
    pass


@dataclass(frozen=True)
class EvaluationContext:
    acting_country: str | None
    evaluation_move: int
    source_move: int | None = None
    source_occurrence_id: str | None = None
    target_bindings: Mapping[str, str] = field(default_factory=dict)
    resource_bindings: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.acting_country is not None and (not isinstance(self.acting_country, str) or not self.acting_country.strip()):
            raise ConditionError("acting_country must be a country name")
        if type(self.evaluation_move) is not int or self.evaluation_move < 1:
            raise ConditionError("evaluation_move must be a positive integer")
        if self.source_move is not None and (type(self.source_move) is not int or self.source_move < 1):
            raise ConditionError("source_move must be a positive integer")
        if self.source_occurrence_id is not None and (
            not isinstance(self.source_occurrence_id, str) or not self.source_occurrence_id.strip()
        ):
            raise ConditionError("source_occurrence_id must be an identifier")
        for name, values in (("target", self.target_bindings), ("resource", self.resource_bindings)):
            if not isinstance(values, Mapping) or any(
                not isinstance(key, str) or not key.strip() or not isinstance(value, str) or not value.strip()
                for key, value in values.items()
            ):
                raise ConditionError(f"invalid {name} bindings")
        object.__setattr__(self, "target_bindings", MappingProxyType(dict(self.target_bindings)))
        object.__setattr__(self, "resource_bindings", MappingProxyType(dict(self.resource_bindings)))


def _keys(value: Any, expected: set[str]) -> None:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ConditionError("invalid predicate fields")


def _name(value: Any) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ConditionError("invalid reference name")


def _country_ref(value: Any) -> None:
    if value == "acting":
        return
    if isinstance(value, Mapping) and len(value) == 1:
        tag, name = next(iter(value.items()))
        if tag in {"fixed", "binding"}:
            _name(name)
            return
    raise ConditionError("invalid country reference")


def _resource_name(value: Any) -> None:
    if isinstance(value, str):
        _name(value)
    elif isinstance(value, Mapping):
        _keys(value, {"binding"})
        _name(value["binding"])
    else:
        raise ConditionError("invalid resource reference")


def _number(value: Any) -> None:
    if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
        raise ConditionError("number must be finite")


def _operand(value: Any) -> None:
    if not isinstance(value, Mapping) or len(value) != 1:
        raise ConditionError("invalid operand")
    tag, data = next(iter(value.items()))
    if tag == "number":
        _number(data)
    elif tag == "global":
        _name(data)
    elif tag == "resource":
        _keys(data, {"country", "name"})
        _country_ref(data["country"])
        _resource_name(data["name"])
    elif tag == "move":
        if not isinstance(data, str) or data not in {"current", "source", "since_source"}:
            raise ConditionError("invalid move operand")
    else:
        raise ConditionError("unknown operand")


def validate_tree(tree: Any, *, global_only: bool = False) -> int:
    nodes = 0

    def visit(node: Any, depth: int) -> None:
        nonlocal nodes
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise ConditionError("predicate tree limit exceeded")
        if not isinstance(node, Mapping) or len(node) != 1:
            raise ConditionError("predicate must have one tag")
        tag, data = next(iter(node.items()))
        if tag in {"all", "any"}:
            if not isinstance(data, list) or not data:
                raise ConditionError("boolean node requires children")
            for child in data:
                visit(child, depth + 1)
        elif tag == "not":
            visit(data, depth + 1)
        elif tag == "compare":
            _keys(data, {"left", "op", "right"})
            if not isinstance(data["op"], str) or data["op"] not in _OPS:
                raise ConditionError("unsupported comparison")
            _operand(data["left"])
            _operand(data["right"])
            if global_only and any("resource" in operand for operand in (data["left"], data["right"])):
                raise ConditionError("country reference in global condition")
        elif tag == "war":
            if global_only:
                raise ConditionError("war reference in global condition")
            if not isinstance(data, Mapping) or set(data) not in ({"country"}, {"country", "with"}):
                raise ConditionError("invalid war predicate")
            _country_ref(data["country"])
            if "with" in data:
                _country_ref(data["with"])
        elif tag == "war_duration":
            if global_only:
                raise ConditionError("war duration in global condition")
            if not isinstance(data, Mapping) or set(data) not in (
                {"country", "op", "moves"}, {"country", "with", "op", "moves"}
            ):
                raise ConditionError("invalid war duration predicate")
            _country_ref(data["country"])
            if "with" in data:
                _country_ref(data["with"])
            if data["op"] not in _OPS or type(data["moves"]) is not int or data["moves"] < 1:
                raise ConditionError("invalid war duration comparison")
        elif tag == "spirit":
            _keys(data, {"id", "state"})
            _name(data["id"])
            if len(data["id"]) > 64:
                raise ConditionError("invalid Spirit id")
            if not isinstance(data["state"], str) or data["state"] not in {"active", "inactive"}:
                raise ConditionError("invalid Spirit state test")
        elif tag == "decision":
            if global_only:
                raise ConditionError("decision reference in global condition")
            if not isinstance(data, Mapping):
                raise ConditionError("invalid decision predicate")
            test = data.get("test")
            if test == "total_count":
                expected = {"country", "test", "op", "value"}
            else:
                expected = {"country", "number", "test"}
                if "definition_id" in data:
                    expected.add("definition_id")
            if test == "count":
                expected |= {"op", "value"}
            elif test == "used_in_move":
                expected |= {"move"}
            elif not isinstance(test, str) or test not in {"used", "not_used", "total_count"}:
                raise ConditionError("unknown decision test")
            _keys(data, expected)
            _country_ref(data["country"])
            if test != "total_count":
                if type(data["number"]) is not int or data["number"] < 1:
                    raise ConditionError("invalid decision number")
                if "definition_id" in data:
                    _name(data["definition_id"])
            if test in {"count", "total_count"}:
                if not isinstance(data["op"], str) or data["op"] not in _OPS or type(data["value"]) is not int or data["value"] < 0:
                    raise ConditionError("invalid decision count comparison")
            if test == "used_in_move":
                _operand(data["move"])
                if "move" not in data["move"] and "number" not in data["move"]:
                    raise ConditionError("history move must be a move or number")
                if data["move"].get("move") == "since_source":
                    raise ConditionError("history move must be absolute")
                if "number" in data["move"] and (
                    type(data["move"]["number"]) is not int or data["move"]["number"] < 1
                ):
                    raise ConditionError("history move must be a positive integer")
        elif tag == "completed_trade_count":
            if global_only:
                raise ConditionError("trade count in global condition")
            if not isinstance(data, Mapping) or not {"country", "op", "value"} <= set(data) \
                    or set(data) - {"country", "op", "value", "type", "counterparty"}:
                raise ConditionError("invalid completed-trade predicate")
            _country_ref(data["country"])
            if "counterparty" in data:
                _country_ref(data["counterparty"])
            if "type" in data and (not isinstance(data["type"], str) or data["type"] not in TRADE_TYPES):
                raise ConditionError("invalid trade type")
            if not isinstance(data["op"], str) or data["op"] not in _OPS \
                    or type(data["value"]) is not int or data["value"] < 0:
                raise ConditionError("invalid trade count comparison")
        else:
            raise ConditionError("unknown predicate tag")

    visit(tree, 1)
    return nodes


def resolve_country(ref: Any, state: Mapping[str, Any], context: EvaluationContext) -> tuple[str, bool]:
    _country_ref(ref)
    if ref == "acting":
        name = context.acting_country
    elif "fixed" in ref:
        name = ref["fixed"]
    else:
        binding = ref["binding"]
        if binding not in context.target_bindings:
            raise ConditionError(f"missing target binding: {binding}")
        name = context.target_bindings[binding]
    countries = state.get("countries", {})
    resolved = next((key for key in countries if str(key).casefold() == str(name).casefold()), None)
    if resolved is None:
        raise ConditionError(f"unknown country: {name}")
    return resolved, bool(context.acting_country and resolved.casefold() != context.acting_country.casefold())


def resolve_resource(name: Any, context: EvaluationContext) -> str:
    _resource_name(name)
    if isinstance(name, Mapping):
        binding = name["binding"]
        if binding not in context.resource_bindings:
            raise ConditionError(f"missing resource binding: {binding}")
        name = context.resource_bindings[binding]
    _name(name)
    return name


def _value(spec: Mapping[str, Any], state: Mapping[str, Any], context: EvaluationContext) -> tuple[int | float, bool]:
    tag, data = next(iter(spec.items()))
    foreign = False
    if tag == "number":
        value = data
    elif tag == "move":
        if data == "current":
            value = context.evaluation_move
        elif context.source_move is None:
            raise ConditionError("source move is required")
        else:
            value = context.source_move if data == "source" else context.evaluation_move - context.source_move
    elif tag == "global":
        values = global_values(state)
        if data not in values:
            raise ConditionError(f"unknown global value: {data}")
        value = values[data]
    else:
        country, foreign = resolve_country(data["country"], state, context)
        name = resolve_resource(data["name"], context)
        info = state["countries"][country]
        values = (info.get("resources", {}), info.get("extra_resources", {}))
        matches = [mapping[name] for mapping in values if name in mapping]
        if not matches:
            raise ConditionError(f"unknown resource: {country}.{name}")
        value = total_military_strength(info, name) if name in MILITARY_RESOURCES else matches[0]
    _number(value)
    return value, foreign


def evaluate_tree(tree: Mapping[str, Any], state: Mapping[str, Any], context: EvaluationContext,
                  *, selection: bool = False, global_only: bool = False) -> bool | None:
    """Return None only when selection depends on a valid foreign leaf."""
    validate_tree(tree, global_only=global_only)

    def visit(node: Mapping[str, Any]) -> bool | None:
        tag, data = next(iter(node.items()))
        if tag in {"all", "any"}:
            values = [visit(child) for child in data]
            if tag == "all":
                return False if False in values else None if None in values else True
            return True if True in values else None if None in values else False
        if tag == "not":
            value = visit(data)
            return None if value is None else not value
        if tag == "compare":
            left, left_foreign = _value(data["left"], state, context)
            right, right_foreign = _value(data["right"], state, context)
            result = _OPS[data["op"]](left, right)
            foreign = left_foreign or right_foreign
        elif tag == "war":
            country, foreign = resolve_country(data["country"], state, context)
            opponent = None
            if "with" in data:
                ref = data["with"]
                opponent = (NON_PLAYER_COUNTRY if isinstance(ref, Mapping)
                            and isinstance(ref.get("fixed"), str)
                            and ref["fixed"].casefold() == NON_PLAYER_COUNTRY.casefold()
                            else None)
                if opponent is None:
                    opponent, _ = resolve_country(ref, state, context)
            result = any(
                war.get("ended_at") is None and country in war.get("countries", [])
                and (opponent is None or opponent in war.get("countries", []))
                for war in state.get("wars", {}).values()
            )
        elif tag == "war_duration":
            country, foreign = resolve_country(data["country"], state, context)
            opponent = None
            if "with" in data:
                ref = data["with"]
                opponent = (NON_PLAYER_COUNTRY if isinstance(ref, Mapping)
                            and isinstance(ref.get("fixed"), str)
                            and ref["fixed"].casefold() == NON_PLAYER_COUNTRY.casefold()
                            else None)
                if opponent is None:
                    opponent, _ = resolve_country(ref, state, context)
            result = any(
                war.get("ended_at") is None and country in war.get("countries", [])
                and (opponent is None or opponent in war.get("countries", []))
                and type(war.get("started_move")) is int
                and war["started_move"] <= context.evaluation_move
                and _OPS[data["op"]](context.evaluation_move - war["started_move"] + 1,
                                      data["moves"])
                for war in state.get("wars", {}).values()
            )
        elif tag == "spirit":
            from .spirits import SpiritError, spirit_from_state
            try:
                spirit = spirit_from_state(state, data["id"])
            except SpiritError as exc:
                raise ConditionError(str(exc)) from exc
            result = spirit["active"] == (data["state"] == "active")
            foreign = False
        elif tag == "completed_trade_count":
            country, foreign = resolve_country(data["country"], state, context)
            counterparty = None
            if "counterparty" in data:
                counterparty, other_foreign = resolve_country(data["counterparty"], state, context)
                foreign |= other_foreign
            result = _OPS[data["op"]](count_completed(
                state, country, trade_type=data.get("type"), counterparty=counterparty,
            ), data["value"])
        else:
            country, foreign = resolve_country(data["country"], state, context)
            test = data["test"]
            if test == "total_count":
                result = _OPS[data["op"]](total_count(state, country), data["value"])
            else:
                number = data["number"]
                definition_id = data.get("definition_id")
                if not reference_exists(state, country, number, definition_id=definition_id):
                    raise ConditionError("unknown decision reference")
                if test == "count":
                    result = _OPS[data["op"]](
                        count(state, country, number, definition_id=definition_id), data["value"]
                    )
                elif test == "used":
                    result = used(state, country, number, definition_id=definition_id)
                elif test == "not_used":
                    result = not used(state, country, number, definition_id=definition_id)
                else:
                    move, move_foreign = _value(data["move"], state, context)
                    foreign |= move_foreign
                    if (type(move) is float and not move.is_integer()) or move < 1:
                        raise ConditionError("invalid history move")
                    result = used_in_move(
                        state, country, number, int(move), definition_id=definition_id
                    )
        return None if selection and foreign else result

    return visit(tree)


def has_foreign_dependency(tree: Mapping[str, Any], state: Mapping[str, Any],
                           context: EvaluationContext) -> bool:
    """Classify references without projecting or changing Boolean semantics.

    A mixed expression must be evaluated intact, even when a local branch makes
    selection's three-valued result definite. Bindings to the acting country
    remain local. This reads identities only, never private resource values.
    """
    validate_tree(tree)

    def visit(node: Mapping[str, Any]) -> bool:
        tag, data = next(iter(node.items()))
        if tag in {"all", "any"}:
            return any(visit(child) for child in data)
        if tag == "not":
            return visit(data)
        if tag == "compare":
            refs = [value["resource"]["country"] for value in (data["left"], data["right"])
                    if "resource" in value]
        elif tag == "spirit":
            from .spirits import SpiritError, spirit_from_state
            try:
                spirit = spirit_from_state(state, data["id"])
            except SpiritError as exc:
                raise ConditionError(str(exc)) from exc
            refs = [{"fixed": spirit["country"]}]
        else:
            refs = [data["country"]]
            refs.extend(data[key] for key in ("with", "counterparty") if key in data)
        return any(resolve_country(ref, state, context)[1] for ref in refs
                   if not (isinstance(ref, Mapping)
                           and str(ref.get("fixed", "")).casefold() == NON_PLAYER_COUNTRY.casefold()))

    return visit(tree)


def normalize_conditions(value: Any, *, global_only: bool = False,
                         validate_legacy: bool = True) -> list[str | dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, (str, Mapping)):
        entries = [value]
    elif isinstance(value, list):
        entries = value
    elif not validate_legacy:
        return []
    else:
        raise ConditionError("conditions must be a list or predicate tree")
    from .state_changes import condition_is_supported

    result: list[str | dict[str, Any]] = []
    total_nodes = 0
    for entry in entries:
        if entry is None and not validate_legacy:
            continue
        if not validate_legacy and not isinstance(entry, Mapping):
            entry = str(entry)
        if isinstance(entry, str):
            if not entry.strip() and not validate_legacy:
                continue
            if not entry.strip() or (validate_legacy and not condition_is_supported(entry, global_only=global_only)):
                raise ConditionError("unsupported condition")
            result.append(entry.strip())
        elif isinstance(entry, Mapping):
            total_nodes += validate_tree(entry, global_only=global_only)
            result.append(deepcopy(dict(entry)))
        else:
            raise ConditionError("invalid condition entry")
        if total_nodes > MAX_NODES:
            raise ConditionError("condition node limit exceeded")
    return result
