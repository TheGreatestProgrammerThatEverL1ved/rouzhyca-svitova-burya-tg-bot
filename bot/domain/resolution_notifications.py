"""Read-only provenance of terminal Resolution effects; no rule execution or I/O."""
from __future__ import annotations

from typing import Any, Mapping

from .resolutions import normalize_resolution
from .resources import MILITARY_RESOURCES
from .target_slots import selected_effects


def applied_resolution(state: Mapping[str, Any], fact: Mapping[str, Any]) -> dict[str, Any]:
    """Enumerate complete opaque operation IDs from the accepted terminal path.

    A human failure outcome may successfully apply its decline bundle. Continued
    stages apply nothing until success; failure applies only its final option.
    Final cap reconciliation owns amounts, so never recompute applied deltas here.
    """
    record = normalize_resolution(state.get("resolutions", {}).get(fact["cause_id"]))
    if (record["id"] != fact["cause_id"] or record["status"] != "resolved"
            or fact["source"]["kind"] != "resolution" or fact["related_id"] is not None
            or record["audit"]["resolved_move"] != fact["move"]
            or record["responses"][-1]["move"] != fact["move"]
            or record["audit"]["resolved_at"] != record["responses"][-1]["at"]):
        raise ValueError("notification fact has no terminal Resolution")
    final = record["responses"][-1]
    options = [next(option for option in stage["options"] if option["id"] == response["option_id"])
               for stage, response in zip(record["stages"], record["responses"])]
    if record["outcome"]["status"] == "failure":
        options = options[-1:]
    operations = [operation for option in options for operation in selected_effects(
        option["effects"], record.get("target_slots", []), record["target_bindings"]["countries"])]
    base = f"{record['id']}:{final['stage_id']}:{final['option_id']}"
    for index, operation in enumerate(operations):
        if fact["source"]["id"] != f"{base}:{index}":
            continue
        kind = operation["type"]
        if kind not in {"add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt"}:
            break
        target, resource = operation["target"], operation["resource"]
        country = (record["source"]["country"] if target == "acting" else
                   target["fixed"] if "fixed" in target else
                   record["target_bindings"]["countries"].get(target["binding"]))
        if isinstance(resource, Mapping):
            resource = record["target_bindings"]["resources"].get(resource["binding"])
        pool = ("cap_exempt" if kind in {"add_cap_exempt", "set_cap_exempt"} else
                "aggregate" if resource in MILITARY_RESOURCES else "regular")
        if (country == fact["country"] and resource == fact["payload"]["resource"]
                and pool == fact["payload"]["pool"]
                and (kind not in {"add_resource", "add_cap_exempt"}
                     or operation["value"] == fact["payload"]["requested_delta"])):
            return record
        break
    raise ValueError("notification fact differs from accepted Resolution operation")


def resolution_source(record: Mapping[str, Any]) -> dict[str, Any]:
    return {"kind": "resolution", "id": record["id"],
            "occurrence_id": record["id"], "revision": record["revision"]}


def resolution_metadata(record: Mapping[str, Any]) -> dict[str, Any]:
    # Deliberately omit labels, responses, predicates and target/resource bindings.
    return {"attribution": "resolution", "origin_kind": record["source"]["kind"],
            "label": None, "spirit": None}
