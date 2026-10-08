"""Player-free committed source, runtime failures and three-database isolation."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
from unittest.mock import Mock

import pytest

from bot.campaign_baseline import build_campaign_baseline
from bot.config import BotConfig, PlayerSeed
from bot.database import Database
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.testing_seed import TESTING_SEED, load_testing_seed
from test_test_mode import _environment

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "docs/Games/Third-Svitova-Burya-1910/database.json"


def test_seed_reproduces_every_accepted_definition_and_starting_state(monkeypatch):
    monkeypatch.setattr("bot.database.R2Storage.from_env", Mock(side_effect=AssertionError("remote discovery")))
    source = json.loads((ROOT / "config.json").read_text())
    source["bot_token"] = "offline-test"
    config = BotConfig.parse_obj(source)
    # Model validation forbids mixing bundle and legacy seeds; simulate future
    # bootstrap additions after validation to protect the sanitization boundary.
    config.seed_players = [PlayerSeed(user_id=123456, countries=["Великобританія"])]
    config.admins = [234567]
    config.sysadmins = [345678]
    config.registration_password = "never-in-a-seed"
    seed = load_testing_seed()
    for _ in range(2):
        generated = build_campaign_baseline(config)
        assert generated == seed == json.loads(BASELINE.read_text())
        assert TESTING_SEED.read_bytes() == (json.dumps(generated, ensure_ascii=False, indent=2) + "\n").encode()
    assert config.seed_players and config.registration_password == "never-in-a-seed"
    assert (len(seed["countries"]), sum(map(len, seed["control_decisions"].values())),
            len(seed["spirits"]), len(seed["trigger_definitions"]),
            sum(len(c["deals"]) for c in seed["countries"].values())) == (18, 202, 38, 15, 9)
    assert resolve_effective_modifiers(seed, "Повстанці")["division_cap_multiplier"] == 999.0
    assert seed["campaign_bootstrap_receipt"] == {"dataset_id": "svitova-burya-1910:v1"}
    assert seed["players"] == {} and seed["admins"] == seed["sysadmins"] == []
    assert all(c["players"] == [] for c in seed["countries"].values())
    assert seed["settings"]["registration_password"] == ""


def test_documented_checksum_matches_tracked_1910_source():
    # Check Git's index as well as the working file; the source may never be a
    # mutable runtime snapshot accidentally selected by the documentation.
    tracked = subprocess.check_output(["git", "show", ":" + BASELINE.relative_to(ROOT).as_posix()], cwd=ROOT)
    assert tracked == BASELINE.read_bytes()
    document = (ROOT / "docs/DATABASE.md").read_text()
    match = re.search(r"Baseline SHA-256:\s*`([0-9a-f]{64})`", document)
    assert match and match.group(1) == hashlib.sha256(tracked).hexdigest()


def test_seed_and_runtime_git_policies():
    result = subprocess.run(["git", "check-ignore", "--no-index", "data/seeds/testing.json", "data/seeds/showcase.json",
                             "data/database.json", "data/testing_database.json", "data/showcase_database.json",
                             "data/testing_baseline.json", "data/showcase_baseline.json", "data/testing_backups/session.json",
                             "data/showcase_backups/session.json", "data/exports/players.json", "data/seeds/credentials.json"],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0
    assert set(result.stdout.splitlines()) == {
        "data/database.json", "data/testing_database.json", "data/showcase_database.json",
        "data/testing_baseline.json", "data/showcase_baseline.json", "data/testing_backups/session.json",
        "data/showcase_backups/session.json", "data/exports/players.json", "data/seeds/credentials.json"}


CORRUPTIONS = ["players", "owner", "admin", "sysadmin", "password", "unknown_setting", "unknown_top",
               "receipt_secret", "missing_schema", "malformed_settings", "trade", "approval", "signature",
               "decision", "war", "move", "opening", "occurrence", "counter", "coverage", "bad_definition"]


def _corrupt(payload, kind):
    country = next(iter(payload["countries"]))
    if kind == "players":
        payload["players"] = {"77": {"countries": []}}
    elif kind == "owner":
        payload["countries"][country]["players"] = [77]
    elif kind in {"admin", "sysadmin"}:
        payload[kind + "s"] = [77]
    elif kind == "password":
        payload["settings"]["registration_password"] = "secret"
    elif kind == "unknown_setting":
        payload["settings"]["bot_token"] = "secret"
    elif kind == "unknown_top":
        payload["bot_token"] = "secret"
    elif kind == "receipt_secret":
        payload["campaign_bootstrap_receipt"]["bot_token"] = "secret"
    elif kind == "missing_schema":
        del payload["wars"]
    elif kind == "malformed_settings":
        payload["settings"] = None
    elif kind in {"trade", "signature"}:
        payload["trades"] = {"1": {"signatures": [77]}}
    elif kind == "approval":
        payload["resolutions"] = {"1": {"status": "pending"}}
    elif kind == "decision":
        payload["control_decision_history"]["uses"] = [{"country": country}]
    elif kind == "war":
        payload["wars"] = {"1": {"active": True}}
    elif kind == "move":
        payload["global_variables"]["move_number"] = 2
    elif kind == "opening":
        payload["event_facts"] = {"1": {"kind": "move_opened"}}
    elif kind == "occurrence":
        payload["trigger_occurrences"] = {"1": {"state": "applied"}}
    elif kind == "counter":
        next(iter(payload["trigger_counter_progress"].values()))["total"] = 1
    elif kind == "coverage":
        payload["event_fact_coverage"]["status"] = "legacy_incomplete"
    elif kind == "bad_definition":
        next(iter(payload["control_decisions"].values()))[0]["revision"] = 0
    return payload


@pytest.mark.parametrize("corruption", CORRUPTIONS)
def test_seed_rejects_all_identity_secret_history_and_definition_contamination(tmp_path, monkeypatch, corruption):
    payload = _corrupt(load_testing_seed(), corruption)
    path = tmp_path / "seed.json"
    path.write_text(json.dumps(payload))
    monkeypatch.setattr("bot.testing_seed.TESTING_SEED", path)
    with pytest.raises(ValueError):
        load_testing_seed()


@pytest.mark.parametrize("failure", ["missing", "json", "players", "password", "bad_definition", "malformed_settings"])
@pytest.mark.parametrize("reset", [False, True])
def test_invalid_seed_preserves_all_databases_and_existing_testing_can_still_load(tmp_path, monkeypatch, failure, reset):
    manager, app, _ = _environment(tmp_path)
    manager.switch(app, mode="showcase", actor_user_id=91)
    manager.showcase.register_player(88)
    manager.switch(app, mode="normal", actor_user_id=91)
    if reset:
        manager.switch(app, mode="testing", actor_user_id=91)
        manager.testing.register_player(77)
        manager.testing.add_player_country(77, "Великобританія")
        manager.testing.add_sysadmin(92)
    databases = [db for db in (manager.normal, manager.showcase, manager.testing) if db is not None]
    before = [(db.snapshot(), db.path.read_bytes()) for db in databases]
    generation, active = manager.generation, manager.active
    path = tmp_path / "bad-seed.json"
    if failure == "json":
        path.write_text('{"broken":')
    elif failure != "missing":
        path.write_text(json.dumps(_corrupt(load_testing_seed(), failure)))
    monkeypatch.setattr("bot.testing_seed.TESTING_SEED", path)
    with pytest.raises((OSError, ValueError)):
        if reset:
            manager.reset_testing(app, actor_user_id=91)
        else:
            manager.switch(app, mode="testing", actor_user_id=91)
    assert manager.active is active and manager.generation == generation
    for db, (state, content) in zip(databases, before):
        assert db.snapshot() == state and db.path.read_bytes() == content
    if reset:
        backups = list(manager.testing_backups.glob("*.json"))
        assert len(backups) == 1 and json.loads(backups[0].read_text()) == before[-1][0]
        # Retained state needs no seed: restart loads progress, never reinitializes.
        manager.switch(app, mode="normal", actor_user_id=91)
        manager.testing = None
        manager.switch(app, mode="testing", actor_user_id=91)
        assert manager.testing.snapshot() == before[-1][0]
    else:
        assert manager.testing is None and not manager.testing_path.exists()
        assert not manager.baseline_path.exists()


@pytest.mark.parametrize("reset,boundary", [(False, "baseline"), (False, "database"),
                                            (True, "backup"), (True, "baseline"), (True, "database")])
def test_atomic_write_failure_never_publishes_or_damages_other_modes(tmp_path, monkeypatch, reset, boundary):
    manager, app, _ = _environment(tmp_path)
    manager.switch(app, mode="showcase", actor_user_id=91)
    manager.switch(app, mode="normal", actor_user_id=91)
    if reset:
        manager.switch(app, mode="testing", actor_user_id=91)
        manager.testing.register_player(77)
    databases = [db for db in (manager.normal, manager.showcase, manager.testing) if db is not None]
    before = [(db.snapshot(), db.path.read_bytes()) for db in databases]
    generation, active = manager.generation, manager.active
    original_replace = Path.replace
    def fail_replace(path, target):
        target = Path(target)
        selected = ((boundary == "database" and target == manager.testing_path)
                    or (boundary == "baseline" and target == manager.baseline_path)
                    or (boundary == "backup" and target.parent == manager.testing_backups))
        if selected:
            raise OSError("injected atomic replacement failure")
        return original_replace(path, target)
    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="injected"):
        if reset:
            manager.reset_testing(app, actor_user_id=91)
        else:
            manager.switch(app, mode="testing", actor_user_id=91)
    assert manager.active is active and manager.generation == generation
    for db, (state, content) in zip(databases, before):
        assert db.snapshot() == state and db.path.read_bytes() == content
    assert not list(tmp_path.rglob("*.tmp"))
    if not reset:
        assert manager.testing is None and not manager.testing_path.exists()
    monkeypatch.setattr(Path, "replace", original_replace)
    if reset:
        manager.reset_testing(app, actor_user_id=91)
    else:
        manager.switch(app, mode="testing", actor_user_id=91)
    assert manager.testing.snapshot()["players"] == {}


def test_reset_restores_seed_not_runtime_baseline_and_retains_only_sysadmins(tmp_path):
    manager, app, _ = _environment(tmp_path)
    manager.switch(app, mode="showcase", actor_user_id=91)
    manager.showcase.register_player(88)
    manager.switch(app, mode="testing", actor_user_id=91)
    other_bytes = (manager.normal.path.read_bytes(), manager.showcase.path.read_bytes())
    db = manager.testing
    db.register_player(77)
    db.add_player_country(77, "Великобританія")
    db.add_admin(78)
    db.add_sysadmin(92)
    db.set_registration_password("session-secret")
    before = db.snapshot()
    manager.baseline_path.write_text('{"untrusted-runtime-baseline": true}')
    backup = manager.reset_testing(app, actor_user_id=91)
    assert json.loads(backup.read_text()) == before
    expected = load_testing_seed()
    expected["sysadmins"] = [91, 92]
    assert db.snapshot() == expected == Database(path=db.path, remote_mirror=None).snapshot()
    assert json.loads(manager.baseline_path.read_text()) == load_testing_seed()
    assert (manager.normal.path.read_bytes(), manager.showcase.path.read_bytes()) == other_bytes


def test_corrupt_existing_testing_is_never_replaced_from_seed(tmp_path):
    manager, app, _ = _environment(tmp_path)
    manager.testing_path.write_text('{"broken":')
    normal = manager.normal.path.read_bytes()
    with pytest.raises(ValueError):
        manager.switch(app, mode="testing", actor_user_id=91)
    assert manager.mode == "normal" and manager.testing is None
    assert manager.testing_path.read_text() == '{"broken":'
    assert manager.normal.path.read_bytes() == normal and not manager.baseline_path.exists()


@pytest.mark.parametrize("mode", ["testing", "showcase"])
@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_testing_source_cannot_alias_any_runtime_database(tmp_path, monkeypatch, mode, link):
    manager, app, _ = _environment(tmp_path)
    source = tmp_path / "linked-seed.json"
    if link == "symlink":
        source.symlink_to(manager.normal.path)
    else:
        source.hardlink_to(manager.normal.path)
    monkeypatch.setattr("bot.runtime_database.TESTING_SEED", source)
    before = manager.normal.path.read_bytes()
    with pytest.raises(ValueError, match="separate|symlink"):
        manager.switch(app, mode=mode, actor_user_id=91)
    assert manager.normal.path.read_bytes() == before and manager.mode == "normal"
    assert not manager.testing_path.exists() and not manager.showcase_path.exists()
