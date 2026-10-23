"""Small snapshots and the real offline dispatcher for upload capabilities."""
from copy import deepcopy
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import User
from telegram.ext import ExtBot

from bot.campaign_baseline import build_campaign_baseline
from bot.config import BotConfig
from bot.database import Database
from bot.domain.ownership import player_controls_country
from telegram_html_assertions import assert_telegram_message
from test_private_chat_boundary import _update
from test_test_mode import main

ACTOR = 200
ADMIN = 100
OPERATORS = (ACTOR, 201)
MODES = ("normal", "testing", "showcase")
OWNERS = {11: ["Alpha", "Beta"], 12: ["Alpha"], 22: ["Beta"]}
LANGUAGES = {11: "uk", 12: "en", 22: "uk"}


def snapshot_config():
    return BotConfig(
        bot_token="123:offline", enable_i18n=True, default_language="uk",
        admins=[900], sysadmins=[901], registration_password="do-not-export",
        campaign_bootstrap={
            "dataset_id": "snapshot-fixture:v1",
            "countries": [{"name": name, "flag": "🏳️", "resources": {"money": 20, "oil": 3}}
                          for name in ("Alpha", "Beta")],
            "trigger_definitions": {"counter": {
                "id": "counter", "revision": 1, "name": "Counter", "enabled": True,
                "source": {"kind": "resource_gain", "country": "Alpha", "resource": "money",
                           "pool": "regular", "source_kinds": ["admin_resource"], "threshold": 10,
                           "accumulation": "positive_applied_per_move", "repeat": "each_threshold"},
                "action": {"kind": "effects", "effects": [
                    {"type": "add_resource", "target": "acting", "resource": "oil", "value": 1}]},
            }},
        },
    )


def populated_snapshot(path):
    db = Database(path=path, remote_mirror=None)
    db.replace_data(build_campaign_baseline(snapshot_config()))
    with db.batch_update():
        db.add_admin(ADMIN)
        for actor in OPERATORS:
            db.add_sysadmin(actor)
        db.set_registration_password("")
        db.set_registration_password_required(False)
        for actor, countries in OWNERS.items():
            db.register_player(actor)
            # Public mutation canonicalizes repeated, unsorted assignments.
            db.replace_player_countries(actor, list(reversed(countries)) + countries)
            db.set_player_language(actor, LANGUAGES[actor])
    return db.snapshot()


def assert_population(db, owners, languages):
    state = db.snapshot()
    assert state["players"] == {
        str(actor): {"user_id": actor, "countries": countries, "registered": True,
                     "language": languages[actor]}
        for actor, countries in owners.items()
    }
    for country, record in state["countries"].items():
        roster = sorted(actor for actor, countries in owners.items() if country in countries)
        assert record["players"] == roster == db.list_players_for_country(country)
    for actor, countries in owners.items():
        assert db.is_player_registered(actor)
        assert db.get_player_countries(actor) == countries
        assert db.get_player_country(actor) == (countries[0] if len(countries) == 1 else None)
        for country in state["countries"]:
            assert player_controls_country(state, actor, country) == (country in countries)


@pytest.fixture(scope="session")
def snapshot_bytes(tmp_path_factory):
    state = populated_snapshot(tmp_path_factory.mktemp("upload-snapshot") / "database.json")
    return (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode()


@pytest.fixture
async def upload_env(tmp_path, monkeypatch, snapshot_bytes):
    config = BotConfig(bot_token="123:offline", admins=[], sysadmins=[],
                       registration_password=None, enable_i18n=True, default_language="uk")
    path = tmp_path / "database.json"
    discovery = Mock(side_effect=AssertionError("Remote discovery forbidden"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discovery)
    for key in ("ADMIN_IDS", "SYSADMIN_IDS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(main, "Database", lambda **kwargs: Database(
        path=path, remote_mirror=None, **kwargs))
    monkeypatch.setattr(main, "_ensure_app_log_handler", lambda: None)
    monkeypatch.setattr(main, "configure_game_logger", lambda: logging.getLogger("offline-upload"))

    async def initialize(bot):
        bot._bot_user = User(999, "Offline bot", True, username="offline_bot")

    monkeypatch.setattr(ExtBot, "initialize", initialize)
    monkeypatch.setattr(ExtBot, "shutdown", AsyncMock())
    monkeypatch.setattr(ExtBot, "get_me", AsyncMock(return_value=User(
        999, "Offline bot", True, username="offline_bot")))
    transport = {}
    for method in ("send_message", "edit_message_text", "send_document",
                   "answer_callback_query", "get_file"):
        transport[method] = AsyncMock()
        monkeypatch.setattr(ExtBot, method, transport[method])
    apps, errors = [], []

    async def build(bootstrap_config=None):
        for previous in apps:
            await main.post_stop(previous)
            await previous.shutdown()
            await main.post_shutdown(previous)
        db, app = main.build_application((bootstrap_config or config).copy(deep=True))
        apps.append(app)
        await app.initialize()
        app.remove_error_handler(main.handle_application_error)

        async def on_error(update, context):
            errors.append(context.error)

        app.add_error_handler(on_error)
        return db, app

    db, app = await build()

    async def sent_message(*args, **kwargs):
        assert_telegram_message(**kwargs)
        return _update(app, actor=kwargs.get("chat_id", ACTOR), text=kwargs.get("text", "")).message

    for method in ("send_message", "edit_message_text", "send_document"):
        transport[method].side_effect = sent_message
    db.add_admin(ADMIN)
    db.add_sysadmin(ACTOR)
    env = SimpleNamespace(db=db, app=app, manager=app.bot_data["database_manager"],
                          transport=transport, build=build, errors=errors,
                          payload=snapshot_bytes, actor=ACTOR)
    yield env
    for application in apps:
        await main.post_stop(application)
        await application.shutdown()
        await main.post_shutdown(application)
    assert errors == [], errors
    discovery.assert_not_called()


def prepare_modes(env):
    # Existing sandbox files exercise real switching without rebuilding unrelated
    # campaign seeds for every upload failure. Seed/reset tests own that boundary.
    for index, mode in enumerate(("testing", "showcase"), start=1):
        db = Database(path=getattr(env.manager, f"{mode}_path"), remote_mirror=None)
        with db.batch_update():
            db.set_enable_i18n(True)
            db.add_sysadmin(env.actor)
            db.set_registration_password(f"sandbox-{index}")
            db.create_country(f"Sentinel-{mode}", {"resources": {"money": index}})
        env.manager.switch(env.app, mode=mode, actor_user_id=env.actor)
    env.manager.switch(env.app, mode="normal", actor_user_id=env.actor)


def expected_import(payload):
    expected = deepcopy(json.loads(payload))
    # Independently specify recovery's delta: equality also catches replayed
    # facts/rewards, altered definitions, or unrelated state mutations.
    expected["event_fact_coverage"] = {
        "status": "incomplete_before_cutover", "cutover_move": 1, "cutover_sequence": 0,
    }
    for progress in expected["trigger_counter_progress"].values():
        progress["event_coverage"] = "incomplete_before_cutover"
    return expected


def stored(env):
    result = {}
    for mode in MODES:
        db = getattr(env.manager, mode)
        path = db.path if db else getattr(env.manager, f"{mode}_path")
        result[mode] = (db.snapshot() if db else None, path.read_bytes() if path.exists() else None)
    return result


async def open_upload(env, *, language="en"):
    env.manager.active.register_player(env.actor)
    env.manager.active.set_player_language(env.actor, language)
    await env.app.process_update(_update(env.app, actor=env.actor, callback="sysadmin:database_upload"))
    assert env.app.user_data[env.actor]["awaiting_input"]["handler"] == "database_upload"
    env.download = AsyncMock(return_value=bytearray(env.payload))
    env.transport["get_file"].return_value = SimpleNamespace(download_as_bytearray=env.download)
    for mock in env.transport.values():
        mock.reset_mock()


async def upload(env):
    await env.app.process_update(_update(env.app, actor=env.actor, document=True))
