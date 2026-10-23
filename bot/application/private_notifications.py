"""Project final WT facts once per durable gameplay transaction. No sender."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from ..domain.event_facts import valid_fact
from ..domain.ownership import player_controls_country
from ..domain.private_notifications import (
    NotificationValidationError, RECEIPT_FIELDS, initial_transport, validate_extension,
)


def project_wt_notifications(state: dict[str, Any], previous: Mapping[str, Any], *,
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
    try:
        validate_extension(previous, mode=mode)
    except NotificationValidationError:
        if wt_facts:
            raise
        return  # Existing inert damage does not break unrelated gameplay.
    validate_extension(state, mode=mode)
    ext = state["private_notifications"]
    cutover = ext["cutovers"].get("wt")
    if cutover is None:
        return
    if (end < start or any(not valid_fact(fact) or fact["id"] != f"event:{number}"
                          for number, fact in enumerate(new_facts, start + 1))
            or any(state.get("event_facts", {}).get(key) != value
                   for key, value in previous.get("event_facts", {}).items())):
        raise NotificationValidationError("notification transaction fact range is invalid or rewrites durable facts")
    grouped: dict[tuple, list[dict[str, Any]]] = {}
    for fact in wt_facts:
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
        recipients = sorted(int(user_id) for user_id in state.get("players", {})
                            if isinstance(user_id, str) and user_id.isdecimal()
                            and str(int(user_id)) == user_id and int(user_id) > 0
                            and player_controls_country(state, int(user_id), country))
        number = ext["next_group_sequence"]
        group_id = f"notice:{ext['instance_id'][3:]}:{number}"
        content = {
            "schema_version": 1, "id": group_id, "instance_id": ext["instance_id"],
            "mode": mode, "cutover_epoch": cutover["epoch_id"], "family": "wt",
            "created_at": now, "move": move, "country": country,
            "source": {"kind": "wt_threshold", "id": key,
                       "occurrence_id": f"wt_threshold:{key}", "revision": receipt["revision"]},
            "cause_id": cause_id, "fact_ids": [fact["id"] for fact in facts],
            "changes": [{"fact_id": fact["id"], **deepcopy(fact["payload"])} for fact in facts],
            "receipt": {name: deepcopy(receipt[name]) for name in RECEIPT_FIELDS},
            "source_metadata": {"attribution": "wt", "threshold": receipt["threshold"],
                                "firing": receipt["source"], "tension_at_firing": receipt["wt"],
                                "building_base_increment_at_firing": (
                                    state["wt_thresholds"][key].get("building_base_increment", 0)
                                    if state["wt_thresholds"][key]["revision"] == receipt["revision"]
                                    else None), "label": None, "spirit": None},
            "recipient_ids": recipients,
            "recipient_evidence": {str(user_id): {"registered": True, "country": country}
                                   for user_id in recipients},
        }
        ext["groups"][group_id] = {"content": content, "transport": {
            "recipients": {str(user_id): initial_transport(now) for user_id in recipients}}}
        ext["next_group_sequence"] = number + 1
    validate_extension(state, mode=mode)
