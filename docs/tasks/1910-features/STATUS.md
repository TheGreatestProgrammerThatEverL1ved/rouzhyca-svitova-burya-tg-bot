# 1910 feature program — status

Branch: `features-for-1910`.

**Step 3.1 is complete. Stop for independent review before Step 3.2.** Phase 2 remains the accepted prerequisite.

Q1 is recorded in `PLAN.md`: one valid response resolves a country-owned stage; live canonical ownership determines eligibility at response time. A removed controller loses access immediately, a new controller gains access immediately, and one SysAdmin may respond only while the country has zero controllers. Pending requests are not rewritten on ownership changes. Trade signatures retain their separate policy.

The source-neutral resolution aggregate persists accepted source identity/definition, localized text, ordered stages/options, target bindings, accepted per-stage responses, revisions, outcome, and audit metadata in human-editable JSON. Creation can share the source-consumption transaction; responses validate live state and apply one complete selected terminal effect bundle through the Phase 2 executor inside `Database.commit`. Successful paths include prior `continue` effects in stage order, while failures apply only their explicit failure effects. The service queries pending/available requests and exposes current responder eligibility, localized presentation data, and non-destructive diagnostics, including invalid current terminal bundles. Malformed records and deleted sources/targets remain inspectable without target rebinding. No player Telegram workflow or Decision-consumption integration is included in this step.

Validation: the focused resolution, effect, persistence and ownership tests plus PLAN P + O + D gate passed **242 tests**; the full hermetic suite passed **535 tests**; compile checks passed. The deterministic simulation passed with final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7` and zero remote transfers. The final diff was reviewed for Step 3.1 scope.

Next bounded step after independent review: **3.2 — Decision consumption to next-move player branches**. Do not begin it as part of this step.
