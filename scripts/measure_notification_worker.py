"""Offline G10b2 workload probe: temporary JSON, fake Telegram, no credentials.

Run: .venv/bin/python scripts/measure_notification_worker.py
"""
from __future__ import annotations

import asyncio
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


def fixture(directory, thresholds):
    db = Database(path=directory / "normal.json", remote_mirror=None, process_owned=True)
    def populate(state):
        state["sysadmins"] = [900]
        state["wt_thresholds"] = {str(n): {"revision": 1, "effects": {
            "money": -100, "divisions": 20, "ships": 10}, "building_base_increment": 1}
            for n in range(1, thresholds + 1)}
        for n in range(10):
            name = f"Synthetic country {n}"
            state["countries"][name] = {"name": name, "players": [], "resources": {
                "money": 100000, "divisions": 10, "ships": 3}, "extra_resources": {}, "modifiers": {}}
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
    state["locale_overrides"] = {lang: {"private_wt": {"applied": text * 180}}
        for lang, text in (("en", "Applied consequences. "), ("uk", "Застосовані наслідки. "))}
    validate_extension(state, mode="normal")
    db._store.save(state); db._data = state
    config = BotConfig(bot_token="123:offline", enable_i18n=True)
    manager = RuntimeDatabaseManager(db, config, RuntimeConfig(config, db, I18nManager(config)))
    app = SimpleNamespace()
    adapter = PrivateWtTelegramAdapter(app, config)
    return db, manager, adapter, now + 6


async def measure(thresholds, slow, outcome="success"):
    with tempfile.TemporaryDirectory(prefix="g10b2-measure-") as temporary:
        db, manager, adapter, now = fixture(Path(temporary), thresholds)
        calls = []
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
            await asyncio.sleep(0)
        worker = NotificationWorker(manager, send=send, render=adapter.render,
            clock=lambda: now, monotonic=time.monotonic, random_source=lambda: 0, sleep=no_pacing)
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
        for _ in range(3):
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
        result = dict(groups=thresholds*10, retained_attempts=thresholds*20, outcome=outcome,
            bytes=size, added_save_delay_ms=50 if slow else 0,
            claim_scan_median_ms=round(statistics.median(scan_times), 2),
            group_attempt_median_ms=round(statistics.median(total_times), 2),
            max_event_loop_gap_ms=round(max(heartbeat), 2), pages_sent=len(calls),
            maximum_live_tasks=maximum_live_tasks, remaining=worker.inspect()["states"])
        manager.notifications.ownership.close()
        return result


async def main():
    for thresholds, slow in ((10, False), (50, False), (100, False), (100, True)):
        print(json.dumps(await measure(thresholds, slow)), flush=True)
    for outcome in ("outage", "rate_limit"):
        print(json.dumps(await measure(100, False, outcome)), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
