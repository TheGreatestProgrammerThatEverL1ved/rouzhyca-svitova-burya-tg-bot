# Pre-production readiness status

Baseline: `f6f2083666d32d80200527ccd8caf4dce1552bf5` (`refactor-v2`).

Overall state: planned; implementation not started.

Next phase: **Phase 1 — Complete i18n coverage**.

## Evidence gathered during planning

- `bot/keyboards.py::admin_panel_keyboard` currently contains two 3-button rows, so the requested two-buttons-per-row cleanup is concrete rather than cosmetic speculation.
- `tests/test_keyboards.py` currently characterizes that Admin Panel layout and will need intentional updates in Phase 2.
- Control Decision and Campaign Modifier flows contain partial condition guidance, but discoverability is inconsistent and Campaign Modifier guidance does not show enough copyable examples for an admin unfamiliar with the parser.
- Shared condition grammar is owned by `bot/domain/state_changes.py`; admin documentation must derive from that behavior rather than inventing a parallel syntax.
- There is no existing repository benchmark or end-to-end test harness found by repository search.
- `bot/main.py::build_application` provides a clean composition root suitable for higher-level tests.
- `tests/conftest.py` already removes R2 credentials from the test environment, supporting a hermetic E2E design.
- The preferred comprehensive-test design is synthetic Telegram updates through real routing/handlers with a fake Telegram transport and isolated DB state. Automating many real Telegram user accounts is explicitly not required because it would be credential/rate-limit dependent and non-hermetic.
- The eventual Telegram self-test should be SysAdmin-only and reuse the simulator core rather than invoking pytest from a handler.

## Phase sequence

1. Complete i18n coverage.
2. Admin discoverability and menu polish.
3. Performance/code-efficiency audit with benchmarks before optimization.
4. Whole-system E2E simulation and benchmark harness.
5. SysAdmin self-test button using the isolated simulator.
6. Final pre-production validation.

Do not start later phases early unless required to make the current phase correct and testable.
