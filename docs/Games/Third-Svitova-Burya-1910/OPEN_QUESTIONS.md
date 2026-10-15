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
selection, timing and strict payment rules remain. The reviewed forced-loss
convention now explicitly floors the target ship loss at zero.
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

**Resolved convention:** forced penalties/consequences floor every affected resource
at zero and still resolve. Voluntary spending, exchanges, investments, contributions
and required force commitments require full affordability; actual payment effects
remain strict. A balance condition checks eligibility and never deducts resources.
Use `>= required_amount`, preserving an original source-explicit `>` threshold.
Classification follows source meaning and execution context, not resource names,
negative signs, target nationality or the presence of an approval.

The [299-row inventory](UNDERFLOW_INVENTORY.csv) records each exact stable ID/effect
path, source rationale, previous/current underflow, flags, prerequisite location
and whether its underflow was corrected or preserved. Review found **183 forced
consequences, 90 payments/commitments and 26 genuinely unresolved deductions**.
107 previously strict forced losses now floor at zero. Already accepted floors
and all nine explicit clamp/strict exceptions are preserved. The engine's generic
compatibility default is unchanged; confirmed payments explicitly use
`clamp_at_zero: false`, and forced losses receive `true` where the default would
otherwise reject the bundle. No original amount, recipient, ID, use limit,
activation timing or manual adjudication changes.

The corrected penalties include Russia's patriotism expiry and prison losses,
Ottoman recurring soldier losses and both unavoidable recurring-loss alternatives,
British Imperial Crisis, British London Agreement rejection consequences, Greek
Decision 8 happiness, and source-confirmed economic/social damage throughout the
campaign. Choosing a consequence does not make it a voluntary payment. A target
of a raid, blockade or repression does not have to finance its own losses.

### Economic inventory and explicit payment authoring

The original **22 confirmed balance conditions remain intact**:

| Definition | Added balance requirement | Source meaning |
| --- | --- | --- |
| `germany-decision-08` | Acting `money >= 50` | Explicit telegram spending. |
| `germany-decision-10` | Acting `money >= 200` AND `ships >= 20` | Finances and fleet exchanged for iron. |
| `austria-hungary-decision-01` | Acting `money >= 25` | Explicit immediate Galicia payment; foreign losses are separate. |
| `russia-decision-05` | Acting `money >= 250` | Fund the agrarian reform. |
| `russia-decision-11` | Acting `money >= 150` | Original finance prerequisite preserved; the reviewed acquisition bundle also requires all 40 iron and 15 soldiers. |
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

The new source-confirmed payments carry additional Decision or chosen-option
prerequisites. Existing AND/OR alternatives, unrelated gates and original `>`
comparisons remain. Each paid branch checks its own full price; Britain Decision
2 still creates a request without ships, allows Skip without funds, and charges
20 ships only on Exchange. Foreign accept-only contributions (Ottoman Decision 8,
Serbian Decision 6, Greek Decisions 5/12 and Polish Decisions 4/8/9) check at the
contributor's acceptance and again at final execution, not before request creation
or decline. Joint early Shackles removal checks each country's 200 finances on its
own approval and rechecks both before the final strict deductions; its happiness
losses are consequences, not payments. Effects remain at their original stage.

Optional `conditions` on a player-branch/Resolution option use the existing
condition grammar and are checked inside the response transaction. Final success
rechecks all selected earlier options; failure checks only the failure option.
Old accepted snapshots without the field keep their original semantics, and
ordinary loading/bootstrap never rewrites installed definitions or receipts.
Insufficiency leaves a payment request pending for retry with no paid benefit,
partial deduction or receipt. Local atomic failure also rolls back all effects.

### Remaining specific uncertainties

Only the following 26 exact operations remain unclassified. Their individual flags and underflow behavior remain unchanged; separately
confirmed sibling payments can add their own prerequisites. No recommendation below is a ruling.

| Definition | Exact deduction(s) | Missing source meaning |
| --- | --- | --- |
| `germany-decision-03` | `effects/1`: -30 ships | Submarine campaign: finances fund the operation; allied and US losses are imposed disruption. The German ship line does not say committed force versus casualties. |
| `germany-decision-04` | `approval_stages/0/accept_effects/1`: -30 divisions | Chemical-weapon operation is financed; soldiers on the selected defensive front are not identified as committed input versus casualties. |
| `germany-decision-05` | `effects/0`: -20 ships | Unrestricted submarine campaign financing and imposed allied/US disruption; German ship deduction does not distinguish deployment from casualties. |
| `germany-decision-11` | `approval_stages/0/accept_effects/1`: -20 divisions | Looting imposes reputational unhappiness and destroys French industry; German soldiers are not identified as committed force versus casualties. |
| `germany-decision-14` | `effects/0`: -15 steel | Source only lists minus 15 iron and a worldwide military-production pause; no material expenditure or destruction is specified. |
| `russia-decision-09` | `effects/1`: -100 money | Military-industry loss follows regime transition. The minus 100 finances does not specify reform funding versus economic disruption. |
| `ottomans-decision-01` | `effects/0`: -225 money; `effects/1`: -20 steel | The accepted whole-building alternatives are strict exchanges; British/French losses and Ottoman disaffection follow ending foreign privileges. Ottoman finance/iron lines do not say buyout inputs versus economic disruption. |
| `ottomans-decision-11` | `effects/1`: -30 divisions | State support of industry is financed; the soldier deduction does not distinguish labor conversion, commitment or losses. |
| `france-decision-02` | `effects/2`: -150 money | Support for the popular socialist party lists minus 150 finances without stating financing versus economic consequence of antimilitarism. |
| `france-decision-04` | `effects/1`: -20 divisions | Currency reserves lists plus 200 finances and minus 20 soldiers without specifying an exchange, demobilization or loss. |
| `france-decision-12` | `approval_stages/0/accept_effects/2`: -15 divisions | Ore extraction is financed; the soldier deduction does not identify labor commitment versus losses. |
| `britain-decision-06` | `approval_stages/0/accept_effects/0`: -25 divisions | Chemical retaliation lists minus 25 soldiers on the previously affected territory; commitment versus casualties is unspecified. |
| `usa-decision-06` | `effects/0`: -100 money | Ending isolation lists finance loss without distinguishing expenditure from disruption; unhappiness is a political consequence. |
| `bulgaria-decision-10` | `effects/2`: -25 divisions | Repression in conquered territories lists minus 25 soldiers without distinguishing deployment from casualties. |
| `belgium-decision-02` | `effects/0`: -100 money | Royal visit lists British finance loss, influence gain and Belgian gain; it does not say a British contribution, transfer or imposed diplomatic expense, and has no British approval. |
| `belgium-decision-08` | `effects/1`: -2 factories | Conscription imposes unhappiness and requires funding; the factory line does not distinguish conversion input from lost civilian production. |
| `unr-decision-06` | `approval_stages/0/accept_effects/0`: -7 political_power; `approval_stages/0/accept_effects/1`: -75 money; `approval_stages/0/accept_effects/3`: -20 divisions | Autonomy proclamation lists political power, finances and soldiers as losses without specifying political spending, funding, demobilization or imposed transition losses. |
| `unr-decision-07` | `effects/0`: -15 political_power | Second Universal lists minus 15 political power without stating expenditure versus a consequence of the autonomy settlement; the existing prior-Decision OR low-happiness condition is retained. |
| `unr-decision-11` | `effects/0`: -4 political_power | Source gives only minus 4 political power and foreign loyalty gains; no action distinguishes voluntary political spending from lost support. |
| `hungary-decision-07` | `effects/8`: -100 money | Independence imposes Austrian loyalty/industry losses; Hungarian minus 100 finances does not identify funding versus transition disruption. |
| `poland-decision-07` | `effects/0`: -8 elite_support | Independence lists elite-support loss without stating spending versus loss of support; original explicit support >10 already exceeds the deduction and is preserved. |
| `italy-decision-04` | `effects/1`: -15 divisions | Electoral reform is financed; soldier line does not identify demobilization, commitment or losses. |
| `portugal-decision-04` | `effects/1`: -100 money | Entering allied hostilities imposes unhappiness; the finance line does not identify funded assistance versus war disruption. |

**Status:** these operation-specific meanings remain unresolved. In particular,
requesting full funds for every negative financial line or treating every troop
line as casualties would invent rules. Unchanged strict execution for these cases
is compatibility behavior, not a claim that their economic meaning is settled.
See the original country text and row rationale before requesting a human ruling.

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
