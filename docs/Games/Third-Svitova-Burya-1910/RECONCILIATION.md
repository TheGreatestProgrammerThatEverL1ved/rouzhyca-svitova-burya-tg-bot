# Complete 1910 dossier reconciliation

## Separate human rulebook and synchronization

The historical complete source and accepted corrections below underpin both
current dossiers. This document records provenance and fidelity boundaries;
current execution is described in [DATABASE](../../DATABASE.md) and
[MANUAL](MANUAL.md), with validation commands in [TESTING](../../TESTING.md).
Historical delivery reports and test counts remain in Git.

| Document | Verified content and presentation |
| --- | --- |
| Historical `6ec233b` / blob `8c7d49e…` | 3,022 lines; foundation for the Ukrainian organization, headings, narrative, jokes, goals, diplomacy and complete country rules. Earlier sign/cap/Goal B corrections are already incorporated here. Five later corrections supersede historical text; two later rulings clarify it. |
| [COUNTRIES_HUMAN](COUNTRIES_HUMAN.md) | Separate, complete Ukrainian player/administrator rulebook; all 354 section identities, 18 countries, 202 ordered Decisions and 36 dossier Spirits. Original prose is retained with reviewed adaptations and later accepted eligibility/automation explanations. Natural explanations retain accepted response timing, manual consequences and unresolved-question links; no accounting blocks, internal IDs, hashes or schemas. |
| [COUNTRIES](COUNTRIES.md) | Complete technical/agent source and all 202 accounting blocks, synchronized with accepted definitions. Historical content hashes and reviewed superseding corrections distinguish retained source prose from later changes. |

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
| `ce0e812`, `88673a9` | Bulgaria's acquired territory gives +1 military factory manually. Italy's replacement Spirit gives +50 finances for every second purchased factory across moves, excluding grants; Futurism is usable on moves 1–4, with once-only automatic missed-deadline −1 factory/−15 happiness at move 5 (R5.1). |
| `ce0e812` | Complete human-enforced treaties: Germany/AH Triple Alliance, mutual guarantees and troop passage; Italy defence-only Triple Alliance; Britain Belgian guarantee; Russia/France obligatory war-entry agreement. Political independence stays human; Spirit removal does not adjudicate it. |
| `474e4ed` | Britain starts with **150 finances / 2 factories**; AH 4 has no Romania/Serbia extra loyalty. Belgium 10 is «смертливі Боші» with defence 200% / attack 50% for **three moves**, all retreat/destruction/combat tracking manual. Bulgaria 9 grants casus belli against **Serbia and Greece**. USA trading blocked moves 1–3, opens at the **start of move 4**; war-declaration restriction before move 7 unchanged. |
| `224c79f` | Insurgent starting 60 soldiers and all ordinary gains remain regular/tradeable; active Spirit steel ×999 cap (0→0, 1→999, 30→29,970), normal cap after deactivation; military-factory ban manual. Romania 10 pays 50 at use, selects one foreign target next move, removes 25 target ships after confirmation and grants Romania none; money <250 prerequisite and strict existing payment/ship-loss policy retained. |
| `50dd31b`, `f75ccff`, existing manual/definitions | Infrastructure penalties and foreign happiness/support losses stop at zero by default; explicit strict payments/exchanges remain strict, including Bulgaria 8, Insurgents 8 and Ottoman 1's selected infrastructure payment. Other unflagged losses retain the accepted strict policy and their OPEN_QUESTIONS reference. No source amount changes. |
| R3 / `562ce6b`, `3ed8ca4` | 22 source-explicit payment balance prerequisites; matched foreign accept-only contributions checked at acceptance and final execution, without changing stated effects or accepted snapshots. |
| R5.1 / `88673a9` | Italy Futurism deadline uses stable Decision ID history; the move-5 loss is automatic, clamped and once-only, with no installed-campaign migration. |
| R5.2 / `14ef728` | Britain Fleet Reconstruction is one lifetime use, then a next-move choice: strict 20 aggregate Ships →50 Finances once, or permanent Skip. Insufficient payment leaves the request pending; no manual exchange. |
| Accepted response lifecycle / current MANUAL | Decisions consumed before next-move choices/target confirmations/approvals; one current country controller or zero-controller SysAdmin fallback; one SysAdmin for Admin Approval. Deferred outcomes settle together after final success, immediate effects are not repeated, default rejection returns neither use nor payment. Britain 9 pays only after final approval; Belgium 1 success totals WT −15, including the already applied −5. |

### Fidelity and future changes

[The human section ledger](../../../tests/fixtures/1910_human_fidelity.csv)
and [the five adaptation records](../../../tests/fixtures/1910_human_readability.csv)
retain source/correction provenance, exact old/new paragraphs and review reasons.
They are historical evidence for human source review, not executable pytest gates.
The operator's current testing policy retires prose/hash/deletion checks from
pytest; current bot behavior is protected by synthetic capability tests and
routed integration workflows described in [TEST_SUITE](../../TEST_SUITE.md).
This changes the verification policy, not any campaign rule or manual boundary.

Future accepted campaign-rule changes must update **both** complete versions in
the same change, along with reviewed fidelity evidence. This requirement is in
AGENTS and both documentation indexes. Do not refresh hashes to conceal omissions,
or use compact configured text to regenerate either full rulebook.

The unresolved meanings listed under **Remaining source conflicts** below remain
unresolved. Their exact links accompany the relevant human text, preserving accepted
current treatment rather than choosing new interpretations. General tactics remain
in the linked general rulebook. No recommended interpretation is a ruling.
Production import and later roadmap
work remain separately authorized.

## Sources and method

Historical complete source: commit `6ec233b9adf605c6490eb37539f6c63a00cb3b0f`,
`docs/Games/Third-Svitova-Burya-1910/COUNTRIES.md`, verified Git blob
`8c7d49ecb33c6653b73d919828c2d52c93e927fa`. Restoration was delivered at
`525afc3`; later confirmed corrections supersede the corresponding source clauses.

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
and the reviewed superseding corrections recorded in the fidelity ledgers.
Current UK/EN manual instructions are retained.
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
records the reviewed bot description bytes for 18 countries, 202 Decisions
and 38 executable Spirits. These hashes are provenance, not current pytest
requirements. Generic schema/runtime tests protect bot behavior; source review
protects campaign fidelity. Neither ledger authorizes a new rule.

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
| [США](COUNTRIES.md#сша) | usa | 1–10 (10) | 2 | Per-factory steel/oil, move-3 trade, move-6 war restriction, victory and recipient choices |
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

## National Spirit description coverage

All 38 executable definitions are audited by stable ID against both complete
country dossiers and the accepted correction ledger. Their `description` strings
carry the complete Ukrainian rules and human/automatic boundaries. English UI
continues to use the campaign catalogue with stored Ukrainian fallback; no new
campaign translation format is introduced. `manual_action` remains a separate
localized reporting instruction, with 🟡 independent of active/inactive status.
The five longest reporting instructions are shortened without removing rules
from the descriptions or technical dossier.

The table identifies 15 formerly empty descriptions, 21 completed explanations
and two retained descriptions. The description work preserves rules; the
separately requested USA timing correction opens trading on move 3 and permits
war declarations from move 6.
Existing IDs/revisions, initial Spirit states, modifiers and Trigger references
are unchanged.
The authorized gameplay edits are `usa-trade-unlock.source.move`: 4 → 3 and
the new `usa-isolation-expiry` Trigger. It deactivates `usa-spirit-02` after move
6 completes, at the opening of move 7. It preserves the Spirit definition and
skips an already inactive Spirit without another state change.
Fresh country descriptions omit the National Spirit section; diplomacy, goals, independent rules and unique mechanics stay accessible.
The two unique mechanics already represented by Spirit records retain their
unique-mechanic headings and link to those complete details instead of repeating
their full rules in the overview.
Britain balance and Poland support are unique mechanics represented by existing
Spirit records; other unique mechanics are not turned into Spirit definitions.

| Stable ID | Name | Description correction | Rule coverage |
| --- | --- | --- | --- |
| `germany-spirit-01` | Модернізований Гегемон | Completed explanation | Combat timing, front decay, defence, movement; Commander responsibility. |
| `germany-spirit-02` | Спадщина Німецької промисловості | Filled empty | Both conversion directions; maximum two per move; manual handling. |
| `austria-hungary-spirit-01` | Клаптикова імперія | Retained | 40% narrative and half-steel army cap already complete. |
| `austria-hungary-spirit-02` | Кровні узи | Completed explanation | Joint-victory rewards, chosen loyalty, treaty counts and German reward. |
| `russia-spirit-01` | Колос на глиняних ногах | Completed explanation | Two infrastructure purchases per move; manual limit, distinct from Deals. |
| `russia-spirit-02` | Тюрма народів | Completed explanation | Fifth active war move loss, first-three-move attack ban, defence; clamped losses. |
| `russia-spirit-03` | Вєлікая Пабєда! | Filled empty | Favourable peace, example condition and all three rewards; manual handling. |
| `ottomans-spirit-01` | Шовкові кайдани | Completed explanation | Opening moves 4/8, recurring choice, pending responses, both consents/payment checks, manual unnamed Decision and clamped losses. |
| `ottomans-spirit-02` | Меч і півмісяць | Completed explanation | Combat wording, every goal-part reward, Istanbul/straits exclusion; unresolved casualty formula. |
| `france-spirit-01` | Імперія кохання | Completed explanation | Move 3, recurring income, colony threshold, territory and Alsace/Lorraine rewards; manual adjudication and existing ambiguity. |
| `france-spirit-02` | La Resistance | Filled empty | Occupation condition and recurring enemy soldier losses; manual handling. |
| `britain-spirit-01` | Прав Британія морями! | Retained | Shipyard production and price already complete. |
| `usa-spirit-01` | Арсенал демократії | Completed explanation | Per-factory steel/oil as well as doubled income; manual production remainder. |
| `usa-spirit-02` | За океаном | Completed explanation | Trade opening 3, both trade directions, serious war cause, move 6 war permission and required victory; automatic deactivation after move 6 (opening 7), with rules retained for reading. |
| `bulgaria-spirit-01` | Імперський фенікс | Completed explanation | Military factory for each new territory; manual map verification. |
| `romania-spirit-01` | Сидіти на двох стільцях | Filled empty | Peace prerequisite, political treaty, one of three rewards, twice per move; trades distinguished. |
| `romania-spirit-02` | Покажемо свою міць! | Filled empty | Any weaker neighbour, Russia/allies excluded, happiness-100 alternative, recurring manual rewards. |
| `serbia-spirit-01` | Сербський націоналізм | Completed explanation | Declaration/invasion distinction, two-move defence and all reward choices; entirely manual. |
| `serbia-spirit-02` | Порохова бочка | Filled empty | Serbia-caused WT reward choice; World War responsibility, permanent defence and penalty exception; entirely manual. |
| `serbia-spirit-03` | Всі сили для домовини! | Completed explanation | Full exchange cost, exempt soldiers, efficiency, unlimited use and no resale. |
| `greece-spirit-01` | За нами Зевс! | Filled empty | Defeat intelligence and all three victory rewards; Commander/Admin handling. |
| `greece-spirit-02` | Діти Ерени | Completed explanation | World War activation, neutral two-move rewards and one-time war-entry grant/deactivation; manual/automatic split. |
| `belgium-spirit-01` | Останні ресурси | Filled empty | Both costs, both outcomes, exemption and former/current controlled region; manual handling. |
| `belgium-spirit-02` | Ротація в уряді | Filled empty | 200-finance cost, two Decisions, bot single selection and Technical Commandant second selection. |
| `unr-spirit-01` | Дипломатія — наше все | Filled empty | Party threshold, subsequent-party reward; manual tracking. |
| `unr-spirit-02` | В чужій тіні | Completed explanation | Construction prohibition, independence/autonomy condition; deactivation does not establish political status. |
| `unr-spirit-03` | Праця народу | Filled empty | UNR costs, eligible foreign recipient and happiness/soldier choice; manual handling. |
| `hungary-spirit-01` | Віденський контроль | Completed explanation | Vienna authority, same-move priority, construction/factory restriction and removal; manual correction, no political steel caps. |
| `hungary-spirit-02` | Монархія на двох — вигода для обох | Filled empty | Same-move Austrian success, Chief Commander ruling, Hungarian reward choice and chosen Austrian loyalty. |
| `poland-spirit-01` | Голос знизу | Completed explanation | Construction ban, autonomy permit, Chief Commander and territory-specific cessation. |
| `poland-spirit-02` | Відродження | Filled empty | Chief Commander progress ruling and both reward bundles. |
| `italy-spirit-01` | Італійська індустріалізація | Completed explanation | Each pair of purchased factories; carryover and exclusion of grants/start/direct assignments. |
| `italy-spirit-02` | Політичний кульбіт | Completed explanation | Pact/treaty penalty exception; human confirmation. |
| `portugal-spirit-01` | Серце торгівлі | Filled empty | Every second trade reward; deliberately manual. |
| `insurgents-spirit-01` | «Мир-народам!» | Completed explanation | Military-factory prohibition; steel ×999 including zero, regular tradeable soldiers/steel, deactivation and unchanged exempt pools. |
| `insurgents-spirit-02` | Всі мають підкорятися марксизму! | Filled empty | Per-province conquest reward and loss penalty; manual map outcomes. |
| `britain-imperial-balance` | Імперська рівновага | Completed explanation | Explicit unique-mechanic label, reforms/exchanges, all influence bands, recurring effects and existing price ambiguity; no losses at 30–39. |
| `poland-elite-support` | Підтримка еліти | Completed explanation | Explicit unique-mechanic label, 75-finance exchange, requested happiness and cumulative purchased-infrastructure counters; reload/import exclusion. |

Spirit section and display hashes are checked against these sources. The
numbered Decision ledgers retain historical provenance: 75 rows in each dossier
already differ after the accepted loss/payment wording at `bfaecdb`. Those
unrelated rows are not rebased by the Spirit presentation correction.

The Spirit-related unresolved meanings remain [Ottoman casualty percentages](OPEN_QUESTIONS.md#ottoman-empire--меч-і-півмісяць-casualties),
[French colony control](OPEN_QUESTIONS.md#france--імперія-кохання-colony-control-threshold)
and [British reform pricing](OPEN_QUESTIONS.md#britain--reform-price-condition).
Their original wording and manual judgment are preserved. No new interpretation
or mechanic follows from making those rules visible. The independent Austrian
loyalty/authority and Greek national-split questions remain in their country text
and OPEN_QUESTIONS as before.

Only fresh `config.json`, the player-free 1910 baseline and Testing seed receive
these definition updates. Existing initialized databases retain their own definitions,
country descriptions, progression and immutable accepted requests. Any installed
campaign text edits require a separate authorized operator task; startup never
replaces them from this template. The populated snapshot is intentionally unchanged.

The current user correction supersedes the earlier `474e4ed` USA schedule:
Decision 6 retains its existing text and effects. Trading is blocked only on
moves 1–2 and opens at the start of move 3; the
Commander-enforced war-declaration restriction ends on move 6. The Spirit
automatically becomes inactive after move 6, as move 7 opens; its rules remain
readable. This deactivation does not repeat if Decision 6 already removed it.
The original historical correction rows below retain their provenance and are
superseded only for those USA timings. Other isolation conditions and the required victory
remain unchanged.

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
| Current config and tracked 1910 database | Same starting balances/extras/caps/access, stable IDs, 202 Decisions, 38 Spirits, 17 Triggers, 10 Deals (Italy’s Futurism deadline added the 16th Trigger; the USA after-move-6 expiry adds the 17th, superseding the roadmap’s earlier inventory). Baseline normalization adds empty legacy delta maps and neutral modifier defaults; these are not gameplay conflicts. All Decision accounting blocks checked against both sources; baseline reproducibility separately checked |
| Current Showcase seed, runtime manager, Test Mode tests and ignore rules | Normal, lazy Testing, lazy Showcase are independent files. Runtime creation does not put files on GitHub. Tracked starting sources are templates. Pristine sources contain no players; the separate 33-player artifact is documented in DATABASE and does not imply a runtime import |

## Resolved corrections after `525afc3`

Both ambiguities are **resolved** by explicit user decisions. Their original
historical narratives remain in COUNTRIES, with the corresponding correction
references and reviewed canonical content in the fidelity ledgers. Later R3 and
R5 changes have their own overlays; historical line ranges and source hashes
continue to protect the original prose. Production tests separately protect the
accepted modifier, identities, balances and engine behavior.

| Resolved source meaning | Approved behavior / implementation reference |
| --- | --- |
| [Insurgent army](OPEN_QUESTIONS.md#insurgents--unlimited-army-versus-configured-regular-pool) | `config.json` → active `insurgents-spirit-01`: `division_cap_multiplier = 999.0`, ordinary steel ×999 cap (0 →0; 1 →999; 30 →29,970). Original 60 soldiers remain regular and tradeable, including Decision/gameplay gains; steel remains tradeable; exemption pools unchanged. Normal modifier resolution removes the multiplier on deactivation. Military-factory prohibition remains manual. |
| [Romania 10](OPEN_QUESTIONS.md#romania-decision-10--stolen-ships-and-recipient) | `romania-decision-10` already implements the approved destructive raid: −50 finances to Romania, one foreign target loses 25 ships on deferred confirmation, no Romanian gain. Condition, target workflow, timing and payment unchanged; the later underflow review explicitly floors imposed target ship losses. |

Focused production tests exercise actual Next Move caps, regular gains/trading,
steel loss, all other countries, Spirit deactivation/reload, and Romanian balances
before/after target confirmation; the 354-section completeness gate remains intact.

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
| [Other underflow](OPEN_QUESTIONS.md#underflow-convention-for-other-unflagged-losses) | Forced-loss convention and named Trigger penalties resolved; 26 specific deductions retain their behavior pending source clarification (see the complete inventory) |
| [Compound contributions](OPEN_QUESTIONS.md#compound-foreign-contribution-timing) | OR/NOT payment expressions do not establish an independent contribution gate; retain consumption/terminal timing until ruled on |

Material differences also include intentionally manual automatic-looking rules:
USA per-factory steel/oil; Belgium second Decision; Hungary Vienna restrictions;
UNR/Poland construction restrictions; global output/diplomacy bans; three Step:
Last mechanics. These are accepted splits, not lost requirements or new defects.
Britain intelligence uses 1–2 cost 150 +15; later 100 **and** 10 remains a manual
price edit. Belgium conference success WT −15 is the **total** outcome; the bot's
−5 is already counted, so only the manual remainder is applied. No source effect
is silently turned into a new automatic mechanic.

## Current verification

Use human source/correction review for both complete dossiers and their accounting
blocks. Run the generic schema/import tests and the offline artifact verifiers
listed in [TESTING](../../TESTING.md) for current configuration, clean baseline/
Testing seed and the separate player-populated snapshot. Full pytest and compilation
provide the hermetic bot gate; optional standalone lint checks links/navigation. These
checks do not prove live deployment, Telegram delivery or a Production cutover.

Accepted final 1910 addition: УНР has a permanent `unr-political-power` Deal,
75 finances → +1 Political Power per unit, unlimited from campaign start, with no
political activation prerequisite. This explicitly authorized exchange leaves
autonomy/independence adjudication and Poland’s Deal unchanged.
