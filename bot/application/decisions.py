from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from ..database import Database
from ..config import BotConfig
from ..roles import role_ids_from_state
from ..domain.moves import current_move
from ..domain.decision_history import count as decision_use_count, legacy_definition_id
from ..domain.ownership import player_controls_country
from ..domain.state_changes import condition_failures, projection_failure, ProjectionFailure
from ..domain.effect_policy import EffectExecutionPolicy
from ..domain.decision_failures import DecisionFailureReason
from ..domain.wars import end_war as end_war_in_state, start_war as start_war_in_state


@dataclass(frozen=True)
class DecisionResult:
    status: str
    country: str
    number: int | None = None
    reason: DecisionFailureReason | None = None


class DecisionWarService:
    def __init__(self, database: Database, *, clock: Callable[[], float] = time.time) -> None:
        self._database = database
        self._clock = clock

    def delete_for_admin(self, *, country: str, expected: dict[str, Any],
                         actor_user_id: int, config: BotConfig) -> str:
        """Delete only the exact reviewed definition, inside the state transaction."""
        result = "stale"

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if actor_user_id not in role_ids_from_state("admin", config, state):
                result = "unauthorized"
                return
            entries = state.get("control_decisions", {}).get(country, [])
            current = next((entry for entry in entries
                            if entry.get("number") == expected.get("number")), None)
            if (not current or not expected.get("id")
                    or current.get("id") != expected["id"]
                    or current.get("revision") != expected.get("revision")
                    or current != expected):
                return
            entries.remove(current)
            choices = state.get("control_decision_choices", {})
            if choices.get(country, {}).get("number") == expected["number"]:
                choices.pop(country, None)
            result = "deleted"

        self._database.commit(mutate)
        return result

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
            local_failed, _ = condition_failures(decision, state, country, selection=True)
            if local_failed:
                result = DecisionResult("conditions_not_met", country, number,
                                        DecisionFailureReason.LOCAL_REQUIREMENTS)
                return
            payment_failure = projection_failure(
                state, country, decision, selection=True,
                policy=EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT,
            )
            if payment_failure:
                result = DecisionResult("conditions_not_met", country, number,
                    DecisionFailureReason.CONFIGURATION if payment_failure == ProjectionFailure.INVALID_ASSIGNMENT
                    else DecisionFailureReason.NONFINANCIAL_PAYMENT)
                return
            count = decision_use_count(state, country, number, definition_id=decision.get("id") or legacy_definition_id(country, number))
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
        include_decisions: bool = False, occurrence_id: str | None = None,
    ) -> dict[str, Any] | None:
        return self._set_war(
            country_a, country_b, active=False, actor_id=actor_id, reason=reason,
            metadata=metadata, include_decisions=include_decisions,
            occurrence_id=occurrence_id,
        )

    def _set_war(
        self, country_a: str, country_b: str, *, active: bool,
        actor_id: int | None, reason: str | None = None,
        metadata: dict[str, Any] | None = None,
        include_decisions: bool = False, occurrence_id: str | None = None,
    ) -> dict[str, Any] | None:
        result: dict[str, Any] = {}

        def mutate(state: dict[str, Any]) -> None:
            if active:
                markers = _markers(state, country_a, country_b) if include_decisions else {}
                entry = start_war_in_state(
                    state, country_a, country_b, timestamp=self._clock(),
                    actor_id=actor_id, markers=markers)
            else:
                markers = _markers(state, country_a, country_b) if include_decisions else {}
                entry = end_war_in_state(state, timestamp=self._clock(), war_key=occurrence_id,
                                         country_a=country_a, country_b=country_b,
                                         actor_id=actor_id, markers=markers,
                                         reason=reason, metadata=metadata)
                if entry is None:
                    return
            result.update(entry)

        self._database.commit(mutate)
        return result or None


def _markers(state: dict[str, Any], *countries: str) -> dict[str, dict[str, int]]:
    choices = state.get("control_decision_choices", {})
    return {country: {key: int(value) for key, value in choices[country].items() if key in {"number", "move"}} for country in countries if isinstance(choices.get(country), dict) and "number" in choices[country]}


def _integer(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
