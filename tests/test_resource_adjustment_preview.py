"""G14: read-only reviews, exact calculation binding and routed confirmation."""
from copy import deepcopy
from datetime import datetime, timezone
from itertools import permutations
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from html import escape, unescape
import re

import pytest

from bot.application.admin_resources import AdminResourceService, StaleResourcePreview
from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram.admin_countries import (
    _apply_resource_adjustment, _normalize_expression_result, _split_adjustment_input,
    _evaluate_resource_expression, _parse_condition_expression, _evaluate_condition_expression,
    _resource_expression_identifiers, _resource_expression_variables,
)
from bot.telegram.admin_help import admin_help_text, help_topics, topic_text
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.text_router import handle_text_message

pytestmark = [pytest.mark.core, pytest.mark.anyio("asyncio")]
MODES = ("normal", "testing", "showcase")
ADMIN = 10


def country(name):
    return {"name": name, "flag": "🏳️", "resources": {
        "money": 10, "steel": 6, "factories": 2, "divisions": 10, "ships": 3},
        "cap_exempt": {"divisions": 5, "ships": 2}, "extra_resources": {"gems": 4},
        "disabled_resources": [], "modifiers": {}, "players": []}


def setup(tmp_path, language="en", mode="normal"):
    config = BotConfig(bot_token="token", enable_i18n=True, default_language=language)
    normal = Database(path=tmp_path / "normal.json", remote_mirror=None, default_language=language)
    normal.add_admin(ADMIN)
    normal.add_sysadmin(20)
    runtime = RuntimeConfig(config, normal, I18nManager(config))
    runtime.initialise()
    application = SimpleNamespace(user_data={}, bot_data={"config": config, "db": normal,
        "i18n": runtime.i18n, "runtime_config": runtime})
    manager = RuntimeDatabaseManager(normal, config, runtime)
    application.bot_data["database_manager"] = manager
    context = SimpleNamespace(application=application, user_data={}, bot=SimpleNamespace(
        edit_message_text=AsyncMock(), send_message=AsyncMock()))
    context.user_data["_database_generation"] = manager.generation
    application.user_data[ADMIN] = context.user_data
    if mode != "normal":
        manager.switch(application, actor_user_id=20, mode=mode)
    context.user_data["_database_generation"] = manager.generation
    db = manager.active
    # Use only a compact isolated world, retaining mode-specific roles/preferences.
    data = db.snapshot()
    data["countries"] = {name: country(name) for name in ("A & B", "C")}
    data["admins"] = [ADMIN]
    data["resource_caps"] = {}
    db.replace_data(data)
    db.set_enable_i18n(True)
    db.set_default_language(language)
    runtime.refresh_i18n()
    query = SimpleNamespace(from_user=SimpleNamespace(id=ADMIN),
        message=SimpleNamespace(chat_id=1, message_id=2), edit_message_text=AsyncMock(), answer=AsyncMock())
    message = SimpleNamespace(from_user=query.from_user, reply_text=AsyncMock(),
                              entities=[], caption_entities=[], caption=None)
    return config, db, context, query, message, manager


async def route(env, action):
    config, db, context, query, _, _ = env
    await handle_admin_actions(query, action.removeprefix("admin:"), context, config, db)


def callbacks(mock):
    return [b.callback_data for row in mock.await_args.kwargs["reply_markup"].inline_keyboard for b in row]


async def open_input(env, resource="money", scope="all", mode="give", pool="regular"):
    _, _, context, _, _, _ = env
    await route(env, ("give_all" if mode == "give" else "take_all") if scope != "single" else
                     ("give_resources" if mode == "give" else "take_resources"))
    state = context.user_data["admin_state"]
    if scope == "single":
        tokens = state["keyboard_tokens"]["admin:resource_adjust:country"]["values"]
        token = next(k for k, value in tokens.items() if value == "A & B")
        await route(env, f"resource_adjust:country:select:{token}")
    tokens = state["keyboard_tokens"]["admin:resource_adjust:resource"]["values"]
    value = {"pool": "cap_exempt", "resource": resource} if pool == "cap_exempt" else resource
    token = next(k for k, entry in tokens.items() if entry == value)
    await route(env, f"resource_adjust:resource:select:{token}")


async def submit(env, amount):
    config, db, context, _, message, _ = env
    update = SimpleNamespace(effective_user=message.from_user, effective_message=message, message=message)
    message.date = datetime.now(timezone.utc)
    message.text = amount
    await handle_text_message(update, context)


def pending(env):
    return env[2].user_data["admin_state"]["resource_preview"]


def preview_text(env):
    return env[2].bot.edit_message_text.await_args.args[0]


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
async def test_bulk_preview_confirm_notifications_reload_and_no_double_apply(tmp_path, language, mode):
    env = setup(tmp_path, language, mode)
    config, db, context, query, message, manager = env
    db.assign_player(1, "A & B")
    db.assign_player(2, "C")
    # Negative requests come from the action, even for negative expression results.
    await open_input(env, "steel", mode="take")
    before, disk = db.snapshot(), db.path.read_bytes()
    normal_disk = manager.normal.path.read_bytes()
    save = Mock(wraps=db._store.save)
    db._store.save = save
    await submit(env, "-(gems + 1); if steel >= 6")
    review = pending(env)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert context.bot.send_message.await_count == 0 and save.call_count == 0
    assert review["calculation"].deltas == {"A & B": -5, "C": -5}
    assert "-5" in preview_text(env) and "6 → 1" in preview_text(env)
    assert "A &amp; B" in preview_text(env)
    token = review["token"]
    await route(env, f"resource_adjust:confirm:{token}")
    assert save.call_count == 1
    after = db.snapshot()
    assert all(after["countries"][name]["resources"]["steel"] == 1 for name in ("A & B", "C"))
    assert context.bot.send_message.await_count == 2
    assert all("6 → 1" in call.kwargs["text"] for call in context.bot.send_message.await_args_list)
    facts = list(after["event_facts"].values())
    assert len(facts) == 2 and all(f["payload"]["requested_delta"] == -5 for f in facts)
    assert len({f["cause_id"] for f in facts}) == 1
    assert Database(path=db.path, remote_mirror=None).snapshot() == after
    await route(env, f"resource_adjust:confirm:{token}")
    assert db.snapshot() == after and save.call_count == 1
    if mode != "normal":
        assert manager.normal.path.read_bytes() == normal_disk


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("resource,pool,action,amount,requested,applied,after", [
    ("money", "regular", "give", "10", 10, 2, 12),
    ("money", "regular", "take", "50", -50, -10, 0),
    ("factories", "regular", "take", "50", -50, -2, 0),
    ("gems", "regular", "take", "10", -10, -10, -6),
    ("divisions", "regular", "give", "5", 5, 2, 17),
    ("divisions", "regular", "take", "12", -12, -12, 3),
    ("divisions", "cap_exempt", "give", "5", 5, 5, 10),
    ("divisions", "cap_exempt", "take", "=20", 15, 15, 20),
    ("ships", "cap_exempt", "give", "=0", -2, -2, 0),
])
async def test_single_is_immediate_and_reports_true_requested_applied(tmp_path, language, resource, pool, action, amount, requested, applied, after):
    env = setup(tmp_path, language)
    _, db, context, _, _, _ = env
    db.commit(lambda s: s["countries"]["A & B"].update(resource_caps={
        "money": {"min": 0, "max": 12}, "divisions": {"max": 12}, "gems": {"max": 3}}))
    await open_input(env, resource, "single", action, pool)
    await submit(env, amount)
    text = preview_text(env)
    assert f"{requested:+d} →" in text and f"{applied:+d}" in text
    assert "resource_preview" not in context.user_data.get("admin_state", {})
    fact = list(db.snapshot()["event_facts"].values())[-1]["payload"]
    assert (fact["requested_delta"], fact["applied_delta"], fact["after"]) == (requested, applied, after)
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()
    if resource in {"divisions", "ships"}:
        assert "5 →" in text or "2 →" in text
    if resource != "gems":
        assert "4 → 3" in text and "gems" in text


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_bulk_caps_floors_skips_and_collateral_reconciliation(tmp_path, language):
    env = setup(tmp_path, language)
    _, db, _, _, _, _ = env
    await open_input(env, "steel", mode="take")
    db.create_country("Disabled", {**country("Disabled"), "disabled_resources": ["steel"]})
    db.create_country("Zero", {**country("Zero"), "resources": {"steel": 0}})
    db.create_country("Condition", {**country("Condition"), "resources": {"steel": 1}})
    db.set_resource_cap("divisions", {"per_resource": {"steel": 1}})
    db.set_resource_cap("gems", {"max": 2})
    before = db.snapshot()
    await submit(env, "steel; if steel != 1")
    review = pending(env)
    assert db.snapshot() == before
    assert review["reasons"] == {"Disabled": "skip_disabled", "Zero": "skip_condition_zero", "Condition": "skip_condition_zero"}
    text = preview_text(env)
    assert "divisions" in text and "10 → 0" in text and "-10" in text
    assert "gems" in text and "4 → 2" in text
    assert "cap 0" in text if language == "en" else "ліміт 0" in text
    await route(env, f"resource_adjust:confirm:{review['token']}")
    for name in ("A & B", "C"):
        record = db.snapshot()["countries"][name]
        assert record["resources"]["steel"] == record["resources"]["divisions"] == 0
        assert record["cap_exempt"]["divisions"] == 5
        assert record["extra_resources"]["gems"] == 2
    assert db.snapshot()["countries"]["Disabled"] == before["countries"]["Disabled"]
    assert all(f["payload"]["resource"] == "steel" for f in db.snapshot()["event_facts"].values())


@pytest.mark.parametrize("change", ["balance", "caps", "modifier", "global", "disabled", "extra", "country", "move", "authority", "runtime_caps"])
async def test_stale_preview_requires_new_input_without_any_write(tmp_path, change):
    env = setup(tmp_path)
    _, db, context, query, _, _ = env
    await open_input(env)
    await submit(env, "gems + tension + 1")
    token = pending(env)["token"]
    def alter(s):
        a = s["countries"]["A & B"]
        if change == "balance": a["resources"]["money"] += 1
        elif change == "caps": a["resource_caps"] = {"money": {"max": 15}}
        elif change == "modifier": a["modifiers"]["division_cap_multiplier"] = 2
        elif change == "global": s["global_variables"]["tension"] += 1
        elif change == "disabled": a["disabled_resources"] = ["money"]
        elif change == "extra": a["extra_resources"]["gems"] += 1
        elif change == "country": s["countries"]["New"] = country("New")
        elif change == "move": s["global_variables"]["move_number"] += 1
        elif change == "authority": s["admins"] = []
    db.commit(alter)
    if change == "runtime_caps":
        env[0].resource_caps = {"money": {"max": 12}}
    before, disk = db.snapshot(), db.path.read_bytes()
    save = Mock(wraps=db._store.save)
    db._store.save = save
    await route(env, f"resource_adjust:confirm:{token}")
    assert db.snapshot() == before and db.path.read_bytes() == disk and save.call_count == 0
    if change != "authority":
        assert context.user_data["awaiting_input"]["handler"] == "resource_adjust"
        assert "resource_preview" not in context.user_data["admin_state"]
        await submit(env, "1")
        assert pending(env)["token"] != token


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
async def test_cancel_and_failed_write_never_commit_or_notify(tmp_path, language, mode, monkeypatch):
    env = setup(tmp_path, language, mode)
    _, db, context, query, _, _ = env
    await open_input(env)
    await submit(env, "5")
    token = pending(env)["token"]
    before, disk = db.snapshot(), db.path.read_bytes()
    await route(env, f"resource_adjust:cancel:{token}")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert "admin_state" not in context.user_data and context.bot.send_message.await_count == 0
    await route(env, f"resource_adjust:confirm:{token}")
    assert db.snapshot() == before
    await open_input(env)
    await submit(env, "5")
    token = pending(env)["token"]
    with monkeypatch.context() as patch:
        patch.setattr(db._store, "save", Mock(side_effect=OSError("disk full")))
        await route(env, f"resource_adjust:confirm:{token}")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert context.bot.send_message.await_count == 0
    assert "resource_preview" not in context.user_data["admin_state"]
    await submit(env, "5")
    await route(env, f"resource_adjust:confirm:{pending(env)['token']}")
    assert db.snapshot()["countries"]["A & B"]["resources"]["money"] == 15


@pytest.mark.parametrize("origin,destination", list(permutations(MODES, 2)))
async def test_mode_switch_invalidates_review_and_old_callback(tmp_path, origin, destination):
    env = setup(tmp_path, mode=origin)
    config, db, context, query, _, manager = env
    await open_input(env)
    await submit(env, "5")
    token = pending(env)["token"]
    before, disk = db.snapshot(), db.path.read_bytes()
    manager.switch(context.application, actor_user_id=20, mode=destination)
    active_before = manager.active.snapshot()
    await handle_admin_actions(query, f"resource_adjust:confirm:{token}", context, manager.runtime.config, manager.active)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert manager.active.snapshot() == active_before
    assert "resource_preview" not in context.user_data.get("admin_state", {})


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("scope,pool,resource,topic", [
    ("all", "regular", "money", "resource_adjust_bulk"),
    ("single", "regular", "gems", "resource_adjust_single"),
    ("single", "cap_exempt", "divisions", "resource_adjust_exempt"),
])
async def test_context_help_back_preserves_selection_and_input_grammar(tmp_path, language, scope, pool, resource, topic):
    env = setup(tmp_path, language)
    _, db, context, query, _, _ = env
    await open_input(env, resource, scope, pool=pool)
    before, disk = db.snapshot(), db.path.read_bytes()
    state = context.user_data["admin_state"]
    selection = (state.get("country"), state["resource"], state["pool"], deepcopy(context.user_data["awaiting_input"]))
    assert "admin:resource_adjust:help" in callbacks(query.edit_message_text)
    await route(env, "resource_adjust:help")
    text = query.edit_message_text.await_args.args[0]
    translate = state["translator"]
    assert admin_help_text(translate, topic) in text
    assert len(text.encode("utf-16-le")) // 2 <= 4096
    token = next(k for k,v in state["keyboard_tokens"]["help_topics"]["values"].items() if v == "back")
    await route(env, f"admin:help_topic:{token}")
    assert (state.get("country"), state["resource"], state["pool"], context.user_data["awaiting_input"]) == selection
    assert db.snapshot() == before and db.path.read_bytes() == disk
    amount = "=10" if pool == "cap_exempt" else "(factories + 2) * 3; if steel >= 2" if scope == "all" else "-5"
    await submit(env, amount)
    if scope == "all":
        assert pending(env)["calculation"].deltas == {"A & B": 12, "C": 12}
    else:
        assert db.snapshot() != before


@pytest.mark.parametrize("value,valid,expected", [(4.0, True, 4), (4 + 1e-10, True, 4),
    (2.5, False, None), (float("inf"), False, None), (float("nan"), False, None)])
def test_existing_integer_tolerance_is_preserved(value, valid, expected):
    if valid:
        assert _normalize_expression_result(value) == expected
    else:
        with pytest.raises(ValueError): _normalize_expression_result(value)


@pytest.mark.parametrize("language", ["en", "uk"])
def test_help_examples_use_actual_grammars(tmp_path, language):
    env = setup(tmp_path, language)
    state = env[1].snapshot()
    translate = env[2].application.bot_data["i18n"].get_translator(language)
    allowed, globals_ = _resource_expression_identifiers(state)
    variables = _resource_expression_variables(state["countries"]["A & B"], allowed, globals_)
    text = "\n".join(topic_text(translate, topic) for topic in help_topics("resource_adjust_bulk"))
    examples = [unescape(x) for x in re.findall(r"<code>(.*?)</code>", text)]
    for example in examples:
        if example in {"5", "(factories + 2) * 3", "steel / 2"} or "; if " in example:
            expression, condition = _split_adjustment_input(example)
            _normalize_expression_result(_evaluate_resource_expression(expression, variables, allowed))
            if condition:
                assert _evaluate_condition_expression(_parse_condition_expression(condition, allowed), variables)
    with pytest.raises(ValueError):
        _normalize_expression_result(_evaluate_resource_expression("5 / 2", variables, allowed))


@pytest.mark.parametrize("text", ["5 / 2", "money ** 2", "unknown + 2", "5; if steel > -1", "5; if steel > money", "=10"])
async def test_invalid_bulk_grammar_never_creates_preview_or_mutates(tmp_path, text):
    env = setup(tmp_path)
    await open_input(env)
    before, disk = env[1].snapshot(), env[1].path.read_bytes()
    await submit(env, text)
    assert env[1].snapshot() == before and env[1].path.read_bytes() == disk
    assert "resource_preview" not in env[2].user_data["admin_state"]
    assert "awaiting_input" in env[2].user_data


async def test_long_preview_paginates_every_country_and_confirms_only_final_page(tmp_path):
    env = setup(tmp_path, "uk")
    _, db, context, query, _, _ = env
    for index in range(70):
        name = f"Long & <country> {index}" + " X" * 25
        db.create_country(name, country(name))
    await open_input(env, "divisions")
    before = db.snapshot()
    await submit(env, "1")
    review = pending(env)
    assert not any(":confirm:" in c for c in callbacks(context.bot.edit_message_text))
    visible = preview_text(env)
    next_page = next(c for c in callbacks(context.bot.edit_message_text) if ":preview:" in c and c.endswith(":1"))
    # Walk saved preview pages through the actual route.
    page = 1
    while next_page:
        await route(env, next_page)
        text = query.edit_message_text.await_args.args[0]
        visible += text
        assert len(text.encode("utf-16-le")) // 2 <= 4096
        assert all(len(c.encode()) <= 64 for c in callbacks(query.edit_message_text))
        page += 1
        next_page = next((c for c in callbacks(query.edit_message_text) if c.endswith(":" + str(page)) and ":preview:" in c), None)
    assert all(escape(f"Long & <country> {index}" + " X" * 25) in visible for index in range(70))
    assert "&lt;country&gt;" in visible
    assert any(":confirm:" in c for c in callbacks(query.edit_message_text))
    assert db.snapshot() == before
    await route(env, f"resource_adjust:confirm:{review['token']}")
    assert all(c["resources"]["divisions"] == 11 for c in db.snapshot()["countries"].values())


async def test_service_guard_is_inside_transaction_and_failure_can_retry(tmp_path, monkeypatch):
    env = setup(tmp_path)
    config, db, _, _, _, _ = env
    service = AdminResourceService(db)
    preview = service.preview_many(snapshot=db.snapshot(), resource="money", deltas={"A & B": 5}, caps={})
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(db._store, "save", Mock(side_effect=OSError("failed")))
        with pytest.raises(OSError): service.confirm_many(preview, caps={}, config=config, actor_id=ADMIN)
    assert not preview.consumed and db.snapshot() == before and db.path.read_bytes() == disk
    # Change authority after preview but before entering the commit mutator.
    db.remove_admin(ADMIN)
    before = db.snapshot()
    with pytest.raises(StaleResourcePreview): service.confirm_many(preview, caps={}, config=config, actor_id=ADMIN)
    assert db.snapshot() == before


async def test_service_preview_uses_same_two_pass_caps_and_preserves_recovery_semantics(tmp_path):
    env = setup(tmp_path)
    _, db, _, _, _, _ = env
    caps = {"divisions": {"per_resource": {"steel": 1}}}
    before, disk = db.snapshot(), db.path.read_bytes()
    service = AdminResourceService(db)
    preview = service.preview_many(snapshot=before, resource="steel", deltas={"A & B": -5, "C": -5}, caps=caps)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert preview.after["event_facts"] == before["event_facts"]
    assert preview.after["event_fact_coverage"] == before["event_fact_coverage"]
    assert not preview.after["trigger_occurrences"]
    service.adjust_many(resource="steel", delta=-5, caps=caps, gameplay=False)
    assert db.snapshot()["countries"] == preview.after["countries"]
    assert db.snapshot()["event_facts"] == before["event_facts"]
    assert db.snapshot()["event_fact_coverage"]["status"] == "incomplete_before_cutover"


@pytest.mark.parametrize("kind", ["zero", "disabled", "condition"])
async def test_all_skipped_preview_is_read_only_and_has_no_confirm(tmp_path, kind):
    env = setup(tmp_path)
    _, db, context, query, _, _ = env
    await open_input(env)
    if kind == "disabled":
        db.commit(lambda s: [c.update(disabled_resources=["money"]) for c in s["countries"].values()])
    before, disk = db.snapshot(), db.path.read_bytes()
    await submit(env, "0" if kind == "zero" else "5; if money > 100" if kind == "condition" else "5")
    review = pending(env)
    assert review["calculation"].applied == 0
    assert set(review["reasons"]) == {"A & B", "C"}
    assert not any(":confirm:" in c for c in callbacks(context.bot.edit_message_text))
    await route(env, f"resource_adjust:confirm:{review['token']}")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    await route(env, f"resource_adjust:cancel:{review['token']}")
    assert "admin_state" not in context.user_data


@pytest.mark.parametrize("change", ["input", "actor", "old_token", "reload"])
async def test_confirmation_binds_inputs_actor_token_and_database_identity(tmp_path, change):
    env = setup(tmp_path)
    config, db, context, query, _, _ = env
    db.add_admin(11)
    await open_input(env)
    await submit(env, "5")
    review = pending(env)
    token = review["token"]
    if change == "input": context.user_data["admin_state"]["mode"] = "take"
    elif change == "actor": query.from_user.id = 11
    elif change == "old_token":
        await open_input(env)
        await submit(env, "7")
    elif change == "reload":
        reloaded = Database(path=db.path, remote_mirror=None)
        with pytest.raises(StaleResourcePreview):
            AdminResourceService(reloaded).confirm_many(review["calculation"], caps={}, config=config, actor_id=ADMIN)
    before, disk = db.snapshot(), db.path.read_bytes()
    if change != "reload": await route(env, f"resource_adjust:confirm:{token}")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    if change == "old_token":
        await route(env, f"resource_adjust:confirm:{pending(env)['token']}")
        assert db.snapshot()["countries"]["A & B"]["resources"]["money"] == 17


async def test_concurrent_service_confirmations_commit_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    env = setup(tmp_path)
    config, db, _, _, _, _ = env
    service = AdminResourceService(db)
    preview = service.preview_many(snapshot=db.snapshot(), resource="money", deltas={"A & B": 5}, caps={})
    def confirm():
        try:
            service.confirm_many(preview, caps={}, config=config, actor_id=ADMIN)
            return "applied"
        except StaleResourcePreview:
            return "stale"
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: confirm(), range(2)))
    assert sorted(outcomes) == ["applied", "stale"]
    assert db.snapshot()["countries"]["A & B"]["resources"]["money"] == 15
    assert len(db.snapshot()["event_facts"]) == 1


@pytest.mark.parametrize("scope", ["all", "single"])
async def test_preview_and_direct_result_do_not_create_or_conflate_trigger_rewards(tmp_path, scope):
    from bot.application.triggers import TriggerService
    env = setup(tmp_path)
    _, db, context, _, _, _ = env
    TriggerService(db).save(actor_user_id=ADMIN, candidate={
        "name": "Reward", "enabled": True, "conditions": [],
        "source": {"kind": "resource_gain", "country": "A & B", "resource": "money",
            "pool": "regular", "source_kinds": ["admin_resource"], "threshold": 5,
            "accumulation": "positive_applied_per_move", "repeat": "each_threshold"},
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 7}]},
    })
    await open_input(env, "money", scope)
    before, disk = db.snapshot(), db.path.read_bytes()
    await submit(env, "5")
    if scope == "all":
        assert db.snapshot() == before and db.path.read_bytes() == disk
        assert not db.snapshot()["trigger_occurrences"]
        assert "10 → 15" in preview_text(env)
        await route(env, f"resource_adjust:confirm:{pending(env)['token']}")
    else:
        assert "10 → 15" in preview_text(env)
        assert "10 → 22" not in preview_text(env)
    assert db.snapshot()["countries"]["A & B"]["resources"]["money"] == 22
    assert len(db.snapshot()["trigger_occurrences"]) == 1
    direct = [f["payload"] for f in db.snapshot()["event_facts"].values()
              if f["source"]["kind"] == "admin_resource"]
    assert all(f["applied_delta"] == 5 for f in direct)


@pytest.mark.parametrize("scope,pool,amount", [("all", "regular", "divisions + 1"),
    ("single", "regular", "16"), ("single", "cap_exempt", "6")])
async def test_insufficient_military_pool_rejects_without_partial_adjustment(tmp_path, scope, pool, amount):
    env = setup(tmp_path)
    _, db, context, _, _, _ = env
    await open_input(env, "divisions", scope, "take", pool)
    before, disk = db.snapshot(), db.path.read_bytes()
    await submit(env, amount)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert "resource_preview" not in context.user_data["admin_state"]


async def test_lost_single_admin_rejects_at_mutation_time(tmp_path):
    env = setup(tmp_path)
    config, db, context, _, message, _ = env
    await open_input(env, "money", "single")
    db.remove_admin(ADMIN)
    before, disk = db.snapshot(), db.path.read_bytes()
    # Direct call exercises the mutation boundary independently of ingress authorization.
    await _apply_resource_adjustment(context, config, db, "5", message)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert "admin_state" not in context.user_data


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
async def test_immediate_exempt_set_isolated_in_each_mode(tmp_path, language, mode):
    env = setup(tmp_path, language, mode)
    _, db, context, _, _, manager = env
    await open_input(env, "divisions", "single", pool="cap_exempt")
    normal_disk = manager.normal.path.read_bytes()
    await submit(env, "=25")
    assert db.snapshot()["countries"]["A & B"]["cap_exempt"]["divisions"] == 25
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()
    if mode != "normal": assert manager.normal.path.read_bytes() == normal_disk
    assert "resource_preview" not in context.user_data.get("admin_state", {})


async def test_single_write_failure_keeps_input_and_balances_for_retry(tmp_path, monkeypatch):
    env = setup(tmp_path)
    _, db, context, _, _, _ = env
    await open_input(env, "money", "single")
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(db._store, "save", Mock(side_effect=OSError("disk failed")))
        with pytest.raises(OSError): await submit(env, "5")
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert context.user_data["awaiting_input"]["handler"] == "resource_adjust"
    assert context.bot.send_message.await_count == 0
    await submit(env, "5")
    assert db.snapshot()["countries"]["A & B"]["resources"]["money"] == 15


async def test_compatibility_bulk_disabled_override_and_full_cap_clamp(tmp_path):
    env = setup(tmp_path)
    config, db, _, _, _, _ = env
    db.commit(lambda s: s["countries"]["A & B"].update(disabled_resources=["money"], resource_caps={"money": {"max": 10}}))
    service = AdminResourceService(db)
    preview = service.preview_many(snapshot=db.snapshot(), resource="money",
        deltas={"A & B": 5, "C": 5}, caps={}, skip_disabled=False)
    assert preview.applied == 2
    assert preview.after["countries"]["A & B"]["resources"]["money"] == 10
    service.confirm_many(preview, caps={}, config=config, actor_id=ADMIN)
    facts = [f for f in db.snapshot()["event_facts"].values() if f["country"] == "A & B"]
    assert len(facts) == 1 and facts[0]["payload"]["applied_delta"] == 0
    with pytest.raises(StaleResourcePreview): service.confirm_many(preview, caps={}, config=config, actor_id=ADMIN)
