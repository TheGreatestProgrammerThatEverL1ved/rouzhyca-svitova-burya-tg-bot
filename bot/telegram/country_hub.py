"""Selected-country navigation into existing Admin management workflows."""
from html import escape

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

from ..campaign_localization import campaign_text
from ..domain.wt_rules import global_values
from ..presentation import describe_country, paginate_html
from ..utils import build_country
from .admin_common import (_admin_state, _clear_admin_state, _register_keyboard_token,
                           _reset_keyboard_tokens, _resolve_keyboard_token)
from .admin_entities import _resource_emojis
from .ownership_preview import bind_session, session_current

NAMESPACE = "country_hub"
ACTIONS = ("check_country", "add_player", "national_goal", "country_description",
           "modifiers", "resource_caps", "extra_resources", "disabled_resources")
LABELS = {"check_country": "check_country", "add_player": "add_player",
          "national_goal": "national_goal", "country_description": "country_description",
          "modifiers": "country_modifiers", "resource_caps": "resource_caps",
          "extra_resources": "extra_resources", "disabled_resources": "disable_resources"}


def _button(state, label, action):
    token = _register_keyboard_token(state, NAMESPACE, action)
    return Button(label, callback_data=f"admin:country_hub:{token}")


def _roster(snapshot, country):
    return {str(uid): snapshot["players"].get(str(uid))
            for uid in snapshot["countries"][country].get("players", [])}


async def _render(query, context, db, *, page=0, detail_page=0, help_open=False, controllers=False):
    state = _admin_state(context)
    translate = state["translator"]
    session = state[NAMESPACE]
    _reset_keyboard_tokens(state, NAMESPACE)
    country = session.get("country")
    rows = []
    if country is None:
        names = sorted(session["countries"])
        page = max(0, min(page, max(0, (len(names) - 1) // 8)))
        session["page"] = page
        text = translate("country_hub", "select")
        for name in names[page * 8: page * 8 + 8]:
            rows.append([_button(state, campaign_text(name, translate)[:80], ("select", name))])
        if not names:
            text += "\n" + translate("admin_country_list", "empty")
        navigation = [_button(state, str(p + 1), ("list", p))
                      for p in (page - 1, page + 1) if 0 <= p < (len(names) + 7) // 8]
        if navigation:
            rows.append(navigation)
        rows.append([Button(translate("general", "back"), callback_data="admin:panel")])
    else:
        record = session["countries"][country]
        lines = [translate("country_hub", "heading", country=escape(campaign_text(country, translate))),
                 translate("country_hub", "controllers")]
        roster = session["roster"]
        lines.extend(escape((player or {}).get("name") or uid) + f" · <code>{uid}</code>"
                     for uid, player in roster.items())
        if not roster:
            lines.append(translate("country_hub", "no_controllers"))
        lines.append(describe_country(build_country(record), global_values(db.snapshot()),
                     resource_emojis=_resource_emojis(context), translator=translate))
        if help_open:
            lines.append(translate("country_hub", "help_text"))
        pages = paginate_html("\n\n".join(lines), limit=1400)
        detail_page = max(0, min(detail_page, len(pages) - 1))
        text = pages[detail_page]
        navigation = [_button(state, str(p + 1), ("detail", p, help_open))
                      for p in (detail_page - 1, detail_page + 1) if 0 <= p < len(pages)]
        if navigation:
            rows.append(navigation)
        if controllers:
            entries = list(roster.items())
            page = max(0, min(page, max(0, (len(entries) - 1) // 8)))
            for uid, player in entries[page * 8:page * 8 + 8]:
                if player and player.get("registered") is True:
                    rows.append([_button(state, ((player or {}).get("name") or uid)[:60], ("remove", int(uid)))])
            navigation = [_button(state, str(p + 1), ("controllers", p))
                          for p in (page - 1, page + 1) if 0 <= p < (len(entries) + 7) // 8]
            if navigation:
                rows.append(navigation)
            rows.append([_button(state, translate("general", "back"), ("detail", 0, False))])
        else:
            rows += [[_button(state, translate("admin_panel", LABELS[action]), ("action", action))]
                     for action in ACTIONS]
            rows.append([_button(state, translate("admin_panel", "remove_player"), ("controllers", 0))])
        rows.append([_button(state, translate("country_hub", "help"), ("detail", 0, not help_open)),
                     _button(state, translate("general", "back"), ("back",))])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=Markup(rows))


async def handle(query, params, context, config, db):
    state = _admin_state(context)
    translate = state["translator"]
    if not params:
        _clear_admin_state(context)
        state = _admin_state(context)
        state.update(flow=NAMESPACE, translator=translate)
        state[NAMESPACE] = {"binding": bind_session(context, db, query.from_user.id),
                            "countries": db.snapshot().get("countries", {})}
        return await _render(query, context, db)
    session = state.get(NAMESPACE)
    action = _resolve_keyboard_token(context, NAMESPACE, params[0]) if len(params) == 1 else None
    snapshot = db.snapshot()
    valid = (session and state.get("flow") == NAMESPACE and action is not None
             and session_current(session["binding"], context, db, query.from_user.id))
    if valid:
        country = session.get("country")
        valid = (snapshot.get("countries", {}) == session["countries"] if country is None else
                 snapshot.get("countries", {}).get(country) == session["countries"][country]
                 and _roster(snapshot, country) == session["roster"])
    if not valid:
        await query.answer(translate("admin_assign_player", "selection_expired"), show_alert=True)
        return
    kind = action[0]
    if kind == "list":
        return await _render(query, context, db, page=action[1])
    if kind == "select":
        session["country"] = action[1]
        session["roster"] = _roster(snapshot, action[1])
        return await _render(query, context, db)
    if kind == "back":
        session.pop("country", None)
        return await _render(query, context, db, page=session.get("page", 0))
    if kind == "detail":
        return await _render(query, context, db, detail_page=action[1], help_open=action[2])
    if kind == "controllers":
        return await _render(query, context, db, controllers=True, page=action[1])
    if kind == "remove":
        from .admin_countries import _show_player_removal
        from ..application.ownership import assignment_state
        user_id = action[1]
        country = session["country"]
        _clear_admin_state(context)
        state = _admin_state(context)
        state.update(flow="remove_player", translator=translate,
                     remove_binding=bind_session(context, db, query.from_user.id),
                     remove_expected=assignment_state(snapshot, user_id, country))
        return await _show_player_removal(context, db, user_id, translate, query=query)
    if kind == "action":
        from . import admin_countries, admin_economy, admin_country_caps
        country = session["country"]
        command = action[1]
        _clear_admin_state(context)
        state = _admin_state(context)
        state.update(flow=command, stage="country", country_page=0, page=0, translator=translate)
        if command == "resource_caps":
            return await admin_country_caps._render(context, db, query=query, country=country)
        if command == "add_player":
            state.update(assignment_binding=bind_session(context, db, query.from_user.id),
                         assignment_countries=snapshot["countries"])
        stage = "list" if command == "check_country" else "country"
        namespace = f"admin:{command}:{stage}"
        token = _register_keyboard_token(state, namespace, country)
        handlers = {"check_country": admin_countries._admin_check_country,
                    "add_player": admin_countries._admin_add_player,
                    "national_goal": admin_countries._admin_national_goal,
                    "country_description": admin_countries._admin_country_description,
                    "extra_resources": admin_countries._admin_extra_resources,
                    "disabled_resources": admin_countries._admin_disabled_resources,
                    "modifiers": admin_economy._admin_modifiers}
        return await handlers[command](query, [stage, "select", token], context, config, db)
