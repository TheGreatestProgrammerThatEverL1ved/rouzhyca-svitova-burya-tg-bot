"""G17b labels and read-only binding previews through offline routed editors."""
from copy import deepcopy

import pytest

from bot.database import Database
from bot.domain.target_slots import (normalize_target_slots, selected_effects,
                                      validate_selected_countries, validate_slot_effects)
from bot.telegram.target_presentation import binding_labels, bound_preview, guidance
from bot.telegram.target_role_editor import NAMESPACE
from test_condition_editor import setup as base_setup, route, text
from telegram_html_assertions import assert_telegram_html
from test_decision_target_slots import (_world, _slot, _effect, _consume, _bind, _respond,
                                        _context, _route, _buttons)

pytestmark = [pytest.mark.anyio("asyncio"), pytest.mark.core]


def setup(tmp_path, language="en", mode="normal"):
    db, context, saved = base_setup(tmp_path, language, mode)
    db.register_player(100)
    db.set_player_language(100, language)
    return db, context, saved


def state(context):
    return context.user_data["admin_state"]


def values(context):
    return state(context)["keyboard_tokens"][NAMESPACE]["values"]


async def click(context, action, actor=100):
    token = next(t for t, value in values(context).items() if value == action)
    return await route(context, f"target_roles:{token}", actor=actor)


async def open_roles(context, kind):
    if kind == "decision":
        await route(context, "control_decisions:edit:1")
        await route(context, "control_decisions:slots:add:3")
        await route(context, "control_decisions:slots:min:0:1")
        await route(context, "control_decisions:slots:self:0")
        owner = state(context)["pending_decision"]
        owner["player_branch"]["options"][0]["effects"] = [_effect("money", 3, {"binding": "t1"}),
            _effect("money", -2, {"binding": "t2"})]
        await route(context, "control_decisions:slots:list")
    else:
        await route(context, "triggers:new")
        owner = state(context)["trigger_draft"]
        owner.pop("delay_moves", None)
        owner.update(name="Target Trigger", source={"kind": "opening_move", "country": "A", "move": 4})
        owner["action"] = {"kind": "resolution", "title": {"en": "Choice", "uk": "Вибір"},
            "description": {"en": "Manual", "uk": "Вручну"}, "stages": [
                {"id": "one", "kind": "choice", "scope": {"kind": "country", "country": "A"},
                 "options": [{"id": "one", "label": {"en": "One", "uk": "Один"}, "result": "success",
                              "effects": [_effect("money", 3, {"binding": "t1"}),
                                          _effect("money", -2, {"binding": "t2"})]}]}]}
        await route(context, "triggers:slots:add:3")
        await route(context, "triggers:slots:min:0:1")
        await route(context, "triggers:slots:self:0")
    await click(context, ("open", 0))
    return owner


def target(owner, kind):
    return owner["action"] if kind == "trigger" else owner


async def label(context, binding, language, value):
    await click(context, ("field", binding, language))
    return await text(context, value)


@pytest.mark.parametrize("kind", ["decision", "trigger"])
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_labels_create_rename_remove_help_preview_save_reload(tmp_path, kind, language, mode):
    db, context, _ = setup(tmp_path, language, mode)
    before, disk = db.snapshot(), db.path.read_bytes()
    owner = await open_roles(context, kind)
    original = deepcopy(owner)
    await label(context, "t1", "en", "Recipient <&>")
    await click(context, ("field", "t1", "uk"))
    await click(context, ("help",))
    assert context.user_data["awaiting_input"]["handler"] == "target_role_label"
    await click(context, ("resume",))
    await text(context, "Отримувач")
    await label(context, "t2", "en", "Optional ally")
    await label(context, "t2", "uk", "Необов’язковий союзник")
    await label(context, "t1", "en", "Renamed recipient")
    await label(context, "t2", "en", "-")
    assert owner == original
    form = deepcopy(state(context)[NAMESPACE]["form"])
    query = await click(context, ("preview", 0))
    preview = query.edit_message_text.await_args.args[0]
    assert "t1" in preview and "t2" in preview and "3" in preview and "-2" in preview
    assert state(context)["translator"]("target_roles", "optional") in preview
    assert db.snapshot() == before and db.path.read_bytes() == disk
    await click(context, ("open", 0))
    await click(context, ("leave",))
    await click(context, ("open", 0))
    assert state(context)[NAMESPACE]["form"] == form
    await click(context, ("apply",))
    slots = target(owner, kind)["target_slots"]
    assert slots[0]["bindings"] == ["t1", "t2", "t3"]
    assert slots[0]["labels"] == {"t1": {"en": "Renamed recipient", "uk": "Отримувач"},
                                  "t2": {"uk": "Необов’язковий союзник"}}
    tr = state(context)["translator"]
    assert binding_labels(slots, tr)["t1"] == ("Отримувач" if language == "uk" else "Renamed recipient")
    assert binding_labels(slots, tr)["t2"] == ("Необов’язковий союзник" if language == "uk" else tr("target_roles", "fallback", slot=1, number=2))
    await route(context, "triggers:save" if kind == "trigger" else "control_decisions:save")
    loaded = Database(path=db.path, remote_mirror=None, database_mode=mode)
    saved = (next(iter(loaded.snapshot()["trigger_definitions"].values())) if kind == "trigger"
             else loaded.list_control_decisions("A")[0])
    assert target(saved, kind)["target_slots"] == slots
    assert saved["id"] == owner.get("id", saved["id"])
    # Reopen an already persisted definition and remove the remaining translation.
    await route(context, "triggers:edit" if kind == "trigger" else "control_decisions:edit:1")
    await route(context, "triggers:slots" if kind == "trigger" else "control_decisions:slots:list")
    await click(context, ("open", 0))
    await label(context, "t2", "uk", "-")
    await click(context, ("apply",))
    await route(context, "triggers:save" if kind == "trigger" else "control_decisions:save")
    reloaded = Database(path=db.path, remote_mirror=None, database_mode=mode)
    updated = (next(iter(reloaded.snapshot()["trigger_definitions"].values())) if kind == "trigger"
               else reloaded.list_control_decisions("A")[0])
    assert "t2" not in target(updated, kind)["target_slots"][0]["labels"]
    assert updated["id"] == saved["id"] and updated["revision"] == saved["revision"] + 1
    assert reloaded.snapshot()["resolutions"] == before["resolutions"]
    assert reloaded.snapshot()["event_facts"] == before["event_facts"]


@pytest.mark.parametrize("bad", ["", "a" * 81, "one\ntwo", "one\ttwo"])
async def test_invalid_label_retries_preserve_form_and_storage(tmp_path, bad):
    db, context, _ = setup(tmp_path)
    await open_roles(context, "decision")
    before, disk = db.snapshot(), db.path.read_bytes()
    form = deepcopy(state(context)[NAMESPACE]["form"])
    message = await label(context, "t1", "en", bad)
    assert message.reply_text.await_args.args[0] == state(context)["translator"]("target_roles", "invalid")
    assert state(context)[NAMESPACE]["form"] == form
    assert context.user_data["awaiting_input"]["handler"] == "target_role_label"
    assert db.snapshot() == before and db.path.read_bytes() == disk
    await text(context, "Valid")
    assert state(context)[NAMESPACE]["form"][0]["labels"]["t1"] == {"en": "Valid"}


@pytest.mark.parametrize("kind", ["decision", "trigger"])
async def test_cancel_discards_only_label_form_and_back_keeps_parent(tmp_path, kind):
    db, context, _ = setup(tmp_path)
    owner = await open_roles(context, kind)
    before = deepcopy(owner)
    await label(context, "t1", "en", "Do not apply")
    await click(context, ("cancel",))
    await click(context, ("open", 0))
    assert state(context)[NAMESPACE]["form"] == target(owner, kind)["target_slots"]
    assert owner == before


@pytest.mark.parametrize("kind", ["decision", "trigger"])
@pytest.mark.parametrize("change", ["replace", "content", "revision", "db", "permission", "exit", "input"])
async def test_stale_forms_and_permissions_reject_callback_and_text(tmp_path, kind, change):
    db, context, _ = setup(tmp_path)
    owner = await open_roles(context, kind)
    if kind == "trigger":
        await click(context, ("apply",))
        await route(context, "triggers:save")
        await route(context, "triggers:edit")
        await route(context, "triggers:slots")
        await click(context, ("open", 0))
        owner = state(context)["trigger_draft"]
    await click(context, ("field", "t1", "en"))
    old = next(iter(values(context)))
    if change == "replace":
        state(context)["trigger_draft" if kind == "trigger" else "pending_decision"] = deepcopy(owner)
    elif change == "content":
        owner["name"] += "changed"
    elif change == "revision":
        if kind == "decision":
            db.upsert_control_decision("A", {**db.list_control_decisions("A")[0], "description": "external"})
        else:
            from bot.application.triggers import TriggerService
            TriggerService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
                candidate={**owner, "name": "External"}, expected_revision=owner["revision"])
    elif change == "db":
        context.application.bot_data["db"] = Database(path=tmp_path / "other.json", remote_mirror=None)
    elif change == "permission":
        context.application.bot_data["config"].admins = []
    elif change == "exit":
        await route(context, "triggers:editor" if kind == "trigger" else "control_decisions:edit_menu")
    else:
        context.user_data["awaiting_input"] = {"flow": "admin", "handler": "different"}
    before, disk = db.snapshot(), db.path.read_bytes()
    form = deepcopy(state(context)[NAMESPACE]["form"])
    if change != "input":
        await route(context, f"target_roles:{old}")
        await text(context, "Unexpected")
    else:
        from bot.telegram.target_role_editor import apply_input
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        await apply_input(context, db, "Unexpected", SimpleNamespace(reply_text=AsyncMock()))
    assert db.snapshot() == before and db.path.read_bytes() == disk
    if NAMESPACE in context.user_data.get("admin_state", {}):
        assert state(context)[NAMESPACE]["form"] == form


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("count,minimum,self_allowed", [(1, 1, True), (2, 2, False), (3, 1, False)])
async def test_preview_matches_authoritative_selection_and_guidance(tmp_path, language, count, minimum, self_allowed):
    db, context, _ = setup(tmp_path, language)
    from bot.telegram.common import get_translator
    tr = get_translator(context, 100)
    slot = _slot(*[f"t{i+1}" for i in range(count)], minimum=minimum, allow_self=self_allowed)
    slot["labels"] = {"t1": {"en": "Recipient <&>", "uk": "Отримувач <&>"}}
    slots = normalize_target_slots([slot])
    effects = [_effect("money", i+1, {"binding": name}) for i, name in enumerate(slot["bindings"])]
    effects += [{"type": op, "target": {"binding": "t1"}, "resource": "divisions", "value": 4}
                for op in ("set_resource", "add_cap_exempt", "set_cap_exempt")]
    effects += [{"type": "set_country_flag", "target": {"binding": "t1"}, "flag": "can_trade", "value": False}]
    validate_slot_effects(slots, [effects])
    before, disk = db.snapshot(), db.path.read_bytes()
    for selected_count in range(count + 1):
        bindings = {name: f"Country{i}" for i, name in enumerate(slot["bindings"][:selected_count])}
        preview = bound_preview(effects, slots, tr, bindings=bindings)
        selected = selected_effects(effects, slots, bindings)
        assert preview.count(tr("target_roles", "skipped")) == len(effects) - len(selected)
        for name in slot["bindings"]:
            assert f"[{name}]" in preview
        assert "&lt;&amp;&gt;" in preview
        assert ("Отримувач" if language == "uk" else "Recipient") in preview
    assert str(minimum) in guidance(slot, tr) and str(count) in guidance(slot, tr)
    countries = {"A": {}, "B": {}, "C": {}}
    complete = dict(zip(slot["bindings"], ["A", "B", "C"]))
    issues = validate_selected_countries(slots, complete, "A", countries, complete=True)
    assert ("self target is not allowed" in issues) == (not self_allowed)
    if count > 1:
        duplicate = dict.fromkeys(slot["bindings"], "B")
        assert "duplicate countries in distinct target slot" in validate_selected_countries(slots, duplicate, "A", countries, complete=True)
    assert bool(validate_selected_countries(slots, {}, "A", countries, complete=True))
    assert db.snapshot() == before and db.path.read_bytes() == disk


async def test_legacy_definitions_unchanged_and_metadata_validation(tmp_path):
    db, context, _ = setup(tmp_path)
    legacy = [_slot("t1", "t2", minimum=1)]
    assert normalize_target_slots(legacy) == legacy
    saved = db.upsert_control_decision("A", {"number": 2, "name": "Old JSON", "target_slots": legacy})
    assert Database(path=db.path, remote_mirror=None).list_control_decisions("A")[1] == saved
    assert "labels" not in saved["target_slots"][0]
    for labels in (None, [], {"unknown": {"en": "Wrong"}}, {"t1": "Text"},
                   {"t1": {"fr": "No"}}, {"t1": {"en": ""}}, {"t1": {"en": 3}}):
        with pytest.raises(ValueError):
            normalize_target_slots([{**legacy[0], "labels": labels}])


@pytest.mark.parametrize("accepted", [False, True])
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_definition_renames_preserve_actual_pending_accepted_and_player_views(tmp_path, accepted, language):
    from bot.application.resolutions import ResolutionService
    db, config = _world(tmp_path)
    slot = _slot("t1", "t2", minimum=1, allow_self=False)
    slot["labels"] = {"t1": {"en": "Recipient", "uk": "Отримувач"},
                      "t2": {"en": "Optional ally", "uk": "Необов’язковий союзник"}}
    record = _consume(db, "Bulgaria", slots=[slot], effects=[_effect("money", 5, {"binding": "t1"}),
                                                          _effect("money", 10, {"binding": "t2"})])
    service = ResolutionService(db, config=config)
    selected = _bind(service, record, 11, "t1", "France").resolution
    if accepted:
        assert _respond(service, selected).status == "resolved"
    before = deepcopy(db.snapshot()["resolutions"])
    definition = db.list_control_decisions("Bulgaria")[0]
    definition["target_slots"][0]["labels"]["t1"] = {"en": "Changed", "uk": "Змінено"}
    db.upsert_control_decision("Bulgaria", definition, expected_revision=definition["revision"])
    assert db.snapshot()["resolutions"] == before
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot()["resolutions"] == before
    db.set_player_language(11, language)
    context = _context(db, config)
    before, disk = db.snapshot(), db.path.read_bytes()
    query = await _route(context, 11, f"r:v:{record['id']}")
    if not accepted:
        rendered = query.edit_message_text.await_args.args[0]
        assert ("Отримувач" if language == "uk" else "Recipient") in rendered
        assert "Changed" not in rendered and "Змінено" not in rendered
        assert "t1" in rendered and "t2" in rendered and "France" in rendered
        tr = context.application.bot_data["i18n"].get_translator(language)
        assert tr("target_roles", "skipped") in rendered
        selector = next(b.callback_data for b in _buttons(query) if b.callback_data.startswith("r:x:"))
        query = await _route(context, 11, selector)
        assert ("Отримувач" if language == "uk" else "Recipient") in query.edit_message_text.await_args.args[0]
        assert "Bulgaria" not in [b.text for b in _buttons(query)]
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("origin,destination", [(a, b) for a in ("normal", "testing", "showcase")
                                               for b in ("normal", "testing", "showcase") if a != b])
async def test_runtime_mode_switch_and_return_rejects_old_labels(tmp_path, origin, destination):
    from datetime import datetime, timedelta, timezone
    from test_test_mode import _environment, _query, _route as runtime_route
    manager, app, contexts = _environment(tmp_path)
    context = contexts[91]
    if origin != "normal":
        manager.switch(app, mode=origin, actor_user_id=91)
    query = _query(date=datetime.now(timezone.utc) + timedelta(seconds=10))
    await runtime_route(context, query, "admin:triggers:new")
    await runtime_route(context, query, "admin:triggers:action:resolution")
    await runtime_route(context, query, "admin:triggers:slots:add:1")
    async def invoke(action):
        token = next(t for t, value in values(context).items() if value == action)
        await runtime_route(context, query, f"admin:target_roles:{token}")
        return token
    await invoke(("open", 0))
    await invoke(("field", "t1", "en"))
    old = next(iter(values(context)))
    manager.switch(app, mode=destination, actor_user_id=91)
    assert "admin_state" not in context.user_data and "awaiting_input" not in context.user_data
    snapshots = [(d, d.snapshot(), d.path.read_bytes()) for d in (manager.normal, manager.testing, manager.showcase) if d]
    await runtime_route(context, query, f"admin:target_roles:{old}")
    await text(context, "Unexpected", actor=91)
    manager.switch(app, mode=origin, actor_user_id=91)
    await runtime_route(context, query, f"admin:target_roles:{old}")
    for db, before, disk in snapshots:
        assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("accepted", [False, True])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_trigger_label_edits_preserve_real_requests_occurrences_and_history(tmp_path, accepted, mode):
    from bot.application.moves import MoveService
    from bot.application.resolutions import ResolutionService
    db, context, _ = setup(tmp_path, "uk", mode)
    db.add_player_country(100, "A")
    owner = await open_roles(context, "trigger")
    owner["source"]["move"] = 2
    await route(context, "triggers:slots")
    await click(context, ("open", 0))
    await label(context, "t1", "uk", "Отримувач")
    await click(context, ("apply",))
    await route(context, "triggers:save")
    saved = next(iter(db.snapshot()["trigger_definitions"].values()))
    MoveService(db).progress(caps={}, expected_move=1)
    record = next(iter(db.snapshot()["resolutions"].values()))
    service = ResolutionService(db, config=context.application.bot_data["config"])
    record = _bind(service, record, 100, "t1", "B").resolution
    if accepted:
        assert _respond(service, record, actor=100, option="one").status == "resolved"
    before = db.snapshot()
    await route(context, "triggers:edit")
    await route(context, "triggers:slots")
    await click(context, ("open", 0))
    await label(context, "t1", "uk", "Перейменовано")
    await click(context, ("apply",))
    await route(context, "triggers:save")
    after = db.snapshot()
    for key in ("resolutions", "trigger_occurrences", "event_facts", "completed_trades", "decision_history"):
        assert after.get(key) == before.get(key)
    assert Database(path=db.path, remote_mirror=None, database_mode=mode).snapshot() == after
    assert after["trigger_definitions"][saved["id"]]["action"]["target_slots"][0]["labels"]["t1"]["uk"] == "Перейменовано"
    assert next(iter(after["resolutions"].values()))["target_slots"][0]["labels"]["t1"]["uk"] == "Отримувач"


@pytest.mark.parametrize("kind", ["decision", "trigger"])
async def test_large_labels_all_pages_html_callbacks_and_preview(tmp_path, kind):
    db, context, _ = setup(tmp_path)
    owner = await open_roles(context, kind)
    owner_target = target(owner, kind)
    owner_target["target_slots"] = []
    for i in range(8):
        names = [f"b{i}{j}" for j in range(8)]
        owner_target["target_slots"].append({**_slot(*names, minimum=1),
            "labels": {name: {"en": "😀<&>" * 20, "uk": "🙂<&>" * 20} for name in names}})
    effects = [_effect("money", n, {"binding": name}) for n, slot in enumerate(owner_target["target_slots"])
               for name in slot["bindings"]]
    if kind == "decision":
        owner["player_branch"]["options"][0]["effects"] = effects
    else:
        owner_target["stages"][0]["options"][0]["effects"] = effects
    query = await route(context, "triggers:slots" if kind == "trigger" else "control_decisions:slots:list")
    # Parent detail pages must retain access to role controls after pagination.
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    page = next(b.callback_data for row in markup.inline_keyboard for b in row
                if b.callback_data.startswith("admin:conditions_page:") or ":read:" in b.callback_data)
    await route(context, page)
    await click(context, ("open", 0))
    for page in range(16):
        if page:
            query = await click(context, ("open", page))
        else:
            query = await click(context, ("open", 0))
        rendered = query.edit_message_text.await_args.args[0]
        assert len(rendered.encode("utf-16-le")) // 2 <= 4096
        assert "&lt;" in rendered and "&amp;" in rendered
    before, disk = db.snapshot(), db.path.read_bytes()
    query = await click(context, ("preview", 0))
    rendered_pages = []
    while True:
        rendered = query.edit_message_text.await_args.args[0]
        assert len(rendered.encode("utf-16-le")) // 2 <= 4096
        rendered_pages.append(assert_telegram_html(rendered))
        next_pages = [a for a in values(context).values() if a[0] == "preview" and a[1] >= len(rendered_pages)]
        if not next_pages:
            break
        query = await click(context, min(next_pages, key=lambda a: a[1]))
    assert all(f"[{name}]" in "".join(rendered_pages)
               for slot in owner_target["target_slots"] for name in slot["bindings"])
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_new_decision_single_role_then_player_decision_and_admin_binding_selectors(tmp_path, language):
    from bot.telegram import country
    from capability_test_support import callback_query
    db, context, _ = setup(tmp_path, language)
    await route(context, "control_decisions:add")
    await text(context, "New labelled Decision")
    await text(context, "Manual consequences remain manual.")
    await route(context, "control_decisions:slots:add:1")
    await click(context, ("open", 0))
    await label(context, "t1", "en", "Recipient")
    await label(context, "t1", "uk", "Отримувач")
    await click(context, ("apply",))
    query = await route(context, "control_decisions:slots:bind")
    assert ("Отримувач" if language == "uk" else "Recipient") in " ".join(b.text for b in _buttons(query))
    await route(context, "control_decisions:slots:list")
    await route(context, "control_decisions:slots:effects")
    await text(context, 'effects: [{"type":"add_resource","target":{"binding":"t1"},"resource":"money","value":5}]')
    await route(context, "control_decisions:changes:done")
    await text(context, "1")
    saved = db.list_control_decisions("A")[1]
    assert saved["name"] == "New labelled Decision"
    assert saved["target_slots"][0]["labels"] == {"t1": {"en": "Recipient", "uk": "Отримувач"}}
    assert Database(path=db.path, remote_mirror=None).list_control_decisions("A")[1] == saved
    db.add_player_country(100, "A")
    config = context.application.bot_data["config"]
    query = callback_query(100)
    await country.show_country_view(query, context, config, db, country_name="A")
    data = next(b.callback_data for b in _buttons(query) if b.callback_data.endswith(":decisions"))
    before, disk = db.snapshot(), db.path.read_bytes()
    query = await _route(context, 100, data)
    rendered = query.edit_message_text.await_args.args[0]
    assert ("Отримувач" if language == "uk" else "Recipient") in rendered
    assert "t1" in rendered and "5" in rendered
    assert db.snapshot() == before and db.path.read_bytes() == disk


async def test_labels_never_become_ids_and_expired_tokens_cannot_rename(tmp_path):
    db, context, _ = setup(tmp_path)
    owner = await open_roles(context, "decision")
    await label(context, "t1", "en", "Recipient")
    await label(context, "t2", "en", "Recipient")
    await click(context, ("apply",))
    slots = owner["target_slots"]
    assert binding_labels(slots, state(context)["translator"])["t1"] == binding_labels(slots, state(context)["translator"])["t2"]
    with pytest.raises(ValueError, match="undeclared"):
        validate_slot_effects(slots, [[_effect("money", 1, {"binding": "Recipient"})]])
    await click(context, ("open", 0))
    expired = next(t for t, value in values(context).items() if value == ("field", "t1", "en"))
    await click(context, ("field", "t2", "uk"))
    query = await route(context, f"target_roles:{expired}")
    assert query.answer.await_args.args[0] == state(context)["translator"]("target_roles", "stale")
    await text(context, "Союзник")
    assert state(context)[NAMESPACE]["form"][0]["labels"]["t2"]["uk"] == "Союзник"
    assert "uk" not in state(context)[NAMESPACE]["form"][0]["labels"]["t1"]


async def test_player_selector_paginates_large_roles_and_selected_countries_read_only(tmp_path):
    from bot.application.resolutions import ResolutionService
    db, config = _world(tmp_path)
    names = [f"Country {i} <&> " + "🙂" * 1000 for i in range(8)]
    for name in names:
        db.create_country(name, {"resources": {"money": 0}, "extra_resources": {}, "players": [], "modifiers": {}})
    slot = _slot(*[f"t{i}" for i in range(8)], minimum=1)
    slot["labels"] = {name: {"en": "<&>🙂" * 20} for name in slot["bindings"]}
    record = _consume(db, "Bulgaria", slots=[slot], effects=[])
    service = ResolutionService(db, config=config)
    for name in names:
        record = _bind(service, record, 11, "t0", name).resolution
    context = _context(db, config)
    before, disk = db.snapshot(), db.path.read_bytes()
    prefix = f"r:x:{record['id']}:0:{record['revision']}:p:0"
    query = await _route(context, 11, prefix)
    pages = []
    page = 0
    while True:
        visible = assert_telegram_html(query.edit_message_text.await_args.args[0])
        pages.append(visible.split("\n\n", 1)[1])
        callbacks = [b.callback_data for b in _buttons(query)]
        assert all(len(cb.encode()) <= 64 for cb in callbacks)
        following = f"{prefix}:{page + 1}"
        if following not in callbacks:
            break
        page += 1
        query = await _route(context, 11, following)
    assert len(pages) > 1 and all(name in "".join(pages) for name in names)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    # Read pages carry the same live proposal revision as mutation buttons.
    _bind(service, record, 11, "t0", names[0])
    query = await _route(context, 11, f"{prefix}:1")
    assert query.answer.await_args.kwargs["show_alert"]


async def test_invalid_preview_uses_authoritative_rejection_without_writes(tmp_path):
    db, context, _ = setup(tmp_path)
    from bot.telegram.common import get_translator
    tr = get_translator(context, 100)
    before, disk = db.snapshot(), db.path.read_bytes()
    invalid = [_effect("money", 1, {"binding": "undeclared"})]
    assert bound_preview(invalid, [_slot("t1")], tr) == tr("target_roles", "invalid_preview")
    invalid = [{"type": "add_resource", "target": {"binding": "t1"}, "resource": {"binding": "r1"}, "value": 1}]
    assert bound_preview(invalid, [_slot("t1")], tr) == tr("target_roles", "invalid_preview")
    assert db.snapshot() == before and db.path.read_bytes() == disk
