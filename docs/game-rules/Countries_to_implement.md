# Countries to implement — agent specification

## Purpose

This is the canonical **bot-implementation contract** for the 1910 country system.

Use together:
1. `docs/game-rules/Svitova_Burya_Countries.md` — corrected canonical country text.
2. `docs/game-rules/GAME_RULES_UK.md` / `GAME_RULES_EN.md` — global rules.
3. This file — how those rules map into bot behavior.
4. `docs/tasks/country-mechanics-audit/MANUAL_MECHANICS.md` — complete manual/human-handled tracker.
5. `RECONCILIATION.md` and `TODO_LOW_PRIORITY.md` — durable audit decisions/deferred work.

For genuinely ambiguous automated behavior, inspect the country context/corrections and ask the user before implementation. Unsigned effects normally mean gains unless context establishes a cost/loss. Correct grammar/formatting directly. Preserve manual-only questions for Goal C without blocking campaign sync. Do not infer missing effects.

The original uncorrected uploaded country dossier is no longer authoritative.

---

# 1. Repository/engineering rules

## Branch
All 1910 feature work stays on `features-for-1910` unless the user explicitly asks for another branch.

## Commit hygiene
Do not create one Git commit per file/tool call.

Preferred loop:
- finish one bounded coherent phase;
- validate it;
- create one/few meaningful commits.

If agent tooling necessarily produces many temporary microcommits:
1. tell the user;
2. treat them as working history only;
3. before PR, inspect history;
4. squash/reconstruct to a small meaningful history;
5. prove the cleaned tree is identical;
6. only then open the PR.

Never merge noisy temporary history into `main`.

## Architecture
Preserve:
- `bot/domain/` — rules/state semantics/pure calculations;
- `bot/application/` — state-changing use cases;
- `bot/telegram/` — Telegram adapters/workflows;
- persistence/storage boundaries;
- `bot/main.py` as composition/routing only.

Do not add country-specific Python branches where persisted generic definitions can express the mechanic.

## OOP
Use classes where they represent meaningful state/lifecycle, e.g.:
- deferred resolution/branch request;
- approval/controller set;
- Trigger definition/runtime state;
- National Spirit definition/state;
- ownership helpers.

Do not create inheritance/framework complexity merely to “use OOP”. Prefer focused typed objects, explicit methods, small application services, and pure helpers for calculations.

## Persistence
JSON remains human-editable persistence.
- migrate legacy data safely;
- avoid two independently authoritative copies of the same state;
- preserve old data where practical;
- admin UI, not manual JSON editing, is the normal control plane.

## Tests
Hermetic only: no live Telegram/R2/Heroku/credentials.
New stateful primitives need happy path, failure/rejection, reload/persistence, permissions, and concurrency/idempotency coverage where relevant.
Run focused tests during implementation and the full hermetic suite before phase completion.

---

# 2. Bot vs human boundary

Always human/manual unless explicitly overridden:
- battle tactics/results;
- combat efficiency and casualty interpretation tied to combat;
- fronts/provinces/map movement;
- occupation/territory/colony state;
- “enemy near X”;
- casus belli validity;
- alliances/blocs/guarantees/protectorates;
- territorial promises/transfers;
- political regime/independence facts;
- political treaty interpretation/counts;
- Major Crises;
- random/Main-Commandant-created events;
- route/sea/strait/rail trade-access rules;
- country-specific extra production yields marked manual;
- temporary global production shutdowns marked manual.

The bot may apply deterministic numeric effects **after** human adjudication/approval.

Manual effects must remain in player-facing descriptions even when the engine ignores them.

---

# 3. Multi-country ownership

Current legacy state assumes one `player["country"]`. Replace the product model with:

`player -> [countries]`

A player may control one or multiple countries.

Requirements:
- normalize legacy single `country` safely into the list model;
- do not keep legacy and new ownership as independently authoritative;
- keep/derive `country["players"]` consistently while compatibility requires it;
- update registration, admin assignment, country views, trades, approvals and helper APIs.

## My Country
- zero countries: existing unassigned behavior;
- one country: direct open is fine;
- multiple: show country-selection buttons first.

Country-sensitive callbacks/flows must carry/resolve the selected country explicitly.

## Trades
For a multi-country controller, starting a trade first asks:
**From which country are you sending the trade?**

The origin country is explicit in the trade draft.

## Trade signatures
Trade signatures remain country/controller based.

If one player controls both countries in a trade, one sign action should satisfy that player's signature on both controlled sides. Other controllers still must sign where required.

## Country approvals
Country Approval is not a trade-signature workflow. One authorized controller of the target country may accept or decline; that single valid response resolves the approval. Authorization uses the **current** controller set when the response is submitted, so ownership changes do not require rewriting pending requests. If the target country currently has zero controllers, one SysAdmin may accept or decline as a fallback; that fallback disappears as soon as the country has a controller again. Do not wait for confirmations from the country's other controllers. Trade signatures remain separate and unchanged.

---

# 4. Control Decision baseline

- one-time by default unless canonical dossier explicitly says otherwise;
- normal capacity: one Control Decision per **country** per move;
- manual exceptions stay manual unless explicitly promoted;
- decision history must be queryable generically.

Known repeatable exception:
- Britain `Розвиток розвід-агенств` — unlimited uses.

History conditions must support:
- specific decision used/not used;
- use count;
- used this move;
- total relevant decision count.

No named-country/decision special cases in Python.

---

# 5. Deferred resolutions / branches / approvals

Implement one reusable persistent resolution system for:
- player branch choices;
- Country Approval;
- Admin Approval;
- Trigger-v2/National-Spirit branches later.

A resolution must persist enough to survive restart:
- source country/mechanic;
- source move;
- available move;
- resolution type;
- branches/effects;
- responder authorization scope;
- the accepted response when present;
- final outcome;
- resolution metadata.

## Timing
Source Control Decision is consumed on move **N**.
Branch/approval prompt becomes available on move **N+1**.
It must not behave like a second Control Decision in move N.

## Player-choice branch
For predefined alternatives (factory vs military factory, Arab vs non-Arab, French vs Dutch, etc.):
- any one **current** authorized controller of that country may choose;
- one valid response resolves the branch immediately;
- ownership is checked at response time; removed controllers lose eligibility and newly assigned controllers gain it without rewriting the request;
- if the country currently has zero controllers, one SysAdmin may choose as a fallback until a controller exists again;
- do not collect confirmations, signatures, votes, or a majority from the other controllers;
- concurrent conflicting responses must serialize so exactly one result commits.

## Country Approval
For a named playable country:
- any one authorized controller may accept or decline;
- one valid response resolves immediately;
- do not reuse trade-signature collection semantics.

## Admin Approval
Player-facing name remains **Admin Approval**.
Inside bot:
- only SysAdmins may resolve;
- one SysAdmin approval is sufficient;
- do not create a separate Main Commandant bot role.

## Failure/rejection
Source decision remains consumed.

If explicit failure branch exists: apply it.
Otherwise default failure: no effects.

Do **not** persist a state like `Rejected by SysAdmins`.
A mistaken rejection can be hot-fixed by SysAdmin increasing allowed uses.

## Reusability
Do not hard-wire branch infrastructure only to Control Decisions. Trigger v2/National Spirits must be able to reuse it later. If this proves materially unsafe/overcomplicated, stop and ask before narrowing scope.

---

# 6. Conditions

Keep existing simple numeric/resource/global/war conditions and add:

## Boolean composition
- AND/all;
- OR/any-of;
- NOT.

Prefer a clear structured representation for complex conditions rather than a clever expression language.

## History
- decision used/not used;
- decision count/use count;
- current-move use.

## Move/time
- current move comparisons;
- N moves after source event/decision.

1910 mapping:
- move 1 = start of 1910;
- each move = 3 months;
- “during 1910” = moves 1–4;
- before 1911 = current move < 5.

## Foreign war predicates
- country X is at war;
- country X is at war with country Y.

Use the existing wars state.

## World War
`world_war` is a separate Admin-maintained global 0/1 value. Expose it in Global Variables for viewing/editing and in global conditions. Keep its existing persisted top-level value canonical.
Never derive it automatically from World Tension.

## Manual prerequisites
Do not encode map/political/combat judgment as conditions.

Examples:
- “enemy near Paris” -> Admin Approval;
- “Tsar removed” -> Admin Approval;
- “Germany accepts” -> Germany Country Approval;
- “Montenegro accepts” with no player country -> Admin Approval.

---

# 7. Runtime selection

Support generic runtime selection only where final classification says automatic:
- one country;
- multiple countries;
- one branch;
- selected own resource/extra-resource where explicitly approved.

Do not turn manual target effects into automatic target selection. Follow `MANUAL_MECHANICS.md`.

---

# 8. Trigger system

## Trigger v1
Trigger v1 is **Control-Decision-focused only**.

Support Control-Decision-driven cases such as:
- delayed effect N moves after decision;
- delayed check/effect if condition still true;
- use/history counters;
- durable next-move follow-up/resolution activation.

Do not put recurring National Spirit/event mechanics into Trigger v1.

## Build v1 with v2 in mind
Lower-level data/API should be extensible to future event sources:
- National Spirit state;
- resource-change event;
- construction event;
- completed trade;
- World War transition;
- war duration;
- World Tension thresholds.

Do not expose all these in Trigger-v1 Admin UI.

## Trigger v2
After v1 is stable, v2 replaces/extends it for persistent/event-driven mechanics.

Known v2 targets:
- Russia — `Тюрма народів`;
- Ottoman Empire — `Шовкові кайдани`;
- Britain — deterministic `Імперська рівновага` threshold effects;
- Greece — automated part of `Діти Ерени`;
- Poland — `Підтримка еліти`.

---

# 9. National Spirits

Make National Spirits first-class named state.

At minimum:
- stable ID;
- owning country;
- name;
- full description;
- active/inactive;
- structured static modifiers/effects when generic;
- Trigger-v2 behavior later.

Need Admin create/edit/activate/deactivate and player-visible active-Spirit descriptions.

Inactive != deleted.

Required state checks include:
- `В чужій тіні`;
- `Голос знизу`;
- `Віденський контроль`;
- `За океаном`;
- `Шовкові кайдани`.

---

# 10. Exact resource assignment

Current state-change engine only supports deltas.

Add explicit exact-set operation.

Required case:
Insurgents `Ультиматум Леніна`, if UNR accepts:
- `UNR.soldiers = 0`;
- `UNR.military_factories = 0`.

Do not emulate with oversized negative deltas.
No arbitrary Python/expression evaluation.

Make it transactional/auditable with the rest of resolution effects.

---

# 11. Cap-exempt soldiers/ships

Support persistent cap-exempt soldiers and ships.

Requirements:
- do not consume normal iron/oil cap;
- still remain part of the country's military strength;
- untradable;
- hidden in UI when zero;
- clearly shown when nonzero;
- persisted/reloaded safely;
- cap logic must not silently erase them.

Use an explicit representation rather than cap-ratio hacks.

---

# 12. Country `can_trade`

Add persistent Admin-editable:
`can_trade: bool`
Default true.

When false:
- cannot initiate/send trade;
- cannot accept/sign trade for that country.

USA:
- starts false;
- becomes true at start of move 5.

Add clear Admin controls/help.

---

# 13. Deals/exchanges

Reuse existing Deals where a fixed deterministic exchange fits.
Do not add a general arithmetic evaluator.

- Britain `Реконструкція флоту`: remains manual 20 ships -> 50 finances.
- Imperial Influence fixed approved exchanges may use/extend Deals.
- open-ended exchanges remain manual.
- Britain `Розвиток розвід-агенств`: unlimited-use decision; starting cost 150 finances +15 Influence. After two uses, later price is 100 finances **AND** 10 Influence, but this price change is manually edited/handled by SysAdmin. Do not add automatic stepped pricing solely for this decision.

---

# 14. World Tension and World War

World Tension is numeric.
Persist which one-time thresholds already fired.

If one change crosses several unfired thresholds, fire all newly met thresholds in ascending order.

## 25% Diplomatic Crisis
Automatic:
- every country −100 finances.
Political war permission remains human-enforced.

## 50% International Instability
Automatic:
- every country −15 happiness;
- +50 finances to base cost of each infrastructure/building object while current World Tension is >=50%.

The happiness loss fires once. The base-cost increase switches off below 50% and becomes active again if tension rises back to 50% or higher (resolved Q4).

## 75% Global Arms Race
Automatic:
- every country −150 finances;
- +20 soldiers;
- +10 ships.

Casus-belli political rule remains human-enforced and persistent.

## 100% Total War / Тотальна війна
Automatic:
- every country −3 factories;
- +1 military factory;
- −20 happiness.

Political permission to declare war without casus belli remains human-enforced.

## Separate World War
`world_war` / `Світова війна` is Admin-managed 0/1.
100% tension does not set it.

---

# 15. Long-war happiness

Automate the global rule:
- once an active war passes 3 moves;
- from its 4th active move onward;
- apply −7 happiness per move according to that persisted war's participating countries.

Use move-based war timing, not wall-clock time.
Preserve existing timestamps for compatibility/audit but add deterministic move metadata/state.

Do not automate combat resolution.

---

# 16. Trade counters

Completed bot trade history may be used for formal conditions.

Romania `Торгівля — наше все`:
- completed-trade counter automatic;
- two recipient countries/effects manual.

Do not count political treaties as resource trades.

---

# 17. Admin/player UX

A mechanic is not complete because JSON exists.

Provide discoverable in-bot Help for:
- branches;
- deferred resolutions;
- Admin Approval;
- Country Approval;
- single-responder live-controller eligibility, zero-controller SysAdmin fallback, and the distinction from trade signatures;
- failure/default failure;
- complex conditions/history;
- Trigger v1;
- National Spirits;
- `can_trade`;
- cap-exempt units;
- exact-set effects;
- multi-country assignment/trade origin.

Help must:
- use plain language;
- show copyable examples;
- match actual parser/schema;
- say what remains manual;
- preserve workflow drafts/selections where practical.

Players must be able to see pending next-move choices/approvals, who is eligible to answer, and the final outcome.

All normal user-visible text stays under EN/UK i18n contract.

---

# 18. Non-trivial country directives

The corrected dossier holds full text. These bullets are implementation overrides/splits only.

## German Empire
- `Спадщина Німецької промисловості` manual.
- Decision 3 `Розвиток підводних човнів`: Germany pays **−100 finances** and −30 ships; other deterministic country/global effects follow the corrected dossier, while US protest/veto/casus-belli consequences remain manual.
- `Тотальна війна` automatic via decision history/count.
- `Розвиток флоту` automatic with cap-exempt ships.
- `Гроші — ось наша головна зброя` fully manual, including money removal.
- `Гетьманат Скоропадського`: Admin Approval; on success deterministic effects include UNR −15 happiness and deactivating `В чужій тіні`; political restriction manual.

## Austria-Hungary
- `Кровні узи` manual.
- `Брати по короні` uses general multi-country ownership. Austria-Hungary and Hungary retain independent Control Decision slots; the human game operator manually reverts Hungary's selection if a conflict invokes Austria's priority. No country-specific bot priority rule is required.
- `Галицьке питання` automatic branch.
- `Голос народів`: fixed effects automatic, loyalty +10 manual.
- Decision 3 `Пограбування Боснії`: deterministic loss is **−30 Bosnian-and-Croatian loyalty**; old `Serbs and Croats` wording is corrected by `SOURCE_CORRECTIONS.md`.
- `Віденський вальс`: four countries' +10 happiness and Romania/Serbia loyalty effects manual; fixed self effects automatic.
- `Розширення автономії краю`: Hungary −10 happiness automatic; loyalty effects manual.
- `Австрійці та Угорці, на захист вітчизни!`: automatic cap-exempt soldiers.
- `Розподіл регіональних фінансів`: finance automatic; loyalties manual.
- `Високі мита`: AH +50 automatic; chosen target and −125 manual.
- Decision 10 `Компроміс зерна і сталі`: Germany Country Approval; on acceptance apply exactly Hungary −75 finances/−10 happiness, Austria-Hungary +75 finances, Germany +125 finances. No additional AH loyalty or Germany happiness effect.

## Russian Empire
- `Колос на глиняних ногах`: construction-limit feature deferred/low priority.
- Decision 7 `Галицько-Буковинське генерал-губернаторство`: UNR receives **−15 happiness** and −50 finances; the malformed source `- % 15` is explicitly negative per `SOURCE_CORRECTIONS.md`.
- `Тюрма народів`: recurring Spirit effect waits for Trigger v2; combat manual.
- `Вєлікая Пабєда!` manual.
- `Хвиля патріотизму`: immediate formal effect/condition + Trigger-v1 timer; political context manual.
- `Вєлікоє отступлєніє!`: resource/at-war automatic; combat/retreat manual.
- `Галицько-Буковинське генерал-губернаторство`: branch.
- `Технології`: fixed resources automatic; rest manual.

## Ottoman Empire
- `Шовкові кайдани`: Trigger v2; manual until v2. At move 8 the mandatory −2 factories / −2 military factories clamp at zero and still deactivate the Spirit.
- Removal of `Шовкові кайдани` by an unnamed Control Decision is deferred to manual Admin deactivation. Do not add a removal effect to Decision 1. Keep accepted move-8 expiry and France/Britain approval removal.
- `Меч і півмісяць` manual.
- `Освітіть тіні європейських купців`: branch.
- `Закрити ворота в світ`: Admin Approval; access/geography manual.
- Decision 5 `Переслідування неприборканих народів`: deterministic Ottoman effects are **−10 happiness, −50 finances, +25 soldiers**; selected nation/non-numeric consequences manual.
- Decision 6 `Мусульманські біженці`: automatic player branch. Factory branch = **+1 factory, +75 finances, +10 happiness**. Mobilization branch = **+1 military factory, +20 soldiers, −15 happiness**.
- `Золота залізниця`: Germany Approval; railway access manual.
- `Економічний протекціонізм`: Spirit-active condition once Spirits exist.

## France
- `Світовий лихвар` manual.
- `Американській друг`: USA Approval.
- `Кампанія в Галіполі`: foreign-country war condition + aggregate resources automatic; combat/location manual.
- `Лотаринзькі ресурси`: Admin Approval.
- `Парижське таксі`: Admin Approval + cap-exempt soldiers; map manual.
- `Обвалити франк`: affected countries and −150 finances manual.

## Great Britain
- `Імперська рівновага`: Imperial Influence extra resource; fixed approved exchanges via Deals; deterministic threshold effects in Trigger v2; political/random/colonial effects manual.
- Never restore removed 1:1.5 Golden Age exchange wording.
- `Спадщина промислової революції` manual.
- `Реконструкція флоту` manual 20 ships -> 50 finances.
- `Радіо “Ліберті”`: branch.
- `Лондонська угода`: Italy Approval; numeric branches automatic; politics/territory manual.
- `Чим ми гірші?!`: Admin Approval; front manual.
- `Never along, always together...`: France Approval; politics/basing manual.
- `Пусті обіцянки`: Arab/non-Arab branch, then Admin Approval next move. Rejection means no cost/no effects unless explicit failure branch.
- `Розвиток розвід-агенств`: unlimited; manual price edit after two uses.
- `Блокада`: Britain −80 ships automatic; selected-target/trade effects manual.

## USA
`Арсенал демократії` and `За океаном` are separate Spirits.
- `Арсенал демократії`: generic factory-money multiplier automatic; extra steel/oil yield manual.
- `За океаном`: `can_trade=false` initially, true at move 5; politics manual.
- `Кредити` manual.
- `Доктрина Монро`: Admin Approval.
- `Масова торгівля` manual.
- `Відновлення політичного стандарту`: fixed effects + deactivate `За океаном`; Major Crisis manual.
- `Спадщина світової культури`: seven targets manual; fixed USA-side effects may be automatic.

## Bulgaria
- `Імперський фенікс`: +1 military factory per newly acquired territory, manual.
- `Татковина — це все, що у нас є!`: Bulgaria −75/+5 automatic; target-country part manual.
- `Переозброєння`: NOT-at-war.
- `Гуманітарка`: runtime target.
- `Балканська дипломатія`: Serbia Approval.
- `Вибач, Стефане...`: history/timing automatic; politics/movement manual.

## Romania
- `Сидіти на двох стільцях`: while not at war, ONE of +50 finances/+5 happiness/+10 soldiers per signed political agreement, at most twice per move; manual (no authoritative treaty events).
- `Покажимо свою міць!` manual.
- `Врожай`: consumes normally but no automatic changes.
- `Карпатські володарі`: corrected +5 happiness only.
- `Румунський легіон`: runtime recipient.
- `Молдовське питання`: Russia Approval; casus belli manual.
- `Торгівля — наше все`: automatic completed-trade counter; recipients manual.
- `Війна війною, а гроші за розкладом` manual; preserve corrected post-sixth wording.
- `Чорноморський рейд` (Decision 10): rename only, same stable ID and runtime target −25 ships.

## Serbia
- `Сербський націоналізм` manual/low priority.
- `Порохова бочка` manual/low priority.
- `Всі сили для домовини!`: automatic deterministic exchange **20 happiness + 100 finances → 20 cap-exempt soldiers**; combat efficiency manual. Implement through the generic Deal system once Deals support cap-exempt military outputs. It is **unlimited** (`max_per_move = 0`); the source defines no use limit. Do not add Serbia-specific execution logic.
- `Місцева дипломатія`: Admin Approval.
- `Сараєвське вбивство`: history + OR + move timing automatic; casus belli/Major Crisis manual.
- `Французьке фінансування`: France Approval; free-form loan manual.
- `Брати по зброї`: Russia Approval.

## Greece
- `За нами Зевс!` manual.
- `Діти Ерени`: neutral recurring reward manual; World-War+at-war Spirit transition waits for Trigger v2.
- `Національний роскол` manual.
- `Колиска європейської цивілізації`: two-country selection.
- `Французька військова місія`: France Approval; separate decision 5.
- Decision 8 `Сила з небес`: WT >50 and −10 happiness automatic; worldwide infrastructure at 50% for this move manual, Greece-at-war exception unresolved.
- Decision 12 `Кумедні й лихі пригоди Алексіса Зорбаса`: Britain Approval; acceptance atomically applies Britain −150 finances/+15 steel and Greece +25 steel; decline no resources.
- `Смарагдове небо` manual; do not add global decision-disable solely for it.

## Belgium
- `Останні ресурси` manual.
- `Ротація в уряді` manual second decision; preserve Technical Commandant instructions.
- `Третя Гаазька конвенція`: only −5 WT automatic; rest manual.
- `Королевські узи`, `Експлуатація Конго`, `Артуре, воно сяє!`: decision-history conditions.
- `Вдалий політичний курс, Альберте!`: Admin Approval.
- `Мовне питання`: branch.
- `Пахне смаженим`: NOT-at-war.
- Decision 12 `Всесвітня виставка в Брюсселі`: −100 finances and WT −5 automatic; each human-defined participant gets +5 happiness manually, no participant limit/target slots.
- Old Decision 13 is removed. Former 14 `«Сила слова»` becomes number 13, retaining semantic ID `belgium-decision-14`, −75 finances/−5 happiness/WT −5 and unlimited use; no number 14 remains.

## UNR
Political Power is extra currency.
- `В чужій тіні` manual.
- `Праця народу` manual.
- `Українські січові стрільці`: history + Austria-Hungary Approval; acceptance grants +40 regular soldiers.
- `I Універсал`: Admin Approval; then fixed effects + deactivate `В чужій тіні`; autonomy manual.
- `II Універсал`: decision 6 used OR happiness <25%, plus Spirit removal.
- `Брест-Литовській договір`: Admin Approval; open-ended PP/resources/diplomacy manual.

## Hungary
- Starting `Фабрики: 0 (max 2)` is a simple unconditional fixed country cap and should be enforced through the accepted country `resource_caps` primitive (`factories.max = 2`), **not** through a Trigger. A purchase that would exceed the cap is rejected by the bot without charging its cost; do not invent a money-loss penalty from the source text.
- The old conditional Hungary steel `45 / 85` cap is removed by `SOURCE_CORRECTIONS.md` and must not be imported.
- `Віденський контроль` manual.
- `Монархія на двох — вигода для обох` manual; Main Commandant does not create bot role.
- `Мадяризація`: corrected fixed numeric version, no AH approval.
- `Хай живе Угорщина!`: fixed effects + remove `Віденський контроль`; independence manual.
- `Все для фронту`: intentionally unknown/no effects.
- `Розвиток краю`: fixed effects automatic; selected AH loyalty manual.

## Poland
Elite Support is extra currency.
- `Голос знизу` manual.
- `Відродження` manual.
- `Підтримка еліти`: Trigger v2; factory + military factory + shipyard all count in same “any 2 infrastructures” counter.
- `А чоботи вам витерти?`: Poland-side automatic; target part manual.
- `Ліпше свій гість, як чужих шість`: Admin Approval.
- `Рука Пілсудського`: foreign AH-at-war condition + AH Approval.
- `Велике Польське королівство`: Admin Approval + remove `Голос знизу`; politics manual.
- `Niech żyje Polska!`: Elite Support >10, −8 Elite Support/+30 happiness/+1 factory/+1 military factory + remove `Голос знизу`; independence manual.
- `Галицька культура`: AH Approval.
- `Варшавська угода`: UNR Approval; territory/casus belli manual.
- `Освоєння територій`: Admin Approval.

## Italy
Church Approval is extra resource.
- First Spirit `Італійська індустріалізація`: every second actual factory building_purchase → +50 finances, generic construction_count with threshold 2/each_threshold; cumulative across moves/reload. Other grants/assignments never count.
- `Спалити відьму`: selected target.
- `Італійський футуризм`: moves 1–4; missed-deadline penalty manual.
- `Тиша перед бурею`: Admin Approval; politics manual.
- other combat/territory/political special effects follow `MANUAL_MECHANICS.md`.

## Portugal
- `Серце торгівлі` manual.
- `Колоніальне постачання`: target effect manual; fixed Portugal cost may be automatic.
- `Друзі, спокійніше...`: NOT-at-war.

## Insurgents
- `Мир — народам!` manual.
- `Ультиматум Леніна`: UNR Approval; on accept exact set soldiers=0 and military_factories=0.
- `Переворот у Фінляндії`: only −100 finances automatic for now; do not invent future effects.

---

# 19. Low-priority board

Do not implement opportunistically:
- Russia construction/infrastructure purchase limit from `Колос на глиняних ногах`;
- possible future automation of Serbia `Сербський націоналізм`;
- possible future automation of Serbia `Порохова бочка`.

---

# 20. Import/validation contract

Do not import all countries before required generic primitives are stable.

When importing:
- before importing caps, scan the source for every resource limit. Import only unconditional fixed `min`/`max` bounds that remain authorized by `SOURCE_CORRECTIONS.md`; conditional/political caps are removed unless the user explicitly re-approves them;
- for any future **New rulebook**, if a cap depends on political status, autonomy/independence, Spirit state, controller, another resource/state condition, or anything more complex than one unconditional fixed bound, stop and ask the user whether it should be added, then double-check the correction/audit docs before implementation;
- canonical corrected dossier supplies full text;
- full manual descriptions stay intact;
- automatic effects use structured generic definitions;
- no country-specific Python hacks;
- preserve intentionally empty/unknown decisions;
- preserve repeatability;
- preserve corrected names;
- keep extra resources such as Political Power, Elite Support, Church Approval and Imperial Influence.

Before final 1910 acceptance:
- source-to-database completeness audit;
- multi-country ownership/permissions tests;
- branch/approval concurrency/reload tests;
- Trigger tests;
- National Spirit state tests;
- cap-exempt/can_trade/exact-set tests;
- WT one-time/persistent threshold tests;
- automatic long-war rule tests;
- Admin help/discoverability audit;
- EN/UK i18n contract;
- full hermetic suite;
- persistence/reload/R2-isolation checks;
- extend whole-game simulation where necessary.

Do not merge/deploy until the final 1910 system gets independent PASS.
