# Campaign Mechanics Refactor Status

## Goal

Remove legacy session-specific Global Rules and Passive Effects, then rebuild the useful capability as small generic campaign mechanics managed through the Telegram admin UI and persisted through the normal JSON/R2 boundary.

Detailed plan: `docs/tasks/campaign-mechanics/PLAN.md`.

## Baseline

- Branch: `refactor-v2`
- Task baseline commit: `aabc225b6948f1a10edbc7ea62df50913de74361`
- Previous repository-wide refactor and final validation were completed before this task began.
- Bilingual game rules and bot-scope guidance are present under `docs/game-rules/`.

## Current phase

**Phase 1 — Remove legacy campaign mechanics**

Phase 1 is intentionally allowed to remove the old Global Rules and old Passive Effects behavior. All unrelated core behavior remains protected.

## Key evidence behind the plan

- `config.json` currently includes prior-session examples such as `double_money_on_full_happiness`, `factory_wages`, and `global_unrest`.
- Global Rules are configuration-shaped hard-coding: behavior is implemented through exact named Python branches such as `double_money_on_full_happiness` in production and `broadcast_standard_trades` in move broadcasting.
- The legacy Passive Effects system has its own config/parser/runtime fallback, fixed schema, move application, result/broadcast plumbing, and a large admin editor.
- `bot/telegram/admin_rules.py` mixes four responsibilities: modifiers, resource caps, Global Rules, and Passive Effects.
- Resource caps are genuinely generic and should remain.
- Control Decisions already provide reusable pure condition/state-change behavior and should remain.
- Current modifier UI can accept arbitrary keys even though the domain consumes only a supported fixed set; this is planned for Phase 4 rather than Phase 1.

## Phase 1 acceptance summary

Before Phase 1 is accepted, verify that:

- Global Rules no longer have active config/bootstrap/runtime/domain/UI behavior;
- old Passive Effects no longer have active config/bootstrap/runtime/domain/UI behavior;
- legacy `rules` / `passive_effects` JSON does not crash startup or reactivate removed mechanics;
- prior-session checked-in examples/defaults are gone;
- resource caps, Control Decisions, globals, standard production/construction/trades, roles, localization, persistence, and R2 remain working;
- full hermetic suite passes with no external calls;
- no replacement Campaign Effects implementation has leaked into Phase 1.

## Execution policy

Use one fresh Codex session per phase. Do not combine later phases into the current run.

After each phase:

1. commit the bounded change;
2. record the accepted commit and validation here;
3. have the commit reviewed independently before starting the next phase;
4. update only remaining-work notes, not a verbose changelog.

## Accepted phases

None yet.

## Next phase after acceptance

Phase 2 — consolidate reusable pure condition/effect primitives from Control Decisions and related duplicated logic.
