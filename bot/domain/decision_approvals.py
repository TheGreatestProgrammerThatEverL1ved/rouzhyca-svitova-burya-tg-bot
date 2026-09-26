"""Bounded fixed approval stages on Control Decisions."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .decision_branches import normalize_player_branch_effects


def normalize_approval_stages(raw: Any, *, countries: Mapping[str, Any] | None = None,
                              allow_country_bindings: bool = False) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
        raise ValueError("approval_stages requires 1–8 stages")
    result = []
    ids = set()
    total_effects = 0
    for stage in raw:
        if not isinstance(stage, Mapping):
            raise ValueError("approval stage must be an object")
        kind = stage.get("kind")
        required = {"id", "kind", "accept_effects", "decline_effects"}
        if kind == "country_approval":
            required.add("country")
        if set(stage) != required or kind not in {"country_approval", "admin_approval"}:
            raise ValueError("invalid approval stage fields")
        stage_id = stage["id"]
        if (not isinstance(stage_id, str) or not 1 <= len(stage_id) <= 8
                or not stage_id.isascii() or not stage_id.isalnum() or stage_id in ids
                or stage_id == "choice"):
            raise ValueError("invalid or duplicate approval stage id")
        ids.add(stage_id)
        normalized = {"id": stage_id, "kind": kind}
        if kind == "country_approval":
            country = stage["country"]
            if not isinstance(country, str) or not country.strip():
                raise ValueError("approval country must be explicit")
            if countries is not None and country not in countries:
                raise ValueError(f"missing approval country: {country}")
            normalized["country"] = country
        normalized["accept_effects"] = normalize_player_branch_effects(
            stage["accept_effects"], allow_country_bindings=allow_country_bindings)
        normalized["decline_effects"] = normalize_player_branch_effects(
            stage["decline_effects"], allow_country_bindings=allow_country_bindings)
        total_effects += len(normalized["accept_effects"]) + len(normalized["decline_effects"])
        if total_effects > 20:
            raise ValueError("approval stages support at most 20 effects total")
        result.append(normalized)
    return deepcopy(result)
