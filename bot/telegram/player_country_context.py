"""Session-only identities for country screens and their callbacks."""
from __future__ import annotations

from secrets import token_urlsafe
from typing import Any

from ..domain.ownership import (
    is_registered_player,
    player_countries,
    player_controls_country,
)


_KEY = "player_country_flows"


def _database_session(context: Any) -> tuple[int, int | None]:
    data = context.application.bot_data
    return id(data.get("db")), getattr(data.get("database_manager"), "generation", None)


def _message_id(query: Any) -> int | None:
    return getattr(getattr(query, "message", None), "message_id", None)


def _chat_id(query: Any) -> int | None:
    return getattr(getattr(getattr(query, "message", None), "chat", None), "id", None)


def create(
    context: Any, query: Any, *, country: str | None = None,
    countries: tuple[str, ...] = (), deals: tuple[str, ...] = (),
    spirits: tuple[str, ...] = (),
    destination: str | None = None, return_callback: str | None = None,
    page: int = 0,
) -> str:
    flows = context.user_data.setdefault(_KEY, {})
    token = token_urlsafe(9)
    flows[token] = {
        "user": query.from_user.id,
        "message": _message_id(query),
        "chat": _chat_id(query),
        "database_session": _database_session(context),
        "country": country,
        "countries": countries,
        "deals": deals,
        "spirits": spirits,
        "destination": destination,
        "return_callback": return_callback,
        "page": page,
    }
    while len(flows) > 100:
        flows.pop(next(iter(flows)))
    return token


def resolve(
    context: Any, query: Any, db: Any, token: str, *, selector: bool = False
) -> dict[str, Any] | None:
    flow = context.user_data.get(_KEY, {}).get(token)
    if not isinstance(flow, dict) or flow.get("user") != query.from_user.id:
        return None
    if flow.get("message") != _message_id(query):
        return None
    if flow.get("chat") != _chat_id(query):
        return None
    if selector != (flow.get("country") is None):
        return None
    snapshot = db.snapshot()
    if not is_registered_player(snapshot, query.from_user.id):
        return None
    owned = set(player_countries(snapshot, query.from_user.id))
    if selector:
        if not set(flow.get("countries", ())).issubset(owned):
            return None
    elif flow["country"] not in owned or flow["country"] not in snapshot.get(
        "countries", {}
    ):
        return None
    return flow


def resolve_text(
    context: Any, user_id: int, db: Any, token: str, country: str
) -> bool:
    flow = context.user_data.get(_KEY, {}).get(token)
    if (
        not isinstance(flow, dict)
        or flow.get("user") != user_id
        or flow.get("country") != country
    ):
        return False
    snapshot = db.snapshot()
    return player_controls_country(snapshot, user_id, country)
