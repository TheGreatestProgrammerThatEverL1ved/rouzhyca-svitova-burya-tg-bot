"""JSON-based persistent storage for the Telegram strategy bot."""
from __future__ import annotations

import json
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "database.json"


DEFAULT_DB: Dict[str, Any] = {
    "countries": {},
    "players": {},
    "trades": {},
    "global_variables": {"tension": 0},
    "sequence": {"trade_id": 1},
    "admins": [],
}


class Database:
    """Simple JSON database with file locking and atomic writes."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or DATA_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data = self._load()

    # ------------------------------------------------------------------
    # Internal helpers
    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return deepcopy(DEFAULT_DB)
        with self.path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _write(self) -> None:
        tmp_path = self.path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as fh:
            json.dump(self._data, fh, indent=2, ensure_ascii=False)
        tmp_path.replace(self.path)

    # ------------------------------------------------------------------
    # Public API
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy(self._data)

    def update(self, mutator) -> Dict[str, Any]:
        """Apply *mutator* to the database and persist it."""

        with self._lock:
            mutator(self._data)
            self._write()
            return deepcopy(self._data)

    # Country helpers --------------------------------------------------
    def create_country(self, name: str, country: Dict[str, Any]) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data["countries"][name] = country

        self.update(mutator)

    def delete_country(self, name: str) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data["countries"].pop(name, None)
            for info in data.get("players", {}).values():
                if info.get("country") == name:
                    info["country"] = None
            # Remove trades referencing the country
            to_purge = [
                tid
                for tid, trade in data["trades"].items()
                if trade.get("from_country") == name or trade.get("to_country") == name
            ]
            for tid in to_purge:
                data["trades"].pop(tid, None)
            # TODO: Notify affected players about cancelled trades if UX requires it.

        self.update(mutator)

    def assign_player(self, user_id: int, country: str, name: Optional[str] = None) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            # Ensure 'players' key exists
            if "players" not in data:
                data["players"] = {}
            info = data["players"].setdefault(str(user_id), {"user_id": user_id})
            info["country"] = country
            if name:
                info["name"] = name
            if country in data["countries"]:
                players = set(data["countries"][country].setdefault("players", []))
                players.add(user_id)
                data["countries"][country]["players"] = sorted(players)

        self.update(mutator)

    def register_player(self, user_id: int, name: Optional[str] = None) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            players = data.setdefault("players", {})
            info = players.setdefault(str(user_id), {"user_id": user_id})
            info["user_id"] = user_id
            if name:
                info["name"] = name

        self.update(mutator)

    def unassign_player(self, user_id: int) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            info = data["players"].get(str(user_id))
            if not info:
                return
            country = info.get("country")
            if country and country in data["countries"]:
                players = data["countries"][country].setdefault("players", [])
                if user_id in players:
                    players = [pid for pid in players if pid != user_id]
                    data["countries"][country]["players"] = players
            info["country"] = None

        self.update(mutator)

    def next_trade_id(self) -> str:
        with self._lock:
            trade_id = str(self._data.setdefault("sequence", {}).setdefault("trade_id", 1))
            self._data["sequence"]["trade_id"] = int(trade_id) + 1
            self._write()
            return trade_id

    def upsert_trade(self, trade_id: str, trade_data: Dict[str, Any]) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data["trades"][trade_id] = trade_data

        self.update(mutator)

    def delete_trade(self, trade_id: str) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data["trades"].pop(trade_id, None)

        self.update(mutator)

    def list_players_for_country(self, country: str) -> List[int]:
        snapshot = self.snapshot()
        country_info = snapshot.get("countries", {}).get(country)
        if not country_info:
            return []
        return list(country_info.get("players", []))

    def update_global(self, updates: Dict[str, Any]) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data.setdefault("global_variables", {}).update(updates)

        self.update(mutator)

    # Admin helpers ----------------------------------------------------
    def list_admins(self) -> List[int]:
        snapshot = self.snapshot()
        return list(snapshot.get("admins", []))

    def add_admin(self, user_id: int) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            admins = set(data.setdefault("admins", []))
            admins.add(int(user_id))
            data["admins"] = sorted(admins)

        self.update(mutator)

    def remove_admin(self, user_id: int) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            admins = data.setdefault("admins", [])
            if int(user_id) in admins:
                admins.remove(int(user_id))
                data["admins"] = admins

        self.update(mutator)


__all__ = ["Database", "DATA_PATH"]
