# G4a — Common Decision eligibility and financial debt

Design date: **2026-10-21**. Inspected code/test baseline:
`e1b8dfe2bcdbdd142e45c6dab015b55530513afb`, branch
`post-2026-1910-refinement`. **Design only; no gameplay implementation or schema
change.** G4b requires its own authorization after independent G4a review.

Authority: the operator's G4a task and approved Q2 financial-debt policy override
the earlier recommendation in [POSTGAME_IMPLEMENTATION_PLAN](POSTGAME_IMPLEMENTATION_PLAN.md).
See [POSTGAME_BACKLOG](POSTGAME_BACKLOG.md), [ARCHITECTURE](ARCHITECTURE.md),
[DATABASE](DATABASE.md), [TESTING](TESTING.md), and the historical
[1910 rules](Games/Third-Svitova-Burya-1910/RULES_EN.md). This is a generic engine
design for the postgame request, not a retrospective campaign-rule import.
Historical country dossiers, accepted definitions, fixtures and pending snapshots
are unchanged. No live databases, Telegram, Heroku or R2 were accessed.

## 1. Approved contract and limits

1. **S0 is the full common state immediately before Decision consumption**, inside
   the serialized Next Move transaction, after existing infrastructure repair and
   transaction-time Admin/expected-move checks. It includes countries, globals,
   World War, Spirits, history, selections and definitions. It precedes all uses,
   immediate effects, production, scheduled effects and opening/Trigger work.
   Selection time and the start of the previous move are different boundaries.
2. Evaluate every selected Decision's ordinary prerequisites against S0. Freeze
   enabled status, lifetime uses, definition identity/revision, local/foreign/
   global comparisons, whole structured Boolean trees, Spirit/history/trade/war
   predicates, and the existing approval-condition partition. A same-phase effect
   neither revokes a true prerequisite nor supplies a previously false one.
3. **Eligibility and settlement are separate.** A condition checks a balance; it
   does not pay. A Decision with an explicit `money >= 100` still needs that much
   at S0. One with a declared −100 money effect and no such condition can settle
   from zero. An eligible Decision may still have an invalid definition or an
   unpayable nonfinancial operation; financial approval does not waive those.
4. Otherwise valid **immediate Control Decision money additions/deductions** use
   their full signed amounts, including foreign targets. Competing payments may
   create or deepen debt. Do not reject a whole move for insufficient money, pick
   a winning country, reserve away another Decision's payment, make a payment
   partial, or substitute a zero applied delta for a paid benefit.
5. Debt persists. Immediate incoming gains add their actual amounts, including
   gains that leave the receiver negative. Without sets, clamps or caps,
   `final money = starting money + all applied signed deltas`; the result need
   not be zero. Production subsequently adds income normally. No debt ceiling,
   forgiveness, interest, auto-collection or new Admin role is authorized.
6. Preserve the existing sequence inside a Decision: local legacy deltas,
   foreign legacy deltas, legacy global deltas, then typed effects in list order.
   Preserve country iteration order for settlement. Exact nonnegative assignments
   replace the balance at their position; additions following them remain
   additions. Negative exact assignments remain invalid. Eligibility invariance
   does **not** imply that sets, clamps, WT transitions or other noncommuting
   operations have order-independent balances or event IDs.
7. Debt is **money only**, in its ordinary resource storage. Infrastructure,
   happiness/support, steel/oil/custom resources, aggregate military strength,
   regular military units and cap-exempt units keep their existing restrictions.
   No general `allow_negative=True`, negative military pool, or inferred payment
   exemption is part of this approval.
8. Preserve explicit clamps and mandatory-loss behavior, effective caps and their
   existing timing. There is a demonstrated conflict when a zero floor touches
   existing debt; section 7 records the exact decisions still needed. Do not
   silently resolve these by granting credit, disabling limits or moving losses.
9. Debt permission ends at the immediate Decision bundle. Trades, construction,
   Deals, scheduled effects, Trigger actions/rewards and deferred Resolution
   effects retain their existing affordability/validation. A Decision-caused WT
   consequence remains a WT consequence, not a direct Decision payment. No
   context may leak through a cause ID, request snapshot or Trigger association.
10. Uses, effects, facts, occurrences, requests, production and progression commit
    once through the current local atomic transaction. Failed writes roll back;
    remote mirroring remains best-effort. Public/private recipients, foreign
    condition privacy, EN/UK contracts and deferred revalidation remain intact.

The former **no-negative-money / reject-the-whole-move** proposal is rejected for
financial competition. It was considered because a predicate snapshot plus the
old effect executor would either fail a later payment or tempt a partial/free
payment workaround. Debt provides full payment accounting without that hold.
The old footprint/conflict detector is not a required financial-debt feature.

## 2. Current code paths and invariant inventory

References are `file:line` at the inspected baseline. “Change” means proposed G4b
work, not a change made in G4a.

| Boundary | Observed behavior and evidence | Required treatment |
| --- | --- | --- |
| Player selection | `bot/application/decisions.py:65–115` checks live ownership, enabled/uses, local conditions and `projection_has_negative(..., selection=True)`. `bot/telegram/decisions.py:75–101` uses the same projection to mark unavailable choices. Choices persist only number/move. | Both gates need the explicit immediate-Decision projection policy; otherwise zero-money spending examples cannot be selected. Keep ordinary local conditions live at selection and frozen only at consumption. Do not promise selection guarantees eventual eligibility. Do not add persisted selection IDs/revisions under this design. |
| S0 / iteration | `bot/domain/moves.py:64–134` copies state, repairs infrastructure, then checks enabled/uses, partitions approvals, evaluates conditions and affordability against the **mutating** state in country order. It appends a use immediately before effects. | Make one S0 and a complete prerequisite pass before the first use. Freeze current resolved definition/revision in an internal plan; never append uses while evaluating another Decision's history gate. |
| Ordinary conditions | `bot/domain/state_changes.py:93–136,228–269` supports numeric/local/foreign/global/war comparisons; `bot/domain/structured_conditions.py:32,121,289` supplies bound contexts and structured evaluation, including Spirits/history. | Reuse these evaluators with S0 and the correct move/context. Keep all/any/not trees intact; do not split them into independently frozen resource checks. Signed money compares numerically, with no implicit zero floor. |
| Approval partition | `bot/domain/decision_approvals.py:108–203` defers only matched positive inclusive balance leaves for a foreign approver's complete accept-only contribution. Matching uses identities, not balances. Mixed OR/NOT remains ordinary; retained mixed-AND obligations are tracked. | Partition against S0 once for ordinary eligibility. Do not turn every foreign money condition into a deferred payment or remove it merely because debt exists. |
| Projection: legacy | `bot/domain/state_changes.py:397–415` combines local/foreign deltas per target and rejects a negative projected ordinary resource, except mandatory losses. This differs from ordered mixed/typed simulation. | Exempt only resolved ordinary money **in immediate Decision context**. Continue nonfinancial checks, target compatibility and loss rules. An inherited negative money balance must not fail a harmless money gain. Avoid making this shared function debt-permitting for schedules. |
| Projection: typed/mixed | `bot/domain/state_changes.py:366–396` dry-runs `apply_effects` on a copy, translates negative-resource errors and filters foreign operations at selection. | Carry the same narrow policy through dry-run and execution. Keep unknown/disabled/malformed-resource errors separate from affordability. Keep the foreign selection filter, including local operations after omitted foreign payments. |
| Effect normalization/order | `bot/domain/effects.py:28–100,154` validates typed shapes/integers, duplicate assignments and references; legacy operations precede typed ones. | No new persisted effect type or parser, no flattening into net deltas, no rewrite of accepted definitions. Retain legacy missing-foreign-target tolerance and typed strict target checks. |
| Immediate strict guard | `bot/domain/effects.py:251–264` rejects a negative result when `clamp_at_zero` is explicitly false; true/default mandatory losses floor at zero. | Money-specific Decision policy must reach this guard, not just the final balance check. See the explicit-false interpretation in section 7. Nonmoney strict failures remain atomic; true clamps remain distinguishable from full payments. |
| Exact sets / primitive storage | `bot/domain/effects.py:265–283` and `bot/domain/resources.py:88–106` reject negative sets and exempt balances. `apply_resource_change` at `:134–155` already permits signed ordinary money, floors infrastructure and protects military aggregate totals. | No global primitive bypass is needed. Keep set-to-negative invalid. A nonnegative set may deliberately replace existing debt; record its actual delta and never reinterpret it as a payment. |
| Final effect-bundle guard | `bot/domain/effects.py:300–305` rejects any touched resource with a negative terminal balance, even a positive gain that only partly offsets debt. | Permit a negative terminal **money** balance only in the explicit immediate Decision policy. All other callers retain the guard. Untouched debt currently does not invalidate unrelated bundles; preserve that distinction. |
| Branch preview | `bot/application/moves.py:72–81` replays immediate effects on a trial before creating a Resolution; the main path validates this at `bot/domain/moves.py:112–124`. | Pass the immediate policy to the replay too. Otherwise a valid debt-paying branched Decision fails `invalid_branch`. Request-structure validation must not apply the policy to future options. Do not double-apply immediate effects. |
| Use / Trigger scheduling | `bot/domain/moves.py:125–153`; `bot/domain/decision_history.py:108–156`; `bot/domain/triggers.py::decision_use_scheduling_issue/schedule_decision_use`. Scheduling availability can reject consumption; successful uses retain stable IDs/revisions/source move. | Preserve scheduling and definition validation. Freeze pure prerequisite reads, but validate safety against settlement state where needed. Schedule exactly once after each successful use. No synthetic history at bootstrap/reload. |
| Move transaction | `bot/application/moves.py:88–118` checks live authority/expected move, resolves with persisted caps, creates immutable branch requests; `:119–167` dispatches sources/due work and reapplies caps. `bot/database.py:257–320` copies under `RLock`, dispatches remaining sources, validates and writes/rolls back. | Keep one commit and stale-move concurrency protection. Policy is a call parameter, never a state/global flag. Dispatch must use default effect policy even when a resource fact came from a debt payment. |
| Production / schedules / opening | `bot/domain/moves.py:155–194` computes one post-Decision modifier snapshot, produces, runs schedules, caps, clears consumed-move choices, opens N+1 and applies long-war penalty. `bot/domain/economy.py:19–32` adds signed income; `bot/domain/campaign_effects.py:238–320` retains its own condition/projection/execution path. | Preserve infrastructure-before-production and one production pass. S0 does not freeze production modifiers. Do not grant scheduled effects the immediate policy. Production can offset debt without any effect-engine relaxation. |
| WT and losses | `bot/domain/effects.py:193–198` invokes WT at the global operation's position. `bot/domain/wt_rules.py:89–118` floors each negative threshold delta with `max(-balance, delta)` and records a once-only receipt. | Keep crossings, order, receipts and source attribution; no inherited Decision overdraft. Existing-debt flooring conflict is real (section 7). Long-war happiness remains its separate zero-floored loss. |
| Caps / reconciliation | `bot/domain/economy.py:113–198` merges fixed country min/max over globals, retains ratios, floors ratio-derived maxima at zero, and applies money minima. `bot/domain/moves.py:175–185` and application move cap passes then call `bot/domain/event_facts.py:117–165`. | No implicit money floor exists when no minimum is configured. A configured minimum can erase debt. Reconciliation can credit a floor to the last fact for countries with overrides; global-only negative haircuts are discarded by the caller. This can hide a debt cancellation or turn a full payment into an apparent partial payment. Resolve minimum policy before claiming full accounting coverage. |
| Facts and consumers | `bot/domain/event_facts.py:16–46,104–165` permits signed before/after/requested/applied integers and requires `after-before=applied_delta`. `bot/domain/trigger_counters.py:97–113` uses positive requested/applied deltas only. Trigger dispatch validates facts (`bot/application/triggers.py:160–181`). | Debt facts need no schema extension. A −100 payment from 0 has applied −100, not zero. A +50 gain from −100 counts as +50, even though money stays negative. Negative payments do not count as gains. Cap adjustments must not falsify the payment or create spurious positive-gain counters. |
| Deferred response | `bot/application/resolutions.py:326–465` checks request/stage/revision/actor/availability, selected option conditions, current foreign source conditions and retained obligations, then applies held effects. `strict_approval_effects` at `bot/domain/decision_approvals.py:208` makes matched contributions explicitly strict on an execution copy. | Keep all of this live and strict; S0 is not a future credit entitlement or reservation. No request/occurrence serialization of settlement policy. Insufficient matched contributions remain pending/retryable without new uses or effects. Other effect failures preserve the pending transaction too. |
| Resolution diagnosis | `bot/application/resolutions.py:116–246` validates targets and optionally dry-runs pending terminal bundles against current balances. Creation at `:249–275` checks configuration without spending future effects. | Keep strict diagnosis; an immediate policy must not make an underfunded future path look funded. Debt may make an existing pending effect unavailable under current rules; disclose this consequence, do not auto-migrate it. |
| Admin adjustment | `bot/telegram/admin_countries.py:3998–4056,4153–4177` parses magnitude and give/remove direction, delegates to `AdminResourceService`. `bot/application/admin_resources.py:29–84,92–170` writes signed money directly, floors only infrastructure, optionally enforces caps and writes requested/applied facts. | Existing negative-finance repair/control works. It is evidence for storage compatibility, not authorization to relax all gameplay. Extra-resource editor has different positive-only semantics and is not a debt tool. |
| Persistence / normalization | `bot/database.py:230–255,257–320,1257–1276`; `bot/database_schema.py:700–747`; `bot/persistence.py:472–490`. Loading repairs infrastructure and validates exempt pools/cap definitions but does not floor ordinary money; cap validation uses copies. JSON save preserves signed integers. | No migration/new debt field needed. Commit, reload and recovery import must preserve actual signed money and existing facts. No reward replay or new history on load. Avoid sweeping base/extra-resource normalization; use the existing resolved storage contract, including legacy extras, and test it. |
| Export/import / modes | `bot/telegram/sysadmin_database.py:100–126,472–488` exports active bytes/snapshot and imports with `event_mode="recovery"`; `bot/runtime_database.py:99–139,167–190` uses independent files, publishes active DB, clears sessions/increments generation. | Debt survives ordinary switch/resume/export/import; recovery explicitly changes coverage cutover, not balances. Reset is a deliberate replacement, not debt forgiveness. Keep mode locking, per-mode preferences, no Normal/R2 simulation writes. |
| Other affordability | `bot/application/countries.py:131–146,231–270`, `bot/domain/economy.py:60–84`, `bot/domain/trades.py:25–46`. | Construction/Deals/trades continue checking available balances before any debit; money debt does not purchase credit here. A receiving-only transfer can offset debt under its existing rules. Zero-cost construction still fails `money < 0`; do not silently change that approved pricing behavior. |
| Presentation | `bot/models.py::Country.all_resources`, `bot/utils.py:128–151`, `bot/presentation.py:139–148`, player country route `bot/telegram/country.py:269` and Admin route `bot/telegram/admin_countries.py:2872`. | Active money renders as the signed integer in both views; no dedicated debt label currently exists. Disabled resources are omitted. Immediate announcements render semantic requested effects, not a new authoritative settlement receipt; G5/notification changes remain separate. |

All identified rejection/clamp/accounting boundaries above matter: bypassing only
`projection_has_negative`, or only the final effect guard, leaves the design
incomplete. Low-level money storage and JSON are already capable of debt.

## 3. Proposed bounded architecture

### Frozen prerequisite planning

Inside `MoveService.progress`'s existing commit, retain all checks and repair, then
let the domain resolver take `S0 = deepcopy(repaired_state)` once. Keep S0
read-only and separate from settlement state; `EvaluationContext` alone does not
freeze mutable state. Effect dry-runs receive disposable copies. Use a small
internal immutable plan entry
(country, copied current definition, stable ID/revision, move, ordinary evaluation
outcome/failure class). Resolve the current number to its current definition as
today; a plan is not a new persisted selection format. Do not derive stable IDs
from display names. Preserve existing silent local skips/generic foreign failures
until G5 is separately authorized.

Evaluate all plans before any use or resource/global/Spirit/history mutation.
Partition approvals using the same context and S0. Malformed/ineligible Decisions
must not begin effect validation that would produce unrelated errors; preserve
the prerequisite-before-projection contract. Definition/branch/target/scheduling
validation remains a separate safety check, not a mutable prerequisite check.
Branch request creation still occurs once from the frozen accepted definition.
Do not copy S0 into a pending request as a way to suppress future revalidation.

### Explicit execution policy

Introduce a small domain execution-policy value with a default strict mode and
an explicit **immediate Control Decision settlement** mode. Keep it separate from
`EvaluationContext`, whose purpose is country/bindings/move evaluation; storing it
there would risk propagation to deferred work. Thread it explicitly through:

- `projection_has_negative` → its typed/mixed dry-run → `apply_effects`;
- `apply_changes` → `apply_effects`;
- the immediate-effect part of `_branch_creation_issue`;
- player selection/status projection for the immediate Decision only.

The nondefault policy authorizes **resolved `add_resource` operations on `money`**
(including legacy equivalents and foreign targets) to apply the full delta and
finish below zero. It also permits a positive money operation to finish below
zero. Preserve normalization, integer checks, enabled-resource validation,
nonnegative exact assignments, duplicate-set checks, pool semantics, explicit
true clamps and nonmoney failures. Do not inspect `source_kind` or `cause_id` to
infer authority: a deferred Decision-sourced Trigger is still strict.

An explicit false money flag is the important review case: the recommended
interpretation is “no partial/clamped payment,” so the same full delta may create
debt **only here**. That requires narrowing the current per-operation rejection
at `effects.py:253`, as well as the final guard. The task also asks to preserve
explicit flags, and current code gives false an additional nonnegative guarantee;
section 7 makes this conflict visible for independent review before coding.

Keep default behavior unchanged at every other call site. Do not set the policy
on shared state, a Database, the runtime manager, a module variable or accepted
source JSON. Do not make `apply_resource_change` generally enforce or forgive
money debt; its current signed arithmetic already does what immediate additions
need. Do not convert an `EffectError` for another resource into permission to
continue, or catch every negative-resource failure and retry with a broad bypass.

### Ordered settlement and atomicity

Execute prerequisite-eligible plans in existing country order on one scratch move
state, using the shared engine and the explicit policy. Preserve within-bundle
ordering and staging. Validate full nonfinancial payments and full bundle
configuration before appending/publishing a use. An intrinsically unpayable
nonfinancial bundle remains unconsumed, with no sibling reward or facts. A new
nonfinancial contention rule needs the separate choice in section 7; do not
repurpose the rejected *financial* conflict hold as an implicit universal hold.

No factorial order-enumeration engine or resource-footprint framework is needed
for additive money debt. Do not net signed operations before validation: sets,
clamps, WT and strict nonfinancial operations make such simplification unsound.
AB/BA is regression evidence, not a proof of commutativity for all bundles.

After all immediate settlements, preserve the current post-Decision production
modifier snapshot, production, scheduled effects, caps, N+1 opening/war penalties,
branch-request materialization and Trigger dispatch order. All these stages
remain inside the same `Database.commit`; notifications remain after durable
success. A disk/serialization failure or unhandled invalid bundle rolls back the
entire transaction, including move/choices/uses/facts/occurrences/WT receipts.
This existing atomic failure guarantee is different from rejecting a move just
because eligible money payments exceed funds.

### Attribution

Each actual money operation retains `source.kind=decision_used`, the consumed
use ID plus operation index as source ID, use ID as cause, actual target country,
`pool=regular`, requested delta and actual before/after. Exact assignments request
`assigned value - live before`. Source revision/use history stays authoritative.
Zero-net settlement does not erase component debit/credit facts. Production has
its own source. WT/Trigger/Resolution sources remain distinct. Do not manufacture
an extra debt-issued/debt-forgiven reward fact, reset coverage, or replay old uses.

For uncapped/unclamped debt additions, requested and applied amounts must match.
Caps/clamps have explicit separate semantics; section 7 must be resolved before
any minimum-floor adjustment is allowed to make full payments appear partial.

## 4. Worked state-transition matrix

Synthetic countries A/B, move 1, happiness 50, all resources enabled, no caps,
Spirits/Triggers/schedules/production unless stated. Each has **at most one selected
Decision**. Benefits named below are +1 steel from a starting zero; they demonstrate
that the whole bundle settled. No condition is implied by a payment effect.

Notation: `B.money 100→0 [−100/−100]` is one resource fact, with
`[requested_delta/applied_delta]`; every such fact satisfies `after-before=applied`.
The expected facts below are G4b acceptance values, **not results of an implemented
debt executor**. Signed arithmetic and fact validity were checked independently;
current-code results were run separately in both country orders. Each settled
Decision also has one use receipt; skipped/unpayable choices have none. A normal
move opens move 2 once; omitted zero production yields no resource facts.

| # / exact S0 and selected operations | S0 ordinary eligibility | Expected AB settlement and resource facts | Expected BA settlement and resource facts |
| --- | --- | --- | --- |
| **1** A.money=0, B.money=100. A deducts 100 from B. B requires `money >= 100`, grants B steel only. | A,B pass. B's condition is not a payment. | B.money `100→0 [−100/−100]`; B.steel `0→1 [+1/+1]`. Final `(A,B) money=(0,0)`, B.steel=1. | B.steel `0→1 [+1/+1]`, then B.money `100→0 [−100/−100]`. Same final state/uses. |
| **2** A.money=0, B.money=100. A deducts 150 from B; B requires `money >= 100`, pays 100, gains steel. | A,B pass. A has no balance prerequisite. | B.money `100→−50 [−150/−150]`, `−50→−150 [−100/−100]`; B.steel `0→1 [+1/+1]`. Final `(0,−150)`. | B.money `100→0 [−100/−100]`; B.steel +1; B.money `0→−150 [−150/−150]`. Same final `(0,−150)`. |
| **3** A.money=0, B.money=100. A pays 100 and gains steel. B pays 100 and grants A 100. | A,B pass; A has no `money >= 100` gate. | A.money `0→−100 [−100/−100]`; A.steel +1; B.money `100→0 [−100/−100]`; A.money `−100→0 [+100/+100]`. Final `(0,0)`. | B.money `100→0 [−100/−100]`; A.money `0→100 [+100/+100]`, `100→0 [−100/−100]`; A.steel +1. Same final. |
| **4** As #3, but B.money=50, pays/grants only 50. | A,B pass. | A.money `0→−100 [−100/−100]`; A.steel +1; B.money `50→0 [−50/−50]`; A.money `−100→−50 [+50/+50]`. Final `(−50,0)`. | B.money `50→0 [−50/−50]`; A.money `0→50 [+50/+50]`, `50→−50 [−100/−100]`; A.steel +1. Same final. No balancing credit of 50. |
| **5** As #3, but A explicitly requires `money >= 100` at S0. | A fails; B passes. | Only B's facts: B.money `100→0 [−100/−100]`, A.money `0→100 [+100/+100]`. Final `(100,0)`, no A steel/use/payment. | Identical. Gaining 100 does not reopen A's gate. |
| **6** A.money=0, B.money=100. Both selected Decisions deduct 100 from B without balance conditions. | A,B pass. | B.money `100→0 [−100/−100]` attributed to A; `0→−100 [−100/−100]` attributed to B. Final `(0,−100)`, two uses. | Same amounts, reversed use attribution on the two transitions. Three-country extension: C.money=0, all three deduct 100 from B; all pass; B `100→0→−100→−200`, three full −100 facts in each of the six country orders. No extra selection slot is introduced. |
| **7** WT=9, A/B.money=0. A adds WT+1; B requires `global.tension < 10`, gains steel. | A,B pass. | WT `9→10` (no threshold consequence and currently no standalone ordinary-global resource fact); B.steel `0→1 [+1/+1]`. Money `(0,0)`. | B.steel +1 then WT `9→10`. Same final WT=10 and B use. See Spirit/modifier variants below. |
| **8** A/B.money=0, A.steel=0. A tries strict steel −1 plus money +100. | Ordinary conditions pass; nonfinancial full payment fails. | No A use, benefit or resource facts; money `(0,0)`, steel=0. B has no selected Decision. | Identical. Money debt permission cannot fund steel or release a free sibling benefit. |
| **9** A.money=30, B.money=0. A explicitly clamps its own −100 money loss; B makes a full −100 payment from A. | A,B pass ordinary conditions. | A.money `30→0 [−100/−30]`, then `0→−100 [−100/−100]`; final `(−100,0)` if the explicit clamp is preserved. | Payment first: `30→−70 [−100/−100]`. Current true-clamp formula then gives `−70→0 [−100/+70]`, final `(0,0)`. **Conflict, not approved forgiveness:** section 7 must choose the negative-input clamp rule. A debt-preserving loss would instead apply 0, leave −70 and record `[−100/0]`. |
| **10** A.money=−50, B.money=0, A has one factory. A pays 100/gains steel without money prerequisite; B requires `A.money >= 0` and would gain B steel. | A passes; B fails. | A.money `−50→−150 [−100/−100]`, A.steel `0→1 [+1/+1]`; production `−150→−100 [+50/+50]`. Final `(−100,0)`, only A steel/use. Next move with no Decisions: `−100→−50 [+50/+50]`; following: `−50→0 [+50/+50]`. | Identical. Neither later production nor debt payoff changes the earlier B eligibility. An explicit A prerequisite `money >= 0` would likewise fail at S0. |

### Additional ordering and boundary cases

- **Spirit prerequisite:** S0 Spirit `s` active; A deactivates it, B requires it
  active and grants B steel. B stays eligible in AB and BA; one +1 steel fact,
  one `spirit_changed(active=false)` fact and two uses; final Spirit inactive.
  Starting inactive with A activating instead leaves B ineligible in both orders;
  only the activation/use occurs. S0 includes history too: an earlier same-phase
  use cannot satisfy `decision.used/count/used_in_move` for another Decision, and
  cannot defeat an S0 `not_used` gate.
- **Conditional production:** A starts money=0, one factory, pays 100; an enabled
  production modifier ×2 with `money < 0` applies on the **post-Decision** snapshot.
  In either order, payment is `0→−100 [−100/−100]`, production is
  `−100→0 [+100/+100]`. This condition is not frozen to S0. The existing modifier
  resolver was separately checked on that synthetic negative state. Spirit
  activation/deactivation likewise affects production at its existing boundary.
- **WT crossing:** moving from 24 to 25 fires the configured consequence once,
  at that operation's position, against current balances; it does not recheck
  another Decision's S0 WT or money prerequisite. At money=30 the default −100
  WT consequence applies −30 and reaches 0. At money=−75 current code instead
  applies **+75**, reaches 0 and writes `[−100/+75]`; this is an unresolved loss
  interaction, not authorized Decision overdraft. Keep WT receipts/sources and
  later Trigger processing; no extra threshold fire at commit or reload.
- **Exact assignment:** B starts 0; A sets B.money=200; B pays 100 with no condition.
  Both pass S0 in AB/BA. AB facts `0→200 [+200/+200]`, `200→100 [−100/−100]`;
  BA facts `0→−100 [−100/−100]`, `−100→200 [+300/+300]`. Final 100 versus 200 is
  legitimate explicit set ordering, not a reason to revive the financial hold.
  A set-to-negative stays invalid. A later explicit set-to-zero can intentionally
  replace debt, unlike an invented automatic offset.
- **Within-bundle ordering:** unflagged money `−100,+50` from 0 must record
  `0→−100→−50`, not one −50 payment; `set 200,−100` ends at 100. A nonmoney
  strict debit that fails before a later gain still fails; do not net away that
  failure. Existing unflagged nonmoney terminal validation and mandatory-loss
  rules remain as implemented; this task does not redefine them as a new parser.
- **Military pools:** a strict loss may consume regular then exempt units through
  the existing aggregate API, never below aggregate zero. Explicit exempt effects
  cannot borrow regular units; trades remain regular-only. Infrastructure absent/
  true losses floor at zero; explicit false costs require the full amount. These
  restrictions survive financial debt even within a mixed money/military bundle.

### Executed current-code baseline, distinct from acceptance

The diagnostic in Appendix A ran the ten rows in AB and BA, six three-country
permutations, four Spirit cases and two exact-set cases without patching any bot
function. It evaluated ordinary conditions on S0 for comparison, ran the actual
current resolver independently, and checked the declared signed arithmetic and
`valid_fact` compatibility. It is not a G4b implementation or a passing future
behavior test. In particular, row 9 explicitly exposes an unresolved conflict.

| Row | Current AB consumed choices / money (A,B) | Current BA consumed choices / money (A,B) |
| --- | --- | --- |
| 1 | A / (0,0); B steel stays 0 | A,B / (0,0); B steel becomes 1 |
| 2 | B / (0,0) | B / (0,0) |
| 3 | B / (100,0) | A,B / (0,0) |
| 4 | B / (50,0) | B / (50,0) |
| 5 | B / (100,0) | A,B / (0,0) |
| 6 | A / (0,0) | B / (0,0) |
| 7 | A / (0,0); B steel=0 | A,B / (0,0); B steel=1 |
| 8 | None / (0,0) | None / (0,0) |
| 9 | A / (0,0) | A / (0,0) |
| 10 | None / (0,0) after production | None / (0,0) after production |

Current three-country execution consumes only the first country in each order,
leaving B.money=0. Current Spirit true→false consumes B only in BA; false→true
consumes B only in AB. These are direct reproductions of mutable prerequisite
reads. Exact-set current balances happen to equal the expected 100/200, but BA
currently skips B's payment; equal final money does not prove correct uses/facts.

## 5. Compatibility, migration and downstream effects

**No storage migration is indicated.** The ordinary money integer and existing
fact/use formats already represent debt. The temporary-DB probe in Appendix B
observed all of the following on current code:

- Admin single removal `100−150=−50` commits and reloads. Admin bulk removal −25
  then gives −75. The resulting signed resource facts validate.
- The actual snapshot export helper preserves −75. `replace_data` in recovery
  mode imports −75 and preserves the fact collection; recovery deliberately sets
  a coverage cutover and does not mint a reward/use/repayment.
- Both EN/UK `describe_country` views contain −75. Player and Admin routes share
  that formatter. There is no current debt badge, repayment advice or new public
  financial disclosure. Disabled money is omitted like other disabled resources.
- A temporary Normal database at −75 and separate temporary Testing database at
  −25 survive switching to Testing and back. Normal file bytes stay identical;
  sessions clear and generation advances twice. These are isolated fixture files,
  not the operator's runtime modes. Existing tests cover broader switching,
  persistence failures and routed upload authorization; no live switch occurred.
- Two ordinary MoveService progressions with one factory and no selected Decision
  give `−75→−25→25`; each production request/applied delta is +50. Disabled
  factories/production modifiers/full-happiness doubling keep existing semantics.
- Construction from −75 rejects a positive cost; a trade offering 1 money rejects
  the insufficient payer. Deals have separate input-balance checks (source and
  existing baseline tests), so they get no automatic overdraft.
- Current ordinary `apply_effects(+25 money)` from −75 fails even though it is a
  gain. So do a −1 payment and explicit false −1 payment. A Trigger reward or
  pending Resolution reward that only partly offsets debt may fail under this
  preserved default; scheduled effects may skip at projection. This is a visible
  compatibility consequence, not a reason to silently enable debt everywhere.
- A money maximum of 1000 preserves −75; a minimum of 0 raises it to 0; a minimum
  of −100 leaves −75. Any explicit lower bound above actual debt has the same
  risk. A ratio cap **using** negative money as its base yields a zero derived
  maximum and may remove regular units of another resource; ordinary country
  overrides still replace only the corresponding fixed bound. No blanket cap
  bypass, deletion or reinterpretation is authorized.

Conditions, conditional modifiers and Trigger prerequisites see signed balances
at their established evaluation boundaries. Resource-gain counters observe +50
when it offsets debt, and ignore a full −100 payment. They must never count an
accidental cap/WT/clamp forgiveness as a new intended reward. Historical coverage,
source causality, use limits and idempotency do not reset when a balance goes
negative. Huge imported/nonfinite numeric values are a separate validation matter;
G4b should use existing integer rules, not redesign the schema.

Legacy Decision deltas need a narrow projection change; typed and mixed formats
also need both per-operation and terminal checks updated. Legacy unflagged
nonmoney rules, missing-country tolerance and resource storage compatibility must
not be silently made equivalent to typed strict validation. A legacy base money
stored in extras needs explicit regression coverage: resource helpers select the
existing storage, while mandatory-loss classification treats foreign extras as
support losses. Duplicate/shadowed base/extra entries must not be auto-migrated or
used to widen the money exception to every custom resource.

Pending requests keep their immutable source definitions, original flags, local
versus foreign/retained partitioning and live actor/binding/revision checks.
Separate local-only source conditions remain consumption-only; foreign-dependent
whole trees and retained mixed-AND obligations keep their terminal live checks.
Chosen option conditions, including earlier held choices at final success, remain
live as today.
No migration of accept-only contributions, option conditions or Trigger
occurrences is proposed. `available_move=N+1` remains unchanged. An Admin may
manually adjust debt using existing authorized tools; this design adds no general
exception engine or manual JSON requirement.

## 6. G4b file scope and regression matrix

### Expected file changes (future separate task)

| Files | Bounded change |
| --- | --- |
| `bot/domain/moves.py` | Two-pass S0 prerequisite evaluation; internal frozen plans; preserve settlement/production/opening order and current result/usage semantics. |
| `bot/domain/effects.py` | Explicit default-strict versus immediate-Decision policy; narrow resolved-money handling at strict and terminal guards; retain all other validation and staging. Policy type can live here; a framework/module hierarchy is unnecessary. |
| `bot/domain/state_changes.py` | Explicit policy plumbing for projection/application; legacy money exception plus typed dry-run parity; retain selection foreign filtering. |
| `bot/application/moves.py` | Supply policy only for immediate resolution and branch preview; keep commit/authority/request/dispatch/cap boundaries. |
| `bot/application/decisions.py`, `bot/telegram/decisions.py` | Immediate Decision selection/status projection uses the same policy so zero-money/no-prerequisite examples are reachable; ordinary predicates, privacy and routes unchanged. |
| `bot/domain/wt_rules.py`, `bot/domain/event_facts.py`, move cap callers / `bot/domain/economy.py` | **Conditional on section 7 decisions only:** negative-input loss/floor interactions and truthful cap accounting. Do not quietly include global loss/cap changes in the base debt patch. If those decisions need a follow-up implementation slice, keep PG-10 open until covered. |
| Existing move/effect/payment/privacy/approval/fact/persistence/mode tests, with focused new regression cases | Assert both orders, actual facts, request/source immutability and failure rollback. Amend old *immediate money* affordability expectations only after reviewing their changed meaning; preserve all other valid tests. |
| `docs/ARCHITECTURE.md`, `docs/FEATURES.md`, `docs/TESTING.md`, this plan/backlog | Update shipped behavior only with implemented/validated G4b, record approved edge decisions. No campaign artifact regeneration. |

No change is expected in Database schema, JsonStore, generic resource primitives,
Resolution/Trigger execution permissions, trade/Deal/construction services,
config/seeds or campaign data. Add explicit default-policy regressions at their
boundaries; do not edit them merely to thread a debt flag everywhere.

### Required future checks

| Area / existing test families | Required G4b acceptance evidence |
| --- | --- |
| `tests/test_move_decision_production.py`, `tests/test_application_services.py`, `tests/test_decision_history_moves.py` | All ten matrix rows; S0 before first use; AB/BA plus all three-country additive permutations; current definition ID/revision/max uses/enabled/move; no new per-country slots; distinct consumption/facts even when final money matches. |
| `tests/test_structured_conditions.py`, `tests/test_decision_selection_privacy.py`, `tests/test_resolution_foreign_conditions.py` | Legacy local/foreign/global, all/any/not mixed trees, Spirit, history, trade counts/war predicates; true→false remains eligible, false→true stays ineligible. Zero-money spending selectable but explicit money requirement still rejected. Foreign truth/amount unavailable to player selection/previews/errors. |
| `tests/test_typed_effects.py`, `tests/test_strict_payments.py`, `tests/test_alpha_resource_losses.py` | Legacy/typed/mixed local/foreign money; explicit false decision as approved at review; partial incoming gain while negative; ordered adds/sets/clamps; invalid negative set; malformed/disabled/unknown target; all nonmoney strict/mandatory and military regular/exempt paths unchanged. No free sibling effect or partial strict payment. |
| `tests/test_approval_contribution_timing.py`, `tests/test_payment_option_conditions.py`, `tests/test_decision_branches.py`, `tests/test_decision_approvals.py`, `tests/test_decision_target_slots.py`, `tests/test_resolutions.py` | Immediate money cost plus pending branch survives preview/creation/reload; options never inherit policy; accepted snapshots unchanged. Live contribution revalidation at intermediate/final acceptance, held-effect atomicity, shortage pending/retryable, no-effect decline, stale actor/stage/binding/revision, concurrent responses and failed save. |
| `tests/test_triggers.py`, `tests/test_trigger_sources.py`, `tests/test_trigger_counters.py`, `tests/test_campaign_effects.py`, `tests/test_spirits.py`, `tests/test_campaign_modifiers.py`, `tests/test_wt_rules.py` | Post-Decision modifier production, no second pass; WT receipts and exact actual losses; scheduled/Trigger effects stay default-strict; non-Decision Trigger source not replayed as a Decision; +50 received while in debt counts +50 when actually applied; negative payment counts 0 gain; no forgiveness counter. |
| `tests/test_country_resource_caps.py`, `tests/test_resource_cap_safety.py`, `tests/test_resource_caps.py`, `tests/test_event_facts.py` | No min / max-only / negative min / zero and positive min; country override versus global-only; ratio base money; truthful requested/applied chains and no payment erasure by reconciliation; edge decisions from section 7. |
| `tests/test_persistence_boundary.py`, `tests/test_phase1_persistence.py`, `tests/test_database_upload.py`, `tests/test_test_mode.py`, `tests/test_showcase_mode.py`, `tests/test_admin_resource_adjust.py` | Negative money commit/reload/export/recovery import/mode resume, isolated files/preferences/session invalidation, no replay; atomic disk/serialization failure and retry preserves all ledgers/choices; competing expected-move requests advance/produce once. |
| `tests/test_building_pricing.py`, `tests/test_trade_multi_country.py`, `tests/test_cap_exempt_deals.py`, `tests/test_player_country_flows.py`, `tests/test_i18n_contract.py` | Other affordability remains unchanged including negative-money/free-price corner; EN/UK signed country balances, private authorization and Telegram limits; requested semantic announcements not falsely advertised as applied receipts. |

Run focused tests, Core and complete hermetic pytest for the future code change,
plus documentation checks. A baseline test expecting rejection of immediate money
spending cannot remain the acceptance oracle for a newly approved debt case;
that does not authorize changing it in G4a. No tests were changed here.

## 7. Remaining material review questions

Q2's **ordinary financial competition is decided**: full payments may create
negative money. These narrower intersections are not reasons to reopen that
choice or revive an arbitrary financial winner/whole-move hold.

| Question / demonstrated conflict | Alternatives and recommendation | Implementation gate |
| --- | --- | --- |
| **D1: zero-floored losses receiving already-negative money**. Explicit true clamp or WT −100 from −75 currently produces +75 and zero. Matrix #9 is order-sensitive. This contradicts no automatic forgiveness while preserving the literal old formula satisfies the instruction to preserve existing clamps. | A: expressly accept existing floor behavior even on debt, including positive applied “loss”; B: authorize a debt-preserving saturated loss `applied = -min(max(balance,0), loss)` (−75 remains −75, applied 0), keeping nonnegative inputs unchanged. **Recommend B for money only**, including explicit true money losses and WT mandatory money losses, without granting those sources overdraft. Do not reorder losses or make them full debt payments. | Operator decision required before changing clamp/WT semantics. Until then #9 BA and a threshold on debt have no fully approved final state. G4b cannot claim complete PG-10 coverage by testing only uncapped additive cases. |
| **D2: explicit money minima versus persistent full debt**. `money.min=0` raises −75 to 0; even min=−100 forgives debt below −100. Current reconciliation may hide the credit or attribute it to a payment. | A: explicit configured minima override debt as an expressly approved exception, with separately truthful accounting; B: allow debt to bypass money minima while other caps remain; C: retain cap semantics and require an explicit authorized removal/adjustment of incompatible money minima for debt-enabled play. **Recommend C initially**, with clear validation and no automatic config edits; B needs an explicit cap-rule change. Do not claim arbitrary existing snapshots are fully supported until the policy and fact treatment are fixed. | Decide scope/compatibility handling before implementation. If A is chosen, accounting may need a separate floor-adjustment fact; do not reduce a full payment receipt to disguise forgiveness. This is not blanket approval for rejecting underfunded financial moves. |
| **D3: explicitly false immediate money effects**. Documentation currently calls these strict, and the engine rejects each negative intermediate result. The approved policy requires full deductions but also preservation of explicit clamp effects. | A: in immediate Decisions, false means full/unclamped payment and may create debt; B: retain false as an explicit no-overdraft constraint, making it an exception to otherwise eligible full financial settlement. **Recommend A**, because it preserves the full requested payment and no-clamp intent. Deferred false payments remain fully affordable under either choice. | Review must expressly confirm this interpretation; do not silently exempt only unflagged legacy costs and present the result as all eligible financial payments. |
| **D4: simultaneous strict nonfinancial contention**. B has 1 steel at S0; A removes that steel, B has an ordinary S0 prerequisite and a strict steel payment of 1. S0 prerequisite validity can be preserved, but both operations cannot pay fully in both orders without changing a nonfinancial rule. | A: preserve existing live, ordered nonfinancial settlement failure/skip (ordinary eligibility stays frozen, settlement may fail); B: hold the whole transaction for a nonfinancial conflict, keeping selections for Admin correction; C: reserve nonfinancial payments ahead of losses, changing operation timing. **Recommend A for the narrow scope**, explicitly documenting the ordinary-eligibility/settlement distinction; B is a new conflict rule, C changes mechanics. No nonmoney debt/partial payment is an option. | Confirm the nonfinancial scope interpretation before claiming order-independent *consumption*, as opposed to prerequisites. A fully defined nonfinancial conflict detector is unnecessary if A is accepted. |

Preserving default Trigger/Resolution behavior means a positive reward that leaves
money negative can fail (section 5). This is an identified consequence, **not an
unresolved request for a broad bypass**. If the operator wants such rewards to
repay debt independently of production, that is separate authorization with its
own narrowly defined rule. No silent extension is recommended in G4b.

## 8. Recommended G4b boundary

Authorize one bounded engine task **after G4a review and the material edge
choices**: frozen ordinary prerequisites, explicit immediate-money policy,
selection/preview parity, full ordered execution and authoritative facts, all
within the existing move transaction. Include the approved negative-input
clamp/minimum handling rather than shipping a predicate-only half fix. Preserve
all nonfinancial restrictions, deferred live checks and downstream default
execution. No new gameplay UI flow, role, schema, debt ledger, data migration,
notification project, campaign reimport, G5 work, merge or deployment.

This design and its questions are the review deliverable. No response is assumed
to approve any alternative; G4a can finish while G4b remains unimplemented.

## 9. Executed validation

All commands ran at repository root with `.venv/bin/python`. Pytest uses the
repository's hermetic fixtures. Diagnostics use synthetic states and
`TemporaryDirectory` databases with `remote_mirror=None`; fake mode application,
no bot transport calls. Only Markdown files changed. The unrelated untracked
`index.html` was left untouched.

Focused baseline (exact command):

```bash
.venv/bin/python -m pytest -q tests/test_move_decision_production.py tests/test_strict_payments.py tests/test_typed_effects.py tests/test_campaign_effects.py tests/test_alpha_resource_losses.py tests/test_decision_selection_privacy.py tests/test_application_services.py tests/test_structured_conditions.py tests/test_decision_history_moves.py tests/test_resolution_foreign_conditions.py tests/test_resolutions.py tests/test_decision_branches.py tests/test_decision_approvals.py tests/test_decision_target_slots.py tests/test_approval_contribution_timing.py tests/test_payment_option_conditions.py tests/test_triggers.py tests/test_trigger_sources.py tests/test_resource_cap_safety.py tests/test_country_resource_caps.py tests/test_event_facts.py tests/test_admin_resource_adjust.py
```

Result: **942 passed in 24.49 s** before documentation edits.

| Command | Result |
| --- | --- |
| `.venv/bin/python scripts/check_documentation.py` before edits | **PASS**; 26 Markdown files, 243 internal links/anchors, 138 source references. |
| `.venv/bin/python -m pytest -q tests/test_phase6_architecture.py::test_callback_data_expression_inventory` before edits | **1 failed in 0.84 s**; actual 390 callback expressions versus expected 385. |
| `.venv/bin/python -m pytest -q` | **3460 passed, 1 pre-existing failure** in 347.39 s; the same callback inventory mismatch. |
| `PYTHONPATH=. .venv/bin/python /tmp/g4a-probe.py` (Appendix A) | **PASS**; 20 two-country baseline/expectation cases, 6 three-country permutations, 4 Spirit cases, 2 exact-set cases, 2 nonfinancial-contention and 2 legacy baselines; signed reference arithmetic/fact validity and AB/BA conditional production-modifier probes. |
| `PYTHONPATH=. .venv/bin/python /tmp/g4a-compat.py` (Appendix B) | **PASS**; Admin debt creation, reload, real export/recovery import, EN/UK signed views, temporary mode switching, expected strict-effect rejections, WT/clamp conflict, minimum-cap/ratio probes and minimum-configured reload, construction/trade shortage rejection, two production moves. |
| `.venv/bin/python scripts/check_documentation.py` after staging new document | **PASS**; 27 Markdown files, 256 internal links/anchors, 170 source references. |
| `git diff --check` and `git diff --cached --check` | **PASS**; only the three G4a Markdown files staged. |

The callback failure is **pre-existing and independent of G4a**: it reproduced
at unchanged starting code/tests; [G3 findings](POSTGAME_G3_FINDINGS.md) previously
recorded the same 390/385 mismatch. Its snapshot is not updated. The complete
suite must not be described as green. Neither the baseline nor the arithmetic
probe proves future debt execution; only G4b regressions can do that.

Both embedded diagnostic blocks were additionally compared byte-for-byte (apart
from trailing newlines) with the executed temporary scripts and parsed with
`ast.parse`: **PASS**.

Two initial Appendix B harness invocations had setup-only `TypeError`s (missing
`describe_country.global_vars`, then `purchase_building.modifier_key`); the final
reproduced script below supplies both arguments. No production source was edited
to address those diagnostics.

## Appendix A. Reproducible synthetic matrix diagnostic

This is a read-only baseline and arithmetic diagnostic, not an alternate gameplay
executor. It never installs a debt policy in the bot. The second half constructs
expected integer transitions/fact payloads for comparison; row 9 deliberately
checks the old clamp outcome to expose the policy conflict.

Save the following block as `/tmp/g4a-probe.py` and run the command in section 9.

```python
from copy import deepcopy
from bot.database import DEFAULT_DB, fresh_country_record
from bot.domain.moves import resolve_move
from bot.domain.state_changes import condition_failures
from bot.domain.event_facts import resource_change, valid_fact

def effect(target, resource, value, **kw):
    return dict(type='add_resource', target={'fixed': target}, resource=resource, value=value, **kw)
def decision(*effects, conditions=()):
    return dict(number=1, name='Synthetic', description='', enabled=True,
                max_uses=1, conditions=list(conditions), effects=list(effects))
def state(order, money, decisions, *, tension=0, factories=None):
    s=deepcopy(DEFAULT_DB)
    s['countries']={n:fresh_country_record({'name':n,'resources':{'money':money[n], 'steel':0,
        'happiness':50,'factories':(factories or {}).get(n,0)}}) for n in order}
    s['control_decisions']={n:[d] for n,d in decisions.items()}
    s['control_decision_choices']={n:{'number':1,'move':1} for n in decisions}
    s['global_variables']['tension']=tension
    return s
# These are declared input examples, not a replacement settlement implementation.
cases={
 '1':({'A':0,'B':100},{'A':decision(effect('B','money',-100)),
       'B':decision(effect('B','steel',1),conditions=['money >= 100'])}),
 '2':({'A':0,'B':100},{'A':decision(effect('B','money',-150)),
       'B':decision(effect('B','money',-100),effect('B','steel',1),conditions=['money >= 100'])}),
 '3':({'A':0,'B':100},{'A':decision(effect('A','money',-100),effect('A','steel',1)),
       'B':decision(effect('B','money',-100),effect('A','money',100))}),
 '4':({'A':0,'B':50},{'A':decision(effect('A','money',-100),effect('A','steel',1)),
       'B':decision(effect('B','money',-50),effect('A','money',50))}),
 '5':({'A':0,'B':100},{'A':decision(effect('A','money',-100),effect('A','steel',1),conditions=['money >= 100']),
       'B':decision(effect('B','money',-100),effect('A','money',100))}),
 '6':({'A':0,'B':100},{'A':decision(effect('B','money',-100)),
       'B':decision(effect('B','money',-100))}),
 '7':({'A':0,'B':0},{'A':decision({'type':'add_global','name':'tension','value':1}),
       'B':decision(effect('B','steel',1),conditions=['global.tension < 10'])}),
 '8':({'A':0,'B':0},{'A':decision(effect('A','steel',-1),effect('A','money',100))}),
 '9':({'A':30,'B':0},{'A':decision(effect('A','money',-100,clamp_at_zero=True)),
       'B':decision(effect('A','money',-100))}),
 '10':({'A':-50,'B':0},{'A':decision(effect('A','money',-100),effect('A','steel',1)),
       'B':decision(effect('B','steel',1),conditions=['A.money >= 0'])}),
}
expected={
 '1':({'A','B'},(0,0), (0,1)), '2':({'A','B'},(0,-150),(0,1)),
 '3':({'A','B'},(0,0),(1,0)), '4':({'A','B'},(-50,0),(1,0)),
 '5':({'B'},(100,0),(0,0)), '6':({'A','B'},(0,-100),(0,0)),
 '7':({'A','B'},(0,0),(0,1)), '8':(set(),(0,0),(0,0)),
 '9':({'A','B'},None,(0,0)), '10':({'A'},(-100,0),(1,0)),
}
for key,(money,decisions) in cases.items():
    for order in ('AB','BA'):
        s=state(order,money,decisions,tension=9 if key=='7' else 0,
                factories={'A':1} if key=='10' else None)
        eligible={n for n,d in decisions.items() if not any(condition_failures(d,s,n))}
        assert eligible==expected[key][0] | ({'A'} if key=='8' else set())
        actual=resolve_move(s,caps={})
        # Check declared signed accounting separately from current engine output.
        balances=deepcopy(money); steel={'A':0,'B':0}; facts=deepcopy(DEFAULT_DB)
        for n in order:
            if n not in expected[key][0]: continue
            for i,e in enumerate(decisions[n]['effects']):
                if e['type']!='add_resource': continue
                target=e['target']['fixed']; r=e['resource']; v=e['value']
                storage=balances if r=='money' else steel
                before=storage[target]; after=before+v
                if e.get('clamp_at_zero'): after=max(0,after)
                storage[target]=after
                resource_change(facts,source_kind='decision_used',source_id=f'{n}:{i}',cause_id=n,
                                country=target,resource=r,before=before,requested_delta=v,after=after)
        if key=='10': balances['A']+=50
        target=expected[key][1] if key!='9' else ((-100,0) if order=='AB' else (0,0))
        assert tuple(balances[n] for n in 'AB')==target
        assert tuple(steel[n] for n in 'AB')==expected[key][2]
        assert all(valid_fact(f) for f in facts['event_facts'].values())
        output={n:actual.state['countries'][n]['resources']['money'] for n in 'AB'}
        print(key,order,'S0',sorted(eligible),'current',sorted(actual.applied_decisions),output,
              'target',balances,'facts',[(f['country'],f['payload']) for f in facts['event_facts'].values()])
# Third Decision is a third country's choice, not an extra per-country slot.
for order in ('ABC','CBA','BAC','BCA','ACB','CAB'):
    s=state(order,{'A':0,'B':100,'C':0},{n:decision(effect('B','money',-100)) for n in 'ABC'})
    r=resolve_move(s,caps={})
    assert len(r.applied_decisions)==1 and r.state['countries']['B']['resources']['money']==0
    assert 100+sum([-100]*3)==-200
print('PASS: 20 two-country cases; 6 three-country baseline permutations; signed expectations/fact validity')
from bot.domain.campaign_modifiers import resolve_all_effective_modifiers
for active in (True,False):
    for order in ('AB','BA'):
        s=state(order,{'A':0,'B':0},{'A':decision({'type':'deactivate_spirit' if active else 'activate_spirit','spirit_id':'s'}),
            'B':decision(effect('B','steel',1),conditions=[{'spirit':{'id':'s','state':'active'}}])})
        s['spirits']={'s':{'id':'s','revision':1,'name':'Synthetic','description':'','country':'A','active':active,'modifiers':{}}}
        frozen=not any(condition_failures(s['control_decisions']['B'][0],s,'B'))
        r=resolve_move(s,caps={})
        assert frozen==active
        print('7-spirit',active,order,'S0 B',frozen,'current B','B' in r.applied_decisions)
for order in ('AB','BA'):
    s=state(order,{'A':-100,'B':0},{},factories={'A':1})
    s['campaign_modifiers']=[{'id':'debt-income','name':'Synthetic','enabled':True,'target_mode':'one','target_countries':['A'],
        'modifier_key':'factory_production','multiplier':2,'conditions':['money < 0']}]
    assert resolve_all_effective_modifiers(s,for_production=True)['A']['factory_production']==2
for order in ('AB','BA'):
    s=state(order,{'A':0,'B':0},{'A':decision({'type':'set_resource','target':{'fixed':'B'},'resource':'money','value':200}),
        'B':decision(effect('B','money',-100))})
    r=resolve_move(s,caps={})
    # Signed operation expectation: AB 200-100=100, BA (0-100) then set 200=200.
    print('set-order',order,'current',r.state['countries']['B']['resources']['money'],'target',100 if order=='AB' else 200)
print('PASS: 4 Spirit-order baselines, conditional production modifier and 2 exact-set baselines')

for order in ('AB','BA'):
    s=state(order,{'A':0,'B':0},{'A':decision(effect('B','steel',-1)),
        'B':decision(effect('B','steel',-1,clamp_at_zero=False),effect('B','money',1),conditions=['steel >= 1'])})
    s['countries']['B']['resources']['steel']=1
    r=resolve_move(s,caps={})
    assert set(r.applied_decisions)==({'A'} if order=='AB' else {'B'})
    print('D4 nonfinancial contention',order,sorted(r.applied_decisions))
    s=state(order,{'A':0,'B':100},{'A':dict(number=1,name='Legacy',country_resource_changes={'B':{'money':-100}}),
        'B':dict(number=1,name='Legacy',conditions=['money >= 100'],resource_changes={'steel':1})})
    r=resolve_move(s,caps={})
    assert set(r.applied_decisions)==({'A'} if order=='AB' else {'A','B'})
print('PASS: 2 nonfinancial contention and 2 legacy-format baselines')
```

## Appendix B. Reproducible isolated compatibility diagnostic

Save this block as `/tmp/g4a-compat.py` and run the command in section 9. All mode
files are under one fresh temporary directory and are removed on exit.

```python
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
from bot.database import Database, DEFAULT_DB, fresh_country_record
from bot.application.admin_resources import AdminResourceService
from bot.domain.effects import apply_effects, EffectError
from bot.domain.structured_conditions import EvaluationContext
from bot.domain.economy import enforce_caps
from bot.domain.wt_rules import fire_threshold
from bot.domain.event_facts import valid_fact
from bot.application.moves import MoveService
from bot.application.countries import CountryService
from bot.domain.trades import validate_trade
from bot.models import Trade
from bot.utils import build_country
from bot.presentation import describe_country
from bot.telegram.sysadmin_database import _database_snapshot_document
from bot.config import BotConfig
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.i18n import I18nManager

def op(value, **kw):
    return dict(type='add_resource',target='acting',resource='money',value=value,**kw)
def rejected(s,e):
    try: apply_effects(s,{'effects':[e]},EvaluationContext('A',1))
    except EffectError as exc: return str(exc)
    raise AssertionError('expected rejection')
with TemporaryDirectory(prefix='g4a-') as folder:
    root=Path(folder); db=Database(root/'normal.json',remote_mirror=None)
    s=deepcopy(DEFAULT_DB); s['countries']={'A':fresh_country_record({'name':'A','resources':{'money':100,'happiness':50,'factories':1}})}
    s['sysadmins']=[91]; db.replace_data(s)
    assert AdminResourceService(db).adjust_single(country='A',resource='money',delta=-150)=={'A':(100,-50)}
    db=Database(db.path,remote_mirror=None)
    assert db.snapshot()['countries']['A']['resources']['money']==-50
    changes,_,_=AdminResourceService(db).adjust_many(resource='money',delta=-25)
    assert changes=={'A':(-50,-75)}
    doc=_database_snapshot_document(db)
    exported=json.loads(doc.input_file_content)
    imported=Database(root/'import.json',remote_mirror=None)
    imported.replace_data(exported,event_mode='recovery')
    assert imported.snapshot()['countries']['A']['resources']['money']==-75
    assert imported.snapshot()['event_facts']==exported['event_facts']
    assert all(valid_fact(f) for f in exported['event_facts'].values())
    for lang in ('en','uk'):
        config=BotConfig(bot_token='123:test',default_language=lang)
        view=describe_country(build_country(exported['countries']['A']),exported['global_variables'],i18n=I18nManager(config),language=lang)
        assert '-75' in view
    config=BotConfig(bot_token='123:test')
    runtime=RuntimeConfig(config,db,I18nManager(config)); runtime.initialise()
    manager=RuntimeDatabaseManager(db,config,runtime)
    testing=Database(manager.testing_path,remote_mirror=None)
    testing.replace_data(dict(exported, countries={'A':fresh_country_record({'name':'A','resources':{'money':-25}})}))
    app=SimpleNamespace(bot_data={},user_data={91:{'draft':'x'}})
    disk=db.path.read_bytes(); manager.switch(app,actor_user_id=91,mode='testing')
    assert manager.active.snapshot()['countries']['A']['resources']['money']==-25
    manager.switch(app,actor_user_id=91,mode='normal')
    assert manager.active.snapshot()['countries']['A']['resources']['money']==-75
    assert db.path.read_bytes()==disk and manager.generation==2 and app.user_data[91]=={}
    print('PASS Admin single/many, commit/reload, real export/recovery import, EN/UK views, temporary mode switch')
    for e in (op(25),op(-1),op(-1,clamp_at_zero=False)):
        print('existing debt effect:',e,rejected(deepcopy(exported),e))
    t=deepcopy(exported); fire_threshold(t,'25',source='manual')
    assert t['countries']['A']['resources']['money']==0
    f=list(t['event_facts'].values())[-1]['payload']
    assert f['requested_delta']==-100 and f['applied_delta']==75
    print('WT on debt:',f)
    t=deepcopy(exported); apply_effects(t,{'effects':[op(-100,clamp_at_zero=True)]},EvaluationContext('A',1),source_kind='decision_used',source_id='x',cause_id='x')
    assert t['countries']['A']['resources']['money']==0
    print('explicit clamp on debt:',list(t['event_facts'].values())[-1]['payload'])
    for caps in ({'money':{'max':1000}},{'money':{'min':0}},{'money':{'min':-100}}):
        c=deepcopy(exported['countries']['A']); enforce_caps(c,caps)
        print('caps',caps,'money',c['resources']['money'])
    c=deepcopy(exported['countries']['A']); c['resources']['divisions']=10
    enforce_caps(c,{'divisions':{'per_resource':{'money':1}}})
    assert c['resources']['divisions']==0
    capped=deepcopy(exported); capped['resource_caps']={'money':{'min':0}}
    imported.replace_data(capped)
    assert Database(imported.path,remote_mirror=None).snapshot()['countries']['A']['resources']['money']==-75
    print('PASS negative-money ratio base floors derived max to0; reload with configured min does not enforce it')
    assert CountryService(db).purchase_building(country='A',resource='factories',base_prices={'factories':200},global_modifiers={},modifier_key=None).status=='insufficient'
    trade=Trade('synthetic','A','B',{'money':1},{},{},0,1)
    t=deepcopy(exported); t['countries']['B']=fresh_country_record({'name':'B','resources':{'money':0}})
    assert validate_trade(t,trade)=='insufficient_resources'
    print('PASS construction and trade still reject an insufficient payer')
    r=MoveService(db).progress(caps={},expected_move=1)
    assert r.state['countries']['A']['resources']['money']==-25
    r=MoveService(db).progress(caps={},expected_move=2)
    assert r.state['countries']['A']['resources']['money']==25
    print('PASS production offsets persisted debt: -75 -> -25 -> 25; requested/applied +50 each')
```
