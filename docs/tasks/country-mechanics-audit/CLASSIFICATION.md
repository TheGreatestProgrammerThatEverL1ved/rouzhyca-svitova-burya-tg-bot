> **SUPERSEDED BY LATEST RECONCILIATION:** This initial classification has been revised by the user's later decisions. Use `RECONCILIATION.md`, `SOURCE_CORRECTIONS.md`, and `QUESTIONS.md` until the final confirmed classification is produced.

# Country mechanics audit — surfaced classification

Source: uploaded `Svitova_Burya_Countries.md` (2,961 rendered lines).
Policy: frozen after all clarification questions.

This file intentionally lists only items that are not fully representable by the current generic engine.

Legend:
- **QUESTIONABLE / BOT+** — requires new generic bot support or a source/implementation decision.
- **MANUAL** — relevant mechanic should remain Admin / War Manager / political / map manual.
- Mixed items keep deterministic numeric effects in the bot while manual effects remain in the full description.

## Cross-cutting BOT+ requirements

- Deferred next-move resolution queue for country approvals, SysAdmin adjudication and player-choice branches.
- Control Decision branches and Country Approvals are single-responder workflows: one current controller of the acting/target country is sufficient, with a SysAdmin fallback only while the country has zero controllers. Do not reuse trade-signature unanimity.
- Runtime target selection for one/multiple countries and selected own extra resources.
- Condition grammar: NOT / OR / any-of, decision history, foreign-country war predicates.
- Relative timers/cooldowns/deadlines and causal event-history counters.
- Named National Spirits with activation/deactivation state.
- Bot-enforced construction locks/quotas and per-move decision/action limits.
- Cap-exempt soldier/ship pools, untradable and hidden at zero.
- Expanded fixed exchange/deal support where specifically needed.
- Absolute resource assignment where a branch requires a resource to become zero.
- Multi-country player ownership is deferred to the separate ownership redesign.

## Німецька імперія
- **QUESTIONABLE** — Нац. дух `Спадщина Німецької промисловості`: per-move max 2 conversions.
- **MANUAL** — Нац. дух `Модернізований Гегемон`: combat efficiency, front-relative decay, movement.
- **MANUAL** — 1 `План Шліффена`: penalty-free war declarations.
- **MANUAL** — 2 `Ротація військової верхівки`: combat efficiency.
- **MANUAL** — 3 `Розвиток підводних човнів`: protest/veto/casus belli; numeric effects remain automated.
- **MANUAL** — 4 `Хімічна зброя`: front/defending condition and location; aggregate soldier/money deltas can be automated.
- **QUESTIONABLE** — 5 `Тотальна війна`: “used 3 decisions” condition.
- **MANUAL** — 6 `Мобілізація в колоніях`: only colony placement manual; aggregate +30 soldiers automated.
- **QUESTIONABLE** — 7 `Розвиток флоту`: +20 ships exempt from oil cap.
- **MANUAL** — 8 `Телеграма Ціммермана`: diplomatic request/territorial promise.
- **MANUAL** — 9 `Лєнін`: “winning on front” and overthrow.
- **MANUAL** — 11 `Залізний вік`: occupied-province condition.
- **MANUAL** — 12 `Центральноєвропейський митний союз`: political membership/count.
- **QUESTIONABLE + MANUAL** — 13 `Гроші– ось наша головна зброя`: runtime target selection; customs-union count manual.
- **MANUAL** — 14 `Технічний центр світу`: one-turn global military-factory production shutdown.
- **QUESTIONABLE + MANUAL** — 16 `Гетьманат Скоропадського`: independence/treaty/foreign-policy state manual; source ambiguity `УНР: 15% щастя` has no sign.

## Австро-Угорщина
- **QUESTIONABLE + MANUAL** — Нац. дух `Кровні узи`: selected loyalty reward needs runtime own-resource target; battle win and political treaty count manual.
- **RESOLVED in `RECONCILIATION.md`** — `Брати по короні`: generic multi-country ownership is automated; Austria-dominant conflict handling is manual.
- **QUESTIONABLE** — 1 `Галицьке питання`: player choice/runtime target branches Poland vs UNR.
- **QUESTIONABLE** — 2 `Голос народів`: choose loyalty resource.
- **QUESTIONABLE** — 4 `Віденській вальс`: select four countries; conditional effects for Romania/Serbia.
- **QUESTIONABLE** — 6 `Розширення автономії краю`: chosen loyalty + “all others -10”.
- **QUESTIONABLE** — 7 `Австрійці та Угорці, на захист вітчизни!`: cap-exempt soldiers.
- **QUESTIONABLE** — 8 `Розподіл регіональних фінансів`: multi-select loyalty targets.
- **QUESTIONABLE + MANUAL** — 9 `Високі мита`: runtime country target; neighbour/interest eligibility manual.
- **QUESTIONABLE** — 10 `Компроміс зерна і сталі`: Germany approval branch.

## Російська імперія
- **QUESTIONABLE** — Нац. дух `Колос на глиняних ногах`: max 2 infrastructure purchases per move.
- **QUESTIONABLE + MANUAL** — Нац. дух `Тюрма народів`: 4-turn-at-war timer automated; combat efficiency/no-attack manual.
- **QUESTIONABLE** — Нац. дух `Вєлікая Пабєда!`: favorable peace requires SysAdmin adjudication before numeric reward.
- **QUESTIONABLE + MANUAL** — 2 `Хвиля патріотизму`: war-entry event + 3-move timer; alliance-obligation reason manual.
- **MANUAL** — 3 `Вєлікоє отступлєніє!`: retreat/combat efficiency.
- **QUESTIONABLE** — 7 `Галицько-Буковинське генерал-губернаторство`: choose factory vs military factory.
- **MANUAL** — 8 `Північний щит`: trade-access consequence.
- **QUESTIONABLE + MANUAL** — 11 `Технології`: runtime partner + approval; combat efficiency manual.

## Османська імперія
- **QUESTIONABLE** — Нац. дух `Шовкові кайдани`: named-spirit lifecycle, timed effects, recurring choice, France+Britain approval removal.
- **QUESTIONABLE + MANUAL** — Нац. дух `Меч і півмісяць`: national-goal progress trigger if automated; combat-loss rule manual.
- **QUESTIONABLE** — 1 `Освітіть тіні європейських купців`: factory vs military-factory choice.
- **QUESTIONABLE + MANUAL** — 2 `Закрити ворота в світ`: runtime country target; Black Sea/trade restriction manual.
- **QUESTIONABLE + MANUAL** — 5 `Переслідування неприборканих народів`: choose people/group; no-revolt effect manual.
- **QUESTIONABLE** — 6 `Мусульманські біженці`: factory vs mobilization branch.
- **QUESTIONABLE + MANUAL** — 8 `Золота залізниця`: Germany approval; railway trade-access manual.
- **MANUAL** — 10 `Яничари`: province placement only; aggregate +25 soldiers automated.
- **QUESTIONABLE** — 11 `Економічний протекціонізм`: condition on named spirit being removed.
- **MANUAL** — 12 `Операція “Бавовна”`: penalty-free war declaration/bombardment.

## Франція
- **MANUAL** — Нац. дух `Імперія кохання`: colony/territory control and territorial-gain triggers.
- **MANUAL** — Нац. дух `La Resistance`: occupation/occupier detection.
- **MANUAL** — `Світовий лихвар`: full loan lifecycle stays manual for now.
- **MANUAL** — 1 `Укріпити кордон`: combat modifier.
- **MANUAL** — 6 `російські позики`: loan/debt lifecycle.
- **QUESTIONABLE** — 7 `Американській друг`: USA approval branch.
- **QUESTIONABLE + MANUAL** — 9 `Кампанія в галіполі`: foreign-country war predicate; landing/combat manual.
- **MANUAL** — 10 `Допомога на схід`: straits-open condition.
- **QUESTIONABLE** — 12 `Лотаринзькі ресурси`: SysAdmin adjudication for “if possible”.
- **QUESTIONABLE + MANUAL** — 13 `Парижське таксі`: cap-exempt soldiers; enemy-near-Paris/location manual.
- **QUESTIONABLE + MANUAL** — 14 `Обвалити франк`: dynamic completed-trade target history; manual-loan relationships stay manual.

## Великобританія
- **QUESTIONABLE + MANUAL** — `Імперська рівновага`: Influence is stored; fixed Influence↔oil/steel exchanges need arbitrary-payment deals; open-ended reforms/random/colony consequences stay manual.
- **QUESTIONABLE** — 1 `Спадщина промислової революції`: one-move factory discount needs timed decision-active purchase modifier.
- **QUESTIONABLE** — 2 `Рекострукція флоту`: quantity-based 20 ships → 50 money exchange.
- **QUESTIONABLE** — 3 `Радіо “Ліберті”`: choose payment resource.
- **QUESTIONABLE + MANUAL** — 4 `Лондонська угода`: Italy accept/reject branches; territorial promises/protectorate/casus belli manual.
- **QUESTIONABLE + MANUAL** — 6 `Чим ми гірші?!`: previous-turn chemical-weapon event; exact territory effect manual.
- **MANUAL** — 7 `Новітні технології`: tank/unit combat efficiency and battle-count lifecycle.
- **QUESTIONABLE + MANUAL** — 8 `Never along...`: France approval; guarantees/political course/basing manual.
- **QUESTIONABLE + MANUAL** — 9 `Пусті обіцянки`: 300-vs-400 cost branch if retained; uprising/combat/Commander result manual.
- **QUESTIONABLE + MANUAL** — 10 `Розвиток розвід-агенств`: later payment branch/counter if tracked; intelligence disclosures remain manual.
- **QUESTIONABLE + MANUAL** — 11 `Блокада`: runtime country target; sea-trade restriction manual.
- **MANUAL** — 12 `Центр світу – це Британія!`: one-turn global factory-income shutdown.

## США
- **QUESTIONABLE + MANUAL** — Нац. дух `Арсенал демократії / За океаном`: named-spirit lifecycle; per-factory steel/oil and political treaty/war restrictions manual.
- **QUESTIONABLE** — 1 `Кредити`: runtime target + “target pays and approves OR USA pays” branch.
- **MANUAL** — 3 `Доктрина Монро`: sovereignty violation condition.
- **QUESTIONABLE** — 4 `Масова торгівля`: runtime target filtered to countries at war.
- **MANUAL** — 5 `Американський орел`: map movement.
- **QUESTIONABLE + MANUAL** — 6 `Відновлення політичного стандарту`: remove named spirit; Major Crisis manual.
- **QUESTIONABLE** — 7 `Спадщина світової культури`: choose 7 country targets; no-world-war uses Admin global flag.

## Болгарія
- **MANUAL** — Нац. дух `Імперський фенікс`: new-territory trigger.
- **QUESTIONABLE + MANUAL** — 2 `Татковина- це все, що у нас є!`: runtime country target; neighbour eligibility manual.
- **QUESTIONABLE** — 4 `Переозброєння`: NOT-at-war condition.
- **QUESTIONABLE** — 6 `Гуманітарка`: runtime target.
- **MANUAL** — 9 `Курс на велику Болгарію`: territorial claims.
- **QUESTIONABLE** — 11 `Балканська дипломатія`: Serbia approval.
- **QUESTIONABLE + MANUAL** — 12 `Вибач, Стефане...`: decision-history condition; bloc switch/invasion manual.

## Румунія
- **QUESTIONABLE + MANUAL** — Нац. дух `Сидіти на двох стільцях`: reward choice; political treaty trigger manual.
- **MANUAL** — Нац. дух `Покажимо свою міць!`: neighbour/alliance eligibility.
- **QUESTIONABLE + MANUAL** — 1 `Врожай`: runtime recipient; free-form sale/gift price manual.
- **QUESTIONABLE** — 2 `Карпатські володарі`: cross-item event/decision-history trigger for Austrian repression.
- **QUESTIONABLE** — 3 `Румунський легіон`: runtime target.
- **MANUAL** — 4 `Тиша у балканській бочці`: political free-trade/alliance agreement.
- **QUESTIONABLE + MANUAL** — 5 `Молдовське питання`: Russia accept/refuse branch; casus belli manual.
- **QUESTIONABLE** — 7 `Торгівля- наше все`: completed-trade counter + two runtime recipients.
- **QUESTIONABLE** — 8 `Війна війною, а гроші за розкладом`: per-move building-sale exchange + count/threshold rewards.
- **MANUAL** — 9 `Обвалити ринок чорного золота`: two-turn exclusive trade-access restriction.
- **QUESTIONABLE** — 10 `Цигани`: runtime target for forced ship loss.

## Сербія
- **QUESTIONABLE + MANUAL** — Нац. дух `Сербський націоналізм`: war-declared event + reward choice; combat efficiency manual.
- **QUESTIONABLE + MANUAL** — Нац. дух `Порохова бочка`: causal tension trigger + reward choice; world-war culpability/combat manual.
- **QUESTIONABLE + MANUAL** — Нац. дух `Всі сили для домовини!`: cap-exempt soldiers; their combat efficiency manual.
- **QUESTIONABLE** — 1 `Місцева дипломатія`: Montenegro approval.
- **QUESTIONABLE + MANUAL** — 4 `Сараєвське вбивство`: decision-history/OR/timing condition; casus belli/crisis manual.
- **QUESTIONABLE + MANUAL** — 5 `Французьке фінансування`: France approval; free-form credit terms manual.
- **QUESTIONABLE** — 6 `Брати по зброї`: Russia approval.
- **MANUAL** — 7 `Військовий завод у Крагуєваці`: cumulative battle-loss accounting/restore amount.
- **MANUAL** — 8 `Нікола, тікай з села!`: territory/retreat/transport/infrastructure control.
- **MANUAL** — 9 `Цвяхи робить би з цих людей`: occupier identity/map.
- **MANUAL** — 10 `Покажемо їм свою стійкість!`: held-front-for-5-turns adjudication.

## Греція
- **QUESTIONABLE + MANUAL** — Нац. дух `За нами Зевс!`: reward choice after adjudication; battle result/info manual.
- **QUESTIONABLE** — Нац. дух `Діти Ерени`: world-war trigger, NOT-at-war, every-2-turn timer, reward choice, spirit termination on war entry.
- **MANUAL** — `Національний роскол`: Commander-created crisis each turn.
- **QUESTIONABLE** — 1 `Колиска європейської цивілізації`: choose two country targets.
- **QUESTIONABLE** — 5 `Французька військова місія`: France approval. Source formatting issue: this is embedded under decision 4.
- **MANUAL** — 7 `Аресе, дай же нам свою силу!`: combat efficiency.
- **MANUAL** — 8 `Сила з небес`: one-turn global production shutdown.
- **QUESTIONABLE** — 11 `Смарагдове небо`: global one-turn Control-Decision lock needs explicit engine support if enforced.

## Бельгія
- **MANUAL** — Унікальна механіка `Країна-мурашник`: half-country occupation trigger.
- **QUESTIONABLE + MANUAL** — Нац. дух `Останні ресурси`: own-resource branch + cap-exempt soldiers; enemy-region branch manual.
- **QUESTIONABLE** — Нац. дух `Ротація в уряді`: temporary ability to use 2 Control Decisions in one move.
- **QUESTIONABLE** — 1 `Третя Гаазька конвенція`: multi-country approval collection with success threshold ≥10.
- **QUESTIONABLE** — 2 `Королевські узи`: decision-history condition.
- **QUESTIONABLE** — 4 `Експлуатація Конго`: decision-history condition.
- **QUESTIONABLE** — 5 `Артуре, воно сяє!`: decision-history condition.
- **QUESTIONABLE** — 6 `Вдалий політичний курс, Альберте!`: world-war event + five-turn timer + NOT-at-war.
- **QUESTIONABLE** — 7 `Мовне питання`: French vs Dutch branch.
- **QUESTIONABLE** — 8 `Пахне смаженим`: NOT-at-war condition.
- **MANUAL** — 10 `Горіть у пеклі, спердливі Боші!`: retreat condition/combat efficiency; infrastructure destruction Admin-applied.
- **MANUAL** — 11 `Масова відбудова`: victory/territory/compensation condition.

## УНР
- **MANUAL** — Нац. дух `Дипломатія — наше все`: political-party count/control.
- **QUESTIONABLE** — Нац. дух `В чужій тіні`: construction lock + named-spirit/autonomy state.
- **QUESTIONABLE + MANUAL** — Нац. дух `Праця народу`: runtime target + reward branch; territory-control eligibility manual.
- **MANUAL** — 3 `Зійти з рейок`: independence/occupier/infrastructure target state.
- **QUESTIONABLE** — 5 `Українські січові стрільці`: decision-history + Austria-Hungary approval.
- **QUESTIONABLE + MANUAL** — 6 `I Універсал`: named-spirit removal; Tsar-removal/political autonomy manual.
- **QUESTIONABLE** — 7 `II Універсал`: decision-history OR happiness + spirit removal.
- **QUESTIONABLE + MANUAL** — 8 `Брест-Литовській договір`: SysAdmin success branch; open-ended PS/resource/diplomatic terms manual.
- **MANUAL** — 5 `Всю владу радам!` (Повстанці, not УНР): party-ban state is political/manual. [Tracked under Повстанці below.]

## Угорщина
- **QUESTIONABLE + MANUAL** — Нац. дух `Віденський контроль`: same-move cross-country decision lock, construction/max-factory rules, spirit removal; foreign-policy authority manual.
- **QUESTIONABLE** — Нац. дух `Монархія на двох-вигода для обох`: SysAdmin adjudication + reward choice + chosen loyalty.
- **QUESTIONABLE** — 1 `Мадяризація`: optional Austria permission changes cost.
- **MANUAL** — 3 `Балачки за спиною`: free-form secret deal.
- **MANUAL** — 5 `Чорна нафта-чорний шлях`: arbitrary oil sale/undefined success.
- **MANUAL** — 6 `Коли лев мовить, левеня слухає!`: exclusive political statements.
- **QUESTIONABLE + MANUAL** — 7 `Хай живе Угорщина!`: remove `Віденський контроль`; independence itself manual.
- **MANUAL** — 8 `Угорський Лєнин`: regime change.
- **QUESTIONABLE** — 9 `Все для фронту`: “at war at least 4 moves” condition; source intentionally has no effect.
- **QUESTIONABLE** — 10 `Розвиток краю`: choose Austria-Hungary loyalty target.

## Польща
- **QUESTIONABLE + MANUAL** — Нац. дух `Голос з низу`: construction lock/spirit state; territory-specific autonomy manual.
- **QUESTIONABLE** — Нац. дух `Відродження`: SysAdmin adjudication + reward branch.
- **QUESTIONABLE** — Унікальна механіка `Підтримка еліти`: causal +10-happiness trigger and every-2-infrastructure counter.
- **QUESTIONABLE + MANUAL** — 1 `А чоботи вам витерти?`: runtime target; border/control eligibility manual.
- **MANUAL** — 2 `Ліпше свій гість, як чужих шість`: war-on-territory/occupier state.
- **QUESTIONABLE** — 4 `Рука Пілсудського`: foreign-country war predicate + Austria-Hungary approval.
- **QUESTIONABLE + MANUAL** — 6 `Велике Польське королівство`: Germany approval; 60%-territory/free-form autonomy terms manual.
- **MANUAL** — 7 `Niech żyje Polska!`: independence is political/manual; numeric effects and spirit removal can be automated.
- **QUESTIONABLE** — 8 `Галицька культура`: Austria-Hungary approval.
- **QUESTIONABLE + MANUAL** — 9 `Варшавська угода`: UNR approval; territory/casus belli manual.
- **QUESTIONABLE + MANUAL** — 10 `Освоєння територій`: Russia+UNR recognition approvals; actual territory control manual.
- **MANUAL** — 11 `Диво на Віслі`: forced battle victory.

## Італія
- **MANUAL** — Нац. дух `Тримати ногу у двох черевиках`: political-treaty count.
- **MANUAL** — Нац. дух `Політичний кульбіт`: treaty/pact penalties.
- **QUESTIONABLE** — 3 `Спалити відьму`: runtime country target.
- **MANUAL** — 6 `Церковна тиша`: diplomacy ban.
- **QUESTIONABLE** — 7 `Італійський футуризм`: move-1 deadline and automatic missed-deadline penalty.
- **MANUAL** — 8 `Імперські амбіції`: free political statements.
- **QUESTIONABLE + MANUAL** — 9 `Тиша перед бурею`: Britain+France approvals; diplomacy/territorial/Suez content manual.
- **MANUAL** — 10 `Гей! Ми теж велика імперія!`: casus belli/territorial claims.
- **MANUAL** — 11 `Пустеля? Ми там знайдемо все, що треба`: Libya-control condition.
- **MANUAL** — 12 `Гарібальдійський легіон`: volunteer deployment/location; aggregate +20 soldiers automated.

## Португалія
- **QUESTIONABLE** — Нац. дух `Серце торгівлі`: +50 every second completed resource-trade agreement.
- **MANUAL** — 3 `Колонії, на захист!`: colony placement only.
- **MANUAL** — 4 `Старі друзі`: military action declaration.
- **QUESTIONABLE** — 5 `Колоніальне постачання`: runtime target.
- **QUESTIONABLE** — 6 `Друзі, спокійніше...`: NOT-at-war condition.

## Повстанці
- **QUESTIONABLE** — Нац. дух `Мир-народам!`: block military-factory ownership/purchase.
- **MANUAL** — Нац. дух `Всі мають підкорятися марксизму!`: province gained/lost trigger.
- **QUESTIONABLE** — 2 `Ультиматум Леніна`: UNR approval + absolute set army/military factories to zero on accept.
- **QUESTIONABLE** — 3 `Переворот у Фінляндії`: next-move SysAdmin result; no numeric success/failure effects are specified.
- **MANUAL** — 5 `Всю владу радам!`: political-party ban/state; numeric effects are representable.
- **MANUAL** — 7 `Комуністична утопія`: 75%-territory condition.

## Source normalization notes
- Greece’s `5. Французька військова місія` is embedded inside the text of decision 4 instead of using its own `###` heading. Treat it as a separate Control Decision during import.
- Germany’s `16. Гетьманат Скоропадського` contains `УНР: 15% щастя` without an explicit sign. Do not infer whether this is +15, -15, or assignment until user confirmation.
- Empty/undefined-effect decisions such as Belgium 12/13 are still valid Control Decisions with no automated effects and therefore are not listed above.
