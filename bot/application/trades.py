from __future__ import annotations

import time
from math import isfinite
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ..database import Database
from ..domain.event_facts import resource_change
from ..domain.campaign_modifiers import resolve_all_effective_modifiers
from ..domain.country_flags import trade_access
from ..domain.completed_trades import TRADE_TYPES, completion
from ..domain.economy import enforce_caps
from ..domain.ownership import player_controls_country
from ..domain.resources import regular_balance
from ..domain.trades import apply_trade, participating_signature_sides, valid_trade_offers, validate_trade
from ..domain.wars import end_war
from ..models import Trade
from ..utils import trade_from_record, trade_to_record


@dataclass(frozen=True)
class TradeExecutionResult:
    status: str
    trade: Trade | None
    before: dict[str, dict[str, int]]
    after: dict[str, dict[str, int]]
    war_ended: dict[str, Any] | None = None


@dataclass(frozen=True)
class TradeSignatureResult:
    status: str
    trade: Trade | None = None
    execution: TradeExecutionResult | None = None


@dataclass(frozen=True)
class PeaceOfferTerminalResult:
    status: str
    trade: Trade | None = None


class TradeService:
    def __init__(self, database: Database, *, clock: Callable[[], float] = time.time) -> None:
        self._database = database
        self._clock = clock

    def create(
        self, *, from_country: str, to_country: str, offer_from: dict[str, int],
        offer_to: dict[str, int], trade_type: str, timeout_seconds: int,
        actor_user_id: int | None = None,
    ) -> Trade:
        trade: Trade | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal trade
            if actor_user_id is not None and not player_controls_country(
                state, actor_user_id, from_country
            ):
                raise ValueError("origin_not_controlled")
            countries = state.get("countries", {})
            if from_country == to_country or from_country not in countries or to_country not in countries:
                raise ValueError("invalid_countries")
            if not all(trade_access(countries[name]) for name in (from_country, to_country)):
                raise ValueError("trade_blocked")
            if not isinstance(trade_type, str) or trade_type not in TRADE_TYPES or timeout_seconds <= 0:
                raise ValueError("invalid_trade")
            if not valid_trade_offers(offer_from, offer_to, trade_type):
                raise ValueError("invalid_offers")
            signatures = {
                country: {
                    int(player_id): False
                    for player_id in state.get("players", {})
                    if player_controls_country(state, int(player_id), country)
                }
                for country in (from_country, to_country)
            }
            if any(not signatures[country] for country in (from_country, to_country)):
                raise ValueError("empty_electorate")
            sequence = state.setdefault("sequence", {})
            next_id = int(sequence.setdefault("trade_id", 1))
            while any(str(next_id) in state.get(key, {}) for key in (
                "completed_trades", "trades", "terminated_peace_offers"
            )):
                next_id += 1
            trade_id = str(next_id)
            sequence["trade_id"] = next_id + 1
            now = self._clock()
            trade = Trade(
                trade_id, from_country, to_country, dict(offer_from), dict(offer_to),
                signatures, now, now + timeout_seconds, trade_type=trade_type,
            )
            state.setdefault("trades", {})[trade_id] = trade_to_record(trade)

        self._database.commit(mutate)
        assert trade is not None
        return trade

    def terminate_peace_offer(
        self, *, trade_id: str, user_id: int, action: str,
    ) -> PeaceOfferTerminalResult:
        result = PeaceOfferTerminalResult("missing")

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if action not in ("reject", "withdraw"):
                result = PeaceOfferTerminalResult("invalid_action")
                return
            record = state.get("trades", {}).get(trade_id)
            if record is None:
                return
            trade = trade_from_record(record)
            if trade.trade_type != "peace":
                result = PeaceOfferTerminalResult("not_peace", trade)
                return
            now = self._clock()
            if ("expires_at" not in record or isinstance(record["expires_at"], bool)
                    or not isfinite(trade.expires_at) or not isfinite(now)):
                result = PeaceOfferTerminalResult("invalid_trade", trade)
                return
            if now >= trade.expires_at:
                state["trades"].pop(trade_id)
                result = PeaceOfferTerminalResult("expired", trade)
                return
            if any(country not in state.get("countries", {})
                   for country in (trade.from_country, trade.to_country)):
                result = PeaceOfferTerminalResult("missing_country", trade)
                return
            country = trade.to_country if action == "reject" else trade.from_country
            # Terminal authority follows current ownership, independently of the
            # offer's historical signer list and current permission to trade.
            if not player_controls_country(state, user_id, country):
                result = PeaceOfferTerminalResult("not_authorized", trade)
                return
            status = "rejected" if action == "reject" else "withdrawn"
            state.setdefault("terminated_peace_offers", {})[trade_id] = {
                "trade_id": trade_id, "from_country": trade.from_country,
                "to_country": trade.to_country, "status": status,
                "actor_user_id": user_id, "terminated_at": now,
            }
            state["trades"].pop(trade_id)
            result = PeaceOfferTerminalResult(status, trade)

        self._database.commit(mutate)
        return result

    def set_signature(
        self, *, trade_id: str, user_id: int, signed: bool,
        caps: Mapping[str, Any],
    ) -> TradeSignatureResult:
        if not isinstance(signed, bool):
            raise ValueError("signed must be a boolean")
        result = TradeSignatureResult("missing")

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            record = state.get("trades", {}).get(trade_id)
            if record is None:
                return
            trade = trade_from_record(record)
            if self._clock() >= trade.expires_at:
                state["trades"].pop(trade_id, None)
                result = TradeSignatureResult("expired", trade)
                return
            if not trade.has_valid_electorate():
                result = TradeSignatureResult("stale_electorate", trade)
                return
            if any(
                country not in state.get("countries", {})
                for country in (trade.from_country, trade.to_country)
            ):
                result = TradeSignatureResult("missing_country", trade)
                return
            sides = participating_signature_sides(state, trade, user_id)
            if not sides:
                result = TradeSignatureResult("not_participant", trade)
                return
            if signed and not all(
                trade_access(state["countries"][country])
                for country in (trade.from_country, trade.to_country)
            ):
                result = TradeSignatureResult("trade_blocked", trade)
                return
            for country in sides:
                trade.signatures[country][user_id] = signed
            if signed and trade.is_fully_signed():
                execution = self._execute_in_state(state, trade, caps)
                result = TradeSignatureResult(execution.status, trade, execution)
            else:
                state["trades"][trade_id] = trade_to_record(trade)
                result = TradeSignatureResult("signed" if signed else "revoked", trade)

        self._database.commit(mutate)
        return result

    def add_notification(self, trade_id: str, *, chat_id: int, message_id: int) -> bool:
        added = False

        def mutate(state: dict[str, Any]) -> None:
            nonlocal added
            record = state.get("trades", {}).get(trade_id)
            if record is None:
                return
            notification = {"chat_id": chat_id, "message_id": message_id}
            notifications = record.setdefault("notifications", [])
            if notification not in notifications:
                notifications.append(notification)
                added = True

        self._database.commit(mutate)
        return added

    def mark_broadcasted(self, trade_id: str, timestamp: float) -> None:
        def mutate(state: dict[str, Any]) -> None:
            record = state.get("trades", {}).get(trade_id)
            if record is not None and record.get("broadcasted_at") is None:
                record["broadcasted_at"] = timestamp

        self._database.commit(mutate)

    def expire(self, trade_id: str) -> Trade | None:
        expired: Trade | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal expired
            record = state.get("trades", {}).get(trade_id)
            if not record:
                return
            trade = trade_from_record(record)
            if self._clock() < trade.expires_at:
                return
            expired = trade
            state["trades"].pop(trade_id, None)

        self._database.commit(mutate)
        return expired

    def execute(self, trade: Trade, *, caps: Mapping[str, Any]) -> TradeExecutionResult:
        result: TradeExecutionResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            record = state.get("trades", {}).get(trade.trade_id)
            if record is None:
                result = TradeExecutionResult("missing", None, {}, {})
            else:
                result = self._execute_in_state(state, trade_from_record(record), caps)

        self._database.commit(mutate)
        assert result is not None
        return result

    def _execute_in_state(
        self, state: dict[str, Any], trade: Trade, caps: Mapping[str, Any]
    ) -> TradeExecutionResult:
        if trade.trade_type == "peace" and self._clock() >= trade.expires_at:
            state["trades"].pop(trade.trade_id, None)
            return TradeExecutionResult("expired", trade, {}, {})
        if not trade.has_valid_electorate():
            return TradeExecutionResult("stale_electorate", trade, {}, {})
        if not trade.is_fully_signed():
            return TradeExecutionResult("not_fully_signed", trade, {}, {})
        if not isinstance(trade.trade_type, str) or trade.trade_type not in TRADE_TYPES:
            state["trades"].pop(trade.trade_id, None)
            return TradeExecutionResult("invalid_trade", trade, {}, {})
        countries = state.get("countries", {})
        if all(country in countries for country in (trade.from_country, trade.to_country)) and not all(
            trade_access(countries[country]) for country in (trade.from_country, trade.to_country)
        ):
            return TradeExecutionResult("trade_blocked", trade, {}, {})
        error = validate_trade(state, trade)
        if error:
            state["trades"].pop(trade.trade_id, None)
            return TradeExecutionResult(error, trade, {}, {})
        ledger = state.setdefault("completed_trades", {})
        if trade.trade_id in ledger:
            raise ValueError("trade completion ID already recorded")
        resources = set(trade.offer_from) | set(trade.offer_to)
        before = _balances(state, trade, resources)
        # A white peace must not clamp unrelated balances; Trigger effects own their caps.
        if resources:
            apply_trade(state, trade)
            effective = resolve_all_effective_modifiers(state)
            for country_name in (trade.from_country, trade.to_country):
                enforce_caps(state["countries"][country_name], caps, effective.get(country_name, {}))
        after = _balances(state, trade, resources)
        for country_name in (trade.from_country, trade.to_country):
            for resource in sorted(resources):
                offered = (trade.offer_from if country_name == trade.from_country else trade.offer_to)
                received = (trade.offer_to if country_name == trade.from_country else trade.offer_from)
                resource_change(state, source_kind="completed_trade", source_id=trade.trade_id,
                                cause_id=trade.trade_id, country=country_name, resource=resource,
                                before=before[country_name][resource],
                                requested_delta=received.get(resource, 0) - offered.get(resource, 0),
                                after=after[country_name][resource], related_id=(
                                    trade.to_country if country_name == trade.from_country else trade.from_country))
        completed_at = self._clock()
        war_ended = _end_peace_war(state, trade, completed_at) if trade.trade_type == "peace" else None
        sequence = state.setdefault("sequence", {}).get("trade_completion_id", 0) + 1
        state["sequence"]["trade_completion_id"] = sequence
        ledger[trade.trade_id] = completion(
            trade, move=state["global_variables"]["move_number"], timestamp=completed_at,
            sequence=sequence,
        )
        state.setdefault("_trigger_source_refs", []).append({
            "id": f"completed_trade:{trade.trade_id}", "kind": "trade_completed",
            "move": state["global_variables"]["move_number"],
            "trade_id": trade.trade_id, "trade_sequence": sequence,
            "cause_id": trade.trade_id,
        })
        if trade.trade_type == "standard":
            pending = state.setdefault("settings", {}).setdefault("pending_trade_broadcasts", [])
            if not isinstance(pending, list):
                pending = state["settings"]["pending_trade_broadcasts"] = []
            pending.append(trade_to_record(trade))
        state["trades"].pop(trade.trade_id, None)
        return TradeExecutionResult("success", trade, before, after, war_ended)


def _balances(state: Mapping[str, Any], trade: Trade, resources: set[str]) -> dict[str, dict[str, int]]:
    countries = state.get("countries", {})
    return {
        country: {resource: regular_balance(countries.get(country, {}), resource) for resource in resources}
        for country in (trade.from_country, trade.to_country)
    }


def _end_peace_war(state: dict[str, Any], trade: Trade, timestamp: float) -> dict[str, Any] | None:
    markers = {
        country: dict(marker)
        for country, marker in state.get("control_decision_choices", {}).items()
        if country in {trade.from_country, trade.to_country} and isinstance(marker, dict)
    }
    return end_war(state, timestamp=timestamp, country_a=trade.from_country,
                   country_b=trade.to_country, markers=markers, reason="peace_deal",
                   metadata={"trade_id": trade.trade_id})
