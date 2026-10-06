# Country source corrections

These are explicit corrections/clarifications supplied by the user after the initial `Svitova_Burya_Countries.md` audit. They must be applied when the country dossier/data is imported. They are **not** bot-engine implementation by themselves.

## Global/rulebook
- Game setting is **1910**, not 1936.
- Each move represents **3 months**.
- Global Tension threshold effects are one-time-only.
- `world_war` remains a separate Admin-maintained global 0/1 flag; 100% tension does not set it automatically. It must also be visible/editable through Global Variables, like tension, and readable by global conditions. Its existing top-level persisted value remains canonical; do not duplicate it in `global_variables`.
- The supplied amendment's 100% Global Tension heading is misnamed. Correct name: **`Тотальна війна` / `Total War`**. This is still only the 100% tension threshold, not the separate `world_war` flag.
- **Conditional resource caps are removed from the rules.** Do not import resource caps whose bound depends on political status, controller, autonomy/independence, Spirit state, or another condition. This explicitly removes the old UNR steel `45 max under Austria-Hungary / 80 when independent` and Hungary steel `45 max under Austria-Hungary / 85 when independent` rules. Simple unconditional fixed bounds such as `max: 200` remain valid.
- On every future **New rulebook** import/review, actively scan for resource caps more complex than one unconditional fixed `min`/`max`. If any appear, stop and ask the user whether that cap should be added before implementing or importing it; double-check this correction and the current implementation contract rather than assuming the new wording supersedes it.

## Німецька імперія
- Decision 16 `Гетьманат Скоропадського`: `УНР: 15% щастя` means **−15 happiness**.
- Decision 3 `Розвиток підводних човнів`: Germany's operation cost is **−100 finances** (plus −30 ships). The old unsigned `100 фін.` is explicitly a cost, not a gain.

## Австро-Угорщина
- Decision 3 `Пограбування Боснії`: the loyalty loss is **−30 Прихильності Боснійців та Хорватів**. The old wording `Сербів та Хорватів` was a source typo; there is no separate Serbian-loyalty meter here.
- Decision 10 `Компроміс зерна і сталі` is replaced by these deterministic effects after Germany approval:
  - **Угорщина:** −75 finances, −10 happiness.
  - **Австро-Угорщина:** +75 finances.
  - **Німеччина:** +125 finances.
  - The previous shared `+125 finances / +10 happiness` wording is deleted. Do not add any Austria-Hungary loyalty or Germany happiness effect.

## Російська імперія
- Decision 7 `Галицько-Буковинське генерал-губернаторство`: source text `УНР: - % 15 щастя` means **UNR −15 happiness** (and −50 finances). Do not interpret it as +15.

## Османська імперія
- `Шовкові кайдани` move-8 expiry: mandatory −2 factories / −2 military factories **clamp each balance at zero** and deactivate the Spirit even if either starting balance cannot cover the loss (confirmed during Phase 9 production validation).
- `Шовкові кайдани`: removal by an unnamed Control Decision is **deferred**. An Admin deactivates the Spirit manually; do not infer that Decision 1 removes it. Automatic move-8 expiry and the accepted France/Britain approval removal remain unchanged (confirmed during Phase 9 preflight).
- Decision 5 `Переслідування неприборканих народів`: Ottoman deterministic effects are **−10 happiness, −50 finances, +25 soldiers**. The old unsigned `10 щастя` is negative.
- Decision 6 `Мусульманські біженці`:
  - `Відправити на фабрики`: **+1 factory, +75 finances, +10 happiness**.
  - `Мобілізувати`: **+1 military factory, +20 soldiers, −15 happiness**.
  - These signs are explicit corrections; do not reinterpret the unsigned source values.

## Великобританія
- Correct decision name: **`Реконструкція флоту`**, not `Рекострукція флоту`.
- `Імперська рівновага / Золота епоха імперії`: remove the line saying resource exchange becomes **1:1.5** (example 15 influence → 10 oil).
- `Розвиток розвід-агенств`: the later price wording is **100 finances AND 10 Imperial Influence**, not OR. The Control Decision is an **unlimited-use exception**. Uses 1–2 use the original price; from use 3 onward the cheaper price is handled manually by SysAdmin/editing rather than automated price-step logic.

## Румунія
- `Карпатські володарі`: remove the clause `, але, якщо Австро-Угорщина проведе репресії, - 15% щастя` completely. Keep the +5% happiness effect.
- `Війна війною, а гроші за розкладом`: replace the old seven-infrastructure reward wording with:
  > Кожна продана інфраструктура після шостої дає 150 фінансів, а не 100.

## Сербія
- National Spirit `Всі сили для домовини!`: grant **20 cap-exempt soldiers**, not 40. Combat-efficiency text remains manual.
- Its deterministic exchange is **20 happiness + 100 finances → 20 cap-exempt soldiers**. The source gives no per-move or per-game use limit, so it is **unlimited**; do not invent a once-per-move/once-per-game restriction. Production mapping should use a generic Deal capability that can output to the cap-exempt military pool; Serbia itself must not require country-specific Python.

## Греція
- `Французька військова місія` is Control Decision **5**, separate from decision 4 despite the source formatting.

## Бельгія
- Goal B supersedes the empty placeholders: Decision 12 `Всесвітня виставка в Брюсселі` now applies Belgium −100 finances and WT −5; humans define participants and apply +5 happiness to each. Old Decision 13 `Політичне мовчання` is removed; former 14 `«Сила слова»` becomes 13 with −5 happiness (other effects/repeatability unchanged).
- `Ротація в уряді` description should explicitly tell players that the bot still lets them select only one Control Decision; the second is reported to the **Technical Commandant (Технічний комендант)** for manual handling.

## Угорщина
Replace Control Decision 1 with exactly this rule content:

### 1. Мадяризація

Проведіть ряд мадяризаційних заходів, щоб кожен куточок імперії спілкувався угорською.

**Угорщина:**
- +20% щастя
- −50 фін.

**Австро-Угорщина:**
- −10% прихильності всім
- −75 фін.

No Austria-Hungary approval/permission branch remains.

## Польща
- National Spirit name is **`Голос знизу`**, not `Голос з низу`.

## Італія
- `Італійський футуризм`: “1910” means the decision may be used on **moves 1–4** (before move 5). The missed-deadline penalty stays manual.

## УНР
- UNR Decision 5 `Українські січові стрільці`: after Austria-Hungary approval, grant **+40 regular soldiers**. The old unsigned `40 солдат` is a gain, not a cost (confirmed during Phase 9 preflight).

## Метери / extra resources explicitly confirmed
- UNR Political Power remains an extra resource/currency.
- Poland Elite Support remains an extra resource/currency.
- Italy Church Approval remains an extra resource.
- Britain Imperial Influence remains an extra resource.

## Goal B — current user-confirmed campaign sync

- Unsigned numeric effects normally mean gains unless wording/context establishes a cost or loss; previous explicit sign corrections above remain authoritative.
- Battle base losses: winner 20%, loser 40%, human-resolved. Tactic percentage modifiers retain source wording; percentage points versus multiplicative interpretation remains a manual-only question for Goal C.
- Greece 8 `Сила з небес`: WT >50, Greece −10 happiness automatic; infrastructure works at 50% worldwide this move manually, preserving “крім вас, за умовою, що ви не у війні”. Greece-at-war exception remains unresolved for Goal C.
- Greece 12 `Кумедні й лихі пригоди Алексіса Зорбаса`: Britain Approval; acceptance atomically gives Britain −150 finances/+15 steel and Greece +25 steel; decline changes no resources.
- Romania 10 is renamed `Чорноморський рейд`; identity and accepted mechanics remain. `Сидіти на двох стільцях`: while not at war, each signed political agreement permits ONE of +50 finances/+5 happiness/+10 soldiers, maximum twice per move, entirely manual.
- Bulgaria `Імперський фенікс`: +1 military factory per newly acquired territory, entirely manual.
- Britain starts at money 125, happiness 70, factories/military factories/shipyards 1 each, divisions 30, ships 40, steel 100, oil 160, Imperial Influence 50/100. Accepted bands stay 0–39/40–89/90–100.
- Poland 7: Elite Support strictly >10; −8 Elite Support, +30 happiness, +1 factory, +1 military factory; accepted `Голос знизу` deactivation preserved. Independence remains narrative/manual.
- Italy first Spirit is replaced by `Італійська індустріалізація`: every second purchased factory gives +50 finances through generic construction_count, across moves; Decision/Trigger/Admin/bootstrap/set grants do not count.
- Italy Triple Alliance defence only; Belgium British guarantee; Germany/Austria-Hungary Triple Alliance, close relations, mutual guarantees and reciprocal troop passage; Russia/France obligatory war-entry agreement: all description-only, enforced by humans without treaty/war/access state or Triggers.
