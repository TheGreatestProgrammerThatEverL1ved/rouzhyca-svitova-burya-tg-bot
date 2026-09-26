# 1910 feature program — status

Branch: `features-for-1910`.

**Phase 4, Step 4.1 is complete and ready for independent review.** Its accepted prerequisite is Phase 3 at `d5450f0018291ac1ccdde436cfb5f49e37e6bc28`. Do not begin Step 4.2 before that review.

Trigger v1 now has a separate domain and authorized application definition boundary. Definitions persist with stable identity/revision, an exact `decision_used` source link, positive move delay, Phase 2 conditions, and typed effect or Phase 3 resolution actions. A committed dated Decision use schedules one immutable pending occurrence per matching definition revision, due at `use_move + delay_moves`. The occurrence carries the exact use ID, source and evaluation context, copied action/conditions, result fields, and optional Resolution link. Definitions can be edited or disabled for future uses; referenced definitions cannot be deleted or have their ID reused. Existing history never creates retroactive occurrences. Step 4.1 does not evaluate or execute due work, create Resolutions from triggers, or expose Admin UI.

Validation: legacy Scheduled Campaign Effect characterization passed before implementation (10 focused tests). The PLAN D + P + O gate passed **188 tests**, and the full hermetic suite passed **627 tests**. Trigger tests cover validation, authorization, revision checks, scheduling arithmetic, multiple definitions and uses, replay, save rollback, legacy migration, immutable snapshots, safe deletion, and pending/terminal reload. Compile checks, fixture JSON checks, and `git diff --check` passed. The deterministic simulation passed with unchanged final digest `e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7` and zero remote transfers.
