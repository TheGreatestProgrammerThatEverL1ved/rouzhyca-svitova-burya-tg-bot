# 1910 feature program — status

Branch: `features-for-1910`. Step 7.1 started from `7d02b97` after the Phase 6 Deal checkpoint. Step 7.1 implementation is ready for independent review; Step 7.2 has not started.

Q4 decisions for 7.1 are recorded in `PLAN.md`: one-time threshold consequences keep durable receipts, while infrastructure cost and political rules follow current WT. Mandatory losses clamp at zero. Legacy campaigns do not infer or replay historical one-time effects; Admins can deliberately fire an unfired configured consequence, creating the same receipt. `world_war` remains a separate Admin-controlled 0/1 state. The 7.2 war-start and stacking questions remain open.

The default 25/50/75/100 consequences now execute in ascending order inside the WT transaction across direct Admin changes, Decisions, Scheduled Effects, Resolutions and Triggers. WT 50 adds 50 to the shared infrastructure base-cost calculation only while current WT is at least 50. Admin WT rules show receipts, live political rules, the independent World War flag, and a stale-safe manual fire control. EN/UK game-rule text matches the confirmed policy.

Validation: focused Step 7.1 tests **22 passed**; E + D + P + O + U + S gate **313 passed**; full hermetic suite **869 passed**. Compile, eight JSON files, i18n/callback inventory and `git diff --check` passed. Standalone simulation **PASS**, digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`, zero remote transfers. Phase 3 quick benchmark completed; the WT 0→100 four-threshold boundary measured median **0.39 ms at 25 countries**, **1.19 ms at 100**, **5.18 ms at 500** and **10.15 ms at 1,000** in isolated state.

Next bounded task: independent Step 7.1 review. Do not begin Step 7.2, merge, deploy or modify `main` at this checkpoint.
