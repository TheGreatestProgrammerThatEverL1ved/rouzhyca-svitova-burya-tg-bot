# 1910 feature program — status

Branch: `features-for-1910`.

**Phase 2 is implemented through Step 2.4. Stop for independent review before Phase 3.**

Admins can author validated structured condition trees through the existing condition prompts and exact local/fixed-country assignments through the Decision and Scheduled Effect editors. Typed-effects input accepts the Step 2.3 operation list. Legacy one-condition-per-line and colon delta syntax remain intact. Decision, Scheduled Effect, and Conditional Modifier summaries render predicates readably in EN/UK; Help includes parser-tested generic OR/history/exact-set examples and explains selection versus consumption, source timing, and missing bindings. Conditional Modifiers gain condition authoring only. Global Scheduled Effects still reject country/war conditions and resource assignments.

Definition writes use IDs and revisions to reject stale Admin drafts inside the database transaction. Existing JSON definitions remain compatible; editing an unrelated field retains structured conditions and typed effects. Resource application remains on the shared transactional executor. Applied Decision reports now carry typed effects into the audit log; end-of-move plain-text broadcasts combine legacy deltas with readable typed operations, including exact zero, acting/fixed-country targets, and global changes. Typed-only Decision screens omit the legacy “None” placeholder. The final Phase 2 integration review found no remaining gap across dated history, structured evaluation, typed effects, persistence, Admin entry points, and move reporting.

Validation: focused Decision/Admin/move/broadcast/effect suites passed **49 tests**; the explicit D + P + E + U + S gate, including Phase 2 integration suites, passed **323 tests**; the full hermetic suite passed **506 tests**; compile and deterministic simulation passed with final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`. No remote service was used.

Next bounded step after independent Phase 2 review: **3.1 — persistent resolution aggregate and response service**. Q1 is fully resolved: Control Decision branches and Country Approvals use one response; eligibility follows current ownership at response time; ownership changes require no pending-request rewrite; if a relevant country has zero controllers, one SysAdmin may respond as fallback until a controller exists again. Trade signatures remain separate. Q2 remains a manual moderation boundary.
