"""Validated delayed player choices on Control Decision definitions."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .effects import normalize_effects


def normalize_player_branch(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != {"options"}:
        raise ValueError("player_branch must contain options")
    options = raw["options"]
    if not isinstance(options, list) or not 2 <= len(options) <= 8:
        raise ValueError("player_branch requires 2–8 options")
    normalized = []
    ids = set()
    total_effects = 0
    for option in options:
        if not isinstance(option, Mapping) or set(option) != {"id", "label", "effects"}:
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
        effects = normalize_effects(option["effects"])
        total_effects += len(effects)
        if len(effects) > 8 or total_effects > 20:
            raise ValueError("player branch supports at most 8 effects per option and 20 total")
        normalized.append({"id": option_id, "label": dict(label),
                           "effects": effects})
    return {"options": deepcopy(normalized)}
