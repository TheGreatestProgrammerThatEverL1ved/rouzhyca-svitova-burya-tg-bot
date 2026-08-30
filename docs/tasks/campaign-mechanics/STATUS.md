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

**Final Validation complete. The campaign-mechanics implementation is complete and ready for independent final acceptance.**

Accepted Phase 5 baseline: `2849039efd9260136b26b936ccf93f9134778cc5`.

Final Validation corrective commit: `b9bfa66e487479d631346e2faba412626bab6509`.

## Final Validation findings

- Final Validation found one concrete persistence-model defect: Scheduled Campaign Effect schedule and delta fields accepted non-integer values through `int(...)`, silently changing values such as `1.9` to `1`. The corrective commit now rejects booleans, strings, and fractional numbers at the domain boundary and adds focused regression cases for start/end/every fields plus country/global deltas.
- No other correctness, compatibility, documentation, scope, or architecture defect was found. The cumulative diff from `aabc225b6948f1a10edbc7ea62df50913de74361` remains limited to the accepted campaign-mechanics program and its tests/docs; dependency, Python, and deployment metadata are unchanged.
- Legacy Global Rules and Passive Effects have no active config, domain, runtime, callback, locale, or admin ownership. Old `rules` / `passive_effects` JSON survives normalization as inert unknown top-level data, while checked-in/default config cannot seed either feature. `broadcast_standard_trades` remains only the ordinary unconditional trade-broadcast operation. All remaining `per_resource` product references belong to resource-cap configuration/enforcement; `per_building` is absent from product sources.
- Scheduled Campaign Effects retain strict validated persistence, country one/selected/all targeting and global scope, inclusive start/end/every-N scheduling, shared safe conditions, resource/global deltas, toggle/delete, missing-target and negative-resource isolation, one-time global application, JSON/fake-R2 round trips, authorized Telegram CRUD, and stale callback/input handling. Move progression still commits production, Control Decisions, Scheduled Effects, caps, choice cleanup, and move increment in one database transition.
- Conditional Campaign Modifiers expose exactly the eight canonical calculation capabilities. `income_multiplier` remains a static compatibility alias only; canonical static values win, matching definitions multiply transiently in stable-ID order, and unsupported static keys stay inert. Production and cap eligibility use the required single snapshots, and building display/charge plus move, trade, admin-cap, and admin-resource-adjust cap paths resolve current effective modifiers without persisting them into static country state.
- Existing Control Decision, production, construction, cap, trade/deal, global-variable, resource, war-bookkeeping, role, registration, localization, notification, and callback contracts remain covered and green. Domain/application code remains Telegram-independent, JSON/R2 ownership is unchanged, the Admin Panel exposes Base country modifiers / Scheduled effects / Conditional modifiers, and no country/session-specific branch, named campaign handler, `eval`/`exec`, plugin/event framework, scripting/formula language, or priority system was introduced.

## Final Validation evidence

- Clean accepted-head baseline: `git status --short --branch` at `2849039efd9260136b26b936ccf93f9134778cc5` showed no worktree changes; `.venv/bin/python -m pytest -q` — `284 passed in 1.69s`.
- Corrective focused validation: `.venv/bin/python -m pytest -q tests/test_campaign_effects.py tests/test_admin_campaign_effects.py tests/test_database.py tests/test_application_services.py tests/test_phase1_gameplay.py` — `57 passed in 0.54s`.
- Post-correction full hermetic validation: `.venv/bin/python -m pytest -q` — `284 passed in 1.75s`.
- Campaign/persistence/cap validation: `.venv/bin/python -m pytest -q tests/test_campaign_effects.py tests/test_admin_campaign_effects.py tests/test_campaign_modifiers.py tests/test_admin_campaign_modifiers.py tests/test_admin_modifiers.py tests/test_admin_resource_adjust.py tests/test_resource_caps.py tests/test_database.py tests/test_persistence_boundary.py` — `115 passed in 0.65s`.
- Architecture, callback, authorization, and localization validation: `.venv/bin/python -m pytest -q tests/test_phase6_architecture.py tests/test_keyboards.py tests/test_player_adapters.py tests/test_admin_authorization_boundaries.py tests/test_i18n.py` — `40 passed in 1.10s`; the dedicated architecture inventory also passed separately (`5 passed in 0.69s`).
- `.venv/bin/python -m compileall -q bot tests` — exit `0`; recursive import of all `57` production modules — exit `0`; all `7` checked-in JSON/config/locale/fixture/example files parsed successfully; `.venv/bin/python -m pip check` reported no broken requirements.
- Campaign documentation/model check parsed the current `formatting.md` Scheduled Effect and Campaign Modifier examples through their domain models (`2` effects, `1` modifier) and confirmed the same eight-key catalog across config, domain, and presentation.
- Fake-mirror restore/reload/upload validation restored complete Scheduled Effect and Campaign Modifier definitions through `Database`, preserved legacy `rules` / `passive_effects` inertly, and uploaded a toggle through `data/database.json`. A post-trade cap probe in both country insertion orders produced the same post-trade conditional cap result (`B.divisions == 10`).
- `git diff --check` and `git diff --check aabc225b6948f1a10edbc7ea62df50913de74361..HEAD` — exit `0`; `git diff --exit-code aabc225b6948f1a10edbc7ea62df50913de74361..HEAD -- requirements.in requirements.txt Procfile .python-version` — exit `0`.
- Product-source residue searches returned no Global Rules/Passive Effects implementation or admin identifiers and no `per_resource` / `per_building` references in either campaign mechanism. Prohibited generic-mechanism and country-specific comparison-branch searches returned no matches. Callback AST inventory found no direct Admin Panel callback command without a router owner; the retained `broadcast_standard_trades` search returned only its function and unconditional move call.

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

## Important Phase 3 findings

- Scheduled Campaign Effects use a strict persisted model with UUID identity, editable name and enabled state, separate country/global scopes, explicit one/selected/all-country targets, validated start/end/every-N schedules, shared safe conditions, and explicit resource or global deltas. Country and global actions cannot be mixed in one definition, and `move_number` cannot be changed by an effect.
- Effects run after all production and Control Decisions and before caps, matching the former opening-effect location without restoring legacy Passive Effects. Later definitions see earlier effects; within one country effect, every target is evaluated against the same pre-effect snapshot. Negative-resource targets, missing countries, and nonnumeric global targets are skipped independently and reported in the structured move result; a global effect applies exactly once.
- `MoveService.progress()` still performs one database commit. Definitions are normalized through Database → JSON → R2; malformed definitions and duplicate IDs are dropped on load, stale country targets remain valid but safe, and legacy `rules`/`passive_effects` remain inert with no config seeding or migration.
- The Phase 2 pure condition/change primitives moved from `bot/domain/decisions.py` to the neutral `bot/domain/state_changes.py` because Scheduled Effects are now a genuine second domain consumer. Control Decision behavior and failure policy remain unchanged.
- The authorized Admin Panel now provides paginated list/detail, guided create/edit, selectable country targets, preview-before-save, enable/disable, and confirmed deletion with callback-token expiry handling. English and Ukrainian UI strings are included. No modifier or Phase 4 behavior was added.
- Named war conditions now distinguish an omitted opponent from an unknown or deleted named opponent. Generic `at war` still matches any active war; `at war with <country>` requires that case-insensitively matched current country in the same active war. Ended wars remain false. The shared primitive fixes both Control Decisions and Scheduled Campaign Effects without syntax, ordering, persistence, admin, or modifier changes.

## Important Phase 4A findings

- `CountryModifiers` is the source for the supported catalog: factory, military-factory, and shipyard production; division and ship caps; and the three matching construction-cost multipliers. Focused behavior tests verify all eight live calculation points, and presentation metadata is constrained to the same catalog.
- The modifier chooser now exposes only canonical supported capabilities. The manual key button, manual workflow stage, text-router handler, and their obsolete locale strings are removed; persisted unknown keys and the legacy `income_multiplier` alias do not become separate choices.
- The final admin write boundary canonicalizes the legacy alias and rejects unsupported stale/tampered state before persistence, clearing the stale workflow. Existing unknown keys remain untouched as inert data, and editing factory production writes `factory_production` while runtime production still falls back to persisted `income_multiplier` data.
- No conditional modifiers, Campaign Effect integration, schedules, targeting, priority system, formula system, migration, or Phase 5 admin restructuring were added. Phase 4B remains separate.

## Important Phase 4B findings

- The eight-key supported vocabulary and `income_multiplier` compatibility alias now live in the neutral pure-domain Campaign Modifier module. Persisted Campaign Modifiers have strict UUID identity, name/enabled state, one/selected/all-country targeting, one canonical supported key, a positive finite multiplier, and shared safe conditions; malformed definitions and duplicate IDs are dropped deterministically during JSON normalization.
- Effective modifiers are transient and deterministic: canonical static values take precedence, factory production falls back to legacy `income_multiplier` only when canonical data is absent, and matching Campaign Modifiers multiply the base in stable-ID order. Unknown static keys remain inert, and effective values are never written into country `modifiers`.
- Move production resolves all eligibility from one pre-production snapshot. Cap eligibility resolves from one post-production/post-Control-Decision/post-Scheduled-Effect snapshot immediately before enforcement, so neither country iteration nor cap enforcement changes another country's eligibility. Move progression still persists through one Database commit.
- Building-price display uses the current snapshot, while the purchase application service recomputes effective modifiers and cost inside the actual Database transition. All three production, construction-cost and both cap capabilities are covered at their real calculation boundaries. Immediate resource-cap edits, trade enforcement and existing admin resource adjustment cap paths also use effective modifier semantics.
- Database CRUD covers list/read, create/update, toggle and delete through the existing JSON/R2 boundary without config seeding. The focused authorized Telegram module provides paginated list/detail, guided one/selected/all target selection, catalog-button modifier selection, multiplier and optional conditions, preview-before-save, edit, toggle and confirmed delete in English and Ukrainian; stale callbacks/input and tampered unsupported keys are safe.
- A global/all-country admin resource adjustment now applies every eligible delta first, resolves one post-adjustment effective-modifier mapping, and only then enforces caps for the adjusted countries within the same Database transition. Cross-country cap conditions therefore see all intended deltas and are independent of persisted country iteration order; single-country adjustment semantics are unchanged.
- Scheduled Campaign Effects remain a separate delta-at-move mechanism. Their ordering and Control Decision behavior are unchanged; no schedules, formulas, priority, additive operations, generic actions, scripts, named handlers, country branches or Phase 5 panel restructuring were introduced.

## Important Phase 5 findings

- Product documentation now identifies `config.json` as stable defaults/bootstrap/seed configuration, static country modifiers as supported base configuration/state, and the authorized Telegram workflows as the normal control plane for Scheduled Campaign Effects and Conditional Campaign Modifiers. JSON remains the human-readable persistence/export representation without being the required campaign setup interface.
- `formatting.md` documents both current campaign collections directly from their domain models, including scopes, targeting cardinality, conditions, schedules, changes, the eight-key modifier catalog, and the distinction from static country modifiers. `example_database.json` now includes `registration_password_required` and safe empty `scheduled_campaign_effects` / `campaign_modifiers` collections.
- Country presentation now lists only canonical supported static modifiers, falls back from `factory_production` to the persisted `income_multiplier` compatibility alias, gives the canonical value precedence when both exist, and leaves unsupported legacy keys persisted but hidden as inert data.
- The Admin Panel now labels static entries as **Base country modifiers** in English and Ukrainian while keeping Scheduled Effects and Conditional Modifiers adjacent. Searches and history inspection found no live obsolete Global Rules/legacy Passive Effects callbacks, locales, helpers, imports, config ownership or fallbacks to remove; compatibility tests remain intentional, `broadcast_standard_trades` is ordinary product behavior, and resource-cap `per_resource` remains supported.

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
- **Phase 3 — Add dynamic Scheduled Campaign Effects**
  - Accepted candidate commit: `e802f0f502a131f62237979d966ea83db6648da7`.
  - War-condition corrective commit: `da2c62084da2c164589aa7a60a375f78f36d30e4`.
  - Pre-change baseline: `.venv/bin/python -m pytest -q` — `198 passed in 1.49s`.
  - Focused validation: `.venv/bin/python -m pytest -q tests/test_campaign_effects.py tests/test_admin_campaign_effects.py tests/test_database.py tests/test_domain_rules.py tests/test_application_services.py tests/test_phase1_gameplay.py tests/test_persistence_boundary.py tests/test_admin_authorization_boundaries.py tests/test_main_helpers.py tests/test_keyboards.py tests/test_i18n.py tests/test_phase6_architecture.py` — `116 passed in 1.11s`.
  - Full hermetic validation: `.venv/bin/python -m pytest -q` — `223 passed in 1.62s`.
  - Compile validation: `.venv/bin/python -m compileall -q bot tests` — exit `0`.
  - Import validation for every touched runtime boundary — exit `0`.
  - JSON validation: `config.json`, `example_database.json`, all bundled locale files, and both database fixtures parsed successfully.
  - Diff validation: `git diff --cached --check` and `git diff --check` — exit `0`; targeted forbidden-identifier search found no legacy Passive Effects vocabulary, magic rule names, or conditional modifiers in the new Phase 3 domain/admin sources.
  - Correction focused validation: `.venv/bin/python -m pytest -q tests/test_domain_rules.py tests/test_campaign_effects.py tests/test_application_services.py tests/test_phase1_gameplay.py` — `53 passed in 0.46s`.
  - Correction full hermetic validation: `.venv/bin/python -m pytest -q` — `227 passed in 1.52s`.
  - Correction compile/import validation: `.venv/bin/python -m compileall -q bot tests` and imports for `bot.domain.state_changes`, Campaign Effects, moves, and decision/move application services — exit `0`.
  - Correction diff validation: `git diff --check` and `git diff --cached --check` — exit `0`.
- **Phase 4A — Supported Modifier Catalog Hardening**
  - Accepted candidate commit: `9e16ff3e0927dbfca72428bb3ce247a8ca306545`.
  - Pre-change baseline: `.venv/bin/python -m pytest -q` — `227 passed in 1.70s`.
  - Focused validation: `.venv/bin/python -m pytest -q tests/test_admin_modifiers.py tests/test_utils.py tests/test_resource_caps.py tests/test_domain_rules.py tests/test_config_admin_parsing.py tests/test_database.py tests/test_phase1_gameplay.py tests/test_admin_authorization_boundaries.py tests/test_player_adapters.py tests/test_i18n.py` — `83 passed in 0.88s`.
  - Full hermetic validation: `.venv/bin/python -m pytest -q` — `238 passed in 1.73s`.
  - Compile validation: `.venv/bin/python -m compileall -q bot tests` — exit `0`.
  - Import validation for config, economy domain, presentation, modifier admin, country purchase, and text-router boundaries — exit `0`.
  - JSON validation: `config.json`, `example_database.json`, all bundled locale files, and both database fixtures parsed successfully (`7` files).
  - Diff validation: `git diff --cached --check` — exit `0`; targeted manual-modifier path search returned no matches, and final write-site inspection found no path around the supported-catalog validation.
- **Phase 4B — Conditional Campaign Modifiers**
  - Accepted candidate commit: `e9f7b026494afefdf15929a67404fd06ce81ded0`.
  - Global resource-adjustment cap-snapshot correction: `0ae0f70e0ab9ea5761c4ebd3d736560fdfb019d3`.
  - Pre-change baseline: `.venv/bin/python -m pytest -q` — `238 passed in 1.77s` at accepted Phase 4A head `96545778b2fc8a8c4160565fd1d6dc88c1786d32`.
  - Focused validation: `.venv/bin/python -m pytest -q tests/test_campaign_modifiers.py tests/test_admin_campaign_modifiers.py tests/test_admin_modifiers.py tests/test_campaign_effects.py tests/test_admin_campaign_effects.py tests/test_database.py tests/test_domain_rules.py tests/test_application_services.py tests/test_phase1_gameplay.py tests/test_persistence_boundary.py tests/test_resource_caps.py tests/test_admin_authorization_boundaries.py tests/test_keyboards.py tests/test_i18n.py tests/test_trade_creation.py tests/test_trade_logging.py tests/test_trade_notifications.py tests/test_admin_resource_adjust.py tests/test_player_adapters.py` — `184 passed in 1.27s`.
  - Full hermetic validation: `.venv/bin/python -m pytest -q` — `281 passed in 1.83s`.
  - Compile validation: `.venv/bin/python -m compileall -q bot tests` — exit `0`.
  - Import validation for every touched domain, config, persistence, application, presentation, Telegram and composition boundary — exit `0`.
  - JSON validation: `config.json`, `example_database.json`, all bundled locale files, and both database fixtures parsed successfully (`7` files).
  - Diff validation: `git diff --cached --check` and `git diff --check` — exit `0`; targeted searches found no arbitrary modifier-key input path, duplicate condition evaluator, schedule/priority/formula/script engine, named campaign rule or country-specific branch. Final write-site inspection found no path that persists effective values into static country modifiers.
  - Correction pre-change baseline: `.venv/bin/python -m pytest -q` — `281 passed in 1.91s` at accepted Phase 4B head `2f416d747898eed769c247959b9011e6c5638d78`.
  - Correction focused validation: `.venv/bin/python -m pytest -q tests/test_campaign_modifiers.py tests/test_admin_resource_adjust.py tests/test_resource_caps.py tests/test_admin_modifiers.py tests/test_application_services.py tests/test_campaign_effects.py tests/test_phase1_gameplay.py tests/test_trade_creation.py tests/test_trade_logging.py tests/test_trade_notifications.py` — `106 passed in 0.72s`.
  - Correction full hermetic validation: `.venv/bin/python -m pytest -q` — `282 passed in 1.95s`.
  - Correction compile/import validation: `.venv/bin/python -m compileall -q bot tests` and imports for Campaign Modifiers, economy, admin country/economy, moves and trades — exit `0`.
  - Correction diff validation: `git diff --cached --check` and `git diff --check` — exit `0`; the implementation/test diff is limited to the global resource-adjustment cap timing and its insertion-order regression.
- **Phase 5 — Integration and admin cleanup**
  - Accepted candidate commit: `33b52accca621babecf29ec009f21dc5594015fc`.
  - Pre-change baseline: `.venv/bin/python -m pytest -q` — `282 passed in 1.89s` at accepted Phase 4 head `b24926c93888d0babc09d83c1c7e9f1237544c66`.
  - Focused validation: `.venv/bin/python -m pytest -q tests/test_resource_formatting.py tests/test_i18n.py tests/test_keyboards.py tests/test_database.py tests/test_admin_modifiers.py tests/test_admin_campaign_effects.py tests/test_admin_campaign_modifiers.py` — `67 passed in 0.56s`.
  - Full hermetic validation: `.venv/bin/python -m pytest -q` — `284 passed in 1.93s`.
  - Compile validation: `.venv/bin/python -m compileall -q bot tests` — exit `0`.
  - Import validation: presentation, keyboards, i18n, database, both campaign domain models, admin router/economy, and both campaign admin modules imported successfully — exit `0`.
  - Schema/example validation: all Scheduled Campaign Effect and Campaign Modifier examples added to `formatting.md` parsed and validated through their actual domain models; `config.json`, `example_database.json`, all three bundled locale files, and both database fixtures parsed successfully (`7` files).
  - Diff/residue validation: `git diff --check` and `git diff --cached --check` — exit `0`; product-source/config/locale/documentation searches found no obsolete configurable Global Rules or legacy Passive Effects identifiers, and retained `per_resource` references were confirmed as resource-cap behavior.

## Next phase

Independent final acceptance only. Keep `docs/tasks/campaign-mechanics/` for that review; do not delete it yet.
