"""Persisted player-choice inbox and response adapter."""
from __future__ import annotations

import logging
import re
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..application.resolutions import ResolutionService
from ..config import BotConfig
from ..database import Database
from ..domain.effects import EffectError
from ..domain.ownership import player_controls_country
from ..roles import role_ids_from_state
from .admin_primitives import render_effects_html
from .common import get_translator


logger = logging.getLogger(__name__)
_ID = re.compile(r"[0-9a-f]{32}\Z")
_OPTION = re.compile(r"[A-Za-z0-9]{1,12}\Z")


def _language(db: Database, actor_id: int) -> str:
    return db.get_player_language(actor_id)


def _is_player_choice(view: dict | None) -> bool:
    return bool(view and view.get("source", {}).get("kind") == "control_decision"
                and view.get("stage", {}).get("kind") == "choice")


def _may_view(db: Database, config: BotConfig, view: dict, actor_id: int) -> bool:
    if view["status"] == "pending":
        return actor_id in view["eligible_actor_ids"]
    country = view["source"]["country"]
    state = db.snapshot()
    if player_controls_country(state, actor_id, country):
        return True
    controllers = [player_id for player_id in state.get("players", {})
                   if str(player_id).isdigit() and player_controls_country(state, int(player_id), country)]
    return not controllers and actor_id in role_ids_from_state("sysadmin", config, state)


async def show_inbox(query, context, config: BotConfig, db: Database,
                     *, country: str | None = None, page: int = 0) -> None:
    actor_id = query.from_user.id
    translate = get_translator(context, actor_id)
    service = ResolutionService(db, config=config)
    views = [view for view in service.list_pending(language=_language(db, actor_id))
             if _is_player_choice(view) and actor_id in view["eligible_actor_ids"]
             and (country is None or view["source"]["country"] == country)]
    views.sort(key=lambda view: (view["available_move"], view["source"]["country"], view["id"]))
    pages = max(1, (len(views) + 7) // 8)
    page = max(0, min(page, pages - 1))
    lines = [translate("resolution", "inbox_heading", default="<b>Pending player choices</b>")]
    rows = []
    for view in views[page * 8:(page + 1) * 8]:
        label = f"{view['source']['country']}: {view['title']}"
        lines.append(f"• {escape(label)} — {translate('resolution', 'available_move', default='available move {move}', move=view['available_move'])}")
        rows.append([InlineKeyboardButton(text=label[:60], callback_data=f"r:v:{view['id']}")])
    if not views:
        lines.append(translate("resolution", "inbox_empty", default="No pending choices for you."))
    if pages > 1:
        navigation = []
        if page:
            navigation.append(InlineKeyboardButton(
                text=translate("admin_list_navigation", "prev", default="⬅️ Prev"),
                callback_data=f"r:i:{page - 1}"))
        if page + 1 < pages:
            navigation.append(InlineKeyboardButton(
                text=translate("admin_list_navigation", "next", default="Next ➡️"),
                callback_data=f"r:i:{page + 1}"))
        rows.append(navigation)
    rows.append([InlineKeyboardButton(text=translate("general", "back", default="⬅️ Back"),
                                      callback_data="menu:main")])
    await query.edit_message_text("\n".join(lines), parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(rows))


async def show_detail(query, context, config: BotConfig, db: Database,
                      resolution_id: str) -> None:
    actor_id = query.from_user.id
    translate = get_translator(context, actor_id)
    service = ResolutionService(db, config=config)
    view = service.view(resolution_id, language=_language(db, actor_id))
    if not _is_player_choice(view) or not _may_view(db, config, view, actor_id):
        await query.answer(translate("resolution", "not_available",
                                     default="This choice is unavailable to you."), show_alert=True)
        return
    lines = [f"<b>{escape(view['title'])}</b>", escape(view["description"]),
             translate("resolution", "source_consumed",
                       default="The Control Decision was consumed in move {move}. This choice is available from move {available}.",
                       move=service.get(resolution_id)["source"]["move"],
                       available=view["available_move"])]
    rows = []
    if view["status"] == "pending":
        if not view["available"]:
            lines.append(translate("resolution", "not_yet_available",
                                   default="Wait until the available move."))
        for option in view["stage"]["options"]:
            label = escape(option["label"])
            effects = render_effects_html(option["effects"], translate)
            lines.append(f"\n• <b>{label}</b>" + (f"\n{effects}" if effects else ""))
            callback = (f"r:p:{view['id']}:{option['id']}:{view['revision']}:"
                        f"{view['stage']['revision']}:{view['stage']['id']}")
            if view["available"] and len(callback.encode("utf-8")) <= 64:
                rows.append([InlineKeyboardButton(text=option["label"][:60],
                                                  callback_data=callback)])
    else:
        selected_id = view["responses"][-1]["option_id"]
        selected = next(option for option in view["stage"]["options"]
                        if option["id"] == selected_id)
        lines.append(translate("resolution", "outcome",
                               default="Resolved: {option}", option=escape(selected["label"])))
        applied = view["outcome"]["effects"]
        if applied:
            lines.append(translate("resolution", "effects_applied",
                                   default="Branch effects applied."))
            for effect in applied:
                target = (f"{effect['country']}.{effect['resource']}"
                          if "country" in effect else f"global.{effect['name']}")
                lines.append(f"• <code>{escape(target)}: {effect['before']} → {effect['after']}</code>")
        else:
            lines.append(translate("resolution", "no_effects", default="No numeric effects."))
    rows.append([InlineKeyboardButton(text=translate("general", "back", default="⬅️ Back"),
                                      callback_data="r:i")])
    await query.edit_message_text("\n".join(lines), parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(rows))


async def handle_actions(query, parts: list[str], context, config: BotConfig,
                         db: Database) -> None:
    if parts == ["i"]:
        await show_inbox(query, context, config, db)
        return
    if len(parts) == 2 and parts[0] == "i" and parts[1].isdigit():
        await show_inbox(query, context, config, db, page=int(parts[1]))
        return
    if len(parts) == 2 and parts[0] == "v" and _ID.fullmatch(parts[1]):
        await show_detail(query, context, config, db, parts[1])
        return
    if (len(parts) == 6 and parts[0] == "p" and _ID.fullmatch(parts[1])
            and _OPTION.fullmatch(parts[2]) and parts[3].isdigit()
            and parts[4].isdigit() and parts[5] == "choice"):
        resolution_id, option_id = parts[1:3]
        service = ResolutionService(db, config=config)
        try:
            result = service.respond(resolution_id=resolution_id,
                                     expected_revision=int(parts[3]),
                                     stage_id=parts[5], expected_stage_revision=int(parts[4]),
                                     option_id=option_id, actor_user_id=query.from_user.id)
        except EffectError as exc:
            logger.info("Player choice %s could not apply effects: %s", resolution_id, exc)
            await query.answer(get_translator(context, query.from_user.id)(
                "resolution", "effect_failure",
                default="Choice cannot be applied with current resources. It remains pending."),
                show_alert=True)
            return
        if result.status == "resolved":
            await show_detail(query, context, config, db, resolution_id)
            return
        await query.answer(get_translator(context, query.from_user.id)(
            "resolution", "stale_response",
            default="Choice changed, expired, or is unavailable to you. Reopen your inbox."),
            show_alert=True)
        return
    await query.answer(get_translator(context, query.from_user.id)(
        "resolution", "invalid_callback", default="Invalid choice button."), show_alert=True)
