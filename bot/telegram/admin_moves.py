"""Admin move progression and its Telegram broadcasts."""
from __future__ import annotations

from collections import defaultdict
import logging
import time
from typing import Any, Dict, List

from telegram.constants import ParseMode

from ..application import MoveService
from ..config import BotConfig, passive_effects_to_dict
from ..database import Database
from ..keyboards import main_menu
from ..logging_utils import get_game_logger, log_game_event, system_actor
from ..resource_filters import resource_storage_for_country
from ..runtime_config import runtime_config
from . import trades as trade_workflow
from .admin_entities import _resource_emojis
from .auth import is_admin, is_sysadmin
from .common import (
    _broadcast_to_all_players,
    _current_move_number,
    _format_decision_changes,
    _normalise_country_resource_changes,
    _runtime_resource_caps,
    format_war_status_lines as _format_war_status_lines,
    get_translator as _get_translator,
    welcome_intro_text as _welcome_intro_text,
)


logger = logging.getLogger(__name__)
game_logger = get_game_logger()


async def _admin_next_move(query, context, config: BotConfig, db: Database) -> None:
    await perform_next_move(context, config, db)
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


async def perform_next_move(context, config: BotConfig, db: Database) -> None:
    timestamp = time.time()
    actor = system_actor("next_move")
    rules_source: Dict[str, Any] = {}
    runtime = runtime_config(context)
    if runtime is not None:
        rules_source = runtime.rules
    elif context.application:
        rules_value = context.application.bot_data.get("rules")
        if isinstance(rules_value, dict):
            rules_source = dict(rules_value)
    if not rules_source and config.rules:
        rules_source = {name: rule.dict() for name, rule in config.rules.items()}

    before_snapshot = db.snapshot()
    passive_effects: List[Dict[str, Any]] = []
    raw_passive_effects = before_snapshot.get("passive_effects") if isinstance(before_snapshot, dict) else None
    if runtime is not None:
        passive_effects = runtime.passive_effects
    elif isinstance(raw_passive_effects, list) and raw_passive_effects:
        passive_effects = list(raw_passive_effects)
    elif config.passive_effects:
        passive_effects = passive_effects_to_dict(config.passive_effects)
    tracked_resources = {"money", "divisions", "ships"}
    before_states: Dict[str, Dict[str, int]] = {}
    for name, info in before_snapshot.get("countries", {}).items():
        resources = info.get("resources", {}) if isinstance(info, dict) else {}
        before_states[name] = {
            key: int(resources.get(key, 0)) for key in tracked_resources
        }

    applied_decisions: Dict[str, Dict[str, Any]] = {}
    failed_decisions: Dict[str, Dict[str, Any]] = {}
    applied_passive_effects: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    applied_global_passive_effects: List[Dict[str, Any]] = []
    passive_before_states: Dict[str, Dict[str, int]] = {}
    passive_before_globals: Dict[str, int] = {}

    caps = _runtime_resource_caps(context, config, db)
    move_result = MoveService(db).progress(
        rules=rules_source,
        passive_effects=passive_effects,
        caps=caps,
    )
    applied_decisions = move_result.applied_decisions
    failed_decisions = move_result.failed_decisions
    applied_passive_effects = defaultdict(list, move_result.passive_effects)
    applied_global_passive_effects = move_result.global_passive_effects
    passive_before_states = move_result.passive_before
    passive_before_globals = move_result.globals_before

    final_snapshot = db.snapshot()
    if applied_passive_effects or applied_global_passive_effects:
        for name, effects in applied_passive_effects.items():
            before_values = passive_before_states.get(name, {})
            if not before_values:
                continue
            info = final_snapshot.get("countries", {}).get(name, {})
            after_values: Dict[str, int] = {}
            for resource in before_values.keys():
                storage_after = resource_storage_for_country(
                    info, resource, normalize=False
                )
                try:
                    after_values[resource] = int(storage_after.get(resource, 0))
                except (TypeError, ValueError):
                    after_values[resource] = 0
            log_game_event(
                "next_move_passive_effects",
                actor=actor,
                target_country=name,
                resources_before=before_values,
                resources_after=after_values,
                metadata={
                    "handler": "perform_next_move",
                    "applied_passive_effects": effects,
                },
                timestamp=timestamp,
                logger=game_logger,
            )
        if applied_global_passive_effects:
            before_values = dict(passive_before_globals)
            after_values: Dict[str, int] = {}
            for variable in before_values.keys():
                try:
                    after_values[variable] = int(
                        final_snapshot.get("global_variables", {}).get(variable, 0)
                    )
                except (TypeError, ValueError):
                    after_values[variable] = 0
            log_game_event(
                "next_move_passive_effects",
                actor=actor,
                resources_before=before_values,
                resources_after=after_values,
                metadata={
                    "handler": "perform_next_move",
                    "applied_passive_effects": applied_global_passive_effects,
                },
                timestamp=timestamp,
                logger=game_logger,
            )
    for name, info in final_snapshot.get("countries", {}).items():
        resources = info.get("resources", {}) if isinstance(info, dict) else {}
        after_values = {key: int(resources.get(key, 0)) for key in tracked_resources}
        before_values = before_states.get(name, {key: 0 for key in tracked_resources})
        metadata = {
            "rules_applied": list(rules_source.keys()),
            "handler": "perform_next_move",
        }
        if name in applied_decisions:
            metadata["applied_decision"] = applied_decisions[name]
        if before_values != after_values or name in applied_decisions:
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
            changes = _format_decision_changes(
                decision.get("resource_changes", {}),
                decision.get("global_changes", {}),
                _normalise_country_resource_changes(
                    decision.get("country_resource_changes")
                ),
                resource_emojis,
                translator,
            )
            decision_label = f"#{decision_number}" if decision_number is not None else "#?"
            name_suffix = f" {decision_name}".rstrip()
            lines.append(
                (
                    f"Country ({country_label}) selected decision "
                    f"{decision_label}{name_suffix}: {changes}"
                ).strip()
            )
        if applied_passive_effects or applied_global_passive_effects:
            summary_parts: List[str] = []
            if applied_global_passive_effects:
                global_ids = [
                    str(effect.get("id", "")).strip()
                    for effect in applied_global_passive_effects
                    if str(effect.get("id", "")).strip()
                ]
                if global_ids:
                    summary_parts.append(
                        translator(
                            "move_broadcast",
                            "passive_effects_global",
                            default="Global ({effects})",
                            effects=", ".join(global_ids),
                        )
                    )
            if applied_passive_effects:
                country_parts: List[str] = []
                for name, effects in applied_passive_effects.items():
                    if not effects:
                        continue
                    info = countries.get(name, {}) if isinstance(countries, dict) else {}
                    flag = info.get("flag", "🏳️") if isinstance(info, dict) else "🏳️"
                    label = f"{flag} {name}".strip()
                    effect_ids = [
                        str(effect.get("id", "")).strip()
                        for effect in effects
                        if str(effect.get("id", "")).strip()
                    ]
                    if effect_ids:
                        country_parts.append(f"{label} ({', '.join(effect_ids)})")
                if country_parts:
                    summary_parts.append(
                        translator(
                            "move_broadcast",
                            "passive_effects_country",
                            default="Countries: {effects}",
                            effects="; ".join(country_parts),
                        )
                    )
            if summary_parts:
                lines.append(
                    translator(
                        "move_broadcast",
                        "passive_effects_summary",
                        default="Passive effects applied: {summary}",
                        summary=" | ".join(summary_parts),
                    )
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
                war_entries, countries, translator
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

    should_broadcast_trades = True
    if runtime is not None:
        entry = runtime.rules.get("broadcast_standard_trades")
        if isinstance(entry, dict) and entry.get("enabled") is False:
            should_broadcast_trades = False
    elif context.application:
        rules_cache = context.application.bot_data.get("rules")
        if isinstance(rules_cache, dict):
            entry = rules_cache.get("broadcast_standard_trades")
            if isinstance(entry, dict) and entry.get("enabled") is False:
                should_broadcast_trades = False

    if should_broadcast_trades:
        await trade_workflow.broadcast_standard_trades(context, db, final_snapshot)

