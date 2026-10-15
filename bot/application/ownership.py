"""Authorized ownership use cases."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from ..database import Database


@dataclass(frozen=True)
class OwnershipResult:
    status: str
    user_id: int | None = None
    countries: tuple[str, ...] = ()


class OwnershipService:
    def __init__(
        self, database: Database, *, can_manage: Callable[[int], bool]
    ) -> None:
        self._database = database
        self._can_manage = can_manage

    def assign_one(
        self, *, actor_id: int, user_id: int, country: str, name: str | None = None
    ) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        try:
            self._database.add_player_country(user_id, country, name=name)
        except ValueError:
            return OwnershipResult("country_missing", user_id)
        return self._result("assigned", user_id)

    def remove_one(
        self, *, actor_id: int, user_id: int, country: str
    ) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        self._database.remove_player_country(user_id, country)
        return self._result("removed", user_id)

    def remove_all(self, *, actor_id: int, user_id: int) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        self._database.unassign_player(user_id)
        return self._result("removed", user_id)

    def replace_all(
        self,
        *,
        actor_id: int,
        user_id: int,
        countries: Iterable[str],
        name: str | None = None,
    ) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        requested = tuple(countries)
        try:
            self._database.replace_player_countries(user_id, requested, name=name)
        except ValueError:
            return OwnershipResult("country_missing", user_id)
        return self._result("replaced", user_id)

    def delete_country(self, *, actor_id: int, country: str) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden")
        if country not in self._database.snapshot().get("countries", {}):
            return OwnershipResult("country_missing")
        self._database.delete_country(country)
        return OwnershipResult("deleted")

    def _result(self, status: str, user_id: int) -> OwnershipResult:
        return OwnershipResult(
            status, user_id, tuple(self._database.get_player_countries(user_id))
        )


__all__ = ["OwnershipResult", "OwnershipService"]
