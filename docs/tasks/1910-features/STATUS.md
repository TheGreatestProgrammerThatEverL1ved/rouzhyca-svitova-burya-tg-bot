# 1910 feature program — status

Branch: `features-for-1910`.
Accepted starting checkpoint: `13b9764b8b1e4ebc0ec5c6eaa84e54654f3185d8`.
Remote HEAD matched exactly; the clean local branch was fast-forwarded after
inspecting the sole intervening documentation commit. No unreviewed commits
followed that checkpoint at the start of this run.

Phases 1–8 and Greece lifecycle refinement are independently accepted.
Country fixed-cap prerequisite `879c75782c20089255dd62475a70bc8755479a29` is
**independently accepted**, not awaiting review. Clarification `13b9764...` is
authoritative: conditional caps (including UNR/Hungary steel) are removed;
unconditional caps remain; Hungary `factories.max = 2` rejects excess purchases
without charge. The previous Greece/country-cap engine blockers are resolved.

**Fresh Phase 9 resumed, then HOLD at the production-initialization safety gate.
Production import: 0/18. Phase 9 is not PASS-ready.**

## Current blocker

The real startup path calls `initialise_from_config` on every startup. Its
missing-entry seeding cannot distinguish a fresh campaign from an existing one:
hermetic probes confirm it recreates an Admin-deleted seed country after reload,
restoring its original cap/trade policy, and adds seeds to an unrelated move-7
campaign. Existing-country edits and ordinary repeat initialization are preserved;
the unsafe boundary is absent/deleted entries and first campaign initialization.

Config also drops national goals, starting exempt pools, Decisions, Spirits and
Triggers; the seed path does not install those persisted definition collections.
The explicit Admin opening-move initialization only emits/dispatches the move-1
fact; it does not import campaign definitions. Copying a database sample is manual
setup, not an automatic production initializer.

See [PHASE9_IMPORT_HOLD.md](PHASE9_IMPORT_HOLD.md) for code evidence, a runnable
reproducer, the exact user HOLD instruction, and a concrete proposed prerequisite.
No gameplay engine, config, sample/runtime database or production definitions
were changed. Production representation is **not yet selected** pending a safe
first-campaign bootstrap boundary. No country mechanic is downgraded to manual.

## Source reconciliation

Read all requested source/plan/handoff files. Apply source precedence from the
Phase 9 task. In particular retain all manual narrative; use accepted Q1–Q6,
Greece once-only transitions, Poland positive requested gains, Britain 40/90 bands,
Russia after-fourth-war-move timing, Ottoman move 4–8 choices, USA move-5 access,
Romania committed trades, and exact UNR assignments. Import fixed Austria steel
200, Belgium steel 100, Poland steel 85, Hungary factories 2; never import the
deleted conditional steel caps. Deferred Russia/Serbia work remains Phase 10.

This is source reconstruction, **not** a completed source-to-production audit.
No imported-definition behavior, persistence or UX coverage is claimed.

## Validation actually performed

- Hermetic temporary-DB startup probes: repeated seed is unchanged; existing
  country policy edits survive; deleted seeded country is recreated; unrelated
  existing move-7 campaign receives the seed; unsupported config fields disappear.
  All final probe assertions passed. No live services or active database were
  accessed. The documented reproducer was separately executed successfully.
- Focused startup/persistence/caps/ownership/runtime baseline:
  `.venv/bin/python -m pytest -q tests/test_database.py tests/test_phase1_persistence.py tests/test_country_resource_caps.py tests/test_ownership.py tests/test_runtime_config.py`
  — **91 passed in 1.18s**.
- Full hermetic baseline `.venv/bin/python -m pytest -q`:
  **1090 passed in 16.98s**. This is accepted-engine baseline evidence, not Phase 9
  import acceptance. `git diff --check` passed for the documentation change.

## Next bounded step

Obtain authorization for the production-bootstrap prerequisite described in the
HOLD document, validate it separately, then resume the **full** corrected 18/18
import and all original audit/persistence/behavior/rendering/validation gates.
Do not start Phase 10, final program validation/refinement, operator reconciliation,
PR, merge, deployment or work on `main`.
