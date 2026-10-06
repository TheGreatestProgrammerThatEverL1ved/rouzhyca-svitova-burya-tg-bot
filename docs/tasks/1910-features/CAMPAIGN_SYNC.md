# Goal B — 1910 Campaign Sync

## Mission and checkpoint

Synchronize the canonical rules/dossier, implementation contract, Manual tracker,
production `campaign_bootstrap` and exact source/behavior tests with the supplied
Goal B changes. Goal A is **independently accepted** at
`50dd31bec29fdf785d1bad9ba988a33c147e9a74`. Clean local HEAD and live
`origin/features-for-1910` matched that checkpoint before edits, with no later
commits. Work only on this branch. Goal B is **PASS-ready for independent review**. This is implementation
evidence, not independent acceptance or production readiness. Final testing
follows Goal C or Goal D.

## Constraints and decisions

Use existing generic effects, Country Approval and construction counters.
Keep combat, political independence, treaties, territory and arbitrary exhibition
participants manual. Preserve existing installed campaigns and Testing DBs;
change only the future bootstrap/reset baseline. No Goal C restructuring,
final production database, Step: Last mechanics, PR, merge or deployment.

Romania Decision 10 retains its ID. Belgium's former Decision 14 keeps
`belgium-decision-14` while becoming visible number 13; the removed empty
`belgium-decision-13` disappears. Italy's editable first Spirit slot keeps
`italy-spirit-01`, replacing its prior rule rather than adding another Spirit.
The new factory-purchase Trigger uses the generic Spirit-active predicate.
Construction progress persists across moves and counts only building purchases.

## Work and done-when evidence

1. Synchronize all supplied country changes, battle losses and description-only
   agreements in current canonical files; retain both manual ambiguities.
2. Update production definitions, exact inventory and source-fidelity tests;
   prove Greece acceptance/decline/affordability/live ownership/reload/rendering,
   Poland strict threshold and effects, Italy sequential/batch purchase rewards
   and grant exclusions, Belgium numbering/effects, Britain starting resources,
   Romania identity and future Testing reset baseline.
3. Run focused suites then full hermetic validation, simulation and isolated
   whole-system Test Performance; compile/JSON/config/contracts/diff checks.
4. Review full objective and diff; record evidence and exact inventory; mark
   only **PASS-ready for independent review**, commit coherently, push, verify
   clean worktree and live remote/local equality, then stop.

## Result and inventory

Canonical EN/UK rules now use winner 20% / loser 40% base battle losses.
The current dossier, corrections, contract, Manual and production bootstrap agree.
Automatic: Greece 8 WT >50/−10 happiness; Greece 12 Britain's atomic approval
bundle (−150 money/+15 steel Britain, +25 steel Greece); Poland 7 strict support
>10 and −8 support/+30 happiness/+1 factory/+1 military factory with accepted
Spirit removal; Belgium 12 −100 money/WT −5 and renumbered 13 −5 happiness;
Italy factory-purchase pair reward; Britain's exact revised starting balances;
Romania's title change with its existing behavior/ID retained.

Manual: combat and tactics; Greece 8 worldwide one-move infrastructure at 50%;
Romania's nonwar political-agreement reward choice, maximum twice per move;
Bulgaria +1 military factory per new territory; Belgium +5 happiness for every
human-defined exhibition participant, without a limit; description-only starting
diplomatic agreements; political independence. Existing manual boundaries and
all three Step: Last mechanics remain. No synthetic treaty/territory/combat state.

Exact inventory: **18 countries, 202 Decisions, 38 Spirits, 15 Triggers, 9 Deals**.
Greece goes 11→12 Decisions; Belgium 14→13, removing the empty old 13 and
renumbering former 14. Thus the total remains 202 for a verified reason.
Italy replaces its first Spirit (38 total unchanged) and adds one purchase-counter
Trigger (14→15). Other countries' exact Decision lists are unchanged; full-text
source tests assert each number/title/description, contiguous number lists and
stable IDs, rather than relying on totals.

Intentionally unresolved, manual-only: tactic percentage-point versus
multiplicative modifiers, and Greece 8's exception when Greece is itself at war.
Current Manual/corrections retain both for Goal C's future OPEN_QUESTIONS.md.

## Validation evidence

All commands use `.venv/bin/python` and isolated files/fake services.

- `-m pytest -q tests/test_production_1910.py tests/test_campaign_bootstrap.py tests/test_test_mode.py --tb=short`: **236 passed in 96.77s**, including final production EN/UK views and pristine reset.
- `-m pytest -q tests/test_production_1910.py -k 'goal_b or zorbas or italy or seven or final_decisions' --tb=short`: **21 passed**.
- `-m pytest -q tests/test_production_1910.py -k 'eight or unaffordable_purchase or pre_sync' --tb=short`: **7 passed**.
- Trigger/Spirit/Admin Spirit/Decision Approval/branch/Resolution, i18n,
  architecture, SysAdmin diagnostic and simulation suites: **306 passed** via
  `-m pytest -q tests/test_trigger*.py tests/test_spirit*.py tests/test_admin_spirits.py tests/test_decision_approvals.py tests/test_decision_branches.py tests/test_resolutions.py tests/test_i18n_contract.py tests/test_phase6_architecture.py tests/test_sysadmin_self_test.py tests/test_game_simulation.py tests/test_modern_game_simulation.py --tb=short`.
- `-m pytest -q --tb=short`: **1591 passed in 140.11s**, unfiltered.
  Includes campaign startup/reset, reload/persistence, EN/UK production views,
  callbacks/i18n/architecture and all pre-existing behavior contracts.
- `scripts/run_game_simulation.py --json` and standalone isolated
  `_run_self_test_worker()` (whole-system Test Performance): **PASS**,
  unchanged complete-state digest
  `0bfc34479abf4b0f8235835e017132c6c6894973ccb36833ce8101a8d2b71451`.
  Fixture and diagnostic assertions unchanged: 15 moves, 124 saves, 6 reloads,
  60 routed updates, 425 facts, 27 Trigger occurrences, 7 Resolutions/6 resolved;
  remote downloads/uploads **0/0**. The diagnostic uses its own hermetic fixture,
  so production campaign content changes do not alter its digest.
- `-m compileall -q bot scripts tests`: **PASS**; all **9 tracked JSON** parse.
  `load_config(config.json)` succeeds with dotenv disabled and dummy process-local
  credentials; config bytes unchanged, 18 bootstrap countries.
- Checkpoint comparison: all config edits are inside `campaign_bootstrap`;
  every unaffected Decision/Spirit/Trigger/Deal/starting value is identical.
  No bot/runtime/simulation/DB/deployment file modified; no initialized Normal
  or Testing DB accessed. Old installed campaigns remain byte-stable; future
  Testing reset gets synchronized definitions and pristine counter progress.
- Final diff scope and `git diff --check`: **PASS**.

## Delivery and stop boundary

The delivery gate is one coherent synchronization commit on `features-for-1910`,
push, clean worktree and live remote/local equality; the final response records
that verification. The next bounded step is **independent Goal B review**. Do not begin Goal C automatically. No final production database,
PR, merge, deployment or final manual alpha is part of this delivery.
