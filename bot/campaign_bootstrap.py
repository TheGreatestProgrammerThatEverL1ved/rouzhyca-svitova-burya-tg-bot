"""One-time campaign installation at the existing config/atomic JSON boundary."""
from __future__ import annotations

from copy import deepcopy
import logging
from typing import TYPE_CHECKING, Any, Mapping

from .config import BotConfig, normalize_country_resource_caps
from .domain.campaign_modifiers import _multiplier
from .domain.decisions import normalize_decision
from .domain.resources import validate_reserved_resource_names, is_reserved_pool_name
from .domain.spirits import normalize_spirit
from .domain.structured_conditions import normalize_conditions
from .domain.triggers import normalize_definition
from .domain.wars import NON_PLAYER_COUNTRY

if TYPE_CHECKING:
    from .database import Database

logger = logging.getLogger(__name__)


def campaign_evidence(state: Mapping[str, Any]) -> list[str]:
    """Conservative persisted evidence; settings and role bootstrap are benign.

    Unknown nonempty fields block installation, so new schema extensions cannot
    silently become safe-to-ignore gameplay evidence.
    """
    from .database import DEFAULT_DB

    benign = {"settings", "admins", "sysadmins", "tradable_resources",
              "resource_caps", "seed_metadata", "text_overrides", "locale_overrides"}
    evidence = []
    for key, value in state.items():
        if key in benign:
            continue
        if key in {"global_variables", "sequence"} and isinstance(value, Mapping):
            if any(name not in DEFAULT_DB[key] or item != DEFAULT_DB[key][name]
                   for name, item in value.items()):
                evidence.append(key)
        elif key in DEFAULT_DB:
            if value != DEFAULT_DB[key]:
                evidence.append(key)
        elif value:
            evidence.append(key)
    if state.get("settings", {}).get("pending_trade_broadcasts"):
        evidence.append("settings.pending_trade_broadcasts")
    return sorted(evidence)


def _identity(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("definition identity must be a stable non-empty string")
    return value


def _references(value: Any, countries: Mapping[str, Any],
                decisions: Mapping[str, list[dict[str, Any]]],
                spirits: Mapping[str, Any], *, acting: str) -> None:
    """Inspect references in already-normalized definitions, without executing them."""
    def country(name: str, *, opponent: bool = False) -> None:
        if name not in countries and not (opponent and name == NON_PLAYER_COUNTRY):
            raise ValueError(f"unknown bootstrap country: {name}")

    if isinstance(value, list):
        for child in value:
            _references(child, countries, decisions, spirits, acting=acting)
    elif isinstance(value, Mapping):
        if set(value) == {"fixed"}:
            country(value["fixed"])
        if "country" in value and isinstance(value["country"], str) and (
            value["country"] != "acting" or value.get("kind") == "country"
        ):
            country(value["country"])
        for field in ("with", "counterparty"):
            if field in value and isinstance(value[field], str):
                country(value[field], opponent=field == "with")
        if "spirit_id" in value and value["spirit_id"] not in spirits:
            raise ValueError(f"unknown bootstrap Spirit: {value['spirit_id']}")
        if "spirit" in value and isinstance(value["spirit"], Mapping):
            if value["spirit"]["id"] not in spirits:
                raise ValueError("unknown bootstrap Spirit condition")
        if "decision" in value:
            predicate = value["decision"]
            if predicate["test"] != "total_count":
                ref = predicate["country"]
                owner = acting if ref == "acting" else ref.get("fixed")
                candidates = decisions.get(owner, []) if owner else [
                    entry for entries in decisions.values() for entry in entries]
                if not any(entry["number"] == predicate["number"] and (
                    "definition_id" not in predicate or entry["id"] == predicate["definition_id"])
                    for entry in candidates):
                    raise ValueError("unknown bootstrap Decision condition")
        for field, child in value.items():
            if field in {"resource_changes", "global_changes", "country_resource_changes",
                         "name", "description", "title", "label"}:
                continue
            # The non-player opponent is an accepted war reference, not a country record.
            if field == "with" and child == {"fixed": NON_PLAYER_COUNTRY}:
                continue
            _references(child, countries, decisions, spirits, acting=acting)


def _legacy_condition_references(conditions: list[Any], state: Mapping[str, Any], acting: str) -> None:
    from .domain.state_changes import _WAR, operand, parse_condition_comparison

    for condition in conditions:
        if not isinstance(condition, str):
            continue
        war = _WAR.match(condition)
        if war:
            opponent = war.group(1)
            if opponent and opponent.casefold() != NON_PLAYER_COUNTRY.casefold() and not any(
                name.casefold() == opponent.strip().casefold() for name in state["countries"]
            ):
                raise ValueError("unknown bootstrap legacy war opponent")
        else:
            left, _, right = parse_condition_comparison(condition)
            if operand(left, state, acting) is None or operand(right, state, acting) is None:
                raise ValueError("unknown bootstrap legacy condition reference")


def validated_bundle(config: BotConfig, caps: Mapping[str, Any]) -> dict[str, Any]:
    from .database import country_record_from_template

    bundle = config.campaign_bootstrap
    assert bundle is not None
    countries = {}
    names = set()
    for template in bundle.countries:
        name = _identity(template.name)
        if name.casefold() in names:
            raise ValueError("duplicate bootstrap country")
        names.add(name.casefold())
        record = country_record_from_template(template, config.default_modifiers)
        validate_reserved_resource_names(record)
        for field in ("resources", "extra_resources"):
            if any(not key.strip() or key != key.strip() or type(amount) is not int
                   for key, amount in record[field].items()):
                raise ValueError("invalid bootstrap resource")
        if any(is_reserved_pool_name(key) for key in record["disabled_resources"]):
            raise ValueError("invalid disabled resource")
        record["resource_caps"] = normalize_country_resource_caps(record, caps)
        for multiplier in record["modifiers"].values():
            _multiplier(multiplier)
        deal_ids = [deal["id"] for deal in record["deals"]]
        if len(deal_ids) != len(set(deal_ids)):
            raise ValueError("duplicate bootstrap Deal id")
        countries[name] = record
    if not countries:
        raise ValueError("campaign bootstrap requires countries")

    decisions = {}
    ids = set()
    for owner, entries in bundle.control_decisions.items():
        if owner not in countries:
            raise ValueError("unknown bootstrap Decision country")
        normalized = []
        numbers = set()
        for raw in entries:
            if set(raw) - {"id", "revision", "number", "name", "description", "enabled",
                           "max_uses", "one_time", "resource_changes", "global_changes",
                           "country_resource_changes", "effects", "conditions", "target_slots",
                           "player_branch", "approval_stages", "resolution_effects", "manual_action"}:
                raise ValueError("unknown bootstrap Decision fields")
            identity = _identity(raw.get("id"))
            revision = raw.get("revision")
            if type(revision) is not int or revision < 1:
                raise ValueError("invalid bootstrap Decision revision")
            entry = normalize_decision(raw, countries=countries)
            # Admin authoring retains legacy tolerant conditions; new bundles must validate them.
            entry["conditions"] = normalize_conditions(raw.get("conditions"))
            if entry["number"] < 1 or entry["number"] in numbers or identity in ids:
                raise ValueError("duplicate/invalid bootstrap Decision identity or number")
            numbers.add(entry["number"])
            ids.add(identity)
            entry.update(id=identity, revision=revision)
            if any(name not in countries for name in entry["country_resource_changes"]):
                raise ValueError("unknown bootstrap Decision effect country")
            normalized.append(entry)
        if normalized:
            decisions[owner] = sorted(normalized, key=lambda entry: entry["number"])

    for collection in (bundle.spirits, bundle.trigger_definitions):
        for key, raw in collection.items():
            if _identity(raw.get("id")) != key:
                raise ValueError("bootstrap collection key differs from definition id")
    spirits = {key: normalize_spirit(raw) for key, raw in bundle.spirits.items()}
    triggers = {key: normalize_definition(raw) for key, raw in bundle.trigger_definitions.items()}
    for collection in (spirits, triggers):
        for key, entry in collection.items():
            if _identity(key) != entry["id"]:
                raise ValueError("bootstrap collection key differs from definition id")
    for spirit in spirits.values():
        if spirit["country"] not in countries:
            raise ValueError("unknown bootstrap Spirit country")
    for trigger in triggers.values():
        source = trigger["source"]
        owner = source["country"]
        if owner not in countries:
            raise ValueError("unknown bootstrap Trigger source country")
        if source["kind"] == "decision_used" and not any(
            entry["id"] == source["decision_id"] for entry in decisions.get(owner, [])
        ):
            raise ValueError("unknown bootstrap Trigger Decision")
        if "spirit_id" in source and (
            source["spirit_id"] not in spirits or spirits[source["spirit_id"]]["country"] != owner
        ):
            raise ValueError("unknown/wrong-country bootstrap Trigger Spirit")
        _references(trigger, countries, decisions, spirits, acting=owner)
    reference_state = {"countries": countries, "global_variables": {"tension": 0, "move_number": 1}}
    for owner, entries in decisions.items():
        _references(entries, countries, decisions, spirits, acting=owner)
        for entry in entries:
            _legacy_condition_references(entry["conditions"], reference_state, owner)
            validate_reserved_resource_names({"resources": entry["resource_changes"]})
            for changes in entry["country_resource_changes"].values():
                validate_reserved_resource_names({"resources": changes})
    for trigger in triggers.values():
        _legacy_condition_references(trigger["conditions"], reference_state, trigger["source"]["country"])
    return {"countries": countries, "control_decisions": decisions,
            "spirits": spirits, "trigger_definitions": triggers}


def initialise_campaign(config: BotConfig, database: Database) -> str:
    """Validate, install and receipt once; refuse existing campaigns without writes."""
    from .config import resource_caps_to_dict

    bundle = config.campaign_bootstrap
    assert bundle is not None
    # batch_update holds the same RLock through eligibility and commit, and rolls
    # back the complete state if the single final atomic save fails.
    with database.batch_update():
        snapshot = database.snapshot()
        receipt = snapshot.get("campaign_bootstrap_receipt")
        if receipt is not None:
            status = ("already_applied" if receipt == {"dataset_id": bundle.dataset_id}
                      else "dataset_mismatch")
            if status == "dataset_mismatch":
                logger.warning("Campaign bootstrap dataset mismatch: receipt=%r configured=%s; state unchanged",
                               receipt, bundle.dataset_id)
            return status
        evidence = campaign_evidence(snapshot)
        if evidence:
            logger.warning("Existing campaign / bootstrap not applied (%s): %s",
                           bundle.dataset_id, ", ".join(evidence))
            return "existing_campaign"
        caps = deepcopy(snapshot.get("resource_caps", {}))
        for resource, defaults in resource_caps_to_dict(config.resource_caps).items():
            entry = caps.setdefault(resource, {})
            for key, value in defaults.items():
                if key == "per_resource":
                    ratios = entry.setdefault(key, {})
                    for base, ratio in value.items():
                        ratios.setdefault(base, ratio)
                else:
                    entry.setdefault(key, value)
        definitions = validated_bundle(config, caps)

        def install(state: dict[str, Any]) -> None:
            state.update(definitions)
            from .domain.trigger_counters import new_progress
            from .domain.triggers import COUNTER_KINDS

            for trigger_id, definition in definitions["trigger_definitions"].items():
                if definition["source"]["kind"] in COUNTER_KINDS:
                    state.setdefault("trigger_counter_progress", {})[trigger_id] = new_progress(
                        state, definition["revision"])
            state["resource_caps"] = caps
            password = (config.registration_password or "").strip()
            if password:
                state.setdefault("settings", {}).setdefault("registration_password", "")
                if not state["settings"]["registration_password"]:
                    state["settings"]["registration_password"] = password
            state["campaign_bootstrap_receipt"] = {"dataset_id": bundle.dataset_id}

        database.commit(install)
    logger.info("Campaign bootstrap applied: %s", bundle.dataset_id)
    return "applied"
