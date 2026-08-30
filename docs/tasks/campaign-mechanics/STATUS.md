# Campaign Mechanics Refactor Status

## Goal

Remove legacy session-specific Global Rules and Passive Effects, then rebuild the useful capability as small generic campaign mechanics managed through the Telegram admin UI and persisted through the normal JSON/R2 boundary.

Detailed plan: `docs/tasks/campaign-mechanics/PLAN.md`.

## Baseline

- Branch: `refactor-v2`
- Task baseline commit: `aabc225b6948f1a10edbc7ea62df50913de74361`
- Previous repository-wide refactor and final validation were completed before this task began.
- Bilingual game rules and bot-scope guidance are present under `docs/game-rules/`.

## Current phase

**Phase 2 implementation complete; candidate ready for independent review.**

Phase 3 is next and has not started.

## Important Phase 1 findings

- Legacy `rules` and `passive_effects` keys are no longer owned, normalized, seeded, or consumed. Unknown top-level JSON remains preserved by the existing persistence boundary, so old data stays inert without a migration framework.
- Old config files containing those keys still load because removed fields are ignored by `BotConfig`; the checked-in config/defaults no longer create them.
- Standard trades are now always broadcast as ordinary product behavior. A persisted `broadcast_standard_trades` entry cannot disable the broadcast.
- Resource-cap `per_resource` ratios remain supported. Only the unrelated legacy Passive Effects `per_resource` / `per_building` semantics were removed.
- The remaining modifier and resource-cap admin workflows moved from `admin_rules.py` to the cohesive `admin_economy.py`; no replacement Campaign Effects implementation was added.
- The existing modifier UI still accepts arbitrary keys. Restricting it to consumed capabilities remains Phase 4 work.

## Important Phase 2 findings

- `bot/domain/decisions.py` remains the smallest cohesive owner for the reusable pure primitives. It now exposes shared condition normalization/comparison parsing and generic state-change application without adding a second effects module.
- The parallel condition evaluator, operand/country lookup, foreign-reference classifier, and resource projector in `admin_decisions.py` were unused authority left behind by the earlier refactor and have been removed.
- Telegram retains input parsing, localized formatting, workflow state, and presentation policy. Condition formatting/normalization and player availability checks now use the domain primitives directly.
- Control Decision local-versus-foreign failure policy, production/decision/cap ordering, negative-resource rejection, history/choice updates, and one-commit move persistence remain unchanged and are covered by focused tests.
- No Scheduled Campaign Effects, persistence/UI, or modifier redesign work was introduced.

## Execution policy

Use one fresh Codex session per phase. Do not combine later phases into the current run.

After each phase:

1. commit the bounded change;
2. record the accepted commit and validation here;
3. have the commit reviewed independently before starting the next phase;
4. update only remaining-work notes, not a verbose changelog.

## Accepted phases

- **Phase 1 — Remove legacy campaign mechanics**
  - Accepted candidate commit: `219f24add969c0e13bc7362d2851e3bee981bf47`
  - Pre-change baseline: `.venv/bin/python -m pytest -q` — `194 passed in 1.68s`.
  - Focused validation: `.venv/bin/python -m pytest -q tests/test_config_admin_parsing.py tests/test_database.py tests/test_domain_rules.py tests/test_application_services.py tests/test_phase1_gameplay.py tests/test_runtime_config.py tests/test_resource_caps.py tests/test_keyboards.py tests/test_phase6_architecture.py tests/test_i18n.py` — `70 passed in 0.92s`.
  - Full hermetic validation: `.venv/bin/python -m pytest -q` — `192 passed in 1.43s`.
  - Compile validation: `.venv/bin/python -m compileall -q bot tests` — exit `0`.
  - JSON validation: `config.json`, `example_database.json`, both bundled locale files, and `tests/fixtures/database_current.json` parsed successfully.
  - Diff validation: `git diff --cached --check` — exit `0`; active-source legacy identifier search returned no matches outside compatibility tests and task documentation.
- **Phase 2 — Consolidate reusable condition/effect primitives**
  - Accepted candidate commit: `964f775119933f76f54897a0231b3df23786360b`.
  - Pre-change baseline: `.venv/bin/python -m pytest -q` — `192 passed in 1.51s`.
  - Focused validation: `.venv/bin/python -m pytest -q tests/test_domain_rules.py tests/test_application_services.py tests/test_phase1_gameplay.py tests/test_main_helpers.py tests/test_player_adapters.py` — `49 passed in 0.72s`.
  - Full hermetic validation: `.venv/bin/python -m pytest -q` — `198 passed in 1.48s`.
  - Compile validation: `.venv/bin/python -m compileall -q bot tests` — exit `0`.
  - Import validation: `.venv/bin/python -c 'import bot.domain.decisions; import bot.domain.moves; import bot.application.decisions; import bot.telegram.admin_decisions; import bot.telegram.common; import bot.telegram.decisions'` — exit `0`.
  - Diff validation: `git diff --cached --check` — exit `0`.

## Next phase

Phase 3 — add dynamic Scheduled Campaign Effects with admin-managed CRUD and normal JSON/R2 persistence.
