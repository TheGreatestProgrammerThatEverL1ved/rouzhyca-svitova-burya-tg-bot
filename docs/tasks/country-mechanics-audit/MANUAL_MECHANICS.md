# Manual mechanics tracker

This is the authoritative tracker for **human-handled mechanics/effects/conditions** after the final country-mechanics audit.

It is a planning tracker while the 1910 features are being implemented. After the final refinement pass, reconcile it with the actual bot and canonical country sources; the release operator checklist must contain only the portions still handled by humans then.

It is derived from:
- the original `Svitova_Burya_Countries.md`;
- the corrected 1910 rulebook;
- `RECONCILIATION.md`;
- `SOURCE_CORRECTIONS.md`.

This file does **not** replace the full country descriptions. Manual/political/combat text must still remain in the player-facing descriptions so players know the complete consequences of a mechanic.

## Status legend

- **PERMANENT MANUAL** — intentionally stays outside automated bot logic.
- **TEMP MANUAL → Trigger v2** — manually handled until Trigger v2 replaces/extends Trigger v1.
- **MANUAL UNTIL STEP: LAST** — deliberately deferred; see `TODO_LOW_PRIORITY.md`.
- **IN-BOT HUMAN APPROVAL** — a human decides through the bot. This is not an outside-bot resource edit; the bot consumes/resolves the decision and applies configured branches/effects.

## Cross-cutting manual boundaries

### Combat / War Managers — PERMANENT MANUAL
Humans resolve battle winners and base losses: winner 20%, loser 40%. Tactics modify these rates as written; percentage-point versus multiplicative interpretation is unresolved for Goal C.
Humans handle:
- battle tactics;
- battle winner/loser;
- combat efficiency percentages;
- attack/defence efficiency;
- forced battle outcomes;
- troop-specific efficiency;
- battle-count lifetimes for special units;
- battle casualty interpretation when it depends on front/unit context;
- movement speed and movement through provinces/fronts;
- “won a battle”, “held a front”, “winning against X”, “retreating N provinces”, and similar combat outcomes.

The bot may still apply aggregate soldier/ship resource changes that are explicitly defined after the human condition/result is resolved.

### Map / territory state — PERMANENT MANUAL
Humans handle:
- province/city/front ownership;
- occupation;
- colony control/loss;
- territorial gain/loss;
- percentage of a country/colony controlled;
- “enemy near Paris” and similar proximity;
- ports/straits/railway-map access;
- placement of granted troops into a specific province/colony/front.

### Politics / diplomacy — PERMANENT MANUAL
Starting agreements in Italy, Belgium, Germany, Austria-Hungary, Russia and France are description-only. Humans enforce alliances, guarantees, war-entry obligations and troop passage; no treaty/access state or Trigger is created.
Humans handle:
- casus belli validity and political consequences;
- alliances/blocs/protectorates/guarantees;
- territorial claims/promises/transfers;
- regime change/coups/independence as political facts;
- political statements;
- treaty interpretation;
- political treaty counters;
- diplomacy bans;
- free-form political agreements;
- Major Crises and their moderation;
- political party control/counts.

Where a Control Decision has a manual prerequisite but deterministic bot effects, the prerequisite normally becomes **Admin Approval** instead of being checked automatically.

### Admin Approval — IN-BOT HUMAN APPROVAL
- Player-facing name remains **Admin Approval**.
- Only SysAdmins can resolve it.
- One SysAdmin approval is enough.
- The originating Control Decision is consumed on move N.
- The approval prompt appears on move N+1.
- If approved, configured success effects/branch apply.
- If rejected and a specific failure branch exists, that branch applies.
- Default rejection = decision remains consumed and no effects apply.
- Do **not** add a persistent `Rejected by SysAdmins` state.
- If rejection was a mistake, SysAdmin may hot-fix by increasing the decision's allowed uses.

### Country Approval — IN-BOT HUMAN APPROVAL
- Prompt appears on the next move.
- **One current authorized player controlling the target country may accept or decline**.
- That single valid response resolves the approval; other controllers do not need to sign or confirm.
- Eligibility is checked when the response is submitted, so removed controllers lose access and newly assigned controllers can respond without changing the persisted request.
- If the target country currently has zero controllers, **one SysAdmin may accept or decline as fallback**. The fallback no longer applies once a controller exists again.
- Multi-country controllers may respond for any country they currently control.
- Trade signatures are a separate workflow; their signature rules do not apply to Country Approval.

### Player branches — IN-BOT HUMAN CHOICE
- Branch prompts are deferred to the next move.
- **One current authorized controller chooses the branch**, and that valid response resolves it.
- Eligibility is checked at response time; pending requests are not rewritten on ownership changes.
- If the acting country currently has zero controllers, **one SysAdmin may choose the branch as fallback** until a controller exists again.
- Do not collect confirmations or votes from the country's other controllers.
- Branch machinery should be reusable beyond Control Decisions so Trigger v2/National Spirits can use it later.


## Complete in-bot approval/adjudication catalog

These mechanics require a human decision **inside the bot**, even where all resulting numeric effects are automatic.

### Admin Approval — one SysAdmin is enough
- Germany — `Гетьманат Скоропадського`: confirm manual independence/treaty prerequisite.
- Ottoman Empire — `Закрити ворота в світ`: confirm the manual prerequisite/state.
- France — `Лотаринзькі ресурси`: adjudicate “if possible”.
- France — `Парижське таксі`: confirm “enemy near Paris”.
- Britain — `Чим ми гірші?!`: confirm prior chemical-weapon event.
- Britain — `Пусті обіцянки`: approve/reject uprising after Arab/non-Arab branch choice.
- USA — `Доктрина Монро`: decide whether sovereignty condition is satisfied.
- Serbia — `Місцева дипломатія`: stand in for Montenegro, which has no player controllers.
- Belgium — `Вдалий політичний курс, Альберте!`: adjudicate the condition.
- UNR — `I Універсал`: confirm Tsar-removal prerequisite.
- UNR — `Брест-Литовській договір`: adjudicate success/eligibility.
- Poland — `Ліпше свій гість, як чужих шість`: adjudicate war-on-Polish-territory/occupier condition.
- Poland — `Велике Польське королівство`: adjudicate territorial/autonomy prerequisite.
- Poland — `Освоєння територій`: adjudicate territorial-recognition prerequisite.
- Italy — `Тиша перед бурею`: adjudicate the negotiated political precondition.

### Country Approval — one authorized controller of the named country is enough
- Austria-Hungary — `Компроміс зерна і сталі`: Germany.
- Ottoman Empire — `Золота залізниця`: Germany.
- France — `Американській друг`: USA.
- Britain — `Лондонська угода`: Italy.
- Britain — `Never along, always together...`: France.
- Bulgaria — `Балканська дипломатія`: Serbia.
- Romania — `Молдовське питання`: Russia.
- Serbia — `Французьке фінансування`: France.
- Serbia — `Брати по зброї`: Russia.
- Greece — `Французька військова місія`: France.
- Greece — `Кумедні й лихі пригоди Алексіса Зорбаса`: Britain; accepted fixed resource bundle is automatic.
- UNR — `Українські січові стрільці`: Austria-Hungary.
- Poland — `Рука Пілсудського`: Austria-Hungary.
- Poland — `Галицька культура`: Austria-Hungary.
- Poland — `Варшавська угода`: UNR.
- Insurgents — `Ультиматум Леніна`: UNR.

### Player/controller branch confirmations
These are human choices inside the bot rather than off-bot manual effects:
- Austria-Hungary — `Галицьке питання`.
- Russia — `Галицько-Буковинське генерал-губернаторство`.
- Ottoman Empire — `Освітіть тіні європейських купців`.
- Ottoman Empire — `Мусульманські біженці`.
- Britain — `Радіо “Ліберті”`.
- Britain — `Пусті обіцянки` Arab/non-Arab choice.
- Belgium — `Мовне питання`.
- Any future Trigger v2/National Spirit branch that is explicitly configured to use the same generic resolution primitive.

### World War flag — PERMANENT MANUAL
- `world_war` / `Світова війна` is a separate Admin-maintained global 0/1 variable.
- 100% World Tension is **Total War / Тотальна війна**, not automatic World War.

### Political WT consequences — PERMANENT MANUAL
The numeric one-time WT threshold effects should be automated, but humans enforce political permissions such as:
- whether a casus belli is valid;
- the 25% ability to declare war with casus belli;
- the post-75% political/casus-belli behavior;
- the post-100% right to declare wars without casus belli.

### Temporary global production changes — PERMANENT MANUAL
Country mechanics that suppress factory/military-factory/shipyard production for everyone for a move remain manual. Do not build a global production-disable feature solely for these cases.

### Trade access / routes — PERMANENT MANUAL
Humans handle:
- sea-trade bans/blockades;
- strait access;
- railway-based access;
- route/geography-based trade restrictions.
Operational enforcement can be done through Admin-controlled country acceptance where appropriate.

### Country-specific extra production yields — PERMANENT MANUAL
Examples such as “each factory also gives steel/oil” remain manual rather than extending the normal production formula for one country.

### Random / Commander-created events — PERMANENT MANUAL
Random events and Chief/Main Commandant-created events remain human-run.

---

# Country-by-country manual tracker

## Німецька імперія

### National Spirit — `Модернізований Гегемон` — PERMANENT MANUAL
- all combat-efficiency effects;
- front-relative degradation;
- map movement consequences.

### National Spirit — `Спадщина Німецької промисловості` — PERMANENT MANUAL
Entire special conversion/use-limit behavior is intentionally manual.

### 1. `План Шліффена` — PERMANENT MANUAL
- penalty-free / special war declaration interpretation;
- political/casus-belli consequences.

### 2. `Ротація військової верхівки` — PERMANENT MANUAL
- combat-efficiency changes.

### 3. `Розвиток підводних човнів` — MIXED
Manual:
- US protest/veto;
- casus belli/political consequences.
Automatic:
- deterministic numeric country/global effects.

### 4. `Хімічна зброя` — MIXED
Manual:
- War Manager confirms front/defending condition;
- exact affected location/front.
Automatic:
- configured aggregate resource changes after approval/adjudication.

### 6. `Мобілізація в колоніях` — MIXED
Manual:
- where the troops are placed among colonies.
Automatic:
- aggregate soldier gain.

### 8. `Телеграма Ціммермана` — PERMANENT MANUAL
- diplomatic request;
- territorial promises/agreements;
- political consequences.

### 9. `Лєнін` — PERMANENT MANUAL
- whether Germany is “winning” the relevant front/war;
- overthrow/political consequence.

### 11. `Залізний вік` — PERMANENT MANUAL
- occupied-province requirement/map state.

### 12. `Центральноєвропейський митний союз` — PERMANENT MANUAL
- political membership;
- political agreement counts;
- union-state interpretation.

### 13. `Гроші — ось наша головна зброя` — PERMANENT MANUAL
Entire mechanic is manual, including:
- selecting the affected country;
- subtracting the target money;
- customs-union count/eligibility.

### 14. `Технічний центр світу` — PERMANENT MANUAL
- one-turn global military-factory production shutdown.

### 16. `Гетьманат Скоропадського` — MIXED
IN-BOT Admin Approval:
- confirms the manual independence/treaty prerequisite.
Manual outside bot:
- foreign-policy restriction and political interpretation.
Automatic after approval:
- deterministic resource effects;
- UNR **−15 happiness**;
- deactivate UNR `В чужій тіні`.

---

## Австро-Угорщина

### National Spirit — `Кровні узи` — PERMANENT MANUAL
Entire spirit is manual, including:
- battle-with-Germany trigger;
- selected loyalty reward;
- political treaty/trade-count interpretation;
- resulting manual rewards.

### `Брати по короні`
Austria-dominant conflict resolution is manual. Austria-Hungary and Hungary have independent Control Decision slots. If their selections conflict, the human game operator manually reverts Hungary's Control Decision. General multi-country ownership remains automated; no country-specific voting or priority rule is required.

### 2. `Голос народів` — MIXED
Manual:
- chosen loyalty +10.
Automatic:
- fixed money/tension effects.

### 4. `Віденський вальс` — MIXED
Manual:
- choosing/recording the four European countries that receive +10 happiness;
- applying those four +10 happiness effects;
- Romanian/Serbian conditional loyalty changes;
- all selected-loyalty consequences.
Automatic:
- fixed Austria-Hungary/Hungary numeric effects that do not depend on those selections.

### 6. `Розширення автономії краю` — MIXED
Manual:
- selected loyalty +25;
- all other loyalty changes.
Automatic:
- Hungary −10 happiness.

### 8. `Розподіл регіональних фінансів` — MIXED
Manual:
- selecting and applying the loyalty +10/−10 changes.
Automatic:
- fixed finance change.

### 9. `Високі мита` — MIXED
Manual:
- which neighbouring/interest-conflicting country is targeted;
- target country −125 finances;
- neighbour/interest eligibility.
Automatic:
- Austria-Hungary +50 finances.

---

## Російська імперія

### National Spirit — `Колос на глиняних ногах` — MANUAL UNTIL STEP: LAST
- max 2 infrastructure/construction purchases per move remains manually enforced until **Step: Last**; no automation before release.

### National Spirit — `Тюрма народів`
TEMP MANUAL → Trigger v2:
- recurring war-duration resource effect from the spirit.
PERMANENT MANUAL:
- combat efficiency;
- no-attack/front restrictions.

### National Spirit — `Вєлікая Пабєда!` — PERMANENT MANUAL
Entire spirit remains manual, including favorable-peace judgment and its reward.

### 2. `Хвиля патріотизму` — MIXED
Manual:
- political interpretation of why/how Russia entered the war/alliance obligation.
Automatic:
- bot-checkable at-war condition;
- immediate +20 happiness;
- Control-Decision-relative timer in Trigger v1.

### 3. `Вєлікоє отступлєніє!` — MIXED
Manual:
- retreat;
- front movement;
- combat efficiency.
Automatic:
- fixed resources and at-war condition where configured.

### 8. `Північний щит` — PERMANENT MANUAL
- special trade-access consequence.

### 11. `Технології` — MIXED
Manual:
- partner selection/negotiation;
- political/technical agreement details;
- combat-efficiency consequences.
Automatic:
- fixed deterministic resource changes only.

---

## Османська імперія

### National Spirit — `Шовкові кайдани`

Phase 9 clarification: the source does not identify the Control Decision that removes this Spirit. That route is deferred; an Admin deactivates it manually. Decision 1 does not implicitly remove it. Move-8 expiry and France/Britain approval removal stay automated through accepted generic definitions.

TEMP MANUAL → Trigger v2:
- timed/recurring National Spirit behavior;
- recurring branch choice until Trigger v2 supports National Spirits.
Permanent/manual political parts remain in description as applicable.

### National Spirit — `Меч і півмісяць` — PERMANENT MANUAL
Entire spirit remains manual, including:
- national-goal progress adjudication;
- combat-loss effect.

### 2. `Закрити ворота в світ` — MIXED
IN-BOT Admin Approval:
- manual prerequisite.
Manual:
- Black Sea/strait geography;
- trade-access restriction.
Automatic:
- configured deterministic resource effects after approval.

### 5. `Переслідування неприборканих народів` — MIXED
Manual:
- selected nation/group;
- revolt/political consequences.
Automatic:
- deterministic numeric effects.

### 8. `Золота залізниця` — MIXED
IN-BOT Germany Approval.
Manual:
- railway/trade-access consequences.

### 10. `Яничари` — MIXED
Manual:
- province where troops are placed.
Automatic:
- aggregate +25 soldiers.

### 12. `Операція “Бавовна”` — PERMANENT MANUAL
- special war declaration;
- bombardment;
- map/combat consequences.
Any fixed numeric cost/effect can still be recorded by the bot if configured.

---

## Франція

### National Spirit — `Імперія кохання` — PERMANENT MANUAL
- colony/territory-control conditions;
- colony-loss percentages;
- territorial-gain triggers;
- related human adjudication/rewards.

### National Spirit — `La Resistance` — PERMANENT MANUAL
- occupation state;
- occupier identity;
- map-related trigger/result.

### Unique mechanic — `Світовий лихвар` — PERMANENT MANUAL
Full loan lifecycle stays manual for now:
- loan amount;
- one outstanding loan;
- cooldown;
- repayment timing;
- default;
- penalties;
- bonus from passing borrowed money onward.

### 1. `Укріпити кордон` — PERMANENT MANUAL
- combat-tile/front modifier.
The fixed money cost may be recorded automatically if desired.

### 6. `російські позики` — PERMANENT MANUAL
- loan/debt terms and lifecycle.

### 9. `Кампанія в Галіполі` — MIXED
Manual:
- landing;
- naval/front placement;
- combat outcome.
Automatic:
- foreign-country war condition once supported;
- aggregate soldier/ship changes.

### 10. `Допомога на схід` — PERMANENT MANUAL
- whether the relevant straits are open.

### 13. `Парижське таксі` — MIXED
IN-BOT Admin Approval:
- “enemy near Paris”.
Manual:
- exact map/location deployment.
Automatic:
- cap-exempt soldier gain.

### 14. `Обвалити франк` — MIXED
Manual:
- which countries are affected;
- affected countries' −150 finances;
- any relationship that exists only because of manual loans.

---

## Великобританія

### Unique mechanic — `Імперська рівновага`
TEMP MANUAL → Trigger v2:
- deterministic recurring finance/happiness effects at Imperial Influence thresholds.
PERMANENT MANUAL:
- random events;
- colonial rebellion/support consequences;
- autonomy/independence consequences;
- open-ended reforms (“depends on your imagination”);
- other non-formalized political outcomes.
Automatic now/planned:
- Imperial Influence as extra resource;
- fixed exchanges supported through Deals.
Source correction:
- remove the old 1:1.5 Golden Age exchange rule.

### 1. `Спадщина промислової революції` — PERMANENT MANUAL
- one-turn special factory discount.

### 2. `Реконструкція флоту` — PERMANENT MANUAL
- Britain may manually exchange **20 ships → 50 finances**.
This intentionally remains two manual resource operations.

### 4. `Лондонська угода` — MIXED
IN-BOT Italy Approval.
Manual:
- territorial promises;
- protectorate promises;
- casus belli/political consequences.
Automatic:
- bot-checkable war/tension conditions;
- configured accept/reject numeric branches.

### 6. `Чим ми гірші?!` — MIXED
IN-BOT Admin Approval:
- confirms the prior chemical-weapon event.
Manual:
- exact affected front/location.
Automatic:
- configured aggregate numeric effect after approval.

### 7. `Новітні технології` — PERMANENT MANUAL
- special tank/army identity;
- 150% unit combat efficiency;
- three-battle lifetime;
- destroyed-unit state;
- repair/reconstitution adjudication.
Fixed initial costs may still be recorded if desired.

### 8. `Never along, always together...` — MIXED
IN-BOT France Approval.
Manual:
- political guarantee;
- common foreign-policy interpretation;
- troop basing on French territory.

### 9. `Пусті обіцянки` — MIXED
IN-BOT human workflow:
- Britain controllers choose Arab/non-Arab branch;
- SysAdmin Admin Approval follows on next move;
- rejection applies no cost/effects unless a future explicit failure branch is defined.
Manual:
- actual uprising region/state;
- local troop comparison;
- combat/uprising success interpretation.

### 10. `Розвиток розвід-агенств` — MIXED
Manual:
- intelligence disclosure by Commander;
- after two uses, SysAdmin manually changes/edits the price from 150 finances +15 Influence to **100 finances AND 10 Influence**.
Automatic:
- the decision itself may be used unlimited times;
- current configured cost can be charged by bot.

### 11. `Блокада` — MIXED
Automatic:
- Britain −80 ships.
Manual:
- selected target country;
- all target-country numeric effects;
- sea-trade restriction/blockade enforcement.

### 12. `Центр світу — це Британія!` — PERMANENT MANUAL
- one-turn global factory-income shutdown.

---

## США

### National Spirit — `Арсенал демократії` — MIXED
Automatic:
- standard factory-finance production multiplier.
Manual:
- each factory's country-specific +steel/+oil extra production.

### National Spirit — `За океаном` — MIXED
Automatic/planned:
- named Spirit state;
- `can_trade=false` initially;
- enable trade at start of move 5;
- block both sending and accepting while false.
Manual:
- other treaty restrictions;
- war-declaration political restrictions;
- ethnic/political justification.

### 1. `Кредити` — PERMANENT MANUAL
Manual:
- selected target country;
- 100-finance payment source;
- associated cross-country grant/payment bookkeeping.
Do not use branch workflow for this decision.

### 3. `Доктрина Монро` — IN-BOT Admin Approval
Human SysAdmin decides whether the sovereignty condition is satisfied; configured numeric effects may then be automatic.

### 4. `Масова торгівля` — PERMANENT MANUAL
Entire decision remains manual.

### 5. `Американський орел` — PERMANENT MANUAL
- troop movement by sea/map movement.

### 6. `Відновлення політичного стандарту` — MIXED
Automatic:
- fixed numeric effects;
- deactivate `За океаном`.
Manual:
- Major Crisis/political consequences.

### 7. `Спадщина світової культури` — MIXED
Manual:
- choosing/adjusting the seven target countries.
Automatic:
- fixed USA-side numeric effects and any bot-formalized global condition.

---

## Болгарія

### National Spirit — `Імперський фенікс` — PERMANENT MANUAL
- detect/confirm newly gained territory;
- apply +1 military factory for each newly acquired territory.

### 2. `Татковина — це все, що у нас є!` — MIXED
Automatic:
- Bulgaria −75 finances;
- Bulgaria +5 happiness.
Manual:
- target country selection;
- target country's effects;
- neighbour/interest eligibility.

### 9. `Курс на велику Болгарію` — PERMANENT MANUAL
- territorial claims/political demands.

### 12. `Вибач, Стефане...` — MIXED
Automatic:
- decision-history/timing prerequisite.
Manual:
- bloc switching;
- invasion;
- troop movement/political consequences.

---

## Румунія

### National Spirit — `Сидіти на двох стільцях` — PERMANENT MANUAL
While Romania is not at war, confirm each signed political agreement and apply ONE of +50 finances/+5 happiness/+10 soldiers, at most twice per move. Trades do not stand in for political treaty events.

### National Spirit — `Покажимо свою міць!` — PERMANENT MANUAL
Entire spirit is manual.

### 1. `Врожай` — PERMANENT MANUAL EFFECTS
- the decision exists in the bot and can be consumed;
- bot applies **no automatic gameplay changes**;
- human/Admin performs the described recipient/happiness/resource consequences manually;
- full effect text remains in description.

### 4. `Тиша у балканській бочці` — PERMANENT MANUAL
- political free-trade/alliance agreement.

### 5. `Молдовське питання` — MIXED
IN-BOT Russia Approval.
Manual:
- refusal casus belli/political consequence.
Automatic:
- configured accept/refuse numeric branch effects.

### 7. `Торгівля — наше все` — MIXED
Automatic:
- completed-trade counter.
Manual:
- two recipient-country selections/effects.

### 8. `Війна війною, а гроші за розкладом` — PERMANENT MANUAL
Entire infrastructure-sale mechanic is manual.
Corrected text:
- **Each infrastructure sold after the sixth gives 150 finances instead of 100.**

### 9. `Обвалити ринок чорного золота` — PERMANENT MANUAL
- exclusive/two-turn oil trade-access restriction.

---

## Сербія

### National Spirit — `Сербський націоналізм` — MANUAL UNTIL STEP: LAST
Entire spirit remains manual until **Step: Last**.
Possible future automation is excluded from release preparation.

### National Spirit — `Порохова бочка` — MANUAL UNTIL STEP: LAST
Entire spirit remains manual until **Step: Last**.
Possible Trigger/branch automation is excluded from release preparation.
Combat efficiency remains permanently manual.

### National Spirit — `Всі сили для домовини!` — MIXED
Automatic:
- fixed costs;
- **20 cap-exempt soldiers**.
Manual:
- special combat efficiency of those soldiers.

### 1. `Місцева дипломатія` — MIXED
IN-BOT Admin Approval because Montenegro has no player-controlled country entity.
Manual:
- military alliance/political meaning.

### 4. `Сараєвське вбивство` — MIXED
Automatic:
- decision history;
- OR condition;
- timing/current-move condition;
- fixed numeric changes.
Manual:
- casus belli;
- Major Crisis/political consequence.

### 5. `Французьке фінансування` — MIXED
IN-BOT France Approval for the formalized reward.
Manual:
- amount/timing/terms of the actual French loan agreement.

### 7. `Військовий завод у Крагуєваці` — PERMANENT MANUAL
- cumulative battle-loss accounting;
- how much may be restored (up to 30);
- front/battle interpretation.

### 8. `Нікола, тікай з села!` — PERMANENT MANUAL
- loss of Belgrade/homeland;
- retreat through Albania;
- transport by ships;
- infrastructure/control changes;
- map effects.

### 9. `Цвяхи робить би з цих людей` — PERMANENT MANUAL
- occupier identity/map state;
- apply effects to occupier after human adjudication.

### 10. `Покажемо їм свою стійкість!` — PERMANENT MANUAL
- whether the front was successfully held for 5 turns;
- all resulting adjudication/resource handling.

---

## Греція

### National Spirit — `За нами Зевс!` — PERMANENT MANUAL
Entire spirit remains manual because its trigger is battle outcome/information.

### National Spirit — `Діти Ерени`
PERMANENT MANUAL:
- neutral “every 2 turns choose +125 finances or +10 happiness” part.
TEMP MANUAL → Trigger v2:
- one-time branch/state transition when `world_war == 1 AND Greece is at war`: +20 iron, +25 soldiers, deactivate spirit.
- spirit termination on war entry until Trigger v2 can own National Spirit lifecycle.

### Unique mechanic — `Національний роскол` — PERMANENT MANUAL
- recurring Main Commandant-created crisis/event each move;
- all narrative/political choices.

### 7. `Аресе, дай же нам свою силу!` — PERMANENT MANUAL
- all combat-efficiency effects.

### 8. `Сила з небес` — MIXED
Automatic: WT >50 condition and Greece −10 happiness.
Manual: this move infrastructure works at 50% in all countries, preserving “крім вас, за умовою, що ви не у війні”. Greece-at-war exception is unresolved; carry it to Goal C OPEN_QUESTIONS.md.

### 11. `Смарагдове небо` — PERMANENT MANUAL
Entire “nobody may use a Control Decision this turn” consequence stays manual.
Do not add a global decision-disable feature solely for this.

---

## Бельгія

### Unique mechanic — `Країна-мурашник` — PERMANENT MANUAL
- detect half-country occupation;
- manually apply infrastructure loss/map-linked result.

### National Spirit — `Останні ресурси` — PERMANENT MANUAL
Entire spirit remains manual.

### National Spirit — `Ротація в уряді` — PERMANENT MANUAL
- bot still allows only one normal Control Decision;
- player tells the **Technical Commandant (Технічному коменданту)** the second decision;
- technical staff handles it manually.
This instruction must be present in the player-facing description.

### 1. `Третя Гаазька конвенція` — MIXED
Automatic:
- only **−5 World Tension**.
Manual:
- conference participation;
- country responses/count;
- whether 10+ agree;
- +150 finances/+10 happiness/other success effects;
- all political treaty consequences.

### 10. `Горіть у пеклі, спердливі Боші!` — PERMANENT MANUAL
- two-province retreat condition;
- destruction of infrastructure;
- attack/defence efficiency.

### 11. `Масова відбудова` — PERMANENT MANUAL
- war victory;
- all territories restored;
- compensation valuation/threshold;
- resulting reward adjudication.

### 12. `Всесвітня виставка в Брюсселі` — MIXED
Automatic: Belgium −100 finances, WT −5.
Manual: humans define all participants (no limit) and grant each +5 happiness.
Old empty 13 is removed; former `«Сила слова»` is now 13 with −5 happiness, retaining its other automatic effects.

---

## УНР

### National Spirit — `Дипломатія — наше все` — PERMANENT MANUAL
- political-party count/control;
- associated reward handling.

### National Spirit — `В чужій тіні` — PERMANENT MANUAL
- players are expected to obey the construction restriction;
- violations may be fined manually.
The bot does not enforce the construction lock.

### National Spirit — `Праця народу` — PERMANENT MANUAL
Entire spirit is manual.

### 3. `Зійти з рейок` — PERMANENT MANUAL
- independence/occupier state;
- choose infrastructure target;
- destruction/map consequence.

### 6. `I Універсал` — MIXED
IN-BOT Admin Approval:
- confirms the manual “Tsar removed” prerequisite.
Automatic after approval:
- fixed numeric effects;
- deactivate `В чужій тіні`.
Manual:
- actual political autonomy state.

### 8. `Брест-Литовській договір` — MIXED
IN-BOT Admin Approval.
Manual:
- open-ended Political Power ↔ resource exchanges;
- diplomatic terms;
- political consequences.
Fixed configured effects may be automated.

---

## Угорщина

### National Spirit — `Віденський контроль` — PERMANENT MANUAL
Entire spirit is manually enforced, including:
- foreign-policy authority;
- construction restrictions;
- max military-factory restriction;
- same-move Austria-Hungary/Hungary decision restriction.
When the source political condition ends, spirit removal may be recorded by bot where configured.

### National Spirit — `Монархія на двох — вигода для обох` — PERMANENT MANUAL
Entire spirit remains manual.
The game-rule adjudicator is the **Main Commandant**; this does **not** create a separate bot role.

### 3. `Балачки за спиною` — PERMANENT MANUAL
- free-form secret deal/resources/sphere-of-influence agreement.

### 5. `Чорна нафта — чорний шлях` — PERMANENT MANUAL
- arbitrary amount of oil sold;
- price/recipient;
- “if successful” interpretation;
- bonus handling.

### 6. `Коли лев мовить, левеня слухає!` — PERMANENT MANUAL
- exclusive political statements.

### 7. `Хай живе Угорщина!` — MIXED
Automatic:
- fixed numeric effects;
- deactivate `Віденський контроль`.
Manual:
- independence itself and political consequences.

### 8. `Угорський Лєнин` — PERMANENT MANUAL
- coup/regime-change consequence.
Any fixed numeric effects may still be recorded separately if desired.

### 10. `Розвиток краю` — MIXED
Manual:
- chosen Austria-Hungary loyalty +15.
Automatic:
- other fixed numeric effects.

---

## Польща

### National Spirit — `Голос знизу` — PERMANENT MANUAL
- construction/autonomy restriction is manually enforced;
- violations can be fined;
- territory-specific autonomy interpretation remains manual.

### National Spirit — `Відродження` — PERMANENT MANUAL
Entire spirit remains manual.
The game-rule adjudicator is the Main Commandant, but no separate bot role is created.

### Unique mechanic — `Підтримка еліти`
TEMP MANUAL → Trigger v2:
- +1 Elite Support for each +10 happiness event;
- +1 Elite Support per cumulative two infrastructure constructions.
Factory + military factory + shipyard all count to the same cumulative counter.
Direct fixed exchange 75 finances → 1 ES may be handled normally where configured.

### 1. `А чоботи вам витерти?` — MIXED
Automatic:
- Poland-side fixed resource effects.
Manual:
- choose eligible country;
- target-country effects;
- border/control eligibility.

### 2. `Ліпше свій гість, як чужих шість` — IN-BOT Admin Approval
Human SysAdmin adjudicates the war-on-Polish-territory/occupier condition. Configured branch/resource effects can then apply.

### 6. `Велике Польське королівство` — MIXED
IN-BOT Admin Approval.
Automatic after approval:
- configured numeric effects;
- deactivate `Голос знизу`.
Manual:
- 60%-territory condition;
- autonomy terms;
- construction/army permissions;
- political agreement.

### 7. `Niech żyje Polska!` — MIXED
Automatic:
- fixed numeric effects;
- deactivate `Голос знизу`.
Manual:
- declaration/recognition of political independence.

### 9. `Варшавська угода` — MIXED
IN-BOT UNR Approval.
Manual:
- territory transfer;
- casus belli/political consequences.

### 10. `Освоєння територій` — IN-BOT Admin Approval
Human approval stands in for the territory/recognition condition; configured numeric effects can then apply.

### 11. `Диво на Віслі` — PERMANENT MANUAL
- forced battle victory regardless of normal result.

---

## Італія

### National Spirit — `Італійська індустріалізація` — AUTOMATIC
Generic factory-purchase counter pays +50 finances per pair, across moves; grants do not count. Replaces the former political-treaty Spirit.

### National Spirit — `Політичний кульбіт` — PERMANENT MANUAL
- treaty/pact violation penalties being ignored.

### 6. `Церковна тиша` — PERMANENT MANUAL
- diplomacy ban against chosen country.

### 7. `Італійський футуризм` — MIXED
Automatic:
- decision availability on moves 1–4 / `current_move < 5`;
- normal fixed effects if used.
Manual:
- missed-deadline penalty if it was not used before move 5.

### 8. `Імперські амбіції` — PERMANENT MANUAL
- free political statements.

### 9. `Тиша перед бурею` — MIXED
IN-BOT Admin Approval.
Manual:
- diplomatic negotiation;
- territorial rights/promises;
- Suez request;
- Triple Alliance disclosures;
- other political terms.
Configured numeric success effects may apply after approval.

### 10. `Гей! Ми теж велика імперія!` — MIXED
Manual:
- territorial claims;
- casus belli.
Automatic:
- fixed numeric resource/tension effects where configured.

### 11. `Пустеля? Ми там знайдемо все, що треба` — PERMANENT MANUAL CONDITION
- whether Libya is controlled.
Resulting fixed numeric effects may be applied after human adjudication.

### 12. `Гарібальдійський легіон` — MIXED
Automatic:
- aggregate +20 soldiers and fixed cost.
Manual:
- volunteer deployment to another country's front/map.

---

## Португалія

### National Spirit — `Серце торгівлі` — PERMANENT MANUAL
Entire trade-count reward is intentionally manual to avoid abuse.

### 3. `Колонії, на захист!` — MIXED
Automatic:
- aggregate +25 soldiers and fixed costs.
Manual:
- selected colony placement.

### 4. `Старі друзі` — PERMANENT MANUAL POLITICAL EFFECT
- actual military action/war entry against the Triple Alliance.
Fixed resource effects may still be configured separately.

### 5. `Колоніальне постачання` — MIXED
Automatic:
- fixed Portugal-side cost if configured.
Manual:
- selected recipient country;
- recipient +20 iron.

---

## Повстанці

### National Spirit — `Мир — народам!` — PERMANENT MANUAL
- no military factories rule is manually enforced;
- violations may be fined.
No bot purchase/ownership lock is required for now.

### National Spirit — `Всі мають підкорятися марксизму!` — PERMANENT MANUAL
- province gain/loss detection;
- resulting soldier gain/loss.

### 2. `Ультиматум Леніна` — MIXED
IN-BOT UNR Approval.
Automatic on acceptance:
- configured Insurgent effects;
- exact assignments `UNR.soldiers = 0`;
- `UNR.military_factories = 0`.
Manual:
- political obligations such as troop passage / refusing White forces.

### 5. `Всю владу радам!` — MIXED
Manual:
- political-party ban.
Automatic:
- fixed numeric effects where configured.

### 7. `Комуністична утопія` — PERMANENT MANUAL CONDITION
- whether 75% of the former Russian Empire is controlled.
Fixed reward may be applied after human adjudication if desired.

### 3. `Переворот у Фінляндії`
Automatic:
- only −100 finances.
Manual/undefined:
- future outcome is intentionally not specified yet; do not invent one.

---

# Temporary manual systems to retire later

These are explicitly expected to become automated later and should not be mistaken for permanent manual design.

## Trigger v2
After Trigger v1 proves stable, Trigger v2 should replace/extend it to support:
- National Spirit timers/recurring effects;
- threshold-based National Spirit effects;
- event-history/counters;
- persistent National Spirit activation/deactivation logic;
- reusable branch resolution for Trigger-fired events.

Current TEMP MANUAL → Trigger v2 items include at least:
- Russia — `Тюрма народів` recurring war-duration Spirit effect;
- Ottoman Empire — `Шовкові кайдани`;
- Britain — deterministic `Імперська рівновага` threshold effects;
- Greece — automatic part of `Діти Ерени`;
- Poland — `Підтримка еліти` event/cumulative counters.

## Low-priority board — Step: Last
All three items below remain manual until **Step: Last**, after release preparation.
See `TODO_LOW_PRIORITY.md`:
- Russia — construction/infrastructure purchase limit from `Колос на глиняних ногах`;
- Serbia — possible future automation of `Сербський націоналізм`;
- Serbia — possible future automation of `Порохова бочка`.

---

# Operational rule

If this manual tracker, the corrected country source, the future `Countries_to_implement.md`, or production behavior disagree:

1. **Do not guess.**
2. Ask only for genuinely ambiguous automated behavior after inspecting country context; preserve manual-only questions for Goal C.
3. Preserve the full original/manual description until the ambiguity is resolved.
