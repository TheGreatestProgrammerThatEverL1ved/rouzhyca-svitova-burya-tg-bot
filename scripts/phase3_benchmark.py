#!/usr/bin/env python3
"""Reproducible Phase 3 microbenchmarks for representative game state.

The utility deliberately stays below Telegram/E2E level. It constructs isolated
state programmatically, disables R2 environment configuration, and uses temporary
directories for every persistence measurement.
"""
from __future__ import annotations

import argparse
import cProfile
from copy import deepcopy
from dataclasses import dataclass
import gc
import json
import math
import os
from pathlib import Path
import platform
import pstats
import statistics
import sys
import tempfile
import time
import tracemalloc
from typing import Any, Callable, Iterable


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot.application.countries import CountryService
from bot.application.moves import MoveService
from bot.application.trades import TradeService
from bot.database import DEFAULT_DB, Database, fresh_country_record
from bot.domain.campaign_effects import apply_scheduled_effects
from bot.domain.campaign_modifiers import (
    SUPPORTED_MODIFIER_KEYS,
    resolve_all_effective_modifiers,
)
from bot.domain.economy import enforce_caps
from bot.domain.moves import resolve_move
from bot.models import Trade
from bot.persistence import JsonStore
from bot.presentation import describe_country, format_trade_summary
from bot.utils import build_country, trade_to_record


R2_ENVIRONMENT_VARIABLES = (
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET",
    "R2_ENDPOINT_URL",
    "R2_REGION",
    "R2_PREFIX",
)
CAPS: dict[str, dict[str, Any]] = {
    "happiness": {"min": 0, "max": 100},
    "factories": {"min": 0, "max": 24},
    "military_factories": {"min": 0, "max": 18},
    "shipyards": {"min": 0, "max": 12},
    "divisions": {"min": 0, "max": 900, "per_resource": {"steel": 4.0}},
    "ships": {"min": 0, "max": 450, "per_resource": {"oil": 2.0}},
}


@dataclass(frozen=True)
class Scenario:
    name: str
    countries: int
    players: int
    modifiers: int
    scheduled_effects: int
    trades: int
    wars: int
    state: dict[str, Any]


@dataclass(frozen=True)
class Measurement:
    scenario: str
    operation: str
    warmups: int
    iterations: int
    median_ms: float
    p95_ms: float
    maximum_ms: float


class CountingMirror:
    def __init__(self, delay_seconds: float = 0.0) -> None:
        self.delay_seconds = delay_seconds
        self.downloads = 0
        self.uploads = 0

    def download_to_file(self, key: str, path: Path) -> bool:
        self.downloads += 1
        return False

    def upload_file(self, path: Path, key: str) -> bool:
        self.uploads += 1
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        return True


def _trade_record(
    trade_id: str,
    origin: str,
    target: str,
    origin_players: Iterable[int],
    target_players: Iterable[int],
) -> dict[str, Any]:
    trade = Trade(
        trade_id=trade_id,
        from_country=origin,
        to_country=target,
        offer_from={"money": 150, "steel": 10},
        offer_to={"oil": 8},
        signatures={
            origin: {player: False for player in origin_players},
            target: {player: False for player in target_players},
        },
        created_at=1_700_000_000.0,
        expires_at=1_700_003_600.0,
        trade_type="standard",
    )
    return trade_to_record(trade)


def build_scenario(name: str, country_count: int, player_count: int) -> Scenario:
    state = deepcopy(DEFAULT_DB)
    state["global_variables"] = {
        "tension": 8,
        "move_number": 6,
        "world_market": 120,
        "war_support": 55,
    }
    state["tradable_resources"] = ["money", "steel", "oil", "uranium"]
    state["resource_caps"] = deepcopy(CAPS)
    state["settings"]["enable_i18n"] = True
    state["settings"]["default_language"] = "uk"
    state["admins"] = [900_001, 900_002]
    state["sysadmins"] = [900_001]

    country_names = [f"Country {index:02d}" for index in range(country_count)]
    players_by_country: dict[str, list[int]] = {country: [] for country in country_names}
    for index in range(player_count):
        player_id = 100_000 + index
        country = country_names[index % country_count]
        players_by_country[country].append(player_id)
        state["players"][str(player_id)] = {
            "user_id": player_id,
            "countries": [country],
            "registered": True,
            "name": f"Player {index:02d}",
            "language": "uk" if index % 2 == 0 else "en",
        }

    for index, country in enumerate(country_names):
        next_country = country_names[(index + 1) % country_count]
        state["countries"][country] = fresh_country_record({
            "name": country,
            "flag": "🏳️",
            "resources": {
                "money": 5_000 + index * 40,
                "happiness": 62 + index % 25,
                "factories": 8 + index % 8,
                "military_factories": 5 + index % 7,
                "shipyards": 2 + index % 5,
                "divisions": 90 + index * 3,
                "ships": 30 + index * 2,
                "steel": 180 + index * 4,
                "oil": 150 + index * 3,
            },
            "extra_resources": {
                "uranium": 20 + index,
                "influence": 10 + index % 6,
                "research_points": 25 + index % 9,
            },
            "disabled_resources": ["shipyards"] if index % 11 == 0 else [],
            "modifiers": {
                "factory_production": 1.0 + (index % 4) * 0.05,
                "military_factory_production": 1.0 + (index % 3) * 0.05,
                "shipyard_production": 1.0,
                "division_cap_multiplier": 1.0,
                "ship_cap_multiplier": 1.0,
                "factory_cost_multiplier": 1.0 - (index % 3) * 0.05,
            },
            "players": players_by_country[country],
            "deals": [
                {
                    "id": "oil-contract",
                    "label": "Oil contract",
                    "inputs": {"money": 12},
                    "outputs": {"oil": 1},
                    "revision": 1,
                    "max_per_move": 30,
                },
                {
                    "id": "uranium-contract",
                    "label": "Uranium contract",
                    "inputs": {"money": 45},
                    "outputs": {"uranium": 1},
                    "revision": 1,
                    "max_per_move": 5,
                },
            ],
            "national_goal": f"Secure the strategic position of {country}.",
            "description": (
                f"**{country}** is an industrial state with a mixed economy.\n\n"
                "- Maintain resource reserves\n- Support coalition partners"
            ),
        })
        state["control_decisions"][country] = [
            {
                "number": 1,
                "name": "Industrial mobilization",
                "description": "Exchange treasury reserves for production.",
                "enabled": True,
                "max_uses": 0,
                "resource_changes": {"money": -120, "steel": 8},
                "global_changes": {"tension": 1 if index % 7 == 0 else 0},
                "country_resource_changes": {next_country: {"oil": 1}},
                "conditions": [
                    "money >= 1000",
                    "global.tension >= 3",
                    f"{next_country}.oil >= 20",
                ],
            },
            {
                "number": 2,
                "name": "Reserve policy",
                "description": "Preserve strategic stockpiles.",
                "enabled": True,
                "max_uses": 2,
                "resource_changes": {"happiness": 2},
                "global_changes": {},
                "country_resource_changes": {},
                "conditions": ["steel >= 100"],
            },
        ]
        state["control_decision_choices"][country] = {"number": 1, "move": 6}
        state["control_decision_history"][country] = {"2": index % 2 + 1}

    modifier_definitions: list[dict[str, Any]] = []
    modifiers_per_country = 4
    for index, country in enumerate(country_names):
        for offset in range(modifiers_per_country):
            key = SUPPORTED_MODIFIER_KEYS[(index + offset) % len(SUPPORTED_MODIFIER_KEYS)]
            if offset == 0:
                target_mode = "one"
                targets = [country]
            elif offset == 1:
                target_mode = "selected"
                targets = [
                    country,
                    country_names[(index + 3) % country_count],
                    country_names[(index + 7) % country_count],
                ]
            else:
                target_mode = "all"
                targets = []
            modifier_definitions.append(
                {
                    "id": f"modifier-{index:02d}-{offset}",
                    "name": f"Campaign modifier {index:02d}-{offset}",
                    "enabled": not (offset == 3 and index % 5 == 0),
                    "target_mode": target_mode,
                    "target_countries": targets,
                    "modifier_key": key,
                    "multiplier": 1.02 + offset * 0.01,
                    "conditions": [
                        "money >= 1000",
                        "global.tension >= 3",
                        f"{country_names[(index + 1) % country_count]}.oil >= 20",
                    ],
                }
            )
    state["campaign_modifiers"] = modifier_definitions

    effect_definitions: list[dict[str, Any]] = []
    country_effect_count = max(2, country_count // 2)
    for index in range(country_effect_count):
        target_mode = "all" if index % 3 else "selected"
        targets = [] if target_mode == "all" else [
            country_names[index % country_count],
            country_names[(index + 4) % country_count],
        ]
        effect_definitions.append(
            {
                "id": f"country-effect-{index:02d}",
                "name": f"Country effect {index:02d}",
                "enabled": True,
                "scope": "country",
                "target_mode": target_mode,
                "target_countries": targets,
                "start_move": 2,
                "end_move": 20,
                "every_moves": 2,
                "conditions": ["money >= 500", "global.tension >= 2"],
                "resource_changes": {"money": 25, "happiness": 1},
                "global_changes": {},
            }
        )
    global_effect_count = max(1, country_count // 8)
    for index in range(global_effect_count):
        effect_definitions.append(
            {
                "id": f"global-effect-{index:02d}",
                "name": f"Global effect {index:02d}",
                "enabled": True,
                "scope": "global",
                "target_mode": None,
                "target_countries": [],
                "start_move": 1,
                "end_move": None,
                "every_moves": 1,
                "conditions": ["global.tension >= 1"],
                "resource_changes": {},
                "global_changes": {"world_market": -1},
            }
        )
    state["scheduled_campaign_effects"] = effect_definitions

    trade_count = max(2, country_count // 2)
    for index in range(trade_count):
        origin = country_names[index % country_count]
        target = country_names[(index + 1) % country_count]
        trade_id = str(index + 1)
        state["trades"][trade_id] = _trade_record(
            trade_id,
            origin,
            target,
            players_by_country[origin],
            players_by_country[target],
        )
    state["sequence"]["trade_id"] = trade_count + 1
    state["trade_history"] = [
        {**deepcopy(record), "status": "completed"}
        for record in state["trades"].values()
    ]

    war_count = max(1, country_count // 3)
    for index in range(war_count):
        country_a = country_names[index]
        country_b = country_names[-(index + 1)]
        key = f"war {index}"
        state["wars"][key] = {
            "id": key,
            "countries": sorted((country_a, country_b)),
            "started_move": 3,
            "ended_move": 5 if index % 4 == 0 else None,
            "started_at": 1_700_000_000.0 + index,
            "ended_at": None if index % 4 else 1_700_000_500.0 + index,
            "started_by": 900_001,
            "ended_by": 900_002 if index % 4 == 0 else None,
            "start_decisions": {},
            "end_decisions": {},
            "end_reason": "moderated" if index % 4 == 0 else None,
            "end_metadata": {},
        }
    state["sequence"]["war_id"] = war_count

    return Scenario(
        name=name,
        countries=country_count,
        players=player_count,
        modifiers=len(modifier_definitions),
        scheduled_effects=len(effect_definitions),
        trades=trade_count,
        wars=war_count,
        state=state,
    )


def _percentile(samples: list[float], percentile: float) -> float:
    ordered = sorted(samples)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def measure(
    scenario: str,
    operation: str,
    prepare: Callable[[], Any],
    run: Callable[[Any], Any],
    *,
    warmups: int,
    iterations: int,
) -> Measurement:
    for _ in range(warmups):
        run(prepare())
    samples: list[float] = []
    for _ in range(iterations):
        prepared = prepare()
        start = time.perf_counter_ns()
        run(prepared)
        samples.append((time.perf_counter_ns() - start) / 1_000_000)
    return Measurement(
        scenario=scenario,
        operation=operation,
        warmups=warmups,
        iterations=iterations,
        median_ms=statistics.median(samples),
        p95_ms=_percentile(samples, 0.95),
        maximum_ms=max(samples),
    )


def _write_source(path: Path, state: dict[str, Any]) -> None:
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _database_from_state(path: Path, state: dict[str, Any]) -> Database:
    _write_source(path, state)
    return Database(path=path)


def _global_adjustment(database: Database) -> None:
    def mutate(state: dict[str, Any]) -> None:
        for country in state.get("countries", {}).values():
            resources = country.setdefault("resources", {})
            resources["money"] = int(resources.get("money", 0)) + 75
        effective = resolve_all_effective_modifiers(state)
        for country_name, country in state.get("countries", {}).items():
            enforce_caps(country, CAPS, effective.get(country_name, {}))

    database.commit(mutate)


def _trade_for_state(state: dict[str, Any]) -> Trade:
    names = list(state["countries"])
    origin, target = names[0], names[1]
    return Trade(
        trade_id="benchmark-trade",
        from_country=origin,
        to_country=target,
        offer_from={"money": 100, "steel": 5},
        offer_to={"oil": 4},
        signatures={origin: {}, target: {}},
        created_at=1_700_000_000.0,
        expires_at=1_700_003_600.0,
        trade_type="standard",
    )


def _render_payload(state: dict[str, Any]) -> tuple[Any, dict[str, int], Trade]:
    first_name = next(iter(state["countries"]))
    country_payload = deepcopy(state["countries"][first_name])
    country_payload["name"] = first_name
    return build_country(country_payload), state["global_variables"], _trade_for_state(state)


def benchmark_scenario(scenario: Scenario, directory: Path, quick: bool) -> list[Measurement]:
    state = scenario.state
    prefix = scenario.name.replace(" ", "-")
    database_path = directory / f"{prefix}-database.json"
    store_path = directory / f"{prefix}-store.json"
    database = _database_from_state(database_path, state)
    store = JsonStore(store_path, remote_key="benchmark.json")
    render_payload = _render_payload(state)

    fast_iterations = 9 if quick else 31
    medium_iterations = 5 if quick else 15
    io_iterations = 3 if quick else 9
    fast_warmups = 2 if quick else 5
    medium_warmups = 1 if quick else 3
    measurements = [
        measure(
            scenario.name,
            "database_load_normalize",
            lambda: (_write_source(database_path, state), database_path)[1],
            lambda path: Database(path=path),
            warmups=medium_warmups,
            iterations=medium_iterations,
        ),
        measure(
            scenario.name,
            "database_snapshot",
            lambda: database,
            lambda prepared: prepared.snapshot(),
            warmups=fast_warmups,
            iterations=fast_iterations,
        ),
        measure(
            scenario.name,
            "deepcopy_state",
            lambda: state,
            deepcopy,
            warmups=fast_warmups,
            iterations=fast_iterations,
        ),
        measure(
            scenario.name,
            "json_serialize",
            lambda: state,
            lambda prepared: json.dumps(prepared, ensure_ascii=False, indent=2),
            warmups=fast_warmups,
            iterations=fast_iterations,
        ),
        measure(
            scenario.name,
            "json_store_save_local",
            lambda: state,
            store.save,
            warmups=medium_warmups,
            iterations=io_iterations,
        ),
        measure(
            scenario.name,
            "resolve_move_pure",
            lambda: state,
            lambda prepared: resolve_move(prepared, caps=CAPS),
            warmups=medium_warmups,
            iterations=medium_iterations,
        ),
        measure(
            scenario.name,
            "move_service_progress_commit",
            lambda: _database_from_state(database_path, state),
            lambda prepared: MoveService(prepared).progress(
                caps=CAPS, expected_move=state["global_variables"]["move_number"]),
            warmups=medium_warmups,
            iterations=io_iterations,
        ),
        measure(
            scenario.name,
            "resolve_all_effective_modifiers",
            lambda: state,
            resolve_all_effective_modifiers,
            warmups=fast_warmups,
            iterations=fast_iterations,
        ),
        measure(
            scenario.name,
            "apply_scheduled_effects",
            lambda: deepcopy(state),
            lambda prepared: apply_scheduled_effects(
                prepared,
                int(prepared["global_variables"]["move_number"]),
                prepared["scheduled_campaign_effects"],
            ),
            warmups=medium_warmups,
            iterations=medium_iterations,
        ),
        measure(
            scenario.name,
            "enforce_caps_all_countries",
            lambda: deepcopy(state["countries"]),
            lambda countries: [enforce_caps(country, CAPS) for country in countries.values()],
            warmups=fast_warmups,
            iterations=fast_iterations,
        ),
        measure(
            scenario.name,
            "global_resource_adjustment_commit",
            lambda: _database_from_state(database_path, state),
            _global_adjustment,
            warmups=medium_warmups,
            iterations=io_iterations,
        ),
        measure(
            scenario.name,
            "trade_execute_commit",
            lambda: (_database_from_state(database_path, state), _trade_for_state(state)),
            lambda prepared: TradeService(prepared[0]).execute(prepared[1], caps=CAPS),
            warmups=medium_warmups,
            iterations=io_iterations,
        ),
        measure(
            scenario.name,
            "building_purchase_commit",
            lambda: _database_from_state(database_path, state),
            lambda prepared: CountryService(prepared).purchase_building(
                country=next(iter(state["countries"])),
                resource="factories",
                base_prices={"factories": 700},
                global_modifiers={"factories": 1.1},
                modifier_key="factory_cost_multiplier",
            ),
            warmups=medium_warmups,
            iterations=io_iterations,
        ),
        measure(
            scenario.name,
            "deal_purchase_commit",
            lambda: _database_from_state(database_path, state),
            lambda prepared: CountryService(prepared).purchase_deal(
                country=next(iter(state["countries"])),
                deal_id="oil-contract",
                quantity=3,
                move=int(state["global_variables"]["move_number"]),
            ),
            warmups=medium_warmups,
            iterations=io_iterations,
        ),
        measure(
            scenario.name,
            "render_large_country",
            lambda: render_payload,
            lambda prepared: describe_country(prepared[0], prepared[1]),
            warmups=fast_warmups,
            iterations=fast_iterations,
        ),
        measure(
            scenario.name,
            "render_trade_summary",
            lambda: render_payload[2],
            format_trade_summary,
            warmups=fast_warmups,
            iterations=fast_iterations,
        ),
    ]
    return measurements


def measure_save_phases(
    state: dict[str, Any], directory: Path, quick: bool
) -> dict[str, dict[str, float]]:
    iterations = 3 if quick else 9
    samples = {"dump_write": [], "flush": [], "fsync": [], "replace": [], "total": []}
    destination = directory / "save-phases.json"
    for _ in range(iterations):
        descriptor, temporary_name = tempfile.mkstemp(
            dir=directory, prefix=".save-phases.", suffix=".tmp"
        )
        temporary_path = Path(temporary_name)
        total_start = time.perf_counter_ns()
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            start = time.perf_counter_ns()
            json.dump(state, handle, ensure_ascii=False, indent=2)
            after_dump = time.perf_counter_ns()
            handle.flush()
            after_flush = time.perf_counter_ns()
            os.fsync(handle.fileno())
            after_fsync = time.perf_counter_ns()
        before_replace = time.perf_counter_ns()
        temporary_path.replace(destination)
        after_replace = time.perf_counter_ns()
        samples["dump_write"].append((after_dump - start) / 1_000_000)
        samples["flush"].append((after_flush - after_dump) / 1_000_000)
        samples["fsync"].append((after_fsync - after_flush) / 1_000_000)
        samples["replace"].append((after_replace - before_replace) / 1_000_000)
        samples["total"].append((after_replace - total_start) / 1_000_000)
    return {
        key: {
            "iterations": iterations,
            "median_ms": statistics.median(values),
            "p95_ms": _percentile(values, 0.95),
        }
        for key, values in samples.items()
    }


def measure_slow_mirror(state: dict[str, Any], directory: Path, quick: bool) -> dict[str, Any]:
    delay_seconds = 0.025
    mirror = CountingMirror(delay_seconds)
    store = JsonStore(
        directory / "slow-mirror.json",
        remote_mirror=mirror,
        remote_key="benchmark.json",
    )
    measurement = measure(
        "representative",
        "json_store_save_slow_fake_mirror",
        lambda: state,
        store.save,
        warmups=1,
        iterations=3 if quick else 7,
    )
    drained = store.wait_for_remote(5)
    store.shutdown_remote(1)
    return {
        **measurement.__dict__,
        "fake_delay_ms": delay_seconds * 1000,
        "upload_calls_including_warmup": mirror.uploads,
        "remote_drain_completed": drained,
    }


def _count_one_mutation(
    state: dict[str, Any], path: Path, operation: Callable[[Database], Any]
) -> dict[str, int]:
    _write_source(path, state)
    mirror = CountingMirror()
    database = Database(path=path, remote_mirror=mirror)
    database.wait_for_remote(1)
    mirror.downloads = 0
    mirror.uploads = 0
    saves = 0
    original_save = database._store.save

    def counted_save(payload: dict[str, Any]) -> None:
        nonlocal saves
        saves += 1
        original_save(payload)

    database._store.save = counted_save
    operation(database)
    database.wait_for_remote(1)
    result = {"local_saves": saves, "remote_uploads": mirror.uploads}
    database.shutdown_remote(1)
    return result


def persistence_counts(state: dict[str, Any], directory: Path) -> dict[str, dict[str, int]]:
    names = list(state["countries"])
    trade = _trade_for_state(state)
    operations: dict[str, Callable[[Database], Any]] = {
        "move_service_progress": lambda database: MoveService(database).progress(
            caps=CAPS, expected_move=state["global_variables"]["move_number"]),
        "global_resource_adjustment": _global_adjustment,
        "trade_execute": lambda database: TradeService(database).execute(trade, caps=CAPS),
        "building_purchase": lambda database: CountryService(database).purchase_building(
            country=names[0],
            resource="factories",
            base_prices={"factories": 700},
            global_modifiers={"factories": 1.1},
            modifier_key="factory_cost_multiplier",
        ),
        "deal_purchase": lambda database: CountryService(database).purchase_deal(
            country=names[0],
            deal_id="oil-contract",
            quantity=3,
            move=int(state["global_variables"]["move_number"]),
        ),
    }
    return {
        name: _count_one_mutation(state, directory / f"count-{name}.json", operation)
        for name, operation in operations.items()
    }


def peak_memory_bytes(operation: Callable[[], Any]) -> int:
    gc.collect()
    tracemalloc.start()
    operation()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak


def memory_measurements(state: dict[str, Any], directory: Path) -> dict[str, int]:
    database = _database_from_state(directory / "memory.json", state)
    return {
        "database_snapshot": peak_memory_bytes(database.snapshot),
        "resolve_move_pure": peak_memory_bytes(lambda: resolve_move(state, caps=CAPS)),
        "resolve_all_effective_modifiers": peak_memory_bytes(
            lambda: resolve_all_effective_modifiers(state)
        ),
        "apply_scheduled_effects": peak_memory_bytes(
            lambda: apply_scheduled_effects(
                deepcopy(state),
                int(state["global_variables"]["move_number"]),
                state["scheduled_campaign_effects"],
            )
        ),
    }


def run_profile(operation: str) -> int:
    scenario = build_scenario("representative", 25, 50)
    state = scenario.state
    profile = cProfile.Profile()
    if operation == "resolve_move":
        target = lambda: resolve_move(state, caps=CAPS)
    elif operation == "modifiers":
        target = lambda: resolve_all_effective_modifiers(state)
    elif operation == "scheduled_effects":
        target = lambda: apply_scheduled_effects(
            deepcopy(state),
            int(state["global_variables"]["move_number"]),
            state["scheduled_campaign_effects"],
        )
    else:
        raise ValueError(operation)
    profile.enable()
    for _ in range(5):
        target()
    profile.disable()
    pstats.Stats(profile, stream=sys.stdout).strip_dirs().sort_stats("cumulative").print_stats(30)
    return 0


def runtime_context() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "timer": "time.perf_counter_ns",
        "r2_enabled": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Use fewer iterations for a fast smoke run.",
    )
    parser.add_argument(
        "--profile",
        choices=("resolve_move", "modifiers", "scheduled_effects"),
        help="Print a focused cProfile report instead of benchmark JSON.",
    )
    args = parser.parse_args()
    for variable in R2_ENVIRONMENT_VARIABLES:
        os.environ.pop(variable, None)
    if args.profile:
        return run_profile(args.profile)

    scenarios = [
        build_scenario("small", 5, 10),
        build_scenario("representative", 25, 50),
    ]
    with tempfile.TemporaryDirectory(prefix="phase3-benchmark-") as temporary_name:
        directory = Path(temporary_name)
        measurements = [
            measurement
            for scenario in scenarios
            for measurement in benchmark_scenario(scenario, directory, args.quick)
        ]
        representative = scenarios[-1]
        output = {
            "runtime": runtime_context(),
            "mode": "quick" if args.quick else "full",
            "scenarios": [
                {
                    "name": scenario.name,
                    "countries": scenario.countries,
                    "players": scenario.players,
                    "campaign_modifiers": scenario.modifiers,
                    "scheduled_effects": scenario.scheduled_effects,
                    "trades": scenario.trades,
                    "wars": scenario.wars,
                    "json_bytes": len(
                        json.dumps(scenario.state, ensure_ascii=False).encode("utf-8")
                    ),
                }
                for scenario in scenarios
            ],
            "measurements": [measurement.__dict__ for measurement in measurements],
            "representative_save_phases": measure_save_phases(
                representative.state, directory, args.quick
            ),
            "representative_slow_fake_mirror": measure_slow_mirror(
                representative.state, directory, args.quick
            ),
            "representative_persistence_counts": persistence_counts(
                representative.state, directory
            ),
            "representative_peak_memory_bytes": memory_measurements(
                representative.state, directory
            ),
        }
    json.dump(output, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
