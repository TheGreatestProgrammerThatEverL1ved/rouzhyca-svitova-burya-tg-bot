"""Read-only presentation of delayed player-choice bundles."""
from __future__ import annotations

from html import escape
from typing import Any, Mapping

from ..domain.resolutions import localized
from .admin_primitives import render_effects_html


def branch_summary(branch: Mapping[str, Any] | None, language: str, translate) -> str:
    if not branch:
        return ""
    lines = [translate("resolution", "definition_heading",
                       default="Choice available next move after this Decision is consumed:")]
    for option in branch["options"]:
        label = escape(localized(option["label"], language))
        effects = render_effects_html(option["effects"], translate)
        lines.append(f"• <b>{label}</b>" + (f"\n{effects}" if effects else ""))
    return "\n".join(lines)
