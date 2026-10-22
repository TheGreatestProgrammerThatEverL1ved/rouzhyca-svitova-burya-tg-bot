"""Committed trade agreements and conservative legacy standard-trade cutover."""
from __future__ import annotations

import math
from typing import Any, Mapping

from ..models import Trade


TRADE_TYPES = {"standard", "silent", "peace"}


def completion(trade: Trade, *, move: int, timestamp: float, sequence: int) -> dict[str, Any]:
    return {
        "trade_id": trade.trade_id, "from_country": trade.from_country,
        "to_country": trade.to_country, "trade_type": trade.trade_type,
        "offer_from": dict(trade.offer_from), "offer_to": dict(trade.offer_to),
        "completed_move": move, "completed_at": timestamp, "provenance": "committed",
        "sequence": sequence,
    }


def _valid_offer(value: Any) -> bool:
    return isinstance(value, dict) and all(
        isinstance(key, str) and key and type(amount) is int and amount > 0
        for key, amount in value.items()
    )


def valid_completion(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if not isinstance(entry.get("trade_id"), str) or not entry["trade_id"]:
        return False
    if any(not isinstance(entry.get(key), str) or not entry[key]
           for key in ("from_country", "to_country")):
        return False
    trade_type = entry.get("trade_type")
    if entry["from_country"] == entry["to_country"] or not isinstance(trade_type, str) \
            or trade_type not in TRADE_TYPES:
        return False
    if not _valid_offer(entry.get("offer_from")) or not _valid_offer(entry.get("offer_to")):
        return False
    if not (entry["offer_from"] or entry["offer_to"]) and not (
        trade_type == "peace" and entry.get("provenance") == "committed"
    ):
        return False
    if entry.get("provenance") == "committed":
        return (type(entry.get("completed_move")) is int and entry["completed_move"] >= 1
                and type(entry.get("completed_at")) in (int, float)
                and math.isfinite(entry["completed_at"])
                and ("sequence" not in entry or
                     type(entry["sequence"]) is int and entry["sequence"] >= 1))
    provenance = entry.get("provenance")
    return (isinstance(provenance, str)
            and provenance in {"legacy_pending_broadcast", "legacy_standard_archive"}
            and entry.get("completed_move") is None and entry.get("completed_at") is None
            and entry["trade_type"] == "standard")


def count_completed(state: Mapping[str, Any], country: str, *,
                    trade_type: str | None = None, counterparty: str | None = None) -> int:
    records = state.get("completed_trades", {})
    if not isinstance(records, Mapping):
        return 0
    return sum(
        1 for entry in records.values()
        if valid_completion(entry)
        and country in (entry["from_country"], entry["to_country"])
        and (trade_type is None or entry["trade_type"] == trade_type)
        and (counterparty is None or counterparty == (
            entry["to_country"] if entry["from_country"] == country else entry["from_country"]
        ))
    )


def migrate_legacy(state: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Only completed standard broadcasts with full signatures and no active trade qualify."""
    active = state.get("trades", {})
    active_ids = set(active) if isinstance(active, Mapping) else set()
    settings = state.get("settings", {})
    pending = settings.get("pending_trade_broadcasts", []) if isinstance(settings, Mapping) else []
    history = state.get("trade_history", [])
    result: dict[str, dict[str, Any]] = {}
    for source, records in (("legacy_pending_broadcast", pending),
                            ("legacy_standard_archive", history)):
        if not isinstance(records, list):
            continue
        for record in records:
            if not isinstance(record, dict):
                continue
            trade_id = record.get("trade_id")
            if not isinstance(trade_id, str) or not trade_id or trade_id in active_ids or trade_id in result:
                continue
            if source == "legacy_standard_archive" and type(record.get("broadcasted_at")) not in (int, float):
                continue
            countries = (record.get("from_country"), record.get("to_country"))
            signatures = record.get("signatures")
            if any(not isinstance(country, str) or not country for country in countries):
                continue
            if not isinstance(signatures, dict) or any(
                not isinstance(signatures.get(country), dict) or not signatures[country]
                or not all(value is True for value in signatures[country].values())
                for country in countries
            ):
                continue
            entry = {
                "trade_id": trade_id, "from_country": countries[0], "to_country": countries[1],
                "trade_type": record.get("trade_type", "standard"),
                "offer_from": record.get("offer_from"), "offer_to": record.get("offer_to"),
                "completed_move": None, "completed_at": None, "provenance": source,
            }
            if valid_completion(entry):
                result[trade_id] = entry
    return result
