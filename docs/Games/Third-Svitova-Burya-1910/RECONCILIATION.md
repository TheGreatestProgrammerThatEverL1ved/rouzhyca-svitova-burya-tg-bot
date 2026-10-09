# Complete 1910 dossier reconciliation

## Separate human rulebook and synchronization

This documentation task starts from fetched/local HEAD
`7d9c6c2ce72040feec2fb0cd86e73cff572155fa`. The historical blob identified below
was recovered from Git and compared with the current complete technical dossier, the accepted
correction commits, current config, pristine baseline, general rules and manual.
The comparison uses the precedence below; no gameplay definitions or state change.

| Document | Verified content and presentation |
| --- | --- |
| Historical `6ec233b` / blob `8c7d49e…` | 3,022 lines; foundation for the Ukrainian organization, headings, narrative, jokes, goals, diplomacy and complete country rules. Earlier sign/cap/Goal B corrections are already incorporated here. Five later corrections supersede historical text; two later rulings clarify it. |
| [COUNTRIES_HUMAN](COUNTRIES_HUMAN.md) | 3,368 lines / 168,597 UTF-8 bytes. Separate, complete Ukrainian player/administrator rulebook; all 354 section identities, 18 countries, 202 ordered Decisions and 36 dossier Spirits. Original prose remains contiguous in each section except five reviewed paragraph adaptations. Natural explanations retain accepted response timing, manual consequences and unresolved-question links; no accounting blocks, internal IDs, hashes or schemas. |
| [COUNTRIES](COUNTRIES.md) | Technical/agent reference retains every country section byte-for-byte and all 202 accounting blocks. Only three navigation/synchronization lines are added to its introduction. The existing ledger changes only that introduction's canonical hash; all historical hashes, country hashes and correction references remain unchanged. |

Four of the five paragraph adaptations translate existing implementation wording
into player language without changing a rule: Ottoman manual removal/zero-floor
expiry, Belgium's manually handled second Decision, Poland's requested-positive
happiness/purchased-construction counting and Italy's purchased-factory counting.
The fifth replaces Romania's misleading “steal” sentence with the approved target
loss, retaining the full 25-ship / 50-finance raid and its narrative. The Insurgent
“unlimited” wording is preserved with the approved ordinary-army ×999 explanation.
No historical flavor is deleted outside the approved destructive-raid wording.

### Complete retained correction inventory

The first rows already exist in the historical foundation; the later rows are
applied or clarified in the human version. They also remain complete in the
technical version, sometimes alongside its more explicit accounting annotations.
All numeric signs, recipients, conjunctions and manual boundaries are retained.

| Accepted evidence | Rules retained in both versions |
| --- | --- |
| `13b9764`, `6ec233b` and source-correction history | Remove UNR/Hungary political steel bounds. Only AH steel max 200, Belgium steel max 100, Poland steel max 85 and Hungary factories max 2 remain unconditional country bounds; existing ratio caps remain separate. |
| `a8eb833`, earlier source correction | Germany 3 costs 100 finances and 30 ships; all France/Britain/USA losses and WT +10 retained. Germany 16 gives UNR −15 happiness, Germany +10 happiness/+150 finances and removes the UNR Spirit, with manual political prerequisites/consequences. |
| `a41d499` | AH 3 loses 30 combined Bosnian/Croatian loyalty. AH 10 requires Germany's approval: Hungary −75 finances/−10 happiness, AH +75 finances, Germany +125 finances; no extra Germany happiness or AH loyalty. |
| Earlier corrected source / `d12e509` | Russia 7 gives UNR −15 happiness/−50 finances. Ottoman 5 gives −10 happiness/−50 finances/+25 soldiers; Ottoman 6 has both complete corrected signed alternatives. |
| `d12e509` | Ottoman move-8 factory/military-factory losses each stop at zero and still end the Spirit. Unnamed-Decision removal stays manual; Decision 1 does not remove it. UNR 5 gives 40 **regular** soldiers after AH approval. |
| Earlier source / `ce0e812` | Britain title «Реконструкція флоту», Influence 50, bands 0–39/40–89/90–100, exchanges 1:1; removed 1:1.5 does not return. Intelligence is unlimited-use: uses 1–2 cost 150 finances **and** 15 influence; uses 3+ cost 100 **and** 10 through manual price handling. |
| Earlier source / `ce0e812` | Romania 2 keeps +5 happiness without the obsolete repression penalty. Sale of each infrastructure after the sixth yields 150 rather than 100 finances. Peaceful political treaties give exactly one of +50 finances/+5 happiness/+10 soldiers, at most twice/move, manually. Decision 10 is «Чорноморський рейд». |
| Complete corrected source / current manual | France retains the entire World Lender table (100→150, 200→275, 300→400, 500→650; onward-loan bonuses 50/100/125/125), one loan per two moves, one outstanding loan, three-move repayment, −20 happiness default and additional factory losses for 300/500 loans; factory price 250. Decision 6’s distinct 500 / same amount / five moves / another loan wording remains a flagged manual contract conflict, not silently harmonized. |
| Earlier source / accepted Deal | Serbia exchanges 20 happiness +100 finances for 20 soldiers outside the steel cap at manual 50% combat effectiveness; no per-move/per-game limit. |
| Earlier corrected source / `ce0e812` | Greece's French mission is separate Decision 5. Greece 8 checks WT >50, costs 10 happiness and gives manual worldwide 50% infrastructure output with the still-unresolved Greek wartime exception. Greece 12 needs Britain approval: Britain −150 finances/+15 steel, Greece +25 steel; rejection has no resource effects. |
| `ce0e812` | Belgium 12 exhibition: −100 finances/WT −5; unlimited human-defined participants each +5 happiness. Old 13 removed; former 14 becomes 13 «Сила слова»: −75 finances/−5 happiness/WT −5, every move, retaining its stable definition identity. The Spirit's second Decision and 200-finance payment remain manual through the Technical Commandant. |
| Earlier source correction | Hungary 1 is «Мадяризація»: Hungary +20 happiness/−50 finances; AH all loyalties −10/−75 finances; no AH approval. |
| Earlier source / `ce0e812` | Poland «Голос знизу» corrected name; Decision 7 requires support >10, costs 8 support, grants +30 happiness/+1 factory/+1 military factory and removes the Spirit. Purchased construction counts across moves; requested positive happiness counts only within a move, every full +10, even when the actual gain is capped. |
| `ce0e812` | Bulgaria's acquired territory gives +1 military factory manually. Italy's replacement Spirit gives +50 finances for every second purchased factory across moves, excluding grants; Futurism is usable on moves 1–4, with missed-deadline −1 factory/−15 happiness manual. |
| `ce0e812` | Complete human-enforced treaties: Germany/AH Triple Alliance, mutual guarantees and troop passage; Italy defence-only Triple Alliance; Britain Belgian guarantee; Russia/France obligatory war-entry agreement. Political independence stays human; Spirit removal does not adjudicate it. |
| `474e4ed` | Britain starts with **150 finances / 2 factories**; AH 4 has no Romania/Serbia extra loyalty. Belgium 10 is «смертливі Боші» with defence 200% / attack 50% for **three moves**, all retreat/destruction/combat tracking manual. Bulgaria 9 grants casus belli against **Serbia and Greece**. USA trading blocked moves 1–3, opens at the **start of move 4**; war-declaration restriction before move 7 unchanged. |
| `224c79f` | Insurgent starting 60 soldiers and all ordinary gains remain regular/tradeable; active Spirit steel ×999 cap (0→0, 1→999, 30→29,970), normal cap after deactivation; military-factory ban manual. Romania 10 pays 50 at use, selects one foreign target next move, removes 25 target ships after confirmation and grants Romania none; money <250 prerequisite and strict existing payment/ship-loss policy retained. |
| `50dd31b`, `f75ccff`, existing manual/definitions | Infrastructure penalties and foreign happiness/support losses stop at zero by default; explicit strict payments/exchanges remain strict, including Bulgaria 8, Insurgents 8 and Ottoman 1's selected infrastructure payment. Other unflagged losses retain the accepted strict policy and their OPEN_QUESTIONS reference. No source amount changes. |
| Accepted response lifecycle / current MANUAL | Decisions consumed before next-move choices/target confirmations/approvals; one current country controller or zero-controller SysAdmin fallback; one SysAdmin for Admin Approval. Deferred outcomes settle together after final success, immediate effects are not repeated, default rejection returns neither use nor payment. Britain 9 pays only after final approval; Belgium 1 success totals WT −15, including the already applied −5. |

### Fidelity and future changes

[The human section ledger](../../../tests/fixtures/1910_human_fidelity.csv)
protects full content in every section, including added explanations, while
requiring the reviewed original prose from the independently protected technical
source. [The five adaptation records](../../../tests/fixtures/1910_human_readability.csv)
name the exact old/new paragraph text and reason. The original historical,
display and general-rulebook ledgers retain their existing roles.

The new tests check every Decision's identity/order/limit, all starting balances,
extra resources and fixed bounds against config **and** baseline, all dossier
Spirits, concrete correction outcomes and manual/unresolved boundaries. Deleting a
rule-bearing paragraph in **each of the 202 Decisions**, or restoring any tested
superseded numeric rule, fails with headings intact. Reader checks reject technical
annotations and verify navigation in both directions. These are documentation
checks; actual game behavior is covered separately by the existing hermetic suites.

Future accepted campaign-rule changes must update **both** complete versions in
the same change, along with reviewed fidelity evidence. This requirement is in
AGENTS and both documentation indexes. Do not refresh hashes to conceal omissions,
or use compact configured text to regenerate either full rulebook.

The unresolved meanings listed under **Remaining source conflicts** below remain
unresolved. Their exact links accompany the relevant human text, preserving accepted
current treatment rather than choosing new interpretations. General tactics remain
in the linked general rulebook. No new conflict or rule ruling is introduced;
Production import, database edits, deployment, merge and later roadmap work are
outside this task. Delivery stops for independent review after commit/push.

### Validation for this documentation task

Actual commands and outcomes (separate from the older restoration results below):

| Command / check | Result |
| --- | --- |
| `.venv/bin/python -m pytest -q tests/test_1910_documentation.py tests/test_1910_human_rulebook.py --tb=short` | **274 passed in 7.50s**, including full source, all Decision deletion probes and superseded-rule probes. Final post-report rerun: **274 passed in 7.28s**. |
| `.venv/bin/python -m pytest -q tests/test_production_1910.py tests/test_phase8_acceptance.py tests/test_campaign_bootstrap.py tests/test_test_mode.py tests/test_showcase_mode.py tests/test_campaign_baselines.py tests/test_testing_seed.py tests/test_alpha_campaign_display.py --tb=short` | **420 passed in 143.83s**; existing full-campaign/source/behavior/bootstrap/mode/seed checks, using temporary state and fake transports. |
| `.venv/bin/python -m pytest -q --tb=short` | **2,261 passed in 266.27s**. |
| `.venv/bin/python scripts/build_1910_baseline.py` (without `--write`) | Pristine baseline byte-reproducible; SHA-256 `7fadc075d6fd929e5042cb4f11dab9f50a21d22fe36e78982bb88791b3e52e33`; inventory **18/202/38/15/9**. |
| `.venv/bin/python -m compileall -q bot scripts tests` | Passed. |
| Offline JSON/config check from TESTING | All **12 tracked JSON files** parse; dotenv disabled, process-local dummy bootstrap credentials; config loads without rewriting. |
| Historical/final-content audit | Git hash-object reproduces the supplied original blob; all **354 historical line-range content hashes** verified against its bytes. Technical country body is byte-identical to starting HEAD; 202 accounting blocks still match both accepted data sources. |
| Relative Markdown links/anchors | **18 Markdown files / 147 relative links** verified, including the new human rulebook. |
| `git diff --check` and final scope audit | Passed; only the documentation and regression files below change. No gameplay code, config, seed or database changes. |

Changed files: root `AGENTS.md` and `README.md`; `docs/README.md` and
`docs/TESTING.md`; campaign `COUNTRIES_HUMAN.md`, `COUNTRIES.md`, `README.md`,
`MANUAL.md`, `OPEN_QUESTIONS.md` and `RECONCILIATION.md`;
`tests/test_1910_human_rulebook.py`; fixtures `1910_human_fidelity.csv`,
`1910_human_readability.csv` and the introduction-only row of `1910_source_fidelity.csv`.

These checks validate document fidelity and the existing hermetic behavior suite.
No independent human gameplay session or live Telegram/Production/R2 validation
was performed. Existing unresolved source meanings remain unchanged.

## Sources and method

Audit starting HEAD / fetched `origin/features-for-1910`:
`36c740d2ea466e58c0170da5753d4b907cdb986b`. Historical complete source:
`6ec233b9adf605c6490eb37539f6c63a00cb3b0f`,
`docs/Games/Third-Svitova-Burya-1910/COUNTRIES.md`, verified Git blob
`8c7d49ecb33c6653b73d919828c2d52c93e927fa`.
Restoration was delivered at `525afc3`. The bounded corrections below follow
that protected complete source; the restoration validation is retained as history.

Precedence: confirmed later corrections → accepted definitions/corrections →
complete historical prose → other authoritative operator/rule documents.
`bb394b859e68e515edf97109b0b27bd1eaff571b` removed automatic effects, conditions,
limits and parts of narrative when adapting compact bot display descriptions.
That display adaptation did not authorize shortening the canonical rulebook.
Before restoration, `474e4ed18911684d522cff9da0c08813debd764e` changed five dossier
rules. Those five overlays remain, followed by the two user-approved annotations
after `525afc3` described below.
`f75ccff` changes execution underflow policy, not the 1910 amounts.

All **354 historical sections**, including **18 country dossiers, 202 ordered
Decisions, 36 named dossier Spirits**, goals, starting resources, diplomacy,
unique mechanics and nested tables/bands, were compared individually. Every
historical section's full prose survives as a contiguous block, modulo whitespace
and the five explicit overlays. Current UK/EN manual instructions are retained.
Each Decision also has a labelled current accounting block: all automatic
conditions, immediate/foreign/global effects, branch outcomes, approval success/
failure, selected-target outcomes, delay and lifetime usage limits. These blocks
are descriptions of existing definitions, not newly authorized gameplay.

[The section ledger](../../../tests/fixtures/1910_source_fidelity.csv) supplies
country + heading, exact historical line range, historical content SHA-256,
complete restored-section SHA-256 and the superseding correction, if any.
Its 202 numbered rows are the Decision-by-Decision reconciliation inventory;
all other rows cover Spirits, goals, resource bounds, diplomacy and unique rules.
Whitespace-normalized hashes cover **all text**, not only headings or numbers.
An intentional future edit requires source review before updating this ledger.
[The separate display ledger](../../../tests/fixtures/1910_display_fidelity.csv)
protects exact existing bot description bytes for 18 countries, 202 Decisions
and 38 executable Spirits. The bot description bytes remain unchanged by the two later corrections; only
the Insurgents Spirit modifier and UK/EN manual fields change in config and the
regenerated pristine 1910 baseline.

## Country coverage

Each row is complete for goals, starting resources/bounds, diplomatic text if
supplied, every Spirit, unique mechanics and every Decision in original order.
Decision identifiers are `<prefix>-decision-01` through the listed final number,
except Belgium's visible 13 retains `belgium-decision-14`. No removed placeholder
or replaced Spirit has been resurrected. There is no invented diplomacy for
countries whose source gives no separate starting agreement.

| Country / dossier reference | Prefix | Decisions checked | Dossier Spirits | Unique/manual content restored or checked |
| --- | --- | --- | --- | --- |
| [Німецька імперія](COUNTRIES.md#німецька-імперія) | germany | 1–16 (16) | 2 | Front efficiency, speed 2, two conversions, colonial distribution, customs union, UNR policy |
| [Австро-Угорщина](COUNTRIES.md#австро-угорщина) | austria-hungary | 1–11 (11) | 2 | Half-steel military cap, loyalty roster, conflict priority, German treaty/battle rewards |
| [Російська імперія](COUNTRIES.md#російська-імперія) | russia | 1–11 (11) | 3 | Construction max 2, first-three-move attack ban, peace rewards, retreat/technology duration |
| [Османська імперія](COUNTRIES.md#османська-імперія) | ottomans | 1–12 (12) | 2 | Move-4/8 Shackles, all removal routes, casualty/goal exception, straits/rail access |
| [Франція](COUNTRIES.md#франція) | france | 1–14 (14) | 2 | Entire loan table, cooldown/deadline/sanctions, colonies/partisans, 250-finance factories |
| [Великобританія](COUNTRIES.md#великобританія) | britain | 1–12 (12) | 1 | All influence bands/reforms/exchanges, agreements, tanks/repair, intelligence pricing |
| [США](COUNTRIES.md#сша) | usa | 1–10 (10) | 2 | Per-factory steel/oil, move-4 trade, move-7 war restriction, victory and recipient choices |
| [Болгарія](COUNTRIES.md#болгарія) | bulgaria | 1–12 (12) | 1 | Territory → military factory, neighbour penalties, claims/casus belli, betrayal |
| [Румунія](COUNTRIES.md#румунія) | romania | 1–10 (10) | 2 | Political treaty choice twice/move, neighbour rewards, sale count, oil exclusivity, raid |
| [Сербія](COUNTRIES.md#сербія) | serbia | 1–10 (10) | 3 | Declaration/invasion exception, WT responsibility, unlimited exempt exchange, Corfu transport |
| [Греція](COUNTRIES.md#греція) | greece | 1–12 (12) | 2 | Eirene neutral rewards, split crises, two-move combat rates, global output/Decision bans |
| [Бельгія](COUNTRIES.md#бельгія) | belgium | 1–13 (13) | 2 | Half-country occupation, second Decision, conference branches, three-move retreat/reconstruction |
| [УНР](COUNTRIES.md#унр) | unr | 1–11 (11) | 3 | Both goal routes, political thresholds/parties/labour, independence, free-form exchanges |
| [Угорщина](COUNTRIES.md#угорщина) | hungary | 1–10 (10) | 2 | Vienna authority/restrictions, progress reward, oil/secret deals, no-effect Decision 9 |
| [Польща](COUNTRIES.md#польща) | poland | 1–11 (11) | 2 | Territory-specific autonomy, revival rewards, requested-gain and cumulative-purchase counters |
| [Італія](COUNTRIES.md#італія) | italy | 1–13 (13) | 2 | Defence-only treaty, industrialization exclusions, Vatican exchanges, entire Libya negotiation |
| [Португалія](COUNTRIES.md#португалія) | portugal | 1–6 (6) | 1 | Every-second-trade reward, 1386 alliance, colonial deployments/supply |
| [Повстанці](COUNTRIES.md#повстанці) | insurgents | 1–8 (8) | 2 | No military factories/unlimited soldiers, province rewards/losses, ultimatum, undefined Finland result |
| **Total** | **18 countries** | **202 Decisions** | **36 dossier Spirits** | **38 executable Spirits include Britain balance and Poland support** |

## Retained corrections and execution boundaries

| Provenance | Verified content / present location |
| --- | --- |
| `a8eb833`, `a41d499`, corrected source / `d12e509` | Germany 3 −100 money, Germany 16 UNR −15 happiness; AH 3 Bosnian/Croatian loyalty −30, AH 10 exact Germany-approved Hungary −75/−10, AH +75, Germany +125; Russia 7 UNR −15; Ottoman 5 −10/−50/+25 and both refugee branches |
| `13b9764`, `6ec233b`, accepted resource tests | Removed UNR/Hungary political steel limits stay removed. Only AH steel 200, Belgium steel 100, Poland steel 85 and Hungary factories 2 are fixed country bounds. Ratio accounting and manually enforced political restrictions remain distinct |
| `ce0e812` Goal B | Britain influence starts 50 and bands 0–39/40–89/90–100; no 1:1.5 exchange. Poland 7 >10 support, −8/+30/+1/+1, Spirit removal. Greece 8 >50/−10 with manual infrastructure 50%; Greece 12 British approval −150/+15 Britain, +25 Greece. Romania renamed 10, political rewards manual/twice per move. Bulgaria territory +1 military factory. Italy pair-of-purchased-factories reward; grants do not count |
| `ce0e812` / earlier confirmed ledger | Belgium 12 exhibition −100/WT −5, unlimited human participants +5 happiness; removed old 13; former 14 becomes 13, retaining ID and −75/−5/WT −5/unlimited use. Serbia exchange gives 20 exempt soldiers for 20 happiness +100 money, unlimited. UNR 5 grants 40 regular soldiers after approval; Hungary 1 has no AH approval |
| `474e4ed` | Britain **150 finances / 2 factories**; AH 4 **no Romania/Serbia extra loyalty**; Belgium 10 **«смертливі»**, **three moves** at defence 200% / attack 50%; Bulgaria 9 **casus belli Serbia/Greece**; USA **blocked moves 1–3, unlock opening 4** |
| `50dd31b`, `f75ccff`, current effects tests | Explicit strict infrastructure payments remain strict (Bulgaria 8 / Insurgents 8). Other infrastructure losses floor at zero; foreign happiness/support losses floor except explicit strict overrides. No amount/sign or pending request changed |
| `e7638e9`, current war tests / FEATURES | Flat long-war −7 happiness from active move 4, no overlapping-war stacking; new wars have new age, reload retains it. Explicitly mirrored into both general rulebooks |
| Source + MANUAL / dossier lead and accounting blocks | Choices/targets/approvals N+1, single live controller or zero-controller SysAdmin fallback; Admin Approval one SysAdmin; default decline no deferred effects and no restored use. Britain 9 costs only after final approval. Political independence and treaty outcomes remain human |
| Source + accepted recurring definitions | Ottoman opening 4 activation; opening 8 clamped infrastructure loss/expiry; pending choices survive deactivation; unnamed Decision removal manual, Decision 1 does not remove it. Britain ≥90 rewards and <30 losses; Greece one-time World-War+at-war grant; Poland counter semantics; USA extra steel/oil manual |

Examples restored: Germany 3's complete foreign finance/happiness losses and WT
+10; AH 1's two full Galicia outcomes; Ottoman 6's alternative resource bundles;
Serbia 4's exact OR prerequisite and stacked Bosnian/Croatian loss; France's
100/200/300/500 loan table with repayments and default penalties; Britain's
20-soldier tank unit, three-move wait, three-battle lifetime and 150 repair;
Serbia's one-ship-per-soldier evacuation; Belgium's 600-finance compensation
example; every source-defined troop exemption and manual production ban.

## Entire-ruleset and deleted-document audit

| Source inspected | Durable rule coverage / disposition |
| --- | --- |
| Current RULES_UK / RULES_EN; old `GAME_RULES_*` at `ce0e812`; their full history | All 14 chapters, 5 WT bands and 12 tactics remain. Numeric rules, crisis 2/10/20 minutes and 2/3 vote, 20/10 victory points, 400 espionage, 50 statements, 100/200/500 development, casualties and Commander priority retained. Removed preambles were engineering guidance now in AGENTS, not lost gameplay. Once-only WT and independent World War retained |
| Full dossier history (`6b6b8f7`, `6512e6a`, `a41d499`, `a8eb833`, `d12e509`, `ce0e812`, `6ec233b`, `bb394b8`, `474e4ed`) | Source evolution inspected, including pre-consolidation diff. Earlier grammar/sign/list repairs and explicitly removed political caps retained; no older uncorrected values reintroduced |
| Deleted `Countries_to_implement.md` at `ce0e812` (20 sections) | Ownership, approval authority/timing/rejection, exact assignment, exemption pools, trade access, histories/counters/Triggers, WT/war timing, fixed Deals and current manual boundaries are in DATABASE, FEATURES, TESTING, MANUAL and dossier. Its move-5 USA timing and “awaits Trigger v2” claims are superseded; no obsolete plan restored |
| Deleted `SOURCE_CORRECTIONS.md`, `RECONCILIATION.md`, `MANUAL_MECHANICS.md` at `ce0e812` | All country corrections and manual splits compared with full prose, current manual fields and accounting. Table below records ambiguous meanings. Goal B supersedes older Belgium placeholders / Italy Spirit / Britain start values; `474e4ed` supersedes five later details |
| Deleted `TODO_LOW_PRIORITY.md`, `CAMPAIGN_SYNC.md`, `PHASE9_IMPORT_HOLD.md`, bootstrap documentation | Three Step: Last mechanics remain manual in AGENTS, FEATURES, MANUAL and dossier. Old initialization HOLD was resolved by accepted one-time bootstrap/receipt; current DATABASE and tests cover safety. Phase/status/UX/diagnostic documents are implementation history, not extra gameplay rules |
| Current config and tracked 1910 database | Same starting balances/extras/caps/access, stable IDs, 202 Decisions, 38 Spirits, 16 Triggers, 9 Deals (R5.1 adds Italy’s automated Futurism deadline; earlier validation inventories below are historical). Baseline normalization adds empty legacy delta maps and neutral modifier defaults; these are not gameplay conflicts. All Decision accounting blocks checked against both sources; baseline reproducibility separately checked |
| Current Showcase seed, runtime manager, Test Mode tests and ignore rules | Normal, lazy Testing, lazy Showcase are independent files. Runtime creation does not put files on GitHub. Tracked starting sources are templates. No runtime database or real ID imported/committed |

## Resolved corrections after `525afc3`

Both ambiguities are **resolved** by explicit user decisions. Their original
historical narratives remain intact in COUNTRIES; exactly two section-ledger
canonical hashes and correction references are updated. Historical line ranges,
historical hashes, the other 352 canonical sections, all five earlier overlays
and the separate display/rulebook fixtures remain unchanged. The whole-campaign
mechanics fingerprint now explicitly asserts the approved Spirit multiplier and
reverses only that additional field in its comparison copy, retaining its
historical digest to reject unrelated drift.

| Resolved source meaning | Approved behavior / implementation reference |
| --- | --- |
| [Insurgent army](OPEN_QUESTIONS.md#insurgents--unlimited-army-versus-configured-regular-pool) | `config.json` → active `insurgents-spirit-01`: `division_cap_multiplier = 999.0`, ordinary steel ×999 cap (0 →0; 1 →999; 30 →29,970). Original 60 soldiers remain regular and tradeable, including Decision/gameplay gains; steel remains tradeable; exemption pools unchanged. Normal modifier resolution removes the multiplier on deactivation. Military-factory prohibition remains manual. |
| [Romania 10](OPEN_QUESTIONS.md#romania-decision-10--stolen-ships-and-recipient) | `romania-decision-10` already implements the approved destructive raid: −50 finances to Romania, one foreign target loses 25 ships on deferred confirmation, no Romanian gain. Condition, target workflow, timing, payment and ship-underflow semantics unchanged. |

Focused production tests exercise actual Next Move caps, regular gains/trading,
steel loss, all other countries, Spirit deactivation/reload, and Romanian balances
before/after target confirmation. The old bug characterization is replaced by
approved-behavior coverage; the 354-section completeness gate remains intact.

The isolated builder regenerates only the pristine tracked 1910 database.
Bootstrap is one-time installation data and never migrates an initialized
campaign. An existing active database retaining the old Insurgents definition
requires a **separate authorized update**. No runtime Production/Testing/Showcase
file, player ID, credential or live service is part of this correction.

## Remaining source conflicts

These are **unresolved**, not omissions from the restored dossier. Recommendations
in OPEN_QUESTIONS are not rulings. Existing execution remains unchanged; any
mechanics correction needs a separate authorized task.

| Exact OPEN_QUESTIONS reference | Conflict / current boundary |
| --- | --- |
| [Tactics](OPEN_QUESTIONS.md#tactic-casualty-modifiers) | Percentage points vs multiplicative tactic casualty modifiers; human combat |
| [Greece 8](OPEN_QUESTIONS.md#greece-decision-8--сила-з-небес) | Greece-at-war exemption in worldwide half infrastructure; automatic >50/−10 only |
| [Germany 9](OPEN_QUESTIONS.md#germany-decision-9--лєнін-trailing-comparator) | `Щастя 25%<` incomplete; accepted Russian happiness <25 plus Admin Approval remains |
| [AH roster](OPEN_QUESTIONS.md#austria-hungary--loyalty-roster) | Narrative nationalities differ from five starting meters; no invented meters |
| [AH authority](OPEN_QUESTIONS.md#austria-hungary--unfinished-брати-по-короні-sentence) | Unfinished construction/internal-affairs sentence; no invented veto/shared budget |
| [Ottoman casualties](OPEN_QUESTIONS.md#ottoman-empire--меч-і-півмісяць-casualties) | “only 50%” lacks combat formula; human |
| [France 6](OPEN_QUESTIONS.md#france-decision-6--російські-позики-versus-general-loan-lifecycle) | Specific 500 / same amount / 5 moves / another loan vs general 650 / 3 / one outstanding; manual loan contract |
| [Britain reform](OPEN_QUESTIONS.md#britain--reform-price-condition) | `70>` incomplete; no price increase given; fixed Deals unaffected |
| [Britain goal](OPEN_QUESTIONS.md#britain--national-goal-geographic-label) | Mesopotamia (Iran) target mismatch; human map judgment |
| [Romania 2](OPEN_QUESTIONS.md#romania-decision-2--incomplete-resource-noun) | “−1 військовий” unnamed; accepted −1 military factory preserved beside source |
| [Greece split](OPEN_QUESTIONS.md#greece--національний-розкол-removal-timing) | “after third inclusive” removal timing; human |
| [USA goal](OPEN_QUESTIONS.md#usa--national-goal-boolean-grouping) | Money/WT/army/happiness Boolean grouping unspecified; human scoring |
| [France colonies](OPEN_QUESTIONS.md#france--імперія-кохання-colony-control-threshold) | Exact 50% boundary and partial/whole colony loss unclear; manual reward |
| [Other underflow](OPEN_QUESTIONS.md#underflow-convention-for-other-unflagged-losses) | Unflagged penalties vs costs, including five named Trigger cases; retain strict policy |

Material differences also include intentionally manual automatic-looking rules:
USA per-factory steel/oil; Belgium second Decision; Hungary Vienna restrictions;
UNR/Poland construction restrictions; global output/diplomacy bans; three Step:
Last mechanics. These are accepted splits, not lost requirements or new defects.
Britain intelligence uses 1–2 cost 150 +15; later 100 **and** 10 remains a manual
price edit. Belgium conference success WT −15 is the **total** outcome; the bot's
−5 is already counted, so only the manual remainder is applied. No source effect
is silently turned into a new automatic mechanic.

## Historical restoration validation at `525afc3`

Executed for the earlier restoration (not results for the later correction):

| Check | Actual result |
| --- | --- |
| Focused `test_1910_documentation.py`, `test_production_1910.py`, `test_phase8_acceptance.py`, `test_test_mode.py`, `test_showcase_mode.py`, `test_campaign_baselines.py` | 225 passed in 105.91s; before the final Insurgent characterization was added |
| Final `test_1910_documentation.py` | 8 passed in 0.61s; final documentation rerun 8 passed in 0.54s, including the Insurgent discrepancy reproduction and campaign links/headings |
| Documentation plus production inventory/text check after normalizing CSV line endings | 9 passed in 0.66s |
| `.venv/bin/python -m pytest -q --tb=short` | **1,938 passed in 246.14s** |
| `.venv/bin/python scripts/build_1910_baseline.py` | Byte-reproducible; SHA-256 `f305e21111e36c290c6c11e38ed7ac6ed4b4fcad253f0a50b8469bdd26aa95cf`; 18 countries / 202 Decisions / 38 executable Spirits / 15 Triggers / 9 Deals |
| `.venv/bin/python -m compileall -q bot scripts tests` | Passed |
| Offline tracked JSON/config validation from [TESTING](../../TESTING.md) | All 11 tracked JSON files parse; config loads without rewriting, with dotenv disabled and dummy credentials |
| Protected artifacts compared with starting HEAD | `config.json`, tracked 1910 `database.json` and Showcase seed byte-identical |
| Independent source/link audit | All 354 historical section digests verified against the Git source; all 117 relative Markdown links/anchors in tracked documents plus this report resolve |
| `git diff --check` | Passed |

Tests protect full
text, source ranges/correction inventory, exact existing display text, all 202
configured accounting bundles (including legacy foreign losses), manual fields,
starting resources, IDs and accepted behavior. Numeric/flavor deletion probes
prove that retaining all headings cannot bypass the content gate. Campaign
Markdown links/anchors/headings and both entire general rulebooks are checked.

The earlier restoration changed documentation and hermetic verification only. No config,
tracked seed/database, runtime mechanics, Production/Testing/Showcase state,
Telegram IDs, live Telegram/R2/Heroku, deployment, merge or player import is
changed. Delivery is a commit pushed to `features-for-1910`, followed by a stop
for independent review. Live deployment/Telegram behavior and the later Production
CSV import remain outside this audit.

## Validation of the two approved corrections

| Check | Actual result |
| --- | --- |
| Focused production, documentation, bootstrap and baseline suites | **263 passed in 109.22s**; the strengthened active/deactivated country-cap check also passed separately |
| Targeted correction/fidelity checks | **25 passed in 16.60s**, plus **1 passed in 2.16s** for the strengthened country-cap check |
| Display plus documentation suites after fingerprint correction | **29 passed in 22.98s**; historical whole-campaign digest unchanged |
| Final full hermetic `.venv/bin/python -m pytest -q --tb=short` | **1,948 passed in 263.48s** |
| Isolated baseline builder `--write`, then verification | Reproduced SHA-256 `7fadc075d6fd929e5042cb4f11dab9f50a21d22fe36e78982bb88791b3e52e33`; inventory **18/202/38/15/9** |
| Structural config/baseline comparison | Only `insurgents-spirit-01` modifier and UK/EN manual fields differ; all country values and other definitions unchanged |
| Fidelity ledger/source comparison | All 354 historical identities, line ranges and hashes preserved; exactly two canonical correction rows changed; both original narratives retained |
| Compileall; offline tracked JSON/config validation; `git diff --check` | Passed; config loads without rewriting, with dotenv disabled and dummy credentials |

The initial new repeat-confirmation assertion expected `stale_revision`; existing
resolution behavior correctly returns `already_resolved`. The assertion was
corrected without changing execution. The first full run passed 1,947 tests and
found one mechanics-fingerprint assertion still expecting the old Spirit. It now
asserts the approved modifier before restoring the old value only for the
historical comparison; the digest remains unchanged. All validation is hermetic;
live Telegram/deployment and an existing campaign update remain unperformed.
Delivery stops after pushing this bounded correction to `features-for-1910`
for independent review, without merging or beginning another phase.
