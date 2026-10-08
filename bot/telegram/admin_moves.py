"""Admin move progression and its Telegram broadcasts."""
from __future__ import annotations

from html import escape
import logging
import time
from uuid import uuid4
from typing import Any, Dict

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..application import MoveService
from ..application.resolutions import ResolutionService
from ..application.moves import StaleMoveError
from ..domain.resolutions import localized
from .admin_common import _admin_state
from ..config import BotConfig, resource_caps_to_dict
from ..database import Database
from ..keyboards import main_menu
from ..logging_utils import get_game_logger, log_game_event, system_actor
from . import trades as trade_workflow
from .admin_entities import _resource_emojis
from ..player_presentation import country_label, decision_effects_html, manual_action_html, decision_followups_html
from .branch_presentation import branch_summary, target_summary
from .approval_presentation import approval_summary
from .common import send_html_pages
from .auth import is_admin, is_sysadmin
from .common import (
    _broadcast_to_all_players,
    _current_move_number,
    format_war_status_lines as _format_war_status_lines,
    get_translator as _get_translator,
    welcome_intro_text as _welcome_intro_text,
)


logger = logging.getLogger(__name__)
game_logger = get_game_logger()


async def _admin_next_move(query, params, context, config: BotConfig, db: Database) -> None:
    translate = _get_translator(context, query.from_user.id)
    confirming = len(params) == 3 and params[0] == "confirm"
    move_text = params[1] if confirming else params[0] if len(params) == 1 else ""
    expected_move = int(move_text) if move_text.isdigit() else None
    snapshot = db.snapshot()
    if expected_move is None or expected_move != _current_move_number(snapshot):
        await query.answer(translate("admin", "next_move_stale", default="This move has already advanced. Open Admin Panel again."), show_alert=True)
        return
    if not (is_admin(query.from_user.id, config, db) or is_sysadmin(query.from_user.id, config, db)):
        await query.answer(translate("admin_panel", "not_admin"), show_alert=True)
        return
    state = _admin_state(context)
    if not confirming:
        token = uuid4().hex[:12]
        state["move_confirmation"] = {"token": token, "db": db, "move": expected_move}
        countries = snapshot.get("countries", {})
        choices = snapshot.get("control_decision_choices", {})
        selected = sum(1 for name in countries if choices.get(name, {}).get("move") == expected_move)
        pending = [record for record in snapshot.get("resolutions", {}).values()
                   if record.get("status") == "pending"]
        counts = {kind: sum(record["stages"][record["current_stage"]]["kind"] == kind
                            for record in pending)
                  for kind in ("choice", "country_approval", "admin_approval")}
        occurrences = sum(record.get("status") == "pending"
                          for record in snapshot.get("trigger_occurrences", {}).values())
        await query.edit_message_text(translate("admin", "next_move_confirmation",
            move=expected_move, next_move=expected_move + 1, selected=selected,
            unselected=len(countries) - selected, choices=counts["choice"],
            approvals=counts["country_approval"] + counts["admin_approval"],
            occurrences=occurrences), parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(translate("admin", "confirm_next_move"),
                    callback_data=f"admin:next_move:confirm:{expected_move}:{token}")],
                [InlineKeyboardButton(translate("general", "back"), callback_data="admin:panel")]]))
        return
    confirmation = state.pop("move_confirmation", None)
    if (not confirmation or confirmation["token"] != params[2]
            or confirmation["db"] is not db or confirmation["move"] != expected_move):
        await query.answer(translate("admin", "next_move_stale"), show_alert=True)
        return
    try:
        await perform_next_move(context, config, db, expected_move=expected_move,
                                actor_user_id=query.from_user.id)
    except PermissionError:
        await query.answer(translate("admin_panel", "not_admin"), show_alert=True)
        return
    except StaleMoveError:
        await query.answer(translate("admin", "next_move_stale"), show_alert=True)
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


async def perform_next_move(context, config: BotConfig, db: Database, *, expected_move: int,
                            actor_user_id: int | None = None) -> None:
    timestamp = time.time()
    actor = system_actor("next_move")
    tracked_resources = {"money", "divisions", "ships"}

    applied_decisions: Dict[str, Dict[str, Any]] = {}
    failed_decisions: Dict[str, Dict[str, Any]] = {}

    caps = resource_caps_to_dict(config.resource_caps)
    move_result = MoveService(db).progress(caps=caps, expected_move=expected_move,
                                           actor_user_id=actor_user_id, config=config)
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
                                     country=country_label(view["source"]["country"], final_snapshot, translator), move=view["available_move"])
                          if view["stage"]["kind"] == "choice" else
                          translator("resolution", "stage_notification",
                                     default="An approval for {country} is ready in move {move}.",
                                     country=country_label(view["source"]["country"], final_snapshot, translator), move=view["available_move"])),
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
            country_display = country_label(country_name, final_snapshot, translator)
            failed_decision = failed_decisions.get(country_name)
            decision = applied_decisions.get(country_name)
            if failed_decision:
                if failed_decision.get("reason") == "invalid_branch":
                    if failed_decision.get("approval_definition"):
                        line = translator(
                            "move_broadcast", "decision_approval_invalid",
                            default="Country ({country}) could not consume its Control Decision because an approval is misconfigured; contact an Admin.",
                            country=escape(country_display),
                        )
                    else:
                        line = translator(
                            "move_broadcast", "decision_branch_invalid",
                            default="Country ({country}) could not consume its Control Decision because the player choice is misconfigured; contact an Admin.",
                            country=escape(country_display),
                        )
                elif failed_decision.get("reason") == "trigger_scheduling_unavailable":
                    line = translator(
                        "move_broadcast", "decision_trigger_unavailable",
                        default="Country ({country}) could not consume its Control Decision because delayed follow-ups cannot be saved; contact an Admin.",
                        country=escape(country_display),
                    )
                else:
                    line = translator(
                        "move_broadcast",
                        "control_decision_failed",
                        default=(
                            "Country ({country}) control decision failed due to unmet foreign conditions"
                        ),
                        country=escape(country_display),
                    )
                lines.append(line)
                continue
            if not decision:
                line = translator(
                    "move_broadcast",
                    "no_decision",
                    default="Country ({country}) didn't perform any control decision this move",
                    country=escape(country_display),
                )
                lines.append(line)
                continue
            decision_number = decision.get("number")
            decision_name = decision.get("name") or ""
            title = f"#{decision_number} {decision_name}"
            lines.append(f"\n<b>{escape(country_display)} · {escape(title)}</b>")
            if decision.get("description"):
                lines.append(escape(decision["description"]))
            # The immutable request is also the source for equivalent deferred choices.
            request = next((record for record in final_snapshot.get("resolutions", {}).values()
                            if record["source"]["kind"] == "control_decision"
                            and record["source"]["country"] == country_name
                            and record["source"]["move"] == move_number
                            and record["source"]["definition"].get("id") == decision.get("id")), None)
            deferred_stages = list(request["stages"]) if request else []
            use = move_result.applied_decision_uses[country_name]
            # Move-created occurrences include non-Decision sources. Only the
            # immutable receipt of this exact consumption may supply its options.
            for occurrence_id in move_result.created_trigger_ids:
                occurrence = final_snapshot.get("trigger_occurrences", {}).get(occurrence_id)
                source = occurrence["source"] if occurrence else {}
                if (occurrence and occurrence["action"]["kind"] == "resolution"
                        and source.get("kind") == "decision_used"
                        and source.get("country") == use["country"]
                        and source.get("decision_id") == use["definition_id"]
                        and source.get("decision_revision") == use["revision"]
                        and source.get("use_id") == use["id"]
                        and source.get("use_move") == use["source_move"]):
                    deferred_stages.extend(occurrence["action"]["stages"])
            if deferred_stages:
                lines.append(escape(translator("campaign_display", "public_options")))
                for stage in deferred_stages:
                    for option in stage["options"]:
                        lines.append("• " + escape(localized(option["label"], db.get_player_language(player_id))))
                continue
            changes = decision_effects_html(decision, country_name, final_snapshot, translator, resource_emojis)
            lines.append(escape(translator("resolution", "immediate_heading", default="Immediate when consumed:")))
            lines.append(changes or escape(translator("resolution", "no_effects", default="No numeric effects.")))
            language = db.get_player_language(player_id)
            for summary in (
                manual_action_html(decision, language, translator),
                target_summary(decision, country_name, final_snapshot, translator, resource_emojis),
                decision_followups_html(decision, country_name, final_snapshot, translator, resource_emojis, language=language),
                branch_summary(decision.get("player_branch"), language, translator,
                    allow_country_bindings=bool(decision.get("target_slots")), acting=country_name,
                    state=final_snapshot, resource_emojis=resource_emojis),
                approval_summary(decision.get("approval_stages"), translator,
                    allow_country_bindings=bool(decision.get("target_slots")), acting=country_name,
                    state=final_snapshot, resource_emojis=resource_emojis),
            ):
                if summary:
                    lines.append(summary)
        await send_html_pages(context, player_id, "\n\n".join(lines))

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
