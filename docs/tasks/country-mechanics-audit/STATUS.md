# Country mechanics audit — status

Current state: **STEP 8 COMPLETE — CORRECTED CANONICAL COUNTRY DOSSIER CREATED.**

## Completed
- Full source audit: 18 countries/factions, 247 level-3 mechanics/decision/spirit headings.
- Current generic engine capability audit.
- Multiple clarification/reconciliation rounds completed.
- Canonical 1910 EN/UK rulebooks updated.
- Global Tension rules finalized:
  - one-time thresholds;
  - 100% = Total War / Тотальна війна;
  - separate Admin-managed `world_war`;
  - persistent threshold unlocks;
  - automatic long-war turn-4+ happiness penalty.
- Final bot-vs-manual reconciliation frozen in `RECONCILIATION.md`.
- All explicit source corrections frozen in `SOURCE_CORRECTIONS.md`.
- Low-priority board created.
- Final manual-only second pass completed.
- `MANUAL_MECHANICS.md` created with permanent manual, temporary manual, low-priority manual, Admin Approval, country approval, and player-choice human-handled mechanics.
- Updated end-to-end workflow created in `WORKFLOW.md`.
- No known classification questions remain.

## Important engine finding
Current `state_changes.py` supports additive resource/global deltas, not exact assignment. Lenin's Ultimatum therefore requires a new generic exact-set effect for values such as:
- `soldiers = 0`
- `military_factories = 0`

Do not emulate exact-set with oversized negative deltas.

## Step 8 result
Canonical corrected source:
- `docs/game-rules/Svitova_Burya_Countries.md`
- implementation commit: `6b6b8f71693b98544ea81bf56cdd93a141210775`
- 18 country/faction sections;
- 249 level-3 headings;
- USA's two National Spirits split;
- Greece decision 5 restored as its own heading;
- frozen source corrections applied;
- manual/non-automated effects preserved;
- Belgium decisions 12/13 intentionally empty.

## Next workflow steps
1. Create agent-facing `Countries_to_implement.md` (Step 9).
2. Build implementation roadmap by generic capability/dependency.
3. Implement in bounded reviewed phases.
4. Import country data.
5. Upgrade Trigger v1 → Trigger v2 after v1 is stable.
6. Revisit low-priority items.
7. Run final country-system validation.

## Ambiguity rule
At every future step, if any source/game/implementation/UX behavior is ambiguous, ask the user before writing or implementing it.

No production country mechanic code or country database content has been implemented by this audit.
