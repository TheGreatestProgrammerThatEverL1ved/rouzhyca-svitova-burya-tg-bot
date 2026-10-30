"""G11b: global read-only access, authoritative WT history/pricing and private wars."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from itertools import permutations

import pytest

from bot.application.wt_rules import WtRuleService
from bot.database import Database
from bot.domain.economy import purchase_cost
from bot.domain.wt_rules import apply_wt_transition, building_base_increment
from bot.telegram.common import get_translator
from bot.utils import format_resource_label
from capability_test_support import make_world, own, telegram_context, callback_query
from test_player_wars_ui import route, buttons, callback
from test_test_mode import _environment, _query
from telegram_html_assertions import assert_telegram_html

pytestmark = [pytest.mark.anyio, pytest.mark.core]


def body(query):
    return assert_telegram_html(query.edit_message_text.await_args.args[0], limit=3500)


def text(context, key, **values):
    return get_translator(context, 22)("world_overview", key, **values)


def unchanged(db, before, disk, context):
    assert db.snapshot() == before and db.path.read_bytes() == disk
    context.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("ownership", ["none", "single", "multiple"])
async def test_main_menu_access_never_requires_country_and_has_only_read_controls(tmp_path, language, ownership):
    db, config = make_world(tmp_path / "world.json")
    db.register_player(22)
    if ownership != "none":
        db.add_player_country(22, "Beta")
    if ownership == "multiple":
        db.add_player_country(22, "Alpha")
    db.set_player_language(22, language)
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:main")
    label = get_translator(context, 22)("menu", "world_overview")
    assert next(b.text for b in buttons(query) if b.callback_data == "menu:world") == label
    await route(context, query, "menu:world")
    rendered = body(query)
    assert text(context, "heading") in rendered
    assert text(context, "tension", wt=0) in rendered
    assert text(context, "war_off") in rendered
    assert "Alpha" not in rendered and "Beta" not in rendered
    assert "400" not in rendered and "influence" not in rendered
    assert all(b.callback_data.startswith("world:") or b.callback_data == "menu:main" for b in buttons(query))
    assert not context.user_data.get("player_country_flows")
    await route(context, query, "menu:main")
    assert callback(query, "menu:world")
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("wt", [0, 24, 25, 49, 50, 74, 75, 99, 100, 120])
async def test_every_threshold_state_and_live_price_uses_current_definition(tmp_path, language, wt):
    db, config = make_world(tmp_path / "thresholds.json")
    db.register_player(22)
    db.set_player_language(22, language)
    # Deliberately reached without a receipt: import/manual WT is not proof of firing.
    imported = db.snapshot()
    imported["global_variables"]["tension"] = wt
    db.replace_data(imported)
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:world")
    rendered = body(query)
    assert text(context, "pricing", increment=50 if wt >= 50 else 0) in rendered
    assert text(context, "war_off") in rendered
    assert rendered.count(text(context, "upcoming")) == sum(wt < x for x in (25, 50, 75, 100))
    assert rendered.count(text(context, "reached_unfired")) == sum(wt >= x for x in (25, 50, 75, 100))
    for key, definition in before["wt_thresholds"].items():
        assert text(context, "threshold", threshold=key, revision=definition["revision"]) in rendered
    assert purchase_cost({"factories": 40}, {"factories": 2}, {}, "factories", state=before) == (180 if wt >= 50 else 80)
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_receipts_survive_fall_reload_and_definition_changes_without_claiming_old_effects(tmp_path, language):
    db, config = make_world(tmp_path / "history.json")
    own(db)
    db.set_player_language(22, language)

    def cross(state):
        state["global_variables"].update(tension=75, move_number=7)
        apply_wt_transition(state, 0, 75)
    db.commit(cross)
    service = WtRuleService(db, config=config)
    assert service.fire(actor_user_id=100, threshold="100", expected_revision=1) == "fired"
    db.commit(lambda state: state["global_variables"].update(tension=10))
    original_receipts = deepcopy(db.snapshot()["wt_threshold_receipts"])
    # The receipt revision must not be used to misrepresent edited current effects as historical losses.
    db.commit(lambda state: state["wt_thresholds"]["25"].update(revision=2, effects={"steel": -7}))
    db = Database(path=db.path, remote_mirror=None, enable_i18n=True)
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:world")
    rendered = body(query)
    assert text(context, "pricing", increment=0) in rendered
    for key, receipt in original_receipts.items():
        source = get_translator(context, 22)("wt_rules", receipt["source"])
        assert text(context, "receipt", move=7, wt=75, revision=1, source=source) in rendered
    assert text(context, "threshold", threshold="25", revision=2) in rendered
    assert text(context, "preview") in rendered
    assert "-7" in rendered
    assert text(context, "upcoming") not in rendered
    assert text(context, "reached_unfired") not in rendered
    unchanged(db, before, disk, context)
    # Rising again reactivates pricing but does not refire any one-time effects.
    db.commit(cross)
    assert db.snapshot()["wt_threshold_receipts"] == original_receipts
    refresh = callback(query, ":page:0")
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, refresh)
    assert text(context, "pricing", increment=50) in body(query)
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_custom_definitions_additive_pricing_no_effect_and_empty_states(tmp_path, language):
    db, config = make_world(tmp_path / "custom.json")
    db.register_player(22)
    db.set_player_language(22, language)
    definitions = {"12": {"revision": 3, "effects": {}, "building_base_increment": 7},
                   "20": {"revision": 1, "effects": {"steel": 8}, "building_base_increment": 9}}
    db.commit(lambda state: state.update(wt_thresholds=definitions, wt_threshold_receipts={}))
    context, query = telegram_context(db, config), callback_query(22)
    await route(context, query, "menu:world")
    assert text(context, "no_once") in body(query)
    assert text(context, "threshold_pricing", increment=7,
                status=get_translator(context, 22)("wt_rules", "inactive")) in body(query)
    for wt, increment in ((12, 7), (20, 16), (19, 7), (0, 0)):
        db.commit(lambda state: state["global_variables"].update(tension=wt))
        before, disk = db.snapshot(), db.path.read_bytes()
        await route(context, query, callback(query, ":page:0"))
        assert text(context, "pricing", increment=increment) in body(query)
        for building in ("factories", "military_factories", "shipyards"):
            assert building_base_increment(before, building) == increment
            assert purchase_cost({building: 40}, {}, {}, building, state=before) == 40 + increment
        unchanged(db, before, disk, context)
    db.commit(lambda state: state.update(wt_thresholds={}, wt_threshold_receipts={}))
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, callback(query, ":page:0"))
    assert text(context, "empty") in body(query)
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_world_war_changes_independently_in_both_directions_and_refreshes(tmp_path, language):
    db, config = make_world(tmp_path / "war.json")
    db.register_player(22)
    db.set_player_language(22, language)
    service = WtRuleService(db, config=config)
    context, query = telegram_context(db, config), callback_query(22)
    await route(context, query, "menu:world")
    for wt, war in ((0, 1), (100, 1), (100, 0), (0, 0)):
        db.commit(lambda state: state["global_variables"].update(tension=wt))
        current = db.snapshot()["world_war"]
        assert service.set_world_war(actor_user_id=100, expected=current, value=war) == "updated"
        before, disk = db.snapshot(), db.path.read_bytes()
        await route(context, query, callback(query, ":page:0"))
        assert text(context, "war_on" if war else "war_off") in body(query)
        assert text(context, "tension", wt=wt) in body(query)
        unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("ownership", ["none", "single", "multiple"])
async def test_world_link_uses_existing_my_wars_and_country_selection_with_back(tmp_path, language, ownership):
    db, config = make_world(tmp_path / "link.json")
    db.register_player(22)
    db.set_player_language(22, language)
    if ownership != "none":
        db.add_player_country(22, "Beta")
    if ownership == "multiple":
        db.add_player_country(22, "Alpha")
    db.start_war("Alpha", "Beta")
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:world")
    await route(context, query, callback(query, ":wars"))
    translate = get_translator(context, 22)
    if ownership == "none":
        assert translate("errors", "no_country_assignment") in body(query)
        assert callback(query, "menu:world")
    else:
        if ownership == "multiple":
            assert translate("country_view", "choose_country") in body(query)
            choose = next(b.callback_data for b in buttons(query) if b.text == "Beta")
            await route(context, query, callback(query, ":back"))
            assert text(context, "heading") in body(query)
            await route(context, query, callback(query, ":wars"))
            choose = next(b.callback_data for b in buttons(query) if b.text == "Beta")
            await route(context, query, choose)
        assert translate("country_view", "my_wars_title") in body(query)
        assert "war 0" in body(query)
        await route(context, query, callback(query, ":wars_back"))
        assert text(context, "heading") in body(query)
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("invalid", ["user", "message", "chat", "unregistered", "session", "database", "malformed", "forged"])
async def test_world_callbacks_reject_stale_or_forged_identity(tmp_path, invalid):
    db, config = make_world(tmp_path / "stale.json")
    own(db)
    context, query = telegram_context(db, config), callback_query(22)
    await route(context, query, "menu:world")
    target = callback(query, ":wars")
    if invalid == "user":
        query.from_user.id = 11
    elif invalid == "message":
        query.message.message_id += 1
    elif invalid == "chat":
        query.message.chat.id += 1
    elif invalid == "unregistered":
        db.commit(lambda state: state["players"].pop("22"))
    elif invalid == "session":
        context.user_data.clear()
    elif invalid == "database":
        replacement, _ = make_world(tmp_path / "replacement.json")
        own(replacement)
        context.application.bot_data["db"] = replacement
    elif invalid == "malformed":
        target = target.replace(":wars", ":page:bad")
    else:
        target = "world:forged:wars"
    before, disk = db.snapshot(), db.path.read_bytes()
    query.edit_message_text.reset_mock()
    await route(context, query, target)
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs["show_alert"] is True
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_long_lists_escape_and_paginate_all_definitions_receipts_and_effects(tmp_path, language):
    db, config = make_world(tmp_path / "long.json")
    db.register_player(22)
    db.set_player_language(22, language)
    definitions = {str(i): {"revision": 2, "effects": {f"resource-{i:03} 😀 <&>": i},
                            "building_base_increment": i} for i in range(1, 101)}
    receipts = {str(i): {"threshold": i, "revision": 1, "move": i, "wt": i,
                         "source": "manual" if i % 2 else "automatic"} for i in range(1, 51)}
    db.commit(lambda state: state.update(wt_thresholds=definitions, wt_threshold_receipts=receipts))
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:world")
    rendered = []
    while True:
        rendered.append(body(query))
        assert all(len(b.callback_data.encode()) <= 64 for b in buttons(query))
        following = next((b.callback_data for b in buttons(query)
                          if b.text == get_translator(context, 22)("admin_list_navigation", "next")), None)
        if following is None:
            break
        await route(context, query, following)
        assert len(rendered) < 100
    combined = "".join(rendered)
    assert len(rendered) > 10
    for i in range(1, 101):
        assert combined.count(format_resource_label(
            f"resource-{i:03} 😀 <&>", translator=get_translator(context, 22))) == 1
        assert text(context, "threshold", threshold=i, revision=2) in combined
    assert combined.count(text(context, "upcoming")) == 50
    await route(context, query, next(b.callback_data for b in buttons(query)
                                   if b.text == get_translator(context, 22)("admin_list_navigation", "prev")))
    assert body(query) != rendered[-1]
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("origin,target", list(permutations(("normal", "testing", "showcase"), 2)))
async def test_mode_switches_invalidate_world_and_wars_tokens_and_show_active_state(tmp_path, language, origin, target):
    manager, app, contexts = _environment(tmp_path, language)
    context = contexts[11]
    query = _query(actor=11, date=datetime.now(timezone.utc) + timedelta(seconds=5))
    # Materialize all modes, then take read-only snapshots after switching (mode preferences may persist).
    for index, mode in enumerate(("normal", "testing", "showcase")):
        if manager.mode != mode:
            manager.switch(app, mode=mode, actor_user_id=91)
        db = manager.active
        db.register_player(11)
        mode_language = language if mode != "testing" else ("uk" if language == "en" else "en")
        db.set_player_language(11, mode_language)
        db.add_player_country(11, next(iter(db.snapshot()["countries"])))
        db.commit(lambda state: state["global_variables"].update(tension=10 + index * 50))
    if manager.mode != origin:
        manager.switch(app, mode=origin, actor_user_id=91)
    await route(context, query, "menu:world")
    old_world = callback(query, ":page:0")
    await route(context, query, callback(query, ":wars"))
    old_wars = callback(query, ":wars_back")
    manager.switch(app, mode=target, actor_user_id=91)
    snapshots = [(db, db.snapshot(), db.path.read_bytes()) for db in (manager.normal, manager.testing, manager.showcase)]
    # Old message date is allowed as navigation, but old session controls must fail.
    for stale in (old_world, old_wars):
        query.edit_message_text.reset_mock()
        await route(context, query, stale)
        query.edit_message_text.assert_not_awaited()
        assert query.answer.await_args.kwargs["show_alert"] is True
    await route(context, query, "menu:world")
    expected = 10 + ("normal", "testing", "showcase").index(target) * 50
    assert get_translator(context, 11)("world_overview", "tension", wt=expected) in body(query)
    target_language = language if target != "testing" else ("uk" if language == "en" else "en")
    assert manager.active.get_player_language(11) == target_language
    assert app.bot_data["i18n"].get_translator(target_language)("world_overview", "heading") in body(query)
    for db, state, disk in snapshots:
        assert db.snapshot() == state and db.path.read_bytes() == disk
    context.bot.send_message.assert_not_awaited()


async def test_unregistered_users_cannot_open_global_view(tmp_path):
    db, config = make_world(tmp_path / "unregistered.json")
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:world")
    query.edit_message_text.assert_not_awaited()
    assert query.answer.await_args.kwargs["show_alert"] is True
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("actor", [100, 200])
async def test_operator_world_view_has_no_mutation_controls(tmp_path, actor):
    db, config = make_world(tmp_path / "operator.json")
    db.register_player(actor)
    context, query = telegram_context(db, config), callback_query(actor)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:world")
    body(query)
    assert all(b.callback_data.startswith("world:") or b.callback_data == "menu:main" for b in buttons(query))
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_world_my_wars_selector_pages_retain_destination_and_recheck_ownership(tmp_path, language):
    db, config = make_world(tmp_path / "countries.json")
    db.register_player(22)
    db.set_player_language(22, language)
    for i in range(8):
        name = f"Owned {i}"
        db.create_country(name, {"flag": "🏳️", "resources": {}})
        db.add_player_country(22, name)
    db.start_war("Owned 7", "Beta")
    context, query = telegram_context(db, config), callback_query(22)
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, "menu:world")
    await route(context, query, callback(query, ":wars"))
    await route(context, query, callback(query, ":page:1"))
    choose = next(b.callback_data for b in buttons(query) if b.text == "Owned 7")
    await route(context, query, choose)
    assert "Beta" in body(query) and "war 0" in body(query)
    wars_back = callback(query, ":wars_back")
    unchanged(db, before, disk, context)
    db.remove_player_country(22, "Owned 7")
    before, disk = db.snapshot(), db.path.read_bytes()
    for stale in (choose, wars_back):
        query.edit_message_text.reset_mock()
        await route(context, query, stale)
        query.edit_message_text.assert_not_awaited()
        assert query.answer.await_args.kwargs["show_alert"] is True
    # Losing a country does not remove access to global public information.
    await route(context, query, "menu:world")
    assert text(context, "heading") in body(query)
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("page", [0, 1])
async def test_unchanged_refresh_and_reopened_page_are_harmless(tmp_path, language, page):
    from telegram.error import BadRequest

    db, config = make_world(tmp_path / "unchanged.json")
    db.register_player(22)
    db.set_player_language(22, language)
    if page:
        db.commit(lambda state: state.update(wt_thresholds={
            str(i): {"revision": 1, "effects": {"steel": i}} for i in range(1, 31)},
            wt_threshold_receipts={}))
    context, query = telegram_context(db, config), callback_query(22)
    await route(context, query, "menu:world")
    if page:
        target = next(b.callback_data for b in buttons(query)
                      if b.text == get_translator(context, 22)("admin_list_navigation", "next"))
        await route(context, query, target)
    else:
        target = callback(query, ":page:0")
    displayed = query.edit_message_text.await_args

    async def unchanged_edit(*args, **kwargs):
        assert args == displayed.args and kwargs == displayed.kwargs
        raise BadRequest("Message is not modified: specified new message content and reply markup "
                         "are exactly the same as a current content and reply markup of the message")

    query.edit_message_text.side_effect = unchanged_edit
    before, disk = db.snapshot(), db.path.read_bytes()
    query.answer.reset_mock()
    query.edit_message_text.reset_mock()
    for _ in range(2):
        await route(context, query, target)
    assert query.edit_message_text.await_count == 2
    assert query.answer.await_count == 2
    assert all(not call.kwargs.get("show_alert") for call in query.answer.await_args_list)
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("failure", ["entities", "missing", "transport"])
async def test_world_refresh_propagates_genuine_edit_failures(tmp_path, language, failure):
    from telegram.error import BadRequest, NetworkError

    db, config = make_world(tmp_path / "failure.json")
    db.register_player(22)
    db.set_player_language(22, language)
    context, query = telegram_context(db, config), callback_query(22)
    await route(context, query, "menu:world")
    target = callback(query, ":page:0")
    # Matching text alone must not hide a transport error of another type.
    error = {"entities": BadRequest("Can't parse entities"),
             "missing": BadRequest("Message to edit not found"),
             "transport": NetworkError("Message is not modified")}[failure]
    query.edit_message_text.side_effect = error
    query.edit_message_text.reset_mock()
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(type(error)) as caught:
        await route(context, query, target)
    assert caught.value is error
    query.edit_message_text.assert_awaited_once()
    unchanged(db, before, disk, context)


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_refresh_edits_changed_wt_after_unchanged_response(tmp_path, language):
    from telegram.error import BadRequest

    db, config = make_world(tmp_path / "changed.json")
    db.register_player(22)
    db.set_player_language(22, language)
    context, query = telegram_context(db, config), callback_query(22)
    validate_edit = query.edit_message_text.side_effect
    displayed = None
    edits = []

    async def telegram_edit(*args, **kwargs):
        nonlocal displayed
        await validate_edit(*args, **kwargs)
        proposed = (args, kwargs)
        if proposed == displayed:
            raise BadRequest("Message is not modified")
        displayed = proposed
        edits.append(proposed)

    query.edit_message_text.side_effect = telegram_edit
    await route(context, query, "menu:world")
    target = callback(query, ":page:0")
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, target)
    assert len(edits) == 1
    unchanged(db, before, disk, context)
    db.update_global({"tension": 60})
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, query, target)
    assert len(edits) == 2
    assert text(context, "tension", wt=60) in body(query)
    assert text(context, "pricing", increment=50) in body(query)
    assert displayed[1]["reply_markup"] == edits[0][1]["reply_markup"]
    unchanged(db, before, disk, context)
