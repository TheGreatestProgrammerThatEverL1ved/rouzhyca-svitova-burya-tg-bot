# Country mechanics audit — status

Current state: **Goal B — PASS-ready for independent review**; [current handoff](../1910-features/CAMPAIGN_SYNC.md).
Goal A independently accepted at `50dd31bec29fdf785d1bad9ba988a33c147e9a74`.
The audit history below predates implementation; current sources/corrections and Goal B override historical empty Belgium placeholders.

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
- Manual-only questions retained for Goal C: tactic loss percentages and Greece 8 Greece-at-war exception.

## Important engine finding
At the original audit checkpoint, `state_changes.py` lacked exact assignment.
The accepted implementation now provides generic exact-set effects for values such as:
- `soldiers = 0`
- `military_factories = 0`

Do not emulate exact-set with oversized negative deltas.

## Step 8 result
Canonical corrected source:
- `docs/game-rules/Svitova_Burya_Countries.md`
- merged cleanly through PR #221;
- 18 country/faction sections;
- 249 level-3 headings;
- USA's two National Spirits split;
- Greece decision 5 restored as its own heading;
- frozen source corrections applied;
- manual/non-automated effects preserved;
- Goal B supersedes the original empty Belgium 12/13 placeholders (see current corrections).

## Step 9 result
Agent implementation contract:
- `docs/game-rules/Countries_to_implement.md`
- defines source precedence and ambiguity handling;
- defines multi-country ownership migration and UX;
- defines reusable deferred branches/approvals/failure semantics;
- defines Trigger v1/v2 boundaries and future extensibility;
- defines National Spirit state, cap-exempt units, `can_trade`, exact assignments, richer conditions, WT thresholds and long-war handling;
- records non-trivial country-specific automatic/manual splits;
- requires in-bot Admin help for every non-obvious system;
- records commit-history hygiene for the long-lived `features-for-1910` branch.

## Step 10 result
Active implementation roadmap:
- `docs/tasks/1910-features/PLAN.md`
- dependency-driven rather than country-driven;
- all phases remain on `features-for-1910`;
- independent review gates between phases;
- history-hygiene gate before final PR.

Active implementation handoff:
- `docs/tasks/1910-features/STATUS.md`

## Next workflow steps
1. Phase 1 — multi-country ownership and controller model is complete; `Брати по короні` conflict priority remains manual under resolved Q2. Independently review the Phase 1 checkpoint.
2. Continue with Step 2.1 — decision consumption history and atomic move boundary — after that review, following the accepted roadmap's review gates.
3. Import country data only after the required generic primitives are stable.
4. Run final 1910 system validation.

## Ambiguity rule
At every future step, if any source/game/implementation/UX behavior is ambiguous, ask the user before writing or implementing it.

No production country mechanic code or country database content has been implemented by this audit.
