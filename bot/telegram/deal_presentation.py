"""Read-only Deal bundle presentation shared by authoring and quantity guidance."""
from html import escape

from ..campaign_localization import campaign_text
from .common import format_deal_bundle

BUNDLES = ("inputs", "outputs", "cap_exempt_outputs")


def definition_text(definition, translate, emojis, *, quantity=1):
    t = lambda key, **kw: translate("deal_editor", key, **kw)
    lines = [escape(campaign_text(definition.get("label", ""), translate))]
    for field in BUNDLES:
        scaled = {key: amount * quantity for key, amount in definition.get(field, {}).items()}
        lines.append(t(field) + ": " + (escape(format_deal_bundle(scaled, emojis, translator=translate)) if scaled else translate("general", "none")))
    limit = definition.get("max_per_move", 0)
    lines.append(t("limit", value=limit) + (" — " + t("unlimited") if limit == 0 else ""))
    return "\n".join(lines)
