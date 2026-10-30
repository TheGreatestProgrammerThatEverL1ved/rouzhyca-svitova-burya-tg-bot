# Postgame implementation plan

## Current status and release boundaries

Updated **2026-10-29 (G20)** from verified starting HEAD
`947cc2323395819e6fa928eaba77fc3ce87a4d0e` on
`post-2026-1910-refinement`. This section owns current program status; the dated
original audit and phase scopes below retain their historical evidence. Backlog
entries, accepted designs and historical `/goal` examples grant no new authority.

| State | Evidence / meaning |
| --- | --- |
| Implemented on feature branch | Git ancestry contains the deliveries through G19 listed below. UX-01–UX-13 are implemented; [UX status](UX_BACKLOG.md) maps every item to acceptance evidence. |
| Independently reviewed | Goal B's historical acceptance remains `ce0e81203d4f24678bc1dac2e2453c1a15e9e96b`; G4a and G9 are recorded as accepted designs. Phase delivery records otherwise end at independent review gates. Later phase authorization and passing tests do not prove independent acceptance of earlier implementation. No blanket implementation-review claim is made. |
| Included in current `main` | Read-only `git ls-remote --heads origin main post-2026-1910-refinement` on 2026-10-29 advertised `main` at `18b715ccf1bb934e6285d4133ecb27c96c71a138` and the feature branch at the starting HEAD above. The historical 1910 branch tip `7138575` is included through merge `fb669ac` (#228). Postgame G1–G19 deliveries are outside that advertised `main` ancestry. |
| Historical merges | Merge commits `5307b05` (#231, G1) and `30856e4` (#232, original postgame plan) exist in feature-branch history, but are outside the currently advertised `main`. Why the remote tip differs from that history is unverified; do not infer a release or change refs to reconcile it. |
| Deployed or activated | Not established by repository history or hermetic results. The actual deployed SHA, live data and notification cutovers were not inspected. No feature-branch capability is claimed deployed or activated. |
| Requires separate authorization | Any later phase including optional G21; merge/main changes; deployment; production generation, replacement, migration, import, notification cutover or activation; issue #222/#223 edits or closure; and any revival of parked campaign automation. |

G20 reconciles local documentation only and stops for independent review. It does
not begin G21, authorize a release or certify live readiness. Normal, Testing and
Showcase remain isolated under [DATABASE](DATABASE.md), [OPERATIONS](OPERATIONS.md)
and [SHOWCASE](SHOWCASE.md). Startup selects Normal; starting code is distinct
from explicit prospective notification maintenance activation.

| Delivered phase | Branch commit(s) | Scope / durable evidence |
| --- | --- | --- |
| G1 | `cac0e83` | Global building-cap enforcement; historical merge `5307b05`, [G3 verification](POSTGAME_G3_FINDINGS.md) |
| G2 | `56df38b` | Sanitized actionable errors and transport classification; [OPERATIONS](OPERATIONS.md#logs-and-diagnostics), [G3 verification](POSTGAME_G3_FINDINGS.md) |
| G3 / G3b | `42981b6`, `e1b8dfe` | Incident investigation/intake and approved generic price hardening; [findings and validation](POSTGAME_G3_FINDINGS.md). Historical Greece/timeout causes remain unverified. |
| G4a / G4b | `9ded77c`, `da1a5f3` | Accepted debt design and separately implemented S0 eligibility / immediate financial debt; [contract](POSTGAME_G4A_DEBT_DESIGN.md) |
| G5 | `4254898` | [Private Decision failure feedback](TESTING.md#private-decision-failure-feedback-g5) |
| G6a / G6b | `e1eda4d`, `692b21b` | [White peace](TESTING.md#zero-resource-white-peace-g6a) and [terminal Peace offers](TESTING.md#terminal-peace-offers-g6b) |
| G7 / G8 | `1019263`, `c3f60cd` | [Effective limits](TESTING.md#effective-resource-limits-g7) and [purchase explanations](TESTING.md#building-purchase-availability-g8) |
| G9 | `d272923` | Accepted [private delivery design](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md) |
| G10a / G10b1 / G10b2 | `dd1ec19`, `6051282`, `a5a37bf` | WT capture, transport CAS and shared worker; [validation](TESTING.md#private-wt-worker-g10b2) |
| G11-Pa / G11-Pb | `258a39c`, `d4df6ef` | Production capture/delivery; [validation](TESTING.md#private-production-delivery-g11-pb) |
| G11-Sa / G11-Sb | `9dadf2e`, `1d43e8f` | Trigger capture/delivery; [validation](TESTING.md#private-trigger-delivery-g11-sb) |
| G11-Ra / G11-Rb | `3328a15`, `cd12082` | Non-Decision terminal Resolution capture/delivery; [validation](TESTING.md#private-resolution-delivery-g11-rb) |
| G11b and refresh refinement | `38cb948`, `cd3449c` | [Read-only World Overview](TESTING.md#player-world-overview-g11b) |
| G12 / G13 / G14 | `f8c3e78`, `6ca49b9`, `a719adc` | [Country context](TESTING.md#country-return-context-for-pending-choices-g12), [Spirit draft state](TESTING.md#national-spirit-saved-and-draft-state-g13), [adjustment previews](TESTING.md#resource-adjustment-guidance-and-preview-g14) |
| G15a / G15b | `da16dc7`, `4ab4d7c` | [Schedule previews](TESTING.md#schedule-and-conditional-previews-g15a), [modifier explanations](TESTING.md#effective-modifier-breakdown-g15b) |
| G16a / G16b / G16c | `5116a3e`, `88a8f54`, `15df1f7` | [Conditions](TESTING.md#guided-boolean-condition-authoring-g16a), [effects/options](TESTING.md#guided-typed-effects-and-option-controls-g16b), [Help/validation](TESTING.md#contextual-admin-help-and-validation-g16c) |
| G17 and activation-offset refinement / G17b | `08ef144`, `a1e2fbc`, `dcee4f3` | [Trigger sources](TESTING.md#guided-trigger-source-and-counter-editor-g17), [offset zero](TESTING.md#spirit-activation-offset-zero-g17-refinement), [target roles](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b) |
| G18 / G18b / G19 | `4640616`, `fabba0d`, `947cc23` | [Operator/country management](TESTING.md#operator-menus-and-country-management-g18), [Deal/Trade authoring](TESTING.md#guided-deal-and-trade-authoring-g18b), [text previews/diagnostic naming](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19) |
| G20 | This documentation change, based on `947cc23` | Navigation/process transition only; independent review is the next gate. |

Remaining generic gaps are separately scoped: dedicated scheduled-effect and
long-war applied-loss notices; further incident evidence/measurements where
historical causes remain unverified; optional bounded test maintenance (G21).
DOC-02's sanitized intake workflow was delivered in G3. No backlog entry schedules
these automatically. The historical callback-expression inventory mismatch is
still reported in [G19 validation](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19)
(6,104 passed, one known failure); that is a recorded G19 run, not a G20 test run.

## G20 documentation validation (2026-10-29)

- Repository checker: `.venv/bin/python scripts/check_documentation.py` — PASS,
  37 Markdown files, 709 internal links/anchors and 227 source references.
- Independent CommonMark parsing via `markdown_it`: PASS for all 37 tracked
  Markdown documents, 709 local links/anchors and balanced code fences.
- Documentation consistency: PASS for all thirteen UX mappings in the index,
  backlog and plan; 44 documented Git references resolve within starting HEAD.
  Ancestry checks distinguish the historical 1910 merge from postgame commits
  outside the advertised `main`.
- Scope/preservation: only twelve Markdown files changed; the other 388 tracked
  files are byte-identical to starting HEAD. Architecture/gameplay/UI safeguards,
  original evidence/prompt bodies, historical test commands and dated result
  rows are preserved. The complete diff was reviewed for changes in meaning.
- Working/staged `git diff --check`: PASS. Gameplay suites were not rerun for
  this documentation-only change; the G19 results above remain historical.

No issue edits (#222/#223 included), live DB/Telegram/R2/Heroku access, main
changes, merge, deployment, migration, activation or production cutover. The
untracked `index.html` is outside G20 and remains untouched. The advertised-main
history discrepancy, deployed SHA, live activation state and historical incident
causes remain unverified. Stop after G20 for independent review; no G21 or new
phase is authorized.

## Historical audit and phase delivery context

The following introduction accumulates original delivery notes. Its dates, source
SHAs, recommendations and review stops describe those deliveries; use the status
section above for current scheduling and release evidence.

G9 is the accepted [delivery design](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md).
**G10a durable capture is implemented on branch (2026-10-23), pending independent
review:** [schema, transaction and compatibility contract](POSTGAME_G10A_NOTIFICATION_CAPTURE.md).
Q4 B (at-least-once/possible duplicates), Q7 A (frozen registered recipients), Q8 A
(explicit SysAdmin maintenance), Q9 A (one writer) and Q10 A (archive/disable imports)
are approved, with prospective cutover and no historical backfill. G10a creates
pending WT intents only. [G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) adds
validated transport state/CAS. [G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) now
implements the private WT sender, retries/recovery, process ownership and runtime
fences on this feature branch, using approved Q11 defaults. Independent review is
next. **G11-Pa production capture is implemented**, pending independent review;
[G11-Pa contract](POSTGAME_G11PA_PRODUCTION_CAPTURE.md).
[G11-Pb production delivery](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) is also implemented,
pending independent review. [G11-Sa Trigger capture](POSTGAME_G11SA_TRIGGER_CAPTURE.md)
is implemented; [G11-Sb delivery](POSTGAME_G11SB_TRIGGER_DELIVERY.md) is implemented
through the shared worker. [G11-Ra capture](POSTGAME_G11RA_RESOLUTION_CAPTURE.md)
is implemented for non-Decision terminal Resolution effects;
[G11-Rb delivery](POSTGAME_G11RB_RESOLUTION_DELIVERY.md) now admits these records
through the same worker/CAS/runtime path with generic EN/UK presentation.
**G11b player World Overview is implemented**, separately authorized from `cd12082`
on `post-2026-1910-refinement`; [validation](TESTING.md#player-world-overview-g11b).
G12 country return context is separately authorized and implemented below.
G13 Spirit saved/draft state is separately authorized and implemented below.
G14 adjustment guidance/preview is separately authorized and implemented below.
G15a and G15b are separately authorized and implemented below.
G16a, G16b and G16c are separately authorized and implemented below.
G17 and G17b are separately authorized and implemented below.
G18 and G18b are separately authorized and implemented below.
G19 is separately authorized and implemented below; G20 is documentation only.
No startup activation, deployment or live cutover is enabled.

G8 / PG-04 purchase explanations are implemented on **2026-10-22**, separately
authorized on `post-2026-1910-refinement` from `1019263`. The shared read-only
assessment and live execution preserve existing purchase rules, with private
EN/UK explanations and eligible Buy buttons. See [G8 validation](TESTING.md#building-purchase-availability-g8),
including the unchanged pre-existing callback inventory failure. Stop for
independent review; the separately authorized G9 design is recorded above. Merge,
deployment and live database changes are not authorized.

G7 / PG-03 and the cap portion of UX-07 are implemented on **2026-10-22**,
separately authorized on `post-2026-1910-refinement` from `692b21b`.
See [G7 validation](TESTING.md#effective-resource-limits-g7). The separately
authorized G8 work is recorded above.

G6b / PG-01 implements terminal Peace Reject/Withdraw on **2026-10-22**, separately
authorized on `post-2026-1910-refinement` from `e1eda4d`, preserving G6a white peace.
PG-01 implementation is complete on this branch; **stop for independent review**.
See [TESTING](TESTING.md#terminal-peace-offers-g6b) for current evidence and the
callback inventory limitation. No later phase, merge, deployment or live data change
is authorized by this delivery.
G5 / PG-09 previously implemented Q3 Option A on 2026-10-21.

Audit date: **2026-10-20**. G4b implementation updated **2026-10-21** under the
separately authorized financial-debt task; see the
[G4a/G4b contract](POSTGAME_G4A_DEBT_DESIGN.md). Original audit evidence below is
historical; the PG-10 status records the implemented branch behavior. Other phases
retain their independent authorization/review gates.
Inventory: [POSTGAME_BACKLOG](POSTGAME_BACKLOG.md). Historical evidence:
[POSTGAME_EVIDENCE](POSTGAME_EVIDENCE.md). Engineering and validation contracts:
[AGENTS](../AGENTS.md), [documentation hierarchy](README.md), [TESTING](TESTING.md).

## Scope, evidence and recommendation

The original audit assessed **27 items** below: 10 PG, 13 UX, 2 ENG and 2 DOC.
The full item remains open unless all its requested behavior exists. `partial`
identifies existing mechanisms and the remaining work; `confirmed-missing`
identifies a reproduced absent behavior; `unverified` identifies an unproved
incident/root cause. A covered subtask is explicitly closed without closing its
larger item. Test references establish coverage only for what their assertions
exercise; executed checks are listed separately at the end.

At the original audit, the fetched `main` was **18b715ccf1bb934e6285d4133ecb27c96c71a138**
(2026-10-19). The starting planning branch is
`1468e5433385ef47ef725fee6e5d40cc766a4f95`; its production code, tests and
configuration equal this `main`. Only five Markdown documents differ. This audit
used a separate worktree on `docs/postgame-triage-2026-10`; the original
checkout's uncommitted country-rulebook/manual edits were left untouched.

The raw final database and audit log were unavailable. Their counts, events and
times below are **secondary evidence reported in POSTGAME_EVIDENCE**, not a new
inspection of those attachments. No live application, Telegram, Heroku or R2
inspection was performed. Synthetic reproductions use temporary JSON files,
`remote_mirror=None`, fake actors and no developer credentials.

**Historical first recommendation (subsequently implemented as G1): enforce global
building caps at purchase time.** A synthetic purchase successfully exceeds a configured global building
maximum when the country has no overrides. This is a confirmed generic accounting
gap, has a small transaction boundary, and needs no new campaign rule. It is
separate from Greece's unproved free-purchase report. Q2 now approves financial
debt for immediate Control Decisions. G4a was reviewed and accepted; G4b now
implements frozen eligibility and immediate money debt on this branch. Independent
review remains the next gate; existing clamp/WT/cap limitations are documented. G2
error diagnostics are independent of that design review. Each phase requires separate
authorization and review; this plan authorizes none of them.

## Original main history and external backlog (2026-10-20 audit)

Read-only GitHub inspection found exactly two open issues on the audit date:
[#222](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/222)
(last updated 2026-10-08) and
[#223](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/223)
(2026-10-14). Both describe pre-production/pre-merge 1910 work; neither authorizes
postgame implementation. No open PRs were returned. No issue was changed.

Relevant history prevents duplicate work and mistaken regression claims:

- `5f3920d` moves **all immediate Decisions before one production snapshot**;
  it did not freeze Decision prerequisites. G4b retains its new-infrastructure
  production timing while intentionally permitting immediate financial debt.
- `bb79851` restores full-happiness factory income and exposes the existing
  SysAdmin pending inbox. Do not reopen these fixes as missing UX-02 work.
- `67deed5` / merge `41adf6b` fixes Admin country-table pagination; `66f0ac0` /
  merge `18b715c` adds compact active-opponent and move-based My Wars views.
  These portions of UX-01/UX-11 are covered.
- `975fc2c`, the strict-payment work and `bfaecdb` establish live deferred foreign
  checks, full payments and clamped mandatory losses. Issue #223's accepted R3
  note explicitly chose **silent local prerequisite skips**. PG-09 requests a
  new feedback contract; the silence is not a newly discovered regression.
- `7acba7f` and `ebd623c` already consolidate delivery/pagination and
  upload/player-snapshot tests. The old refactor inventory cannot be executed
  unchanged.

These are current-source defects or requested improvements unless stated
otherwise. Their presence in current code does not establish which version was
deployed during the game, nor when an incident began.

## Item-by-item assessment: gameplay reports

G1/G2/G3/G3b findings supersede original missing-cap, raw-error and unsafe-price
observations retained below. See the current status table and [G3 findings](POSTGAME_G3_FINDINGS.md);
original source line numbers describe the audited SHA, not today's file offsets.

References are repository-relative `file:line` at the audited production SHA.
Test references identify the relevant existing test or family, not proposed
coverage that has already passed.

| Item / revised priority | Assessment and exact evidence | Remaining scope / dependency |
| --- | --- | --- |
| **PG-01 / P1 — implemented G6a + G6b** | Empty Peace and approved receiving-controller Reject / proposing-controller Withdraw use the existing trade workflow. First committed terminal action wins; durable identity, current ownership, localized private updates and reload/mode/race coverage are implemented. No completion effects follow terminal rejection/withdrawal. | Independent review remains. No later-phase, merge, deployment or live-data authorization follows. |
| **PG-02 / P1 — implemented G10b2** | G10a atomically captures immutable actual WT deltas and frozen controllers; G10b1 persists transport state/CAS; G10b2 implements private delivery, automatic retries/recovery, local process ownership, runtime/controller/mode fences and EN/UK current-price explanations on this feature branch. | Independent review remains. Explicit prospective cutover is required; no production activation/deployment or historical backfill. Receipts prevent effect replay, while unconfirmed delivery may duplicate under Q4 B. G11 remains separate. |
| **PG-03 / P1 — implemented G7** | Private My Country renders saved global/country bounds and inherited ratios via `assess_resource_limits`, sharing calculation/order with enforcement. It shows effective floor/ceiling, current regular headroom, exempt/total strength, sources, disabled resources and Admin editability. EN/UK, overrides, live edits/reload, ownership, pagination and mode isolation are tested. | Stop for independent review. Clearing an override restores the matching global bound. No automatic expiry or player override; G8 separately assesses purchase affordability after payment. See TESTING for executed gates and the unchanged inventory failure. |
| **PG-04 / G8 — implemented** | G1’s global-only enforcement fix remains. One read-only building assessment now serves private My Country text/buttons and transactional execution. It retains price/funds/cap precedence, free construction, WT-before-modifier pricing and selected-resource caps after payment. Disabled, unpriced, unaffordable and capped types have explanations and no Buy action. | Focused and Core pass; full suite retains only the pre-existing callback inventory mismatch. Live ownership/state/modifier/WT checks, atomic rejection, EN/UK, long pages and three-mode privacy are covered. See G8 validation. G9/G10a status is recorded above; G10b2 implementation now awaits independent review. |
| **PG-05 / P1** | **partial**: committed Trigger effects/occurrences/facts already exist (`bot/application/triggers.py:145`, `:213`). Pending responder notifications exist (`bot/telegram/resolution_notifications.py:33`). Public terminal outcomes cover direct Decisions **and Decision-sourced Triggers** (`bot/telegram/resolutions.py:404`); ordinary move Decisions also broadcast (`bot/telegram/admin_moves.py:217`). `tests/test_admin_triggers.py:151`, `tests/test_admin_spirits.py:430`, `tests/test_action_delivery.py` protect parts of application/presentation. | G11-Sa now captures direct/delayed/recurring applied Trigger effects and verified own-Spirit attribution. G11-Sb delivers these records through the existing worker; G11-Ra captures non-Decision terminal Resolution effects and G11-Rb delivers them with generic wording through the same worker. Preserve existing public recipients; private notices target only affected controllers. Spirit multipliers alone are not separate grants. |
| **PG-06 / P1 — implemented G2** | **Original audit evidence**: formatting/context/suppression already exist at `bot/telegram/error_alerts.py:33`, `:47`, `:120`; `:155` retains the **head** of long alerts. Raw callback data, whole keyboard and exception strings lack redaction (`:99`, `:113`, `:153`); full update is also logged (`:134`). `tests/test_main_helpers.py:81`, `:92`, `:108`, `:156` cover existing formatting/suppression/context and benign-error suppression, not safe tail retention. | G2 implemented bounded app frames and exception tail with explicit sanitization; preserve full stack structure in controlled logs without secrets. Use `context.error` explicitly when logging so behavior also works outside an active `except`. Bound context before adding traceback. |
| **PG-07 / P1 — G2 classification implemented; cause unverified** | **Original audit**: unverified timeout cause/frequency; missing concise transport classification in `bot/telegram/error_alerts.py:129` (only benign `BadRequest` gets special handling). Existing bounded transport retries at `bot/telegram/common.py:660` must be preserved. `tests/test_main_helpers.py` covers error helpers; `tests/test_action_delivery.py` covers delivery failures. Supplied gameplay excerpt has no exceptions. | G2 classifies known Telegram transport exceptions; G3 delivered synthetic measurements and an intake workflow before any optimization. Built-in/compute/deadline errors must not all be reclassified as harmless transport failures. Failed business operations remain visible. |
| **PG-08 / P0 investigation** | **unverified historical exploit**; known-price free purchase **not reproduced**. Service recalculates cost and performs debit/credit/facts in one commit (`bot/application/countries.py:94–160`; `bot/database.py:257`). Paid, race, replay and stale-price probes are detailed below. **Confirmed configurable zero-cost paths** exist (`bot/domain/economy.py:34`, `bot/config.py:45`, `:69`, `bot/domain/campaign_modifiers.py:176`). Existing live-price protection: `tests/test_campaign_modifiers.py:537`, `:638`, `tests/test_wt_rules.py:177`, `:193`; ownership race: `tests/test_admin_multi_country_assignment.py:277`. | G3 can correlate new sanitized incident evidence; G3b implemented approved Q1 Option B hardening; historical root cause remains unverified. Do not label the Greece report false, fixed, or a confirmed player exploit. No evidence permits a country-specific patch or refund. |
| **PG-09 / P1 — implemented G5** | `MoveResult.decision_failures` holds typed private outcomes independently of historical public `failed_decisions`. Selection alerts distinguish requirements/resources/configuration. The Telegram adapter sends localized post-commit feedback to current registered controllers, checking canonical ownership and active DB identity before delivery. S0, strict nonfinancial settlement and pending deferred responses remain distinct. | Q3 Option A approved and implemented. Exact EN/UK public-message/recipient snapshots from `da1a5f3` cover success, local/foreign/payment/branch/approval/target/scheduling failure, unselected countries and pending Resolutions. See TESTING for full validation and transport limitations. G5 review is separate; G6a and G6b were subsequently separately authorized and implemented. |
| **PG-10 / P0 correctness — implemented G4b** | `bot/domain/moves.py` plans all ordinary prerequisites from S0 after repair, then settles in existing order. Explicit `bot/domain/effect_policy.py` authorizes only immediate Decision money debt, including selection/status and branch preview. `tests/test_frozen_decision_debt.py` covers the approved matrix, signed facts, downstream strictness and transaction/persistence boundaries. | Independent review required before any further phase. Existing WT/true-clamp/mandatory floors and financial caps/reconciliation are deliberately unchanged compatibility limits; nonfinancial contention retains atomic non-consumption. G5 feedback is implemented separately; possible future Admin diagnostic alerts remain unimplemented. See the [implemented contract](POSTGAME_G4A_DEBT_DESIGN.md). |

## Item-by-item assessment: older UX and engineering backlog

The [UX status index](UX_BACKLOG.md) now records implementation of all thirteen
items through G19. These rows retain original evidence where useful and summarize
completed scope; they do not form a second implementation queue.

| Item / priority | Implementation, original evidence and coverage | Boundary / separately scoped remainder |
| --- | --- | --- |
| **UX-01 / P2 — implemented G18** | Admin and SysAdmin purpose groups preserve direct routes; SysAdmin retains the prominent Awaiting Decisions entry. The selected-country hub shows country information/current controllers and opens existing management forms. Add/Replace has explicit before/after, gained/retained/removed previews and separate confirmation. | Session actor/DB/mode/generation and live record checks reject stale selections. Reviewed assignment and hub controller removal compare ownership and authority inside the local transaction. Existing country-table pagination and ownership semantics remain. [Validation](TESTING.md#operator-menus-and-country-management-g18). G18b was separately implemented below. |
| **UX-02 / P2 — implemented (G12)** | Country count/link, filtered inbox pagination, detail/Help/target selection and Back preserve the originating country/page with session-only callbacks and live ownership/database checks. `tests/test_pending_country_context.py` covers EN/UK and stale controls. Global/SysAdmin inbox and one-responder versus trade-signature semantics are preserved. | G12 validation is recorded in TESTING. Stop for independent review; no extra responders or recipients. |
| **UX-03 / P2 — implemented (G16a/G16b)** | Structured parser/renderer exists (`bot/telegram/admin_primitives.py:18`, `:169`); G16a now adds the shared guided all/any/not editor. Optional Decision-field editor already exists (`bot/telegram/admin_decision_editor.py:24`; `tests/test_control_decision_edit_menu.py:62`, `:90`). Bound-effect pickers exist (`bot/telegram/admin_decision_bound_effects.py:36`); branch option editing/conditions already exist (`bot/telegram/admin_decision_branches.py:50`). | G16a and separately authorized G16b implemented: shared guided conditions, ordered typed effects and missing option controls. Preserve advanced parsers; do not redo the optional-field overview. |
| **UX-04 / P2 — implemented G17** | `bot/telegram/trigger_source_editor.py` adds guided non-Decision source/counter fields, current selectors and read-only counting/eligibility/progress/cutover previews. Advanced JSON and Decision selection remain. | Source changes use existing prospective cutover semantics; unchanged sources retain progress and all accepted occurrences/receipts/history remain immutable. [Validation](TESTING.md#guided-trigger-source-and-counter-editor-g17). G17b was separately implemented below. |
| **UX-05 / P2 — implemented G17b** | Shared bilingual role-label forms, localized cardinality/self/distinct examples and read-only bound-effect previews in Decision/Trigger authoring and player target views. Q14 Option B authorizes optional `labels` metadata keyed by unchanged binding IDs. | Legacy slots load unchanged; missing translations have friendly fallbacks. Existing request/occurrence/history snapshots remain immutable. [Validation](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b). G18 is separately authorized below. |
| **UX-06 / P2 — implemented (G14)** | Distinct adjustment parsers and EN/UK contextual Help retain integer tolerance, delta direction, bulk conditions and exempt exact sets. Single-country results show actual requested/applied changes; bulk previews include affected/skipped countries, pools, bounds and collateral reconciliation. `tests/test_resource_adjustment_preview.py` covers binding, failures and isolation. | G14 validation is recorded in TESTING. Bulk requires explicit token-bound Confirm/Cancel; single-country changes remain immediate (approved Q13 Option B). G15a is separately authorized below. |
| **UX-07 / P2 — implemented G7 / G15b** | G7 / PG-03 explains effective caps, origins and regular headroom from current state with shared enforcement arithmetic. G15b now explains contributor products and inactive reasons through authoritative resolution. | Private EN/UK views preserve foreign predicate privacy; see G15b below. Current cap headroom remains separate from G8’s purchase assessment after payment. |
| **UX-08 / P2 — implemented (G15a)** | Inclusive bounded schedule samples, current matched targets and direct snapshot outcomes reuse authoritative evaluators and effect calculations. EN/UK previews paginate and Help resumes the named field/draft. | [G15a validation](TESTING.md#schedule-and-conditional-previews-g15a); `tests/test_campaign_previews.py`. No execution, writes, facts, Trigger occurrences, receipt consumption or notifications; no foreign predicate operand values. |
| **UX-09 / P2 — implemented in G13** | The Spirit editor labels current saved activation/revision, differing unsaved fields, Save contents and immediate activation. State changes retain draft fields; stale editors retain their revision. | [G13 validation](TESTING.md#national-spirit-saved-and-draft-state-g13); existing service transactions and gameplay are unchanged. |
| **UX-10 / P2 — implemented (G16c)** | Existing Help routes now open bounded contextual topics; complete text/JSON examples use their actual parsers. Input and guided forms keep their editing context. | G5 covers action failures; G16c adds localized authoring summaries, tokenized Help navigation and exact returns. See [G16c validation](TESTING.md#contextual-admin-help-and-validation-g16c). |
| **UX-11 / P2 — implemented (G11b)** | Country active opponents and My Wars retain their existing history. Main-menu World Overview combines current definitions, receipt history, ongoing pricing and independent World War (`bot/telegram/world_overview.py`; `tests/test_world_overview.py`). | G10 supplies affected-player WT explanations (PG-02). G11b reuses My Wars/country selection without combat adjudication or player Fire once controls. Independent review next. |
| **UX-12 / P2 — implemented G18b** | Guided Deal fields/bundles and reviewed Save, Trade draft amount replacement/removal, scaled quantity samples and remaining bundle allowance are implemented. | [G18b validation](TESTING.md#guided-deal-and-trade-authoring-g18b); `tests/test_guided_deal_trade.py`. Foreign balances remain private; sent Trade lifecycle stays unchanged. |
| **UX-13 / P2 — implemented G19** | Literal default/override templates, placeholder guidance and clearly synthetic safe EN/UK examples are implemented. Visible diagnostic naming consistently uses Test Performance / Перевірка продуктивності. | [G19 validation](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19); `tests/test_text_previews.py`, `tests/test_sysadmin_self_test.py`. Stored keys/overrides, routes, lifecycle and timing detail remain. |
| **ENG-01 / P2 — unverified cause** | Runtime update lock serializes entire handlers (`bot/runtime_database.py:199–213`); compute/save inside an async handler can delay other updates, but this is a hypothesis, not measured root cause. Remote upload already has a worker (`bot/persistence.py:42`); diagnostic already runs off-thread (`bot/telegram/sysadmin_self_test.py:197`). `tests/test_sysadmin_self_test.py:306`, `:379` protect responsiveness/worker lifetime. | G3 delivered synthetic measurements and the intake workflow; further investigation requires separate scope before any narrow optimization. Do not move DB work outside serialization, add speculative caching, or confuse a Telegram network timeout with CPU starvation. |
| **ENG-02 / P3 — partial, historical candidates** | Read the complete historical audit/CSV; static recheck found **343 rows, four nonexistent module paths and one missing function in surviving modules**. Current replacements include `tests/test_action_delivery.py`, `tests/test_country_pagination.py`, `tests/test_database_upload.py`, `tests/test_player_snapshots.py`; current [TEST_SUITE](TEST_SUITE.md) records completed consolidation. | G21, optional: rebase a small candidate group against current tests, prove assertion parity and measure runtime. Old 2,736-case estimates and the original audit's 3,144-case collection are historical; re-collect before any separately authorized maintenance. No mass deletion or blanket cleanup. |
| **DOC-01 / P2 — documentation reconciled G20** | Current branch/status navigation, completed UX phases, historical process labels and operator/release boundaries are reconciled locally. | G20 stops for independent review. Issues #222/#223 remain untouched; closure or supersession requires separate explicit approval. Historical merges do not prove current `main` inclusion or deployment. |
| **DOC-02 / P2 — delivered G3** | [Canonical sanitized intake](POSTGAME_G3_FINDINGS.md#incident-capture-checklist-canonical-sanitized-intake) supplies capture SHA/mode/timezone/source IDs, fact correlation, truncation caveats and safe optional application logs. | Documented workflow, not runtime instrumentation or recovered incident evidence. Never commit raw snapshots, chat/user payloads, passwords or tokens. |

## PG-08: purchase investigation and limits of the conclusion

This section preserves the original pre-G1/pre-G3b probes and source descriptions.
G1 fixed the cap bypass and G3b implemented approved generic price hardening;
see [G3 findings](POSTGAME_G3_FINDINGS.md). The historical Greece cause remains
unverified.

### Path and existing defenses

The private-chat dispatcher calls the active database workflow. Country callbacks
resolve actor/chat/message-bound tokens and live ownership
(`bot/telegram/player_country_context.py:46`; `bot/telegram/country.py:532`).
Runtime switching uses a shared lock, clears sessions and increments generation
(`bot/runtime_database.py:168`, `:199`). The UI cost calls the same pure
`purchase_cost` function as the service (`bot/telegram/country.py:509`).
The handler permits only the three known building keys
(`bot/telegram/country.py:716`); the callback does not supply an executable price.

`_handle_country_purchase` computes a preliminary display cost, then delegates
to `purchase_building_for_player` and renders **the returned cost**
(`bot/telegram/country.py:755–784`). The service rechecks actor, quantity,
disabled resource, effective modifiers, WT surcharge, money and applicable
country caps inside `Database.commit`. Money debit, infrastructure credit,
resource facts and construction fact are part of that same commit. The database
uses an `RLock`, clones state, saves locally and restores memory on write failure
(`bot/database.py:140`, `:257–315`). Repeating an authorized purchase is allowed;
each success pays again. It is not a once-per-callback purchase contract.

No Greece-specific branch was found in this execution path. The tracked defaults
are military-factory base price 250 and global multiplier 1.0. Runtime definitions
can differ from configuration; these defaults cannot prove deployed Greece costs.
Deals, Decision awards and WT awards can also increase infrastructure, but they
have separate source identities; an award is not proof of a construction debit
failure. In particular the historical WT-100 rule grants a military factory.

### Synthetic probes executed

An external temporary Python harness ran the current services/domain functions
against independent `TemporaryDirectory` databases with `remote_mirror=None`.
It emitted **20 passing probe summaries** (one nonfinite summary covers two
values). These are observed current behavior, not committed new regression tests.
The setup recipes below are sufficient to port the probes into focused tests in
an authorized implementation phase.

| Setup / action | Observed result |
| --- | --- |
| A owns 350 money; buy military factory at WT 0, base 250, factors 1; buy again | First costs 250, leaves 100 and one factory; second is `insufficient`. |
| Same at WT 68, default threshold definitions; set starting money to 350 **after** establishing WT | First costs 300, leaves 50; second is `insufficient`. Threshold setup losses are not confused with purchase cost. |
| A has exactly 300 at WT 68; two threads start purchases at a barrier | One success, one insufficient; exactly one factory, no overspend. |
| A has 600 at WT 68; repeat the same purchase twice | Two successes, total debit 600; no free replay. |
| Calculate UI cost at WT 0, change WT to 68, restore 350 starting funds, execute purchase | Display was 250; service charges current 300. A stale screen does not freeze a cheaper price. |
| Inject `_write` raising `OSError` during paid purchase | Error propagates; both in-memory snapshot and original JSON bytes unchanged. |
| A has 0 money at WT 0; base 0 or −250, other factors 1 | Success costs 0. |
| Same normal base 250; global factor 0 or −1 | Success costs 0. |
| Same normal base/global factor; static country cost factor 0 or −1 | Success costs 0. |
| Positive global factor `1e-200` × positive static factor `1e-200` | Float product underflows to zero; success costs 0. A finite-positive input validator alone is insufficient. |
| Positive global factor `1e-6`, base 250 | Cost rounds up to 1. |
| Global factor NaN / infinity | Value/overflow error propagates; state unchanged. This is an error-quality concern, not observed free success. |
| Global cap `military_factories.max=0`, no country override; normal paid purchase | Success creates 1 factory: separate cap-enforcement gap (G1). |

Existing routed tests additionally exercise conditional price changes, current
WT keyboard/charge agreement, lost ownership and stale country flows. Core covers
Normal/Testing/Showcase switch isolation. The harness does **not** prove delivery
behavior for a real duplicated Telegram update or every possible price/Trigger
composition. Promote its critical cases to permanent tests in G1/G3b.

**Conclusion:** the secondary evidence reports 97 paid construction groups and a
later Greece purchase charged 300, followed by insufficient-fund attempts. The
current ordinary paid path survives the tested race/stale/replay hypotheses.
The configurable zero-price behavior is real, but there is no evidence connecting
any such setting to Greece. The supplied snapshot appears earlier than late audit
actions, and neither contains application exceptions. Historical root cause stays
unverified. If the operator has another specific success, request its UTC time,
move, mode/deployed SHA, building, before/after amounts, source/cause IDs and
redacted callback/application error excerpt. An unavailable log does not justify
holding unrelated verified fixes.

## PG-10: implemented frozen eligibility and immediate financial debt

The operator rejected the earlier no-negative-finances / whole-move conflict hold.
The accepted design and separately authorized G4b implementation are documented
in [POSTGAME_G4A_DEBT_DESIGN](POSTGAME_G4A_DEBT_DESIGN.md). All immediate validation
boundaries now use an explicit money-only policy, and ordinary prerequisites use
a common S0. Permanent tests cover the design matrix and preserved strict paths.

### Reproduction and retained historical reasoning

With no production, WT 0, move 1 and B.money=100, A deducts 100 from B while
B's condition-only Decision requires `money >= 100` and grants one steel.
Before G4b, `resolve_move` consumed only A in AB order and both in BA order.
An earlier grant could also make a previously false condition pass.
The shared S0 gate fixes both directions, including global/Spirit/history gates.

The previous proposal considered rejecting the entire move when all eligible
payments could not settle without negative balances. Its rationale was that a
snapshot alone leaves the effect engine's affordability rejection intact; merely
ignoring that rejection or flooring a payment could grant an unpaid benefit.
A conservative footprint/conflict detector was proposed to avoid arbitrary winners,
but could also hold valid overlapping operations. **That recommendation was not
accepted and is superseded for financial competition.** It is retained here only
to explain the former plan; it is not G4b acceptance or permission to implement a
conflict hold. A missing operator reply never approved it.

### Current contract

1. Freeze one complete S0 inside Next Move immediately before consumption, after
   existing repair/authority/expected-move checks. Evaluate all selected ordinary
   local, foreign, global, structured, Spirit/history prerequisites, enabled status,
   uses and relevant approval partitioning before any Decision changes state.
2. Keep eligibility separate from ordered settlement. An eligible immediate
   Decision applies its full money deductions, even below zero; actual incoming
   money adds normally without changing S0 eligibility. Debt may persist across
   moves and production offsets it arithmetically. No free/partial payments,
   arbitrary winner, automatic forgiveness or requirement for a zero net balance.
3. Keep the policy explicit and scoped to immediate Decision money operations,
   including projection, player selection/status and branch preview as well as
   actual execution. No global negative-resource bypass. Other resources/pools,
   exact assignments, explicit clamps, mandatory losses and cap boundaries retain
   their constraints. D1/D2 expressly retain existing negative-input WT/clamp and
   configured-minimum behavior, including existing cap attribution limitations.
4. Preserve existing within-Decision and country settlement order. Eligibility and
   additive money accounting are invariant; exact sets/clamps and other
   noncommuting operations can produce different balances. Do not invent universal
   commutativity or move infrastructure effects after production.
5. Keep the current atomic move transaction, stable uses/facts/receipts, one
   post-Decision production snapshot and existing scheduled/opening/Trigger/cap
   boundaries. Deferred Resolutions/approvals revalidate live and remain strict;
   trades, construction, Deals, Trigger rewards and schedules gain no overdraft.

The operator resolved D1–D4 in the G4b task: retain existing WT/true-clamp/
mandatory-loss and financial-cap implementations; explicit false immediate money
deductions apply in full; nonfinancial contention keeps atomic failure/non-consumption.
Debt can therefore still be raised by explicit floors/minima. Deferred positive
money rewards can fail while the balance remains negative. Admins manage debt
through existing tools; possible Admin-only diagnostic alerts remain future UX.
No notifications, migration or unrelated backlog work is included.

## Notification design shared by PG-02 and PG-05

Reuse committed event facts, immutable source definitions/occurrences and current
recipient checks. A notification is a report of an applied effect, not an engine
effect or Trigger. Capture the final committed fact range, after cap reconciliation
and chained dispatch, for **all mutation entrypoints**, not just Next Move:
admin WT edits/manual Fire once, Decisions, terminal responses, Spirit state
changes, purchases/trades that trigger counters, and opening/delayed/recurring
dispatch. Determine affected countries from actual resource facts, not only the
acting country. Join Spirit attribution only through a real source relationship;
use a safe generic label if a private predicate/source must stay hidden.

Propose a small versioned notification record/cursor with stable event/group,
recipient and database-instance identity, created transactionally with the
committed event boundary. Preserve unknown fields/legacy JSON/reload. Coalesce
source/country/resource/move without merging unrelated causes or dropping
opposing deltas. Resolve current legitimate controllers and language again before
delivery. Worker sends outside the runtime update lock with generation/DB checks;
it must not send a Normal receipt while Testing/Showcase is active. Start a
prospective cutover; loading/importing an old database must neither emit old
messages nor replay effects. Recovery/export/reset needs an explicit record
policy. Existing public Decision outcomes and responder prompts retain their
current recipients and do not get duplicated by the private channel.

**Approved Q4 Option B:** local JSON and Telegram `send_message` cannot commit
atomically. Persist intent with gameplay and automatically retry unacknowledged
sends, including timeouts, ambiguous outcomes and abandoned claims after restart;
possible duplicate messages are accepted. Durably confirmed delivery is not
retried automatically. Delivery retries never reapply gameplay effects, and WT
receipts are not delivery acknowledgements. Prospective cutover/no historical
backfill is approved. The [G9 design](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md)
specifies the outer transaction boundary, versioned records, retry/lease state
machine, live authorization, runtime drain fences and import/recovery limitations.
This is at-least-once delivery policy, never an exactly-once transport promise.

## Product decisions and risks

| Decision | Concrete choice needing operator input | Blocks |
| --- | --- | --- |
| **Q1: intentional free construction — approved Option B** | Explicit zero base prices or applicable construction multipliers support free purchases. Reject negative, malformed and nonfinite inputs and nonfinite compositions without mutation or repair. Positive results cost at least 1, including underflow; preserve WT-before-multiplier order and ordinary rounding. Cost-specific conditional/Spirit factors permit zero; other modifier capabilities retain their positive-only contract. | G3b only; not G1 or the conclusion about Greece. |
| **Q2: simultaneous funding conflicts — implemented G4b** | Common S0 ordinary eligibility plus full immediate Decision money payments/debt, selection/preview parity and signed facts. D1/D2 retain existing WT/clamp/cap behavior and attribution limitations; D3 permits explicit false money deductions into debt; D4 preserves atomic nonfinancial failures. Deferred execution stays strict. | G4a accepted; separately authorized G4b implemented on this branch. Stop for independent review. No G5/merge/deployment authorization follows. |
| **Q3: Decision failure audience — approved Option A, implemented G5** | Safe actionable feedback goes privately to affected countries' current registered controllers. Historical public summaries retain exact content, ordering and recipients, including generic foreign/payment failure wording and local silence. | G5 validated with private delivery/privacy and pre-G5 public snapshots; independent review remains. No persistent notification machinery or new Admin alerts. |
| **Q4: ambiguous notification delivery — approved Option B** | Automatically retry unacknowledged/ambiguous sends, including restart recovery; possible duplicate messages are accepted. Persist intent atomically with gameplay, never reapply effects, and use explicit prospective cutover with no historical backfill. | [G9 accepted design](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md); G10a capture and G10b1 transport persistence are implemented, G10b2 delivery/runtime fencing is implemented, pending independent review before separately authorized G11. |
| **Q5: historical issue housekeeping** | Whether to mark #222/#223 superseded or close them; approve exact edits separately. | Issue mutations only; local G20 documentation need not wait. |
| **Q6: sent peace Reject/Withdraw — approved Option B** | One authorized receiving-country controller may terminally Reject a sent peace offer; one authorized proposing-country controller may terminally Withdraw it. The first committed terminal action wins against competing signatures, rejection, withdrawal and expiry. Existing signature retraction and unsent draft cancellation remain G6a behavior. | G6b is separately authorized and implemented on this branch; PG-01 implementation is complete, with independent review remaining. |

The original Greece callback/application exception evidence and actual timeout
logs are **missing evidence**, not a product preference. G3 can progress with
synthetic measurements while recording that limit. Friendly target-role metadata
and an eventual menu arrangement can be resolved as ordinary reversible UI
choices if no schema/permission contract changes.

Material risks across phases: alert/context secret leakage; foreign balance
inference from availability/failure/preview; stale ownership or DB-mode delivery;
double grants from notification/reload work; strict costs becoming clamped;
cap-exempt strength accidentally paying regular-only costs; changing accepted
resolution snapshots/definition IDs; and long message/callback overflow. Existing
core tests are guardrails, not evidence that missing behavior is implemented.

## Bounded `/goal` sequence

These retain original scopes and acceptance contracts; delivered status is in the
current table above. G1–G19 are delivered on the branch. Imperative examples and
per-phase review stops below are historical scope records, not instructions to
repeat a phase or proof of independent review. G21 remains optional and unauthorized.

Priority is a dependency order, not permission to start the next phase. Each
code phase ends with reviewed diff, focused tests, the appropriate broader
hermetic suite and a small coherent commit. No phase includes merge, deployment,
production import/reset, issue edits, a new game bootstrap or campaign automation.
Any new schema needs reload/compatibility/failure proof. UI work always includes
EN/UK, per-player defaults/overrides, Back/Cancel, live authority/stale revision,
private/public recipient checks and 4096/200/64 Telegram limits. These shared
acceptance requirements apply to every phase below.

### G1 — Building cap enforcement (P0, implemented)

`/goal`: Make building purchases honor effective global and country limits in
the existing atomic CountryService transaction even when country overrides are
empty. No pricing, unrelated cap timing or country-rule changes.

Acceptance: a global max=0 blocks purchase with unchanged money/infrastructure,
facts and disk; below-bound success; override precedence, min/max plus ratio
bounds, disabled resource and unaffordable cases; quantity and concurrent
purchases; failed save and reload. Extend
`tests/test_country_resource_caps.py:321`, application/event-fact tests; run Core.
Risk: globally enforcing unrelated resources could introduce legacy haircuts;
keep the purchase validation narrow and preserve existing cap reconciliation.

### G2 — Sanitized actionable errors (P1, implemented)

`/goal`: Refine only error presentation/classification for PG-06/07. Preserve full
stack structure in controlled logs, with redacted sensitive values; bounded app
frames and tail for business/programming exceptions; concise sanitized context
without traceback for recognized Telegram transport timeouts/network failures.

Acceptance: long/short/chained exceptions, deep framework stack, exception tail,
token-bearing URL, password input, callback/keyboard redaction, both languages,
200/4096 limits as applicable, suppression/recovery on alert-send failure and
explicit `context.error` logging outside `except`. Inject `TimedOut`, other
network failures, `RetryAfter`, genuine `ValueError` and benign not-modified.
Extend `tests/test_main_helpers.py`, delivery and log tests; run Core. Risk:
overbroad classification hides real failures; do not auto-retry mutations.

### G3 / G3b — Incident evidence and approved price hardening (delivered)

**G3 (P0 investigation / P2 measurement, read-only)**: Canonical sanitized intake
for PG-08, PG-07, ENG-01 and DOC-02. Correlate optional supplied source/cause IDs,
timestamps, SHA and mode; profile a synthetic representative slow handler at
lock wait, compute, commit/save, send and network boundaries. Acceptance: repeatable
commands, observed timings and uncertainty; no raw data in Git and no claimed
production reproduction. Compare existing isolated diagnostic worker and remote
worker before proposing changes. No speculative performance implementation.

**G3b (P0 before next game, code only after Q1)**: Guard the proven price-input /
float-underflow paths according to approved free-cost policy. Preserve positive
round-up and WT-before-multiplier calculation. Acceptance: seven zero-path probes,
tiny positive, NaN/inf, live conditional/Spirit factors, reload/legacy rejection,
no debit/credit/facts on failure, and UI/executed cost agreement. Extend economy,
config, modifier, WT and purchase tests; run Core and full suite for validation
changes. Risk: breaking legitimate free definitions; no live migration or guessed
Greece repair.

### G4a / G4b — Common Decision boundary (P0)

**G4a (read-only design, documentation deliverable)**: Document the approved Q2
financial-debt contract and every execution boundary in
[POSTGAME_G4A_DEBT_DESIGN](POSTGAME_G4A_DEBT_DESIGN.md), with worked AB/BA states,
actual baseline reproductions, persistence/Admin compatibility, required G4b files
and tests, and exact material edge questions. Update this plan/backlog, validate,
commit/push on `post-2026-1910-refinement`, then stop for independent review.

**G4b (implemented under its separate task; independent review pending)**:
Common S0 prerequisites, explicit immediate money-debt execution policy, full
ordered payments/facts, selection/branch-preview parity and unchanged post-Decision
production are implemented. Nonfinancial and deferred settlement stays strict.
Existing WT/clamp/cap floors and reconciliation are documented compatibility
limits under D1/D2; no correction mechanics or alerts are added. The permanent
matrix and focused/full validation are recorded in the
[G4b contract](POSTGAME_G4A_DEBT_DESIGN.md) and [TESTING](TESTING.md).
Stop after G4b. G5, merge and deployment require separate authorization.

### G5 — Decision rejection feedback (implemented; independent review next)

Q3 Option A is approved and implemented. Private `DecisionFailure` values carry
only reason, number and safely resolvable current name. The resolver records the
actual S0/settlement/configuration/scheduling outcome without changing the public
`failed_decisions` collection or rechecking conditions after production. Typed
resource errors distinguish strict shortfalls from invalid negative assignments;
the existing Boolean projection API and rejection behavior remain compatible.

Selection feedback preserves three-valued foreign eligibility, callback routes,
pagination, Help/Back and open-move replacement/clearing. After successful durable
Next Move, current canonical registered controllers receive EN/UK feedback with
country, Decision identity where available, processed move and a next-move action.
Configuration/scheduling failures suggest contacting an Admin. Names are escaped,
long messages paginated, and ownership and active DB generation checked before
each page. Delivery failures do not undo moves or block other controllers or
pending Resolution notices. No unselected-country or consumed/pending-approval
failure notice is emitted. Existing number-based current-definition behavior is
unchanged; no selection/schema migration was added.

`tests/test_decision_failure_feedback.py` covers classification, S0, financial
debt, strict payments, private ownership/language/mode/escaping/length/failure
boundaries and deferred retries. `tests/test_decision_failure_public_compatibility.py`
compares 20 exact public outputs/recipient sets against starting HEAD `da1a5f3`.
See [TESTING](TESTING.md#private-decision-failure-feedback-g5) for executed gates.

Deduplication is within one country/move delivery operation, including multiple
controllers/countries. Transport timeouts or process crashes still prevent an
exactly-once guarantee. No persistent records, worker, retry/startup replay or new
Admin notification exists. **Possible future Admin-only diagnostics for unusual
nonfinancial conflicts remain a separate improvement.** G5 stopped for independent
review; G6a and G6b were subsequently separately authorized. Later phases retain
separate authorization and review gates.

### G6a — White peace (P1, implemented)

Implemented: admit explicit `{}`/`{}` only for exact `peace` in UI, creation,
domain and committed-ledger validation. Reject missing Peace offers and non-object
offers on read; identity-only legacy non-Peace reads and resource-only domain callers
retain their non-completable empty defaults. Legacy provenance and standard-only
migration remain conservative.
Preserve current active-war and no-active-war completion, electorate and trade
access. Keep transfer loops empty and skip exchange-related cap enforcement when
no resources are exchanged, so an empty offer cannot shave unrelated balances.
Configured completion effects still use their own existing cap boundaries.

Acceptance: send/sign/revoke/draft-cancel/expire under existing workflow,
multi-controller/dual-country signer, lost ownership/access, duplicate/stale
callbacks, restart and expired timer, exactly one ledger/war ending, no fabricated
resource-change fact. A deliberately configured completion Trigger may still run
once with its own source; no unrequested new reward. Standard/silent empty offers
still fail. Extend trade creation/domain/multi-country/startup/notification tests;
run Core. Risk: widening all empty trades or losing completion-source semantics.

### G6b — Terminal Peace offers (P1, implemented; Q6 Option B)

Implemented terminal Reject by one authorized receiving-country controller and Withdraw
by one authorized proposing-country controller. The first committed terminal
action wins against signatures/rejection/withdrawal/expiry. Require live party authorization,
durable terminal identity and localized notification updates. Acceptance: decline/
cancel races with final signature and expiry, multi-controller/dual-country actor,
restart/replay, no completed-trade or war-ended fact on rejection, atomic failure,
stale callback and mode isolation. Run trade/ownership/startup/delivery tests and
Core. Risk: one actor terminating an offer without the approved party authority.
PG-01 is not fully accepted merely because the G6a zero-offer path passes.
G6a is preserved; G6b completes PG-01 implementation. Stop for independent review;
do not begin later phases, merge, deploy or change live data.

### G7 — Player effective limits (P1, implemented; PG-03 + cap part of UX-07)

Implemented a dynamic private My Country section through the existing
`show_country_view` / `describe_country` and pagination/session architecture.
The read-only assessment shares cap ordering/calculation with enforcement and
preserves saved balances, facts and exempt pools. It explains fixed/ratio bounds,
matching overrides/inheritance, effective floor/ceiling, regular headroom, separate
exempt/total strength, disabled resources, outside-bound saved values and existing
Admin editability. Earlier base clamping is projected only in private copies and
explained explicitly. No purchasing, enforcement, definitions or persistence change.

[Validation and synthetic EN/UK output](TESTING.md#effective-resource-limits-g7)
cover the acceptance matrix and all required gates. All 391 callback expressions
are unchanged from starting HEAD; the known inventory test still expects 385.
PG-03 and UX-07's cap portion are implemented; G15b adds modifier explanations
below; separately authorized G8 purchase explanations are recorded below.

### G8 — Purchase availability explanations (P1, implemented; PG-04)

Implemented from `1019263` on 2026-10-22. `assess_building_purchase` shares existing
pricing and selected-resource cap calculations with execution. My Country lists
all three building types with current price and an available/disabled/unpriced/
unaffordable/capped reason; only available types have Buy buttons. Valid zero
construction stays legal. Effective cap/headroom uses the staged money deduction
and building addition; G7’s current limits remain unchanged. WT surcharge appears
separately from base/final price and from one-time resource consequences.

Ownership remains first inside the transaction; quantity/country, disabled,
price, funds and output-cap checks keep their original order. Existing callbacks,
mode/session boundaries, successful facts/counter receipts, Deals and navigation
remain. Rejections write nothing. Previews disclose no foreign balances/predicate
values, reserve nothing and do not adjudicate manual restrictions.

[Validation and actual synthetic EN/UK output](TESTING.md#building-purchase-availability-g8)
cover prices, all factors, explicit free/tiny/invalid/overflow cases, caps after
payment, rejection precedence, live changes, concurrency, reload, atomic failure,
privacy and Telegram limits. A deterministic comparison of 1,500 synthetic cases
matched complete service results and states against starting HEAD. Focused/Core
pass; full suite has only the known unchanged callback inventory failure. All 391
callback expressions are identical to starting HEAD. Stop after G8 for independent
review; the separately authorized G9 design is recorded below.

### G9 — Private delivery contract (P1, documentation/design complete)

`/goal`: Specify the small durable notification envelope/cutover and delivery
policy described above, covering every mutation ingress and existing broadcasts.
Acceptance: example facts with floors/caps and chained sources; recipient/restart/
ambiguous-send state machine; backward-compatible schema/reset/import/mode plan;
no side effects from loading. No generic notification framework or new engine.
Risk: an outbox designed only around Next Move misses counter/WT/admin paths.

Delivered: [G9 technical design](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md),
with verified entrypoint inventory, concrete records/state machine, transaction/
recipient/mode fences, grouping, recovery and future failure-injection matrix.
Q4 Option B and prospective cutover are approved; operational/recipient/recovery
recommendations were identified for review. That documentation-only G9 gate is
complete; the approved G10a split and current implementation are recorded below.
G9 itself introduced no outbox, worker or authorization for deployment.

### G10 — WT applied-delta notices (P1, code; depends on G9)

**Bounded split:** G10a durable WT capture and G10b1 transport persistence are
implemented; G10b2 delivery/runtime fencing is now implemented under its separate authorization, pending independent review. G10a includes versioned
schema/validation, explicit maintenance cutover,
outer transaction projection, frozen recipients and archive/disable imports.
See [G10a contract](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) and
[validation](TESTING.md#durable-wt-capture-g10a).
[G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) supplies durable states,
claims/acknowledgements and recovery CAS. [G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md)
implements sender/scheduling, exclusive local process ownership and runtime fences,
with hermetic validation and synthetic workload measurements. This is feature-branch
implementation, not production activation. Stop for independent review before G11.

`/goal`: Implement the approved prospective delivery mechanism for WT thresholds
first. Include threshold/move/source, actual applied changes, live surcharge and
explicit independent World War meaning; batch per affected controller safely.

Acceptance: several thresholds in one move, floor −30 versus requested −100,
ratio/fixed cap reconciliation, automatic/manual firing, falling/rising WT,
reload/retry/concurrent fire and send timeout/crash under Q4, lost/new controller,
mode switch and i18n limits. Extend WT/fact/persistence/runtime tests and fake
delivery tests; run full suite for the new persisted delivery data. Risk: duplicate
effects, historical backfill, or recording delivery before local gameplay success.

### G11-Pa — Durable ordinary production capture (P1, implemented; review next)

Ordinary Factory money income notifications were missing; Military Factory division
and Shipyard ship production had the same gap. `perform_next_move` logged balance
changes but broadcast Decisions, wars and trades, without a private production
summary. [G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) now captures one immutable
summary per affected country/move from final committed `production` resource facts.
It preserves requested versus actual cap-adjusted amounts and frozen registered
controllers, uses an independent explicit prospective SysAdmin cutover, and shares
the existing atomic save/import/mode boundaries. Zero-applied rows produce no notice.
At the Pa gate, the WT worker excluded production before scheduling, recovery,
cooldowns and metrics. The separately authorized Pb below now enables delivery.

Acceptance: normal/modifier/full-happiness production, disabled/zero buildings,
fixed/ratio/country caps, multiple countries/controllers, rollback, reload, cutover,
concurrent/stale moves and WT coexistence; focused, Core, full hermetic suite,
documentation checks and diff whitespace checks. See
[validation](TESTING.md#durable-production-capture-g11-pa). Stop for independent review.

### G11-Pb — Private production delivery (P1, implemented; review next)

[G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md) now renders EN/UK actual
money/divisions/ships with country/move and explicit requested-versus-applied limit
notes, using existing labels/escaping/pagination. The existing worker admits WT and
production to the same chronological due queue, without family priority, preserving
Q11 defaults, frozen recipients, per-page live ownership and runtime/mode/drain
fences, Q4 B retries and whole-group acknowledgement. No gameplay replay, historical
backfill, live cutover or deployment occurs. Validation covers mixed queues, partial
pages/retries, reload/recovery, language/overrides, authority/mode changes and bounded
mixed workloads. See [results](TESTING.md#private-production-delivery-g11-pb).
Stop after Pb for independent review; do not begin Trigger/Spirit notifications.

#### Resource-change source coverage audit

| Source / evidence | Existing coverage versus genuine gap |
| --- | --- |
| `production`; `bot/domain/moves.py`, `bot/telegram/admin_moves.py` | Genuine missing player notices for all three building yields. G11-Pa captures them and G11-Pb implements private delivery after explicit cutover. Production modifiers are already reflected in the final facts, without invented Spirit attribution. |
| `wt_threshold`; `bot/application/private_notifications.py`, `bot/application/notification_worker.py` | G10 durable capture and private WT delivery after explicit cutover; preserved. |
| `decision_used`; `bot/telegram/admin_moves.py` | Existing public move Decision announcements; no private duplicate of parent effects. Child Trigger grants have separate G11-Sa capture, with delivery through G11-Sb. |
| `resolution`; `bot/telegram/resolutions.py`, `bot/telegram/resolution_notifications.py` | Existing public direct Decision and Decision-sourced Trigger terminal outcomes plus private actionable prompts. G11-Ra captures non-Decision terminal applied resource effects under an independent cutover; G11-Rb adds generic private delivery through the shared worker. A prompt is not a grant notice. |
| `trigger_occurrence`, including Spirit-linked/counter effects; `bot/application/triggers.py` | G11-Sa captures applied direct/delayed/recurring occurrences under its independent prospective `trigger` cutover, with conservative verified own-Spirit attribution. G11-Sb delivers these records; Decision/Resolution facts are excluded. Modifier-only changes are not separate grants. |
| `scheduled_effect`; `bot/domain/campaign_effects.py`, `bot/telegram/admin_moves.py` | Applied scheduled effects have facts but no dedicated player delta notice; genuine future gap, outside G11-Pa/Pb production. |
| `building_purchase`, `deal_purchase`; `bot/application/countries.py`, `bot/telegram/country.py` | Existing purchase responses cover the acting purchase; no unrelated duplicate notice added. Descendant Trigger rewards have separate G11-Sa capture; G11-Sb implements delivery. |
| `completed_trade`; `bot/application/trades.py`, `bot/telegram/trades.py` | Existing status/completion audiences and broadcasts cover trade exchange. Empty peace has no exchange facts; descendant rewards remain separate. |
| `admin_resource`, `admin_extra_resource`; `bot/application/admin_resources.py`, `bot/telegram/admin_countries.py` | Existing direct affected-player adjustment notices; no new duplicate/durable retrofit in this scope. |
| `long_war_penalty`; `bot/domain/wars.py`, `bot/telegram/admin_moves.py` | War status broadcasts exist, but no dedicated applied happiness-loss notice; genuine separately scoped gap. |
| Cap-policy repair, recovery/import/bootstrap | Some adjustments intentionally have no gameplay facts. They must not become inferred rewards/notices from balance differences; no replay/backfill. |

### G11-Sa — Durable Trigger/Spirit effect capture (P1, implemented; review next)

[G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) adds an independent prospective `trigger`
cutover and atomic groups of final applied occurrence facts, split by occurrence,
cause, move and affected country. Exact accepted operation IDs establish provenance;
minimal own-Spirit labels require retained revision evidence. Delayed Decision-sourced
Trigger grants remain distinct from existing public Decision/Resolution outcomes.
Skipped/failed/zero/modifier-only changes produce no resource notice. All existing
recipient, rollback, import/mode and no-backfill guarantees remain.

[G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) now adds EN/UK privacy-safe rendering
and explicitly admits Trigger records through the same worker/CAS/permits. Frozen
Spirit labels require retained evidence and current own-source visibility before
each page. Retry/recovery/ack, controller/mode/drain, pagination and growing-history
regressions protect the shared path. **Stop after G11-Sb for independent review.**
No live activation, deployment or merge is authorized. G11-Ra Resolution capture is
implemented below; scheduled effects and
long-war losses remain separately scoped.

### G11 / G11b — Remaining source notices, then world overview

**G11-Ra (P1, capture implemented)**:
[contract](POSTGAME_G11RA_RESOLUTION_CAPTURE.md). Independent prospective `resolution`
cutover; final nonzero terminal facts; exact accepted stage/option/operation/country
provenance; successful decline bundles; no public Decision-outcome duplication;
independent child Trigger grants; frozen controllers and atomic rollback.
[Validation](TESTING.md#durable-resolution-capture-g11-ra) covers privacy, caps,
opposing deltas, reload/import/modes, existing-family coexistence and the
original worker/CAS/renderer/permit exclusion at the Ra gate. G11-Rb now admits
Resolution delivery while preserving capture content/provenance.

**G11-Rb (P1, implemented)**:
[contract](POSTGAME_G11RB_RESOLUTION_DELIVERY.md). Generic EN/UK Resolution
rendering/pagination and explicit shared worker/CAS/runtime admission preserve
current registered ownership before every page, immutable content, chronological
ordering and shared retries/recovery/whole-group acknowledgements. No private
source names or choices are inferred.
[Validation](TESTING.md#private-resolution-delivery-g11-rb) includes fake transports,
faults/drains/modes, four-family queues and bounded growing accepted/event/attempt
history. G11b is separately authorized and implemented below. Scheduled
effects and long-war losses remain separately scoped; no live activation, issue
#223 edit, deployment or merge.

**G11b (P2, implemented; independent review next)**: Main-menu read-only World
Overview uses current WT definitions, durable receipt move/WT/source/revision and
the purchase pricing helper, with an independent World War flag. Q12 Option B:
registered players need no selected or assigned country for global information.
Configured one-time effects are explicitly current previews, distinct from receipts
and ongoing pricing; no historical country balances or Admin controls are exposed.
My Wars reuses the existing history and country selector with a return to the overview.
[Validation](TESTING.md#player-world-overview-g11b) covers all threshold states,
receipt reload/revisions, custom/additive pricing, independent World War, EN/UK,
long lists, permissions/stale controls and all six mode transitions.
That G11b review gate did not authorize G12; its separately authorized work is
recorded below. No live activation, issue #223 edit, deployment or merge.

### G12 — Country return context (P2, implemented; independent review next)

My Country's pending-choice count and filtered inbox include future requests.
The originating country and country/inbox/detail pages survive pagination,
Help, target selection, proposal edits, responses and Back. Session-only action
tokens reuse country identities with actor/message/chat, active database generation,
registration and live ownership checks; mutations retain service eligibility,
availability and revision checks. A later stage's responding country does not
replace the originating return country. Global/SysAdmin entry and notifications
keep their existing routes, authority and recipients. EN/UK text explains one
eligible response per stage versus trade signatures.

[Validation](TESTING.md#country-return-context-for-pending-choices-g12) covers
multiple countries, stale/forwarded controls, ownership/eligibility changes,
future availability, reload/import and all mode switches. No gameplay, schema,
notification recipient or response-count changes. That G12 review gate did not
authorize G13; the separately authorized implementation follows. No live DB access,
issue #223 edits, activation, deployment or merge.

### G13 — Spirit saved/draft state (P2, implemented; independent review next)

Separately authorized from `f8c3e78` on `post-2026-1910-refinement`. The EN/UK
editor reads saved activation/revision independently of draft fields, marks differing
name/description/manual-action/modifier fields, explains Save and labels immediate
activation controls. Activation feedback explicitly retains draft fields; new Spirit
creation and Back/Cancel/list/panel boundaries are explained. Stale editors display
current saved activation but keep their original revision and write rejection.
The Spirit service, transactions, gameplay, effects and persistence format remain
unchanged. [Acceptance](TESTING.md#national-spirit-saved-and-draft-state-g13)
covers EN/UK, saved/draft independence, Save, navigation, lost Admin, stale revisions,
atomic write failure/retry, reload and all database modes. No live data/Telegram
access, issue #223 edits, production activation, deployment or merge. Stop after
G13 for independent review. That gate did not authorize G14; its separate scope is below.

### G14 — Adjustment guidance and preview (P2, implemented)

Separately authorized on `post-2026-1910-refinement` from
`6ca49b975c2ee22315b956890f188c84e5ba56df`. **Q13 Option B:** only global/bulk
adjustments require confirmation; single-country adjustments remain immediate.
Contextual EN/UK Help uses each actual parser's grammar, including integer-result
tolerance, conditions and cap-exempt exact sets. Single results show requested →
applied deltas, pools and bounds. Bulk previews show all affected/skipped countries,
requested/applied deltas and collateral cap reconciliation, with paginated review
and explicit Confirm/Cancel. The service reuses the existing calculation on a
copy, then fences confirmation against its database, full saved snapshot, current
caps and live Admin authority. The UI also binds inputs, actor and runtime
generation; only the final page offers Confirm. Preview and cancellation do not
write or create facts/rewards. Failed writes and stale state require fresh input;
double confirmation cannot apply twice. Direct deltas remain separate from
existing downstream Trigger rewards and post-commit notifications.

[Acceptance](TESTING.md#resource-adjustment-guidance-and-preview-g14) covers grammar,
rounding, delta/exact-set, regular/exempt pools, single/bulk, caps/floors and collateral
reductions, disabled/extra resources, stale state/authority, atomic failures,
cancellation, reload, concurrency and Normal/Testing/Showcase isolation.
No live data/Telegram access, issue #223 edits, production activation, deployment
or merge. G14 ended at its independent review gate; G15a was separately authorized below.

### G15a / G15b — Schedule and modifier explanation (P2, separate code goals)

**G15a (implemented):** Separately authorized on `post-2026-1910-refinement`
from `a719adc8d264c9423ae22932aa5f0d8c501f3195`. Existing EN/UK draft previews now
show inclusive schedule samples (bounded for no-end schedules), current matching,
disabled/not-due/missing/invalid targets and expected direct results. The shared
schedule, target and condition evaluators determine eligibility. Direct effect
calculations reuse the engine on isolated state with WT cascades disabled, no fact
source and no execution orchestration. Estimates follow configured target order from the current snapshot,
before caps and other move work; they do not predict a complete future move.
Foreign operations remain configured instructions without foreign balances.
Modifier previews show matching and their own configured factor only. Paginated
previews refresh from current state; Help Back/Cancel preserve the named field,
preview page and unsaved draft. Preview Cancel discards the draft as before.

[Acceptance](TESTING.md#schedule-and-conditional-previews-g15a) covers schedule
boundaries, no-end/inactive/missing cases, authoritative eligibility/result parity,
privacy, typed effects, EN/UK, long pages, Help/drafts, authorization and all database
modes. No schema/gameplay changes, live DB/Telegram access, issue #223 edits,
production activation, deployment or merge. G15b has its separate authorization
and validation below.

**G15b (implemented after G7):** Separately authorized from
`da16dc7f78ce9a0753bed51f7baf82fd4d04eb44` on `post-2026-1910-refinement`.
Private My Country and a paginated Admin modifier view explain base, Campaign
Modifier and local Spirit contributions in engine order, authoritative effective
values and generic exclusions. Alias precedence, duplicate-ID handling, strict
purchase factors, free construction and exact underflow follow existing resolvers.
Factory production shows configured and deduplicated production products, with
the core happiness bonus once. Foreign-target names/factors, foreign Spirits,
predicate operands and evaluator errors are not printed. Broken authoritative
resolution is unavailable rather than a partial total. Views refresh from the
saved snapshot and preserve ownership, authorization, navigation and mode fences.
[Acceptance and executed gates](TESTING.md#effective-modifier-breakdown-g15b)
cover arithmetic/display parity, privacy, exclusions, EN/UK/overrides, edits,
reload, country selection, long pages and all three modes. Calculation and
persistence code are unchanged; no gameplay, schema, activation or deployment.
**G15b was the preceding review gate; G16a has separate authorization below.**

### G16a / G16b / G16c — Authoring and Help (P2, separate code goals)

**G16a (implemented):** Separately authorized from
`4ab4d7cd7222e542538c06d13953f903fba20d89` on `post-2026-1910-refinement`.
Shared EN/UK guided all/any/not authoring now extends existing condition prompts,
including Decision branch and Trigger option conditions. Session-only AST drafts
support nested groups, all predicate families, reference identities/bindings,
optional fields, paginated inspection and existing text/`tree:` input. Authoritative
normalization and existing field continuations retain exact Boolean structure,
ordering, limits, global-scope rules and prerequisite/payment partitioning.
Back/Help retain drafts; Cancel drops only this workspace. Parent identity/content,
current saved revisions, authority, tokens and database mode fence stale edits.
No evaluator or foreign private values are used by the guided editor.
[Acceptance and gates](TESTING.md#guided-boolean-condition-authoring-g16a) cover
roundtrips/evaluation parity, all entry points, empty/invalid/limits, EN/UK,
pagination, drafts, revisions, permissions, reload and all database modes.
No domain/schema changes, live DB access, issue #223 edits, activation, deployment
or merge. **G16a ended at its independent review gate; G16b has separate authorization below.**

**G16b (implemented):** Separately authorized from
`5116a3ea0452eb97625db2094af9c5c82bd2eaad` on `post-2026-1910-refinement`.
Shared EN/UK guided ordered typed-effect editing attaches to existing Decision,
branch, approval, delayed-effect, Trigger/action/option and Campaign Effect prompts.
All existing operation families, fixed/runtime-bound references where supported,
policy omission/strict/clamped choices, inspection, edits, reorder and removal use
existing validators and field continuations. Branch labels/effects can be edited
independently; branch/Trigger options can reorder and omit optional conditions.
Existing overview, bound selectors, text/JSON and result/condition controls remain.
Sessions fence parent identity/content, revisions, tokens and database identity;
Save retains existing transactions/CAS. Accepted requests and history stay frozen.
[Acceptance and gates](TESTING.md#guided-typed-effects-and-option-controls-g16b)
cover parity, defaults, drafts, invalid/stale input, EN/UK, pages, reload and modes.
No gameplay/schema change, live DB access, issue #223 edit, activation, deployment
or merge. **G16b ended at its independent review gate; G16c has separate authorization below.**

**G16c (implemented):** Separately authorized from
`88a8f542f91514815801b2f4e49501f61df1d444` on `post-2026-1910-refinement`.
Remaining dense Admin Help is split into contextual EN/UK topics, including
conditions/Boolean examples, typed effects, declared bindings, schedules,
Decision options, Trigger sources/counters and resource operations. Text fields
resume their exact input handler and header; guided forms retain unfinished
fields. Topic/return tokens fence draft identity/content, active input and the
current database snapshot. Saved state changes conservatively require reopening
Help. Oversized overrides paginate within 1,400 UTF-16 units. Safe localized
validation summaries never interpolate rejected values or parser exceptions;
known revision/source-reference failures have public summaries. Existing advanced
parsers, domain validators, permissions, save transactions and schemas remain.
[Acceptance and gates](TESTING.md#contextual-admin-help-and-validation-g16c)
cover every displayed example's target grammar, EN/UK, invalid input, bounded
pages/alerts, exact Help/Back/Close returns, drafts, stale callbacks, authority and
Normal/Testing/Showcase switching/isolation. No live DB/Telegram, issue #223 edit,
activation, deployment or merge. **G16c ended at its independent review gate;
G17 has separate authorization below.**

### G17 / G17b — Trigger sources and target roles (P2, separate code goals)

**G17 (implemented):** Separately authorized from
`15df1f7cbe5c42f117a995ccdbfe5e211ca4520c` on
`post-2026-1910-refinement`. Guided EN/UK forms cover all twelve non-Decision
source kinds, current country/Spirit/resource/pool/WT selectors, requested versus
applied gains, source/type filters, timing, thresholds, repeat policies and
optional opponent/counterparty fields. Advanced JSON and Decision selection remain.
`normalize_source` and existing final service validators own the semantics.

Read-only previews explain source eligibility/counting, current coverage/progress,
prospective cutover and existing consumed identities. Changed counter sources use
the existing fresh-progress cutover at Save; unchanged sources retain progress.
Accepted occurrences, once receipts, pending requests and fact/trade history stay
immutable. Draft, Help/Back/Cancel, current authority/reference/revision checks and
Normal/Testing/Showcase isolation remain. See
[G17 validation](TESTING.md#guided-trigger-source-and-counter-editor-g17).
No schema/gameplay change, historical backfill, live DB access, issue edit,
production activation, deployment or merge. **Stop after G17 for independent
review; do not begin G17b.**

**G17 activation-offset refinement (implemented):** Separately authorized from
`08ef144860b677688c52c6048dc4bd83c6eeecf3`. Guided Spirit timers now accept
`first_move=0` only with `anchor="activation"`, matching the unchanged schema
and activation-move scheduling. Campaign first moves and other numeric fields
remain positive. Localized prompts/errors/Help/previews distinguish the cases;
anchor switches preserve the value and final normalization rejects a campaign
zero until repaired. Routed tests cover offsets 0/1, Help/Back, Apply, advanced
JSON, reload, actual scheduling parity, stale callbacks, EN/UK and all modes.
See [refinement validation](TESTING.md#spirit-activation-offset-zero-g17-refinement).
No domain, schema, counter or historical-receipt change. **Stop for independent
review; do not begin G17b.**

**G17b — implemented on branch**, separately authorized from
`a1e2fbcfd8693dab0429063d6b5879974bb51263` with **Q14 Option B approved**:
Admin-editable persistent optional EN/UK labels are stored inside each slot as
`labels[binding_id][language]`. Stable bindings and execution semantics remain
unchanged. Decision/Trigger forms support independent EN/UK creation, rename and
removal, draft-preserving Help/Back and explicit label-form discard. Friendly
fallbacks, cardinality/distinct/self examples and read-only bound-effect previews
serve Admin selectors and player Decision/Resolution views. Selected optional
positions match the authoritative effect selector; unselected ones explicitly skip.

[Metadata compatibility](DATABASE.md#definitions-identities-and-history) and
[acceptance evidence](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b)
cover old JSON, all modes/languages, stable IDs/reloads, stale/permission checks,
large Unicode labels and unchanged pending/accepted request/occurrence/history
snapshots. No migration/backfill, issue #223 edit, live access, activation,
deployment or merge. **G17b ended at its independent review gate; G18 is separately authorized below.**

### G18 / G18b — Operator menus and Deal editing (P2, separate code goals)

**G18 — implemented on branch**, separately authorized from
`dcee4f35ba81807c7357d4416a9b43c2c7c86f21` on `post-2026-1910-refinement`.
SysAdmin purpose groups cover access/roles, communication/language, database/
configuration and modes/diagnostics, preserving every existing direct action and
the first Awaiting Decisions entry. The Admin country hub shows country information
and zero/one/many current controllers, with direct access to existing inspection,
assignment, controller removal, goal, description, modifier, cap and resource forms.
Existing form Help/Back routes and country-table pagination remain.

Add/Replace now opens a localized before/after preview with explicit gained,
retained and removed countries and a separate Confirm button. Back preserves the
selected country/player; Cancel discards the uncommitted assignment. Unknown manual
IDs and unregistered reservations retain their existing ownership/registration
semantics. Preview pages and country/roster navigation use bounded HTML and short
session tokens. Country/player records, current authority, DB object, runtime
generation and mode fence stale selections; after async name lookup, confirmation
is revalidated and consumed before the authoritative ownership service commits.
Reviewed assignments and hub controller removals compare their expected records
and authority inside the same atomic transaction as the existing canonical
ownership mutation. Save failure leaves state/file bytes unchanged and retains a
reviewable retry. Conservative record changes require reopening a selection.

[Acceptance and executed gates](TESTING.md#operator-menus-and-country-management-g18)
cover EN/UK, zero/one/many countries/controllers, Add/Replace, Help/Back/Cancel,
stale selectors, authority/mode/ownership changes, concurrent confirmations,
reload, persistence failure, Unicode pagination and all three independent modes.
No gameplay/schema/migration or historical-data change, live DB/service access,
issue #223 edit, main change, merge, deployment, activation or production cutover.
**G18 ended at its independent review gate; G18b is separately authorized below.**

**G18b — implemented on branch**, separately authorized from
`464061618f1840ba8080e047425ed02ef1b7fb4a` on `post-2026-1910-refinement`.
Admin Deal fields and bundles now edit independently through localized resource
selectors or the existing advanced grammar, followed by a read-only current/
proposed preview and explicit Save. Stable identities/revisions and the exact
reviewed source are checked within the existing atomic persistence boundary.
Current authority and database/mode/generation fence mutations and stale inputs.

The existing player Trade picker now displays draft amounts and supports positive
replacement or explicit removal from either side. Summaries retain both countries,
type and offers; recipient balances are never read. Type switching and all sent
Trade/signature/terminal/expiry/execution contracts remain. Existing Deal quantity
prompts provide read-only scaled samples, separate regular/exempt totals and
remaining complete-bundle allowance; text still submits the existing purchase.

[Acceptance and executed gates](TESTING.md#guided-deal-and-trade-authoring-g18b)
cover legacy/bundled/exempt definitions, unchanged fields, reload, atomic failure,
revision/authority/stale tokens, privacy, drafts, caps, limits, EN/UK and all modes.
No balancing, schema migration, historical-data modification, live service access,
issue #223 or main edit, activation, deployment or merge. **G18b ended at its
independent review gate; G19 is separately authorized below.**

### G19 — Text previews and diagnostic naming (P2, implemented)

**G19 — implemented on branch**, separately authorized from
`fabba0da1e57baabdbac1f82e949a4de148493f3` on `post-2026-1910-refinement`.
The existing Admin Edit Texts detail/input pages show language/key, literal
default and active override, recognized formatting fields and clearly marked
synthetic examples. Escaped braces and formatting contracts are retained;
malformed or incompatible templates receive safe EN/UK guidance. Existing
stored overrides are neither migrated nor rewritten on read. Add/Edit/Remove,
context resolution and language fallback remain; Help returns to the active
input, and Back/Cancel explicitly discard unsent text. Short session tokens
fence stale selections, override changes, authority, language and database
generation. Atomic save failure retains a safe retry.

SysAdmin diagnostic states consistently use Test Performance /
Перевірка продуктивності. Internal keys/callbacks, isolated worker, timings,
remote-storage exclusion, busy/timeout guard and mode-switch completion retain
the existing implementation. [Executed acceptance](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19)
covers localization/editor/override/diagnostic, mode/authorization, Core and full
hermetic regressions, including the separately reported historical callback
inventory mismatch. No gameplay, schema, migration, live data/service, issue
#223, main, deployment, activation or merge change. **G19 ended at its independent review gate; G20 is separately authorized
for documentation only. G21 remains unauthorized.**

### G20 / G21 — Documentation transition, optional test maintenance

**G20 (P2, docs only; documentation reconciled):** Current branch/process guidance,
README/index/FEATURES/UX navigation, completed phase statuses and release/operator
boundaries are reconciled. Original campaign rules, evidence and baseline data
are preserved. Acceptance: documentation source/link validation, Markdown checks,
phase/status consistency, documentation-only diff and full meaning review. Q5
issue edits remain separate. Stop after G20 for independent review; do not begin
G21 or another phase. No merge, deployment, activation, migration or live cutover
is authorized.

**G21 (P3, optional separate test-only goal):** Refresh one bounded refactor family
against actual collected nodes, retained functional assertions and measured
fixture costs. Acceptance: old→new behavior ledger, no missing permission/reload/
atomicity/concurrency coverage, test-mode union checker and full suite. Risk:
following stale CSV paths/estimates or deleting country-named generic regressions.

## Explicitly excluded scheduling

Backlog D's five parked categories remain parked: #222's exhaustive pre-merge
audit; all historical “Features that can be automated” / Step: Last proposals;
1910 MANUAL/OPEN_QUESTIONS as an implementation queue; campaign bootstrap/reset/
seed regeneration/platform or game-mode overhauls/deployment; and any new-game
automation before new rules exist. Russia construction counts, Serbia Spirit
mechanics, 1910 cutover and unresolved country effects are **not** phases here.
Generic G1 infrastructure bounds do not implement the parked per-move construction
count. Reading campaign rules to interpret historical evidence does not approve
another rule import or fidelity-fixture update.

## Original audit validation actually executed (2026-10-20)

All commands ran in the planning worktree using the installed Python 3.12 venv
from the original checkout; no packages were installed. The following are audit
checks of current behavior, not acceptance of future code:

- Focused pytest, four workers: **573 passed in 16.62 s**. Exact module selection:
  `test_application_services`, `test_move_decision_production`,
  `test_campaign_modifiers`, `test_wt_rules`, `test_country_resource_caps`,
  `test_strict_payments`, `test_approval_contribution_timing`,
  `test_resolution_foreign_conditions`, `test_trade_multi_country`,
  `test_trade_creation`, `test_main_helpers`, `test_admin_help`,
  `test_admin_triggers`, `test_admin_spirits`, `test_player_wars_ui`,
  `test_control_decision_edit_menu`, `test_i18n_contract` (all under `tests/`,
  with `.py`). Command form: `python -m pytest -q -n 4 --dist=load <modules>`.
- Broader hermetic Core: `python -m pytest -q -m core -n 4 --dist=load`:
  **1,006 passed in 61.32 s**. This overlaps the focused run; counts are not
  disjoint. Edge/full runtime suite was **not** run for this documentation task.
- `python scripts/check_test_modes.py`: **PASS**, 1,006 Core + 2,138 Edge =
  3,144 collected cases, no overlap/stale entries. Collection is not an Edge pass.
- Temporary service/domain harness: **20 passing probe summaries**, as described
  above plus AB/BA Decision reproduction, both empty-peace validators and
  successful paid peace with no active war. No runtime test/data files are part
  of the planning commit.
- Static CSV/AST reconciliation: four missing historical module paths and one
  missing function in surviving modules; this identifies stale planning inputs,
  not five safe test deletions.
  The absent function is
  `tests/test_italy_futurism_deadline.py::test_selected_but_unaffordable_at_consumption_still_receives_deadline_penalty`;
  inspect its current replacement before reusing that CSV row.
- GitHub issues/open PRs and fetched `main` were inspected read-only. Web page
  access was unavailable; authenticated `gh` responses supplied issue evidence.

- `python scripts/check_documentation.py`: **PASS**, 25 Markdown documents,
  234 internal links/anchors and 136 source references. Before the plan existed,
  this check reported the audit prompt's missing plan target; creation resolved it.
- Inventory/reference check: **PASS**, all 27 item rows exactly once and all
  explicit source file:line targets exist within their files. This structural
  check supplements the source review; it does not validate the meaning of a claim.
- `git diff --cached --check`: **PASS** after removing trailing spaces on edited
  backlog lines. Staged scope contains only this plan and necessary backlog
  corrections.

No live Telegram smoke, production log inspection, real R2/Heroku check, full raw
snapshot audit, new-campaign import or release readiness claim was made.
