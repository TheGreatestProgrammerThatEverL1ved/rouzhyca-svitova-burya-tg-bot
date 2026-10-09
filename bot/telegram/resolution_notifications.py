"""Private actionable requests, using immutable source identity and live responders."""
from ..campaign_localization import campaign_text
from html import escape
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from ..application.resolutions import ResolutionService
from ..player_presentation import country_label
from ..presentation import paginate_html
from .common import get_translator

logger = logging.getLogger(__name__)


def notification_html(view, snapshot, translate):
    decision = view["decision"]
    title = (translate("resolution", "action_decision", number=decision["number"],
                       name=escape(campaign_text(decision["name"], translate))) if decision else
             translate("resolution", "action_trigger", title=escape(campaign_text(view["title"], translate))))
    scope = view["stage"]["scope"]
    responder = (country_label(scope["country"], snapshot, translate)
                 if scope["kind"] == "country" else translate("resolution", "sysadmin"))
    action = translate("resolution", "action_" + view["stage"]["kind"],
                       responder=escape(responder))
    if view["sysadmin_fallback"]:
        action += " " + translate("resolution", "action_fallback")
    return translate("resolution", "action_notification", title=title,
                     source=escape(country_label(view["source"]["country"], snapshot, translate)),
                     responder=escape(responder), action=action, move=view["available_move"])


async def notify_resolution(context, config, db, resolution_id):
    service = ResolutionService(db, config=config)
    view = service.view(resolution_id)
    if not view or view["status"] != "pending" or not view["available"]:
        return
    for actor_id in view["eligible_actor_ids"]:
        # Ownership and stage may have changed while a previous recipient was sent.
        current = service.view(resolution_id, language=db.get_player_language(actor_id))
        if (not current or current["status"] != "pending" or not current["available"]
                or actor_id not in current["eligible_actor_ids"]):
            continue
        translate = get_translator(context, actor_id)
        pages = paginate_html(notification_html(current, db.snapshot(), translate))
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
            translate("resolution", "action_open"), callback_data=f"r:v:{resolution_id}")]])
        try:
            for index, page in enumerate(pages):
                await context.bot.send_message(chat_id=actor_id, text=page, parse_mode="HTML",
                    reply_markup=keyboard if index == len(pages) - 1 else None)
        except Exception as exc:
            logger.warning("Failed to notify resolution %s responder %s: %s", resolution_id, actor_id, exc)
