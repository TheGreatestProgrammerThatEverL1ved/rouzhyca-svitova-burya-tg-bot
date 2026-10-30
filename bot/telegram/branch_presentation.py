"""Read-only presentation of delayed player-choice bundles."""
from __future__ import annotations

from html import escape
from typing import Any

from ..domain.decision_branches import normalize_player_branch
from ..domain.resolutions import localized
from .admin_primitives import render_effects_html, render_conditions_html
from ..player_presentation import player_effects_html, player_conditions_html
from .target_presentation import guidance, role_title, bound_preview


def branch_summary(branch: Any, language: str, translate, *, allow_country_bindings: bool = False,
                   spirit_names=None, acting=None, state=None, resource_emojis=None) -> str:
    if branch is None:
        return ""
    try:
        branch = normalize_player_branch(branch, allow_country_bindings=allow_country_bindings)
    except (TypeError, ValueError) as exc:
        heading = translate("resolution", "invalid_definition",
                            default="Player choice configuration is invalid: {detail}",
                            detail=escape(str(exc)))
        return f"<b>{heading}</b>"
    lines = [translate("resolution", "definition_heading",
                       default="Choice available next move after this Decision is consumed:")]
    for option in branch["options"]:
        label = escape(localized(option["label"], language))
        effects = (player_effects_html(option["effects"], acting, state, translate, resource_emojis)
                   if state is not None else render_effects_html(option["effects"], translate, spirit_names))
        lines.append(f"<b>{label}</b>" + (f"\n{effects}" if effects else ""))
        if option.get("conditions"):
            lines.append(player_conditions_html(option["conditions"], acting, state, translate, resource_emojis)
                         if state is not None else render_conditions_html(option["conditions"], translate, spirit_names))
    return "\n".join(lines)


def target_summary(definition, acting, state, translate, resource_emojis=None):
    slots = definition.get("target_slots") or []
    if not slots:
        return ""
    lines = [escape(translate("campaign_display", "target_heading", default="Choose countries next move:"))]
    for slot in slots:
        lines.append(f"<b>{escape(role_title(slots, slot, translate))}</b>\n" + escape(guidance(slot, translate)))
    effects = definition.get("resolution_effects")
    if effects:
        lines.append(player_effects_html(effects, acting, state, translate, resource_emojis))
    bundles = [("", effects or [])] + [(localized(option["label"], getattr(translate, "language", "en")), option["effects"])
        for option in (definition.get("player_branch") or {}).get("options", [])]
    for title, bundle in bundles:
        preview = bound_preview(bundle, slots, translate)
        if preview:
            lines.append((f"<b>{escape(title)}</b>\n" if title else "") + preview)
    return "\n\n".join(lines)
