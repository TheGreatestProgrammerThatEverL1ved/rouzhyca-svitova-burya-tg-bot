"""Read-only presentation of delayed player-choice bundles."""
from __future__ import annotations

from html import escape
from typing import Any

from ..domain.decision_branches import normalize_player_branch
from ..domain.resolutions import localized
from .admin_primitives import render_effects_html


def branch_summary(branch: Any, language: str, translate, *, allow_country_bindings: bool = False,
                   spirit_names=None) -> str:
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
        effects = render_effects_html(option["effects"], translate, spirit_names)
        lines.append(f"• <b>{label}</b>" + (f"\n{effects}" if effects else ""))
    return "\n".join(lines)
