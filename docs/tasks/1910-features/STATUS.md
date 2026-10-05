# 1910 feature program — status

Branch: `features-for-1910`.
Starting checkpoint: `ae2546374dcde58e4761e00f511012da62085a19`.
Before implementation, local HEAD and remote `origin/features-for-1910` matched
that checkpoint exactly, with a clean worktree and no subsequent local commits.
The initially lagging workspace was fast-forwarded after preserving pre-existing
preflight drafts in the stash named `Preserve pre-existing Phase 9 preflight drafts
before ae25463 Deal prerequisite`.

**Generic cap-exempt Deal prerequisite: independently accepted at `f90d2edcc25cf47c73778e2b25e5868cbf92962b`.**
**Phase 9: HOLD — 0/18 production countries imported.**

Phases 1–8, Greece lifecycle, fixed country caps and the bootstrap prerequisite
remain independently accepted. Russia Decision 7's UNR happiness ambiguity is
already resolved as **−15**, with no engine work required. The Serbia
`Всі сили для домовини!` exchange capability is the only prerequisite addressed
here: ordinary 20 happiness + 100 finances → 20 cap-exempt divisions, unlimited
(`max_per_move = 0`); combat efficiency remains manual. Serbia itself is not
imported. No production data, historical HOLD document, Phase 10, `bot/main.py`,
PR, merge, deployment or live-service changes.

## Current implementation

Fixed Deals support optional `cap_exempt_outputs`, restricted to positive integer
`divisions`/`ships` gains. Ordinary inputs and outputs retain their existing
semantics. Canonical and legacy ordinary persisted Deal records are unchanged.
Config/bootstrap, runtime models, Admin authoring and database reload preserve
exempt output definitions; bootstrap unknown-field validation remains fail closed.

The existing serialized purchase pipeline stages both pools, checks ordinary
limits/affordability/caps and commits resources, purchase count and authoritative
facts together. Exempt units bypass regular caps and cannot pay inputs or be
traded. Gains emit one `deal_purchase` fact per exempt resource with
`pool: cap_exempt` and true requested/applied amounts. The existing generic Trigger
pipeline observes them once; no additional counter or aggregate fact is created.
Admin Add exchange/edit, Help, player buttons, quantity prompts and confirmations
identify exempt units in EN/UK. Schema and examples are documented in
[formatting.md](../../../formatting.md) and
[CAMPAIGN_BOOTSTRAP.md](../../configuration/CAMPAIGN_BOOTSTRAP.md).

## Validation actually performed

All tests use isolated storage and synthetic actors/configuration; no live
Telegram, R2, Heroku, active database or developer credentials were accessed.

- Before behavior changes, existing characterization coverage was identified for
  limits, cap rejection, rollback, event facts and reload. Baseline:
  `.venv/bin/python -m pytest -q tests/test_fixed_deals.py tests/test_cap_exempt_units.py tests/test_cap_exempt_queries.py tests/test_event_facts.py tests/test_trigger_counters.py tests/test_campaign_bootstrap.py`
  — **224 passed in 1.71s**.
- New `tests/test_cap_exempt_deals.py` adds **100 generic cases** covering both
  military pools, scaling, unlimited/finite limits, individual/mixed insufficient
  inputs, mixed outputs/cap rejection, reload/counts, concurrent affordability and
  limits, malformed/nonmilitary/invalid amounts, input/ownership/revision guards,
  save rollback, direct/file bootstrap fail-closed validation, canonical/legacy
  compatibility, Admin editing and localized player flows, and requested/applied
  Trigger counters without duplicate counting or reload replay.
- Focused final gate:
  `.venv/bin/python -m pytest -q tests/test_cap_exempt_deals.py tests/test_fixed_deals.py tests/test_cap_exempt_units.py tests/test_cap_exempt_queries.py tests/test_resource_caps.py tests/test_country_resource_caps.py tests/test_resource_filters.py tests/test_resource_formatting.py tests/test_event_facts.py tests/test_trigger_counters.py tests/test_trigger_sources.py tests/test_trigger_dispatch.py tests/test_campaign_bootstrap.py tests/test_runtime_config.py tests/test_config_admin_parsing.py tests/test_database.py tests/test_phase1_persistence.py tests/test_persistence_boundary.py --tb=short`
  — **495 passed in 8.51s**.
- All 33 existing D + E + T + P + O + U + S suite files listed under PLAN's gate
  groups, including architecture, permissions, economy/trades, persistence,
  i18n/contracts and simulation/self-test: **307 passed in 10.81s**.
- Final `.venv/bin/python -m pytest -q` — **1314 passed in 38.18s**.
- `.venv/bin/python scripts/run_game_simulation.py --json` — **PASS**; 25 countries,
  50 players, 3 moves, 18 local saves, 15 synthetic Telegram updates, zero remote
  downloads/uploads. Accepted global-rule/war scenario also passed. Final digest:
  `5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0`.
- `.venv/bin/python -m compileall -q bot scripts tests` — passed.
- `json.loads` parsed all **9 tracked JSON files** returned by `git ls-files -z`.
- Final diff review and `git diff --check` — passed. Explicit checkpoint comparison
  confirms production config, main, PLAN, source decisions, generic bootstrap
  fixture and historical HOLD documents are unchanged. Locale comparison limits
  changes to Deal Help, exchange prompt and validation message in each language.
  No benchmark: the runtime extension processes at most two military outputs;
  general move/cap scanning and Trigger architecture are unchanged.

## Latest Phase 9 source clarifications

A resumed 18-country preflight exposed two Austria-Hungary source ambiguities; the user resolved both explicitly and the canonical dossier plus implementation contract now reflect them:
- Decision 3 `Пограбування Боснії`: **−30 Прихильності Боснійців та Хорватів**; `Сербів та Хорватів` was a typo.
- Decision 10 `Компроміс зерна і сталі`, after Germany approval: Hungary **−75 finances / −10 happiness**; Austria-Hungary **+75 finances**; Germany **+125 finances**. The old shared +125/+10-happiness wording is removed.

These are source corrections only; no new engine primitive is required. Production remains 0/18 until the next fresh-session import attempt.

A later resumed preflight exposed three additional unsigned numeric effects; the user resolved them explicitly and the canonical dossier/correction contract now carry the signs:
- Germany Decision 3 `Розвиток підводних човнів`: Germany **−100 finances** (definite operation cost), plus the already written −30 ships.
- Ottoman Decision 5 `Переслідування неприборканих народів`: **−10 happiness, −50 finances, +25 soldiers**.
- Ottoman Decision 6 `Мусульманські біженці`: factory branch **+1 factory, +75 finances, +10 happiness**; mobilization branch **+1 military factory, +20 soldiers, −15 happiness**.

These are source corrections only; no new engine primitive is required. Production remains 0/18 until the next fresh-session import attempt.

## Next bounded step

Restart Phase 9 in a fresh session from the current documentation checkpoint and perform the full corrected 18/18 preflight/import. The Deal prerequisite is accepted and the Austria-Hungary source questions are resolved. If another genuine source ambiguity or unsupported automatic primitive appears, HOLD rather than guess.
