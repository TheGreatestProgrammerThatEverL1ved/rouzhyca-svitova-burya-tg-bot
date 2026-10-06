# Release Preparation — Step 2

Step 1 independently accepted at `dc463dea176e370ad5b49f5cec7454bf6f89a314`.
Live remote verified at that SHA; clean local branch fast-forwarded to it. No
unreviewed later commits existed. Work only on `features-for-1910`.

## Goal and boundaries

Profile and refine material runtime costs, review production responsibilities,
audit all important Telegram navigation/Help, publish an actionable prioritized
UX plan, and implement the optional-field Control Decision Edit overview.
Preserve gameplay, stable identities/history, revisions, atomic drafts, JSON
compatibility, diagnostic coverage and the three manual Russia/Serbia mechanics.
No broad UX implementation, final reconciliation/checklist, squash, PR, merge
or deployment.

## Work / evidence gates

1. Capture full benchmark, simulation/digest, hot-path tests and profiles before
   performance edits. Identify necessary work and safe transaction-local reuse.
2. Implement measured runtime improvements with rollback/compatibility tests;
   review every production area and integration boundary. Keep responsibility
   changes narrow and explain deferred findings.
3. Audit player/Admin/SysAdmin navigation, syntax and limits. Publish
   `UX_OPTIMIZATION_PLAN.md` with flow, problem, behavior, benefit, risk,
   callbacks/state/persistence impact and priority for each recommendation.
4. Implement Decision Edit as an atomic draft overview with optional metadata,
   uses/status and current sub-editors; explicit Save, safe discard and natural
   Back. Creation retains mandatory fields. Prove authorization, stale revisions,
   identity/history, unrelated field preservation and persistence failure.
5. Repeat full benchmark/profiles, simulator repeatedly and SysAdmin core; full
   hermetic pytest, compile, tracked JSON/config, routing/i18n/architecture checks
   and final diff review. Record exact evidence and before/after in STATUS.
6. Commit coherent slices, push this branch, verify live/local equality and clean
   worktree; stop for independent review and the user's hands-on bot test.

## Current handoff

Implementation and validation gates are complete; exact commands, measurements,
deterministic equivalence and limitations are in STATUS. Only commit/push and
live remote/local equality/clean-worktree verification precede the independent
review stop. No further UX or game-document work is authorized in this step.

## Production review findings

The review covered all major production areas, including their current code,
function/import/mutation inventory, routing and validation contracts—not just
Step 1's diff. The repository remains a JSON aggregate with pure domain rules,
transactional application services and Telegram adapters. `main` composes and
routes. No new engine/framework, persistence authority or country-specific
Python is needed.

| Area inspected | Finding / decision |
| --- | --- |
| Domain economy/resources/Deals/trades/caps | Regular/exempt pools, exact assignments and cost/cap rejection have explicit boundaries. Cap calculation itself is small (baseline 0.55 ms for all benchmark countries); retain it. |
| Effects, Scheduled Effects, move progression | Whole-campaign isolation per effect copied definitions, history and unrelated countries hundreds of times. Isolate effect-owned records instead; Scheduled eligibility retains pre-effect countries/globals/Spirits, and completed modifier projections need no extra campaign copy. Preserve country object publication and WT all-country changes. |
| Modifier/condition resolution | Representative modifier profile: 99,000 spelling normalizations across five calls, 0.385 s cumulative. Added bounded 512-entry memoization of the pure string transformation only. No state, eligibility, value, country lookup or effective-modifier result is cached. Spellings are immutable inputs, so no campaign invalidation is required. Preserve aliases and insertion-order matching. |
| Trigger sources/counters/occurrences | One `dispatch_due_occurrences` handles both Decision-delayed and modern source occurrences. New facts use a sequence cursor; definitions normalize once per dispatch; counters retain forward progress/cutovers. Remaining per-source scans are bounded by definitions/current new sources, not a reason to create another engine. Historical normalization/save costs grow with state; leave durable history intact. |
| Resolutions/approval/targets/Spirits | Authorization, revision/stage/proposal checks and immutable source snapshots are material correctness work. Baseline full-system profile: respond 0.611 s across ten calls; configuration checks 0.207 s across thirty calls include trial bundles. Shared effect optimization removes repeated trial-copy cost; preserve checks and trials, not speculative eligibility caches. |
| Application/ownership/bootstrap | Transactions recheck ownership/current prices/limits; accepted receipts and no-startup-source semantics remain centralized. Existing bootstrap/config/schema separation is useful. No production campaign import, rules or numeric text changed. |
| Database/schema/JsonStore/R2 | Snapshot and commit copies protect callers/rollback. Atomic local dump/flush/fsync/replace remains authoritative, remote upload uses the existing latest-only worker. Load normalization is a compatibility boundary, not repeated on every ordinary operation. Retain rollback copy, human-editable JSON and legacy persisted paths. |
| Telegram Admin countries/economy | Large handlers mix input parsing, formatting and some formula evaluation. Resource adjustment contains a distinct arithmetic/conditional grammar; its semantics differ from Decision predicates. Defer extraction until a bounded change characterizes rounding, recovery paths and notification contracts. Do not merge superficially similar parsers or split these files by size. |
| Telegram Decisions and sub-editors | Creation and editing shared a forced metadata wizard and uses/save coupling. Separate only the overview/navigation responsibility into `admin_decision_editor`; reuse the existing draft, parsers, sub-editors and one save helper. Contextual Back/Cancel retains creation behavior and makes edit/discard explicit. |
| Presentation, i18n, keyboards, registration/player routing | Current ownership contexts, paginated descriptions and EN/UK contracts are valuable. Oversized single-item summaries, flat Admin menus and inconsistent Help access are real UX costs; recommendations are in the UX plan, not broadly implemented. Existing callback inventory changed only for the overview factory and three contextual Back expressions; command inventory is unchanged. |
| Operational settings/roles/logging/diagnostics/deployment | RuntimeConfig owns mutable settings and persisted role membership. Fallback cache helpers still serve contexts without RuntimeConfig and remain protected by tests. Diagnostic copies/assertions provide coverage and isolation, not optimization targets. R2 and startup/export/logging paths retain their service boundaries and current dependency/runtime versions. |

Material deferred costs: the baseline whole-system profile includes 309 snapshots
(2.092 s cumulative) and 124 local saves (1.965 s, mostly JSON dump/write), within
8.170 s profiled simulation core. These timings overlap. They justify considering
narrower read projections/batched operational workflows later; they do not justify
removing rollback isolation, saves, facts or assertions here. Synchronous local
commit/serialization still runs in async Telegram gameplay handlers; CPU work is
now smaller, but moving commits to workers needs a separate ordering/concurrency
change. Remote saves already avoid network I/O in the caller; startup restore is
synchronous by design. Rendering is small in the representative benchmark
(country 0.40 ms, trade summary 0.012 ms); optimize usability/limits before speed.
