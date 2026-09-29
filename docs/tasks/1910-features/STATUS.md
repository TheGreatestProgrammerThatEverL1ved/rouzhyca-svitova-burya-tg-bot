# 1910 feature program — status

Branch: `features-for-1910`. Step 7.3 starts from the accepted Step 7.2 checkpoint `17a4452`. **Phase 7 is PASS-ready for independent review.** Do not begin Phase 8 before that review.

Phase 7 keeps one-time WT effects and receipts transactional, live construction cost tied to current WT, and World War independent of Total War. War occurrences have stable IDs and normalized move starts; each real country in any qualifying active war loses a flat 7 happiness on entry to active move 4 and later moves, once per move. Human moderators retain political, battle and peace judgments.

Step 7.3 exposes WT receipt source/move/WT, current cost increment, political rules and World War in Admin controls. Admin war overview/confirmation, country views and move summaries show active-move age and next-move penalty eligibility. EN/UK Help explains timing, live rules and manual decisions. Malformed war-end modes are rejected. The isolated diagnostic now runs both the unchanged legacy campaign (digest `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`) and a separate 1910 scenario with nine resource/ledger checkpoints, four WT receipts, two qualifying penalty moves, peace and reload; neither uses R2 or the active database.

Validation: focused Step 7.3/diagnostic/Help tests **70 passed**; named E + D + T + P + O + U + S gate **348 passed**; final full hermetic suite **914 passed**. Compile, eight JSON files, i18n/callback contracts within the full suite, `git diff --check`, and deterministic standalone simulation passed. Full Phase 3 benchmark with qualifying wars: median pure/committed move **16.76/20.80 ms** at five countries and **727.53/829.69 ms** at 25 countries; timing is diagnostic. Stale/malicious Admin controls, failed notification retry, reload, EN/UK and Help navigation have focused coverage.

Known boundary: `Database.commit` serializes one process, not distributed writers; political and war adjudication remains human by design. Next bounded task after independent Phase 7 review: **Phase 8 / Step 8.1 — Trigger v2 producer foundation**. Do not merge, deploy or modify `main` at this checkpoint.
