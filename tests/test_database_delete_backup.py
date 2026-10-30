"""K1: routed deletion requires delivery before any state-changing operation."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from telegram.error import TelegramError
from telegram.ext import CallbackContext

from bot.application import DecisionWarService, TradeService
from bot.database import DEFAULT_DB, Database
from bot.telegram import sysadmin_database
from bot.telegram.trades import schedule_trade_timeout
from test_private_chat_boundary import (
    MODES, _callbacks, _reset_transport, _session, _stored, _update, routed,
)


@pytest.fixture
def compact_routed(tmp_path, request):
    # Failure/authority checks need populated, independent stores. The success
    # family keeps routed's full seeds to verify their complete recovery reset.
    for index, mode in enumerate(MODES):
        filename = "database.json" if mode == "normal" else f"{mode}_database.json"
        db = Database(path=tmp_path / filename, remote_mirror=None, enable_i18n=True)
        with db.batch_update():
            db.create_country(f"Existing {mode}", {"resources": {"money": 20 + index}})
            for language in ("en", "uk"):
                db.set_locale_override(language, "welcome", "intro", f"{mode}-{language}")
            db.set_tradable_resources(["money", "steel", "oil"])
            db.set_resource_cap("steel", {"max": 100 + index})
    # Resolve only after writing the files, so the unchanged composed fixture
    # opens existing sandboxes through the real manager instead of seeding them.
    return request.getfixturevalue("routed")


async def _prepare(env, mode, language):
    manager, app = env.manager, env.app
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=200)
    db = manager.active
    db.set_player_language(200, language)
    db.register_player(12, name="Other controller")
    db.create_country("Receiver", {"name": "Receiver"})
    db.add_player_country(12, "Receiver")
    db.upsert_control_decision("Sentinel", {"number": 1, "name": "Pending selection",
                                           "resource_changes": {"money": 7}})
    DecisionWarService(db).select_decision(country="Sentinel", number=1)
    trade = TradeService(db).create(
        from_country="Sentinel", to_country="Receiver", offer_from={"money": 1},
        offer_to={}, trade_type="standard", timeout_seconds=3600,
    )
    schedule_trade_timeout(CallbackContext(app), trade.trade_id, 3600)
    app.user_data[11].update(_database_generation=manager.generation,
                             trade_draft={"name": "Keep this draft"})
    for key in ("resource_caps", "tradable_resources", "locale_overrides",
                "text_overrides", "resource_emojis"):
        app.bot_data[key] = {"sentinel": key}
    await app.process_update(_update(app, callback="sysadmin:database_delete"))
    callback = next(value for value in _callbacks(env) if ":confirm:" in value)
    assert len(callback.encode()) <= 64
    _reset_transport(env)
    return callback


def _runtime(env):
    manager, app = env.manager, env.app
    # The consumed one-use confirmation is the only intended session change on
    # failure. Preserve every other session field, including cached translators.
    sessions = {actor: _session(env, actor) for actor in app.user_data}
    for session in sessions.values():
        session.get("sysadmin_state", {}).pop("database_delete_confirmation", None)
    caches = {key: (id(app.bot_data[key]), deepcopy(app.bot_data[key]))
              for key in ("resource_caps", "tradable_resources", "locale_overrides",
                          "text_overrides", "resource_emojis") if key in app.bot_data}
    return {
        "active": manager.active, "mode": manager.mode,
        "generation": manager.generation, "changed_at": manager.changed_at,
        "runtime_database": manager.runtime.database, "published_database": app.bot_data["db"],
        "i18n": app.bot_data["i18n"], "config": manager.runtime.config.copy(deep=True),
        "sessions": sessions, "caches": caches,
        "jobs": [(id(job), deepcopy(job.data), job.removed, job.enabled)
                 for job in app.job_queue.jobs()],
    }


def _mutation_spies(env, monkeypatch):
    db, manager = env.manager.active, env.manager
    spies = []
    for owner, name in ((db, "replace_data"), (db._store, "save"),
                        (manager, "replaced"),
                        (sysadmin_database, "_refresh_application_cache"),
                        (sysadmin_database, "reschedule_trade_timeouts")):
        spy = Mock(wraps=getattr(owner, name))
        monkeypatch.setattr(owner, name, spy)
        spies.append(spy)
    return spies


def _assert_unchanged(env, stored, runtime):
    assert _stored(env) == stored
    assert _runtime(env) == runtime
    for mode in MODES:
        db = getattr(env.manager, mode)
        assert Database(path=db.path, remote_mirror=None).snapshot() == stored[mode][0]
        assert db.path.read_bytes() == stored[mode][1]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("failure", ["telegram", "unexpected", "preparation", "serialization"])
async def test_backup_failure_preserves_everything_and_requires_fresh_confirmation(
    compact_routed, monkeypatch, mode, language, failure
):
    env, app = compact_routed, compact_routed.app
    callback = await _prepare(env, mode, language)
    stored, runtime = _stored(env), _runtime(env)
    translate = env.manager.runtime.i18n.get_translator(language)
    spies = _mutation_spies(env, monkeypatch)
    with monkeypatch.context() as failing:
        error = "private-secret-must-not-appear-in-feedback"
        if failure in {"telegram", "unexpected"}:
            env.transport["send_document"].side_effect = (
                TelegramError(error) if failure == "telegram" else RuntimeError(error)
            )
        elif failure == "preparation":
            failing.setattr(sysadmin_database, "_database_snapshot_document",
                            Mock(side_effect=OSError(error)))
        else:
            # Exercise a failure within the existing snapshot/JSON preparation.
            failing.setattr(sysadmin_database.json, "dumps", Mock(side_effect=TypeError(error)))
        await app.process_update(_update(app, callback=callback))
    _assert_unchanged(env, stored, runtime)
    for spy in spies:
        spy.assert_not_called()
    if failure in {"preparation", "serialization"}:
        env.transport["send_document"].assert_not_awaited()
    else:
        call = env.transport["send_document"].await_args.kwargs
        assert call["chat_id"] == 200
        assert json.loads(call["document"].input_file_content) == stored[mode][0]
    feedback = env.transport["edit_message_text"].await_args.kwargs
    assert feedback["chat_id"] == 200
    assert feedback["text"] == translate("sysadmin_panel", "database_delete_backup_failed")
    assert error not in feedback["text"] and len(feedback["text"]) < 4096
    env.transport["send_message"].assert_not_awaited()
    assert "database_delete_confirmation" not in app.user_data[200]["sysadmin_state"]

    # A lost delivery acknowledgement must not make the same destructive token
    # reusable. Only reopening the deletion prompt permits a new attempt.
    env.transport["send_document"].side_effect = None
    _reset_transport(env)
    await app.process_update(_update(app, callback=callback))
    env.transport["send_document"].assert_not_awaited()
    assert env.transport["answer_callback_query"].await_args.kwargs["text"] == translate("test_mode", "expired")
    _assert_unchanged(env, stored, runtime)
    await app.process_update(_update(app, callback="sysadmin:database_delete"))
    retry = next(value for value in _callbacks(env) if ":confirm:" in value)
    assert retry != callback
    await app.process_update(_update(app, callback=retry))
    assert env.transport["send_document"].await_count == 1
    assert env.manager.active.snapshot()["countries"] == {}
    assert env.manager.generation == runtime["generation"] + 1
    assert env.manager.mode == mode
    assert {key: value for key, value in _stored(env).items() if key != mode} == {
        key: value for key, value in stored.items() if key != mode
    }


@pytest.mark.anyio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_success_delivers_full_backup_before_recovery_reset_and_invalidation(
    routed, monkeypatch, tmp_path, mode, language
):
    env, app, manager = routed, routed.app, routed.manager
    callback = await _prepare(env, mode, language)
    stored, runtime = _stored(env), _runtime(env)
    db = manager.active
    translate = manager.runtime.i18n.get_translator(language)
    jobs = app.job_queue.jobs()
    delivered = []
    expected_payload = deepcopy(DEFAULT_DB)
    for key in ("admins", "sysadmins", "settings", "locale_overrides",
                "text_overrides", "tradable_resources"):
        expected_payload[key] = deepcopy(stored[mode][0][key])

    async def deliver(*args, **kwargs):
        _assert_unchanged(env, stored, runtime)
        assert kwargs["chat_id"] == 200
        assert kwargs["document"].filename == ("database.json" if mode == "normal" else f"{mode}_database.json")
        assert kwargs["document"].input_file_content == json.dumps(
            stored[mode][0], ensure_ascii=False, indent=2
        ).encode("utf-8")
        assert kwargs["caption"] == translate("sysadmin_panel", "database_delete_backup_caption")
        delivered.append(True)
        return _update(app, text="backup delivered").message

    env.transport["send_document"].side_effect = deliver
    replace = db.replace_data

    def reset(payload, **kwargs):
        assert delivered == [True]
        assert payload == expected_payload
        assert kwargs == {"event_mode": "recovery"}
        return replace(payload, **kwargs)

    replace_spy = Mock(side_effect=reset)
    monkeypatch.setattr(db, "replace_data", replace_spy)
    await app.process_update(_update(app, callback=callback))
    replace_spy.assert_called_once()
    expected = Database(path=tmp_path / "expected-reset.json", remote_mirror=None)
    expected.replace_data(expected_payload, event_mode="recovery")
    assert db.snapshot() == expected.snapshot()
    # Reload retains the existing campaign-state marker normalization; compare
    # both recovery payloads through that same persistence boundary.
    assert Database(path=db.path, remote_mirror=None).snapshot() == Database(
        path=expected.path, remote_mirror=None
    ).snapshot()
    assert db.snapshot()["event_fact_coverage"]["status"] == "incomplete_before_cutover"
    assert manager.generation == runtime["generation"] + 1 and manager.changed_at > runtime["changed_at"]
    assert manager.mode == mode and manager.active is db and manager.runtime.database is db
    assert app.user_data[11] == {}
    assert dict(app.user_data[200]) == {"_database_generation": manager.generation}
    assert all(job.removed for job in jobs)
    assert not app.job_queue.jobs()
    assert all(key not in app.bot_data for key in runtime["caches"])
    feedback = env.transport["edit_message_text"].await_args.kwargs
    assert feedback["chat_id"] == 200
    assert feedback["text"] == translate("sysadmin_panel", "database_delete_success")
    assert {key: value for key, value in _stored(env).items() if key != mode} == {
        key: value for key, value in stored.items() if key != mode
    }
    _reset_transport(env)
    await app.process_update(_update(app, callback=callback))
    env.transport["send_document"].assert_not_awaited()
    assert replace_spy.call_count == 1


@pytest.mark.anyio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_persistence_failure_after_backup_keeps_state_and_allows_fresh_retry(
    compact_routed, monkeypatch, mode, language
):
    env, app = compact_routed, compact_routed.app
    callback = await _prepare(env, mode, language)
    db = env.manager.active
    stored, runtime = _stored(env), _runtime(env)
    translate = env.manager.runtime.i18n.get_translator(language)
    original_replace = Path.replace

    def fail_atomic_replace(source, target):
        if Path(target) == db.path:
            raise OSError("injected atomic replacement failure")
        return original_replace(source, target)

    with monkeypatch.context() as failing:
        failing.setattr(Path, "replace", fail_atomic_replace)
        await app.process_update(_update(app, callback=callback))
    env.transport["send_document"].assert_awaited_once()
    assert json.loads(env.transport["send_document"].await_args.kwargs["document"].input_file_content) == stored[mode][0]
    assert env.transport["edit_message_text"].await_args.kwargs["text"] == translate("test_mode", "failed")
    _assert_unchanged(env, stored, runtime)
    assert not list(db.path.parent.glob(f".{db.path.name}.*.tmp"))
    _reset_transport(env)
    await app.process_update(_update(app, callback=callback))
    env.transport["send_document"].assert_not_awaited()
    _assert_unchanged(env, stored, runtime)
    await app.process_update(_update(app, callback="sysadmin:database_delete"))
    retry = next(value for value in _callbacks(env) if ":confirm:" in value)
    assert retry != callback
    await app.process_update(_update(app, callback=retry))
    env.transport["send_document"].assert_awaited_once()
    assert env.manager.active.snapshot()["countries"] == {}


@pytest.mark.anyio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("invalid", ["malformed", "token", "actor", "database", "generation",
                                     "cancelled", "unauthorized", "revoked"])
async def test_confirmation_and_current_authority_reject_before_backup(
    compact_routed, mode, language, invalid
):
    env, app = compact_routed, compact_routed.app
    callback = await _prepare(env, mode, language)
    db = env.manager.active
    confirmation = app.user_data[200]["sysadmin_state"]["database_delete_confirmation"]
    actor = 200
    if invalid == "malformed":
        callback = "sysadmin:database_delete:confirm"
    elif invalid == "token":
        callback += "forged"
    elif invalid == "actor":
        confirmation["actor"] = 100
    elif invalid == "database":
        confirmation["database"] = next(getattr(env.manager, other) for other in MODES if other != mode)
    elif invalid == "generation":
        confirmation["generation"] -= 1
    elif invalid == "cancelled":
        await app.process_update(_update(app, callback="sysadmin:panel"))
    elif invalid == "unauthorized":
        actor = 100
    else:
        # Revoke both persistent and bootstrap authority after issuing the token.
        db.remove_sysadmin(200)
        env.manager.runtime.config.sysadmins.clear()
    stored = _stored(env)
    generation, changed_at = env.manager.generation, env.manager.changed_at
    jobs = [(id(job), deepcopy(job.data), job.removed) for job in app.job_queue.jobs()]
    _reset_transport(env)
    await app.process_update(_update(app, actor=actor, callback=callback))
    env.transport["send_document"].assert_not_awaited()
    assert _stored(env) == stored
    assert env.manager.active is db and env.manager.mode == mode
    assert env.manager.generation == generation and env.manager.changed_at == changed_at
    assert [(id(job), deepcopy(job.data), job.removed) for job in app.job_queue.jobs()] == jobs
