# 1910 feature program — status

Branch: `features-for-1910`.
Required starting checkpoint: `39f90cae0b8a14314a57ad7d3153a3042349c1b9`.
Local and remote HEAD matched exactly and the worktree was clean before changes.

**Bootstrap prerequisite: PASS-ready for independent review.**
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

- Pre-change startup/persistence baseline: `test_database`, `test_phase1_persistence`,
  `test_persistence_boundary`, `test_runtime_config` — **31 passed**.
- Focused bootstrap/config/persistence/Decision/Spirit/Trigger gate:
  `.venv/bin/python -m pytest -q tests/test_campaign_bootstrap.py tests/test_database.py tests/test_phase1_persistence.py tests/test_persistence_boundary.py tests/test_runtime_config.py tests/test_config_admin_parsing.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_decision_target_slots.py tests/test_decision_history_moves.py tests/test_spirits.py tests/test_spirit_authoring.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_dispatch.py tests/test_trigger_counters.py`
  — **373 passed in 4.92s**, including 95 bootstrap cases. Coverage includes
  whole-bundle receipt/reload/no-op, benign settings, move-7 protection, legacy
  deletion evidence, every campaign collection, Admin edits/deletions, invalid
  definitions/references/IDs, duplicate JSON keys, mocked save and atomic-replace
  failure/retry, concurrent startup, fake R2 restore, no gameplay emissions and
  explicit opening action. Existing legacy tests were not edited.
- D + E + T + P + O + U + S suites named in PLAN's gate groups — **307 passed in
  5.65s**. Includes architecture/import-cycle, callback/command inventories,
  i18n contracts, ownership/roles, trades/economy and diagnostic isolation.
- Final `.venv/bin/python -m pytest -q` — **1185 passed in 17.70s**.
- `.venv/bin/python scripts/run_game_simulation.py --json` — **PASS**, 25 countries,
  50 players, 3 moves; 18 local saves, 15 synthetic Telegram updates, zero remote
  downloads/uploads; accepted global-rule/war scenario also passed. Final digest:
  `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`.
- `.venv/bin/python -m compileall -q bot scripts tests` — passed.
- All **9 tracked JSON files** parsed successfully, including the new fixture.
- Final diff review and `git diff --check` — passed. No separate performance
  benchmark: full definition validation is startup-only; the evidence guard
  short-circuits after a receipt/retained marker exists.

## Next bounded step

Independent review of this bootstrap prerequisite at the pushed checkpoint.
It is PASS-ready, not independently accepted. After acceptance, restart Phase 9
in a fresh session from that checkpoint and perform the full corrected 18/18
import and its original completeness/persistence/behavior/UX validation gates.
Do not resume import in this session. No Phase 10, PR, merge, deploy or `main` work.
