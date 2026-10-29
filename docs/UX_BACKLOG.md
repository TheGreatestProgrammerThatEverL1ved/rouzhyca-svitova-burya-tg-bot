# Postgame UX implementation status

UX-01–UX-13 from the original 1910 UX backlog are implemented on
`post-2026-1910-refinement` through G19. They remain here as a traceable index;
none is unfinished implementation work. [FEATURES](FEATURES.md) describes the
behavior; [the postgame plan](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
distinguishes implementation, independent review, current `main`, deployment
and activation. Completion on this branch does not establish those later states.

| Original item | Implemented scope | Phase / acceptance evidence |
| --- | --- | --- |
| UX-01 | Operator purpose groups, country/controller hub and reviewed Add/Replace ownership | [G18](TESTING.md#operator-menus-and-country-management-g18) |
| UX-02 | Pending-choice count, country/page return context and one-responder guidance | [G12](TESTING.md#country-return-context-for-pending-choices-g12) |
| UX-03 | Guided Boolean conditions, ordered typed effects and optional option fields | [G16a](TESTING.md#guided-boolean-condition-authoring-g16a), [G16b](TESTING.md#guided-typed-effects-and-option-controls-g16b) |
| UX-04 | Guided non-Decision Trigger sources/counters and eligibility/progress/cutover previews | [G17](TESTING.md#guided-trigger-source-and-counter-editor-g17), [activation-offset refinement](TESTING.md#spirit-activation-offset-zero-g17-refinement) |
| UX-05 | Persistent bilingual target roles, selection examples and bound-effect previews | [G17b](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b) |
| UX-06 | Actual-grammar adjustment Help, immediate single-country results and reviewed bulk confirmation | [G14](TESTING.md#resource-adjustment-guidance-and-preview-g14) |
| UX-07 | Effective cap origins/headroom and modifier contributor products/safe inactive reasons | [G7](TESTING.md#effective-resource-limits-g7), [G15b](TESTING.md#effective-modifier-breakdown-g15b) |
| UX-08 | Inclusive schedule samples, current matching/direct estimates and draft-preserving Help | [G15a](TESTING.md#schedule-and-conditional-previews-g15a) |
| UX-09 | Saved activation/revision, unsaved Spirit fields and immediate-control guidance | [G13](TESTING.md#national-spirit-saved-and-draft-state-g13) |
| UX-10 | Bounded contextual Help, sendable examples, safe validation and exact returns | [G16c](TESTING.md#contextual-admin-help-and-validation-g16c); action failures also covered by [G5](TESTING.md#private-decision-failure-feedback-g5) |
| UX-11 | Public global WT/World War overview and existing private My Wars navigation | [G11b](TESTING.md#player-world-overview-g11b); applied WT notices are separately [G10](TESTING.md#private-wt-worker-g10b2) |
| UX-12 | Reviewed Deal field/bundle authoring, Trade amount replacement/removal and scaled Deal quantity/allowance samples | [G18b](TESTING.md#guided-deal-and-trade-authoring-g18b); Peace lifecycle is [G6a](TESTING.md#zero-resource-white-peace-g6a)/[G6b](TESTING.md#terminal-peace-offers-g6b) |
| UX-13 | Literal default/override templates, safe synthetic examples and consistent Test Performance / Перевірка продуктивності naming | [G19](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19) |

Future UX work must be separately scoped and authorized against current code.
The [postgame backlog](POSTGAME_BACKLOG.md) records remaining generic gaps;
the old 1910 automation wishlist and Step: Last proposals remain parked.
G20 changes documentation only. Stop after G20 for independent review; do not
begin G21 or another phase.

For each future scoped change test EN/UK routing, Back/Cancel, authorization, stale
callbacks/revisions and Telegram limits: 4096 message characters, 200 callback
answer characters, 64 callback-data bytes. Preserve accepted drafts/proposals or
make discard explicit; Back never undoes a committed action. Distinct condition
and adjustment parsers need independently valid Help examples. Preserve gameplay,
permissions, recipients, schemas, per-player language and stored overrides.
