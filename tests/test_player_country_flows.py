"""Country callbacks keep the rendered actor country through navigation and writes."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application import CountryService, DecisionWarService
from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.telegram import country
from bot.telegram.player_country_context import resolve_text


def _record(name, *, deal_id=None):
    return {
        "name": name, "flag": "🏳️", "players": [],
        "resources": {"money": 1000, "factories": 0, "steel": 0},
        "extra_resources": {}, "disabled_resources": [], "modifiers": {},
        "deals": ([{"id": deal_id, "label": "Steel", "resource": "steel",
                    "price_per_unit": 20, "max_per_move": 5}] if deal_id else []),
    }


def _setup(tmp_path, names, *, second_controller=False):
    db = Database(path=tmp_path / "database.json")
    for index, name in enumerate(names):
        db.create_country(name, _record(name, deal_id=f"deal-{index}"))
    db.register_player(1, name="Player")
    for name in names:
        db.add_player_country(1, name)
    if second_controller:
        db.register_player(2, name="Other")
        db.add_player_country(2, names[0])
    config = BotConfig(bot_token="123:test", enable_i18n=True)
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={
            "config": config, "db": db, "i18n": I18nManager(config),
            "resource_emojis": {},
        }),
        user_data={},
    )
    return db, config, context


def _query(*, user=1, message_id=10):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user, full_name="Player", username=None),
        message=SimpleNamespace(message_id=message_id, reply_text=AsyncMock()),
        answer=AsyncMock(), edit_message_text=AsyncMock(),
    )


def _callbacks(query):
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    return [(button.text, button.callback_data) for row in markup.inline_keyboard
            for button in row]


async def _press(query, callback, context, config, db):
    await country.handle_country_actions(
        query, callback.split(":")[1:], context, config, db,
        menu_handler=AsyncMock(),
    )


@pytest.mark.anyio
async def test_zero_one_many_selector_and_unicode_pagination(tmp_path):
    db, config, context = _setup(tmp_path, [])
    query = _query()
    await country.show_country_view(query, context, config, db)
    assert "not assigned" in query.edit_message_text.await_args.args[0]

    long_name = "Україна 🇺🇦 " + "Дуже довга назва" * 12
    db.create_country(long_name, _record(long_name))
    db.add_player_country(1, long_name)
    await country.show_country_view(query, context, config, db)
    assert long_name in query.edit_message_text.await_args.args[0]
    assert all(len(callback.encode()) <= 64 for _, callback in _callbacks(query))

    for index in range(7):
        name = f"Country {index}"
        db.create_country(name, _record(name))
        db.add_player_country(1, name)
    await country.show_country_view(query, context, config, db)
    buttons = _callbacks(query)
    assert "Choose" in query.edit_message_text.await_args.args[0]
    assert len([label for label, _ in buttons if label.startswith("Country")]) == 6
    assert all(long_name not in callback and len(callback.encode()) <= 64
               for _, callback in buttons)
    next_callback = next(callback for label, callback in buttons if "Next" in label)
    await _press(query, next_callback, context, config, db)
    assert any(label == long_name for label, _ in _callbacks(query))
    select = next(callback for label, callback in _callbacks(query) if label == long_name)
    await _press(query, select, context, config, db)
    assert long_name in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio
async def test_independent_screens_old_button_and_forged_token(tmp_path):
    db, config, context = _setup(tmp_path, ["A", "B"])
    a = _query(message_id=10)
    b = _query(message_id=11)
    await country.show_country_view(a, context, config, db, country_name="A")
    a_buy = next(callback for _, callback in _callbacks(a) if ":buy:factories" in callback)
    await country.show_country_view(b, context, config, db, country_name="B")
    b_buy = next(callback for _, callback in _callbacks(b) if ":buy:factories" in callback)
    await country.show_country_view(a, context, config, db, country_name="B")
    await _press(a, a_buy, context, config, db)
    assert db.snapshot()["countries"]["A"]["resources"]["factories"] == 1
    assert db.snapshot()["countries"]["B"]["resources"]["factories"] == 0
    await _press(a, b_buy, context, config, db)
    impostor = _query(user=2, message_id=11)
    await _press(impostor, b_buy, context, config, db)
    await _press(b, "country:forged:buy:factories", context, config, db)
    await _press(b, "country:buy:factories", context, config, db)
    assert db.snapshot()["countries"]["B"]["resources"]["factories"] == 0
    assert b.answer.await_args.kwargs["show_alert"] is True
    await _press(b, b_buy, context, config, db)
    assert db.snapshot()["countries"]["B"]["resources"]["factories"] == 1
    restarted = SimpleNamespace(application=context.application, user_data={})
    await _press(b, b_buy, restarted, config, db)
    assert db.snapshot()["countries"]["B"]["resources"]["factories"] == 1


@pytest.mark.anyio
async def test_removed_ownership_and_deleted_country_reject_old_callbacks(tmp_path):
    db, config, context = _setup(tmp_path, ["A", "B"])
    query = _query()
    await country.show_country_view(query, context, config, db, country_name="A")
    buy = next(callback for _, callback in _callbacks(query) if ":buy:factories" in callback)
    db.remove_player_country(1, "A")
    before = db.snapshot()["countries"]["A"]["resources"].copy()
    await _press(query, buy, context, config, db)
    assert db.snapshot()["countries"]["A"]["resources"] == before
    assert query.answer.await_args.kwargs["show_alert"] is True
    db.add_player_country(1, "A")
    db.delete_country("A")
    await _press(query, buy, context, config, db)
    assert "A" not in db.snapshot()["countries"]


@pytest.mark.anyio
async def test_decisions_per_country_shared_slot_and_live_service_authorization(tmp_path):
    db, config, context = _setup(tmp_path, ["A", "B"], second_controller=True)
    for name in ("A", "B"):
        db.upsert_control_decision(name, {"number": 1, "name": "Wait", "enabled": True})
    for name in ("A", "B"):
        query = _query(message_id=10 if name == "A" else 11)
        await country.show_country_view(query, context, config, db, country_name=name)
        decisions_callback = next(callback for _, callback in _callbacks(query)
                                  if callback.endswith(":decisions"))
        await _press(query, decisions_callback, context, config, db)
        assert all(len(callback.encode()) <= 64 for _, callback in _callbacks(query))
        select = next(callback for _, callback in _callbacks(query)
                      if ":decision_select:1:" in callback)
        await _press(query, select, context, config, db)
    assert set(db.snapshot()["control_decision_choices"]) == {"A", "B"}
    assert DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=2, country="A", number=1).status == "cleared"
    assert set(db.snapshot()["control_decision_choices"]) == {"B"}
    assert DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=2, country="B", number=1).status == "unauthorized"
    db.remove_player_country(1, "B")
    assert DecisionWarService(db).toggle_decision_for_player(
        actor_user_id=1, country="B", number=1).status == "unauthorized"
    assert CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="B", deal_id="deal-1", quantity=1,
    ).status == "unauthorized"
    assert not resolve_text(context, 1, db, "forged", "A")


@pytest.mark.anyio
async def test_deal_quantity_keeps_country_and_reprices_at_commit(tmp_path):
    db, config, context = _setup(tmp_path, ["A", "B"])
    a = _query(message_id=10)
    b = _query(message_id=11)
    await country.show_country_view(a, context, config, db, country_name="A")
    deal_callback = next(callback for _, callback in _callbacks(a) if ":deal:" in callback)
    await _press(a, deal_callback, context, config, db)
    assert context.user_data["deal_purchase"]["country"] == "A"
    await country.show_country_view(b, context, config, db, country_name="B")

    def change_price(state):
        state["countries"]["A"]["deals"][0]["price_per_unit"] = 30
    db.update(change_price)
    message = SimpleNamespace(text="2", from_user=a.from_user, reply_text=AsyncMock())
    update = SimpleNamespace(message=message, effective_user=a.from_user)
    assert await country.handle_deal_quantity_input(update, context)
    snapshot = db.snapshot()
    assert snapshot["countries"]["A"]["resources"]["money"] == 940
    assert snapshot["countries"]["A"]["resources"]["steel"] == 2
    assert snapshot["countries"]["B"]["resources"]["steel"] == 0


@pytest.mark.anyio
async def test_deal_prompt_rejects_changed_owner_and_lost_session(tmp_path):
    db, config, context = _setup(tmp_path, ["A", "B"])
    query = _query()
    await country.show_country_view(query, context, config, db, country_name="A")
    deal_callback = next(callback for _, callback in _callbacks(query) if ":deal:" in callback)
    await _press(query, deal_callback, context, config, db)
    db.remove_player_country(1, "A")
    db.add_player_country(2, "A")
    message = SimpleNamespace(text="2", from_user=query.from_user, reply_text=AsyncMock())
    update = SimpleNamespace(message=message, effective_user=query.from_user)
    assert await country.handle_deal_quantity_input(update, context)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1000
    assert "awaiting_input" not in context.user_data

    db.add_player_country(1, "A")
    await country.show_country_view(query, context, config, db, country_name="A")
    deal_callback = next(callback for _, callback in _callbacks(query) if ":deal:" in callback)
    await _press(query, deal_callback, context, config, db)
    context.user_data.pop("player_country_flows")
    assert await country.handle_deal_quantity_input(update, context)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1000

    restarted = SimpleNamespace(application=context.application, user_data={})
    assert not await country.handle_deal_quantity_input(update, restarted)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1000


@pytest.mark.anyio
async def test_selector_reload_navigation_and_localized_labels(tmp_path):
    db, config, context = _setup(tmp_path, ["A", "B"])
    reloaded = Database(path=tmp_path / "database.json")
    context.application.bot_data["db"] = reloaded
    query = _query()
    await country.show_country_view(query, context, config, reloaded)
    assert "Choose a country" in query.edit_message_text.await_args.args[0]
    choose = next(callback for label, callback in _callbacks(query) if label == "A")
    await _press(query, choose, context, config, reloaded)
    decisions_back = next(callback for _, callback in _callbacks(query)
                          if callback.endswith(":back"))
    menu_handler = AsyncMock()
    await country.handle_country_actions(
        query, decisions_back.split(":")[1:], context, config, reloaded,
        menu_handler=menu_handler,
    )
    menu_handler.assert_awaited_once()

    reloaded.set_player_language(1, "uk")
    await country.show_country_view(query, context, config, reloaded)
    assert "Оберіть країну" in query.edit_message_text.await_args.args[0]
    await _press(query, "country:forged:back", context, config, reloaded)
    assert "застарів" in query.answer.await_args.args[0]


def test_concurrent_decisions_for_distinct_countries(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    db, _, _ = _setup(tmp_path, ["A", "B"])
    for name in ("A", "B"):
        db.upsert_control_decision(name, {"number": 1, "name": "Wait", "enabled": True})

    def select(name):
        return DecisionWarService(db).toggle_decision_for_player(
            actor_user_id=1, country=name, number=1
        ).status

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(select, ("A", "B")))
    assert results == ["saved", "saved"]
    assert set(db.snapshot()["control_decision_choices"]) == {"A", "B"}
