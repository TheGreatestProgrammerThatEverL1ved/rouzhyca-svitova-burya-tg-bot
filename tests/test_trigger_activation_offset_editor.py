"""Activation offset zero through guided authoring and real offline dispatch."""
from copy import deepcopy
import json

import pytest

from bot.application.moves import MoveService
from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.database import Database
from bot.domain.triggers import normalize_source
from bot.telegram.trigger_source_editor import NAMESPACE
from test_trigger_source_editor import (author, click, field, open_new, route,
                                        setup, sources, state, text, values)

pytestmark = [pytest.mark.anyio("asyncio"), pytest.mark.core]


def timer(offset=0, anchor="activation"):
    return {"kind": "spirit_tick", "country": "A", "spirit_id": "s",
            "anchor": anchor, "first_move": offset, "interval_moves": 2}


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
@pytest.mark.parametrize("offset", [0, 1])
async def test_offsets_survive_guided_help_back_json_save_reload_and_schedule(tmp_path, language, mode, offset):
    db, context = setup(tmp_path, language, mode)
    initial, disk = db.snapshot(), db.path.read_bytes()
    s = await open_new(context)
    source = timer(offset)
    await author(context, source)
    assert s["form"] == normalize_source(source)
    tr = state(context)["translator"]
    query = await click(context, ("field", "first_move"))
    assert query.edit_message_text.await_args.args[0] == tr("trigger_source_editor", "activation_offset_prompt",
                                                          field=tr("trigger_source_editor", "first_move"))
    awaiting = deepcopy(context.user_data["awaiting_input"])
    await click(context, ("help",))
    assert context.user_data["awaiting_input"] == awaiting
    await click(context, ("resume",))
    await text(context, str(offset))
    await click(context, ("leave",))
    assert state(context)["trigger_draft"]["source"]["kind"] == "decision_used"
    await route(context, "triggers:guided_begin")
    assert state(context)[NAMESPACE] is s and s["form"]["first_move"] == offset
    await click(context, ("apply",))
    draft = deepcopy(state(context)["trigger_draft"])
    await route(context, "triggers:input:source")
    await text(context, json.dumps(source))
    assert state(context)["trigger_draft"] == draft
    assert db.snapshot() == initial and db.path.read_bytes() == disk
    await route(context, "triggers:save")
    guided = next(iter(db.snapshot()["trigger_definitions"].values()))
    loaded = Database(path=db.path, remote_mirror=None, database_mode=mode)
    assert loaded.snapshot()["trigger_definitions"][guided["id"]]["source"] == source
    assert loaded.snapshot()["trigger_occurrences"] == initial["trigger_occurrences"]
    assert loaded.snapshot()["event_facts"] == initial["event_facts"]
    context.application.bot_data["db"] = loaded
    # Reopen the saved definition and apply its exact value without typing it.
    await route(context, "triggers:edit")
    await route(context, "triggers:guided_begin")
    assert state(context)[NAMESPACE]["form"]["first_move"] == offset
    await click(context, ("apply",))
    await route(context, "triggers:save")
    assert loaded.snapshot()["trigger_definitions"][guided["id"]]["source"] == source
    # Author the same source through the unchanged advanced JSON route. Both
    # definitions then observe the same real activation/opening events.
    await open_new(context)
    await click(context, ("cancel",))
    await route(context, "triggers:input:source")
    await text(context, json.dumps(source))
    await route(context, "triggers:save")
    advanced = next(d for d in loaded.snapshot()["trigger_definitions"].values() if d["id"] != guided["id"])
    assert advanced["source"] == source
    config = context.application.bot_data["config"]

    def occurrences(definition_id):
        return sorted((o for o in loaded.snapshot()["trigger_occurrences"].values()
                       if o["trigger"]["id"] == definition_id), key=lambda o: o["source"]["move"])

    def assert_parity(expected_moves):
        left, right = occurrences(guided["id"]), occurrences(advanced["id"])
        assert [o["source"]["move"] for o in left] == expected_moves
        assert [o["source"]["move"] for o in right] == expected_moves
        for a, b in zip(left, right):
            assert a["source"] == b["source"]
            assert a["action"] == b["action"]
            assert a["status"] == b["status"] == "applied"
            assert a["due_move"] == b["due_move"] == a["source"]["move"]

    spirit_service = SpiritService(loaded, config=config)
    assert spirit_service.set_active(actor_user_id=100, spirit_id="s", active=True,
                                     expected_revision=1).status == "updated"
    assert_parity([1] if offset == 0 else [])
    for move in range(1, 5):
        MoveService(loaded).progress(caps={}, expected_move=move)
    assert_parity([1, 3, 5] if offset == 0 else [2, 4])
    accepted = deepcopy(loaded.snapshot()["trigger_occurrences"])
    loaded = Database(path=loaded.path, remote_mirror=None, database_mode=mode)
    assert loaded.snapshot()["trigger_occurrences"] == accepted
    spirit_service = SpiritService(loaded, config=config)
    spirit_service.set_active(actor_user_id=100, spirit_id="s", active=False, expected_revision=2)
    MoveService(loaded).progress(caps={}, expected_move=5)
    assert loaded.snapshot()["trigger_occurrences"] == accepted
    spirit_service.set_active(actor_user_id=100, spirit_id="s", active=True, expected_revision=3)
    assert_parity([1, 3, 5, 6] if offset == 0 else [2, 4])
    for move in (6, 7):
        MoveService(loaded).progress(caps={}, expected_move=move)
    assert_parity([1, 3, 5, 6, 8] if offset == 0 else [2, 4, 7])
    assert all(loaded.snapshot()["trigger_occurrences"][key] == record for key, record in accepted.items())


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_activation_offset_rejects_negative_and_invalid_values_with_specific_feedback(tmp_path, language):
    db, context = setup(tmp_path, language)
    s = await open_new(context)
    await author(context, timer())
    await click(context, ("field", "first_move"))
    before, disk = db.snapshot(), db.path.read_bytes()
    awaiting = deepcopy(context.user_data["awaiting_input"])
    for invalid in ("-1", "-100", "true", "1.5", "null", "{}", "no"):
        message = await text(context, invalid)
        assert message.reply_text.await_args.args[0] == state(context)["translator"](
            "trigger_source_editor", "invalid_activation_offset")
        assert s["form"]["first_move"] == 0
        assert context.user_data["awaiting_input"] == awaiting
        assert db.snapshot() == before and db.path.read_bytes() == disk
    await text(context, "1")
    assert s["form"]["first_move"] == 1


POSITIVE_FIELDS = [
    (timer(1, "campaign"), "first_move"),
    (timer(0), "interval_moves"),
    (timer(1, "campaign"), "interval_moves"),
    (sources()[0], "move"),
    (sources()[7], "minimum_moves"),
    (sources()[9], "threshold"),
    (sources()[10], "threshold"),
    (sources()[11], "threshold"),
]


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("source,key", POSITIVE_FIELDS,
                         ids=[f"{s['kind']}-{s.get('anchor', '')}-{k}" for s, k in POSITIVE_FIELDS])
async def test_other_numeric_fields_keep_positive_integer_minimum(tmp_path, language, source, key):
    db, context = setup(tmp_path, language)
    s = await open_new(context)
    await author(context, source)
    query = await click(context, ("field", key))
    tr = state(context)["translator"]
    assert query.edit_message_text.await_args.args[0] == tr("trigger_source_editor", "number_prompt",
                                                          field=tr("trigger_source_editor", key))
    original = deepcopy(s["form"])
    before, disk = db.snapshot(), db.path.read_bytes()
    for invalid in ("0", "-1", "true", "1.5", "{}"):
        message = await text(context, invalid)
        assert message.reply_text.await_args.args[0] == tr("trigger_source_editor", "invalid_number")
        assert s["form"] == original and db.snapshot() == before and db.path.read_bytes() == disk
    await text(context, "1")
    assert s["form"][key] == 1


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_anchor_switch_retains_zero_but_campaign_requires_repair_and_expires_old_callbacks(tmp_path, language, mode):
    db, context = setup(tmp_path, language, mode)
    s = await open_new(context)
    await author(context, timer())
    await click(context, ("field", "first_move"))
    await click(context, ("help",))
    old_token = next(t for t, action in values(context).items() if action == ("resume",))
    await click(context, ("resume",))
    await click(context, ("open",))
    await field(context, "anchor", "campaign")
    assert s["form"]["first_move"] == 0
    before, disk, owner = db.snapshot(), db.path.read_bytes(), deepcopy(s["owner"])
    query = await route(context, f"triggers:guided:{old_token}")
    assert query.answer.await_args.args[0] == state(context)["translator"]("trigger_source_editor", "stale")
    query = await click(context, ("apply",))
    assert query.answer.await_args.args[0] == state(context)["translator"]("trigger_source_editor", "invalid")
    assert db.snapshot() == before and db.path.read_bytes() == disk and s["owner"] == owner
    await click(context, ("field", "first_move"))
    message = await text(context, "0")
    assert message.reply_text.await_args.args[0] == state(context)["translator"]("trigger_source_editor", "invalid_number")
    await click(context, ("open",))
    await field(context, "anchor", "activation")
    assert s["form"]["first_move"] == 0
    await click(context, ("apply",))
    await route(context, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    assert definition["source"] == timer()
    await route(context, "triggers:edit")
    await route(context, "triggers:guided_begin")
    await field(context, "anchor", "campaign")
    await field(context, "first_move", 1)
    await click(context, ("apply",))
    await route(context, "triggers:save")
    loaded = Database(path=db.path, remote_mirror=None, database_mode=mode)
    assert loaded.snapshot()["trigger_definitions"][definition["id"]]["source"] == timer(1, "campaign")
    assert loaded.snapshot()["trigger_occurrences"] == before["trigger_occurrences"]
    assert loaded.snapshot()["event_facts"] == before["event_facts"]


@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_saved_revision_change_rejects_zero_offset_text_and_callbacks(tmp_path, mode):
    db, context = setup(tmp_path, mode=mode)
    await open_new(context)
    await author(context, timer(1))
    await click(context, ("apply",))
    await route(context, "triggers:save")
    await route(context, "triggers:edit")
    await route(context, "triggers:guided_begin")
    s = state(context)[NAMESPACE]
    await click(context, ("field", "first_move"))
    old_token = next(t for t, action in values(context).items() if action == ("open",))
    assert TriggerService(db, config=context.application.bot_data["config"]).save(
        actor_user_id=100, candidate=s["owner"], expected_revision=1).status == "updated"
    before, disk = db.snapshot(), db.path.read_bytes()
    message = await text(context, "0")
    assert message.reply_text.await_args.args[0] == state(context)["translator"]("trigger_source_editor", "stale")
    query = await route(context, f"triggers:guided:{old_token}")
    assert query.answer.await_args.args[0] == state(context)["translator"]("trigger_source_editor", "stale")
    assert s["form"]["first_move"] == 1 and db.snapshot() == before and db.path.read_bytes() == disk
