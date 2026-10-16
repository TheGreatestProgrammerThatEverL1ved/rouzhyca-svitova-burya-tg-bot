# Production database and player-import readiness

This is an offline import preflight and operator procedure, updated for the
current source artifacts and recovery boundaries. Actual Normal/R2 contents,
operator storage policy and cutover authorization remain unverified.
**HOLD for a live import.** A separately authorized, tracked
[33-player snapshot](DATABASE.md#separate-1910-player-snapshot) exists; it is not
proof of an import into the active Normal database. No live procedure is implied
by this document.

The complete fresh-game `database_with_players.json` has a separate preparation
contract: 33 registered players, initial operator roles and password-free
registration, without campaign progression. It is suitable for manually replacing
an entire fresh campaign through SysAdmin → Database Upload; it cannot preserve
a progressed campaign as an assignment overlay. See [DATABASE](DATABASE.md#separate-1910-player-snapshot).
Offline routed tests prove its import, retained operator access and local restart.
The reported upload failure at deployed `47c994e8` on 2026-10-13 was a Telegram
`get_file` read timeout before download/parsing/replacement. The original handler
reproduces the generic failure with an injected `TimedOut`; retrieval now has
bounded network retries and explicit timeouts. This evidence does not establish
live Telegram availability or perform the operator's upload.

The resource-loss/payment, Spirit presentation and USA timing corrections update
only the player-free template and Testing seed. The separately accepted `database_with_players.json` remains frozen
with its earlier definitions and unchanged player assignments. Its routed upload
and reload tests verify those exact published bytes; they do not establish that
it contains the corrected underflow rules, complete Spirit descriptions or the
current USA move-3 trading / move-6 war schedule and automatic Spirit expiry
after move 6 (opening move 7).
Regeneration of that player artifact and any initialized campaign update require
a separate authorized task. The
player builder's default freshness check will report a difference until then.

## Storage and lifecycle evidence

All paths are repository-relative. Runtime paths resolve from the repository,
not the launch directory. [DATABASE](DATABASE.md) describes the full schema.

| Mode | Mutable, Git-ignored runtime | Version-controlled source | Inventory: countries / Decisions / Spirits / Triggers / Deals |
| --- | --- | --- | --- |
| Normal | `data/database.json` | `docs/Games/Third-Svitova-Burya-1910/database.json` (template) | 18 / 202 / 38 / 17 / 9 |
| Testing | `data/testing_database.json` | `data/seeds/testing.json` | 18 / 202 / 38 / 17 / 9 |
| Showcase | `data/showcase_database.json` | `data/seeds/showcase.json` | 6 / 18 / 7 / 11 / 12 |

Normal actually initializes from the accepted `config.json` bootstrap, not by
copying the tracked template. Both 1910 sources currently have SHA-256
`273b6718306c05720c70c3502df5dce178f4dfed55410781d44d87839fd9868f`
and receipt `svitova-burya-1910:v1`; Showcase has receipt `hogwarts-showcase-v2`.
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
Synthetic probes protect an existing credential boundary: the first
unregistered `/start` in Testing can populate its empty password from shared
bootstrap configuration or `REGISTRATION_PASSWORD`. Initial seed sanitation
therefore does not guarantee continued credential independence. Configure and
verify explicit Testing registration controls before using it for rehearsal;
seed sanitation does not remove this fallback.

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
cannot be prepared or delivered (K1). Neither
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
rollback. There is no general CSV import command; the fixed-assignment offline player
snapshot builder is a separate preparation tool.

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

## Offline validation

Run with Python 3.12, temporary DB paths, no dotenv/developer R2 credentials,
fake Telegram and fake storage. `test_player_import_preflight.py` checks pristine
sources, sandbox reset/backups/restart/isolation, many-to-many ownership,
registration/menu access, unchanged non-ownership state, atomic failure,
preserve/recovery coverage differences and password fallback. R2 candidate
validation and deletion backup gates have dedicated tests in TESTING.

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

Also run the baseline, Testing seed and player snapshot verifiers without
`--write`, then full pytest and compileall as documented in [TESTING](TESTING.md).
Source verification does not inspect live contents or certify infrastructure.

## Separately authorized import scope

Before importing any supplied assignments into an operator-identified current
Normal snapshot, validate the exact country/ID relationships and registration
policy on a private copy. Use the backup, state-preservation, idempotency,
convergence and rollback gates above. The tracked player snapshot can be reviewed
as input; it cannot replace a progressed campaign while preserving its state.
Do not run an import, initialize opening effects, deploy or merge from this
procedure alone. Final production preparation and cutover follow separately
reviewed roadmap tasks.
