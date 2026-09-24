# 1910 feature program — status

Branch: `features-for-1910`.

**Phase 2 is implemented through Step 2.4. Stop for independent review before Phase 3.**

Admins can author validated structured condition trees through the existing condition prompts and exact local/fixed-country assignments through the Decision and Scheduled Effect editors. Typed-effects input accepts the Step 2.3 operation list. Legacy one-condition-per-line and colon delta syntax remain intact. Decision, Scheduled Effect, and Conditional Modifier summaries render predicates readably in EN/UK; Help includes parser-tested generic OR/history/exact-set examples and explains selection versus consumption, source timing, and missing bindings. Conditional Modifiers gain condition authoring only. Global Scheduled Effects still reject country/war conditions and resource assignments.

Definition writes use IDs and revisions to reject stale Admin drafts inside the database transaction. Existing JSON definitions remain compatible; editing an unrelated field retains structured conditions and typed effects. Resource application remains on the shared transactional executor. The Phase 2 integration review found no material gap across dated history, structured evaluation, typed effects, persistence, and Admin entry points.

Validation: focused Decision/Admin/campaign/effect/persistence suites passed; the explicit D + P + E + U + S gate passed **346 tests**; the full hermetic suite passed **504 tests**; compile and deterministic simulation passed with final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`. No remote service was used.

Next bounded step after independent Phase 2 review: **3.1 — persistent resolution aggregate and response service**. Resolve Q1 before the dependent approval policy is implemented. Q2 remains a manual moderation boundary.
