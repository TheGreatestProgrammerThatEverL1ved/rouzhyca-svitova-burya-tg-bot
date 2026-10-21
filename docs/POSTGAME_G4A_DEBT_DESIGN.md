# G4a design and implemented G4b contract — Decision eligibility and debt

Updated **2026-10-21**. G4a was independently reviewed and accepted. The operator's
separate G4b task authorizes the implementation described here on
`post-2026-1910-refinement`, starting at
`9ded77ce021167fe61087e33ba6e6f174b10698e`. This is a generic postgame engine
change; historical country dossiers, campaign definitions and fidelity fixtures
are unchanged. Git retains the original design investigation and baseline probes.

See [ARCHITECTURE](ARCHITECTURE.md), [FEATURES](FEATURES.md),
[POSTGAME_IMPLEMENTATION_PLAN](POSTGAME_IMPLEMENTATION_PLAN.md),
[POSTGAME_BACKLOG](POSTGAME_BACKLOG.md) and [TESTING](TESTING.md).
G5, new notifications, schema changes, live database operations, merge and
deployment remain outside G4b.

## Approved contract

1. Next Move checks current Admin authority and expected move inside the existing
   serialized transaction. Infrastructure repair retains its established boundary.
   The resolver captures **S0 after repair, immediately before any Decision use**.
2. All selected Decisions' ordinary prerequisites use that same complete S0:
   local/foreign/global comparisons, whole structured all/any/not trees,
   Spirit/history/trade/war predicates, enabled state, lifetime uses, current
   definition identity/revision and approval-condition partitioning. A same-phase
   loss cannot revoke a true gate; a gain cannot enable a false one. Selection
   time is a separate boundary; current definitions/state are revalidated at move
   consumption. Display numbers retain their existing selection semantics.
3. Eligible Decisions settle in the existing country order against evolving live
   transaction balances. Nonfinancial contention can still prevent a later
   Decision from settling. It creates no use or sibling benefit for that failed
   bundle. There is no whole-move conflict hold or reservation system.
4. Immediate Control Decision money additions apply their **full signed delta**,
   including foreign deductions, debt deepening and gains that only partly repay
   debt. A payment without a balance prerequisite can execute from zero. An
   explicit `money >= 100` condition remains a real S0 gate. An explicit
   `clamp_at_zero: false` immediate money deduction means full unclamped payment,
   including into debt. No net-zero requirement, interest, credit limit,
   forgiveness mechanism or debt ledger is added.
5. Preserve within-bundle order: local legacy deltas, foreign legacy deltas,
   legacy globals, then typed operations in list order. Never net operations.
   Nonnegative exact assignments replace the balance at their position; negative
   assignments remain invalid. Noncommuting sets/clamps/WT effects can produce
   order-dependent final balances even when ordinary eligibility is invariant.
6. Preserve steel/oil/custom/happiness/infrastructure and military regular/exempt
   constraints, mandatory-loss defaults, explicit true clamps and configured caps.
   **Existing floor behavior is intentionally unchanged**, as approved below.
7. Debt authority ends at the immediate bundle. Branch/approval creation preview
   uses it only while simulating immediate effects. Future held effects, Trigger
   actions/rewards, scheduled effects, construction, trades and Deals retain
   their existing strict execution and live checks. Pending snapshots, stages,
   payments, retryability and privacy retain their existing contracts.
8. One atomic `Database.commit` publishes uses, facts, requests, occurrences,
   production and progression. Disk failure rolls everything back. Expected-move
   serialization permits only one concurrent progression. Local persistence is
   authoritative; remote mirroring stays asynchronous and best-effort.

## Operator decisions D1–D4 and compatibility limits

| Decision | Approved handling and observable limitation |
| --- | --- |
| D1 — existing WT / true-clamp / mandatory-loss floors | Preserve their implementation. An explicit true money loss of −100 from −75 can produce zero and an applied **+75**. WT has the same negative-input behavior, with its own once-only receipt/source. These are existing floor effects, not a new debt-management feature. |
| D2 — financial minima and caps | Preserve enforcement and reconciliation. A money minimum can raise debt to its configured bound. Existing country override reconciliation credits a floor to the final fact; global-only floor adjustment is not attributed to a fact. Therefore requested/applied equality is guaranteed for ordinary **unclamped, uncapped** additions, not arbitrary configured floors. Negative money used as a ratio-cap base can reduce regular military headroom to zero; exemptions remain separate. |
| D3 — explicit false immediate money flag | Full deduction may create debt, including with `clamp_at_zero: false`. The same flag on deferred/nonfinancial payments remains strict. Exact negative sets and invalid flags remain rejected. |
| D4 — nonfinancial contention | Keep existing atomic failure/non-consumption for a later unpayable bundle. No hold, reservation or partial payment. Possible Admin-only diagnostic alerts are a future UX consideration, **not implemented**. |

Additional preserved compatibility boundaries:

- A strict deferred/Trigger positive money reward that leaves the receiver
  negative can still fail; a scheduled reward may skip at projection. Immediate
  gains and production offset debt arithmetically. No deferred credit is inferred
  from an accepted Decision or its source ID.
- Legacy unflagged losses, missing-country tolerance and base/extra resource
  storage keep their existing behavior. Historical money stored in extras retains
  the imposed-foreign-support mandatory floor unless an existing explicit false
  flag suppresses that floor. No storage migration or broad extra-resource debt
  exemption is introduced.
- Configured caps can change fact attribution; existing floors can raise debt to
  zero or a minimum. Admins remain responsible for managing debt through existing
  authorized tools. G4b does not claim debt survives every explicit floor.
- No load/bootstrap reward replay, history backfill, coverage reset, new role,
  campaign-specific Python or public financial disclosure is added.

## Implementation boundaries

`bot/domain/moves.py` builds the eligible plan from a separate S0 copy before any
use/effect. It then performs projection, branch validation and scheduling checks
on evolving settlement state before appending a use and applying the full bundle.
Failed local prerequisites remain silent; foreign/payment failures retain their
existing generic result and foreign-state privacy. New rejection feedback is G5.

`bot/domain/effect_policy.py` defines immutable default-strict and immediate
Decision money-debt policy values. It is separate from the effect engine to avoid
its existing modifier/Spirit import cycle. The policy is an explicit call
argument, never persisted, placed in reusable `EvaluationContext`, inferred from
`source_kind="decision_used"`, or installed on a Database/global mutable setting.

`bot/domain/state_changes.py` threads the policy through legacy projection, typed
and mixed dry-runs, and application. `bot/domain/effects.py` narrows only the
per-operation explicit-false negative guard and final negative-balance guard for
resolved money. Assignments, normalization, enabled/known resources, military
pool validation, ordered staging, clamps and WT transitions keep their behavior.
`bot/application/decisions.py` and `bot/telegram/decisions.py` use the same policy
for immediate selection and availability. Foreign operations remain hidden from
selection projection; whole foreign condition trees remain three-valued.
`bot/application/moves.py` uses the policy for the immediate portion of branch
creation preview, leaving request creation and future effects unchanged.

All immediate Decisions precede production. Production modifiers use the
post-Decision snapshot, including changed Spirits, infrastructure and debt-based
conditions. Production runs once; then existing scheduled/cap/opening/war/branch
materialization/Trigger boundaries remain in place. WT consequences execute at
the global operation's position and keep their separate sources and receipts.

Every consumed Decision owns exactly one use. Each unclamped/uncapped money add
has actual signed before/after, full requested/applied delta, use cause ID and
operation index. Positive gains while still negative count toward positive-gain
Triggers; negative payments do not. Exact-set requests use live assigned-minus-
before. No netting hides component payments or repayments.

## Permanent state-transition matrix

Synthetic A/B, move 1, happiness 50, no production/caps unless stated; each country
has at most one selected Decision. All rows run in AB and BA order in
`tests/test_frozen_decision_debt.py`, with typed, legacy and mixed formats.

| Row | Initial state and operations | Consumed / final money (A,B) |
| --- | --- | --- |
| 1 | B=100; A deducts B100; B condition `money >= 100`, gains steel | A,B / (0,0), B steel +1 |
| 2 | B=100; A deducts B150; B requires 100, pays 100 and gains steel | A,B / (0,−150), B steel +1 |
| 3 | A=0, B=100; A pays100/gains steel; B pays100/gives A100 | A,B / (0,0), A steel +1 |
| 4 | As row3, B has/pays/gives only50 | A,B / (−50,0), A steel +1 |
| 5 | As row3, A also requires `money >= 100` | B only / (100,0), no A benefit/use |
| 6 | B=100; A and B each deduct B100 | A,B / (0,−100), two full payments; three-country extension ends B=−200 in all six orders |
| 7 | WT9; A adds WT1; B requires WT<10 and gains steel | A,B / (0,0), WT10, B steel +1 |
| 8 | A steel0; strict steel−1 and money+100 | None / (0,0), no reward/fact/use |
| 9 | A=30; A true-clamps −100; B fully deducts A100 | A,B / AB:(−100,0), BA:(0,0), preserved explicit floor |
| 10 | A=−50, one factory; A pays100/gains steel; B requires A>=0 | A only / (−100,0) after production; next moves −50 then0 |

Additional permanent regressions cover whole Boolean trees, initially false global
conditions, Spirit activation/deactivation versus live production, history
used/not-used/count/total/used-in-move, trade/war predicates, repair-before-S0,
post-Decision conditional production, sets/ordered mixed effects, explicit false,
nonfinancial contention, regular/exempt pools, invalid/disabled resources,
WT/clamp/minimum/ratio interactions, branch/target/approval preview and strict
retryable terminal payments, source/context non-leakage, strict Trigger/scheduled
work, positive-gain counters, construction/trade/Deal rejection, actual export/
recovery import, reload/mode isolation, failed disk writes, concurrent progression
and current-definition revalidation. Existing suites retain the wider permissions,
option conditions, deferred foreign privacy and acceptance-snapshot coverage.

## Validation

The implementation uses synthetic temporary databases with `remote_mirror=None`,
hermetic pytest fixtures and fake transports. No live database, Telegram, Heroku,
R2 or deployment is involved. Exact G4b commands and results are recorded below. The known callback expression inventory mismatch
(**390 actual versus 385 expected**) remains a separately reported pre-existing
failure; its snapshot is not changed.

Exact focused regression command (repository root):

```bash
.venv/bin/python -m pytest -q tests/test_frozen_decision_debt.py tests/test_move_decision_production.py tests/test_strict_payments.py tests/test_typed_effects.py tests/test_campaign_effects.py tests/test_alpha_resource_losses.py tests/test_decision_selection_privacy.py tests/test_application_services.py tests/test_structured_conditions.py tests/test_decision_history_moves.py tests/test_resolution_foreign_conditions.py tests/test_resolutions.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_decision_target_slots.py tests/test_approval_contribution_timing.py tests/test_payment_option_conditions.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_trigger_counters.py tests/test_resource_cap_safety.py tests/test_country_resource_caps.py tests/test_event_facts.py tests/test_admin_resource_adjust.py
```

Result: **1128 passed in 31.39 s**. The new module contributes **162 permanent
Core cases**. Older expectations changed only for superseded immediate money
payment/selection behavior; unrelated strict and privacy regressions remain.

Final validation (repository root; no source/test edits after these runs):

| Exact command | Result |
| --- | --- |
| `.venv/bin/python -m pytest -q -m core` | **1295 passed, 2328 deselected in 110.19 s** |
| `.venv/bin/python -m pytest -q` | **3622 passed, 1 pre-existing failure in 407.78 s** |
| `.venv/bin/python scripts/check_documentation.py` | **PASS**; 27 Markdown files, 258 internal links/anchors, 146 source references |
| `.venv/bin/python scripts/check_test_modes.py` | **PASS**; 1295 Core + 2328 Edge = 3623 total; no overlap or stale entries |
| `git diff --check` | **PASS** |
| `git diff --cached --check` | **PASS** |

The full suite is **not green**: its only failure is
`tests/test_phase6_architecture.py::test_callback_data_expression_inventory`,
which expects 385 expressions and finds 390. An AST comparison of every tracked
bot module against the starting HEAD confirms the sorted callback expression
inventories are identical (390 each). The earlier compatibility run collected
before the new module also had only that failure: 3460 passed, 1 failed in
412.75 s. No callback snapshot was updated or test weakened to hide this failure.

## Changed files

- Production: `bot/domain/effect_policy.py`, `bot/domain/effects.py`,
  `bot/domain/state_changes.py`, `bot/domain/moves.py`,
  `bot/application/moves.py`, `bot/application/decisions.py`,
  `bot/telegram/decisions.py`.
- Regressions: `tests/test_frozen_decision_debt.py`,
  `tests/test_move_decision_production.py`, `tests/test_decision_selection_privacy.py`.
- Documentation: `docs/ARCHITECTURE.md`, `docs/FEATURES.md`,
  `docs/POSTGAME_G4A_DEBT_DESIGN.md`, `docs/POSTGAME_IMPLEMENTATION_PLAN.md`,
  `docs/POSTGAME_BACKLOG.md`, `docs/TESTING.md`.

The unrelated untracked `index.html` remains untouched. `main`, live databases,
production services and deployment are unchanged. Work stops after G4b for
independent review.
