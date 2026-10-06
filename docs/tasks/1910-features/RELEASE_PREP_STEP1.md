# Release Preparation — Step 1

Accepted starting checkpoint: `d12e50944b18bcf2d732272b0dfefad7ed096385`
on `features-for-1910`. Fetched origin matched; the clean local branch was
fast-forwarded from `5cd2bc3` to that checkpoint before changes.

## Outcome and constraints

Upgrade the existing deterministic simulator and SysAdmin Test Performance to
represent the current bot; give all new countries explicit modern defaults.
Preserve accepted gameplay and JSON compatibility. No live Telegram/R2/game
state, second diagnostic framework, broad refactor, UX redesign, PR, deployment,
or Step 2. Russia/Serbia's three low-priority mechanics remain manual until
**Step: Last**.

## Work and acceptance

1. Correct current roadmap/manual boundaries and inventory current routes,
   services, and primitives before implementation.
2. Share fresh-country construction defaults, preserve template overrides,
   modernize example/diagnostic records, and prove reload/no phantom state.
3. Extend the simulator with rich deterministic modern gameplay, ownership,
   approvals, counters, lifecycle and bootstrap scenarios. Keep a meaningful
   load portion and route representative synthetic Telegram interactions.
   Publish feature → action → invariant coverage, with precise exclusions
   linked to existing high-level tests.
4. Report complete timing/save/count/digest data in CLI JSON and concise
   localized SysAdmin output. Prove isolation, permissions, confirmation,
   duplicate guard, timeout and responsiveness with existing guard design.
5. Run focused and affected production/bootstrap suites, full hermetic pytest,
   CLI and SysAdmin core, benchmark, repeated digest comparison, compileall,
   tracked JSON, config and i18n/callback/architecture checks, final diff review.
   Record actual results in STATUS; coherent commits, push this branch, verify
   remote/local equality and clean worktree; stop for independent review.

Baseline: simulation/self-test suites — 19 passed in 3.77s.

Implementation and all validation gates are complete: full hermetic suite
1425 passed; CLI repeats and the SysAdmin worker share the same final digest.
See STATUS for exact evidence, benchmark measurements and the independent-review
stop boundary. The delivery gate is commit/push with remote equality and a clean
worktree; the next bounded step is independent review. Do not begin Step 2.
