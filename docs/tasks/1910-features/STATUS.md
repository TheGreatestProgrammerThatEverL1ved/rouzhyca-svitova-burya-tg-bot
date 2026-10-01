# 1910 feature program — status

Branch: `features-for-1910`. Starting remote checkpoint: `301eef114a6fc290d1de93e3796f9c2d09a6bde2`, verified with `git ls-remote origin refs/heads/features-for-1910` on 2026-10-01 before changes; the worktree was clean. Phase 1–8 previously accepted checkpoint: `f54028835353ce91945cfdafe569a663d215d189`.

**Phase 8 / Step 8.4 was reopened narrowly because production-import review exposed the Greece lifecycle gap. The generic refinement and clean acceptance fixture now pass and are ready for independent re-review. This is not an independent Phase 8 PASS. Phase 9 remains HOLD, with 0/18 production countries/factions imported.**

## Generic capability and compatibility

Transition Trigger sources `world_war_changed`, `spirit_changed`, `war_started` and `war_ended` optionally accept `repeat: "once"`. They use the existing occurrence key with a stable `once` source identity, scoped to Trigger ID/source kind, rather than a distinct transition fact ID. The first accepted matching transition consumes the source; skipped/failed results are terminal as before. Disabling/re-enabling, editing actions/conditions/country/selector, duplicate delivery and reload do not reset that receipt. Persistence failure rolls back the fact, occurrence and effects together and permits a safe retry.

No new persistence collection or schema migration is needed. Accepted occurrence/request snapshots remain immutable. Definitions without the option retain their exact normalized source shape and distinct-transition behavior. No occurrence-history scan, candidate-selection scan or move/cap scanning strategy changed; the policy only selects a constant source identity. A benchmark rerun is therefore not required for this bounded refinement.

Admin authoring uses the existing Other source JSON editor. EN/UK Help includes a real once-only World War example, supported transition families, omission behavior and terminal consumption semantics. Both examples pass the actual parser; Help remains within 4096 characters (EN 3898, UK 3946). Existing authoring controls, roles and callback contracts are unchanged.

## Clean Greece acceptance

The synthetic `eirene_activated` resource is removed entirely from `tests/test_phase8_acceptance.py`. Greece uses only the actual Spirit plus two Admin-authored generic definitions:

- Inactive `Діти Ерени` activates on `world_war_changed` to 1 with `repeat: "once"`.
- Existing `world_war_war_active` grants +20 steel/+25 divisions and deactivates the active Spirit in one reward commit, independently of event order.

Tests prove war-first and World-War-first orderings, activation before reward, reload between activation and reward, reload after completion, duplicate first-transition delivery both before and after reward, later flag 1→0→1 with the original war still active, and flag 1→0/peace/later 0→1/new war. Completed lifecycles remain inactive with one reward and unchanged accepted occurrences. Separate fixture assertions compare country/global state before and after authoring and require exactly the canonical Spirit and two generic definitions: no extra resource, fake global, dummy Spirit or player-visible lifecycle marker. Neutral recurring Greece choices remain manual.

The rest of Step 8.4 was re-reviewed and passed unchanged: Russia duration/restarted/overlapping wars; Ottoman timed choices, pending requests and foreign approvals; Britain exact bands, recurring effects and fixed Deals; Poland requested happiness and built-infrastructure counters; USA move-5 trade access; Romania authoritative five-trade readiness. The isolated combined Phase 8 simulation still matches across two runs with legacy follow-up, scheduled effects, WT/war accounting, caps and manual boundaries.

## Validation

- Pre-change focused baseline: `.venv/bin/python -m pytest -q tests/test_trigger_sources.py tests/test_phase8_acceptance.py tests/test_admin_triggers.py tests/test_i18n.py tests/test_i18n_contract.py`: **85 passed**.
- Final focused transition/Step 8.4/Admin/i18n: `.venv/bin/python -m pytest -q tests/test_trigger_sources.py tests/test_phase8_acceptance.py tests/test_admin_triggers.py tests/test_admin_help.py tests/test_i18n.py tests/test_i18n_contract.py`: **112 passed**. Covers ordinary transition recurrence, once-only policy validation, normalization/reload, immutable pending requests, editing selectors, terminal skipped/failed receipts and save rollback/retry.
- PLAN D + E + T + P + O + U + S gate: **307 passed** across the named decision, trade, economy, persistence, ownership, UI and system suites. The full suite below also includes newer trade/source/condition suites.
- `.venv/bin/python -m pytest -q`: **1032 passed**.
- `.venv/bin/python scripts/run_game_simulation.py --json`: **PASS**; legacy final digest `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`, Phase 7 scenario PASS, zero remote downloads/uploads. The full suite includes the twice-run composed Phase 8 deterministic simulation.
- `.venv/bin/python -m compileall -q bot scripts tests`: passed; all **eight tracked JSON files** parse; EN/UK JSON comparison confirms only Trigger Help changed.
- `git diff --check`: passed. Final diff is confined to generic transition policy, acceptance/regression tests, Trigger Help and this program's PLAN/STATUS. No Phase 9 import or speculative query/scripting engine work.

No live database, Telegram, R2 or Heroku state was touched. No production country definitions or imported-data audits/tests were added. The Q4 documentation correction accepted at the starting checkpoint remains intact.

## Next bounded step

Stop for independent re-review of the reopened Phase 8 / Step 8.4 refinement. Phase 9 stays HOLD at 0/18 until that prerequisite is independently accepted and a later goal resumes import. Preserve resolved Q1–Q6 and manual boundaries. Do not begin Phase 10, merge, deploy, modify `main` or open a PR.
