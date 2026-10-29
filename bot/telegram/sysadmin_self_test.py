"""Safe operational whole-game diagnostic for the SysAdmin panel."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import tempfile
from typing import Any, MutableMapping

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from ..database import Database
from ..diagnostics import (
    DEFAULT_GAME_SIMULATION_FIXTURE,
    SimulationInvariantError,
    SimulationReport,
    run_game_simulation,
)
from ..i18n import Translator
from .sysadmin_database import _sysadmin_panel_markup
from .common import get_translator


logger = logging.getLogger(__name__)

SELF_TEST_TIMEOUT_SECONDS = 120.0
_SELF_TEST_TASK_KEY = "_sysadmin_self_test_task"
_SELF_TEST_STARTING = object()


def _run_self_test_worker() -> SimulationReport:
    with tempfile.TemporaryDirectory(prefix="sysadmin-self-test-") as directory:
        return run_game_simulation(
            DEFAULT_GAME_SIMULATION_FIXTURE,
            Path(directory),
        )


def _release_self_test_guard(
    bot_data: MutableMapping[str, Any],
    task: asyncio.Task[None],
) -> None:
    if bot_data.get(_SELF_TEST_TASK_KEY) is task:
        bot_data.pop(_SELF_TEST_TASK_KEY, None)
    try:
        error = task.exception()
    except asyncio.CancelledError:
        return
    if error is not None:
        logger.error(
            "SysAdmin self-test lifecycle failed",
            exc_info=(type(error), error, error.__traceback__),
        )


def _confirmation_markup(translate: Translator) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=translate(
                        "sysadmin_panel",
                        "self_test_confirm_action",
                        default="🧪 Confirm Test Performance",
                    ),
                    callback_data="sysadmin:self_test:confirm",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate(
                        "sysadmin_panel",
                        "self_test_cancel",
                        default="❌ Cancel",
                    ),
                    callback_data="sysadmin:panel",
                )
            ],
        ]
    )


async def _confirm_self_test(query, translate: Translator) -> None:
    await query.edit_message_text(
        translate(
            "sysadmin_panel",
            "self_test_confirmation",
            default=(
                "⚠️ Test Performance uses isolated load, modern campaign and WT/war "
                "scenarios. It does not use or modify the active game "
                "database and does not connect to Cloudflare R2. It may briefly "
                "use CPU while it runs."
            ),
        ),
        reply_markup=_confirmation_markup(translate),
    )


def _milliseconds(nanoseconds: int) -> str:
    return f"{nanoseconds / 1_000_000:.2f}"


def _pass_message(report: SimulationReport, translate: Translator) -> str:
    durations = [timing.duration_ns for timing in report.move_timings]
    move_timings = translate(
        "sysadmin_panel", "self_test_move_timings",
        mean_ms=_milliseconds(int(sum(durations) / len(durations)) if durations else 0),
        max_ms=_milliseconds(max(durations, default=0)),
    )
    counts = report.operation_counts
    message = translate(
        "sysadmin_panel",
        "self_test_pass",
        default=(
            "✅ PASS — Test Performance\n\n"
            "Scenario: {countries} countries / {players} players; {moves} moves\n"
            "Timings: total {total_ms} ms; initialization/load {load_ms} ms; "
            "Telegram routing {telegram_ms} ms; admin {admin_ms} ms; purchase "
            "{purchase_ms} ms; deal {deal_ms} ms; trade {trade_ms} ms\n"
            "Persistence: save {save_ms} ms; reload {reload_ms} ms\n"
            "Mechanics: Trigger transactions {trigger_ms} ms; Resolution responses {resolution_ms} ms\n"
            "Per move: {move_timings}\n"
            "Storage: {local_saves} local saves; remote uploads/downloads "
            "{remote_uploads}/{remote_downloads}\n"
            "Stable final state: {digest}"
        ),
        countries=report.scenario_countries,
        players=report.scenario_players,
        moves=report.moves_simulated,
        total_ms=_milliseconds(report.total_duration_ns),
        load_ms=_milliseconds(report.initialization_load_ns),
        telegram_ms=_milliseconds(report.telegram_routing_ns),
        admin_ms=_milliseconds(report.admin_operation_ns),
        purchase_ms=_milliseconds(report.purchase_ns),
        deal_ms=_milliseconds(report.deal_purchase_ns),
        trade_ms=_milliseconds(report.trade_ns),
        save_ms=_milliseconds(report.persistence_save_ns),
        reload_ms=_milliseconds(report.persistence_reload_ns),
        trigger_ms=_milliseconds(report.trigger_processing_ns),
        resolution_ms=_milliseconds(report.resolution_processing_ns),
        move_timings=move_timings,
        local_saves=counts.get("local_database_saves", 0),
        remote_uploads=counts.get("remote_uploads", 0),
        remote_downloads=counts.get("remote_downloads", 0),
        digest=report.final_state_sha256[:16],
    )
    phase7 = report.phase7_projection
    if report.modern_projection:
        message += "\n" + translate(
            "sysadmin_panel", "self_test_modern",
            countries=counts.get("modern_countries", 0),
            players=counts.get("modern_players", 0),
            checkpoints=len(report.modern_projection["checkpoints"]),
            triggers=counts.get("trigger_occurrences", 0),
            resolutions=counts.get("resolutions_created", 0),
            trades=counts.get("trade_executions", 0),
        )
    return message + "\n" + translate(
        "sysadmin_panel", "self_test_phase7",
        stages=len(phase7["stages"]),
        thresholds=len(phase7["wt_threshold_receipts"]),
        penalty_moves=len(phase7["long_war_penalty_receipts"]),
    )


def _failure_detail(error: Exception, translate: Translator) -> str:
    if isinstance(error, SimulationInvariantError):
        detail = " ".join(str(error).split())
        if detail and "/" not in detail and "\\" not in detail:
            return detail[:300]
    return translate(
        "sysadmin_panel",
        "self_test_failure_internal_detail",
        default="Unexpected diagnostic error. Check the application logs.",
    )


def _log_worker_failure(error: Exception) -> None:
    logger.error(
        "SysAdmin self-test worker failed",
        exc_info=(type(error), error, error.__traceback__),
    )


async def _observe_timed_out_worker(
    worker_task: asyncio.Task[SimulationReport],
) -> None:
    try:
        await asyncio.shield(worker_task)
    except asyncio.CancelledError:
        if not worker_task.cancelled():
            raise
    except Exception as error:
        _log_worker_failure(error)


async def _run_self_test_lifecycle(
    query,
    context,
) -> None:
    worker_task = asyncio.create_task(
        asyncio.to_thread(_run_self_test_worker),
        name="sysadmin-self-test-worker",
    )
    try:
        try:
            report = await asyncio.wait_for(
                asyncio.shield(worker_task),
                timeout=SELF_TEST_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            try:
                db = context.application.bot_data["db"]
                translate = get_translator(context, query.from_user.id)
                await query.edit_message_text(
                    translate(
                        "sysadmin_panel",
                        "self_test_timeout",
                        default=(
                            "⏱️ Test Performance did not finish within "
                            "{timeout_seconds} seconds. Its isolated worker may "
                            "still be finishing; another Test Performance run cannot start "
                            "until it stops."
                        ),
                        timeout_seconds=f"{SELF_TEST_TIMEOUT_SECONDS:g}",
                    ),
                    reply_markup=_sysadmin_panel_markup(db, translate),
                )
            finally:
                await _observe_timed_out_worker(worker_task)
            return
        except Exception as error:
            _log_worker_failure(error)
            db = context.application.bot_data["db"]
            translate = get_translator(context, query.from_user.id)
            await query.edit_message_text(
                translate(
                    "sysadmin_panel",
                    "self_test_fail",
                    default=(
                        "❌ FAIL — Test Performance\n\nThe diagnostic did not complete "
                        "successfully.\nType: {error_type}\n"
                        "Details: {detail}\n\nThe active game remains unchanged."
                    ),
                    error_type=type(error).__name__,
                    detail=_failure_detail(error, translate),
                ),
                reply_markup=_sysadmin_panel_markup(db, translate),
            )
            return

        db = context.application.bot_data["db"]
        translate = get_translator(context, query.from_user.id)
        await query.edit_message_text(
            _pass_message(report, translate),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
    except asyncio.CancelledError:
        await _observe_timed_out_worker(worker_task)
        raise


async def _start_self_test(
    query,
    context,
    db: Database,
    translate: Translator,
) -> None:
    bot_data = context.application.bot_data
    current_task = bot_data.get(_SELF_TEST_TASK_KEY)
    if isinstance(current_task, asyncio.Future) and current_task.done():
        bot_data.pop(_SELF_TEST_TASK_KEY, None)
        current_task = None
    if current_task is not None:
        await query.answer(
            translate(
                "sysadmin_panel",
                "self_test_busy",
                default="Test Performance is already running. Wait for it to finish.",
            ),
            show_alert=True,
        )
        return

    bot_data[_SELF_TEST_TASK_KEY] = _SELF_TEST_STARTING
    try:
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                "self_test_running",
                default="🧪 Test Performance is running. The bot remains available.",
            )
        )
    except BaseException:
        if bot_data.get(_SELF_TEST_TASK_KEY) is _SELF_TEST_STARTING:
            bot_data.pop(_SELF_TEST_TASK_KEY, None)
        raise

    lifecycle = _run_self_test_lifecycle(query, context)
    try:
        lifecycle_task = context.application.create_task(
            lifecycle,
            name="sysadmin-self-test",
        )
    except BaseException:
        lifecycle.close()
        if bot_data.get(_SELF_TEST_TASK_KEY) is _SELF_TEST_STARTING:
            bot_data.pop(_SELF_TEST_TASK_KEY, None)
        raise

    bot_data[_SELF_TEST_TASK_KEY] = lifecycle_task
    lifecycle_task.add_done_callback(
        lambda completed: _release_self_test_guard(bot_data, completed)
    )


async def handle_self_test(
    query,
    parts: list[str],
    context,
    db: Database,
    translate: Translator,
) -> None:
    if parts == ["confirm"]:
        await _start_self_test(query, context, db, translate)
        return
    await _confirm_self_test(query, translate)


__all__ = ["handle_self_test"]
