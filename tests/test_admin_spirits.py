"""Routed Spirit lifecycle and country detail screens."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from html import unescape
import re

import pytest

from bot.application.spirits import SpiritService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.campaign_modifiers import SUPPORTED_MODIFIER_KEYS
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.economy import purchase_cost
from bot.i18n import I18nManager
from bot.presentation import paginate_markdown_html
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.admin_spirits import apply_spirit_input
from bot.telegram import country
from bot.telegram.admin_decisions import _apply_control_decision_uses
from bot.telegram.text_router import handle_text_message
from bot.telegram.resolutions import show_detail as show_resolution_detail


def _setup(tmp_path, language="en"):
    config = BotConfig(bot_token="token", admins=[10], default_language=language,
                       enable_i18n=True)
    db = Database(path=tmp_path / "state.json", default_language=language,
                  remote_mirror=None)
    for name in ("A & B", "Other"):
        db.create_country(name, {"name": name, "flag": "🏳️", "resources": {"money": 100},
                                 "extra_resources": {}, "disabled_resources": [],
                                 "modifiers": {}, "players": [], "deals": []})
    db.register_player(1, name="Player")
    db.add_player_country(1, "A & B")
    db.add_player_country(1, "Other")
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"config": config, "db": db,
                                              "i18n": I18nManager(config),
                                              "resource_emojis": {}}),
        user_data={}, bot=SimpleNamespace(edit_message_text=AsyncMock()))
    query = SimpleNamespace(from_user=SimpleNamespace(id=10),
                            message=SimpleNamespace(chat_id=1, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=10), reply_text=AsyncMock())
    return config, db, context, query, message


def _callbacks(query):
    return [button.callback_data
            for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row]


def test_long_markdown_pages_keep_text_and_balanced_formatting():
    source = "**" + "Manual & <text> " * 799 + "Manual & <text>**"
    pages = paginate_markdown_html(source)
    assert len(pages) > 1
    assert all(len(page) <= 1800 and page.startswith("<b>") and page.endswith("</b>")
               for page in pages)
    visible = unescape("".join(re.sub(r"<[^>]+>", "", page) for page in pages))
    assert visible == source[2:-2]


async def _route(env, action):
    config, db, context, query, _ = env
    parts = action.split(":")
    if len(parts) > 1 and parts[0] == "spirits" and (parts[1] in {
        "editor", "description", "reference", "modifiers", "modifier", "input", "save", "state",
        "delete", "delete_confirm"} or parts[1:3] == ["help", "editor"]):
        action += ":" + context.user_data["admin_state"]["spirit_editor_nonce"]
    await handle_admin_actions(query, action, context, config, db)
    assert all(len(callback.encode()) <= 64 for callback in _callbacks(query))


async def _input(env, field, value):
    _, db, context, _, message = env
    await _route(env, f"spirits:input:{field}")
    assert context.user_data["awaiting_input"]["handler"] == "spirit_input"
    await apply_spirit_input(context, db, value, message)


async def _choose_country(env, name="A & B"):
    _, _, context, query, _ = env
    await _route(env, "spirits:countries")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:countries"]["values"]
    token = next(token for token, value in values.items() if value == name)
    await _route(env, f"spirits:countries:select:{token}")


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_create_reload_edit_state_help_stale_and_delete(tmp_path, language):
    env = _setup(tmp_path, language)
    config, db, context, query, _ = env
    denied = SimpleNamespace(from_user=SimpleNamespace(id=99),
                             edit_message_text=AsyncMock(), answer=AsyncMock())
    await handle_admin_actions(denied, "spirits", context, config, db)
    assert denied.edit_message_text.await_count == 1

    await _route(env, "spirits")
    assert ("Національні духи" if language == "uk" else "National Spirits") in (
        query.edit_message_text.await_args.args[0])

    await _choose_country(env)
    await _route(env, "spirits:new")
    description = "**Long & manual <text>**\n" + "Збережений текст & more. " * 250
    await _input(env, "name", "Name & <Spirit>")
    await _input(env, "description", description[:3000])
    await _input(env, "append", description[3000:])
    await _route(env, "spirits:description:0")
    page = 0
    while True:
        next_pages = [callback for callback in _callbacks(query)
                      if ":description:" in callback and int(callback.split(":")[-2]) > page]
        if not next_pages:
            break
        page += 1
        await handle_admin_actions(query, next_pages[0].split("admin:", 1)[1],
                                   context, config, db)
        assert len(query.edit_message_text.await_args.args[0]) < 4096
    assert "more." in query.edit_message_text.await_args.args[0]
    await _route(env, "spirits:editor")
    await _route(env, "spirits:help:editor")
    assert context.user_data["admin_state"]["spirit_draft"]["description"] == description
    help_text = query.edit_message_text.await_args.args[0]
    assert ("транзакційним" if language == "uk" else "transactional") in help_text
    state = context.user_data["admin_state"]
    assert state["help_session"]["back"] == "admin:spirits:editor:" + state["spirit_editor_nonce"]
    token = next(token for token, value in state["keyboard_tokens"]["help_topics"]["values"].items() if value == "back")
    assert f"admin:help_topic:{token}" in _callbacks(query)
    await _route(env, f"help_topic:{token}")
    await _route(env, "spirits:editor")
    await _route(env, "spirits:modifiers")
    await _route(env, "spirits:modifier:0")
    for invalid in ("0", "-2", "nan", "inf", "text"):
        await apply_spirit_input(context, db, invalid, env[4])
        assert context.user_data["admin_state"]["spirit_draft"]["modifiers"] == {}
        assert context.user_data["awaiting_input"]["handler"] == "spirit_input"
    for index, key in enumerate(SUPPORTED_MODIFIER_KEYS):
        await _route(env, f"spirits:modifier:{index}")
        await apply_spirit_input(context, db, "2", env[4])
    await _route(env, "spirits:save")
    created = next(iter(db.snapshot()["spirits"].values()))
    assert created["country"] == "A & B"
    assert created["description"] == description
    assert set(created["modifiers"]) == set(SUPPORTED_MODIFIER_KEYS)
    assert Database(path=db.path, remote_mirror=None).snapshot()["spirits"][created["id"]] == created

    await _route(env, "spirits:state:0")
    assert db.snapshot()["spirits"][created["id"]]["active"] is False
    await _route(env, "spirits:state:1")
    current = db.snapshot()["spirits"][created["id"]]
    assert current["active"] is True
    assert SpiritService(db, config=config).set_active(
        actor_user_id=10, spirit_id=created["id"], active=True,
        expected_revision=current["revision"]).status == "unchanged"

    await _input(env, "name", "Edited")
    await _route(env, "spirits:state:0")
    assert context.user_data["admin_state"]["spirit_draft"]["name"] == "Edited"
    await _route(env, "spirits:state:1")
    current = db.snapshot()["spirits"][created["id"]]
    SpiritService(db, config=config).save(
        actor_user_id=10, candidate={**current, "description": "external"},
        expected_revision=current["revision"])
    await _route(env, "spirits:save")
    assert db.snapshot()["spirits"][created["id"]]["name"] != "Edited"

    await _route(env, "spirits:list")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == created["id"])
    await _route(env, f"spirits:list:select:{token}")
    await _route(env, "spirits:delete")
    await _route(env, "spirits:delete_confirm")
    assert created["id"] in db.snapshot()["retired_spirit_ids"]


@pytest.mark.anyio("asyncio")
async def test_referenced_and_malformed_evidence(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _ = env
    await _choose_country(env)
    service = SpiritService(db, config=env[0])
    created = service.save(actor_user_id=10, candidate={
        "country": "A & B", "name": "Referenced", "description": "manual",
        "active": True, "modifiers": {}}).spirit
    db.upsert_control_decision("A & B", {"number": 1, "name": "Needs Spirit",
                                         "conditions": [{"spirit": {"id": created["id"],
                                                                      "state": "active"}}]})
    db.commit(lambda state: state["spirits"].update(
        malformed={"id": "malformed", "active": "maybe"}))
    await _route(env, "spirits:list")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == "malformed")
    await _route(env, f"spirits:list:select:{token}")
    assert "⚠️" in query.edit_message_text.await_args.args[0]
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    await _route(env, "spirits:list")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == created["id"])
    await _route(env, f"spirits:list:select:{token}")
    assert "Control Decision" in query.edit_message_text.await_args.args[0]
    await _route(env, "spirits:reference:0")
    assert "Control Decision" in query.edit_message_text.await_args.args[0]
    await _route(env, "spirits:delete_confirm")
    assert created["id"] in db.snapshot()["spirits"]
    assert "Control Decision" in query.edit_message_text.await_args.args[0]

    db.commit(lambda state: state.update(spirits=[]))
    await _route(env, "spirits:list")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == "collection")
    await _route(env, f"spirits:list:select:{token}")
    assert "collection is malformed" in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_canonical_names_are_data_and_long_escaped_name_is_bounded(tmp_path):
    env = _setup(tmp_path, "uk")
    _, db, context, query, _ = env
    await _choose_country(env)
    names = ("В чужій тіні", "Голос знизу", "Віденський контроль",
             "За океаном", "Шовкові кайдани")
    for index, name in enumerate(names):
        await _route(env, "spirits:new")
        await _input(env, "name", name + (" & < >" * 25 if index == 0 else ""))
        await _input(env, "description", "Manual & <details>" + str(index))
        await _route(env, "spirits:save")
        assert len(query.edit_message_text.await_args.args[0]) < 4096
    assert len(db.snapshot()["spirits"]) == len(names)
    assert {record["name"].split(" & ")[0] for record in db.snapshot()["spirits"].values()} == set(names)
    player = SimpleNamespace(from_user=SimpleNamespace(id=1),
                             message=SimpleNamespace(message_id=8, chat=SimpleNamespace(id=1)),
                             edit_message_text=AsyncMock(), answer=AsyncMock())
    await country.show_country_view(player, context, env[0], db, country_name="A & B")
    assert "Національні духи" in player.edit_message_text.await_args.args[0]
    assert len(player.edit_message_text.await_args.args[0]) < 4096


@pytest.mark.anyio("asyncio")
async def test_routed_state_delete_and_old_editor_buttons_are_stale(tmp_path):
    env = _setup(tmp_path)
    config, db, context, query, _ = env
    await _choose_country(env)
    service = SpiritService(db, config=config)
    first = service.save(actor_user_id=10, candidate={
        "country": "A & B", "name": "First", "description": "one",
        "active": True, "modifiers": {}}).spirit
    second = service.save(actor_user_id=10, candidate={
        "country": "A & B", "name": "Second", "description": "two",
        "active": True, "modifiers": {}}).spirit
    await _route(env, "spirits:list")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == first["id"])
    await _route(env, f"spirits:list:select:{token}")
    old_state_button = next(item for item in _callbacks(query) if ":state:0:" in item)
    service.save(actor_user_id=10, candidate={**first, "description": "new"},
                 expected_revision=1)
    await _route(env, "spirits:state:0")
    assert db.snapshot()["spirits"][first["id"]]["active"] is True
    await _route(env, "spirits:delete")
    await _route(env, "spirits:delete_confirm")
    assert first["id"] in db.snapshot()["spirits"]

    await _route(env, "spirits:list")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == second["id"])
    await _route(env, f"spirits:list:select:{token}")
    await handle_admin_actions(query, old_state_button.split("admin:", 1)[1],
                               context, config, db)
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot()["spirits"][second["id"]]["active"] is True


@pytest.mark.anyio("asyncio")
async def test_text_router_preserves_description_segments_and_back_draft(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _ = env
    await _choose_country(env)
    await _route(env, "spirits:new")
    await _route(env, "spirits:input:description")
    back = _callbacks(query)[0]
    await handle_admin_actions(query, back.split("admin:", 1)[1], context,
                               env[0], db)
    assert context.user_data["admin_state"]["spirit_draft"]["description"] == ""
    await _route(env, "spirits:input:description")
    message = SimpleNamespace(from_user=SimpleNamespace(id=10),
                              text="\n  **First & <line>**  \n", entities=None,
                              caption_entities=None, reply_text=AsyncMock())
    update = SimpleNamespace(effective_user=message.from_user, message=message)
    await handle_text_message(update, context)
    assert context.user_data["admin_state"]["spirit_draft"]["description"] == message.text
    await _route(env, "spirits:input:append")
    message.text = "\nSecond line  "
    await handle_text_message(update, context)
    assert context.user_data["admin_state"]["spirit_draft"]["description"] == (
        "\n  **First & <line>**  \n\nSecond line  ")


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language,heading", [("en", "National Spirits"),
                                               ("uk", "Національні духи")])
async def test_player_spirit_pages_show_inactive_and_keep_country(tmp_path, language, heading):
    env = _setup(tmp_path, language)
    config, db, context, _, _ = env
    service = SpiritService(db, config=config)
    active = service.save(actor_user_id=10, candidate={
        "country": "A & B", "name": "Name & <Spirit>",
        "description": "**Manual & <text>**\n" + "Long & text. " * 750 + "TAIL-UNIQUE",
        "active": True, "modifiers": {}}).spirit
    service.save(actor_user_id=10, candidate={
        "country": "A & B", "name": "Hidden", "description": "private",
        "active": False, "modifiers": {}})
    service.save(actor_user_id=10, candidate={
        "country": "A & B", "name": "Second active", "description": "second manual",
        "active": True, "modifiers": {}})
    query = SimpleNamespace(from_user=SimpleNamespace(id=1),
                            message=SimpleNamespace(message_id=8, chat=SimpleNamespace(id=1)),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    await country.show_country_view(query, context, config, db, country_name="Other")
    assert heading not in query.edit_message_text.await_args.args[0]
    await country.show_country_view(query, context, config, db, country_name="A & B")
    assert "Name &amp; &lt;Spirit&gt;" in query.edit_message_text.await_args.args[0]
    assert "Second active" in query.edit_message_text.await_args.args[0]
    assert "Hidden" in query.edit_message_text.await_args.args[0]
    assert ("⚪ Inactive" if language == "en" else "⚪ Неактивний") in query.edit_message_text.await_args.args[0]
    button = next(callback for callback in _callbacks(query) if ":spirits:" in callback)
    await country.handle_country_actions(query, button.split(":")[1:], context,
                                         config, db, menu_handler=AsyncMock())
    detail = next(button.callback_data
                  for row in query.edit_message_text.await_args.kwargs['reply_markup'].inline_keyboard
                  for button in row if "Name & <Spirit>" in button.text)
    await country.handle_country_actions(query, detail.split(":")[1:], context,
                                         config, db, menu_handler=AsyncMock())
    pages = paginate_markdown_html(active["description"])
    assert len(pages) > 1
    assert all(len(page) < 1801 for page in pages)
    assert len(query.edit_message_text.await_args.args[0]) < 4096
    page = 0
    while True:
        next_pages = [callback for callback in _callbacks(query)
                      if ":spirit:" in callback and int(callback.rsplit(":", 1)[1]) > page]
        if not next_pages:
            break
        page += 1
        await country.handle_country_actions(query, next_pages[0].split(":")[1:],
                                             context, config, db, menu_handler=AsyncMock())
        assert len(query.edit_message_text.await_args.args[0]) < 4096
        assert all(len(callback.encode()) <= 64 for callback in _callbacks(query))
    assert "TAIL-UNIQUE" in query.edit_message_text.await_args.args[0]
    back = next(callback for callback in _callbacks(query) if ":spirits:" in callback)
    await country.handle_country_actions(query, back.split(":")[1:], context,
                                         config, db, menu_handler=AsyncMock())
    assert heading in query.edit_message_text.await_args.args[0]
    back_to_country = next(callback for callback in _callbacks(query)
                           if callback.endswith(":spirits_back"))
    await country.handle_country_actions(query, back_to_country.split(":")[1:],
                                         context, config, db, menu_handler=AsyncMock())
    assert "A &amp; B" in query.edit_message_text.await_args.args[0]
    assert "Other" not in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_admin_authored_multiplier_decision_deactivation_player_and_economy(tmp_path):
    env = _setup(tmp_path)
    config, db, context, query, message = env
    db.commit(lambda state: state["countries"]["A & B"]["resources"].update(
        money=0, factories=1, divisions=30, steel=10, oil=10))
    await _choose_country(env)
    await _route(env, "spirits:new")
    await _input(env, "name", "Factory spirit")
    await _input(env, "description", "Manual: steel and oil per factory remain manual.")
    for key, value in (("factory_production", "2"),
                       ("factory_cost_multiplier", "0.5"),
                       ("division_cap_multiplier", "2")):
        await _route(env, f"spirits:modifier:{SUPPORTED_MODIFIER_KEYS.index(key)}")
        await apply_spirit_input(context, db, value, message)
    await _route(env, "spirits:save")
    spirit = next(iter(db.snapshot()["spirits"].values()))
    before = resolve_effective_modifiers(db.snapshot(), "A & B")
    assert before["factory_production"] == 2
    assert purchase_cost({"factories": 200}, {}, before, "factories",
                         "factory_cost_multiplier") == 100

    player = SimpleNamespace(from_user=SimpleNamespace(id=1),
                             message=SimpleNamespace(message_id=8, chat=SimpleNamespace(id=1)),
                             edit_message_text=AsyncMock(), answer=AsyncMock())
    await country.show_country_view(player, context, config, db, country_name="A & B")
    assert "Factory spirit" in player.edit_message_text.await_args.args[0]
    spirit_list = next(callback for callback in _callbacks(player) if ":spirits:" in callback)
    await country.handle_country_actions(player, spirit_list.split(":")[1:],
                                         context, config, db, menu_handler=AsyncMock())
    spirit_detail = next(callback for callback in _callbacks(player) if ":spirit:" in callback)
    await country.handle_country_actions(player, spirit_detail.split(":")[1:],
                                         context, config, db, menu_handler=AsyncMock())
    assert "Factory production" in player.edit_message_text.await_args.args[0]
    assert "×2.0" in player.edit_message_text.await_args.args[0]

    state = context.user_data["admin_state"]
    state.update(flow="control_decisions", country="A & B",
                 pending_decision={"number": 1, "name": "Deactivate"})
    await _route(env, "control_decisions:sp:e:deactivate")
    session = state["spirit_authoring"]["session"]
    values = state["keyboard_tokens"][f"admin:spirit_pick:{session}"]["values"]
    token = next(token for token, value in values.items() if value == spirit["id"])
    await _route(env, f"spirit_pick:{session}:select:{token}")
    await _apply_control_decision_uses(context, db, 1, message)
    saved = db.list_control_decisions("A & B")[0]
    assert saved["effects"] == [{"type": "deactivate_spirit", "spirit_id": spirit["id"]}]
    assert DecisionWarService(db).select_decision(country="A & B", number=1).status == "saved"
    move = MoveService(db).progress(
        caps={"divisions": {"per_resource": {"steel": 1}}}, expected_move=1)
    assert move.state["countries"]["A & B"]["resources"]["money"] == 50
    assert move.state["countries"]["A & B"]["resources"]["divisions"] == 10
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["spirits"][spirit["id"]]["active"] is False
    after = resolve_effective_modifiers(db.snapshot(), "A & B")
    assert after["factory_production"] == 1
    assert purchase_cost({"factories": 200}, {}, after, "factories",
                         "factory_cost_multiplier") == 200
    await country.show_country_view(player, context, config, db, country_name="A & B")
    assert "Factory spirit" in player.edit_message_text.await_args.args[0]
    assert "⚪ Inactive" in player.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_resolved_spirit_outcome_renders_without_missing_global_name(tmp_path):
    env = _setup(tmp_path)
    config, db, context, _, _ = env
    spirit = SpiritService(db, config=config).save(actor_user_id=10, candidate={
        "country": "A & B", "name": "Spirit & Name", "description": "manual",
        "active": True, "modifiers": {}}).spirit
    db.upsert_control_decision("A & B", {"number": 1, "name": "Later",
        "player_branch": {"options": [
            {"id": "yes", "label": "Yes", "effects": [{"type": "deactivate_spirit",
                                                      "spirit_id": spirit["id"]}]},
            {"id": "no", "label": "No", "effects": []}]}})
    assert DecisionWarService(db).select_decision(country="A & B", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    pending = next(iter(db.snapshot()["resolutions"].values()))
    assert ResolutionService(db, config=config).respond(
        resolution_id=pending["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="yes", actor_user_id=1).status == "resolved"
    player = SimpleNamespace(from_user=SimpleNamespace(id=1),
                             message=SimpleNamespace(message_id=8, chat=SimpleNamespace(id=1)),
                             edit_message_text=AsyncMock(), answer=AsyncMock())
    await show_resolution_detail(player, context, config, db, pending["id"])
    text = player.edit_message_text.await_args.args[0]
    assert "Spirit &amp; Name" in text
    assert "Active → Inactive" in text


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_manual_action_editor_retains_draft_reload_and_player_markers(tmp_path, language):
    env = _setup(tmp_path, language)
    config, db, context, query, message = env
    await _choose_country(env)
    await _route(env, "spirits:new")
    await _input(env, "name", "Manual Spirit")
    await _input(env, "manual_action", "uk: Повідомте Адміну <вибір>.\nen: Tell the Admin <choice>.")
    manual = context.user_data["admin_state"]["spirit_draft"]["manual_action"].copy()
    await _route(env, "spirits:editor")
    assert "&lt;choice&gt;" in query.edit_message_text.await_args.args[0]
    await _input(env, "manual_action", "uk: incomplete")
    assert context.user_data["admin_state"]["spirit_draft"]["manual_action"] == manual
    assert context.user_data["awaiting_input"]["handler"] == "spirit_input"
    await _route(env, "spirits:editor")
    await _route(env, "spirits:save")
    created = next(iter(db.snapshot()["spirits"].values()))
    assert Database(path=db.path, remote_mirror=None).snapshot()["spirits"][created["id"]]["manual_action"]==manual
    await _route(env, "spirits:state:1")
    player = SimpleNamespace(from_user=SimpleNamespace(id=1),
        message=SimpleNamespace(message_id=8, chat=SimpleNamespace(id=1)), edit_message_text=AsyncMock(), answer=AsyncMock())
    await country.show_country_view(player, context, config, db, country_name="A & B")
    callback = next(b.callback_data for row in player.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row if ":spirits:" in b.callback_data)
    token = callback.split(":")[1]
    await country._show_spirit_list(player, context, db, "A & B", token)
    assert any("🟡" in b.text for row in player.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row)
    await country._show_spirit_detail(player, context, db, "A & B", token, 0, 0)
    text = player.edit_message_text.await_args.args[0]
    assert "🟡" in text and ("Повідомте Адміну &lt;вибір&gt;." if language=="uk" else "Tell the Admin &lt;choice&gt;.") in text
    await _input(env, "manual_action", "clear")
    await _route(env, "spirits:save")
    assert "manual_action" not in db.snapshot()["spirits"][created["id"]]
