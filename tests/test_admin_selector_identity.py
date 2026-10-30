"""Cross-render Admin selections through real routing, with isolated persistence."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from itertools import permutations
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig, CountryConfig
from bot.database import Database, fresh_country_record
from bot.i18n import I18nManager
from bot.telegram import admin_common, admin_entities
from test_test_mode import _environment, _query, _route


def _setup(tmp_path, language="en"):
    config = BotConfig(bot_token="123:test", admins=[100], enable_i18n=True,
                       default_language=language,
                       countries=[CountryConfig(name=name, flag="🏳️", resources={"money": 10}) for name in "ABCDEFGHIJK"])
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.set_default_language(language)
    for name in "ABCDEFGHIJK":
        db.create_country(name, fresh_country_record({"name": name, "resources": {"money": 10}}))
    db.register_player(1, "Player")
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config)}),
        bot=SimpleNamespace(edit_message_text=AsyncMock(), send_message=AsyncMock(),
                            get_chat=AsyncMock(return_value=SimpleNamespace(full_name="Player"))))
    return db, context, _query(actor=100)


def _buttons(query):
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    buttons = [button for row in markup.inline_keyboard for button in row]
    assert all(len(button.callback_data.encode()) <= 64 for button in buttons)
    return buttons


def _country(query, name):
    return next(button.callback_data for button in _buttons(query) if button.text.endswith(" " + name))


def _selection(query, index=0):
    return [button.callback_data for button in _buttons(query) if ":select:" in button.callback_data][index]


def _unchanged(db, snapshot, disk):
    assert db.snapshot() == snapshot
    assert db.path.read_bytes() == disk


def _help_return(context, query, destination):
    state = context.user_data["admin_state"]
    assert state["help_session"]["back"] == destination
    token = next(k for k, v in state["keyboard_tokens"]["help_topics"]["values"].items() if v == "back")
    callback = f"admin:help_topic:{token}"
    assert callback in [button.callback_data for button in _buttons(query)]
    return callback


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_old_a_cannot_delete_k_after_pagination(tmp_path, language):
    db, context, query = _setup(tmp_path, language)
    await _route(context, query, "admin:remove_country")
    old_a = _country(query, "A")
    await _route(context, query, "admin:remove_country:page:1")
    current_k = _country(query, "K")
    before, disk = db.snapshot(), db.path.read_bytes()
    for callback in (old_a, "admin:remove_country:select:c1", "admin:remove_country:select:?", old_a):
        await _route(context, query, callback)
        _unchanged(db, before, disk)
        answer = query.answer.await_args
        translate = context.application.bot_data["i18n"].get_translator(language)
        assert answer.args[0] == translate("admin_panel", "country_unavailable")
        assert len(answer.args[0]) <= 200 and answer.kwargs["show_alert"]
    assert old_a != current_k
    await _route(context, query, current_k)
    assert set(db.snapshot()["countries"]) == set("ABCDEFGHIJ")
    assert set(Database(path=db.path, remote_mirror=None).snapshot()["countries"]) == set("ABCDEFGHIJ")
    after, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, current_k)
    _unchanged(db, after, disk)


@pytest.mark.anyio
@pytest.mark.parametrize("rerender", ["admin:remove_country", "admin:remove_country:page:0", "admin:panel:back"])
async def test_reopen_same_page_and_cleared_panel_never_reuse_tokens(tmp_path, rerender):
    db, context, query = _setup(tmp_path)
    await _route(context, query, "admin:remove_country")
    old = _country(query, "A")
    await _route(context, query, rerender)
    if rerender == "admin:panel:back":
        await _route(context, query, "admin:remove_country")
    current = _country(query, "A")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, old)
    _unchanged(db, before, disk)
    assert current != old
    await _route(context, query, current)
    assert "A" not in db.snapshot()["countries"]


@pytest.mark.anyio
async def test_current_authority_is_required_for_current_selection(tmp_path):
    db, context, query = _setup(tmp_path)
    db.add_admin(100)
    context.application.bot_data["config"].admins = []
    await _route(context, query, "admin:remove_country")
    callback = _country(query, "A")
    db.remove_admin(100)
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, callback)
    _unchanged(db, before, disk)
    assert "not an administrator" in query.edit_message_text.await_args.args[0]


def test_namespaces_payload_types_and_malformed_tokens():
    context = SimpleNamespace(user_data={})
    state = admin_common._admin_state(context)
    payload = {"pool": "cap_exempt", "resource": "ships"}
    one = admin_common._register_keyboard_token(state, "one", payload, prefix="e")
    two = admin_common._register_keyboard_token(state, "two", "other", prefix="e")
    assert one != two
    assert admin_common._resolve_keyboard_token(context, "one", one) == payload
    assert admin_common._resolve_keyboard_token(context, "two", one) is None
    admin_common._reset_keyboard_tokens(state, "one")
    replacement = admin_common._register_keyboard_token(state, "one", "new", prefix="e")
    assert admin_common._resolve_keyboard_token(context, "one", one) is None
    assert admin_common._resolve_keyboard_token(context, "one", replacement) == "new"
    assert admin_common._resolve_keyboard_token(context, "two", two) == "other"
    for malformed in (None, [], {}, 1, "", "e1", "e_?", "e_1:extra"):
        assert admin_common._resolve_keyboard_token(context, "one", malformed) is None
    assert len(state["keyboard_tokens"]["one"]["values"]) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_structured_pool_selector_help_back_and_stale_draft(tmp_path, language):
    db, context, query = _setup(tmp_path, language)
    await _route(context, query, "admin:give_resources")
    await _route(context, query, _country(query, "A"))
    old = next(button.callback_data for button in _buttons(query) if button.callback_data.split(":")[-1].startswith("e"))
    await _route(context, query, "admin:resource_adjust:help")
    back = _help_return(context, query, "admin:resource_adjust:resource:page:0")
    await _route(context, query, back)
    current = next(button.callback_data for button in _buttons(query) if button.callback_data.split(":")[-1].startswith("e"))
    before, disk = db.snapshot(), db.path.read_bytes()
    draft = {key: deepcopy(context.user_data["admin_state"].get(key)) for key in ("country", "resource", "pool", "stage")}
    await _route(context, query, old)
    _unchanged(db, before, disk)
    assert {key: context.user_data["admin_state"].get(key) for key in draft} == draft
    await _route(context, query, current)
    assert context.user_data["admin_state"]["pool"] == "cap_exempt"
    assert context.user_data["admin_state"]["resource"] == "divisions"
    back = next(button.callback_data for button in _buttons(query) if ":resource:back" in button.callback_data)
    await _route(context, query, back)
    regular = _selection(query)
    await _route(context, query, regular)
    assert context.user_data["admin_state"]["pool"] == "regular"


@pytest.mark.anyio
async def test_direct_disabled_toggle_replay_cannot_reverse_mutation(tmp_path):
    db, context, query = _setup(tmp_path)
    await _route(context, query, "admin:disabled_resources")
    await _route(context, query, _country(query, "A"))
    old = next(button.callback_data for button in _buttons(query) if ":toggle:" in button.callback_data)
    await _route(context, query, "admin:disabled_resources:resource:page:0")
    current = next(button.callback_data for button in _buttons(query) if ":toggle:" in button.callback_data)
    before, disk = db.snapshot(), db.path.read_bytes()
    draft = deepcopy(context.user_data.get("awaiting_input"))
    await _route(context, query, old)
    _unchanged(db, before, disk)
    assert context.user_data.get("awaiting_input") == draft
    await _route(context, query, current)
    assert db.snapshot()["countries"]["A"]["disabled_resources"]
    after, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, current)
    _unchanged(db, after, disk)


@pytest.mark.anyio
@pytest.mark.parametrize("origin,target", list(permutations(("normal", "testing", "showcase"), 2)))
async def test_mode_switch_and_return_cannot_revive_selection(tmp_path, origin, target):
    manager, app, contexts = _environment(tmp_path)
    context = contexts[91]
    if origin != "normal":
        manager.switch(app, mode=origin, actor_user_id=91)
    query = _query(date=datetime.now(timezone.utc) + timedelta(seconds=5))
    await _route(context, query, "admin:remove_country")
    old = _selection(query)
    manager.switch(app, mode=target, actor_user_id=91)
    await _route(context, query, "admin:remove_country")
    snapshots = [(db, db.snapshot(), db.path.read_bytes()) for db in (manager.normal, manager.testing, manager.showcase) if db]
    await _route(context, query, old)
    for db, snapshot, disk in snapshots:
        _unchanged(db, snapshot, disk)
    manager.switch(app, mode=origin, actor_user_id=91)
    await _route(context, query, "admin:remove_country")
    current = _selection(query)
    before, disk = manager.active.snapshot(), manager.active.path.read_bytes()
    await _route(context, query, old)
    _unchanged(manager.active, before, disk)
    assert current != old
    await _route(context, query, current)
    assert len(manager.active.snapshot()["countries"]) == len(before["countries"]) - 1


@pytest.mark.anyio
async def test_direct_template_selector_cannot_create_replacement_country(tmp_path):
    db, context, query = _setup(tmp_path)
    for name in "ABCDEFGHIJK":
        db.delete_country(name)
    await _route(context, query, "admin:create_country")
    old_a = _country(query, "A")
    await _route(context, query, "admin:create_country:page:1")
    current_k = _country(query, "K")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, old_a)
    _unchanged(db, before, disk)
    await _route(context, query, current_k)
    assert set(db.snapshot()["countries"]) == {"K"}
    after, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, current_k)
    _unchanged(db, after, disk)


@pytest.mark.anyio
async def test_assignment_country_rerender_and_back_remain_functional(tmp_path):
    db, context, query = _setup(tmp_path)
    await _route(context, query, "admin:add_player")
    old_a = _country(query, "A")
    await _route(context, query, "admin:add_player:country:page:1")
    current_k = _country(query, "K")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, old_a)
    _unchanged(db, before, disk)
    assert context.user_data["admin_state"].get("country") is None
    await _route(context, query, current_k)
    assert context.user_data["admin_state"]["country"] == "K"
    back = next(button.callback_data for button in _buttons(query) if ":country:back:" in button.callback_data)
    await _route(context, query, back)
    current_k = _country(query, "K")
    await _route(context, query, current_k)
    player = next(button.callback_data for button in _buttons(query) if button.callback_data.endswith(":select:1"))
    await _route(context, query, player)
    add = next(button.callback_data for button in _buttons(query) if ":action:add:" in button.callback_data)
    await _route(context, query, add)
    assert db.get_player_countries(1) == []
    confirm = next(button.callback_data for button in _buttons(query) if ":action:confirm:" in button.callback_data)
    await _route(context, query, confirm)
    assert db.get_player_countries(1) == ["K"]


@pytest.mark.anyio
@pytest.mark.parametrize("scope", ["resource", "global", "country", "country_resource"])
async def test_direct_decision_options_reject_stale_tokens_preserving_draft(tmp_path, scope):
    from bot.telegram.admin_decisions import _render_control_decision_change_options

    db, context, query = _setup(tmp_path)
    await _route(context, query, "admin:control_decisions")
    await _route(context, query, _country(query, "A"))
    state = context.user_data["admin_state"]
    state["pending_decision"] = {"number": 1, "name": "Draft", "resource_changes": {},
                                 "global_changes": {}, "country_resource_changes": {}, "conditions": []}
    state["decision_change_country"] = "B" if scope == "country_resource" else None
    options = ["B", "C"] if scope == "country" else ["tension", "world_war"] if scope == "global" else ["money", "steel"]
    await _render_control_decision_change_options(context, state, options, scope=scope,
        back_callback="admin:control_decisions:changes:editor", country="B", query=query)
    old = next(button.callback_data for button in _buttons(query) if f":{scope}_select:" in button.callback_data)
    await _render_control_decision_change_options(context, state, options[::-1], scope=scope,
        back_callback="admin:control_decisions:changes:editor", country="B", query=query)
    current = next(button.callback_data for button in _buttons(query) if f":{scope}_select:" in button.callback_data)
    draft = deepcopy(state["pending_decision"])
    selected = {key: state.get(key) for key in ("decision_change_country", "decision_change_target", "decision_change_scope")}
    before, disk = db.snapshot(), db.path.read_bytes()
    for callback in (old, f"admin:control_decisions:changes:{scope}_select:?", old):
        await _route(context, query, callback)
        _unchanged(db, before, disk)
        assert state["pending_decision"] == draft
        assert {key: state.get(key) for key in selected} == selected
    await _route(context, query, current)
    if scope == "country":
        assert state["decision_change_country"] == "C"
    else:
        assert state["decision_change_target"] == options[-1]
    await _route(context, query, "admin:control_decisions:help:editor")
    back = _help_return(context, query, "admin:control_decisions:changes:editor")
    await _route(context, query, back)
    assert state["pending_decision"] == draft
    await _route(context, query, "admin:control_decisions:changes:" + ("country" if scope == "country_resource" else scope))
    if scope == "country_resource":
        country_change = next(button.callback_data for button in _buttons(query) if ":country_select:" in button.callback_data)
        await _route(context, query, country_change)
    valid = next(button.callback_data for button in _buttons(query) if "_select:" in button.callback_data)
    await _route(context, query, valid)
    assert state["pending_decision"] == draft


@pytest.mark.anyio
async def test_war_country_and_active_war_selectors_reject_stale_identity(tmp_path):
    from bot.application import DecisionWarService

    db, context, query = _setup(tmp_path)
    await _route(context, query, "admin:wars:start")
    old_a = _country(query, "A")
    await _route(context, query, "admin:wars:start:first:page:1")
    current_k = _country(query, "K")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, old_a)
    _unchanged(db, before, disk)
    assert context.user_data["admin_state"]["wars_state"].get("first") is None
    await _route(context, query, current_k)
    old_b = _country(query, "B")
    await _route(context, query, "admin:wars:start:second:page:0")
    current_b = _country(query, "B")
    await _route(context, query, old_b)
    _unchanged(db, before, disk)
    assert context.user_data["admin_state"]["wars_state"].get("second") is None
    await _route(context, query, current_b)
    await _route(context, query, "admin:wars:start:confirm:plain")
    assert db.list_wars()[0]["countries"] == ["B", "K"]
    assert db.list_wars()[0]["ended_at"] is None
    service = DecisionWarService(db)
    for name in "ACDEFGHIJ":
        service.start_war(name, "B", actor_id=100, include_decisions=False)
    service.start_war("C", "D", actor_id=100, include_decisions=False)
    await _route(context, query, "admin:wars:end")
    old = _selection(query)
    await _route(context, query, "admin:wars:end:list:page:1")
    current = _selection(query)
    selected_war = admin_common._resolve_keyboard_token(context, "admin:wars:end:list", current.split(":")[-1])
    before, disk = db.snapshot(), db.path.read_bytes()
    awaiting = deepcopy(context.user_data.get("awaiting_input"))
    for callback in (old, "admin:wars:end:list:select:?", old):
        await _route(context, query, callback)
        _unchanged(db, before, disk)
        assert "selected_war" not in context.user_data["admin_state"]["wars_state"]
        assert context.user_data.get("awaiting_input") == awaiting
    await _route(context, query, current)
    confirm = next(button.callback_data for button in _buttons(query) if button.callback_data.endswith(":plain"))
    await _route(context, query, confirm)
    assert db.get_war_by_key(selected_war)["ended_at"] is not None


@pytest.mark.parametrize("family", ["resources", "disabled", "tradable", "globals", "caps",
    "cap_detail", "modifiers", "localize_globals", "effects", "effect_targets",
    "campaign_modifiers", "modifier_targets", "modifier_keys"])
def test_direct_builders_replace_only_their_active_mappings(tmp_path, family):
    from bot.telegram import (admin_countries, admin_economy, admin_settings, admin_localization,
                              admin_campaign_effects, admin_campaign_modifiers)

    db, context, _ = _setup(tmp_path)
    translate = context.application.bot_data["i18n"].get_translator("en")
    state = admin_common._admin_state(context)
    state.update(translator=translate, draft={"target_mode": "one", "target_countries": []})
    builders = {
        "resources": lambda: admin_entities._build_resource_keyboard(context, ["money", "steel"],
            "admin:extra_resources:localize:resource", "admin:panel", translate=translate,
            exempt_resources=["divisions", "ships"]),
        "disabled": lambda: admin_countries._build_disabled_resource_keyboard(context, "A", ["money", "steel"],
            set(), translate=translate, back_callback="admin:panel"),
        "tradable": lambda: admin_settings._build_tradable_resource_keyboard(context, ["money", "steel"], [],
            resource_emojis={}, translate=translate),
        "globals": lambda: admin_settings._build_global_variable_keyboard(context, {"tension": 0, "world_war": 0}, translate),
        "caps": lambda: admin_economy._resource_caps_list_keyboard(context, {"money": {"max": 100}}, translate),
        "cap_detail": lambda: admin_economy._resource_cap_detail_keyboard(context, "divisions",
            {"per_resource": {"steel": 1}}, translate),
        "modifiers": lambda: admin_economy._build_modifier_keyboard(context, admin_economy._modifier_names(), {},
            "admin:modifiers:modifier", "admin:panel", 0, translate=translate),
        "localize_globals": lambda: admin_localization._build_localize_global_keyboard(context, ["tension", "world_war"],
            prefix="admin:extra_resources:localize:global", back_callback="admin:panel", page=0, translate=translate),
        "effects": lambda: admin_campaign_effects._list_keyboard(context, [{"id": "one", "name": "Effect"}], 0, translate),
        "effect_targets": lambda: admin_campaign_effects._target_keyboard(context, state, [{"name": "A"}], 0),
        "campaign_modifiers": lambda: admin_campaign_modifiers._list_keyboard(context, [{"id": "one", "name": "Modifier"}], 0, translate),
        "modifier_targets": lambda: admin_campaign_modifiers._target_keyboard(context, state, [{"name": "A"}], 0),
        "modifier_keys": lambda: admin_campaign_modifiers._modifier_key_keyboard(context, state),
    }
    unrelated = admin_common._register_keyboard_token(state, "unrelated", "kept")
    first = builders[family]()
    old = {namespace: deepcopy(entry["values"]) for namespace, entry in state["keyboard_tokens"].items() if namespace != "unrelated"}
    assert old and all(values for values in old.values())
    second = builders[family]()
    for namespace, values in old.items():
        current = state["keyboard_tokens"][namespace]["values"]
        assert len(current) == len(values)
        for token in values:
            assert admin_common._resolve_keyboard_token(context, namespace, token) is None
        for token, payload in current.items():
            assert admin_common._resolve_keyboard_token(context, namespace, token) == payload
    assert admin_common._resolve_keyboard_token(context, "unrelated", unrelated) == "kept"
    assert all(len(button.callback_data.encode()) <= 64
               for keyboard in (first, second) for row in keyboard.inline_keyboard for button in row)


@pytest.mark.anyio
async def test_prestartup_message_guard_rejects_even_a_current_token(tmp_path):
    manager, app, contexts = _environment(tmp_path)
    context, query = contexts[91], _query()
    await _route(context, query, "admin:remove_country")
    current = _selection(query)
    query.message.date = datetime.fromtimestamp(manager.changed_at - 1, timezone.utc)
    before, disk = manager.active.snapshot(), manager.active.path.read_bytes()
    await _route(context, query, current)
    _unchanged(manager.active, before, disk)
    assert any(call.kwargs.get("show_alert") for call in query.answer.await_args_list)


@pytest.mark.anyio
@pytest.mark.parametrize("opener,page", [
    ("check_country", "check_country:list:page:1"),
    ("national_goal", "national_goal:country:page:1"),
    ("country_description", "country_description:country:page:1"),
    ("extra_resources", "extra_resources:country:page:1"),
    ("modifiers", "modifiers:country:page:1"),
    ("control_decisions", "control_decisions:country:page:1"),
    ("deals", "deals:country:page:1"),
    ("trade_access", "trade_access:country:page:1"),
])
async def test_shared_country_selector_families_reject_old_page(tmp_path, opener, page):
    db, context, query = _setup(tmp_path)
    await _route(context, query, "admin:" + opener)
    old = _country(query, "A")
    await _route(context, query, "admin:" + page)
    current = _country(query, "K")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, old)
    _unchanged(db, before, disk)
    assert context.user_data["admin_state"].get("country") is None
    assert query.answer.await_args.kwargs.get("show_alert")
    await _route(context, query, current)
    if opener == "trade_access":
        assert context.user_data["admin_state"]["trade_access_selection"]["country"] == "K"
    else:
        assert context.user_data["admin_state"]["country"] == "K"


@pytest.mark.anyio
@pytest.mark.parametrize("action", ["resource_select", "global_select", "country_select", "country_resource_select"])
async def test_rejected_decision_tokens_preserve_sparse_draft_and_input(tmp_path, action):
    db, context, query = _setup(tmp_path)
    await _route(context, query, "admin:control_decisions")
    await _route(context, query, _country(query, "A"))
    state = context.user_data["admin_state"]
    state["pending_decision"] = {"number": 1, "name": "Draft"}
    awaiting = {"flow": "admin", "handler": "control_decision_name", "input_type": "string"}
    context.user_data["awaiting_input"] = awaiting.copy()
    scope = action.removesuffix("_select")
    namespace = f"admin:control_decisions:changes:{scope}"
    old = admin_common._register_keyboard_token(state, namespace, "A")
    admin_common._reset_keyboard_tokens(state, namespace)
    admin_common._register_keyboard_token(state, namespace, "K")
    draft = deepcopy(state["pending_decision"])
    before, disk = db.snapshot(), db.path.read_bytes()
    for suffix in (":" + old, ":?", "", ":" + old):
        await _route(context, query, f"admin:control_decisions:changes:{action}{suffix}")
        _unchanged(db, before, disk)
        assert state["pending_decision"] == draft
        assert context.user_data["awaiting_input"] == awaiting
