# 1910 feature program — status

Branch: `features-for-1910`.

**Generic Step 1.4 work, including the 1.4a review refinements, is ready for independent review. Phase 1 remains open on Q2.**

Admin assignment now offers distinct add and replace actions from both the player button and manual-ID paths. Removal offers one selected country or all countries. Actions recheck Admin authority and live records; short-lived action tokens reject stale buttons. Player and role selectors display every controlled country. Assignment, unassignment, and country deletion logs include previous and new ownership sets. Ownership changes refresh pending trade notifications, removing Sign/Revoke buttons from former controllers. EN/UK prompts and contextual Help cover two-country ownership, per-country decisions, and trade origin.

The manual-ID path again accepts an unknown Telegram ID. An explicit Admin assignment creates the same registered canonical player record as before; an existing unregistered reservation retains its registration flag and still requires the password. Player selection, pagination, manual entry and Back callbacks carry a screen generation, so a button from an older country screen cannot be retargeted to a newer one. Help uses the actual Austria-Hungary and Hungary country names without asserting a Q2 conflict policy.

Repository-wide ownership reference audit: player `countries` remains canonical and country rosters remain derived. The temporary `utils.player_country` reader is gone. No production workflow calls a singular ownership reader. `Database.assign_player` is a tested replacement wrapper and `Database.get_player_country` is a tested zero/one-country compatibility query; both remain for public API compatibility and are unused by bot workflows. They are intentionally retained, with no Step 1.4 removal pending. `PlayerSeed` and ownership normalization accept legacy singular input solely for migration. Other `country` fields in the search are acting-country UI state or country-targeted mechanics.

Validation: focused Admin/ownership/registration/Help tests passed; full hermetic suite **425 passed**; compile check passed; deterministic simulation passed with 25 countries, 50 players, three moves, 15 Telegram updates, zero remote I/O, and final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`.

Remaining: Q2 requires an explicit decision on Austria-dominant `Брати по короні` conflicts. No rule was inferred or implemented. Generic 1.4 needs independent review; Phase 1 cannot be accepted until Q2 is resolved and reviewed. Do not start Phase 2.
