"""Read-only provenance for applied Trigger notices; no definition/name guessing."""
from __future__ import annotations

from typing import Any, Mapping

from .event_facts import valid_fact
from .resources import MILITARY_RESOURCES
from .triggers import normalize_occurrence


def applied_occurrence(state: Mapping[str, Any], fact: Mapping[str, Any]) -> dict[str, Any]:
    """Match opaque operation IDs against the accepted bundle, never split them."""
    occurrence = normalize_occurrence(state.get("trigger_occurrences", {}).get(fact["cause_id"]))
    if (occurrence["id"] != fact["cause_id"] or occurrence["status"] != "applied"
            or occurrence["action"]["kind"] != "effects"
            or type(occurrence["result"].get("move")) is not int
            or occurrence["result"]["move"] != fact["move"]
            or fact["move"] < occurrence["due_move"] or fact["related_id"] is not None
            or fact["source"]["kind"] != "trigger_occurrence"):
        raise ValueError("notification fact has no applied Trigger occurrence")
    for index, operation in enumerate(occurrence["action"]["effects"]):
        if fact["source"]["id"] != f"{occurrence['id']}:{index}":
            continue
        if operation["type"] not in {"add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt"}:
            break
        target = operation["target"]
        country = occurrence["context"]["acting_country"] if target == "acting" else target.get("fixed")
        pool = ("cap_exempt" if operation["type"] in {"add_cap_exempt", "set_cap_exempt"}
                else "aggregate" if operation["resource"] in MILITARY_RESOURCES else "regular")
        if (country == fact["country"] and operation["resource"] == fact["payload"]["resource"]
                and pool == fact["payload"]["pool"]
                and (operation["type"] not in {"add_resource", "add_cap_exempt"}
                     or operation["value"] == fact["payload"]["requested_delta"])):
            return occurrence
        break
    raise ValueError("notification fact differs from accepted Trigger operation")


def trigger_timing(occurrence: Mapping[str, Any]) -> str:
    source = occurrence["source"]
    if source["kind"] == "spirit_tick":
        return "recurring"
    source_move = source["use_move"] if source["kind"] == "decision_used" else source["move"]
    return "delayed" if occurrence["result"]["move"] > source_move else "direct"


def verifies_spirit(state: Mapping[str, Any], occurrence: Mapping[str, Any], *,
                    country: str, spirit: Mapping[str, Any], before_fact_id: str) -> bool:
    """Verify the frozen revision witness without consulting a later live Spirit.

    Occurrences have no Spirit name snapshot. Admin save/state facts carry exact
    revision IDs; other writers or missing evidence must use generic attribution.
    """
    source = occurrence["source"]
    if (source["kind"] not in {"spirit_changed", "spirit_tick"}
            or source["country"] != country or source["related_id"] != spirit.get("id")
            or type(spirit.get("revision")) is not int or spirit["revision"] < 1
            or not isinstance(spirit.get("label"), str) or not spirit["label"].strip()
            or len(spirit["label"]) > 200):
        return False
    witness = state.get("event_facts", {}).get(spirit.get("evidence_fact_id"))
    if (not valid_fact(witness) or witness["kind"] != "spirit_changed"
            or int(witness["id"][6:]) >= int(before_fact_id[6:])
            or witness["country"] != country or witness["related_id"] != spirit["id"]
            or witness["payload"]["spirit_id"] != spirit["id"]
            or witness["source"]["kind"] not in {"admin_spirit_save", "admin_spirit_state"}
            or witness["source"]["id"] != f"{spirit['id']}:{spirit['revision']}"):
        return False
    if source["kind"] == "spirit_changed":
        return source["id"] == witness["id"] and source["move"] == witness["move"]
    return (source["id"] == f"spirit:{spirit['id']}:move:{source['move']}"
            and witness["move"] <= source["move"] and witness["payload"]["active"] is True)
