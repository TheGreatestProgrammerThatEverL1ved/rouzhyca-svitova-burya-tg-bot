"""Admin country-deal management workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text


from html import escape
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..domain.deals import normalize_deal
from ..domain.resources import is_reserved_pool_name
from ..i18n import Translator
from .admin_common import (
    _admin_state,
    _admin_translator,
    _build_list_keyboard,
    _clear_admin_state,
    _clear_awaiting_input,
    _display_input_prompt,
    _resolve_keyboard_token,
    _store_message_context,
)
from .admin_entities import _resource_emojis, _show_country_list
from .common import (_normalise_condition_key, _normalise_deal_entry,
                     _set_awaiting_input, format_deal_bundle)
from .admin_help import render_admin_help


def _deal_menu_text(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> Tuple[str, bool]:
    info = snapshot.get("countries", {}).get(country, {})
    raw_deals = info.get("deals", []) if isinstance(info, dict) else []
    deals = [
        entry for entry in (_normalise_deal_entry(item) for item in raw_deals) if entry
    ]
    header = (
        "<b>{country}</b> – deals."
        if translate is None
        else translate(
            "admin_deals",
            "menu_header",
            default="<b>{country}</b> – deals.",
            country=escape(campaign_text(country, translate)),
        )
    )
    if translate is None:
        header = header.format(country=escape(campaign_text(country, translate)))
    if not deals:
        empty_text = (
            translate(
                "admin_deals",
                "empty_state",
                default="No deals configured.",
            )
            if translate
            else "No deals configured."
        )
        return f"{header}\n\n{empty_text}", False

    lines = [header, ""]
    for entry in deals:
        inputs = format_deal_bundle(entry["inputs"], emoji_map, translator=translate)
        outputs = format_deal_bundle(
            entry["outputs"], emoji_map, translator=translate,
            cap_exempt=entry.get("cap_exempt_outputs"),
        )
        exchange = f"{inputs} → {outputs}"
        lines.append(
            translate(
                "admin_deals",
                "bundle_line",
                default="• {label}: {exchange} (max {max_per_move}/move)",
                label=escape(campaign_text(entry["label"], translate)),
                exchange=escape(exchange),
                max_per_move=entry["max_per_move"],
            )
            if translate
            else f"• {escape(entry['label'])}: {escape(exchange)} (max {entry['max_per_move']}/move)"
        )
    return "\n".join(lines), True


def _deals_menu_keyboard(
    translate: Optional[Translator] = None,
    *,
    has_deals: bool = False,
) -> InlineKeyboardMarkup:
    add_label = (
        translate("admin_deals", "add_button", default="➕ Add deal")
        if translate
        else "➕ Add deal"
    )
    edit_label = (
        translate("admin_deals", "edit_button", default="✏️ Edit deal")
        if translate
        else "✏️ Edit deal"
    )
    delete_label = (
        translate("admin_deals", "delete_button", default="🗑️ Remove deal")
        if translate
        else "🗑️ Remove deal"
    )
    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text=add_label, callback_data="admin:deals:add")],
            [InlineKeyboardButton(
                text=(translate("admin_deals", "add_bundle_button", default="➕ Add exchange")
                      if translate else "➕ Add exchange"),
                callback_data="admin:deals:add_bundle",
            )],
            [
                InlineKeyboardButton(
                    text=edit_label,
                    callback_data="admin:deals:edit" if has_deals else "admin:noop",
                ),
                InlineKeyboardButton(
                    text=delete_label,
                    callback_data="admin:deals:delete" if has_deals else "admin:noop",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=(translate("admin_help", "button", default="❓ Help")
                          if translate else "❓ Help"),
                    callback_data="admin:deals:help",
                ),
                InlineKeyboardButton(
                    text=back_label, callback_data="admin:deals:country:back"
                )
            ],
        ]
    )


async def _render_deals_menu(
    query,
    context,
    db: Database,
    *,
    country: str,
    translate: Translator,
) -> None:
    emoji_map = _resource_emojis(context)
    snapshot = db.snapshot()
    header, has_deals = _deal_menu_text(country, snapshot, emoji_map, translate)
    keyboard = _deals_menu_keyboard(translate, has_deals=has_deals)
    if query is not None:
        _store_message_context(_admin_state(context), query)
        await query.edit_message_text(
            header, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return
    message_context = _admin_state(context).get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=header,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _show_deal_list(
    query,
    context,
    db: Database,
    *,
    country: str,
    page: int,
    back_callback: str,
    translate: Translator,
    prompt_key: str,
) -> None:
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country, {})
    raw_deals = info.get("deals", []) if isinstance(info, dict) else []
    deals = [
        entry for entry in (_normalise_deal_entry(item) for item in raw_deals) if entry
    ]
    emoji_map = _resource_emojis(context)

    def _label_builder(entry: Dict[str, Any]) -> Tuple[str, str]:
        resource_label = format_deal_bundle(entry["outputs"], emoji_map, translator=translate)
        label = translate(
            "admin_deals",
            "deal_button",
            default="{label} ({resource})",
            label=campaign_text(entry["label"], translate),
            resource=resource_label,
        )
        return label, entry["id"]

    prompt = translate(
        "admin_deals",
        prompt_key,
        default="Select a deal:",
    )
    keyboard = _build_list_keyboard(
        context,
        deals,
        page,
        prefix="admin:deals:deal",
        back_callback=back_callback,
        label_builder=_label_builder,
        empty_label=translate(
            "admin_deals",
            "empty_state",
            default="No deals configured.",
        ),
        token_prefix="d",
        translate=translate,
    )
    await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def _admin_deals(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate

    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        state.update({"flow": "deals", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:deals:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_deals",
                "prompt_country",
                default="Select a country to manage deals:",
            ),
        )
        return

    stage = params[0]
    if stage == "help":
        await render_admin_help(query, translate, "deals", back_callback="admin:deals:menu", context=context)
        return
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:deals:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_deals",
                    "prompt_country",
                    default="Select a country to manage deals:",
                ),
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(context, "admin:deals:country", token)
            if not country:
                await query.answer(
                    translate(
                        "admin_deals",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            if country not in snapshot.get("countries", {}):
                await query.answer(
                    translate(
                        "admin_deals",
                        "country_missing",
                        default="Country not found.",
                    ),
                    show_alert=True,
                )
                return
            state.update(
                {
                    "country": country,
                    "stage": "menu",
                    "deal_action": None,
                    "deal_id": None,
                    "deal_pending": {},
                }
            )
            await _render_deals_menu(
                query, context, db, country=country, translate=translate
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:deals:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_deals",
                    "prompt_country",
                    default="Select a country to manage deals:",
                ),
            )
            return
        return

    if stage == "menu":
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        await _render_deals_menu(
            query, context, db, country=country, translate=translate
        )
        return

    if stage in {"add", "add_bundle", "edit", "delete"}:
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        if stage in {"add", "add_bundle"}:
            deal_id = uuid4().hex
            state.update(
                {
                    "deal_action": stage,
                    "deal_id": deal_id,
                    "deal_pending": {"id": deal_id},
                }
            )
            header = translate(
                "admin_deals",
                "label_prompt",
                default="Enter a label for the new deal.",
            )
            state.update(
                {
                    "stage": "input",
                    "input_header": header,
                    "input_back_callback": "admin:deals:menu",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "deal_label",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        action = "edit" if stage == "edit" else "delete"
        state.update({"deal_action": action, "stage": "deal", "deal_page": 0})
        await _show_deal_list(
            query,
            context,
            db,
            country=country,
            page=0,
            back_callback="admin:deals:menu",
            translate=translate,
            prompt_key="select_prompt_delete" if action == "delete" else "select_prompt_edit",
        )
        return

    if stage == "deal":
        country = state.get("country")
        action = state.get("deal_action")
        if not country or action not in {"edit", "delete"}:
            await query.answer(
                translate(
                    "admin_deals",
                    "selection_expired",
                    default="Deal selection expired.",
                ),
                show_alert=True,
            )
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["deal_page"] = page
            await _show_deal_list(
                query,
                context,
                db,
                country=country,
                page=page,
                back_callback="admin:deals:menu",
                translate=translate,
                prompt_key="select_prompt_delete" if action == "delete" else "select_prompt_edit",
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            deal_id = _resolve_keyboard_token(context, "admin:deals:deal", token)
            if not deal_id:
                await query.answer(
                    translate(
                        "admin_deals",
                        "selection_expired",
                        default="Deal selection expired.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            info = snapshot.get("countries", {}).get(country, {})
            raw_deals = info.get("deals", []) if isinstance(info, dict) else []
            deals = [
                entry
                for entry in (_normalise_deal_entry(item) for item in raw_deals)
                if entry
            ]
            selected = next((entry for entry in deals if entry["id"] == deal_id), None)
            if not selected:
                await query.answer(
                    translate(
                        "admin_deals",
                        "selection_missing",
                        default="Deal not found.",
                    ),
                    show_alert=True,
                )
                return
            if action == "delete":
                def mutator(data: Dict[str, Dict]) -> None:
                    country_data = data.get("countries", {}).get(country)
                    if not country_data:
                        return
                    deals_list = country_data.get("deals", [])
                    if not isinstance(deals_list, list):
                        deals_list = []
                    country_data["deals"] = [
                        entry
                        for entry in deals_list
                        if not isinstance(entry, dict)
                        or str(entry.get("id", "")).strip() != deal_id
                    ]

                db.update(mutator)
                await query.answer(
                    translate(
                        "admin_deals",
                        "deleted",
                        default="Deal removed.",
                    )
                )
                await _render_deals_menu(
                    query, context, db, country=country, translate=translate
                )
                return
            state.update(
                {
                    "deal_action": "edit",
                    "deal_id": deal_id,
                    "deal_pending": dict(selected),
                    "deal_expected_revision": selected["revision"],
                }
            )
            header = translate(
                "admin_deals",
                "label_prompt_edit",
                default="Update the label (current: {current}).",
                current=escape(campaign_text(selected["label"], translate)),
            )
            state.update(
                {
                    "stage": "input",
                    "input_header": header,
                    "input_back_callback": "admin:deals:menu",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "deal_label",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        return

    await query.answer()


async def _apply_deal_label(context, db: Database, text_value: str, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return
    label = text_value.strip()
    if not label:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "label_required",
                    default="Please provide a label for the deal.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "label_prompt", default="Enter a label."),
        )
        return
    pending = state.setdefault("deal_pending", {})
    pending["label"] = label
    bundle = state.get("deal_action") == "add_bundle" or "inputs" in pending
    header = (translate("admin_deals", "bundle_prompt",
                        default="Enter a fixed exchange: money:75, steel:2 -> influence:1. "
                                "For cap-exempt units: money:100, happiness:20 -> cap-exempt: divisions:20. "
                                "Combine outputs: oil:1 ; cap-exempt: ships:5. Each amount must be positive.")
              if bundle else translate("admin_deals", "resource_prompt",
                                       default="Enter the resource name for this deal."))
    state.update(
        {
            "stage": "input",
            "input_header": header,
            "input_back_callback": "admin:deals:menu",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "deal_bundle" if bundle else "deal_resource",
            "input_type": "string",
        },
    )
    await _display_input_prompt(context, state, header)


def _parse_bundle_text(text: str) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    sides = text.split("->")
    if len(sides) != 2:
        raise ValueError("expected one -> separator")

    def parse_side(side: str) -> dict[str, int]:
        entries = {}
        for item in side.split(","):
            parts = item.strip().split(":")
            if len(parts) != 2:
                raise ValueError("expected resource:amount")
            raw_name = parts[0].strip().lower()
            if is_reserved_pool_name(raw_name):
                raise ValueError("reserved resource")
            name = _normalise_condition_key(raw_name)
            number = parts[1].strip()
            if not name or name in entries or not number.isascii() or not number.isdecimal():
                raise ValueError("invalid bundle entry")
            amount = int(number)
            if amount <= 0:
                raise ValueError("bundle amounts must be positive")
            entries[name] = amount
        if not entries:
            raise ValueError("empty bundle")
        return entries

    output_parts = sides[1].split("cap-exempt:")
    if len(output_parts) > 2:
        raise ValueError("expected at most one cap-exempt output bundle")
    regular_text = output_parts[0].strip()
    if len(output_parts) == 2 and regular_text:
        if not regular_text.endswith(";"):
            raise ValueError("separate regular and cap-exempt outputs with ;")
        regular_text = regular_text[:-1].strip()
    inputs = parse_side(sides[0])
    outputs = parse_side(regular_text) if regular_text else {}
    exempt = parse_side(output_parts[1]) if len(output_parts) == 2 else {}
    normalize_deal({"id": "draft", "inputs": inputs, "outputs": outputs,
                    "cap_exempt_outputs": exempt})
    return inputs, outputs, exempt


async def _apply_deal_bundle(context, db: Database, text_value: str, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(
        context, user_message.from_user.id if user_message is not None else None
    )
    try:
        inputs, outputs, exempt = _parse_bundle_text(text_value)
    except ValueError:
        if user_message is not None:
            await user_message.reply_text(translate(
                "admin_deals", "bundle_invalid",
                default="Use positive fixed amounts. For exempt outputs: money:100 -> cap-exempt: divisions:20."
            ))
        return
    pending = state.setdefault("deal_pending", {})
    pending.pop("resource", None)
    pending.pop("price_per_unit", None)
    pending.pop("cap_exempt_outputs", None)
    pending.update(inputs=inputs, outputs=outputs)
    if exempt:
        pending["cap_exempt_outputs"] = exempt
    header = translate("admin_deals", "max_prompt", default="Enter the max per move (0 = unlimited).")
    state.update({"stage": "input", "input_header": header})
    _set_awaiting_input(context, {"flow": "admin", "handler": "deal_max", "input_type": "int"})
    await _display_input_prompt(context, state, header)


async def _apply_deal_resource(context, db: Database, text_value: str, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    resource_name = _normalise_condition_key(text_value)
    if not resource_name:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "resource_required",
                    default="Please provide a resource name.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "resource_prompt", default="Enter a resource name."),
        )
        return
    pending = state.setdefault("deal_pending", {})
    pending["resource"] = resource_name
    header = translate(
        "admin_deals",
        "price_prompt",
        default="Enter the price per unit.",
    )
    state.update(
        {
            "stage": "input",
            "input_header": header,
            "input_back_callback": "admin:deals:menu",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "deal_price",
            "input_type": "int",
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_deal_price(context, db: Database, value: int, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if value <= 0:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "price_invalid",
                    default="Price must be a positive integer.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "price_prompt", default="Enter the price per unit."),
        )
        return
    pending = state.setdefault("deal_pending", {})
    pending["price_per_unit"] = int(value)
    header = translate(
        "admin_deals",
        "max_prompt",
        default="Enter the max per move.",
    )
    state.update(
        {
            "stage": "input",
            "input_header": header,
            "input_back_callback": "admin:deals:menu",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "deal_max",
            "input_type": "int",
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_deal_max(context, db: Database, value: int, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return
    if value < 0:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "max_invalid",
                    default="Max per move must be zero or a positive integer.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "max_prompt", default="Enter the max per move."),
        )
        return

    pending = state.setdefault("deal_pending", {})
    deal_id = pending.get("id") or state.get("deal_id") or uuid4().hex
    pending.update({"id": deal_id, "max_per_move": int(value)})
    try:
        deal_data = normalize_deal(dict(pending))
    except ValueError:
        if user_message is not None:
            await user_message.reply_text(translate("admin_deals", "bundle_invalid",
                                                    default="Invalid Deal definition. Reopen the editor."))
        return
    action = state.get("deal_action", "add")
    outcome = "saved"

    def mutator(data: Dict[str, Dict]) -> None:
        nonlocal outcome
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            outcome = "missing"
            return
        deals_list = country_data.get("deals", [])
        if not isinstance(deals_list, list):
            deals_list = []
        updated = False
        if action == "edit":
            for index, entry in enumerate(deals_list):
                if isinstance(entry, dict) and str(entry.get("id", "")).strip() == deal_id:
                    try:
                        live = normalize_deal(entry)
                    except ValueError:
                        outcome = "stale"
                        return
                    if live["revision"] != state.get("deal_expected_revision"):
                        outcome = "stale"
                        return
                    deal_data["revision"] = live["revision"] + 1
                    deals_list[index] = dict(deal_data)
                    updated = True
                    break
            if not updated:
                outcome = "stale"
                return
        if not updated:
            deals_list.append(dict(deal_data))
        country_data["deals"] = deals_list

    db.update(mutator)
    if outcome != "saved":
        if user_message is not None:
            await user_message.reply_text(translate("admin_deals", "edit_stale",
                                                    default="Deal changed or disappeared. Reopen the editor."))
        return
    state.update({"deal_pending": {}, "deal_id": None})
    if user_message is not None:
        await user_message.reply_text(
            translate(
                "admin_deals",
                "saved",
                default="Deal saved for <b>{country}</b>.",
                country=escape(campaign_text(country, translate)),
            ),
            parse_mode=ParseMode.HTML,
        )
    await _render_deals_menu(
        None, context, db, country=country, translate=translate
    )
