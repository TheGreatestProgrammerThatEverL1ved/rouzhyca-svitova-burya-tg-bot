# 1910 feature program — status

Branch: `features-for-1910`. The accepted Phase 5 checkpoint is `f7ffbdd66c1989a30ec8aae8c9cd5e0dd87e8ef1`.

**Step 6.1 / cap-exempt military units is PASS-ready for independent review.** Step 6.2 has not begun.

Confirmed Q3 in `PLAN.md`: regular `resources.divisions` and `resources.ships` remain scalar; `cap_exempt.divisions` and `cap_exempt.ships` are separate validated pools. Ordinary gains enter regular; losses consume regular before exempt; exact resource sets assign aggregate strength and preserve exempt units up to that total. Zero clears both. Caps and trades use regular balances only. Player country and military condition views use derived totals. Admin Give/Take and explicit exempt controls share the resource mutation boundary. Typed exempt effects run through the existing atomic Decision, Resolution, Trigger, and scheduled effect executor.

Legacy and structured local/foreign military conditions now agree on aggregate strength, including Decision, due Trigger, Campaign Modifier, and scheduled effect callers. Admin bulk expression and condition variables expose each country's aggregate divisions/ships; ordinary losses still consume regular first. Regular balances remain authoritative for caps and trades. Legacy countries gain zero exempt pools on load; malformed or unsupported exempt values and reserved ordinary-resource aliases are rejected. Persistence and save-failure rollback, mixed-bundle rollback, forged and persisted trade offers, multi-country ownership, and an adjustment-versus-trade race are covered by focused tests. Both EN/UK views, Admin Help, and trade balance prompts are covered.

Validation: focused query/cap-exempt/condition tests passed **82 tests**; PLAN E + T + D + P + U + S passed **306 tests**; the full hermetic suite passed **796 tests**, including i18n and callback contracts. Compile, eight tracked JSON files, and `git diff --check` passed. Deterministic simulation passed with digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7` and zero remote transfers. The Phase-3 benchmark completed; representative `enforce_caps_all_countries` median was approximately **0.54 ms**.

Next: independent Step 6.1 review. Do not start Step 6.2, merge, deploy, or modify `main` as part of this checkpoint.
