from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from ..database import Database
from ..domain.moves import current_move
from ..domain.ownership import player_controls_country
from ..domain.state_changes import condition_failures, projection_has_negative


@dataclass(frozen=True)
class DecisionResult:
    status: str
    country: str
    number: int | None = None


class DecisionWarService:
    def __init__(self, database: Database, *, clock: Callable[[], float] = time.time) -> None:
        self._database = database
        self._clock = clock

    def select_decision(self, *, country: str, number: int | None) -> DecisionResult:
        return self._select_decision(
            country=country, number=number, actor_user_id=None, toggle=False
        )

    def toggle_decision_for_player(
        self, *, actor_user_id: int, country: str, number: int
    ) -> DecisionResult:
        return self._select_decision(
            country=country, number=number, actor_user_id=actor_user_id, toggle=True
        )

    def _select_decision(
        self, *, country: str, number: int | None, actor_user_id: int | None,
        toggle: bool,
    ) -> DecisionResult:
        result: DecisionResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if actor_user_id is not None and not player_controls_country(
                state, actor_user_id, country
            ):
                result = DecisionResult("unauthorized", country, number)
                return
            choices = state.setdefault("control_decision_choices", {})
            if toggle and number is not None:
                selection = choices.get(country)
                if (
                    isinstance(selection, dict)
                    and _integer(selection.get("move"), -1) == current_move(state)
                    and _integer(selection.get("number"), -1) == number
                ):
                    choices.pop(country, None)
                    result = DecisionResult("cleared", country, number)
                    return
            if number is None:
                choices.pop(country, None)
                result = DecisionResult("cleared", country)
                return
            decision = next((entry for entry in state.setdefault("control_decisions", {}).get(country, []) if _integer(entry.get("number"), -1) == number), None)
            if not decision:
                result = DecisionResult("not_found", country, number)
                return
            if decision.get("enabled", True) is False:
                result = DecisionResult("disabled", country, number)
                return
            local_failed, _ = condition_failures(decision, state, country)
            if local_failed or projection_has_negative(state, country, decision):
                result = DecisionResult("conditions_not_met", country, number)
                return
            count = _usage_count(state.get("control_decision_history", {}).get(country, {}), number)
            maximum = _integer(decision.get("max_uses"), 1)
            if maximum > 0 and count >= maximum:
                result = DecisionResult("already_used", country, number)
                return
            choices[country] = {"number": number, "move": current_move(state)}
            result = DecisionResult("saved", country, number)

        self._database.commit(mutate)
        assert result is not None
        return result

    def start_war(self, country_a: str, country_b: str, *, actor_id: int | None = None, include_decisions: bool = False) -> dict[str, Any]:
        return self._set_war(country_a, country_b, active=True, actor_id=actor_id, include_decisions=include_decisions)

    def end_war(
        self, country_a: str, country_b: str, *, actor_id: int | None = None,
        reason: str | None = None, metadata: dict[str, Any] | None = None,
        include_decisions: bool = False,
    ) -> dict[str, Any] | None:
        return self._set_war(country_a, country_b, active=False, actor_id=actor_id, reason=reason, metadata=metadata, include_decisions=include_decisions)

    def _set_war(self, country_a: str, country_b: str, *, active: bool, actor_id: int | None, reason: str | None = None, metadata: dict[str, Any] | None = None, include_decisions: bool = False):
        result: dict[str, Any] = {}
        key = "|".join(sorted([country_a.strip(), country_b.strip()]))

        def mutate(state: dict[str, Any]) -> None:
            wars = state.setdefault("wars", {})
            if active:
                existing = wars.get(key)
                if existing and existing.get("ended_at") is None:
                    result.update(existing)
                    result.setdefault("key", key)
                    return
                markers = _markers(state, country_a, country_b) if include_decisions else {}
                entry = {"countries": sorted([country_a, country_b]), "started_at": self._clock(), "ended_at": None, "started_by": actor_id, "ended_by": None, "start_decisions": markers, "end_decisions": {}, "end_reason": None, "end_metadata": {}}
                wars[key] = entry
            else:
                entry = wars.get(key)
                if not entry:
                    return
                if entry.get("ended_at") is None:
                    entry["ended_at"] = self._clock()
                entry["ended_by"] = actor_id if actor_id is not None else entry.get("ended_by")
                entry["end_decisions"] = _markers(state, country_a, country_b) if include_decisions else {}
                entry["end_reason"] = reason or entry.get("end_reason")
                if metadata is not None:
                    entry["end_metadata"] = dict(metadata)
            result.update(entry)
            result["key"] = key

        self._database.commit(mutate)
        return result or None


def _markers(state: dict[str, Any], *countries: str) -> dict[str, dict[str, int]]:
    choices = state.get("control_decision_choices", {})
    return {country: {key: int(value) for key, value in choices[country].items() if key in {"number", "move"}} for country in countries if isinstance(choices.get(country), dict) and "number" in choices[country]}


def _usage_count(value: Any, number: int) -> int:
    if isinstance(value, dict):
        return _integer(value.get(number, value.get(str(number))), 0)
    if isinstance(value, list):
        return sum(_integer(item, -1) == number for item in value)
    return 0


def _integer(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
