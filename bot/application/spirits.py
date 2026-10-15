"""Admin lifecycle for persisted National Spirits."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import uuid4

from ..config import BotConfig
from ..database import Database
from ..domain.resolutions import normalize_resolution
from ..domain.campaign_effects import normalize_scheduled_effect
from ..domain.campaign_modifiers import normalize_campaign_modifier
from ..domain.spirits import SpiritError, normalize_spirit
from ..domain.event_facts import append_fact
from ..domain.triggers import normalize_definition, normalize_occurrence
from ..roles import role_ids_from_state


@dataclass(frozen=True)
class SpiritResult:
    status: str
    spirit: dict[str, Any] | None = None
    reference: str | None = None


def _check_revision(value: int, *, allow_zero: bool = False) -> None:
    if type(value) is not int or value < (0 if allow_zero else 1):
        raise SpiritError("expected revision must be a non-negative integer" if allow_zero
                          else "expected revision must be a positive integer")


def _check_id(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 64:
        raise SpiritError("invalid Spirit id")


def _contains_reference(value: Any, spirit_id: str) -> bool:
    if isinstance(value, Mapping):
        spirit = value.get("spirit")
        if (isinstance(spirit, Mapping) and spirit.get("id") == spirit_id
                and isinstance(spirit.get("state"), str)
                and spirit["state"] in {"active", "inactive"}):
            return True
        if (isinstance(value.get("type"), str)
                and value["type"] in {"activate_spirit", "deactivate_spirit"}
                and value.get("spirit_id") == spirit_id):
            return True
        if (isinstance(value.get("kind"), str)
                and value["kind"] in {"spirit_tick", "spirit_changed"}
                and (value.get("spirit_id") == spirit_id
                     or value.get("related_id") == spirit_id)):
            return True
        return any(_contains_reference(item, spirit_id) for item in value.values())
    return isinstance(value, list) and any(_contains_reference(item, spirit_id) for item in value)


def _reference(state: Mapping[str, Any], spirit_id: str) -> str | None:
    decisions = state.get("control_decisions", {})
    if not isinstance(decisions, Mapping):
        return "control_decisions collection is malformed"
    for country, entries in decisions.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, Mapping) and _contains_reference({
                key: entry[key] for key in ("conditions", "effects", "player_branch",
                                       "approval_stages", "resolution_effects") if key in entry
            }, spirit_id):
                return f"Control Decision in {country}"
    for key, normalizer in (("trigger_definitions", normalize_definition),
                            ("trigger_occurrences", normalize_occurrence),
                            ("resolutions", normalize_resolution)):
        records = state.get(key, {})
        if not isinstance(records, Mapping):
            return f"{key} collection is malformed"
        for record_id, record in records.items():
            try:
                normalized = normalizer(record)
            except (ValueError, TypeError, KeyError, AttributeError):
                normalized = record
            if _contains_reference(normalized, spirit_id):
                return f"{key}:{record_id}"
    for key, normalizer in (("scheduled_campaign_effects", normalize_scheduled_effect),
                            ("campaign_modifiers", normalize_campaign_modifier)):
        records = state.get(key, [])
        if not isinstance(records, list):
            return f"{key} collection is malformed"
        for record in records:
            try:
                normalized = normalizer(record)
            except (ValueError, TypeError, KeyError, AttributeError):
                normalized = record
            if _contains_reference(normalized, spirit_id):
                return f"{key}:{record.get('id', '?') if isinstance(record, Mapping) else '?'}"
    return None


class SpiritService:
    def __init__(self, database: Database, *, config: BotConfig | None = None) -> None:
        self._database = database
        self._config = config

    def _authorized(self, state: Mapping[str, Any], actor_user_id: int) -> bool:
        return type(actor_user_id) is int and actor_user_id in role_ids_from_state(
            "admin", self._config, state)

    def evidence(self, *, actor_user_id: int) -> Any:
        state = self._database.snapshot()
        if not self._authorized(state, actor_user_id):
            raise PermissionError("Admin role required")
        return state.get("spirits", {})

    def reference(self, *, actor_user_id: int, spirit_id: str) -> str | None:
        _check_id(spirit_id)
        state = self._database.snapshot()
        if not self._authorized(state, actor_user_id):
            raise PermissionError("Admin role required")
        return _reference(state, spirit_id)

    def save(self, *, actor_user_id: int, candidate: Mapping[str, Any],
             expected_revision: int = 0) -> SpiritResult:
        _check_revision(expected_revision, allow_zero=True)
        result: SpiritResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = SpiritResult("unauthorized")
                return
            records = state.get("spirits")
            retired = state.get("retired_spirit_ids")
            if not isinstance(records, dict) or not isinstance(retired, list):
                raise SpiritError("Spirit collection is malformed")
            if not isinstance(candidate, Mapping):
                raise SpiritError("Spirit candidate must be an object")
            spirit_id = candidate["id"] if "id" in candidate else uuid4().hex
            _check_id(spirit_id)
            existing = records.get(spirit_id)
            if existing is None:
                if expected_revision != 0:
                    result = SpiritResult("stale_revision")
                    return
                if spirit_id in retired or _reference(state, spirit_id):
                    result = SpiritResult("id_reserved")
                    return
                revision = 1
            else:
                try:
                    current = normalize_spirit(existing)
                except (ValueError, TypeError) as exc:
                    raise SpiritError("Spirit record is malformed") from exc
                if current["id"] != spirit_id:
                    raise SpiritError("Spirit identity is malformed")
                if current["revision"] != expected_revision:
                    result = SpiritResult("stale_revision", deepcopy(current))
                    return
                revision = current["revision"] + 1
            payload = normalize_spirit({**candidate, "id": spirit_id, "revision": revision,
                                        "modifiers": candidate.get("modifiers", {})})
            if payload["country"] not in state.get("countries", {}):
                raise SpiritError("unknown Spirit country")
            if existing is not None and payload["country"] != current["country"]:
                raise SpiritError("Spirit country cannot change")
            records[spirit_id] = payload
            if payload["active"] != (current["active"] if existing is not None else False):
                append_fact(state, "spirit_changed", source_kind="admin_spirit_save",
                            source_id=f"{spirit_id}:{revision}", cause_id=f"admin:{actor_user_id}",
                            country=payload["country"], related_id=spirit_id,
                            payload={"spirit_id": spirit_id, "active": payload["active"]})
            result = SpiritResult("created" if existing is None else "updated", deepcopy(payload))

        self._database.commit(mutate)
        assert result is not None
        return result

    def set_active(self, *, actor_user_id: int, spirit_id: str, active: bool,
                   expected_revision: int) -> SpiritResult:
        _check_id(spirit_id)
        _check_revision(expected_revision)
        if type(active) is not bool:
            raise SpiritError("active must be boolean")
        result: SpiritResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = SpiritResult("unauthorized")
                return
            records = state.get("spirits")
            if not isinstance(records, dict):
                raise SpiritError("Spirit collection is malformed")
            if spirit_id not in records:
                result = SpiritResult("not_found")
                return
            current = normalize_spirit(records[spirit_id])
            if current["id"] != spirit_id:
                raise SpiritError("Spirit identity is malformed")
            if current["revision"] != expected_revision:
                result = SpiritResult("stale_revision", deepcopy(current))
                return
            if current["active"] == active:
                result = SpiritResult("unchanged", deepcopy(current))
                return
            current["active"] = active
            current["revision"] += 1
            records[spirit_id] = current
            append_fact(state, "spirit_changed", source_kind="admin_spirit_state",
                        source_id=f"{spirit_id}:{current['revision']}",
                        cause_id=f"admin:{actor_user_id}", country=current["country"],
                        related_id=spirit_id,
                        payload={"spirit_id": spirit_id, "active": active})
            result = SpiritResult("updated", deepcopy(current))

        self._database.commit(mutate)
        assert result is not None
        return result

    def delete(self, *, actor_user_id: int, spirit_id: str,
               expected_revision: int) -> SpiritResult:
        _check_id(spirit_id)
        _check_revision(expected_revision)
        result: SpiritResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = SpiritResult("unauthorized")
                return
            records = state.get("spirits")
            retired = state.get("retired_spirit_ids")
            if not isinstance(records, dict) or not isinstance(retired, list):
                raise SpiritError("Spirit collection is malformed")
            if spirit_id not in records:
                result = SpiritResult("not_found")
                return
            current = normalize_spirit(records[spirit_id])
            if current["id"] != spirit_id:
                raise SpiritError("Spirit identity is malformed")
            if current["revision"] != expected_revision:
                result = SpiritResult("stale_revision", deepcopy(current))
                return
            reference = _reference(state, spirit_id)
            if reference:
                result = SpiritResult("referenced", deepcopy(current), reference)
                return
            del records[spirit_id]
            retired.append(spirit_id)
            if current["active"]:
                append_fact(state, "spirit_changed", source_kind="admin_spirit_delete",
                            source_id=f"{spirit_id}:{current['revision']}",
                            cause_id=f"admin:{actor_user_id}", country=current["country"],
                            related_id=spirit_id,
                            payload={"spirit_id": spirit_id, "active": False})
            result = SpiritResult("deleted", deepcopy(current))

        self._database.commit(mutate)
        assert result is not None
        return result
