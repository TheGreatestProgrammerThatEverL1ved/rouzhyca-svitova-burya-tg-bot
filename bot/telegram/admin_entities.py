"""Entity and resource selection helpers for admin workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from typing import Any, Dict, Iterable, List, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..database import Database
from ..i18n import Translator
from ..utils import format_resource_label
from .admin_common import (
    _admin_state,
    _admin_translator,
    _build_list_keyboard,
    _build_pagination_row,
    _register_keyboard_token,
    _reset_keyboard_tokens,
    _resolve_admin_translator,
)
from .common import _paginate, resource_emojis as telegram_resource_emojis


def _resource_emojis(context) -> Dict[str, str]:
    return telegram_resource_emojis(context)


def _sorted_countries(snapshot: Dict[str, Dict]) -> List[Dict]:
    return sorted(snapshot.get("countries", {}).values(), key=lambda item: item.get("name", ""))


def _country_label_builder(info: Dict) -> Tuple[str, str]:
    name = info.get("name", "Unnamed")
    flag = info.get("flag", "🏳️")
    return f"{flag} {name}", name


async def _show_country_list(
    query,
    context,
    db: Database,
    page: int,
    prefix: str,
    back_callback: str,
    prompt: str,
    *,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
    empty_label: Optional[str] = None,
    countries_override: Optional[List[Dict[str, Any]]] = None,
    token_prefix: str = "c",
) -> None:
    snapshot = db.snapshot()
    countries = list(countries_override) if countries_override is not None else _sorted_countries(snapshot)
    translator = _resolve_admin_translator(context, translate)
    if translator is None and query is not None:
        user = getattr(query, "from_user", None)
        user_id = getattr(user, "id", None)
        if user_id is not None:
            translator = _admin_translator(context, user_id)
    if translator is not None:
        back_label = back_label or translator("general", "back", default="⬅️ Back")
        empty_label = empty_label or translator(
            "admin_country_list",
            "empty",
            default="No countries available",
        )
    if empty_label is None:
        empty_label = "No countries available"
    keyboard = _build_list_keyboard(
        context,
        countries,
        page,
        prefix=prefix,
        back_callback=back_callback,
        label_builder=lambda info: (f"{info.get('flag', '🏳️')} {campaign_text(info['name'], translator)}", info["name"]),
        empty_label=empty_label,
        token_prefix=token_prefix,
        back_label=back_label,
        translate=translator,
    )
    await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard)

def _sorted_players(snapshot: Dict[str, Dict]) -> List[Dict]:
    players = [
        info
        for info in snapshot.get("players", {}).values()
        if isinstance(info, dict) and info.get("registered") is True
    ]
    return sorted(players, key=lambda info: info.get("name") or str(info.get("user_id", "")))


def _build_player_keyboard(
    players: List[Dict],
    page: int,
    prefix: str,
    back_callback: str,
    include_manual: bool,
    *,
    highlight_ids: Optional[Iterable[int]] = None,
    manual_label: Optional[str] = None,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(players, page)
    highlight_set = set(int(pid) for pid in highlight_ids or [])
    if translate is not None:
        no_players_label = translate(
            "admin_players",
            "empty_list",
            default="No known players",
        )
    else:
        no_players_label = "No known players"
    if visible:
        for info in visible:
            user_id = info.get("user_id") or int(info.get("id", 0))
            name = info.get("name") or str(user_id)
            countries = info.get("countries", [])
            suffix = f" – {', '.join(campaign_text(country, translate) for country in countries)}" if countries else ""
            prefix_symbol = "🛡️ " if int(user_id) in highlight_set else ""
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{prefix_symbol}{name}{suffix}",
                        callback_data=f"{prefix}:select:{int(user_id)}",
                    )
                ]
            )
        if total_pages > 1:
            rows.append(
                _build_pagination_row(
                    prefix, current_page, total_pages, translate=translate
                )
            )
    else:
        rows.append(
            [InlineKeyboardButton(text=no_players_label, callback_data="admin:noop")]
        )
    if translate is not None and manual_label is None and include_manual:
        manual_label = translate(
            "admin_players",
            "manual_entry_button",
            default="✍️ Enter ID",
        )
    if include_manual:
        rows.append(
            [
                InlineKeyboardButton(
                    text=manual_label or "✍️ Enter ID",
                    callback_data=f"{prefix}:manual",
                )
            ]
        )
    if translate is not None and back_label is None:
        back_label = translate("general", "back", default="⬅️ Back")
    rows.append(
        [
            InlineKeyboardButton(
                text=back_label or "⬅️ Back", callback_data=back_callback
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _build_resource_keyboard(
    context,
    resources: List[str],
    prefix: str,
    back_callback: str,
    page: int = 0,
    *,
    namespace: Optional[str] = None,
    translate: Optional[Translator] = None,
    back_label: Optional[str] = None,
    exempt_resources: Optional[List[str]] = None,
    help_callback: Optional[str] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    token_namespace = namespace or prefix
    _reset_keyboard_tokens(state, token_namespace)
    emoji_map = _resource_emojis(context)
    if translate is not None:
        none_fallback = translate("general", "none", default="No resources")
        no_resources_label = translate(
            "admin_resource_adjust",
            "no_resources",
            default=none_fallback or "No resources",
        )
    else:
        no_resources_label = "No resources"
    if resources:
        visible, total_pages, current_page = _paginate(resources, page)
        for resource in visible:
            token = _register_keyboard_token(
                state, token_namespace, resource, prefix="r"
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=format_resource_label(
                            resource,
                            emoji_map,
                            translator=translate,
                        ),
                        callback_data=f"{prefix}:select:{token}"
                    )
                ]
            )
        if total_pages > 1:
            rows.append(
                _build_pagination_row(
                    prefix,
                    current_page,
                    total_pages,
                    translate=translate,
                )
            )
    else:
        rows.append(
            [InlineKeyboardButton(text=no_resources_label, callback_data="admin:noop")]
        )
    if page == 0:
        for resource in exempt_resources or []:
            token = _register_keyboard_token(
                state, token_namespace, {"pool": "cap_exempt", "resource": resource}, prefix="e"
            )
            pool_label = (translate("admin_resource_adjust", "cap_exempt_label",
                                    default="Cap-exempt {resource}",
                                    resource=format_resource_label(resource, emoji_map, translator=translate))
                          if translate else f"Cap-exempt {resource}")
            rows.append([InlineKeyboardButton(
                text=pool_label, callback_data=f"{prefix}:select:{token}"
            )])
    if translate is not None and back_label is None:
        back_label = translate("general", "back", default="⬅️ Back")
    if help_callback:
        rows.append([InlineKeyboardButton(
            text=translate("general", "help", default="❓ Help") if translate else "❓ Help",
            callback_data=help_callback,
        )])
    rows.append([
        InlineKeyboardButton(text=back_label or "⬅️ Back", callback_data=back_callback)
    ])
    return InlineKeyboardMarkup(rows)


async def _show_resource_list(
    query,
    context,
    resources: List[str],
    prefix: str,
    back_callback: str,
    prompt: str,
    page: int,
    *,
    translate: Optional[Translator] = None,
    back_label: Optional[str] = None,
    exempt_resources: Optional[List[str]] = None,
    help_callback: Optional[str] = None,
) -> None:
    keyboard = _build_resource_keyboard(
        context,
        resources,
        prefix=prefix,
        back_callback=back_callback,
        page=page,
        translate=translate,
        back_label=back_label,
        exempt_resources=exempt_resources,
        help_callback=help_callback,
    )
    await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard)
