"""Modern scenario failures and complete-state digest/safety regressions."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from bot import database as database_module
from bot.diagnostics import run_game_simulation, SimulationInvariantError
from bot.diagnostics.current_campaign import run_current_campaign, stable_campaign_state


FIXTURE = Path(__file__).parent / "data" / "e2e_game_initial.json"


@pytest.mark.parametrize(
    "mechanic, expected",
    [
        ("exact", "Immediate exact/local/foreign"),
        ("exempt", "Exempt Deal outputs"),
        ("opening", "opening source count"),
        ("approval", "Branch/Country Approval effects"),
        ("mandatory", "Decision 1: conditions_not_met"),
        ("production", "Spirit production/scheduled aid"),
    ],
)
def test_modern_scenario_detects_broken_mechanic(tmp_path, mechanic, expected):
    initial = json.loads(FIXTURE.read_text())
    if mechanic == "exact":
        initial["control_decisions"]["Cyrene"][0]["effects"][0]["value"] = 8
    elif mechanic == "exempt":
        initial["countries"]["Cyrene"]["deals"][1]["cap_exempt_outputs"][
            "divisions"
        ] = 19
    elif mechanic == "opening":
        initial["trigger_definitions"]["modern-opening"]["action"]["effects"][0][
            "value"
        ] = 2
    elif mechanic == "approval":
        initial["control_decisions"]["Cyrene"][1]["approval_stages"][0][
            "accept_effects"
        ][0]["value"] = 2
    elif mechanic == "mandatory":
        # An invalid negative exact assignment must still be rejected.
        effect = initial["control_decisions"]["Faron"][0]["effects"][0]
        effect["type"] = "set_resource"
        effect.pop("clamp_at_zero")
    else:
        initial["spirits"]["modern-industry"]["modifiers"]["factory_production"] = 1.3
    with pytest.raises(SimulationInvariantError, match=expected):
        run_current_campaign(initial, tmp_path / "modern.json")
    assert json.loads(FIXTURE.read_text()) != initial


@pytest.mark.parametrize("flag", [True, None, False])
def test_modern_infrastructure_loss_and_explicit_strict_cost(tmp_path, flag):
    initial = json.loads(FIXTURE.read_text())
    effect = initial["control_decisions"]["Faron"][0]["effects"][0]
    if flag is None:
        effect.pop("clamp_at_zero")
    else:
        effect["clamp_at_zero"] = flag
    if flag is False:
        with pytest.raises(SimulationInvariantError, match="Decision 1: conditions_not_met"):
            run_current_campaign(initial, tmp_path / "modern.json")
    else:
        run_current_campaign(initial, tmp_path / "modern.json")


@pytest.mark.parametrize(
    "name", ["e2e_game_working.json", "phase7_working.json", "modern_working.json"]
)
def test_all_simulator_destinations_reject_active_state_collision(
    tmp_path, monkeypatch, name
):
    active = tmp_path / name
    sentinel = b'{"live": "untouched"}'
    active.write_bytes(sentinel)
    monkeypatch.setattr(database_module, "DATA_PATH", active)
    with pytest.raises(SimulationInvariantError, match="active game state"):
        run_game_simulation(FIXTURE, tmp_path)
    assert active.read_bytes() == sentinel


@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_working_file_links_cannot_overwrite_unrelated_or_live_files(
    tmp_path, link_kind
):
    target = tmp_path / "target.json"
    target.write_bytes(b'{"sentinel": true}')
    directory = tmp_path / "simulation"
    directory.mkdir()
    destination = directory / "e2e_game_working.json"
    if link_kind == "symlink":
        destination.symlink_to(target)
    else:
        import os

        os.link(target, destination)
    with pytest.raises(SimulationInvariantError, match="links"):
        run_game_simulation(FIXTURE, directory)
    assert target.read_bytes() == b'{"sentinel": true}'


def test_digest_preserves_game_values_and_persistent_reference_relationships():
    state = {
        "control_decision_history": {"uses": [{"id": "random-use", "source_move": 1}]},
        "trigger_occurrences": {
            "random-occurrence": {
                "id": "random-occurrence",
                "trigger": {"id": "definition"},
                "source": {"use_id": "random-use", "use_move": 1},
                "status": "applied",
            }
        },
        "resolutions": {
            "random-resolution": {
                "id": "random-resolution",
                "source": {
                    "kind": "trigger",
                    "id": "definition",
                    "move": 1,
                    "use_id": "random-occurrence",
                },
                "responses": [{"at": 100.0}],
            }
        },
        "event_facts": {},
        "countries": {"A": {"resources": {"money": 20}}},
    }
    normalized = stable_campaign_state(state)
    request = normalized["resolutions"]["resolution:1"]
    assert request["source"]["use_id"] in normalized["trigger_occurrences"]
    assert (
        normalized["trigger_occurrences"]["occurrence:1"]["source"]["use_id"] == "use:1"
    )
    assert request["responses"][0]["at"] == "<wall-clock>"
    changed = deepcopy(state)
    changed["countries"]["A"]["resources"]["money"] += 1

    def digest(value):
        return hashlib.sha256(
            json.dumps(stable_campaign_state(value), sort_keys=True).encode()
        ).hexdigest()

    assert digest(changed) != digest(state)
    changed = deepcopy(state)
    changed["resolutions"]["random-resolution"]["source"]["use_id"] = "wrong-source"
    assert digest(changed) != digest(state)
    changed = deepcopy(state)
    changed["resolutions"]["random-resolution"]["responses"][0]["at"] = 200.0
    assert digest(changed) == digest(state)


def test_digest_retains_numeric_game_fields_named_like_timestamps():
    state = {
        "control_decision_history": {"uses": []},
        "trigger_occurrences": {},
        "resolutions": {},
        "event_facts": {},
        "global_variables": {"reform_at": 3},
        "countries": {"A": {"extra_resources": {"created_at": 5}}},
    }
    assert stable_campaign_state(state) == state


def test_cli_failure_is_structured_and_nonzero(tmp_path):
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            "scripts/run_game_simulation.py",
            "--json",
            "--fixture",
            str(tmp_path / "missing.json"),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "FAIL"
    assert json.loads(result.stdout)["error_type"] == "SimulationInvariantError"
    assert "fixture does not exist" in result.stderr


def test_digest_ignores_fact_allocation_order_but_preserves_fact_references():
    state = {
        "control_decision_history": {"uses": []},
        "trigger_occurrences": {},
        "resolutions": {},
        "event_facts": {
            "event:1": {
                "id": "event:1",
                "move": 3,
                "source": {"kind": "trigger_occurrence", "id": "effect"},
                "payload": {"resource": "oil", "after": 2},
            },
            "event:2": {
                "id": "event:2",
                "move": 3,
                "source": {"kind": "trigger_occurrence", "id": "effect"},
                "payload": {"resource": "steel", "after": 5},
            },
        },
        "receipt": {"fact_id": "event:1"},
    }
    changed = deepcopy(state)
    changed["event_facts"] = {
        "event:2": {**state["event_facts"]["event:1"], "id": "event:2"},
        "event:1": {**state["event_facts"]["event:2"], "id": "event:1"},
    }
    changed["receipt"]["fact_id"] = "event:2"
    assert stable_campaign_state(changed) == stable_campaign_state(state)
    changed["receipt"]["fact_id"] = "event:1"
    assert stable_campaign_state(changed) != stable_campaign_state(state)


def test_simulation_suppresses_live_audit_mirror_without_suppressing_live_thread(
    tmp_path,
):
    from concurrent.futures import ThreadPoolExecutor
    import logging
    from bot.logging_utils import get_game_logger, log_game_event

    events = []

    class LiveMirrorProbe(logging.Handler):
        def emit(self, record):
            events.append(record.event["action"])

    logger = get_game_logger()
    handler = LiveMirrorProbe()
    previous_level = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        with ThreadPoolExecutor(max_workers=1) as workers:
            future = workers.submit(run_game_simulation, FIXTURE, tmp_path)
            log_game_event("live-sentinel")
            report = future.result(timeout=60)
        assert report.operation_counts["remote_uploads"] == 0
        assert events == ["live-sentinel"]
        log_game_event("live-after-diagnostic")
        assert events == ["live-sentinel", "live-after-diagnostic"]
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


def test_diagnostic_audit_context_is_restored_after_failure(tmp_path):
    import logging
    from unittest.mock import Mock
    from bot.logging_utils import log_game_event

    with pytest.raises(SimulationInvariantError):
        run_game_simulation(tmp_path / "missing.json", tmp_path)
    logger = Mock(spec=logging.Logger)
    log_game_event("live-after-failure", logger=logger)
    logger.info.assert_called_once()
