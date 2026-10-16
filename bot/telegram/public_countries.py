"""Registered-player, read-only country and Spirit discovery.

Public tokens deliberately never enter the private country-flow registry.
"""
from secrets import token_urlsafe

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from ..player_presentation import country_label
from ..domain.ownership import is_registered_player
from . import country
from .common import get_translator

_KEY = "public_country_flows"


async def _stale(query, context):
    translate = get_translator(context, query.from_user.id)
    await query.answer(translate("country_view", "public_stale_flow"), show_alert=True)


def resolve(context, query, db, token):
    flow = context.user_data.get(_KEY, {}).get(token)
    if not flow or flow["database_identity"] != id(db):
        return None
    if (flow["user"] != query.from_user.id
            or flow["message"] != query.message.message_id
            or flow["chat"] != getattr(getattr(query.message, "chat", None), "id", None)):
        return None
    snapshot = db.snapshot()
    if not is_registered_player(snapshot, query.from_user.id):
        return None
    if flow.get("country") is not None and flow["country"] not in snapshot["countries"]:
        return None
    return flow


def _create(context, query, db, **values):
    flows = context.user_data.setdefault(_KEY, {})
    token = token_urlsafe(9)
    flows[token] = dict(user=query.from_user.id, message=query.message.message_id,
                        chat=getattr(getattr(query.message, "chat", None), "id", None),
                        database_identity=id(db), **values)
    while len(flows) > 100:
        flows.pop(next(iter(flows)))
    return token


async def show(query, context, db, *, token=None, page=0):
    if not is_registered_player(db.snapshot(), query.from_user.id):
        await _stale(query, context)
        return
    translate = get_translator(context, query.from_user.id)
    snapshot = db.snapshot()
    if token is None:
        token = _create(context, query, db, countries=tuple(sorted(snapshot["countries"])))
    flow = resolve(context, query, db, token)
    if flow is None:
        await _stale(query, context)
        return
    records = [(i, name) for i, name in enumerate(flow["countries"])
               if name in snapshot["countries"]]
    pages = max(1, (len(records) + 5) // 6)
    page = max(0, min(page, pages - 1))
    rows = [[InlineKeyboardButton(
        country_label(name, snapshot, translate),
        callback_data=f"countries:{token}:choose:{i}:{page}")]
        for i, name in records[page * 6:(page + 1) * 6]]
    nav = []
    for target, label in ((page - 1, translate("admin_list_navigation", "prev")),
                          (page + 1, translate("admin_list_navigation", "next"))):
        if 0 <= target < pages:
            nav.append(InlineKeyboardButton(label,
                       callback_data=f"countries:{token}:page:{target}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(translate("general", "back"), callback_data="menu:main")])
    await query.edit_message_text(translate("menu", "view_countries"),
                                  reply_markup=InlineKeyboardMarkup(rows))


async def handle(query, parts, context, db):
    try:
        token, action, *args = parts
        flow = resolve(context, query, db, token)
        if flow is None:
            raise ValueError
        if action == "page" and len(args) == 1 and "countries" in flow:
            await show(query, context, db, token=token, page=int(args[0]))
            return
        if action == "choose" and len(args) == 2 and "countries" in flow:
            index, page = map(int, args)
            if index < 0:
                raise ValueError
            name = flow["countries"][index]
            if name not in db.snapshot()["countries"]:
                raise ValueError
            child = _create(context, query, db, country=name, parent=token, page=page,
                            spirits=tuple(s["id"] for s in country._country_spirits(db.snapshot(), name)))
            await country._show_spirit_list(query, context, db, name, child, public=True)
            return
        name = flow.get("country")
        if name is None:
            raise ValueError
        if action == "spirits_back" and not args:
            await show(query, context, db, token=flow["parent"], page=flow["page"])
            return
        if action == "spirits" and len(args) == 1:
            await country._show_spirit_list(query, context, db, name, token, int(args[0]), public=True)
            return
        if action == "spirit" and len(args) == 2:
            index, page = map(int, args)
            await country._show_spirit_detail(query, context, db, name, token, index, page, public=True)
            return
    except (ValueError, IndexError, KeyError):
        pass
    await _stale(query, context)
