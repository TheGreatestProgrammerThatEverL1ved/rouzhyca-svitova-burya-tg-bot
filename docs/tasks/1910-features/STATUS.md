# 1910 feature program — status

Branch: `features-for-1910`.

**Step 1.1 — Ownership persistence, migration, and compatibility boundary refined and ready for independent review.**

`player["countries"]` is the sole ownership authority. Country rosters are rebuilt from it, ownership mutations share a focused domain/database/application boundary, and legacy singular/reverse-only records migrate without granting contradictory privileges. Reverse-only reservations use `registered: false`, preserving the password and broadcast boundary until registration. A matching explicit `seed_players` entry promotes that reservation to registered without changing ownership; conflicting unregistered seed ownership aborts initialization. Existing registered ownership remains authoritative, so later unassignment survives restart.

Current Admin assignment remains replacement-style. The temporary `player_country`/`get_player_country` adapter returns a country only for exactly one controlled country (and player Telegram context additionally requires registration); multiple countries never select the first. Remove this singular adapter during **1.4** after explicit player/trade context has replaced its remaining callers.

Validation: `.venv/bin/python -m pytest -q` — **356 passed**. Focused P/O/T/S gates passed (38/59/31/18 tests), `.venv/bin/python -m compileall -q bot scripts` passed, and the standalone isolated simulation passed with 25 countries/50 players/3 moves, digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`, and zero remote I/O.

Next bounded implementation step after review: **1.2 — Explicit country context for player actions**. Do not begin later steps in the same run.

History hygiene: retain published commit `e850d1f9c2a6fb4bef185a8dc8155b57f6f065ae` for now; address that standalone `.gitignore` commit during the final pre-PR history pass.
