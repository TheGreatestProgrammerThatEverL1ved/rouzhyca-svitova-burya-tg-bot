# 1910 operator manual

Players and human game administrators can read the complete Ukrainian rules in
[COUNTRIES_HUMAN](COUNTRIES_HUMAN.md). Use [COUNTRIES](COUNTRIES.md) for the
complete technical reference, including automatic and
manual conditions and effects. Each of its 202 Decisions includes the original
full prose and a labelled account of current bot execution. The compact bot
descriptions render configured effects separately; they do not replace the
canonical dossier. Dossier
`Ручна дія (UK)` / `Manual action (EN)` entries map to the optional localized
`manual_action` field; 🟡 in player lists/details marks these interventions
separately from Decision availability/selection. Instructions appear in details
and public consumption broadcasts. Admins can edit both languages through the
Decision/Spirit editors; prose is never parsed into gameplay effects. This checklist
covers what humans must still do. Before a resource edit, check the selected
Decision/Trigger/Resolution result so you apply only the manual remainder once.
Use ordinary authorized Admin operations for outcomes; recovery/import is not
normal gameplay and must not award event-counter gains.

## Resource losses and payments

Confirmed forced consequences resolve even when a balance is insufficient; each
resource floors at zero. Do not retry or manually duplicate an already recorded
penalty. This includes rejection losses and choosing one unavoidable recurring
loss. Confirmed payments, investments, exchanges and required force commitments
need the full amount. Conditions only check eligibility; effects deduct resources.
Foreign accept-only contributions are checked when that country accepts, then
again before final application. Decline never requires its accept-only payment.
The [reviewed inventory](UNDERFLOW_INVENTORY.csv) covers all 299 negative typed
operations: 183 consequences, 90 payments/commitments, 26 unresolved deductions.
The unresolved entries keep their prior behavior; the source-specific questions
are in [OPEN_QUESTIONS](OPEN_QUESTIONS.md#underflow-convention-for-other-unflagged-losses).
These fresh definitions do not migrate initialized campaigns or accepted requests.

## Combat

Commanders determine battle outcome, tactics, troop effectiveness, attack/defence
bonuses, casualty interpretation, forced wins and special-unit lifetimes. Apply
base casualties: winner 20%, loser 40%. Consult the tactic-modifier item in
[OPEN_QUESTIONS](OPEN_QUESTIONS.md) before interpreting the source percentages.
Humans track front-specific losses, reserve restoration, transport and deployment;
the bot can record aggregate soldier/ship outcomes after adjudication.

## Map and territory

Maintain occupation, territorial gain/loss, province/front movement, city/port
control and colonies outside the bot. Confirm proximity, controlled percentages
and where troops are deployed. Map-dependent rewards/penalties are manually
recorded; a resource grant does not place a unit or transfer territory.

## Politics and diplomacy

Humans enforce alliances, guarantees, treaty terms, political independence,
regime change, party counts, casus belli, free/paid statements and Major Crises.
Judge national-goal progress and victory. Chief Commander authority remains human.

The starting agreements are **description-only**: Germany/Austria-Hungary's
Triple Alliance, mutual guarantees and reciprocal passage; Italy's defence-only
Triple Alliance; Britain's Belgian guarantee; Russia/France's obligatory war-entry
agreement; Britain's other described diplomatic relations. They do not create
treaty/access/war state or Triggers. Humans enforce them.

Admin sets `world_war` independently in Global Variables when human adjudication
establishes World War; WT 100 is Total War, not that flag. Humans enforce current-WT
political permissions and judge artificial-war casus belli. The bot applies
once-only WT resources, current inflation and automatic long-war happiness;
do not duplicate those numeric penalties manually.

## Routes and access

Judge straits, sea blockades, railway/port/geographic access and movement/trade
conditions. Apply manual route-related consequences and coordinate with players.
Admin `can_trade` is an explicit whole-country trade switch; it does not model
individual routes. Never infer route permission from the ability to press Trade.

## Human responses inside the bot

Decision consumption in N precedes available choices/approvals in N+1. A branch or
Country Approval needs one **current** country controller; one SysAdmin can answer
only when the country has zero controllers. Admin Approval needs one SysAdmin,
not an additional Commander bot role. Trades retain their separate controller
signature requirements. Respond through the pending inbox, including target
binding/confirmation where requested; the bot applies configured outcomes.

Default rejection leaves the Decision consumed and applies nothing; an explicit
failure branch applies its own bundle. Mistaken rejection can be corrected by
SysAdmin adjusting allowed uses through the editor. Do not grant the success
bundle manually just because an approval is pending. Older accepted Spirit
requests remain answerable after deactivation; future ticks stop automatically.
Ottoman recurring choices and consent routes use this same response machinery.

## Current campaign interventions

This table supplements the cross-cutting categories above. Fixed automatic costs
or rewards can coexist with the listed manual remainder. Read the dossier and
actual committed outcome before applying it.

| When / country mechanic | Human action still required |
| --- | --- |
| Russia **Колос на глиняних ногах — Step: Last** | Enforce at most two infrastructure/construction purchases per move. This is not a Deal limit. |
| Serbia **Сербський націоналізм — Step: Last** | Adjudicate declaration versus invasion, defence efficiency and all stated rewards. Entire Spirit remains manual. |
| Serbia **Порохова бочка — Step: Last** | Track Serbia-caused WT increases, choose/apply rewards and judge World War responsibility/exemptions. Entire Spirit remains manual. |
| Greece Decision 8 **Сила з небес** | For that move apply the worldwide 50%-infrastructure output rule. The bot checks WT >50 and deducts Greece's 10 happiness only; the Greece-at-war scope question is centralized in OPEN_QUESTIONS. Coordinate temporary accounting and restore normal output afterward. |
| Romania **Сидіти на двох стільцях** | While not at war, verify each signed political agreement and apply ONE of +50 finances / +5 happiness / +10 soldiers, **at most twice per move**. Bot trades are not political treaty events. |
| Bulgaria **Імперський фенікс** | Verify each newly acquired territory and grant **+1 military factory** per territory. |
| Bulgaria Decision 9 **Курс на велику Болгарію** | Record the casus belli against Serbia and Greece with the Commander/Admin. War declarations and territorial changes remain manual; the configured +10 happiness, +50 finances and WT +7 remain automatic. |
| Belgium Decision 10 **Горіть у пеклі, смертливі Боші!** | Commander/Admin adjudicates the retreat by 2 provinces and destruction of all factories/military factories. Manually track defence efficiency 200% and attack efficiency 50% for **three moves**; no battle or expiry timer is automated. |
| Belgium Decision 12 **Всесвітня виставка в Брюсселі** | Define all **participants (no limit)** and grant each +5 happiness. The bot applies Belgium −100 finances and WT −5; do not repeat them. |
| Belgium **Ротація в уряді** | Account for its 200-finance cost; player selects only one Decision in the bot and reports the second to the **Technical Commandant (Технічний комендант)** for manual handling. |
| Austria-Hungary / Hungary **Брати по короні**, **Віденський контроль** | Resolve Austria's conflict priority and manually revert Hungary's conflicting selection; enforce the written same-move restriction. The bot keeps independent country slots and generic ownership. Enforce Hungary's manual construction/military-factory restrictions; its unconditional factory max 2 is already automatic. |
| UNR **В чужій тіні**, Poland **Голос знизу**, Insurgents **Мир-народам!** | Enforce political construction/ownership restrictions, and record authorized Spirit state changes where needed. Bot purchase locks are not implemented; any violation remedy is human adjudication. Insurgent regular soldiers remain tradeable: active `insurgents-spirit-01` applies `division_cap_multiplier = 999.0` (steel ×999; 0 steel →0, 1 →999, 30 →29,970). Steel remains tradeable; at least one steel is needed. Exempt pools are unchanged; deactivation restores normal caps. See the resolved interpretation in OPEN_QUESTIONS. |
| Germany **Спадщина Німецької промисловості** | Convert factories/military factories manually and enforce at most two conversions per move. |
| Germany customs union / **Гроші — ось наша головна зброя**; Austria-Hungary **Кровні узи** | Track political membership/treaty counts and combat-linked rewards. Germany's targeted money removal is entirely manual. |
| Austria-Hungary **Голос народів**, **Віденський вальс**, **Розширення автономії краю**, **Розподіл регіональних фінансів**, **Високі мита** | Choose/apply loyalty outcomes, four invited countries' +10 happiness and targeted tariff −125 finances. Fixed configured self/foreign effects remain automatic. |
| Temporary production/diplomacy exclusions | Germany **Технічний центр світу**: no military-factory soldier output that move; Britain **Центр світу — це Британія!**: no factory income that move; Greece **Смарагдове небо**: no country's Decision use that move; Italy **Церковна тиша**: chosen country's diplomacy ban. Coordinate outside the bot. |
| Britain **Спадщина промислової революції** | Apply the one-move factory discount. |
| Britain Decision 2 **Реконструкція флоту** | Automated R5.2: one lifetime use creates one next-move choice, Exchange exactly 20 Ships → 50 Finances or Skip permanently with no resource changes. Selection/consumption require no Ships and transfer nothing. Exchange requires full payment from aggregate Ships (regular first, then cap-exempt); insufficiency transfers nothing and keeps the request pending for retry, without a separate deadline. Extra Ships never yield extra batches. Do not perform the exchange manually. UK: Після одноразового використання оберіть у боті один обмін 20 кораблів на 50 фінансів або пропуск назавжди. За нестачі кораблів запит залишається для повторної спроби. Не дублюйте вручну. |
| Britain **Розвиток розвід-агенств** | Commander supplies intelligence; after two uses SysAdmin edits/handles later cost as 100 finances **AND** 10 Imperial Influence. Unlimited use is already configured; no automatic stepped pricing. |
| Britain **Імперська рівновага**, **Блокада** | Judge colonies/autonomy/random events and open-ended reforms. For blockade choose target, apply its penalties and enforce sea access. Recurring numeric influence-band effects and fixed Deals are already automatic. |
| USA **Арсенал демократії**, **За океаном** | Manually grant each factory's extra +10 steel / +10 oil per move. Factory-money multiplier, trade opening at the **opening of move 3**, and Spirit deactivation **after move 6 (opening move 7)** are automatic; trading is blocked during moves 1–2. Other isolation/war restrictions, including no war declarations before move 6, remain human. |
| France **Світовий лихвар**, **російські позики**; Serbia **Французьке фінансування** | Keep loan records, outstanding balances, cooldown/repayment deadlines, onward-loan bonuses and default sanctions; free-form terms remain outside bot accounting. Automatic approval rewards do not settle debts. |
| France **Обвалити франк**; USA **Кредити**, **Масова торгівля**, culture conference; Bulgaria **Татковина**; Romania **Врожай**, **Торгівля — наше все**; Poland **А чоботи вам витерти?**; Portugal **Колоніальне постачання** | Choose eligible manual recipients and apply their stated effects/payment. Romania harvest has no automatic changes; its trade-count Decision automates the prerequisite/self effects, not the two recipient rewards. |
| France colonial/occupation Spirits; Russia **Вєлікая Пабєда!**; Ottoman **Меч і півмісяць**; Greece **За нами Зевс!**; Belgium **Останні ресурси**, **Країна-мурашник**, reconstruction; Insurgent province Spirit | Adjudicate map/battle/goal-triggered outcomes and record the resulting rewards/losses. |
| Romania **Покажемо свою міць!**, infrastructure sales and oil monopoly; Portugal **Серце торгівлі** | Assess neighbours/alliances and rewards; track manual infrastructure-sale count/price and two-move oil restriction. Portugal's every-second-trade reward deliberately stays manual. |
| UNR political parties/**Праця народу**/PP exchanges; Hungary **Монархія на двох**, secret/oil agreements; Poland **Відродження** | Chief Commander judges political progress and free-form exchanges, recipient/loyalty selections and associated resource outcomes. Independence remains a **political independence** judgment, even if the bot removes a Spirit. |
| Greece **Діти Ерени**, **Національний розкол** | Track neutral every-two-move choice/reward and Commander-created crises. World War + Greek war entry's one-time grant/deactivation is already automatic. |
| Ottoman **Шовкові кайдани** | Admin may manually deactivate via the unnamed-Decision route; Decision 1 does not remove it. Move-4 activation, recurring requests, move-8 clamped losses/expiry and configured France/Britain consent route are automatic. |
| Italy **Італійський футуризм** missed before move 5 | Automatic once on entering move 5: −1 factory / −15 happiness if `italy-decision-07` has no committed stable-ID use; selection alone does not count. Losses floor at zero and retain requested/applied receipts. Do not repeat manually. UK: Бот один раз застосовує штраф на початку 5-го ходу, якщо рішення не було успішно використане; втрати обмежені нулем. Не дублюйте вручну. Availability on moves 1–4, consumed-Decision effects and factory-purchase industrialization rewards remain automatic; grants do not count as purchases. |

Combat/map/political portions of every other Decision remain under the same
cross-cutting responsibilities, including troop placement, front restoration,
casus belli, promises, crises and political changes. Hungary Decision 9 has no
specified resource effects; Insurgent Decision 3 has only its stated −100-finance
cost. Do not invent missing follow-up rewards. Their intentional no-effect/undefined
outcome boundaries were explicitly accepted, rather than pending automation.

## Applying confirmed corrections to an existing campaign

The current USA timing correction supersedes the earlier fourth-move trade
opening: trade opens at the beginning of move 3; war declarations are permitted
from move 6, with the other Spirit conditions still adjudicated by the Commander.
Decision 6 retains its existing text and effects. The Spirit automatically
becomes inactive after move 6 completes, at the opening of move 7; its definition
and complete rules remain readable. Earlier removal is not applied a second time.
Fresh definitions include `usa-isolation-expiry` for that boundary. An existing
initialized campaign does not acquire this Trigger on restart; adding it through
the Admin Trigger editor remains part of a separately authorized operator task.

The five confirmed corrections update the dossier and `config.json` for a fresh
bootstrap. Britain's starting finances are **150** and factories **2**; its other
starting resources, modifiers and Deals are unchanged. An installed Normal or
Testing database owns its definitions and progression. The existing dataset
receipt stays `svitova-burya-1910:v1`; restarting with corrected configuration
does not update that database or its Testing baseline.

The minimum safe next step is a **separately authorized, backup-first operator
task** using the existing editors. No active database, R2 or Heroku was accessed
or migrated for these corrections.

1. Coordinate a quiet maintenance window, verify the visible Normal/Testing mode,
   and use SysAdmin **Download Database** to archive the complete active snapshot
   before any edit. Treat each mode separately. Review the export's current move,
   definitions/revisions, accepted requests and `usa-trade-unlock` occurrences;
   compare the affected fields with the dossier before preparing edits. Preserve
   any unrelated manual changes. Do not reset, clear receipts, rebootstrap or
   upload the fresh config as a database.
2. Through the existing Admin Decision editors, edit only the corrected text and
   UK/EN manual actions on `austria-hungary-decision-04`, `belgium-decision-10` and
   `bulgaria-decision-09`. Use the current dossier timing for `usa-spirit-02`:
   trading opens on move 3 and war declarations are permitted from move 6.
   Preserve independent country prose when updating the description and UK/EN
   reporting instruction. Preserve IDs,
   numeric effects, active/enabled state and other fields; normal saves increment
   definition revisions. Accepted requests, Decision-use snapshots and histories
   retain their original content; do not rewrite them.
3. In Admin **Triggers**, edit the existing `usa-trade-unlock`, using **Other source
   JSON**: `{"kind":"opening_move","country":"США","move":3}`. Preserve its
   enabled state, conditions and `set_country_flag can_trade=true` action. Save
   checks the current revision and changes future sources only. If move 3 has
   already opened, this edit will not replay it; after reviewing progression and
   any deliberate trade override, separately authorize setting USA `can_trade`
   to true through Admin **Country trade access → USA → Restore trades** if a
   catch-up is needed. Do not recreate
   opening facts or delete an old occurrence. An earlier move-5 occurrence stays
   immutable.
4. Do not set progressed British balances to fresh starting values or blindly
   grant +25 finances/+1 factory. Review the archived starting data and intervening
   production, purchases, losses and manual changes; any compensating adjustment
   requires its own explicit ruling. For a confirmed pristine, unplayed campaign,
   the authorized operator can bring just money/factories to 150/2 through Admin
   **Give Resources**, using reviewed deltas (+25/+1 only if the export still
   shows 125/1). Historical manual outcomes are not replayed.
5. Export again and compare before/after: only approved fields, their normal
   revision increments and any explicitly ruled state adjustments may differ.
   Verify unchanged ownership, progression, histories, receipts, pending work and
   unrelated settings. Reload an isolated copy with `remote_mirror=None` before
   declaring the operator task complete. Keep both backups; recovery/import is
   reserved for rollback, not the normal correction path.

## Confirmed corrections after dossier restoration

Romania Decision 10 (`romania-decision-10`) is a destructive raid: Romania pays
50 finances and chooses one foreign country; the deferred effect removes 25 ships
from that target and gives Romania none. Preserve the existing condition, timing,
selection and payment rules. The reviewed forced-loss convention explicitly floors the target ship loss at zero.

Fresh 1910 bootstrap and the pristine tracked baseline include the approved
Insurgents multiplier. Bootstrap does not migrate initialized campaigns. If an
existing active database still has the old Spirit definition, it requires a
separate authorized update; do not manually move soldiers into exempt pools.

R5.1 adds `italy-futurism-deadline` only to fresh bootstrap definitions and the
tracked 1910/Testing seeds. Installed campaigns are unchanged by restart or
configuration updates. Adding it to a running campaign requires a separate
authorized operator task; no past opening is replayed. Its exact-ID condition
retains the engine’s separation of legacy number-only receipts and different
Decision identities, even when they share display number 7.
