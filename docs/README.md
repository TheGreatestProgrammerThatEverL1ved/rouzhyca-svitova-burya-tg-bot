# Documentation and sources of truth

## Repository engineering

[AGENTS.md](../AGENTS.md) defines engineering constraints. The current system is
explained by [ARCHITECTURE](ARCHITECTURE.md), [FEATURES](FEATURES.md),
[DATABASE](DATABASE.md) and [TESTING](TESTING.md). [OPERATIONS](OPERATIONS.md)
covers hosting/recovery; [SHOWCASE](SHOWCASE.md) describes the fictional demo;
[UX_BACKLOG](UX_BACKLOG.md) maps the completed UX-01–UX-13 work through G19.
[POSTGAME_BACKLOG](POSTGAME_BACKLOG.md) is the generic task inventory and
[POSTGAME_IMPLEMENTATION_PLAN](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
owns current branch/phase status and release boundaries. Neither authorizes work.
[The root README](../README.md) is the setup and
project overview.

## Completed 1910 campaign and provenance

[Third Svitova Burya — 1910](Games/Third-Svitova-Burya-1910/README.md) has one
canonical home. These remain the accepted historical campaign rules and human
responsibilities; they are not a task list for the next campaign:

| Document | Authority |
| --- | --- |
| [RULES_UK](Games/Third-Svitova-Burya-1910/RULES_UK.md) | Authoritative Ukrainian general game rules |
| [RULES_EN](Games/Third-Svitova-Burya-1910/RULES_EN.md) | Faithful English equivalent of the same rules |
| [COUNTRIES_HUMAN](Games/Third-Svitova-Burya-1910/COUNTRIES_HUMAN.md) | Complete Ukrainian country rulebook for players and human game administrators |
| [COUNTRIES](Games/Third-Svitova-Burya-1910/COUNTRIES.md) | Complete technical country reference for agents and administrators, including accounting and manual boundaries |
| [MANUAL](Games/Third-Svitova-Burya-1910/MANUAL.md) | Preserved 1910 human/operator responsibilities and automation boundary |
| [OPEN_QUESTIONS](Games/Third-Svitova-Burya-1910/OPEN_QUESTIONS.md) | Sole list of unresolved campaign-rule meanings; recommendations are not rulings |
| [RECONCILIATION](Games/Third-Svitova-Burya-1910/RECONCILIATION.md) | Source/correction provenance, accepted accounting notes and unresolved conflicts |

Both country documents describe the same accepted rules. Future accepted campaign-rule
changes must update **both COUNTRIES_HUMAN.md and COUNTRIES.md** in the same change,
with reviewed fidelity evidence and the relevant config/baseline checks.
The dossiers' explicit country exceptions supplement the general rules. Do not
silently resolve contradictions or treat human-only rules as automation requests.

## Machine data

Code, persisted runtime definitions and [config.json](../config.json) describe
what the bot executes. Documentation describes intended rules and the current
architecture; it cannot migrate a running game. Configuration supplies fresh
campaign definitions, then persisted state owns later edits and progression.
Pytest checks reusable engine behavior and campaign import/schema safety. Markdown
prose and source/correction ledgers are reviewed independently; they are not pytest
requirements. The tracked [1910 baseline](Games/Third-Svitova-Burya-1910/database.json)
is generated offline from the accepted bootstrap, without players/progression.
Testing has its own committed [player-free 1910 seed](../data/seeds/testing.json);
Showcase has its own [fictional seed](../data/seeds/showcase.json). The separate [player-populated snapshot](Games/Third-Svitova-Burya-1910/database_with_players.json)
adds 35 registered IDs in 18 countries without campaign progression, with initial
operator roles and password-free registration defaults. The three
mutable runtime databases are independent and Git-ignored; see DATABASE for paths.
The 1910 template does not authorize or automatically perform a Normal replacement.
Live data initialization and any further Goal D work remain separately authorized.

## Finding implementation and verification

| Need | Start here | Tests / supporting reference |
| --- | --- | --- |
| Routing, private-chat ingress and startup | [main.py](../bot/main.py), [chat_scope.py](../bot/telegram/chat_scope.py) | `tests/test_private_chat_boundary.py`, `tests/test_main_helpers.py` |
| Active DB, switching, roles and preferences | [runtime_database.py](../bot/runtime_database.py), [runtime_config.py](../bot/runtime_config.py), [sysadmin_roles.py](../bot/telegram/sysadmin_roles.py) | `tests/test_showcase_mode.py`, `tests/test_test_mode.py`, `tests/test_sandbox_role_isolation.py` |
| Transactions, compatibility and recovery | [database.py](../bot/database.py), [database_schema.py](../bot/database_schema.py), [persistence.py](../bot/persistence.py), [R2](../bot/storage/r2.py) | DATABASE, OPERATIONS; `tests/test_r2_recovery.py`, `tests/test_database_delete_backup.py` |
| Decisions, approvals and moves | [application services](../bot/application), [domain rules](../bot/domain), [Telegram workflows](../bot/telegram) | ARCHITECTURE; `tests/test_decision_selection_privacy.py`, `tests/test_approval_contribution_timing.py`, `tests/test_resolution_foreign_conditions.py` |
| Trades, signatures and restart expiry | [trade service](../bot/application/trades.py), [trade workflow](../bot/telegram/trades.py) | `tests/test_trade_startup.py`, `tests/test_showcase_trades.py` |
| Admin text examples and diagnostic naming | [text editor](../bot/telegram/admin_localization.py), [synthetic previews](../bot/telegram/text_preview.py), [diagnostic](../bot/telegram/sysadmin_self_test.py) | [G19 validation](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19); `tests/test_text_previews.py`, `tests/test_sysadmin_self_test.py` |
| Guided Deal/Trade drafts and quantity samples | [Deal editor](../bot/telegram/deal_editor.py), [definition save service](../bot/application/deals.py), [Trade workflow](../bot/telegram/trades.py) | [G18b validation](TESTING.md#guided-deal-and-trade-authoring-g18b); `tests/test_guided_deal_trade.py` |
| Guided Boolean condition authoring | [condition_editor.py](../bot/telegram/condition_editor.py), [admin_primitives.py](../bot/telegram/admin_primitives.py) | [G16a validation](TESTING.md#guided-boolean-condition-authoring-g16a); `tests/test_condition_editor.py` |
| Friendly target roles and binding previews | [role editor](../bot/telegram/target_role_editor.py), [shared presentation](../bot/telegram/target_presentation.py), [slot schema](../bot/domain/target_slots.py) | [G17b validation](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b); `tests/test_target_role_labels.py` |
| Guided Trigger sources and counters | [trigger_source_editor.py](../bot/telegram/trigger_source_editor.py), [Trigger editor](../bot/telegram/admin_triggers.py) | [G17 validation](TESTING.md#guided-trigger-source-and-counter-editor-g17); `tests/test_trigger_source_editor.py` |
| Contextual Admin Help and safe validation | [admin_help.py](../bot/telegram/admin_help.py) | [G16c validation](TESTING.md#contextual-admin-help-and-validation-g16c); `tests/test_contextual_admin_help.py` |
| Guided typed effects and optional option controls | [effect_editor.py](../bot/telegram/effect_editor.py), [option_editor.py](../bot/telegram/option_editor.py) | [G16b validation](TESTING.md#guided-typed-effects-and-option-controls-g16b); `tests/test_effect_editor.py` |
| Operator menus and country hub | [country hub](../bot/telegram/country_hub.py), [ownership previews](../bot/telegram/ownership_preview.py), [ownership service](../bot/application/ownership.py) | [G18 validation](TESTING.md#operator-menus-and-country-management-g18); `tests/test_operator_country_hub.py` |
| Admin selectors and cap edits | [admin_common.py](../bot/telegram/admin_common.py), [cap service](../bot/application/resource_caps.py) | `tests/test_admin_selector_identity.py`, `tests/test_resource_cap_safety.py` |
| Country Pending Player Choices | [resolutions.py](../bot/telegram/resolutions.py), [resolution_context.py](../bot/telegram/resolution_context.py), [country context](../bot/telegram/player_country_context.py) | [G12 validation](TESTING.md#country-return-context-for-pending-choices-g12); `tests/test_pending_country_context.py` |
| Admin resource adjustments | [Admin workflow](../bot/telegram/admin_countries.py), [resource service](../bot/application/admin_resources.py) | [G14 validation](TESTING.md#resource-adjustment-guidance-and-preview-g14); `tests/test_resource_adjustment_preview.py` |
| Effective modifier contributors | [assessment](../bot/domain/modifier_breakdown.py), [presentation](../bot/modifier_presentation.py), [My Country](../bot/telegram/country.py), [Admin modifiers](../bot/telegram/admin_economy.py) | [G15b validation](TESTING.md#effective-modifier-breakdown-g15b); `tests/test_modifier_breakdown.py` |
| Admin schedule/conditional previews | [effect editor](../bot/telegram/admin_campaign_effects.py), [modifier editor](../bot/telegram/admin_campaign_modifiers.py), [snapshot assessments](../bot/domain/campaign_preview.py) | [G15a validation](TESTING.md#schedule-and-conditional-previews-g15a); `tests/test_campaign_previews.py` |
| Admin Spirit saved/draft state | [admin_spirits.py](../bot/telegram/admin_spirits.py), [Spirit service](../bot/application/spirits.py) | [G13 validation](TESTING.md#national-spirit-saved-and-draft-state-g13); `tests/test_spirit_editor_state.py`, `tests/test_admin_spirits.py` |
| Player World Overview and My Wars | [world_overview.py](../bot/telegram/world_overview.py), [country.py](../bot/telegram/country.py) | [G11b validation](TESTING.md#player-world-overview-g11b); `tests/test_world_overview.py`, `tests/test_player_wars_ui.py` |
| Country-source review and campaign import schema | [RECONCILIATION](Games/Third-Svitova-Burya-1910/RECONCILIATION.md), [bootstrap](../bot/campaign_bootstrap.py) | `tests/test_artifact_schema.py`, `tests/test_campaign_bootstrap.py`; source/correction review remains separate |
| Complete player snapshot, routed upload and future live import | [DATABASE](DATABASE.md#separate-1910-player-snapshot), [PLAYER_IMPORT_READINESS](PLAYER_IMPORT_READINESS.md) | `scripts/build_1910_players.py`, `tests/test_player_snapshots.py`, `tests/test_database_upload.py`, `tests/test_artifact_schema.py` |

[TESTING](TESTING.md) supplies executable validation commands. The configured
1910 inventory is **18 countries / 202 Decisions / 38 Spirits / 17 Triggers /
10 Deals**; [DATABASE](DATABASE.md) distinguishes all source and runtime artifacts,
including the separately tracked 35-player snapshot. Runtime definitions may
have authorized edits and cannot be inferred from source inventories.

## Feature-branch implementation and notification boundary

The capabilities below are implemented on `post-2026-1910-refinement`. See the
plan's status table for review, `main`, deployment and activation evidence; none
of those states follows from a feature description or a passing test.

[G9](POSTGAME_G9_NOTIFICATION_DELIVERY_DESIGN.md) is the accepted design.
[G10a](POSTGAME_G10A_NOTIFICATION_CAPTURE.md) implements only durable pending WT
capture, explicit maintenance cutover and import isolation.
[G10b1](POSTGAME_G10B1_NOTIFICATION_TRANSPORT.md) adds validated transport-state CAS
persistence. [G10b2](POSTGAME_G10B2_NOTIFICATION_WORKER.md) implements the private
WT worker, Telegram adapter, automatic retries, process ownership and runtime
fencing on the feature branch. [G11-Pa](POSTGAME_G11PA_PRODUCTION_CAPTURE.md) adds
prospective ordinary production capture. [G11-Pb](POSTGAME_G11PB_PRODUCTION_DELIVERY.md)
adds private EN/UK production delivery through the same worker and runtime fences.
[G11-Sa](POSTGAME_G11SA_TRIGGER_CAPTURE.md) adds prospective Trigger/verified Spirit
effect capture. [G11-Sb](POSTGAME_G11SB_TRIGGER_DELIVERY.md) adds private EN/UK
Trigger delivery and current own-Spirit visibility checks through the same worker.
[G11-Ra](POSTGAME_G11RA_RESOLUTION_CAPTURE.md) adds non-Decision terminal
Resolution capture under an independent prospective `resolution` cutover.
[G11-Rb](POSTGAME_G11RB_RESOLUTION_DELIVERY.md) adds generic EN/UK delivery through
the same shared worker, CAS and runtime fences. G11b adds the read-only
[player World Overview](FEATURES.md) with existing My Wars navigation.
G12 adds [country return context for Pending Choices](FEATURES.md) with session-only
navigation and unchanged response rules/recipients. G13 adds explicit saved/draft
Spirit editor labels and immediate activation guidance while retaining draft fields
and existing transactions. Separately authorized G14 adds contextual adjustment Help,
immediate requested→applied single-country results and state-bound bulk confirmation.
G15a adds inclusive schedule samples, current target matching and direct snapshot
estimates, with read-only pagination and field-preserving Help. G15b adds private EN/UK
base/Campaign/Spirit contributor products, safe inactive reasons and explicit core
happiness deduplication through existing resolvers. G16a now adds shared guided Boolean condition authoring in existing
Decision, Trigger, Campaign Effect and Campaign Modifier fields, including
Decision branch and Trigger option conditions. Separately authorized G16b adds
shared ordered typed-effect forms and missing option controls through existing
validators and definition saves. Separately authorized G16c adds bounded field/topic
Help, complete input examples and safe EN/UK validation summaries. Help returns
to the active field with its draft intact. Separately authorized G17 adds guided
non-Decision Trigger source/counter forms and read-only eligibility/counting/
cutover previews, preserving advanced JSON and accepted history. Its activation-offset
refinement also supports offset 0 on the activation move, matching the existing
Spirit timer schema. Separately authorized G17b adds persistent optional EN/UK
binding labels, cardinality/self/distinct examples and read-only bound-effect previews.
Legacy definitions and existing request/history snapshots remain unchanged.
G18 adds grouped operator menus, the country/controller hub and reviewed ownership
assignment. G18b has separate authorization; its behavior is described below.
There is no startup activation, production cutover or deployment. See
[WT regression validation](TESTING.md#private-wt-worker-g10b2) and
[production delivery validation](TESTING.md#private-production-delivery-g11-pb) and
[Trigger delivery validation](TESTING.md#private-trigger-delivery-g11-sb).

G18b now adds guided independent Deal field/bundle edits and reviewed Save, extends
the existing unsent Trade resource picker with replacement/removal controls, and
adds read-only scaled Deal quantity samples. Existing parsers, purchase/Trade
services, accounting and persistence schemas remain authoritative. See
[G18b validation](TESTING.md#guided-deal-and-trade-authoring-g18b).

Separately authorized G19 adds bounded EN/UK Admin text-template guidance and
synthetic placeholder examples, retaining stored overrides and existing language
fallbacks. The existing isolated diagnostic now consistently displays Test
Performance / Перевірка продуктивності, with unchanged timing detail and lifecycle.
See [G19 validation](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19).
G20 reconciles navigation and process documentation only. Stop after G20 for
independent review; do not begin G21 or another phase.


## Work boundaries and history

[Roadmap #223](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/223)
and the [pre-merge audit #222](https://github.com/TheGreatestProgrammerThatEverL1ved/rouzhyca-svitova-burya-tg-bot/issues/222)
are historical process records. Neither their checklists nor the campaign-specific
automation wishlist is an active development instruction. Both issues remain
untouched; closure or supersession requires separate explicit approval. Final
production generation (R12 / Goal D), import, cutover and deployment remain
separately authorized operations. Step: Last proposals remain parked until new
scope and rules are explicitly approved. See FEATURES for manual boundaries and
POSTGAME_BACKLOG for separately scoped generic gaps.

[POSTGAME_EVIDENCE](POSTGAME_EVIDENCE.md) preserves sanitized game observations;
[G3 findings](POSTGAME_G3_FINDINGS.md#incident-capture-checklist-canonical-sanitized-intake)
provide the incident-intake workflow and historical uncertainty. The
[original audit prompt](CODEX_POSTGAME_AUDIT_PROMPT.md), original plan assessments,
phase-specific contracts and dated acceptance results in TESTING are evidence of
their recorded SHAs and scopes. Old branch/stop instructions in those historical
records do not reopen completed phases or authorize another one.

Git retains superseded phase reports and validation results. RECONCILIATION keeps
durable source/correction evidence, rather than historical delivery status.
Do not use an old HEAD, test count or phase PASS as current acceptance evidence;
run the checks relevant to the authorized change.
