# 1910 feature program — status

Branch: `features-for-1910`. Accepted Phase 1–8 checkpoint:
`9741a5710f1378948e08e1674c246bb7841287fe`, including the Greece lifecycle
refinement, independently accepted by the current user goal. Local HEAD and
`origin/features-for-1910` both matched that SHA on 2026-10-01 before work;
the worktree was clean.

**Phase 9: HOLD on a newly verified country resource-cap capability gap.
Production import coverage remains 0/18. The previous Greece HOLD is resolved
and is not a blocker. Phase 9 is not PASS-ready.**

## Exact unsupported mechanic

The corrected canonical dossier's starting-resource sections specify different
iron (`steel`) maxima:

| Country | Canonical wording | Required maximum |
| --- | --- | --- |
| Австро-Угорщина | `Залізо: 130(200 max)` | 200 |
| Бельгія | `Залізо: 35(не можете мати більше ніж 100)` | 100 |
| Польща | `Залізо: 30(max 85)` | 85 |
| УНР | `Залізо: 25(45 max при Австро-Угорщині)(80 при незалежності)` | 45 / 80 according to human-established political state |
| Угорщина | `Залізо: 20(45 max при Австро-Угорщині)(85 при незалежності)` | 45 / 85 according to human-established political state |

Source: `docs/game-rules/Svitova_Burya_Countries.md`. These resource maxima are
not classified as manual or Phase 10 work by `MANUAL_MECHANICS.md`,
`RECONCILIATION.md`, `SOURCE_CORRECTIONS.md`, or `TODO_LOW_PRIORITY.md`.
The manual construction restrictions and political independence adjudication
remain separate; this finding does not authorize automating either.

Existing fixed caps are **global**, not country-specific:

- `Database.get_resource_caps` / `set_resource_cap` store one shared mapping.
- `bot/domain/economy.py:enforce_caps` uses that supplied mapping; only the
  dynamic division/ship caps have country multipliers.
- `CountryConfig` has no country resource-cap configuration.
- `SUPPORTED_MODIFIER_KEYS` and `normalize_spirit` have no fixed steel-cap
  primitive. A `steel_cap` Spirit or conditional modifier is rejected.
- `normalize_source` does not accept a general `resource_changed` Trigger
  source. Resource-gain counters are bounded gain-crossing mechanics, not a
  replacement for authoritative country cap enforcement.

## Isolated reproduction

Pure cap enforcement with the accepted happiness/divisions/ships mapping leaves
steel balances Belgium 135, Poland 130, Austria-Hungary 255, Germany 160 intact.
Adding shared `steel: {"max": 100}` changes **all four** to 100, including Germany.
Thus the existing fixed-cap configuration cannot preserve these distinct limits.

An additional real-service probe used `Database(..., remote_mirror=None)` in a
temporary directory, `TriggerService.save`, and `AdminResourceService.adjust_single`:

- `resource_gain`, threshold 1, `positive_applied_per_move`, `each_threshold`,
  all accepted gameplay resource-source kinds;
- condition acting-country steel >100; action exact-set steel=100;
- +100 steel from 35 reaches 100 through the authored Trigger;
- a subsequent legitimate +300 request raises
  `Trigger dependency limit at event:3 (probe)` and rolls the transaction back.

The workaround therefore rejects valid resource operations and scales with units
gained. Importing it would not faithfully implement a cap. No probe state or
temporary file was retained, and no production/test/engine configuration changed.

## Import representation and remaining acceptance

Proposed representation, not implemented: a narrow deterministic builder that
reads canonical Markdown country/decision/Spirit names, complete descriptions,
national goals and starting resources, combined with checked-in JSON definitions
for accepted executable mechanics. Production definitions must have source
references; the completeness audit must derive source coverage independently.
No Phase 8 fixture data has been copied as production import data.

All 18-country completeness, production normalize/reload/rendering, imported
behavior and simulation gates remain outstanding. Manual portions, Belgium 12/13,
unknown effects, resolved Q1–Q6, accepted Greece/Poland/Britain/Russia/Ottoman/USA/
Romania mappings, and deferred Phase 10 boundaries must be preserved.

## Validation

- Focused existing cap/modifier/Spirit/counter/Phase 8 baseline:
  `.venv/bin/python -m pytest -q tests/test_resource_caps.py tests/test_campaign_modifiers.py tests/test_spirits.py tests/test_trigger_counters.py tests/test_phase8_acceptance.py`:
  **130 passed in 3.96s**.
- The two isolated probes above reproduced the cap gap and counter rollback.
- Full hermetic baseline: `.venv/bin/python -m pytest -q`:
  **1032 passed in 16.81s**, including existing D + E + T + P + O + U + S,
  callback/command/i18n contracts and composed Phase 8 deterministic tests.
- `.venv/bin/python scripts/run_game_simulation.py --json`: **PASS**,
  legacy digest `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`,
  Phase 7 scenario included, zero remote downloads/uploads. This is an unchanged
  baseline simulation, not an imported-1910 acceptance result.
- `.venv/bin/python -m compileall -q bot scripts tests`: passed;
  all **eight tracked JSON files** parse; `git diff --check`: passed.
- No runtime scanning changed; no benchmark rerun is required for this
  documentation-only HOLD checkpoint.

No live Telegram, R2, Heroku, production database, or other remote runtime state
was touched. Only this handoff changes.

## Next bounded step

Stop for independent review of the country-specific resource-cap gap, as required
by the current goal's immediate-HOLD rule. A separately authorized and accepted
generic prerequisite is needed before resuming the complete Phase 9 import,
unless the user explicitly clarifies these source caps as manual. Do not silently
downgrade them, hard-code country logic, invent hidden state, or broaden the engine
inside Phase 9. Political-state changes must retain human adjudication.

Do not begin Phase 10, final validation/refinement/operator reconciliation,
history cleanup, PR, merge, deployment, or modifications to `main`.
