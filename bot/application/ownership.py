"""Authorized ownership use cases."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from ..domain.ownership import add_country, remove_country, replace_countries

from ..database import Database


def assignment_state(snapshot: dict, user_id: int, country: str) -> dict:
    """The records whose identities and ownership an assignment preview promises."""
    player = snapshot.get("players", {}).get(str(user_id))
    names = set((player or {}).get("countries", [])) | {country}
    return {"player": player, "countries": {
        name: snapshot.get("countries", {}).get(name) for name in sorted(names)
    }}


class StaleOwnershipSelection(ValueError):
    """A reviewed assignment no longer matches the transaction's input."""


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
        self, *, actor_id: int, user_id: int, country: str, name: str | None = None,
        expected: dict | None = None
    ) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        try:
            if expected is None:
                self._database.add_player_country(user_id, country, name=name)
            else:
                self._reviewed_assignment(actor_id, user_id, country, name, expected, replace=False)
        except StaleOwnershipSelection:
            return OwnershipResult("stale", user_id)
        except ValueError:
            return OwnershipResult("country_missing", user_id)
        return self._result("assigned", user_id)

    def remove_one(
        self, *, actor_id: int, user_id: int, country: str, expected: dict | None = None
    ) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        if expected is None:
            self._database.remove_player_country(user_id, country)
        elif not self._reviewed_removal(actor_id, user_id, country, expected):
            return OwnershipResult("stale", user_id)
        return self._result("removed", user_id)

    def remove_all(self, *, actor_id: int, user_id: int, expected: dict | None = None) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        if expected is None:
            self._database.unassign_player(user_id)
        elif not self._reviewed_removal(actor_id, user_id, None, expected):
            return OwnershipResult("stale", user_id)
        return self._result("removed", user_id)

    def replace_all(
        self,
        *,
        actor_id: int,
        user_id: int,
        countries: Iterable[str],
        name: str | None = None,
        expected: dict | None = None,
    ) -> OwnershipResult:
        if not self._can_manage(actor_id):
            return OwnershipResult("forbidden", user_id)
        requested = tuple(countries)
        try:
            if expected is None:
                self._database.replace_player_countries(user_id, requested, name=name)
            else:
                if len(requested) != 1:
                    raise StaleOwnershipSelection()
                self._reviewed_assignment(actor_id, user_id, requested[0], name, expected, replace=True)
        except StaleOwnershipSelection:
            return OwnershipResult("stale", user_id)
        except ValueError:
            return OwnershipResult("country_missing", user_id)
        return self._result("replaced", user_id)

    def _reviewed_removal(self, actor_id, user_id, country, expected):
        def mutate(data):
            current = {"player": data.get("players", {}).get(str(user_id)),
                       "countries": {name: data.get("countries", {}).get(name)
                                     for name in expected["countries"]}}
            if not self._can_manage(actor_id) or current != expected:
                raise StaleOwnershipSelection()
            if country:
                remove_country(data, user_id, country)
            else:
                replace_countries(data, user_id, [])
        try:
            self._database.update(mutate)
        except StaleOwnershipSelection:
            return False
        return True

    def _reviewed_assignment(self, actor_id, user_id, country, name, expected, *, replace):
        def mutate(data):
            # This comparison and the canonical ownership mutation share one lock/commit.
            if (not self._can_manage(actor_id)
                    or assignment_state(data, user_id, country) != expected):
                raise StaleOwnershipSelection()
            if replace:
                replace_countries(data, user_id, [country], name=name)
            else:
                add_country(data, user_id, country, name=name)
            data["players"][str(user_id)].setdefault("language", self._database.default_language)
        self._database.update(mutate)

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
