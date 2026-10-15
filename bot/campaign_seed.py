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
from .i18n import I18nManager


def validate_campaign_seed(payload: dict, *, label: str,
                           credential_free_registration: bool = False,
                           campaign_locales: bool = False) -> dict:
    try:
        return _validate_campaign_seed(payload, label=label,
                                       credential_free_registration=credential_free_registration,
                                       campaign_locales=campaign_locales)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{label} seed contains malformed schema") from exc


def _validate_campaign_seed(payload: dict, *, label: str,
                            credential_free_registration: bool, campaign_locales: bool) -> dict:
    if not isinstance(payload, dict):
        raise ValueError(f"{label} seed must be a JSON object")
    editable = {"countries", "control_decisions", "spirits", "trigger_definitions",
                "trigger_counter_progress", "scheduled_campaign_effects", "campaign_modifiers",
                "resource_caps", "tradable_resources", "settings"}
    if campaign_locales:
        editable.add("locale_overrides")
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
    if campaign_locales:
        _validate_campaign_locales(payload, label)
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


def _validate_campaign_locales(payload: dict, label: str) -> None:
    """Allow only complete authored display catalogues, not arbitrary UI overrides."""
    locales = payload["locale_overrides"]
    resources = {resource for country in payload["countries"].values()
                 for field in ("resources", "extra_resources") for resource in country[field]}
    translations = I18nManager(BotConfig(bot_token="offline-seed-validation")).available_translations()
    standard_resources = translations["en"]["resources"]
    resources -= standard_resources.keys()
    expected = {}
    for country, record in payload["countries"].items():
        for field in ("description", "national_goal"):
            expected[f"country:{country}.{field}"] = record[field]
        for deal in record["deals"]:
            expected[f"deal:{deal['id']}.label"] = deal["label"]
    for entries in payload["control_decisions"].values():
        for record in entries:
            for field in ("name", "description"):
                expected[f"decision:{record['id']}.{field}"] = record[field]
    for collection, prefix, fields in (("spirits", "spirit", ("name", "description")),
                                        ("trigger_definitions", "trigger", ("name",)),
                                        ("scheduled_campaign_effects", "scheduled_campaign_effects", ("name",)),
                                        ("campaign_modifiers", "campaign_modifiers", ("name",))):
        entries = payload[collection]
        for record in entries.values() if isinstance(entries, dict) else entries:
            for field in fields:
                expected[f"{prefix}:{record['id']}.{field}"] = record[field]
    if set(locales) != {"en", "uk"}:
        raise ValueError(f"{label} seed needs complete EN/UK campaign locales")
    for language, contexts in locales.items():
        if set(contexts) != {"campaign", "countries", "resources"}:
            raise ValueError(f"{label} seed contains non-campaign locale overrides")
        if (set(contexts["campaign"]) != set(expected)
                or set(contexts["countries"]) != set(payload["countries"])
                or set(contexts["resources"]) != resources
                or any(not isinstance(value, str) or not value.strip()
                       for messages in contexts.values() for value in messages.values())):
            raise ValueError(f"{label} seed contains incomplete campaign locale fields")
    if locales["en"]["campaign"] != expected or len(set(expected.values())) != len(expected):
        raise ValueError(f"{label} seed contains ambiguous campaign source text")
    if locales["en"]["countries"] != {key: value["name"] for key, value in payload["countries"].items()}:
        raise ValueError(f"{label} seed contains invalid canonical country labels")

    def native_text(value):
        if isinstance(value, dict):
            for field, child in value.items():
                if field in {"label", "title", "description", "manual_action"} and isinstance(child, dict):
                    if (set(child) != {"en", "uk"}
                            or any(not isinstance(text, str) or not text.strip() for text in child.values())):
                        raise ValueError(f"{label} seed contains incomplete native localized text")
                else:
                    native_text(child)
        elif isinstance(value, list):
            for child in value:
                native_text(child)
    for collection in ("control_decisions", "trigger_definitions", "spirits"):
        native_text(payload[collection])
