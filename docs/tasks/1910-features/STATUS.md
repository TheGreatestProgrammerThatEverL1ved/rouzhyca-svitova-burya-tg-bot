# 1910 feature program — status

Branch: `features-for-1910`.

**Step 2.2 — Structured predicates and evaluation context is complete. Stop for independent review before Step 2.3.**

Validated JSON condition trees now support nested `all`/`any`/`not`, typed country/global/move comparisons, wars, and dated/count Decision history. An immutable context supplies acting country, evaluation/source moves, source occurrence ID, and explicit target/resource bindings. Missing bindings/references raise condition errors; selection defers only unresolved foreign leaves and execution evaluates the full tree. Legacy string conditions, old persisted definitions, global-only restrictions, and Decision selection behavior remain supported. Structured definitions round-trip through Decisions, Scheduled Effects, and Conditional Modifiers; the current Admin text editor remains a Step 2.4 concern. No country-specific predicate or Step 2.3 effect was added.

Step 2.2 validation: focused condition/Decision/campaign suites **91 passed**, full hermetic suite **454 passed**, compile check passed, deterministic simulation **PASS** (25 countries, 50 players, three moves, 15 Telegram updates, zero remote I/O, final state digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`). Round-trip, non-mutation, legacy unknown strings, no invented dated history, invalid trees/bindings, selection/execution, and move boundaries are covered.

Control Decision history now stores undated legacy counts and immutable dated use occurrences with country, number, stable definition ID, revision, source label, move, and unique use ID. Selection and rendering use one history query API; pending choices remain separate. Edited definitions keep their ID and increment their revision; deleted numbers can be reused only with a new ID, and new Admin numbering skips historical numbers. Move resolution, expected-move validation, and selection of persisted resource caps run in one database commit; static config caps remain the fallback when no persisted caps exist. Admin Next Move buttons carry their rendered move and stale callbacks report an already-advanced result without broadcasting. Production → decision → scheduled effects → caps order is unchanged. The atomic lock covers one Database instance/process; cross-process writers still require deployment serialization.

Step 2.1 validation: focused decision/move/history/cap tests **70 passed**, full hermetic suite **437 passed**, compile check passed, deterministic simulation **PASS** (25 countries, 50 players, three moves, 15 Telegram updates, zero remote I/O, final state digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`). Save failure/retry, reload, stale and concurrent move requests, pre-commit writes including cap edits, static fallback, failed decisions, and definition reuse are covered.

Phase 1 remains complete:

Admin assignment now offers distinct add and replace actions from both the player button and manual-ID paths. Removal offers one selected country or all countries. Actions recheck Admin authority and live records; short-lived action tokens reject stale buttons. Player and role selectors display every controlled country. Assignment, unassignment, and country deletion logs include previous and new ownership sets. Ownership changes refresh pending trade notifications, removing Sign/Revoke buttons from former controllers. EN/UK prompts and contextual Help cover two-country ownership, per-country decisions, and trade origin.

The manual-ID path accepts an unknown Telegram ID. An explicit Admin assignment creates a registered canonical player record; an existing unregistered reservation retains its registration flag and still requires the password. Player selection, pagination, manual entry and Back callbacks carry a screen generation, so a button from an older country screen cannot be retargeted to a newer one.

Q2 is resolved as a manual boundary. Austria-Hungary and Hungary retain independent Control Decision slots. If the `Брати по короні` priority conflict occurs, the human game operator manually reverts Hungary's Control Decision. No voting, priority, Austria-specific role, or slot coupling was added to production code.

Repository-wide ownership reference audit: player `countries` remains canonical and country rosters remain derived. The temporary `utils.player_country` reader is gone. No production workflow calls a singular ownership reader. `Database.assign_player` is a tested replacement wrapper and `Database.get_player_country` is a tested zero/one-country compatibility query; both remain for public API compatibility and are unused by bot workflows. They are intentionally retained, with no Step 1.4 removal pending. `PlayerSeed` and ownership normalization accept legacy singular input solely for migration. Other `country` fields in the search are acting-country UI state or country-targeted mechanics.

Phase 1 completion audit (Steps 1.1–1.4): ownership migration/conflict preservation, registration reservations, seeding, lifecycle operations, country context, independent decision slots, trade origin and signatures, Admin assignment routes, stale-flow safety, authorization, Help/i18n, and one-country compatibility are covered by the Phase 1 tests and full suite. No generic Phase 1 defect was found; this checkpoint changes documentation only.

Validation: focused Phase 1 set **121 passed**; `.venv/bin/python -m pytest -q` **425 passed**; `.venv/bin/python -m compileall -q bot scripts` passed; `.venv/bin/python scripts/run_game_simulation.py --json` **PASS** (25 countries, 50 players, three moves, 15 Telegram updates, zero remote I/O, final state digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`).

Next bounded step after independent review: **2.3 — Transactional typed effects and exact assignment**. Do not begin it during this review checkpoint.

Final validation now includes a manual-mechanics reconciliation **after** the final refinement pass: compare the implemented system with the tracker and canonical country sources, then deliver an accurate release operator checklist before history cleanup/PR.
