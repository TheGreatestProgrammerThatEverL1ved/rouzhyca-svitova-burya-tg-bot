"""Read-only roles and effect selection over authoritative country-slot semantics."""
from collections.abc import Mapping
from html import escape

from ..domain.target_slots import normalize_target_slots, selected_effects, validate_slot_effects
from ..domain.effects import normalize_effects
from ..utils import format_resource_label
from ..campaign_localization import campaign_text


def binding_labels(slots, translate):
    labels = {}
    language = getattr(translate, "language", "en")
    for slot_number, slot in enumerate(slots, 1):
        for number, binding in enumerate(slot["bindings"], 1):
            labels[binding] = slot.get("labels", {}).get(binding, {}).get(language) or translate(
                "target_roles", "fallback", default="Country role {slot}.{number}",
                slot=slot_number, number=number)
    return labels


def role_title(slots, slot, translate):
    labels = binding_labels(slots, translate)
    return ", ".join(labels[name] for name in slot["bindings"])


def guidance(slot, translate):
    examples = [translate("target_roles", "example_country", letter=letter) for letter in "ABCDEFGH"[:slot["max"]]]
    return translate("target_roles", "guidance", minimum=slot["min"], maximum=slot["max"],
        optional=slot["max"] - slot["min"]) + "\n" + translate(
            "target_roles", "self_yes" if slot["allow_self"] else "self_no") + "\n" + translate(
            "target_roles", "example", required=", ".join(examples[:slot["min"]]),
            extra=", ".join(examples[slot["min"]:]) or translate("target_roles", "no_extra"))


def bound_preview(effects, slots, translate, *, bindings=None):
    """Preview exact selection, without resolving, evaluating or applying effects.

    None means an authored definition with no proposal yet; {} means an actual
    empty proposal. Keep those states distinct when describing optional effects.
    """
    try:
        slots = normalize_target_slots(slots) if slots else []
        effects = normalize_effects(effects)
        validate_slot_effects(slots, [effects])
    except (TypeError, ValueError):
        return translate("target_roles", "invalid_preview")
    labels = binding_labels(slots, translate)
    optional = {name for slot in slots for name in slot["bindings"][slot["min"]:]}
    lines = []
    for effect in effects:
        target = effect.get("target")
        if not isinstance(target, Mapping) or "binding" not in target:
            continue
        binding = target["binding"]
        if bindings is None:
            status = translate("target_roles", "optional" if binding in optional else "required")
        elif not selected_effects([effect], slots, bindings):
            status = translate("target_roles", "skipped")
        elif binding in bindings:
            status = campaign_text(bindings[binding], translate)
        else:
            status = translate("target_roles", "unselected")
        resource = effect.get("resource", effect.get("flag", ""))
        resource = format_resource_label(resource, translator=translate) if "resource" in effect else resource
        operation = translate("effect_editor", effect["type"], default=effect["type"])
        amount = (translate("effect_editor", "true" if effect["value"] else "false")
                  if type(effect["value"]) is bool else str(effect["value"]))
        lines.append(translate("target_roles", "preview_line", role=escape(labels[binding]),
            binding=escape(binding), operation=escape(operation), resource=escape(str(resource)),
            amount=escape(amount), selected=escape(status)))
    if not lines:
        return ""
    return translate("target_roles", "preview_heading") + "\n" + "\n".join(lines) + "\n" + translate(
        "target_roles", "preview_note")
