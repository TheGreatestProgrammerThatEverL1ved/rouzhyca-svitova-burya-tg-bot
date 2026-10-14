# R15-B2: complete pytest refactor audit

Discovery only, reviewed **2026-10-14** at
`1100fc70e31005a3c9ae661a9a6a56188169bb0d` on `features-for-1910`.
No tests, helpers, fixtures, configuration, dependencies, production code or game
artifacts were changed. This audit proposes work for independent review; it does
not authorize cleanup, a dependency correction, the next roadmap phase or deployment.
The scope follows [roadmap #223](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/223)
and the operator's R15-B2 discovery instructions.

## Evidence and interpretation

Inspected **115 modules / 1,250 collected test functions / 2,736 cases**, including
parameter decorators, assertion/call structure, delegated test helpers, fixtures,
imports and the relevant current implementation boundaries. Static inspection was
cross-checked against actual pytest nodes, rather than counting decorators or
assuming historical names imply obsolete behavior. All top-level test functions
in those modules are collected. The complete module disposition is below.

[The candidate CSV](test_refactor_candidates.csv) contains **343 function rows /
1,480 represented cases across 70 modules**. Every row names an existing function;
`parameter_cases` counts its collected instances, including fixture parameters;
1 means one collected case. Internal loops are described separately and are not
inflated into pytest cases. Each family appears once under its primary concern.
The other **907 functions / 1,256 cases** have no identified cleanup concern and
are KEEP. CSV KEEP rows explicitly record investigated suspicions that did not
justify removal.

| Proposal | Candidate functions | Represented cases | Meaning |
| --- | ---: | ---: | --- |
| KEEP | 59 | 514 | Valuable current behavior; optimize setup only where identified. |
| GENERALIZE | 250 | 710 | Preserve behavior; replace campaign inputs, historical naming or oversized setup. |
| MERGE | 29 | 251 | Consolidate assertions/setup or separate parameter dimensions after proving parity. |
| RETIRE | 5 | 5 | Exact campaign/source-text oracles without unique functional execution. |

**1,480 is not a deletion count.** GENERALIZE includes valid generic regressions
whose only problem is historical naming. A replacement column saying “partial”,
“add” or “port” identifies a coverage gap, not permission to delete the source.
Shared helper similarity and matching exception types are insufficient equivalence.

## Counts and runtime evidence

Full execution timings below are **existing B1 measurements**, documented in
[TEST_SUITE](TEST_SUITE.md) and [the module timing inventory](test_suite_inventory.csv),
not newly reproduced B2 passes. They were measured on the same Linux/Python 3.12.3,
pytest 9.0.2, i7-7700HQ/eight-logical-CPU host within B1. No expensive full suite
was run for this documentation audit.

| Measurement | Cases | Elapsed seconds |
| --- | ---: | ---: |
| Current full serial, recorded B1 | 2,736 | 546.78 |
| Current full, four workers, recorded B1 | 2,736 | 194.51; paired repeat 165.78 |
| Core, four workers, recorded B1 | 694 | 37.63 |
| Edge, four workers, recorded B1 | 2,042 | 136.38 |
| Fresh B2 collection only | 2,736 | 4.39 |

The retained per-module **setup + call + teardown** totals sum to **543.866 s**;
that quantity differs from elapsed wall time. The inventory has no individual
function/fixture phase timings, so CSV runtime notes give module totals and
source-based cost hypotheses, not invented per-function measurements. Worker
variation prevents a stable parallel speed guarantee. Do not compare absolute
seconds with the older R15-A machine.

## Highest-impact opportunities

Rows below are disjoint module groups; their recorded costs are ceilings on
possible savings, not savings forecasts. Order weighs expected benefit and risk.

| Priority | Scope and existing serial phase cost | Proposed change; risk |
| --- | --- | --- |
| 1 | `test_database_delete_backup`: **83.095 s**, 84 cases | Separate failure/invalid-token branches from 3-mode × 2-language routing; retain all-mode success and EN/UK feedback. High risk: never weaken backup-before-delete, token consumption, rollback or unchanged state/files/caches/jobs. |
| 2 | Alpha delivery/display/losses, Italy deadline, Britain fleet, France rendering, deferred association and phase-8: **114.900 s** | Replace full campaign mechanics with small generic worlds; port unique timing/identity/payment/delivery conjunctions first. High regression risk; historical names do not prove duplicates. Alpha infrastructure/navigation are additional cheap naming candidates. |
| 3 | `test_1910_upload` + `test_1910_players`: **52.008 s** | Keep a small real populated-artifact upload/restart smoke; make failure payloads synthetic. Replace repeated per-player menu routes with exhaustive data relationships plus representative routed ownership/language checks. Preserve all-mode import and initial operator access. |
| 4 | Private-chat boundary + trade startup: **69.244 s** | Minimize eager sandbox/application construction and separate orthogonal language/mode matrices from malformed-origin/record branches. High security/recovery risk; keep real dispatcher and real scheduler execution. |
| 5 | Testing/Showcase modes, localization, trades, seed, sandbox roles, import preflight: **99.561 s** | One shared runtime contract, small injected seed where fidelity is irrelevant, compact bilingual definitions; preserve independent seed validators, all six transitions and mode-specific reset/authority semantics. |
| 6 | Game/modern simulations + SysAdmin diagnostics: **45.877 s** | Profile repeated real worker invocations; retain actual diagnostics isolation and deterministic runs. These test a public diagnostic feature, so gameplay E2E cannot replace them wholesale. |

**Planning estimate, not a target or measurement:** these changes could remove
roughly **200–400 net collected cases (7–15%)** after replacement coverage and save
about **100–180 serial seconds (18–33%)**. A resulting serial run might be
**367–447 s on the B1 host**; replacement integration tests could reduce the gain.
These estimates assume smaller worlds and reduced redundant cross products, not
fewer safety branches, skipped Edge checks or production persistence shortcuts.
They are not additive per-CSV-row estimates. No parallel-runtime estimate is
credible before implementation measurements. Renaming alone saves zero cases/time;
the five RETIRE rows alone cannot materially accelerate this suite.

## Specificity, overlap and fixture findings

- Real campaign coupling remains outside country-named files: alpha display and
  delivery, deferred association, the Greece contribution case, and
  `test_strict_payments::test_new_bootstrap_payment_conditions_do_not_migrate_installed_definitions_or_pending_sources`.
  The latter still uses the 22-entry `PAYMENT_BALANCES` ledger to reconstruct an
  older campaign. Replace it with a synthetic old/new installed definition;
  preserve accepted payment snapshots and atomic retry.
- `campaign_fixture.py` already shares immutable session-scoped template bytes;
  each requesting test gets its own config, local file, Database and lock. Do not
  claim every consumer rebuilds the template. Italy's separate function fixture
  does initialize the full real bundle for every requesting case. Both patterns
  carry needless country/definition breadth through generic move calculations.
- `test_private_chat_boundary.routed` eagerly activates/populates **all three**
  databases and initializes a real application. Backup tests import this fixture;
  `test_1910_upload.upload_env` independently initializes both sandboxes. A rejection
  before routing rarely needs that entire world. Share builders or immutable
  seed bytes, never mutable Database/app/lock/session objects across cases.
- `test_trade_startup.startup` creates real PTB/JobQueue applications per case;
  some tests build additional restart applications. Keep a real delayed-start
  misfire regression; a fake timeout callback cannot prove scheduler behavior.
- Showcase localization is also campaign specificity: 12 exact faction-reward
  cases, 12 unfunded faction cases, six factions in both languages, and repeated
  workflow/accounting trajectories. Keep native language/override/immutable-label
  behavior with synthetic definitions; retain seed-specific schema validation.
- Phase/P0/alpha suites contain live generic regressions. In particular,
  phase-1 persistence protects nested extension compatibility, P0 protects
  transactional authority and complete detail navigation, and alpha infrastructure
  already uses synthetic worlds. Move/rename their capabilities, not their bugs.
- The phase-6 callback gate pins **377 AST expressions to a hash**. Retire that
  historical syntax oracle while preserving explicit routes/tokens/byte limits.
  Its exact main-function whitelist and 400-line budget should become meaningful
  composition checks. Several import scanners overlap; merge the **union** of
  forbidden imports, including phase-6's `bot.telegram` prohibition, rather than
  dropping a stricter variant.
- Large cheap matrices are often justified: 21 bootstrap freshness collections,
  25 malformed exempt outputs, ten durable Spirit reference locations, Boolean
  privacy trees and UTF-16/entity pagination cases test distinct paths. CSV KEEP
  records guard against optimizing solely by parameter count. Expensive matrices
  should first separate rendering dimensions from engine failures; actual mode
  directions, storage aliases and current authority are not interchangeable.
- No current collected test reads Markdown prose or the five historical fidelity
  CSVs under `tests/fixtures/`; those files are unconsumed test assets, not pytest
  cases. There is therefore no remaining pure **Documentation-only** row. Exact
  country payloads, source substrings, Help country wording and source hashes
  remain candidates. Runtime Help grammar, i18n placeholders and manual metadata
  are product behavior and must survive. Example JSON load safety is distinct
  from prose fidelity and is cheap enough to keep.

Shared helpers were traced through `campaign_fixture.py`,
`capability_test_support.py`, `telegram_html_assertions.py`, both conftests and
cross-test imports. A later helper extraction must account for the
delivery → deferred-association → display/P0 helper chain, metadata recovery's imported
presentation helpers, contribution/strict-payment imports from foreign-condition
tests, and the Testing/Showcase helper chain. Imported test functions must not
accidentally become new collected cases. Preserve autouse environment and audit-log
isolation; do not turn logging/mirroring off globally to improve timings.

## Proposed architecture and non-negotiable coverage

Use descriptive capability suites at three levels: pure domain contracts;
transactional integration with small temporary JSON aggregates; and actual
Telegram routing with fake transports. Keep a small connected EN/UK E2E layer
based on the existing capability scenario, plus the real artifact smoke and a
few real runtime/scheduler/diagnostic boundaries. Test supported generic
compositions, not every country's numbers or every route in every full campaign.

Keep Core/Edge disjoint and exhaustive using the existing manifest/hook/checker.
Core retains representative startup, import, privilege, persistence, three-mode,
locale and gameplay success/rejection paths. Edge retains remaining distinct
failure, compatibility, race and stress paths. A lower Core time is not full-suite
simplification; no work is saved by merely moving tests to Edge.

Before removing source cases, prove retained coverage of local atomic authority;
unchanged memory/disk on failure; best-effort asynchronous mirroring and recovery;
Normal/Testing/Showcase isolation; stable IDs/revisions and immutable accepted
sources; once-only facts/receipts/counters; late live permissions/ownership;
strict versus clamped payments and regular/exempt pools; fixed/ratio caps and
requested/applied reconciliation; Decision N+1 and opening timing; foreign
condition privacy/approval contributions; trade signature/expiry/startup races;
EN/UK, callback limits and complete UTF-16-safe HTML delivery. Keep failure
notification behavior and retry safety. Built-in WT and long-war rules are
current generic functionality, not obsolete campaign prose. Human adjudication
must not acquire automatic effects through a replacement fixture.

## Suggested next-goal batches and decisions

1. After independent review, remove the five content/syntax oracles, consolidate
   import scanners with their union contract, and extract only needed support
   helpers. Generalize country/phase naming without deleting distinct behavior.
2. Replace the eight expensive campaign-coupled modules and remaining embedded
   campaign cases with small synthetic definitions. Add the missing conjunctions
   identified in the CSV before retiring their originals; consolidate delivery
   stress into focused paging/retry tests plus one routed ordering trajectory.
3. Review the high-risk backup/ingress/import/startup scenario tables, then shrink
   repeated worlds and orthogonal matrices. Retain the actual real-artifact,
   dispatcher, scheduler and atomic failure boundaries.
4. Consolidate shared mode contracts and Showcase localization/accounting walks;
   review diagnostic repeated invocations separately. Update Core selection and
   rerun focused checks, mode integrity and the complete hermetic suite for each
   implementation batch; measure before/after counts and elapsed times on one host.

No decision blocks this audit. Before implementation, the reviewer should choose
the batch scope and approve concrete matrix replacements, particularly the
all-mode backup/import and shared-origin checks. Decide whether exact campaign
builder/faction fidelity belongs in optional offline artifact review rather than
pytest, while retaining generic builder/seed validation. The roadmap's
`requirements.in` developer-dependency mismatch is real follow-up scope, explicitly
excluded here; no arbitrary ≤500-case target is assumed.

## Complete module disposition

All names below are `tests/<name>.py`. F/C means total collected functions/cases;
CSV F/C counts only candidate rows. K/G/M/R count candidate functions proposed
KEEP/GENERALIZE/MERGE/RETIRE. **All functions outside the CSV remain KEEP**; `0/0`
means no concern found, not uninspected. This includes the current import,
security, persistence, schema, engine, UI and diagnostics boundaries.

| Module | F/C | CSV F/C | Candidate disposition |
| --- | ---: | ---: | --- |
| `test_1910_players` | 2/3 | 2/3 | G1, M1 |
| `test_1910_upload` | 7/40 | 7/40 | G5, M2 |
| `test_admin_authorization_boundaries` | 5/5 | 0/0 | KEEP generic |
| `test_admin_campaign_effects` | 8/26 | 1/14 | K1 |
| `test_admin_campaign_modifiers` | 5/6 | 0/0 | KEEP generic |
| `test_admin_country_caps` | 7/14 | 0/0 | KEEP generic |
| `test_admin_globals` | 10/18 | 0/0 | KEEP generic |
| `test_admin_help` | 4/4 | 1/1 | G1 |
| `test_admin_i18n_default_language` | 2/2 | 0/0 | KEEP generic |
| `test_admin_modifiers` | 8/12 | 0/0 | KEEP generic |
| `test_admin_multi_country_assignment` | 11/11 | 1/1 | R1 |
| `test_admin_resource_adjust` | 8/8 | 0/0 | KEEP generic |
| `test_admin_selector_identity` | 15/49 | 2/21 | K2 |
| `test_admin_spirits` | 10/13 | 1/1 | G1 |
| `test_admin_tokens` | 6/6 | 0/0 | KEEP generic |
| `test_admin_triggers` | 25/29 | 2/4 | G2 |
| `test_alpha_action_delivery` | 10/22 | 10/22 | G10 |
| `test_alpha_campaign_display` | 9/19 | 9/19 | G9 |
| `test_alpha_infrastructure` | 15/62 | 15/62 | G15 |
| `test_alpha_navigation` | 1/2 | 1/2 | G1 |
| `test_alpha_resource_losses` | 7/30 | 7/30 | G7 |
| `test_application_services` | 12/23 | 2/13 | K1, M1 |
| `test_approval_contribution_timing` | 25/64 | 3/20 | M3 |
| `test_artifact_schema` | 1/1 | 1/1 | K1 |
| `test_britain_fleet_reconstruction` | 10/22 | 10/22 | G9, R1 |
| `test_campaign_baselines` | 9/17 | 9/17 | K1, G7, M1 |
| `test_campaign_bootstrap` | 35/125 | 4/63 | K4 |
| `test_campaign_effects` | 14/22 | 0/0 | KEEP generic |
| `test_campaign_modifiers` | 21/40 | 1/15 | K1 |
| `test_cap_exempt_deals` | 18/100 | 3/63 | K2, M1 |
| `test_cap_exempt_queries` | 9/17 | 0/0 | KEEP generic |
| `test_cap_exempt_units` | 20/23 | 0/0 | KEEP generic |
| `test_capability_e2e` | 2/3 | 0/0 | KEEP generic |
| `test_capability_workflows` | 10/14 | 0/0 | KEEP generic |
| `test_completed_trades` | 9/11 | 0/0 | KEEP generic |
| `test_config_admin_parsing` | 2/2 | 0/0 | KEEP generic |
| `test_control_decision_edit_menu` | 10/22 | 0/0 | KEEP generic |
| `test_country_creation` | 5/6 | 1/2 | K1 |
| `test_country_resource_caps` | 33/44 | 5/12 | K1, M3, R1 |
| `test_database` | 14/14 | 1/1 | M1 |
| `test_database_delete_backup` | 4/84 | 4/84 | G4 |
| `test_decision_approvals` | 21/27 | 6/11 | G6 |
| `test_decision_branches` | 21/33 | 1/2 | G1 |
| `test_decision_history_moves` | 12/12 | 0/0 | KEEP generic |
| `test_decision_selection_privacy` | 12/53 | 3/27 | K2, M1 |
| `test_decision_target_slots` | 23/27 | 1/5 | G1 |
| `test_deferred_decision_association` | 6/13 | 6/13 | K3, G3 |
| `test_domain_rules` | 14/14 | 1/1 | M1 |
| `test_event_facts` | 13/13 | 0/0 | KEEP generic |
| `test_fixed_deals` | 17/24 | 1/8 | K1 |
| `test_france_country_rendering` | 3/8 | 3/8 | G3 |
| `test_game_simulation` | 5/5 | 5/5 | K2, G3 |
| `test_i18n` | 8/8 | 3/3 | G3 |
| `test_i18n_contract` | 7/7 | 0/0 | KEEP generic |
| `test_italy_futurism_deadline` | 13/26 | 13/26 | G12, R1 |
| `test_keyboards` | 12/12 | 0/0 | KEEP generic |
| `test_language_command` | 4/4 | 0/0 | KEEP generic |
| `test_logging_utils` | 9/9 | 0/0 | KEEP generic |
| `test_main_helpers` | 12/12 | 0/0 | KEEP generic |
| `test_main_roles_rules` | 3/3 | 0/0 | KEEP generic |
| `test_manual_action_recovery` | 4/41 | 4/41 | K3, M1 |
| `test_modern_game_simulation` | 10/20 | 3/10 | K3 |
| `test_ownership` | 24/25 | 0/0 | KEEP generic |
| `test_p0_safety_and_details` | 13/29 | 13/29 | G13 |
| `test_persistence_boundary` | 8/9 | 0/0 | KEEP generic |
| `test_phase1_gameplay` | 9/10 | 9/10 | G9 |
| `test_phase1_persistence` | 4/4 | 4/4 | G4 |
| `test_phase2_admin_authoring` | 14/16 | 14/16 | G14 |
| `test_phase6_architecture` | 6/6 | 6/6 | G4, M1, R1 |
| `test_phase8_acceptance` | 14/26 | 14/26 | G14 |
| `test_player_adapters` | 5/10 | 1/1 | M1 |
| `test_player_country_flows` | 10/15 | 0/0 | KEEP generic |
| `test_player_import_preflight` | 7/16 | 7/16 | G7 |
| `test_private_chat_boundary` | 7/36 | 7/36 | K2, G5 |
| `test_r2_recovery` | 17/93 | 3/68 | K2, M1 |
| `test_r2_storage` | 9/9 | 0/0 | KEEP generic |
| `test_registration` | 9/9 | 0/0 | KEEP generic |
| `test_remote_mirroring` | 10/11 | 0/0 | KEEP generic |
| `test_reserved_country_name` | 9/17 | 0/0 | KEEP generic |
| `test_resolution_foreign_conditions` | 17/50 | 1/13 | K1 |
| `test_resolutions` | 25/29 | 0/0 | KEEP generic |
| `test_resource_cap_safety` | 17/107 | 6/77 | K4, M2 |
| `test_resource_caps` | 5/5 | 0/0 | KEEP generic |
| `test_resource_filters` | 7/7 | 0/0 | KEEP generic |
| `test_resource_formatting` | 13/13 | 2/2 | G2 |
| `test_runtime_config` | 4/4 | 0/0 | KEEP generic |
| `test_sandbox_role_isolation` | 8/24 | 8/24 | K1, G7 |
| `test_showcase_localization` | 17/81 | 17/81 | K2, G13, M2 |
| `test_showcase_mode` | 15/54 | 15/54 | K1, G14 |
| `test_showcase_trades` | 3/16 | 3/16 | G3 |
| `test_spirit_authoring` | 4/4 | 0/0 | KEEP generic |
| `test_spirits` | 15/35 | 2/20 | K2 |
| `test_strict_payments` | 6/69 | 4/66 | K2, G1, M1 |
| `test_structured_conditions` | 14/28 | 1/13 | K1 |
| `test_suite_modes` | 2/2 | 0/0 | KEEP generic |
| `test_sysadmin_operations` | 4/5 | 2/2 | M2 |
| `test_sysadmin_self_test` | 11/21 | 2/6 | M2 |
| `test_telegram_markdown` | 8/40 | 3/33 | K3 |
| `test_test_mode` | 14/18 | 14/18 | G14 |
| `test_testing_seed` | 8/46 | 8/46 | K3, G4, M1 |
| `test_tradable_resources` | 3/3 | 0/0 | KEEP generic |
| `test_trade_access` | 15/24 | 2/6 | G2 |
| `test_trade_creation` | 2/2 | 0/0 | KEEP generic |
| `test_trade_logging` | 1/1 | 0/0 | KEEP generic |
| `test_trade_multi_country` | 25/28 | 0/0 | KEEP generic |
| `test_trade_notifications` | 3/3 | 0/0 | KEEP generic |
| `test_trade_startup` | 17/62 | 17/62 | K2, G15 |
| `test_trigger_counters` | 18/24 | 0/0 | KEEP generic |
| `test_trigger_dispatch` | 14/29 | 1/11 | K1 |
| `test_trigger_sources` | 19/40 | 1/8 | K1 |
| `test_triggers` | 14/16 | 1/1 | G1 |
| `test_typed_effects` | 20/45 | 1/8 | K1 |
| `test_utils` | 7/7 | 0/0 | KEEP generic |
| `test_war_occurrences` | 19/24 | 0/0 | KEEP generic |
| `test_wt_rules` | 14/23 | 1/8 | K1 |

## Audit validation

Fresh collection passed: **2,736 unique nodes**, exactly matching all 115 retained
module counts and the 694 Core / 2,042 Edge columns of the existing timing inventory.
AST function identities and each CSV family's parameter count match collection;
all 1,250 functions have a module disposition. All phase/alpha/P0/1910/country-named
families, real-campaign consumers and ≥8-case parameter families are accounted for.
Shared fixtures, internal loops and delegated helpers were inspected separately.

Validation run for this audit: collection, `scripts/check_test_modes.py`, CSV/node/
module/reference reconciliation, optional `scripts/check_documentation.py`, and
`git diff --check`. Only these two new audit documents are in the commit. No full
runtime suite, coverage/mutation run, targeted fixture profile or live service
check was run; functional equivalence and runtime savings remain implementation
acceptance work, not findings proven by this documentation change.
