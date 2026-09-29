"""Admin move progression and its Telegram broadcasts."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..application import MoveService
from ..application.resolutions import ResolutionService
from ..application.moves import StaleMoveError
from ..config import BotConfig, resource_caps_to_dict
from ..database import Database
from ..keyboards import main_menu
from ..logging_utils import get_game_logger, log_game_event, system_actor
from . import trades as trade_workflow
from .admin_entities import _resource_emojis
from .admin_primitives import render_effects_text, spirit_names
from .auth import is_admin, is_sysadmin
from .common import (
    _broadcast_to_all_players,
    _current_move_number,
    _format_decision_changes,
    _normalise_country_resource_changes,
    format_war_status_lines as _format_war_status_lines,
    get_translator as _get_translator,
    welcome_intro_text as _welcome_intro_text,
)


logger = logging.getLogger(__name__)
game_logger = get_game_logger()


async def _admin_next_move(query, params, context, config: BotConfig, db: Database) -> None:
    try:
        expected_move = int(params[0]) if len(params) == 1 else None
    except ValueError:
        expected_move = None
    if expected_move is None:
        translate = _get_translator(context, query.from_user.id)
        await query.answer(translate("admin", "next_move_stale", default="This move has already advanced. Open Admin Panel again."), show_alert=True)
        return
    try:
        await perform_next_move(context, config, db, expected_move=expected_move)
    except StaleMoveError:
        translate = _get_translator(context, query.from_user.id)
        await query.answer(translate("admin", "next_move_stale", default="This move has already advanced. Open Admin Panel again."), show_alert=True)
        return
    message = query.message
    chat_id = message.chat_id if message else query.from_user.id
    translate = _get_translator(context, query.from_user.id)
    sysadmin_user = is_sysadmin(query.from_user.id, config, db)
    try:
        if message:
            await message.delete()
    except Exception:
        pass
    await context.bot.send_message(
        chat_id=chat_id,
        text=translate(
            "admin",
            "next_move_executed",
            default="Next move executed for all countries.",
        ),
    )
    await context.bot.send_message(
        chat_id=chat_id,
        text=_welcome_intro_text(translate),
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu(
            is_admin(query.from_user.id, config, db),
            translate,
            is_sysadmin=sysadmin_user,
        ),
    )


async def perform_next_move(context, config: BotConfig, db: Database, *, expected_move: int) -> None:
    timestamp = time.time()
    actor = system_actor("next_move")
    tracked_resources = {"money", "divisions", "ships"}

    applied_decisions: Dict[str, Dict[str, Any]] = {}
    failed_decisions: Dict[str, Dict[str, Any]] = {}

    caps = resource_caps_to_dict(config.resource_caps)
    move_result = MoveService(db).progress(caps=caps, expected_move=expected_move)
    applied_decisions = move_result.applied_decisions
    failed_decisions = move_result.failed_decisions

    final_snapshot = move_result.state
    resolution_service = ResolutionService(db, config=config)
    for resolution_id in move_result.created_resolution_ids:
        view = resolution_service.view(resolution_id)
        if not view:
            continue
        for actor_id in view["eligible_actor_ids"]:
            translator = _get_translator(context, actor_id)
            try:
                await context.bot.send_message(
                    chat_id=actor_id,
                    text=(translator("resolution", "notification",
                                     default="A player choice for {country} is available in move {move}.",
                                     country=view["source"]["country"], move=view["available_move"])
                          if view["stage"]["kind"] == "choice" else
                          translator("resolution", "stage_notification",
                                     default="An approval for {country} is ready in move {move}.",
                                     country=view["source"]["country"], move=view["available_move"])),
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                        text=translator("resolution", "open_button", default="Open choice"),
                        callback_data=f"r:v:{resolution_id}")]]),
                )
            except Exception as exc:
                logger.warning("Failed to notify player-choice responder %s: %s", actor_id, exc)
    for name, info in final_snapshot.get("countries", {}).items():
        resources = info.get("resources", {}) if isinstance(info, dict) else {}
        after_values = {key: int(resources.get(key, 0)) for key in tracked_resources}
        before_values = move_result.before_resources.get(name, {key: 0 for key in tracked_resources})
        metadata = {"handler": "perform_next_move"}
        if name in applied_decisions:
            metadata["applied_decision"] = applied_decisions[name]
        if failed_decisions.get(name, {}).get("reason") in {"invalid_branch", "trigger_scheduling_unavailable"}:
            metadata["failed_decision"] = failed_decisions[name]
        if before_values != after_values or name in applied_decisions or "failed_decision" in metadata:
            log_game_event(
                "next_move_production",
                actor=actor,
                target_country=name,
                resources_before=before_values,
                resources_after=after_values,
                metadata=metadata,
                timestamp=timestamp,
                logger=game_logger,
            )

    countries = final_snapshot.get("countries", {}) if isinstance(final_snapshot, dict) else {}
    resource_emojis = _resource_emojis(context)
    move_number = max(1, _current_move_number(final_snapshot) - 1)

    async def send_move_decisions(player_id: int) -> None:
        translator = _get_translator(context, player_id)
        header = translator(
            "move_broadcast",
            "header",
            default="Move {move} control decisions:",
            move=move_number,
        )
        lines = [header]
        for country_name in sorted(countries.keys()):
            info = countries.get(country_name, {}) if isinstance(countries, dict) else {}
            flag = info.get("flag", "🏳️") if isinstance(info, dict) else "🏳️"
            country_label = f"{flag} {country_name}".strip()
            failed_decision = failed_decisions.get(country_name)
            decision = applied_decisions.get(country_name)
            if failed_decision:
                if failed_decision.get("reason") == "invalid_branch":
                    if failed_decision.get("approval_definition"):
                        line = translator(
                            "move_broadcast", "decision_approval_invalid",
                            default="Country ({country}) could not consume its Control Decision because an approval is misconfigured; contact an Admin.",
                            country=country_label,
                        )
                    else:
                        line = translator(
                            "move_broadcast", "decision_branch_invalid",
                            default="Country ({country}) could not consume its Control Decision because the player choice is misconfigured; contact an Admin.",
                            country=country_label,
                        )
                elif failed_decision.get("reason") == "trigger_scheduling_unavailable":
                    line = translator(
                        "move_broadcast", "decision_trigger_unavailable",
                        default="Country ({country}) could not consume its Control Decision because delayed follow-ups cannot be saved; contact an Admin.",
                        country=country_label,
                    )
                else:
                    line = translator(
                        "move_broadcast",
                        "control_decision_failed",
                        default=(
                            "Country ({country}) control decision failed due to unmet foreign conditions"
                        ),
                        country=country_label,
                    )
                lines.append(line)
                continue
            if not decision:
                line = translator(
                    "move_broadcast",
                    "no_decision",
                    default="Country ({country}) didn't perform any control decision this move",
                    country=country_label,
                )
                lines.append(line)
                continue
            decision_number = decision.get("number")
            decision_name = decision.get("name") or ""
            resource_changes = decision.get("resource_changes", {})
            global_changes = decision.get("global_changes", {})
            country_changes = _normalise_country_resource_changes(
                decision.get("country_resource_changes")
            )
            changes = (
                _format_decision_changes(
                    resource_changes, global_changes, country_changes,
                    resource_emojis, translator,
                )
                if resource_changes or global_changes or country_changes
                else ""
            )
            typed_changes = render_effects_text(decision.get("effects") or [], translator,
                                                spirit_names(db.snapshot()))
            changes = ", ".join(part for part in (changes, typed_changes) if part) or _format_decision_changes(
                {}, {}, {}, resource_emojis, translator,
            )
            decision_label = f"#{decision_number}" if decision_number is not None else "#?"
            name_suffix = f" {decision_name}".rstrip()
            if decision.get("approval_pending") and not decision.get("choice_pending"):
                lines.append(translator(
                    "move_broadcast", "decision_approval_consumed",
                    default="Country ({country}) consumed decision {decision}: immediate changes {changes}; approval stages available next move.",
                    country=country_label, decision=f"{decision_label}{name_suffix}",
                    changes=changes,
                ).strip())
            elif decision.get("branch_pending"):
                lines.append(translator(
                    "move_broadcast", "decision_branch_consumed",
                    default="Country ({country}) consumed decision {decision}: immediate changes {changes}; player choice available next move.",
                    country=country_label, decision=f"{decision_label}{name_suffix}",
                    changes=changes,
                ).strip())
            else:
                lines.append(
                    translator(
                        "move_broadcast",
                        "decision_selected",
                        default=(
                            "Country ({country}) selected decision "
                            "{decision}: {changes}"
                        ),
                        country=country_label,
                        decision=f"{decision_label}{name_suffix}",
                        changes=changes,
                    ).strip()
                )
        await context.bot.send_message(chat_id=player_id, text="\n".join(lines))

    await _broadcast_to_all_players(
        context,
        db,
        send_move_decisions,
        label="move decisions",
    )

    war_entries = (
        list(final_snapshot.get("wars", {}).values())
        if isinstance(final_snapshot, dict)
        else []
    )
    if war_entries:
        async def send_war_status(player_id: int) -> None:
            translator = _get_translator(context, player_id)
            war_lines = _format_war_status_lines(
                war_entries, countries, translator,
                current_move=int(final_snapshot["global_variables"]["move_number"]),
            )
            if not war_lines:
                return
            war_heading = translator(
                "country_view", "wars_heading", default="⚔️ War status"
            )
            await context.bot.send_message(
                chat_id=player_id,
                text="\n".join([war_heading, *war_lines]),
            )

        await _broadcast_to_all_players(
            context,
            db,
            send_war_status,
            label="war status",
        )

    await trade_workflow.broadcast_standard_trades(context, db, final_snapshot)
