"""Compatibility normalization and legacy JSON migrations."""
from __future__ import annotations

import time
from copy import deepcopy
from typing import Any, Dict, List, Optional

from .config import (
    parse_passive_effects,
    parse_resource_caps,
    passive_effects_to_dict,
    resource_cap_to_dict,
)


class DatabaseNormalizer:
    def __init__(self, default_db: Dict[str, Any], *, default_language: str) -> None:
        self.default_db = default_db
        self.default_language = default_language
        self._forced_write = False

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
                self._forced_write = True
            ended_at_value = entry.get("ended_at")
            ended_at: Optional[float]
            if ended_at_value is None:
                ended_at = None
            else:
                try:
                    ended_at = float(ended_at_value)
                except (TypeError, ValueError):
                    ended_at = None
                    self._forced_write = True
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

    def normalize(self, data: Dict[str, Any]) -> tuple[Dict[str, Any], bool, bool]:
        self._forced_write = False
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
            settings["enable_i18n"] = self.default_db["settings"]["enable_i18n"]
            pending_write = True
        enable_i18n = settings.get("enable_i18n")
        if not isinstance(enable_i18n, bool):
            settings["enable_i18n"] = self.default_db["settings"]["enable_i18n"]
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
            settings["registration_password"] = self.default_db["settings"]["registration_password"]
            pending_write = True
        if "registration_password_required" not in settings:
            settings["registration_password_required"] = self.default_db["settings"][
                "registration_password_required"
            ]
            pending_write = True
        password_required = settings.get("registration_password_required")
        if not isinstance(password_required, bool):
            settings["registration_password_required"] = self.default_db["settings"][
                "registration_password_required"
            ]
            pending_write = True
        data["settings"] = settings

        global_vars = data.setdefault("global_variables", {})
        move_value = global_vars.get("move_number")
        try:
            move_number = int(move_value)
        except (TypeError, ValueError):
            move_number = self.default_db["global_variables"].get("move_number", 1)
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
        return data, pending_write or self._forced_write, had_tradable_resources_key

