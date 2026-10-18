"""Player war UX: compact country overview, move-based details and session safety.

These tests use isolated JSON databases and fake Telegram transport only.
"""
import importlib
from types import SimpleNamespace

import pytest

from bot.telegram.common import format_war_lines
from capability_test_support import make_world, own, telegram_context, callback_query
from telegram_html_assertions import assert_telegram_html

main = importlib.import_module("bot.main")
pytestmark = [pytest.mark.anyio, pytest.mark.core]


async def route(context, query, data):
    query.data = data
    await main.handle_callback(SimpleNamespace(callback_query=query), context)


def buttons(query):
    return [
        button for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]


def callback(query, fragment):
    return next(button.callback_data for button in buttons(query) if fragment in button.callback_data)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_country_shows_only_active_opponents_and_my_wars_shows_full_move_details(tmp_path, language):
    db, config = make_world(tmp_path / "wars.json")
    own(db)
    db.set_player_language(22, language)
    db.start_war("Alpha", "Beta")
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    translate = context.application.bot_data["i18n"].get_translator(language)

    await route(context, query, "menu:my_country")
    overview = assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500)
    assert "Alpha" in overview
    assert "war 0" not in overview
    assert translate("wars", "started_move", move=1) not in overview
    assert translate("country_view", "wars_heading") in overview
    detail_callback = callback(query, ":wars:0")
    assert next(b.text for b in buttons(query) if b.callback_data == detail_callback) == translate(
        "country_view", "my_wars_button")

    await route(context, query, detail_callback)
    details = assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500)
    assert "war 0" in details
    assert translate("wars", "started_move", move=1) in details
    assert translate("wars", "status_active") in details
    assert " UTC" not in details
    assert "2026-" not in details

    await route(context, query, callback(query, ":wars_back"))
    assert "Alpha" in assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    context.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_my_wars_shows_ended_war_by_move_and_omits_ended_opponent_from_overview(tmp_path, language):
    db, config = make_world(tmp_path / "ended.json")
    own(db)
    db.set_player_language(22, language)
    db.start_war("Alpha", "Beta")
    db.end_war("Alpha", "Beta", reason="peace")
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    translate = context.application.bot_data["i18n"].get_translator(language)

    await route(context, query, "menu:my_country")
    overview = assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500)
    assert translate("country_view", "wars_heading") not in overview
    await route(context, query, callback(query, ":wars:0"))
    details = assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500)
    assert "war 0" in details
    assert translate("wars", "ended_move", move=1) in details
    assert translate("wars", "started_move", move=1) in details
    assert " UTC" not in details
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_my_wars_empty_state_and_back_navigation(tmp_path, language):
    db, config = make_world(tmp_path / "empty.json")
    own(db)
    db.set_player_language(22, language)
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    translate = context.application.bot_data["i18n"].get_translator(language)

    await route(context, query, "menu:my_country")
    await route(context, query, callback(query, ":wars:0"))
    assert translate("country_view", "no_wars") in assert_telegram_html(
        query.edit_message_text.await_args.args[0], limit=3500)
    assert callback(query, ":wars_back")
    await route(context, query, callback(query, ":wars_back"))
    assert callback(query, ":wars:0")
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_my_wars_long_list_pages_are_complete_and_read_only(tmp_path, language):
    db, config = make_world(tmp_path / "many_wars.json")
    own(db)
    db.set_player_language(22, language)
    for index in range(48):
        name = f"Opponent {index:02} 😀 <&>"
        db.create_country(name, {"flag": "🚩", "resources": {}})
        db.start_war("Beta", name)
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    translate = context.application.bot_data["i18n"].get_translator(language)
    await route(context, query, "menu:my_country")
    await route(context, query, callback(query, ":wars:0"))

    page_texts = []
    while True:
        page = query.edit_message_text.await_args.args[0]
        page_texts.append(assert_telegram_html(page, limit=3500))
        indicator = next((b.callback_data for b in buttons(query) if ":wars_info" in b.callback_data), None)
        if indicator is not None:
            edits = query.edit_message_text.await_count
            await route(context, query, indicator)
            assert query.edit_message_text.await_count == edits
        following = next((b.callback_data for b in buttons(query)
                          if ":wars:" in b.callback_data and
                          b.text == translate("admin_list_navigation", "next")), None)
        if following is None:
            break
        await route(context, query, following)
        assert len(page_texts) < 100
    assert len(page_texts) >= 2
    combined = "".join(page_texts)
    for index in range(48):
        assert combined.count(f"Opponent {index:02} 😀 <&>") == 1
    assert " UTC" not in combined

    previous = next(b.callback_data for b in buttons(query)
                    if ":wars:" in b.callback_data and
                    b.text == translate("admin_list_navigation", "prev"))
    await route(context, query, previous)
    assert query.edit_message_text.await_args.args[0] != page
    assert db.snapshot() == before and db.path.read_bytes() == disk


async def test_my_wars_rechecks_owner_and_session_on_every_navigation(tmp_path):
    db, config = make_world(tmp_path / "authority.json")
    own(db)
    db.start_war("Alpha", "Beta")
    context, query = telegram_context(db, config), callback_query(22)
    await route(context, query, "menu:my_country")
    wars_callback = callback(query, ":wars:0")
    query.from_user.id = 11
    query.edit_message_text.reset_mock()
    await route(context, query, wars_callback)
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs["show_alert"] is True
    query.from_user.id = 22
    db.remove_player_country(22, "Beta")
    query.answer.reset_mock()
    await route(context, query, wars_callback)
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs["show_alert"] is True


def test_player_war_format_never_leaks_wall_clock_but_admin_can_request_it():
    war = {"id": "war 42", "countries": ["Alpha", "Beta"],
           "started_move": 2, "ended_move": 4,
           "started_at": 1730000000.0, "ended_at": 1730086400.0}
    player = format_war_lines([war], "Beta", current_move=5)[0]
    admin = format_war_lines([war], "Beta", current_move=5, include_timestamps=True)[0]
    assert "started move 2" in player and "ended move 4" in player
    assert " UTC" not in player
    assert " UTC" in admin
