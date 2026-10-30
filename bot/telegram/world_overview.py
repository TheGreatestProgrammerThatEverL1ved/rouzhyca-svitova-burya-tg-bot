"""Read-only global WT projection and links to the existing private war workflow."""
from html import escape
from secrets import token_urlsafe

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import BadRequest

from ..domain.ownership import is_registered_player
from ..domain.wt_rules import building_base_increment, tension
from ..presentation import paginate_html
from ..utils import format_resource_label
from .common import get_translator, resource_emojis

_KEY = "world_overview_flows"


def overview_pages(snapshot, translate, emojis):
    """Use current definitions for previews; receipts prove firing, not actual losses."""
    def text(key, **values):
        return escape(translate("world_overview", key, **values))

    wt = tension(snapshot)
    lines = ["<b>" + text("heading") + "</b>", text("tension", wt=wt),
             text("war_on") if snapshot["world_war"] else text("war_off"),
             text("independent"), "", text("pricing", increment=building_base_increment(snapshot, "factories")),
             text("pricing_explanation"), "", text("thresholds"), text("preview")]
    definitions = snapshot["wt_thresholds"]
    receipts = snapshot["wt_threshold_receipts"]
    if not definitions:
        lines.append(text("empty"))
    for key in sorted(definitions, key=int):
        definition = definitions[key]
        lines.extend(["", "<b>" + text("threshold", threshold=key, revision=definition["revision"]) + "</b>"])
        receipt = receipts.get(key)
        if receipt:
            source = (translate("wt_rules", "automatic") if receipt["source"] == "automatic"
                      else translate("wt_rules", "manual"))
            lines.append(text("receipt", move=receipt["move"], wt=receipt["wt"],
                              revision=receipt["revision"], source=source))
        elif not definition["effects"]:
            lines.append(text("no_once"))
        else:
            lines.append(text("upcoming") if wt < int(key) else text("reached_unfired"))
        if definition["effects"]:
            lines.append(text("once"))
            for resource, delta in definition["effects"].items():
                label = format_resource_label(resource, emojis, translator=translate)
                lines.append(escape(f"• {label}: {delta:+d}"))
        increment = definition.get("building_base_increment", 0)
        if increment:
            status = (translate("wt_rules", "active") if wt >= int(key)
                      else translate("wt_rules", "inactive"))
            lines.append(text("threshold_pricing", increment=increment, status=status))
    return paginate_html("\n".join(lines), limit=3000)


def _resolve(query, context, db, token):
    flow = context.user_data.get(_KEY, {}).get(token)
    if (not flow or flow["database"] != id(db) or flow["user"] != query.from_user.id
            or flow["message"] != query.message.message_id
            or flow["chat"] != getattr(getattr(query.message, "chat", None), "id", None)
            or not is_registered_player(db.snapshot(), query.from_user.id)):
        return None
    return flow


async def _stale(query, context):
    translate = get_translator(context, query.from_user.id)
    await query.answer(translate("world_overview", "stale"), show_alert=True)


async def show(query, context, db, *, token=None, page=0):
    if not is_registered_player(db.snapshot(), query.from_user.id):
        await _stale(query, context)
        return
    if token is None:
        token = token_urlsafe(9)
        flows = context.user_data.setdefault(_KEY, {})
        flows[token] = {"database": id(db), "user": query.from_user.id,
                        "message": query.message.message_id,
                        "chat": getattr(getattr(query.message, "chat", None), "id", None)}
        while len(flows) > 100:
            flows.pop(next(iter(flows)))
    if _resolve(query, context, db, token) is None:
        await _stale(query, context)
        return
    translate = get_translator(context, query.from_user.id)
    pages = overview_pages(db.snapshot(), translate, resource_emojis(context))
    page = max(0, min(page, len(pages) - 1))
    rows, nav = [], []
    if page:
        nav.append(InlineKeyboardButton(translate("admin_list_navigation", "prev"),
                                        callback_data=f"world:{token}:page:{page - 1}"))
    if page + 1 < len(pages):
        nav.append(InlineKeyboardButton(translate("admin_list_navigation", "next"),
                                        callback_data=f"world:{token}:page:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(translate("world_overview", "refresh"),
                                     callback_data=f"world:{token}:page:0")])
    rows.append([InlineKeyboardButton(translate("country_view", "my_wars_button"),
                                     callback_data=f"world:{token}:wars")])
    rows.append([InlineKeyboardButton(translate("general", "back"), callback_data="menu:main")])
    try:
        await query.edit_message_text(pages[page], parse_mode=ParseMode.HTML,
                                      reply_markup=InlineKeyboardMarkup(rows))
    except BadRequest as exc:
        # Refresh or repeated page clicks can leave both text and markup unchanged.
        if "message is not modified" not in str(exc).lower():
            raise


async def handle(query, parts, context, config, db):
    try:
        token, action, *args = parts
        if _resolve(query, context, db, token) is None:
            raise ValueError
        if action == "page" and len(args) == 1:
            await show(query, context, db, token=token, page=int(args[0]))
            return
        if action == "wars" and not args:
            from .country import show_country_view
            await show_country_view(query, context, config, db, destination="wars",
                                    return_callback="menu:world")
            return
    except ValueError:
        pass
    await _stale(query, context)
