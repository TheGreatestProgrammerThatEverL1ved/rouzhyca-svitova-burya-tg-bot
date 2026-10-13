"""Actual production France text through presentation and routed country views."""
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.constants import ParseMode

from bot.i18n import I18nManager
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.wt_rules import global_values
from bot.presentation import describe_country, paginate_html, paginate_markdown_html
from bot.telegram.country import _active_spirits
from bot.utils import build_country
from telegram_html_assertions import assert_telegram_html
from test_production_1910 import production_campaign_bytes, COUNTRY, config, db


main = importlib.import_module("bot.main")
FRANCE = COUNTRY["france"]
LOANS = ((100, 150, "+50"), (200, 275, "+100"), (300, 400, "+125"), (500, 650, "+125"))


def assert_loans(text):
    for loan, repayment, bonus in LOANS:
        assert (f"• Позика: {loan} фін.\nПовернути через 3 ходи: {repayment} фін.\n"
                f"Бонус, якщо гроші передані іншій державі: {bonus} фін.") in text


@pytest.mark.parametrize("language", ["en", "uk"])
def test_canonical_france_and_all_country_descriptions_are_telegram_safe(db, config, language):
    state = db.snapshot()
    canonical = state["countries"][FRANCE]["description"]
    assert "### Варіанти позик\n\n| Позика |" in canonical
    translator = I18nManager(config).get_translator(language)
    for name, record in state["countries"].items():
        rendered = describe_country(build_country(record), state["global_variables"], translator=translator)
        pages = paginate_html(rendered)
        visible = "".join(assert_telegram_html(page, limit=3500) for page in pages)
        if name == FRANCE:
            assert_loans(visible)
            assert_loans("".join(assert_telegram_html(page, limit=1800)
                                 for page in paginate_markdown_html(canonical)))
    assert db.snapshot() == state


def setup_route(db, config, language):
    db.set_player_language(5, language)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config), "resource_emojis": {}}),
        user_data={})

    async def validate_edit(text, **kwargs):
        if kwargs.get("parse_mode") == ParseMode.HTML:
            assert_telegram_html(text, limit=3500)
        for row in kwargs["reply_markup"].inline_keyboard:
            for button in row:
                assert len(button.callback_data.encode()) <= 64

    query = SimpleNamespace(from_user=SimpleNamespace(id=5),
                            message=SimpleNamespace(message_id=1, chat=SimpleNamespace(id=5)),
                            answer=AsyncMock(), edit_message_text=AsyncMock(side_effect=validate_edit),
                            data="menu:my_country")
    return context, query


def callbacks(query):
    return [button for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row]


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("selector", [False, True])
async def test_actual_my_country_and_multi_country_france_routes(db, config, language, selector):
    if selector:
        for name in db.snapshot()["countries"]:
            db.add_player_country(5, name)
    context, query = setup_route(db, config, language)
    before = db.snapshot()
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    if selector:
        # Exercise selector pagination through the actual sorted ownership list.
        for _ in range(3):
            if any(button.text == FRANCE for button in callbacks(query)):
                break
            query.data = next(button.callback_data for button in callbacks(query)
                              if ":page:" in button.callback_data and
                              button.text == I18nManager(config).get_translator(language)("admin_list_navigation", "next"))
            await main.handle_callback(SimpleNamespace(callback_query=query), context)
        query.data = next(button.callback_data for button in callbacks(query) if button.text == FRANCE)
        assert query.data.startswith("country:choose:")
        await main.handle_callback(SimpleNamespace(callback_query=query), context)
    call = query.edit_message_text.await_args
    assert call.kwargs["parse_mode"] == ParseMode.HTML
    assert_loans(assert_telegram_html(call.args[0], limit=3500))
    assert db.snapshot() == before


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_long_france_country_pages_reachable_balanced_and_permission_checked(db, config, language):
    original = db.snapshot()["countries"][FRANCE]["description"]
    db.update(lambda state: state["countries"][FRANCE].update(
        description=original + "\n\n**" + "🇫🇷 & <long cell> " * 1000 + "**"))
    context, query = setup_route(db, config, language)
    before = db.snapshot()
    expected = describe_country(build_country(before["countries"][FRANCE], active_spirits=_active_spirits(before, FRANCE)),
                                global_values(before), effective_modifiers=resolve_effective_modifiers(before, FRANCE),
                                translator=I18nManager(config).get_translator(language))
    expected_visible = assert_telegram_html(expected, limit=100000)
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    pages = []
    while True:
        pages.append(assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500))
        next_button = next((button for button in callbacks(query)
                            if ":page:" in button.callback_data and
                            button.text == I18nManager(config).get_translator(language)("admin_list_navigation", "next")), None)
        if next_button is None:
            break
        query.data = next_button.callback_data
        await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert len(pages) > 1
    assert "".join(pages) == expected_visible
    assert_loans("".join(pages))
    assert db.snapshot() == before
    previous = next(button.callback_data for button in callbacks(query) if ":page:" in button.callback_data)
    query.data = previous
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500) == pages[-2]
    db.remove_player_country(5, FRANCE)
    query.edit_message_text.reset_mock()
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs["show_alert"] is True
