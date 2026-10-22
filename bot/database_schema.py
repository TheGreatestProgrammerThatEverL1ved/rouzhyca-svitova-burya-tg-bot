"""Compatibility normalization and legacy JSON migrations."""
from __future__ import annotations

import logging
import math
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional

from .config import (parse_resource_caps, resource_cap_to_dict,
                     normalize_country_resource_caps)
from .domain.campaign_effects import normalize_scheduled_effects
from .domain.campaign_modifiers import normalize_campaign_modifiers
from .domain.ownership import normalize_ownership
from .domain.decision_history import legacy_definition_id, normalize_history
from .domain.structured_conditions import normalize_conditions
from .domain.effects import normalize_effects
from .domain.resolutions import normalize_resolutions
from .domain.triggers import normalize_collection, normalize_definition, normalize_occurrence
from .domain.spirits import normalize_spirits
from .domain.manual_actions import recover_manual_action
from .domain.decision_branches import normalize_player_branch
from .domain.decision_approvals import normalize_approval_stages
from .domain.target_slots import normalize_runtime_definition
from .domain.resources import normalize_cap_exempt, validate_reserved_resource_names, repair_infrastructure
from .domain.country_flags import trade_access
from .domain.trades import validate_peace_offer_terminals
from .domain.completed_trades import migrate_legacy, valid_completion
from .domain.event_facts import valid_fact
from .domain.deals import normalize_deal
from .domain.wt_rules import DEFAULT_THRESHOLDS, validate_receipts, validate_thresholds
from .domain.wars import require_playable_country_name, war_id, war_number


logger = logging.getLogger(__name__)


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
                try:
                    revision = max(1, int(entry.get("revision", 1)))
                except (TypeError, ValueError):
                    revision = 1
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
                try:
                    conditions = normalize_conditions(entry.get("conditions"), validate_legacy=False)
                    effects = normalize_effects(entry.get("effects", []))
                except ValueError:
                    continue
                has_branch = "player_branch" in entry
                if has_branch:
                    try:
                        branch = normalize_player_branch(entry["player_branch"])
                    except (TypeError, ValueError):
                        branch = deepcopy(entry["player_branch"])
                normalized_entry = {
                        "id": str(entry.get("id") or legacy_definition_id(str(country), number)),
                        "revision": revision,
                        "number": number,
                        "name": name,
                        "description": description,
                        "enabled": enabled,
                        "max_uses": max_uses,
                        "resource_changes": changes,
                        "global_changes": global_changes,
                        "country_resource_changes": country_resource_changes,
                        "effects": effects,
                        "conditions": conditions,
                    }
                manual = recover_manual_action(entry.get("manual_action"))
                if manual:
                    normalized_entry["manual_action"] = manual
                if has_branch:
                    normalized_entry["player_branch"] = branch
                if "approval_stages" in entry:
                    try:
                        normalized_entry["approval_stages"] = normalize_approval_stages(entry["approval_stages"])
                    except (TypeError, ValueError):
                        normalized_entry["approval_stages"] = deepcopy(entry["approval_stages"])
                for key in ("target_slots", "resolution_effects"):
                    if key in entry:
                        normalized_entry[key] = deepcopy(entry[key])
                if "target_slots" in entry:
                    try:
                        runtime = normalize_runtime_definition(normalized_entry)
                        for key in ("target_slots", "player_branch", "approval_stages", "resolution_effects"):
                            if runtime[key] is not None:
                                normalized_entry[key] = runtime[key]
                    except (TypeError, ValueError):
                        pass
                cleaned.append(normalized_entry)
            if cleaned:
                cleaned.sort(key=lambda item: item.get("number", 0))
                normalised[country] = cleaned
        return normalised

    def _normalise_control_decision_history(
        self, raw: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        return normalize_history(raw)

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

    def _normalise_wars(self, raw: Optional[Any], move: int) -> Dict[str, Dict[str, Any]]:
        wars: Dict[str, Dict[str, Any]] = {}
        was_list = isinstance(raw, list)
        if isinstance(raw, dict):
            items = list(raw.items())
        elif isinstance(raw, list):
            items = [(None, entry) for entry in raw if isinstance(entry, dict)]
        else:
            return wars

        reserved_ids = {
            value for key, entry in items if isinstance(entry, dict)
            for value in (entry.get("id"), key)
            if war_number(value) is not None
        }
        used_ids: set[str] = set()
        next_id = 0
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
            candidate_id = entry.get("id")
            if war_number(candidate_id) is None or candidate_id in used_ids:
                candidate_id = war_key if war_number(war_key) is not None and war_key not in used_ids else None
            if candidate_id is None:
                while war_id(next_id) in used_ids or war_id(next_id) in reserved_ids:
                    next_id += 1
                candidate_id = war_id(next_id)
            used_ids.add(candidate_id)
            next_id = max(next_id, war_number(candidate_id) + 1)
            if was_list:
                war_key = candidate_id
            started_move = entry.get("started_move")
            if type(started_move) is not int or started_move < 1 or started_move > move:
                started_move = move
            ended_move = entry.get("ended_move")
            if type(ended_move) is not int or ended_move < started_move or ended_move > move:
                ended_move = None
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
                "id": candidate_id,
                "countries": countries,
                "started_move": started_move,
                "ended_move": ended_move,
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

    def normalize(self, data: Dict[str, Any], *, log_warnings: bool = True) -> tuple[Dict[str, Any], bool, bool]:
        self._forced_write = False
        pending_write = False
        countries = data.get("countries")
        if isinstance(countries, dict):
            for name, record in countries.items():
                require_playable_country_name(name)
                if isinstance(record, dict):
                    require_playable_country_name(record.get("name"))
        if "campaign_bootstrap_receipt" in data:
            receipt = data["campaign_bootstrap_receipt"]
            if (not isinstance(receipt, dict) or set(receipt) != {"dataset_id"}
                    or not isinstance(receipt["dataset_id"], str)
                    or not receipt["dataset_id"].strip()
                    or receipt["dataset_id"] != receipt["dataset_id"].strip()):
                raise ValueError("invalid campaign bootstrap receipt")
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

        if "completed_trade_coverage" not in data:
            if data.get("completed_trades"):
                raise ValueError("completed-trade ledger requires coverage metadata")
            data["completed_trades"] = migrate_legacy(data)
            data["completed_trade_coverage"] = {
                "status": "incomplete_before_cutover", "cutover_at": time.time(),
            }
            pending_write = True
        else:
            coverage = data["completed_trade_coverage"]
            if (not isinstance(coverage, dict)
                    or coverage.get("status") not in ("complete_from_start", "incomplete_before_cutover")
                    or type(coverage.get("cutover_at")) not in (int, float, type(None))):
                raise ValueError("invalid completed-trade coverage")
            cutover = coverage["cutover_at"]
            if ((coverage["status"] == "incomplete_before_cutover" and
                 (cutover is None or not math.isfinite(cutover)))
                    or (coverage["status"] == "complete_from_start" and cutover is not None)):
                raise ValueError("invalid completed-trade cutover")
        records = data.get("completed_trades", {})
        if not isinstance(records, dict) or any(
            not isinstance(entry, dict) or key != entry.get("trade_id")
            or not valid_completion(entry) for key, entry in records.items()
        ):
            raise ValueError("invalid completed-trade ledger")
        sequence = data.setdefault("sequence", {})
        if not isinstance(sequence, dict):
            raise ValueError("invalid sequence")
        ordered = sorted((entry for entry in records.values()
                          if entry["provenance"] == "committed"),
                         key=lambda entry: (entry["completed_at"], entry["trade_id"]))
        existing = [entry["sequence"] for entry in ordered if "sequence" in entry]
        if len(existing) != len(set(existing)):
            raise ValueError("duplicate completed-trade sequence")
        next_number = max(existing, default=0)
        for entry in ordered:
            if "sequence" not in entry:
                next_number += 1
                entry["sequence"] = next_number
                pending_write = True
        sequence_number = sequence.get("trade_completion_id", 0)
        if type(sequence_number) is not int or sequence_number < 0:
            raise ValueError("invalid completed-trade sequence")
        if sequence_number < next_number:
            sequence["trade_completion_id"] = next_number
            pending_write = True
        elif "trade_completion_id" not in sequence:
            sequence["trade_completion_id"] = 0
            pending_write = True
        data["completed_trades"] = records
        validate_peace_offer_terminals(data)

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
        if "event_fact_coverage" not in data:
            if data.get("event_facts"):
                raise ValueError("event facts require coverage metadata")
            data["event_facts"] = {}
            data["event_fact_coverage"] = {"status": "incomplete_before_cutover",
                                           "cutover_move": move_number,
                                           "cutover_sequence": 0}
            pending_write = True
        coverage = data["event_fact_coverage"]
        if (not isinstance(coverage, dict) or set(coverage) != {
                "status", "cutover_move", "cutover_sequence"}
                or coverage["status"] not in {"complete_from_start", "incomplete_before_cutover"}
                or (coverage["status"] == "complete_from_start" and
                    (coverage["cutover_move"] is not None or coverage["cutover_sequence"] is not None))
                or (coverage["status"] == "incomplete_before_cutover" and
                    (type(coverage["cutover_move"]) is not int or coverage["cutover_move"] < 1
                     or type(coverage["cutover_sequence"]) is not int
                     or coverage["cutover_sequence"] < 0))):
            raise ValueError("invalid event fact coverage")
        facts = data.get("event_facts")
        if not isinstance(facts, dict) or any(
            not isinstance(fact, dict) or key != fact.get("id") or not valid_fact(fact)
            for key, fact in facts.items()
        ):
            raise ValueError("invalid event facts")
        if "spirit_timer_anchors" not in data:
            anchors = {}
            for fact in facts.values():
                if fact["kind"] == "spirit_changed" and fact["payload"]["active"]:
                    anchors[fact["related_id"]] = {"move": fact["move"], "event_id": fact["id"]}
            data["spirit_timer_anchors"] = anchors
            pending_write = True
        anchors = data["spirit_timer_anchors"]
        if not isinstance(anchors, dict) or any(
            not isinstance(key, str) or not isinstance(value, dict)
            or set(value) != {"move", "event_id"}
            or type(value["move"]) is not int or value["move"] < 1
            or not isinstance(value["event_id"], str)
            or not isinstance(facts.get(value["event_id"]), dict)
            or facts[value["event_id"]]["kind"] != "spirit_changed"
            or facts[value["event_id"]]["related_id"] != key
            or facts[value["event_id"]]["payload"]["active"] is not True
            or facts[value["event_id"]]["move"] != value["move"]
            for key, value in anchors.items()
        ):
            raise ValueError("invalid Spirit timer anchors")
        sequence = data.setdefault("sequence", {})
        if not isinstance(sequence, dict):
            raise ValueError("invalid sequence")
        event_number = sequence.get("event_fact_id", 0)
        if type(event_number) is not int or event_number < 0:
            raise ValueError("invalid event fact sequence")
        if (coverage["status"] == "incomplete_before_cutover"
                and coverage["cutover_sequence"] > event_number):
            raise ValueError("event fact sequence trails cutover")
        if "event_fact_id" not in sequence:
            sequence["event_fact_id"] = 0
            pending_write = True
        if any(int(key.split(":", 1)[1]) > event_number for key in facts):
            raise ValueError("event fact sequence trails facts")
        if "tension" not in global_vars:
            global_vars["tension"] = 0
            pending_write = True
        if "world_war" not in data:
            data["world_war"] = 0
            pending_write = True
        if type(data["world_war"]) is not int or data["world_war"] not in (0, 1):
            raise ValueError("world_war must be 0 or 1")
        if "wt_thresholds" not in data:
            data["wt_thresholds"] = deepcopy(DEFAULT_THRESHOLDS)
            pending_write = True
        data["wt_thresholds"] = validate_thresholds(data["wt_thresholds"])
        if "wt_threshold_receipts" not in data:
            data["wt_threshold_receipts"] = {}
            pending_write = True
        data["wt_threshold_receipts"] = validate_receipts(
            data["wt_threshold_receipts"], data["wt_thresholds"])

        sysadmins = data.get("sysadmins")
        if not isinstance(sysadmins, list):
            data["sysadmins"] = []
            pending_write = True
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
        if "resolutions" not in data:
            data["resolutions"] = {}
            pending_write = True
        else:
            resolutions = normalize_resolutions(data["resolutions"])
            if resolutions != data["resolutions"]:
                pending_write = True
            data["resolutions"] = resolutions
        for key, normalizer in (("trigger_definitions", normalize_definition),
                                ("trigger_occurrences", normalize_occurrence)):
            if key not in data:
                data[key] = {}
                pending_write = True
            else:
                normalized = normalize_collection(data[key], normalizer)
                if normalized != data[key]:
                    pending_write = True
                data[key] = normalized
        from .domain.trigger_counters import valid_progress
        if "trigger_counter_progress" not in data:
            data["trigger_counter_progress"] = {}
            pending_write = True
        progress = data.setdefault("trigger_counter_progress", {})
        if not isinstance(progress, dict) or any(
            not isinstance(key, str) or not valid_progress(value)
            for key, value in progress.items()
        ):
            raise ValueError("invalid Trigger counter progress")
        if "spirits" not in data:
            data["spirits"] = {}
            pending_write = True
        else:
            normalized = normalize_spirits(data["spirits"])
            if normalized != data["spirits"]:
                pending_write = True
            data["spirits"] = normalized
        if "retired_spirit_ids" not in data:
            data["retired_spirit_ids"] = []
            pending_write = True
        scheduled_effects = normalize_scheduled_effects(
            data.get("scheduled_campaign_effects")
        )
        if scheduled_effects != data.get("scheduled_campaign_effects"):
            pending_write = True
        data["scheduled_campaign_effects"] = scheduled_effects
        campaign_modifiers = normalize_campaign_modifiers(
            data.get("campaign_modifiers")
        )
        if campaign_modifiers != data.get("campaign_modifiers"):
            pending_write = True
        data["campaign_modifiers"] = campaign_modifiers
        wars = self._normalise_wars(data.get("wars"), move_number)
        if wars != data.get("wars"):
            pending_write = True
        data["wars"] = wars
        sequence = data.get("sequence")
        if not isinstance(sequence, dict):
            sequence = {}
        next_war_id = max((war_number(war["id"]) + 1 for war in wars.values()), default=0)
        if type(sequence.get("war_id")) is not int or sequence.get("war_id", -1) < next_war_id:
            sequence["war_id"] = next_war_id
            pending_write = True
        data["sequence"] = sequence
        receipts = data.get("long_war_penalty_receipts")
        if not isinstance(receipts, dict):
            receipts = {}
        normalized_receipts: dict[str, set[str]] = {}
        for move_key, names in receipts.items():
            if not isinstance(move_key, str) or not move_key.isdecimal() or not isinstance(names, list):
                continue
            try:
                number = int(move_key)
            except ValueError:
                continue
            if number < 1 or any(not isinstance(name, str) for name in names):
                continue
            normalized_receipts.setdefault(str(number), set()).update(names)
        receipts = {key: sorted(names) for key, names in normalized_receipts.items()}
        if receipts != data.get("long_war_penalty_receipts"):
            pending_write = True
        data["long_war_penalty_receipts"] = receipts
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
        ownership = normalize_ownership(
            data, default_language=str(settings["default_language"])
        )
        if ownership.changed:
            pending_write = True
        if log_warnings:
            for warning in ownership.warnings:
                logger.warning("Ownership migration: %s", warning)
        countries = data.get("countries")
        if isinstance(countries, dict):
            for entry in countries.values():
                if not isinstance(entry, dict):
                    continue
                deals = entry.get("deals", [])
                if isinstance(deals, list):
                    normalized_deals = []
                    for deal in deals:
                        try:
                            normalized_deals.append(normalize_deal(deal))
                        except ValueError:
                            normalized_deals.append(deal)
                    if normalized_deals != deals:
                        entry["deals"] = normalized_deals
                        pending_write = True
                country_caps = normalize_country_resource_caps(entry, data.get("resource_caps", {}))
                if "resource_caps" in entry and entry["resource_caps"] != country_caps:
                    entry["resource_caps"] = country_caps
                    pending_write = True
                validate_reserved_resource_names(entry)
                if repair_infrastructure(entry):
                    pending_write = True
                access = trade_access(entry)
                if "can_trade" not in entry:
                    entry["can_trade"] = access
                    pending_write = True
                normalized_exempt = normalize_cap_exempt(entry.get("cap_exempt", {}))
                if entry.get("cap_exempt") != normalized_exempt:
                    entry["cap_exempt"] = normalized_exempt
                    pending_write = True
                goal = entry.get("national_goal")
                if not isinstance(goal, str):
                    entry["national_goal"] = ""
                    pending_write = True
                description = entry.get("description")
                if not isinstance(description, str):
                    entry["description"] = ""
                    pending_write = True
        if data.get("resource_caps"):
            from .domain.campaign_modifiers import resolve_all_effective_modifiers
            from .domain.economy import validate_cap_limits
            validate_cap_limits(data.get("countries", {}), data["resource_caps"],
                                resolve_all_effective_modifiers(data))
        return data, pending_write or self._forced_write, had_tradable_resources_key
