"""Guided Trigger sources through real Admin routes with isolated files/transports."""
from copy import deepcopy
import json

import pytest

from bot.application.admin_resources import AdminResourceService
from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.database import Database
from bot.domain.triggers import normalize_source, RESOURCE_SOURCES
from bot.telegram.trigger_source_editor import NAMESPACE, preview_lines
from test_condition_editor import setup as base_setup, route, text

pytestmark = [pytest.mark.anyio("asyncio"), pytest.mark.core]


def setup(tmp_path, language="en", mode="normal"):
    db, context, _ = base_setup(tmp_path, language, mode)
    for name in ("A", "B"):
        db.commit(lambda state, name=name: state["countries"][name]["resources"].update(
            divisions=0, ships=0, happiness=0, factories=0, military_factories=0, shipyards=0))
    SpiritService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
        candidate={"id": "s", "country": "A", "name": "Spirit reference", "description": "",
                   "active": False, "modifiers": {}})
    return db, context


def state(context):
    return context.user_data["admin_state"]


def values(context):
    return state(context)["keyboard_tokens"][NAMESPACE]["values"]


async def click(context, action, actor=100):
    token = next(t for t, a in values(context).items() if a == action)
    return await route(context, f"triggers:guided:{token}", actor=actor)


async def pick(context, key, value):
    action = ("value", key, value)
    while action not in values(context).values():
        pages = [a for a in values(context).values() if a[0] == "choices"]
        current = max(pages, key=lambda a: a[2])
        await click(context, current)
    return await click(context, action)


async def open_new(context):
    await route(context, "triggers:new")
    await route(context, "triggers:input:name")
    await text(context, "Guided source")
    await route(context, "triggers:input:effects")
    await text(context, "add money:1")
    await route(context, "triggers:guided_begin")
    return state(context)[NAMESPACE]


async def field(context, key, value):
    await click(context, ("field", key))
    if key in {"move", "first_move", "interval_moves", "minimum_moves"} or (
            key == "threshold" and state(context)[NAMESPACE]["form"]["kind"] != "wt_threshold_fired"):
        await text(context, str(value))
    elif key in {"types", "source_kinds"}:
        current = deepcopy(state(context)[NAMESPACE]["form"].get(key, []))
        for v in sorted(set(current) ^ set(value)):
            await pick(context, key, v)
        await click(context, ("open",))
    else:
        await pick(context, key, value)


async def author(context, source):
    await click(context, ("kinds",))
    await pick(context, "kind", source["kind"])
    for key, value in source.items():
        if key != "kind":
            await field(context, key, value)


def sources():
    return [
        {"kind": "opening_move", "country": "A", "move": 4},
        {"kind": "spirit_changed", "country": "A", "spirit_id": "s", "active": False, "repeat": "once"},
        {"kind": "spirit_tick", "country": "A", "spirit_id": "s", "anchor": "activation", "first_move": 2, "interval_moves": 3},
        {"kind": "world_war_changed", "country": "A", "to": 0, "repeat": "once"},
        {"kind": "war_started", "country": "A", "with": "B", "repeat": "once"},
        {"kind": "war_ended", "country": "A", "with": "Non-player country"},
        {"kind": "world_war_war_active", "country": "A", "with": "B"},
        {"kind": "war_duration", "country": "A", "with": "B", "minimum_moves": 4, "repeat": "each_move"},
        {"kind": "wt_threshold_fired", "country": "A", "threshold": "25"},
        {"kind": "resource_gain", "country": "A", "resource": "oil", "pool": "regular",
         "accumulation": "positive_requested_per_move", "source_kinds": sorted(RESOURCE_SOURCES), "threshold": 12, "repeat": "once"},
        {"kind": "construction_count", "country": "A", "types": ["military_factories", "shipyards"], "threshold": 3, "repeat": "each_threshold"},
        {"kind": "completed_trade_count", "country": "A", "types": ["peace", "silent"], "counterparty": "B", "threshold": 2, "repeat": "once"},
    ]


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
@pytest.mark.parametrize("source", sources(), ids=lambda s:s["kind"])
async def test_all_nondecision_sources_guided_json_preview_save_reload_parity(tmp_path, language, mode, source):
    db, context = setup(tmp_path, language, mode)
    before, disk = db.snapshot(), db.path.read_bytes()
    s = await open_new(context)
    await author(context, source)
    assert normalize_source(s["form"]) == normalize_source(source)
    if source["kind"] == "resource_gain":
        query = await route(context, "triggers:guided_begin")
        labels = [b.text for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row]
        assert any(state(context)["translator"]("resources", source["resource"]) in label for label in labels)
    query = await click(context, ("preview", 0))
    preview = query.edit_message_text.await_args.args[0]
    assert state(context)["translator"]("trigger_source_editor", "preview_heading") in preview
    # Every source and preview only changes the session until the normal Save.
    assert db.snapshot() == before and db.path.read_bytes() == disk
    await click(context, ("open",))
    await click(context, ("apply",))
    draft = deepcopy(state(context)["trigger_draft"])
    assert draft["source"] == normalize_source(source) and "delay_moves" not in draft
    await route(context, "triggers:input:source")
    await text(context, json.dumps(source))
    assert state(context)["trigger_draft"] == draft
    await route(context, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    loaded = Database(path=db.path, remote_mirror=None, database_mode=mode)
    assert loaded.snapshot()["trigger_definitions"][definition["id"]] == definition
    assert definition["source"] == normalize_source(source)
    assert loaded.snapshot()["trigger_occurrences"] == before["trigger_occurrences"]
    assert loaded.snapshot()["event_facts"] == before["event_facts"]
    assert loaded.snapshot()["completed_trades"] == before["completed_trades"]


@pytest.mark.parametrize("source", [s for s in sources() if s["kind"] in {
    "spirit_changed", "world_war_changed", "war_started", "war_ended", "world_war_war_active", "completed_trade_count"}], ids=lambda s:s["kind"])
async def test_optional_fields_preserve_absence_and_explicit_values(tmp_path, source):
    db, context = setup(tmp_path)
    await open_new(context)
    await author(context, source)
    for key in ("with", "counterparty", "repeat"):
        if key in source and not (key == "repeat" and source["kind"] == "completed_trade_count"):
            await click(context, ("field", key))
            await click(context, ("omit", key))
    await click(context, ("apply",))
    candidate = deepcopy(state(context)["trigger_draft"])
    assert candidate["source"] == normalize_source({k:v for k,v in source.items() if k not in {
        "with", "counterparty", *( ["repeat"] if source["kind"] != "completed_trade_count" else [])}})
    await route(context, "triggers:save")
    await route(context, "triggers:edit")
    await route(context, "triggers:guided_begin")
    await click(context, ("apply",))
    assert state(context)["trigger_draft"]["source"] == candidate["source"]


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_help_back_cancel_retained_form_and_numeric_validation(tmp_path, language):
    db, context = setup(tmp_path, language)
    s = await open_new(context)
    await author(context, sources()[0])
    parent = deepcopy(state(context)["trigger_draft"])
    await click(context, ("field", "move"))
    awaiting = deepcopy(context.user_data["awaiting_input"])
    await click(context, ("help",))
    assert context.user_data["awaiting_input"] == awaiting
    await click(context, ("resume",))
    for invalid in ("0", "-1", "true", "1.5", "no", "{}"):
        message = await text(context, invalid)
        assert message.reply_text.await_args.args[0] == state(context)["translator"]("trigger_source_editor", "invalid_number")
        assert s["form"]["move"] == 4
    await text(context, "5")
    await click(context, ("field", "country"))
    await click(context, ("help", "country", 0))
    await click(context, ("choices", "country", 0))
    await click(context, ("open",))
    await click(context, ("leave",))
    assert state(context)["trigger_draft"] == parent
    await route(context, "triggers:guided_begin")
    assert state(context)[NAMESPACE] is s and s["form"]["move"] == 5
    await click(context, ("cancel",))
    assert NAMESPACE not in state(context) and state(context)["trigger_draft"] == parent
    await route(context, "triggers:guided_begin")
    assert state(context)[NAMESPACE]["form"] == parent["source"]
    assert db.snapshot()["trigger_definitions"] == {}


@pytest.mark.parametrize("drift", ["owner_replaced", "owner_changed", "revision", "deleted", "database", "exit", "permission"])
async def test_stale_callbacks_do_not_change_draft_or_database(tmp_path, drift):
    db, context = setup(tmp_path)
    await open_new(context)
    await author(context, sources()[0])
    await click(context, ("apply",))
    await route(context, "triggers:save")
    await route(context, "triggers:edit")
    await route(context, "triggers:guided_begin")
    token = next(t for t,a in values(context).items() if a == ("apply",))
    owner = state(context)["trigger_draft"]
    if drift == "owner_replaced":
        state(context)["trigger_draft"] = deepcopy(owner)
    elif drift == "owner_changed":
        owner["name"] = "Changed elsewhere"
    elif drift == "revision":
        TriggerService(db, config=context.application.bot_data["config"]).save(actor_user_id=100,
            candidate=owner, expected_revision=owner["revision"])
    elif drift == "deleted":
        TriggerService(db, config=context.application.bot_data["config"]).delete(actor_user_id=100,
            trigger_id=owner["id"], expected_revision=owner["revision"])
    elif drift == "database":
        context.application.bot_data["db"] = Database(path=tmp_path / "other.json", remote_mirror=None)
    elif drift == "exit":
        await route(context, "triggers:editor")
    before, disk = db.snapshot(), db.path.read_bytes()
    expected = deepcopy(state(context).get("trigger_draft"))
    query = await route(context, f"triggers:guided:{token}", actor=101 if drift == "permission" else 100)
    assert query.answer.called or query.edit_message_text.called
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert state(context).get("trigger_draft") == expected


@pytest.mark.parametrize("reference", ["country", "spirit_id", "resource", "with", "counterparty", "threshold"])
async def test_reference_expiry_on_selection_and_apply_retains_form(tmp_path, reference):
    db, context = setup(tmp_path)
    source = next(s for s in sources() if s["kind"] == {
        "country":"opening_move", "spirit_id":"spirit_tick", "resource":"resource_gain", "with":"war_started",
        "counterparty":"completed_trade_count", "threshold":"wt_threshold_fired"}[reference])
    s = await open_new(context)
    await author(context, source)
    await click(context, ("field", reference))
    value = source[reference]
    # The selected reference is in the currently rendered selector for these fixtures.
    while ("value", reference, value) not in values(context).values():
        await click(context, max((a for a in values(context).values() if a[0] == "choices"), key=lambda a:a[2]))
    token = next(t for t,a in values(context).items() if a == ("value", reference, value))
    def expire(snapshot):
        if reference in {"country", "with", "counterparty"}:
            snapshot["countries"].pop(value)
        elif reference == "spirit_id":
            snapshot["spirits"].pop(value)
        elif reference == "resource":
            snapshot["countries"]["A"]["extra_resources"].pop(value, None)
            snapshot["countries"]["A"]["resources"].pop(value, None)
        else:
            snapshot["wt_thresholds"].pop(value)
    db.commit(expire)
    before = deepcopy(s["form"])
    query = await route(context, f"triggers:guided:{token}")
    assert query.answer.await_args.args[0] == state(context)["translator"]("trigger_source_editor", "invalid")
    assert s["form"] == before
    await click(context, ("open",))
    query = await click(context, ("apply",))
    assert query.answer.await_args
    assert s["form"] == before and state(context)["trigger_draft"]["source"]["kind"] == "decision_used"


@pytest.mark.parametrize("pool", ["regular", "aggregate", "cap_exempt"])
@pytest.mark.parametrize("accumulation", ["positive_applied_per_move", "positive_requested_per_move"])
@pytest.mark.parametrize("repeat", ["once", "each_threshold"])
async def test_authored_gain_pool_filter_threshold_and_repeat_boundaries(tmp_path, pool, accumulation, repeat):
    from bot.domain.event_facts import resource_change
    from bot.application.moves import MoveService
    db, context = setup(tmp_path)
    source = {"kind": "resource_gain", "country": "A", "resource": "divisions", "pool": pool,
              "accumulation": accumulation, "source_kinds": ["production"], "threshold": 10, "repeat": repeat}
    await open_new(context)
    await author(context, source)
    await click(context, ("apply",))
    await route(context, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    def gain(requested, applied, *, country="A", resource="divisions", watched_pool=pool, cause="production"):
        # Exercise the real committed-fact dispatcher with explicit pool evidence;
        # no synthetic reward or cursor manipulation is involved.
        db.commit(lambda snapshot: resource_change(snapshot, source_kind=cause, source_id="source",
            cause_id="cause", country=country, resource=resource, before=0,
            requested_delta=requested, after=applied, pool=watched_pool))
    for mismatch in ({"country":"B"}, {"resource":"ships"},
                     {"watched_pool":"regular" if pool != "regular" else "aggregate"}, {"cause":"admin_resource"}):
        gain(100,100, **mismatch)
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["total"] == 0
    gain(9,4)
    gain(1,1)
    gain(-5,-5)
    progress = db.snapshot()["trigger_counter_progress"][definition["id"]]
    assert (progress["total"],progress["remainder"]) == ((1,0) if "requested" in accumulation else (0,5))
    gain(20,20)
    expected_crossings = 3 if "requested" in accumulation else 2
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["total"] == expected_crossings
    accepted = deepcopy(db.snapshot()["trigger_occurrences"])
    assert len(accepted) == (1 if repeat == "once" else expected_crossings)
    MoveService(db).progress(caps={},expected_move=1)
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["remainder"] == 0
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.snapshot()["trigger_occurrences"] == accepted


@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_counter_edit_preview_cutover_history_and_same_source_progress(tmp_path, mode):
    db, context = setup(tmp_path, mode=mode)
    source = {"kind":"resource_gain", "country":"A", "resource":"oil", "pool":"regular",
              "source_kinds":["admin_resource"], "accumulation":"positive_applied_per_move",
              "threshold":10, "repeat":"each_threshold"}
    await open_new(context)
    await author(context,source)
    await click(context,("apply",))
    await route(context,"triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    AdminResourceService(db).adjust_single(country="A",resource="oil",delta=15)
    before = db.snapshot()
    progress = deepcopy(before["trigger_counter_progress"][definition["id"]])
    assert (progress["total"],progress["remainder"]) == (1,5)
    await route(context,"triggers:edit")
    await route(context,"triggers:guided_begin")
    s = state(context)[NAMESPACE]
    lines = preview_lines(db,state(context),s["form"],s["owner"])
    tr = state(context)["translator"]
    assert tr("triggers","counter_progress",total=1,remainder=5,move=1) in lines
    assert tr("triggers", "counter_current_coverage",
              event_coverage=before["event_fact_coverage"]["status"],
              trade_coverage=before["completed_trade_coverage"]["status"]) in lines
    assert not any("starts after current fact" in line for line in lines)
    await click(context,("apply",))
    await route(context,"triggers:save")
    same = db.snapshot()["trigger_counter_progress"][definition["id"]]
    assert {**same,"revision":progress["revision"]} == progress
    await route(context,"triggers:edit")
    await route(context,"triggers:guided_begin")
    await field(context,"threshold",20)
    s = state(context)[NAMESPACE]
    disk, snapshot = db.path.read_bytes(), db.snapshot()
    lines = preview_lines(db,state(context),s["form"],s["owner"])
    assert tr("trigger_source_editor","prospective_cursor",event=snapshot["sequence"]["event_fact_id"],
              trade=snapshot["sequence"]["trade_completion_id"]) in lines
    assert tr("trigger_source_editor","prior_progress",total=1,remainder=5,move=1,
              event=progress["cutover_event_fact_id"],trade=progress["cutover_trade_sequence"]) in lines
    await click(context,("preview",0))
    assert db.snapshot() == snapshot and db.path.read_bytes() == disk
    await click(context,("open",))
    await click(context,("apply",))
    await route(context,"triggers:save")
    changed = db.snapshot()
    for key in ("event_facts","completed_trades","completed_trade_coverage","trigger_occurrences","resolutions","wt_threshold_receipts"):
        assert changed[key] == before[key]
    updated_progress = changed["trigger_counter_progress"][definition["id"]]
    assert (updated_progress["total"],updated_progress["remainder"],updated_progress["cutover_event_fact_id"]) == (
        0,0,before["sequence"]["event_fact_id"])
    loaded = Database(path=db.path,remote_mirror=None,database_mode=mode)
    assert loaded.snapshot() == changed
    AdminResourceService(loaded).adjust_single(country="A",resource="oil",delta=19)
    assert loaded.snapshot()["trigger_occurrences"] == before["trigger_occurrences"]
    AdminResourceService(loaded).adjust_single(country="A",resource="oil",delta=1)
    assert len(loaded.snapshot()["trigger_occurrences"]) == len(before["trigger_occurrences"])+1
    assert all(loaded.snapshot()["trigger_occurrences"][key] == value for key,value in before["trigger_occurrences"].items())


@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_guided_transition_edit_preserves_consumed_receipt_and_pending_request(tmp_path,mode):
    from test_trigger_sources import _choice
    db, context = setup(tmp_path,mode=mode)
    await open_new(context)
    await author(context,{"kind":"world_war_changed","country":"A","to":1,"repeat":"once"})
    await click(context,("apply",))
    state(context)["trigger_draft"]["action"] = _choice()
    await route(context,"triggers:save")
    config = context.application.bot_data["config"]
    assert WtRuleService(db,config=config).set_world_war(actor_user_id=100,expected=0,value=1) == "updated"
    accepted = db.snapshot()
    assert len(accepted["resolutions"]) == 1
    assert next(iter(accepted["trigger_occurrences"].values()))["source"]["id"] == "once"
    await route(context,"triggers:edit")
    await route(context,"triggers:guided_begin")
    await field(context,"country","B")
    await field(context,"to",0)
    s=state(context)[NAMESPACE]
    assert state(context)["translator"]("trigger_source_editor","receipts",count=1,consumed="yes") in preview_lines(db,state(context),s["form"],s["owner"])
    await click(context,("apply",))
    await route(context,"triggers:save")
    for key in ("trigger_occurrences","resolutions","event_facts","countries","wt_threshold_receipts"):
        assert db.snapshot()[key] == accepted[key]
    loaded=Database(path=db.path,remote_mirror=None,database_mode=mode)
    assert WtRuleService(loaded,config=config).set_world_war(actor_user_id=100,expected=1,value=0) == "updated"
    assert loaded.snapshot()["trigger_occurrences"] == accepted["trigger_occurrences"]
    assert loaded.snapshot()["resolutions"] == accepted["resolutions"]
    assert loaded.snapshot()["countries"] == accepted["countries"]


@pytest.mark.parametrize("origin,target", [(a,b) for a in ("normal","testing","showcase")
                                          for b in ("normal","testing","showcase") if a != b])
async def test_runtime_switch_invalidates_guided_source_callbacks_and_input(tmp_path,origin,target):
    from datetime import datetime, timedelta, timezone
    from test_test_mode import _environment, _query, _route
    manager,app,contexts = _environment(tmp_path)
    context=contexts[91]
    if origin != "normal":
        manager.switch(app,mode=origin,actor_user_id=91)
    query=_query(date=datetime.now(timezone.utc)+timedelta(seconds=10))
    await _route(context,query,"admin:triggers:new")
    await _route(context,query,"admin:triggers:guided_begin")
    async def invoke(action):
        token=next(t for t,a in values(context).items() if a==action)
        await _route(context,query,f"admin:triggers:guided:{token}")
        return token
    await invoke(("kinds",))
    await invoke(("value","kind","opening_move"))
    old=await invoke(("field","move"))
    manager.switch(app,mode=target,actor_user_id=91)
    assert "admin_state" not in context.user_data and "awaiting_input" not in context.user_data
    snapshots=[(db,db.snapshot(),db.path.read_bytes()) for db in (manager.normal,manager.testing,manager.showcase) if db]
    await _route(context,query,f"admin:triggers:guided:{old}")
    await text(context,"77",actor=91)
    for db,snapshot,disk in snapshots:
        assert db.snapshot()==snapshot and db.path.read_bytes()==disk
    manager.switch(app,mode=origin,actor_user_id=91)
    before,disk=manager.active.snapshot(),manager.active.path.read_bytes()
    await _route(context,query,f"admin:triggers:guided:{old}")
    assert manager.active.snapshot()==before and manager.active.path.read_bytes()==disk


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_preview_timing_eligibility_coverage_and_large_identifiers(tmp_path, language):
    from bot.application.moves import MoveService
    from bot.application.decisions import DecisionWarService
    from html import unescape
    db, context = setup(tmp_path, language)
    s = await open_new(context)
    await author(context, {"kind":"spirit_tick", "country":"A", "spirit_id":"s",
                           "anchor":"activation", "first_move":1, "interval_moves":2})
    tr = state(context)["translator"]
    def lines():
        snapshot, disk = db.snapshot(), db.path.read_bytes()
        result = preview_lines(db, state(context), s["form"], s["owner"])
        assert db.snapshot() == snapshot and db.path.read_bytes() == disk
        return result
    assert tr("trigger_source_editor","timing_matches",count=0) in lines()
    spirit=db.snapshot()["spirits"]["s"]
    SpiritService(db,config=context.application.bot_data["config"]).set_active(actor_user_id=100,
        spirit_id="s",active=True,expected_revision=spirit["revision"])
    assert tr("trigger_source_editor","spirit_state",active=tr("trigger_source_editor","yes"),anchor=1) in lines()
    MoveService(db).progress(caps={},expected_move=1)
    assert tr("trigger_source_editor","timing_matches",count=1) in lines()
    await click(context,("kinds",))
    await pick(context,"kind","war_duration")
    await field(context,"minimum_moves",2)
    await field(context,"with","B")
    # The existing war service establishes inclusive age; preview delegates to
    # the same source eligibility calculation used by committed dispatch.
    DecisionWarService(db).start_war(country_a="A",country_b="B")
    assert tr("trigger_source_editor","matching_wars",count=1) in lines()
    assert tr("trigger_source_editor","timing_matches",count=0) in lines()
    MoveService(db).progress(caps={},expected_move=2)
    assert tr("trigger_source_editor","timing_matches",count=1) in lines()
    # IDs and authored names stay in token payloads; oversized preview prose is
    # escaped and paginated without breaking the source identity.
    long_id="s:" + "<&🧭" * 20
    SpiritService(db,config=context.application.bot_data["config"]).save(actor_user_id=100,
        candidate={"id":long_id,"country":"A","name":"<& Spirit "*20,
                   "description":"","active":False,"modifiers":{}})
    await click(context,("kinds",))
    await pick(context,"kind","spirit_changed")
    await field(context,"spirit_id",long_id)
    assert s["form"]["spirit_id"] == long_id
    long_resource = "<&🧭" * 700
    db.commit(lambda snapshot: snapshot["countries"]["A"]["extra_resources"].update({long_resource: 1}))
    await click(context, ("kinds",))
    await pick(context, "kind", "resource_gain")
    await field(context, "resource", long_resource)
    query=await click(context,("preview",0))
    preview=query.edit_message_text.await_args.args[0]
    seen=[preview]
    page=0
    while ("preview",page+1) in values(context).values():
        page+=1
        query=await click(context,("preview",page))
        seen.append(query.edit_message_text.await_args.args[0])
    import re
    combined = "".join(re.sub(r"\n\n\d+/\d+$", "", page) for page in seen)
    assert len(seen)>1 and long_resource in unescape(combined)
    await click(context,("open",))
    assert s["form"]["resource"]==long_resource


async def test_disabled_unchanged_missing_reference_uses_service_compatibility(tmp_path):
    db, context=setup(tmp_path)
    await open_new(context)
    await author(context,sources()[2])
    await click(context,("apply",))
    state(context)["trigger_draft"]["enabled"]=False
    await route(context,"triggers:save")
    definition=next(iter(db.snapshot()["trigger_definitions"].values()))
    # Recovery/import may leave a disabled historical definition with an absent
    # source. The service explicitly allows preserving that exact source.
    db.commit(lambda snapshot:snapshot["spirits"].pop("s"))
    await route(context,"triggers:edit")
    await route(context,"triggers:guided_begin")
    await click(context,("apply",))
    assert state(context)["trigger_draft"]["source"]==definition["source"]
    await route(context,"triggers:save")
    updated=db.snapshot()["trigger_definitions"][definition["id"]]
    assert updated["revision"]==definition["revision"]+1 and updated["source"]==definition["source"]


async def test_empty_filters_incompatible_pools_and_post_apply_reference_expiry(tmp_path):
    db, context=setup(tmp_path)
    s=await open_new(context)
    source={"kind":"resource_gain","country":"A","resource":"divisions","pool":"cap_exempt",
            "source_kinds":["production"],"accumulation":"positive_applied_per_move","threshold":1,"repeat":"once"}
    await author(context,source)
    await field(context,"source_kinds",[])
    query=await click(context,("apply",))
    assert query.answer.await_args and s["form"]["source_kinds"]==[]
    await field(context,"source_kinds",["production"])
    await field(context,"resource","oil")
    query=await click(context,("apply",))
    assert query.answer.await_args and s["form"]["pool"]=="cap_exempt"
    await field(context,"pool","regular")
    await click(context,("apply",))
    db.commit(lambda snapshot:snapshot["countries"].pop("A"))
    before,disk=db.snapshot(),db.path.read_bytes()
    query=await route(context,"triggers:save")
    assert query.answer.await_args and db.snapshot()==before and db.path.read_bytes()==disk
    assert state(context)["trigger_draft"]["source"]["country"]=="A"


async def test_text_revision_permission_and_active_input_checks(tmp_path):
    db,context=setup(tmp_path)
    await open_new(context)
    await author(context,sources()[0])
    await click(context,("apply",))
    await route(context,"triggers:save")
    await route(context,"triggers:edit")
    await route(context,"triggers:guided_begin")
    s=state(context)[NAMESPACE]
    await click(context,("field","move"))
    awaiting=deepcopy(context.user_data["awaiting_input"])
    context.user_data["awaiting_input"]={**awaiting,"token":"different-input"}
    await text(context,"42")
    assert s["form"]["move"]==4
    await click(context,("open",))
    await click(context,("field","move"))
    TriggerService(db,config=context.application.bot_data["config"]).save(actor_user_id=100,
        candidate=s["owner"],expected_revision=s["owner"]["revision"])
    before,disk=db.snapshot(),db.path.read_bytes()
    await text(context,"42")
    assert s["form"]["move"]==4 and db.snapshot()==before and db.path.read_bytes()==disk
    await route(context,"triggers:edit")
    await route(context,"triggers:guided_begin")
    s=state(context)[NAMESPACE]
    await click(context,("field","move"))
    await text(context,"42",actor=101)
    assert s["form"]["move"]==4 and "admin_state" not in context.user_data
