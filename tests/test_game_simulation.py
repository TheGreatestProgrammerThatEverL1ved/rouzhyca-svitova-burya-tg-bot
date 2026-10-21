import hashlib
import json
from pathlib import Path

import pytest

from bot import database as database_module
from bot import persistence as persistence_module
from bot.diagnostics import SimulationInvariantError, run_game_simulation
from bot.domain.campaign_effects import normalize_scheduled_effect
from bot.domain.campaign_modifiers import normalize_campaign_modifier


FIXTURE = Path(__file__).parent / "data" / "e2e_game_initial.json"
# Full happiness doubles Cyrene's factory income; all other invariants remain.
EXPECTED_STATE_DIGEST = "d5e7684127255a4e407d3b113d3862916be0a5471fcaeb2a8391f76d0b58ef05"
R2_ENVIRONMENT = {
    "R2_ACCOUNT_ID": "phase4-production-account",
    "R2_ACCESS_KEY_ID": "phase4-production-access-key",
    "R2_SECRET_ACCESS_KEY": "phase4-production-secret-key",
    "R2_BUCKET": "phase4-production-bucket",
    "R2_ENDPOINT_URL": "https://production-r2.invalid",
    "R2_REGION": "auto",
    "R2_PREFIX": "live/game",
}


class _MirrorProbe:
    def __init__(self) -> None:
        self.downloads = 0
        self.uploads = 0

    def download_to_file(self, key: str, path: Path) -> bool:
        self.downloads += 1
        return False

    def upload_file(self, path: Path, key: str) -> bool:
        self.uploads += 1
        return True


def test_e2e_fixture_represents_current_whole_game_features(tmp_path: Path) -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))

    assert len(data["countries"]) == 25
    assert len(data["players"]) == 50
    assert data["admins"] and data["sysadmins"]
    assert {player["language"] for player in data["players"].values()} == {
        "en",
        "uk",
    }
    assert all(country["resources"] for country in data["countries"].values())
    assert all(country["extra_resources"] for country in data["countries"].values())
    assert all(country["modifiers"] for country in data["countries"].values())
    assert any(country["deals"] for country in data["countries"].values())
    assert data["trades"] and data["trade_history"]
    assert data["control_decisions"] and data["control_decision_history"]
    assert data["wars"] and data["global_variables"]["move_number"] == 1
    assert set(data["wt_thresholds"]) == {"25", "50", "75", "100"}
    assert data["wt_threshold_receipts"] == {}
    assert any("max" in cap for cap in data["resource_caps"].values())
    assert any(cap.get("per_resource") for cap in data["resource_caps"].values())

    effects = data["scheduled_campaign_effects"]
    assert {effect["scope"] for effect in effects} == {"country", "global"}
    assert {effect["target_mode"] for effect in effects} >= {
        None,
        "one",
        "selected",
        "all",
    }
    assert all(normalize_scheduled_effect(effect) == effect for effect in effects)
    modifiers = data["campaign_modifiers"]
    assert {modifier["target_mode"] for modifier in modifiers} == {
        "one",
        "selected",
        "all",
    }
    assert all(normalize_campaign_modifier(modifier) == modifier for modifier in modifiers)

    working_path = tmp_path / "current-schema.json"
    working_path.write_bytes(FIXTURE.read_bytes())
    database = database_module.Database(path=working_path, remote_mirror=None)
    assert len(database.snapshot()["countries"]) == 25


def test_simulation_is_repeatable_and_preserves_fixture(tmp_path: Path) -> None:
    source_bytes = FIXTURE.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()

    first = run_game_simulation(FIXTURE, tmp_path / "first")
    second = run_game_simulation(FIXTURE, tmp_path / "second")

    assert FIXTURE.read_bytes() == source_bytes
    assert first.fixture_sha256 == second.fixture_sha256 == source_hash
    assert first.final_state_sha256 == second.final_state_sha256
    assert first.final_state_sha256 == EXPECTED_STATE_DIGEST
    assert first.stable_projection == second.stable_projection
    assert first.phase7_projection == second.phase7_projection
    assert first.stable_projection["globals"] == {
        "move_number": 4,
        "tension": 6,
        "world_market": 100,
        "war_support": 55,
    }
    assert first.stable_projection["aurelia_resources"] == {
        "money": 2430,
        "happiness": 75,
        "factories": 6,
        "military_factories": 2,
        "shipyards": 1,
        "divisions": 50,
        "ships": 14,
        "steel": 20,
        "oil": 12,
    }
    assert first.stable_projection["scheduled_effect_counts"] == {
        "all-market-dividend": 50,
        "selected-steel-aid": 6,
        "aurelia-morale": 1,
        "global-tension-pulse": 3,
    }
    assert first.operation_counts["telegram_updates"] == 60
    # Signature/transfer share one save; the four rejected construction attempts
    # (insufficient, capped, disabled, unauthorized) now perform no writes.
    assert first.operation_counts["local_database_saves"] == 120
    assert first.operation_counts["remote_downloads"] == 0
    assert first.operation_counts["remote_uploads"] == 0
    assert first.total_duration_ns > 0
    assert first.initialization_load_ns > 0
    assert first.telegram_routing_ns > 0
    assert first.purchase_ns > 0
    assert first.trade_ns > 0
    assert first.persistence_reload_ns > 0
    assert len(first.move_timings) == first.moves_simulated == 15
    assert [t.scenario for t in first.move_timings].count("load") == 3
    assert [t.scenario for t in first.move_timings].count("modern") == 7
    assert [t.scenario for t in first.move_timings].count("wt_war") == 5
    modern = first.modern_projection
    assert len(modern["checkpoints"]) == 7
    assert modern["state"]["campaign_bootstrap_receipt"] == {"dataset_id": "diagnostic-modern:v1"}
    assert first.operation_counts["building_purchases"] == 5
    assert first.operation_counts["control_decision_attempts"] == 10
    assert first.trigger_processing_ns > 0 and first.resolution_processing_ns > 0
    assert first.modern_projection == second.modern_projection
    assert all(timing.duration_ns > 0 for timing in first.move_timings)
    phase7 = first.phase7_projection
    stages = {entry["stage"]: entry for entry in phase7["stages"]}
    assert stages["jump_to_75"]["wt_receipts"] == ["25", "50", "75"]
    assert stages["construction_at_75"]["countries"]["A"]["money"] == 100
    assert stages["total_war"]["world_war"] == 1
    assert stages["drop_reload_construction"]["wt"] == 40
    assert stages["drop_reload_construction"]["countries"]["A"]["money"] == 0
    assert stages["active_move_3"]["war_penalty_receipts"] == {}
    assert stages["active_move_4"]["war_penalty_receipts"] == {"4": ["A", "B", "C"]}
    assert stages["active_move_5"]["countries"]["A"]["happiness"] == 1
    assert stages["peace_move_6"]["war_penalty_receipts"] == {
        "4": ["A", "B", "C"], "5": ["A", "B", "C"]}
    assert phase7["wars"]["war 0"]["ended_move"] == 5
    assert first.to_dict()["phase7_projection"] == phase7


def test_simulation_never_discovers_r2_or_touches_active_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in R2_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)

    r2_discovery_calls = 0
    remote_worker_calls = 0

    def forbidden_r2_discovery(cls):
        nonlocal r2_discovery_calls
        r2_discovery_calls += 1
        raise AssertionError("R2Storage.from_env() must not run in the simulator")

    def forbidden_remote_worker(*args, **kwargs):
        nonlocal remote_worker_calls
        remote_worker_calls += 1
        raise AssertionError("RemoteUploadWorker must not run in the simulator")

    monkeypatch.setattr(
        database_module.R2Storage,
        "from_env",
        classmethod(forbidden_r2_discovery),
    )
    monkeypatch.setattr(
        persistence_module.RemoteUploadWorker,
        "__init__",
        forbidden_remote_worker,
    )
    active_path = tmp_path / "live" / "database.json"
    active_path.parent.mkdir()
    active_bytes = b'{"live": "must remain untouched"}\n'
    active_path.write_bytes(active_bytes)
    monkeypatch.setattr(database_module, "DATA_PATH", active_path)

    report = run_game_simulation(FIXTURE, tmp_path / "simulation")

    assert r2_discovery_calls == 0
    assert remote_worker_calls == 0
    assert report.operation_counts["remote_downloads"] == 0
    assert report.operation_counts["remote_uploads"] == 0
    assert active_path.read_bytes() == active_bytes
    assert FIXTURE.read_bytes() != active_bytes


def test_phase7_working_path_cannot_replace_source_fixture(tmp_path: Path) -> None:
    fixture = tmp_path / "phase7_working.json"
    fixture.write_bytes(FIXTURE.read_bytes())
    before = fixture.read_bytes()
    with pytest.raises(SimulationInvariantError, match="Phase 7 working database"):
        run_game_simulation(fixture, tmp_path)
    assert fixture.read_bytes() == before


def test_database_omitted_mirror_keeps_production_auto_discovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mirror = _MirrorProbe()
    monkeypatch.setattr(
        database_module.R2Storage,
        "from_env",
        classmethod(lambda cls: mirror),
    )

    database = database_module.Database(path=tmp_path / "ordinary-database.json")
    database.update_global({"tension": 3})

    assert mirror.downloads == 1
    assert database.wait_for_remote(1)
    assert mirror.uploads == 1
    assert database.shutdown_remote(1)
