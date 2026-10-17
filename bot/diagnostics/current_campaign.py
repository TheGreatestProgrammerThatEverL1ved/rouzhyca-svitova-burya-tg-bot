"""Modern gameplay portion of the existing isolated whole-system simulation."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from time import perf_counter_ns
from typing import Any, Mapping

from ..application.admin_resources import AdminResourceService
from ..application.countries import CountryService
from ..application.decisions import DecisionWarService
from ..application.ownership import OwnershipService
from ..application.resolutions import ResolutionService
from ..application.spirits import SpiritService
from ..application.trades import TradeService
from ..application.triggers import TriggerService
from ..application.wt_rules import WtRuleService
from ..config import BotConfig
from ..database import initialise_from_config
from ..domain.campaign_modifiers import resolve_effective_modifiers
from ..domain.decision_history import counts_for_country
from ..domain.structured_conditions import EvaluationContext, evaluate_tree
from .game_simulation import (
    _SimulationDatabase,
    _RecordingBot,
    _context,
    _user,
    _message_update,
    _callback_update,
    _button_callback,
    _move_timing,
    _require,
    _require_close,
)


COUNTRIES = ("Cyrene", "Dalmatia", "Estoria", "Faron")
ADMIN = 90
SYSADMIN = 91
CONTROLLER = 1005


def stable_campaign_state(state: Mapping[str, Any]) -> dict[str, Any]:
    """Keep game state and reference relationships, replacing UUIDs and wall time.

    Real services generate UUIDs and timestamps. Never patch their globals in a
    diagnostic running beside live traffic. Semantic identities below preserve
    cross-record references while making repeated isolated runs comparable.
    """
    identities: dict[str, str] = {}
    for index, use in enumerate(state["control_decision_history"]["uses"]):
        identities[use["id"]] = f"use:{index + 1}"
    occurrences = sorted(
        state["trigger_occurrences"].values(),
        key=lambda r: (
            r["trigger"]["id"],
            r["source"].get("move", r["source"].get("use_move", 0)),
            r["source"].get("identity", ""),
            r["source"].get("use_id", ""),
        ),
    )
    for index, record in enumerate(occurrences):
        identities[record["id"]] = f"occurrence:{index + 1}"
    resolutions = sorted(
        state["resolutions"].values(),
        key=lambda r: (
            r["source"]["kind"],
            r["source"]["id"],
            r["source"]["move"],
        ),
    )
    for index, record in enumerate(resolutions):
        identities[record["id"]] = f"resolution:{index + 1}"
    # Admin adjustments have transaction UUIDs shared by all their resource facts.
    for fact in state["event_facts"].values():
        if fact["source"]["kind"] in {"admin_resource", "admin_extra_resource"}:
            identities.setdefault(fact["cause_id"], f"admin-adjustment:{fact['id']}")
    # Longest first handles occurrence IDs embedded inside an effect source ID.
    replacements = sorted(identities.items(), key=lambda pair: -len(pair[0]))

    def clean(value: Any, key: str = "", game_values: bool = False) -> Any:
        game_values = game_values or key in {
            "resources",
            "extra_resources",
            "global_variables",
        }
        if (
            not game_values
            and (key.endswith("_at") or key == "at")
            and value is not None
        ):
            return "<wall-clock>"
        if isinstance(value, Mapping):
            return {
                clean(str(k)): clean(v, str(k), game_values) for k, v in value.items()
            }
        if isinstance(value, list):
            return [clean(item, game_values=game_values) for item in value]
        if isinstance(value, str):
            for source, target in replacements:
                value = value.replace(source, target)
        return value

    projection = clean(state)
    # UUID ordering can swap independent Trigger facts. Compare semantic facts,
    # retaining their before/after values and all references to the same fact.
    facts = sorted(
        projection["event_facts"].items(),
        key=lambda item: json.dumps(
            {key: value for key, value in item[1].items() if key != "id"},
            sort_keys=True,
            ensure_ascii=False,
        ),
    )
    fact_ids = {source: f"fact:{index + 1}" for index, (source, _) in enumerate(facts)}

    def renumber(value):
        if isinstance(value, Mapping):
            return {
                fact_ids.get(str(key), str(key)): renumber(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [renumber(item) for item in value]
        return fact_ids.get(value, value) if isinstance(value, str) else value

    return renumber(projection)


async def _routes(
    db,
    config,
    *,
    register=False,
    activate=False,
    resolution=None,
    sign_trade=None,
    history=False,
) -> dict[str, int]:
    from ..main import handle_callback, start

    bot = _RecordingBot()
    contexts = {
        actor: _context(config, db, bot)
        for actor in (ADMIN, SYSADMIN, CONTROLLER, 1006, 1007, 1008)
    }
    updates = 0
    started = perf_counter_ns()

    async def click(actor, data):
        nonlocal updates
        updates += 1
        user = _user(actor, f"Operator {actor}", "uk" if actor == 1006 else "en")
        await handle_callback(
            _callback_update(bot, user, data, update_id=updates, message_id=900),
            contexts[actor],
        )
        return bot.latest("edit") if bot.count("edit") else {}

    if register:
        user = _user(CONTROLLER, "Coalition Controller", "en")
        await start(
            _message_update(bot, user, "/start", update_id=1), contexts[CONTROLLER]
        )
        updates += 1
        _require(
            db.is_player_registered(CONTROLLER), "Modern routed registration failed"
        )
    elif activate:
        await click(ADMIN, "admin:spirits")
        await click(ADMIN, "admin:spirits:list")
        await click(
            ADMIN,
            _button_callback(
                bot.latest("edit")["reply_markup"], contains="modern-seasonal"
            ),
        )
        await click(
            ADMIN,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Activate"),
        )
        _require(
            db.snapshot()["spirits"]["modern-seasonal"]["active"],
            "Routed Admin Spirit activation failed",
        )
    elif resolution is not None:
        # A real branch request is rendered, bound and approved using emitted callbacks.
        await click(CONTROLLER, f"r:v:{resolution['id']}")
        markup = bot.latest("edit")["reply_markup"]
        selector = next(
            b.callback_data
            for row in markup.inline_keyboard
            for b in row
            if str(b.callback_data).startswith("r:x:")
        )
        await click(CONTROLLER, selector)
        await click(
            CONTROLLER,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Dalmatia"),
        )
        await click(
            CONTROLLER,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Invest"),
        )
        # Target branches first store the proposed option, then require confirmation.
        if db.snapshot()["resolutions"][resolution["id"]]["current_stage"] == 0:
            await click(
                CONTROLLER,
                _button_callback(
                    bot.latest("edit")["reply_markup"], contains="Confirm"
                ),
            )
        request = db.snapshot()["resolutions"][resolution["id"]]
        _require(
            request["current_stage"] == 1 and request["status"] == "pending",
            "Routed branch did not enter Country Approval",
        )
        before = db.snapshot()
        await click(1006, f"r:v:{resolution['id']}")
        _require(db.snapshot() == before, "Non-partner Resolution view mutated state")
        stage = request["stages"][request["current_stage"]]
        _require(
            ResolutionService(db, config=config)
            .respond(
                resolution_id=request["id"],
                expected_revision=request["revision"],
                stage_id=stage["id"],
                expected_stage_revision=request["stage_revision"],
                option_id="accept",
                actor_user_id=1006,
            )
            .status
            == "unauthorized",
            "Non-partner approved a foreign country request",
        )
        _require(db.snapshot() == before, "Unauthorized approval mutated state")
        await click(1007, f"r:v:{resolution['id']}")
        await click(
            1007,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Accept"),
        )
        _require(
            db.snapshot()["resolutions"][resolution["id"]]["current_stage"] == 2,
            "Country Approval did not advance to Admin Approval",
        )
        await click(SYSADMIN, f"r:v:{resolution['id']}")
        await click(
            SYSADMIN,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Accept"),
        )
        _require(
            db.snapshot()["resolutions"][resolution["id"]]["status"] == "resolved",
            "Routed Admin Approval did not resolve",
        )
    elif sign_trade is not None:
        for actor in (CONTROLLER, 1006, 1007):
            await click(actor, f"trade:sign:{sign_trade}")
            if actor != 1007:
                _require(
                    sign_trade not in db.snapshot()["completed_trades"],
                    "Trade executed before all controllers signed",
                )
        _require(
            sign_trade in db.snapshot()["completed_trades"],
            "Routed signed trade did not commit",
        )
        await click(CONTROLLER, f"trade:sign:{sign_trade}")
        _require(
            len(db.snapshot()["completed_trades"]) == 1,
            "Repeated trade signature duplicated completion",
        )
    elif history:
        await click(CONTROLLER, "menu:trades")
        await click(CONTROLLER, "trade:list")
        _require(bot.count("edit") >= 2, "Trade list route did not render")
    else:
        await click(CONTROLLER, "menu:my_country")
        await click(
            CONTROLLER,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Cyrene"),
        )
        text = str(bot.latest("edit").get("text", ""))
        _require(
            "Keep the coalition supplied." in text and "modern deterministic" in text,
            "Country goal or description missing from routed view",
        )
        await click(
            CONTROLLER,
            _button_callback(
                bot.latest("edit")["reply_markup"], contains="Control decisions"
            ),
        )
        await click(
            CONTROLLER,
            _button_callback(bot.latest("edit")["reply_markup"], contains="#1"),
        )
        _require(
            db.snapshot()["control_decision_choices"]["Cyrene"]["number"] == 1,
            "Modern Decision not selected by real route",
        )
        await click(1006, "menu:my_country")
        heading = (
            contexts[1006]
            .application.bot_data["i18n"]
            .get_translator("uk")("country", "resources_heading")
        )
        _require(
            heading in str(bot.latest("edit").get("text", "")),
            "Modern UK country view not localized",
        )
        before = db.snapshot()
        await click(1008, "admin:panel")
        await click(1008, "sysadmin:panel")
        _require(
            db.snapshot() == before,
            "Unauthorized Admin/SysAdmin route changed game state",
        )
        await click(ADMIN, "admin:panel")
        await click(ADMIN, "admin:triggers")
        await click(ADMIN, "admin:resource_caps")
        await click(ADMIN, "admin:globals")
        before = db.snapshot()
        await click(ADMIN, "admin:countries_table")
        for screen in ("check_country", "national_goal", "country_description"):
            await click(ADMIN, f"admin:{screen}")
            await click(
                ADMIN,
                _button_callback(bot.latest("edit")["reply_markup"], contains="Cyrene"),
            )
            _require(
                "Cyrene" in str(bot.latest("edit").get("text", "")),
                f"Admin {screen} did not render selected country",
            )
        _require(db.snapshot() == before, "Admin country views changed game state")
        await click(SYSADMIN, "sysadmin:panel")
        await click(SYSADMIN, "sysadmin:self_test")
        _require(
            "_sysadmin_self_test_task" not in contexts[SYSADMIN].application.bot_data,
            "Self-test confirmation recursively started another simulator",
        )
        # Exercise the multi-country origin selector without sending a draft.
        await click(CONTROLLER, "trade:start")
        await click(
            CONTROLLER,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Cyrene"),
        )
        await click(
            CONTROLLER,
            _button_callback(bot.latest("edit")["reply_markup"], contains="Dalmatia"),
        )
        _require(
            contexts[CONTROLLER].user_data["trade_draft"]["origin"] == "Cyrene",
            "Trade route lost selected origin",
        )
        await click(1008, "trade:start")
        _require(
            "trade_draft" not in contexts[1008].user_data,
            "Blocked country got a trade draft",
        )

    return {
        "telegram_routing_ns": perf_counter_ns() - started,
        "telegram_updates": updates,
        "telegram_sends": bot.count("send"),
        "telegram_edits": bot.count("edit"),
        "telegram_answers": bot.count("answer"),
    }


def run_current_campaign(initial: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """Use the fixture's rich subset through real bootstrap/services/routing."""
    records = []
    for name in COUNTRIES:
        record = deepcopy(initial["countries"][name])
        record.pop("players")
        records.append(record)
    config = BotConfig(
        bot_token="123456:isolated",
        admins=[ADMIN],
        sysadmins=[SYSADMIN],
        enable_i18n=True,
        default_language="en",
        languages={
            "en": {"name": "English", "flag": "🇬🇧"},
            "uk": {"name": "Українська", "flag": "🇺🇦"},
        },
        resource_caps=initial["resource_caps"],
        campaign_bootstrap={
            "dataset_id": "diagnostic-modern:v1",
            "countries": records,
            "control_decisions": {
                name: initial["control_decisions"].get(name, []) for name in COUNTRIES
            },
            "spirits": initial["spirits"],
            "trigger_definitions": initial["trigger_definitions"],
        },
    )
    started = perf_counter_ns()
    path.unlink(missing_ok=True)
    db = _SimulationDatabase(path=path, remote_mirror=None)
    instances = [db]
    _require(
        initialise_from_config(config, db) == "applied", "Modern bootstrap not applied"
    )
    _require(
        db.snapshot()["event_facts"] == {}
        and db.snapshot()["trigger_occurrences"] == {},
        "Bootstrap unexpectedly executed opening sources",
    )
    receipt = {"dataset_id": "diagnostic-modern:v1"}
    _require(
        db.snapshot()["campaign_bootstrap_receipt"] == receipt,
        "Bootstrap receipt missing",
    )
    initialization_ns = perf_counter_ns() - started
    counts: dict[str, int] = {
        "modern_countries": 4,
        "modern_players": 5,
        "bootstrap_installs": 1,
        "persistence_reloads": 0,
    }
    timings = {
        "initialization_load_ns": initialization_ns,
        "persistence_reload_ns": 0,
        "telegram_routing_ns": 0,
        "trigger_processing_ns": 0,
        "resolution_processing_ns": 0,
        "purchase_ns": 0,
        "deal_purchase_ns": 0,
        "trade_ns": 0,
        "admin_operation_ns": 0,
    }
    checkpoints: list[str] = []
    moves = []

    def route(**kwargs):
        result = asyncio.run(_routes(db, config, **kwargs))
        timings["telegram_routing_ns"] += result.pop("telegram_routing_ns")
        for key, value in result.items():
            counts[key] = counts.get(key, 0) + value

    def reload():
        nonlocal db
        before = db.snapshot()
        # The persisted normalizer intentionally omits empty Decision lists.
        before["control_decisions"] = {
            name: entries
            for name, entries in before["control_decisions"].items()
            if entries
        }
        stamp = perf_counter_ns()
        db = _SimulationDatabase(path=path, remote_mirror=None)
        instances.append(db)
        restored = db.snapshot()
        changed = [
            key
            for key in set(before) | set(restored)
            if before.get(key) != restored.get(key)
        ]
        _require(not changed, f"Modern pending/state reload changed: {changed}")
        bytes_before = path.read_bytes()
        _require(
            initialise_from_config(config, db) == "already_applied",
            "Bootstrap receipt reapplied",
        )
        _require(
            db.snapshot() == before and path.read_bytes() == bytes_before,
            "Bootstrap repeated startup mutated state",
        )
        timings["persistence_reload_ns"] += perf_counter_ns() - stamp
        counts["persistence_reloads"] += 1

    def balance(country, resource):
        record = db.snapshot()["countries"][country]
        return record["extra_resources"].get(
            resource, record["resources"].get(resource, 0)
        )

    def signal(name, expected):
        _require(
            balance("Cyrene", "signal_" + name) == expected,
            f"Modern {name} source count expected {expected}",
        )

    def select(country, number, expected="saved"):
        result = DecisionWarService(db).select_decision(country=country, number=number)
        _require(
            result.status == expected,
            f"Modern {country} Decision {number}: {result.status}",
        )
        counts["control_decision_attempts"] = (
            counts.get("control_decision_attempts", 0) + 1
        )

    def advance():
        result, timing = _move_timing(db)
        _require(not result.failed_decisions, "Modern move failed selected Decisions")
        moves.append(timing)
        counts["control_decisions_applied"] = counts.get(
            "control_decisions_applied", 0
        ) + len(result.applied_decisions)
        counts["scheduled_effects_applied"] = counts.get(
            "scheduled_effects_applied", 0
        ) + len(result.applied_scheduled_effects)
        return result

    db.add_admin(ADMIN)
    db.add_sysadmin(SYSADMIN)
    db.set_registration_password_required(False)
    db.set_tradable_resources(
        ["money", "steel", "oil", "divisions", "ships", "influence"]
    )
    for effect in initial["scheduled_campaign_effects"]:
        if effect["id"] == "modern-aid":
            db.upsert_scheduled_effect(effect)
    for modifier in initial["campaign_modifiers"]:
        if modifier["id"] == "modern-wartime":
            db.upsert_campaign_modifier(modifier)
    route(register=True)
    ownership = OwnershipService(db, can_manage=lambda actor: actor == ADMIN)
    for actor, countries in (
        (CONTROLLER, ("Cyrene", "Dalmatia")),
        (1006, ("Cyrene",)),
        (1007, ("Dalmatia",)),
        (1008, ("Estoria",)),
        (1009, ("Faron",)),
    ):
        db.register_player(actor, name=f"Operator {actor}")
        for country in countries:
            _require(
                ownership.assign_one(
                    actor_id=ADMIN, user_id=actor, country=country
                ).status
                == "assigned",
                "Modern authorized assignment failed",
            )
    db.set_player_language(1006, "uk")
    _require(
        ownership.assign_one(actor_id=1008, user_id=1008, country="Cyrene").status
        == "forbidden",
        "Ownership authorization bypass",
    )
    _require(
        ownership.remove_one(actor_id=ADMIN, user_id=1009, country="Faron").status
        == "removed",
        "Modern unassignment failed",
    )
    _require(
        db.list_players_for_country("Faron") == [],
        "Reverse ownership retained removed player",
    )
    ownership.assign_one(actor_id=ADMIN, user_id=1009, country="Faron")
    _require(
        db.get_player_countries(CONTROLLER) == ["Cyrene", "Dalmatia"],
        "Multi-country ownership lost",
    )
    _require(
        db.list_players_for_country("Cyrene") == [CONTROLLER, 1006],
        "Multi-controller ownership lost",
    )
    route()
    counts["control_decision_attempts"] = 1
    checkpoints.append("registration_ownership_routes")

    stamp = perf_counter_ns()
    triggers = TriggerService(db, config=config)
    _require(
        triggers.initialize_campaign(actor_user_id=1008) == "unauthorized",
        "Player initialized campaign",
    )
    _require(
        triggers.initialize_campaign(actor_user_id=ADMIN) == "initialized",
        "Explicit opening failed",
    )
    _require(
        triggers.initialize_campaign(actor_user_id=ADMIN) == "already_initialized",
        "Opening duplicated",
    )
    signal("opening", 1)
    signal("blocked", 0)
    _require(
        next(
            r
            for r in db.snapshot()["trigger_occurrences"].values()
            if r["trigger"]["id"] == "modern-blocked"
        )["status"]
        == "skipped",
        "False Spirit condition did not skip Trigger",
    )
    timings["trigger_processing_ns"] += perf_counter_ns() - stamp
    stamp = perf_counter_ns()
    AdminResourceService(db).adjust_single(
        country="Cyrene", resource="happiness", delta=20
    )
    fact = next(
        f
        for f in db.snapshot()["event_facts"].values()
        if f["kind"] == "resource_changed" and f["payload"]["resource"] == "happiness"
    )
    _require(
        (fact["payload"]["requested_delta"], fact["payload"]["applied_delta"])
        == (20, 5),
        "Requested capped happiness fact incorrect",
    )
    signal("requested", 2)
    counts["admin_resource_adjustments"] = 1
    timings["admin_operation_ns"] += perf_counter_ns() - stamp

    stamp = perf_counter_ns()
    country = CountryService(db)
    for resource, price, cost in (
        ("factories", 200, 200),
        ("military_factories", 250, 250),
    ):
        result = country.purchase_building_for_player(
            actor_user_id=CONTROLLER,
            country="Cyrene",
            resource=resource,
            base_prices={resource: price},
            global_modifiers={},
            modifier_key=None,
        )
        _require(
            result.status == "success" and result.cost == cost,
            "Modern building purchase cost",
        )
    before = db.snapshot()
    _require(
        country.purchase_building_for_player(
            actor_user_id=CONTROLLER,
            country="Cyrene",
            resource="military_factories",
            base_prices={"military_factories": 250},
            global_modifiers={},
            modifier_key=None,
            quantity=1000,
        ).status
        == "insufficient",
        "Unaffordable construction accepted",
    )
    _require(db.snapshot() == before, "Rejected construction mutated balances or facts")
    signal("construction", 1)
    _require(
        country.purchase_building(
            country="Cyrene",
            resource="factories",
            base_prices={"factories": 200},
            global_modifiers={},
            modifier_key=None,
        ).status
        == "capped",
        "Fixed construction cap not rejected",
    )
    _require(
        country.purchase_building(
            country="Dalmatia",
            resource="shipyards",
            base_prices={"shipyards": 250},
            global_modifiers={},
            modifier_key=None,
        ).status
        == "disabled",
        "Disabled construction accepted",
    )
    _require(
        country.purchase_building_for_player(
            actor_user_id=1008,
            country="Cyrene",
            resource="factories",
            base_prices={"factories": 200},
            global_modifiers={},
            modifier_key=None,
        ).status
        == "unauthorized",
        "Foreign player construction accepted",
    )
    timings["purchase_ns"] += perf_counter_ns() - stamp
    counts["building_purchases"] = 2

    stamp = perf_counter_ns()

    def deal(id, quantity, status):
        _require(
            CountryService(db)
            .purchase_deal_for_player(
                actor_user_id=CONTROLLER,
                country="Cyrene",
                deal_id=id,
                quantity=quantity,
            )
            .status
            == status,
            f"Modern Deal {id}: expected {status}",
        )

    deal("modern-oil", 2, "success")
    deal("modern-oil", 1, "limit")
    deal("modern-volunteers", 2, "success")
    deal("modern-steel", 6, "capped")
    deal("modern-steel", 5, "success")
    _require(
        db.snapshot()["countries"]["Cyrene"]["cap_exempt"]
        == {"divisions": 40, "ships": 2},
        "Exempt Deal outputs were lost or capped",
    )
    signal("exempt", 2)
    timings["deal_purchase_ns"] += perf_counter_ns() - stamp
    counts["deal_purchases"] = 3
    checkpoints.append("caps_deals_requested_construction_facts")

    stamp = perf_counter_ns()
    trade_service = TradeService(db)
    before = db.snapshot()
    try:
        trade_service.create(
            from_country="Cyrene",
            to_country="Estoria",
            offer_from={"money": 1},
            offer_to={},
            trade_type="standard",
            timeout_seconds=3600,
            actor_user_id=CONTROLLER,
        )
    except ValueError as error:
        _require(str(error) == "trade_blocked", "Unexpected blocked-trade error")
    else:
        _require(False, "Restricted trade was accepted")
    _require(db.snapshot() == before, "Rejected trade mutated game state")
    trade = trade_service.create(
        from_country="Cyrene",
        to_country="Dalmatia",
        offer_from={"money": 10},
        offer_to={"oil": 1},
        trade_type="standard",
        timeout_seconds=3600,
        actor_user_id=CONTROLLER,
    )
    _require(
        set(trade.signatures["Cyrene"]) == {CONTROLLER, 1006}
        and set(trade.signatures["Dalmatia"]) == {CONTROLLER, 1007},
        "Trade signature electorate incorrect",
    )
    route(sign_trade=trade.trade_id)
    route(history=True)
    signal("trade", 1)
    _require(
        db.snapshot()["completed_trades"][trade.trade_id]["provenance"] == "committed",
        "Completed trade ledger not authoritative",
    )
    timings["trade_ns"] += perf_counter_ns() - stamp
    counts["trade_executions"] = 1
    counts["trade_signatures"] = 3
    select("Cyrene", 3, "conditions_not_met")
    checkpoints.append("trade_controllers_ledger_history")

    route(activate=True)
    signal("activation", 1)
    _require_close(
        resolve_effective_modifiers(db.snapshot(), "Cyrene")["factory_cost_multiplier"],
        0.5,
        "Active Spirit purchase modifier missing",
    )
    before_money = balance("Cyrene", "money")
    select("Faron", 1)
    advance()
    _require(
        # Full happiness doubles the Spirit-adjusted 120 factory income;
        # scheduled aid remains an independent +2.
        balance("Cyrene", "money") - before_money == 242,
        "Modern Spirit production/scheduled aid",
    )
    _require(
        balance("Cyrene", "influence") == 7 and balance("Dalmatia", "oil") == 13,
        "Immediate exact/local/foreign Decision effects incorrect",
    )
    _require(
        balance("Faron", "factories") == 0,
        "Mandatory negative effect did not clamp at zero",
    )
    _require(
        db.snapshot()["countries"]["Faron"]["cap_exempt"]
        == {"divisions": 5, "ships": 4},
        "Typed cap-exempt addition or exact assignment failed",
    )
    _require(
        db.snapshot()["spirits"]["modern-retire"]["active"] is False,
        "Decision Spirit deactivation effect failed",
    )
    signal("decision", 1)
    signal("delayed", 0)
    _require(
        any(
            r["trigger"]["id"] == "modern-delayed" and r["status"] == "pending"
            for r in db.snapshot()["trigger_occurrences"].values()
        ),
        "Delayed v1 occurrence was not persisted pending",
    )
    pending = [
        r for r in db.snapshot()["resolutions"].values() if r["status"] == "pending"
    ]
    _require(
        len(pending) == 1 and pending[0]["available_move"] == 2,
        "Recurring tick did not produce current request",
    )
    _require(
        db.set_scheduled_effect_enabled("modern-aid", False), "Schedule disable failed"
    )
    reload()
    select("Cyrene", 1)
    before_money = balance("Cyrene", "money")
    advance()
    _require(
        balance("Cyrene", "money") - before_money == 240,
        "Disabled schedule still paid aid",
    )
    _require(
        db.set_scheduled_effect_enabled("modern-aid", True),
        "Schedule reactivation failed",
    )
    signal("delayed", 1)
    _require(
        counts_for_country(db.snapshot(), "Cyrene")[1] == 2,
        "Finite Decision history count",
    )
    select("Cyrene", 1, "already_used")
    select("Cyrene", 3)
    before_money = balance("Cyrene", "money")
    advance()
    _require(
        balance("Cyrene", "money") - before_money == 242,
        "Reactivated schedule did not pay aid",
    )
    signal("delayed", 2)
    select("Cyrene", 3)
    advance()
    _require(
        counts_for_country(db.snapshot(), "Cyrene")[3] == 2,
        "Unlimited Decision not repeatable",
    )
    select("Cyrene", 2)
    advance()
    request = next(
        r
        for r in db.snapshot()["resolutions"].values()
        if r["source"]["kind"] == "control_decision"
    )
    _require(
        request["available_move"] == 6 and request["status"] == "pending",
        "Deferred Decision request missing",
    )
    reload()
    before_divisions = balance("Dalmatia", "divisions")
    stamp = perf_counter_ns()
    route(resolution=request)
    _require(
        balance("Dalmatia", "divisions") == before_divisions + 5,
        "Bound foreign branch effect missing",
    )
    _require(
        balance("Cyrene", "support") == 3,
        "Branch/Country Approval effects did not commit together",
    )
    service = ResolutionService(db, config=config, clock=lambda: 1700000000.0)
    before = db.snapshot()
    stage = request["stages"][0]
    _require(
        service.respond(
            resolution_id=request["id"],
            expected_revision=request["revision"],
            stage_id=stage["id"],
            expected_stage_revision=request["stage_revision"],
            option_id="invest",
            actor_user_id=CONTROLLER,
        ).status
        == "already_resolved",
        "Terminal branch applied twice",
    )
    _require(db.snapshot() == before, "Terminal response retry mutated state")
    timings["resolution_processing_ns"] += perf_counter_ns() - stamp
    checkpoints.append("decisions_history_branches_approvals_pending_reload")

    # A later tick remains independent while earlier requests are still pending.
    ticks = [
        r
        for r in db.snapshot()["resolutions"].values()
        if r["source"]["kind"] == "trigger"
    ]
    _require(
        len(ticks) == 5 and len({r["source"]["use_id"] for r in ticks}) == 5,
        "Recurring requests were merged or duplicated",
    )
    SpiritService(db, config=config).set_active(
        actor_user_id=ADMIN,
        spirit_id="modern-seasonal",
        active=False,
        expected_revision=2,
    )
    advance()
    _require(
        len(db.snapshot()["resolutions"]) == 6, "Inactive Spirit created another tick"
    )
    for r in ticks:
        _require(
            service.respond(
                resolution_id=r["id"],
                expected_revision=r["revision"],
                stage_id="choice",
                expected_stage_revision=r["stage_revision"],
                option_id="yes",
                actor_user_id=CONTROLLER,
            ).status
            == "resolved",
            "Accepted tick could not resolve after Spirit deactivation",
        )
    SpiritService(db, config=config).set_active(
        actor_user_id=ADMIN,
        spirit_id="modern-seasonal",
        active=True,
        expected_revision=3,
    )
    signal("activation", 1)
    _require(
        len(db.snapshot()["resolutions"]) == 7,
        "Reactivation did not create eligible independent tick",
    )
    SpiritService(db, config=config).set_active(
        actor_user_id=ADMIN,
        spirit_id="modern-seasonal",
        active=False,
        expected_revision=4,
    )
    checkpoints.append("spirit_recurring_lifecycle_no_transition_replay")

    stamp = perf_counter_ns()
    wars = DecisionWarService(db, clock=lambda: 1700000000.0)
    first = wars.start_war("Cyrene", "Dalmatia")
    _require(
        first["id"] == "war 0" and first["started_move"] == 7,
        "Stable war occurrence start",
    )
    signal("warstart", 1)
    _require_close(
        resolve_effective_modifiers(db.snapshot(), "Cyrene")["factory_production"],
        1.8,
        "Conditional wartime modifier did not activate",
    )
    _require(
        WtRuleService(db, config=config).set_world_war(
            actor_user_id=1008, expected=0, value=1
        )
        == "unauthorized",
        "Player toggled independent World War",
    )
    _require(
        WtRuleService(db, config=config).set_world_war(
            actor_user_id=ADMIN, expected=0, value=1
        )
        == "updated",
        "Admin World War transition failed",
    )
    signal("worldwar", 1)
    signal("worldwaractive", 1)
    advance()
    signal("duration", 1)
    _require(
        db.snapshot()["countries"]["Estoria"]["can_trade"] is True
        and db.snapshot()["spirits"]["modern-access-spirit"]["active"] is True,
        "Opening-move trade-access or Spirit activation effect failed",
    )
    _require(
        evaluate_tree(
            {"war_duration": {"country": "acting", "op": ">=", "moves": 2}},
            db.snapshot(),
            EvaluationContext("Cyrene", 8),
        ),
        "War age condition did not see active occurrence",
    )
    _require(
        wars.end_war("Cyrene", "Dalmatia", occurrence_id=first["id"]) is not None,
        "War ending failed",
    )
    _require_close(
        resolve_effective_modifiers(db.snapshot(), "Cyrene")["factory_production"],
        1.2,
        "Conditional wartime modifier did not stop at peace",
    )
    second = wars.start_war("Cyrene", "Dalmatia")
    _require(
        second["id"] == "war 1" and second["started_move"] == 8,
        "War restart reused occurrence or age",
    )
    signal("warstart", 2)
    signal("warend", 1)
    _require(
        not evaluate_tree(
            {"war_duration": {"country": "acting", "op": ">=", "moves": 2}},
            db.snapshot(),
            EvaluationContext("Cyrene", 8),
        ),
        "Restarted war retained old age",
    )
    WtRuleService(db, config=config).set_world_war(
        actor_user_id=ADMIN, expected=1, value=0
    )
    WtRuleService(db, config=config).set_world_war(
        actor_user_id=ADMIN, expected=0, value=1
    )
    signal("worldwar", 1)
    db.update_global({"tension": 25})
    signal("threshold", 1)
    _require(
        set(db.snapshot()["wt_threshold_receipts"]) == {"25"},
        "Modern WT threshold receipt missing",
    )
    _require(
        db.snapshot()["world_war"] == 1,
        "WT overwrote independently maintained World War",
    )
    timings["trigger_processing_ns"] += perf_counter_ns() - stamp
    checkpoints.append("war_transition_restart_age_conditions")

    effect = next(
        e for e in initial["scheduled_campaign_effects"] if e["id"] == "modern-aid"
    )
    modifier = next(
        e for e in initial["campaign_modifiers"] if e["id"] == "modern-wartime"
    )
    # Disable through the persisted API, then verify effective state after reload.
    _require(
        db.set_scheduled_effect_enabled(effect["id"], False), "Schedule disable failed"
    )
    _require(
        db.set_campaign_modifier_enabled(modifier["id"], False),
        "Conditional modifier disable failed",
    )
    _require_close(
        resolve_effective_modifiers(db.snapshot(), "Cyrene")["factory_production"],
        1.2,
        "Disabled conditional modifier remained effective",
    )
    reload()
    _require(
        db.get_scheduled_effect(effect["id"])["enabled"] is False,
        "Schedule disable not persistent",
    )
    _require(
        db.get_campaign_modifier(modifier["id"])["enabled"] is False,
        "Modifier disable not persistent",
    )
    # Delete a used definition: retained history must not cause restoration.
    _require(db.delete_control_decision("Faron", 1), "Decision deletion failed")
    reload()
    _require(
        db.list_control_decisions("Faron") == [],
        "Bootstrap restored deleted definition",
    )
    checkpoints.append("scheduled_modifier_disable_bootstrap_no_restore")

    final = db.snapshot()
    for record in final["trigger_occurrences"].values():
        _require(
            record["status"] in {"applied", "skipped", "dispatched"},
            f"Trigger occurrence not terminal: {record['trigger']['id']}",
        )
    counts.update(
        local_database_saves=sum(instance.save_count for instance in instances),
        modern_moves=len(moves),
        trigger_occurrences=len(final["trigger_occurrences"]),
        event_facts=len(final["event_facts"]),
        resolutions_created=len(final["resolutions"]),
        resolutions_resolved=sum(
            r["status"] == "resolved" for r in final["resolutions"].values()
        ),
        remote_uploads=0,
        remote_downloads=0,
    )
    timings["persistence_save_ns"] = sum(
        instance.save_duration_ns for instance in instances
    )
    return {
        "state": stable_campaign_state(final),
        "checkpoints": checkpoints,
        "moves": moves,
        "operation_counts": counts,
        "timings_ns": timings,
    }
