# 1910 feature program — status

Branch: `features-for-1910`.
Required refinement starting checkpoint: `067ecd0e86c3467e3c37985eaa716866639f468c`.
Local and remote HEAD matched exactly and the worktree was clean before changes.

**Bootstrap prerequisite: independently accepted at `00145dd51f650ad0be9a46d9133e3b3dec06fef0`.**
**Phase 9: HOLD — 0/18 production countries imported.**

Phases 1–8, Greece lifecycle, country fixed caps and clarification `13b9764...`
remain independently accepted. Conditional caps remain removed; unconditional
caps and Hungary's excess-purchase rejection remain accepted. No gameplay phase
was reopened, production dossier imported, Phase 10 work started, PR opened,
merge performed or deployment changed. `bot/main.py` remains unchanged.

## Current implementation and boundary

The separately authorized prerequisite implements opt-in `campaign_bootstrap`
with a stable versioned `dataset_id`, complete initial countries and persisted
Control Decisions, National Spirits and Triggers. Country config now carries
national goals and starting exempt pools. Decision authoring normalization is
extracted without changing Admin behavior; the bundle reuses it and the existing
Spirit/Trigger/conditions/effects/branches/approvals/cap/Deal validators.

The refinement validates raw country fields at the `CampaignBootstrap` boundary
before legacy models can discard unknown keys. Countries accept only the supported
bootstrap fields; modifiers use the existing canonical supported set (no legacy
`income_multiplier` alias here); Deals validate the appropriate keys for canonical
`inputs`/`outputs` or compatibility `resource`/`price_per_unit` format. Both config
entry paths fail closed without database writes or replacing an invalid config
file. Resource/currency names and narrative text remain opaque. Legacy country
templates, modifiers, Deals and seeds retain their compatibility behavior.
Receipt, freshness, runtime modifier and Deal semantics are unchanged.
`formatting.md` now documents both optional initialization metadata keys and
their safety role; neither is political/game state.

A fresh campaign receives the validated complete bundle and
`campaign_bootstrap_receipt: {dataset_id: ...}` in one atomic persistence boundary.
Matching receipts preserve all edits/deletions; existing campaigns and mismatched
IDs receive no imported definitions or replacement. Freshness audits persisted
campaign state, including histories, progression, counters, receipts and unknown
nonempty extensions. Settings, roles, caps and ordinary seed metadata are benign.
`campaign_state_seen` retains legacy campaign evidence on load/commit so deleting
the last country cannot make an observed campaign fresh. No gameplay facts or
opening move are emitted. Existing explicit Admin move-1 initialization works.
Legacy gameplay seeds remain separate and keep missing-seed restoration semantics.

See [CAMPAIGN_BOOTSTRAP.md](../../configuration/CAMPAIGN_BOOTSTRAP.md) for schema,
receipt semantics and intentional fresh-storage setup. The fixture is generic
Alpha/Beta test data only. [PHASE9_IMPORT_HOLD.md](PHASE9_IMPORT_HOLD.md) remains
unchanged as the historical evidence for this prerequisite.

## Validation actually performed

All tests are hermetic; no active database or live services were accessed.

- Pre-change baseline:
  `.venv/bin/python -m pytest -q tests/test_campaign_bootstrap.py tests/test_database.py tests/test_phase1_persistence.py tests/test_persistence_boundary.py tests/test_runtime_config.py tests/test_config_admin_parsing.py`
  — **128 passed in 1.08s**. New field-rejection tests reproduced the permissive
  boundary before the fix; Deal and legacy compatibility checks already passed.
- Focused bootstrap/config/persistence/Decision/Spirit/Trigger gate:
  `.venv/bin/python -m pytest -q tests/test_campaign_bootstrap.py tests/test_database.py tests/test_phase1_persistence.py tests/test_persistence_boundary.py tests/test_runtime_config.py tests/test_config_admin_parsing.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_decision_target_slots.py tests/test_decision_history_moves.py tests/test_spirits.py tests/test_spirit_authoring.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_dispatch.py tests/test_trigger_counters.py`
  — **402 passed in 5.72s**, including **124 bootstrap cases** (29 new). Coverage includes
  whole-bundle receipt/reload/no-op, benign settings, move-7 protection, legacy
  deletion evidence, every campaign collection, Admin edits/deletions, invalid
  definitions/references/IDs, duplicate JSON keys, mocked save and atomic-replace
  failure/retry, concurrent startup, fake R2 restore, no gameplay emissions and
  explicit opening action. New cases cover unknown/typo country, modifier and both
  Deal-format fields through direct/file config, zero saves and unchanged config
  bytes/inode, canonical modifiers, both Deal formats/reload, legacy template/seed
  compatibility and deletion restoration, opaque data names and raw-shape bypasses.
  The generic complete fixture and existing legacy tests were not changed.
- A `.venv/bin/python -` comparison loaded `bot/config.py` from the required
  starting checkpoint via `git show` into an isolated module and compared complete
  `BotConfig.dict()` outputs for the generic fixture: **exactly equal**.
- D + E + T + P + O + U + S suites named in PLAN's gate groups:
  `.venv/bin/python -m pytest -q tests/test_database.py tests/test_phase1_persistence.py tests/test_persistence_boundary.py tests/test_remote_mirroring.py tests/test_registration.py tests/test_utils.py tests/test_player_adapters.py tests/test_main_roles_rules.py tests/test_admin_authorization_boundaries.py tests/test_domain_rules.py tests/test_application_services.py tests/test_phase1_gameplay.py tests/test_campaign_effects.py tests/test_campaign_modifiers.py tests/test_trade_creation.py tests/test_trade_notifications.py tests/test_trade_logging.py tests/test_tradable_resources.py tests/test_resource_caps.py tests/test_resource_filters.py tests/test_resource_formatting.py tests/test_admin_resource_adjust.py tests/test_admin_globals.py tests/test_admin_modifiers.py tests/test_admin_help.py tests/test_admin_tokens.py tests/test_admin_i18n_default_language.py tests/test_i18n.py tests/test_i18n_contract.py tests/test_keyboards.py tests/test_phase6_architecture.py tests/test_game_simulation.py tests/test_sysadmin_self_test.py`
  — **307 passed in 5.55s**. Includes architecture/import-cycle, callback/command inventories,
  i18n contracts, ownership/roles, trades/economy and diagnostic isolation.
- Final `.venv/bin/python -m pytest -q` — **1214 passed in 18.80s**.
- `.venv/bin/python scripts/run_game_simulation.py --json` — **PASS**, 25 countries,
  50 players, 3 moves; 18 local saves, 15 synthetic Telegram updates, zero remote
  downloads/uploads; accepted global-rule/war scenario also passed. Final digest:
  `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`.
- `.venv/bin/python -m compileall -q bot scripts tests` — passed.
- All **9 tracked JSON files** parsed successfully with `json.loads` over the
  `.json` paths returned by `git ls-files -z` (via `.venv/bin/python -`).
- Final diff review and `git diff --check` — passed. Explicit `git diff --exit-code`
  checks confirmed no changes to production `config.json`, `bot/main.py`, bootstrap
  installation/persistence/Deal code, the generic fixture, PLAN or the import HOLD
  document. No benchmark: this refinement is startup/config validation only.

## Current Phase 9 import gate

The next production preflight found one remaining generic capability gap and one source-sign ambiguity. The user resolved both explicitly:
- Serbia `Всі сили для домовини!` is an unlimited exchange: 20 happiness + 100 finances → 20 cap-exempt soldiers. Authorize a **generic** Deal extension for cap-exempt military outputs; use `max_per_move = 0`; no Serbia-specific Python.
- Russia Decision 7 `Галицько-Буковинське генерал-губернаторство` applies **UNR −15 happiness** (plus −50 finances), not +15.

The Russian item is now a source clarification only. The Serbia item is a bounded engine prerequisite. Production `config.json` and the 18-country dossier remain unchanged at 0/18 until that generic Deal prerequisite is independently accepted.

## Next bounded step

Implement only the generic cap-exempt Deal-output prerequisite in a fresh session, validate it independently, and keep Phase 9 HOLD at 0/18. After independent PASS, resume the full 18-country import in another fresh session. No Phase 10, PR, merge, deploy or `main` work.
