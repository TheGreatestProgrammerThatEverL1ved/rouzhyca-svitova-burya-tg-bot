from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ..database import Database
from ..domain.campaign_modifiers import resolve_all_effective_modifiers
from ..domain.economy import enforce_caps
from ..domain.resources import resource_value
from ..domain.trades import apply_trade, validate_trade
from ..models import Trade
from ..utils import trade_from_record, trade_to_record


@dataclass(frozen=True)
class TradeExecutionResult:
    status: str
    trade: Trade
    before: dict[str, dict[str, int]]
    after: dict[str, dict[str, int]]
    war_ended: dict[str, Any] | None = None


class TradeService:
    def __init__(self, database: Database, *, clock: Callable[[], float] = time.time) -> None:
        self._database = database
        self._clock = clock

    def create(
        self, *, from_country: str, to_country: str, offer_from: dict[str, int],
        offer_to: dict[str, int], trade_type: str, timeout_seconds: int,
    ) -> Trade:
        trade: Trade | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal trade
            sequence = state.setdefault("sequence", {})
            trade_id = str(sequence.setdefault("trade_id", 1))
            sequence["trade_id"] = int(trade_id) + 1
            countries = state.get("countries", {})
            signatures = {
                country: {int(player): False for player in countries.get(country, {}).get("players", [])}
                for country in (from_country, to_country)
            }
            now = self._clock()
            trade = Trade(
                trade_id, from_country, to_country, dict(offer_from), dict(offer_to),
                signatures, now, now + timeout_seconds, trade_type=trade_type,
            )
            state.setdefault("trades", {})[trade_id] = trade_to_record(trade)

        self._database.commit(mutate)
        assert trade is not None
        return trade

    def toggle_signature(self, *, trade_id: str, user_id: int, country: str) -> tuple[str, Trade | None]:
        result: tuple[str, Trade | None] = ("missing", None)

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            record = state.get("trades", {}).get(trade_id)
            if not record:
                return
            trade = trade_from_record(record)
            if country not in trade.signatures or user_id not in trade.signatures[country]:
                result = ("not_participant", trade)
                return
            trade.mark_signature(user_id, country, not trade.signatures[country][user_id])
            state["trades"][trade_id] = trade_to_record(trade)
            result = ("signed", trade)

        self._database.commit(mutate)
        return result

    def expire(self, trade_id: str) -> Trade | None:
        expired: Trade | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal expired
            record = state.get("trades", {}).get(trade_id)
            if not record:
                return
            trade = trade_from_record(record)
            if trade.is_fully_signed():
                return
            expired = trade
            state["trades"].pop(trade_id, None)

        self._database.commit(mutate)
        return expired

    def execute(self, trade: Trade, *, caps: Mapping[str, Any]) -> TradeExecutionResult:
        result: TradeExecutionResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            error = validate_trade(state, trade)
            resources = set(trade.offer_from) | set(trade.offer_to)
            if error:
                state.setdefault("trades", {}).pop(trade.trade_id, None)
                result = TradeExecutionResult(error, trade, {}, {})
                return
            before = _balances(state, trade, resources)
            apply_trade(state, trade)
            effective_by_country = resolve_all_effective_modifiers(state)
            for country_name in (trade.from_country, trade.to_country):
                record = state.get("countries", {}).get(country_name)
                if record:
                    enforce_caps(
                        record, caps, effective_by_country.get(country_name, {})
                    )
            after = _balances(state, trade, resources)
            war_ended = _end_peace_war(state, trade, self._clock()) if trade.trade_type == "peace" else None
            if trade.trade_type == "standard":
                pending = state.setdefault("settings", {}).setdefault("pending_trade_broadcasts", [])
                if not isinstance(pending, list):
                    pending = []
                    state["settings"]["pending_trade_broadcasts"] = pending
                pending.append(trade_to_record(trade))
            state.setdefault("trades", {}).pop(trade.trade_id, None)
            result = TradeExecutionResult("success", trade, before, after, war_ended)

        self._database.commit(mutate)
        assert result is not None
        return result


def _balances(state: Mapping[str, Any], trade: Trade, resources: set[str]) -> dict[str, dict[str, int]]:
    countries = state.get("countries", {})
    return {
        country: {resource: resource_value(countries.get(country, {}), resource) for resource in resources}
        for country in (trade.from_country, trade.to_country)
    }


def _end_peace_war(state: dict[str, Any], trade: Trade, timestamp: float) -> dict[str, Any] | None:
    key = "|".join(sorted([trade.from_country, trade.to_country]))
    entry = state.setdefault("wars", {}).get(key)
    if not entry:
        return None
    if entry.get("ended_at") is None:
        entry["ended_at"] = timestamp
    entry["end_decisions"] = {
        country: dict(marker)
        for country, marker in state.get("control_decision_choices", {}).items()
        if country in {trade.from_country, trade.to_country} and isinstance(marker, dict)
    }
    entry["end_reason"] = "peace_deal"
    entry["end_metadata"] = {"trade_id": trade.trade_id}
    result = dict(entry)
    result["key"] = key
    return result
