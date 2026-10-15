"""Validated delayed player choices on Control Decision definitions."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .effects import normalize_effects
from .structured_conditions import normalize_conditions


def normalize_player_branch_effects(raw: Any, *, allow_country_bindings: bool = False) -> list[dict[str, Any]]:
    effects = normalize_effects(raw)
    if len(effects) > 8:
        raise ValueError("player branch supports at most 8 effects per option")
    for effect in effects:
        if effect["type"] in {"add_global", "activate_spirit", "deactivate_spirit"}:
            continue
        target = effect["target"]
        if isinstance(target, Mapping) and "binding" in target and not allow_country_bindings:
            raise ValueError("player choice target bindings require runtime target selection (Step 3.4)")
        if effect["type"] == "set_country_flag":
            continue
        resource = effect["resource"]
        if isinstance(resource, Mapping) and "binding" in resource:
            raise ValueError("player choice resource bindings require runtime resource selection (Step 3.4)")
    return effects


def normalize_player_branch(raw: Any, *, allow_country_bindings: bool = False) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != {"options"}:
        raise ValueError("player_branch must contain options")
    options = raw["options"]
    if not isinstance(options, list) or not 2 <= len(options) <= 8:
        raise ValueError("player_branch requires 2–8 options")
    normalized = []
    ids = set()
    total_effects = 0
    for option in options:
        required = {"id", "label", "effects"}
        if (not isinstance(option, Mapping) or not required <= set(option)
                or set(option) - required - {"conditions"}):
            raise ValueError("invalid player branch option")
        option_id = option["id"]
        if (not isinstance(option_id, str) or not 1 <= len(option_id) <= 12
                or not option_id.isascii() or not option_id.isalnum() or option_id in ids):
            raise ValueError("invalid or duplicate player branch option id")
        label = option["label"]
        if isinstance(label, str):
            label = {"en": label, "uk": label}
        if (not isinstance(label, Mapping) or set(label) != {"en", "uk"}
                or any(not isinstance(value, str) or not value.strip() or len(value) > 120
                       for value in label.values())):
            raise ValueError("branch option label requires EN and UK text")
        ids.add(option_id)
        effects = normalize_player_branch_effects(option["effects"],
                                                  allow_country_bindings=allow_country_bindings)
        total_effects += len(effects)
        if total_effects > 20:
            raise ValueError("player branch supports at most 20 effects total")
        normalized.append({"id": option_id, "label": dict(label),
                           "effects": effects})
        if "conditions" in option:
            normalized[-1]["conditions"] = normalize_conditions(option["conditions"])
    return {"options": deepcopy(normalized)}
