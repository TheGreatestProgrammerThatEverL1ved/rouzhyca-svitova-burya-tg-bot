# Production database and player-import readiness

Offline audit of `features-for-1910`, source HEAD `5f573d3`, on 2026-10-09.
**HOLD for starting the actual CSV import.** The temporary-database checks pass;
Production contents, current authoritative snapshot, CSV and operator cutover
authorization are unavailable. No live Telegram/Heroku/R2 operation or player
import was performed. Changes are limited to tests and documentation.

## Storage and lifecycle evidence

All paths are repository-relative. Runtime paths resolve from the repository,
not the launch directory. [DATABASE](DATABASE.md) describes the full schema.

| Mode | Mutable, Git-ignored runtime | Version-controlled source | Inventory: countries / Decisions / Spirits / Triggers / Deals |
| --- | --- | --- | --- |
| Normal | `data/database.json` | `docs/Games/Third-Svitova-Burya-1910/database.json` (template) | 18 / 202 / 38 / 15 / 9 |
| Testing | `data/testing_database.json` | `data/seeds/testing.json` | 18 / 202 / 38 / 15 / 9 |
| Showcase | `data/showcase_database.json` | `data/seeds/showcase.json` | 6 / 18 / 7 / 10 / 12 |

Normal actually initializes from the accepted `config.json` bootstrap, not by
copying the tracked template. Both 1910 sources currently have SHA-256
`7fadc075d6fd929e5042cb4f11dab9f50a21d22fe36e78982bb88791b3e52e33`
and receipt `svitova-burya-1910:v1`; Showcase has receipt `wizarding-showcase:v1`.
All three sources have move 1, zero progression, no opening rewards/facts,
players, controllers, roles, password, pending work or consumed Decisions.
Counter coverage starts complete. These inventories describe pristine sources,
not an inspected live campaign; runtime definitions can have authorized edits.

[`build_application`](../bot/main.py) creates Normal first. `Database` discovers
R2 unless explicitly disabled. K2 now validates an isolated remote candidate
through the existing load boundary before replacing local JSON. Invalid remote
state requires a verified local fallback or startup fails. A verified fallback
preserves local bytes and skips startup bootstrap writes; ordinary startup still
initializes runtime settings, campaign definitions and roles as before.
[`initialise_campaign`](../bot/campaign_bootstrap.py) atomically installs only
when no receipt/campaign evidence exists: matching receipt returns
`already_applied`; mismatched receipt or existing state prevents replacement.
Loading/bootstrap does not initialize opening move effects.

[`RuntimeDatabaseManager`](../bot/runtime_database.py) starts in Normal and loads
sandboxes lazily. First activation validates its own seed and records the switching
SysAdmin; it never clones Normal players, credentials or progress. Existing files
resume unchanged, including Testing when its seed is unavailable. Testing starts
with password requirement enabled and an empty password; Showcase disables the
requirement. An empty password alone does not enforce a registration barrier.
Both use `remote_mirror=None`, without discovery, restore or upload workers.
Two synthetic probes also reproduce a later credential boundary: the first
unregistered `/start` in Testing can populate its empty password from shared
bootstrap configuration or `REGISTRATION_PASSWORD`. Initial seed sanitation
therefore does not guarantee continued credential independence. Configure and
verify explicit Testing registration controls before using it for rehearsal;
this pre-existing fallback behavior was not changed in the audit.

Switching is serialized with handlers/timers, changes generation, clears sessions
and derived caches, refreshes preferences and rebinds trade timers. Restart selects
Normal; sandbox progress persists only on surviving local disk. Reset validates
the committed seed, retains SysAdmins and first saves the complete sandbox under
`data/testing_backups/` or `data/showcase_backups/` with timestamp/UUID names.
`data/testing_baseline.json` and `data/showcase_baseline.json` are ignored runtime
copies, not trusted reset inputs. Save failures preserve active state/generation;
other environments remain unchanged. There is no equivalent pristine Normal reset.

[`sysadmin_database`](../bot/telegram/sysadmin_database.py) exports the **active**
persisted file, with an in-memory fallback; filenames identify the mode. Upload
requires a current SysAdmin/session and replaces the active snapshot, not a
filename-selected environment. It uses `event_mode="recovery"`, marks fact coverage
incomplete and resets counter cursors/remainders. Therefore ordinary SysAdmin JSON
upload cannot satisfy an ownership-only, unchanged-game-state import. Delete
clears gameplay while retaining roles/settings; deletion now aborts if its backup
cannot be prepared or delivered (K1 correction after this audit). Neither
operation is part of this import procedure.

## Ownership contract and CSV validation

[`domain/ownership`](../bot/domain/ownership.py) owns canonical
`players["<decimal ID>"]`: integer `user_id`, boolean `registered`, sorted unique
`countries`, and language/name/optional metadata. `countries[name].players` is a
derived sorted unique integer roster. Normalization migrates legacy singular
`country`; canonical lists prevail over stale reverse rosters. Ambiguous legacy
evidence fails rather than guessing. Editing only reverse rosters is insufficient.

Use [`OwnershipService.assign_one`](../bot/application/ownership.py) for authorized
additions; it rechecks authority and calls `Database.add_player_country`.
`replace_all`/`replace_player_countries` require an explicit complete replacement
set. Compatibility `assign_player` replaces **all** countries with one and must
not be called once per CSV row. `batch_update` supports one atomic batch with
rollback. No CSV parser/import command is implemented by this audit.

| Input or invariant | Required later validation / behavior |
| --- | --- |
| Country | Match current Production country keys exactly. List unknown/misspelled names with row numbers; require an approved mapping, never fuzzy-assign or create countries. |
| Telegram ID | Parse positive decimal integers from text; reject blank, zero/negative, boolean, fractional, exponent, username/chat-ID and malformed values before mutation. Do not use names as identity. Existing helpers coerce through `int()` and are insufficient CSV validation. Offline numeric validity cannot establish that an account belongs to the intended person. |
| Names | Ignore the entire CSV name column, including for deduplication. Preserve stored names/usernames/language; omit `name=`. New records need no invented name; actual Telegram registration can refresh it later. |
| Duplicate rows | Compare `(country key, numeric ID)` pairs regardless of name. Report duplicates; proposed behavior is deduplicate once. Repeated additive calls are idempotent. |
| Person in several countries | Supported. Aggregate every authorized edge; do not accidentally overwrite earlier rows. |
| Several people in one country | Supported. Preserve all authorized controllers; verify canonical lists and reverse rosters agree after reload. |
| Existing assignments | Produce a private before/after edge diff. Explicit decision required: additive union or exact replacement, and the replacement scope. Missing CSV rows are not authorization to remove anyone. Flag existing non-CSV controllers and extra countries for a CSV ID; do not silently resolve them. |
| Registration/access | New assignment records default to `registered=True`. Existing `registered=False` reservations stay false. Decide whether approved IDs should be pre-registered/promoted or remain reservations until normal registration. `register_player` explicitly promotes without changing country edges. |
| Roles and other data | Preserve Admin/SysAdmin membership and settings, existing player metadata, balances, caps, definitions/IDs/revisions, receipts, accepted requests, trades/signatures, histories, occurrences, counters and coverage. No opening initialization, gameplay replay or registration-password changes. |

Actual My Country menus require registration and live ownership. Synthetic EN/UK
routes prove a multi-country selector, shared-country access, outsider rejection
and denial of forged selectors. Existing suites additionally cover removed
ownership/stale buttons and mutation-time permission checks. Adding controllers
changes eligible country responders and trade participation; pending accepted
requests/signatures must stay intact. Telegram delivery/reachability of real IDs
is unverified and is not implied by an offline menu PASS.

Required decisions before import: exact country aliases if any, additive versus
replacement scope, duplicate handling, registration/promotion policy, and the
authoritative Production snapshot/remote restore plan. The additive synthetic
scenario proves feasibility, not a selected conflict policy.

## Separately authorized Production procedure

Every live read/export below requires operator access and separate authorization.
Stopping/starting writers, changing remote policy/objects, installing assignments
and rollback also require explicit current authorization; none was executed here.

1. **Identify authority.** Record deployment/source version, active mode, local
   path, bucket/prefix/key and all writers. Obtain the current Normal disk and
   in-memory export plus R2 object privately. Quiesce writes and drain old mirror
   workers before the final snapshot. Compare checksums and full content; resolve
   disagreement from persisted histories/operator evidence, not timestamp or
   the tracked template. Do not restart merely to inspect R2: startup restores it.
2. **Verify source and back up.** Preserve complete original local/export/remote
   bytes, checksums, capture time and remote identity in private durable storage.
   Parse and reload copies with `remote_mirror=None`; inspect normalization diff,
   canonical ownership, definition IDs/revisions/references and campaign receipt.
   Expect `svitova-burya-1910:v1` for this campaign, but receipt alone is insufficient.
   Explain inventory/definition differences against accepted sources and approved
   runtime edits. Missing/mismatched campaign or repair requirements mean HOLD for
   a separate task, never replace it with the pristine template during player import.
3. **Prepare a candidate privately.** Validate the CSV and approved edge/registration
   policy against that exact source. Apply only those assignments through existing
   ownership APIs in one batch on an isolated copy. Preserve event mode/coverage.
   Keep real IDs, CSV, reports and backups out of Git. Recheck source checksum at
   cutover; any intervening change invalidates the candidate.
4. **Prove the diff.** Reload candidate; compare every non-ownership field exactly.
   Allow only approved player creation/registration/country-list changes and
   corresponding reverse rosters. Existing player metadata and roles remain equal.
   Rehearse menu/permission checks with fake transport; verify all expected edges,
   duplicates/idempotency, rejections and rollback. Store candidate checksum privately.
5. **Control restore before installation.** Normal key is `data/database.json`
   beneath `R2_PREFIX`, with legacy leading-slash restore fallback. There is no
   freshness check or cross-process generation protection. With all prior writers
   stopped/drained, either install and verify the exact candidate at every remote
   source startup can read, or select and verify a fresh isolated prefix containing
   it. Disabling R2 disables both restore and mirror; on an ephemeral host that is
   insufficient without separately proven durable storage. No restart with stale,
   unverified or unavailable remote state; disable automatic restarts during cutover.
6. **Install and verify persistence.** Under explicit authorization, atomically
   install the candidate as Normal while stopped, using a procedure that preserves
   coverage (not the generic recovery upload). Keep remote/local checksums equal
   before enabling startup restoration. Start Normal, verify loaded ownership,
   unchanged game data, operator access and mode. Verify remote convergence by
   reading back content; queue acceptance/drain success alone is insufficient.
   Take a new private backup. A controlled restart verifies reload before reopening
   writes; compare expected startup setting/role behavior as well as ownership.
7. **Rollback preparation.** Rehearse original backup reload offline. If authorized
   rollback is needed, stop/drain writers and restore the complete original local
   and remote snapshots together, with the same checksum/restore controls. Reverting
   Git cannot restore private player state. Reconcile any post-import gameplay
   separately before rollback so it is not silently discarded.

The original audit reproduced both stale remote replacement and corrupt JSON
overwriting the good local file before load failure. K2 fixes the corruption path:
invalid remote bytes cannot replace a verified local database, and startup fails
if neither source is valid. Older valid remote objects still replace newer local
assignments; freshness arbitration remains outside K2. Missing object, AccessDenied
and transport exception retain the existing local fallback. Local atomic save is authoritative; asynchronous uploads
serialize/coalesce/retry only within their worker. R2 is one latest object, not a
backup catalog. External retention, host durability and current Production
convergence remain unverified. See [OPERATIONS](OPERATIONS.md).

## Validation evidence

Run with Python 3.12.3, temporary DB paths, no dotenv/developer R2 credentials,
fake Telegram and fake storage. Added
[`test_player_import_preflight.py`](../tests/test_player_import_preflight.py)
checks all three accepted sources, sandbox reset/backups/restart/isolation,
synthetic many-to-many ownership, registration/menu authorization, ignored names,
complete non-ownership comparison, batch atomic failure, preserve/recovery
coverage differences, five remote restore outcomes and the two registration
password fallback sources.

Final focused acceptance: **374 passed in 43.65s**, including all **16** new
preflight cases. Reproduce the selection:

```bash
.venv/bin/python -m pytest -q \
  tests/test_player_import_preflight.py tests/test_campaign_baselines.py \
  tests/test_campaign_bootstrap.py tests/test_testing_seed.py \
  tests/test_test_mode.py tests/test_showcase_mode.py tests/test_ownership.py \
  tests/test_admin_multi_country_assignment.py tests/test_player_country_flows.py \
  tests/test_registration.py tests/test_sysadmin_operations.py \
  tests/test_persistence_boundary.py tests/test_phase1_persistence.py \
  tests/test_remote_mirroring.py tests/test_r2_storage.py
```

Full `.venv/bin/python -m pytest -q`: **2,275 passed in 445.56s**. That run collected
before the two final credential probes were added. Final
`.venv/bin/python -m pytest -q tests/test_player_import_preflight.py`:
**16 passed in 7.83s**, including both added probes; no production code changed
between these runs. The final 374-case selection above also passed after the
credential probes were added.
`compileall -q bot scripts tests`, changed-document relative link resolution and
`git diff --check`: PASS.

Both `scripts/build_1910_baseline.py` and `scripts/build_testing_seed.py` were run
without `--write`: PASS, identical documented checksum and 18/202/38/15/9 inventory.
No source dataset was regenerated. The focused suites cover campaign bootstrap,
seed validation, all six mode transitions, reset failures/path aliases, active
import/export, ownership compatibility/concurrency, registration, stale player
menus, local persistence failure and asynchronous R2 behavior. The full suite is
the broader hermetic gate; it does not certify live infrastructure or real delivery.

## Proposed next small goal

```text
/goal
Import the supplied private CSV country-to-Telegram-ID assignments into the
operator-identified current 1910 Normal snapshot. Ignore all CSV names. First
produce a private validation/edge diff and resolve country mappings, duplicate,
conflict and registration policies. Back up the full authoritative snapshot;
preserve roles and all non-ownership data; verify normalization, menu access,
atomic persistence, idempotency and rollback on copies. Perform the separately
authorized cutover only after R2 restore/convergence controls are proven. Do not
replace campaign definitions, initialize opening effects, commit private IDs,
deploy or merge. Report checksums/results privately and stop for review.
```
