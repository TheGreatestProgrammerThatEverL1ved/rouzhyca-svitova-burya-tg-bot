# 1910 feature program — status

Branch: `features-for-1910`.

**Step 1.2 — Explicit country context for player actions refined and ready for final independent acceptance.**

My Country keeps the zero/one-country paths and a paginated, localized multi-country selector. Each country-screen render now creates a fresh player/message/chat-bound session token with that render's Deal-ID mapping. Selector pagination retains its immutable country tuple. Old Deal buttons keep their original ID meaning while retained, or expire; reordered, inserted, and removed Deals cannot retarget an indexed button. Country purchases, Deal quantity input, decision selection/clear, and Back remain tied to the selected country. Application commits recheck canonical ownership. Deal commits validate the live resource, positive integer price and quantity, limit, disabled status, and balance; responses and audit data use the committed result. Session state is not persisted as another ownership source.

Local validation (GitHub has no Actions/check-run evidence):

- `.venv/bin/python -m pytest -q tests/test_player_country_flows.py` — 15 passed.
- `.venv/bin/python -m pytest -q tests/test_ownership.py tests/test_registration.py tests/test_player_adapters.py tests/test_phase1_gameplay.py` — 52 passed.
- `.venv/bin/python -m pytest -q tests/test_application_services.py tests/test_campaign_modifiers.py tests/test_resource_caps.py tests/test_domain_rules.py` — 82 passed.
- `.venv/bin/python -m pytest -q tests/test_keyboards.py tests/test_i18n.py tests/test_i18n_contract.py` — 26 passed.
- `.venv/bin/python -m pytest -q tests/test_game_simulation.py tests/test_main_roles_rules.py tests/test_phase6_architecture.py` — 13 passed.
- `.venv/bin/python -m pytest -q` — 385 passed.
- `.venv/bin/python -m compileall -q bot scripts` — passed.
- `.venv/bin/python scripts/run_game_simulation.py` — passed: 25 countries, 50 players, 3 moves, digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`, 15 Telegram updates, zero remote I/O. No simulation fingerprint changed.

The singular `player_country()` trade entry remains for **1.3 — Multi-country trade origin and atomic signatures**. The compatibility adapter and replacement-style Admin assignment remain for 1.4. No Step 1.3 or 1.4 behavior was included. Stop here for independent acceptance before 1.3.

Published history noise (`e850d1f9c2a6fb4bef185a8dc8155b57f6f065ae` and `d4f71776eaccf4d81233ce50fc0860f27bd176c7`) remains for the final history-hygiene pass; this step does not rewrite it.
