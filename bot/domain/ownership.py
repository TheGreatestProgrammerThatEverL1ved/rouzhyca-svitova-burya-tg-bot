"""Canonical player-to-country ownership rules."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, MutableMapping, Optional


class OwnershipMigrationError(ValueError):
    """Raised when legacy ownership evidence cannot be reconciled safely."""


@dataclass(frozen=True)
class OwnershipNormalization:
    changed: bool
    warnings: tuple[str, ...] = ()


def player_countries(state: Mapping[str, Any], user_id: int) -> tuple[str, ...]:
    players = state.get("players", {})
    if not isinstance(players, Mapping):
        return ()
    entry = players.get(str(user_id))
    if not isinstance(entry, Mapping):
        return ()
    countries = entry.get("countries")
    if not isinstance(countries, list):
        return ()
    return tuple(country for country in countries if isinstance(country, str))


def singular_player_country(
    state: Mapping[str, Any], user_id: int
) -> Optional[str]:
    """Return the country only when the player controls exactly one."""

    countries = player_countries(state, user_id)
    return countries[0] if len(countries) == 1 else None


def is_registered_player(state: Mapping[str, Any], user_id: int) -> bool:
    players = state.get("players", {})
    if not isinstance(players, Mapping):
        return False
    entry = players.get(str(user_id))
    return isinstance(entry, Mapping) and entry.get("registered") is True


def player_controls_country(
    state: Mapping[str, Any], user_id: int, country: str
) -> bool:
    return (
        is_registered_player(state, user_id)
        and country in player_countries(state, user_id)
        and country in state.get("countries", {})
    )


def normalize_ownership(
    state: MutableMapping[str, Any], *, default_language: str
) -> OwnershipNormalization:
    """Migrate ownership to canonical player ``countries`` lists.

    Canonical lists take precedence. Without one, legacy player and reverse-roster
    evidence must agree; otherwise migration stops instead of granting or dropping
    ownership based on a guess.
    """

    countries = state.get("countries")
    if countries is None:
        countries = {}
        state["countries"] = countries
    if not isinstance(countries, MutableMapping):
        raise OwnershipMigrationError("countries must be a JSON object")

    players = state.get("players")
    if players is None:
        players = {}
        state["players"] = players
    if not isinstance(players, MutableMapping):
        raise OwnershipMigrationError("players must be a JSON object")

    known_countries = set(countries)
    reverse: dict[int, set[str]] = {}
    for country_name, country_entry in countries.items():
        if not isinstance(country_name, str) or not country_name:
            raise OwnershipMigrationError("country keys must be non-empty strings")
        if not isinstance(country_entry, MutableMapping):
            raise OwnershipMigrationError(
                f"country {country_name!r} must be a JSON object"
            )
        roster = country_entry.get("players", [])
        if not isinstance(roster, list):
            raise OwnershipMigrationError(
                f"country {country_name!r} players must be a list"
            )
        for raw_user_id in roster:
            user_id = _user_id(raw_user_id, context=f"country {country_name!r} roster")
            reverse.setdefault(user_id, set()).add(country_name)

    normalized_players: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    changed = False
    seen_user_ids: set[int] = set()

    for raw_key, raw_entry in players.items():
        user_id = _user_id(raw_key, context="player key")
        key = str(user_id)
        if raw_key != key:
            raise OwnershipMigrationError(
                f"player key {raw_key!r} is not the canonical string form {key!r}"
            )
        if user_id in seen_user_ids:
            raise OwnershipMigrationError(f"duplicate player identity {user_id}")
        seen_user_ids.add(user_id)
        if not isinstance(raw_entry, Mapping):
            raise OwnershipMigrationError(f"player {key} must be a JSON object")

        entry = dict(raw_entry)
        stored_user_id = entry.get("user_id", user_id)
        if _user_id(stored_user_id, context=f"player {key} user_id") != user_id:
            raise OwnershipMigrationError(
                f"player key {key} conflicts with user_id {stored_user_id!r}"
            )
        entry["user_id"] = user_id

        canonical_present = "countries" in entry
        legacy_present = "country" in entry
        legacy_country = _legacy_country(entry.get("country"), user_id)
        reverse_countries = reverse.get(user_id, set())

        if canonical_present:
            owned = _canonical_countries(
                entry.get("countries"), user_id=user_id, known=known_countries
            )
            legacy_owned = [] if legacy_country is None else [legacy_country]
            if legacy_present and legacy_owned != owned:
                warnings.append(
                    f"player {user_id}: canonical countries override legacy country "
                    f"{legacy_country!r}"
                )
            if reverse_countries != set(owned):
                warnings.append(
                    f"player {user_id}: canonical countries rebuild stale reverse roster"
                )
        else:
            legacy_set = {legacy_country} if legacy_country is not None else set()
            if legacy_present and not legacy_set and reverse_countries:
                raise OwnershipMigrationError(
                    f"player {user_id} has conflicting explicit legacy no-country "
                    f"and reverse roster {sorted(reverse_countries)!r}"
                )
            if legacy_set and reverse_countries and legacy_set != reverse_countries:
                raise OwnershipMigrationError(
                    f"player {user_id} has conflicting legacy country "
                    f"{sorted(legacy_set)!r} and reverse roster "
                    f"{sorted(reverse_countries)!r}"
                )
            if not legacy_set and len(reverse_countries) > 1:
                raise OwnershipMigrationError(
                    f"player {user_id} has ambiguous reverse-only ownership "
                    f"{sorted(reverse_countries)!r}"
                )
            owned = sorted(legacy_set or reverse_countries)
            _validate_known(owned, user_id=user_id, known=known_countries)

        registered = entry.get("registered", True)
        if not isinstance(registered, bool):
            raise OwnershipMigrationError(
                f"player {user_id} registered must be a boolean"
            )
        entry["registered"] = registered
        entry["countries"] = list(owned)
        entry.pop("country", None)
        language = entry.get("language")
        if not isinstance(language, str) or not language.strip():
            entry["language"] = default_language

        if entry != raw_entry:
            changed = True
        normalized_players[key] = entry

    for user_id, reverse_countries in sorted(reverse.items()):
        key = str(user_id)
        if key in normalized_players:
            continue
        if len(reverse_countries) > 1:
            raise OwnershipMigrationError(
                f"unregistered player {user_id} has ambiguous reverse-only ownership "
                f"{sorted(reverse_countries)!r}"
            )
        normalized_players[key] = {
            "user_id": user_id,
            "countries": sorted(reverse_countries),
            "registered": False,
            "language": default_language,
        }
        changed = True

    if dict(players) != normalized_players:
        changed = True
    state["players"] = normalized_players
    if rebuild_reverse_index(state):
        changed = True
    return OwnershipNormalization(changed=changed, warnings=tuple(warnings))


def rebuild_reverse_index(state: MutableMapping[str, Any]) -> bool:
    countries = state.get("countries", {})
    players = state.get("players", {})
    if not isinstance(countries, MutableMapping) or not isinstance(players, Mapping):
        raise ValueError("ownership state requires country and player mappings")

    rebuilt: dict[str, list[int]] = {str(country): [] for country in countries}
    for raw_key, entry in players.items():
        if not isinstance(entry, Mapping):
            raise ValueError(f"player {raw_key!r} must be a mapping")
        user_id = _user_id(raw_key, context="player key")
        owned = entry.get("countries")
        if not isinstance(owned, list):
            raise ValueError(f"player {user_id} has no canonical countries list")
        for country in owned:
            if country not in rebuilt:
                raise ValueError(
                    f"player {user_id} references missing country {country!r}"
                )
            rebuilt[country].append(user_id)

    changed = False
    for country_name, entry in countries.items():
        if not isinstance(entry, MutableMapping):
            raise ValueError(f"country {country_name!r} must be a mapping")
        roster = sorted(set(rebuilt[str(country_name)]))
        if entry.get("players") != roster:
            entry["players"] = roster
            changed = True
    return changed


def add_country(
    state: MutableMapping[str, Any], user_id: int, country: str, *, name: str | None = None
) -> bool:
    entry = _player_for_write(state, user_id, name=name)
    owned = set(entry["countries"])
    before = set(owned)
    _require_country(state, country)
    owned.add(country)
    entry["countries"] = sorted(owned)
    rebuild_reverse_index(state)
    return owned != before


def remove_country(
    state: MutableMapping[str, Any], user_id: int, country: str
) -> bool:
    players = state.get("players", {})
    entry = players.get(str(user_id)) if isinstance(players, Mapping) else None
    if not isinstance(entry, MutableMapping):
        return False
    owned = set(entry.get("countries", []))
    changed = country in owned
    owned.discard(country)
    entry["countries"] = sorted(owned)
    rebuild_reverse_index(state)
    return changed


def replace_countries(
    state: MutableMapping[str, Any],
    user_id: int,
    countries: Iterable[str],
    *,
    name: str | None = None,
) -> bool:
    normalized_set: set[str] = set()
    for country in countries:
        if not isinstance(country, str) or not country:
            raise ValueError(f"invalid country key {country!r}")
        normalized_set.add(country)
    normalized = sorted(normalized_set)
    for country in normalized:
        _require_country(state, country)
    entry = _player_for_write(state, user_id, name=name)
    changed = entry.get("countries") != normalized
    entry["countries"] = normalized
    rebuild_reverse_index(state)
    return changed


def remove_country_from_all(
    state: MutableMapping[str, Any], country: str
) -> set[int]:
    affected: set[int] = set()
    players = state.get("players", {})
    if not isinstance(players, Mapping):
        return affected
    for raw_key, entry in players.items():
        if not isinstance(entry, MutableMapping):
            continue
        owned = set(entry.get("countries", []))
        if country in owned:
            affected.add(_user_id(raw_key, context="player key"))
            owned.remove(country)
            entry["countries"] = sorted(owned)
    return affected


def _player_for_write(
    state: MutableMapping[str, Any], user_id: int, *, name: str | None
) -> MutableMapping[str, Any]:
    players = state.setdefault("players", {})
    if not isinstance(players, MutableMapping):
        raise ValueError("players must be a mapping")
    normalized_user_id = _user_id(user_id, context="player id")
    key = str(normalized_user_id)
    entry = players.setdefault(
        key,
        {
            "user_id": normalized_user_id,
            "countries": [],
            "registered": True,
        },
    )
    if not isinstance(entry, MutableMapping):
        raise ValueError(f"player {key} must be a mapping")
    entry.setdefault("countries", [])
    entry.pop("country", None)
    if name:
        entry["name"] = name
    return entry


def _require_country(state: Mapping[str, Any], country: str) -> None:
    countries = state.get("countries", {})
    if not isinstance(country, str) or not country or country not in countries:
        raise ValueError(f"unknown country {country!r}")


def _canonical_countries(
    value: Any, *, user_id: int, known: set[str]
) -> list[str]:
    if not isinstance(value, list):
        raise OwnershipMigrationError(
            f"player {user_id} canonical countries must be a list"
        )
    owned: list[str] = []
    for country in value:
        if not isinstance(country, str) or not country:
            raise OwnershipMigrationError(
                f"player {user_id} has invalid canonical country {country!r}"
            )
        if country not in owned:
            owned.append(country)
    owned.sort()
    _validate_known(owned, user_id=user_id, known=known)
    return owned


def _validate_known(countries: Iterable[str], *, user_id: int, known: set[str]) -> None:
    missing = sorted(country for country in countries if country not in known)
    if missing:
        raise OwnershipMigrationError(
            f"player {user_id} references missing countries {missing!r}"
        )


def _legacy_country(value: Any, user_id: int) -> Optional[str]:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise OwnershipMigrationError(
            f"player {user_id} legacy country must be a string or null"
        )
    return value


def _user_id(value: Any, *, context: str) -> int:
    if isinstance(value, bool):
        raise OwnershipMigrationError(f"{context} contains invalid user id {value!r}")
    try:
        user_id = int(value)
    except (TypeError, ValueError) as exc:
        raise OwnershipMigrationError(
            f"{context} contains invalid user id {value!r}"
        ) from exc
    if user_id <= 0:
        raise OwnershipMigrationError(f"{context} contains invalid user id {value!r}")
    return user_id


__all__ = [
    "OwnershipMigrationError",
    "OwnershipNormalization",
    "add_country",
    "is_registered_player",
    "normalize_ownership",
    "player_countries",
    "player_controls_country",
    "rebuild_reverse_index",
    "remove_country",
    "remove_country_from_all",
    "replace_countries",
    "singular_player_country",
]
