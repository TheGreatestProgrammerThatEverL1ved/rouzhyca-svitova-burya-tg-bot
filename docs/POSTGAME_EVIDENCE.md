# Post-game evidence — 1910 session (2026-10-18)

**Historical evidence.** Code descriptions below refer to the original postgame
capture/audit, not the later G1–G19 implementation. Observations, source provenance
and uncertainty remain preserved. See [current status](POSTGAME_IMPLEMENTATION_PLAN.md#current-status-and-release-boundaries)
for completed work; this evidence is neither a development instruction nor a
production recovery source.

**Purpose:** minimal, sanitized source evidence for the [post-game backlog](POSTGAME_BACKLOG.md) and read-only Codex planning. No live data, player IDs, usernames, credentials, secrets, session payloads or raw JSON uploaded. This document is **not** a database replacement or replay input. Original operator-supplied attachments remain in the operator's conversation: `database (50).json` and `audit-log (2).txt`; the GitHub agent cannot assume it can access their raw bytes.

## Input scope and provenance

- Uploaded database: 1,811,895 bytes, SHA-256 `79030b833f9d20a094b511da12aec3f2a2450f8cdf4d289bbb5a24aadc08b5fe`.
- State: 18 countries, active move **13**, tension **68**, world_war **1**, 52 war records, 182 completed-trade records, 1,953 event facts, 38 National Spirits, 17 Trigger definitions, 55 Trigger occurrences, 23 Resolution records, 97 completed construction events. This is a *single snapshot*, not a chronological application/server log.
- Uploaded audit-log excerpt: **30 records** in 209 lines, timestamps **2026-10-18 14:46:40–16:47:54 UTC**. Event types: 15 next-move production, 8 building purchase attempts, 4 trade execution lines, 3 admin resource changes. **No Python exception stacks or Telegram timeout events occur in this excerpt**; the timeout and traceback reports are user observations, not independently located in this attachment.
- **Temporal discrepancy:** At 15:08 the audit-log production entry puts Greece at 7 military factories, 350 money. The uploaded database contains exactly that Greece balance and military-factory count at move 13. The log then records a later 16:15 paid Greece purchase (7→8 military factories, 350→50 money), with 16:47 failed further attempts. The snapshot therefore appears to precede those later audit entries or to reflect a different capture boundary; do **not** assume the snapshot records the late events. Do not overwrite production based on this discrepancy.

## Investigation: Greece's alleged free military factories

- Persisted event_facts contain **97 building-purchase groups**, each with a negative money delta, a positive corresponding infrastructure delta and a construction-completed fact. **No zero-price successful construction appears in these 97 groups.**
- Greece's persisted purchase groups include military factory purchases in moves 3, 4, 5 and 7, each accompanied by a **−250 money** event; move 7 has event IDs `event:1003`–`event:1005` (−250 money, +1 military factory and construction event). This is consistent with earlier prices before the current WT construction surcharge; investigate pricing path rather than treating the difference as an exploit.
- Later audit-log entries for Greece: **16:15:37** paid 300 money for military factories 7→8, money 350→50, status `success`; **16:15:40** next attempt remained at 8 factories/50 money, status `insufficient`; **16:47:47** and **16:47:49**, military-factory attempts at 0 money made no change; subsequent 0-money factory and shipyard attempts also made no change. Those late attempts are absent from the supplied DB snapshot.
- **Finding:** The supplied evidence does **not confirm** a free-factory exploit, but cannot exclude a non-logged path, concurrent requests, stale callback, trade/Decision purchase effect, or incorrect client-state display. Do not mark the user report "fixed" or "false"; reproduce in hermetic tests and obtain the relevant full application/server log if available.

## World Tension and caps

- `wt_threshold_receipts`: WT **25** fired at move 6 (WT 27), WT **50** and **75** fired at move 7 (WT 57 and 82), WT **100** fired at move 7 (WT 100), all recorded with `source: automatic`.
- Configured one-shot effects in uploaded state: threshold 25: `money −100` per affected country; threshold 50: `happiness −15` and **+50** to building base cost while WT is at least 50; threshold 75: `money −150, divisions +20, ships +10`; threshold 100: `factories −3, military_factories +1, happiness −20`. The effects are data, not hard-coded universal rules; respect actual requested/applied deltas, floors/caps and current definitions.
- Event facts include **144** resource-change records tagged `source.kind = wt_threshold`, with requested/applied deltas, so source-aware and duplicate-safe player messages can be based on persisted facts.
- Global caps: `happiness` min 0/max 100; `divisions` relative to steel (ratio 1.0); `ships` relative to oil (ratio 1.0). Country-specific caps: **Belgium steel max 100**; **Hungary factories max 2**. Austria-Hungary has `happiness` in `disabled_resources`. No other country-specific caps or disabled resources were found in this snapshot. Caps are editable by authorized admins in current code; don't describe them as intrinsically irrevocable.
- The existing `describe_country` in `bot/presentation.py` displays ordinary balances and disabled resources, but does **not explicitly print the effective cap definition, origin, or why an infrastructure purchase is unavailable**.

## Triggers, Decisions, errors and notifications

- State contains **55 Trigger occurrences**: 17 `applied`, 35 `skipped`, 2 `dispatched` and 1 `pending`; **18** event facts are resource changes directly tagged with a Trigger occurrence. The user reports missing source attribution, not necessarily absent application of effects. A notification must use actual applied deltas, identify an authorized visible Spirit/Trigger label and avoid disclosing secret/private conditions.
- Telegram trade draft `bot/telegram/trades.py::_trade_send_enabled` requires a nonempty offer; `bot/application/trades.py::TradeService.create` also rejects empty offers regardless of trade type. **Both** gates block no-resource peace.
- `bot/telegram/error_alerts.py::_format_exception_details` currently uses `traceback.format_exception(error)` in full, and `handle_application_error` sends the beginning of an up-to-4000-character message. Therefore long framework traceback heads can displace actionable code frames or exception tail. Error/update summaries already include actor, chat, callback and markup; protect sensitive data when refining.
- `bot/telegram/decisions.py` already has an unavailable/conditions reason in the Decision list and an alert on `conditions_not_met`. However, `bot/domain/moves.py::resolve_move` silently skips local failed conditions and reports some other failures without a concrete reason; `bot/telegram/admin_moves.py` broadcasts only selected failure categories. The user wants a clear *actionable* failure message without leakage of foreign balances.
- `bot/domain/moves.py::resolve_move` iterates country selections, reevaluates each against **mutable** state, then immediately applies the successful Decision's effects before visiting the next country's selection. This can change later precondition outcomes in the same move. The desired policy is to evaluate selected Decisions' eligibility from a consistent pre-consumption snapshot, then apply legal effects transactionally. **Do not change foreign-payment affordability, underflow, atomicity, or deferred approval timing without separately checking their contracts.**
- Existing `docs/UX_BACKLOG.md` has 13 remaining UX ideas; `docs/FEATURES.md` has a 1910-only "Deferred" section; open issues **#222** (old exhaustive branch audit) and **#223** (historical pre-production roadmap) are still open even though `main` contains that work. Those should not force new postgame phases. The user's explicit request is to park obsolete future-1910 automation.
- No live application or Heroku log access was used here. No private file or remote DB was uploaded or modified.

## Trust and follow-up

Use this report to guide code review and design regression tests, **not** to infer any unseen outcome. To investigate actual runtime timeouts, request an application/server exception log with secrets redacted; an audit-event export is insufficient. Recheck the latest main SHA and docs before writing a plan. Use isolated fake transports and temporary databases for all test reproductions.
