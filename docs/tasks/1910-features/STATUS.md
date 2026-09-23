# 1910 feature program — status

Branch: `features-for-1910`.

**Step 1.3 — Multi-country trade origin and atomic signatures complete; ready for independent review.**

Trade start uses canonical registered ownership: zero countries keep the existing denial, one goes directly to target selection, and multiple choose an explicit origin first. Session-bound index callbacks keep long country names out of payloads. The origin and actor remain fixed in the draft through target, amount, and send; the application commit rechecks origin ownership, countries, and offers. Distinct countries controlled by one player may trade.

Captured per-country signature maps remain stable. A required current controller signs or revokes all their participating sides together; other captured controllers remain required. The application service reads the persisted trade under one `Database.commit`, enforces its deadline and live membership, and executes the last signature, resources, caps, peace effects, completion, and standard pending broadcast in that same transaction. Current trade views include all controlled sides once. Notification metadata and public-broadcast markers merge only into an existing record, with network I/O outside the gameplay commit.

Local validation (GitHub has no Actions/check-run evidence):

- Focused trade/application/domain/ownership/player-adapter/persistence/simulation/system group — 141 passed.
- `.venv/bin/python -m pytest -q` — 401 passed.
- `.venv/bin/python -m compileall -q bot scripts` — passed.
- `.venv/bin/python scripts/run_game_simulation.py` — passed: 25 countries, 50 players, 3 moves, stable digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`, 15 Telegram updates, zero remote I/O. Local saves changed from 19 to 18 because the final signature and transfer now share one save; the stable state digest did not change.

Next bounded step: **1.4 — Admin assignment UX and ownership completion audit**. Historical published commit noise remains deferred to the final history-hygiene pass.
