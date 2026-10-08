"""Validate pristine campaign sources without consulting live storage or credentials."""
from copy import deepcopy
from pathlib import Path
import tempfile

from .campaign_bootstrap import validated_bundle, _references, _legacy_condition_references
from .config import BotConfig
from .database import DEFAULT_DB, Database
from .domain.campaign_effects import normalize_scheduled_effect
from .domain.campaign_modifiers import normalize_campaign_modifier
from .domain.trigger_counters import new_progress
from .domain.triggers import COUNTER_KINDS


def validate_campaign_seed(payload: dict, *, label: str,
                           credential_free_registration: bool = False) -> dict:
    try:
        return _validate_campaign_seed(payload, label=label,
                                       credential_free_registration=credential_free_registration)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{label} seed contains malformed schema") from exc


def _validate_campaign_seed(payload: dict, *, label: str,
                            credential_free_registration: bool) -> dict:
    if not isinstance(payload, dict):
        raise ValueError(f"{label} seed must be a JSON object")
    editable = {"countries", "control_decisions", "spirits", "trigger_definitions",
                "trigger_counter_progress", "scheduled_campaign_effects", "campaign_modifiers",
                "resource_caps", "tradable_resources", "settings"}
    if set(payload) != set(DEFAULT_DB) | {"campaign_bootstrap_receipt"}:
        raise ValueError(f"{label} seed must use the complete current schema")
    for key, default in DEFAULT_DB.items():
        if key not in editable and payload[key] != default:
            raise ValueError(f"{label} seed is not pristine: {key}")
    receipt = payload["campaign_bootstrap_receipt"]
    if (set(receipt) != {"dataset_id"} or not isinstance(receipt["dataset_id"], str)
            or not receipt["dataset_id"].strip()):
        raise ValueError(f"{label} seed contains an invalid initialization receipt")
    settings = payload["settings"]
    if set(settings) != set(DEFAULT_DB["settings"]):
        raise ValueError(f"{label} seed contains unknown settings")
    if (settings["registration_password"] or settings["pending_trade_broadcasts"]
            or (credential_free_registration and settings["registration_password_required"])):
        raise ValueError(f"{label} seed contains credentials, broadcasts or disallowed registration controls")
    countries = []
    for record in payload["countries"].values():
        record = deepcopy(record)
        if record.pop("players"):
            raise ValueError(f"{label} seed must not contain country controllers")
        countries.append(record)
    config = BotConfig(bot_token="offline-seed-validation",
                       default_language=settings["default_language"],
                       enable_i18n=settings["enable_i18n"], resource_caps=payload["resource_caps"],
                       campaign_bootstrap={
                           "dataset_id": payload["campaign_bootstrap_receipt"]["dataset_id"],
                           "countries": countries,
                           **{key: payload[key] for key in ("control_decisions", "spirits", "trigger_definitions")}})
    definitions = validated_bundle(config, payload["resource_caps"])
    if any(definitions[key] != payload[key] for key in definitions):
        raise ValueError(f"{label} seed contains noncanonical definitions")
    expected_counters = {key: new_progress(payload, definition["revision"])
                         for key, definition in payload["trigger_definitions"].items()
                         if definition["source"]["kind"] in COUNTER_KINDS}
    if payload["trigger_counter_progress"] != expected_counters:
        raise ValueError(f"{label} seed must not contain counter progress")
    for collection, normalizer in (("scheduled_campaign_effects", normalize_scheduled_effect),
                                   ("campaign_modifiers", normalize_campaign_modifier)):
        identities = set()
        for entry in payload[collection]:
            if entry != normalizer(entry) or entry["id"] in identities:
                raise ValueError(f"{label} contains noncanonical or duplicate definitions")
            identities.add(entry["id"])
            targets = entry["target_countries"] or list(payload["countries"])
            if any(country not in payload["countries"] for country in targets):
                raise ValueError(f"{label} contains unknown targets")
            for acting in targets:
                _references(entry, payload["countries"], payload["control_decisions"],
                            payload["spirits"], acting=acting)
                _legacy_condition_references(entry["conditions"], payload, acting)
    for trigger in payload["trigger_definitions"].values():
        source = trigger["source"]
        if source["kind"] == "wt_threshold_fired" and source["threshold"] not in payload["wt_thresholds"]:
            raise ValueError(f"{label} contains an unknown WT threshold")
    with tempfile.TemporaryDirectory(prefix="seed-validation-") as directory:
        db = Database(path=Path(directory) / "seed.json", remote_mirror=None)
        db.replace_data(payload)
        if db.snapshot() != payload:
            raise ValueError(f"{label} seed does not survive schema normalization")
        if Database(path=db.path, remote_mirror=None).snapshot() != payload:
            raise ValueError(f"{label} seed does not survive reload")
    return payload
