# 1910 feature program — status

Branch: `features-for-1910`. Accepted Phase 1–8 checkpoint: `f54028835353ce91945cfdafe569a663d215d189`. On 2026-10-01, local HEAD and `git ls-remote origin refs/heads/features-for-1910` both matched that checkpoint before changes. The Phase 9 run is authorized by the current task, but **Phase 9 is HOLD for independent review**.

## Import coverage

**0/18 production countries/factions imported.** No import representation, production definitions, completeness audit or imported-data behavior tests have been added. The import gate below failed before selecting a representation or changing the engine. Existing Phase 8 fixtures remain test-only; their green results do not prove the production import lifecycle.

The stale permanent +50 infrastructure/building base-cost wording in `Countries_to_implement.md` is corrected to resolved Q4: active while current WT >=50, off below 50, active again on recrossing. Runtime behavior is unchanged.

## Concrete missing generic capability

Greece `Діти Ерени` must activate when World War starts, grant +20 steel/+25 divisions once when `world_war == 1 AND Greece at war`, and stay deactivated after that reward, including later World War flag changes and peace/restarted wars. The neutral recurring choice remains manual.

`tests/test_phase8_acceptance.py:greece` currently gates activation with the test-only `eirene_activated` extra resource. That is implementation bookkeeping, not a canonical resource, and cannot be imported. The accepted engine can persist the required historical evidence but cannot use it to gate this activation:

- `bot/domain/triggers.py:source_candidates`: `world_war_war_active` has a stable country occurrence identity, so the reward already runs once. `world_war_changed` instead creates a distinct identity for each transition fact; it has no once-only policy.
- `bot/domain/structured_conditions.py:validate_tree` / `_operand`: definitions cannot query an applied Trigger occurrence, prior Spirit activation, `spirit_timer_anchors`, or another internal receipt. The Spirit predicate tests only active/inactive, which cannot distinguish never activated from permanently finished.
- `bot/domain/effects.py:normalize_effects`: effects cannot disable a Trigger or write an internal lifecycle marker. `set_country_flag` supports only `can_trade`; repurposing it would change gameplay.
- `bot/presentation.py:describe_country`: all extra resources and global variables are displayed. Moving the synthetic receipt to a global variable would still expose bookkeeping as game state. Extra dummy Spirits would also add player-visible, noncanonical mechanics.

**Required capability for independent review:** a generic durable, non-player-facing once-only activation guard, such as an accepted once policy for the transition source or a predicate over existing applied-occurrence/Spirit lifecycle receipts. Its identity must survive reload and later distinct transition facts. This is a capability gap, not an unresolved change to Greece's accepted gameplay. Do not implement a new primitive inside Phase 9 or substitute initial activation, manual activation, a fake resource, or country-specific Python.

## Reproduction and validation

An isolated temporary pytest probe reused the actual Phase 8 `world`/`greece` authoring helpers and services, removed Greece's `eirene_activated` resource, and updated `greece_activate` through `TriggerService.save(expected_revision=1)` to contain only `activate_spirit(children_of_eirene)` with an inactive-Spirit condition. The `world_war_war_active` reward definition stayed unchanged.

For both war-first and flag-first orders, the probe verified the +20/+25 reward, immediate deactivation, unchanged complete snapshots across **two reloads**, and an unchanged reward occurrence/balance after a later flag 1→0→1. It tested that later flag change both with the original war still active and after peace. All **four cases failed only the terminal inactive-State assertion**: the second World War activation made the Spirit active again. The simpler unguarded activation has the same defect. The temporary probe was removed; no failing/xfail test or weakened acceptance test is checked in.

Validation at this HOLD:

- `.venv/bin/python -m pytest -q tests/test_phase8_acceptance.py tests/test_trigger_sources.py tests/test_structured_conditions.py tests/test_wt_rules.py`: **96 passed**.
- `.venv/bin/python -m pytest -q`: **1009 passed**; this is the existing engine baseline, not Phase 9 acceptance.
- `.venv/bin/python scripts/run_game_simulation.py --json`: **PASS**, legacy final digest `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`, Phase 7 scenario PASS, zero remote downloads/uploads.
- Compile, all eight tracked JSON files and `git diff --check`: passed.

No occurrence/move scanning representation changed, so no benchmark rerun was required. Phase 9 completeness, actual-import reload/rendering/behavior gates and imported simulation remain unperformed because there is no production import yet. No live database, Telegram, R2 or Heroku state was touched.

## Next bounded step

Independent review of the Greece activation capability gap and authorization of a separate generic prerequisite if needed. After that prerequisite is accepted, resume the complete 18-country Phase 9 import and its original validation gates; preserve resolved Q1–Q6, all manual text, empty Belgium 12/13, unknown effects and Phase 10 exclusions. Do not begin Phase 10, merge, deploy, modify `main` or open a final PR.
