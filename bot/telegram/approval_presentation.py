"""Read-only presentation of fixed approval definitions."""
from __future__ import annotations

from html import escape

from ..domain.decision_approvals import normalize_approval_stages
from .admin_primitives import render_effects_html


def approval_summary(value, translate, *, allow_country_bindings: bool = False,
                     spirit_names=None) -> str:
    if value is None:
        return ""
    try:
        stages = normalize_approval_stages(value, allow_country_bindings=allow_country_bindings)
    except (TypeError, ValueError) as exc:
        return translate("resolution", "invalid_approvals",
                         default="Invalid approval configuration: {detail}", detail=escape(str(exc)))
    lines = [translate("resolution", "approval_heading", default="Approvals after consumption:")]
    for index, stage in enumerate(stages, 1):
        target = stage.get("country", translate("resolution", "sysadmin", default="SysAdmin"))
        kind = (translate("resolution", "country_approval", default="Country Approval")
                if stage["kind"] == "country_approval" else
                translate("resolution", "admin_approval", default="Admin Approval"))
        lines.append(f"{index}. <b>{escape(target)}</b> — {escape(kind)}")
        for key in ("accept_effects", "decline_effects"):
            label = (translate("resolution", "accept_effects", default="Accept")
                     if key == "accept_effects" else
                     translate("resolution", "decline_effects", default="Decline"))
            effects = render_effects_html(stage[key], translate, spirit_names)
            lines.append(f"  {escape(label)}: {effects or escape(translate('resolution', 'no_effects', default='No numeric effects.'))}")
    return "\n".join(lines)
