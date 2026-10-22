"""Real Hogwarts trade lifecycles, private notifications and timeout ownership."""
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
import time
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, TradeService
from bot.application.wt_rules import WtRuleService
from bot.database import Database, fresh_country_record
from bot.domain.country_flags import trade_access
from bot.showcase import load_showcase_seed
from bot.telegram import trades
from test_showcase_localization import LOCALES, _assert_language, _assert_resource_labels, _validate
from test_showcase_mode import _confirm_mode
from test_test_mode import _environment, _query, _route


@pytest.fixture
def showcase(tmp_path, monkeypatch, language):
    discover = Mock(side_effect=AssertionError("sandbox must not discover R2"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discover)
    mirror = SimpleNamespace(download_to_file=Mock(return_value=False),
                             upload_file=Mock(return_value=True))
    manager, app, contexts = _environment(tmp_path, language, mirror=mirror)
    manager.normal.create_country("Peer", fresh_country_record(
        {"name": "Peer", "resources": {"money": 50}}))
    manager.normal.add_player_country(91, "Peer")
    assert manager.normal.wait_for_remote(2)
    # Each database owns its language preference; configure the test actor in each.
    manager.switch(app, mode="testing", actor_user_id=91)
    manager.active.register_player(91)
    manager.active.set_player_language(91, language)
    manager.switch(app, mode="showcase", actor_user_id=91)
    db = manager.active
    for actor, faction in ((11, "Hufflepuff"), (12, "Hufflepuff"),
                           (91, "Ministry of Magic"), (13, "Ravenclaw")):
        db.register_player(actor)
        db.set_player_language(actor, language)
        db.add_player_country(actor, faction)
        if actor not in contexts:
            app.user_data[actor] = {}
            contexts[actor] = SimpleNamespace(application=app, user_data=app.user_data[actor],
                                             bot=contexts[11].bot, job_queue=contexts[11].job_queue)
    now = [time.time()]
    monkeypatch.setattr(trades, "TradeService", lambda database: TradeService(database, clock=lambda: now[0]))
    monkeypatch.setattr(trades.time, "time", lambda: now[0])
    rendered, sends, edits, jobs = [], [], [], []

    def record(text, kwargs):
        _validate(text, kwargs)
        rendered.append(text)
        markup = kwargs.get("reply_markup")
        if markup:
            rendered.extend(button.text for row in markup.inline_keyboard for button in row)

    async def send(**kwargs):
        record(kwargs["text"], kwargs)
        sends.append(kwargs)
        return SimpleNamespace(chat=SimpleNamespace(id=kwargs["chat_id"]), message_id=len(sends))

    async def edit(**kwargs):
        record(kwargs["text"], kwargs)
        edits.append(kwargs)

    def schedule(callback, *, when, data, job_kwargs):
        assert job_kwargs == {"misfire_grace_time": None}
        job = SimpleNamespace(callback=callback, when=when, data=data, schedule_removal=Mock())
        jobs.append(job)
        return job

    context = contexts[11]
    context.bot.send_message.side_effect = send
    context.bot.edit_message_text.side_effect = edit
    context.job_queue.run_once.side_effect = schedule
    context.job_queue.jobs.side_effect = lambda: tuple(jobs)

    def query(actor):
        result = _query(actor, date=datetime.fromtimestamp(now[0] + 5, timezone.utc))

        async def query_edit(text, **kwargs):
            record(text, kwargs)

        async def answer(text="", **kwargs):
            assert len(text.encode("utf-16-le")) // 2 <= 200
            rendered.append(text)

        result.edit_message_text.side_effect = query_edit
        result.answer.side_effect = answer
        return result

    mirror.upload_file.reset_mock()
    mirror.download_to_file.reset_mock()
    try:
        yield SimpleNamespace(manager=manager, app=app, contexts=contexts, db=db, now=now,
                              query=query, rendered=rendered, sends=sends, edits=edits,
                              jobs=jobs, mirror=mirror, discover=discover)
    finally:
        assert manager.normal.shutdown_remote()


async def _offer(env, trade_type="silent", *, white_peace=False):
    trade = TradeService(env.db, clock=lambda: env.now[0]).create(
        from_country="Hufflepuff", to_country="Ministry of Magic", offer_from={} if white_peace else {"steel": 2},
        offer_to={} if white_peace else {"oil": 1}, trade_type="peace" if white_peace else trade_type, timeout_seconds=60, actor_user_id=11)
    await trades.broadcast_trade(env.contexts[11], trade, env.db.snapshot())
    trades.schedule_trade_timeout(env.contexts[11], trade.trade_id, 60)
    assert trade.signatures == {"Hufflepuff": {11: False, 12: False}, "Ministry of Magic": {91: False}}
    assert {notification["chat_id"] for notification in env.db.snapshot()["trades"][trade.trade_id]["notifications"]} == {11, 12, 91}
    assert {message["chat_id"] for message in env.sends} == {11, 12, 91}
    for message in env.sends:
        callbacks = [button.callback_data for row in message["reply_markup"].inline_keyboard for button in row]
        assert f"trade:sign:{trade.trade_id}" in callbacks
    return trade


async def _sign(env, trade, actor):
    query = env.query(actor)
    await _route(env.contexts[actor], query, f"trade:sign:{trade.trade_id}")
    return query


async def _timeout(env, job):
    context = SimpleNamespace(application=env.app, user_data=None, job=job,
                              bot=env.contexts[11].bot, job_queue=env.contexts[11].job_queue)
    await job.callback(context)


def _persisted(db):
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


def _presentation(env, language, *, white_peace=False):
    seed = load_showcase_seed()
    text = _assert_language(env.rendered, language, seed)
    for faction in ("Hufflepuff", "Ministry of Magic"):
        assert seed["locale_overrides"][language]["countries"][faction] in text
    if not white_peace:
        _assert_resource_labels(text, language, ("steel", "oil"))


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("trade_type,white_peace", [("silent", False), ("peace", False), ("peace", True)])
async def test_private_trade_atomic_completion_and_peace_receipt(showcase, monkeypatch, language, trade_type, white_peace):
    env, db = showcase, showcase.db
    if trade_type == "peace":
        # The same transactional war mechanism used by Admin's Start War workflow.
        war_service = DecisionWarService(db, clock=lambda: env.now[0])
        intended = war_service.start_war("Hufflepuff", "Ministry of Magic", actor_id=91)
        unrelated = war_service.start_war("Slytherin", "Ravenclaw", actor_id=91)
        assert WtRuleService(db).set_world_war(actor_user_id=91, expected=0, value=1) == "updated"
    before = db.snapshot()
    trade = await _offer(env, trade_type, white_peace=white_peace)
    unauthorized_before = db.snapshot()
    denied = await _sign(env, trade, 13)
    assert denied.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot() == unauthorized_before
    for actor in (11, 91):
        await _sign(env, trade, actor)
        pending = db.snapshot()
        assert pending["trades"][trade.trade_id]["signatures"][
            "Hufflepuff" if actor == 11 else "Ministry of Magic"][str(actor)] is True
        assert pending["countries"] == before["countries"]
        assert pending["completed_trades"] == before["completed_trades"] == {}
        assert pending["event_facts"] == before["event_facts"]
        assert pending["wars"] == before["wars"]
    saved, saved_bytes = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as failure:
        failure.setattr(db._store, "save", Mock(side_effect=OSError("local save failed")))
        with pytest.raises(OSError, match="local save failed"):
            await _sign(env, trade, 12)
    assert db.snapshot() == saved and db.path.read_bytes() == saved_bytes
    await _sign(env, trade, 12)
    state = db.snapshot()
    expected_countries = deepcopy(before["countries"])
    deltas = {} if white_peace else {("Hufflepuff", "steel"): -2, ("Hufflepuff", "oil"): 1,
              ("Ministry of Magic", "steel"): 2, ("Ministry of Magic", "oil"): -1}
    for (country, resource), delta in deltas.items():
        expected_countries[country]["resources"][resource] += delta
    assert state["countries"] == expected_countries
    assert not state["trades"]
    assert state["completed_trades"] == {trade.trade_id: {
        "trade_id": trade.trade_id, "from_country": "Hufflepuff", "to_country": "Ministry of Magic",
        "offer_from": {} if white_peace else {"steel": 2}, "offer_to": {} if white_peace else {"oil": 1}, "trade_type": trade_type,
        "completed_move": 1, "completed_at": env.now[0], "provenance": "committed", "sequence": 1}}
    facts = [fact for fact in state["event_facts"].values() if fact["source"] == {
        "kind": "completed_trade", "id": trade.trade_id}]
    assert len(facts) == (0 if white_peace else 4)
    assert {(fact["country"], fact["payload"]["resource"]): fact["payload"]["applied_delta"]
            for fact in facts} == deltas
    for fact in facts:
        payload = fact["payload"]
        assert fact["kind"] == "resource_changed" and fact["cause_id"] == trade.trade_id
        assert payload["requested_delta"] == payload["applied_delta"]
        assert payload["before"] == before["countries"][fact["country"]]["resources"][payload["resource"]]
        assert payload["after"] == expected_countries[fact["country"]]["resources"][payload["resource"]]
    assert state["settings"].get("pending_trade_broadcasts", []) == []
    assert state.get("trade_history", []) == []
    assert {message["chat_id"] for message in env.edits} == {11, 12, 91}
    terminal_key = "executed_peace_war_ended" if trade_type == "peace" else "executed_success"
    for message in env.edits[-3:]:
        assert LOCALES[language]["trade_notifications"][terminal_key] in message["text"]
    if trade_type == "peace":
        ended = state["wars"][intended["key"]]
        assert ended["end_reason"] == "peace_deal"
        assert ended["end_metadata"] == {"trade_id": trade.trade_id}
        assert ended["ended_move"] == 1 and ended["ended_at"] == env.now[0]
        assert state["wars"][unrelated["key"]] == before["wars"][unrelated["key"]]
        assert state["world_war"] == before["world_war"] == 1
        # Peace announces the war's end publicly, but never publishes the offer.
        assert {message["chat_id"] for message in env.sends[3:]} == {11, 12, 13, 91}
        for message in env.sends[3:]:
            for resource in ("steel", "oil"):
                assert LOCALES[language]["resources"][resource] not in message["text"]
            assert "🛢" not in message["text"]
    else:
        assert len(env.sends) == 3
    _presentation(env, language, white_peace=white_peace)
    terminal, terminal_bytes = db.snapshot(), db.path.read_bytes()
    await _sign(env, trade, 12)
    env.now[0] += 61
    await _timeout(env, env.jobs[0])
    await trades.broadcast_standard_trades(env.contexts[11], db, db.snapshot())
    assert db.snapshot() == terminal and db.path.read_bytes() == terminal_bytes
    assert len(env.sends) == (7 if trade_type == "peace" else 3)
    _persisted(db)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("partially_signed", [False, True])
async def test_expiry_rejects_late_signature_without_completion(showcase, language, partially_signed):
    env, db = showcase, showcase.db
    trade = await _offer(env)
    if partially_signed:
        await _sign(env, trade, 11)
    before = db.snapshot()
    env.now[0] = trade.expires_at + 1
    # Both timeout-first and late-signature-first expiry paths use the real workflow.
    if partially_signed:
        late = await _sign(env, trade, 12)
        assert late.answer.await_args.kwargs["show_alert"] is True
    else:
        await _timeout(env, env.jobs[0])
    expired = db.snapshot()
    assert not expired["trades"] and not expired["completed_trades"]
    for key in ("countries", "event_facts", "wars", "trade_history", "sequence"):
        assert expired.get(key) == before.get(key)
    expired_bytes = db.path.read_bytes()
    late = await _sign(env, trade, 91)
    assert late.answer.await_args.kwargs["show_alert"] is True
    await _timeout(env, env.jobs[0])
    assert TradeService(db, clock=lambda: env.now[0]).expire(trade.trade_id) is None
    assert db.snapshot() == expired and db.path.read_bytes() == expired_bytes
    assert len(env.sends) == 3 and {message["chat_id"] for message in env.edits} == {11, 12, 91}
    for message in env.edits[-3:]:
        assert LOCALES[language]["trade_notifications"]["timeout_expired"] in message["text"]
    _presentation(env, language)
    _persisted(db)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("away", ["testing", "normal"])
@pytest.mark.parametrize("overdue", [False, True])
async def test_pending_timeout_round_trip_cannot_cross_database_generation(showcase, language, away, overdue):
    env, manager = showcase, showcase.manager
    trade = await _offer(env)
    await _sign(env, trade, 11)
    retained, retained_bytes = env.db.snapshot(), env.db.path.read_bytes()
    normal_bytes = manager.normal.path.read_bytes()
    inactive = manager.testing if away == "normal" else manager.normal
    inactive_state, inactive_bytes = inactive.snapshot(), inactive.path.read_bytes()
    old_job = env.jobs[0]
    await _confirm_mode(env.contexts[91], env.query(91), away,
                        route="test_mode" if away == "testing" else "showcase_mode")
    other = manager.active
    origin = "Normal"
    if away == "testing":
        other.register_player(11)
        other.register_player(91)
        origin = next(name for name, country in other.snapshot()["countries"].items()
                      if trade_access(country) and country["resources"].get("money", 0) > 0)
        other.add_player_country(11, origin)
        other.create_country("Peer", fresh_country_record({"name": "Peer", "resources": {"money": 50}}))
        other.add_player_country(91, "Peer")
    overlap = TradeService(other, clock=lambda: env.now[0]).create(
        from_country=origin, to_country="Peer", offer_from={"money": 1}, offer_to={},
        trade_type="silent", timeout_seconds=60, actor_user_id=11)
    assert overlap.trade_id == trade.trade_id
    trades.reschedule_trade_timeouts(env.contexts[91])
    assert old_job.schedule_removal.called
    other_job = env.jobs[-1]
    assert manager.normal.wait_for_remote(2)
    env.mirror.upload_file.reset_mock()
    other_state, other_bytes = other.snapshot(), other.path.read_bytes()
    if overdue:
        env.now[0] = trade.expires_at + 1
    await _timeout(env, old_job)
    assert other.snapshot() == other_state and other.path.read_bytes() == other_bytes
    assert env.db.snapshot() == retained and env.db.path.read_bytes() == retained_bytes
    await _confirm_mode(env.contexts[91], env.query(91), "showcase")
    assert manager.active is env.db
    assert env.db.snapshot() == retained and env.db.path.read_bytes() == retained_bytes
    returning_job = env.jobs[-1]
    assert returning_job.data == {"trade_id": trade.trade_id, "database_generation": manager.generation}
    assert returning_job.when == (0 if overdue else 60)
    await _timeout(env, other_job)
    await _timeout(env, old_job)
    assert env.db.snapshot() == retained and env.db.path.read_bytes() == retained_bytes
    await _timeout(env, returning_job)
    expected = deepcopy(retained)
    if overdue:
        expected["trades"].pop(trade.trade_id)
    assert env.db.snapshot() == expected
    assert other.snapshot() == other_state and other.path.read_bytes() == other_bytes
    assert manager.normal.path.read_bytes() == (other_bytes if away == "normal" else normal_bytes)
    assert inactive.snapshot() == inactive_state and inactive.path.read_bytes() == inactive_bytes
    for sandbox in (manager.testing, manager.showcase):
        if sandbox:
            assert sandbox.remote_mirror is None and sandbox._store._remote_worker is None
    env.discover.assert_not_called()
    env.mirror.download_to_file.assert_not_called()
    env.mirror.upload_file.assert_not_called()
    _presentation(env, language)
    _persisted(env.db)
    _persisted(other)
