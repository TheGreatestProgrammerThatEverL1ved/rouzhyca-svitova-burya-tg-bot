"""G10a durable capture only: synthetic local state, no live storage/transport."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from bot.application.admin_globals import AdminGlobalService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.notification_maintenance import NotificationMaintenanceService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.database import Database
from bot.domain.event_facts import reconcile_caps, resource_change
from bot.domain.private_notifications import NotificationValidationError, validate_extension
from bot.persistence import JsonStore


def _world(tmp_path, mode="normal"):
    db = Database(path=tmp_path / f"{mode}.json", remote_mirror=None, database_mode=mode)
    for name, money in (("A", 30), ("B", 40), ("C", 50)):
        db.create_country(name, {
            "resources": {"money": money, "happiness": 80, "factories": 0,
                          "military_factories": 0, "shipyards": 0,
                          "divisions": 0, "ships": 0, "steel": 100, "oil": 100},
            "extra_resources": {}, "players": [], "modifiers": {},
            "disabled_resources": [], "deals": [],
        })
    db.commit(lambda state: state.update(sysadmins=[900], admins=[901]))
    for user_id, countries in ((101, ["A"]), (102, ["B"]), (103, ["A", "B"])):
        db.register_player(user_id)
        for country in countries:
            db.add_player_country(user_id, country)
    # Canonical unregistered reservation, plus a misleading country reverse roster.
    def reserve(state):
        state["players"]["104"] = {"user_id": 104, "registered": False, "countries": ["A"]}
        state["countries"]["A"]["players"].extend([104, 105, 102, 900, 901])
    db.commit(reserve)
    return db


def _activate(db, **overrides):
    ext = db.snapshot().get("private_notifications")
    arguments = dict(actor_user_id=900, target_path=db.path, target_mode=db.database_mode,
                     expected_instance_id=ext["instance_id"] if ext else None,
                     expected_cutover=deepcopy(ext["cutovers"].get("wt")) if ext else None)
    arguments.update(overrides)
    return NotificationMaintenanceService(db).activate_wt(**arguments)


def _groups(db):
    return list(db.snapshot()["private_notifications"]["groups"].values())


def _reload(db, mode=None):
    return Database(path=db.path, remote_mirror=None, database_mode=mode or db.database_mode)


def _assert_original(db, snapshot, disk):
    assert db.snapshot() == snapshot
    assert db.path.read_bytes() == disk
    assert db._pending_transaction_original is None


def test_legacy_activation_is_explicit_prospective_authorized_and_reload_safe(tmp_path):
    db = _world(tmp_path)
    db.update_global({"tension": 25})
    historical = db.snapshot()
    assert "private_notifications" not in historical
    assert "private_notifications" not in _reload(db).snapshot()
    for actor in (101, 901, True):
        with pytest.raises(PermissionError):
            _activate(db, actor_user_id=actor)
    ext = _activate(db)
    assert ext["cutovers"]["wt"]["after_event_fact_sequence"] == historical["sequence"]["event_fact_id"]
    assert ext["groups"] == {} and ext["next_group_sequence"] == 1
    assert _reload(db).snapshot()["private_notifications"] == ext
    assert {key: value for key, value in db.snapshot().items() if key != "private_notifications"} == historical
    assert _activate(db) == ext  # Exact expectation is idempotent, including bytes.
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError, match="stale"):
        _activate(db, expected_instance_id=None, expected_cutover=None)
    with pytest.raises(ValueError, match="stale"):
        _activate(db, expected_cutover={})
    with pytest.raises(ValueError, match="target"):
        _activate(db, target_mode="testing")
    with pytest.raises(ValueError, match="target"):
        _activate(db, target_path=tmp_path / "other.json")
    _assert_original(db, before, disk)
    db.update_global({"tension": 50})
    assert {group["content"]["source"]["id"] for group in _groups(db)} == {"50"}
    assert len(_groups(db)) == 3


@pytest.mark.parametrize("failure", ["save", "serialization"])
def test_activation_save_failure_rolls_back_identity_cutover_and_bytes(tmp_path, monkeypatch, failure):
    db = _world(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    if failure == "save":
        monkeypatch.setattr(db._store, "save", Mock(side_effect=OSError("save")))
    else:
        monkeypatch.setattr("bot.persistence.json.dump", Mock(side_effect=TypeError("serialization")))
    with pytest.raises((OSError, TypeError)):
        _activate(db)
    _assert_original(db, before, disk)


@pytest.mark.parametrize("ingress", ["automatic", "admin", "manual", "move", "scheduled"])
def test_all_wt_ingresses_capture_actual_losses_and_canonical_frozen_recipients(tmp_path, ingress):
    db = _world(tmp_path)
    if ingress == "move":
        db.upsert_control_decision("A", {"number": 1, "name": "WT", "max_uses": 1,
                                         "global_changes": {"tension": 25}})
        assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    if ingress == "scheduled":
        db.create_scheduled_effect({"id": "wt-scheduled", "name": "WT", "enabled": True,
                                    "scope": "global", "start_move": 1, "every_moves": 1,
                                    "global_changes": {"tension": 25}})
    _activate(db)
    if ingress == "automatic":
        db.update_global({"tension": 25})
    elif ingress == "admin":
        AdminGlobalService(db).set_value("tension", 25, actor_id=901)
    elif ingress == "manual":
        assert WtRuleService(db).fire(actor_user_id=901, threshold="25", expected_revision=1) == "fired"
    else:
        MoveService(db).progress(caps={}, expected_move=1)
    groups = _groups(db)
    assert len(groups) == 3
    for group, country, recipients, applied in zip(groups, "ABC", ([101, 103], [102, 103], []), (-30, -40, -50)):
        content = group["content"]
        assert content["country"] == country
        assert content["recipient_ids"] == recipients
        assert set(content["recipient_evidence"]) == {str(user_id) for user_id in recipients}
        assert content["receipt"] == db.snapshot()["wt_threshold_receipts"]["25"]
        assert content["source"]["revision"] == 1
        assert content["source_metadata"]["firing"] == ("manual" if ingress == "manual" else "automatic")
        assert content["changes"] == [{"fact_id": content["fact_ids"][0], "resource": "money",
                                       "pool": "regular", "before": -applied, "after": 0,
                                       "requested_delta": -100, "applied_delta": applied}]
        assert all(row["status"] == "pending" and row["attempt_count"] == 0
                   for row in group["transport"]["recipients"].values())
        if ingress == "admin":
            assert content["cause_id"].startswith("admin_global:901:")
        if ingress == "manual":
            assert content["cause_id"] == "admin:901:wt:25"
    assert db.snapshot()["world_war"] == 0
    assert _reload(db).snapshot()["private_notifications"] == db.snapshot()["private_notifications"]


def test_multiple_thresholds_aggregate_pools_zero_changes_falling_wt_and_no_replay(tmp_path):
    db = _world(tmp_path)
    _activate(db)
    db.update_global({"tension": 100})
    groups = _groups(db)
    assert len(groups) == 12
    arms = [group["content"] for group in groups if group["content"]["source"]["id"] == "75"]
    assert len(arms) == 3
    for content in arms:
        assert [(row["resource"], row["pool"], row["applied_delta"]) for row in content["changes"]] == [
            ("divisions", "aggregate", 20), ("ships", "aggregate", 10)]
    for group in groups:
        assert all(row["applied_delta"] != 0 for row in group["content"]["changes"])
    before = db.snapshot()["private_notifications"]
    db.update_global({"tension": 0})
    db.update_global({"tension": 100})
    assert WtRuleService(db).fire(actor_user_id=900, threshold="25", expected_revision=1) == "already_fired"
    db = _reload(db)
    db.commit(lambda state: state["settings"].update(default_language="uk"))
    assert db.snapshot()["private_notifications"] == before
    db.commit(lambda state: state["players"]["101"].update(registered=False, countries=["B"]))
    validate_extension(db.snapshot(), mode="normal")
    assert _groups(db)[0]["content"]["recipient_ids"] == [101, 103]


def test_zero_applied_and_unrelated_facts_have_no_groups(tmp_path):
    db = _world(tmp_path)
    db.commit(lambda state: [country["resources"].update(money=0) for country in state["countries"].values()])
    _activate(db)
    db.update_global({"tension": 25})
    def unrelated(state):
        resource_change(state, source_kind="admin_resource", source_id="operation", cause_id="admin:901",
                        country="A", resource="money", before=0, after=1, requested_delta=1)
        state["countries"]["A"]["resources"]["money"] = 1
    db.commit(unrelated)
    assert _groups(db) == []
    assert len(db.snapshot()["event_facts"]) == 4
    assert db.snapshot()["private_notifications"]["next_group_sequence"] == 1


def test_wt_trigger_descendants_complete_before_projection_and_are_not_wt_content(tmp_path, monkeypatch):
    db = _world(tmp_path)
    result = TriggerService(db).save(actor_user_id=901, candidate={
        "name": "WT child", "enabled": True,
        "source": {"kind": "wt_threshold_fired", "country": "A", "threshold": "25"},
        "conditions": [], "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 7},
            {"type": "add_global", "name": "tension", "value": 25}]},
    })
    assert result.status == "created"
    _activate(db)
    from bot.application import private_notifications
    original_project = private_notifications.project_wt_notifications
    observations = []
    def project(state, previous, **kwargs):
        observations.append(deepcopy(state))
        return original_project(state, previous, **kwargs)
    monkeypatch.setattr(private_notifications, "project_wt_notifications", project)
    db.update_global({"tension": 25})
    assert len(observations) == 1
    assert observations[0]["countries"]["A"]["resources"]["money"] == 7
    assert set(observations[0]["wt_threshold_receipts"]) == {"25", "50"}
    assert len(observations[0]["trigger_occurrences"]) == 1
    assert len(_groups(db)) == 6
    assert {group["content"]["source"]["id"] for group in _groups(db)} == {"25", "50"}
    assert all(row["resource"] != "money" or row["applied_delta"] < 0
               for group in _groups(db) for row in group["content"]["changes"])


def _positive_threshold(db):
    db.commit(lambda state: state.update(wt_thresholds={"25": {"revision": 3, "effects": {"money": 100}}}))


@pytest.mark.parametrize("policy", [{"max": 60}, {"per_resource": {"steel": 0.6}}], ids=["fixed", "ratio"])
def test_next_move_uses_final_cap_reconciled_actual_facts(tmp_path, policy):
    db = _world(tmp_path)
    _positive_threshold(db)
    db.set_resource_cap("money", policy)
    db.upsert_control_decision("A", {"number": 1, "name": "WT", "max_uses": 1,
                                     "global_changes": {"tension": 25}})
    DecisionWarService(db).select_decision(country="A", number=1)
    _activate(db)
    MoveService(db).progress(caps={}, expected_move=1)
    assert [group["content"]["changes"][0]["applied_delta"] for group in _groups(db)] == [30, 20, 10]
    assert all(group["content"]["source"]["revision"] == 3 for group in _groups(db))


def _reconcile_pending(state):
    haircuts = {}
    for name, country in state["countries"].items():
        before = country["resources"]["money"]
        country["resources"]["money"] = 60
        haircuts[name, "money"] = before - 60
    reconcile_caps(state, since_sequence=0, haircuts=haircuts)


@pytest.mark.parametrize("boundary", ["batch", "deferred"])
def test_nested_and_deferred_projection_once_after_later_fact_reconciliation(tmp_path, monkeypatch, boundary):
    db = _world(tmp_path)
    _positive_threshold(db)
    _activate(db)
    disk = db.path.read_bytes()
    from bot.application import private_notifications
    project = Mock(wraps=private_notifications.project_wt_notifications)
    monkeypatch.setattr(private_notifications, "project_wt_notifications", project)
    save = Mock(wraps=db._store.save)
    monkeypatch.setattr(db._store, "save", save)
    if boundary == "batch":
        with db.batch_update():
            db.update_global({"tension": 25})
            with db.batch_update():
                db.commit(_reconcile_pending)
            assert _groups(db) == [] and db.path.read_bytes() == disk
            project.assert_not_called()
            save.assert_not_called()
    else:
        db.commit(lambda state: state["global_variables"].update(tension=25), defer_sync=True)
        db.commit(_reconcile_pending, defer_sync=True)
        assert _groups(db) == [] and db.path.read_bytes() == disk
        project.assert_not_called()
        save.assert_not_called()
        db.commit(lambda state: None)
    assert project.call_count == save.call_count == 1
    assert [group["content"]["changes"][0]["applied_delta"] for group in _groups(db)] == [30, 20, 10]
    assert db.snapshot()["sequence"]["event_fact_id"] == 3
    assert _reload(db).snapshot()["private_notifications"] == db.snapshot()["private_notifications"]


@pytest.mark.parametrize("writer", ["next_trade_id", "set_player_language", "get_default_language", "direct"])
def test_passive_compatibility_flush_finalizes_deferred_gameplay(tmp_path, writer):
    db = _world(tmp_path)
    _activate(db)
    db.commit(lambda state: state["global_variables"].update(tension=25), defer_sync=True)
    if writer == "next_trade_id":
        db.next_trade_id()
    elif writer == "set_player_language":
        db.set_player_language(101, "uk")
    elif writer == "get_default_language":
        db._data["settings"]["default_language"] = None
        db.get_default_language()
    else:
        pending, disk = db.snapshot(), db.path.read_bytes()
        with pytest.raises(RuntimeError, match="finalization"):
            db._write()
        assert db.snapshot() == pending and db.path.read_bytes() == disk
        db.commit(lambda state: None)
    assert len(_groups(db)) == 3
    assert _reload(db).snapshot()["private_notifications"] == db.snapshot()["private_notifications"]


@pytest.mark.parametrize("boundary", ["single", "batch", "deferred", "deferred_batch", "passive"])
@pytest.mark.parametrize("failure", ["save", "serialization", "projector", "validation"])
def test_failure_restores_all_gameplay_facts_receipts_ids_and_original_bytes(tmp_path, monkeypatch, boundary, failure):
    db = _world(tmp_path)
    _activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    if boundary in {"deferred", "deferred_batch", "passive"}:
        db.commit(lambda state: state["global_variables"].update(tension=25), defer_sync=True)
    if failure == "save":
        monkeypatch.setattr(db._store, "save", Mock(side_effect=OSError("save")))
    elif failure == "serialization":
        monkeypatch.setattr("bot.persistence.json.dump", Mock(side_effect=TypeError("serialization")))
    else:
        from bot.application import private_notifications
        project = private_notifications.project_wt_notifications
        def fail(state, previous, **kwargs):
            project(state, previous, **kwargs)
            if failure == "validation":
                state["private_notifications"]["next_group_sequence"] = 1
                validate_extension(state, mode="normal")
            raise RuntimeError("projector")
        monkeypatch.setattr(private_notifications, "project_wt_notifications", fail)
    with pytest.raises((OSError, TypeError, RuntimeError, NotificationValidationError)):
        if boundary in {"batch", "deferred_batch"}:
            with db.batch_update():
                with db.batch_update():
                    db.update_global({"tension": 50})
        elif boundary == "passive":
            db.next_trade_id()
        else:
            db.update_global({"tension": 50})
    _assert_original(db, before, disk)


def test_outer_batch_rollback_and_pending_deferred_savepoint(tmp_path):
    db = _world(tmp_path)
    _activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(RuntimeError):
        with db.batch_update():
            db.update_global({"tension": 25})
            with db.batch_update():
                db.update_global({"tension": 50})
                raise RuntimeError("abort")
    _assert_original(db, before, disk)
    db.commit(lambda state: state["global_variables"].update(tension=25), defer_sync=True)
    deferred = db.snapshot()
    with pytest.raises(RuntimeError):
        with db.batch_update():
            db.update_global({"tension": 50})
            raise RuntimeError("abort later batch")
    assert db.snapshot() == deferred and db.path.read_bytes() == disk
    db.commit(lambda state: None)
    assert len(_groups(db)) == 3


def test_activation_and_replacement_refuse_unflushed_gameplay_without_losing_facts(tmp_path):
    db = _world(tmp_path)
    disk = db.path.read_bytes()
    db.commit(lambda state: state["global_variables"].update(tension=25), defer_sync=True)
    deferred = db.snapshot()
    with pytest.raises(ValueError, match="durable"):
        _activate(db)
    with pytest.raises(ValueError, match="durable"):
        db.replace_data(deferred)
    assert db.snapshot() == deferred and db.path.read_bytes() == disk
    db.commit(lambda state: None)
    _activate(db)
    assert _groups(db) == []


def test_concurrent_manual_and_automatic_threshold_attempts_allocate_one_intent_per_country(tmp_path):
    db = _world(tmp_path)
    _activate(db)
    def attempt(index):
        if index % 2:
            return WtRuleService(db).fire(actor_user_id=900, threshold="25", expected_revision=1)
        db.update_global({"tension": 25})
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(attempt, range(16)))
    assert len(_groups(db)) == 3
    assert db.snapshot()["private_notifications"]["next_group_sequence"] == 4
    assert db.snapshot()["sequence"]["event_fact_id"] == 3
    db = _reload(db)
    db.update_global({"tension": 25})
    assert len(_groups(db)) == 3


def test_projection_does_not_change_gameplay_or_facts(tmp_path):
    enabled = _world(tmp_path / "enabled")
    disabled = _world(tmp_path / "disabled")
    _activate(enabled)
    for db in (enabled, disabled):
        with db.batch_update():
            db.update_global({"tension": 100}, cause_id="same-cause")
            db.update_global({"tension": 0})
    actual = enabled.snapshot()
    actual.pop("private_notifications")
    assert actual == disabled.snapshot()


def _mutate_extension(db, mutate):
    state = db.snapshot()
    mutate(state["private_notifications"])
    db.path.write_text(json.dumps(state), encoding="utf-8")
    return state["private_notifications"]


def _duplicate_group(ext):
    first = next(iter(ext["groups"].values()))
    copied = deepcopy(first)
    number = ext["next_group_sequence"]
    group_id = f"notice:{ext['instance_id'][3:]}:{number}"
    copied["content"]["id"] = group_id
    ext["groups"][group_id] = copied
    ext["next_group_sequence"] += 1


def _first(ext):
    return next(iter(ext["groups"].values()))


@pytest.mark.parametrize("damage", [
    lambda ext: ext.update(schema_version=99),
    lambda ext: ext.update(schema_version=True),
    lambda ext: ext.update(instance_id="db:broken"),
    lambda ext: ext.update(mode="testing"),
    lambda ext: ext.update(next_group_sequence=1),
    lambda ext: ext.update(next_group_sequence=True),
    lambda ext: ext["cutovers"]["wt"].update(after_event_fact_sequence=100000),
    lambda ext: ext["cutovers"]["wt"].update(actor_user_id=True),
    lambda ext: ext["cutovers"]["wt"].update(move=999),
    lambda ext: ext["cutovers"]["wt"].update(epoch_id="bad"),
    lambda ext: ext["cutovers"].update(sources={}),
    lambda ext: _first(ext)["content"].update(schema_version=99),
    lambda ext: _first(ext)["content"].update(cutover_epoch="cut:" + "0" * 32),
    lambda ext: _first(ext)["content"].update(id="notice:bad:1"),
    lambda ext: _first(ext)["content"].update(mode="showcase"),
    lambda ext: _first(ext)["content"]["source"].update(revision=999),
    lambda ext: _first(ext)["content"]["source"].update(occurrence_id="wt_threshold:50"),
    lambda ext: _first(ext)["content"].update(cause_id="other-cause"),
    lambda ext: _first(ext)["content"]["receipt"].update(source={}),
    lambda ext: _first(ext)["content"]["receipt"].update(revision=True),
    lambda ext: _first(ext)["content"]["source_metadata"].update(threshold=True),
    lambda ext: _first(ext)["content"].update(country="B"),
    lambda ext: _first(ext)["content"].update(fact_ids=["event:999"]),
    lambda ext: _first(ext)["content"]["changes"][0].update(applied_delta=-100),
    lambda ext: _first(ext)["content"]["changes"][0].update(pool="aggregate"),
    lambda ext: _first(ext)["content"]["changes"][0].update(before=True),
    lambda ext: _first(ext)["content"].update(recipient_ids=[101, 101]),
    lambda ext: _first(ext)["content"].update(recipient_ids=[True]),
    lambda ext: _first(ext)["content"]["recipient_evidence"]["101"].update(registered=False),
    lambda ext: _first(ext)["content"]["recipient_evidence"]["101"].update(country="B"),
    lambda ext: _first(ext)["transport"]["recipients"].update({"900": {"status": "pending"}}),
    lambda ext: _first(ext)["transport"]["recipients"]["101"].update(status="confirmed"),
    lambda ext: _first(ext)["transport"]["recipients"]["101"].update(attempt_count=1),
    lambda ext: _first(ext)["transport"]["recipients"]["101"].update(lease={"token": "bad"}),
    _duplicate_group,
], ids=["unsupported-root", "boolean-version", "instance", "mode", "sequence", "boolean-sequence",
         "cutover-future", "cutover-actor", "cutover-move", "epoch", "sources-disabled", "unsupported-content",
         "content-epoch", "content-id", "content-mode", "revision", "occurrence", "cause", "receipt-type",
         "receipt-revision", "metadata-type", "country", "fact-ref", "applied", "pool", "integer",
         "duplicate-recipient", "recipient-type", "registration", "registration-country", "foreign-delivery",
         "status", "attempts", "lease", "duplicate-group"])
def test_bad_extensions_are_preserved_diagnosed_and_block_wt_without_reset(tmp_path, caplog, damage):
    db = _world(tmp_path)
    _activate(db)
    db.update_global({"tension": 25})
    damaged = _mutate_extension(db, damage)
    db = _reload(db)
    assert db.snapshot()["private_notifications"] == damaged
    assert "capture unavailable" in caplog.text
    with pytest.raises(NotificationValidationError):
        validate_extension(db.snapshot(), mode="normal")
    db.commit(lambda state: state["settings"].update(default_language="uk"))
    assert db.snapshot()["private_notifications"] == damaged
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError):
        db.update_global({"tension": 50})
    _assert_original(db, before, disk)
    with pytest.raises(NotificationValidationError):
        _activate(db)
    _assert_original(db, before, disk)


@pytest.mark.parametrize("extension", [None, [], "bad", {}, {"schema_version": 999, "future": [1, 2]}])
def test_malformed_extension_is_inert_on_load_and_import_retains_original(tmp_path, extension, caplog):
    db = _world(tmp_path)
    state = db.snapshot()
    state["private_notifications"] = extension
    db.path.write_text(json.dumps(state), encoding="utf-8")
    db = _reload(db)
    assert db.snapshot()["private_notifications"] == extension
    target = _world(tmp_path / "target", "testing")
    caplog.clear()
    target.replace_data(db.snapshot(), event_mode="recovery")
    result = target.snapshot()
    assert "capture unavailable" in caplog.text
    assert result["private_notification_archives"][-1]["original_extension"] == extension
    assert result["private_notifications"]["mode"] == "testing"
    assert result["private_notifications"]["groups"] == result["private_notifications"]["cutovers"] == {}


def test_unknown_compatible_fields_survive_capture_export_and_reload(tmp_path):
    db = _world(tmp_path)
    _activate(db)
    db.update_global({"tension": 25})
    def enrich(ext):
        ext["future_root"] = {"value": 1}
        ext["cutovers"]["wt"]["future_cutover"] = "kept"
        group = _first(ext)
        group["future_group"] = True
        group["content"]["future_content"] = []
        group["content"]["source"]["future_source"] = "kept"
        group["content"]["changes"][0]["future_change"] = 9
        group["content"]["recipient_evidence"]["101"]["future_evidence"] = True
        group["transport"]["future_transport"] = "kept"
        group["transport"]["recipients"]["101"]["future_delivery"] = {"kept": True}
    enriched = _mutate_extension(db, enrich)
    db = _reload(db)
    db.update_global({"tension": 50})
    result = db.snapshot()["private_notifications"]
    assert result["future_root"] == enriched["future_root"]
    assert _first(result) == _first(enriched)
    export = tmp_path / "export.json"
    JsonStore(export, remote_mirror=None, remote_key="local/export").save(db.snapshot())
    assert json.loads(export.read_text())["private_notifications"] == result
    assert _reload(db).snapshot()["private_notifications"] == result


@pytest.mark.parametrize("event_mode", ["preserve", "recovery"])
@pytest.mark.parametrize("source_mode,target_mode", [("normal", "testing"), ("testing", "showcase"),
                                                     ("showcase", "normal"), ("normal", "normal")])
def test_import_archives_both_queues_disables_capture_and_preserves_gameplay(tmp_path, event_mode, source_mode, target_mode):
    source = _world(tmp_path / "source", source_mode)
    target = _world(tmp_path / "target", target_mode)
    _activate(source)
    _activate(target)
    source.update_global({"tension": 25})
    target.update_global({"tension": 50})
    incoming = source.snapshot()
    incoming["unrelated_extension"] = {"must": "survive"}
    old_target = target.snapshot()
    target.replace_data(incoming, event_mode=event_mode)
    result = target.snapshot()
    archives = result["private_notification_archives"]
    assert [entry["reason"] for entry in archives] == ["replaced_database", "ordinary_import"]
    assert archives[0]["original_extension"] == old_target["private_notifications"]
    assert archives[1]["original_extension"] == incoming["private_notifications"]
    ext = result["private_notifications"]
    assert ext["instance_id"] not in {incoming["private_notifications"]["instance_id"],
                                     old_target["private_notifications"]["instance_id"]}
    assert ext["mode"] == target_mode and ext["groups"] == ext["cutovers"] == {}
    assert result["countries"] == _reload(source).snapshot()["countries"]  # Ownership normalization rebuilds roster.
    assert result["event_facts"] == incoming["event_facts"]
    assert result["wt_threshold_receipts"] == incoming["wt_threshold_receipts"]
    assert result["unrelated_extension"] == {"must": "survive"}
    if event_mode == "recovery":
        assert result["event_fact_coverage"]["cutover_sequence"] == result["sequence"]["event_fact_id"]
    else:
        assert result["event_fact_coverage"] == incoming["event_fact_coverage"]
    target = _reload(target)
    target.update_global({"tension": 50})
    assert _groups(target) == []
    _activate(target)
    target.update_global({"tension": 100})
    assert {group["content"]["source"]["id"] for group in _groups(target)} == {"75", "100"}
    assert target.snapshot()["private_notification_archives"] == archives
    assert source.snapshot() == {key: value for key, value in incoming.items() if key != "unrelated_extension"}


@pytest.mark.parametrize("failure", ["save", "serialization"])
def test_import_failure_preserves_old_active_extension_archives_and_bytes(tmp_path, monkeypatch, failure):
    db = _world(tmp_path)
    _activate(db)
    db.update_global({"tension": 25})
    before, disk = db.snapshot(), db.path.read_bytes()
    if failure == "save":
        monkeypatch.setattr(db._store, "save", Mock(side_effect=OSError("save")))
    else:
        monkeypatch.setattr("bot.persistence.json.dump", Mock(side_effect=TypeError("serialization")))
    with pytest.raises((OSError, TypeError)):
        db.replace_data(before, event_mode="recovery")
    _assert_original(db, before, disk)


@pytest.mark.parametrize("mode", ["testing", "showcase"])
def test_copied_mode_identity_is_inert_and_does_not_capture(tmp_path, mode, caplog):
    db = _world(tmp_path)
    _activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    wrong = _reload(db, mode=mode)
    assert wrong.snapshot()["private_notifications"] == before["private_notifications"]
    assert "mode mismatch" in caplog.text
    loaded, loaded_disk = wrong.snapshot(), wrong.path.read_bytes()
    with pytest.raises(NotificationValidationError):
        wrong.update_global({"tension": 25})
    _assert_original(wrong, loaded, loaded_disk)
    assert db.snapshot() == before


def test_capture_and_delivery_are_not_activated_by_runtime_startup_or_switch(tmp_path, monkeypatch):
    from test_test_mode import _environment
    manager, application, _ = _environment(tmp_path, accepted=True)
    send = Mock(side_effect=AssertionError("G10a cannot send"))
    monkeypatch.setattr("telegram.Bot.send_message", send)
    identities = {}
    disks = {}
    for mode in ("normal", "testing", "showcase"):
        if manager.mode != mode:
            manager.switch(application, actor_user_id=91, mode=mode)
        db = manager.active
        assert db.database_mode == mode
        assert "private_notifications" not in db.snapshot()
        NotificationMaintenanceService(db).activate_wt(
            actor_user_id=91, target_path=db.path, target_mode=mode,
            expected_instance_id=None, expected_cutover=None)
        db.update_global({"tension": 50})
        identities[mode] = db.snapshot()["private_notifications"]["instance_id"]
        disks[mode] = db.path.read_bytes()
    assert len(set(identities.values())) == 3
    for mode in ("normal", "testing", "showcase", "normal"):
        manager.switch(application, actor_user_id=91, mode=mode)
        assert manager.active.path.read_bytes() == disks[mode]
        loaded = _reload(manager.active)
        assert loaded.snapshot()["private_notifications"]["instance_id"] == identities[mode]
        assert all(group["content"]["mode"] == mode for group in _groups(loaded))
    send.assert_not_called()


def test_registration_electorate_is_frozen_at_outer_commit_and_not_retargeted(tmp_path):
    db = _world(tmp_path)
    _activate(db)
    with db.batch_update():
        db.update_global({"tension": 25})
        db.commit(lambda state: state["players"]["101"].update(registered=False))
        db.register_player(106)
        db.add_player_country(106, "A")
        assert _groups(db) == []
    first = _groups(db)[0]
    assert first["content"]["recipient_ids"] == [103, 106]
    db.register_player(107)
    db.add_player_country(107, "A")
    db.remove_player_country(106, "A")
    assert _groups(db)[0] == first
    db.update_global({"tension": 50})
    new = [group for group in _groups(db) if group["content"]["country"] == "A"][-1]
    assert new["content"]["recipient_ids"] == [103, 107]


def test_aggregate_loss_includes_exempt_pool_once(tmp_path):
    db = _world(tmp_path)
    def configure(state):
        state["wt_thresholds"] = {"25": {"revision": 1, "effects": {"divisions": -100}}}
        for country in state["countries"].values():
            country["resources"]["divisions"] = 10
            country["cap_exempt"]["divisions"] = 5
    db.commit(configure)
    _activate(db)
    db.update_global({"tension": 25})
    for group in _groups(db):
        assert group["content"]["changes"] == [{
            "fact_id": group["content"]["fact_ids"][0], "resource": "divisions", "pool": "aggregate",
            "before": 15, "after": 0, "requested_delta": -100, "applied_delta": -15}]
    assert len(_groups(db)) == 3


def test_source_cause_country_and_fact_order_are_separate_immutable_boundaries(tmp_path):
    db = _world(tmp_path)
    from bot.domain.wt_rules import fire_threshold
    _activate(db)
    def synthetic(state):
        fire_threshold(state, "25", source="manual", cause_id="cause:first")
        # A second actual operation in the same receipt/country but another cause.
        resource_change(state, source_kind="wt_threshold", source_id="25", cause_id="cause:second",
                        country="A", resource="happiness", before=80, after=75,
                        requested_delta=-5, related_id="25")
        state["countries"]["A"]["resources"]["happiness"] = 75
        resource_change(state, source_kind="wt_threshold", source_id="25", cause_id="cause:second",
                        country="A", resource="happiness", before=75, after=73,
                        requested_delta=-2, related_id="25")
        state["countries"]["A"]["resources"]["happiness"] = 73
    db.commit(synthetic)
    groups = _groups(db)
    assert [(g["content"]["country"], g["content"]["cause_id"]) for g in groups] == [
        ("A", "cause:first"), ("B", "cause:first"), ("C", "cause:first"), ("A", "cause:second")]
    assert groups[-1]["content"]["fact_ids"] == ["event:4", "event:5"]
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(NotificationValidationError, match="maintenance"):
        db.commit(lambda state: _first(state["private_notifications"])["content"].update(recipient_ids=[900]))
    _assert_original(db, before, disk)
    with pytest.raises(NotificationValidationError):
        db.commit(lambda state: state["event_facts"]["event:1"]["payload"].update(before=100, applied_delta=-100))
    _assert_original(db, before, disk)


def test_later_definition_edit_does_not_invent_at_firing_metadata(tmp_path):
    db = _world(tmp_path)
    _activate(db)
    with db.batch_update():
        db.update_global({"tension": 50})
        db.commit(lambda state: state["wt_thresholds"]["50"].update(revision=2, building_base_increment=200))
    content = [g["content"] for g in _groups(db) if g["content"]["source"]["id"] == "50"][0]
    assert content["source"]["revision"] == 1
    assert content["receipt"]["revision"] == 1
    assert content["source_metadata"]["building_base_increment_at_firing"] is None


def test_failed_capture_restores_trigger_results_and_all_new_thresholds(tmp_path, monkeypatch):
    db = _world(tmp_path)
    TriggerService(db).save(actor_user_id=901, candidate={
        "name": "Child", "enabled": True, "conditions": [],
        "source": {"kind": "wt_threshold_fired", "country": "A", "threshold": "25"},
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 5},
            {"type": "add_global", "name": "tension", "value": 25}]},
    })
    _activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    def fail(state, previous, **kwargs):
        assert len(state["trigger_occurrences"]) == 1
        assert set(state["wt_threshold_receipts"]) == {"25", "50"}
        raise RuntimeError("projector")
    monkeypatch.setattr("bot.application.private_notifications.project_wt_notifications", fail)
    with pytest.raises(RuntimeError, match="projector"):
        db.update_global({"tension": 25})
    _assert_original(db, before, disk)


@pytest.mark.parametrize("failure", ["fsync", "replace"])
def test_atomic_local_io_failure_preserves_original_bytes(tmp_path, monkeypatch, failure):
    db = _world(tmp_path)
    _activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    if failure == "fsync":
        monkeypatch.setattr("bot.persistence.os.fsync", Mock(side_effect=OSError("fsync")))
    else:
        monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("replace")))
    with pytest.raises(OSError):
        db.update_global({"tension": 25})
    _assert_original(db, before, disk)
    assert list(tmp_path.glob("*.tmp")) == []


def test_activation_rechecks_live_sysadmin_and_exact_duplicate_does_not_save(tmp_path, monkeypatch):
    db = _world(tmp_path)
    ext = _activate(db)
    save = Mock(wraps=db._store.save)
    monkeypatch.setattr(db._store, "save", save)
    assert _activate(db) == ext
    save.assert_not_called()
    db.commit(lambda state: state.update(sysadmins=[902]))
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(PermissionError):
        _activate(db)
    _assert_original(db, before, disk)


def test_compatibility_writes_inside_batch_do_not_save_or_escape_failure(tmp_path, monkeypatch):
    db = _world(tmp_path)
    _activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    save = Mock(side_effect=OSError("outer save"))
    monkeypatch.setattr(db._store, "save", save)
    with pytest.raises(OSError):
        with db.batch_update():
            db.set_player_language(101, "uk")
            db.next_trade_id()
            db.update_global({"tension": 25})
            save.assert_not_called()
            assert db.path.read_bytes() == disk
    _assert_original(db, before, disk)
    assert save.call_count == 1


def test_new_fact_cannot_replay_a_historical_wt_receipt(tmp_path):
    db = _world(tmp_path)
    db.update_global({"tension": 25})
    _activate(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    def replay(state):
        resource_change(state, source_kind="wt_threshold", source_id="25", cause_id="replay",
                        country="A", resource="money", before=0, after=1,
                        requested_delta=1, related_id="25")
        state["countries"]["A"]["resources"]["money"] = 1
    with pytest.raises(NotificationValidationError, match="old receipt"):
        db.commit(replay)
    _assert_original(db, before, disk)
