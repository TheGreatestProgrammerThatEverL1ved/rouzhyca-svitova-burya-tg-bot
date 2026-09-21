# Country mechanics audit — plan

Baseline branch: `refactor-v2`
Audit source: uploaded `Svitova_Burya_Countries.md`

## Goal

Inventory every country-specific Control Decision, National Spirit, National Modifier, and unique mechanic, then compare each effect/condition against the current generic bot engine.

Classify internally as:
- **Already representable** — current generic engine can express it without new production code.
- **Questionable** — requires user clarification or a decision on whether automation belongs in the bot.
- **Should not be implemented in bot** — intentionally admin/commander/political/map/battle/manual behavior.

Only Questionable and Should-not-be-implemented items will be surfaced in the final user-facing classification. Already-representable items remain in the internal inventory.

## Settled rules from the user

- Combat-tile/front-specific war modifiers are manual and should not be implemented.
- Most battle modifiers are manual unless clearly generic accounting.
- Unknown-effect decisions should exist in the bot with their description/availability but with no automated effect.
- Political effects such as casus belli, vetoes, protests, diplomacy, guarantees, political alignment, etc. are manual.
- Effects/conditions requiring choosing another country or that country's response/consent are manual.
- Full descriptions must preserve all manual/unimplemented effects; source effect text must not be lost.
- Austria-Hungary/Hungary multi-country player ownership is deferred until after mechanics classification.

## Workflow

1. Parse complete source and build normalized inventory.
2. Audit current generic engine.
3. Map every effect/condition to existing engine capabilities.
4. Ask all material clarification questions before any classification output.
5. Classify after user answers.
6. User confirms classification.
7. Then handle Austria-Hungary/Hungary ownership separately.

## Scope guard

Do not implement mechanics during this audit.
Do not change gameplay/schema/player-country ownership yet.
Do not silently reinterpret ambiguous wording.
