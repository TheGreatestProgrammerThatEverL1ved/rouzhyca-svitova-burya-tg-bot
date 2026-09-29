# 1910 feature program — status

Branch: `features-for-1910`. Step 7.2 starts from accepted Step 7.1 checkpoint `a4ef107` and is **PASS-ready for independent review**.

Q4 policy is finalized: the start move is active move 1; a war qualifies on entry to active move 4. Each real country in at least one qualifying active war loses a flat 7 happiness once per move, clamped at zero. Missing, unusable or future `started_move` values normalize to the current move and persist; valid historical moves remain unchanged. Timestamps never determine duration. No Admin migration is needed. `Non-player country` is a participant sentinel without resources.

War starts/ends now share one occurrence transition across application, compatibility database, Admin and peace-trade paths. New wars receive durable sequential IDs from `war 0`; ended occurrences retain identity and metadata when the pair later restarts. `started_move`, `ended_move` and per-move country penalty receipts persist. The penalty runs in the expected-move transaction after the prior move's Decisions and scheduled effects, before due Triggers. Admin lists/details show IDs, offer the non-player opponent, and accept typed IDs or list selection for ending with live-state and role checks. EN/UK Help describes the rule.

The war-only `Non-player country` name is reserved case-insensitively at config, bootstrap, country creation, commit and persisted-load boundaries. Admin custom creation gives localized EN/UK feedback. A conflicting persisted record fails load without rewriting data. Wars against the sentinel still create no country record.

Independent review found and resolved an accidental Control Decision parser regression: malformed numeric resource or global text again uses the localized invalid-input response and leaves the Admin editor open. The Step 7.2 diff contains no other `WarParticipantError` substitution; war participant validation and start/end handling are unchanged.

Validation after the parser fix: focused Control Decision/Admin checks **132 passed**; focused Step 7.2 and dependency checks **124 passed**; named D + T + E + P + O + S suites plus reservation regressions **272 passed**; UI/i18n/callback suites plus config parsing and Admin authoring checks **60 passed**; full hermetic suite **910 passed**. Compile, eight JSON files and `git diff --check` passed. Standalone simulation **PASS**, digest `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`, zero remote transfers. The Phase 3 quick benchmark completed with qualifying wars; the previous baseline measured median pure/committed move **17.22/20.98 ms** at 5 countries and **739.91/843.38 ms** at 25 countries in its representative scenario.

Next bounded task after independent Step 7.2 review: Step 7.3. Do not begin it, Trigger v2, merge, deploy or modify `main` at this checkpoint.
