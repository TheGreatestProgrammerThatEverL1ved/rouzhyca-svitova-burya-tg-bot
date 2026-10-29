# Bot backlog — postgame status through G20

Updated **2026-10-29**. This is the consolidated generic bot inventory after the
completed 1910 campaign. [The implementation plan](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
owns branch/phase status, commit evidence and release boundaries; [FEATURES](FEATURES.md)
describes implemented behavior and [UX status](UX_BACKLOG.md) maps UX-01–UX-13.
Original reports and acceptance criteria below remain traceable to the
[sanitized game evidence](POSTGAME_EVIDENCE.md); they are not all open tasks.

**Implemented on `post-2026-1910-refinement` through G19:** G1 cap enforcement,
G2 error diagnostics, G3 incident workflow/measurements, G3b price hardening,
G4b frozen eligibility/debt, G5 private failure feedback, G6a/G6b Peace lifecycle,
G7/G8 limits/purchase explanations, G10 WT and G11 production/Trigger/Resolution
capture/delivery, and all UX-01–UX-13. G4a/G9 are accepted designs. Independent
implementation acceptance is not established merely by subsequent work; historical
review gates remain distinct from implementation and release. G20 reconciles
repository documentation only and stops for independent review.

**Separately scoped gaps/uncertainty:** dedicated scheduled-effect and long-war
applied-loss notices, missing historical incident evidence and further measured
performance investigation, plus optional bounded test maintenance (G21). No
entry authorizes a next phase. No `main` change, merge, deployment, activation,
production data edit, migration, import, raw-data upload or issue edit is included.
See the plan for the advertised `main` tip and historical-merge discrepancy.

Durable notification contracts remain authoritative: accepted
[G9 design](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md),
[G10a capture](POSTGAME_G10A_NOTIFICATION_CAPTURE.md),
[G10b1 CAS](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md),
[G10b2 worker](POSTGAME_G10B2_NOTIFICATION_WORKER.md),
[G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md)/[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md)
production, [G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md)/[G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md)
Triggers and [G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md)/[G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md)
non-Decision terminal Resolutions. Approved Q4 B accepts ambiguous-send retries
and possible duplicates; Q7 A freezes registered recipients, Q8 A requires explicit
SysAdmin maintenance activation, Q9 A allows one writer, Q10 A archives/disables
ordinary imported delivery state, and Q11 defines worker defaults. Capture is
prospective with no historical backfill. Startup never activates delivery.

## Operating priorities and definitions

- **P0 = safety/correctness investigation** (must understand before next game); **P1 = concrete player/operator problem**; **P2 = scoped UX/documentation work**; **P3 = optional engineering cleanup**.
- **Evidence labels:** `confirmed-in-code`, `supported-by-snapshot`, `reported`, `unverified-root-cause`. A report is not a proven bug, and a test existing is not proof it passed.
- Prefer generally applicable game-bot behavior over special-case 1910 hard-coding. Maintain EN/UK, existing permissions, per-country visibility and non-leakage, callback/session validity, idempotency, event fact/reload safety, and Telegram limits.
- **Critical database rule:** original uploaded Normal DB is evidence only. No writes to existing Normal/Testing/Showcase databases, server/R2 or production. Use hermetic fixtures with `remote_mirror=None` for all reproductions.
- **Delivery model:** the original read-only audit/plan is complete. Each subsequent bounded goal requires separate authorization and ends at its independent review gate. Do not implement items merely because this backlog lists them; revalidate scope and evidence against the authorized branch.

## A. Postgame reports — implementation and remaining evidence

### PG-01 — Zero-resource white peace (P1; implemented, independent review pending)
**Report:** Peace trade could not be sent when both sides offered zero resources; allow a pure white peace.
**G6a implemented:** Explicit `{}`/`{}` offers are accepted only for exact `peace` by draft Send, `TradeService.create`, `domain.trades.validate_trade` and committed-ledger validation. Missing/malformed offers and empty Standard/Silent remain invalid. Existing controller electorate, current ownership/trade-access checks, signatures/retraction, unsent draft cancellation, expiry/restart, notifications and atomic completion remain. An active war ends once with `peace_deal` and trade metadata; no-active-war completion still succeeds without a fabricated ending. No exchange, resource-change facts or exchange cap enforcement occurs. One committed ledger entry and ordinary `trade_completed` source preserve history/count/filter/Trigger behavior; configured Trigger effects keep their existing accounting/caps. Legacy provenance stays conservative.
**Q6 Option B approved:** One authorized receiving-country controller may terminally **Reject** a sent peace offer; one authorized proposing-country controller may terminally **Withdraw** it. The first committed terminal action wins against signatures, rejection, withdrawal or expiry.
**G6b implemented:** Reject/Withdraw buttons use current registered party ownership,
including replacement and dual-country controllers. Terminal receipt and pending
removal commit atomically; no exchange, war ending or completion fact/source follows.
Deadlines, competing outcomes, reload, failed persistence, private delivery and all
three modes are covered. PG-01 implementation is complete; independent review status is tracked separately
in the plan. See [G6b validation](TESTING.md#terminal-peace-offers-g6b).

### PG-02 — Explain World Tension threshold effects (P1; supported-by-snapshot)
**Report:** Players lost money and other resources at WT thresholds without knowing why.  
**Evidence:** `wt_threshold_receipts` in uploaded snapshot: WT 25 at move 6, WT 50/75/100 at move 7. `event_facts` carries actual requested/applied changes. See evidence report.  
**Acceptance:** Notify each affected country's legitimate controllers when a threshold actually fires, with threshold, move, understandable source, exact **applied** resource deltas and relevant ongoing price rule; do not claim a full −100 if a floor applied only −30. Distinguish one-shot changes from continuous WT price inflation, and WT from World War. Only authorized recipients; no duplicate intent capture or automatic resend of durably confirmed delivery. Approved Q4 Option B retries unacknowledged/ambiguous sends after restart and accepts possible message duplicates. Respect Telegram length/rate limits and localize EN/UK. Do not reapply any effect.

**Implemented G10b2:** Private WT delivery now uses G10a capture and G10b1 CAS,
with automatic at-least-once retries, local process ownership, controller/mode
fences, restart recovery and EN/UK actual-delta/current-price messages. See the
[G10b2 contract](POSTGAME_G10B2_NOTIFICATION_WORKER.md) and
[validation](TESTING.md#private-wt-worker-g10b2). Independent review remains;
production cutover/deployment are excluded. G11 source capture/delivery is separately implemented below.

### PG-03 — Show effective resource limits and editability clearly (P1; G7 implemented)
**Report:** Resource caps were hidden/unclear; include them in the player Country overview/description, explain whether and when they can be disabled.  
**Implemented:** My Country renders current saved global/country fixed bounds, inherited ratios, source, effective floor/ceiling and regular headroom through shared enforcement calculations. Regular, exempt and total military strength remain distinct. Unbounded sides, disabled resources and saved balances outside limits are explicit; viewing never repairs balances. Country overrides replace only matching fixed bounds; clearing restores defaults. Existing authorized Admin controls configure policy, with no player editing or automatic expiry. Live edits, resource/modifier changes and reload update the view. Current headroom remains separate from G8’s post-payment purchase assessment.

**Validation:** [G7 tests and outcomes](TESTING.md#effective-resource-limits-g7) cover arithmetic/parity, global/country edits, multiple ratios, zero values, exemption, EN/UK/overrides, long pages/selectors, stale authority, private balances and all three modes. Full suite retains only the pre-existing callback inventory failure; no callback expressions changed. G8’s independently authorized purchase explanations are recorded below.

### PG-04 — Clearly show infrastructure purchase restrictions (P0 enforcement; P1 explanation; G8 implemented)
**Report:** Players could not tell why a building was unavailable. The original audit also reproduced a global-only building-cap bypass, fixed separately in G1.
**Implemented G8:** My Country explains Factory, Military Factory and Shipyard purchases through one read-only assessment shared with execution. Available, disabled, invalid/missing price, insufficient funds and resource-limit rejection are distinct. Valid prices include explicit zero and existing global/country/Spirit/Conditional factors. Current WT surcharge is shown separately from base and final price; it is a continuing pricing rule, not a one-time threshold loss.
**Authority:** Only available types have Buy buttons. Ownership is checked first in the transaction, then quantity/country, disabled, price, funds and selected output caps. The cap projection deducts money before adding/checking the building, without reconciling unrelated balances. A display reserves no price/capacity and does not enumerate all simultaneous restrictions or adjudicate manual construction rules. Live callback rejection preserves balances, facts, receipts and file bytes and refreshes the private screen where authorized.
**Validation:** [G8 tests and outcomes](TESTING.md#building-purchase-availability-g8) cover all three types, WT/modifiers/free/invalid prices, affordability, fixed/ratio caps, state/file parity, concurrency, EN/UK, overrides, long pages, ownership and all three modes. Focused and Core pass; the full suite retains only the pre-existing 391-versus-385 callback inventory failure, with every callback expression unchanged. Independent review remains; the separately authorized G9 design is linked above.

### G11-Pa / G11-Pb — Ordinary production notifications (P1; capture/delivery implemented)

Factory money income notifications were missing, as were Military Factory division
and Shipyard ship production notifications. Move audit logging was not player delivery.
**G11-Pa implemented:** one durable country/move summary from final committed
`production` facts, actual cap-adjusted amounts, frozen registered controllers,
independent explicit prospective SysAdmin cutover, atomic persistence, reload/import
and mode isolation. No historical backfill or gameplay replay. At the Pa gate WT delivery filtered out production; Pb now admits both families
through the shared worker.
[Contract](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) and
[validation](TESTING.md#durable-production-capture-g11-pa). The Pa-only gate is historical.

**G11-Pb implemented; independent review next:**
EN/UK applied production with explicit limit adjustments, safe pagination and the
existing single sender/CAS/retries/recovery/acknowledgements. Both families share
chronological scheduling and server cooldowns with unchanged Q11 defaults and
ownership/mode/drain fences. [Contract and workload evidence](POSTGAME_G11PB_PRODUCTION_DELIVERY.md),
[validation](TESTING.md#private-production-delivery-g11-pb). No live activation or
deployment is established by this branch work. Trigger/Resolution capture and
delivery were separately implemented below.

**Other source audit:** WT already has G10 durable delivery. Public Decision and
Decision-sourced terminal outcomes, purchase replies, trade broadcasts and direct
Admin adjustment notices already cover their parent actions. G11-Sa captures direct Trigger grants
(including verified Spirit/counter/delayed/recurring effects); G11-Sb implements
delivery. G11-Ra/Rb implement non-Decision terminal Resolution capture/delivery.
Dedicated scheduled-effect notices remain a separately tracked gap. Long-war
status is broadcast but its actual happiness loss has no dedicated delta notice.
Spirit production modifiers alone are not new grants. Cap repairs/recovery lack
complete gameplay facts and must not generate inferred notices. These gaps remain
outside G11-Pa/Pb; see the
[detailed source audit](POSTGAME_IMPLEMENTATION_PLAN.md#resource-change-source-coverage-audit).

### PG-05 — Attribute applied Spirit/Trigger changes to players (P1; supported-by-snapshot)
**Report:** The bot silently changed balances through Triggers/National Spirits; players want messages such as “Нараховано 50 фінансів завдяки національному духу «Назва».”  
**Evidence:** Snapshot: 38 Spirits, 55 Trigger occurrences (17 applied, 35 skipped, 2 dispatched, 1 pending), 18 direct resource-change facts from Trigger occurrences; existing recipient/notification paths may already cover some Decision/resolution effects.  
**G11-Sa capture implemented:** [contract](POSTGAME_G11SA_TRIGGER_CAPTURE.md).
Independent `trigger` cutover, final applied occurrence facts and frozen controllers
are persisted atomically. Verified own-Spirit revision evidence permits a frozen
name; uncertain/foreign sources remain generic.
**G11-Sb delivery implemented:** [contract](POSTGAME_G11SB_TRIGGER_DELIVERY.md).
The existing worker now admits Trigger effects and renders EN/UK actual amounts,
with current source visibility checked before each named page.
**G11-Ra capture implemented:** [contract](POSTGAME_G11RA_RESOLUTION_CAPTURE.md).
Non-Decision terminal Resolution resource effects have an independent prospective
`resolution` cutover and atomic frozen pending groups; existing public Decision
outcomes are excluded, while independent child Trigger grants remain eligible.
**G11-Rb delivery implemented:** [contract](POSTGAME_G11RB_RESOLUTION_DELIVERY.md).
Generic EN/UK Resolution messages use the same worker/CAS/runtime fences with
actual deltas/pools/cap adjustments and per-page current ownership checks.
G11b was separately implemented. No live activation, merge or deployment follows
from notification implementation; see the plan for review status.

**Acceptance:** After durable success, notify **only affected controllers** of actual granted/lost amounts, move, localized resources, and appropriate visible originating Spirit/Trigger/Decision label. Clearly distinguish instant, recurring and delayed resolution sources; aggregate or group messages to avoid spam. Do not report an unapplied/skipped requested delta, misattribute a trigger to an unrelated Spirit or automatically resend a durably confirmed notice. Q4 Option B accepts possible duplicates when retrying unacknowledged/ambiguous delivery, including after restart. No leaks from secret foreign conditions; preserve manual yellow markers separately. Audit current notification coverage before adding messages.

### PG-06 — Actionable error alerts: relevant traceback tail (P1; implemented G2)
**Report:** Long framework and Python/Heroku stack heads obscure bot frames.  
**Original audit evidence:** Before G2, `bot/telegram/error_alerts.py` retained the **head**, which could hide the actionable tail.
**Implemented G2:** sanitized complete server stacks/chains, bounded bot frames and exception tail, private safe context and duplicate suppression/recovery; see [operator diagnostics](OPERATIONS.md#logs-and-diagnostics) and [G3 verification](POSTGAME_G3_FINDINGS.md).
**Acceptance:** SysAdmin-facing alerts retain exception type/message, relevant app-owned frames and a bounded traceback **tail**; retain full traceback in controlled server logs. Preserve safe update context, suppress repeated errors sensibly, redact passwords/tokens and potentially sensitive callback/user content, and keep messages valid HTML/text within limits. Show both deep and short traceback cases. Do not silently ignore genuine exceptions.

### PG-07 — Clean timeout/transport error classification (P1; G2 implemented, historical cause unverified)
**Report:** Sometimes “Request timed out” appears while calculating; timeout alerts should contain just error type/message + chat/user/menu/button context, **no code traceback**.  
**Implemented G2:** Recognized Telegram network/rate-limit failures use concise sanitized alerts without traceback; computation/business errors retain ordinary diagnostics. G3 delivered a [sanitized intake and synthetic measurements](POSTGAME_G3_FINDINGS.md), without a speculative performance rewrite.
**Evidence limitation:** Uploaded 30-event gameplay audit log contains **no application exceptions**, so cause and frequency are unverified. Investigate actual Telegram `TimedOut`/network exceptions, update-handler latency and slow compute separately.  
**Acceptance:** Classify recognizable transient transport/timeouts; send concise sanitized context and useful error message to SysAdmins, suppress noisy stack for this class **only** (full details still in server logs), and do not swallow failed business operations or confuse remote network timeout with event-loop starvation. Bound callback/button payload summaries. Regression tests with injected transport failures and fake Telegram objects. Recommend measurement/profiling, not blind performance rewrites.

### PG-08 — Greece alleged free military-factory exploit (P0 investigation; NOT PROVEN)
**Report:** Greece players suspected that military factories could be bought for free.  
**Evidence:** Persisted snapshot holds 97 successful construction groups, all with corresponding negative money; Greece's move-7 factory purchase (events `1003`–`1005`) charged 250. Later audit log 2026-10-18 16:15:37 Greece paid 300 (7→8 military factories; money 350→50); further attempts at 50 or 0 funds failed. DB snapshot appears earlier than those log actions. **No observed free success**, but records may be incomplete.  
**Audit clarification:** The current paid service path passed synthetic race, replay, live-price and rollback probes. The original probes found zero/negative factors and positive float underflow could produce zero-cost construction; none was linked to Greece. G3b implemented approved Q1 Option B: explicit zero remains valid, negative/malformed/nonfinite inputs reject and positive underflow cannot authorize free construction. This generic hardening does not prove or fix the historical Greece incident. See the plan for reproduction setup and evidence limits.
**Acceptance:** Trace purchase handler → service → atomic debit/credit, UI cost versus executed cost, modifiers/WT, callback replay, races/concurrent purchases, stale pricing, cross-DB mode and abnormal zero/negative costs. Test exploit hypotheses with temporary DB and reproducible concurrency/stale-flow cases. Establish whether a valid bug exists; **do not patch a guessed cause**. If not reproducible, document evidence gaps and request precise affected callback/app-error log.

### PG-09 — Explain failed Control Decision prerequisites (P1; G5 implemented)
**Report:** In-game Decisions often failed without a useful instruction. Desired: “The conditions for this Control Decision are not met at this point. Satisfy the requirements or change the decision.”  
**Implemented under approved Q3 Option A:** selection callbacks distinguish local requirements, local resource shortage, disabled/exhausted uses and invalid negative assignments. A foreign predicate unknown at selection stays selectable. After durable move commit, compact typed diagnostics privately explain local S0 requirements, foreign/mixed requirements, strict nonfinancial settlement payments, disabled/exhausted/unavailable definitions, invalid choice/approval/target configuration and unavailable Trigger/follow-up scheduling. Current registered controllers receive their country's localized message, with the processed move and next available move. Ownership is rechecked before each page; no foreign predicate, balance or internal error detail is disclosed.
**Public compatibility:** historical silent local skips and all existing public failure wording/audiences remain unchanged. Twenty EN/UK cases compare exact public messages and recipient sets with starting HEAD `da1a5f3`. Pending or retryable deferred approvals remain separate and never become immediate consumption failures. Number-based selections still execute the current definition after edits/replacement; deletion workflows that clear a selection create no failure alert.
**Validation and limits:** see [TESTING](TESTING.md#private-decision-failure-feedback-g5) for current commands/results. Delivery is best effort after commit, deduplicated within one country/move delivery operation; no persistent receipt, startup replay, retries or exactly-once transport/crash guarantee. No gameplay rules or campaign definitions changed. G5 ended at its independent review gate; G6a/G6b were subsequently separately implemented.

### PG-10 — Freeze same-move Decision eligibility against cross-country effects (P0; G4b implemented)
**Report:** A country had enough of a resource for its own Decision when selections were processed, but an earlier country's Decision subtracted it first and the later country's Decision then failed. Requested policy: eligibility must use the amount held **at the common processing boundary**, not be invalidated by earlier same-phase changes.  
**Evidence:** The pre-G4b resolver read mutable prerequisites during settlement. The current `bot/domain/moves.py::resolve_move` plans ordinary prerequisites against one S0 copy before consuming any Decision, then settles on evolving state with the explicit immediate money-debt policy.
**Approved Q2 policy (2026-10-21):** Freeze **S0 immediately before Decision consumption** for ordinary prerequisites of all selected Decisions, including local/foreign/global/structured, Spirit/history, enabled/usage and approval partitioning. Earlier same-phase changes cannot revoke or create ordinary eligibility. Otherwise eligible **immediate Control Decision money** deductions apply in full and may create persistent debt; incoming money adds its actual amount without changing S0 eligibility. No financial whole-move conflict hold, partial/free payments, automatic forgiveness or forced zero net change. Other resources/pools retain restrictions. D1/D2 expressly preserve existing WT, true-clamp, mandatory-loss and financial-cap behavior, including floors that can raise debt and existing fact-attribution limits; see the [implemented contract](POSTGAME_G4A_DEBT_DESIGN.md). Trades, construction, Deals, Trigger rewards, schedules and deferred Resolution payments gain no overdraft.

**Acceptance:** Implement the complete reviewed G4a contract, preserving actual requested/applied facts, foreign privacy, atomic moves, infrastructure before production and deferred live approval/Resolution checks. Cover AB/BA and three-country competition, zero-money/no-prerequisite payment, initially false prerequisite with later gain, existing debt/production/reload, local/foreign/structured/Spirit/history conditions, explicit sets/clamps/minima, nonfinancial full payments and selection/branch-preview parity. G4a was reviewed and accepted; G4b is implemented under its separate task with permanent regressions in `tests/test_frozen_decision_debt.py`. Independent review is the next gate. Existing Admin tools remain responsible for debt management. Possible Admin-only conflict diagnostics are future UX, not implemented. G5 feedback is implemented separately; unrelated backlog items remain open.

**Historical rationale:** The previous plan proposed no-negative-money and rejecting an entire move when simultaneous payments could not settle, to avoid an unpaid/partial payment after a predicate-only snapshot fix. The operator explicitly rejected that financial conflict hold in favor of full signed debt settlement. It is retained as explanation, not approved policy.

## B. Original UX backlog — implemented through G19

All thirteen original items are implemented on the feature branch; independent
review, `main` inclusion, deployment and activation are separate states. The
[UX index](UX_BACKLOG.md) owns this mapping and future UX validation constraints.

| Original item | Implemented scope | Phase / acceptance evidence |
| --- | --- | --- |
| UX-01 | Operator purpose groups, country/controller hub and reviewed Add/Replace ownership | [G18](TESTING.md#operator-menus-and-country-management-g18) |
| UX-02 | Pending-choice count, country/page return context and one-responder guidance | [G12](TESTING.md#country-return-context-for-pending-choices-g12) |
| UX-03 | Guided Boolean conditions, ordered typed effects and optional option fields | [G16a](TESTING.md#guided-boolean-condition-authoring-g16a), [G16b](TESTING.md#guided-typed-effects-and-option-controls-g16b) |
| UX-04 | Guided non-Decision Trigger sources/counters and eligibility/progress/cutover previews | [G17](TESTING.md#guided-trigger-source-and-counter-editor-g17), [activation-offset refinement](TESTING.md#spirit-activation-offset-zero-g17-refinement) |
| UX-05 | Persistent bilingual target roles, selection examples and bound-effect previews | [G17b](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b) |
| UX-06 | Actual-grammar adjustment Help, immediate single-country results and reviewed bulk confirmation | [G14](TESTING.md#resource-adjustment-guidance-and-preview-g14) |
| UX-07 | Effective cap origins/headroom and modifier contributor products/safe inactive reasons | [G7](TESTING.md#effective-resource-limits-g7), [G15b](TESTING.md#effective-modifier-breakdown-g15b) |
| UX-08 | Inclusive schedule samples, current matching/direct estimates and draft-preserving Help | [G15a](TESTING.md#schedule-and-conditional-previews-g15a) |
| UX-09 | Saved activation/revision, unsaved Spirit fields and immediate-control guidance | [G13](TESTING.md#national-spirit-saved-and-draft-state-g13) |
| UX-10 | Bounded contextual Help, sendable examples, safe validation and exact returns | [G16c](TESTING.md#contextual-admin-help-and-validation-g16c); action failures also covered by [G5](TESTING.md#private-decision-failure-feedback-g5) |
| UX-11 | Public global WT/World War overview and existing private My Wars navigation | [G11b](TESTING.md#player-world-overview-g11b); applied WT notices are separately [G10](TESTING.md#private-wt-worker-g10b2) |
| UX-12 | Reviewed Deal field/bundle authoring, Trade amount replacement/removal and scaled Deal quantity/allowance samples | [G18b](TESTING.md#guided-deal-and-trade-authoring-g18b); Peace lifecycle is [G6a](TESTING.md#zero-resource-white-peace-g6a)/[G6b](TESTING.md#terminal-peace-offers-g6b) |
| UX-13 | Literal default/override templates, safe synthetic examples and consistent Test Performance / Перевірка продуктивності naming | [G19](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19) |

## C. Maintenance and repository hygiene — backlog, not release blockers by default

- **ENG-01 (P2; G3 measurements delivered, historical cause unverified):** Determine cause of long Telegram handlers and timeouts *with measurements* (relevant to PG-07), isolate CPU-bound calculation from HTTP/network timeout errors, and propose minimal performance fixes. No speculative caching or event-loop changes.
- **ENG-02 (P3):** Review the documented test cleanup inventory `docs/TEST_REFACTOR_AUDIT.md` and `docs/test_refactor_candidates.csv` for worthwhile bounded generalization/merge; no blanket test deletion or broad cleanup. Preserve valuable campaign/test-mode regressions. These are historical candidates: the audited main already consolidated delivery/pagination and upload/player-snapshot families; the audit found four obsolete module paths and one missing function in surviving modules. Revalidate current coverage before scheduling any candidate.
- **DOC-01 (P2; reconciled locally in G20, independent review next):** Current postgame branch/process pointers, completed-phase navigation, historical labels and release/operator boundaries are reconciled. Issues [#222](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/222) and [#223](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/223) remain untouched. Their closure or supersession requires separate explicit approval.
- **DOC-02 (P2; delivered G3):** The [canonical sanitized intake](POSTGAME_G3_FINDINGS.md#incident-capture-checklist-canonical-sanitized-intake) covers source-linked facts, SHA/mode/timezone, truncated-log caveats and optional redacted application logs. This is a documentation workflow; it does not recover missing incident evidence. Raw private snapshots/credentials must never enter Git history.

## D. Explicitly PARKED — not active implementation work

1. **Do not execute** the old exhaustive `features-for-1910` pre-merge audit (GitHub issue #222), or assume historical roadmap #223 mandates later implementation phases. The game ran and the feature branch was merged to `main`.
2. **Scratch/park the proposed "Features that can be automated" list as future work.** The next Burya's rules are unknown. Old 1910-only `docs/FEATURES.md → Deferred` / Step: Last items (Russia construction counts; Serbia Spirit manual mechanics; 1910 production cutover) are historical, **not** approved generic implementation goals. Keep provenance/manual references, but remove them from active scheduling, prioritization and "do next" guidance. No automatic migration, rules inventing, or country-specific hard coding.
3. Existing `docs/Games/Third-Svitova-Burya-1910/OPEN_QUESTIONS.md` and `MANUAL.md` remain historical 1910 interpretation/manual records, not an implementation checklist for the next game. Revisit only if separately requested.
4. Do not initiate new campaign bootstrap, database reset, seed regeneration, mass test refactor, platform migration, game-mode overhaul or deployments from this backlog.
5. Any future-game-specific automation is **TBD after new rules**; the operator will define it later.

## E. Historical first task — original read-only audit/plan

The following records the original 2026-10-19/20 task. Its plan was delivered at
`59de0bc`; it is not an instruction to rerun the audit or return to the former
planning branch. Later G1–G19 work has separate delivery evidence in the current
plan. The current stop is G20 independent review, with no G21 or new phase authorized.

1. Read `AGENTS.md`, this backlog, `docs/POSTGAME_EVIDENCE.md`, current code/tests and current GitHub issues. Treat **this user's latest postgame scope** as overriding obsolete 1910 branch/roadmap instructions; keep all safety/architecture rules.
2. For every PG/UX/ENG/DOC item, produce an evidence table: status `covered | partial | confirmed-missing | unverified`; source file:line and tests; user impact; dependency/risk; reproducibility; concrete acceptance cases; whether a product decision is needed.
3. Investigate PG-08 and PG-10 most deeply. The supplied materials may **not** show Heroku error logs or the purchase events after the DB snapshot; do not claim otherwise.
4. Propose **small ordered bounded `/goal` tasks**, estimate test scope, and identify which issues can be combined without coupling unrelated work. Place PG-08 investigation and PG-10 semantics ahead of broad new UX features. Label read-only versus code-changing phases; separate merge/deploy authorization.
5. Produce **one actionable plan document** on the active planning branch (or in the Codex result if writes aren't authorized), and a short ordered first `/goal` suggestion. No implementation, no deletions, no GitHub issue closures and no writes to live/test databases. Stop for operator approval.
