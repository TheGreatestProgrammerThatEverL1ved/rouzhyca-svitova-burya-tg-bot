"""Guided authoring through real Admin callbacks and text dispatch, offline."""
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree, MAX_DEPTH, MAX_NODES
from bot.i18n import I18nManager
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.condition_editor import NAMESPACE, _check_draft_limits
from bot.telegram.text_router import handle_text_message

pytestmark = [pytest.mark.anyio("asyncio"), pytest.mark.core]


def compare(left=None, right=0):
    return {"compare": {"left": left or {"resource": {"country": "acting", "name": "money"}},
                        "op": ">=", "right": {"number": right}}}


def setup(tmp_path, language="en", mode="normal"):
    config = BotConfig(bot_token="offline", admins=[100], enable_i18n=True, default_language=language)
    db = Database(path=tmp_path / f"{mode}.json", remote_mirror=None, database_mode=mode)
    for name, money in (("A", 10), ("B", 987654321)):
        db.create_country(name, {"resources": {"money": money}, "extra_resources": {"oil": money},
                                 "players": [], "modifiers": {}})
    saved = db.upsert_control_decision("A", {"number": 1, "name": "Source", "max_uses": 0,
        "conditions": ["money >= 1"], "resource_changes": {"money": -2},
        "player_branch": {"options": [{"id": "one", "label": {"en": "One", "uk": "Один"}, "effects": []}, {"id": "two", "label": {"en": "Two", "uk": "Два"}, "effects": []}]}})
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"config": config, "db": db,
        "i18n": I18nManager(config), "resource_emojis": {}, "resource_caps": {}}),
        user_data={"admin_state": {"flow": "control_decisions", "country": "A"}},
        bot=SimpleNamespace(edit_message_text=AsyncMock()))
    return db, context, saved


async def route(context, action, actor=100):
    message = SimpleNamespace(chat_id=100, message_id=5, reply_text=AsyncMock(), from_user=SimpleNamespace(id=actor))
    query = SimpleNamespace(from_user=message.from_user, message=message,
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    data = context.application.bot_data
    await handle_admin_actions(query, action.removeprefix("admin:"), context, data["config"], data["db"])
    if query.edit_message_text.await_args:
        call = query.edit_message_text.await_args
        text = call.args[0] if call.args else call.kwargs["text"]
        assert len(text) <= 4096
        for row in call.kwargs.get("reply_markup", SimpleNamespace(inline_keyboard=[])).inline_keyboard:
            assert row
            for b in row:
                assert len(b.callback_data.encode()) <= 64
    if query.answer.await_args:
        assert len(query.answer.await_args.args[0]) <= 200
    return query


async def click(context, action):
    values = context.user_data["admin_state"]["keyboard_tokens"][NAMESPACE]["values"]
    token = next(t for t, value in values.items() if value == action)
    return await route(context, f"admin:conditions:{token}")


async def text(context, value, actor=100):
    msg = SimpleNamespace(text=value, entities=None, caption_entities=None,
                          from_user=SimpleNamespace(id=actor), reply_text=AsyncMock())
    await handle_text_message(SimpleNamespace(message=msg, effective_user=msg.from_user), context)
    return msg


async def open_decision(context, conditions=None):
    await route(context, "control_decisions:edit:1")
    state = context.user_data["admin_state"]
    if conditions is not None:
        state["pending_decision"]["conditions"] = deepcopy(conditions)
    await route(context, "control_decisions:changes:conditions")
    await click(context, ("open",))
    return state["condition_editor"]


async def new_predicate(context, tag):
    await click(context, ("kinds",))
    # Kind menus are paginated, so use their real page callback.
    values = context.user_data["admin_state"]["keyboard_tokens"][NAMESPACE]["values"]
    if ("new", tag) not in values.values():
        next_action = next(value for value in values.values() if value[0] == "choices")
        await click(context, next_action)
    await click(context, ("new", tag))


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_nested_roundtrip_preserves_semantics_bindings_payment_and_reload(tmp_path, language, mode):
    db, context, saved = setup(tmp_path, language, mode)
    tree = {"all": [compare(right=4), {"any": [compare({"global": "tension"}, 2),
        {"not": compare({"resource": {"country": {"binding": "ally"}, "name": {"binding": "selected"}}}, 12)}]}]}
    before, disk = db.snapshot(), db.path.read_bytes()
    s = await open_decision(context, [tree, "money >= 1"])
    # Inspect, navigate, edit a leaf without changing it, then return.
    await click(context, ("visit", (0,)))
    await click(context, ("visit", (0, "all", 1)))
    await click(context, ("visit", (0, "all", 1, "any", 1)))
    await click(context, ("visit", (0, "all", 1, "any", 1, "not")))
    await click(context, ("edit",))
    await click(context, ("save_form",))
    await click(context, ("inspect", 0))
    await click(context, ("open",))
    await click(context, ("apply",))
    pending = context.user_data["admin_state"]["pending_decision"]
    assert pending["conditions"] == [tree, "money >= 1"]
    assert pending["resource_changes"] == saved["resource_changes"]
    assert db.snapshot() == before and db.path.read_bytes() == disk
    for money in (0, 8, 20):
        state = deepcopy(before)
        state["countries"]["B"]["resources"]["money"] = money
        evaluation = EvaluationContext("A", 1, target_bindings={"ally": "B"}, resource_bindings={"selected": "money"})
        for selection in (False, True):
            assert evaluate_tree(pending["conditions"][0], state, evaluation, selection=selection) == evaluate_tree(tree, state, evaluation, selection=selection)
    await route(context, "control_decisions:save")
    loaded = Database(path=db.path, remote_mirror=None, database_mode=mode)
    assert loaded.list_control_decisions("A")[0]["conditions"] == [tree, "money >= 1"]
    assert loaded.list_control_decisions("A")[0]["revision"] == saved["revision"] + 1


@pytest.mark.parametrize("tag", ["compare", "war", "war_duration", "spirit", "decision", "completed_trade_count"])
async def test_guided_creation_each_predicate_family(tmp_path, tag):
    db, context, _ = setup(tmp_path)
    s = await open_decision(context, [])
    await new_predicate(context, tag)
    if tag == "spirit":
        await click(context, ("field", ("id",)))
        await click(context, ("text", ("id",), "scalar"))
        await text(context, "authored-spirit-id")
    await click(context, ("save_form",))
    assert len(s["items"]) == 1 and tag in s["items"][0]
    await click(context, ("apply",))
    assert context.user_data["admin_state"]["pending_decision"]["conditions"] == s["items"]
    assert db.list_control_decisions("A")[0]["conditions"] == ["money >= 1"]


async def test_guided_nested_groups_remove_and_invalid_empty_groups(tmp_path):
    db, context, _ = setup(tmp_path)
    s = await open_decision(context, [])
    await new_predicate(context, "all")
    await click(context, ("visit", (0,)))
    await new_predicate(context, "any")
    await click(context, ("visit", (0, "all", 0)))
    await new_predicate(context, "not")
    await click(context, ("visit", (0, "all", 0, "any", 0)))
    await click(context, ("apply",))
    assert context.user_data["admin_state"]["pending_decision"]["conditions"] == []
    await click(context, ("visit", (0, "all", 0, "any", 0, "not")))
    await new_predicate(context, "compare")
    await click(context, ("save_form",))
    expected = [{"all": [{"any": [{"not": {"all": [compare()]}}]}]}]
    assert s["items"] == expected
    await click(context, ("apply",))
    assert context.user_data["admin_state"]["pending_decision"]["conditions"] == expected
    s = await open_decision(context, expected)
    for path in ((0,), (0, "all", 0), (0, "all", 0, "any", 0), (0, "all", 0, "any", 0, "not")):
        await click(context, ("visit", path))
    await click(context, ("remove",))
    assert s["items"] == [{"all": [{"any": []}]}]


@pytest.mark.parametrize("test", ["used", "not_used", "count", "total_count", "used_in_move"])
async def test_decision_tests_optional_stable_id_and_move(tmp_path, test):
    _, context, _ = setup(tmp_path)
    s = await open_decision(context, [])
    await new_predicate(context, "decision")
    await click(context, ("field", ("test",)))
    await click(context, ("test", test))
    if test != "total_count":
        await click(context, ("field", ("definition_id",)))
        await click(context, ("text", ("definition_id",), "scalar"))
        await text(context, "stable-identity")
    if test == "used_in_move":
        await click(context, ("field", ("move",)))
        await click(context, ("operand", ("move",), "source"))
    await click(context, ("save_form",))
    data = s["items"][0]["decision"]
    assert data["test"] == test
    assert ("number" in data) == (test != "total_count")
    if test != "total_count":
        assert data["definition_id"] == "stable-identity"
    if test == "used_in_move":
        assert data["move"] == {"move": "source"}


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_reference_fields_help_back_and_privacy(tmp_path, language):
    db, context, _ = setup(tmp_path, language)
    s = await open_decision(context, [])
    await new_predicate(context, "compare")
    await click(context, ("field", ("left", "resource", "country")))
    await click(context, ("value", ("left", "resource", "country"), {"fixed": "B"}))
    await click(context, ("field", ("left", "resource", "name")))
    await click(context, ("text", ("left", "resource", "name"), "binding"))
    await click(context, ("help",))
    await click(context, ("resume",))
    assert context.user_data["awaiting_input"]["handler"] == "guided_condition"
    await text(context, "selected-resource")
    await click(context, ("field", ("right",)))
    await click(context, ("operand", ("right",), "global"))
    await text(context, "tension")
    await click(context, ("save_form",))
    assert s["items"][0] == {"compare": {"left": {"resource": {"country": {"fixed": "B"},
        "name": {"binding": "selected-resource"}}}, "op": ">=", "right": {"global": "tension"}}}
    # Root Back preserves workspace and original pending condition field.
    await click(context, ("up",))
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_conditions"
    assert context.user_data["admin_state"]["condition_editor"] is s
    await click(context, ("open",))
    await click(context, ("cancel",))
    assert context.user_data["admin_state"]["condition_editor"]["items"] == []
    assert context.user_data["admin_state"]["pending_decision"]["resource_changes"] == {"money": -2}
    for call in context.bot.edit_message_text.await_args_list:
        assert "987654321" not in str(call)
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == 987654321


@pytest.mark.parametrize("bad", ['', '  ', 'tree:{"all":[]}', 'tree:{"any":[]}', 'tree:{"not":{}}', 'tree:broken',
                                  'tree:{"compare":{"left":{"number":true},"op":">","right":{"number":1}}}'])
async def test_invalid_advanced_retry_keeps_draft(tmp_path, bad):
    _, context, _ = setup(tmp_path)
    s = await open_decision(context)
    original = deepcopy(s["items"])
    await click(context, ("advanced",))
    message = await text(context, bad)
    assert message.reply_text.await_count == 1
    assert s["items"] == original
    assert context.user_data["awaiting_input"]["handler"] == "guided_condition"
    await text(context, 'money >= 3, global.tension < 5')
    assert s["items"] == ['money >= 3', 'global.tension < 5']


async def test_pagination_tokens_limits_and_exact_inspection(tmp_path):
    _, context, _ = setup(tmp_path)
    items = [compare(right=n) for n in range(MAX_NODES)]
    s = await open_decision(context, items)
    old = context.user_data["admin_state"]["keyboard_tokens"][NAMESPACE]["values"]
    old_token = next(t for t, a in old.items() if a == ("visit", (0,)))
    await click(context, ("page", 1))
    rejected = await route(context, f"conditions:{old_token}")
    assert rejected.answer.await_args.kwargs["show_alert"]
    assert s["path"] == ()
    await new_predicate(context, "all")
    assert s["items"] == items  # adding the 129th node is rejected atomically
    await click(context, ("open",))
    await click(context, ("visit", (0,)))
    await click(context, ("wrap", "not"))
    assert s["items"] == items
    await click(context, ("inspect", 0))
    # Existing exact JSON is not evaluated or rewritten by inspection.
    assert s["items"] == items
    tree = compare()
    for _ in range(MAX_DEPTH - 1):
        tree = {"not": tree}
    _check_draft_limits([tree])
    with pytest.raises(ValueError):
        _check_draft_limits([{"not": tree}])
    await click(context, ("open",))
    await click(context, ("advanced",))
    message = await text(context, "tree:" + json.dumps([{"not": tree}]))
    assert message.reply_text.await_count == 1 and s["items"] == items


@pytest.mark.parametrize("reason", ["replaced_owner", "changed_draft", "revision", "database", "authority", "other_field"])
async def test_stale_editor_rejected_without_mutation(tmp_path, reason):
    db, context, saved = setup(tmp_path)
    s = await open_decision(context)
    state = context.user_data["admin_state"]
    token = next(t for t, a in state["keyboard_tokens"][NAMESPACE]["values"].items() if a == ("kinds",))
    actor = 100
    if reason == "replaced_owner":
        state["pending_decision"] = deepcopy(state["pending_decision"])
    elif reason == "changed_draft":
        state["pending_decision"]["name"] = "Changed"
    elif reason == "revision":
        db.upsert_control_decision("A", dict(saved, name="Another Admin"), expected_revision=saved["revision"])
    elif reason == "database":
        context.application.bot_data["db"] = Database(path=tmp_path / "other.json", remote_mirror=None)
    elif reason == "authority":
        actor = 999
    elif reason == "other_field":
        await route(context, "control_decisions:field:name")
    before, disk = db.snapshot(), db.path.read_bytes()
    result = await route(context, f"conditions:{token}", actor)
    assert result.answer.await_count or "administrator" in str(result.edit_message_text.await_args)
    assert s["items"] == ["money >= 1"]
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("field", ["decision_branch", "effect", "global_effect", "modifier", "trigger", "trigger_option"])
async def test_every_condition_entry_uses_same_workspace_and_existing_continuation(tmp_path, field):
    from bot.telegram.admin_triggers import _new_stage
    db, context, saved = setup(tmp_path)
    state = context.user_data["admin_state"]
    if field == "decision_branch":
        await route(context, "control_decisions:edit:1")
        await route(context, "control_decisions:branch:conditions:one")
        target = state["pending_decision"]["player_branch"]["options"][0]
    elif field in {"effect", "global_effect"}:
        await route(context, "campaign_effects:new")
        state["draft"].update(name="Scheduled", scope="global" if field == "global_effect" else "country",
                              target_mode=None if field == "global_effect" else "all")
        await route(context, "campaign_effects:conditions")
        target = state["draft"]
    elif field == "modifier":
        await route(context, "campaign_modifiers:new")
        state["draft"].update(name="Modifier", target_mode="all", modifier_key="factory_production", multiplier=2)
        await route(context, "campaign_modifiers:conditions")
        target = state["draft"]
    else:
        await route(context, "triggers:new")
        draft = state["trigger_draft"]
        draft.update(name="Follow up", source={"kind": "decision_used", "country": "A", "decision_id": saved["id"]})
        if field == "trigger_option":
            stage = _new_stage("choice", {"country": "A"}, context.application.bot_data["i18n"])
            draft["action"] = {"kind": "resolution", "title": {"en": "Choice", "uk": "Вибір"},
                               "description": {"en": "Manual", "uk": "Вручну"}, "stages": [stage]}
            state["trigger_option"] = (0, stage["options"][0]["id"])
            target = stage["options"][0]
        else:
            target = draft
        await route(context, "triggers:input:" + ("option_conditions" if field == "trigger_option" else "conditions"))
    before, disk = db.snapshot(), db.path.read_bytes()
    original = deepcopy(target)
    await click(context, ("open",))
    await click(context, ("advanced",))
    tree = {"not": compare({"global": "tension"}, 3)}
    await text(context, "tree:" + json.dumps(tree))
    await click(context, ("apply",))
    assert target == dict(original, conditions=[tree])
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert "condition_editor" not in state
    if field in {"effect", "global_effect"}:
        assert context.user_data["awaiting_input"]["handler"] == "campaign_effect_changes"
    else:
        assert "awaiting_input" not in context.user_data


async def test_advanced_subtree_preserves_order_and_legacy_siblings(tmp_path):
    _, context, _ = setup(tmp_path)
    tree = {"any": [compare(right=1), {"not": compare(right=2)}]}
    s = await open_decision(context, ["money >= 1", tree, compare(right=3)])
    await click(context, ("visit", (1,)))
    await click(context, ("advanced",))
    before = deepcopy(s["items"])
    msg = await text(context, "none")
    assert msg.reply_text.await_count == 1 and s["items"] == before
    replacement = {"all": [compare(right=9), compare(right=8)]}
    await text(context, "tree:" + json.dumps(replacement))
    assert s["items"] == ["money >= 1", replacement, compare(right=3)]
    await click(context, ("up",))
    await click(context, ("visit", (0,)))
    await click(context, ("edit",))
    await text(context, "money >= 4")
    assert s["items"] == ["money >= 4", replacement, compare(right=3)]


async def test_global_scope_rejects_country_reference_and_keeps_input(tmp_path):
    _, context, _ = setup(tmp_path)
    await route(context, "campaign_effects:new")
    state = context.user_data["admin_state"]
    state["draft"].update(name="Global", scope="global", target_mode=None)
    await route(context, "campaign_effects:conditions")
    await click(context, ("open",))
    s = state["condition_editor"]
    await click(context, ("advanced",))
    bad = await text(context, "tree:" + json.dumps(compare()))
    assert bad.reply_text.await_count == 1 and s["items"] == []
    await text(context, 'tree:{"compare":{"left":{"global":"tension"},"op":">=","right":{"number":3}}}')
    await click(context, ("apply",))
    assert state["draft"]["conditions"][0]["compare"]["left"] == {"global": "tension"}


async def test_invalid_numeric_form_retries_and_country_bindings(tmp_path):
    _, context, _ = setup(tmp_path)
    s = await open_decision(context, [])
    await new_predicate(context, "war_duration")
    await click(context, ("field", ("country",)))
    await click(context, ("text", ("country",), "binding"))
    await text(context, "target")
    await click(context, ("field", ("moves",)))
    await click(context, ("text", ("moves",), "scalar"))
    for bad in ("0", "1.5", "9999999999999999999999.0", "NaN"):
        before = deepcopy(s["form"])
        msg = await text(context, bad)
        assert msg.reply_text.await_count == 1 and s["form"] == before
    await text(context, "3")
    await click(context, ("field", ("with",)))
    await click(context, ("value", ("with",), {"fixed": "B"}))
    await click(context, ("field", ("with",)))
    await click(context, ("omit", ("with",)))
    await click(context, ("save_form",))
    assert s["items"] == [{"war_duration": {"country": {"binding": "target"}, "op": ">=", "moves": 3}}]


@pytest.mark.parametrize("origin,target", [("normal", "testing"), ("testing", "showcase"), ("showcase", "normal")])
async def test_runtime_switch_and_return_invalidate_guided_and_text_sessions(tmp_path, origin, target):
    from datetime import datetime, timedelta, timezone
    from test_test_mode import _environment, _query, _route
    manager, app, contexts = _environment(tmp_path)
    context = contexts[91]
    if origin != "normal":
        manager.switch(app, mode=origin, actor_user_id=91)
    query = _query(date=datetime.now(timezone.utc) + timedelta(seconds=10))
    await _route(context, query, "admin:campaign_effects:new")
    context.user_data["admin_state"]["draft"].update(name="Draft", scope="country", target_mode="all")
    await _route(context, query, "admin:campaign_effects:conditions")
    values = context.user_data["admin_state"]["keyboard_tokens"][NAMESPACE]["values"]
    opening = next(t for t, a in values.items() if a == ("open",))
    await _route(context, query, f"admin:conditions:{opening}")
    values = context.user_data["admin_state"]["keyboard_tokens"][NAMESPACE]["values"]
    advanced = next(t for t, a in values.items() if a == ("advanced",))
    await _route(context, query, f"admin:conditions:{advanced}")
    manager.switch(app, mode=target, actor_user_id=91)
    assert "awaiting_input" not in context.user_data and "admin_state" not in context.user_data
    snapshots = [(db, db.snapshot(), db.path.read_bytes()) for db in (manager.normal, manager.testing, manager.showcase) if db]
    await _route(context, query, f"admin:conditions:{advanced}")
    for db, snapshot, disk in snapshots:
        assert db.snapshot() == snapshot and db.path.read_bytes() == disk
    manager.switch(app, mode=origin, actor_user_id=91)
    before, disk = manager.active.snapshot(), manager.active.path.read_bytes()
    await _route(context, query, f"admin:conditions:{opening}")
    assert manager.active.snapshot() == before and manager.active.path.read_bytes() == disk
    assert "condition_editor" not in context.user_data.get("admin_state", {})


async def test_maximum_tree_prompt_and_apply_stay_bounded_and_inspection_is_complete(tmp_path):
    _, context, _ = setup(tmp_path)
    # Long reference identities and non-ASCII text exercise escaped/UTF-16 size.
    node = compare({"resource": {"country": {"fixed": "<&😀" * 60}, "name": "money"}})
    items = [{"any": [deepcopy(node) for _ in range(MAX_NODES - 1)]}]
    s = await open_decision(context, items)
    await click(context, ("inspect", 0))
    # Walk every real inspection page, preserving raw data exactly.
    raw = json.dumps(items, ensure_ascii=False, indent=2)
    from html import unescape
    pieces = []
    for page in range((len(raw) - 1) // 450 + 1):
        if page:
            query = await click(context, ("inspect", page))
        else:
            query = await click(context, ("inspect", 0))
        output = query.edit_message_text.await_args.args[0]
        assert len(output.encode("utf-16-le")) // 2 <= 4096
        pieces.append(unescape(output.removeprefix("<pre>").removesuffix("</pre>")))
    assert "".join(pieces) == raw
    await click(context, ("open",))
    await click(context, ("apply",))
    assert context.user_data["admin_state"]["pending_decision"]["conditions"] == items
    pages = context.user_data["admin_state"]["condition_pages"]
    assert len(pages["pages"]) > 1
    for call in context.bot.edit_message_text.await_args_list:
        assert len(call.kwargs["text"].encode("utf-16-le")) // 2 <= 4096
    token = next(iter(context.user_data["admin_state"]["keyboard_tokens"]["condition_pages"]["values"]))
    await route(context, f"conditions_page:{token}")
    assert context.user_data["admin_state"]["pending_decision"]["conditions"] == items
    assert s["items"] == items


async def test_group_operator_change_keeps_order_and_guided_field_changes_evaluate_identically(tmp_path):
    db, context, saved = setup(tmp_path)
    from bot.application.spirits import SpiritService
    spirit = SpiritService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
        candidate={"country": "B", "name": "Referenced", "description": "Manual", "active": True, "modifiers": {}}).spirit
    leaves = [compare(), compare({"move": "since_source"}),
              {"war": {"country": "acting", "with": {"fixed": "B"}}},
              {"war_duration": {"country": "acting", "op": ">=", "moves": 1}},
              {"spirit": {"id": spirit["id"], "state": "active"}},
              {"completed_trade_count": {"country": "acting", "counterparty": {"fixed": "B"}, "type": "peace", "op": ">=", "value": 0}}]
    for test in ("used", "not_used", "count", "total_count", "used_in_move"):
        data = {"country": "acting", "test": test}
        if test != "total_count":
            data.update(number=1, definition_id=saved["id"])
        if test in {"count", "total_count"}:
            data.update(op=">=", value=0)
        if test == "used_in_move":
            data["move"] = {"move": "source"}
        leaves.append({"decision": data})
    original = {"all": leaves}
    s = await open_decision(context, [original])
    await click(context, ("visit", (0,)))
    await click(context, ("group", "any"))
    assert s["items"] == [{"any": leaves}]
    await click(context, ("group", "all"))
    # Edit each family without rewriting optional fields or stable IDs.
    for index, leaf in enumerate(leaves):
        if index and index % 6 == 0:
            await click(context, ("page", index // 6))
        await click(context, ("visit", (0, "all", index)))
        await click(context, ("edit",))
        await click(context, ("save_form",))
        assert s["items"][0]["all"][index] == leaf
        await click(context, ("up",))
        if index >= 5 and index != len(leaves) - 1:
            await click(context, ("page", (index + 1) // 6))
    await click(context, ("apply",))
    edited = context.user_data["admin_state"]["pending_decision"]["conditions"][0]
    assert edited == original
    for active in (False, True):
        world = db.snapshot()
        world["spirits"][spirit["id"]]["active"] = active
        world["wars"] = {"war": {"countries": ["A", "B"], "ended_at": None, "started_move": 1}}
        ctx = EvaluationContext("A", 2, source_move=1)
        # Evaluate individual leaves as well as the full tree (no short-circuit
        # truth coincidence can hide an altered predicate).
        for old, new in zip(leaves, edited["all"]):
            for selection in (False, True):
                assert evaluate_tree(old, world, ctx, selection=selection) == evaluate_tree(new, world, ctx, selection=selection)
        assert evaluate_tree(original, world, ctx) == evaluate_tree(edited, world, ctx)


async def test_country_and_spirit_selector_pagination_excludes_private_values(tmp_path):
    db, context, _ = setup(tmp_path)
    for i in range(12):
        db.create_country(f"Country {i}", {"resources": {"money": 123456789}, "players": [], "modifiers": {}})
    def add_spirits(world):
        world["spirits"] = {f"spirit-{i}": {"id": f"spirit-{i}", "revision": 1, "country": "B",
            "name": f"Reference {i}", "description": "private description", "active": bool(i % 2),
            "modifiers": {"factory_production": 456789}} for i in range(10)}
    db.update(add_spirits)
    s = await open_decision(context, [])
    await new_predicate(context, "war")
    query = await click(context, ("field", ("country",)))
    values = context.user_data["admin_state"]["keyboard_tokens"][NAMESPACE]["values"]
    old = next(t for t, a in values.items() if a == ("value", ("country",), "acting"))
    page = next(a for a in values.values() if a[0] == "choices")
    query = await click(context, page)
    await route(context, "conditions:" + old)
    assert s["form"]["war"]["country"] == "acting"
    assert "123456789" not in str(query.edit_message_text.await_args)
    await click(context, ("form",))
    await click(context, ("form_back",))
    await click(context, ("discard_form",))
    await new_predicate(context, "spirit")
    first = await click(context, ("field", ("id",)))
    labels_before = [b.text for row in first.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row]
    db.update(lambda world: [spirit.update(active=not spirit["active"]) for spirit in world["spirits"].values()])
    await click(context, ("form",))
    second = await click(context, ("field", ("id",)))
    labels_after = [b.text for row in second.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row]
    assert labels_before == labels_after
    assert all(secret not in str(second.edit_message_text.await_args) for secret in ("456789", "private description", "●", "○"))
    page = next(a for a in context.user_data["admin_state"]["keyboard_tokens"][NAMESPACE]["values"].values() if a[0] == "choices")
    await click(context, page)
    await click(context, ("value", ("id",), "spirit-8"))
    await click(context, ("save_form",))
    assert s["items"] == [{"spirit": {"id": "spirit-8", "state": "active"}}]


async def test_guided_text_rechecks_authority_and_parent_validation_failure_keeps_workspace(tmp_path):
    _, context, _ = setup(tmp_path)
    await open_decision(context)
    await click(context, ("advanced",))
    context.application.bot_data["config"].admins = []
    message = await text(context, "money >= 5")
    assert message.reply_text.await_count == 1
    assert "admin_state" not in context.user_data
    context.application.bot_data["config"].admins = [100]
    await route(context, "campaign_modifiers:new")
    state = context.user_data["admin_state"]
    # The parent modifier is intentionally unfinished. Its original validator
    # must reject continuation while retaining both drafts and usable controls.
    await route(context, "campaign_modifiers:conditions")
    await click(context, ("open",))
    workspace = state["condition_editor"]
    await click(context, ("apply",))
    assert state["condition_editor"] is workspace
    assert context.user_data["awaiting_input"]["handler"] == "campaign_modifier_conditions"
    await click(context, ("open",))
    assert state["condition_editor"] is workspace


@pytest.mark.parametrize("kind", ["effect", "modifier", "trigger"])
async def test_each_saved_definition_revision_fences_callback_and_text_edits(tmp_path, kind):
    db, context, source = setup(tmp_path)
    state = context.user_data["admin_state"]
    if kind == "effect":
        saved = db.create_scheduled_effect({"name": "Saved", "scope": "country", "target_mode": "all",
            "target_countries": [], "enabled": True, "start_move": 1, "end_move": None, "every_moves": 1,
            "conditions": [], "resource_changes": {"money": 1}, "global_changes": {}})
        state.update(flow="campaign_effects", draft=deepcopy(saved), editing=True)
        await route(context, "campaign_effects:conditions")
        change = lambda: db.upsert_scheduled_effect(dict(saved, name="Revised"), expected_revision=saved["revision"])
    elif kind == "modifier":
        saved = db.create_campaign_modifier({"name": "Saved", "target_mode": "all", "target_countries": [],
            "enabled": True, "conditions": [], "modifier_key": "factory_production", "multiplier": 2})
        state.update(flow="campaign_modifiers", draft=deepcopy(saved), editing=True)
        await route(context, "campaign_modifiers:conditions")
        change = lambda: db.upsert_campaign_modifier(dict(saved, name="Revised"), expected_revision=saved["revision"])
    else:
        from bot.application.triggers import TriggerService
        service = TriggerService(db, config=context.application.bot_data["config"])
        saved = service.save(actor_user_id=100, candidate={"name": "Saved", "enabled": True,
            "source": {"kind": "decision_used", "country": "A", "decision_id": source["id"]},
            "delay_moves": 1, "conditions": [], "action": {"kind": "effects", "effects": [{"type": "add_resource", "target": "acting", "resource": "money", "value": 1}]}}, expected_revision=0).definition
        state.update(trigger_draft=deepcopy(saved), trigger_expected_revision=saved["revision"])
        await route(context, "triggers:input:conditions")
        change = lambda: service.save(actor_user_id=100, candidate=dict(saved, name="Revised"), expected_revision=saved["revision"])
    await click(context, ("open",))
    await click(context, ("advanced",))
    change()
    before, disk = db.snapshot(), db.path.read_bytes()
    msg = await text(context, "money >= 5")
    assert msg.reply_text.await_count == 1
    assert db.snapshot() == before and db.path.read_bytes() == disk
    result = await click(context, ("help",))
    assert result.answer.await_args.kwargs["show_alert"]


async def test_predicate_form_back_help_and_field_back_preserve_named_draft(tmp_path):
    _, context, _ = setup(tmp_path)
    s = await open_decision(context, [])
    await new_predicate(context, "compare")
    await click(context, ("field", ("left", "resource", "country")))
    await click(context, ("value", ("left", "resource", "country"), {"fixed": "B"}))
    draft = deepcopy(s["form"])
    await click(context, ("field", ("left",)))
    await click(context, ("operand", ("left",), "resource"))
    await click(context, ("form",))
    assert s["form"] == draft
    await click(context, ("help",))
    await click(context, ("resume",))
    assert s["form"] == draft
    await click(context, ("form_back",))
    assert s["form"] == draft and s["items"] == []
    await click(context, ("leave",))
    await click(context, ("open",))
    assert s["form"] == draft
    await click(context, ("form",))
    await click(context, ("field", ("right",)))
    await click(context, ("operand", ("right",), "number"))
    await click(context, ("input_back",))
    assert s["form"] == draft
    await click(context, ("save_form",))
    assert s["items"] == [draft]


async def test_removing_child_of_nested_not_removes_whole_chain(tmp_path):
    _, context, _ = setup(tmp_path)
    tree = {"all": [compare(right=1), {"not": {"not": {"not": compare(right=2)}}}, compare(right=3)]}
    s = await open_decision(context, [tree])
    for path in ((0,), (0, "all", 1), (0, "all", 1, "not"),
                 (0, "all", 1, "not", "not"), (0, "all", 1, "not", "not", "not")):
        await click(context, ("visit", path))
    await click(context, ("remove",))
    expected = [{"all": [compare(right=1), compare(right=3)]}]
    assert s["items"] == expected and s["path"] == (0,)
    await click(context, ("apply",))
    assert context.user_data["admin_state"]["pending_decision"]["conditions"] == expected


@pytest.mark.parametrize("kind", ["country", "spirit"])
async def test_removed_reference_cannot_be_selected_from_old_picker(tmp_path, kind):
    db, context, _ = setup(tmp_path)
    if kind == "spirit":
        from bot.application.spirits import SpiritService
        spirit = SpiritService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
            candidate={"country": "B", "name": "Gone", "description": "Manual", "active": True, "modifiers": {}}).spirit
    s = await open_decision(context, [])
    await new_predicate(context, "war" if kind == "country" else "spirit")
    path = ("country",) if kind == "country" else ("id",)
    await click(context, ("field", path))
    if kind == "country":
        action = ("value", path, {"fixed": "B"})
        db.update(lambda world: world["countries"].pop("B"))
    else:
        action = ("value", path, spirit["id"])
        db.update(lambda world: world["spirits"].pop(spirit["id"]))
    before, disk, form = db.snapshot(), db.path.read_bytes(), deepcopy(s["form"])
    rejected = await click(context, action)
    assert rejected.answer.await_args.kwargs["show_alert"]
    assert s["form"] == form and s["items"] == []
    assert db.snapshot() == before and db.path.read_bytes() == disk
