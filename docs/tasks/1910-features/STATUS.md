# 1910 feature program — status

Branch: `features-for-1910`.

**Step 3.2 is complete. Stop for independent review before Step 3.3.** Phase 2 and Step 3.1 remain the accepted prerequisites.

Control Decisions may now contain 2–8 named player-choice options with bounded Phase 2 typed-effect bundles. Top-level changes and effects remain immediate; option bundles are deferred. Admins can add, edit, and remove options in-bot. Definition normalization and partial upserts preserve branch data alongside legacy changes, conditions, typed effects, IDs, revisions, and stale-Admin protection. Admin and player views separate immediate changes from next-move options; branch Help explains timing, live ownership, single response, costs, and no refund of consumed uses.

When a selected branched Decision passes the existing move-close checks, `MoveService.progress` records its dated use and creates one Resolution from that exact use inside the same database commit. The request opens in N+1. A failed save leaves neither use nor request; a stale Next Move cannot duplicate either. Immediate effects keep their existing production/effect/cap order. The branch executes only through the accepted Step 3.1 service when one authorized controller responds. The focused Telegram adapter provides a persisted, paged inbox, detail, response, and terminal outcome; country screens expose pending choices separately from normal Decision selection, and the SysAdmin panel reaches the zero-controller fallback. Post-commit notifications are best effort, with inbox recovery. Branched move broadcasts/audit mark consumption and deferred choice without claiming option effects in N; unbranched wording remains unchanged.

Validation: focused Decision/Resolution/Admin/player/move/persistence tests passed; the PLAN D + O + P + U + S gate passed **260 tests**; the full hermetic suite passed **552 tests**; compile checks and `git diff --check` passed. Routed fake-Telegram tests cover the N → N+1 workflow, replay, live ownership, fallback, stale/forged buttons, notification failure, and EN/UK rendering. The deterministic simulation passed with the unchanged final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7` and zero remote transfers. The final diff was reviewed for Step 3.2 scope.

Next bounded step after independent review: **3.3 — Country/Admin Approval and staged success/failure**. Do not begin it as part of this step.
