# 1910 feature program — status

Branch: `features-for-1910`. This bounded prerequisite started from the preserved
Phase 9 documentation-only HOLD checkpoint
`0e47984d31b36e2168adb5f6ceb245f63b6a596a`; local/remote HEAD matched exactly and
the worktree was clean before changes. Accepted Phase 1–8 remains
`9741a5710f1378948e08e1674c246bb7841287fe`, including the Greece lifecycle refinement.

**Country fixed-cap prerequisite: PASS-ready for independent review. Phase 9 remains HOLD;
production country import remains 0/18. Phase 9 is not PASS-ready.**

## Representation and compatibility

Country JSON optionally contains `resource_caps`, for example
`{"steel": {"max": 100}, "influence": {"min": 0, "max": 100}}`.
`CountryConfig`, template construction/seeding, `Country`, `build_country`,
database commit/normalize/reload and snapshot recovery preserve this mapping.
The shared `ResourceCapConfig` validates/coerces bounds and serializes canonical
JSON. Nonempty country ratios, unknown properties, reserved military pool names,
malformed mappings and contradictory fixed bounds (including inherited bounds)
are rejected; failed load/recovery preserves the original state/file. Empty
`per_resource` from the shared model's JSON round trip is accepted and omitted
from persisted country definitions. Null/unset bounds inherit defaults.

No schema migration fabricates country limits: a missing field remains missing,
empty mappings remain harmless, and template records omit an unconfigured field.
Startup seeding does not resurrect an Admin-removed country override.

`domain/economy.effective_resource_caps` is the single merge boundary, called
inside `enforce_caps`: only explicitly configured country fixed min/max values
replace corresponding global/default values. Other resources, the opposite fixed
bound, global dynamic ratios and modifiers remain intact. Country fixed limits
are applied before resource-derived ceilings, so newly capped steel/oil cannot
leave regular military pools above their effective ratio limit. No global mapping
is mutated and no country names/political predicates appear in cap implementation.

## Enforcement and accounting audit

| Existing authority / caller | Country-cap integration |
| --- | --- |
| `domain/moves.resolve_move` | Production, Control Decisions and Scheduled Campaign Effects retain end-of-move enforcement/reconciliation through `enforce_caps`. |
| `application/moves.MoveService` | Opening/event Trigger callback no longer skips country caps when the global mapping is empty. Due v1 Trigger batches retain their existing final-batch cap timing. |
| `application/admin_resources` / `utils.enforce_caps` | Country model carries overrides; single/bulk adjustment, policy normalization and country extra-resource assignments use the same engine. Omitted-cap legacy callers retain their old behavior for unconfigured countries. |
| `application/trades.TradeService` | Each side's record resolves its own effective policy before applied facts; requested offers/completion accounting and retry behavior remain unchanged. |
| `application/countries.CountryService` | Fixed Deals use their existing staged cap check: a clipped output rejects the entire exchange, without cost, purchase count or facts. Country-capped construction uses the same rejection policy and a localized player alert. |
| `domain/effects.apply_effects` / `application/resolutions` / committed Trigger dispatch | For countries with overrides, an outside-move effect bundle uses the existing cap engine before publishing facts/dispatching dependent counters. Move effects remain deferred to the existing move boundary. Legacy outside-move bundles for unconfigured countries keep their previous deferred behavior. Exact sets use the same policy. |
| `scripts/phase3_benchmark` direct engine callers | Full existing benchmark plus a 25-country override variant exercised the shared engine; no separate runtime cap path. |

Global happiness, division/ship ratios and cap multipliers remain defaults for
countries with unrelated steel overrides. Fixed/dynamic military caps touch only
regular pools; exempt pools, aggregate exact assignment, ordinary losses and
mandatory WT losses retain accepted semantics. Requested facts remain immutable
requests; applied facts reflect cap haircuts (or floors) before dependent counters
consume them. Cap-policy changes are configuration/recovery operations, not
resource-gain events: when an edit normalizes balances it uses the existing
recovery cutover and creates no gameplay reward or political transition.

## Admin editing

Admin → Resource caps → Country limits offers a paginated country selector,
country overrides, add-resource, set/clear minimum and maximum, and removal.
Detail shows global defaults, country bounds and merged effective bounds/ratios.
Clearing a bound/removing a definition restores the applicable default; increasing
a maximum does not refund previously clipped balances. EN/UK Help explicitly
keeps political status human-adjudicated and explains manually updating a cap
after the human gameplay decision (45 → 85 is an example, not imported data).

`CountryResourceCapService.edit` checks the live Admin role and expected country
policy/global defaults inside the database transaction. View-scoped opaque tokens,
actor-bound text continuation and normal privileged routers reject expired or
unauthorized controls. Definition, balances and recovery metadata save atomically;
write errors restore memory and disk. Concurrent edits have one winner and one
stale response. Invalid bounds leave the edit prompt available for correction.

## Canonical source-cap audit

Reviewed `Svitova_Burya_Countries.md`, `Countries_to_implement.md`, both relevant
accepted reconciliation/correction sources and the full manual tracker.

| Source location in `Svitova_Burya_Countries.md` | Classification / prerequisite sufficiency |
| --- | --- |
| Austria-Hungary starting steel, line 263: max 200 | Fixed country maximum, supported. |
| Belgium starting steel, line 1975: max 100 | Fixed country maximum, supported. |
| Poland starting steel, line 2493: max 85 | Fixed country maximum, supported. |
| UNR starting steel, line 2186: 45 / 80 | Human-established political status; operator can update a fixed cap. No inference/automatic transition. |
| Hungary starting steel, line 2354: 45 / 85 | Same human-operated fixed cap update. No initial values imported. |
| Britain Imperial Influence, lines 1037–1091: 60/100 and 0–100 bands | Extra-resource fixed range supported by the same representation; thresholds remain the accepted Trigger definitions. No production range imported here. |
| Austria-Hungary soldiers at half steel, line 243 | Already supported by the existing dynamic ratio/modifier system; not a new fixed-cap type. |
| Hungary factories max 2, line 2349; `Віденський контроль`, line 2337 | Construction/political/Spirit restriction remains manual (`MANUAL_MECHANICS.md`, Hungary). Generic bounds could store an independently authorized fixed limit, but this goal does not automate these restrictions. |
| German conversions ≤2; Russia construction ≤2; Serbia battle restoration ≤30; Insurgent factory prohibition/unlimited soldiers | Manual/deferred conversion, construction, combat or Spirit rules. Not imported or newly enforced. |

No materially different unsupported **non-manual fixed resource cap** was found.
Percentages/goals, combat efficiency, per-use/per-move counts and manual political
or construction prose were not converted into automatic caps. The prerequisite
addresses the accepted Phase 9 gap without importing any campaign definitions.

## Validation

- Pre-change relevant cap/persistence/Phase 8 baseline: **95 passed**. The three
  shared-cap characterization tests passed before the engine was changed.
- Broad focused cap/config/persistence/Admin/economy/trade/effect/Trigger/
  Resolution/Phase 8/contracts gate: **399 passed**. Final focused cap/Admin/
  persistence/modifier/Phase 8/i18n/architecture/Trigger counter gate:
  **202 passed**.
- Final full hermetic `.venv/bin/python -m pytest -q`: **1090 passed in 22.09s**.
  This includes the relevant D + E + T + P + O + U + S regression coverage,
  requested/applied floor and ceiling facts, rollback and retry paths, legacy
  outside-move boundaries, v1 Trigger batch timing, and opening Trigger floors
  before subsequent gains/counter consumption.
- Final `.venv/bin/python scripts/run_game_simulation.py --json`: **PASS**,
  unchanged legacy final-state digest
  `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`.
  Phase 7 scenarios passed; zero real remote downloads/uploads.
- `.venv/bin/python -m compileall -q bot scripts tests`, all **8 tracked JSON**
  parses, i18n/callback/command/architecture contracts and `git diff --check`
  passed. Production `config.json`, fixtures and canonical game sources are
  unchanged; production country import is still **0/18**.
- Full `scripts/phase3_benchmark.py` and its 25-country override variant
  completed. Final hot-path rerun used 31 cap iterations, 15 pure moves and
  9 committed moves after warmups, without external services:

  | 25-country scenario | All-country caps median / p95 | Pure move median / p95 | Committed move median / p95 |
  | --- | --- | --- | --- |
  | Existing defaults | 0.596 / 0.776 ms | 886.448 / 933.276 ms | 1059.142 / 1086.277 ms |
  | Fixed overrides | 0.943 / 1.228 ms | 922.842 / 939.853 ms | 1124.526 / 1155.003 ms |

  Effective merging adds about 0.35 ms to a 25-country cap pass in this local
  diagnostic. Move timings include the full scenario and vary between runs;
  these measurements are local regression evidence, not production latency
  guarantees. The no-override resolver retains its original-mapping fast path.

## Next bounded step

Stop for independent review after committing/pushing this prerequisite and
verifying remote HEAD. Independent acceptance of this primitive is required
before a separately authorized Phase 9 import run.
Do not resume import in this goal. Do not start Phase 10, final program validation/
refinement/operator reconciliation, PR, merge, deploy, or changes to `main`.
