# 1910 feature program — status

Branch: `features-for-1910`.

**Step 2.3 is implemented. Stop for independent review before Step 2.4.**

The shared effect executor stages and validates legacy delta maps and typed `set_resource`, `add_resource`, and `add_global` operations before publishing resource/global changes. Typed operations use Step 2.2's evaluation context and country/resource resolvers. Duplicate assignments fail during normalization or resolution; missing typed references fail explicitly. Exact zero survives assignment and reload. Legacy missing foreign targets retain their compatibility skip, and existing move, production, scheduled effect, and cap order remains intact. No Admin authoring UI or later-phase workflow was added.

The Step 2.3 refinement requires typed global deltas to read a real integer from current state, even when a legacy delta in the same bundle could coerce it. Legacy global deltas retain their historical `int(...)` behavior. Malformed typed-global state raises `EffectError` before publishing any sibling change; a move transaction also rolls back earlier scheduled effects.

Validation: focused affected suites **87 passed**; full hermetic suite **493 passed**; `.venv/bin/python -m compileall -q bot scripts` passed; `.venv/bin/python scripts/run_game_simulation.py --json` **PASS**, unchanged final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7`. Tests cover typed target/resource bindings, exact zero, invalid values and projection, sibling rollback, legacy compatibility, save failure/retry, concurrent current-state validation, move service application, and persistence round trips.

Accepted checkpoints: Phase 1 ownership and Step 2.1 dated Decision history/atomic move progression; Step 2.2 structured predicates/EvaluationContext at `1dee4c8`. The atomic commit lock covers one Database instance/process; cross-process writers still require deployment serialization. Q2 remains a manual moderation boundary.

Next bounded step after review: **2.4 — Admin authoring, normalization, and Help integration**. Final program validation still needs manual-mechanics reconciliation against the tracker and canonical country sources before history cleanup/PR.
