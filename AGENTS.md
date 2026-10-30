# Repository engineering rules

Optimize for **correctness > maintainability > simplicity > testability >
extensibility > reduced accidental complexity**. Use repository evidence before
assumptions: inspect relevant code, tests, config, persisted formats, runtime and
documentation; consult history when it resolves intent. For broad reviews inspect
all major production areas and integration boundaries. Distinguish observed
behavior, inference, pre-existing failures and regressions.

## Scope and workflow

Work through the authorized goal autonomously. Make routine reversible decisions;
ask only for genuine product ambiguity, a hard-constraint violation, removal of a
core feature or a destructive production action. Absence of a reply is not approval.
Change narrowly; do not add unrelated cleanup, upgrades or future planned work.

The completed 1910 campaign used `features-for-1910`, merged historically into
`main`; that branch rule is historical. Authorized postgame goals use
`post-2026-1910-refinement` unless the user explicitly requests another branch.
Use a small number of coherent, validated commits and push only to the authorized
branch. Independent review gates do not authorize the next goal, a merge,
deployment or activation. Stop after G20 for independent review; do not begin G21
or another phase. See the [postgame status and release boundaries](docs/POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries).

Goal B remains independently accepted at
`ce0e81203d4f24678bc1dac2e2453c1a15e9e96b`. The old 1910 pre-merge audit (#222),
roadmap sequence (#223), campaign automation wishlist and three **Step: Last**
proposals are historical, parked material, not active instructions. Tracked
offline baselines do not authorize production generation/replacement, player
import or later Goal D work; each needs a separate task. Do not edit or close
#222/#223 without separate explicit approval.

For long work, keep a compact temporary plan/handoff with the goal, constraints,
acceptance checks, current evidence and remaining work. Reconstruct state from the
worktree, relevant diff and that handoff at each run. Retire task documents after
moving durable facts into the current documentation; Git is the history archive.
Do not retain obsolete phase reports as instructions.

## Architecture

- `bot/domain`: Telegram-independent rules, pure calculations and in-memory state
  semantics. No storage or transport I/O.
- `bot/application`: transactional use cases, live permission/state checks,
  orchestrated effects, facts, triggers and resolutions.
- `bot/telegram`: input, presentation, notifications and interaction workflows;
  call services for game mutations.
- `bot/main.py`: composition, routing and lifecycle.
- `Database`, its normalizer and `JsonStore`: aggregate, compatibility and atomic
  persistence boundaries. `RuntimeDatabaseManager` owns active DB switching.

Preserve these boundaries and their tests. Use focused classes for meaningful
state/responsibility; pure functions for calculations. Avoid speculative
frameworks, god modules, inheritance and unnecessary indirection. Share genuinely
identical concepts without merging distinct parsers merely because they look
similar. Do not remove compatibility helpers without searches, runtime
composition, tests and history establishing that they are unused. Comments should
explain a non-obvious constraint or reason, not restate code.

## Gameplay contract

Read [the documentation hierarchy](docs/README.md) and the appropriate
[Ukrainian](docs/Games/Third-Svitova-Burya-1910/RULES_UK.md) or
[English](docs/Games/Third-Svitova-Burya-1910/RULES_EN.md) rules before gameplay work.
Keep both complete country dossiers synchronized: player-facing `COUNTRIES_HUMAN.md`
and technical `COUNTRIES.md`. Every accepted campaign-rule change updates both in
the same change; review source/correction evidence before updating fidelity fixtures.
The full offline rules do not imply a new bot feature. Human Commanders retain
combat/tactics/casualties, fronts/map/territory/colonies, diplomacy/treaties,
political independence, casus belli, crises and victory adjudication. Recording a
human-decided outcome is distinct from adjudicating it. Chief Commander authority
does not require a generic exception engine or a new bot role.

Campaign mechanics must be generic, data-driven definitions, normally created or
edited through authorized bot admin workflows. Do not hard-code a country,
session or one-off scenario in Python. JSON is persistence, not a required manual
control plane. Preserve manual narrative consequences in player-facing text.
Never infer missing effects. Unsigned effects normally mean gains unless context
or an explicit correction establishes a cost/loss. Record unresolved source
meaning in the campaign [open questions](docs/Games/Third-Svitova-Burya-1910/OPEN_QUESTIONS.md).

Do not silently change rules, commands/callbacks, permissions, recipients, usage
limits, effects, persistence or Test Mode. Current code, tests, configuration,
formats and documented interfaces together form the behavioral contract.

Country caps in the 1910 dossier are unconditional fixed min/max bounds. The
removed UNR/Hungary political steel caps must not return. On a future rulebook
import, inspect every cap; ask before adding any conditional/political/Spirit or
other bound more complex than a single unconditional fixed bound. Existing
repository-level ratio caps remain a separate supported accounting capability.

## Persistence and runtime safety

Human-editable JSON remains the primary state format. Preserve legacy data where
practical; deliberate schema changes need compatibility/reload and safe migration
proof. Preserve stable definition IDs, revisions, immutable accepted requests,
occurrences, receipts and fact/history coverage. Display numbers/names are not IDs.
Loading or bootstrap must not create gameplay rewards or replay events.

Local atomic commit is authoritative; remote mirroring is asynchronous and
best-effort. Never write Testing/Showcase/simulation data into Normal files or R2 keys.
Use the active DB through the runtime manager; preserve switch serialization,
session/generation invalidation and independent Normal/Testing/Showcase preferences.
Never touch live production data or services destructively without explicit
current authorization. Tests use temporary paths, `remote_mirror=None` and fake
transports, never developer credentials, live Telegram, R2 or Heroku.

## UI and validation

Keep normal player/Admin/SysAdmin text under EN/UK i18n, with matching key and
placeholder contracts. Preserve per-player language, stored defaults/overrides,
callback routes/tokens and Telegram limits (4096 message characters, 200 callback
answer characters, 64 callback-data bytes). Help examples must parse in their
actual input grammar; Back must preserve a named draft or clearly discard it.
Authorization and stale identity/revision checks belong at mutation time.

Run focused tests during important changes and the appropriate broader hermetic
suite before completion. Protect material success, rejection, reload,
compatibility, atomic failure, permission and idempotency/concurrency paths.
Do not weaken valid tests to pass a change. Inspect the final diff for drift and
report only validation actually run; name anything unverified.
Use [the documentation index](docs/README.md) to locate implementation and
fidelity tests; [roadmap #223](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/223)
is historical planning evidence, not a current task queue or permission to begin
phases. Use the [postgame backlog](docs/POSTGAME_BACKLOG.md) and its linked plan
for current status; a backlog entry also grants no authorization. See
[TESTING](docs/TESTING.md) for entrypoints. Stop when the authorized goal and its
acceptance evidence are satisfied.
