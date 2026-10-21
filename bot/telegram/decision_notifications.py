"""Best-effort private feedback for selected Decisions not consumed by a move."""
from html import escape
import logging

from ..campaign_localization import campaign_text
from ..domain.decision_failures import DecisionFailureReason
from ..domain.moves import current_move
from ..domain.ownership import player_controls_country
from ..player_presentation import country_label
from ..presentation import paginate_html
from ..runtime_database import database_manager
from .common import get_translator

logger = logging.getLogger(__name__)

_REASON_DEFAULTS = {
    DecisionFailureReason.LOCAL_REQUIREMENTS: "Its local requirements were not satisfied when the move was processed.",
    DecisionFailureReason.HIDDEN_REQUIREMENTS: "Its requirements were not satisfied when the move was processed. Private conditions cannot be detailed here.",
    DecisionFailureReason.NONFINANCIAL_PAYMENT: "A required nonfinancial payment could not be completed when the move was processed.",
    DecisionFailureReason.DISABLED: "The Decision was disabled by Admins before it could be executed.",
    DecisionFailureReason.EXHAUSTED: "The Decision had no remaining uses.",
    DecisionFailureReason.UNAVAILABLE: "The selected Decision definition was unavailable.",
    DecisionFailureReason.CONFIGURATION: "The Decision's configuration was unavailable.",
    DecisionFailureReason.SCHEDULING: "The Decision's Trigger or follow-up could not be scheduled.",
}


def notification_html(country, failure, move, snapshot, translate):
    next_move = max(move + 1, current_move(snapshot))
    identity = translate("control_decisions", "failure_selected", default="Selected Control Decision")
    if failure.number is not None:
        identity = translate("control_decisions", "failure_identity",
                             default="Control Decision #{number}", number=failure.number)
    if failure.name:
        identity += " · " + escape(campaign_text(failure.name, translate))
    reason = translate("control_decisions", "failure_" + failure.reason.value,
                       default=_REASON_DEFAULTS[failure.reason])
    if failure.reason in {DecisionFailureReason.CONFIGURATION, DecisionFailureReason.SCHEDULING,
                          DecisionFailureReason.UNAVAILABLE}:
        action = translate("control_decisions", "failure_contact",
            default="Contact an Admin about this Decision, or select another available Decision for move {move}.",
            move=next_move)
    else:
        action = translate("control_decisions", "failure_next",
            default="Review the requirements and select an available Decision for move {move}.",
            move=next_move)
    return translate("control_decisions", "failure_notice",
        default="{decision} for {country} was not executed in move {move}.\n\n{reason}\n\n{action}",
        decision=identity, country=escape(country_label(country, snapshot, translate)),
        move=move, reason=reason, action=action)


async def notify_decision_failures(context, db, result):
    # Routed updates hold the runtime switch lock through delivery. This guard
    # also rejects stale DB references from direct callers; no replay on startup.
    manager = database_manager(context)
    generation = manager.generation if manager else None
    for country, failure in result.decision_failures.items():
        recipients = {int(actor) for actor in db.snapshot().get("players", {})}
        for actor in sorted(recipients):
            if manager and (manager.active is not db or manager.generation != generation):
                return
            snapshot = db.snapshot()
            if not player_controls_country(snapshot, actor, country):
                continue
            try:
                translate = get_translator(context, actor)
                pages = paginate_html(notification_html(
                    country, failure, result.move_number, snapshot, translate))
                for page in pages:
                    if manager and (manager.active is not db or manager.generation != generation):
                        return
                    if not player_controls_country(db.snapshot(), actor, country):
                        break
                    await context.bot.send_message(chat_id=actor, text=page, parse_mode="HTML")
            except Exception:
                # Avoid logging transport text that could echo a private payload.
                logger.warning("Failed to notify Decision failure for move %s country %s controller %s",
                               result.move_number, country, actor)
