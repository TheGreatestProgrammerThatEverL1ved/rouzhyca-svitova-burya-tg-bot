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
marked in the accepted definitions. They retain existing strict behavior; this
patch does not reinterpret their underflow convention.
**Recommendation:** explicitly mark a confirmed mandatory loss with
`clamp_at_zero: true` through the existing authoring workflow; mark costs false.
**Status:** unresolved outside the scoped foreign happiness/support correction.
