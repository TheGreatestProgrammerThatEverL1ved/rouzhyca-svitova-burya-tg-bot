"""JSON-based persistent storage for the Telegram strategy bot."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional


from .config import (
    BotConfig,
    CountryConfig,
    CountryModifiers,
    PlayerSeed,
    parse_resource_caps,
    normalize_country_resource_caps,
    resource_cap_to_dict,
    resource_caps_to_dict,
)
from .database_schema import DatabaseNormalizer
from .domain.campaign_effects import normalize_scheduled_effect
from .domain.campaign_modifiers import normalize_campaign_modifier
from .domain.deals import normalize_deal
from .domain.ownership import (
    add_country as add_player_country_edge,
    is_registered_player,
    player_countries,
    rebuild_reverse_index,
    remove_country as remove_player_country_edge,
    remove_country_from_all,
    replace_countries,
    singular_player_country,
)
from .domain.decisions import normalize_decision
from .domain.decision_history import count as decision_use_count, history as decision_history
from .domain.event_facts import mark_recovery_cutover
from .domain.private_notifications import MODES, NotificationValidationError, validate_extension
from .domain.resources import (
    normalize_cap_exempt, repair_infrastructure, validate_infrastructure,
    validate_reserved_resource_names,
)
from .domain.country_flags import trade_access
from .domain.trades import validate_peace_offer_terminals
from .domain.wt_rules import (DEFAULT_THRESHOLDS, apply_wt_transition,
                              validate_receipts, validate_thresholds)
from .domain.wars import (active_war, end_war as end_war_in_state,
                          require_playable_country_name,
                          start_war as start_war_in_state)
from .storage import R2Storage
from .persistence import (
    DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS,
    JsonStore,
    RemoteMirror,
)

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "database.json"
R2_DB_KEY = "data/database.json"


logger = logging.getLogger(__name__)


# Omitted means production auto-discovery; explicit None is a local-only boundary.
_AUTO_REMOTE_MIRROR = object()


DEFAULT_DB: Dict[str, Any] = {
    "countries": {},
    "players": {},
    "trades": {},
    "global_variables": {"tension": 0, "move_number": 1},
    "world_war": 0,
    "wt_thresholds": DEFAULT_THRESHOLDS,
    "wt_threshold_receipts": {},
    "sequence": {"trade_id": 1, "war_id": 0, "event_fact_id": 0,
                 "trade_completion_id": 0},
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
    "completed_trades": {},
    "completed_trade_coverage": {"status": "complete_from_start", "cutover_at": None},
    "event_facts": {},
    "spirit_timer_anchors": {},
    "event_fact_coverage": {"status": "complete_from_start", "cutover_move": None,
                            "cutover_sequence": None},
    "resource_caps": {},
    "control_decisions": {},
    "control_decision_choices": {},
    "control_decision_history": {"legacy_counts": {}, "uses": []},
    "resolutions": {},
    "trigger_definitions": {},
    "trigger_occurrences": {},
    "trigger_counter_progress": {},
    "scheduled_campaign_effects": [],
    "campaign_modifiers": [],
    "spirits": {},
    "retired_spirit_ids": [],
    "wars": {},
    "long_war_penalty_receipts": {},
    "text_overrides": {},
    "locale_overrides": {},
}


class ControlDecisionChoiceResult(Enum):
    SAVED = "saved"
    NOT_FOUND = "not_found"
    ALREADY_USED = "already_used"


class SeedPlayerOwnershipConflictError(ValueError):
    """Configured seed ownership conflicts with an unregistered reservation."""


class Database:
    """Aggregate game-state operations backed by a normalized atomic JSON store."""

    def __init__(
        self,
        path: Optional[Path] = None,
        *,
        default_language: str = "en",
        enable_i18n: bool = False,
        remote_mirror: Optional[RemoteMirror] | object = _AUTO_REMOTE_MIRROR,
        remote_key: str = R2_DB_KEY,
        database_mode: str = "normal",
        process_owned: bool = False,
    ) -> None:
        if database_mode not in MODES:
            raise ValueError("invalid database mode")
        self.database_mode = database_mode
        self.path = path or DATA_PATH
        self._process_ownership = None
        self._notification_guard = None
        self._notification_changes = (set(), set())
        try:
            if process_owned:
                from .process_ownership import DatabaseSetOwnership
                self._process_ownership = DatabaseSetOwnership(self.path.parent)
                self._process_ownership.validate_storage(self.path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._lock = threading.RLock()
            self._had_tradable_resources_key = False
            self._pending_write_after_load = False
            self._batch_depth = 0
            self._gameplay_commit_depth = 0
            self._pending_batch_write = False
            self._batch_original_data: Optional[Dict[str, Any]] = None
            # Retained across defer_sync calls until an actual outer local save.
            self._pending_transaction_original: Optional[Dict[str, Any]] = None
            self.default_language = (default_language or "en").strip() or "en"
            self._bootstrap_enable_i18n = bool(enable_i18n)
            self._normalizer = DatabaseNormalizer(
                DEFAULT_DB,
                default_language=self.default_language,
            )
            self.remote_mirror = (
                R2Storage.from_env()
                if remote_mirror is _AUTO_REMOTE_MIRROR
                else remote_mirror
            )
            if not self.remote_mirror:
                logger.info("R2 disabled or misconfigured; using local JSON storage only")
            self._store = JsonStore(
                self.path,
                remote_mirror=self.remote_mirror,
                remote_key=remote_key,
            )
            restored = self._store.restore(
                validate=lambda data: self._normalize_loaded_data(data, log_warnings=False)
            )
            self.recovered_from_local = self._store.recovered_from_local
            self._data = self._load()
            if self._pending_write_after_load:
                # Corruption recovery must retain the verified local bytes. Legacy
                # repairs remain in memory until an ordinary gameplay/admin commit.
                if not self.recovered_from_local:
                    if restored:
                        self._store.save(self._data, mirror=False)
                    else:
                        self._write()
                self._pending_write_after_load = False
        except BaseException:
            if self._process_ownership is not None:
                self._process_ownership.close()
            raise

    # ------------------------------------------------------------------
    # Internal helpers

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            self._had_tradable_resources_key = False
            payload = deepcopy(DEFAULT_DB)
            settings = payload.setdefault("settings", {})
            settings["default_language"] = self.default_language
            settings["enable_i18n"] = self._bootstrap_enable_i18n
            return payload
        data = self._store.load()
        if data is None:
            raise RuntimeError("JSON store disappeared while loading")
        data, pending_write, had_tradable_resources_key = self._normalize_loaded_data(data)
        self._had_tradable_resources_key = had_tradable_resources_key
        self._pending_write_after_load = pending_write
        return data

    def _normalize_loaded_data(self, data: Dict[str, Any], *, log_warnings: bool = True) -> tuple[Dict[str, Any], bool, bool]:
        """Validate and migrate decoded state in memory, without persistence/effects."""
        from .campaign_bootstrap import campaign_evidence
        seen_campaign = bool(campaign_evidence(data))
        data, pending_write, had_tradable_resources_key = self._normalizer.normalize(
            data, log_warnings=log_warnings
        )
        if seen_campaign and not data.get("campaign_bootstrap_receipt") and not data.get("campaign_state_seen"):
            data["campaign_state_seen"] = True
            pending_write = True
        self._diagnose_notifications(data)
        return data, pending_write, had_tradable_resources_key

    def _diagnose_notifications(self, data: Dict[str, Any]) -> None:
        try:
            validate_extension(data, mode=self.database_mode)
        except NotificationValidationError as exc:
            # Preserve the complete extension for inspection; never repair/enable it.
            logger.warning("Private notification capture unavailable: %s", exc)

    def _write(self) -> None:
        with self._lock:
            self._assert_process_ownership()
            if self._batch_depth or self._pending_transaction_original is not None:
                raise RuntimeError("raw persistence requires outer transaction finalization")
            self._store.save(self._data)

    def _assert_process_ownership(self) -> None:
        if self._process_ownership is not None and not self._process_ownership.held:
            raise RuntimeError("Database process ownership lost")

    def _flush_outer_transaction(self) -> None:
        if self._batch_depth:
            self._pending_batch_write = True
            return
        original = self._pending_transaction_original
        if original is None:
            self._write()
            return
        # Only explicit gameplay/compatibility finalizers can project. The raw
        # persistence leaf rejects pending gameplay, including future bypasses.
        from .application.private_notifications import project_wt_notifications
        try:
            candidate = deepcopy(self._data)
            project_wt_notifications(candidate, original, mode=self.database_mode, now=int(time.time()))
            if self._notification_guard is not None:
                self._notification_guard(self, original, candidate,
                                         retired=self._notification_changes[0],
                                         revoked=self._notification_changes[1])
            self._data = candidate
            self._pending_transaction_original = None
            self._write()
        except BaseException:
            self._data = original
            raise
        finally:
            self._pending_transaction_original = None
            self._pending_batch_write = False
            self._notification_changes = (set(), set())

    # ------------------------------------------------------------------
    # Public API
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy(self._data)

    def wait_for_remote(self, timeout: float) -> bool:
        return self._store.wait_for_remote(timeout)

    def shutdown_remote(
        self,
        timeout: float = DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS,
    ) -> bool:
        return self._store.shutdown_remote(timeout)

    def replace_data(self, snapshot: Dict[str, Any], *, event_mode: str = "preserve") -> Dict[str, Any]:
        """Replace a snapshot; recovery imports explicitly start a new fact cutover."""
        if not isinstance(snapshot, dict):
            raise ValueError("Database snapshot must be a JSON object")
        if event_mode not in {"preserve", "recovery"}:
            raise ValueError("invalid event mode")
        data = deepcopy(DEFAULT_DB)
        for key, value in snapshot.items():
            data[key] = deepcopy(value)
        for key in ("completed_trades", "completed_trade_coverage",
                    "event_facts", "event_fact_coverage", "spirit_timer_anchors"):
            if key not in snapshot:
                data.pop(key)
        normalised, _, had_tradable_resources_key = self._normalizer.normalize(data)
        if event_mode == "recovery":
            mark_recovery_cutover(normalised)
        with self._lock:
            self._assert_process_ownership()
            if self._batch_depth or self._pending_transaction_original is not None:
                raise ValueError("replacement requires a durable database boundary")
            self._diagnose_notifications(normalised)
            previous_data = self._data
            if self._notification_guard is not None:
                self._notification_guard(self, previous_data, normalised, replacing=True)
            previous_had_key = self._had_tradable_resources_key
            from .application.notification_maintenance import disabled_extension
            # Ordinary imports never become an exact-instance delivery restore.
            # Retain both destination and incoming evidence, including bad versions.
            archives = normalised.setdefault("private_notification_archives", [])
            if (not isinstance(archives, list)
                    or not isinstance(previous_data.get("private_notification_archives", []), list)):
                raise ValueError("notification archives must be a list")
            for entry in previous_data.get("private_notification_archives", []):
                if entry not in archives:
                    archives.append(deepcopy(entry))
            for reason, source in (("replaced_database", previous_data), ("ordinary_import", normalised)):
                if "private_notifications" in source:
                    archives.append({"archive_id": f"archive:{uuid.uuid4().hex}",
                                     "archived_at": int(time.time()), "reason": reason,
                                     "original_extension": deepcopy(source["private_notifications"])})
            if archives or "private_notifications" in previous_data or "private_notifications" in normalised:
                normalised["private_notifications"] = disabled_extension(self.database_mode)
            elif not archives:
                normalised.pop("private_notification_archives", None)
            self._data = normalised
            self._had_tradable_resources_key = had_tradable_resources_key
            try:
                self._write()
            except BaseException:
                self._data = previous_data
                self._had_tradable_resources_key = previous_had_key
                raise
            return deepcopy(self._data)

    @contextmanager
    def _gameplay_transaction(self) -> Iterable[None]:
        # Pending-write tracking starts after the mutator. Transport must also
        # reject reentrant calls while that earlier candidate is being built.
        self._gameplay_commit_depth += 1
        try:
            yield
        finally:
            self._gameplay_commit_depth -= 1

    def commit(self, mutator, *, defer_sync: bool = False, _retired_countries=()) -> Dict[str, Any]:
        """Commit one complete state transition."""
        with self._lock, self._gameplay_transaction():
            self._assert_process_ownership()
            previous_data = self._data
            next_data = deepcopy(previous_data)
            mutator(next_data)
            evidence = None
            if self._notification_guard is not None:
                evidence = self._notification_guard(self, previous_data, next_data,
                    retired=set(_retired_countries) & previous_data.get("countries", {}).keys(), apply=False)
            validate_peace_offer_terminals(next_data)
            caps_changed = next_data.get("resource_caps") != previous_data.get("resource_caps")
            if caps_changed:
                next_data["resource_caps"] = resource_caps_to_dict(
                    parse_resource_caps(next_data.get("resource_caps")))
            from .campaign_bootstrap import campaign_evidence
            if (not next_data.get("campaign_bootstrap_receipt")
                    and not next_data.get("campaign_state_seen")
                    and (campaign_evidence(previous_data) or campaign_evidence(next_data))):
                next_data["campaign_state_seen"] = True
            if next_data.get("world_war") not in (0, 1) or type(next_data["world_war"]) is not int:
                raise ValueError("world_war must be 0 or 1")
            definitions = validate_thresholds(next_data.get("wt_thresholds"))
            validate_receipts(next_data.get("wt_threshold_receipts"), definitions)
            before_wt = previous_data.get("global_variables", {}).get("tension")
            after_wt = next_data.get("global_variables", {}).get("tension")
            if type(before_wt) is int and type(after_wt) is int and after_wt > before_wt:
                apply_wt_transition(next_data, before_wt, after_wt)
            from .application.triggers import dispatch_committed_sources
            transition_refs = next_data.pop("_trigger_source_refs", [])
            progress = next_data.pop("_trigger_dispatch_progress", None)
            prior_for_dispatch = (previous_data if progress is None else {
                "sequence": {"event_fact_id": progress["event_fact_id"]},
                "wt_threshold_receipts": {key: {} for key in progress["wt_threshold_receipts"]},
            })
            dispatch_committed_sources(next_data, prior_for_dispatch, transition_refs)
            validate_receipts(next_data.get("wt_threshold_receipts"), definitions)
            for name, country in next_data.get("countries", {}).items():
                require_playable_country_name(name)
                if isinstance(country, dict):
                    require_playable_country_name(country.get("name"))
                    if "resource_caps" in country:
                        country["resource_caps"] = normalize_country_resource_caps(
                            country, next_data.get("resource_caps", {}))
                    validate_reserved_resource_names(country)
                    validate_infrastructure(country)
                    country["cap_exempt"] = normalize_cap_exempt(country.get("cap_exempt", {}))
                    country["can_trade"] = trade_access(country)
            if caps_changed:
                from .domain.campaign_modifiers import resolve_all_effective_modifiers
                from .domain.economy import validate_cap_limits
                validate_cap_limits(next_data.get("countries", {}),
                                    next_data["resource_caps"],
                                    resolve_all_effective_modifiers(next_data))
            if (("private_notifications" in next_data) != ("private_notifications" in previous_data)
                    or next_data.get("private_notifications") != previous_data.get("private_notifications")):
                raise NotificationValidationError("notification state requires maintenance authority")
            if self._pending_transaction_original is None:
                self._pending_transaction_original = previous_data
            rollback_data = self._pending_transaction_original
            if evidence is not None:
                self._notification_changes[0].update(evidence[0])
                self._notification_changes[1].update(evidence[1])
            self._data = next_data
            if defer_sync or self._batch_depth > 0:
                self._pending_batch_write = True
            else:
                try:
                    self._flush_outer_transaction()
                except BaseException:
                    self._data = rollback_data
                    self._pending_transaction_original = None
                    self._pending_batch_write = False
                    raise
            return deepcopy(self._data)

    def update(self, mutator, *, defer_sync: bool = False) -> Dict[str, Any]:
        """Compatibility alias for :meth:`commit`."""
        return self.commit(mutator, defer_sync=defer_sync)

    @contextmanager
    def batch_update(self) -> Iterable[None]:
        with self._lock:
            outermost = self._batch_depth == 0
            if outermost:
                self._batch_original_data = deepcopy(self._data)
                pending_original = self._pending_transaction_original
                pending_write = self._pending_batch_write
                notification_changes = tuple(set(items) for items in self._notification_changes)
            self._batch_depth += 1
            try:
                yield
            except BaseException:
                self._batch_depth = max(0, self._batch_depth - 1)
                if outermost:
                    self._data = self._batch_original_data
                    self._batch_original_data = None
                    self._pending_transaction_original = pending_original
                    self._pending_batch_write = pending_write
                    self._notification_changes = notification_changes
                raise
            else:
                self._batch_depth = max(0, self._batch_depth - 1)
                if outermost:
                    try:
                        if self._pending_batch_write:
                            self._flush_outer_transaction()
                    except BaseException:
                        self._data = (pending_original if pending_original is not None
                                      else self._batch_original_data)
                        self._pending_transaction_original = None
                        raise
                    finally:
                        self._batch_original_data = None
                        self._pending_batch_write = False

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
                self._flush_outer_transaction()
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
                self._flush_outer_transaction()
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
                self._flush_outer_transaction()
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
                self._flush_outer_transaction()
            return language

    def set_default_language(self, language: str) -> str:
        normalized = (language or "en").strip() or "en"

        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings["default_language"] = normalized

        self.update(mutator)
        self.default_language = normalized
        return normalized

    # Scheduled campaign effects --------------------------------------
    def list_scheduled_effects(self) -> List[Dict[str, Any]]:
        with self._lock:
            effects = self._data.setdefault("scheduled_campaign_effects", [])
            return deepcopy(effects)

    def get_scheduled_effect(self, effect_id: str) -> Optional[Dict[str, Any]]:
        requested = str(effect_id or "").strip()
        if not requested:
            return None
        with self._lock:
            effect = next(
                (
                    entry
                    for entry in self._data.setdefault(
                        "scheduled_campaign_effects", []
                    )
                    if entry.get("id") == requested
                ),
                None,
            )
            return deepcopy(effect) if effect is not None else None

    def create_scheduled_effect(self, effect: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(effect)
        payload["id"] = uuid.uuid4().hex
        return self.upsert_scheduled_effect(payload)

    def upsert_scheduled_effect(
        self, effect: Dict[str, Any], *, expected_revision: Optional[int] = None
    ) -> Dict[str, Any]:
        payload = normalize_scheduled_effect(effect)

        def mutator(data: Dict[str, Any]) -> None:
            effects = data.setdefault("scheduled_campaign_effects", [])
            for index, current in enumerate(effects):
                if current.get("id") == payload["id"]:
                    if (expected_revision is not None
                            and int(current.get("revision", 1)) != expected_revision):
                        raise ValueError("scheduled effect was changed by another Admin")
                    payload["revision"] = int(current.get("revision", 1)) + 1
                    effects[index] = payload
                    break
            else:
                if expected_revision not in (None, 0):
                    raise ValueError("scheduled effect no longer exists")
                payload["revision"] = 1
                effects.append(payload)

        self.update(mutator)
        return deepcopy(payload)

    def set_scheduled_effect_enabled(
        self, effect_id: str, enabled: bool
    ) -> Optional[Dict[str, Any]]:
        current = self.get_scheduled_effect(effect_id)
        if current is None:
            return None
        current["enabled"] = bool(enabled)
        return self.upsert_scheduled_effect(
            current, expected_revision=current.get("revision", 1)
        )

    def delete_scheduled_effect(self, effect_id: str) -> bool:
        requested = str(effect_id or "").strip()
        deleted = {"value": False}

        def mutator(data: Dict[str, Any]) -> None:
            effects = data.setdefault("scheduled_campaign_effects", [])
            remaining = [
                entry for entry in effects if entry.get("id") != requested
            ]
            deleted["value"] = len(remaining) != len(effects)
            effects[:] = remaining

        self.update(mutator)
        return deleted["value"]

    # Campaign modifiers -----------------------------------------------
    def list_campaign_modifiers(self) -> List[Dict[str, Any]]:
        with self._lock:
            modifiers = self._data.setdefault("campaign_modifiers", [])
            return deepcopy(modifiers)

    def get_campaign_modifier(self, modifier_id: str) -> Optional[Dict[str, Any]]:
        requested = str(modifier_id or "").strip()
        if not requested:
            return None
        with self._lock:
            modifier = next(
                (
                    entry
                    for entry in self._data.setdefault("campaign_modifiers", [])
                    if entry.get("id") == requested
                ),
                None,
            )
            return deepcopy(modifier) if modifier is not None else None

    def create_campaign_modifier(self, modifier: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(modifier)
        payload["id"] = uuid.uuid4().hex
        return self.upsert_campaign_modifier(payload)

    def upsert_campaign_modifier(
        self, modifier: Dict[str, Any], *, expected_revision: Optional[int] = None
    ) -> Dict[str, Any]:
        payload = normalize_campaign_modifier(modifier)

        def mutator(data: Dict[str, Any]) -> None:
            modifiers = data.setdefault("campaign_modifiers", [])
            for index, current in enumerate(modifiers):
                if current.get("id") == payload["id"]:
                    if (expected_revision is not None
                            and int(current.get("revision", 1)) != expected_revision):
                        raise ValueError("campaign modifier was changed by another Admin")
                    payload["revision"] = int(current.get("revision", 1)) + 1
                    modifiers[index] = payload
                    break
            else:
                if expected_revision not in (None, 0):
                    raise ValueError("campaign modifier no longer exists")
                payload["revision"] = 1
                modifiers.append(payload)

        self.update(mutator)
        return deepcopy(payload)

    def set_campaign_modifier_enabled(
        self, modifier_id: str, enabled: bool
    ) -> Optional[Dict[str, Any]]:
        current = self.get_campaign_modifier(modifier_id)
        if current is None:
            return None
        current["enabled"] = bool(enabled)
        return self.upsert_campaign_modifier(
            current, expected_revision=current.get("revision", 1)
        )

    def delete_campaign_modifier(self, modifier_id: str) -> bool:
        requested = str(modifier_id or "").strip()
        deleted = {"value": False}

        def mutator(data: Dict[str, Any]) -> None:
            modifiers = data.setdefault("campaign_modifiers", [])
            remaining = [
                entry for entry in modifiers if entry.get("id") != requested
            ]
            deleted["value"] = len(remaining) != len(modifiers)
            modifiers[:] = remaining

        self.update(mutator)
        return deleted["value"]

    # Control decisions -------------------------------------------------
    def list_control_decisions(self, country: str) -> List[Dict[str, Any]]:
        with self._lock:
            decisions = self._data.setdefault("control_decisions", {}).get(country, [])
            return deepcopy(sorted(decisions, key=lambda item: item.get("number", 0)))

    def next_control_decision_number(self, country: str) -> int:
        with self._lock:
            decisions = self._data.setdefault("control_decisions", {}).get(country, [])
            record = decision_history(self._data)
            numbers = [int(entry.get("number", 0)) for entry in decisions]
            numbers.extend(record["legacy_counts"].get(country, {}))
            numbers.extend(use["number"] for use in record["uses"] if use["country"] == country)
            return max(numbers, default=0) + 1

    def upsert_control_decision(
        self, country: str, decision: Dict[str, Any],
        *, expected_revision: Optional[int] = None,
    ) -> Dict[str, Any]:
        supplied = dict(decision)
        try:
            number = int(decision.get("number"))
        except (TypeError, ValueError) as exc:
            raise ValueError("decision number must be an integer") from exc
        existing = next((entry for entry in self.list_control_decisions(country)
                         if int(entry.get("number", -1)) == number), None)
        if existing is not None:
            decision = {**existing, **supplied}
            if "one_time" in supplied and "max_uses" not in supplied:
                decision.pop("max_uses", None)
        payload = normalize_decision(decision, countries=self.snapshot().get("countries", {}))

        def mutator(data: Dict[str, Any]) -> None:
            entries = data.setdefault("control_decisions", {}).setdefault(country, [])
            replaced = False
            for idx, entry in enumerate(entries):
                try:
                    entry_number = int(entry.get("number"))
                except (TypeError, ValueError):
                    entry_number = None
                if entry_number == number:
                    if (expected_revision is not None
                            and int(entry.get("revision", 1)) != expected_revision):
                        raise ValueError("control decision was changed by another Admin")
                    if decision.get("id") and decision["id"] != entry.get("id"):
                        raise ValueError("control decision identity changed")
                    payload["id"] = entry.get("id") or f"legacy:{country}:{number}"
                    payload["revision"] = int(entry.get("revision", 1)) + 1
                    entries[idx] = payload
                    replaced = True
                    break
            if not replaced:
                if expected_revision not in (None, 0):
                    raise ValueError("control decision no longer exists")
                payload["id"] = uuid.uuid4().hex
                payload["revision"] = 1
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
            try:
                max_uses = int(entry.get("max_uses", 1))
            except (TypeError, ValueError):
                max_uses = 1
            if max_uses > 0 and decision_use_count(self._data, country, int(number), definition_id=entry.get("id") or f"legacy:{country}:{number}") >= max_uses:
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
        with self._lock:
            selected = active_war(self._data, country_a, country_b)
            if selected:
                return deepcopy(selected[1])
            pair = sorted((country_a.strip(), country_b.strip()))
            ended = [entry for entry in self._data.setdefault("wars", {}).values()
                     if entry.get("countries") == pair]
            return deepcopy(ended[-1]) if ended else None

    def get_war_by_key(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            entry = self._data.setdefault("wars", {}).get(key)
            if entry is None:
                entry = next((war for war in self._data["wars"].values()
                              if war.get("id") == key), None)
            return deepcopy(entry) if entry else None

    def start_war(
        self,
        country_a: str,
        country_b: str,
        *,
        started_by: Optional[int] = None,
        start_decisions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        timestamp = time.time()
        result: Dict[str, Any] = {}

        def mutator(data: Dict[str, Any]) -> None:
            result.update(start_war_in_state(
                data, country_a, country_b, timestamp=timestamp,
                actor_id=int(started_by) if started_by is not None else None,
                markers=self._clean_decision_markers(start_decisions)))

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
        occurrence_id: Optional[str] = None,
        defer_sync: bool = False,
    ) -> Optional[Dict[str, Any]]:
        timestamp = time.time()
        result: Dict[str, Any] = {}

        def mutator(data: Dict[str, Any]) -> None:
            ended = end_war_in_state(
                data, timestamp=timestamp,
                war_key=occurrence_id,
                country_a=country_a, country_b=country_b,
                actor_id=int(ended_by) if ended_by is not None else None,
                markers=self._clean_decision_markers(end_decisions),
                reason=reason, metadata=metadata)
            if ended:
                result.update(ended)

        self.update(mutator, defer_sync=defer_sync)
        return result or None

    # Country helpers --------------------------------------------------
    def create_country(self, name: str, country: Dict[str, Any]) -> None:
        require_playable_country_name(name)
        require_playable_country_name(country.get("name"))

        def mutator(data: Dict[str, Any]) -> None:
            record = fresh_country_record(country)
            record.setdefault("name", name)
            if record.get("players") not in (None, []):
                raise ValueError("country players are derived from player ownership")
            record["players"] = []
            data["countries"][name] = record
            rebuild_reverse_index(data)

        self.commit(mutator, _retired_countries=(name,))

    def delete_country(self, name: str) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            remove_country_from_all(data, name)
            data["countries"].pop(name, None)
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
        """Compatibility operation: replace all ownership with one country."""

        self.replace_player_countries(user_id, [country], name=name)

    def add_player_country(
        self, user_id: int, country: str, name: Optional[str] = None
    ) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            add_player_country_edge(data, user_id, country, name=name)
            info = data["players"][str(user_id)]
            info.setdefault("language", self.default_language)

        self.update(mutator)

    def remove_player_country(self, user_id: int, country: str) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            remove_player_country_edge(data, user_id, country)

        self.update(mutator)

    def replace_player_countries(
        self,
        user_id: int,
        countries: Iterable[str],
        name: Optional[str] = None,
    ) -> None:
        requested = tuple(countries)

        def mutator(data: Dict[str, Any]) -> None:
            replace_countries(data, user_id, requested, name=name)
            info = data["players"][str(user_id)]
            info.setdefault("language", self.default_language)

        self.update(mutator)

    def register_player(self, user_id: int, name: Optional[str] = None) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            players = data.setdefault("players", {})
            info = players.setdefault(
                str(user_id),
                {"user_id": user_id, "countries": [], "registered": True},
            )
            info["user_id"] = user_id
            info.setdefault("countries", [])
            info.pop("country", None)
            info["registered"] = True
            if name:
                info["name"] = name
            info.setdefault("language", self.default_language)
            rebuild_reverse_index(data)

        self.update(mutator)

    def unassign_player(self, user_id: int) -> None:
        def mutator(data: Dict[str, Any]) -> None:
            players = data.get("players", {})
            if not isinstance(players, dict) or str(user_id) not in players:
                return
            replace_countries(data, user_id, [])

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
            self._flush_outer_transaction()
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
        return sorted(
            int(user_id)
            for user_id in snapshot.get("players", {})
            if country in player_countries(snapshot, int(user_id))
        )

    def get_player_countries(self, user_id: int) -> List[str]:
        return list(player_countries(self.snapshot(), user_id))

    def get_player_country(self, user_id: int) -> Optional[str]:
        """Compatibility query: return a country only for exactly one owned country."""

        return singular_player_country(self.snapshot(), user_id)

    def is_player_registered(self, user_id: int) -> bool:
        return is_registered_player(self.snapshot(), user_id)

    def update_global(self, updates: Dict[str, Any], *, cause_id: str | None = None) -> None:
        if "move_number" in updates:
            raise ValueError("move_number requires MoveService.progress")
        if "world_war" in updates:
            raise ValueError("world_war requires the Admin control")
        if "tension" in updates and type(updates["tension"]) is not int:
            raise ValueError("World Tension must be an integer")
        def mutator(data: Dict[str, Any]) -> None:
            before = data.setdefault("global_variables", {}).get("tension")
            data.setdefault("global_variables", {}).update(updates)
            after = data["global_variables"].get("tension")
            if ("tension" in updates and type(before) is int and type(after) is int
                    and after > before):
                apply_wt_transition(data, before, after, cause_id=cause_id)

        self.update(mutator)

    def delete_global(self, name: str) -> None:
        if name == "move_number":
            raise ValueError("move_number requires MoveService.progress")
        if name == "tension":
            raise ValueError("World Tension cannot be deleted")
        if name == "world_war":
            raise ValueError("World War cannot be deleted; set it to 0")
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
                self._flush_outer_transaction()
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
            self._flush_outer_transaction()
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


def fresh_country_record(country: Mapping[str, Any]) -> Dict[str, Any]:
    """Complete new records without migrating existing campaigns or adding events."""
    from .domain.resources import BASE_RESOURCES

    record = deepcopy(dict(country))
    record["resources"] = {
        **dict.fromkeys(BASE_RESOURCES, 0), **record.get("resources", {}),
    }
    modifiers = record.get("modifiers", {})
    if "factory_production" not in modifiers and "income_multiplier" in modifiers:
        modifiers = {**modifiers, "factory_production": modifiers["income_multiplier"]}
    record["modifiers"] = {**CountryModifiers().dict(), **modifiers}
    record["cap_exempt"] = normalize_cap_exempt(record.get("cap_exempt", {}))
    for key, default in (
        ("flag", "🏳️"), ("can_trade", True), ("resource_caps", {}),
        ("extra_resources", {}), ("disabled_resources", []), ("deals", []),
        ("description", ""), ("national_goal", ""), ("players", []),
    ):
        record.setdefault(key, default)
    repair_infrastructure(record)
    return record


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
    return fresh_country_record({
        "name": template.name,
        "flag": template.flag,
        "resources": dict(template_data.get("resources", {})),
        "cap_exempt": normalize_cap_exempt(template.cap_exempt),
        "can_trade": template.can_trade,
        "resource_caps": resource_caps_to_dict(template.resource_caps),
        "description": template_data.get("description", ""),
        "extra_resources": dict(template_data.get("extra_resources", {})),
        "disabled_resources": list(template_data.get("disabled_resources", [])),
        "deals": [normalize_deal(entry) for entry in template_data.get("deals", [])],
        "modifiers": modifiers,
        "national_goal": template_data.get("national_goal", ""),
        "players": [],
    })


def _requires_initialisation(snapshot: Dict[str, Any], config: BotConfig) -> bool:
    templates = {template.name: template for template in config.countries}
    countries = snapshot.get("countries", {})
    players = snapshot.get("players", {})
    globals_data = snapshot.get("global_variables", {})
    seed_meta = snapshot.get("seed_metadata", {})
    seeded_globals = seed_meta.get("global_variables", {})
    default_globals = DEFAULT_DB.get("global_variables", {})
    settings = snapshot.get("settings", {})

    for player_seed in config.seed_players:
        entry = players.get(str(player_seed.user_id))
        if entry is not None:
            _validate_seed_player_reservation(entry, player_seed)

    for name in config.seed_countries:
        if name not in templates:
            continue
        if name not in countries:
            return True

    for player_seed in config.seed_players:
        entry = players.get(str(player_seed.user_id))
        if entry is None:
            return True
        if entry.get("registered") is not True:
            return True
        if player_seed.name and not entry.get("name"):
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


def _validate_seed_player_reservation(
    entry: Dict[str, Any], player_seed: PlayerSeed
) -> None:
    if entry.get("registered") is not False:
        return
    seeded_countries = set(player_seed.countries)
    if not seeded_countries:
        return
    reserved_countries = set(entry.get("countries", []))
    if reserved_countries != seeded_countries:
        raise SeedPlayerOwnershipConflictError(
            f"Seed player {player_seed.user_id} ownership {sorted(seeded_countries)!r} "
            f"conflicts with reserved ownership {sorted(reserved_countries)!r}"
        )


def initialise_from_config(config: BotConfig, database: Database) -> Optional[str]:
    """Apply opt-in campaign bootstrap, otherwise preserve legacy optional seeding."""

    if config.campaign_bootstrap is not None:
        from .campaign_bootstrap import initialise_campaign
        return initialise_campaign(config, database)

    for template in config.countries:
        require_playable_country_name(template.name)
    for name in config.seed_countries:
        require_playable_country_name(name)
    for player_seed in config.seed_players:
        for name in player_seed.countries:
            require_playable_country_name(name)

    has_seeds = bool(
        config.seed_countries
        or config.seed_players
        or config.seed_global_variables
        or (config.registration_password or "").strip()
    )
    requires_initialisation = has_seeds and _requires_initialisation(
        database.snapshot(), config
    )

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

    if not requires_initialisation:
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
            key = str(player_seed.user_id)
            is_new = key not in players
            entry = players.setdefault(
                key,
                {
                    "user_id": player_seed.user_id,
                    "countries": [],
                    "registered": True,
                    "language": database.default_language,
                },
            )
            if player_seed.name and not entry.get("name"):
                entry["name"] = player_seed.name
            if is_new:
                seeded_countries: List[str] = []
                for player_country in player_seed.countries:
                    country_entry = countries.get(player_country)
                    if country_entry is None:
                        template = templates.get(player_country)
                        if template is None:
                            logger.warning(
                                "Player seed %s references unknown country '%s'",
                                player_seed.user_id,
                                player_country,
                            )
                            continue
                        country_entry = country_record_from_template(
                            template, config.default_modifiers
                        )
                        countries[player_country] = country_entry
                    seeded_countries.append(player_country)
                entry["countries"] = sorted(set(seeded_countries))
            else:
                _validate_seed_player_reservation(entry, player_seed)
            entry.pop("country", None)
            entry.setdefault("countries", [])
            entry["registered"] = True
            entry.setdefault("language", database.default_language)

        rebuild_reverse_index(data)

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


__all__ = [
    "Database",
    "DATA_PATH",
    "SeedPlayerOwnershipConflictError",
    "country_record_from_template",
    "fresh_country_record",
    "initialise_from_config",
]
