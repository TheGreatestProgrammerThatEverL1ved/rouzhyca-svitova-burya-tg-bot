"""Admin control-decision and war management workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from copy import deepcopy
from uuid import uuid4
from html import escape
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..application import DecisionWarService
from ..config import BotConfig
from ..database import Database
from ..domain.wars import NON_PLAYER_COUNTRY
from ..i18n import Translator
from ..keyboards import (
    _build_player_pagination_row,
    control_decision_admin_keyboard,
    control_decision_change_options_keyboard,
    control_decision_changes_editor_keyboard,
    wars_admin_keyboard,
)
from ..utils import format_resource_label
from .admin_common import (
    _admin_state,
    _admin_translator,
    _build_list_keyboard,
    _clear_admin_state,
    _clear_awaiting_input,
    _display_input_prompt,
    _register_keyboard_token,
    _reset_keyboard_tokens,
    _resolve_keyboard_token,
    _store_message_context,
)
from .admin_entities import _resource_emojis, _show_country_list, _sorted_countries
from .admin_help import render_admin_help, validation_text
from .admin_decision_editor import editor_back, editor_cancel, render_editor as render_decision_editor
from .common import format_war_timing
from .admin_primitives import parse_assignments, parse_conditions, render_effects_html, spirit_names
from .spirit_authoring import begin as begin_spirit_authoring
from .admin_decision_branches import _handle_control_decision_branch
from .admin_decision_approvals import handle_editor as _handle_control_decision_approval
from .admin_decision_slots import handle_editor as _handle_control_decision_slots
from .admin_decision_slots import slot_summary
from .admin_decision_bound_effects import handle as _handle_control_decision_binding
from .approval_presentation import approval_summary
from .branch_presentation import branch_summary
from .admin_settings import _collect_tradable_resource_candidates
from .common import (
    _control_decision_max_uses,
    _control_decision_player_status_icon,
    _control_decision_usage_counts,
    _control_decision_uses_remaining,
    _current_move_number,
    _format_control_decision_condition,
    _format_decision_changes,
    _format_timestamp,
    _normalise_condition_entries,
    _normalise_condition_key,
    _normalise_country_resource_changes,
    _render_stored_text,
    _set_awaiting_input,
)


def _parse_resource_changes(text: str) -> Optional[Dict[str, Dict[str, int]]]:
    tokens = [segment.strip() for segment in re.split(r"[,\n]+", text) if segment.strip()]
    if not tokens:
        return {"resources": {}, "globals": {}}
    changes: Dict[str, Dict[str, int]] = {"resources": {}, "globals": {}}
    global_prefix = re.compile(r"^global[\s.-]+(.+)$", re.IGNORECASE)
    for token in tokens:
        if ":" not in token:
            return None
        name_part, value_part = token.split(":", 1)
        name_raw = name_part.strip()
        scope = "resources"
        match = global_prefix.match(name_raw)
        if match:
            scope = "globals"
            name_raw = match.group(1)
        name_token = _normalise_condition_key(name_raw)
        if not name_token:
            return None
        value_str = value_part.strip().replace(",", ".")
        try:
            value = int(float(value_str))
        except ValueError:
            return None
        changes[scope][name_token] = value
    return changes


def _war_admin_state(context) -> Dict[str, Any]:
    state = _admin_state(context)
    return state.setdefault("wars_state", {})


async def _render_wars_overview(
    query, translate: Translator, db: Database, message_prefix: str = ""
) -> None:
    wars = db.list_wars()
    active = [war for war in wars if war.get("ended_at") is None]
    ended = [war for war in wars if war.get("ended_at") is not None]
    current_move = int(db.snapshot()["global_variables"]["move_number"])
    lines = [translate("wars", "overview_title", default="<b>Wars</b>")]
    if message_prefix:
        lines.append(message_prefix)
    if active:
        lines.append(translate("wars", "active_heading", default="Active:"))
        for war in active:
            label, _ = _war_label_builder(war, translate)
            start = _format_timestamp(war.get("started_at"))
            suffix = f" ({start})" if start else ""
            timing = format_war_timing(war, current_move, translate)
            lines.append(f"{label}{suffix}{f' — {timing}' if timing else ''}")
    else:
        lines.append(translate("wars", "no_active", default="No active wars."))
    if ended:
        lines.append(translate("wars", "ended_heading", default="Ended:"))
        for war in ended[-5:]:
            label, _ = _war_label_builder(war, translate)
            end_time = _format_timestamp(war.get("ended_at"))
            suffix = f" ({end_time})" if end_time else ""
            lines.append(f"{label}{suffix}")
    await query.edit_message_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=wars_admin_keyboard(translate),
    )


def _war_label_builder(
    entry: Mapping[str, Any], translate: Optional[Translator] = None
) -> Tuple[str, str]:
    countries = entry.get("countries", []) if isinstance(entry, Mapping) else []
    versus = translate("wars", "versus", default="vs") if translate else "vs"
    label = f" {versus} ".join(campaign_text(country, translate) for country in countries) if countries else (
        translate("wars", "unknown", default="Unknown") if translate else "Unknown"
    )
    prefix = "🕊️" if entry.get("ended_at") else "⚔️"
    key = entry.get("key") or "|".join(sorted(countries))
    identifier = entry.get("id")
    return f"{prefix} {escape(str(identifier)) + ' · ' if identifier else ''}{escape(label)}", key


async def _show_active_war_list(
    query,
    context,
    db: Database,
    *,
    page: int,
    prefix: str,
    back_callback: str,
    prompt: str,
    translate: Translator,
) -> None:
    active_wars = [war for war in db.list_wars(include_inactive=False)]
    keyboard = _build_list_keyboard(
        context,
        active_wars,
        page,
        prefix=prefix,
        back_callback=back_callback,
        label_builder=lambda war: _war_label_builder(war, translate),
        empty_label=translate("wars", "no_active", default="No active wars."),
        token_prefix="w",
        translate=translate,
    )
    _set_awaiting_input(context, {"flow": "admin", "handler": "war_id_end"})
    hint = translate("wars", "end_id_hint", default="Or type a war ID, such as war 7.")
    await query.edit_message_text(f"{prompt}\n{hint}", parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def _admin_wars_start(
    query, params: List[str], context, db: Database, translate: Translator
) -> None:
    wars_state = _war_admin_state(context)
    wars_state["translator"] = translate
    prefix_first = "admin:wars:start:first"
    prefix_second = "admin:wars:start:second"
    prompt_first = translate("wars", "select_first", default="Choose the first belligerent:")
    prompt_second = translate(
        "wars", "select_second", default="Choose the opposing country:"
    )
    if not params:
        wars_state.clear()
        wars_state.update({"stage": "first", "page_first": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix=prefix_first,
            back_callback="admin:wars",
            prompt=prompt_first,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "first":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            wars_state["page_first"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix_first,
                back_callback="admin:wars",
                prompt=prompt_first,
                translate=translate,
            )
            return
        if len(params) > 2 and params[1] == "select":
            token = params[2]
            country_name = _resolve_keyboard_token(context, prefix_first, token)
            if not country_name:
                await query.answer(
                    translate("wars", "country_unavailable", default="Country unavailable"),
                    show_alert=True,
                )
                return
            wars_state["first"] = country_name
            wars_state["page_second"] = 0
            snapshot = db.snapshot()
            available = [
                entry
                for entry in _sorted_countries(snapshot)
                if entry.get("name") != country_name
            ]
            available.insert(0, {"name": NON_PLAYER_COUNTRY, "flag": "⚔️"})
            wars_state["available_second"] = available
            await _show_country_list(
                query,
                context,
                db,
                page=0,
                prefix=prefix_second,
                back_callback="admin:wars:start:first",
                prompt=prompt_second,
                translate=translate,
                countries_override=available,
            )
            return

    if stage == "second":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            wars_state["page_second"] = page
            available = wars_state.get("available_second")
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix_second,
                back_callback="admin:wars:start:first",
                prompt=prompt_second,
                translate=translate,
                countries_override=available,
            )
            return
        if len(params) > 2 and params[1] == "select":
            token = params[2]
            country_name = _resolve_keyboard_token(context, prefix_second, token)
            if not country_name:
                await query.answer(
                    translate("wars", "country_unavailable", default="Country unavailable"),
                    show_alert=True,
                )
                return
            wars_state["second"] = country_name
            first = wars_state.get("first")
            if not first:
                await query.answer()
                return
            prompt = translate(
                "wars",
                "confirm_start",
                default="Start war between {a} and {b}?",
                a=first,
                b=country_name,
            )
            decisions_label = translate(
                "wars",
                "include_decisions",
                default="Start and record current control decisions",
            )
            plain_label = translate(
                "wars",
                "without_decisions",
                default="Start without decision markers",
            )
            keyboard = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            text=decisions_label,
                            callback_data="admin:wars:start:confirm:decisions",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=plain_label,
                            callback_data="admin:wars:start:confirm:plain",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=translate("general", "back", default="⬅️ Back"),
                            callback_data="admin:wars:start:first",
                        )
                    ],
                ]
            )
            await query.edit_message_text(prompt, reply_markup=keyboard)
            return

    if stage == "confirm" and len(params) > 1:
        first = wars_state.get("first")
        second = wars_state.get("second")
        if not first or not second:
            await query.answer(
                translate("wars", "selection_missing", default="Selection missing."),
                show_alert=True,
            )
            return
        current_countries = db.snapshot().get("countries", {})
        if (first not in current_countries or
                (second != NON_PLAYER_COUNTRY and second not in current_countries) or
                first == second):
            await query.answer(translate("wars", "country_unavailable", default="Country unavailable"), show_alert=True)
            return
        include_decisions = params[1] == "decisions"
        try:
            DecisionWarService(db).start_war(
                first,
                second,
                actor_id=query.from_user.id if query and query.from_user else None,
                include_decisions=include_decisions,
            )
        except ValueError:
            await query.answer(translate("wars", "country_unavailable", default="Country unavailable"), show_alert=True)
            return
        wars_state.clear()
        await _render_wars_overview(
            query,
            translate,
            db,
            message_prefix=translate(
                "wars", "started_success", default="War started successfully."
            ),
        )
        return

    await query.answer()


async def _admin_wars_end(
    query, params: List[str], context, db: Database, translate: Translator
) -> None:
    wars_state = _war_admin_state(context)
    wars_state["translator"] = translate
    prefix = "admin:wars:end:list"
    prompt = translate("wars", "select_end", default="Select a war to end:")
    stage = params[0] if params else "list"
    tail = params[1:] if params else []
    if stage == "list":
        if tail and tail[0] == "page" and len(tail) > 1:
            try:
                page = int(tail[1])
            except ValueError:
                page = 0
            wars_state["page"] = page
            await _show_active_war_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix,
                back_callback="admin:wars",
                prompt=prompt,
                translate=translate,
            )
            return
        if tail and tail[0] == "select" and len(tail) > 1:
            token = tail[1]
        else:
            page = wars_state.get("page", 0)
            await _show_active_war_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix,
                back_callback="admin:wars",
                prompt=prompt,
                translate=translate,
            )
            return
    elif stage == "select" and tail:
        token = tail[0]
    else:
        token = None

    if token:
        war_key = _resolve_keyboard_token(context, prefix, token)
        if not war_key:
            await query.answer(
                translate("wars", "war_unavailable", default="War unavailable."),
                show_alert=True,
            )
            return
        _clear_awaiting_input(context)
        wars_state["selected_war"] = war_key
        war_entry = db.get_war_by_key(war_key)
        countries = war_entry.get("countries", []) if war_entry else []
        if len(countries) != 2 or war_entry.get("ended_at") is not None:
            await query.answer(
                translate("wars", "war_unavailable", default="War unavailable."),
                show_alert=True,
            )
            return
        prompt = translate(
            "wars",
            "confirm_end",
            default="End war between {a} and {b}?",
            a=countries[0],
            b=countries[1],
        )
        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=translate(
                            "wars",
                            "end_with_decisions",
                            default="End and record control decisions",
                        ),
                        callback_data=f"admin:wars:end:confirm:{war_key}:decisions",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate("wars", "end_plain", default="End without markers"),
                        callback_data=f"admin:wars:end:confirm:{war_key}:plain",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate("general", "back", default="⬅️ Back"),
                        callback_data="admin:wars:end:list",
                    )
                ],
            ]
        )
        timing = format_war_timing(war_entry, int(db.snapshot()["global_variables"]["move_number"]), translate)
        await query.edit_message_text(f"{prompt}\n{timing}" if timing else prompt, reply_markup=keyboard)
        return

    if params[0] == "confirm" and len(params) > 2:
        war_key = params[1]
        mode = params[2]
        if mode not in {"plain", "decisions"}:
            await query.answer(translate("wars", "war_unavailable", default="War unavailable."), show_alert=True)
            return
        war_entry = db.get_war_by_key(war_key)
        if not war_entry or war_entry.get("ended_at") is not None:
            await query.answer(
                translate("wars", "war_unavailable", default="War unavailable."),
                show_alert=True,
            )
            return
        ended = DecisionWarService(db).end_war(
            war_entry["countries"][0],
            war_entry["countries"][1],
            actor_id=query.from_user.id if query and query.from_user else None,
            reason="admin_panel",
            include_decisions=mode == "decisions",
            occurrence_id=war_key,
        )
        if ended is None:
            await query.answer(translate("wars", "war_unavailable", default="War unavailable."), show_alert=True)
            return
        _clear_awaiting_input(context)
        wars_state.clear()
        await _render_wars_overview(
            query,
            translate,
            db,
            message_prefix=translate(
                "wars", "ended_success", default="War ended successfully."
            ),
        )
        return

    await query.answer()


async def _apply_war_id_end(context, db: Database, value: str, message) -> None:
    translate = _admin_translator(context, message.from_user.id)
    if not re.fullmatch(r"war (0|[1-9][0-9]*)", value):
        await message.reply_text(translate("wars", "invalid_id", default="Enter a war ID such as war 7."))
        return
    war = next((entry for entry in db.list_wars(include_inactive=False)
                if entry.get("id") == value), None)
    if war is None:
        await message.reply_text(translate("wars", "war_unavailable", default="War unavailable."))
        return
    ended = DecisionWarService(db).end_war(
        *war["countries"], actor_id=message.from_user.id,
        reason="admin_panel", occurrence_id=war["key"])
    if ended is None:
        await message.reply_text(translate("wars", "war_unavailable", default="War unavailable."))
        return
    _clear_awaiting_input(context)
    await message.reply_text(translate("wars", "ended_success", default="War ended successfully.") + f" {ended['id']}")


async def _admin_wars(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    translate = _admin_translator(context, query.from_user.id if query else None)
    wars_state = _war_admin_state(context)
    wars_state["translator"] = translate
    if not params:
        _clear_awaiting_input(context)
        wars_state.clear()
        await _render_wars_overview(query, translate, db)
        return

    action = params[0]
    if action != "end":
        _clear_awaiting_input(context)
    if action == "help":
        await render_admin_help(query, translate, "wars", back_callback="admin:wars", context=context)
        return
    if action == "start":
        await _admin_wars_start(query, params[1:], context, db, translate)
        return
    if action == "end":
        await _admin_wars_end(query, params[1:], context, db, translate)
        return
    await query.answer()


async def _render_control_decision_list(
    context,
    state: Dict,
    db: Database,
    country: str,
    *,
    highlight: Optional[str] = None,
    query=None,
) -> None:
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    snapshot = db.snapshot()
    emoji_map = _resource_emojis(context)
    decisions = db.list_control_decisions(country)
    move_number = _current_move_number(snapshot)
    selection = snapshot.get("control_decision_choices", {}).get(country)
    usage_counts = _control_decision_usage_counts(snapshot, country, decisions)
    names = spirit_names(snapshot)
    selected_number: Optional[int] = None
    if selection and int(selection.get("move", 0)) == move_number:
        try:
            selected_number = int(selection.get("number"))
        except (TypeError, ValueError):
            selected_number = None

    lines: List[str] = []
    if decisions:
        for entry in decisions:
            number = entry.get("number")
            name = escape(campaign_text(str(entry.get("name", number)), translate))
            description = _render_stored_text(campaign_text(entry.get("description", ""), translate))
            status = translate(
                "control_decisions",
                "status_enabled" if entry.get("enabled", True) else "status_disabled",
                default="Enabled" if entry.get("enabled", True) else "Disabled",
            )
            status_line = translate(
                "control_decisions",
                "status_line",
                default="Status: {status}",
                status=escape(status),
            )
            remaining = _control_decision_uses_remaining(entry, usage_counts)
            if remaining is None:
                uses_text = translate(
                    "control_decisions",
                    "uses_unlimited",
                    default="Unlimited",
                )
                uses_line = translate(
                    "control_decisions",
                    "uses_line_unlimited",
                    default="Uses: {uses}",
                    uses=escape(uses_text),
                )
            else:
                try:
                    number_value = int(number)
                except (TypeError, ValueError):
                    number_value = None
                used_count = usage_counts.get(number_value, 0) if number_value is not None else 0
                max_uses = _control_decision_max_uses(entry)
                uses_line = translate(
                    "control_decisions",
                    "uses_line",
                    default="Uses: {used}/{max}",
                    used=used_count,
                    max=max_uses,
                )
            changes_text = escape(
                _format_decision_changes(
                    entry.get("resource_changes", {}),
                    entry.get("global_changes", {}),
                    _normalise_country_resource_changes(
                        entry.get("country_resource_changes")
                    ),
                    emoji_map,
                    translate,
                )
            )
            selected_flag = (
                f" {_control_decision_player_status_icon(translate, 'selected')}"
                if selected_number == number
                else ""
            )
            typed_text = render_effects_html(entry.get("effects", []), translate, names)
            branch_text = branch_summary(entry.get("player_branch"), db.get_player_language(
                query.from_user.id if query is not None else 0), translate,
                allow_country_bindings=bool(entry.get("target_slots")), spirit_names=names)
            approval_text = approval_summary(entry.get("approval_stages"), translate,
                                             allow_country_bindings=bool(entry.get("target_slots")),
                                             spirit_names=names)
            slot_text = slot_summary(entry.get("target_slots"), translate)
            delayed_text = render_effects_html(entry.get("resolution_effects") or [], translate, names)
            changes_line = f"\n<code>{changes_text}</code>" if not typed_text or any((
                entry.get("resource_changes"), entry.get("global_changes"),
                entry.get("country_resource_changes"),
            )) else ""
            if branch_text or approval_text or slot_text:
                changes_line = "\n<b>" + escape(translate(
                    "resolution", "immediate_heading", default="Immediate when consumed:")) + "</b>" + changes_line
            conditions = _normalise_condition_entries(entry.get("conditions"))
            condition_text = ", ".join(
                escape(_format_control_decision_condition(item, translate, names))
                for item in conditions
            )
            condition_line = (
                translate(
                    "control_decisions", "conditions_line",
                    default="Conditions: {conditions}", conditions=condition_text,
                ) if condition_text else ""
            )
            lines.append(
                (
                    f"<b>#{number}</b> {name}{selected_flag}\n{description}\n"
                    f"{status_line}\n{uses_line}{changes_line}"
                    + (f"\n{typed_text}" if typed_text else "")
                    + (f"\n{branch_text}" if branch_text else "")
                    + (f"\n{approval_text}" if approval_text else "")
                    + (f"\n{escape(slot_text)}" if slot_text else "")
                    + (f"\n{delayed_text}" if delayed_text else "")
                    + (f"\n{condition_line}" if condition_line else "")
                )
            )
    else:
        lines.append(
            translate(
                "control_decisions",
                "none_available",
                default="No control decisions configured for this country.",
            )
        )

    header = translate(
        "control_decisions",
        "admin_header",
        default="Control decisions for <b>{country}</b> (move {move}).",
        country=escape(campaign_text(country, translate)),
        move=move_number,
    )
    text = header
    if highlight:
        text += f"\n\n{highlight}"
    pages = [[]]
    for index, line in enumerate(lines):
        if pages[-1] and len(text) + sum(len(item[1]) + 2 for item in pages[-1]) + len(line) > 3600:
            pages.append([])
        pages[-1].append((index, line))
    page = max(0, min(state.get("decision_page", 0), len(pages) - 1))
    state["decision_page"] = page
    text += "\n\n" + "\n\n".join(line for _, line in pages[page])
    visible = [decisions[index] for index, _ in pages[page]] if decisions else []
    keyboard = control_decision_admin_keyboard(
        visible,
        back_callback="admin:panel:back",
        country_callback="admin:control_decisions:country:back",
        translate=translate,
    )
    if len(pages) > 1:
        keyboard = InlineKeyboardMarkup([
            _build_player_pagination_row("admin:control_decisions:list", page, len(pages), translate=translate),
            *keyboard.inline_keyboard,
        ])
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context.get("chat_id"),
            message_id=message_context.get("message_id"),
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _admin_control_decisions(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "control_decisions", key, default=default, **kwargs
    )

    # Reject obsolete selections before closing an input prompt or normalizing
    # the pending draft. Valid selections retain the existing editor behavior.
    if (len(params) > 1 and params[0] == "changes"
            and params[1] in {"resource_select", "global_select", "country_select", "country_resource_select"}
            and isinstance(state.get("pending_decision"), dict)):
        scope = params[1].removesuffix("_select")
        token = params[2] if len(params) > 2 else ""
        if not _resolve_keyboard_token(context, f"admin:control_decisions:changes:{scope}", token):
            await query.answer(tr("changes_target_missing", default="Selection expired."), show_alert=True)
            return
    if not params or params[0] != "help":
        _clear_awaiting_input(context)

    prompt = tr(
        "prompt_country_admin",
        default="Select a country to manage control decisions:",
    )

    if params and params[0] == "help":
        destination = params[1] if len(params) > 1 else "list"
        has_country = (
            state.get("flow") == "control_decisions" and bool(state.get("country"))
        )
        has_editor = isinstance(state.get("pending_decision"), Mapping)
        if not has_country or (destination in {"edit_menu", "editor", "branch", "approval", "slots"} and not has_editor):
            await query.answer(
                tr("country_missing", default="Country selection expired."),
                show_alert=True,
            )
            await _admin_control_decisions(query, [], context, config, db)
            return
        back_callback = (
            "admin:control_decisions:edit_menu"
            if destination == "edit_menu"
            else "admin:control_decisions:changes:editor"
            if destination == "editor"
            else "admin:control_decisions:branch:list"
            if destination == "branch"
            else "admin:control_decisions:approval:list"
            if destination == "approval"
            else "admin:control_decisions:slots:list"
            if destination == "slots"
            else "admin:control_decisions:list"
        )
        await render_admin_help(
            query,
            translate,
            "decision_branches" if destination == "branch" else
            "decision_approvals" if destination == "approval" else
            "decision_targets" if destination == "slots" else "control_decisions",
            back_callback=back_callback,
            context=context, field=destination,
        )
        return

    if not params or not params[0]:
        state.clear()
        state.update(
            {"flow": "control_decisions", "stage": "country", "country_page": 0}
        )
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:control_decisions:country",
            back_callback="admin:panel:back",
            prompt=prompt,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "country":
        state.setdefault("flow", "control_decisions")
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
                prefix="admin:control_decisions:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("pending_decision", None)
            state.pop("decision_edit", None)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:control_decisions:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:control_decisions:country", token
            )
            if not country_name:
                await query.answer(
                    tr(
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            state.pop("pending_decision", None)
            state.pop("decision_edit", None)
            state.update({"flow": "control_decisions", "stage": "list", "country": country_name, "decision_page": 0})
            await _render_control_decision_list(context, state, db, country_name, query=query)
            return
        return

    country = state.get("country")
    if not country:
        await query.answer(
            tr("country_missing", default="Country selection expired."), show_alert=True
        )
        state.clear()
        await _admin_control_decisions(query, [], context, config, db)
        return

    if stage in {"list", "discard"}:
        state.pop("delete_confirmation", None)
        state.pop("pending_decision", None)
        state.pop("decision_edit", None)
        if len(params) == 3 and params[1] == "page":
            try:
                state["decision_page"] = int(params[2])
            except ValueError:
                state["decision_page"] = 0
        await _render_control_decision_list(context, state, db, country, query=query)
        return

    if stage == "sp" and len(params) == 3:
        kind, operation = params[1:]
        if kind == "c" and operation in {"active", "inactive"}:
            target = ("decision_condition",)
        elif kind == "e" and operation in {"activate", "deactivate"}:
            target = ("decision_effect",)
        else:
            await query.answer(tr("selection_failed", default="Selection expired."), show_alert=True)
            return
        if not isinstance(state.get("pending_decision"), dict):
            await query.answer(tr("selection_failed", default="Selection expired."), show_alert=True)
            return
        await begin_spirit_authoring(query, context, db, target=target, operation=operation,
                                     back="admin:control_decisions:changes:editor")
        return

    if stage == "add":
        state.pop("decision_edit", None)
        number = db.next_control_decision_number(country)
        state["pending_decision"] = {"number": number}
        header = tr(
            "prompt_name",
            default="Enter a name for decision #{number}.",
            number=number,
        )
        state.update(
            {
                "input_header": header,
                "input_back_callback": "admin:control_decisions:country:back",
                "input_cancel_callback": editor_cancel(state),
                "flow": "control_decisions",
            }
        )
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "control_decision_name", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "edit" and len(params) > 1:
        try:
            number = int(params[1])
        except ValueError:
            number = None
        decisions = db.list_control_decisions(country)
        decision = next(
            (entry for entry in decisions if int(entry.get("number", -1)) == number),
            None,
        )
        if decision is None:
            await query.answer(
                tr("selection_failed", default="Decision not available."),
                show_alert=True,
            )
            return
        state["pending_decision"] = decision
        state["decision_edit"] = True
        state.pop("decision_change_scope", None)
        state.pop("decision_change_target", None)
        state.pop("decision_change_country", None)
        await render_decision_editor(context, state, query=query)
        return

    if stage in {"edit_menu", "field", "save"}:
        pending = state.get("pending_decision")
        if not state.get("decision_edit") or not isinstance(pending, dict):
            await query.answer(tr("edit_expired", default="Decision editor expired. Reopen Edit."), show_alert=True)
            return
        if stage == "edit_menu":
            await render_decision_editor(context, state, query=query)
            return
        if stage == "save":
            await _save_control_decision(context, state, db, query=query)
            return
        field = params[1] if len(params) == 2 else None
        if field == "enabled":
            pending["enabled"] = not pending.get("enabled", True)
            await render_decision_editor(context, state, query=query)
            return
        if field == "uses":
            await _prompt_control_decision_uses(context, state, query=query)
            return
        if field not in {"name", "description", "manual_action"}:
            await query.answer(tr("selection_failed", default="Selection expired."), show_alert=True)
            return
        header = tr("prompt_name_edit" if field == "name" else "prompt_description_edit",
                    default="Update {field} for decision #{number} (current: {name}).",
                    field=field, number=pending["number"],
                    name=escape(campaign_text(str(pending.get("name", "")), translate)[:200]),
                    description=escape(campaign_text(str(pending.get("description", "")), translate)[:300]))
        if field == "manual_action":
            header = translate("campaign_display", "prompt_manual")
        state.update(input_header=header, input_back_callback=editor_back(state),
                     input_cancel_callback="admin:control_decisions:discard")
        _set_awaiting_input(context, {"flow": "admin", "handler": f"control_decision_{field}",
                                      "input_type": "string"})
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "branch":
        await _handle_control_decision_branch(query, params[1:], context, db, state)
        return
    if stage == "approval":
        await _handle_control_decision_approval(query, params[1:], context, db, state)
        return
    if stage == "slots":
        await _handle_control_decision_slots(query, params[1:], context, db, state)
        return
    if stage == "binding":
        await _handle_control_decision_binding(query, params[1:], context, db, state)
        return

    if stage == "changes":
        action = params[1] if len(params) > 1 else "editor"
        pending = state.get("pending_decision")
        if not isinstance(pending, dict):
            await query.answer(tr("edit_expired", default="Decision editor expired. Reopen Edit."), show_alert=True)
            return
        pending.setdefault("resource_changes", {})
        pending.setdefault("global_changes", {})
        pending.setdefault("country_resource_changes", {})
        pending.setdefault("conditions", [])
        state["pending_decision"] = pending
        if action in {"editor", "back"}:
            await _render_control_decision_changes_editor(context, state, db, query=query)
            return
        if action == "conditions":
            header = translate(
                "control_decisions",
                "prompt_conditions",
                default=(
                    "Enter one condition per line; every condition must pass. Examples: "
                    "<code>happiness &gt;= 100</code>, "
                    "<code>global.tension &gt;= 3</code>, "
                    "<code>Germany.oil &lt; 10</code>, and "
                    "<code>at war with Germany</code>. Send <code>none</code> to clear. "
                    "Use Help in the Changes editor for the full grammar."
                ),
            )
            header += "\n" + translate(
                "admin_help", "tree_prompt",
                default="For AND/OR/NOT and typed predicates, send tree: followed by one JSON tree. See Help.",
            )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:control_decisions:changes:editor",
                    "input_cancel_callback": editor_cancel(state),
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "control_decision_conditions",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "exact":
            header = translate(
                "control_decisions", "prompt_exact",
                default=(
                    "Exact assignments, one per line: <code>set money=0</code> or "
                    "<code>set Country.money=0</code>. Send <code>none</code> to clear. "
                    "Colon entries remain deltas."
                ),
            )
            state.update({
                "input_header": header,
                "input_back_callback": "admin:control_decisions:changes:editor",
                "input_cancel_callback": editor_cancel(state),
            })
            _set_awaiting_input(context, {
                "flow": "admin", "handler": "control_decision_exact", "input_type": "string",
            })
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "resource":
            snapshot = db.snapshot()
            resources = sorted(_collect_tradable_resource_candidates(config, snapshot))
            await _render_control_decision_change_options(
                context,
                state,
                resources,
                scope="resource",
                back_callback="admin:control_decisions:changes:editor",
                query=query,
            )
            return
        if action == "global":
            snapshot = db.snapshot()
            globals_list = sorted(snapshot.get("global_variables", {}).keys())
            await _render_control_decision_change_options(
                context,
                state,
                globals_list,
                scope="global",
                back_callback="admin:control_decisions:changes:editor",
                query=query,
            )
            return
        if action == "country":
            snapshot = db.snapshot()
            countries = sorted(snapshot.get("countries", {}).keys())
            await _render_control_decision_change_options(
                context,
                state,
                countries,
                scope="country",
                back_callback="admin:control_decisions:changes:editor",
                query=query,
            )
            return
        if action in {"resource_select", "global_select"} and len(params) > 2:
            token = params[2]
            scope = "resource" if action == "resource_select" else "global"
            token_namespace = f"admin:control_decisions:changes:{scope}"
            target = _resolve_keyboard_token(context, token_namespace, token)
            if not target:
                await query.answer(
                    tr(
                        "changes_target_missing",
                        default="Selection expired.",
                    ),
                    show_alert=True,
                )
                return
            state["decision_change_scope"] = scope
            state["decision_change_target"] = target
            state["decision_change_country"] = None
            label = _decision_change_label(
                "global" if scope == "global" else "resource",
                target,
                _resource_emojis(context),
                translate,
            )
            highlight = translate(
                "control_decisions",
                "changes_selected_highlight",
                default="Selected {label}.",
                label=escape(label),
            )
            await _render_control_decision_changes_editor(
                context, state, db, query=query, highlight=highlight
            )
            return
        if action == "country_select" and len(params) > 2:
            token = params[2]
            scope = "country"
            token_namespace = f"admin:control_decisions:changes:{scope}"
            target_country = _resolve_keyboard_token(context, token_namespace, token)
            if not target_country:
                await query.answer(
                    tr(
                        "changes_target_missing",
                        default="Selection expired.",
                    ),
                    show_alert=True,
                )
                return
            state["decision_change_scope"] = "country_resource"
            state["decision_change_country"] = target_country
            state["decision_change_target"] = None
            snapshot = db.snapshot()
            resources = sorted(_collect_tradable_resource_candidates(config, snapshot))
            await _render_control_decision_change_options(
                context,
                state,
                resources,
                scope="country_resource",
                country=target_country,
                back_callback="admin:control_decisions:changes:country",
                query=query,
            )
            return
        if action == "country_resource_select" and len(params) > 2:
            token = params[2]
            scope = "country_resource"
            token_namespace = f"admin:control_decisions:changes:{scope}"
            target = _resolve_keyboard_token(context, token_namespace, token)
            if not target:
                await query.answer(
                    tr(
                        "changes_target_missing",
                        default="Selection expired.",
                    ),
                    show_alert=True,
                )
                return
            state["decision_change_scope"] = scope
            state["decision_change_target"] = target
            label = _decision_change_label(
                scope,
                target,
                _resource_emojis(context),
                translate,
                country=state.get("decision_change_country"),
            )
            highlight = translate(
                "control_decisions",
                "changes_selected_highlight",
                default="Selected {label}.",
                label=escape(label),
            )
            await _render_control_decision_changes_editor(
                context, state, db, query=query, highlight=highlight
            )
            return
        if action == "adjust" and len(params) > 2:
            delta_text = params[2]
            scope = state.get("decision_change_scope")
            target = state.get("decision_change_target")
            if scope not in {"resource", "global", "country_resource"} or not target:
                await query.answer(
                    tr(
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    ),
                    show_alert=True,
                )
                return
            try:
                delta_value = int(delta_text)
            except ValueError:
                await query.answer()
                return
            if scope == "country_resource":
                key = "country_resource_changes"
                target_country = state.get("decision_change_country")
                if not target_country:
                    await query.answer(
                        tr(
                            "changes_selection_required",
                            default="Select a resource, country resource, or global variable first.",
                        ),
                        show_alert=True,
                    )
                    return
                changes = pending.get(key, {}).get(target_country, {})
            else:
                key = "resource_changes" if scope == "resource" else "global_changes"
                changes = pending.get(key, {})
            current_value = int(changes.get(target, 0))
            new_value = current_value + delta_value
            if new_value == 0:
                changes.pop(target, None)
            else:
                changes[target] = new_value
            if scope == "country_resource":
                country_changes = pending.get(key, {})
                if changes:
                    country_changes[target_country] = changes
                else:
                    country_changes.pop(target_country, None)
                pending[key] = country_changes
            else:
                pending[key] = changes
            state["pending_decision"] = pending
            await _render_control_decision_changes_editor(context, state, db, query=query)
            return
        if action == "set":
            scope = state.get("decision_change_scope")
            target = state.get("decision_change_target")
            if scope not in {"resource", "global", "country_resource"} or not target:
                await query.answer(
                    tr(
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    ),
                    show_alert=True,
                )
                return
            if scope == "country_resource":
                key = "country_resource_changes"
                target_country = state.get("decision_change_country")
                if not target_country:
                    await query.answer(
                        tr(
                            "changes_selection_required",
                            default="Select a resource, country resource, or global variable first.",
                        ),
                        show_alert=True,
                    )
                    return
                changes = pending.get(key, {}).get(target_country, {})
            else:
                key = "resource_changes" if scope == "resource" else "global_changes"
                changes = pending.get(key, {})
            current_value = int(changes.get(target, 0))
            label = _decision_change_label(
                scope,
                target,
                _resource_emojis(context),
                translate,
                country=state.get("decision_change_country"),
            )
            header = translate(
                "control_decisions",
                "changes_set_prompt",
                default="Set the delta for {label} (current: {delta}).",
                label=escape(label),
                delta=_decision_change_delta_text(current_value),
            )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:control_decisions:changes:editor",
                    "input_cancel_callback": editor_cancel(state),
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "control_decision_change_value",
                    "input_type": "int",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "remove":
            scope = state.get("decision_change_scope")
            target = state.get("decision_change_target")
            if scope not in {"resource", "global", "country_resource"} or not target:
                await query.answer(
                    tr(
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    ),
                    show_alert=True,
                )
                return
            if scope == "country_resource":
                key = "country_resource_changes"
                target_country = state.get("decision_change_country")
                if not target_country:
                    await query.answer(
                        tr(
                            "changes_selection_required",
                            default="Select a resource, country resource, or global variable first.",
                        ),
                        show_alert=True,
                    )
                    return
                changes = pending.get(key, {}).get(target_country, {})
                changes.pop(target, None)
                country_changes = pending.get(key, {})
                if changes:
                    country_changes[target_country] = changes
                else:
                    country_changes.pop(target_country, None)
                pending[key] = country_changes
            else:
                key = "resource_changes" if scope == "resource" else "global_changes"
                changes = pending.get(key, {})
                changes.pop(target, None)
                pending[key] = changes
            state["pending_decision"] = pending
            await _render_control_decision_changes_editor(context, state, db, query=query)
            return
        if action == "text":
            header = state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_changes",
                    default="Enter changes for resources and global variables.",
                ),
            )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:control_decisions:changes:editor",
                    "input_cancel_callback": editor_cancel(state),
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "control_decision_changes",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "done":
            if state.get("decision_edit"):
                await render_decision_editor(context, state, query=query)
                return
            state.update({"flow": "control_decisions", "stage": "uses"})
            await _prompt_control_decision_uses(context, state, query=query)
            return
        await query.answer()
        return

    if stage == "toggle" and len(params) > 1:
        try:
            number = int(params[1])
        except ValueError:
            number = None
        decisions = db.list_control_decisions(country)
        decision = next(
            (entry for entry in decisions if int(entry.get("number", -1)) == number),
            None,
        )
        if decision is None:
            await query.answer(
                tr("selection_failed", default="Decision not available."),
                show_alert=True,
            )
            return
        updated = dict(decision)
        updated["enabled"] = not bool(decision.get("enabled", True))
        try:
            saved = db.upsert_control_decision(
                country, updated, expected_revision=decision.get("revision", 1)
            )
        except ValueError as exc:
            await query.answer(validation_text(state["translator"], error=exc), show_alert=True)
            return
        highlight = tr(
            "toggle_enabled" if saved.get("enabled", True) else "toggle_disabled",
            default=(
                "<i>Decision #{number} enabled.</i>"
                if saved.get("enabled", True)
                else "<i>Decision #{number} disabled.</i>"
            ),
            number=saved.get("number"),
        )
        state.update({"flow": "control_decisions", "stage": "list"})
        await _render_control_decision_list(
            context, state, db, country, highlight=highlight, query=query
        )
        return

    if stage == "delete_confirm" and len(params) == 2:
        confirmation = state.pop("delete_confirmation", None)
        if (not confirmation or confirmation["token"] != params[1]
                or confirmation["db"] is not db or confirmation["country"] != country):
            await query.answer(translate("control_decisions", "delete_stale"), show_alert=True)
            return
        result = DecisionWarService(db).delete_for_admin(
            country=country, expected=confirmation["definition"],
            actor_user_id=query.from_user.id, config=config)
        if result != "deleted":
            await query.answer(translate("control_decisions", "delete_stale"), show_alert=True)
            return
        await _render_control_decision_list(context, state, db, country,
            highlight=tr("deleted", default="<i>Decision #{number} removed.</i>",
                         number=confirmation["definition"]["number"]), query=query)
        return

    if stage == "delete" and len(params) == 2:
        decision = next((entry for entry in db.list_control_decisions(country)
                         if str(entry["number"]) == params[1]), None)
        if not decision:
            await query.answer(translate("control_decisions", "delete_stale"), show_alert=True)
            return
        token = uuid4().hex[:12]
        state["delete_confirmation"] = {"token": token, "db": db,
            "country": country, "definition": deepcopy(decision)}
        await query.edit_message_text(translate("control_decisions", "delete_confirmation",
            country=escape(campaign_text(country, translate)), number=decision["number"], name=escape(campaign_text(decision["name"], translate))),
            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(translate("control_decisions", "confirm_delete"),
                    callback_data=f"admin:control_decisions:delete_confirm:{token}")],
                [InlineKeyboardButton(translate("general", "back"),
                    callback_data="admin:control_decisions:list")]]))
        return

    await query.answer()


async def _apply_control_decision_name(
    context, db: Database, name_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    name = name_text.strip()
    if not name:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_name",
                    default="Enter a name for the decision.",
                ),
            ),
        )
        return

    pending = state.setdefault("pending_decision", {})
    pending["name"] = name
    if state.get("decision_edit"):
        await render_decision_editor(context, state)
        return
    description_header = translate(
        "control_decisions",
        "prompt_description",
        default="Enter a description for decision #{number}.",
        number=pending.get("number") or "?",
    )
    state.update(
        {
            "pending_decision": pending,
            "input_header": description_header,
            "input_back_callback": "admin:control_decisions:country:back",
            "input_cancel_callback": editor_cancel(state),
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "control_decision_description",
            "input_type": "string",
        },
    )
    await _display_input_prompt(context, state, description_header)


async def _apply_control_decision_description(
    context, db: Database, description_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    pending = state.setdefault("pending_decision", {})
    pending["description"] = ("" if state.get("decision_edit") and description_text.strip().casefold() == "none"
                              else description_text.strip())
    state["pending_decision"] = pending
    if state.get("decision_edit"):
        await render_decision_editor(context, state)
        return
    changes_header = translate(
        "control_decisions",
        "prompt_changes",
        default=(
            "Optional text input accepts local resource or global deltas separated by "
            "commas/new lines, for example <code>money:100</code>, "
            "<code>oil:-5</code>, <code>global.tension:2</code>. Use the button editor "
            "for cross-country changes."
        ),
    )
    state.update(
        {
            "input_header": changes_header,
            "input_back_callback": "admin:control_decisions:country:back",
            "input_cancel_callback": editor_cancel(state),
            "flow": "control_decisions",
            "stage": "changes",
            "decision_change_scope": None,
            "decision_change_target": None,
        }
    )
    pending.setdefault("resource_changes", {})
    pending.setdefault("global_changes", {})
    pending.setdefault("conditions", [])
    _clear_awaiting_input(context)
    await _render_control_decision_changes_editor(
        context, state, db, user_message=user_message
    )


def _decision_change_label(
    scope: str,
    name: str,
    emoji_map: Optional[Dict[str, str]],
    translate: Optional[Translator],
    *,
    country: Optional[str] = None,
) -> str:
    if scope == "global":
        return f"🌐 {name}"
    if scope == "country_resource":
        country_name = country or "?"
        resource_label = format_resource_label(name, emoji_map, translator=translate)
        return f"{campaign_text(country_name, translate)}: {resource_label}"
    return format_resource_label(name, emoji_map, translator=translate)


def _decision_change_delta_text(value: int) -> str:
    prefix = "+" if int(value) >= 0 else ""
    return f"{prefix}{int(value)}"


async def _render_control_decision_changes_editor(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    user_message=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if query is not None and getattr(query, "from_user", None):
            user_id = query.from_user.id
        elif user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    pending = state.get("pending_decision") or {}
    pending.setdefault("resource_changes", {})
    pending.setdefault("global_changes", {})
    pending.setdefault("country_resource_changes", {})
    pending.setdefault("conditions", [])
    emoji_map = _resource_emojis(context)
    resource_changes = pending.get("resource_changes", {})
    global_changes = pending.get("global_changes", {})
    country_resource_changes = _normalise_country_resource_changes(
        pending.get("country_resource_changes")
    )
    pending["country_resource_changes"] = country_resource_changes
    state["pending_decision"] = pending
    conditions = _normalise_condition_entries(pending.get("conditions"))
    number = pending.get("number") or "?"
    scope = state.get("decision_change_scope")
    target = state.get("decision_change_target")
    target_country = state.get("decision_change_country")
    selection_line = None
    if scope and target:
        if scope == "country_resource":
            changes = country_resource_changes.get(target_country or "", {})
        else:
            changes = resource_changes if scope == "resource" else global_changes
        current_value = int(changes.get(target, 0))
        label = _decision_change_label(
            scope, target, emoji_map, translate, country=target_country
        )
        selection_line = translate(
            "control_decisions",
            "changes_selected",
            default="Selected: {label} ({delta}).",
            label=escape(label),
            delta=_decision_change_delta_text(current_value),
        )
    header = translate(
        "control_decisions",
        "changes_editor_header",
        default="Edit changes for decision #{number}.",
        number=number,
    )
    instructions = translate(
        "control_decisions",
        "changes_editor_instructions",
        default=(
            "Use the buttons (recommended) to select a local resource, country resource, "
            "or global variable, then adjust its delta."
        ),
    )
    changes_text = _format_decision_changes(
        resource_changes,
        global_changes,
        country_resource_changes,
        emoji_map,
        translate,
    )
    names = spirit_names(db.snapshot())
    exact_text = render_effects_html(pending.get("effects", []), translate, names)
    branch_text = branch_summary(pending.get("player_branch"), db.get_player_language(
        query.from_user.id if query is not None else user_message.from_user.id
        if user_message is not None and getattr(user_message, "from_user", None) else 0), translate,
        allow_country_bindings=bool(pending.get("target_slots")), spirit_names=names)
    approval_text = approval_summary(pending.get("approval_stages"), translate,
                                     allow_country_bindings=bool(pending.get("target_slots")),
                                     spirit_names=names)
    slot_text = slot_summary(pending.get("target_slots"), translate)
    delayed_text = render_effects_html(pending.get("resolution_effects") or [], translate, names)
    has_legacy_changes = bool(resource_changes or global_changes or country_resource_changes)
    if conditions:
        condition_labels = [
            _format_control_decision_condition(condition, translate, names)
            for condition in conditions
        ]
        conditions_summary = ", ".join(escape(condition) for condition in condition_labels)
    else:
        conditions_summary = translate(
            "control_decisions",
            "conditions_none",
            default="None",
        )
    conditions_line = translate(
        "control_decisions",
        "conditions_line",
        default="Conditions: {conditions}",
        conditions=conditions_summary,
    )
    lines = [header]
    if highlight:
        lines.extend(["", highlight])
    if selection_line:
        lines.extend(["", selection_line])
    lines.extend(["", instructions])
    if branch_text or approval_text or slot_text:
        lines.extend(["", "<b>" + escape(translate(
            "resolution", "immediate_heading", default="Immediate when consumed:")) + "</b>"])
    if has_legacy_changes or not exact_text:
        lines.extend(["", f"<code>{escape(changes_text)}</code>"])
    if exact_text:
        lines.extend(["", exact_text])
    if branch_text:
        lines.extend(["", branch_text])
    if slot_text:
        lines.extend(["", escape(slot_text)])
    if delayed_text:
        lines.extend(["", delayed_text])
    if approval_text:
        lines.extend(["", approval_text])
    lines.extend(["", conditions_line])
    text = "\n".join(lines)
    keyboard = control_decision_changes_editor_keyboard(
        has_selection=bool(scope and target),
        translate=translate,
        back_callback=editor_back(state) if state.get("decision_edit") else "admin:control_decisions:country:back",
        show_configuration=not state.get("decision_edit"),
    )
    spirit_rows = [
        [InlineKeyboardButton(translate("spirits", "require_active"),
                              callback_data="admin:control_decisions:sp:c:active"),
         InlineKeyboardButton(translate("spirits", "require_inactive"),
                              callback_data="admin:control_decisions:sp:c:inactive")],
        [InlineKeyboardButton(translate("spirits", "effect_activate"),
                              callback_data="admin:control_decisions:sp:e:activate"),
         InlineKeyboardButton(translate("spirits", "effect_deactivate"),
                              callback_data="admin:control_decisions:sp:e:deactivate")],
    ]
    keyboard = InlineKeyboardMarkup([*keyboard.inline_keyboard[:-1], *spirit_rows,
                                     keyboard.inline_keyboard[-1]])
    from .condition_editor import bounded_page
    text, keyboard = bounded_page(context, state, text, keyboard)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return
    if user_message is not None:
        message = await user_message.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        state["message_context"] = {
            "chat_id": message.chat_id,
            "message_id": message.message_id,
        }


async def _render_control_decision_change_options(
    context,
    state: Dict,
    options: Iterable[str],
    *,
    scope: str,
    back_callback: str,
    country: Optional[str] = None,
    query=None,
) -> None:
    translate = state.get("translator") or _admin_translator(
        context, query.from_user.id if query else None
    )
    state["translator"] = translate
    emoji_map = _resource_emojis(context)
    pending = state.get("pending_decision") or {}
    resource_changes = pending.get("resource_changes", {})
    global_changes = pending.get("global_changes", {})
    country_resource_changes = _normalise_country_resource_changes(
        pending.get("country_resource_changes")
    )
    if scope == "resource":
        changes = resource_changes
    elif scope == "global":
        changes = global_changes
    elif scope == "country_resource":
        changes = country_resource_changes.get(country or "", {})
    else:
        changes = {}
    namespace = f"admin:control_decisions:changes:{scope}"
    _reset_keyboard_tokens(state, namespace)
    option_entries: List[Tuple[str, str]] = []
    for name in options:
        if not name:
            continue
        token = _register_keyboard_token(state, namespace, name, prefix="d")
        if scope == "country":
            label = str(name)
        else:
            label = _decision_change_label(
                scope, name, emoji_map, translate, country=country
            )
        delta = changes.get(name)
        if delta is not None:
            label = f"{label} ({_decision_change_delta_text(int(delta))})"
        if (
            (
                scope == "country"
                and state.get("decision_change_country") == name
            )
            or (
                state.get("decision_change_scope") == scope
                and state.get("decision_change_target") == name
                and (scope != "country_resource" or state.get("decision_change_country") == country)
            )
        ):
            label = f"✅ {label}"
        callback_data = f"admin:control_decisions:changes:{scope}_select:{token}"
        option_entries.append((label, callback_data))
    keyboard = control_decision_change_options_keyboard(
        option_entries, back_callback=back_callback, translate=translate
    )
    if scope == "country":
        prompt_key = "changes_select_country_prompt"
        prompt_default = "Select a country to edit."
        text = translate("control_decisions", prompt_key, default=prompt_default)
    elif scope == "country_resource":
        country_label = escape(campaign_text(country or "?", translate))
        text = translate(
            "control_decisions",
            "changes_select_country_resource_prompt",
            default="Select a resource for {country}.",
            country=country_label,
        )
    else:
        text = translate(
            "control_decisions",
            "changes_select_prompt",
            default="Select a {scope} to edit.",
            scope="resource" if scope == "resource" else "global variable",
        )
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _apply_control_decision_change_value(
    context,
    db: Database,
    value: int,
    user_message=None,
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(
        context, user_message.from_user.id if user_message else None
    )
    state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    scope = state.get("decision_change_scope")
    target = state.get("decision_change_target")
    if scope not in {"resource", "global", "country_resource"} or not target:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "changes_selection_required",
                    default="Select a resource, country resource, or global variable first.",
                )
            )
        _clear_awaiting_input(context)
        await _render_control_decision_changes_editor(
            context, state, db, user_message=user_message
        )
        return
    pending = state.get("pending_decision") or {}
    if scope == "country_resource":
        key = "country_resource_changes"
        target_country = state.get("decision_change_country")
        if not target_country:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "control_decisions",
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    )
                )
            _clear_awaiting_input(context)
            await _render_control_decision_changes_editor(
                context, state, db, user_message=user_message
            )
            return
        country_changes = pending.setdefault(key, {})
        changes = country_changes.setdefault(target_country, {})
        if value == 0:
            changes.pop(target, None)
        else:
            changes[target] = int(value)
        if changes:
            country_changes[target_country] = changes
        else:
            country_changes.pop(target_country, None)
        pending[key] = country_changes
    else:
        key = "resource_changes" if scope == "resource" else "global_changes"
        changes = pending.setdefault(key, {})
        if value == 0:
            changes.pop(target, None)
        else:
            changes[target] = int(value)
        pending[key] = changes
    state["pending_decision"] = pending
    _clear_awaiting_input(context)
    await _render_control_decision_changes_editor(
        context, state, db, user_message=user_message
    )


async def _apply_control_decision_changes(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if (state.get("flow") != "control_decisions"
            or not isinstance(state.get("pending_decision"), dict)):
        _clear_awaiting_input(context)
        return
    pending = state["pending_decision"]
    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "country_missing",
                    default="Country selection expired.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    parsed = _parse_resource_changes(value_text.strip())
    if parsed is None:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "changes_invalid",
                    default=(
                        "Use the format <code>resource:amount</code> or "
                        "<code>global.variable:amount</code> separated by commas or new lines."
                    ),
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_changes",
                    default="Enter changes for resources and global variables.",
                ),
            ),
        )
        return

    pending["resource_changes"] = parsed.get("resources", {})
    pending["global_changes"] = parsed.get("globals", {})
    number = pending.get("number") or db.next_control_decision_number(country)
    pending["number"] = number
    pending.setdefault("max_uses", 1)
    pending.setdefault("enabled", True)
    state["pending_decision"] = pending
    state.update({"flow": "control_decisions", "stage": "uses"})
    _clear_awaiting_input(context)
    await _prompt_control_decision_uses(
        context, state, query=None, user_message=user_message
    )


async def _apply_control_decision_conditions(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if (state.get("flow") != "control_decisions"
            or not isinstance(state.get("pending_decision"), dict)):
        _clear_awaiting_input(context)
        return
    pending = state["pending_decision"]
    try:
        conditions = parse_conditions(value_text)
    except ValueError:
        if user_message is not None:
            await user_message.reply_text(escape(validation_text(state["translator"], "conditions")), parse_mode=ParseMode.HTML)
        await _display_input_prompt(context, state, state.get("input_header", "Conditions"))
        return
    pending["conditions"] = conditions
    state["pending_decision"] = pending
    _clear_awaiting_input(context)
    await _render_control_decision_changes_editor(
        context, state, db, user_message=user_message
    )


async def _apply_control_decision_exact(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    if state.get("flow") != "control_decisions" or not state.get("pending_decision"):
        _clear_awaiting_input(context)
        return
    try:
        effects = parse_assignments(value_text)
    except ValueError:
        if user_message is not None:
            await user_message.reply_text(escape(validation_text(state["translator"], "exact")), parse_mode=ParseMode.HTML)
        await _display_input_prompt(
            context, state, state.get("input_header", "Exact assignments")
        )
        return
    state["pending_decision"]["effects"] = effects
    _clear_awaiting_input(context)
    await _render_control_decision_changes_editor(
        context, state, db, user_message=user_message
    )


async def _apply_control_decision_uses(
    context, db: Database, value: int, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    if value < 0:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "uses_invalid",
                    default="Please provide a non-negative integer.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_uses",
                    default=(
                        "How many uses should this decision have? "
                        "(current: {uses}, 0 for unlimited)"
                    ),
                    uses=(state.get("pending_decision") or {}).get("max_uses", 1),
                ),
            ),
        )
        return
    pending = state.get("pending_decision") or {}
    pending["max_uses"] = int(value)
    pending.setdefault("enabled", True)
    state["pending_decision"] = pending
    if state.get("decision_edit"):
        await render_decision_editor(context, state)
        return
    await _save_control_decision(context, state, db, user_message=user_message)


async def _save_control_decision(context, state, db, *, query=None, user_message=None) -> None:
    translate = state["translator"]
    pending = state["pending_decision"]
    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "country_missing",
                    default="Country selection expired.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return
    try:
        saved = db.upsert_control_decision(
            country, pending, expected_revision=pending.get("revision", 0)
        )
    except ValueError as exc:
        if query is not None:
            await query.answer(validation_text(state["translator"], error=exc), show_alert=True)
        elif user_message is not None:
            await user_message.reply_text(escape(validation_text(state["translator"], error=exc)), parse_mode=ParseMode.HTML)
        return
    highlight = translate(
        "control_decisions",
        "saved",
        default="<i>Decision #{number} saved.</i>",
        number=saved.get("number"),
    )
    state.update({"flow": "control_decisions", "stage": "list"})
    state.pop("pending_decision", None)
    state.pop("decision_edit", None)
    _clear_awaiting_input(context)
    await _render_control_decision_list(
        context, state, db, country, highlight=highlight, query=query
    )


async def _prompt_control_decision_uses(
    context,
    state: Dict,
    *,
    query=None,
    user_message=None,
) -> None:
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if query is not None and getattr(query, "from_user", None):
            user_id = query.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    pending = state.get("pending_decision") or {}
    if "max_uses" not in pending:
        pending["max_uses"] = 1
    if "enabled" not in pending:
        pending["enabled"] = True
    state["pending_decision"] = pending
    current_uses = pending.get("max_uses", 1)
    header = translate(
        "control_decisions",
        "prompt_uses",
        default=(
            "How many uses should decision #{number} have? "
            "(current: {uses}, 0 for unlimited)"
        ),
        number=pending.get("number") or "?",
        uses=current_uses,
    )
    state.update(
        {
            "input_header": header,
            "input_back_callback": editor_back(state),
            "input_cancel_callback": editor_cancel(state),
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "control_decision_uses",
            "input_type": "int",
        },
    )
    if query is not None:
        await _display_input_prompt(context, state, header, query=query)
        return
    await _display_input_prompt(context, state, header, user_message=user_message)


async def _apply_control_decision_manual_action(context, db, text, message):
    from ..domain.manual_actions import parse_manual_action
    state = _admin_state(context)
    if state.get("flow") != "control_decisions" or not isinstance(state.get("pending_decision"), dict):
        _clear_awaiting_input(context)
        return
    translate = state["translator"]
    try:
        manual = parse_manual_action(text)
    except ValueError:
        await message.reply_text(translate("campaign_display", "invalid_manual"))
        return
    # Upsert merges omitted fields with the persisted definition; an explicit
    # empty value is needed to remove existing instructions when saving.
    state["pending_decision"]["manual_action"] = manual
    await render_decision_editor(context, state)
