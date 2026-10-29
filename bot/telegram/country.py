"""Country views, purchases, and player control-decision Telegram workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text

import time
from dataclasses import asdict
from secrets import token_urlsafe
from html import escape
from typing import Any, Dict, List, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.constants import ParseMode
from telegram.error import BadRequest

from ..application import CountryService
from ..config import BotConfig
from ..database import Database
from ..domain.wt_rules import global_values
from ..domain.campaign_modifiers import resolve_effective_modifiers
from ..domain.spirits import SpiritError, spirit_from_state
from ..domain.building_purchase import BuildingPurchaseAssessment, assess_building_purchase
from ..domain.economy import purchase_cost
from ..i18n import Translator
from ..keyboards import main_menu
from ..logging_utils import actor_from_user, get_game_logger, log_game_event
from ..models import Country
from ..modifier_presentation import describe_modifier_breakdown
from ..domain.campaign_modifiers import resolve_effective_modifiers
from ..player_presentation import manual_action_html, manual_marker, spirit_status_label
from ..presentation import (describe_building_purchases, describe_country, modifier_label,
                            paginate_html, paginate_markdown_html)
from ..utils import build_country, format_resource_label
from ..domain.ownership import is_registered_player, player_countries
from .auth import is_admin, is_sysadmin
from . import decisions as decision_workflow
from . import resolutions as resolution_workflow
from . import player_country_context as country_context
from .common import (
    PURCHASABLE_BUILDINGS,
    _building_label_parts,
    _deal_purchase_count,
    _normalise_deal_entry,
    format_deal_bundle,
    _resource_emoji,
    _set_awaiting_input,
    format_war_lines as _format_war_lines,
    get_translator as _get_translator,
    message_text_with_entities,
    resource_emojis as _resource_emojis,
)


game_logger = get_game_logger()


def _country_spirits(snapshot, country_name):
    records = snapshot.get("spirits", {})
    if not isinstance(records, dict):
        return []
    spirits = []
    for spirit_id in records:
        if not isinstance(spirit_id, str):
            continue
        try:
            spirit = spirit_from_state(snapshot, spirit_id)
        except SpiritError:
            continue
        if spirit["country"] == country_name:
            spirits.append(spirit)
    return sorted(spirits, key=lambda item: (item["name"].casefold(), item["id"]))


def _active_spirits(snapshot, country_name):
    """Keep active-only consumers separate from player discovery."""
    return [spirit for spirit in _country_spirits(snapshot, country_name) if spirit["active"]]


async def _show_spirit_list(query, context, db, country_name, token, page=0, *, public=False):
    translate = _get_translator(context, query.from_user.id)
    from . import public_countries
    namespace = "countries" if public else "country"
    flow = (public_countries.resolve(context, query, db, token) if public
            else country_context.resolve(context, query, db, token))
    if public and flow is None:
        await public_countries._stale(query, context)
        return
    ids = flow.get("spirits", ()) if flow else ()
    snapshot = db.snapshot()
    spirits = []
    for index, spirit_id in enumerate(ids):
        try:
            spirit = spirit_from_state(snapshot, spirit_id)
        except SpiritError:
            continue
        if spirit["country"] == country_name:
            spirits.append((index, spirit))
    pages = max(1, (len(spirits) + 5) // 6)
    page = max(0, min(page, pages - 1))
    rows = []
    for index, spirit in spirits[page * 6:(page + 1) * 6]:
        rows.append([InlineKeyboardButton(
            text=(spirit_status_label(spirit["active"], translate) + " · "
                  + campaign_text(spirit["name"], translate)[:76] + manual_marker(spirit)),
            callback_data=f"{namespace}:{token}:spirit:{index}:0")])
    if pages > 1:
        nav = []
        if page:
            nav.append(InlineKeyboardButton(
                translate("admin_list_navigation", "prev", default="⬅️ Prev"),
                callback_data=f"{namespace}:{token}:spirits:{page - 1}"))
        if page + 1 < pages:
            nav.append(InlineKeyboardButton(
                translate("admin_list_navigation", "next", default="Next ➡️"),
                callback_data=f"{namespace}:{token}:spirits:{page + 1}"))
        rows.append(nav)
    rows.append([InlineKeyboardButton(
        translate("general", "back", default="⬅️ Back"),
        callback_data=f"{namespace}:{token}:spirits_back")])
    if public:
        rows.append([InlineKeyboardButton(translate("country_view", "main_menu_button"), callback_data="menu:main")])
    await query.edit_message_text(
        translate("country_view", "spirits_heading", default="National Spirits"),
        reply_markup=InlineKeyboardMarkup(rows))


async def _show_spirit_detail(query, context, db, country_name, token, index, page, *, public=False):
    translate = _get_translator(context, query.from_user.id)
    from . import public_countries
    namespace = "countries" if public else "country"
    flow = (public_countries.resolve(context, query, db, token) if public
            else country_context.resolve(context, query, db, token))
    if public and flow is None:
        await public_countries._stale(query, context)
        return
    ids = flow.get("spirits", ()) if flow else ()
    if index < 0 or index >= len(ids):
        await (public_countries._stale(query, context) if public
               else _stale_country(query, context))
        return
    try:
        spirit = spirit_from_state(db.snapshot(), ids[index])
    except SpiritError:
        await (public_countries._stale(query, context) if public
               else _stale_country(query, context))
        return
    if spirit["country"] != country_name:
        await (public_countries._stale(query, context) if public
               else _stale_country(query, context))
        return
    from ..presentation import render_markdown_html
    manual = manual_action_html(spirit, db.get_player_language(query.from_user.id), translate)
    modifiers = "\n".join(
        f"{escape(modifier_label(key, translate))}: ×{value}"
        for key, value in spirit["modifiers"].items())
    body = render_markdown_html(campaign_text(spirit["description"], translate))
    body += "\n\n" + manual if manual else ""
    body += "\n\n" + modifiers if modifiers else ""
    pages = paginate_html(body, limit=1800)
    page = max(0, min(page, len(pages) - 1))
    heading = escape(campaign_text(spirit["name"], translate)) + manual_marker(spirit)
    status = escape(spirit_status_label(spirit["active"], translate))
    text = f"<b>{heading}</b> ({page + 1}/{len(pages)})\n{status}\n\n{pages[page]}"
    rows = []
    nav = []
    if page:
        nav.append(InlineKeyboardButton(
            translate("admin_list_navigation", "prev", default="⬅️ Prev"),
            callback_data=f"{namespace}:{token}:spirit:{index}:{page - 1}"))
    if page + 1 < len(pages):
        nav.append(InlineKeyboardButton(
            translate("admin_list_navigation", "next", default="Next ➡️"),
            callback_data=f"{namespace}:{token}:spirit:{index}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(
        translate("general", "back", default="⬅️ Back"),
        callback_data=f"{namespace}:{token}:spirits:{index // 6}")])
    if public:
        rows.append([InlineKeyboardButton(translate("country_view", "main_menu_button"), callback_data="menu:main")])
    await query.edit_message_text(text, parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(rows))


async def _show_country_selector(
    query, context, countries: tuple[str, ...], *,
    page: int = 0, token: str | None = None,
    destination: str | None = None, return_callback: str | None = None,
) -> None:
    translate = _get_translator(context, query.from_user.id)
    if token is None:
        token = country_context.create(context, query, countries=countries,
                                       destination=destination, return_callback=return_callback)
    pages = max(1, (len(countries) + 5) // 6)
    page = max(0, min(page, pages - 1))
    rows = [
        [InlineKeyboardButton(text=campaign_text(name, translate), callback_data=f"country:choose:{token}:{index}")]
        for index, name in enumerate(countries)
        if page * 6 <= index < (page + 1) * 6
    ]
    if pages > 1:
        navigation = []
        if page:
            navigation.append(
                InlineKeyboardButton(
                    text=translate("admin_list_navigation", "prev", default="⬅️ Prev"),
                    callback_data=f"country:choose:{token}:page:{page - 1}",
                )
            )
        if page + 1 < pages:
            navigation.append(
                InlineKeyboardButton(
                    text=translate("admin_list_navigation", "next", default="Next ➡️"),
                    callback_data=f"country:choose:{token}:page:{page + 1}",
                )
            )
        rows.append(navigation)
    rows.append([
        InlineKeyboardButton(
            text=translate("general", "back", default="⬅️ Back"),
            callback_data=f"country:choose:{token}:back",
        )
    ])
    await query.edit_message_text(
        translate("country_view", "choose_country", default="Choose a country:"),
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_country_view(
    query, context, config: BotConfig, db: Database, *,
    country_name: str | None = None,
    page: int = 0,
    destination: str | None = None, return_callback: str | None = None,
) -> None:
    snapshot = db.snapshot()
    user_id = query.from_user.id
    translate = _get_translator(context, user_id)
    admin_user = is_admin(user_id, config, db)
    sysadmin_user = is_sysadmin(user_id, config, db)
    owned = (
        player_countries(snapshot, user_id)
        if is_registered_player(snapshot, user_id)
        else ()
    )
    if country_name is None and len(owned) > 1:
        await _show_country_selector(query, context, owned, destination=destination,
                                     return_callback=return_callback)
        return
    if country_name is None and len(owned) == 1:
        country_name = owned[0]
    if country_name not in owned or country_name not in snapshot.get("countries", {}):
        country_name = None
    if not country_name:
        await query.edit_message_text(
            translate(
                "errors",
                "no_country_assignment",
                default="You are not assigned to any country yet.",
            ),
            reply_markup=main_menu(
                admin_user, translate, is_sysadmin=sysadmin_user
            ),
        )
        return

    if destination == "wars":
        token = country_context.create(context, query, country=country_name,
                                       return_callback=return_callback)
        await _show_my_wars(query, context, db, country_name, token, page=0)
        return

    country_record = snapshot["countries"][country_name]
    visible_spirits = _country_spirits(snapshot, country_name)
    country = build_country(country_record, active_spirits=[s for s in visible_spirits if s["active"]])
    emoji_map = _resource_emojis(context)
    decisions = snapshot.get("control_decisions", {}).get(country_name, [])
    pending_choices = [view for view in resolution_workflow.ResolutionService(
        db, config=config).list_pending()
        if resolution_workflow._is_player_choice(view)
        and view["stage"]["scope"].get("country") == country_name
        and user_id in view["eligible_actor_ids"]]
    try:
        effective = resolve_effective_modifiers(snapshot, country_name)
        resolution_valid = True
    except (ValueError, TypeError, OverflowError):
        effective, resolution_valid = {}, False
    breakdown = describe_modifier_breakdown(snapshot, country_name, translate)
    text = describe_country(
        country,
        global_values(snapshot),
        effective_modifiers=effective,
        modifier_breakdown=breakdown,
        resource_emojis=emoji_map,
        translator=translate,
        visible_spirits=visible_spirits,
        global_caps=snapshot.get("resource_caps", {}) if resolution_valid else None,
    )
    # The country overview shows opponents only; full war details are in My Wars.
    opponents = set()
    for war in snapshot.get("wars", {}).values():
        if not isinstance(war, dict) or war.get("ended_at") is not None:
            continue
        participants = war.get("countries", [])
        if len(participants) != 2 or country_name not in participants:
            continue
        opponents.add(participants[0] if participants[1] == country_name else participants[1])
    if opponents:
        war_heading = translate("country_view", "wars_heading", default="⚔️ War status")
        war_lines = []
        for opponent in sorted(opponents, key=str.casefold):
            flag = snapshot.get("countries", {}).get(opponent, {}).get("flag", "🏳️")
            war_lines.append(f"• {escape(str(flag))} {escape(campaign_text(opponent, translate))}")
        text = f"{text}\n\n{war_heading}\n" + "\n".join(war_lines)
    assessments = (_country_purchase_assessments(config, country, snapshot=snapshot)
                   if resolution_valid else {resource: BuildingPurchaseAssessment(resource, "unavailable")
                                             for resource in PURCHASABLE_BUILDINGS})
    labels = {}
    for resource in PURCHASABLE_BUILDINGS:
        emoji, name = _building_label_parts(resource, emoji_map, translator=translate)
        labels[resource] = f"{emoji} {name}".strip()
    text += "\n\n" + describe_building_purchases(list(assessments.values()), labels, translate)
    pages = paginate_html(text)
    page = max(0, min(page, len(pages) - 1))
    flow_token = country_context.create(
        context, query, country=country_name,
        deals=tuple(deal.id for deal in country.deals),
        spirits=tuple(spirit["id"] for spirit in visible_spirits),
        page=page,
    )
    keyboard = _build_country_view_keyboard(
        config,
        country,
        translate,
        effective_modifiers=effective,
        resource_emojis=emoji_map,
        has_control_decisions=bool(decisions),
        has_pending_choices=bool(pending_choices),
        pending_choice_count=len(pending_choices),
        flow_token=flow_token,
        snapshot=snapshot,
        has_spirits=bool(visible_spirits),
        purchase_assessments=assessments,
    )
    if len(pages) > 1:
        navigation = []
        if page:
            navigation.append(InlineKeyboardButton(
                translate("admin_list_navigation", "prev", default="⬅️ Prev"),
                callback_data=f"country:{flow_token}:page:{page - 1}"))
        if page + 1 < len(pages):
            navigation.append(InlineKeyboardButton(
                translate("admin_list_navigation", "next", default="Next ➡️"),
                callback_data=f"country:{flow_token}:page:{page + 1}"))
        keyboard = InlineKeyboardMarkup([navigation, *keyboard.inline_keyboard])
    text = pages[page]
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _show_my_wars(query, context, db: Database, country_name: str, token: str, page: int) -> None:
    """Read-only, session-bound war history for the selected player country."""
    snapshot = db.snapshot()
    translate = _get_translator(context, query.from_user.id)
    wars = [
        entry for entry in snapshot.get("wars", {}).values()
        if isinstance(entry, dict) and country_name in entry.get("countries", [])
    ]
    wars.sort(key=lambda item: (
        item.get("ended_at") is not None,
        -(item.get("started_move") or 0),
        str(item.get("id") or ""),
    ))
    war_lines = _format_war_lines(
        wars, country_name, translate,
        country_flags={
            name: entry.get("flag", "🏳️")
            for name, entry in snapshot.get("countries", {}).items()
            if isinstance(entry, dict)
        },
        current_move=int(snapshot["global_variables"]["move_number"]),
        html_escape=True,
    )
    title = escape(translate("country_view", "my_wars_title", default="My Wars"))
    empty = escape(translate("country_view", "no_wars", default="No wars recorded for this country."))
    body = f"<b>{title}</b>\n\n" + ("\n".join(war_lines) if war_lines else empty)
    pages = paginate_html(body)
    page = max(0, min(page, len(pages) - 1))
    rows = []
    if len(pages) > 1:
        nav = []
        if page:
            nav.append(InlineKeyboardButton(
                translate("admin_list_navigation", "prev", default="⬅️ Prev"),
                callback_data=f"country:{token}:wars:{page - 1}",
            ))
        nav.append(InlineKeyboardButton(
            translate("admin_list_navigation", "page_indicator", default="{current}/{total}",
                      current=page + 1, total=len(pages)),
            callback_data=f"country:{token}:wars_info",
        ))
        if page + 1 < len(pages):
            nav.append(InlineKeyboardButton(
                translate("admin_list_navigation", "next", default="Next ➡️"),
                callback_data=f"country:{token}:wars:{page + 1}",
            ))
        rows.append(nav)
    rows.append([InlineKeyboardButton(
        translate("country_view", "back_button", default="⬅️ Back"),
        callback_data=f"country:{token}:wars_back",
    )])
    try:
        await query.edit_message_text(
            pages[page], parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows),
        )
    except BadRequest as exc:
        # Stale or repeated page clicks may point to the already-open page.
        if "message is not modified" not in str(exc).lower():
            raise


def _build_country_view_keyboard(
    config: BotConfig,
    country: Country,
    translate: Translator,
    *,
    resource_emojis: Optional[Dict[str, str]] = None,
    has_control_decisions: bool = False,
    has_pending_choices: bool = False,
    pending_choice_count: int = 0,
    effective_modifiers: Optional[Dict[str, float]] = None,
    flow_token: str | None = None,
    snapshot: Optional[Dict[str, Any]] = None,
    has_spirits: bool | None = None,
    purchase_assessments: dict[str, BuildingPurchaseAssessment] | None = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    disabled_resources = set(country.disabled_resources)
    if has_control_decisions:
        rows.append(
            [
                InlineKeyboardButton(
                    text=translate(
                        "country_view",
                        "control_decisions",
                        default="🧭 Control decisions",
                    ),
                    callback_data=f"country:{flow_token}:decisions" if flow_token else "country:decisions",
                )
            ]
        )
    if has_pending_choices:
        rows.append([InlineKeyboardButton(
            text=translate("resolution", "inbox_count_button", count=pending_choice_count),
            callback_data=f"country:{flow_token}:pending" if flow_token else "r:i",
        )])
    if (has_spirits if has_spirits is not None else bool(country.active_spirits)) and flow_token:
        rows.append([InlineKeyboardButton(
            text=translate("country_view", "spirits_button", default="✨ National Spirits"),
            callback_data=f"country:{flow_token}:spirits:0",
        )])
    if flow_token:
        rows.append([InlineKeyboardButton(
            text=translate("country_view", "my_wars_button", default="⚔️ My Wars"),
            callback_data=f"country:{flow_token}:wars:0",
        )])
    assessments = purchase_assessments if purchase_assessments is not None else _country_purchase_assessments(
        config, country, snapshot=snapshot, effective_modifiers=effective_modifiers)
    for resource, assessment in assessments.items():
        if assessment.status != "available":
            continue
        cost = assessment.unit_price
        building_emoji, building_name = _building_label_parts(
            resource, resource_emojis, translator=translate
        )
        money_emoji = _resource_emoji("money", resource_emojis)
        cost_display = f"{cost}{money_emoji}" if money_emoji else str(cost)
        prefix = f"{building_emoji} " if building_emoji else ""
        label = translate(
            "country_view",
            "buy_button",
            prefix=prefix,
            building=building_name,
            cost=cost_display,
            default=f"{prefix}Buy {building_name} (-{cost_display})",
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"country:{flow_token}:buy:{resource}" if flow_token else f"country:buy:{resource}",
                )
            ]
        )
    for deal_index, deal in enumerate(country.deals):
        if (set(deal.inputs) | set(deal.outputs) | set(deal.cap_exempt_outputs)) & disabled_resources:
            continue
        cost_display = format_deal_bundle(deal.inputs, resource_emojis, translator=translate)
        output_display = format_deal_bundle(
            deal.outputs, resource_emojis, translator=translate,
            cap_exempt=deal.cap_exempt_outputs,
        )
        label = translate(
            "country_deals",
            "bundle_button",
            label=campaign_text(deal.label, translate),
            inputs=cost_display,
            outputs=output_display,
            default=f"{campaign_text(deal.label, translate)} → {output_display} (−{cost_display})",
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"country:{flow_token}:deal:{deal_index}" if flow_token else f"country:deal:{deal.id}",
                )
            ]
        )
    back_text = translate(
        "country_view",
        "back_button",
        default="⬅️ Back",
    )
    main_menu_text = translate(
        "country_view",
        "main_menu_button",
        default="🏠 Main Menu",
    )
    rows.append([InlineKeyboardButton(text=back_text, callback_data=f"country:{flow_token}:back" if flow_token else "country:back")])
    rows.append(
        [InlineKeyboardButton(text=main_menu_text, callback_data="menu:main")]
    )
    return InlineKeyboardMarkup(rows)


def _country_purchase_assessments(config, country, *, snapshot=None, effective_modifiers=None):
    if snapshot is None:
        record = asdict(country)
        if effective_modifiers is not None:
            record["modifiers"] = effective_modifiers
        snapshot = {"countries": {country.name: record}}
    return {
        resource: assess_building_purchase(
            snapshot, country.name, resource, config.purchase_prices.dict(),
            config.purchase_price_modifiers.dict(), meta.get("modifier_key"))
        for resource, meta in PURCHASABLE_BUILDINGS.items()
    }


def _calculate_purchase_cost(
    config: BotConfig,
    country: Country,
    resource: str,
    *,
    effective_modifiers: Optional[Dict[str, float]] = None,
    snapshot: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    meta = PURCHASABLE_BUILDINGS.get(resource, {})
    return purchase_cost(
        config.purchase_prices.dict(),
        config.purchase_price_modifiers.dict(),
        (
            effective_modifiers
            if effective_modifiers is not None
            else country.modifiers
        ),
        resource,
        meta.get("modifier_key"),
        state=snapshot,
        country=country.name,
    )


async def handle_country_actions(
    query,
    parts: List[str],
    context,
    config: BotConfig,
    db: Database,
    *,
    menu_handler,
) -> None:
    if not parts:
        return
    if parts[0] == "deal_preview":
        await _preview_deal_quantity(query, parts[1:], context, db)
        return
    if parts[0] == "deal_cancel":
        await _cancel_deal_purchase(query, parts[1:], context, db)
        return
    if parts[0] == "choose" and len(parts) >= 3:
        token = parts[1]
        flow = country_context.resolve(context, query, db, token, selector=True)
        if flow is None:
            await _stale_country(query, context)
            return
        if parts[2] == "page" and len(parts) == 4:
            try:
                page = int(parts[3])
            except ValueError:
                await _stale_country(query, context)
                return
            await _show_country_selector(query, context,
                                         flow["countries"], page=page, token=token)
            return
        if parts[2] == "back":
            target = "world" if flow.get("return_callback") == "menu:world" else "main"
            await menu_handler(query, target, context, config, db, record_history=False)
            return
        try:
            index = int(parts[2])
            if index < 0:
                raise IndexError
            country_name = flow["countries"][index]
        except (ValueError, IndexError):
            await _stale_country(query, context)
            return
        await show_country_view(query, context, config, db, country_name=country_name,
                                destination=flow.get("destination"),
                                return_callback=flow.get("return_callback"))
        return
    if len(parts) < 2:
        await _stale_country(query, context)
        return
    token, action = parts[0], parts[1]
    flow = country_context.resolve(context, query, db, token)
    if flow is None:
        await _stale_country(query, context)
        return
    country_name = flow["country"]
    args = parts[2:]
    if action == "page" and len(args) == 1:
        try:
            page = int(args[0])
        except ValueError:
            await _stale_country(query, context)
            return
        await show_country_view(query, context, config, db, country_name=country_name, page=page)
        return
    if action == "back":
        history = context.user_data.get("menu_history", [])
        while history and history[-1] == "my_country":
            history.pop()
        target = history[-1] if history else "main"
        await menu_handler(
            query,
            target,
            context,
            config,
            db,
            record_history=False,
        )
        return
    if action == "wars" and len(args) == 1:
        try:
            war_page = int(args[0])
        except ValueError:
            await _stale_country(query, context)
            return
        await _show_my_wars(query, context, db, country_name, token, page=war_page)
        return
    if action == "wars_info" and not args:
        return
    if action == "wars_back" and not args:
        if flow.get("return_callback") == "menu:world":
            await menu_handler(query, "world", context, config, db, record_history=False)
            return
        await show_country_view(query, context, config, db, country_name=country_name)
        return
    if action == "spirits_back":
        await show_country_view(query, context, config, db, country_name=country_name)
        return
    if action == "spirits":
        try:
            page = int(args[0]) if args else 0
        except ValueError:
            await _stale_country(query, context)
            return
        await _show_spirit_list(query, context, db, country_name, token, page)
        return
    if action == "spirit" and len(args) == 2:
        try:
            index, page = map(int, args)
        except ValueError:
            await _stale_country(query, context)
            return
        await _show_spirit_detail(query, context, db, country_name, token, index, page)
        return
    if action == "buy" and args:
        await _handle_country_purchase(query, args[0], context, config, db,
                                       country_name=country_name)
        return
    if action == "deal" and args:
        try:
            index = int(args[0])
            if index < 0:
                raise IndexError
            deal_id = flow["deals"][index]
        except (ValueError, IndexError):
            await _stale_country(query, context)
            return
        await _handle_country_deal_purchase(query, deal_id, context, config, db,
                                            country_name=country_name, flow_token=token)
        return
    if action == "decisions":
        page = 0
        if len(args) > 1 and args[0] == "page":
            try:
                page = int(args[1])
            except (TypeError, ValueError):
                page = 0
        await decision_workflow.show_country_decisions(
            query,
            context,
            config,
            db,
            page=page,
            country_view=show_country_view,
            country_name=country_name,
            flow_token=token,
        )
        return
    if action == "pending":
        await resolution_workflow.show_inbox(
            query, context, config, db, country=country_name, country_token=token)
        return
    if action == "decision_select" and args:
        page = 0
        if len(args) > 2 and args[1] == "page":
            try:
                page = int(args[2])
            except (TypeError, ValueError):
                page = 0
        await decision_workflow.select_country_decision(
            query,
            args[0],
            context,
            config,
            db,
            page=page,
            country_view=show_country_view,
            country_name=country_name,
            flow_token=token,
        )
        return
    if action == "decisions_back":
        await show_country_view(query, context, config, db, country_name=country_name)
        return
    await query.answer()


async def _stale_country(query, context) -> None:
    translate = _get_translator(context, query.from_user.id)
    await query.answer(translate("country_view", "stale_flow",
                                 default="This country screen has expired. Open My Country again."),
                       show_alert=True)


async def _handle_country_purchase(
    query,
    resource: str,
    context,
    config: BotConfig,
    db: Database,
    *, country_name: str,
) -> None:
    translate = _get_translator(context, query.from_user.id)
    if resource not in PURCHASABLE_BUILDINGS:
        await query.answer(
            translate(
                "country_purchase",
                "unknown_option",
                default="Unknown purchase option",
            ),
            show_alert=True,
        )
        return
    user_id = query.from_user.id
    actor = actor_from_user(query.from_user)
    timestamp = time.time()
    purchase = CountryService(db).purchase_building_for_player(
        actor_user_id=user_id,
        country=country_name,
        resource=resource,
        base_prices=config.purchase_prices.dict(),
        global_modifiers=config.purchase_price_modifiers.dict(),
        modifier_key=PURCHASABLE_BUILDINGS[resource].get("modifier_key"),
    )
    status = purchase.status
    cost = purchase.cost
    emoji_map = _resource_emojis(context)
    building_label = format_resource_label(
        resource, emoji_map, translator=translate
    )
    money_label = format_resource_label("money", emoji_map, translator=translate)
    cost_display = f"{cost} {money_label}".strip()
    if status == "insufficient":
        alert_text = translate(
            "country_purchase",
            "insufficient_funds_alert",
            building=building_label,
            money=money_label,
            cost=cost_display,
            default=(
                f"Not enough {money_label} to buy {building_label}. "
                f"Need {cost_display}."
            ),
        )
        await query.answer(alert_text, show_alert=True)
        if query.message:
            reply_text = translate(
                "country_purchase",
                "insufficient_funds_reply",
                building=building_label,
                money=money_label,
                cost=cost_display,
                default=(
                    f"❌ Insufficient {money_label} to purchase {building_label}. "
                    f"Need {cost_display}."
                ),
            )
            await query.message.reply_text(reply_text)
    elif status == "unauthorized":
        stale_text = translate(
            "country_view", "stale_flow",
            default="This country screen has expired. Open My Country again.",
        )
        await query.answer(stale_text, show_alert=True)
    elif status == "missing":
        await query.answer(
            translate(
                "country_purchase",
                "country_missing_alert",
                default="Country not available.",
            ),
            show_alert=True,
        )
    elif status == "success":
        alert_text = translate(
            "country_purchase",
            "purchase_success_alert",
            building=building_label,
            cost=cost_display,
            default=f"Purchased {building_label} for {cost_display}.",
        )
        await query.answer(alert_text)
        if query.message:
            reply_text = translate(
                "country_purchase",
                "purchase_success_reply",
                building=building_label,
                cost=cost_display,
                default=f"✅ Purchased {building_label} for {cost_display}.",
            )
            await query.message.reply_text(reply_text)
    elif status == "capped":
        await query.answer(translate("country_purchase", "purchase_capped",
                                    default="This purchase would exceed a resource limit."),
                           show_alert=True)
    elif status == "disabled":
        await query.answer(translate("country_purchase", "disabled",
                                     default="Disabled by the current country configuration."), show_alert=True)
    elif status == "unavailable":
        await query.answer(translate("country_purchase", "unpriced",
                                     default="Price unavailable: no valid current purchase price."), show_alert=True)
    else:
        await query.answer(
            translate(
                "country_purchase",
                "unable_to_process",
                default="Unable to process purchase.",
            ),
            show_alert=True,
        )

    if purchase.before:
        log_game_event(
            "country_purchase",
            actor=actor,
            target_country=country_name,
            resources_before=purchase.before,
            resources_after=purchase.after,
            metadata={
                "resource": resource,
                "cost": cost,
                "status": status,
                "handler": "_handle_country_purchase",
            },
            timestamp=timestamp,
            logger=game_logger,
        )

    if status == "unauthorized":
        return
    await show_country_view(query, context, config, db, country_name=country_name)


async def _handle_country_deal_purchase(
    query,
    deal_id: str,
    context,
    config: BotConfig,
    db: Database,
    *, country_name: str, flow_token: str,
) -> None:
    translate = _get_translator(context, query.from_user.id)
    user_id = query.from_user.id
    snapshot = db.snapshot()
    country_record = snapshot.get("countries", {}).get(country_name)
    if not country_record:
        await query.answer(
            translate(
                "country_purchase",
                "country_not_found",
                default="Country not found.",
            ),
            show_alert=True,
        )
        await _stale_country(query, context)
        return
    raw_deals = country_record.get("deals", [])
    deal = None
    for entry in raw_deals:
        normalised = _normalise_deal_entry(entry) if isinstance(entry, dict) else None
        if normalised and normalised["id"] == deal_id:
            deal = normalised
            break
    if not deal:
        await query.answer(
            translate(
                "country_deals",
                "deal_missing_alert",
                default="Deal not available.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db, country_name=country_name)
        return
    disabled = set(country_record.get("disabled_resources", []))
    if (set(deal["inputs"]) | set(deal["outputs"]) | set(deal.get("cap_exempt_outputs", {}))) & disabled:
        await query.answer(
            translate(
                "country_deals",
                "resource_disabled_alert",
                default="That resource is currently disabled.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db, country_name=country_name)
        return
    price_per_unit = deal["inputs"].get("money", 0)
    max_per_move = int(deal.get("max_per_move", 0))
    if not (set(deal["inputs"]) == {"money"} and len(deal["outputs"]) == 1
            and price_per_unit >= 200 and not deal.get("cap_exempt_outputs")):
        used = _deal_purchase_count(snapshot, country_name, deal_id)
        remaining = max(0, max_per_move - used)
        if max_per_move > 0 and remaining <= 0:
            await query.answer(
                translate(
                    "country_deals",
                    "limit_reached_alert",
                    default="You've reached the max per move for this deal.",
                ),
                show_alert=True,
            )
            await show_country_view(query, context, config, db, country_name=country_name)
            return
        prompt = _deal_quantity_text(context, snapshot, country_name, deal, translate, quantity=1)
        cancel_token = token_urlsafe(9)
        purchase_state = {
            "country": country_name,
            "deal_id": deal_id,
            "flow_token": flow_token,
            "user_id": user_id,
            "revision": deal["revision"],
            "cancel_token": cancel_token,
            "database_session": _deal_database_session(context, db),
            "chat_id": country_context._chat_id(query),
        }
        context.user_data["deal_purchase"] = purchase_state
        _set_awaiting_input(
            context,
            {"flow": "country_deal_purchase", "handler": "deal_quantity"},
        )
        if query.message:
            sent = await query.message.reply_text(
                prompt[0], parse_mode=ParseMode.HTML,
                reply_markup=_deal_quantity_keyboard(translate, cancel_token, quantity=1, pages=len(prompt)),
            )
            purchase_state["prompt_message_id"] = sent.message_id
        await query.answer()
        return
    await _process_country_deal_purchase(
        context,
        db,
        deal_id=deal_id,
        country_name=country_name,
        quantity=1,
        query=query,
        config=config,
    )


async def _process_country_deal_purchase(
    context,
    db: Database,
    *,
    deal_id: str,
    country_name: str,
    quantity: int,
    config: BotConfig,
    expected_revision: int | None = None,
    query=None,
    message: Optional[Message] = None,
) -> None:
    user_id = None
    if query is not None and getattr(query, "from_user", None):
        user_id = query.from_user.id
    elif message is not None and getattr(message, "from_user", None):
        user_id = message.from_user.id
    translate = _get_translator(context, user_id) if user_id is not None else None
    translator = translate or (lambda *args, **kwargs: "")
    if user_id is None:
        return
    actor = actor_from_user(
        getattr(query, "from_user", None) or getattr(message, "from_user", None)
    )
    timestamp = time.time()
    purchase = CountryService(db).purchase_deal_for_player(
        actor_user_id=user_id, country=country_name, deal_id=deal_id,
        quantity=quantity, expected_revision=expected_revision,
    )
    status = purchase.status
    price_per_unit = purchase.cost // quantity if quantity > 0 else 0
    emoji_map = _resource_emojis(context)
    inputs_display = format_deal_bundle(purchase.inputs or {}, emoji_map, translator=translate)
    outputs_display = format_deal_bundle(
        purchase.outputs or {}, emoji_map, translator=translate,
        cap_exempt=purchase.cap_exempt_outputs,
    )
    if status == "insufficient":
        alert_text = translator(
            "country_deals", "bundle_insufficient",
            inputs=inputs_display,
            default=f"Insufficient resources. Need {inputs_display}.",
        )
        if query is not None:
            await query.answer(alert_text, show_alert=True)
        if message is not None:
            await message.reply_text(alert_text)
    elif status == "limit":
        remaining = purchase.remaining or 0
        alert_text = translator(
            "country_deals",
            "limit_reached_alert",
            default="You've reached the max per move for this deal.",
        )
        if query is not None:
            await query.answer(alert_text, show_alert=True)
            if query.message is not None and translate is not None:
                await query.message.reply_text(
                    translate(
                        "country_deals",
                        "limit_exceeded_reply",
                        label=campaign_text(purchase.deal_label, translate),
                        remaining=remaining,
                        default="❌ You can only buy {remaining} more this move for {label}.",
                    )
                )
        if message is not None and translate is not None:
            await message.reply_text(
                translate(
                    "country_deals",
                    "limit_exceeded_reply",
                    label=campaign_text(purchase.deal_label, translate),
                    remaining=remaining,
                    default="❌ You can only buy {remaining} more this move for {label}.",
                )
            )
    elif status == "unauthorized":
        stale_text = translator(
            "country_view", "stale_flow",
            default="This country screen has expired. Open My Country again.",
        )
        if query is not None:
            await query.answer(stale_text, show_alert=True)
        if message is not None:
            await message.reply_text(stale_text)
    elif status == "missing":
        missing_text = translator(
            "country_purchase", "country_missing_alert", default="Country not available."
        )
        if query is not None:
            await query.answer(missing_text, show_alert=True)
        if message is not None:
            await message.reply_text(missing_text)
    elif status == "success":
        alert_text = translator(
            "country_deals",
            "bundle_success",
            inputs=inputs_display,
            outputs=outputs_display,
            default=f"Exchanged {inputs_display} for {outputs_display}.",
        )
        if query is not None:
            await query.answer(alert_text)
            if query.message is not None and translate is not None:
                await query.message.reply_text(alert_text)
        if message is not None and translate is not None:
            await message.reply_text(alert_text)
    elif status in {"stale", "capped"}:
        key = "deal_stale" if status == "stale" else "bundle_capped"
        default = ("This Deal changed. Reopen it to see the current exchange."
                   if status == "stale" else "This exchange would exceed a resource cap.")
        alert_text = translator("country_deals", key, default=default)
        if query is not None:
            await query.answer(alert_text, show_alert=True)
        if message is not None:
            await message.reply_text(alert_text)
    elif status == "disabled":
        if query is not None:
            await query.answer(
                translator(
                    "country_deals",
                    "resource_disabled_alert",
                    default="That resource is currently disabled.",
                ),
                show_alert=True,
            )
            if query.message is not None and translate is not None:
                await query.message.reply_text(
                    translate(
                        "country_deals",
                        "resource_disabled_alert",
                        default="That resource is currently disabled.",
                    )
                )
        if message is not None:
            await message.reply_text(
                translator("country_deals", "resource_disabled_alert",
                           default="That resource is currently disabled.")
            )
    elif status == "invalid":
        invalid_text = translator(
            "country_deals", "quantity_invalid",
            default="Please enter a positive integer amount.",
        )
        if query is not None:
            await query.answer(invalid_text, show_alert=True)
        if message is not None:
            await message.reply_text(invalid_text)
    else:
        unavailable_text = translator(
            "country_deals", "deal_unavailable_alert",
            default="This deal is not available.",
        )
        if query is not None:
            await query.answer(unavailable_text, show_alert=True)
        if message is not None:
            await message.reply_text(unavailable_text)

    if purchase.before:
        log_game_event(
            "country_deal_purchase",
            actor=actor,
            target_country=country_name,
            resources_before=purchase.before,
            resources_after=purchase.after,
            metadata={
                "deal_id": deal_id,
                "resource": purchase.resource,
                "price_per_unit": price_per_unit,
                "inputs": purchase.inputs,
                "outputs": purchase.outputs,
                "quantity": quantity,
                "status": status,
                "handler": "_process_country_deal_purchase",
            },
            timestamp=timestamp,
            logger=game_logger,
        )

    if query is not None and status != "unauthorized":
        await show_country_view(query, context, config, db, country_name=country_name)


def _deal_database_session(context, db):
    manager = context.application.bot_data.get("database_manager")
    return (id(db), getattr(manager, "generation", None))


def _deal_prompt_current(query, token, context, db):
    pending = context.user_data.get("deal_purchase", {})
    awaiting = context.user_data.get("awaiting_input", {})
    return bool(pending and token == pending.get("cancel_token")
                and awaiting.get("flow") == "country_deal_purchase"
                and pending.get("user_id") == query.from_user.id
                and pending.get("database_session") == _deal_database_session(context, db)
                and pending.get("chat_id") == country_context._chat_id(query)
                and isinstance(pending.get("prompt_message_id"), int)
                and pending["prompt_message_id"] == country_context._message_id(query)
                and country_context.resolve_text(context, query.from_user.id, db,
                                                 pending.get("flow_token"), pending.get("country")))


def _deal_quantity_keyboard(translate, token, *, quantity, pages=1, page=0):
    rows = [
        [InlineKeyboardButton(translate("country_deals", "cancel_button"),
                              callback_data=f"country:deal_cancel:{token}")],
        [InlineKeyboardButton(translate("country_deals", "quantity_sample", quantity=q),
                              callback_data=f"country:deal_preview:{token}:{q}")
         for q in sorted({1, max(1, quantity - 1), quantity + 1, quantity + 5})],
    ]
    if pages > 1:
        rows.append([InlineKeyboardButton(str(p + 1), callback_data=f"country:deal_preview:{token}:{quantity}:{p}")
                     for p in range(max(0, page - 1), min(pages, page + 2))])
    return InlineKeyboardMarkup(rows)


def _deal_quantity_text(context, snapshot, country, deal, translate, *, quantity):
    from .deal_presentation import definition_text
    used = _deal_purchase_count(snapshot, country, deal["id"])
    limit = deal.get("max_per_move", 0)
    allowance = (str(max(0, limit - used)) if limit else translate("deal_editor", "unlimited"))
    emojis = _resource_emojis(context)
    per_unit = translate(
        "country_deals", "bundle_quantity_prompt",
        label=escape(campaign_text(deal["label"], translate)),
        inputs=escape(format_deal_bundle(deal["inputs"], emojis, translator=translate)),
        outputs=escape(format_deal_bundle(deal["outputs"], emojis, translator=translate,
                                        cap_exempt=deal.get("cap_exempt_outputs"))),
        max_per_move=limit, remaining=max(0, limit - used),
    )
    text = (translate("country_deals", "quantity_guidance", quantity=quantity, remaining=allowance)
            + "\n\n" + per_unit
            + "\n\n" + definition_text(deal, translate, emojis, quantity=quantity))
    # A Deal may contain many custom resources. Use the existing bounded HTML paginator.
    from ..presentation import paginate_html
    return paginate_html(text, limit=3000)


async def _preview_deal_quantity(query, args, context, db):
    if len(args) not in {2, 3} or (len(args) == 3 and not args[2].isdecimal()) or not args[1].isascii() or not args[1].isdecimal() or not _deal_prompt_current(query, args[0], context, db):
        await _stale_country(query, context)
        return
    quantity = int(args[1])
    if quantity <= 0:
        await _stale_country(query, context)
        return
    pending = context.user_data["deal_purchase"]
    snapshot = db.snapshot()
    record = snapshot["countries"][pending["country"]]
    deal = next((_normalise_deal_entry(entry) for entry in record.get("deals", [])
                 if isinstance(entry, dict) and entry.get("id") == pending["deal_id"]), None)
    if not deal or deal["revision"] != pending["revision"]:
        await _stale_country(query, context)
        return
    pages = _deal_quantity_text(context, snapshot, pending["country"], deal,
                                _get_translator(context, query.from_user.id), quantity=quantity)
    page = max(0, min(int(args[2]) if len(args) == 3 else 0, len(pages) - 1))
    await query.edit_message_text(pages[page], parse_mode=ParseMode.HTML,
                                 reply_markup=_deal_quantity_keyboard(_get_translator(context, query.from_user.id),
                                                                      args[0], quantity=quantity, pages=len(pages), page=page))
    await query.answer()


async def _cancel_deal_purchase(query, args, context, db):
    pending = context.user_data.get("deal_purchase", {})
    if len(args) != 1 or not _deal_prompt_current(query, args[0], context, db):
        await _stale_country(query, context)
        return
    context.user_data.pop("awaiting_input", None)
    context.user_data.pop("deal_purchase", None)
    translate = _get_translator(context, query.from_user.id)
    token = country_context.create(context, query, country=pending["country"])
    await query.answer()
    await query.edit_message_text(
        translate("country_deals", "purchase_cancelled"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
            translate("country_view", "back_button"),
            callback_data=f"country:{token}:page:0",
        )]]),
    )


async def handle_deal_quantity_input(update, context) -> bool:
    awaiting = context.user_data.get("awaiting_input")
    if not awaiting or awaiting.get("flow") != "country_deal_purchase":
        return False
    message = update.message
    if update.effective_user is None or message is None:
        return True
    config = context.application.bot_data["config"]
    db = context.application.bot_data["db"]
    translate = _get_translator(context, update.effective_user.id)
    try:
        quantity = int(message_text_with_entities(message).strip())
    except ValueError:
        await message.reply_text(
            translate(
                "country_deals",
                "quantity_invalid",
                default="Please enter a positive integer amount.",
            )
        )
        return True
    if quantity <= 0:
        await message.reply_text(
            translate(
                "country_deals",
                "quantity_invalid",
                default="Please enter a positive integer amount.",
            )
        )
        return True
    purchase_state = context.user_data.get("deal_purchase", {})
    deal_id = purchase_state.get("deal_id")
    country_name = purchase_state.get("country")
    flow_token = purchase_state.get("flow_token")
    context.user_data.pop("awaiting_input", None)
    context.user_data.pop("deal_purchase", None)
    if (not deal_id or not country_name or not flow_token
            or purchase_state.get("user_id") != update.effective_user.id
            or purchase_state.get("database_session") != _deal_database_session(context, db)
            or purchase_state.get("chat_id") != getattr(getattr(message, "chat", None), "id", None)
            or not country_context.resolve_text(
                context, update.effective_user.id, db, flow_token, country_name
            )):
        await message.reply_text(
            translate(
                "country_view", "stale_flow",
                default="This country screen has expired. Open My Country again.",
            )
        )
        return True
    await _process_country_deal_purchase(
        context,
        db,
        deal_id=deal_id,
        country_name=country_name,
        quantity=quantity,
        config=config,
        message=message,
        expected_revision=purchase_state.get("revision"),
    )
    return True
