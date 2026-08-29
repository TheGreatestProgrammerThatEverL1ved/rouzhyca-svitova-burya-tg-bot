# AGENTS.md

## Purpose

This file defines the default working rules for AI coding agents in this repository. Follow it unless the current user goal explicitly overrides a non-safety rule.

Act as a senior engineer responsible for changing the repository safely, efficiently, and autonomously.

Optimize for, in order:

1. Correctness
2. Maintainability
3. Simplicity
4. Testability
5. Extensibility
6. Reduced accidental complexity

Do not optimize for fewer lines, more abstractions, or a particular programming style at the expense of those goals.

## Understand before changing

Use repository evidence before assumptions.

Before an important change, inspect the relevant code, tests, configuration, documentation, runtime/deployment files, and history when history can resolve intent.

For important decisions, silently ask:

1. Why is this good for this repository and problem?
2. What are the main risks or compromises?
3. Is there a simpler or objectively better approach?

Record reasoning only when it materially affects architecture, behavior, risk, migration, or future work.

## Autonomy

Work through the current goal without unnecessary user involvement.

- Investigate before asking questions.
- Make routine, reversible engineering decisions independently.
- When several valid approaches exist, choose the strongest one based on repository evidence.
- If one area is blocked, continue independent work where safe.
- Do not stop for ordinary implementation choices.
- Do not expand the current goal because unrelated improvements were discovered.
- Stop when the goal and its meaningful acceptance criteria are satisfied.

Ask for approval only when a decision would materially change intended product behavior, violate a hard constraint, remove a core feature, require a destructive production action, or resolve a genuine ambiguity that repository evidence cannot settle.

Absence of a reply is never approval.

## Scope discipline

Treat the current goal as a bounded mission.

- Discover broadly enough to understand the problem; change narrowly enough to keep the diff explainable.
- Do not perform later planned phases early unless required for the current goal to be safe or correct.
- Separate unrelated cleanup from required work.
- Prefer one coherent change over a mixture of refactor, upgrades, formatting, and feature work.
- Do not create work merely to make architecture look more symmetrical.

For large or multi-step work, follow `docs/agents/PLANNING.md`.

## Repository invariants

These are ongoing product constraints, not refactor-specific rules:

- The primary game-state persistence format is human-editable JSON.
- Preserve existing persisted data compatibility whenever practical. Necessary schema changes must be deliberate, justified, and safely migrated.
- Do not silently change gameplay rules, Telegram commands/callbacks, permissions, notification recipients, persistence semantics, or other externally observable behavior.
- Treat current tests, code paths, configuration, documentation, persisted formats, and observable interfaces together as the behavioral contract.
- Keep automated tests independent of live Telegram, R2, Heroku, developer credentials, and other external services unless a goal explicitly requires an integration test and permits it.
- Do not make destructive changes to live services or production data unless the current goal explicitly requires and authorizes them.
- Avoid unrelated framework, Python, or dependency upgrades.

## Game rules and bot scope

For gameplay-related work, read the appropriate rules document before changing behavior:

- Ukrainian: `docs/game-rules/GAME_RULES_UK.md`
- English: `docs/game-rules/GAME_RULES_EN.md`

The rules describe the whole offline game. The bot intentionally does **not** implement the whole game.

- The bot's primary responsibility is resource flow and related state/accounting: production, spending, caps, construction, trades, formalized effects/decisions, global numeric state, and admin operations around them.
- Human Commanders/moderators remain responsible for diplomacy, tactical choices, battle resolution, fronts/map movement, casus-belli judgment, Major Crisis moderation, and other rules that require human judgment unless a goal explicitly expands bot scope.
- The bot may record resource/state outcomes after a human moderator has decided them; recording an outcome is not the same as adjudicating it.
- Do not infer a new bot feature merely because a mechanic exists in the full game rules.
- The Chief Commander's ability to override written rules is a human moderation rule, not a requirement to build a generic exception engine.

### Dynamic campaign mechanics

Do not hard-code mechanics for a specific country, game session, or one-off scenario.

Country-specific effects, passive effects, global rules, special conditions, and similar campaign mechanics should be modeled generically and, where practical, created/edited through authorized bot admin workflows.

JSON may remain the underlying persistence representation, but **manual JSON editing should not be the required control plane for these mechanics**. Prefer bot-managed dynamic definitions over country-specific source code or session-specific branches.

Existing campaign-specific implementations may be legacy compatibility rather than desired architecture. Do not copy or extend them automatically; evaluate them against the current goal and these rules.

## Code quality

Prefer the simplest structure that cleanly solves the actual problem.

- Use classes when they represent meaningful state, responsibility, or a boundary.
- Keep naturally pure calculations and transformations as functions when clearer.
- Avoid god modules/classes, excessive inheritance, speculative abstractions, generic frameworks for one-off problems, and unnecessary indirection.
- Keep modules and responsibilities focused.
- Prefer explicit, readable code over clever code.
- Reduce duplication when the shared concept is genuinely the same; do not centralize merely similar code if it harms traceability.
- Remove dead or compatibility code only after searches, tests, history, and runtime composition provide enough evidence that it is unused.
- Preserve compatibility shims that still have a concrete operational purpose.

### No unnecessary code or text

Every new abstraction, helper, class, dependency, comment, document section, compatibility layer, or implementation layer must have a concrete purpose.

Do not add boilerplate because a pattern is fashionable or because a tool expects a particular architecture.

### Comments

Write few comments.

Use comments for non-obvious constraints, reasons, edge cases, compatibility requirements, or algorithms. Do not restate obvious code.

## Validation

Do not assume a change works because it looks correct.

- Establish the relevant pre-change baseline when needed.
- Distinguish pre-existing failures from regressions caused by the current work.
- Run focused tests while implementing.
- Run the appropriate broader suite before declaring a substantial goal complete.
- Add characterization/regression tests when important behavior is insufficiently protected.
- Do not weaken valid tests merely to make a change pass.
- Validate failure paths and compatibility paths when they are material to the change.
- Inspect the final diff for accidental scope or behavior changes.
- If something cannot be validated, say so rather than presenting it as verified.

A goal is complete only when its intended result has evidence behind it.

For repository-wide reviews, follow `docs/agents/AUDITING.md`.

## Multi-agent continuity

Repository state must be understandable without relying on the previous chat session.

When a long-running task needs persistent state, use a concise task plan and handoff/status document as described in:

- `docs/agents/PLANNING.md`
- `docs/agents/HANDOFF.md`

At the start of a new run, reconstruct the current state from the repository and those task documents rather than relying on memory.

The normal loop is:

**understand → decide → implement → validate → review → update handoff if needed → continue**

Do not keep a permanent phase-by-phase diary in a status file; Git history already provides the changelog.
