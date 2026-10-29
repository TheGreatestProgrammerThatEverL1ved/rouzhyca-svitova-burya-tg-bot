"""Session-only guided Deal fields; normalization and service save own semantics."""
from copy import deepcopy
from secrets import token_urlsafe

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

from ..application.deals import DealDefinitionService, StaleDeal
from ..domain.deals import normalize_deal
from ..domain.resources import BASE_RESOURCES, MILITARY_RESOURCE_ORDER, is_reserved_pool_name
from ..presentation import paginate_html
from ..utils import format_resource_label
from .admin_common import _admin_state, _clear_awaiting_input, _store_message_context
from .common import _set_awaiting_input, resource_emojis
from .deal_presentation import definition_text
from .ownership_preview import bind_session, session_current

BUNDLES = ("inputs", "outputs", "cap_exempt_outputs")
FIELDS = ("label", *BUNDLES, "max_per_move")


def begin(context, db, actor_id, *, expected=None):
    state = _admin_state(context)
    pending = deepcopy(state["deal_pending"])
    if "resource" in pending:
        pending = normalize_deal(pending)
    state["deal_editor"] = {
        "binding": bind_session(context, db, actor_id), "expected": deepcopy(expected),
        "country": state["country"], "draft": pending, "view": "fields", "page": 0,
    }
    return state["deal_editor"]


def current(context, db, actor_id):
    state = _admin_state(context)
    editor = state.get("deal_editor")
    if not editor or not session_current(editor["binding"], context, db, actor_id):
        return False
    if editor["country"] != state.get("country"):
        return False
    record = db.snapshot().get("countries", {}).get(editor["country"])
    if record is None:
        return False
    entries = [entry for entry in record.get("deals", [])
               if isinstance(entry, dict) and str(entry.get("id", "")).strip() == editor["draft"]["id"]]
    return entries == ([] if editor["expected"] is None else [editor["expected"]])


async def render(context, db, *, query=None, user_message=None):
    state = _admin_state(context)
    editor = state["deal_editor"]
    translate = state["translator"]
    t = lambda key, **kw: translate("deal_editor", key, **kw)
    draft, view = editor["draft"], editor["view"]
    editor["rendered_draft"] = deepcopy(draft)
    editor["token"] = token_urlsafe(8)
    editor["actions"] = {}

    def button(label, action):
        index = str(len(editor["actions"]))
        editor["actions"][index] = action
        return Button(label, callback_data=f"admin:deals:guided:{editor['token']}:{index}")

    text = t("heading") + "\n\n" + definition_text(draft, translate, resource_emojis(context))
    rows = []
    if view == "preview":
        normalized = normalize_deal(draft)
        before = (definition_text(normalize_deal(editor["expected"]), translate, resource_emojis(context))
                  if editor["expected"] is not None else t("new"))
        text = (t("preview") + "\n\n" + t("current") + "\n" + before + "\n\n"
                + t("proposed") + "\n" + definition_text(normalized, translate, resource_emojis(context)))
        rows.append([button(t("save"), ("save",))])
    elif view in BUNDLES:
        record = db.snapshot()["countries"][editor["country"]]
        resources = (list(MILITARY_RESOURCE_ORDER) if view == "cap_exempt_outputs" else
                     sorted(set(BASE_RESOURCES) | set(record.get("resources", {}))
                            | set(record.get("extra_resources", {})) | set(draft.get(view, {}))))
        resources = [name for name in resources if not is_reserved_pool_name(name)]
        page = max(0, min(editor.get("resource_page", 0), max(0, (len(resources) - 1) // 8)))
        for name in resources[page * 8:(page + 1) * 8]:
            label = format_resource_label(name, resource_emojis(context), translator=translate)
            amount = draft.get(view, {}).get(name, 0)
            rows.append([button(f"{label[:60]}: {amount}", ("amount", view, name))])
        rows.append([button("‹", ("resources", view, max(0, page - 1))),
                     button("›", ("resources", view, page + 1))])
        text += "\n\n" + t("amount_help")
    elif view == "input":
        text += "\n\n" + t(editor["input"] if editor["input"] in {"label", "max_per_move", "advanced"} else "amount_help")
    elif view == "help":
        text += "\n\n" + t("help")
    else:
        rows += [[button(t(field), ("field", field))] for field in FIELDS]
        rows += [[button(t("advanced"), ("field", "advanced"))],
                 [button(t("preview"), ("preview",))]]
    pages = paginate_html(text, limit=1400)
    page = max(0, min(editor.get("page", 0), len(pages) - 1))
    if len(pages) > 1:
        rows.append([button(str(p + 1), ("page", p))
                     for p in range(max(0, page - 1), min(len(pages), page + 2))])
    navigation = [button(translate("general", "cancel"), ("cancel",))]
    if view != "fields":
        navigation.insert(0, button(translate("general", "back"), ("back",)))
    rows.append(navigation)
    rows.append([button(t("help_button"), ("help",))])
    kwargs = dict(text=pages[page], parse_mode="HTML", reply_markup=Markup(rows))
    if query:
        _store_message_context(state, query)
        await query.edit_message_text(**kwargs)
    elif state.get("message_context"):
        await context.bot.edit_message_text(**state["message_context"], **kwargs)
    elif user_message:
        await user_message.reply_text(**kwargs)


async def _answer(query, text, *, show_alert=False):
    bounded = text.encode("utf-16-le")[:400].decode("utf-16-le", errors="ignore")
    await query.answer(bounded, show_alert=show_alert)


async def handle(query, parts, context, config, db):
    state = _admin_state(context)
    translate = state["translator"]
    editor = state.get("deal_editor", {})
    if (len(parts) != 2 or not current(context, db, query.from_user.id)
            or editor.get("rendered_draft") != editor.get("draft")
            or parts[0] != editor.get("token") or parts[1] not in editor.get("actions", {})
            or state.get("message_context") != {"chat_id": query.message.chat_id,
                                                "message_id": query.message.message_id}):
        await _answer(query, translate("admin_deals", "edit_stale"), show_alert=True)
        return
    action, *args = editor["actions"][parts[1]]
    _clear_awaiting_input(context)
    editor["page"] = 0
    if action == "cancel":
        from .admin_deals import _render_deals_menu
        state.pop("deal_editor", None)
        state["deal_pending"] = {}
        await _answer(query, translate("deal_editor", "cancelled"))
        await _render_deals_menu(query, context, db, country=state["country"], translate=translate)
        return
    if action == "save":
        if editor["view"] != "preview":
            return
        try:
            DealDefinitionService(db, config).save(
                actor_id=query.from_user.id, country=editor["country"], proposed=editor["draft"],
                expected=editor["expected"],
                session_current=lambda: current(context, db, query.from_user.id))
        except (StaleDeal, ValueError):
            await _answer(query, translate("admin_deals", "edit_stale"), show_alert=True)
            return
        except OSError:
            await _answer(query, translate("deal_editor", "save_failed"), show_alert=True)
            return
        # Consume before any transport await; the same confirmation cannot save twice.
        state.pop("deal_editor", None)
        state["deal_pending"] = {}
        from .admin_deals import _render_deals_menu
        await _answer(query, translate("deal_editor", "saved"))
        await _render_deals_menu(query, context, db, country=state["country"], translate=translate)
        return
    if action == "preview":
        try:
            normalize_deal(editor["draft"])
        except ValueError:
            await _answer(query, translate("admin_deals", "bundle_invalid"), show_alert=True)
            return
        editor["view"] = "preview"
    elif action == "field":
        field = args[0]
        if field in BUNDLES:
            editor.update(view=field, resource_page=0)
        else:
            editor.update(view="input", input=field)
    elif action == "amount":
        editor.update(view="input", input="amount", bundle=args[0], resource=args[1])
    elif action == "resources":
        editor.update(view=args[0], resource_page=args[1])
    elif action == "page":
        editor["page"] = args[0]
    elif action == "help":
        if editor["view"] != "help":
            editor["return_view"] = editor["view"]
        editor["view"] = "help"
    elif action == "back":
        if editor["view"] == "help":
            editor["view"] = editor.pop("return_view", "fields")
        elif editor["view"] == "input" and editor["input"] == "amount":
            editor["view"] = editor["bundle"]
        else:
            editor["view"] = "fields"
    if editor["view"] == "input":
        _set_awaiting_input(context, {"flow": "admin", "handler": "deal_guided", "input_type": "string"})
    await render(context, db, query=query)


async def apply_input(context, db, text, message):
    state = _admin_state(context)
    translate = state["translator"]
    editor = state.get("deal_editor", {})
    if not current(context, db, message.from_user.id) or editor.get("view") != "input":
        _clear_awaiting_input(context)
        await message.reply_text(translate("admin_deals", "edit_stale"))
        return
    draft = deepcopy(editor["draft"])
    field = editor["input"]
    try:
        if field == "label":
            if not text.strip():
                raise ValueError()
            draft["label"] = text.strip()
        elif field == "advanced":
            from .admin_deals import _parse_bundle_text
            inputs, outputs, exempt = _parse_bundle_text(text)
            draft.update(inputs=inputs, outputs=outputs, cap_exempt_outputs=exempt)
        else:
            if not text.isascii() or not text.isdecimal():
                raise ValueError()
            amount = int(text)
            if field == "max_per_move":
                draft[field] = amount
            else:
                bundle = draft.setdefault(editor["bundle"], {})
                if amount:
                    bundle[editor["resource"]] = amount
                else:
                    bundle.pop(editor["resource"], None)
    except ValueError:
        await message.reply_text(translate("deal_editor", "invalid"))
        return
    editor["draft"] = draft
    editor["view"] = editor["bundle"] if field == "amount" else "fields"
    _clear_awaiting_input(context)
    await render(context, db, user_message=message)
