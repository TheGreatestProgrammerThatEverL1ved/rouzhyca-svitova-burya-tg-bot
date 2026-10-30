"""Bounded runtime country slots for deferred Control Decision effects."""
from __future__ import annotations

from typing import Any, Mapping

from .effects import normalize_effects


def normalize_runtime_definition(entry: Mapping[str, Any], *,
                                 countries: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from .decision_approvals import normalize_approval_stages
    from .decision_branches import normalize_player_branch, normalize_player_branch_effects

    slots = normalize_target_slots(entry["target_slots"]) if "target_slots" in entry else []
    branch = (normalize_player_branch(entry["player_branch"], allow_country_bindings=bool(slots))
              if "player_branch" in entry else None)
    approvals = (normalize_approval_stages(entry["approval_stages"], countries=countries,
                                            allow_country_bindings=bool(slots))
                 if "approval_stages" in entry else None)
    if "resolution_effects" in entry and not slots:
        raise ValueError("resolution_effects require target slots")
    if "resolution_effects" in entry and branch is not None:
        raise ValueError("resolution_effects cannot coexist with a player branch")
    effects = (normalize_player_branch_effects(entry["resolution_effects"],
                                                allow_country_bindings=True)
               if "resolution_effects" in entry else None)
    if slots:
        bundles = ([option["effects"] for option in branch["options"]] if branch else [])
        if approvals:
            bundles.extend(stage[key] for stage in approvals
                           for key in ("accept_effects", "decline_effects"))
        if effects is not None:
            bundles.append(effects)
        validate_slot_effects(slots, bundles)
    return {"target_slots": slots, "player_branch": branch,
            "approval_stages": approvals, "resolution_effects": effects}


def normalize_target_slots(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
        raise ValueError("target_slots requires 1–8 country slots")
    result = []
    names: set[str] = set()
    for slot in raw:
        required = {"kind", "bindings", "min", "max", "allow_self"}
        if (not isinstance(slot, Mapping) or not required <= set(slot)
                or set(slot) - required - {"labels"}):
            raise ValueError("invalid target slot fields")
        kind, bindings = slot["kind"], slot["bindings"]
        minimum, maximum = slot["min"], slot["max"]
        if kind not in {"country", "countries"} or not isinstance(bindings, list):
            raise ValueError("unsupported target slot")
        if (type(minimum) is not int or type(maximum) is not int
                or not 1 <= minimum <= maximum <= 8 or len(bindings) != maximum
                or (kind == "country" and (minimum, maximum) != (1, 1))
                or (kind == "countries" and maximum < 2)):
            raise ValueError("invalid target slot cardinality")
        if type(slot["allow_self"]) is not bool:
            raise ValueError("allow_self must be boolean")
        for name in bindings:
            if (not isinstance(name, str) or not 1 <= len(name) <= 12
                    or not name.isascii() or not name.isalnum() or name in names):
                raise ValueError("invalid or duplicate target binding name")
            names.add(name)
        result.append({"kind": kind, "bindings": list(bindings), "min": minimum,
                       "max": maximum, "allow_self": slot["allow_self"]})
        if "labels" in slot:
            labels = slot["labels"]
            if not isinstance(labels, Mapping) or set(labels) - set(bindings):
                raise ValueError("labels must reference declared target bindings")
            normalized = {}
            for binding, texts in labels.items():
                if (not isinstance(texts, Mapping) or set(texts) - {"en", "uk"}
                        or any(not isinstance(text, str) or not text.strip()
                               or len(text) > 80 or any(ord(c) < 32 for c in text)
                               for text in texts.values())):
                    raise ValueError("target labels require optional EN/UK text of 1–80 characters")
                normalized[binding] = dict(texts)
            result[-1]["labels"] = normalized
    return result


def validate_slot_effects(slots: list[dict[str, Any]], bundles: list[Any]) -> None:
    declared = {name for slot in slots for name in slot["bindings"]}
    for raw in bundles:
        for effect in normalize_effects(raw):
            if effect["type"] in {"add_global", "activate_spirit", "deactivate_spirit"}:
                continue
            target = effect["target"]
            if isinstance(target, Mapping) and "binding" in target:
                name = target["binding"]
                if name not in declared:
                    raise ValueError(f"undeclared country binding: {name}")
            if effect["type"] == "set_country_flag":
                continue
            resource = effect["resource"]
            if isinstance(resource, Mapping) and "binding" in resource:
                raise ValueError("runtime resource selection has no approved source")


def selected_effects(effects: list[dict[str, Any]], slots: list[dict[str, Any]],
                     bindings: Mapping[str, str]) -> list[dict[str, Any]]:
    optional = {name for slot in slots for name in slot["bindings"][slot["min"]:]}
    return [effect for effect in effects if not (
        effect["type"] in {"add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt", "set_country_flag"} and isinstance(effect["target"], Mapping)
        and effect["target"].get("binding") in optional
        and effect["target"]["binding"] not in bindings)]


def validate_selected_countries(slots: list[dict[str, Any]], bindings: Mapping[str, str],
                                acting_country: str, countries: Mapping[str, Any],
                                *, complete: bool) -> list[str]:
    issues = []
    declared = {name for slot in slots for name in slot["bindings"]}
    for name in bindings:
        if name not in declared:
            issues.append(f"undeclared country binding: {name}")
    for slot in slots:
        selected = [bindings[name] for name in slot["bindings"] if name in bindings]
        if complete and not slot["min"] <= len(selected) <= slot["max"]:
            issues.append("target slot cardinality is incomplete")
        if len(selected) != len(set(selected)):
            issues.append("duplicate countries in distinct target slot")
        for target in selected:
            if target not in countries:
                issues.append(f"missing bound country: {target}")
            if target == acting_country and not slot["allow_self"]:
                issues.append("self target is not allowed")
        # Bindings occupy a prefix so an optional third choice cannot masquerade as the first.
        if [name for name in slot["bindings"] if name in bindings] != slot["bindings"][:len(selected)]:
            issues.append("target slot bindings are out of order")
    return issues
