"""Player control-decision selection and navigation workflow."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape
from typing import Any, Dict, List

from ..application import DecisionWarService
from ..config import BotConfig
from ..database import Database
from ..domain.state_changes import condition_failures, projection_failure, ProjectionFailure
from ..domain.effect_policy import EffectExecutionPolicy
from ..domain.decision_failures import DecisionFailureReason
from ..domain.ownership import player_controls_country
from ..keyboards import control_decision_player_keyboard
from ..player_presentation import (decision_effects_html, player_condition_text, country_label,
                                   manual_action_html, manual_marker, decision_followups_html)
from .common import edit_html_pages
from .branch_presentation import branch_summary, target_summary
from .approval_presentation import approval_summary
from .common import (
    _control_decision_is_available,
    _control_decision_max_uses,
    _control_decision_player_status_icon,
    _control_decision_usage_counts,
    _control_decision_uses_remaining,
    _current_move_number,
    _normalise_condition_entries,
    _paginate,
    get_translator as _get_translator,
    resource_emojis as _resource_emojis,
)

async def show_country_decisions(
    query, context, config: BotConfig, db: Database, page: int = 0, *,
    country_view, country_name: str, flow_token: str,
) -> None:
    translate = _get_translator(context, query.from_user.id)
    snapshot = db.snapshot()
    if not player_controls_country(snapshot, query.from_user.id, country_name):
        await query.answer(
            translate(
                "country_view", "stale_flow",
                default="This country screen has expired. Open My Country again.",
            ),
            show_alert=True,
        )
        return

    decisions = db.list_control_decisions(country_name)
    visible_decisions, total_pages, current_page = _paginate(
        decisions, page, per_page=1 if any(len(d.get("description", "")) > 500 for d in decisions) else 5
    )
    emoji_map = _resource_emojis(context)
    current_move = _current_move_number(snapshot)
    usage_counts = _control_decision_usage_counts(snapshot, country_name, decisions)
    selection = snapshot.get("control_decision_choices", {}).get(country_name)
    selected_number = None
    if selection and int(selection.get("move", 0)) == current_move:
        try:
            selected_number = int(selection.get("number"))
        except (TypeError, ValueError):
            selected_number = None

    lines: List[str] = []
    decisions_with_status: List[Dict[str, Any]] = []
    if not decisions:
        lines.append(
            translate(
                "control_decisions",
                "none_available",
                default="No control decisions configured for your country.",
            )
        )
    else:
        for entry in visible_decisions:
            number = entry.get("number")
            local_failed, _ = condition_failures(
                entry, snapshot, country_name, selection=True
            )
            payment_issue = None if local_failed else projection_failure(
                snapshot, country_name, entry, selection=True,
                policy=EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT,
            )
            resource_failed = payment_issue is not None
            available = _control_decision_is_available(entry, usage_counts)
            selectable = not local_failed and not resource_failed and available
            if entry.get("enabled", True) is False:
                status = "disabled"
            else:
                status = (
                    "unavailable"
                    if not selectable
                    else ("selected" if selected_number == number else "available")
                )
            status_icon = _control_decision_player_status_icon(translate, status)
            entry_with_status = dict(entry)
            entry_with_status["_player_status"] = status
            decisions_with_status.append(entry_with_status)
            name = escape(campaign_text(str(entry.get("name", number)), translate))
            description = escape(campaign_text(entry.get("description", ""), translate))
            remaining = _control_decision_uses_remaining(entry, usage_counts)
            if remaining is None:
                uses_text = translate(
                    "control_decisions",
                    "uses_unlimited",
                    default="Unlimited",
                )
                uses_label = translate(
                    "control_decisions",
                    "uses_line_unlimited",
                    default="Uses: {uses}",
                    uses=uses_text,
                )
            else:
                try:
                    number_value = int(number)
                except (TypeError, ValueError):
                    number_value = None
                used_count = usage_counts.get(number_value, 0) if number_value is not None else 0
                max_uses = _control_decision_max_uses(entry)
                uses_label = translate(
                    "control_decisions",
                    "uses_line",
                    default="Uses: {used}/{max}",
                    used=used_count,
                    max=max_uses,
                )
            entry_with_status["_player_uses_label"] = uses_label
            reason_line = ""
            if status in {"unavailable", "disabled"}:
                reason_key = None
                reason_default = "Unavailable"
                if entry.get("enabled", True) is False:
                    reason_key = "unavailable_reason_disabled"
                    reason_default = "Disabled by admins"
                elif remaining is not None and remaining <= 0:
                    reason_key = "unavailable_reason_used"
                    reason_default = "Already used"
                elif payment_issue == ProjectionFailure.INVALID_ASSIGNMENT:
                    reason_key = "configuration_not_met"
                    reason_default = "This Decision's setup is unavailable. Contact an Admin or choose another Decision."
                elif resource_failed:
                    reason_key = "unavailable_reason_resources"
                    reason_default = "Not enough resources"
                elif local_failed:
                    reason_key = "unavailable_reason_conditions"
                    reason_default = "Conditions aren't met"
                if reason_key:
                    reason_text = translate(
                        "control_decisions",
                        reason_key,
                        default=reason_default,
                    )
                    reason_line = f"\n{escape(reason_text)}"
            conditions = _normalise_condition_entries(entry.get("conditions"))
            if conditions:
                condition_labels = [
                    player_condition_text(condition, country_name, snapshot, translate, emoji_map)
                    for condition in conditions
                ]
                conditions_text = escape(", ".join(condition_labels))
                conditions_line = translate(
                    "control_decisions",
                    "conditions_line",
                    default="Conditions: {conditions}",
                    conditions=conditions_text,
                )
            else:
                conditions_line = translate(
                    "control_decisions",
                    "conditions_none",
                    default="None",
                )
            language = db.get_player_language(query.from_user.id)
            typed_text = decision_effects_html(entry, country_name, snapshot, translate, emoji_map)
            branch_text = branch_summary(entry.get("player_branch"), language, translate,
                                         allow_country_bindings=bool(entry.get("target_slots")),
                                         acting=country_name, state=snapshot, resource_emojis=emoji_map)
            approval_text = approval_summary(entry.get("approval_stages"), translate,
                                             allow_country_bindings=bool(entry.get("target_slots")),
                                             acting=country_name, state=snapshot, resource_emojis=emoji_map)
            targets = target_summary(entry, country_name, snapshot, translate, emoji_map)
            followups = decision_followups_html(entry, country_name, snapshot, translate, emoji_map, language=language)
            manual_text = manual_action_html(entry, language, translate)
            changes_line = ""
            if branch_text or approval_text:
                immediate = translate("resolution", "immediate_heading", default="Immediate when consumed:")
                changes_line = f"\n<b>{escape(immediate)}</b>"
                if not typed_text:
                    typed_text = escape(translate("resolution", "no_effects", default="No numeric effects."))
            lines.append(
                f"{status_icon}{manual_marker(entry)} <b>#{number}</b> {name}\n{description}{reason_line}\n{conditions_line}{changes_line}"
                + (f"\n{typed_text}" if typed_text else "")
                + (f"\n\n{manual_text}" if manual_text else "")
                + (f"\n{branch_text}" if branch_text else "")
                + (f"\n{approval_text}" if approval_text else "")
                + (f"\n{followups}" if followups else "")
                + (f"\n{targets}" if targets else "")
            )

    header = translate(
        "control_decisions",
        "player_header",
        default="Control decisions for <b>{country}</b> (move {move}).",
        country=escape(country_label(country_name, snapshot, translate)),
        move=current_move,
    )
    legend = translate(
        "control_decisions",
        "control_decisions",
        default=(
            "⚪️ - decision available\n"
            "🔴 - decision unavailable (already used/conditions not met)\n"
            "🟡 - contact admins\n"
            "🟢 - control decision selected (will be executed at the end of the move)"
        ),
    )
    text = header + "\n\n" + "\n\n".join(lines) + "\n\n" + legend
    keyboard = control_decision_player_keyboard(
        decisions_with_status,
        selected_number,
        translate=translate,
        page=current_page,
        total_pages=total_pages,
        flow_token=flow_token,
    )
    await edit_html_pages(query, context,
        text,
        reply_markup=keyboard,
    )


async def select_country_decision(
    query,
    number_token: str,
    context,
    config: BotConfig,
    db: Database,
    page: int = 0,
    *,
    country_view, country_name: str, flow_token: str,
) -> None:
    translate = _get_translator(context, query.from_user.id)
    snapshot = db.snapshot()
    if not player_controls_country(snapshot, query.from_user.id, country_name):
        await query.answer(
            translate(
                "country_view", "stale_flow",
                default="This country screen has expired. Open My Country again.",
            ),
            show_alert=True,
        )
        return

    try:
        number = int(number_token)
    except (TypeError, ValueError):
        await query.answer(
            translate(
                "control_decisions",
                "invalid_selection",
                default="Invalid decision selection.",
            ),
            show_alert=True,
        )
        return

    result = DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=query.from_user.id, country=country_name, number=number
    )
    if result.status == "unauthorized":
        await query.answer(translate("country_view", "stale_flow",
            default="This country screen has expired. Open My Country again."), show_alert=True)
        return
    if result.status == "cleared":
        await query.answer(
            translate(
                "control_decisions",
                "selection_cleared",
                default="Decision cleared for the current move.",
            )
        )
        await show_country_decisions(
            query,
            context,
            config,
            db,
            page=page,
            country_view=country_view,
            country_name=country_name,
            flow_token=flow_token,
        )
        return
    if result.status == "already_used":
        await query.answer(
            translate(
                "control_decisions",
                "max_uses_reached",
                default="This decision has no remaining uses.",
            ),
            show_alert=True,
        )
    elif result.status == "conditions_not_met" and result.reason == DecisionFailureReason.CONFIGURATION:
        await query.answer(translate("control_decisions", "configuration_not_met",
            default="This Decision's setup is unavailable. Contact an Admin or choose another Decision."),
            show_alert=True)
    elif result.status == "conditions_not_met":
        await query.answer(
            translate(
                "control_decisions",
                "resources_not_met" if result.reason == DecisionFailureReason.NONFINANCIAL_PAYMENT else "conditions_not_met",
                default=("You do not have the required resources for this Decision."
                         if result.reason == DecisionFailureReason.NONFINANCIAL_PAYMENT else
                         "This Decision's requirements are not met. Review its conditions or choose another Decision."),
            ),
            show_alert=True,
        )
    elif result.status == "disabled":
        await query.answer(
            translate(
                "control_decisions",
                "decision_disabled",
                default="This Decision is currently disabled by Admins.",
            ),
            show_alert=True,
        )
    elif result.status not in {"saved"}:
        await query.answer(
            translate(
                "control_decisions",
                "selection_failed",
                default="Unable to select this decision.",
            ),
            show_alert=True,
        )
    else:
        await query.answer(
            translate(
                "control_decisions",
                "selection_saved",
                default="Decision saved for the current move.",
            )
        )
    await show_country_decisions(
        query,
        context,
        config,
        db,
        page=page,
        country_view=country_view,
        country_name=country_name,
        flow_token=flow_token,
    )
