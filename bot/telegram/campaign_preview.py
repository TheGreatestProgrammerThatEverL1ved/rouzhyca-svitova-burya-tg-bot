"""Bounded EN/UK presentation of campaign draft assessments."""
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from ..campaign_localization import campaign_text
from ..domain.campaign_effects import ScheduledCampaignEffect
from ..domain.campaign_modifiers import CampaignModifier
from ..domain.campaign_preview import assess_campaign_modifier, assess_scheduled_effect, schedule_samples
from ..presentation import modifier_label, paginate_html
from .admin_primitives import render_effects_html, spirit_names


def assessment_text(snapshot, definition, translate, *, scheduled):
    lines = [translate("campaign_preview", "snapshot", move=snapshot["global_variables"]["move_number"])]
    if scheduled:
        model = ScheduledCampaignEffect.from_mapping(definition)
        moves, more = schedule_samples(model)
        lines.append(translate("campaign_preview", "samples",
                               moves=", ".join(map(str, moves)) + (", …" if more else "")))
        lines.append(translate("campaign_preview", "due" if model.is_due(
            int(snapshot["global_variables"]["move_number"])) else "not_due"))
        assessments = assess_scheduled_effect(snapshot, model)
    else:
        model = CampaignModifier.from_mapping(definition)
        lines.append(translate("campaign_preview", "modifier_note"))
        assessments = assess_campaign_modifier(snapshot, model)
    matched = [escape(campaign_text(item.country, translate)) if item.country is not None
               else translate("campaign_preview", "global") for item in assessments if item.matches]
    lines.append(translate("campaign_preview", "matched", countries=", ".join(matched) or
                           translate("campaign_preview", "none")))
    if not assessments:
        lines.append(translate("campaign_preview", "empty"))
    for item in assessments:
        country = (escape(campaign_text(item.country, translate)) if item.country is not None
                   else translate("campaign_preview", "global"))
        # Each reason is deliberately generic; never interpolate evaluated
        # predicate operands or raw evaluator errors into Admin previews.
        reasons = {
            "missing": translate("campaign_preview", "missing"),
            "conditions": translate("campaign_preview", "conditions"),
            "disabled": translate("campaign_preview", "disabled"),
            "not_due": translate("campaign_preview", "not_due"),
            "unaffordable": translate("campaign_preview", "unaffordable"),
            "eligible": translate("campaign_preview", "eligible"),
            "invalid": translate("campaign_preview", "invalid"),
        }
        lines.append(f"<b>{country}</b>: {reasons[item.status]}")
        if item.status != "eligible":
            continue
        if scheduled:
            if any(_foreign_outcome(outcome, item.country, snapshot) for outcome in item.outcomes):
                lines.append(translate("campaign_preview", "foreign_results", effects=render_effects_html(
                    definition.get("effects", []), translate, spirit_names(snapshot))))
            for outcome in item.outcomes:
                if _foreign_outcome(outcome, item.country, snapshot):
                    continue
                rendered = render_effects_html([_outcome_operation(outcome)], translate, spirit_names(snapshot))
                lines.append(translate("campaign_preview", "outcome", effect=rendered,
                                       before=_value_text(outcome["before"], translate),
                                       after=_value_text(outcome["after"], translate)))
        else:
            lines.append(translate("campaign_preview", "factor",
                                   modifier=escape(modifier_label(model.modifier_key, translate)),
                                   multiplier=model.multiplier))
    lines.append(translate("campaign_preview", "readonly"))
    return "\n".join(lines)


def _foreign_outcome(outcome, country, snapshot):
    if "spirit_id" in outcome:
        return snapshot.get("spirits", {}).get(outcome["spirit_id"], {}).get("country") != country
    return outcome.get("country", country) != country


def _value_text(value, translate):
    if isinstance(value, bool):
        return translate("campaign_preview", "yes" if value else "no")
    return escape(str(value))


def _outcome_operation(outcome):
    kind = outcome["type"]
    if kind in {"activate_spirit", "deactivate_spirit"}:
        return {"type": kind, "spirit_id": outcome["spirit_id"]}
    if kind == "add_global":
        return {"type": kind, "name": outcome["name"], "value": outcome["after"] - outcome["before"]}
    if kind == "set_country_flag":
        return {"type": kind, "target": {"fixed": outcome["country"]},
                "flag": outcome["flag"], "value": outcome["after"]}
    return {"type": kind, "target": {"fixed": outcome["country"]},
            "resource": outcome["resource"], "value": outcome["after"] if kind.startswith("set_")
            else outcome["after"] - outcome["before"]}


def preview_page(text, markup, translate, prefix, page=0):
    pages = paginate_html(text, limit=3400)
    page = max(0, min(page, len(pages) - 1))
    rows = list(markup.inline_keyboard)
    if len(pages) > 1:
        navigation = []
        for target, label in ((page - 1, "◀"), (page + 1, "▶")):
            if 0 <= target < len(pages):
                navigation.append(InlineKeyboardButton(label, callback_data=f"{prefix}:preview:page:{target}"))
        rows.insert(0, navigation)
    rows.append([InlineKeyboardButton(translate("admin_help", "button"),
                                     callback_data=f"{prefix}:help:preview")])
    footer = translate("campaign_preview", "page", page=page + 1, pages=len(pages))
    return pages[page] + "\n\n" + footer, InlineKeyboardMarkup(rows), page
