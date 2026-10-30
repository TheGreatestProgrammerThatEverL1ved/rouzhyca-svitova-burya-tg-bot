# Codex /goal — post-game backlog audit and implementation plan

**Historical prompt (2026-10-19/20), retained for provenance.** The original audit
was delivered at `59de0bc`. The branch and imperative instructions below describe
that task only; they are not current operational guidance or a new authorization.
Use [current postgame status](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
and [AGENTS](../AGENTS.md). G20 stops for independent review; no G21 is authorized.

/goal

You are performing a **READ-ONLY TECHNICAL AUDIT AND PLANNING PHASE**, not implementation, for `TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot`.

**Active branch:** `docs/postgame-triage-2026-10` (already created from current `main`; verify HEAD before work). Do not work on obsolete `features-for-1910`, deploy, merge, reset any DB, run against live Telegram/Heroku/R2, or change gameplay state.

**Authoritative inputs:**
1. `docs/POSTGAME_BACKLOG.md` — 10 new post-game reports, 13 previously documented UX tasks, maintenance tasks and explicitly parked 1910 work.
2. `docs/POSTGAME_EVIDENCE.md` — sanitized observations from the operator-supplied game database and 209-line audit excerpt. **Raw files are NOT in GitHub**; do not pretend to have read them or infer timestamps/events not in the evidence.
3. Current `main` code/tests (compare to the planning branch), `AGENTS.md`, `docs/README.md`, `docs/TESTING.md`, `docs/FEATURES.md`, `docs/UX_BACKLOG.md`, issue #222 and issue #223 (both now historical process artifacts). Relevant source tests, configuration and runtime architecture are the arbiter of existing behavior.

**Important scope override:** The completed 1910 game does NOT require the old exhaustive `features-for-1910` audit, the pre-production phase plan, or automation of 1910-only manual rules. Park "Features that can be automated" until the rules of the next game are known. Obsolete roadmap/AGENTS instructions cannot authorize work or force the next phase. All continuing safety, compatibility, architecture, privacy, i18n and testing standards still apply.

## Audit objectives

- Investigate **EVERY** PG-01…PG-10, UX-01…UX-13 and ENG/DOC entry. Map to exact code paths and tests with **file:line** evidence. Give each: `confirmed bug / missing feature / partial / already implemented / report not reproduced / needs more evidence`, severity, impact, scope, implementation risks and precise acceptance tests. If already fixed in main, prove it rather than leaving it as a task.
- **PG-08:** Independently trace every military-factory purchase code path, authoritative cost/debit, modifier/WT ordering, stale callback and concurrent/double-click behavior. Reconcile the evidence report's 97 paid construction groups with the later Greece audit entries absent from the uploaded snapshot. Do not assert an exploit without a reproducible failure. Record additional evidence needed (especially real application errors).
- **PG-10:** Trace cross-country Decision eligibility and sequential mutation. Propose a concrete snapshot/preflight design with separately specified payment/affordability, underflow, deterministic handling of competing simultaneous payments, atomic commits, deferred country/admin approvals, production timing and privacy. Build a proof/characterization *plan*, not a behavior-changing patch. Ask a focused policy question only if a necessary outcome is genuinely unspecified.
- **PG-01:** Account for both Telegram UI and TradeService rejecting empty offers. Preserve nonempty standard/silent trades, signing/quorum, peace ending, event facts and reload safety.
- **PG-02/03/04/05/09:** Determine notification coverage vs gaps, effective caps and disable semantics, purchase restrictions, explanation of failed local vs foreign conditions without exposing foreign balances. Use **applied** deltas/source facts, no false claims or duplicate notices.
- **PG-06/07:** Distinguish stack-tail formatting from transport timeout classification; do not assume audit-event records are Heroku application exception logs. Preserve full server traceback and privacy while improving SysAdmin summaries. Identify observability/measurement needs.
- Check the 13 surviving `docs/UX_BACKLOG.md` ideas for completion and overlap. For documentation, identify stale branch/issue navigation and any other actionable postgame technical debt. Explicitly leave future-game-specific automation and 1910 manual consequences **parked**.
- Consult open GitHub issues and current TODO docs; flag truly relevant outstanding tasks not yet represented, avoiding feature speculation and historical false positives.

## Planning deliverable (this phase only)

Commit and push **docs only**, on `docs/postgame-triage-2026-10`:
1. `docs/POSTGAME_IMPLEMENTATION_PLAN.md` containing an evidence matrix of every backlog ID; P0/P1/P2 priorities; dependencies and duplicate overlaps; root-cause confidence; acceptance/regression cases; proposed sequence of **small, bounded /goal phases**, each with goal, exact anticipated files, minimal tests, danger/rollback notes, and objective PASS/HOLD review criteria.
2. Update `docs/POSTGAME_BACKLOG.md` **only** to correct proven factual classification or add a genuinely missing issue with a citation to code/test evidence. Do not mark code fixes implemented during this planning run.
3. Summarize your top recommendation for the **single next bounded /goal** after this audit, without executing that next task.

You MAY use test collection, focused **hermetic read-only checks**, and temporary fixtures to verify claims. Never touch live Normal/Testing/showcase databases, R2, Telegram, Heroku, secrets, or player records. Do not delete existing issues/docs, remove tests, implement fixes, or merge/deploy. Identify unverified areas plainly; describe exactly which checks were run and their results. Commit/push to planning branch only. Stop after the audit and report the HEAD SHA, diff, checks and first proposed phase; await my approval.
