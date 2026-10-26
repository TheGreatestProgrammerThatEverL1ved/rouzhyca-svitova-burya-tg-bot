import asyncio
import importlib
import sys
from html import escape
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
main = importlib.import_module("bot.main")
admin_countries = importlib.import_module("bot.telegram.admin_countries")
admin_common = importlib.import_module("bot.telegram.admin_common")


ADMIN_ID = 12345
CHAT_ID = 999
MESSAGE_ID = 42


def _config():
    return config_module.BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        registration_password=None,
        trade_timeout_seconds=300,
        resource_caps={},
        default_country={},
        default_modifiers=config_module.CountryModifiers(),
        purchase_prices=config_module.PurchasePrices(),
        purchase_price_modifiers=config_module.PurchasePriceModifiers(),
        resource_emojis={},
        countries=[],
        seed_countries=[],
        seed_players=[],
        seed_global_variables={},
    )


def _context(config):
    manager = main.I18nManager(config)
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data={"i18n": manager}),
    )


def _query():
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=ADMIN_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
    )
    query.edit_message_text = AsyncMock()
    query.answer = AsyncMock()
    return query


def _seed_country(db, config, name="Testland", extra_resources=None):
    if extra_resources is None:
        extra_resources = {}
    country_data = {
        "name": name,
        "flag": "🏳️",
        "resources": {"money": 10, "steel": 5},
        "extra_resources": extra_resources,
        "disabled_resources": [],
        "modifiers": config.default_modifiers.dict(),
        "players": [],
    }
    db.create_country(name, country_data)

def test_give_resources_flow_prompts_for_amount(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
    _seed_country(db, config)

    context = _context(config)
    logger_mock = Mock()
    admin_countries.game_logger = logger_mock

    query = _query()
    asyncio.run(
        main.handle_admin_actions(query, "give_resources", context, config, db)  # type: ignore[attr-defined]
    )

    prompt = query.edit_message_text.call_args.args[0]
    state = context.user_data.get("admin_state", {})
    translate = state.get("translator")
    assert callable(translate)
    verb = translate(
        "admin_resource_adjust",
        "verb_give",
        default="give",
    )
    expected_prompt = translate(
        "admin_resource_adjust",
        "prompt_country_single",
        default=(
            "Select a country to {verb} resources (extras can only be adjusted per country):"
        ),
        verb=verb,
    )
    assert prompt == expected_prompt
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    country_token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}

    query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query,
            f"resource_adjust:country:select:{country_token}",
            context,
            config,
            db,
        )
    )

    prompt = query.edit_message_text.call_args.args[0]
    state = context.user_data.get("admin_state", {})
    translate = state.get("translator")
    assert callable(translate)
    country_name = state.get("country")
    expected_resource_prompt = translate(
        "admin_resource_adjust",
        "prompt_resource_single",
        default="Select a resource (base or extra) to {verb} for <b>{country}</b>:",
        verb=verb,
        country=escape(country_name or ""),
    )
    assert prompt == expected_resource_prompt
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    resource_token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]

    query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query,
            f"resource_adjust:resource:select:{resource_token}",
            context,
            config,
            db,
        )
    )

    instructions = query.edit_message_text.call_args.args[0]
    state = context.user_data.get("admin_state", {})
    translate = state.get("translator")
    assert callable(translate)
    selected_country = state.get("country") or ""
    selected_resource = state.get("resource") or ""
    expected_header = translate(
        "admin_resource_adjust",
        "prompt_input_single",
        default=(
            "Enter the amount to {verb} for <b>{country}</b> (<code>{resource}</code>)."
            " Extras are managed per country."
        ),
        verb=verb,
        country=escape(selected_country),
        resource=escape(selected_resource),
    )
    expected_instructions = translate(
        "admin_flow",
        "input_instructions",
        default=f"{expected_header}\n\nSend the value as a message.",
        header=expected_header,
    )
    assert instructions == expected_instructions

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}


def test_admin_check_country_lists_players(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
    country_name = "Rosterland"
    _seed_country(db, config, name=country_name)
    db.assign_player(1001, country_name, name="Alpha & Beta")
    db.assign_player(1002, country_name, name="<Gamma>")

    context = _context(config)

    query = _query()
    asyncio.run(
        main.handle_admin_actions(query, "check_country", context, config, db)  # type: ignore[attr-defined]
    )

    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    country_token = None
    for row in keyboard.inline_keyboard:
        for button in row:
            data = getattr(button, "callback_data", "")
            if data and data.startswith("admin:check_country:list:select:"):
                country_token = data.split(":")[-1]
                break
        if country_token:
            break

    assert country_token, "Country selection token not found"

    query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query,
            f"check_country:list:select:{country_token}",
            context,
            config,
            db,
        )
    )

    detail_text = query.edit_message_text.call_args.args[0]
    state = context.user_data.get("admin_state", {})
    translate = state.get("translator")
    assert callable(translate)
    players_heading = translate(
        "admin_check_country",
        "players_heading",
        default="<b>Players</b>",
    )
    assert players_heading in detail_text
    assert "Alpha &amp; Beta" in detail_text
    assert "&lt;Gamma&gt;" in detail_text

def test_give_all_flow_prompts_for_amount(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
    _seed_country(db, config)

    context = _context(config)

    query = _query()
    asyncio.run(
        main.handle_admin_actions(query, "give_all", context, config, db)  # type: ignore[attr-defined]
    )

    prompt = query.edit_message_text.call_args.args[0]
    state = context.user_data.get("admin_state", {})
    translate = state.get("translator")
    assert callable(translate)
    verb = translate(
        "admin_resource_adjust",
        "verb_give",
        default="give",
    )
    expected_prompt = translate(
        "admin_resource_adjust",
        "prompt_resource_global",
        default=(
            "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
        ),
        verb=verb,
    )
    assert prompt == expected_prompt
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    resource_token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}

    query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query,
            f"resource_adjust:resource:select:{resource_token}",
            context,
            config,
            db,
        )
    )

    instructions = query.edit_message_text.call_args.args[0]
    state = context.user_data.get("admin_state", {})
    translate = state.get("translator")
    assert callable(translate)
    selected_resource = state.get("resource") or ""
    expected_header = translate(
        "admin_resource_adjust",
        "prompt_input_global",
        default=(
            "Enter the amount to {verb} across eligible countries (<code>{resource}</code>)."
            " Disabled countries will be skipped."
        ),
        verb=verb,
        resource=escape(selected_resource),
    )
    expected_instructions = translate(
        "admin_flow",
        "input_instructions",
        default=f"{expected_header}\n\nSend the value as a message.",
        header=expected_header,
    )
    assert instructions == expected_instructions

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}


def test_apply_resource_adjustment_notifies_single_country(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
    country_name = "Testland"
    _seed_country(db, config, name=country_name)
    player_id = 777
    db.assign_player(player_id, country_name, name="Player One")

    context = _context(config)
    context.bot = SimpleNamespace(
        send_message=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    logger_mock = Mock()
    admin_countries.game_logger = logger_mock

    state = admin_common._admin_state(context)
    state.update(
        {
            "resource": "money",
            "scope": "single",
            "mode": "give",
            "country": country_name,
            "message_context": {"chat_id": CHAT_ID, "message_id": MESSAGE_ID},
        }
    )

    asyncio.run(admin_countries._apply_resource_adjustment(context, config, db, 5))

    send_calls = context.bot.send_message.await_args_list
    assert len(send_calls) == 1
    call_kwargs = send_calls[0].kwargs
    assert call_kwargs["chat_id"] == player_id
    assert "<b>Testland</b>" in call_kwargs["text"]
    assert "10 → 15" in call_kwargs["text"]
    assert "(+5)" in call_kwargs["text"]
    assert call_kwargs["parse_mode"] == main.ParseMode.HTML
    assert logger_mock.info.call_count == 1
    event = logger_mock.info.call_args.kwargs["extra"]["event"]
    assert event["action"] == "admin_resource_adjustment"
    assert event["target_country"] == country_name
    assert event["resources_after"]["money"] == 15
    assert event["metadata"]["resource"] == "money"
    facts = list(db.snapshot()["event_facts"].values())
    assert len(facts) == 1
    assert facts[0]["source"]["kind"] == "admin_resource"
    assert facts[0]["move"] == 1
    assert facts[0]["payload"]["requested_delta"] == facts[0]["payload"]["applied_delta"] == 5

    context.bot.send_message = AsyncMock(side_effect=OSError("transport failed"))
    state = admin_common._admin_state(context)
    state.update({"resource": "money", "scope": "single", "mode": "give",
                  "country": country_name})
    asyncio.run(admin_countries._apply_resource_adjustment(context, config, db, 1))
    assert db.snapshot()["countries"][country_name]["resources"]["money"] == 16
    assert len(db.snapshot()["event_facts"]) == 2


def test_admin_resource_adjust_caps_keep_extras_separate(tmp_path):
    config = _config()
    config.resource_caps = {"money": config_module.ResourceCapConfig(max=100)}
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
    _seed_country(db, config, extra_resources={"gems": 2})

    context = _context(config)
    state = admin_common._admin_state(context)
    state.update(
        {
            "resource": "gems",
            "scope": "single",
            "mode": "give",
            "country": "Testland",
        }
    )

    asyncio.run(admin_countries._apply_resource_adjustment(context, config, db, 1))

    snapshot = db.snapshot()
    country = snapshot["countries"]["Testland"]
    assert country["extra_resources"] == {"gems": 3}
    assert "money" in country["resources"]
    assert "steel" in country["resources"]
    assert "money" not in country["extra_resources"]
    assert "steel" not in country["extra_resources"]


def test_extra_resource_editor_uses_source_aware_application_write(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
    _seed_country(db, config, extra_resources={"gems": 2})
    context = _context(config)
    admin_common._admin_state(context)["country"] = "Testland"

    asyncio.run(admin_countries._apply_extra_resources(
        context, config, db, "gems 5, uranium 3, gems 4"))

    assert db.snapshot()["countries"]["Testland"]["extra_resources"] == {
        "gems": 4, "uranium": 3}
    facts = list(db.snapshot()["event_facts"].values())
    assert len(facts) == 2
    assert len({fact["cause_id"] for fact in facts}) == 1
    assert {(fact["payload"]["resource"], fact["payload"]["requested_delta"])
            for fact in facts} == {("gems", 2), ("uranium", 3)}
    assert not any(fact["kind"] == "construction_completed" for fact in facts)


def test_apply_resource_adjustment_notifies_global_players(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", remote_mirror=None)
    first_country = "Testland"
    second_country = "Allied"
    _seed_country(db, config, name=first_country)
    _seed_country(db, config, name=second_country)
    first_player = 1001
    second_player = 1002
    db.assign_player(first_player, first_country, name="First")
    db.assign_player(second_player, second_country, name="Second")

    context = _context(config)
    context.bot = SimpleNamespace(
        send_message=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    logger_mock = Mock()
    admin_countries.game_logger = logger_mock

    state = admin_common._admin_state(context)
    state.update(
        {
            "resource": "steel",
            "scope": "global",
            "mode": "take",
            "skip_disabled": True,
            "message_context": {"chat_id": CHAT_ID, "message_id": MESSAGE_ID},
        }
    )

    message = SimpleNamespace(from_user=SimpleNamespace(id=ADMIN_ID), reply_text=AsyncMock())
    before = db.snapshot()
    asyncio.run(admin_countries._apply_resource_adjustment(context, config, db, 2, message))
    assert db.snapshot() == before
    assert context.bot.send_message.await_count == 0
    token = state["resource_preview"]["token"]
    asyncio.run(main.handle_admin_actions(_query(), f"resource_adjust:confirm:{token}", context, config, db))

    send_calls = context.bot.send_message.await_args_list
    assert len(send_calls) == 2
    texts_by_player = {call.kwargs["chat_id"]: call.kwargs["text"] for call in send_calls}
    assert first_player in texts_by_player
    assert second_player in texts_by_player
    assert "5 → 3" in texts_by_player[first_player]
    assert "5 → 3" in texts_by_player[second_player]
    assert "(-2)" in texts_by_player[first_player]
    assert "(-2)" in texts_by_player[second_player]
    for call in send_calls:
        assert call.kwargs["parse_mode"] == main.ParseMode.HTML
    assert logger_mock.info.call_count == 2
    events = [call.kwargs["extra"]["event"] for call in logger_mock.info.call_args_list]
    countries = {event["target_country"] for event in events}
    assert {first_country, second_country} == countries
    for event in events:
        assert event["metadata"]["resource"] == "steel"
        assert event["resources_after"]["steel"] == 3
    facts = list(db.snapshot()["event_facts"].values())
    assert len(facts) == 2
    assert {fact["country"] for fact in facts} == {first_country, second_country}
    assert len({fact["cause_id"] for fact in facts}) == 1
    assert all(fact["payload"]["requested_delta"] == -2 for fact in facts)


def test_global_adjustment_uses_one_post_adjustment_cap_snapshot(tmp_path):
    outcomes = []
    for index, order in enumerate((("A", "B"), ("B", "A"))):
        config = _config()
        config.resource_caps = {
            "divisions": config_module.ResourceCapConfig(
                per_resource={"steel": 1.0}
            )
        }
        db = main.Database(path=tmp_path / str(index) / "db.json", remote_mirror=None)
        for country in order:
            _seed_country(db, config, name=country)
        db.commit(
            lambda data: data["countries"]["B"].update(
                {
                    "resources": {
                        **data["countries"]["B"]["resources"],
                        "divisions": 100,
                    },
                    "modifiers": {
                        **data["countries"]["B"]["modifiers"],
                        "division_cap_multiplier": 1.5,
                    },
                }
            )
        )
        db.create_campaign_modifier(
            {
                "name": "A enables B",
                "enabled": True,
                "target_mode": "one",
                "target_countries": ["B"],
                "modifier_key": "division_cap_multiplier",
                "multiplier": 2,
                "conditions": ["A.steel >= 10"],
            }
        )
        db.assign_player(1001, "A", name="A Player")
        db.assign_player(1002, "B", name="B Player")

        context = _context(config)
        context.bot = SimpleNamespace(
            send_message=AsyncMock(),
            edit_message_text=AsyncMock(),
        )
        logger_mock = Mock()
        admin_countries.game_logger = logger_mock
        state = admin_common._admin_state(context)
        state.update(
            {
                "resource": "steel",
                "scope": "global",
                "mode": "give",
                "skip_disabled": True,
                "message_context": {
                    "chat_id": CHAT_ID,
                    "message_id": MESSAGE_ID,
                },
            }
        )
        save = Mock(wraps=db._store.save)
        db._store.save = save

        message = SimpleNamespace(from_user=SimpleNamespace(id=ADMIN_ID), reply_text=AsyncMock())
        before = db.snapshot()
        asyncio.run(admin_countries._apply_resource_adjustment(context, config, db, 5, message))
        assert db.snapshot() == before
        assert save.call_count == 0
        token = state["resource_preview"]["token"]
        asyncio.run(main.handle_admin_actions(_query(), f"resource_adjust:confirm:{token}", context, config, db))

        snapshot = db.snapshot()
        events = [
            call.kwargs["extra"]["event"]
            for call in logger_mock.info.call_args_list
        ]
        notifications = {
            call.kwargs["chat_id"]: call.kwargs["text"]
            for call in context.bot.send_message.await_args_list
        }
        outcomes.append(
            {
                "a_steel": snapshot["countries"]["A"]["resources"]["steel"],
                "b_steel": snapshot["countries"]["B"]["resources"]["steel"],
                "b_divisions": snapshot["countries"]["B"]["resources"][
                    "divisions"
                ],
                "event_values": {
                    event["target_country"]: (
                        event["resources_before"]["steel"],
                        event["resources_after"]["steel"],
                    )
                    for event in events
                },
                "notifications": notifications,
                "save_count": save.call_count,
            }
        )

    assert [outcome["a_steel"] for outcome in outcomes] == [10, 10]
    assert [outcome["b_steel"] for outcome in outcomes] == [10, 10]
    assert [outcome["b_divisions"] for outcome in outcomes] == [30, 30]
    for outcome in outcomes:
        assert outcome["event_values"] == {"A": (5, 10), "B": (5, 10)}
        assert "5 → 10" in outcome["notifications"][1001]
        assert "5 → 10" in outcome["notifications"][1002]
        assert outcome["save_count"] == 1
