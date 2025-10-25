"""JSON-based persistent storage for the Telegram strategy bot."""
from __future__ import annotations

import json
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .config import BotConfig, CountryConfig

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "database.json"


DEFAULT_DB: Dict[str, Any] = {
    "countries": {},
    "players": {},
    "trades": {},
    "global_variables": {"tension": 0},
    "sequence": {"trade_id": 1},
    "settings": {},
}


class Database:
    """Simple JSON database with file locking and atomic writes."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or DATA_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data = self._load()
        self._ensure_structure(self._data)

    # ------------------------------------------------------------------
    # Internal helpers
    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return deepcopy(DEFAULT_DB)
        with self.path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _ensure_structure(self, data: Dict[str, Any]) -> None:
        for key, value in DEFAULT_DB.items():
            data.setdefault(key, deepcopy(value))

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
    def ensure_defaults(self, config: BotConfig) -> None:
        """Seed the database with config defaults if not already present."""

        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings.setdefault("resource_caps", deepcopy(config.resource_caps))
            settings.setdefault("rules", deepcopy(config.rules))
            settings.setdefault("resource_emojis", deepcopy(config.resource_emojis))
            settings.setdefault("purchase_prices", deepcopy(config.purchase_prices))
            settings.setdefault("purchase_modifiers", deepcopy(config.purchase_modifiers))
            if config.registration_password:
                settings.setdefault("registration_password", config.registration_password)

            data.setdefault("global_variables", {})
            for key, value in config.global_variables.items():
                data["global_variables"].setdefault(key, value)

            if not data["countries"] and config.countries:
                for country_cfg in config.countries:
                    data["countries"][country_cfg.name] = self._country_from_config(
                        country_cfg, config
                    )

        self.update(mutator)

    def _country_from_config(self, country_cfg: CountryConfig, config: BotConfig) -> Dict[str, Any]:
        base_resources = deepcopy(config.default_country)
        base_resources.update(country_cfg.resources)
        return {
            "name": country_cfg.name,
            "flag": country_cfg.flag,
            "resources": base_resources,
            "extra_resources": deepcopy(country_cfg.extra_resources),
            "disabled_resources": list(country_cfg.disabled_resources),
            "modifiers": (
                country_cfg.modifiers.dict() if country_cfg.modifiers else config.default_modifiers.dict()
            ),
            "players": [],
        }

    def create_country(self, name: str, country: Dict[str, Any]) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data["countries"][name] = country

        self.update(mutator)

    def delete_country(self, name: str) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data["countries"].pop(name, None)
            to_remove = [pid for pid, info in data["players"].items() if info.get("country") == name]
            for pid in to_remove:
                info = data["players"].get(pid)
                if info:
                    info.pop("country", None)
            # Remove trades referencing the country
            to_purge = [
                tid
                for tid, trade in data["trades"].items()
                if trade.get("from_country") == name or trade.get("to_country") == name
            ]
            for tid in to_purge:
                data["trades"].pop(tid, None)

        self.update(mutator)

    def assign_player(self, user_id: int, country: str, name: Optional[str] = None) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            info = data["players"].setdefault(str(user_id), {"user_id": user_id})
            info["country"] = country
            if name:
                info["name"] = name
            if country in data["countries"]:
                players = set(data["countries"][country].setdefault("players", []))
                players.add(user_id)
                data["countries"][country]["players"] = sorted(players)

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
                    players.remove(user_id)
            info.pop("country", None)

        self.update(mutator)

    def register_player(self, user_id: int, name: Optional[str] = None) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            entry = data["players"].setdefault(str(user_id), {"user_id": user_id})
            if name:
                entry["name"] = name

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

    def update_settings(self, key: str, value: Any) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            data.setdefault("settings", {})[key] = value

        self.update(mutator)

    def update_country_resources(self, country: str, updates: Dict[str, int]) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            if country not in data["countries"]:
                return
            resources = data["countries"][country].setdefault("resources", {})
            for key, delta in updates.items():
                resources[key] = resources.get(key, 0) + delta

        self.update(mutator)

    def set_country_resource(self, country: str, resource: str, amount: int, extra: bool = False) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            if country not in data["countries"]:
                return
            bucket = "extra_resources" if extra else "resources"
            resources = data["countries"][country].setdefault(bucket, {})
            resources[resource] = amount

        self.update(mutator)

    def add_country_extra_resource(self, country: str, resource: str, amount: int) -> None:
        self.set_country_resource(country, resource, amount, extra=True)

    def set_country_disabled_resources(self, country: str, disabled: Iterable[str]) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            if country not in data["countries"]:
                return
            data["countries"][country]["disabled_resources"] = list(dict.fromkeys(disabled))

        self.update(mutator)


__all__ = ["Database", "DATA_PATH"]
