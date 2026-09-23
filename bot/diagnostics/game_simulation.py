"""Deterministic, no-network whole-game simulation used by tests and diagnostics."""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil
from time import perf_counter_ns
from types import SimpleNamespace
from typing import Any, Mapping

from telegram import CallbackQuery, Chat, Message, Update, User

from ..application import DecisionWarService, MoveService, TradeService
from ..config import BotConfig
from ..database import Database
from ..domain.campaign_modifiers import resolve_effective_modifiers
from ..i18n import I18nManager


DEFAULT_GAME_SIMULATION_FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests" / "data" / "e2e_game_initial.json"
)
_EN_PLAYER_ID = 1001
_UK_PLAYER_ID = 1002
_PRIMARY_COUNTRY = "Aurelia"
_TRADE_COUNTRY = "Borealis"
_FIXED_TIME = datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)


class SimulationInvariantError(AssertionError):
    """Raised when the deterministic scenario produces an unexpected outcome."""


@dataclass(frozen=True)
class MoveSimulationTiming:
    move_number: int
    duration_ns: int
    applied_decisions: int
    failed_decisions: int
    applied_scheduled_effects: int
    skipped_scheduled_effects: int

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["duration_ms"] = self.duration_ns / 1_000_000
        return payload


@dataclass(frozen=True)
class SimulationReport:
    scenario_countries: int
    scenario_players: int
    moves_simulated: int
    total_duration_ns: int
    initialization_load_ns: int
    telegram_routing_ns: int
    admin_operation_ns: int
    purchase_ns: int
    deal_purchase_ns: int
    trade_ns: int
    persistence_reload_ns: int
    persistence_save_ns: int
    move_timings: tuple[MoveSimulationTiming, ...]
    operation_counts: Mapping[str, int]
    fixture_sha256: str
    final_state_sha256: str
    stable_projection: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "PASS",
            "scenario": {
                "countries": self.scenario_countries,
                "players": self.scenario_players,
                "moves_simulated": self.moves_simulated,
            },
            "timings_ms": {
                "total": self.total_duration_ns / 1_000_000,
                "initialization_load": self.initialization_load_ns / 1_000_000,
                "telegram_routing": self.telegram_routing_ns / 1_000_000,
                "admin_operation": self.admin_operation_ns / 1_000_000,
                "purchase": self.purchase_ns / 1_000_000,
                "deal_purchase": self.deal_purchase_ns / 1_000_000,
                "trade": self.trade_ns / 1_000_000,
                "persistence_reload": self.persistence_reload_ns / 1_000_000,
                "persistence_saves": self.persistence_save_ns / 1_000_000,
            },
            "moves": [timing.to_dict() for timing in self.move_timings],
            "operation_counts": dict(self.operation_counts),
            "fixture_sha256": self.fixture_sha256,
            "final_state_sha256": self.final_state_sha256,
            "stable_projection": dict(self.stable_projection),
        }


class _SimulationDatabase(Database):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.save_count = 0
        self.save_duration_ns = 0
        super().__init__(*args, **kwargs)

    def _write(self) -> None:
        started = perf_counter_ns()
        super()._write()
        self.save_duration_ns += perf_counter_ns() - started
        self.save_count += 1


class _RecordingBot:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def _record(self, event_type: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        payload = dict(kwargs)
        if args:
            payload["args"] = args
        payload["type"] = event_type
        self.events.append(payload)

    async def send_message(self, *args: Any, **kwargs: Any) -> SimpleNamespace:
        self._record("send", args, kwargs)
        return SimpleNamespace(message_id=len(self.events))

    async def edit_message_text(self, *args: Any, **kwargs: Any) -> None:
        self._record("edit", args, kwargs)

    async def answer_callback_query(self, *args: Any, **kwargs: Any) -> None:
        self._record("answer", args, kwargs)

    def latest(self, event_type: str) -> dict[str, Any]:
        for event in reversed(self.events):
            if event["type"] == event_type:
                return event
        raise SimulationInvariantError(f"Telegram event {event_type!r} was not emitted")

    def count(self, event_type: str) -> int:
        return sum(event["type"] == event_type for event in self.events)


@dataclass(frozen=True)
class _TelegramResult:
    duration_ns: int
    admin_duration_ns: int
    purchase_duration_ns: int
    deal_purchase_duration_ns: int
    update_count: int
    sends: int
    edits: int
    answers: int


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SimulationInvariantError(message)


def _require_close(actual: float, expected: float, message: str) -> None:
    _require(math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12), message)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _simulation_config(state: Mapping[str, Any]) -> BotConfig:
    return BotConfig(
        bot_token="123456:phase4-no-network",
        admins=list(state.get("admins", [])),
        sysadmins=list(state.get("sysadmins", [])),
        registration_password=None,
        resource_caps=dict(state.get("resource_caps", {})),
        resource_emojis={
            "money": "💰",
            "happiness": "🎉",
            "factories": "🛠️",
            "military_factories": "🏭",
            "shipyards": "⚓",
            "divisions": "🪖",
            "ships": "⛴️",
            "steel": "🪨",
            "oil": "🛢️",
        },
        tradable_resources=list(state.get("tradable_resources", [])),
        enable_i18n=True,
        default_language="en",
        languages={
            "en": {"name": "English", "flag": "🇬🇧"},
            "uk": {"name": "Українська", "flag": "🇺🇦"},
        },
    )


def _context(config: BotConfig, database: Database, bot: _RecordingBot) -> SimpleNamespace:
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": database,
                "i18n": I18nManager(config),
            }
        ),
        bot=bot,
        user_data={},
        args=[],
    )


def _user(user_id: int, first_name: str, language_code: str) -> User:
    return User(
        id=user_id,
        first_name=first_name,
        is_bot=False,
        username=f"simulation_{user_id}",
        language_code=language_code,
    )


def _message_update(
    bot: _RecordingBot,
    user: User,
    text: str,
    *,
    update_id: int,
) -> Update:
    message = Message(
        message_id=update_id,
        date=_FIXED_TIME,
        chat=Chat(id=user.id, type="private", first_name=user.first_name),
        from_user=user,
        text=text,
    )
    message.set_bot(bot)
    return Update(update_id=update_id, message=message)


def _callback_update(
    bot: _RecordingBot,
    user: User,
    data: str,
    *,
    update_id: int,
    message_id: int | None = None,
) -> Update:
    message = Message(
        message_id=message_id if message_id is not None else update_id,
        date=_FIXED_TIME,
        chat=Chat(id=user.id, type="private", first_name=user.first_name),
        from_user=user,
        text="simulation menu",
    )
    message.set_bot(bot)
    query = CallbackQuery(
        id=f"simulation-callback-{update_id}",
        from_user=user,
        chat_instance="phase4-simulation",
        message=message,
        data=data,
    )
    query.set_bot(bot)
    return Update(update_id=update_id, callback_query=query)


def _button_callback(markup: Any, *, contains: str) -> str:
    needle = contains.casefold()
    for row in getattr(markup, "inline_keyboard", ()):
        for button in row:
            if needle in str(getattr(button, "text", "")).casefold():
                callback = getattr(button, "callback_data", None)
                if callback:
                    return str(callback)
    raise SimulationInvariantError(f"Telegram button containing {contains!r} was not rendered")


async def _exercise_telegram(
    database: Database,
    config: BotConfig,
) -> _TelegramResult:
    # The production composition root imports the SysAdmin router, which imports
    # this diagnostic. Resolve its routing entry points only when the isolated
    # Telegram exercise is actually running.
    from ..main import handle_callback, handle_text_message, start

    started = perf_counter_ns()
    bot = _RecordingBot()
    en_user = _user(_EN_PLAYER_ID, "English Operator", "en")
    uk_user = _user(_UK_PLAYER_ID, "Український Оператор", "uk")
    en_context = _context(config, database, bot)
    uk_context = _context(config, database, bot)
    update_count = 0

    await start(
        _message_update(bot, en_user, "/start", update_id=1), en_context
    )
    update_count += 1
    en_intro = en_context.application.bot_data["i18n"].get_translator("en")(
        "welcome", "intro"
    )
    _require(
        en_intro in str(bot.latest("send").get("text", "")),
        "English /start did not render the English welcome text",
    )

    await start(
        _message_update(bot, uk_user, "/start", update_id=2), uk_context
    )
    update_count += 1
    uk_intro = uk_context.application.bot_data["i18n"].get_translator("uk")(
        "welcome", "intro"
    )
    _require(
        uk_intro in str(bot.latest("send").get("text", "")),
        "Ukrainian /start did not render the Ukrainian welcome text",
    )

    await handle_callback(
        _callback_update(bot, en_user, "menu:my_country", update_id=3), en_context
    )
    update_count += 1
    _require(
        _PRIMARY_COUNTRY in str(bot.latest("edit").get("text", "")),
        "Main-to-country routing did not render Aurelia",
    )
    country_markup = bot.latest("edit").get("reply_markup")
    country_prefix = _button_callback(country_markup, contains="Control decisions").removesuffix(":decisions")

    await handle_callback(
        _callback_update(bot, uk_user, "menu:my_country", update_id=4), uk_context
    )
    update_count += 1
    uk_country_text = str(bot.latest("edit").get("text", ""))
    uk_resource_heading = uk_context.application.bot_data["i18n"].get_translator("uk")(
        "country", "resources_heading"
    )
    _require(_PRIMARY_COUNTRY in uk_country_text, "Ukrainian country route did not render Aurelia")
    _require(
        uk_resource_heading in uk_country_text,
        "Ukrainian country route did not use localized presentation",
    )

    admin_started = perf_counter_ns()
    await handle_callback(
        _callback_update(bot, en_user, "menu:admin", update_id=5), en_context
    )
    update_count += 1
    _require(
        "Admin" in str(bot.latest("edit").get("text", "")),
        "Main-to-admin routing did not render the Admin Panel",
    )

    before_admin_money = database.snapshot()["countries"][_PRIMARY_COUNTRY]["resources"]["money"]
    await handle_callback(
        _callback_update(bot, en_user, "admin:give_resources", update_id=6),
        en_context,
    )
    update_count += 1
    country_callback = _button_callback(
        bot.latest("edit").get("reply_markup"), contains=_PRIMARY_COUNTRY
    )
    await handle_callback(
        _callback_update(bot, en_user, country_callback, update_id=7), en_context
    )
    update_count += 1
    resource_callback = _button_callback(
        bot.latest("edit").get("reply_markup"), contains="money"
    )
    await handle_callback(
        _callback_update(bot, en_user, resource_callback, update_id=8), en_context
    )
    update_count += 1
    await handle_text_message(
        _message_update(bot, en_user, "7", update_id=9), en_context
    )
    update_count += 1
    after_admin_money = database.snapshot()["countries"][_PRIMARY_COUNTRY]["resources"]["money"]
    _require(
        after_admin_money == before_admin_money + 7,
        "Admin text-input resource adjustment did not add 7 money",
    )
    admin_duration = perf_counter_ns() - admin_started

    await handle_callback(
        _callback_update(bot, en_user,
                         _button_callback(country_markup, contains="Control decisions"),
                         update_id=100, message_id=3), en_context
    )
    update_count += 1
    decision_markup = bot.latest("edit").get("reply_markup")
    await handle_callback(
        _callback_update(
            bot, en_user, _button_callback(decision_markup, contains="#2"),
            update_id=10, message_id=3
        ),
        en_context,
    )
    update_count += 1
    failed_answer = bot.latest("answer")
    _require(
        failed_answer.get("show_alert") is True,
        "Unavailable Control Decision did not return an alert",
    )
    _require(
        _PRIMARY_COUNTRY not in database.snapshot()["control_decision_choices"],
        "Unavailable Control Decision was selected",
    )

    await handle_callback(
        _callback_update(
            bot, en_user, _button_callback(decision_markup, contains="#1"),
            update_id=11, message_id=3
        ),
        en_context,
    )
    update_count += 1
    _require(
        database.snapshot()["control_decision_choices"][_PRIMARY_COUNTRY]
        == {"number": 1, "move": 1},
        "Available Control Decision was not selected through the player callback route",
    )

    before_purchase = database.snapshot()["countries"][_PRIMARY_COUNTRY]["resources"].copy()
    purchase_started = perf_counter_ns()
    await handle_callback(
        _callback_update(bot, en_user,
                         f"{country_prefix}:buy:factories",
                         update_id=12, message_id=3),
        en_context,
    )
    purchase_duration = perf_counter_ns() - purchase_started
    update_count += 1
    after_purchase = database.snapshot()["countries"][_PRIMARY_COUNTRY]["resources"]
    _require(
        after_purchase["factories"] == before_purchase["factories"] + 1,
        "Building purchase did not add one factory",
    )
    _require(
        before_purchase["money"] - after_purchase["money"] == 177,
        "Building purchase did not charge the composed 177-money cost",
    )

    before_deal = dict(after_purchase)
    deal_started = perf_counter_ns()
    await handle_callback(
        _callback_update(
            bot,
            en_user,
            f"{country_prefix}:deal:0",
            update_id=13, message_id=3,
        ),
        en_context,
    )
    update_count += 1
    await handle_text_message(
        _message_update(bot, en_user, "2", update_id=14), en_context
    )
    update_count += 1
    deal_duration = perf_counter_ns() - deal_started
    after_deal = database.snapshot()["countries"][_PRIMARY_COUNTRY]["resources"]
    _require(
        before_deal["money"] - after_deal["money"] == 50,
        "Deal purchase did not charge 50 money",
    )
    _require(after_deal["oil"] == before_deal["oil"] + 2, "Deal purchase did not add two oil")

    return _TelegramResult(
        duration_ns=perf_counter_ns() - started,
        admin_duration_ns=admin_duration,
        purchase_duration_ns=purchase_duration,
        deal_purchase_duration_ns=deal_duration,
        update_count=update_count,
        sends=bot.count("send"),
        edits=bot.count("edit"),
        answers=bot.count("answer"),
    )


def _move_timing(database: Database, caps: Mapping[str, Any]) -> tuple[Any, MoveSimulationTiming]:
    move_number = int(database.snapshot()["global_variables"]["move_number"])
    started = perf_counter_ns()
    result = MoveService(database).progress(caps=caps)
    timing = MoveSimulationTiming(
        move_number=move_number,
        duration_ns=perf_counter_ns() - started,
        applied_decisions=len(result.applied_decisions),
        failed_decisions=len(result.failed_decisions),
        applied_scheduled_effects=len(result.applied_scheduled_effects),
        skipped_scheduled_effects=len(result.skipped_scheduled_effects),
    )
    return result, timing


def _effect_count(results: list[Any], effect_id: str, *, applied: bool) -> int:
    attribute = "applied_scheduled_effects" if applied else "skipped_scheduled_effects"
    return sum(
        entry.get("id") == effect_id
        for result in results
        for entry in getattr(result, attribute)
    )


def _stable_projection(state: Mapping[str, Any], move_results: list[Any]) -> dict[str, Any]:
    primary = state["countries"][_PRIMARY_COUNTRY]
    trade_country = state["countries"][_TRADE_COUNTRY]
    return {
        "scenario": {
            "countries": len(state["countries"]),
            "players": len(state["players"]),
        },
        "globals": {
            key: state["global_variables"][key]
            for key in ("move_number", "tension", "world_market", "war_support")
        },
        "aurelia_resources": dict(primary["resources"]),
        "aurelia_extra_resources": dict(primary["extra_resources"]),
        "borealis_resources": dict(trade_country["resources"]),
        "decision_history": dict(
            state["control_decision_history"].get(_PRIMARY_COUNTRY, {})
        ),
        "decision_choices": dict(state["control_decision_choices"]),
        "deal_purchases": dict(state.get("deal_purchases", {}).get(_PRIMARY_COUNTRY, {})),
        "active_trades": sorted(state["trades"]),
        "pending_trade_broadcast_ids": [
            entry["trade_id"]
            for entry in state["settings"]["pending_trade_broadcasts"]
        ],
        "war": dict(state["wars"]["Aurelia|Borealis"]),
        "effective_modifiers": resolve_effective_modifiers(state, _PRIMARY_COUNTRY),
        "scheduled_effect_counts": {
            effect_id: _effect_count(move_results, effect_id, applied=True)
            for effect_id in (
                "all-market-dividend",
                "selected-steel-aid",
                "aurelia-morale",
                "global-tension-pulse",
            )
        },
        "blocked_effect_skips": _effect_count(
            move_results, "blocked-relief", applied=False
        ),
    }


def run_game_simulation(
    fixture_path: Path | str,
    work_directory: Path | str,
) -> SimulationReport:
    """Run the deterministic Phase 4 scenario in an explicit isolated directory."""

    total_started = perf_counter_ns()
    fixture = Path(fixture_path).resolve()
    work_dir = Path(work_directory).resolve()
    _require(fixture.is_file(), f"Simulation fixture does not exist: {fixture}")
    _require(fixture != work_dir, "Fixture path and work directory must be distinct")
    work_dir.mkdir(parents=True, exist_ok=True)
    working_database_path = work_dir / "e2e_game_working.json"
    _require(
        working_database_path != fixture,
        "Simulation working database must not replace the source fixture",
    )

    source_bytes = fixture.read_bytes()
    fixture_hash = _sha256(source_bytes)
    shutil.copyfile(fixture, working_database_path)

    initialization_started = perf_counter_ns()
    database = _SimulationDatabase(
        path=working_database_path,
        default_language="en",
        remote_mirror=None,
    )
    initialization_duration = perf_counter_ns() - initialization_started
    initial = database.snapshot()
    _require(
        len(initial["countries"]) == 25,
        "Scenario fixture must contain 25 countries",
    )
    _require(len(initial["players"]) == 50, "Scenario fixture must contain 50 players")
    _require(
        initial["admins"] == [_EN_PLAYER_ID],
        "Scenario admin role assumption changed",
    )
    _require(
        initial["sysadmins"] == [_UK_PLAYER_ID],
        "Scenario SysAdmin role assumption changed",
    )
    _require(
        initial["players"][str(_EN_PLAYER_ID)]["language"] == "en"
        and initial["players"][str(_UK_PLAYER_ID)]["language"] == "uk",
        "Scenario must retain representative English and Ukrainian players",
    )
    initial_static_modifiers = dict(initial["countries"][_PRIMARY_COUNTRY]["modifiers"])
    initial_effective = resolve_effective_modifiers(initial, _PRIMARY_COUNTRY)
    _require_close(
        initial_effective["factory_production"],
        1.8,
        "Static and wartime production modifiers did not compose to 1.8",
    )
    _require_close(
        initial_effective["factory_cost_multiplier"],
        0.88,
        "Static and conditional construction-cost modifiers did not compose to 0.88",
    )

    config = _simulation_config(initial)
    telegram_result = asyncio.run(_exercise_telegram(database, config))

    caps = dict(database.snapshot()["resource_caps"])
    trade_service = TradeService(database, clock=lambda: 1_700_000_500.0)
    trade_started = perf_counter_ns()
    trade = trade_service.create(
        from_country=_PRIMARY_COUNTRY,
        to_country=_TRADE_COUNTRY,
        offer_from={"steel": 4},
        offer_to={"divisions": 10},
        trade_type="standard",
        timeout_seconds=3600,
    )
    for country in (_PRIMARY_COUNTRY, _TRADE_COUNTRY):
        for player_id in database.snapshot()["countries"][country]["players"]:
            status, signed_trade = trade_service.toggle_signature(
                trade_id=trade.trade_id,
                user_id=player_id,
                country=country,
            )
            _require(
                status == "signed" and signed_trade is not None,
                "Standard trade signature failed",
            )
            trade = signed_trade
    _require(
        trade.is_fully_signed(),
        "Standard trade did not collect every participant signature",
    )
    trade_result = trade_service.execute(trade, caps=caps)
    trade_duration = perf_counter_ns() - trade_started
    _require(trade_result.status == "success", "Standard trade did not execute")
    _require(
        trade_result.after[_PRIMARY_COUNTRY]["steel"] == 16,
        "Standard trade did not transfer Aurelia steel",
    )
    _require(
        trade_result.after[_PRIMARY_COUNTRY]["divisions"] == 40,
        "Standard trade did not enforce Aurelia's dynamic division cap",
    )

    move_results: list[Any] = []
    move_timings: list[MoveSimulationTiming] = []
    move_one, timing = _move_timing(database, caps)
    move_results.append(move_one)
    move_timings.append(timing)
    _require(
        _PRIMARY_COUNTRY in move_one.applied_decisions,
        "Selected Control Decision did not execute on move 1",
    )
    _require(
        database.snapshot()["control_decision_history"][_PRIMARY_COUNTRY] == {1: 1},
        "Control Decision usage history was not persisted",
    )
    _require_close(
        resolve_effective_modifiers(database.snapshot(), _PRIMARY_COUNTRY)[
            "factory_production"
        ],
        1.98,
        "Tension-triggered Campaign Modifier did not activate after move 1",
    )

    move_two, timing = _move_timing(database, caps)
    move_results.append(move_two)
    move_timings.append(timing)
    before_reload = database.snapshot()
    first_database_saves = database.save_count
    first_database_save_ns = database.save_duration_ns

    reload_started = perf_counter_ns()
    reloaded_database = _SimulationDatabase(
        path=working_database_path,
        default_language="en",
        remote_mirror=None,
    )
    reload_duration = perf_counter_ns() - reload_started
    _require(
        reloaded_database.snapshot() == before_reload,
        "Persistence reload changed game state",
    )

    war_service = DecisionWarService(
        reloaded_database, clock=lambda: 1_700_002_000.0
    )
    ended_war = war_service.end_war(
        _PRIMARY_COUNTRY,
        _TRADE_COUNTRY,
        actor_id=_EN_PLAYER_ID,
        reason="simulation_peace",
        metadata={"source": "phase4"},
        include_decisions=True,
    )
    _require(ended_war is not None, "War bookkeeping could not end the active war")
    after_war_modifiers = resolve_effective_modifiers(
        reloaded_database.snapshot(), _PRIMARY_COUNTRY
    )
    _require_close(
        after_war_modifiers["factory_production"],
        1.32,
        "Wartime modifier did not deactivate after peace",
    )
    _require_close(
        after_war_modifiers["factory_cost_multiplier"],
        1.1,
        "Wartime construction modifier leaked after peace",
    )

    move_three, timing = _move_timing(reloaded_database, caps)
    move_results.append(move_three)
    move_timings.append(timing)
    final_state = reloaded_database.snapshot()

    _require(
        final_state["global_variables"]["move_number"] == 4,
        "Simulation did not finish at move 4",
    )
    _require(
        final_state["global_variables"]["tension"] == 6,
        "Decision and Scheduled Effect tension accounting changed",
    )
    primary_resources = final_state["countries"][_PRIMARY_COUNTRY]["resources"]
    _require(
        primary_resources["money"] == 2339,
        "Aurelia purchase, decision, production, admin, and schedule accounting changed",
    )
    _require(
        primary_resources["divisions"] == 50,
        "Aurelia production and dynamic division-cap result changed",
    )
    _require(
        primary_resources["ships"] == 14,
        "Aurelia production and dynamic ship-cap result changed",
    )
    _require(
        primary_resources["steel"] == 20,
        "Trade and selected Scheduled Effect steel accounting changed",
    )
    _require(
        primary_resources["happiness"] == 75,
        "One-country Scheduled Effect did not apply exactly once",
    )
    _require(
        final_state["countries"][_TRADE_COUNTRY]["resources"]["oil"] == 18,
        "Control Decision foreign-country accounting changed",
    )
    _require(
        _effect_count(move_results, "all-market-dividend", applied=True) == 50,
        "All-country Scheduled Effect timing changed",
    )
    _require(
        _effect_count(move_results, "selected-steel-aid", applied=True) == 6,
        "Selected-country Scheduled Effect timing changed",
    )
    _require(
        _effect_count(move_results, "aurelia-morale", applied=True) == 1,
        "One-country Scheduled Effect timing changed",
    )
    _require(
        _effect_count(move_results, "global-tension-pulse", applied=True) == 3,
        "Global Scheduled Effect timing changed",
    )
    _require(
        _effect_count(move_results, "blocked-relief", applied=False) == 75,
        "Condition-blocked Scheduled Effect did not remain ineligible",
    )
    _require(
        final_state["countries"][_PRIMARY_COUNTRY]["modifiers"]
        == initial_static_modifiers,
        "Effective Campaign Modifier values leaked into persisted static modifiers",
    )
    for country_name, country in final_state["countries"].items():
        for storage_name in ("resources", "extra_resources"):
            for resource, value in country.get(storage_name, {}).items():
                _require(
                    int(value) >= 0,
                    f"Negative resource after simulation: {country_name}.{resource}",
                )
    _require(
        fixture.read_bytes() == source_bytes,
        "Simulation mutated the committed source fixture",
    )

    projection = _stable_projection(final_state, move_results)
    projection_bytes = json.dumps(
        projection, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    operation_counts = {
        "admin_resource_adjustments": 1,
        "building_purchases": 1,
        "control_decision_attempts": 2,
        "control_decisions_applied": sum(
            len(result.applied_decisions) for result in move_results
        ),
        "deal_purchases": 1,
        "local_database_saves": first_database_saves + reloaded_database.save_count,
        "moves": len(move_results),
        "persistence_reloads": 1,
        "remote_downloads": 0,
        "remote_uploads": 0,
        "scheduled_effects_applied": sum(
            len(result.applied_scheduled_effects) for result in move_results
        ),
        "scheduled_effects_skipped": sum(
            len(result.skipped_scheduled_effects) for result in move_results
        ),
        "telegram_answers": telegram_result.answers,
        "telegram_edits": telegram_result.edits,
        "telegram_sends": telegram_result.sends,
        "telegram_updates": telegram_result.update_count,
        "trade_executions": 1,
        "trade_signatures": 4,
    }
    return SimulationReport(
        scenario_countries=len(final_state["countries"]),
        scenario_players=len(final_state["players"]),
        moves_simulated=len(move_results),
        total_duration_ns=perf_counter_ns() - total_started,
        initialization_load_ns=initialization_duration,
        telegram_routing_ns=telegram_result.duration_ns,
        admin_operation_ns=telegram_result.admin_duration_ns,
        purchase_ns=telegram_result.purchase_duration_ns,
        deal_purchase_ns=telegram_result.deal_purchase_duration_ns,
        trade_ns=trade_duration,
        persistence_reload_ns=reload_duration,
        persistence_save_ns=(
            first_database_save_ns + reloaded_database.save_duration_ns
        ),
        move_timings=tuple(move_timings),
        operation_counts=operation_counts,
        fixture_sha256=fixture_hash,
        final_state_sha256=_sha256(projection_bytes),
        stable_projection=projection,
    )
