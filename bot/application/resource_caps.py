"""Atomic, human-operated resource cap policy edits."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from ..config import BotConfig, parse_country_resource_caps, resource_caps_to_dict
from ..database import Database
from ..domain.campaign_modifiers import resolve_effective_modifiers
from ..domain.economy import enforce_caps
from ..domain.event_facts import mark_recovery_cutover
from ..roles import role_ids_from_state


class GlobalResourceCapService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def edit(self, *, resource: str, cap: dict[str, Any] | None,
             fallback_caps: Mapping[str, Any] | None = None) -> bool:
        """Commit policy and recovery balance adjustments with one local save."""
        from .admin_resources import AdminResourceService
        with self._database.batch_update():
            if cap is None:
                if not self._database.delete_resource_cap(resource):
                    return False
            else:
                self._database.set_resource_cap(resource, cap)
            caps = self._database.get_resource_caps() or fallback_caps or {}
            AdminResourceService(self._database).enforce_new_caps(caps)
        return True


class CountryResourceCapService:
    def __init__(self, database: Database, config: BotConfig) -> None:
        self._database = database
        self._config = config

    def edit(self, *, country: str, resource: str, bounds: Mapping[str, Any] | None,
             actor_user_id: int, expected_overrides: Mapping[str, Any],
             expected_defaults: Mapping[str, Any]) -> str:
        payload = (None if bounds is None else resource_caps_to_dict(
            parse_country_resource_caps({resource: bounds}))[resource])
        result = "missing"

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if type(actor_user_id) is not int or actor_user_id not in role_ids_from_state("admin", self._config, state):
                result = "unauthorized"
                return
            record = state.get("countries", {}).get(country)
            if record is None:
                return
            overrides = record.get("resource_caps", {})
            if (overrides != expected_overrides
                    or state.get("resource_caps", {}) != expected_defaults):
                result = "stale"
                return
            overrides = deepcopy(overrides)
            if payload is None:
                overrides.pop(resource, None)
            else:
                overrides[resource] = payload
            record["resource_caps"] = overrides
            before = deepcopy(record)
            enforce_caps(record, state.get("resource_caps", {}),
                         resolve_effective_modifiers(state, country))
            if (record.get("resources") != before.get("resources")
                    or record.get("extra_resources") != before.get("extra_resources")):
                mark_recovery_cutover(state)
            result = "updated"

        self._database.commit(mutate)
        return result
