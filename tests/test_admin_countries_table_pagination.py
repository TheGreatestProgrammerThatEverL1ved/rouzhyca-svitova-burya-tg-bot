"""Read-only Admin table navigation using isolated databases and fake Telegram."""
import json
from pathlib import Path

import pytest
from telegram.error import BadRequest

from bot.campaign_localization import campaign_text
from bot.config import BotConfig
from bot.database import Database
from bot.telegram.common import get_translator
from bot.utils import format_resource_label
from capability_test_support import callback_query, telegram_context
from telegram_html_assertions import assert_telegram_html, assert_telegram_message
from test_test_mode import _environment, _query, _route


pytestmark = [pytest.mark.anyio, pytest.mark.core]
ROOT = Path(__file__).resolve().parents[1]
PREFIX = "admin:countries_table"


def _buttons(query):
    return [button for row in query.edit_message_text.await_args.kwargs[
        "reply_markup"].inline_keyboard for button in row]


def _navigation(query, translate, direction):
    label = translate("admin_list_navigation", direction)
    return next((button.callback_data for button in _buttons(query)
                 if button.text == label), None)


async def _checked_edit(text, **kwargs):
    # Reproduce the production rejection before checking balanced HTML/keyboard.
    if len(text.encode("utf-16-le")) // 2 > 4096:
        raise BadRequest("Message_too_long")
    assert_telegram_message(text, **kwargs)


def _setup(tmp_path, language="en", payload=None):
    config = BotConfig(bot_token="123:test", enable_i18n=True, default_language=language)
    db = Database(path=tmp_path / "isolated.json", remote_mirror=None, enable_i18n=True)
    if payload is not None:
        db.replace_data(payload)
    db.set_default_language(language)
    db.add_admin(100)
    db.add_sysadmin(200)
    for actor in (100, 200, 300):
        db.register_player(actor)
        db.set_player_language(actor, language)
    context = telegram_context(db, config)
    query = callback_query(100)
    query.edit_message_text.side_effect = _checked_edit
    return db, context, query, get_translator(context, 100)


async def _browse(context, query, translate):
    await _route(context, query, PREFIX)
    pages = []
    while True:
        pages.append(query.edit_message_text.await_args.args[0])
        assert any(button.callback_data == "admin:panel:back" for button in _buttons(query))
        indicator = next(button for button in _buttons(query) if button.callback_data == "admin:noop")
        assert indicator.text.startswith(str(len(pages)) + "/")
        previous = _navigation(query, translate, "prev")
        assert previous == (f"{PREFIX}:page:{len(pages) - 2}" if len(pages) > 1 else None)
        forward = _navigation(query, translate, "next")
        if forward is None:
            assert indicator.text == f"{len(pages)}/{len(pages)}"
            break
        assert forward == f"{PREFIX}:page:{len(pages)}"
        await _route(context, query, forward)
        assert len(pages) < 100
    return pages


def _bodies(pages, translate):
    heading = translate("admin_countries_table", "title") + "\n"
    assert all(page.startswith(heading) for page in pages)
    return [assert_telegram_html(page[len(heading):]) for page in pages]


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_complete_1910_table_is_safe_complete_and_navigable(tmp_path, language):
    source = ROOT / "docs/Games/Third-Svitova-Burya-1910/database.json"
    source_bytes = source.read_bytes()
    db, context, query, translate = _setup(tmp_path, language, json.loads(source_bytes))
    before, disk = db.snapshot(), db.path.read_bytes()
    pages = await _browse(context, query, translate)
    assert len(pages) >= (2 if language == "en" else 1)
    bodies = _bodies(pages, translate)
    complete = "".join(bodies)
    assert len(before["countries"]) == 18
    for name, country in before["countries"].items():
        header = f"{country['flag']} {campaign_text(name, translate)}\n"
        assert complete.count(header) == 1
        # Each campaign country fits on one page and keeps its data together.
        body = next(body for body in bodies if header in body)
        section = body.split(header, 1)[1].split("\n")
        expected = []
        for resource, value in country["resources"].items():
            exempt = country.get("cap_exempt", {}).get(resource, 0)
            amount = str(value)
            if exempt:
                amount = f"{value + exempt} (" + translate(
                    "country", "military_pool_breakdown", regular=value, exempt=exempt) + ")"
            expected.append(f"{format_resource_label(resource, translator=translate)}: {amount}")
        assert section[0] == " • ".join(expected)
        disabled = country.get("disabled_resources", [])
        extras = {key: value for key, value in country.get("extra_resources", {}).items()
                  if key not in disabled}
        if extras:
            expected_extra = ", ".join(f"{format_resource_label(key, translator=translate)}: {value}"
                                       for key, value in sorted(extras.items()))
            assert translate("admin_countries_table", "extras_label", extras=expected_extra) in section
        if disabled:
            names = ", ".join(f"{format_resource_label(key, translator=translate)} ({key})"
                              for key in sorted(disabled))
            assert translate("admin_countries_table", "disabled_label", resources=names) in section
    for index in range(len(pages) - 2, -1, -1):
        back = _navigation(query, translate, "prev")
        assert back == f"{PREFIX}:page:{index}"
        await _route(context, query, back)
        assert query.edit_message_text.await_args.args[0] == pages[index]
    assert _navigation(query, translate, "prev") is None
    if len(pages) > 1:
        await _route(context, query, _navigation(query, translate, "next"))
        assert query.edit_message_text.await_args.args[0] == pages[1]
    await _route(context, query, "admin:panel:back")
    assert query.edit_message_text.await_args.args[0] == translate("admin_panel", "heading")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert source.read_bytes() == source_bytes
    context.bot.send_message.assert_not_awaited()


def _populate_large_table(db, count=16):
    countries = {
        f"Country {index:02} <&> 🧭": {
            "name": f"Country {index:02} <&> 🧭", "flag": "🏳️ <flag&>",
            "resources": {"money": 1000 + index, "divisions": 9, "ships": 3},
            "cap_exempt": {"divisions": 4, "ships": 2},
            "extra_resources": {"crystal": 2000 + index, "blocked<&>": 999999},
            "disabled_resources": ["blocked<&>"], "players": [],
        } for index in range(count)
    }
    db.update(lambda state: state.update(countries=countries))
    return countries


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_oversized_unicode_sections_preserve_exact_information(tmp_path, language):
    db, context, query, _ = _setup(tmp_path, language)
    countries = _populate_large_table(db, count=2)
    # A single resource label exceeds a Telegram message, even before markup.
    label = "START🧭 " + "😀 <ore> & é Ї " * 350 + " END"
    db.set_locale_override(language, "resources", "crystal", label)
    # Refresh after setting overrides, as the normal runtime does for locale edits.
    context = telegram_context(db, context.application.bot_data["config"])
    translate = get_translator(context, 100)
    before, disk = db.snapshot(), db.path.read_bytes()
    pages = await _browse(context, query, translate)
    assert len(pages) > 3
    actual = "".join(_bodies(pages, translate))
    expected = []
    for name in sorted(countries):
        country = countries[name]
        expected.append(f"🏳️ <flag&> {name}\n")
        expected.append(
            f"{format_resource_label('money', translator=translate)}: {country['resources']['money']} • "
            f"{format_resource_label('divisions', translator=translate)}: 13 (" + translate(
                "country", "military_pool_breakdown", regular=9, exempt=4) + ") • "
            f"{format_resource_label('ships', translator=translate)}: 5 (" + translate(
                "country", "military_pool_breakdown", regular=3, exempt=2) + ")\n")
        expected.append(translate("admin_countries_table", "extras_label", extras=(
            f"⚙️ {label}: {country['extra_resources']['crystal']}")) + "\n")
        expected.append(translate("admin_countries_table", "disabled_label", resources=(
            f"{format_resource_label('blocked<&>', translator=translate)} (blocked<&>)")) + "\n")
    assert actual == "".join(expected)
    assert "999999" not in actual  # Disabled extras retain their original visibility rule.
    assert len(actual.encode("utf-16-le")) // 2 > 4096
    assert db.snapshot() == before and db.path.read_bytes() == disk
    context.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_active_wars_are_complete_localized_and_escaped(tmp_path, language):
    db, context, query, translate = _setup(tmp_path, language)
    countries = _populate_large_table(db, count=2)
    first, second = countries
    db.update(lambda state: state.update(wars={
        "active": {"id": "war <&lt;&> 🧭", "countries": [first, second],
                   "started_at": 0, "started_move": 1, "ended_at": None},
        "ended": {"id": "ENDED-WAR", "countries": [first, second], "ended_at": 1},
    }))
    before, disk = db.snapshot(), db.path.read_bytes()
    pages = await _browse(context, query, translate)
    actual = "".join(_bodies(pages, translate))
    timing = translate("wars", "timing", active_moves=1, next_move=2,
                       eligibility=translate("wars", "not_eligible"))
    for opponent in countries:
        war = (f"⚔️ war <&lt;&> 🧭 · {translate('wars', 'versus')} 🏳️ <flag&> {opponent} "
               f"({translate('wars', 'status_active')}, " + translate(
                   "wars", "started", date="1970-01-01 00:00 UTC") + f", {timing})")
        assert actual.count(translate("admin_countries_table", "wars_label", wars=war)) == 1
    assert "ENDED-WAR" not in actual
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("count", [0, 1])
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_empty_and_single_page_tables(tmp_path, language, count):
    db, context, query, translate = _setup(tmp_path, language)
    _populate_large_table(db, count=count)
    before, disk = db.snapshot(), db.path.read_bytes()
    pages = await _browse(context, query, translate)
    assert len(pages) == 1
    if not count:
        assert pages == [translate("admin_countries_table", "empty")]
    else:
        assert "Country 00" in pages[0]
    assert _navigation(query, translate, "prev") is None
    assert _navigation(query, translate, "next") is None
    await _route(context, query, "admin:noop")
    assert query.edit_message_text.await_count == 1
    await _route(context, query, "admin:panel:back")
    assert query.edit_message_text.await_args.args[0] == translate("admin_panel", "heading")
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("suffix, last", [
    (":page:0", False), (":page:-8", False), (":page:banana", False),
    (":page:", False), (":page", False), (":garbage:2", False),
    (":page:2:extra", False), (":2", False), (":page:1.5", False),
    (":page:9999999999999999999999999999999999999999", True),
])
async def test_malformed_and_out_of_range_callbacks(tmp_path, suffix, last):
    db, context, query, translate = _setup(tmp_path)
    _populate_large_table(db, count=40)
    before, disk = db.snapshot(), db.path.read_bytes()
    pages = await _browse(context, query, translate)
    assert len(pages) >= 3
    await _route(context, query, PREFIX + suffix)
    assert query.edit_message_text.await_args.args[0] == pages[-1 if last else 0]
    assert db.snapshot() == before and db.path.read_bytes() == disk


async def test_stale_page_rebuilds_after_country_removal(tmp_path):
    db, context, query, translate = _setup(tmp_path)
    countries = _populate_large_table(db, count=40)
    pages = await _browse(context, query, translate)
    assert len(pages) >= 3
    final_index = len(pages) - 1
    db.update(lambda state: state.update(countries={next(iter(countries)): next(iter(countries.values()))}))
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, f"{PREFIX}:page:{final_index}")
    assert "Country 00" in query.edit_message_text.await_args.args[0]
    assert next(button.text for button in _buttons(query) if button.callback_data == "admin:noop") == "1/1"
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db.update(lambda state: state.update(countries={}))
    empty, empty_disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, f"{PREFIX}:page:{final_index}")
    assert query.edit_message_text.await_args.args[0] == translate("admin_countries_table", "empty")
    assert db.snapshot() == empty and db.path.read_bytes() == empty_disk
    assert before["countries"] and disk != empty_disk


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_first_middle_last_navigation_and_player_language(tmp_path, language):
    db, context, query, _ = _setup(tmp_path, "uk" if language == "en" else "en")
    db.set_player_language(100, language)
    translate = get_translator(context, 100)
    countries = _populate_large_table(db, count=40)
    before, disk = db.snapshot(), db.path.read_bytes()
    pages = await _browse(context, query, translate)
    assert len(pages) >= 3
    complete = "".join(_bodies(pages, translate))
    for name in countries:
        assert complete.count(f"🏳️ <flag&> {name}\n") == 1
    for index in range(len(pages) - 2, -1, -1):
        await _route(context, query, _navigation(query, translate, "prev"))
        assert query.edit_message_text.await_args.args[0] == pages[index]
    assert _navigation(query, translate, "prev") is None
    await _route(context, query, _navigation(query, translate, "next"))
    assert query.edit_message_text.await_args.args[0] == pages[1]
    assert _navigation(query, translate, "prev") and _navigation(query, translate, "next")
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("actor", [100, 200, 300])
async def test_admin_and_sysadmin_authority_is_rechecked_on_navigation(tmp_path, actor):
    db, context, query, translate = _setup(tmp_path)
    _populate_large_table(db, count=40)
    query.from_user.id = actor
    before, disk = db.snapshot(), db.path.read_bytes()
    for callback in [PREFIX, PREFIX + ":page:1", PREFIX + ":page:invalid"]:
        await _route(context, query, callback)
        text = query.edit_message_text.await_args.args[0]
        assert ("Country" in text) == (actor in (100, 200))
        if actor == 300:
            assert text == translate("admin_panel", "not_admin")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    if actor in (100, 200):
        (db.remove_admin if actor == 100 else db.remove_sysadmin)(actor)
        revoked, revoked_disk = db.snapshot(), db.path.read_bytes()
        await _route(context, query, PREFIX + ":page:1")
        assert query.edit_message_text.await_args.args[0] == translate("admin_panel", "not_admin")
        assert db.snapshot() == revoked and db.path.read_bytes() == revoked_disk


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_switch_uses_current_database_and_rejects_old_message(tmp_path, language):
    manager, app, contexts = _environment(tmp_path, language)
    context, query = contexts[91], _query()
    query.edit_message_text.side_effect = _checked_edit
    _populate_large_table(manager.normal, count=40)
    translate = get_translator(context, 91)
    pages = await _browse(context, query, translate)
    saved_callback = f"{PREFIX}:page:{len(pages) - 1}"
    normal_before, normal_disk = manager.normal.snapshot(), manager.normal.path.read_bytes()
    # A real manager switch only touches this test's temporary sandbox files.
    manager.switch(app, mode="testing", actor_user_id=91)
    manager.active.set_default_language(language)
    manager.runtime.refresh_i18n()
    translate = get_translator(context, 91)
    before, disk = manager.active.snapshot(), manager.active.path.read_bytes()
    await _route(context, query, saved_callback)
    saved_text = query.edit_message_text.await_args.args[0]
    testing_pages = await _browse(context, query, translate)
    assert saved_text == testing_pages[min(len(pages) - 1, len(testing_pages) - 1)]
    complete = "".join(_bodies(testing_pages, translate))
    for country in before["countries"]:
        assert campaign_text(country, translate) in complete
    assert "Country" not in complete
    assert manager.active.snapshot() == before and manager.active.path.read_bytes() == disk
    old_query = _query(date=query.message.date.replace(year=2000))
    old_query.edit_message_text.side_effect = _checked_edit
    await _route(context, old_query, saved_callback)
    assert old_query.answer.await_args.kwargs["show_alert"] is True
    assert "Country" not in old_query.edit_message_text.await_args.args[0]
    assert manager.active.snapshot() == before and manager.active.path.read_bytes() == disk
    assert manager.normal.snapshot() == normal_before and manager.normal.path.read_bytes() == normal_disk
    context.bot.send_message.assert_not_awaited()


async def test_oversized_localized_heading_is_itself_paginated(tmp_path):
    db, context, query, _ = _setup(tmp_path)
    _populate_large_table(db, count=1)
    title = "Heading 🧭 &amp; " * 1000
    db.set_locale_override("en", "admin_countries_table", "title", f"<b>{title}</b>")
    context = telegram_context(db, context.application.bot_data["config"])
    translate = get_translator(context, 100)
    before, disk = db.snapshot(), db.path.read_bytes()
    pages = await _browse(context, query, translate)
    actual = "".join(assert_telegram_html(page) for page in pages)
    assert actual.startswith("Heading 🧭 & " * 1000 + "\n")
    assert actual.count("Country 00 <&> 🧭") == 1
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("error", ["Message is not modified", "Message_too_long", "Chat not found"])
async def test_identical_page_edits_are_safe_and_other_transport_errors_surface(tmp_path, error):
    db, context, query, translate = _setup(tmp_path)
    _populate_large_table(db, count=1)
    await _browse(context, query, translate)
    before, disk = db.snapshot(), db.path.read_bytes()
    query.edit_message_text.side_effect = BadRequest(error)
    if error == "Message is not modified":
        await _route(context, query, PREFIX + ":page:9999")
    else:
        with pytest.raises(BadRequest, match=error):
            await _route(context, query, PREFIX + ":page:9999")
    assert db.snapshot() == before and db.path.read_bytes() == disk
