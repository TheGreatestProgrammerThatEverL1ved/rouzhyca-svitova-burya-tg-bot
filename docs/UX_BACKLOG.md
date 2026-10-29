# Remaining UX work

**Postgame scheduling:** These ideas are retained as lower-priority items UX-01–UX-13 in the [current post-game backlog](POSTGAME_BACKLOG.md), alongside player-reported issues. Audit current code before assuming any item still needs implementation. The historic 1910 automatable-feature wishlist is not active.

Future usability improvements must be scoped and authorized as
separate work. Evidence is current handlers, keyboards and Help; this is not a
record of completed tasks. Preserve gameplay, permissions, recipients and schemas.
Country return context for Pending Choices is implemented in G12; see
[FEATURES](FEATURES.md) and [validation](TESTING.md#country-return-context-for-pending-choices-g12).
Spirit saved/draft labels and immediate activation guidance are implemented in
G13; see [validation](TESTING.md#national-spirit-saved-and-draft-state-g13).
Resource adjustment Help, immediate single-country results and bulk confirmation
are implemented in G14; see [validation](TESTING.md#resource-adjustment-guidance-and-preview-g14).
Schedule/conditional preview matching, inclusive samples and field-preserving Help
are implemented in G15a; see [validation](TESTING.md#schedule-and-conditional-previews-g15a).
Guided Boolean conditions and ordered typed effects/optional option controls are
implemented in G16a/G16b; see [validation](TESTING.md#guided-typed-effects-and-option-controls-g16b).
Contextual bounded Help, sendable examples and safe localized validation summaries
are implemented in G16c; see [validation](TESTING.md#contextual-admin-help-and-validation-g16c).
Guided non-Decision Trigger sources/counters and eligibility/progress/cutover previews
are implemented in G17; see [validation](TESTING.md#guided-trigger-source-and-counter-editor-g17).
Friendly persistent bilingual target roles, selection examples and read-only
bound-effect previews are implemented in G17b; see [validation](TESTING.md#friendly-target-roles-and-bound-effect-previews-g17b).
Operator menu purpose groups, the selected-country hub/controller roster and
reviewed Add/Replace ownership previews are implemented in G18; see
[validation](TESTING.md#operator-menus-and-country-management-g18).
Guided Deal field/bundle editing and reviewed Save, existing Trade-picker amount
replacement/removal and scaled quantity/remaining-limit summaries are implemented
in G18b; see [validation](TESTING.md#guided-deal-and-trade-authoring-g18b).
Effective cap origins are implemented in G7, and modifier contributor products/safe
inactive reasons in G15b; see [validation](TESTING.md#effective-modifier-breakdown-g15b).

The remaining localization/diagnostic polish (UX-13) is implemented in G19:
literal default/override templates, safe synthetic placeholder examples and
consistent Test Performance / Перевірка продуктивності naming. See
[validation](TESTING.md#friendly-text-previews-and-diagnostic-naming-g19).
Further UX work requires separate authorization; stop for independent review.

For each scoped change test EN/UK routing, Back/Cancel, authorization, stale
callbacks/revisions and Telegram limits: 4096 message characters, 200 callback
answer characters, 64 callback-data bytes. Preserve accepted drafts/proposals or
make discard explicit; Back never undoes a committed action. Distinct condition
and adjustment parsers need independently valid Help examples.
