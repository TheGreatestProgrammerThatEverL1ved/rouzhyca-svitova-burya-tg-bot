"""Session-bound ownership previews; the ownership service owns the commit."""
from html import escape

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

from ..application.ownership import assignment_state
from ..campaign_localization import campaign_text
from ..presentation import paginate_html
from ..runtime_database import database_manager
from .admin_common import _admin_state, _clear_awaiting_input


def bind_session(context, db, actor_id):
    manager = database_manager(context)
    return {"db": db, "actor": actor_id, "mode": getattr(db, "database_mode", "normal"),
            "generation": manager.generation if manager else None}


def session_current(binding, context, db, actor_id):
    manager = database_manager(context)
    return bool(binding and binding["db"] is db and binding["actor"] == actor_id
                and binding["mode"] == getattr(db, "database_mode", "normal")
                and binding["generation"] == (manager.generation if manager else None)
                and context.application.bot_data.get("db") is db)


def select_player(state, db, user_id, *, manual):
    import secrets
    state.update(stage="action", selected_player=user_id, manual_entry=manual,
                 assignment_token=secrets.token_urlsafe(6),
                 assignment_expected=assignment_state(db.snapshot(), user_id, state["country"]))


def selection_current(state, db):
    return (state.get("assignment_expected") is not None
            and assignment_state(db.snapshot(), state["selected_player"], state["country"])
            == state["assignment_expected"])


async def render(context, db, *, query=None, user_message=None, page=0):
    state = _admin_state(context)
    translate = state["translator"]
    t = lambda key, **kw: translate("admin_assign_player", key, **kw)
    expected = state["assignment_expected"]
    before = list((expected["player"] or {}).get("countries", []))
    country = state["country"]
    player = (expected["player"] or {}).get("name") or str(state["selected_player"])
    def names(values):
        return escape(", ".join(campaign_text(c, translate) for c in values)) or translate("general", "none")
    lines = [t("action_prompt", player=escape(player), country=escape(campaign_text(country, translate))),
             t("preview_before", countries=names(before))]
    confirming = state["stage"] == "confirm"
    if confirming:
        after = sorted(set(before) | {country}) if state["assignment_mode"] == "add" else [country]
        lines += [t("add_button" if state["assignment_mode"] == "add" else "replace_button"),
                  t("preview_after", countries=names(after)),
                  t("preview_gained", countries=names([c for c in after if c not in before])),
                  t("preview_retained", countries=names([c for c in after if c in before])),
                  t("preview_removed", countries=names([c for c in before if c not in after]))]
    if state.get("assignment_help"):
        lines.append(t("preview_help"))
    pages = paginate_html("\n\n".join(lines), limit=1400)
    page = max(0, min(page, len(pages) - 1))
    token = state["assignment_token"]
    def button(label, action):
        return Button(label, callback_data=f"admin:add_player:action:{action}:{token}")
    rows = []
    if len(pages) > 1:
        rows.append([button(str(p + 1), f"page_{p}")
                     for p in range(max(0, page - 1), min(len(pages), page + 2))])
    if confirming:
        rows.append([button(t("confirm_button"), "confirm")])
    else:
        rows += [[button(t("add_button"), "add")], [button(t("replace_button"), "replace")]]
    rows += [[button(translate("general", "back"), "back"), button(t("cancel_button"), "cancel")],
             [button(t("help_button"), "help")]]
    _clear_awaiting_input(context)
    kwargs = dict(parse_mode="HTML", reply_markup=Markup(rows))
    if query:
        await query.edit_message_text(pages[page], **kwargs)
    elif state.get("message_context"):
        await context.bot.edit_message_text(**state["message_context"], text=pages[page], **kwargs)
    elif user_message:
        await user_message.reply_text(pages[page], **kwargs)
