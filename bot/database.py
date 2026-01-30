"""JSON-based persistent storage for the Telegram strategy bot."""
from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from copy import deepcopy
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


from .config import (
    BotConfig,
    CountryConfig,
    CountryModifiers,
    PlayerSeed,
    parse_passive_effects,
    parse_resource_caps,
    passive_effects_to_dict,
    resource_cap_to_dict,
    resource_caps_to_dict,
)
from .storage import R2Storage

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "database.json"
R2_DB_KEY = "data/database.json"


logger = logging.getLogger(__name__)


DEFAULT_DB: Dict[str, Any] = {
    "countries": {},
    "players": {},
    "trades": {},
    "global_variables": {"tension": 0, "move_number": 1},
    "sequence": {"trade_id": 1},
    "admins": [],
    "sysadmins": [],
    "tradable_resources": [],
    "settings": {
        "registration_password": "",
        "registration_password_required": True,
        "enable_i18n": False,
        "default_language": "en",
        "pending_trade_broadcasts": [],
    },
    "trade_history": [],
    "rules": {},
    "resource_caps": {},
    "passive_effects": [],
    "control_decisions": {},
    "control_decision_choices": {},
    "control_decision_history": {},
    "wars": {},
    "text_overrides": {},
    "locale_overrides": {},
}


class ControlDecisionChoiceResult(Enum):
    SAVED = "saved"
    NOT_FOUND = "not_found"
    ALREADY_USED = "already_used"


class Database:
    """Simple JSON database with file locking and atomic writes."""

    def __init__(
        self,
        path: Optional[Path] = None,
        *,
        default_language: str = "en",
        cloud_storage: Optional[R2Storage] = None,
    ) -> None:
        self.path = path or DATA_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._had_tradable_resources_key = False
        self._pending_write_after_load = False
        self._batch_depth = 0
        self._pending_batch_write = False
        self.default_language = (default_language or "en").strip() or "en"
        self.cloud_storage = cloud_storage or R2Storage.from_env()
        if not self.cloud_storage:
            logger.info("R2 disabled or misconfigured; using local JSON storage only")
        self._restore_from_r2()
        self._data = self._load()
        if self._pending_write_after_load:
            self._write()
            self._pending_write_after_load = False

    # ------------------------------------------------------------------
    # Internal helpers
    def _normalise_resource_caps(self, raw: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        if not isinstance(raw, dict):
            return {}
        parsed = parse_resource_caps(raw)
        return {name: resource_cap_to_dict(cap) for name, cap in parsed.items()}

    def _normalise_passive_effects(self, raw: Optional[Any]) -> List[Dict[str, Any]]:
        parsed = parse_passive_effects(raw)
        return passive_effects_to_dict(parsed)

    def _normalise_control_decisions(
        self, raw: Optional[Dict[str, Any]]
    ) -> Dict[str, List[Dict[str, Any]]]:
        if not isinstance(raw, dict):
            return {}
        normalised: Dict[str, List[Dict[str, Any]]] = {}
        for country, entries in raw.items():
            if not isinstance(entries, list):
                continue
            cleaned: List[Dict[str, Any]] = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                try:
                    number = int(entry.get("number"))
                except (TypeError, ValueError):
                    continue
                name = str(entry.get("name", "")).strip()
                description = str(entry.get("description", "")).strip()
                enabled = bool(entry.get("enabled", True))
                max_uses_raw = entry.get("max_uses")
                if max_uses_raw is None:
                    if "one_time" in entry:
                        max_uses = 1 if bool(entry.get("one_time", False)) else 0
                    else:
                        max_uses = 1
                else:
                    try:
                        max_uses = int(max_uses_raw)
                    except (TypeError, ValueError):
                        max_uses = 1
                if max_uses < 0:
                    max_uses = 0
                changes_raw = entry.get("resource_changes", {})
                if not isinstance(changes_raw, dict):
                    changes_raw = {}
                changes: Dict[str, int] = {}
                for res, delta in changes_raw.items():
                    if res is None:
                        continue
                    res_name = str(res).strip()
                    if not res_name:
                        continue
                    try:
                        changes[res_name] = int(delta)
                    except (TypeError, ValueError):
                        continue
                global_raw = entry.get("global_changes", {})
                if not isinstance(global_raw, dict):
                    global_raw = {}
                global_changes: Dict[str, int] = {}
                for variable, delta in global_raw.items():
                    if variable is None:
                        continue
                    variable_name = str(variable).strip()
                    if not variable_name:
                        continue
                    try:
                        global_changes[variable_name] = int(delta)
                    except (TypeError, ValueError):
                        continue
                country_changes_raw = entry.get("country_resource_changes", {})
                if not isinstance(country_changes_raw, dict):
                    country_changes_raw = {}
                country_resource_changes: Dict[str, Dict[str, int]] = {}
                for target_country, resources in country_changes_raw.items():
                    if target_country is None:
                        continue
                    target_country_name = str(target_country).strip()
                    if not target_country_name:
                        continue
                    if not isinstance(resources, dict):
                        continue
                    parsed_resources: Dict[str, int] = {}
                    for res, delta in resources.items():
                        if res is None:
                            continue
                        res_name = str(res).strip()
                        if not res_name:
                            continue
                        try:
                            parsed_resources[res_name] = int(delta)
                        except (TypeError, ValueError):
                            continue
                    if parsed_resources:
                        country_resource_changes[target_country_name] = parsed_resources
                conditions: List[str] = []
                raw_conditions = entry.get("conditions")
                if isinstance(raw_conditions, str):
                    condition_text = raw_conditions.strip()
                    if condition_text:
                        conditions.append(condition_text)
                elif isinstance(raw_conditions, list):
                    for condition in raw_conditions:
                        if condition is None:
                            continue
                        condition_text = str(condition).strip()
                        if condition_text:
                            conditions.append(condition_text)
                cleaned.append(
                    {
                        "number": number,
                        "name": name,
                        "description": description,
                        "enabled": enabled,
                        "max_uses": max_uses,
                        "resource_changes": changes,
                        "global_changes": global_changes,
                        "country_resource_changes": country_resource_changes,
                        "conditions": conditions,
                    }
                )
            if cleaned:
                cleaned.sort(key=lambda item: item.get("number", 0))
                normalised[country] = cleaned
        return normalised

    def _normalise_control_decision_history(
        self, raw: Optional[Dict[str, Any]]
    ) -> Dict[str, Dict[int, int]]:
        if not isinstance(raw, dict):
            return {}
        normalised: Dict[str, Dict[int, int]] = {}
        for country, entries in raw.items():
            counts: Dict[int, int] = {}
            if isinstance(entries, dict):
                for key, value in entries.items():
                    try:
                        number = int(key)
                        count = int(value)
                    except (TypeError, ValueError):
                        continue
                    if count <= 0:
                        continue
                    counts[number] = count
            elif isinstance(entries, list):
                for value in entries:
                    try:
                        number = int(value)
                    except (TypeError, ValueError):
                        continue
                    counts[number] = counts.get(number, 0) + 1
            else:
                continue
            if counts:
                normalised[str(country)] = dict(sorted(counts.items()))
        return normalised

    def _normalise_decision_markers(
        self, markers: Optional[Dict[str, Dict[str, Any]]]
    ) -> Dict[str, Dict[str, int]]:
        if not isinstance(markers, dict):
            return {}
        normalised: Dict[str, Dict[str, int]] = {}
        for country, meta in markers.items():
            if not isinstance(meta, dict):
                continue
            try:
                number = int(meta.get("number"))
            except (TypeError, ValueError):
                continue
            try:
                move = int(meta.get("move"))
            except (TypeError, ValueError):
                move = None
            entry: Dict[str, int] = {"number": number}
            if move is not None:
                entry["move"] = move
            normalised[str(country)] = entry
        return normalised

    def _normalise_locale_overrides(
        self, raw: Optional[Dict[str, Any]]
    ) -> Dict[str, Dict[str, Dict[str, str]]]:
        normalized_overrides: Dict[str, Dict[str, Dict[str, str]]] = {}
        if not isinstance(raw, dict):
            return normalized_overrides
        for language, contexts in raw.items():
            if not isinstance(contexts, dict):
                continue
            language_key = str(language).strip().lower()
            if not language_key:
                continue
            normalized_contexts: Dict[str, Dict[str, str]] = {}
            for context_name, entries in contexts.items():
                if not isinstance(entries, dict):
                    continue
                context_key = str(context_name).strip()
                if not context_key:
                    continue
                normalized_entries: Dict[str, str] = {}
                for entry_key, entry_value in entries.items():
                    if entry_key is None:
                        continue
                    entry_key_str = str(entry_key).strip()
                    if not entry_key_str:
                        continue
                    if not isinstance(entry_value, str):
                        continue
                    normalized_entries[entry_key_str] = entry_value
                if normalized_entries:
                    normalized_contexts[context_key] = normalized_entries
            if normalized_contexts:
                normalized_overrides[language_key] = normalized_contexts
        return normalized_overrides

    def _normalise_wars(self, raw: Optional[Any]) -> Dict[str, Dict[str, Any]]:
        wars: Dict[str, Dict[str, Any]] = {}
        if isinstance(raw, dict):
            items = list(raw.items())
        elif isinstance(raw, list):
            items = [(None, entry) for entry in raw if isinstance(entry, dict)]
        else:
            return wars

        for key, entry in items:
            if not isinstance(entry, dict):
                continue
            countries_raw = entry.get("countries", [])
            if not isinstance(countries_raw, list):
                continue
            countries: List[str] = []
            for country in countries_raw:
                name = str(country or "").strip()
                if name and name not in countries:
                    countries.append(name)
            if len(countries) != 2:
                continue
            countries = sorted(countries)
            war_key = str(key or "").strip() or "|".join(countries)
            try:
                started_at = float(entry.get("started_at", time.time()))
            except (TypeError, ValueError):
                started_at = time.time()
                self._pending_write_after_load = True
            ended_at_value = entry.get("ended_at")
            ended_at: Optional[float]
            if ended_at_value is None:
                ended_at = None
            else:
                try:
                    ended_at = float(ended_at_value)
                except (TypeError, ValueError):
                    ended_at = None
                    self._pending_write_after_load = True
            try:
                started_by = int(entry.get("started_by"))
            except (TypeError, ValueError):
                started_by = None
            try:
                ended_by = int(entry.get("ended_by")) if ended_at is not None else None
            except (TypeError, ValueError):
                ended_by = None
            start_markers = self._normalise_decision_markers(
                entry.get("start_decisions")
            )
            end_markers = self._normalise_decision_markers(entry.get("end_decisions"))
            end_reason = entry.get("end_reason")
            if isinstance(end_reason, str):
                end_reason = end_reason.strip()
            else:
                end_reason = None
            end_metadata = entry.get("end_metadata")
            if not isinstance(end_metadata, dict):
                end_metadata = {}
            wars[war_key] = {
                "countries": countries,
                "started_at": started_at,
                "ended_at": ended_at,
                "started_by": started_by,
                "ended_by": ended_by,
                "start_decisions": start_markers,
                "end_decisions": end_markers,
                "end_reason": end_reason,
                "end_metadata": end_metadata,
            }
        return wars

    def _normalize_payload(self, data: Dict[str, Any]) -> tuple[Dict[str, Any], bool, bool]:
        pending_write = False
        had_tradable_resources_key = "tradable_resources" in data
        if not isinstance(data.get("tradable_resources"), list):
            data["tradable_resources"] = []

        settings = data.get("settings")
        if not isinstance(settings, dict):
            settings = {}
            pending_write = True
        legacy_password = ""
        if "enable_i18n" not in settings:
            settings["enable_i18n"] = DEFAULT_DB["settings"]["enable_i18n"]
            pending_write = True
        enable_i18n = settings.get("enable_i18n")
        if not isinstance(enable_i18n, bool):
            settings["enable_i18n"] = DEFAULT_DB["settings"]["enable_i18n"]
            pending_write = True
        if "default_language" not in settings:
            settings["default_language"] = self.default_language
            pending_write = True
        default_language = settings.get("default_language")
        if not isinstance(default_language, str) or not default_language.strip():
            settings["default_language"] = self.default_language
            pending_write = True
        global_vars = data.get("global_variables")
        if isinstance(global_vars, dict) and "registration_password" in global_vars:
            legacy_value = global_vars.pop("registration_password", "")
            legacy_password = legacy_value if isinstance(legacy_value, str) else ""
            pending_write = True
        if legacy_password:
            settings.setdefault("registration_password", legacy_password)
        if "registration_password" not in settings:
            settings["registration_password"] = DEFAULT_DB["settings"]["registration_password"]
            pending_write = True
        if "registration_password_required" not in settings:
            settings["registration_password_required"] = DEFAULT_DB["settings"][
                "registration_password_required"
            ]
            pending_write = True
        password_required = settings.get("registration_password_required")
        if not isinstance(password_required, bool):
            settings["registration_password_required"] = DEFAULT_DB["settings"][
                "registration_password_required"
            ]
            pending_write = True
        data["settings"] = settings

        global_vars = data.setdefault("global_variables", {})
        move_value = global_vars.get("move_number")
        try:
            move_number = int(move_value)
        except (TypeError, ValueError):
            move_number = DEFAULT_DB["global_variables"].get("move_number", 1)
            pending_write = True
        if move_number < 1:
            move_number = 1
            pending_write = True
        global_vars["move_number"] = move_number

        sysadmins = data.get("sysadmins")
        if not isinstance(sysadmins, list):
            data["sysadmins"] = []
            pending_write = True
        rules = data.get("rules")
        normalized_rules: Dict[str, Dict[str, Any]] = {}
        if isinstance(rules, dict):
            for name, entry in rules.items():
                if isinstance(entry, dict):
                    enabled = bool(entry.get("enabled", False))
                    modifiers = entry.get("modifiers", {})
                    if not isinstance(modifiers, dict):
                        modifiers = {}
                        pending_write = True
                    normalized_rules[name] = {
                        "enabled": enabled,
                        "modifiers": modifiers,
                    }
                elif isinstance(entry, bool):
                    normalized_rules[name] = {"enabled": bool(entry), "modifiers": {}}
                    pending_write = True
            if normalized_rules != rules:
                data["rules"] = normalized_rules
                pending_write = True
            else:
                data["rules"] = dict(rules)
        else:
            data["rules"] = {}
            if rules not in (None, {}):
                pending_write = True

        raw_passive_effects = data.get("passive_effects")
        normalised_passive_effects = self._normalise_passive_effects(raw_passive_effects)
        if normalised_passive_effects != (raw_passive_effects if isinstance(raw_passive_effects, list) else []):
            pending_write = True
        data["passive_effects"] = normalised_passive_effects

        raw_caps = data.get("resource_caps")
        legacy_caps: Dict[str, Any] = {}
        for legacy_key in ("divisions_per_steel", "ships_per_oil"):
            if legacy_key in data:
                legacy_caps[legacy_key] = data.pop(legacy_key)
                pending_write = True
        if isinstance(raw_caps, dict):
            legacy_caps.update(raw_caps)
        elif raw_caps not in (None, {}):
            pending_write = True
        normalised_caps = self._normalise_resource_caps(legacy_caps)
        if normalised_caps != legacy_caps:
            pending_write = True
        data["resource_caps"] = normalised_caps

        control_decisions = self._normalise_control_decisions(
            data.get("control_decisions")
        )
        if control_decisions != data.get("control_decisions"):
            pending_write = True
        data["control_decisions"] = control_decisions
        raw_choices = data.get("control_decision_choices")
        choices: Dict[str, Dict[str, int]] = {}
        if isinstance(raw_choices, dict):
            for country, entry in raw_choices.items():
                if not isinstance(entry, dict):
                    continue
                try:
                    number = int(entry.get("number"))
                    move_number = int(entry.get("move", global_vars["move_number"]))
                except (TypeError, ValueError):
                    continue
                choices[country] = {"number": number, "move": move_number}
        if choices != raw_choices:
            pending_write = True
        data["control_decision_choices"] = choices
        control_decision_history = self._normalise_control_decision_history(
            data.get("control_decision_history")
        )
        if control_decision_history != data.get("control_decision_history"):
            pending_write = True
        data["control_decision_history"] = control_decision_history
        wars = self._normalise_wars(data.get("wars"))
        if wars != data.get("wars"):
            pending_write = True
        data["wars"] = wars
        text_overrides = data.get("text_overrides")
        normalized_text_overrides = self._normalise_locale_overrides(text_overrides)
        if normalized_text_overrides != (text_overrides if isinstance(text_overrides, dict) else {}):
            pending_write = True
        data["text_overrides"] = normalized_text_overrides
        locale_overrides = data.get("locale_overrides")
        normalized_locale_overrides = self._normalise_locale_overrides(locale_overrides)
        if not normalized_locale_overrides and normalized_text_overrides:
            normalized_locale_overrides = deepcopy(normalized_text_overrides)
            pending_write = True
        if normalized_locale_overrides != (locale_overrides if isinstance(locale_overrides, dict) else {}):
            pending_write = True
        data["locale_overrides"] = normalized_locale_overrides
        players = data.get("players")
        if isinstance(players, dict):
            for info in players.values():
                if not isinstance(info, dict):
                    continue
                language = info.get("language")
                if isinstance(language, str) and language.strip():
                    continue
                info["language"] = self.default_language
                pending_write = True
        countries = data.get("countries")
        if isinstance(countries, dict):
            for entry in countries.values():
                if not isinstance(entry, dict):
                    continue
                goal = entry.get("national_goal")
                if not isinstance(goal, str):
                    entry["national_goal"] = ""
                    pending_write = True
                description = entry.get("description")
                if not isinstance(description, str):
                    entry["description"] = ""
                    pending_write = True
        return data, pending_write, had_tradable_resources_key

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            self._had_tradable_resources_key = False
            payload = deepcopy(DEFAULT_DB)
            settings = payload.setdefault("settings", {})
            settings["default_language"] = self.default_language
            settings["enable_i18n"] = DEFAULT_DB["settings"].get("enable_i18n", False)
            return payload
        with self.path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
            data, pending_write, had_tradable_resources_key = self._normalize_payload(data)
            self._had_tradable_resources_key = had_tradable_resources_key
            self._pending_write_after_load = pending_write
            return data

    def _write(self) -> None:
        tmp_path = self.path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as fh:
            json.dump(self._data, fh, indent=2, ensure_ascii=False)
        tmp_path.replace(self.path)
        self._sync_to_r2()

    def _restore_from_r2(self) -> None:
        if not self.cloud_storage:
            return
        try:
            logger.info(
                "Attempting to restore database from R2 bucket %s with key %s",
                self.cloud_storage.config.bucket,
                R2_DB_KEY,
            )
            restored = self.cloud_storage.download_to_file(R2_DB_KEY, self.path)
            if restored:
                logger.info("Restored database from R2 into %s", self.path)
            else:
                logger.info("R2 restore unavailable; continuing with local data at %s", self.path)
        except Exception:
            logger.exception(
                "R2 restore skipped due to error; falling back to local data"
            )

    def _sync_to_r2(self) -> None:
        if not self.cloud_storage:
            return
        try:
            logger.info(
                "Syncing database to R2 bucket %s with key %s",
                self.cloud_storage.config.bucket,
                R2_DB_KEY,
            )
            uploaded = self.cloud_storage.upload_file(self.path, R2_DB_KEY)
            if uploaded:
                logger.info("Database synced to R2 at key %s", R2_DB_KEY)
            else:
                logger.warning(
                    "R2 sync skipped due to missing permissions or connectivity; local copy remains the source of truth"
                )
        except Exception:
            logger.exception(
                "Failed to sync database to R2; continuing with local copy"
            )

    # ------------------------------------------------------------------
    # Public API
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy(self._data)

    def replace_data(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(snapshot, dict):
            raise ValueError("Database snapshot must be a JSON object")
        data = deepcopy(DEFAULT_DB)
        for key, value in snapshot.items():
            data[key] = value
        normalised, _, had_tradable_resources_key = self._normalize_payload(data)
        with self._lock:
            self._data = normalised
            self._had_tradable_resources_key = had_tradable_resources_key
            self._write()
            return deepcopy(self._data)

    def update(self, mutator, *, defer_sync: bool = False) -> Dict[str, Any]:
        """Apply *mutator* to the database and persist it."""

        with self._lock:
            mutator(self._data)
            if defer_sync or self._batch_depth > 0:
                self._pending_batch_write = True
            else:
                self._write()
            return deepcopy(self._data)

    @contextmanager
    def batch_update(self) -> Iterable[None]:
        with self._lock:
            self._batch_depth += 1
        try:
            yield
        finally:
            with self._lock:
                self._batch_depth = max(0, self._batch_depth - 1)
                if self._batch_depth == 0 and self._pending_batch_write:
                    self._pending_batch_write = False
                    self._write()

    def get_resource_caps(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            caps = self._data.setdefault("resource_caps", {})
            return deepcopy(caps)

    def set_resource_cap(self, resource: str, cap: Dict[str, Any]) -> Dict[str, Any]:
        resource_name = (resource or "").strip()
        if not resource_name:
            raise ValueError("resource name must be provided")
        parsed = parse_resource_caps({resource_name: cap})
        if resource_name not in parsed:
            raise ValueError("invalid resource cap definition")
        payload = resource_cap_to_dict(parsed[resource_name])

        def mutator(data: Dict[str, Any]) -> None:
            caps = data.setdefault("resource_caps", {})
            caps[resource_name] = payload

        self.update(mutator)
        return payload

    def delete_resource_cap(self, resource: str) -> bool:
        resource_name = (resource or "").strip()
        if not resource_name:
            return False
        result = {"deleted": False}

        def mutator(data: Dict[str, Any]) -> None:
            caps = data.setdefault("resource_caps", {})
            if resource_name in caps:
                caps.pop(resource_name, None)
                result["deleted"] = True

        self.update(mutator)
        return result["deleted"]

    def get_registration_password(self) -> str:
        with self._lock:
            settings = self._data.setdefault("settings", {})
            password = settings.get("registration_password", "")
            if not isinstance(password, str):
                password = ""
                settings["registration_password"] = password
                self._write()
            return password

    def set_registration_password(self, password: Optional[str]) -> str:
        normalized = (password or "").strip()

        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings["registration_password"] = normalized

        self.update(mutator)
        return normalized

    def get_registration_password_required(self) -> bool:
        with self._lock:
            settings = self._data.setdefault("settings", {})
            required = settings.get("registration_password_required")
            if not isinstance(required, bool):
                required = DEFAULT_DB["settings"]["registration_password_required"]
                settings["registration_password_required"] = required
                self._write()
            return required

    def set_registration_password_required(self, enabled: bool) -> bool:
        normalized = bool(enabled)

        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings["registration_password_required"] = normalized

        self.update(mutator)
        return normalized

    def get_enable_i18n(self) -> bool:
        with self._lock:
            settings = self._data.setdefault("settings", {})
            enabled = settings.get("enable_i18n")
            if not isinstance(enabled, bool):
                enabled = DEFAULT_DB["settings"]["enable_i18n"]
                settings["enable_i18n"] = enabled
                self._write()
            return enabled

    def set_enable_i18n(self, enabled: bool) -> bool:
        normalized = bool(enabled)

        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings["enable_i18n"] = normalized

        self.update(mutator)
        return normalized

    def get_locale_overrides(self, language: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            overrides = self._data.setdefault("locale_overrides", {})
            if language is None:
                return deepcopy(overrides)
            normalized_language = str(language or "").strip().lower()
            if not normalized_language:
                return {}
            entries = overrides.get(normalized_language, {})
            if isinstance(entries, dict):
                return deepcopy(entries)
            return {}

    def get_locale_override(self, language: str, context: str, key: str) -> Optional[str]:
        normalized_language = str(language or "").strip().lower()
        normalized_context = str(context or "").strip()
        normalized_key = str(key or "").strip()
        if not normalized_language or not normalized_context or not normalized_key:
            return None
        with self._lock:
            overrides = self._data.setdefault("locale_overrides", {})
            contexts = overrides.get(normalized_language, {})
            if not isinstance(contexts, dict):
                return None
            entries = contexts.get(normalized_context, {})
            if not isinstance(entries, dict):
                return None
            value = entries.get(normalized_key)
            return value if isinstance(value, str) else None

    def list_locale_override_contexts(self, language: str) -> List[str]:
        normalized_language = str(language or "").strip().lower()
        if not normalized_language:
            return []
        with self._lock:
            overrides = self._data.setdefault("locale_overrides", {})
            contexts = overrides.get(normalized_language, {})
            if not isinstance(contexts, dict):
                return []
            return sorted(contexts.keys())

    def list_locale_override_keys(self, language: str, context: str) -> List[str]:
        normalized_language = str(language or "").strip().lower()
        normalized_context = str(context or "").strip()
        if not normalized_language or not normalized_context:
            return []
        with self._lock:
            overrides = self._data.setdefault("locale_overrides", {})
            contexts = overrides.get(normalized_language, {})
            if not isinstance(contexts, dict):
                return []
            entries = contexts.get(normalized_context, {})
            if not isinstance(entries, dict):
                return []
            return sorted(entries.keys())

    def set_locale_override(
        self, language: str, context: str, key: str, value: str
    ) -> str:
        normalized_language = str(language or "").strip().lower()
        normalized_context = str(context or "").strip()
        normalized_key = str(key or "").strip()
        normalized_value = str(value or "")
        if not normalized_language or not normalized_context or not normalized_key:
            raise ValueError("language, context, and key must be provided")

        def mutator(data: Dict[str, Any]) -> None:
            overrides = data.setdefault("locale_overrides", {})
            language_entries = overrides.setdefault(normalized_language, {})
            context_entries = language_entries.setdefault(normalized_context, {})
            context_entries[normalized_key] = normalized_value

        self.update(mutator)
        return normalized_value

    def remove_locale_override(self, language: str, context: str, key: str) -> bool:
        normalized_language = str(language or "").strip().lower()
        normalized_context = str(context or "").strip()
        normalized_key = str(key or "").strip()
        if not normalized_language or not normalized_context or not normalized_key:
            return False
        removed = {"value": False}

        def mutator(data: Dict[str, Any]) -> None:
            overrides = data.setdefault("locale_overrides", {})
            language_entries = overrides.get(normalized_language)
            if not isinstance(language_entries, dict):
                return
            context_entries = language_entries.get(normalized_context)
            if not isinstance(context_entries, dict):
                return
            if normalized_key in context_entries:
                context_entries.pop(normalized_key, None)
                removed["value"] = True
            if context_entries == {}:
                language_entries.pop(normalized_context, None)
            if language_entries == {}:
                overrides.pop(normalized_language, None)

        self.update(mutator)
        return removed["value"]

    def get_text_overrides(self, language: Optional[str] = None) -> Dict[str, Any]:
        return self.get_locale_overrides(language)

    def set_text_override(
        self, language: str, context: str, key: str, value: str
    ) -> str:
        return self.set_locale_override(language, context, key, value)

    def remove_text_override(self, language: str, context: str, key: str) -> bool:
        return self.remove_locale_override(language, context, key)

    def get_default_language(self) -> str:
        with self._lock:
            settings = self._data.setdefault("settings", {})
            language = settings.get("default_language")
            if not isinstance(language, str) or not language.strip():
                language = self.default_language
                settings["default_language"] = language
                self._write()
            return language

    def set_default_language(self, language: str) -> str:
        normalized = (language or "en").strip() or "en"

        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings["default_language"] = normalized

        self.update(mutator)
        self.default_language = normalized
        return normalized

    # Control decisions -------------------------------------------------
    def list_control_decisions(self, country: str) -> List[Dict[str, Any]]:
        with self._lock:
            decisions = self._data.setdefault("control_decisions", {}).get(country, [])
            return deepcopy(sorted(decisions, key=lambda item: item.get("number", 0)))

    def next_control_decision_number(self, country: str) -> int:
        decisions = self.list_control_decisions(country)
        if not decisions:
            return 1
        return int(max(int(entry.get("number", 0)) for entry in decisions) + 1)

    def upsert_control_decision(self, country: str, decision: Dict[str, Any]) -> Dict[str, Any]:
        try:
            number = int(decision.get("number"))
        except (TypeError, ValueError) as exc:
            raise ValueError("decision number must be an integer") from exc
        name = str(decision.get("name", "")).strip()
        description = str(decision.get("description", "")).strip()
        changes_raw = decision.get("resource_changes", {})
        if not isinstance(changes_raw, dict):
            raise ValueError("resource_changes must be a mapping")
        changes: Dict[str, int] = {}
        for resource, delta in changes_raw.items():
            if resource is None:
                continue
            key = str(resource).strip()
            if not key:
                continue
            try:
                changes[key] = int(delta)
            except (TypeError, ValueError) as exc:
                raise ValueError("resource change values must be integers") from exc
        global_raw = decision.get("global_changes", {})
        if not isinstance(global_raw, dict):
            raise ValueError("global_changes must be a mapping")
        global_changes: Dict[str, int] = {}
        for variable, delta in global_raw.items():
            if variable is None:
                continue
            key = str(variable).strip()
            if not key:
                continue
            try:
                global_changes[key] = int(delta)
            except (TypeError, ValueError) as exc:
                raise ValueError("global change values must be integers") from exc
        country_changes_raw = decision.get("country_resource_changes", {})
        if isinstance(country_changes_raw, list):
            country_changes_entries = country_changes_raw
        elif isinstance(country_changes_raw, dict):
            country_changes_entries = [
                {"country": country_name, "resources": resources}
                for country_name, resources in country_changes_raw.items()
            ]
        else:
            raise ValueError("country_resource_changes must be a mapping or list")
        country_resource_changes: Dict[str, Dict[str, int]] = {}
        for entry in country_changes_entries:
            if not isinstance(entry, dict):
                continue
            country_name = str(entry.get("country", "")).strip()
            if not country_name:
                continue
            resources = entry.get("resources")
            if isinstance(resources, dict):
                resource_items = resources.items()
            else:
                resource = entry.get("resource")
                delta = entry.get("delta")
                resource_items = [(resource, delta)]
            for resource, delta in resource_items:
                if resource is None:
                    continue
                resource_key = str(resource).strip()
                if not resource_key:
                    continue
                try:
                    country_resource_changes.setdefault(country_name, {})[resource_key] = int(delta)
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        "country resource change values must be integers"
                    ) from exc
        conditions: List[str] = []
        raw_conditions = decision.get("conditions")
        if isinstance(raw_conditions, str):
            condition_text = raw_conditions.strip()
            if condition_text:
                conditions.append(condition_text)
        elif isinstance(raw_conditions, list):
            for condition in raw_conditions:
                if condition is None:
                    continue
                condition_text = str(condition).strip()
                if condition_text:
                    conditions.append(condition_text)
        enabled = bool(decision.get("enabled", True))
        if "max_uses" in decision:
            max_uses_raw = decision.get("max_uses")
        elif "one_time" in decision:
            max_uses_raw = 1 if bool(decision.get("one_time", False)) else 0
        else:
            max_uses_raw = 1
        try:
            max_uses = int(max_uses_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("max_uses must be an integer") from exc
        if max_uses < 0:
            max_uses = 0
        payload = {
            "number": number,
            "name": name,
            "description": description,
            "enabled": enabled,
            "max_uses": max_uses,
            "resource_changes": changes,
            "global_changes": global_changes,
            "country_resource_changes": country_resource_changes,
            "conditions": conditions,
        }

        def mutator(data: Dict[str, Any]) -> None:
            entries = data.setdefault("control_decisions", {}).setdefault(country, [])
            replaced = False
            for idx, entry in enumerate(entries):
                try:
                    entry_number = int(entry.get("number"))
                except (TypeError, ValueError):
                    entry_number = None
                if entry_number == number:
                    entries[idx] = payload
                    replaced = True
                    break
            if not replaced:
                entries.append(payload)
            entries.sort(key=lambda item: item.get("number", 0))

        self.update(mutator)
        return payload

    def delete_control_decision(self, country: str, number: int) -> bool:
        result = {"deleted": False}

        def mutator(data: Dict[str, Any]) -> None:
            entries = data.setdefault("control_decisions", {}).setdefault(country, [])
            before = len(entries)
            entries[:] = [
                entry
                for entry in entries
                if int(entry.get("number", -1)) != int(number)
            ]
            if len(entries) != before:
                result["deleted"] = True
            choices = data.setdefault("control_decision_choices", {})
            selected = choices.get(country)
            if selected and int(selected.get("number", -1)) == int(number):
                choices.pop(country, None)

        self.update(mutator)
        return result["deleted"]

    def set_control_decision_choice(
        self, country: str, number: int, move: int
    ) -> ControlDecisionChoiceResult:
        with self._lock:
            decisions = self._data.setdefault("control_decisions", {}).get(country, [])
            entry = next(
                (
                    decision
                    for decision in decisions
                    if int(decision.get("number", -1)) == int(number)
                ),
                None,
            )
            if entry is None:
                return ControlDecisionChoiceResult.NOT_FOUND
            if entry.get("enabled", True) is False:
                return ControlDecisionChoiceResult.NOT_FOUND
            history = self._data.setdefault("control_decision_history", {})
            raw_counts = history.get(country, {})
            counts: Dict[int, int] = {}
            if isinstance(raw_counts, dict):
                for key, value in raw_counts.items():
                    try:
                        count_number = int(key)
                        count_value = int(value)
                    except (TypeError, ValueError):
                        continue
                    counts[count_number] = count_value
            elif isinstance(raw_counts, list):
                for value in raw_counts:
                    try:
                        count_number = int(value)
                    except (TypeError, ValueError):
                        continue
                    counts[count_number] = counts.get(count_number, 0) + 1
            try:
                max_uses = int(entry.get("max_uses", 1))
            except (TypeError, ValueError):
                max_uses = 1
            if max_uses > 0 and counts.get(int(number), 0) >= max_uses:
                return ControlDecisionChoiceResult.ALREADY_USED

            def mutator(data: Dict[str, Any]) -> None:
                choices = data.setdefault("control_decision_choices", {})
                choices[country] = {"number": int(number), "move": int(move)}

            self.update(mutator)
            return ControlDecisionChoiceResult.SAVED

    def clear_control_decision_choice(self, country: str) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            choices = data.setdefault("control_decision_choices", {})
            choices.pop(country, None)

        self.update(mutator)

    def get_control_decision_choices(self) -> Dict[str, Dict[str, int]]:
        with self._lock:
            choices = self._data.setdefault("control_decision_choices", {})
            return deepcopy(choices)

    # War helpers ------------------------------------------------------
    def _war_key(self, country_a: str, country_b: str) -> str:
        return "|".join(sorted([str(country_a).strip(), str(country_b).strip()]))

    def _clean_decision_markers(
        self, markers: Optional[Dict[str, Dict[str, Any]]]
    ) -> Dict[str, Dict[str, int]]:
        cleaned: Dict[str, Dict[str, int]] = {}
        if not isinstance(markers, dict):
            return cleaned
        for country, entry in markers.items():
            if not isinstance(entry, dict):
                continue
            try:
                number = int(entry.get("number"))
            except (TypeError, ValueError):
                continue
            marker: Dict[str, int] = {"number": number}
            try:
                move = int(entry.get("move"))
            except (TypeError, ValueError):
                move = None
            if move is not None:
                marker["move"] = move
            cleaned[str(country)] = marker
        return cleaned

    def list_wars(self, *, include_inactive: bool = True) -> List[Dict[str, Any]]:
        with self._lock:
            wars = []
            for key, entry in self._data.setdefault("wars", {}).items():
                if not include_inactive and entry.get("ended_at") is not None:
                    continue
                payload = deepcopy(entry)
                payload.setdefault("key", key)
                wars.append(payload)
            wars.sort(key=lambda w: w.get("started_at", 0))
            return wars

    def get_war(self, country_a: str, country_b: str) -> Optional[Dict[str, Any]]:
        key = self._war_key(country_a, country_b)
        with self._lock:
            entry = self._data.setdefault("wars", {}).get(key)
            return deepcopy(entry) if entry else None

    def get_war_by_key(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            entry = self._data.setdefault("wars", {}).get(key)
            return deepcopy(entry) if entry else None

    def start_war(
        self,
        country_a: str,
        country_b: str,
        *,
        started_by: Optional[int] = None,
        start_decisions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        key = self._war_key(country_a, country_b)
        timestamp = time.time()
        result: Dict[str, Any] = {}

        def mutator(data: Dict[str, Any]) -> None:
            wars = data.setdefault("wars", {})
            existing = wars.get(key)
            if existing and existing.get("ended_at") is None:
                result.update(deepcopy(existing))
                result.setdefault("key", key)
                return
            entry = {
                "countries": sorted([str(country_a), str(country_b)]),
                "started_at": timestamp,
                "ended_at": None,
                "started_by": int(started_by) if started_by is not None else None,
                "ended_by": None,
                "start_decisions": self._clean_decision_markers(start_decisions),
                "end_decisions": {},
                "end_reason": None,
                "end_metadata": {},
            }
            wars[key] = entry
            result.update(deepcopy(entry))
            result["key"] = key

        self.update(mutator)
        return result

    def end_war(
        self,
        country_a: str,
        country_b: str,
        *,
        ended_by: Optional[int] = None,
        end_decisions: Optional[Dict[str, Dict[str, Any]]] = None,
        reason: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        defer_sync: bool = False,
    ) -> Optional[Dict[str, Any]]:
        key = self._war_key(country_a, country_b)
        timestamp = time.time()
        result: Dict[str, Any] = {}

        def mutator(data: Dict[str, Any]) -> None:
            wars = data.setdefault("wars", {})
            entry = wars.get(key)
            if not entry:
                return
            if entry.get("ended_at") is None:
                entry["ended_at"] = timestamp
            entry["ended_by"] = int(ended_by) if ended_by is not None else entry.get(
                "ended_by"
            )
            entry["end_decisions"] = self._clean_decision_markers(end_decisions)
            entry["end_reason"] = reason or entry.get("end_reason")
            if metadata is not None:
                entry["end_metadata"] = dict(metadata)
            result.update(deepcopy(entry))
            result.setdefault("key", key)

        self.update(mutator, defer_sync=defer_sync)
        return result or None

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
            wars = data.setdefault("wars", {})
            to_remove = [
                key
                for key, entry in wars.items()
                if name in entry.get("countries", [])
            ]
            for key in to_remove:
                wars.pop(key, None)

        self.update(mutator)

    def assign_player(self, user_id: int, country: str, name: Optional[str] = None) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            # Ensure 'players' key exists
            if "players" not in data:
                data["players"] = {}
            info = data["players"].setdefault(str(user_id), {"user_id": user_id})
            previous_country = info.get("country")
            if previous_country and previous_country in data["countries"]:
                players = data["countries"][previous_country].setdefault("players", [])
                if user_id in players:
                    data["countries"][previous_country]["players"] = [
                        pid for pid in players if pid != user_id
                    ]
            info["country"] = country
            if name:
                info["name"] = name
            info.setdefault("language", self.default_language)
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
            countries = data.get("countries", {}) if isinstance(data.get("countries"), dict) else {}
            matched_country: Optional[str] = None
            for country_name in sorted(countries):
                country_info = countries.get(country_name)
                if not isinstance(country_info, dict):
                    continue
                players_list = country_info.get("players", [])
                if isinstance(players_list, list) and user_id in players_list:
                    matched_country = country_name
                    break
            if matched_country:
                info["country"] = matched_country
            if name:
                info["name"] = name
            info.setdefault("language", self.default_language)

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

    def set_national_goal(self, name: str, goal: str) -> str:
        normalized = str(goal or "").strip()

        def mutator(data: Dict[str, Any]) -> None:
            country = data.get("countries", {}).get(name)
            if isinstance(country, dict):
                country["national_goal"] = normalized

        self.update(mutator)
        return normalized

    def set_country_description(self, name: str, description: str) -> str:
        normalized = str(description or "").strip()

        def mutator(data: Dict[str, Any]) -> None:
            country = data.get("countries", {}).get(name)
            if isinstance(country, dict):
                country["description"] = normalized

        self.update(mutator)
        return normalized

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

    def delete_global(self, name: str) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            variables = data.setdefault("global_variables", {})
            variables.pop(name, None)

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

    def list_sysadmins(self) -> List[int]:
        snapshot = self.snapshot()
        sysadmins = snapshot.get("sysadmins", [])
        return list(sysadmins) if isinstance(sysadmins, list) else []

    def add_sysadmin(self, user_id: int) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            sysadmins = set(data.setdefault("sysadmins", []))
            sysadmins.add(int(user_id))
            data["sysadmins"] = sorted(sysadmins)

        self.update(mutator)

    def remove_sysadmin(self, user_id: int) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            sysadmins = data.setdefault("sysadmins", [])
            if int(user_id) in sysadmins:
                sysadmins.remove(int(user_id))
                data["sysadmins"] = sysadmins

        self.update(mutator)

    def list_tradable_resources(self) -> List[str]:
        snapshot = self.snapshot()
        resources = snapshot.get("tradable_resources", [])
        if isinstance(resources, list):
            return list(resources)
        return []

    def get_player_language(self, user_id: int) -> str:
        with self._lock:
            players = self._data.setdefault("players", {})
            entry = players.get(str(user_id))
            if isinstance(entry, dict):
                language = entry.get("language")
                if isinstance(language, str):
                    cleaned = language.strip()
                    if cleaned:
                        return cleaned
                entry["language"] = self.default_language
                self._write()
                return self.default_language
            return self.default_language

    def set_player_language(self, user_id: int, language: Optional[str]) -> str:
        normalized = (language or "").strip() or self.default_language
        with self._lock:
            players = self._data.setdefault("players", {})
            info = players.get(str(user_id))
            if not isinstance(info, dict):
                return self.default_language
            info["language"] = normalized
            self._write()
            return normalized

    def set_tradable_resources(self, resources: Iterable[str]) -> List[str]:
        sequence: List[str] = []
        seen = set()
        for resource in resources:
            if resource in seen:
                continue
            seen.add(resource)
            sequence.append(resource)

        def mutator(data: Dict[str, Any]) -> None:
            data["tradable_resources"] = list(sequence)

        self.update(mutator)
        self._had_tradable_resources_key = True
        return list(sequence)

    def has_tradable_resource_config(self) -> bool:
        return bool(self._had_tradable_resources_key)


def country_record_from_template(
    template: CountryConfig, default_modifiers: CountryModifiers
) -> Dict[str, Any]:
    """Transform a country template into a persistent database record."""

    template_data = template.dict()
    modifiers = (
        template.modifiers.dict()
        if template.modifiers is not None
        else default_modifiers.dict()
    )
    return {
        "name": template.name,
        "flag": template.flag,
        "resources": dict(template_data.get("resources", {})),
        "description": template_data.get("description", ""),
        "extra_resources": dict(template_data.get("extra_resources", {})),
        "disabled_resources": list(template_data.get("disabled_resources", [])),
        "deals": [dict(entry) for entry in template_data.get("deals", [])],
        "modifiers": modifiers,
        "national_goal": template_data.get("national_goal", ""),
        "players": [],
    }


def _requires_initialisation(snapshot: Dict[str, Any], config: BotConfig) -> bool:
    templates = {template.name: template for template in config.countries}
    countries = snapshot.get("countries", {})
    players = snapshot.get("players", {})
    globals_data = snapshot.get("global_variables", {})
    seed_meta = snapshot.get("seed_metadata", {})
    seeded_globals = seed_meta.get("global_variables", {})
    default_globals = DEFAULT_DB.get("global_variables", {})
    settings = snapshot.get("settings", {})
    seeded_settings = seed_meta.get("settings", {})
    default_settings = DEFAULT_DB.get("settings", {})

    for name in config.seed_countries:
        if name not in templates:
            continue
        if name not in countries:
            return True

    for player_seed in config.seed_players:
        entry = players.get(str(player_seed.user_id))
        if entry is None:
            return True
        if player_seed.name and not entry.get("name"):
            return True
        if player_seed.country:
            if not entry.get("country"):
                return True
            country_entry = countries.get(player_seed.country)
            if country_entry and player_seed.user_id not in country_entry.get("players", []):
                return True

    for key, value in config.seed_global_variables.items():
        current = globals_data.get(key)
        if current is None:
            return True
        seeded_value = seeded_globals.get(key)
        if seeded_value == value:
            continue
        default_value = default_globals.get(key)
        if default_value is None or current == default_value:
            return True

    config_password = (config.registration_password or "").strip()
    if config_password:
        current_password = ""
        if isinstance(settings, dict):
            current_value = settings.get("registration_password")
            if isinstance(current_value, str):
                current_password = current_value.strip()
        if not current_password:
            return True

    return False


def initialise_from_config(config: BotConfig, database: Database) -> None:
    """Populate *database* with seed data defined in *config*."""

    if config.rules:
        snapshot = database.snapshot()
        existing_rules = snapshot.get("rules")
        needs_update = not isinstance(existing_rules, dict)
        if isinstance(existing_rules, dict):
            for name, rule_cfg in config.rules.items():
                entry = existing_rules.get(name)
                if not isinstance(entry, dict):
                    needs_update = True
                    break
                if "enabled" not in entry:
                    needs_update = True
                    break
                modifiers = entry.get("modifiers")
                if not isinstance(modifiers, dict):
                    needs_update = True
                    break
                for key in rule_cfg.modifiers.keys():
                    if key not in modifiers:
                        needs_update = True
                        break
                if needs_update:
                    break
        if needs_update:
            def rule_mutator(data: Dict[str, Any]) -> None:
                rules = data.setdefault("rules", {})
                for name, rule_cfg in config.rules.items():
                    default_entry = {
                        "enabled": rule_cfg.enabled,
                        "modifiers": dict(rule_cfg.modifiers),
                    }
                    entry = rules.get(name)
                    if not isinstance(entry, dict):
                        rules[name] = default_entry
                        continue
                    if "enabled" not in entry:
                        entry["enabled"] = rule_cfg.enabled
                    modifiers = entry.get("modifiers")
                    if not isinstance(modifiers, dict):
                        entry["modifiers"] = dict(rule_cfg.modifiers)
                        continue
                    for key, value in rule_cfg.modifiers.items():
                        modifiers.setdefault(key, value)

            database.update(rule_mutator)

    if config.resource_caps:
        config_caps = resource_caps_to_dict(config.resource_caps)
        snapshot_caps = database.get_resource_caps()

        def _caps_need_update() -> bool:
            for resource, defaults in config_caps.items():
                entry = snapshot_caps.get(resource)
                if not isinstance(entry, dict):
                    return True
                if "min" in defaults and "min" not in entry:
                    return True
                if "max" in defaults and "max" not in entry:
                    return True
                default_ratios = defaults.get("per_resource")
                if isinstance(default_ratios, dict) and default_ratios:
                    ratios = entry.get("per_resource")
                    if not isinstance(ratios, dict):
                        return True
                    for base in default_ratios:
                        if base not in ratios:
                            return True
            return False

        if _caps_need_update():

            def caps_mutator(data: Dict[str, Any]) -> None:
                caps = data.setdefault("resource_caps", {})
                for resource, defaults in config_caps.items():
                    entry = caps.get(resource)
                    if not isinstance(entry, dict):
                        caps[resource] = dict(defaults)
                        continue
                    if "min" in defaults and "min" not in entry:
                        entry["min"] = defaults["min"]
                    if "max" in defaults and "max" not in entry:
                        entry["max"] = defaults["max"]
                    default_ratios = defaults.get("per_resource")
                    if isinstance(default_ratios, dict) and default_ratios:
                        ratios = entry.setdefault("per_resource", {})
                        for base, ratio in default_ratios.items():
                            ratios.setdefault(base, ratio)
                    if "per_resource" in entry and not entry["per_resource"]:
                        entry.pop("per_resource")

            database.update(caps_mutator)

    has_seeds = bool(
        config.seed_countries
        or config.seed_players
        or config.seed_global_variables
        or (config.registration_password or "").strip()
    )
    if not has_seeds:
        return

    snapshot = database.snapshot()
    if not _requires_initialisation(snapshot, config):
        return

    templates = {template.name: template for template in config.countries}

    def mutator(data: Dict[str, Any]) -> None:
        countries = data.setdefault("countries", {})
        players = data.setdefault("players", {})

        for name in config.seed_countries:
            template = templates.get(name)
            if template is None:
                logger.warning("Seed country '%s' is missing from templates", name)
                continue
            if name not in countries:
                countries[name] = country_record_from_template(
                    template, config.default_modifiers
                )

        for player_seed in config.seed_players:
            entry = players.setdefault(
                str(player_seed.user_id), {"user_id": player_seed.user_id}
            )
            if player_seed.name and not entry.get("name"):
                entry["name"] = player_seed.name
            if player_seed.country:
                if not entry.get("country"):
                    entry["country"] = player_seed.country
                country_entry = countries.get(player_seed.country)
                if country_entry is None:
                    template = templates.get(player_seed.country)
                    if template is None:
                        logger.warning(
                            "Player seed %s references unknown country '%s'",
                            player_seed.user_id,
                            player_seed.country,
                        )
                        continue
                    country_entry = country_record_from_template(
                        template, config.default_modifiers
                    )
                    countries[player_seed.country] = country_entry
                players_list = set(country_entry.setdefault("players", []))
                if player_seed.user_id not in players_list:
                    players_list.add(player_seed.user_id)
                    country_entry["players"] = sorted(players_list)

        globals_data = data.setdefault("global_variables", {})
        seed_meta = data.setdefault("seed_metadata", {})
        seeded_globals = seed_meta.setdefault("global_variables", {})
        default_globals = DEFAULT_DB.get("global_variables", {})
        settings = data.setdefault("settings", {})
        seeded_settings = seed_meta.setdefault("settings", {})
        for key, value in config.seed_global_variables.items():
            current = globals_data.get(key)
            seeded_value = seeded_globals.get(key)
            default_value = default_globals.get(key)
            if seeded_value == value:
                continue
            if current is None or default_value is None or current == default_value:
                globals_data[key] = value
            seeded_globals[key] = value

        config_password = (config.registration_password or "").strip()
        if config_password:
            current_password = settings.get("registration_password", "")
            if not current_password:
                settings["registration_password"] = config_password
            seeded_settings.setdefault("registration_password", config_password)

    database.update(mutator)


__all__ = ["Database", "DATA_PATH", "country_record_from_template", "initialise_from_config"]
