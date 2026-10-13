# Unresolved campaign-rule meanings

This is the authoritative ambiguity list. Items are **unresolved** unless
explicitly marked **resolved** below. Source wording is preserved; recommendations
are suggestions for human review, not adopted rules. Unresolved items do not
authorize runtime changes. Read the full context in [RULES_UK](RULES_UK.md), [RULES_EN](RULES_EN.md) or
[COUNTRIES_HUMAN](COUNTRIES_HUMAN.md) or the technical [COUNTRIES](COUNTRIES.md) before ruling.

## Tactic casualty modifiers

**Rule:** Battle tactics; base casualties are winner 20%, loser 40%.

Exact Ukrainian wording includes:

> Модифікатор втрат: усі втрати +5%.
> Модифікатор втрат: у переможця +5%, у переможеного +10%.
> Модифікатор втрат: усі втрати -5%.

English wording is equivalent. The **percentage-point versus multiplicative**
meaning is unspecified. A +5% modifier could mean base +5 percentage points or
base ×1.05; the winner +5% / loser +10% tactic inherits the same question.
**Recommendation:** no selection is justified by the text alone.
**Alternatives:** additive percentage points; multiplicative percentages.
**Status:** unresolved; human combat only.

## Greece Decision 8 — Сила з небес

Exact source context:

> **Умова:** ГН > 50.
> **Греція:** −10 щастя.
> У цей хід у ВСІХ країнах (крім вас, за умовою, що ви не у війні) інфраструктура працює лише на 50%.

The **Greece-at-war** question is whether Greece becomes affected when Greece
itself is at war. The parenthetical could condition Greece's exemption, or
express a peace prerequisite for the broader action. The accepted bot definition
checks WT >50 and deducts Greece's happiness; the infrastructure effect is manual.
**Recommendation:** preserve the conditionally worded exception until ruled on.
**Alternatives:** Greece exempt only in peace; Greece always exempt with a manual
peace prerequisite; a separately clarified target scope.
**Status:** unresolved.

## Germany Decision 9 — Лєнін: trailing comparator

Exact source:

> Умова: Ви перемагаєте на фронті проти рос. ім. І в рос. ім Щастя 25%<

The trailing `<` lacks a right-hand operand; moving it to one side could reverse
the happiness threshold. Winning the front is separately manual.
**Recommendation:** happiness below 25% is narratively plausible for unrest,
but is not an explicit correction.
**Alternatives:** Russian happiness <25%; >25%; Commander-defined condition.
**Status:** unresolved; preserve current accepted definition.

## Austria-Hungary — loyalty roster

Exact source lines:

> У вас існує прихильність Українців, Поляків, Чехів, Хорватів, Боснійців та Словенців.

The starting list instead names Austrian, combined Bosnian/Croatian, Czech,
Slovak and Slovenian loyalty; it does not give separate Ukrainian/Polish values.
The text does not specify whether those additional nationalities require meters
or only manual political tracking.
**Recommendation:** retain the accepted starting meters and use manual adjudication
for unmodeled groups; do not invent starting numbers.
**Alternatives:** revise the narrative roster; define additional meters and starting
values through an explicit campaign correction.
**Status:** unresolved.

## Austria-Hungary — unfinished Брати по короні sentence

Exact source fragment:

> В будівництві інфраструктурі та внутрішнім справам

Grammar is corrected in the dossier to “У будівництві інфраструктури та внутрішніх
справах”, but the sentence has no predicate. The confirmed Decision-conflict
policy is already manual and independent bot slots are accepted; this question
concerns the omitted authority rule for construction/internal affairs.
**Recommendation:** keep that omission visible; do not infer shared budgets,
vetoes or a bot priority system.
**Alternatives:** independent authority; joint consent; Austrian priority under
an explicit human ruling.
**Status:** unresolved.

## Ottoman Empire — Меч і півмісяць casualties

Exact source:

> Ваші втрати солдат в бою сягають лише 50%.

“50%” could describe half of normal casualties or an absolute 50% force loss,
which would be higher than the general base rates. Neither the win/loss scope nor
the interaction with tactics is stated.
**Recommendation:** halving normal losses fits “лише”, but needs confirmation.
**Alternatives:** ×0.5 casualty multiplier; fixed 50% casualties; another explicit
combat formula, including tactic ordering.
**Status:** unresolved; human combat only.

## France Decision 6 — російські позики versus general loan lifecycle

Exact specific source:

> Візьміть позику на 500 фін і віддайте росії. Через 5 ходи маєте повернути таку саму кількість фінансів. Можете брати іншу позику.

General World Lender rules say one outstanding loan, repayment after 3 moves,
and the table gives 500 →650. The specific Decision says 5 moves, the same amount,
and another loan is allowed, without explicitly describing which default sanctions
still apply or when its timer starts relative to the transfer.
**Recommendation:** the specific Decision is plausibly an exception for amount,
term and outstanding-loan permission; confirm sanctions and timing.
**Alternatives:** specific exception; apply general lifecycle/table; a separate
human-agreed contract.
**Status:** unresolved; no automatic loan executor.

## Britain — reform-price condition

Exact source:

> Коли імперській вплив 70> реформи стають дорожчими

The operand after `>` and the price increase are missing. The accepted recurring
bands/costed fixed Deals are already defined; this is the manual open-ended reform
clause, not a reason to alter those definitions.
**Recommendation:** do not assign an automatic price or reverse the comparator.
**Alternatives:** Influence >70; Influence <70; Commander-set reform prices.
**Status:** unresolved.

## Britain — national goal geographic label

Exact source:

> Захопіть нафтові джерела в Месопотімаї(Іран)

Spelling/parenthesis spacing are corrected in the dossier, but Mesopotamia and
Iran are different geographic targets. Choosing one would change the national
goal rather than fix grammar.
**Recommendation:** specify the intended map provinces before adjudicating it.
**Alternatives:** Mesopotamian fields; Iranian fields; either territory.
**Status:** unresolved; map/goal judgment remains human.

## Romania Decision 2 — incomplete resource noun

Exact source:

> **Австро-Угорщина:**
> - - 1 фабрика
> - - 1 військовий
> - - 10% прихильності австрійців

The second line does not identify the lost military resource. The accepted
bootstrap interprets it as one military factory; that existing behavior remains
unchanged, but the source has no explicit noun correction.
**Recommendation:** “військовий завод” matches the accepted implementation and
nearby infrastructure context; confirm before canonicalizing the noun.
**Alternatives:** military factory; soldier; another specified military asset.
**Status:** unresolved.

## Greece — Національний розкол removal timing

Exact source:

> Цю унікальну механіку можна прибрати лише після 3-го ходу включно, як вона почала діяти.

“після” and “включно” leave unclear whether removal is allowed on its third
active move or only after that move. No removal procedure or condition is given.
**Recommendation:** explicit active-move counting and Commander removal rule.
**Alternatives:** from active move 3; from active move 4; Commander-defined resolution.
**Status:** unresolved; manual crises.

## USA — national-goal Boolean grouping

Exact source:

> Досягти економічної мрії та американського щастя. Фінанси >1000 Глобальна Напруга <50% або США мають найбільшу сухопутну силу у світі Щастя >80%

There is no conjunction/punctuation specifying whether happiness >80% applies
only to the army alternative or to both alternatives, and whether the first two
comparisons form one requirement.
**Recommendation:** explicitly parenthesize goal alternatives before victory
adjudication; leave all stated values intact.
**Alternatives:** (money >1000 AND WT <50) OR (largest army AND happiness >80);
((money >1000 AND WT <50) OR largest army) AND happiness >80; another explicit grouping.
**Status:** unresolved; human scoring.

## France — Імперія кохання colony-control threshold

Exact source:

> Якщо ви не контролюєте 50% і більше будь-якої своєї колонії, цей нац. дух не діє

This can mean failing to control at least half, or having lost at least half;
the exact-50% boundary differs. The preceding “не втратила жодної своєї колонії”
also leaves unclear whether any territorial loss or losing a colony as a whole
blocks recurring income.
**Recommendation:** define the exact control boundary and meaning of colony loss.
**Alternatives:** active at ≥50% control; active only above 50%; any lost territory
blocks it; only a lost colony blocks it.
**Status:** unresolved; territory-based rewards remain manual.

## Romania Decision 10 — stolen ships and recipient

Exact full source, retained in [COUNTRIES](COUNTRIES.md):

> **Умова:** 250>фін.
> Виберіть країну, у якої вкрадете 25 кораблів. Витратьте на цю блискавичну операцію 50 фін.

**Status:** resolved by explicit user decision after `525afc3`.
**Approved interpretation:** a destructive raid, not a transfer. Romania pays
50 finances, selects one foreign country, and that country loses 25 ships when
the deferred effect resolves. Romania receives no ships. The existing condition,
selection, timing and strict payment rules remain; no ship-underflow policy is
changed.
**Implementation:** existing `config.json` → `romania-decision-10` already has
acting-country −50 money and deferred target −25 ships, with no Romanian gain.
`test_romania_raid_destroys_target_ships_without_romanian_gain` verifies actual
balances, deferred timing and reload; the original narrative remains in COUNTRIES.

## Insurgents — unlimited army versus configured regular pool

Exact source Spirit «Мир-народам!»:

> Ви не можете мати військових заводів. Ви не обмежені в кількості солдат.

**Status:** resolved by explicit user decision after `525afc3`.
**Approved interpretation:** effectively unlimited **regular, tradeable** soldiers;
not cap-exempt. At least one steel is required for a significant army. Steel is
an ordinary tradeable resource. Existing exemption pools and the manual ban on
military factories remain unchanged.
**Implementation:** `config.json` → `insurgents-spirit-01` uses the existing
`division_cap_multiplier = 999.0`; the effective regular cap is `steel * 999`:
0 steel →0, 1 →999, 30 →29,970. The starting 60 soldiers / 30 steel are unchanged.
Ordinary Next Move modifier resolution applies the multiplier while the Spirit
is active; deactivation restores normal caps. The previous 60→30 discrepancy
and false exempt-pool instructions are corrected in fresh bootstrap definitions,
MANUAL and COUNTRIES. Focused production tests cover cap enforcement, regular
Decision/gameplay gains, trades, exemptions, other countries and deactivation.

Bootstrap remains one-time installation data. The regenerated tracked baseline
is pristine; it does not update an initialized campaign. An existing active
database with the old Spirit definition requires a **separate authorized update**.
No Production, Testing or Showcase runtime database is changed by this correction.

## Sweep classification

Question marks in Decision titles and rhetorical flavor are preserved, not treated
as missing rules. Other well-formed reversed comparisons (for example `250>фін.`)
keep their explicit mathematical meaning. Grammar/list debris was corrected;
accepted sign corrections, removed conditional steel caps, current Belgium
Decisions, Britain Influence 50, Bulgaria +1 military factory and Italy industrialization
are already canonical and are not open items.

Earlier audit labels “questionable” were resolved by later explicit decisions.
Requested per-move Polish happiness gains, cumulative construction, once-only WT,
independent World War, war age/overlap and pending Spirit choices are settled
contracts, not ambiguities. Hungary Decision 9 and the future result of Insurgent
Decision 3 were intentionally left without specified effects; no missing reward
is inferred. The unnamed Ottoman Spirit-removal route is an explicitly manual
Admin intervention. Open-ended reforms, negotiations and Commander-created events
are intentionally discretionary. No unresolved implementation-phase plan survives
as a second source of campaign meaning.

## Underflow convention for other unflagged losses

The alpha correction floors foreign happiness and political/support losses at
zero, with explicit strict overrides preserved. The 296 negative typed
`add_resource` entries remain unchanged: 32 foreign happiness and 27 foreign
support entries now use this execution default; 16 infrastructure entries already
used their zero-floor default; 4 explicit strict and 2 explicit clamped entries
retain their flags. The other 215 entries remain strict. No source amount changes.
R5.1 subsequently adds two explicitly clamped mandatory deadline losses under
`italy-futurism-deadline` (−1 factory / −15 happiness), bringing the inventory to
298; it changes none of the preceding underflow classifications. R5.2 adds
one explicitly strict −20-ship exchange under `britain-decision-02`, bringing
the current total to **299** (290 unflagged, 5 strict, 4 clamped).

The remaining schema does not distinguish a monetary/military penalty from a
payment, or an acting-country consequence from a voluntary resource cost.
For example, Britain funding Greece Decision 12 must still afford all −150
finances, and Serbia Decision 6 has Russia's −50 divisions/−50 finances behind
approval. Applying a blanket zero floor would allow unfunded purchases/transfers.

Exact unflagged Trigger cases outside the approved correction are
`russia-patriotism-expiry` (−30 divisions),
`russia-prison-loss` (−15 divisions),
`ottomans-shackles-loss` (−10 divisions),
`britain-imperial-crisis` (−75 finances/−5 happiness), and the alternatives of
`ottomans-shackles-choice` (−50 finances or −5 happiness).
Their source amounts are defined, but their behavior when insufficient is not
marked in the accepted definitions. They retain existing strict behavior pending
an explicit underflow ruling.
**Recommendation:** explicitly mark a confirmed mandatory loss with
`clamp_at_zero: true` through the existing authoring workflow; mark costs false.
**Status:** unresolved outside the scoped foreign happiness/support correction.

### Economic inventory and explicit payment authoring

The [complete underflow inventory](UNDERFLOW_INVENTORY.csv) records all 299
negative typed operations by stable definition ID, exact effect path, resource,
target, requested amount, explicit flag, economic classification, execution and
recommendation. It is evidence for this section, not an additional rule source.
Historical deductions without an accepted classification are marked unresolved
and retain strict execution; their amounts are not silently converted into costs
or mandatory penalties.

The counts above describe **execution**, not 215 confirmed voluntary payments.
The fresh 1910 definitions contain no foreign custom-resource payment hidden
among the 27 support entries: those entries impose political/support losses.
Their exact sources are `germany-decision-15` (Britain's `imperial_influence`),
`austria-hungary-decision-01` (Poland's `elite_support` or UNR's
`political_power`), `france-decision-08` (Italy's `church_approval`),
`romania-decision-02` (Austrian loyalty), `serbia-decision-03` (Bosnian/Croatian
loyalty), and `serbia-decision-04`, `unr-decision-01`, `unr-decision-04`,
`hungary-decision-01`, `hungary-decision-07` (the specified Austrian and national
loyalties). These are consequences for another country, rather than resources
contributed to purchase a benefit. Their approved zero floor remains unchanged.
The 32 foreign happiness consequences and 16 unflagged infrastructure losses
also retain their approved defaults. The four explicitly strict infrastructure
exchanges are `bulgaria-decision-08`, `insurgents-decision-08`, and the two
`ottomans-decision-01` branches; `ottomans-shackles-terminal` explicitly clamps
its two infrastructure losses.

Confirmed spending includes `britain-decision-03` (choose −100 money, −30 ships
or −30 divisions), `britain-decision-07` (−400 money), `britain-decision-09`
(−300 or −400 money after approval), `britain-decision-10` (−150 money **and**
−15 imperial influence), `greece-decision-12` (Britain's −150 money to fund the
mine), and `romania-decision-10` (Romania's −50 money for the raid). All require
full payment under the current engine. Political resources can be payments:
Britain's intelligence expenditure is not a mandatory penalty merely because
it spends influence. Other historical deductions remain as authored; a negative
sign alone does not settle their economic meaning or authorize a new clamp.
Manual payments, Britain’s infrastructure/1:1 Deals, and ordinary Trade/Deal
inputs are separate contracts and are unchanged.

Payment eligibility is a Decision condition. It checks the required balance;
only the stated resource effects deduct resources. The user confirmed this
distinction during R3. The following 22 source-explicit spending/exchange
definitions now encode their balance prerequisites in fresh definitions. Their
effects, amounts, recipients, timing, IDs and limits are unchanged. The source
prose and historical fidelity evidence remain intact; both dossiers carry the
new eligibility explanation. The existing pristine tracked template and Testing
seed mirror these definitions, without updating any installed game.

| Definition | Added balance requirement | Source meaning |
| --- | --- | --- |
| `germany-decision-08` | Acting `money >= 50` | Explicit telegram spending. |
| `germany-decision-10` | Acting `money >= 200` AND `ships >= 20` | Finances and fleet exchanged for iron. |
| `austria-hungary-decision-01` | Acting `money >= 25` | Explicit immediate Galicia payment; foreign losses are separate. |
| `russia-decision-05` | Acting `money >= 250` | Fund the agrarian reform. |
| `russia-decision-11` | Acting `money >= 150` | Purchase military technology; other mixed deductions retain strict execution without reclassification. |
| `ottomans-decision-01` | Acting `factories >= 1` OR `military_factories >= 1` | Explicit whole-building exchange; do not require both alternatives. |
| `france-decision-01` | Acting `money >= 200` | Explicit fortification spending. |
| `britain-decision-03` | Acting `money >= 100` OR `ships >= 30` OR `divisions >= 30` | Alternative explicit payments; the selected branch still must afford its own full deduction. |
| `britain-decision-07` | Acting `money >= 400` | Explicit technology spending; existing war condition retained. |
| `britain-decision-09` | Acting `money >= 300` | At least one uprising can be funded; the other branch still requires all 400 when approved. |
| `britain-decision-10` | Acting `money >= 150` AND `imperial_influence >= 15` | Explicit intelligence spending in both resources; later manually changed prices remain manual. |
| `usa-decision-08` | Acting `money >= 50` | Explicit spending to lower tension. |
| `bulgaria-decision-08` | Acting `factories >= 2` | Whole-building exchange. |
| `romania-decision-02` | Acting `money >= 150` | Fund compatriots; foreign consequences are separate. |
| `romania-decision-10` | Acting `money >= 50` | Explicit raid payment; existing `money < 250` condition retained. |
| `serbia-decision-03` | Acting `money >= 150` | Fund the named groups; Austrian losses are separate. |
| `greece-decision-01` | Acting `money >= 100` | Explicit immediate payment before choosing recipients. |
| `greece-decision-06` | Acting `money >= 100` | Purchase technology and ship construction. |
| `greece-decision-12` | Fixed Britain `money >= 150` | Confirmed mine funding; check at Britain’s acceptance and final effects, not before request creation or decline. |
| `belgium-decision-12` | Acting `money >= 100` | Explicit exhibition expense in the accepted operator explanation. |
| `insurgents-decision-03` | Acting `money >= 100` | Explicit financial aid; no unspecified future reward is inferred. |
| `insurgents-decision-08` | Acting `factories >= 2` | Whole-building exchange. |

This list does not turn other negative historical effects into payments or
mandatory penalties. Their current execution remains unchanged pending a
source-grounded ruling. No new payment variable, automatic resource-name
classification or accepted-snapshot migration is introduced.

The unresolved cases below use their exact stable IDs. “Strict” means that
insufficiency rejects the complete effect bundle, rather than deducting part.
Direct Trigger failures become failed occurrences; deferred requests retain
their pending state and can retry. Suggestions are **not** accepted rulings.

| Definition / path | Resource and target | Current underflow | Suggested classification and reason |
| --- | --- | --- | --- |
| `russia-patriotism-expiry` / action | −30 `divisions`, acting Russia | Strict | Mandatory penalty candidate: delayed expiry loss; source does not define insufficiency. |
| `russia-prison-loss` / action | −15 `divisions`, acting Russia | Strict | Mandatory penalty candidate: recurring long-war consequence, not a purchase. |
| `ottomans-shackles-loss` / action | −10 `divisions`, acting Ottomans | Strict | Mandatory penalty candidate: recurring Spirit loss; no accepted zero-floor ruling. |
| `britain-imperial-crisis` / action | −75 `money`, −5 `happiness`, acting Britain | Strict for both | Mandatory penalty candidates: recurring low-influence crisis; both must be classified together deliberately. |
| `ottomans-shackles-choice` / `cost` / `money` | −50 `money`, acting Ottomans | Strict; request remains pending on failure | Clarify whether selecting a recurring consequence requires affordability or permits a partial mandatory loss. |
| `ottomans-shackles-choice` / `cost` / `happiness` | −5 `happiness`, acting Ottomans | Strict; request remains pending on failure | Same choice ambiguity; acting happiness has no foreign-loss default. |
| `serbia-decision-06` / `approve` / accept | −50 `divisions`, −50 `money`, fixed Russia | Strict for both; no Serbian factories on failure | Strict contribution candidates: Russia authorizes a military-technology benefit. Approval alone does not establish a zero-floor exception. |
| `britain-decision-04` / `approve` / decline | −100 `money`, −10 `imperial_influence`, acting Britain | Strict for both | Mandatory diplomatic rejection-loss candidates; prose says loss, but has no accepted underflow ruling. |
| `britain-decision-05` / immediate | −30 `imperial_influence`, acting Britain | Strict | Clarify mobilization price versus political consequence; the gain of troops does not settle underflow. |
| `britain-decision-06` / `approve` / accept | −25 `divisions`, acting Britain | Strict | Clarify a military operation's committed force versus mandatory casualties; battle adjudication remains human. |
| `britain-decision-11` / immediate | −80 `ships`, acting Britain | Strict | Strict force-commitment candidate: fleet must be held for blockade; no partial-fleet ruling. |

The generic compatibility default is broader than this inventory: **any**
foreign extra resource floors at zero when unflagged, including a future
currency/material payment. A confirmed payment must therefore explicitly use
`clamp_at_zero: false`; a confirmed mandatory penalty may use `true`. Do not
infer classification from resource names, labels, foreign targets or approval.
Existing accepted Decision uses, Trigger occurrences, Resolutions, receipts and
facts must not be rewritten to fix authoring. Ordinary reload preserves their
flags and their existing unflagged penalty behavior.


### Compound foreign contribution timing

Simple inclusive literal balance checks, including leaves joined only through
`all`, may be associated with an approving foreign country's accept-only
contribution by matching actual country/resource identity, approval scope and
complete stated deduction amount. Greece `greece-decision-12` is the confirmed
1910 example: Britain's 150 finances are required at acceptance, and its full
payment is applied with both iron gains. Insufficient funding does not prevent
request creation, and decline does not require that payment. Local and unrelated
foreign prerequisites retain their existing gates. No campaign definition or
accepted source snapshot is rewritten by this timing rule.

An expression such as `any(payment_balance, unrelated_condition)` or
`not(payment_balance)` does not establish an independent payment prerequisite.
Separating it could change which alternatives establish eligibility or which
path may be declined. **Status:** the complete expression retains its original
Next Move and R2 terminal checks; no temporal interpretation is inferred.
**Recommendation:** obtain an explicit ruling on the intended alternatives
before changing such a definition. Unresolved target bindings, nonliteral or
nonmatching amounts, same-pool immediate operations/assignments or decline
costs likewise retain their existing eligibility boundary. Explicit strict
payment effects remain strict; explicit clamped penalties remain penalties.
