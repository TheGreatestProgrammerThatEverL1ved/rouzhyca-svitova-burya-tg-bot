# Country mechanics audit — latest reconciliation

This document is the **final authoritative bot-vs-manual reconciliation** for the country-mechanics audit. The initial `CLASSIFICATION.md` is superseded.

Legend:
- **AUTO** — intended to be handled by generic bot functionality.
- **AUTO + MANUAL** — bot handles only the stated deterministic part; the rest stays human-run and remains in the description.
- **MANUAL** — no automated gameplay effect beyond displaying/recording the mechanic unless explicitly stated.
- **APPROVAL** — deferred next-move approval workflow.

## Cross-cutting confirmed direction

- Global `world_war` = Admin-maintained 0/1 flag, exposed through Global Variables and global conditions, independent of tension.
- Global Tension thresholds = persisted **one-time triggers**.
- Add richer conditions: NOT / OR / any-of, decision history, foreign-country war state.
- Add a generic **Trigger** system in two stages: **Trigger v1** supports Control-Decision-driven triggers/timers only, but its data model/API must be designed with Trigger v2 in mind; **Trigger v2** replaces/extends v1 to National Spirits and other persistent/event-driven mechanics.
- Add **cap-exempt soldiers/ships**, untradable and hidden while zero.
- Add player-choice branches as a reusable resolution primitive. The branch/approval machinery should not be hard-wired to Control Decisions, even though Trigger v1 initially targets Control Decisions.
- Add country approval branches; **one authorized controller of that country is enough to accept or decline**. Do not collect approvals from every controller as if this were a trade. **Admin Approval** remains the player-facing name, but inside the bot it is resolved by **one SysAdmin approval**; there is no separate Main Commandant bot role.
- A manually adjudicated Control Decision condition generally becomes **Admin Approval**, unless the only nontrivial condition is a specific playable country's accept/decline. Game-rule references to the Main Commandant do not create a new bot role: SysAdmin remains the highest bot role.
- Approval/choice prompts appear on the **next move**, after the originating Control Decision is already consumed for its move.
- **Admin Approval lifecycle:** one SysAdmin approval is sufficient. Rejection does not restore the Control Decision. If a specific decision defines a failure branch, that failure branch resolves; otherwise rejection simply consumes the decision with no effects. Do **not** add a special persistent `Rejected by SysAdmins` decision state. If a rejection was a mistake, SysAdmin can hot-fix by increasing the decision's allowed uses.
- Named National Spirits should become stateful objects so active/inactive can be tested.
- Add per-country **`can_trade`**, Admin-editable. When false it blocks both initiating/sending and accepting/signing trades. USA starts false and becomes true at the start of move 5.
- Preserve descriptions for every political/combat/manual effect even when the bot does not execute it.
- General multi-country player ownership is a required implementation phase, but the product behavior is already decided: `player -> [countries]`, country selection before country menus/trades, one authorized controller is sufficient for a Control Decision branch or Country Approval, and eligibility is checked from current ownership when the response is submitted. Pending requests are not rewritten when ownership changes. If the relevant country has zero controllers, one SysAdmin may respond as a temporary fallback until a controller exists again. One controller who owns both sides of a trade signs for both sides; trade signatures remain a separate workflow and may still require their own signatures.

## Німецька імперія
- `Спадщина Німецької промисловості` — **MANUAL**.
- `Тотальна війна` — **AUTO** via decision-use history/counter.
- `Розвиток флоту` — **AUTO**, including cap-exempt ships.
- `Гроші — ось наша головна зброя` — **MANUAL**, including the money removal.
- `Гетьманат Скоропадського` — **Admin APPROVAL + AUTO + MANUAL**: after SysAdmin approves the manual independence/treaty prerequisite, apply deterministic numeric effects including UNR −15 happiness and deactivate UNR's `В чужій тіні`; foreign-policy restriction remains description/manual.

## Австро-Угорщина
- `Кровні узи` — **MANUAL**.
- `Брати по короні` — **MANUAL conflict rule**. General multi-country ownership lets players control Austria-Hungary and/or Hungary. Their Control Decision slots remain independent. If selections conflict, the human game operator manually reverts Hungary's Control Decision. The bot does not implement Austria-dominant voting, priority, special roles, or slot coupling.
- `Галицьке питання` — **AUTO**.
- `Голос народів` — **AUTO + MANUAL**: fixed finance/tension automatic; chosen loyalty +10 manual.
- `Віденський вальс` — **AUTO + MANUAL**: selected four countries' +10 happiness and all conditional Romanian/Serbian loyalty effects are manual; other fixed numeric effects automatic.
- `Розширення автономії краю` — **AUTO + MANUAL**: Hungary −10 happiness automatic; loyalty changes manual.
- `Австрійці та Угорці, на захист вітчизни!` — **AUTO**, including cap-exempt soldiers.
- `Розподіл регіональних фінансів` — **AUTO + MANUAL**: fixed finance change automatic; loyalty choices manual.
- `Високі мита` — **AUTO + MANUAL**: Austria-Hungary +50 automatic; chosen country's −125 manual.
- `Компроміс зерна і сталі` — **AUTO + Germany APPROVAL**.

## Російська імперія
- `Колос на глиняних ногах` — **AUTO eventually** as a generic per-country infrastructure/construction purchase limit; explicitly **not** a Deals limit. Implementation is placed on the low-priority to-do board.
- `Тюрма народів` — **AUTO in Trigger v2 + MANUAL combat**: the war-duration recurring resource effect is automated only once Trigger v2 supports National Spirits; until then it is manual. Combat efficiency/no-attack content stays manual.
- `Вєлікая Пабєда!` — **MANUAL**.
- `Хвиля патріотизму` — **AUTO via Control Decision + Trigger v1 + MANUAL political context**: current at-war condition/+20 happiness and the decision-relative timer are automated; alliance/political interpretation remains manual.
- `Вєлікоє отступлєніє!` — **AUTO + MANUAL**: resource changes and at-war condition automatic; combat/retreat content manual.
- `Галицько-Буковинське генерал-губернаторство` — **AUTO** through branch choice.
- `Технології` — **AUTO + MANUAL**: deterministic resource effects automatic; all other content manual.

## Османська імперія
- `Шовкові кайдани` — **AUTO in Trigger v2** using named-spirit state, timers/conditions, and reusable branches. Move-8 factory/military-factory losses clamp at zero and still deactivate the Spirit. Until Trigger v2 is implemented, its recurring/timed behavior is manual.
- `Меч і півмісяць` — **MANUAL**.
- `Освітіть тіні європейських купців` — **AUTO** through player branch.
- `Шовкові кайдани` removal by an unnamed Control Decision — **MANUAL / deferred**: Admin deactivation; Decision 1 does not remove it. Automatic expiry/France+Britain approval routes remain accepted.
- `Закрити ворота в світ` — **AUTO + Admin APPROVAL** for the manual condition; trade-access narrative remains manual.
- `Переслідування неприборканих народів` — **AUTO + MANUAL**: deterministic resources automatic; selected nation and nonnumeric consequences manual.
- `Мусульманські біженці` — **AUTO** through branches.
- `Золота залізниця` — **AUTO + Germany APPROVAL + MANUAL** railway access.
- `Економічний протекціонізм` — **AUTO** if active/inactive National Spirit state is implemented; otherwise Admin Approval fallback.

## Франція
- `Американській друг` — **AUTO + USA APPROVAL**.
- `Кампанія в Галіполі` — **AUTO + MANUAL**: add/check foreign-country `at war with` condition if missing; aggregate soldiers/ships automatic; combat/location content manual.
- `Лотаринзькі ресурси` — **Admin APPROVAL**.
- `Парижське таксі` — **AUTO + Admin APPROVAL**, including cap-exempt soldiers; “enemy near Paris” is the approval reason.
- `Обвалити франк` — affected countries' −150 finances are **MANUAL**.

## Великобританія
- `Імперська рівновага` — Imperial Influence **AUTO resource**; fixed exchanges through expanded Deals. Deterministic threshold-based recurring finance/happiness effects become **AUTO in Trigger v2**; until v2 they remain manual. Random/colonial/political content remains manual. Remove the 1:1.5 Golden Age exchange text.
- `Спадщина промислової революції` — **MANUAL**.
- `Реконструкція флоту` — **MANUAL**. Britain may exchange 20 ships for 50 finances; this is intentionally left as two simple manual resource operations rather than adding a quantity/expression feature.
- `Радіо “Ліберті”` — **AUTO** through branches.
- `Лондонська угода` — **AUTO + Italy APPROVAL + MANUAL**: current-state war/tension conditions automatic; accept/reject numeric branches automatic; territorial promises/protectorate/casus belli manual.
- `Чим ми гірші?!` — **Admin APPROVAL**; aggregate numeric effect may apply after approval, exact front location manual.
- `Never along, always together...` — **AUTO + France APPROVAL + MANUAL** political guarantees/basing.
- `Пусті обіцянки` — **AUTO branch + Admin APPROVAL + MANUAL combat/map outcome**: on the next-move resolution the controllers choose Arab/non-Arab first, then SysAdmin approves/rejects the uprising. If rejected, **no effects and no 300/400-finance cost apply**.
- `Розвиток розвід-агенств` — **unlimited-use exception**. The bot definition begins with cost −150 finances / −15 Influence. After two uses, the rule text says later uses cost 100 finances **AND** 10 Influence, but this price change is handled manually (e.g. SysAdmin edits the definition); do not build automatic price-step logic for it.
- `Блокада` — **AUTO + MANUAL**: Britain −80 ships automatic; selected-country effects and trade restriction manual.

## США
- `Арсенал демократії` and `За океаном` are **two separate National Spirits**.
- `Арсенал демократії` — standard factory-finance multiplier can be automatic; country-specific per-factory steel/oil remains manual.
- `За океаном` — named Spirit + **`can_trade=false` at start**, automatically **true at the start of move 5**; while false, both sending and accepting/signing trades are blocked. Other diplomatic/war restrictions remain manual.
- `Кредити` — target and 100-finance payment handled **MANUALLY**.
- `Доктрина Монро` — **Admin APPROVAL**.
- `Масова торгівля` — **MANUAL**.
- `Відновлення політичного стандарту` — **AUTO + MANUAL**: deactivate `За океаном`; Major Crisis manual.
- `Спадщина світової культури` — seven target countries handled **MANUALLY**; fixed USA-side numeric effects may remain automatic.

## Болгарія
- `Татковина — це все, що у нас є!` — Bulgaria −75 finances/+5 happiness **AUTO**; target country effects **MANUAL**.
- `Переозброєння` — **AUTO**, requires NOT-at-war.
- `Гуманітарка` — **AUTO** runtime target.
- `Балканська дипломатія` — **AUTO + Serbia APPROVAL**.
- `Вибач, Стефане...` — decision-history/timing **AUTO**; bloc switch/invasion/troop movement manual.

## Румунія
- `Сидіти на двох стільцях` — **MANUAL**.
- `Покажимо свою міць!` — **MANUAL**.
- `Врожай` — bot-visible Control Decision with **no automated changes**; relevant happiness change handled manually, full description retained.
- `Карпатські володарі` — source simplified to +5% happiness; repression clause removed.
- `Румунський легіон` — **AUTO** runtime recipient.
- `Молдовське питання` — **AUTO + Russia APPROVAL + MANUAL** refusal casus belli.
- `Торгівля — наше все` — **AUTO completed-trade counter**; the two recipient countries/effects remain manual.
- `Війна війною, а гроші за розкладом` — **MANUAL**, with source wording correction recorded separately.
- `Цигани` — **AUTO** runtime target for forced −25 ships.

## Сербія
- `Сербський націоналізм` — **MANUAL for now**. Potential future automation is recorded on the low-priority to-do board.
- `Порохова бочка` — **MANUAL for now**. Potential future Trigger/branch automation is recorded on the low-priority to-do board; army efficiency remains manual.
- `Всі сили для домовини!` — **AUTO + MANUAL**: 20 cap-exempt soldiers and fixed costs automatic; combat efficiency manual.
- `Місцева дипломатія` — **Admin APPROVAL** because Montenegro has no player controllers.
- `Сараєвське вбивство` — **AUTO + MANUAL**: decision history + OR + timing/current-move condition automatic; casus belli/Major Crisis manual.
- `Французьке фінансування` — **France APPROVAL** for +1 factory; free-form loan terms manual.
- `Брати по зброї` — **Russia APPROVAL**.

## Греція
- `За нами Зевс!` — **MANUAL**.
- `Діти Ерени` — **AUTO + MANUAL**: neutral recurring reward stays manual; one-time Trigger when `world_war == 1 AND Greece at war` gives +20 iron/+25 soldiers and deactivates Spirit.
- `Колиска європейської цивілізації` — **AUTO**, choose two countries.
- `Французька військова місія` — **France APPROVAL**, separate decision 5.
- `Смарагдове небо` — **MANUAL**; do not add a global Control Decision disable feature for it.

## Бельгія
- `Останні ресурси` — **MANUAL**.
- `Ротація в уряді` — **MANUAL**, with explicit Technical Commandant instruction in description.
- `Третя Гаазька конвенція` — **AUTO + MANUAL**: −5 Global Tension automatic; all other conference/acceptance results manual.
- `Королевські узи`, `Експлуатація Конго`, `Артуре, воно сяє!` — **AUTO** decision-history/ticker conditions.
- `Вдалий політичний курс, Альберте!` — **Admin APPROVAL**.
- `Мовне питання` — **AUTO** French vs Dutch branch.
- `Пахне смаженим` — **AUTO**, NOT-at-war.
- Decisions 12 and 13 — intentionally **EMPTY / in progress**.

## УНР
- Political Power remains an extra currency.
- `В чужій тіні` — **MANUAL**.
- `Праця народу` — **MANUAL**.
- `Українські січові стрільці` — **AUTO** decision-history condition + **Austria-Hungary APPROVAL**, granting +40 regular soldiers on acceptance.
- `I Універсал` — **Admin APPROVAL** for the manual Tsar-removal condition; after approval the numeric effects and deactivation of `В чужій тіні` are automatic. Autonomy/political state remains manual.
- `II Універсал` — **AUTO**: decision 6 used OR happiness <25%, plus Spirit removal.
- `Брест-Литовській договір` — **Admin APPROVAL**; open-ended Political Power/resource exchange and diplomacy remain manual.

## Угорщина
- `Віденський контроль` — **MANUAL**.
- `Монархія на двох — вигода для обох` — **MANUAL**; source refers to the **Main Commandant**, not SysAdmin.
- `Мадяризація` — corrected fixed numeric version, **AUTO**.
- `Хай живе Угорщина!` — **AUTO + MANUAL**: deactivate `Віденський контроль` and apply fixed numeric effects; independence itself manual.
- `Все для фронту` — source intentionally has **unknown/no effects**; retain as such.
- `Розвиток краю` — fixed numeric effects automatic; chosen Austria-Hungary +15 loyalty manual.

## Польща
- Elite Support remains an extra currency.
- `Голос знизу` — **MANUAL**.
- `Відродження` — **MANUAL**, adjudicated by the **Main Commandant**, not SysAdmin.
- `Підтримка еліти` — intended **AUTO in Trigger v2**. Factory + military factory + shipyard all count toward the same cumulative “any 2 infrastructures” counter.
- `А чоботи вам витерти?` — Poland-side changes automatic; selected country effects manual.
- `Ліпше свій гість, як чужих шість` — **Admin APPROVAL**.
- `Рука Пілсудського` — foreign Austria-Hungary-at-war condition **AUTO** + Austria-Hungary APPROVAL.
- `Велике Польське королівство` — **Admin APPROVAL**; deactivate `Голос знизу`; political/autonomy content manual.
- `Niech żyje Polska!` — numeric effects + deactivate `Голос знизу` automatic; independence manual.
- `Галицька культура` — Austria-Hungary APPROVAL.
- `Варшавська угода` — UNR APPROVAL; territory/casus belli manual.
- `Освоєння територій` — **Admin APPROVAL**.

## Італія
- Church Approval becomes an extra resource.
- `Спалити відьму` — **AUTO** selected-country target.
- `Італійський футуризм` — condition is **moves 1–4 / current move <5**; missed-deadline penalty manual.
- `Тиша перед бурею` — **Admin APPROVAL**; political content manual.

## Португалія
- `Серце торгівлі` — **MANUAL**.
- `Колоніальне постачання` — recipient effects manual; fixed Portugal-side cost may be automatic.
- `Друзі, спокійніше...` — **AUTO**, NOT-at-war.

## Повстанці
- `Мир — народам!` — **MANUAL**.
- `Ультиматум Леніна` — **UNR APPROVAL**; on acceptance the bot must support explicit exact assignments `soldiers = 0` and `military_factories = 0`. The current generic change engine does not yet support assignment, so exact-set is part of the new generic effect scope.
- `Переворот у Фінляндії` — only **−100 finances AUTO** for now; future outcome effects are intentionally unspecified.
