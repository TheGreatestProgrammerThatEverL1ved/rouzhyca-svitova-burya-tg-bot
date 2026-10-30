"""Project final eligible facts once per durable gameplay transaction. No sender."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from ..domain.event_facts import valid_fact
from ..domain.ownership import player_controls_country
from ..domain.private_notifications import (
    NotificationValidationError, RECEIPT_FIELDS, initial_transport, validate_extension,
)
from ..domain.spirits import normalize_spirit
from ..domain.resolutions import has_public_decision_outcome, normalize_resolution
from ..domain.resolution_notifications import applied_resolution, resolution_metadata, resolution_source
from ..domain.trigger_notifications import applied_occurrence, trigger_timing, verifies_spirit


def project_notifications(state: dict[str, Any], previous: Mapping[str, Any], *,
                          mode: str, now: int) -> None:
    """Use only this outer transaction's contiguous facts and newly fired receipts.

    A retained baseline includes deferred writes. Earlier inner operations can
    reconcile their facts until this function runs; already durable facts cannot
    be rewritten into new content. All edits here are to an unpublished copy.
    """
    if (("private_notifications" in state) != ("private_notifications" in previous)
            or state.get("private_notifications") != previous.get("private_notifications")):
        raise NotificationValidationError("notification state requires maintenance authority")
    if "private_notifications" not in state:
        return
    start = previous["sequence"]["event_fact_id"]
    end = state["sequence"]["event_fact_id"]
    new_facts = [state.get("event_facts", {}).get(f"event:{number}")
                 for number in range(start + 1, end + 1)]
    wt_facts = [fact for fact in new_facts if isinstance(fact, dict)
                and fact.get("kind") == "resource_changed"
                and fact.get("source", {}).get("kind") == "wt_threshold"]
    production_facts = [fact for fact in new_facts if isinstance(fact, dict)
                        and fact.get("kind") == "resource_changed"
                        and fact.get("source", {}).get("kind") == "production"]
    trigger_facts = [fact for fact in new_facts if isinstance(fact, dict)
                     and fact.get("kind") == "resource_changed"
                     and fact.get("source", {}).get("kind") == "trigger_occurrence"]
    resolution_facts = [fact for fact in new_facts if isinstance(fact, dict)
                        and fact.get("kind") == "resource_changed"
                        and fact.get("source", {}).get("kind") == "resolution"]
    try:
        validate_extension(previous, mode=mode)
    except NotificationValidationError:
        if wt_facts or production_facts or trigger_facts or resolution_facts:
            raise
        return  # Existing inert damage does not break unrelated gameplay.
    validate_extension(state, mode=mode)
    ext = state["private_notifications"]
    if not ext["cutovers"]:
        return
    if (end < start or any(not valid_fact(fact) or fact["id"] != f"event:{number}"
                          for number, fact in enumerate(new_facts, start + 1))
            or any(state.get("event_facts", {}).get(key) != value
                   for key, value in previous.get("event_facts", {}).items())):
        raise NotificationValidationError("notification transaction fact range is invalid or rewrites durable facts")
    _project_wt(state, previous, wt_facts, mode=mode, now=now)
    _project_production(state, production_facts, mode=mode, now=now)
    _project_triggers(state, previous, trigger_facts, mode=mode, now=now)
    _project_resolutions(state, previous, resolution_facts, mode=mode, now=now)
    validate_extension(state, mode=mode)


def _project_wt(state: dict[str, Any], previous: Mapping[str, Any], facts: list[dict[str, Any]], *,
                mode: str, now: int) -> None:
    cutover = state["private_notifications"]["cutovers"].get("wt")
    if cutover is None:
        return
    grouped: dict[tuple, list[dict[str, Any]]] = {}
    for fact in facts:
        if int(fact["id"][6:]) <= cutover["after_event_fact_sequence"]:
            continue
        key = fact["source"]["id"]
        receipt = state.get("wt_threshold_receipts", {}).get(key)
        if key in previous.get("wt_threshold_receipts", {}):
            raise NotificationValidationError("new WT fact refers to an old receipt")
        if not isinstance(receipt, dict):
            raise NotificationValidationError("WT notification fact has no receipt")
        if fact["payload"]["applied_delta"] == 0:
            continue
        identity = (fact["move"], fact["country"], key, fact["cause_id"])
        grouped.setdefault(identity, []).append(fact)
    # Wall-clock regression cannot invalidate the durable content chronology.
    now = max(now, cutover["established_at"])
    for (move, country, key, cause_id), facts in grouped.items():
        receipt = state["wt_threshold_receipts"][key]
        content = {
            "family": "wt", "move": move, "country": country,
            "source": {"kind": "wt_threshold", "id": key,
                       "occurrence_id": f"wt_threshold:{key}", "revision": receipt["revision"]},
            "cause_id": cause_id,
            "receipt": {name: deepcopy(receipt[name]) for name in RECEIPT_FIELDS},
            "source_metadata": {"attribution": "wt", "threshold": receipt["threshold"],
                                "firing": receipt["source"], "tension_at_firing": receipt["wt"],
                                "building_base_increment_at_firing": (
                                    state["wt_thresholds"][key].get("building_base_increment", 0)
                                    if state["wt_thresholds"][key]["revision"] == receipt["revision"]
                                    else None), "label": None, "spirit": None},
        }
        _append_group(state, content, facts, cutover=cutover, mode=mode, now=now)


def _project_production(state: dict[str, Any], facts: list[dict[str, Any]], *,
                        mode: str, now: int) -> None:
    ext = state["private_notifications"]
    cutover = ext["cutovers"].get("production")
    if cutover is None:
        return
    grouped: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for fact in facts:
        if (int(fact["id"][6:]) > cutover["after_event_fact_sequence"]
                and fact["payload"]["applied_delta"] != 0):
            grouped.setdefault((fact["move"], fact["country"]), []).append(fact)
    now = max(now, cutover["established_at"])
    for (move, country), rows in grouped.items():
        production_id = f"{move}:{country}"
        content = {
            "family": "production", "move": move, "country": country,
            "source": {"kind": "production", "id": production_id,
                       "occurrence_id": f"production:{production_id}", "revision": None},
            "cause_id": f"move:{move}",
            "receipt": None,
            "source_metadata": {"attribution": "production", "label": None, "spirit": None},
        }
        _append_group(state, content, rows, cutover=cutover, mode=mode, now=now)


def _trigger_metadata(state: dict[str, Any], occurrence: dict[str, Any], country: str,
                      first_fact_id: str) -> dict[str, Any]:
    origin = occurrence["source"]["kind"]
    metadata = {"attribution": "decision_trigger" if origin == "decision_used" else "trigger",
                "origin_kind": origin, "timing": trigger_timing(occurrence),
                "label": None, "spirit": None}
    if origin not in {"spirit_tick", "spirit_changed"} or occurrence["source"]["country"] != country:
        return metadata
    try:
        live = normalize_spirit(state.get("spirits", {}).get(occurrence["source"]["related_id"]))
    except (ValueError, TypeError):
        return metadata
    if live["country"] != country or occurrence["result"]["move"] != occurrence["source"]["move"]:
        return metadata
    for fact_id in state.get("event_facts", {}):
        spirit = {"id": live["id"], "revision": live["revision"], "label": live["name"],
                  "evidence_fact_id": fact_id}
        if verifies_spirit(state, occurrence, country=country, spirit=spirit, before_fact_id=first_fact_id):
            metadata.update(attribution="own_spirit", spirit=spirit)
            break
    return metadata


def _project_triggers(state: dict[str, Any], previous: Mapping[str, Any], facts: list[dict[str, Any]], *,
                      mode: str, now: int) -> None:
    cutover = state["private_notifications"]["cutovers"].get("trigger")
    if cutover is None:
        return
    grouped: dict[tuple, list[dict[str, Any]]] = {}
    occurrences = {}
    for fact in facts:
        if int(fact["id"][6:]) <= cutover["after_event_fact_sequence"]:
            continue
        try:
            occurrence = applied_occurrence(state, fact)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise NotificationValidationError("invalid Trigger notification provenance") from exc
        old = previous.get("trigger_occurrences", {}).get(occurrence["id"])
        if old is not None and (old.get("status") != "pending" or any(
                old.get(key) != occurrence[key] for key in
                ("trigger", "source", "due_move", "conditions", "action", "context"))):
            raise NotificationValidationError("new Trigger fact rewrites an accepted occurrence")
        if fact["payload"]["applied_delta"] == 0:
            continue
        identity = (fact["move"], fact["country"], occurrence["id"], fact["cause_id"])
        grouped.setdefault(identity, []).append(fact)
        occurrences[occurrence["id"]] = occurrence
    now = max(now, cutover["established_at"])
    for (move, country, occurrence_id, cause_id), rows in grouped.items():
        occurrence = occurrences[occurrence_id]
        content = {
            "family": "trigger", "move": move, "country": country,
            "source": {"kind": "trigger_occurrence", "id": occurrence["trigger"]["id"],
                       "occurrence_id": occurrence_id, "revision": occurrence["trigger"]["revision"]},
            "cause_id": cause_id, "receipt": None,
            "source_metadata": _trigger_metadata(state, occurrence, country, rows[0]["id"]),
        }
        _append_group(state, content, rows, cutover=cutover, mode=mode, now=now)


def _project_resolutions(state: dict[str, Any], previous: Mapping[str, Any], facts: list[dict[str, Any]], *,
                         mode: str, now: int) -> None:
    cutover = state["private_notifications"]["cutovers"].get("resolution")
    if cutover is None:
        return
    grouped: dict[tuple, list[dict[str, Any]]] = {}
    records = {}
    operations: set[tuple[str, str]] = set()
    for fact in facts:
        if int(fact["id"][6:]) <= cutover["after_event_fact_sequence"]:
            continue
        try:
            record = normalize_resolution(state.get("resolutions", {}).get(fact["cause_id"]))
            if record["id"] != fact["cause_id"] or record["status"] != "resolved":
                raise ValueError("Resolution identity or terminal status differs")
            old = previous.get("resolutions", {}).get(record["id"])
            if old is not None and (old.get("status") != "pending" or any(
                    old.get(key) != record.get(key) for key in
                    ("source", "stages", "available_move", "target_slots"))
                    or record["responses"][:len(old["responses"])] != old["responses"]
                    or ((not old.get("target_slots") or any("target_bindings" in response
                             for response in old["responses"]))
                        and old["target_bindings"] != record["target_bindings"])):
                raise NotificationValidationError("new Resolution fact rewrites an accepted request")
            # Classification must use the verified accepted source, before any
            # public-outcome exclusion can suppress this execution's capture.
            if has_public_decision_outcome(record):
                continue
            record = applied_resolution(state, fact)
        except NotificationValidationError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise NotificationValidationError("invalid Resolution notification provenance") from exc
        operation = (record["id"], fact["source"]["id"])
        if operation in operations:
            raise NotificationValidationError("duplicate Resolution operation fact")
        operations.add(operation)
        if fact["payload"]["applied_delta"] == 0:
            continue
        identity = (fact["move"], fact["country"], record["id"], fact["cause_id"])
        grouped.setdefault(identity, []).append(fact)
        records[record["id"]] = record
    now = max(now, cutover["established_at"])
    for (move, country, resolution_id, cause_id), rows in grouped.items():
        record = records[resolution_id]
        content = {"family": "resolution", "move": move, "country": country,
                   "source": resolution_source(record), "cause_id": cause_id, "receipt": None,
                   "source_metadata": resolution_metadata(record)}
        _append_group(state, content, rows, cutover=cutover, mode=mode, now=now)


def _append_group(state: dict[str, Any], content: dict[str, Any], facts: list[dict[str, Any]], *,
                  cutover: dict[str, Any], mode: str, now: int) -> None:
    ext = state["private_notifications"]
    country = content["country"]
    recipients = sorted(int(user_id) for user_id in state.get("players", {})
                        if isinstance(user_id, str) and user_id.isdecimal()
                        and str(int(user_id)) == user_id and int(user_id) > 0
                        and player_controls_country(state, int(user_id), country))
    number = ext["next_group_sequence"]
    group_id = f"notice:{ext['instance_id'][3:]}:{number}"
    content.update(
        schema_version=1, id=group_id, instance_id=ext["instance_id"], mode=mode,
        cutover_epoch=cutover["epoch_id"], created_at=now,
        fact_ids=[fact["id"] for fact in facts],
        changes=[{"fact_id": fact["id"], **deepcopy(fact["payload"])} for fact in facts],
        recipient_ids=recipients,
        recipient_evidence={str(user_id): {"registered": True, "country": country}
                            for user_id in recipients},
    )
    ext["groups"][group_id] = {"content": content, "transport": {
        "recipients": {str(user_id): initial_transport(now) for user_id in recipients}}}
    ext["next_group_sequence"] = number + 1
