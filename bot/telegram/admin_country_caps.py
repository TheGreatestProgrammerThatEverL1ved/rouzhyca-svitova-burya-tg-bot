"""Country fixed bounds within the existing Admin resource-cap menu."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from copy import deepcopy
from html import escape
import re
from uuid import uuid4

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..application.resource_caps import CountryResourceCapService
from ..domain.economy import effective_resource_caps
from ..utils import format_resource_label
from .admin_common import (_admin_state, _admin_translator, _clear_awaiting_input,
                           _display_input_prompt, _store_message_context)
from .admin_entities import _resource_emojis
from .admin_help import render_admin_help
from .common import _paginate, _set_awaiting_input


PREFIX = "admin:resource_caps:country"


def _tr(state, key, default, **values):
    return state["translator"]("admin_resource_caps", key, default=default, **values)


def _button(state, label, action):
    token = uuid4().hex[:12]
    state.setdefault("country_cap_tokens", {})[token] = deepcopy(action)
    return InlineKeyboardButton(label, callback_data=f"{PREFIX}:{token}")


async def _render(context, db, *, query=None, country=None, resource=None, page=0,
                  highlight=None):
    from .admin_economy import _resource_cap_summary_line
    state = _admin_state(context)
    state.update(flow="country_resource_caps", country_cap_tokens={})
    _clear_awaiting_input(context)
    snapshot = db.snapshot()
    countries = snapshot.get("countries", {})
    defaults = snapshot.get("resource_caps", {})
    translate = state["translator"]
    rows = []
    if country is None:
        text = _tr(state, "country_prompt", "Select a country for its resource limits:")
        visible, total, current = _paginate(sorted(countries), page)
        for name in visible:
            rows.append([_button(state, campaign_text(name, translate), {"country": name})])
        navigation = []
        for next_page in (current - 1, current + 1):
            if 0 <= next_page < total:
                navigation.append(_button(state, "⬅️" if next_page < current else "➡️",
                                          {"page": next_page}))
        if navigation:
            rows.append(navigation)
    elif country not in countries:
        return await _render(context, db, query=query,
                             highlight=_tr(state, "alerts.selection_expired", "Resource selection expired"))
    else:
        record = countries[country]
        overrides = record.get("resource_caps", {})
        base_action = {"country": country, "resource": resource,
                       "expected_overrides": overrides, "expected_defaults": defaults}
        text = _tr(state, "country_heading", "<b>Resource limits: {country}</b>",
                   country=escape(campaign_text(country, state["translator"])))
        text += "\n" + _tr(state, "country_defaults", "Global limits are defaults. Clearing a country bound restores that default.")
        if resource is None:
            text += "\n\n" + _tr(state, "country_overrides", "Country limits")
            for name, bounds in sorted(overrides.items()):
                text += "\n" + _resource_cap_summary_line(name, bounds, _resource_emojis(context), translate)
            if not overrides:
                text += "\n" + _tr(state, "list_empty", "No resource caps")
            for name in sorted(overrides):
                label = format_resource_label(name, _resource_emojis(context), translator=translate)
                rows.append([_button(state, label, {"country": country, "resource": name})])
            rows.append([_button(state, _tr(state, "list_add_button", "➕ Add cap"),
                                 {**base_action, "op": "add"})])
        else:
            effective = effective_resource_caps(record, defaults)
            for key, title, bounds in (
                ("country_global", "Global defaults", defaults.get(resource, {})),
                ("country_overrides", "Country limits", overrides.get(resource, {})),
                ("country_effective", "Effective limits (ratios and modifiers still apply)", effective.get(resource, {})),
            ):
                text += "\n\n<b>" + _tr(state, key, title) + "</b>\n"
                text += _resource_cap_summary_line(resource, bounds, _resource_emojis(context), translate)
            for field in ("min", "max"):
                rows.append([_button(state, _tr(state, f"button_set_{field}",
                                               "Set minimum" if field == "min" else "Set maximum"),
                                     {**base_action, "op": f"set_{field}"})])
                if field in overrides.get(resource, {}):
                    rows.append([_button(state, _tr(state, f"button_clear_{field}",
                                                   "Clear minimum" if field == "min" else "Clear maximum"),
                                         {**base_action, "op": f"clear_{field}"})])
            if resource in overrides:
                rows.append([_button(state, _tr(state, "detail_remove_button", "Remove cap"),
                                     {**base_action, "op": "delete"})])
        rows.append([_button(state, translate("admin_help", "button", default="❓ Help"),
                             {"country": country, "resource": resource, "op": "help"})])
        rows.append([_button(state, translate("general", "back", default="⬅️ Back"),
                             {"country": country} if resource else {})])
    if country is None:
        rows.append([InlineKeyboardButton(translate("general", "back", default="⬅️ Back"),
                                         callback_data="admin:resource_caps")])
    if highlight:
        text = f"{escape(highlight)}\n\n{text}"
    keyboard = InlineKeyboardMarkup(rows)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    elif state.get("message_context"):
        await context.bot.edit_message_text(**state["message_context"], text=text,
                                            parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def handle_country_caps(query, params, context, config, db):
    state = _admin_state(context)
    state["translator"] = _admin_translator(context, query.from_user.id)
    if not params:
        return await _render(context, db, query=query)
    action = state.get("country_cap_tokens", {}).get(params[0])
    if state.get("flow") != "country_resource_caps" or action is None:
        await query.answer(_tr(state, "alerts.selection_expired", "Resource selection expired"), show_alert=True)
        return
    op = action.get("op")
    country, resource = action.get("country"), action.get("resource")
    if op == "help":
        _clear_awaiting_input(context)
        back = _button(state, "", {"country": country, "resource": resource}).callback_data
        await render_admin_help(query, state["translator"], "resource_caps", back_callback=back, context=context)
    elif op == "add" or op in {"set_min", "set_max"}:
        _clear_awaiting_input(context)
        state["country_cap_input"] = deepcopy(action)
        state["country_cap_actor"] = query.from_user.id
        back = _button(state, "", {"country": country, "resource": resource}).callback_data
        state.update(input_back_callback=back, input_cancel_callback="admin:resource_caps")
        header = (_tr(state, "inputs.add_header", "Enter the resource name to configure caps for:")
                  if op == "add" else _tr(state, f"inputs.{op}_header",
                  "Enter a minimum value for <b>{label}</b>:" if op == "set_min"
                  else "Enter a maximum value for <b>{label}</b>:",
                  label=escape(format_resource_label(resource, _resource_emojis(context), translator=state["translator"]))))
        state["input_header"] = header
        _set_awaiting_input(context, {"flow": "admin", "handler": "country_resource_cap_input",
                                      "input_type": "string" if op == "add" else "int"})
        await _display_input_prompt(context, state, header, query=query)
    elif op in {"delete", "clear_min", "clear_max"}:
        bounds = deepcopy(action["expected_overrides"].get(resource, {}))
        if op == "delete":
            bounds = None
        else:
            bounds.pop(op.removeprefix("clear_"), None)
        await _edit(context, config, db, action, bounds, query.from_user.id, query=query)
    else:
        await _render(context, db, query=query, country=country, resource=resource,
                      page=action.get("page", 0))


async def _edit(context, config, db, action, bounds, actor_id, *, query=None, message=None):
    state = _admin_state(context)
    try:
        status = CountryResourceCapService(db, config).edit(
            country=action["country"], resource=action["resource"], bounds=bounds,
            actor_user_id=actor_id, expected_overrides=action["expected_overrides"],
            expected_defaults=action["expected_defaults"])
        highlight = (_tr(state, "country_updated", "Country limits updated.") if status == "updated"
                     else _tr(state, "alerts.selection_expired", "Resource selection expired"))
    except ValueError:
        error = _tr(state, "country_invalid_bounds", "Invalid limits: minimum must not exceed maximum, including global defaults.")
        if query:
            await query.answer(error, show_alert=True)
        elif message:
            await message.reply_text(error)
        return
    except OSError:
        error = _tr(state, "country_save_failed", "Could not save limits. No changes were applied.")
        if query:
            await query.answer(error, show_alert=True)
        elif message:
            await message.reply_text(error)
        return
    await _render(context, db, query=query, country=action["country"],
                  resource=None if bounds is None else action["resource"], highlight=highlight)


async def apply_country_cap_input(context, config, db, value, actor_id, message):
    state = _admin_state(context)
    action = state.get("country_cap_input")
    if (state.get("flow") != "country_resource_caps" or not action
            or state.get("country_cap_actor") != actor_id):
        _clear_awaiting_input(context)
        await message.reply_text(_tr(state, "alerts.selection_expired", "Resource selection expired"))
        return
    action = deepcopy(action)
    if action["op"] == "add":
        name = re.sub(r"[\s-]+", "_", value.strip().lower())
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            await message.reply_text(_tr(state, "inputs.invalid_resource_name", "Please provide a resource name using letters, numbers, or underscores."))
            return
        action["resource"] = name
        bounds = action["expected_overrides"].get(name, {})
    else:
        bounds = deepcopy(action["expected_overrides"].get(action["resource"], {}))
        bounds[action["op"].removeprefix("set_")] = int(value)
    await _edit(context, config, db, action, bounds, actor_id, message=message)
