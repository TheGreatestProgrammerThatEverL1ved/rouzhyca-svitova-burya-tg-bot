"""Offline shared-notification probe: temporary JSON, fake Telegram, no credentials.

Run: .venv/bin/python scripts/measure_notification_worker.py
Mixed G11-Pb queues: add --mixed; three G11-Sb families: add --triggers
"""
from __future__ import annotations

import asyncio
import argparse
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
from types import SimpleNamespace
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.application.notification_maintenance import NotificationMaintenanceService
from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.application.notification_worker import NotificationWorker, SendFailure
from bot.config import BotConfig
from bot.database import Database
from bot.domain.notification_delivery import DeliveryOperation, transition_delivery
from bot.domain.private_notifications import validate_extension
from bot.domain.ownership import rebuild_reverse_index
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram.private_wt_notifications import PrivateWtTelegramAdapter


def fixture(directory, thresholds, *, production_moves=0, trigger_moves=0, resolution_moves=0):
    db = Database(path=directory / "normal.json", remote_mirror=None, process_owned=True)
    def populate(state):
        state["sysadmins"] = [900]
        state["wt_thresholds"] = {str(n): {"revision": 1, "effects": {
            "money": -100, "divisions": 20, "ships": 10}, "building_base_increment": 1}
            for n in range(1, thresholds + 1)}
        for n in range(10):
            name = f"Synthetic country {n}"
            state["countries"][name] = {"name": name, "players": [], "resources": {
                "money": 100000, "divisions": 10, "ships": 3, "factories": 1,
                "military_factories": 1, "shipyards": 1, "happiness": 80},
                "extra_resources": {}, "modifiers": {}}
            for index in range(2):
                user = 100 + n * 2 + index
                state["players"][str(user)] = {"user_id": user, "countries": [name], "registered": True,
                                               "language": "en" if index == 0 else "uk"}
        state["settings"]["enable_i18n"] = True
        rebuild_reverse_index(state)
    db.commit(populate)
    NotificationMaintenanceService(db).activate_wt(actor_user_id=900, target_path=db.path,
        target_mode="normal", expected_instance_id=None, expected_cutover=None)
    db.update_global({"tension": thresholds})
    if trigger_moves:
        for n in range(10):
            country = f"Synthetic country {n}"
            spirit_id = f"spirit-{n}"
            SpiritService(db).save(actor_user_id=900, candidate=dict(id=spirit_id,
                country=country, name=f"Synthetic Spirit {n}", description="", active=True, modifiers={}))
            TriggerService(db).save(actor_user_id=900, candidate=dict(name="Private source", enabled=True,
                source=dict(kind="spirit_tick", country=country, spirit_id=spirit_id,
                            anchor="campaign", first_move=2, interval_moves=1),
                conditions=[], action=dict(kind="effects", effects=[dict(type="add_resource",
                    target="acting", resource="money", value=7)])))
        ext = db.snapshot()["private_notifications"]
        NotificationMaintenanceService(db).activate_trigger(actor_user_id=900, target_path=db.path,
            target_mode="normal", expected_instance_id=ext["instance_id"], expected_cutover=None)
    if production_moves:
        ext = db.snapshot()["private_notifications"]
        NotificationMaintenanceService(db).activate_production(actor_user_id=900, target_path=db.path,
            target_mode="normal", expected_instance_id=ext["instance_id"], expected_cutover=None)
    if resolution_moves:
        ext = db.snapshot()["private_notifications"]
        NotificationMaintenanceService(db).activate_resolution(actor_user_id=900, target_path=db.path,
            target_mode="normal", expected_instance_id=ext["instance_id"], expected_cutover=None)
        resolutions = ResolutionService(db)
    with db.batch_update():
        for move in range(1, max(production_moves, trigger_moves, resolution_moves) + 1):
            MoveService(db).progress(caps={}, expected_move=move)
            if move <= resolution_moves:
                for n in range(10):
                    country = f"Synthetic country {n}"
                    created = resolutions.create(source_kind="trigger", source_id=f"source-{n}",
                        source_country=country, source_use_id=f"sample:{move}:{n}", source_move=move,
                        source_definition={}, title="Private request", description="Private description",
                        available_move=move, stages=[dict(id="choice", kind="choice",
                            scope=dict(kind="country", country=country), options=[dict(id="yes",
                                label="Private option", result="success", effects=[dict(type="add_resource",
                                    target="acting", resource="money", value=7)])])])
                    assert created.status == "created"
                    result = resolutions.respond(resolution_id=created.resolution["id"], expected_revision=1,
                        stage_id="choice", expected_stage_revision=1, option_id="yes", actor_user_id=100+n*2)
                    assert result.status == "resolved"
    state = db.snapshot()
    ext = state["private_notifications"]
    now = max(group["content"]["created_at"] for group in ext["groups"].values())
    for group in ext["groups"].values():
        for user, row in group["transport"]["recipients"].items():
            identity = dict(worker_boot_id="boot:" + "f"*32, generation=0,
                            instance_id=ext["instance_id"], mode="normal")
            row = transition_delivery(row, operation=DeliveryOperation.CLAIM, now=now,
                token=f"attempt:{uuid4().hex}", duration=120, **identity)
            row = transition_delivery(row, operation=DeliveryOperation.TEMPORARY, now=now+1,
                duration=5, error_code="network_unavailable", **identity)
            group["transport"]["recipients"][user] = row
    # Long localized text forces real HTML pagination with both languages.
    state["locale_overrides"] = {lang: {context: {"applied": text * 180}
        for context in ("private_wt", "private_production", "private_trigger", "private_resolution")}
        for lang, text in (("en", "Applied consequences. "), ("uk", "Застосовані наслідки. "))}
    validate_extension(state, mode="normal")
    db._store.save(state); db._data = state
    config = BotConfig(bot_token="123:offline", enable_i18n=True)
    manager = RuntimeDatabaseManager(db, config, RuntimeConfig(config, db, I18nManager(config)))
    app = SimpleNamespace()
    adapter = PrivateWtTelegramAdapter(app, config)
    return db, manager, adapter, now + 6


async def measure(thresholds, slow, outcome="success", *, production_moves=0, trigger_moves=0):
    with tempfile.TemporaryDirectory(prefix="g10b2-measure-") as temporary:
        db, manager, adapter, now = fixture(Path(temporary), thresholds,
            production_moves=production_moves, trigger_moves=trigger_moves)
        # Alternate families at the due-time boundary to measure both renderers.
        # These are synthetic retry schedules, never rewritten content or facts.
        if production_moves:
            state = db.snapshot()
            queues = {family: [g for g in state["private_notifications"]["groups"].values()
                               if g["content"]["family"] == family]
                      for family in (("wt", "production", "trigger") if trigger_moves else ("wt", "production"))}
            for offset, (family, groups) in enumerate(queues.items()):
                for index, group in enumerate(groups):
                    for row in group["transport"]["recipients"].values():
                        row["next_attempt_at"] = now + index * len(queues) + offset
            validate_extension(state, mode="normal")
            db._store.save(state); db._data = state
        calls = []
        pace_clock = [0.]
        rendered_families = set()
        def render(content, database, recipient):
            rendered_families.add(content["family"])
            return adapter.render(content, database, recipient)
        async def send(**kwargs):
            calls.append(kwargs)
            if outcome == "outage":
                raise SendFailure("ambiguous", "connection_lost")
            if outcome == "rate_limit":
                raise SendFailure("rate", "rate_limited", 7200)
            return len(calls)
        async def no_pacing(delay):
            # Synthetic pacing time advances virtually; no live requests.
            if delay >= 30:
                await asyncio.Event().wait()
            pace_clock[0] += delay
            await asyncio.sleep(0)
        worker = NotificationWorker(manager, send=send, render=render,
            clock=lambda: now, monotonic=lambda: pace_clock[0], random_source=lambda: 0, sleep=no_pacing)
        save = db._store.save
        if slow:
            def delayed(payload):
                time.sleep(.05)
                return save(payload)
            db._store.save = delayed
        size = db.path.stat().st_size
        scan_times, total_times, heartbeat = [], [], []
        maximum_live_tasks = 0
        running = True
        async def pulse():
            previous = time.monotonic()
            while running:
                await asyncio.sleep(.001)
                current = time.monotonic()
                heartbeat.append((current-previous)*1000)
                previous = current
        pulse_task = asyncio.create_task(pulse())
        await asyncio.sleep(0)
        for _ in range(6 if trigger_moves else 3):
            if production_moves:
                now += 2
                pace_clock[0] += 2
            began = time.monotonic()
            await worker.scan()
            scan_times.append((time.monotonic()-began)*1000)
            tasks = [task for _, task in manager.notifications.tasks.values()]
            maximum_live_tasks = max(maximum_live_tasks, len(tasks))
            if tasks:
                await asyncio.gather(*tasks)
            await asyncio.sleep(0)
            total_times.append((time.monotonic()-began)*1000)
        running = False
        await pulse_task
        group_count = (thresholds + production_moves + trigger_moves)*10
        result = dict(groups=group_count, production_groups=production_moves*10,
            trigger_groups=trigger_moves*10, event_facts=len(db._data["event_facts"]),
            trigger_occurrences=len(db._data["trigger_occurrences"]),
            retained_attempts=group_count*2, outcome=outcome,
            bytes=size, added_save_delay_ms=50 if slow else 0,
            claim_scan_median_ms=round(statistics.median(scan_times), 2),
            group_attempt_median_ms=round(statistics.median(total_times), 2),
            max_event_loop_gap_ms=round(max(heartbeat), 2), pages_sent=len(calls),
            maximum_live_tasks=maximum_live_tasks, families_rendered=sorted(rendered_families), remaining=worker.inspect()["states"])
        manager.notifications.ownership.close()
        return result


async def main(mixed=False, triggers=False):
    mixed = mixed or triggers
    sizes = ((10, False), (50, False), (50, True)) if mixed else (
        (10, False), (50, False), (100, False), (100, True))
    for thresholds, slow in sizes:
        print(json.dumps(await measure(thresholds, slow,
            production_moves=thresholds if mixed else 0, trigger_moves=thresholds if triggers else 0)), flush=True)
    if not mixed:
        for outcome in ("outage", "rate_limit"):
            print(json.dumps(await measure(100, False, outcome)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mixed", action="store_true")
    parser.add_argument("--triggers", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.mixed, args.triggers))
