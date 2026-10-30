"""G12 country navigation uses temporary JSON and fake Telegram only."""
from itertools import permutations
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application.resolutions import ResolutionService
from bot.database import Database
from bot.telegram import country
from bot.telegram.common import get_translator
from capability_test_support import make_world, own, telegram_context, callback_query
from test_player_wars_ui import route, buttons, callback
from test_test_mode import _environment, _query
from telegram_html_assertions import assert_telegram_html, assert_telegram_message

pytestmark = [pytest.mark.anyio, pytest.mark.core]


def body(query):
    return assert_telegram_html(query.edit_message_text.await_args.args[0], limit=4096)


def text(context, key, **values):
    return get_translator(context, 22)("resolution", key, **values)


def pending(db, *, responder="Beta", source="Alpha", title="Request", available=1,
            kind="country_approval", description="Manual consequences remain manual.",
            stages=None, slots=None):
    stage = {"id": "response", "kind": kind,
             "scope": {"kind": "country", "country": responder},
             "options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"},
                          "result": "success", "effects": []},
                         {"id": "no", "label": {"en": "No", "uk": "Ні"},
                          "result": "failure", "effects": []}]}
    if kind == "admin_approval":
        stage["scope"] = {"kind": "sysadmin"}
    result = ResolutionService(db).create(
        source_kind="trigger", source_id="synthetic-trigger", source_country=source,
        source_use_id=f"synthetic-{responder}-{title}", source_move=1, available_move=available,
        source_definition={"id": "synthetic-trigger", "description": description},
        title=title, description=description, stages=stages or [stage],
        target_slots=slots or [])
    assert result.status == "created"
    return result.resolution


def setup(tmp_path, language="en", *, count=10):
    db, config = make_world(tmp_path / "world.json")
    own(db)
    db.add_player_country(22, "Alpha")
    db.register_player(23)
    db.add_player_country(23, "Beta")
    db.set_player_language(22, language)
    for index in range(count):
        pending(db, title=f"Beta request {index:02}", available=2 if index == 0 else 1)
    pending(db, responder="Alpha", source="Beta", title="Alpha request")
    return db, config, telegram_context(db, config), callback_query(22)


async def open_country(context, query, db, config, name="Beta", page=0):
    await country.show_country_view(query, context, config, db, country_name=name, page=page)
    await route(context, query, callback(query, ":pending"))


def pick(query, label):
    return next(b.callback_data for b in buttons(query) if label in b.text)


def back(query):
    return buttons(query)[-1].callback_data


def unchanged(db, before, disk, context):
    assert db.snapshot() == before and db.path.read_bytes() == disk
    context.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_filter_count_pages_detail_help_back_and_independent_countries(tmp_path, language):
    db, config, context, beta = setup(tmp_path, language)
    before, disk = db.snapshot(), db.path.read_bytes()
    await country.show_country_view(beta, context, config, db, country_name="Beta")
    assert text(context, "inbox_count_button", count=10) in [b.text for b in buttons(beta)]
    await route(context, beta, callback(beta, ":pending"))
    assert "Beta" in body(beta) and "10" in body(beta)
    assert text(context, "response_rules") in body(beta)
    assert "Alpha request" not in body(beta)
    assert len([b for b in buttons(beta) if "Beta request" in b.text]) == 8
    await route(context, beta, pick(beta, "Next" if language == "en" else "Далі"))
    second_page = body(beta)
    assert "Alpha request" not in second_page
    assert len([b for b in buttons(beta) if "Beta request" in b.text]) == 2
    detail = next(b.callback_data for b in buttons(beta) if "Beta request" in b.text)

    alpha = callback_query(22)
    alpha.message.message_id = 2
    await open_country(context, alpha, db, config, "Alpha")
    assert "Alpha request" in body(alpha) and "Beta request" not in body(alpha)
    await route(context, beta, detail)
    assert text(context, "response_rules") in body(beta)
    # Source is Alpha; the return country stays Beta.
    await route(context, beta, pick(beta, "❓"))
    assert text(context, "response_rules") == body(beta)
    await route(context, beta, back(beta))
    await route(context, beta, back(beta))
    assert body(beta) == second_page
    await route(context, beta, back(beta))
    assert callback(beta, ":pending")
    assert text(context, "inbox_count_button", count=10) in [b.text for b in buttons(beta)]
    # The independent Alpha screen still returns to Alpha.
    await route(context, alpha, back(alpha))
    assert text(context, "inbox_count_button", count=1) in [b.text for b in buttons(alpha)]
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_future_visibility_no_response_then_live_availability(tmp_path, language):
    db, config, context, query = setup(tmp_path, language, count=1)
    await open_country(context, query, db, config)
    assert text(context, "action_later", move=2) in body(query)
    await route(context, query, pick(query, "Beta request"))
    assert text(context, "not_yet_available") in body(query)
    assert len(buttons(query)) == 2  # Help and Back only.
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, pick(query, "❓"))
    await route(context, query, back(query))
    unchanged(db, before, disk, context)
    db.commit(lambda state: state["global_variables"].update(move_number=2))
    await route(context, query, back(query))
    await route(context, query, pick(query, "Beta request"))
    assert pick(query, "Yes" if language == "en" else "Так")


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_long_country_page_detail_page_help_and_back(tmp_path, language):
    db, config, context, query = setup(tmp_path, language, count=0)
    db.commit(lambda state: state["countries"]["Beta"]["extra_resources"].update(
        {f"Long resource {index} " + "🇺🇦" * 20: index for index in range(80)}))
    pending(db, description="Description 🇺🇦 & <markup> " * 400)

    async def edit(text, **kwargs):
        # Shared detail pages add their heading above the 3500-unit body.
        assert_telegram_message(text, limit=4096, **kwargs)

    query.edit_message_text = AsyncMock(side_effect=edit)
    await country.show_country_view(query, context, config, db, country_name="Beta", page=1)
    overview = body(query)
    await route(context, query, callback(query, ":pending"))
    await route(context, query, pick(query, "Request"))
    await route(context, query, pick(query, "Next" if language == "en" else "Далі"))
    detail_page = body(query)
    await route(context, query, pick(query, "❓"))
    await route(context, query, back(query))
    assert body(query) == detail_page
    await route(context, query, back(query))
    await route(context, query, back(query))
    assert body(query) == overview


@pytest.mark.parametrize("boundary", ["user", "message", "chat", "forged", "index", "restart",
                                      "reload", "entry_reload", "ownership", "registration", "generation"])
@pytest.mark.parametrize("action", ["back", "help", "response"])
async def test_country_callbacks_reject_changed_identity_and_authority(tmp_path, boundary, action):
    db, config, context, query = setup(tmp_path, count=0)
    pending(db, title="Guarded")
    await country.show_country_view(query, context, config, db, country_name="Beta")
    entry = callback(query, ":pending")
    await route(context, query, entry)
    await route(context, query, pick(query, "Guarded"))
    old = back(query) if action == "back" else pick(query, "❓" if action == "help" else "Yes")
    if boundary == "user":
        query.from_user.id = 23  # Also an eligible controller, but not this session's actor.
    elif boundary == "message":
        query.message.message_id += 1
    elif boundary == "chat":
        query.message.chat.id += 1
    elif boundary == "forged":
        old = "r:c:forged:0"
    elif boundary == "index":
        old = old.rsplit(":", 1)[0] + ":9999"
    elif boundary == "restart":
        context.user_data.clear()
    elif boundary in {"reload", "entry_reload"}:
        db = Database(path=db.path, remote_mirror=None)
        context.application.bot_data["db"] = db
        if boundary == "entry_reload":
            old = entry
    elif boundary == "ownership":
        db.remove_player_country(22, "Beta")
    elif boundary == "registration":
        db.commit(lambda state: state["players"]["22"].update(registered=False))
    elif boundary == "generation":
        context.application.bot_data["database_manager"] = SimpleNamespace(generation=1)
    before, disk = db.snapshot(), db.path.read_bytes()
    query.edit_message_text.reset_mock()
    await route(context, query, old)
    assert query.answer.await_args.kwargs["show_alert"]
    query.edit_message_text.assert_not_awaited()
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_global_sysadmin_and_country_entry_do_not_contaminate_each_other(tmp_path, language):
    db, config, context, query = setup(tmp_path, language)
    await open_country(context, query, db, config)
    country_back = back(query)
    await route(context, query, "r:i:1")
    assert back(query) == "menu:main"
    assert "Alpha request" in body(query) or "Alpha request" in [b.text for b in buttons(query)]
    await route(context, query, country_back)
    assert callback(query, ":pending")
    pending(db, kind="admin_approval", title="SysAdmin only")
    admin = callback_query(200)
    await route(context, admin, "r:i")
    assert "SysAdmin only" in body(admin)
    assert "Beta request" not in body(admin)
    assert back(admin) == "sysadmin:panel"
    await route(context, admin, next(b.callback_data for b in buttons(admin) if "SysAdmin only" in b.text))
    assert back(admin) == "r:i"  # Global pagination clamps independently of country entry.


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_one_response_resolves_and_preserves_country_return_with_no_extra_recipients(tmp_path, language):
    db, config, context, query = setup(tmp_path, language, count=0)
    record = pending(db, title="One response")
    await open_country(context, query, db, config)
    await route(context, query, pick(query, "One response"))
    response = pick(query, "Yes" if language == "en" else "Так")
    await route(context, query, response)
    resolved = db.snapshot()["resolutions"][record["id"]]
    assert resolved["status"] == "resolved"
    assert [r["actor_id"] for r in resolved["responses"]] == [22]
    assert resolved["outcome"]["effects"] == []
    assert ResolutionService(db).view(record["id"])["eligible_actor_ids"] == []
    await route(context, query, back(query))
    assert text(context, "inbox_empty") in body(query)
    await route(context, query, back(query))
    assert not any(":pending" in b.callback_data for b in buttons(query))
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, response)
    assert query.answer.await_args.kwargs["show_alert"]
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("start,end", list(permutations(("normal", "testing", "showcase"), 2)))
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_all_mode_switches_and_replacement_invalidate_pending_navigation(tmp_path, start, end, language):
    manager, app, contexts = _environment(tmp_path, language)
    context = contexts[91]
    if start != "normal":
        manager.switch(app, actor_user_id=91, mode=start)
    db, config = manager.active, app.bot_data["config"]
    db.register_player(91)
    name = next(iter(db.snapshot()["countries"]))
    db.add_player_country(91, name)
    pending(db, source=name, responder=name)
    query = _query()
    manager.refresh_session(context)
    await open_country(context, query, db, config, name)
    old = back(query)
    # A stale envelope is rejected even with a timestamp forged to look current.
    manager.switch(app, actor_user_id=91, mode=end)
    snapshots = {mode: (database.snapshot(), database.path.read_bytes())
                 for mode, database in (("normal", manager.normal), ("testing", manager.testing),
                                        ("showcase", manager.showcase)) if database is not None}
    query.edit_message_text.reset_mock()
    await route(context, query, old)
    assert query.answer.await_args.kwargs["show_alert"]
    query.edit_message_text.assert_not_awaited()
    for mode, (snapshot, disk) in snapshots.items():
        database = manager.normal if mode == "normal" else getattr(manager, mode)
        assert database.snapshot() == snapshot and database.path.read_bytes() == disk
    context.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_target_selector_proposal_help_response_and_stale_revision_keep_context(tmp_path, language):
    db, config, context, query = setup(tmp_path, language, count=0)
    record = pending(db, kind="choice", slots=[{
        "kind": "country", "bindings": ["recipient"], "min": 1, "max": 1, "allow_self": True}])
    await open_country(context, query, db, config)
    await route(context, query, pick(query, "Request"))
    proposal = pick(query, "Yes" if language == "en" else "Так")
    # Slot selector is the first button; it remains within this country workflow.
    await route(context, query, buttons(query)[0].callback_data)
    selector_back = back(query)
    await route(context, query, selector_back)
    await route(context, query, buttons(query)[0].callback_data)
    await route(context, query, pick(query, "Alpha"))
    accepted = db.snapshot()["resolutions"][record["id"]]
    assert accepted["target_bindings"]["countries"] == {"recipient": "Alpha"}
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, proposal)
    assert query.answer.await_args.kwargs["show_alert"]
    unchanged(db, before, disk, context)
    await route(context, query, pick(query, "❓"))
    assert text(context, "response_rules") in body(query)
    assert text(context, "target_help") in body(query)
    await route(context, query, back(query))
    await route(context, query, pick(query, "Yes" if language == "en" else "Так"))
    await route(context, query, pick(query, "Confirm proposal" if language == "en" else "Підтвердити пропозицію"))
    resolved = db.snapshot()["resolutions"][record["id"]]
    assert resolved["status"] == "resolved" and len(resolved["responses"]) == 1
    assert resolved["responses"][0]["target_bindings"]["countries"] == {"recipient": "Alpha"}
    await route(context, query, back(query))
    assert "Beta" in body(query) and text(context, "inbox_empty") in body(query)
    await route(context, query, back(query))
    assert callback(query, ":wars:0")
    context.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_advanced_stage_keeps_origin_country_and_existing_recipient_set(tmp_path, language):
    db, config, context, query = setup(tmp_path, language, count=0)
    db.create_country("Gamma", {"resources": {"money": 100}})
    db.register_player(33)
    db.add_player_country(33, "Gamma")
    stages = [{"id": "first", "kind": "country_approval",
               "scope": {"kind": "country", "country": "Beta"},
               "options": [{"id": "accept", "label": "Continue", "result": "continue", "effects": []}]},
              {"id": "last", "kind": "country_approval",
               "scope": {"kind": "country", "country": "Gamma"},
               "options": [{"id": "accept", "label": "Accept", "result": "success", "effects": []}]}]
    record = pending(db, title="Handoff", stages=stages)
    await open_country(context, query, db, config)
    await route(context, query, pick(query, "Handoff"))
    response = pick(query, "Continue")
    await route(context, query, response)
    assert "Gamma" in body(query)
    assert all("Accept" != b.text for b in buttons(query))
    current = ResolutionService(db).view(record["id"])
    assert current["eligible_actor_ids"] == [33]
    assert len(current["responses"]) == 1 and current["responses"][0]["actor_id"] == 22
    assert [call.kwargs["chat_id"] for call in context.bot.send_message.await_args_list] == [33]
    before, disk = db.snapshot(), db.path.read_bytes()
    sends = context.bot.send_message.await_count
    await route(context, query, response)
    assert query.answer.await_args.kwargs["show_alert"]
    await route(context, query, pick(query, "❓"))
    await route(context, query, back(query))
    await route(context, query, back(query))
    assert "Beta" in body(query) and text(context, "inbox_empty") in body(query)
    assert "Handoff" not in body(query)
    await route(context, query, back(query))
    assert text(context, "inbox_count_button", count=1) not in [b.text for b in buttons(query)]
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert context.bot.send_message.await_count == sends


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_active_snapshot_replacement_invalidates_entry_and_resolution_envelopes(tmp_path, language):
    manager, app, contexts = _environment(tmp_path, language)
    context, query = contexts[11], _query(actor=11)
    manager.refresh_session(context)
    pending(manager.active, responder="Normal", source="Normal")
    config = app.bot_data["config"]
    await country.show_country_view(query, context, config, manager.active, country_name="Normal")
    entry = callback(query, ":pending")
    await route(context, query, entry)
    old = back(query)
    manager.replaced(app)
    before, disk = manager.active.snapshot(), manager.active.path.read_bytes()
    for data in (entry, old):
        query.edit_message_text.reset_mock()
        await route(context, query, data)
        assert query.answer.await_args.kwargs["show_alert"]
        query.edit_message_text.assert_not_awaited()
    unchanged(manager.active, before, disk, context)
