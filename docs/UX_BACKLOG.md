# Remaining UX work

These are unimplemented usability improvements, to be scoped and authorized as
separate work. Evidence is current handlers, keyboards and Help; this is not a
record of completed tasks. Preserve gameplay, permissions, recipients and schemas.

| Priority | Remaining problem / code | Intended improvement |
| --- | --- | --- |
| P0 | Decision list Remove commits immediately (`telegram/admin_decisions.py`) | Confirm country/Decision and deletion consequences; Cancel; recheck stable ID/revision before deletion |
| P0 | Next Move root button immediately advances (`telegram/admin_moves.py`); Trigger initialization immediately opens sources (`telegram/admin_triggers.py`) | Confirm N → N+1 and pending-work summary; explain once-only opening initialization and expected-move safety |
| P0 | A long single country/Trigger/Resolution item can exceed a screen despite list pagination | Bounded summary, paged full detail and HTML-aware splitting without dropping rules/effects; bounded button labels |
| P1 | SysAdmin remains a flat operational menu; country actions repeatedly select the country | Purpose groups and a selected-country hub; show existing controllers and Add/Replace before→after; retain direct routes |
| P1 | Pending responses lose originating country context on Back | Consistent pending count/link and return context; explain one responder versus trade signatures; no extra recipients |
| P1 | Complex conditions require `tree:` JSON; typed effects and options need grammar recall | Guided all/any/not predicates and effect/optional option-field editing; keep advanced input and readable previews |
| P1 | Non-Decision Trigger sources/counters still require JSON and raw IDs | Source-kind/Spirit/country selectors, relevant timing/pool/cause options and requested/applied/cutover previews |
| P1 | Target slots/bindings expose technical names/cardinality | Named roles, readable bound effects and minimum/maximum/self examples, preserving stable keys |
| P1 | Resource adjustments have a different formula grammar; immediate edits resemble drafts | Local accepted identifiers/operators/rounding Help and requested→applied preview; distinguish delta, exact set, exemptions and recovery |
| P1 | Caps and composed modifiers are hard to predict | Show bound source, regular/exempt strength, effective cap/haircut and contributor product; clearing restores defaults; modifier inactive reasons |
| P1 | Scheduled/Conditional previews need clearer schedules and eligibility | Preview inclusive start/end/interval moves and matched countries/results; preserve field/draft through Help. Scheduled inline syntax help is already present |
| P1 | Spirit activation commits immediately while draft metadata is unsaved | Label immediate state controls and saved/draft state distinctly; retain existing transaction boundaries |
| P1 | Help/errors are dense, some examples expose raw schema rather than sendable input | Smaller contextual topics, copyable `tree:` / `effects:` examples, localized validation summaries and resume destination |
| P1 | WT receipts, independent World War and wars span several screens | World-state overview and consequence preview; explicit Fire once receipt and live WT price rules; no combat adjudication |
| P2 | Deal/trade editing takes several text steps | Resource/bundle pickers, optional offer-field editing, quantity/remaining-limit and regular/exempt summaries |
| P2 | Localization keys/placeholders and diagnostic labels need polish | Friendly placeholder-aware text previews and consistent Test Performance naming/details |

For each scoped change test EN/UK routing, Back/Cancel, authorization, stale
callbacks/revisions and Telegram limits: 4096 message characters, 200 callback
answer characters, 64 callback-data bytes. Preserve accepted drafts/proposals or
make discard explicit; Back never undoes a committed action. Distinct condition
and adjustment parsers need independently valid Help examples.
