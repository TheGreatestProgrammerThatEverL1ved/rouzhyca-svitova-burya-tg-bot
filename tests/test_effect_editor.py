"""Ordered effect authoring through actual Admin callback/text routes, offline."""
from copy import deepcopy
import json

import pytest

from bot.application.spirits import SpiritService
from bot.database import Database
from bot.domain.effects import normalize_effects, apply_effects
from bot.domain.structured_conditions import EvaluationContext
from bot.telegram.effect_editor import NAMESPACE
from test_condition_editor import setup, route, text

pytestmark = [pytest.mark.anyio("asyncio"), pytest.mark.core]


def values(context, namespace=NAMESPACE):
    return context.user_data["admin_state"]["keyboard_tokens"][namespace]["values"]


async def click(context, action, namespace=NAMESPACE):
    token = next(t for t, value in values(context, namespace).items() if value == action)
    return await route(context, f"{'effects' if namespace == NAMESPACE else 'option_fields'}:{token}")


async def pick(context, action):
    while action not in values(context).values():
        pages = [v for v in values(context).values() if v[0] == "choices"]
        page = max(pages, key=lambda v: v[2])
        assert action in [a for _, a in page[1]]
        await click(context, page)
    return await click(context, action)


async def open_decision(context, effects=None):
    await route(context, "control_decisions:edit:1")
    state = context.user_data["admin_state"]
    if effects is not None:
        state["pending_decision"]["effects"] = deepcopy(effects)
    await route(context, "control_decisions:changes:exact")
    await click(context, ("open",))
    return state["effect_editor"]


async def create(context, operation):
    await click(context, ("kinds",))
    await pick(context, ("new", operation["type"]))
    for field, value in operation.items():
        if field == "type":
            continue
        await click(context, ("field", field))
        if field == "value" and type(value) is int:
            await text(context, str(value))
        else:
            await pick(context, ("value", field, value))
    await click(context, ("save_form",))


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_all_families_guided_advanced_execution_and_reload_parity(tmp_path, language, mode):
    db, context, _ = setup(tmp_path, language, mode)
    spirit = SpiritService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
        candidate={"country": "B", "name": "Reference", "description": "Narrative", "active": False, "modifiers": {}}).spirit
    operations = [
        {"type": "add_resource", "target": {"fixed": "B"}, "resource": "oil", "value": -2, "clamp_at_zero": False},
        {"type": "set_resource", "target": "acting", "resource": "money", "value": 0},
        {"type": "add_cap_exempt", "target": "acting", "resource": "divisions", "value": 2},
        {"type": "set_cap_exempt", "target": {"fixed": "B"}, "resource": "ships", "value": 0},
        {"type": "add_global", "name": "tension", "value": -1},
        {"type": "set_country_flag", "target": {"fixed": "B"}, "flag": "can_trade", "value": False},
        {"type": "activate_spirit", "spirit_id": spirit["id"]},
        {"type": "deactivate_spirit", "spirit_id": spirit["id"]},
    ]
    before, disk = db.snapshot(), db.path.read_bytes()
    s = await open_decision(context)
    for operation in operations:
        await create(context, operation)
    assert s["items"] == normalize_effects(operations)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    await click(context, ("inspect", 0))
    while any(a[0] == "inspect" and a[1] > 0 for a in values(context).values()):
        action = max((a for a in values(context).values() if a[0] == "inspect"), key=lambda a: a[1])
        if action[1] * 450 >= len(json.dumps(s['items'], ensure_ascii=False, indent=2)) - 450:
            await click(context, action)
            break
        await click(context, action)
    await click(context, ("open",))
    await click(context, ("apply",))
    pending = context.user_data["admin_state"]["pending_decision"]
    guided = deepcopy(pending)
    assert guided["effects"] == operations
    assert guided["resource_changes"] == {"money": -2} and guided["conditions"] == ["money >= 1"]
    # The old advanced field produces the same complete definition, including policy absence.
    await route(context, "control_decisions:changes:exact")
    await text(context, "effects:" + json.dumps(operations))
    assert pending == guided
    left, right = deepcopy(before), deepcopy(before)
    apply_effects(left, {"effects": guided["effects"]}, EvaluationContext(acting_country="A", evaluation_move=1))
    apply_effects(right, {"effects": operations}, EvaluationContext(acting_country="A", evaluation_move=1))
    assert left == right
    await route(context, "control_decisions:save")
    loaded = Database(path=db.path, remote_mirror=None, database_mode=mode)
    definition = loaded.list_control_decisions("A")[0]
    assert definition["effects"] == operations
    for key in ("resolutions", "trigger_occurrences", "event_facts", "decision_history"):
        assert loaded.snapshot().get(key) == before.get(key)


@pytest.mark.parametrize("policy", [None, False, True])
async def test_negative_policy_preserved_and_can_be_omitted(tmp_path, policy):
    db, context, _ = setup(tmp_path)
    operation = {"type": "add_resource", "target": "acting", "resource": "money", "value": -20}
    if policy is not None:
        operation["clamp_at_zero"] = policy
    s = await open_decision(context, [operation])
    await click(context, ("select", 0))
    await click(context, ("edit",))
    await click(context, ("save_form",))
    assert s["items"] == [operation]
    await click(context, ("select", 0))
    await click(context, ("edit",))
    await click(context, ("field", "clamp_at_zero"))
    await click(context, ("omit", "clamp_at_zero"))
    await click(context, ("save_form",))
    assert "clamp_at_zero" not in s["items"][0]
    await click(context, ("apply",))
    assert db.list_control_decisions("A")[0].get("effects", []) == []


async def test_explicit_order_edit_remove_and_execution(tmp_path):
    db, context, _ = setup(tmp_path)
    operations = [{"type": kind, "target": "acting", "resource": "money", "value": amount}
                  for kind, amount in (("add_resource", 3), ("set_resource", 10), ("add_resource", 2))]
    s = await open_decision(context, operations)
    await click(context, ("select", 2))
    await click(context, ("up",))
    assert s["items"] == [operations[0], operations[2], operations[1]]
    first, reordered = db.snapshot(), db.snapshot()
    apply_effects(first, {"effects": operations}, EvaluationContext(acting_country="A", evaluation_move=1))
    apply_effects(reordered, {"effects": s["items"]}, EvaluationContext(acting_country="A", evaluation_move=1))
    assert first["countries"]["A"]["resources"]["money"] == 12
    assert reordered["countries"]["A"]["resources"]["money"] == 10
    await click(context, ("select", 2))
    await click(context, ("down",))
    assert s["items"][-1] == operations[1]
    await click(context, ("select", 1))
    await click(context, ("remove",))
    assert s["items"] == [operations[0], operations[1]]
    await click(context, ("select", 1))
    await click(context, ("edit",))
    await click(context, ("field", "value"))
    await text(context, "0")
    await click(context, ("save_form",))
    assert s["items"][1]["value"] == 0


@pytest.mark.parametrize("entry", ["branch", "approval", "slots", "trigger", "trigger_option", "campaign", "global_campaign"])
async def test_entry_points_use_existing_continuations_and_advanced_parity(tmp_path, entry):
    db, context, source = setup(tmp_path)
    state = context.user_data["admin_state"]
    operation = {"type": "add_resource", "target": "acting", "resource": "money", "value": 0}
    if entry in {"branch", "approval", "slots"}:
        await route(context, "control_decisions:edit:1")
        pending = state["pending_decision"]
        if entry == "branch":
            await route(context, "control_decisions:branch:effects:one")
            target, field = pending["player_branch"]["options"][0], "effects"
        elif entry == "slots":
            pending["player_branch"] = None
            pending["target_slots"] = [{"kind": "country", "bindings": ["t1"], "min": 1, "max": 1, "allow_self": False}]
            await route(context, "control_decisions:slots:effects")
            target, field = pending, "resolution_effects"
        else:
            pending["approval_stages"] = [{"id": "first", "kind": "admin_approval", "accept_effects": [], "decline_effects": []}]
            await route(context, "control_decisions:approval:effects:first:decline")
            target, field = pending["approval_stages"][0], "decline_effects"
    elif entry in {"campaign", "global_campaign"}:
        await route(context, "campaign_effects:new")
        state["draft"].update(name="Scheduled", scope="global" if entry == "global_campaign" else "country",
                              target_mode=None if entry == "global_campaign" else "all")
        await route(context, "campaign_effects:changes")
        target, field = state["draft"], "effects"
        if entry == "global_campaign":
            operation = {"type": "add_global", "name": "tension", "value": 0}
    else:
        from bot.telegram.admin_triggers import _new_stage
        await route(context, "triggers:new")
        owner = state["trigger_draft"]
        owner.update(name="Trigger", source={"kind": "decision_used", "country": "A", "decision_id": source["id"]})
        if entry == "trigger_option":
            stage = _new_stage("choice", "A", context.application.bot_data["i18n"])
            owner["action"] = {"kind": "resolution", "title": {"en": "Choice", "uk": "Вибір"},
                               "description": {"en": "Manual", "uk": "Вручну"}, "stages": [stage]}
            state["trigger_option"] = (0, stage["options"][0]["id"])
            target = stage["options"][0]
        else:
            target = owner["action"]
        field = "effects"
        await route(context, "triggers:input:" + ("option_effects" if entry == "trigger_option" else "effects"))
    parent = state["pending_decision"] if entry in {"branch", "approval", "slots"} else state["draft"] if "campaign" in entry else state["trigger_draft"]
    if entry in {"branch", "approval", "slots"}:
        prompt = {"branch": "control_decisions:branch:effects:one", "approval": "control_decisions:approval:effects:first:decline", "slots": "control_decisions:slots:effects"}[entry]
    elif "campaign" in entry:
        prompt = "campaign_effects:changes"
    else:
        prompt = "triggers:input:" + ("option_effects" if entry == "trigger_option" else "effects")
    before, disk = db.snapshot(), db.path.read_bytes()
    await click(context, ("open",))
    await create(context, operation)
    await click(context, ("apply",))
    # Approval continuation deliberately replaces its nested stage copy.
    if entry == "approval":
        target = pending["approval_stages"][0]
    assert target[field] == [operation]
    assert "effect_editor" not in state
    guided = deepcopy(parent)
    await route(context, prompt)
    await text(context, "effects:" + json.dumps([operation]))
    assert parent == guided
    assert db.snapshot() == before and db.path.read_bytes() == disk


async def test_bindings_preserve_identity_and_delayed_restrictions(tmp_path):
    _, context, _ = setup(tmp_path)
    s = await open_decision(context)
    await click(context, ("kinds",))
    await pick(context, ("new", "add_resource"))
    for field, name in (("target", "ally"), ("resource", "chosen")):
        await click(context, ("field", field))
        await pick(context, ("text", field, "binding"))
        await text(context, name)
    await click(context, ("save_form",))
    assert s["items"][0]["target"] == {"binding": "ally"}
    assert s["items"][0]["resource"] == {"binding": "chosen"}
    await click(context, ("cancel",))
    state = context.user_data["admin_state"]
    state["pending_decision"]["target_slots"] = [{"kind": "country", "bindings": ["t1"], "min": 1, "max": 1, "allow_self": False}]
    await route(context, "control_decisions:branch:effects:one")
    await click(context, ("open",))
    await create(context, {"type": "set_resource", "target": {"binding": "t1"}, "resource": "money", "value": 0})
    await click(context, ("select", 0))
    await click(context, ("edit",))
    await click(context, ("field", "resource"))
    choices = next((a[1] for a in values(context).values() if a[0] == "choices"), list(values(context).values()))
    assert 'binding' not in str(choices)
    await click(context, ("form",))
    await click(context, ("save_form",))
    await click(context, ("apply",))
    assert state["pending_decision"]["player_branch"]["options"][0]["effects"][0]["target"] == {"binding": "t1"}


async def test_invalid_input_duplicate_assignment_and_draft_help_back_cancel(tmp_path):
    _, context, _ = setup(tmp_path)
    s = await open_decision(context)
    await click(context, ("kinds",))
    await pick(context, ("new", "set_cap_exempt"))
    await click(context, ("field", "value"))
    for invalid in ("", "1.5", "false", "-1"):
        msg = await text(context, invalid)
        assert msg.reply_text.await_count == 1 and s["form"]["value"] == 0
    await click(context, ("help",))
    await click(context, ("resume",))
    assert context.user_data["awaiting_input"]["handler"] == "guided_effect"
    await text(context, "3")
    await click(context, ("open",))
    await click(context, ("leave",))
    await click(context, ("open",))
    await click(context, ("form",))
    assert s["form"]["value"] == 3
    await click(context, ("save_form",))
    await create(context, {"type": "set_resource", "target": "acting", "resource": "money", "value": 1})
    before = deepcopy(s["items"])
    await click(context, ("kinds",))
    await pick(context, ("new", "set_resource"))
    result = await click(context, ("save_form",))
    assert result.answer.await_count == 1 and s["items"] == before
    await click(context, ("open",))
    await click(context, ("cancel",))
    assert context.user_data["admin_state"]["effect_editor"]["items"] == []


@pytest.mark.parametrize("reason", ["owner", "content", "revision", "database", "authority", "other_field", "old_token"])
async def test_stale_callbacks_and_text_do_not_mutate(tmp_path, reason):
    db, context, saved = setup(tmp_path)
    s = await open_decision(context)
    token = next(t for t, a in values(context).items() if a == ("kinds",))
    state = context.user_data["admin_state"]
    actor = 100
    if reason == "owner":
        state["pending_decision"] = deepcopy(state["pending_decision"])
    elif reason == "content":
        state["pending_decision"]["name"] = "Changed"
    elif reason == "revision":
        db.upsert_control_decision("A", dict(saved, name="Changed"), expected_revision=saved["revision"])
    elif reason == "database":
        context.application.bot_data["db"] = Database(path=tmp_path / "other.json", remote_mirror=None)
    elif reason == "authority":
        actor = 999
    elif reason == "other_field":
        await route(context, "control_decisions:field:name")
    else:
        await click(context, ("inspect", 0))
    before, disk = db.snapshot(), db.path.read_bytes()
    query = await route(context, f"effects:{token}", actor)
    assert query.answer.await_count or query.edit_message_text.await_count
    assert s["items"] == [] and db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("kind", ["branch", "trigger"])
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_optional_option_fields_order_labels_and_immutable_records(tmp_path, kind, language, mode):
    db, context, source = setup(tmp_path, language, mode)
    state = context.user_data["admin_state"]
    if kind == "branch":
        await route(context, "control_decisions:edit:1")
        owner = state["pending_decision"]
        options = owner["player_branch"]["options"]
        destination = "control_decisions:branch:list"
    else:
        from bot.telegram.admin_triggers import _new_stage
        await route(context, "triggers:new")
        owner = state["trigger_draft"]
        owner.update(name="Trigger", source={"kind": "decision_used", "country": "A", "decision_id": source["id"]})
        stage = _new_stage("choice", "A", context.application.bot_data["i18n"])
        owner["action"] = {"kind": "resolution", "title": {"en": "Choice", "uk": "Вибір"}, "description": {"en": "Manual", "uk": "Вручну"}, "stages": [stage]}
        options = stage["options"]
        destination = f"triggers:option:0:{options[0]['id']}"
    options[0]["conditions"] = ["money >= 3"]
    options[0]["effects"] = [{"type": "add_resource", "target": "acting", "resource": "money", "value": -3, "clamp_at_zero": False}]
    first = deepcopy(options[0])
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(context, destination)
    await click(context, ("down", first["id"]), "option_fields")
    assert options[1] == first
    await click(context, ("omit_conditions", first["id"]), "option_fields")
    assert options[1] == {k: v for k, v in first.items() if k != "conditions"}
    if kind == "branch":
        await click(context, ("label", first["id"]), "option_fields")
        msg = await text(context, "missing Ukrainian")
        assert msg.reply_text.await_count == 1
        await text(context, "New | Нове")
        assert options[1]["label"] == {"en": "New", "uk": "Нове"}
        assert options[1]["effects"] == first["effects"] and options[1]["id"] == first["id"]
        await click(context, ("effects", first["id"]), "option_fields")
        assert state["input_cancel_callback"] == "admin:control_decisions:discard"
        await click(context, ("open",))
        await click(context, ("apply",))
        assert options[1]["effects"] == first["effects"]
        await route(context, "control_decisions:save")
        loaded = Database(path=db.path, remote_mirror=None).list_control_decisions("A")[0]["player_branch"]["options"]
    else:
        await route(context, "triggers:save")
        loaded = next(iter(Database(path=db.path, remote_mirror=None).snapshot()["trigger_definitions"].values()))["action"]["stages"][0]["options"]
    assert loaded == options
    for key in ("resolutions", "trigger_occurrences", "decision_history", "event_facts"):
        assert db.snapshot().get(key) == before.get(key)


@pytest.mark.parametrize("origin,target", [("normal", "testing"), ("testing", "showcase"), ("showcase", "normal")])
async def test_runtime_switch_return_invalidates_effect_callbacks_and_text(tmp_path, origin, target):
    from datetime import datetime, timedelta, timezone
    from test_test_mode import _environment, _query, _route
    manager, app, contexts = _environment(tmp_path)
    context = contexts[91]
    if origin != "normal":
        manager.switch(app, mode=origin, actor_user_id=91)
    query = _query(date=datetime.now(timezone.utc) + timedelta(seconds=10))
    await _route(context, query, "admin:campaign_effects:new")
    context.user_data["admin_state"]["draft"].update(name="Draft", scope="country", target_mode="all")
    await _route(context, query, "admin:campaign_effects:changes")
    async def invoke(action):
        token = next(t for t, a in values(context).items() if a == action)
        await _route(context, query, f"admin:effects:{token}")
        return token
    opening = await invoke(("open",))
    await invoke(("kinds",))
    await invoke(("new", "add_resource"))
    old = await invoke(("field", "value"))
    manager.switch(app, mode=target, actor_user_id=91)
    assert "awaiting_input" not in context.user_data and "admin_state" not in context.user_data
    snapshots = [(db, db.snapshot(), db.path.read_bytes()) for db in (manager.normal, manager.testing, manager.showcase) if db]
    await _route(context, query, f"admin:effects:{old}")
    for db, snapshot, disk in snapshots:
        assert db.snapshot() == snapshot and db.path.read_bytes() == disk
    manager.switch(app, mode=origin, actor_user_id=91)
    before, disk = manager.active.snapshot(), manager.active.path.read_bytes()
    await _route(context, query, f"admin:effects:{opening}")
    assert manager.active.snapshot() == before and manager.active.path.read_bytes() == disk
    assert "effect_editor" not in context.user_data.get("admin_state", {})


@pytest.mark.parametrize("kind", ["decision", "campaign", "trigger"])
async def test_saved_revision_rejects_guided_text_and_final_save(tmp_path, kind):
    from bot.application.triggers import TriggerService
    db, context, source = setup(tmp_path)
    state = context.user_data["admin_state"]
    op = {"type": "add_resource", "target": "acting", "resource": "money", "value": 1}
    if kind == "decision":
        await open_decision(context, [op])
        save = "control_decisions:save"
        change = lambda: db.upsert_control_decision("A", dict(source, name="Other Admin"), expected_revision=source["revision"])
    elif kind == "campaign":
        saved = db.create_scheduled_effect({"name": "Saved", "scope": "country", "target_mode": "all",
            "target_countries": [], "enabled": True, "start_move": 1, "end_move": None, "every_moves": 1,
            "conditions": [], "resource_changes": {"money": 1}, "global_changes": {}, "effects": [op]})
        state.update(flow="campaign_effects", draft=deepcopy(saved), editing=True)
        await route(context, "campaign_effects:changes")
        await click(context, ("open",))
        save = "campaign_effects:preview:save"
        change = lambda: db.upsert_scheduled_effect(dict(saved, name="Other Admin"), expected_revision=saved["revision"])
    else:
        service = TriggerService(db, config=context.application.bot_data["config"])
        saved = service.save(actor_user_id=100, candidate={"name": "Saved", "enabled": True,
            "source": {"kind": "decision_used", "country": "A", "decision_id": source["id"]},
            "delay_moves": 1, "conditions": [], "action": {"kind": "effects", "effects": [op]}}, expected_revision=0).definition
        state.update(trigger_draft=deepcopy(saved), trigger_expected_revision=saved["revision"])
        await route(context, "triggers:input:effects")
        await click(context, ("open",))
        save = "triggers:save"
        change = lambda: service.save(actor_user_id=100, candidate=dict(saved, name="Other Admin"), expected_revision=saved["revision"])
    await click(context, ("select", 0))
    await click(context, ("edit",))
    await click(context, ("field", "value"))
    change()
    before, disk = db.snapshot(), db.path.read_bytes()
    s = state["effect_editor"]
    message = await text(context, "9")
    assert message.reply_text.await_count == 1 and s["form"]["value"] == 1
    # A stale guided workspace and the unchanged owning editor both reject the save.
    query = await route(context, save)
    assert query.answer.await_count == 1
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("reason", ["draft", "revision", "database", "authority", "old_token"])
async def test_option_controls_reject_stale_state(tmp_path, reason):
    db, context, saved = setup(tmp_path)
    await route(context, "control_decisions:edit:1")
    await route(context, "control_decisions:branch:list")
    state = context.user_data["admin_state"]
    options = state["pending_decision"]["player_branch"]["options"]
    original = deepcopy(options)
    token = next(t for t, a in values(context, "option_fields").items() if a == ("down", "one"))
    actor = 100
    if reason == "draft":
        state["pending_decision"]["name"] = "New draft"
    elif reason == "revision":
        db.upsert_control_decision("A", dict(saved, name="New saved"), expected_revision=saved["revision"])
    elif reason == "database":
        context.application.bot_data["db"] = Database(path=tmp_path / "other.json", remote_mirror=None)
    elif reason == "authority":
        actor = 999
    else:
        await route(context, "control_decisions:edit_menu")
    before, disk = db.snapshot(), db.path.read_bytes()
    query = await route(context, f"option_fields:{token}", actor)
    assert query.answer.await_count or query.edit_message_text.await_count
    assert options == original and db.snapshot() == before and db.path.read_bytes() == disk


async def test_stale_spirit_selection_limits_and_parent_rejection_keep_draft(tmp_path):
    db, context, _ = setup(tmp_path)
    spirit = SpiritService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
        candidate={"country": "B", "name": "Reference", "description": "Manual", "active": True, "modifiers": {}}).spirit
    s = await open_decision(context)
    await click(context, ("kinds",))
    await pick(context, ("new", "activate_spirit"))
    await click(context, ("field", "spirit_id"))
    db.update(lambda world: world["spirits"].pop(spirit["id"]))
    query = await click(context, ("value", "spirit_id", spirit["id"]))
    assert query.answer.await_count == 1 and s["items"] == []
    await route(context, "control_decisions:branch:effects:one")
    await click(context, ("open",))
    op = {"type": "add_resource", "target": "acting", "resource": "money", "value": 1}
    for _ in range(8):
        await create(context, op)
    s = context.user_data["admin_state"]["effect_editor"]
    await create(context, op)
    assert len(s["items"]) == 8 and s["form"] == op
    await route(context, "campaign_effects:new")
    await route(context, "campaign_effects:changes")
    await click(context, ("open",))
    await create(context, op)
    workspace = context.user_data["admin_state"]["effect_editor"]
    # The unfinished schedule is rejected by the existing parent validator.
    await click(context, ("apply",))
    assert context.user_data["admin_state"]["effect_editor"] is workspace
    assert context.user_data["awaiting_input"]["handler"] == "campaign_effect_changes"
    await click(context, ("open",))
    assert workspace["items"] == [op]


async def test_large_effect_inspection_and_parent_continuation_pages_are_complete(tmp_path):
    from html import unescape
    _, context, _ = setup(tmp_path)
    operations = [{"type": "add_resource", "target": {"fixed": "<&😀" * 60}, "resource": "money", "value": i} for i in range(30)]
    s = await open_decision(context, operations)
    page = await click(context, ("inspect", 0))
    raw = json.dumps(operations, ensure_ascii=False, indent=2)
    collected = []
    index = 0
    while True:
        rendered = page.edit_message_text.await_args.args[0]
        assert len(rendered.encode("utf-16-le")) // 2 <= 4096
        collected.append(unescape(rendered.removeprefix("<pre>").removesuffix("</pre>")))
        index += 1
        if ("inspect", index) not in values(context).values():
            break
        page = await click(context, ("inspect", index))
    assert ''.join(collected) == raw
    await click(context, ("open",))
    await click(context, ("apply",))
    assert context.user_data["admin_state"]["pending_decision"]["effects"] == operations
    for call in context.bot.edit_message_text.await_args_list:
        assert len(call.kwargs["text"].encode("utf-16-le")) // 2 <= 4096
    assert s["items"] == operations


@pytest.mark.parametrize("accepted", [False, True])
async def test_definition_authoring_preserves_real_pending_and_accepted_snapshots(tmp_path, accepted):
    from bot.application import DecisionWarService, MoveService
    from bot.application.resolutions import ResolutionService
    db, context, _ = setup(tmp_path)
    db.register_player(101)
    db.add_player_country(101, "A")
    DecisionWarService(db).select_decision(country="A", number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    resolution = next(iter(db.snapshot()["resolutions"].values()))
    if accepted:
        result = ResolutionService(db, config=context.application.bot_data["config"]).respond(
            resolution_id=resolution["id"], expected_revision=resolution["revision"],
            stage_id=resolution["stages"][0]["id"], expected_stage_revision=resolution["stage_revision"],
            option_id="one", actor_user_id=101)
        assert result.status == "resolved"
    before = db.snapshot()
    assert before["resolutions"] and before["control_decision_history"]
    await route(context, "control_decisions:edit:1")
    await route(context, "control_decisions:branch:list")
    await click(context, ("down", "one"), "option_fields")
    await click(context, ("label", "one"), "option_fields")
    await text(context, "Future | Майбутнє")
    await click(context, ("effects", "one"), "option_fields")
    await click(context, ("open",))
    await create(context, {"type": "set_resource", "target": "acting", "resource": "money", "value": 0})
    await click(context, ("apply",))
    await route(context, "control_decisions:save")
    loaded = Database(path=db.path, remote_mirror=None).snapshot()
    assert loaded["control_decisions"] != before["control_decisions"]
    for key in ("resolutions", "control_decision_history", "control_decision_choices", "event_facts", "trigger_occurrences"):
        assert loaded[key] == before[key]


async def test_reference_selectors_paginate_without_exposing_private_values(tmp_path):
    db, context, _ = setup(tmp_path)
    # Large country/resource/Spirit collections require actual page navigation.
    for i in range(9):
        db.create_country(f"Long Country {i}", {"resources": {"money": 87654321}, "extra_resources": {f"extra{i}": 7654321}, "players": [], "modifiers": {}})
        SpiritService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
            candidate={"country": f"Long Country {i}", "name": f"Spirit {i}", "description": "PRIVATE DESCRIPTION", "active": bool(i % 2), "modifiers": {}})
    s = await open_decision(context)
    await click(context, ("kinds",))
    await pick(context, ("new", "add_resource"))
    await click(context, ("field", "target"))
    await pick(context, ("value", "target", {"fixed": "Long Country 8"}))
    await click(context, ("field", "resource"))
    await pick(context, ("value", "resource", "extra8"))
    await click(context, ("save_form",))
    assert s["items"][0]["target"] == {"fixed": "Long Country 8"}
    assert s["items"][0]["resource"] == "extra8"
    await click(context, ("kinds",))
    await pick(context, ("new", "deactivate_spirit"))
    query = await click(context, ("field", "spirit_id"))
    pages = next(a[1] for a in values(context).values() if a[0] == "choices")
    spirit_id = pages[-1][1][2]
    await pick(context, ("value", "spirit_id", spirit_id))
    await click(context, ("save_form",))
    assert s["items"][-1]["spirit_id"] == spirit_id
    for secret in ("87654321", "7654321", "PRIVATE DESCRIPTION"):
        assert secret not in str(query.edit_message_text.await_args)


async def test_pending_form_survives_reorder_and_requires_explicit_completion(tmp_path):
    _, context, _ = setup(tmp_path)
    ops = [{"type": "add_resource", "target": "acting", "resource": "money", "value": i} for i in (1, 2)]
    s = await open_decision(context, ops)
    await click(context, ("select", 0))
    await click(context, ("edit",))
    await click(context, ("field", "value"))
    await text(context, "7")
    await click(context, ("open",))
    query = await click(context, ("apply",))
    assert query.answer.await_count == 1 and s["form"]["value"] == 7
    await click(context, ("kinds",))
    query = await pick(context, ("new", "add_resource"))
    assert query.answer.await_count == 1 and s["form"]["value"] == 7
    await click(context, ("open",))
    await click(context, ("select", 0))
    await click(context, ("down",))
    assert s["form_index"] == 1 and s["items"] == ops[::-1]
    await click(context, ("form",))
    await click(context, ("save_form",))
    assert [o["value"] for o in s["items"]] == [2, 7]


@pytest.mark.parametrize("change", ["revision", "owner", "database"])
async def test_label_only_text_rechecks_parent_identity_and_revision(tmp_path, change):
    db, context, saved = setup(tmp_path)
    await route(context, "control_decisions:edit:1")
    await route(context, "control_decisions:branch:list")
    await click(context, ("label", "one"), "option_fields")
    state = context.user_data["admin_state"]
    if change == "revision":
        db.upsert_control_decision("A", dict(saved, name="Another Admin"), expected_revision=saved["revision"])
    elif change == "owner":
        state["pending_decision"] = deepcopy(state["pending_decision"])
    else:
        context.application.bot_data["db"] = Database(path=tmp_path / "other.json", remote_mirror=None)
    before = deepcopy(state["pending_decision"])
    message = await text(context, "Changed | Змінено")
    assert message.reply_text.await_count == 1 and state["pending_decision"] == before


async def test_direct_trigger_uses_existing_unbound_branch_effect_schema(tmp_path):
    _, context, _ = setup(tmp_path)
    await route(context, "triggers:new")
    await route(context, "triggers:input:effects")
    await click(context, ("open",))
    await click(context, ("kinds",))
    await pick(context, ("new", "add_resource"))
    for field in ("target", "resource"):
        await click(context, ("field", field))
        actions = list(values(context).values())
        all_choices = next((a[1] for a in actions if a[0] == "choices"), [(None, a) for a in actions])
        assert "binding" not in str(all_choices)
        await click(context, ("form",))
    await click(context, ("save_form",))
    assert context.user_data["admin_state"]["effect_editor"]["items"][0]["target"] == "acting"
