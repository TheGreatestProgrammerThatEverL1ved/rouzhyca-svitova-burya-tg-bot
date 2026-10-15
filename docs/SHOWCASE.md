# Hogwarts Showcase campaign

Showcase is an alternate-universe **Hogwarts Concord Cup**: the four houses compete
as political delegations while the Ministry supervises safety and Death Eaters
challenge their exclusion. All narrative prose is original. No book or film
passages, dialogue or predetermined character outcomes are used.

The versioned source is [data/seeds/showcase.json](../data/seeds/showcase.json),
dataset `hogwarts-showcase-v2`. It contains **6 factions, 18 Control Decisions,
7 National Spirits, 12 Deals, 11 Triggers, 1 Scheduled Effect and 1 Conditional
Modifier**. Starting move 1 is pristine: no participants, Telegram IDs, credentials,
selected/completed Decisions, signed trades, wars, opening facts or invented
history. Demonstrators register normally and Admins assign their factions.

Mutable progress belongs to `data/showcase_database.json`; backups belong to
`data/showcase_backups/`. The runtime manager alone selects the active database.
Showcase has no R2 discovery, restore, mirror or worker. Normal and Testing keep
independent state, preferences, translations and files. Restart starts in Normal.

## Story and factions

At the welcome feast, the Cup offers a chance to cooperate without surrendering
house pride. Gryffindor wants a defence alliance; Slytherin wants a favourable
charter; Ravenclaw needs protection for its research; Hufflepuff wants open relief
routes. The Ministry must win consent rather than spend all its influence on
emergency rule. Death Eaters can pursue dark workshops or disclose their network
and rejoin ordinary trade at the cost of their military production bonus.

Early exchanges can form a Gryffindor–Ravenclaw defence partnership, a licensed
Slytherin–Ravenclaw consortium, or a Hufflepuff–Ministry relief network. These are
human-negotiated relationships, not automatic alliance flags. On entering move 3,
a distress owl warns Ravenclaw of cursed marks near its library. Its controller
receives an actual Trigger choice: a peaceful public briefing or stronger wards.
The Ministry can raise a dark-magic alert; Global Tension applies the existing
one-time thresholds. An Admin records any resulting wars or World War separately.

| Canonical identity | Ukrainian display | Personality, goal and incentives |
| --- | --- | --- |
| Gryffindor 🦁 | Ґрифіндор | Brave volunteer defenders, experienced duelists and a thin treasury. Protect the Cup with two allied houses while preserving civilian safety. Seek Ravenclaw wards; choose relief or a night watch. |
| Slytherin 🐍 | Слизерин | Ambitious prefects with patrons, potion contracts and political capital. Win recognition of its leadership, a research partner and continued trade. Lobby, sell a patent or seek a licensed consortium. Dark family connections do not confer an automatic alliance. |
| Ravenclaw 🦅 | Рейвенклов | Library scholars with abundant mana and weak military industry. Share ward research, secure two partners and preserve the library. Industrialise research, export influence to a chosen partner or respond to the owl. |
| Hufflepuff 🦡 | Гафелпаф | Loyal greenhouse cooperatives with strong income, morale and convoys. Keep relief routes open, complete three voluntary exchanges and prevent isolation. Harvests, alumni support and trade counters reward cooperation. |
| Ministry of Magic ⚖️ | Міністерство магії | A wealthy safety commission with Aurors, authority and fragile public trust. Secure a voluntary charter from three houses and contain dark magic without permanent emergency rule. Hearings repair morale; reserve equipment competes with influence spent on alerts. |
| Death Eaters 💀 | Смертежери | Clandestine dark workshops, strong Steel and Mana, few patrons, low Happiness and no shipyards. Force negotiations or earn supervised readmission. Ordinary trade begins blocked; disclosure opens it and removes the secrecy bonus. |

Treaties, access rights, investigations, arrests, amnesty, intimidation,
infiltration, combat, casualties, fronts, territory and victory are all decided
by human Commanders. The bot records numeric consequences and war/peace states;
it does not adjudicate those narrative outcomes. A resource bonus alone does not
fulfil a national goal.

## Starting economy and Spirits

Showcase uses the standard Burya resource and building names from
[English](../bot/locales/en.json) and [Ukrainian](../bot/locales/uk.json) global
locales. Mana and Influence are the only additional resources currently used;
their labels are database-local. Harry Potter terminology describes the story,
Spirits and Deal names, while actual resource quantities and building purchases
use the normal localized names. Identifiers and all mechanics are unchanged.

| Resource key | English | Ukrainian |
| --- | --- | --- |
| `money` | Money | Фінанси |
| `happiness` | Happiness | Щастя |
| `factories` | Factories | Фабрики |
| `military_factories` | Military Factories | Військові заводи |
| `shipyards` | Shipyards | Верфі |
| `divisions` | Divisions | Дивізії |
| `ships` | Ships | Кораблі |
| `steel` | Steel | Сталь |
| `oil` | Oil | Нафта |
| `mana` | Mana | Мана |
| `influence` | Influence | Вплив |

| Building key | English | Ukrainian |
| --- | --- | --- |
| `factory` | Factory | Фабрика |
| `military_factory` | Military Factory | Військовий завод |
| `shipyard` | Shipyard | Верф |

| Faction | Money / Happiness | Factories / Military Factories / Shipyards | Regular Divisions / Ships | Steel / Oil | Mana / Influence |
| --- | --- | --- | --- | --- | --- |
| Gryffindor | 950 / 78 | 3 / 3 / 1 | 18 / 3 | 32 / 12 | 18 / 8 |
| Slytherin | 1250 / 62 | 4 / 2 / 1 | 12 / 3 | 24 / 18 | 16 / 22 |
| Ravenclaw | 1050 / 72 | 4 / 1 / 1 | 8 / 4 | 18 / 20 | 32 / 12 |
| Hufflepuff | 1150 / 88 | 5 / 1 / 2 | 10 / 7 | 22 / 30 | 20 / 10 |
| Ministry | 1400 / 58 | 4 / 2 / 1 | 16 / 5 | 30 / 18 | 24 / 28 |
| Death Eaters | 800 / 45 | 3 / 3 / 0 | 22 / 0 | 38 / 8 | 38 / 6 |

Every faction starts with 2 exempt Divisions and 1 exempt Ship, separately
accounted. Regular forces retain the engine's Steel/Oil caps. Exempt
forces do not consume those caps. Each faction has unconditional fixed mana
bounds 0–60 and Happiness bounds 0–100. Death Eaters cannot purchase shipyards.
Budgets and asymmetric production make choices meaningful; these are demonstration
balances, not a claim of competitive playtesting.

| Spirit | Automatic benefit |
| --- | --- |
| Duelling Club Volunteers / Добровольці клубу дуелей | Gryffindor military-factory production ×1.20. |
| Patronage Network / Мережа покровителів | Slytherin factory construction cost ×0.90. |
| Tower Research Fellows / Дослідники вежі | Ravenclaw factory income ×1.10; active-Spirit Trigger gives 2 mana on entering moves 2, 4, 6, … . |
| Greenhouse Cooperative / Тепличний кооператив | Hufflepuff shipyard production ×1.15. A separate standard-trade counter grants influence. |
| Safety Commission / Комісія безпеки | Ministry factory income ×1.05. A separate schedule grants peace-time apprentice aid. |
| Clandestine Workshops / Таємні майстерні | Death Eaters military-factory production ×1.15 until disclosure deactivates it. |
| Emergency Auror Mandate / Надзвичайний мандат аврорів | Ministry factory costs ×0.90. Initially inactive; the first World War transition to 1 activates it. Reverting the flag does not automatically repeal the Spirit. |

Ravenclaw's **Uninterrupted Tower Research / Безперервні дослідження вежі** is a
conditional factory-income modifier ×1.20 while `global.world_war == 0`, composing
with its Spirit to ×1.32. Ministry **Peace-time Apprentice Fund / Мирний фонд
учнів** gives 2 mana when processing moves 2–4, every move, with the same peace
condition. It uses legacy schedule timing, distinct from entering-move Triggers.

## Decisions and exchanges

Players can select one Decision per faction per move. Selection pays nothing;
ordinary immediate effects run when the move consumes it. Costs and conditions
are rechecked by the engine. Decision 1 is repeatable for every faction; Decisions
2 and 3 are once-only. Every immediate cost has a corresponding balance condition.
A delayed response must still have sufficient resources at response time.

| Faction | Decision 1 | Decision 2 | Decision 3 |
| --- | --- | --- | --- |
| Gryffindor | **Train the Defence League / Навчити оборонну лігу**: −60 money, −4 mana → +6 exempt Divisions. | **Raise Protective Wards / Посилити захисні обереги**: −8 mana → +8 steel, +4 happiness. | **The Courageous Choice / Сміливий вибір**: −50 money at consumption; next-move choice of +100 money or +4 exempt Divisions. Postponing the choice does not refund the commitment. |
| Slytherin | **Courtyard Lobbying / Переговори у дворі**: −40 money → +4 influence. | **Potion Patent Auction / Аукціон патенту на зілля**: −8 influence, −6 mana → +120 money, +4 oil. | **Licensed Ward Consortium / Ліцензований консорціум оберегів**: Ravenclaw Country Approval, then SysAdmin Admin Approval. Only final acceptance spends 80 Slytherin money, grants Slytherin 6 steel and Ravenclaw 3 mana. Decline pays nothing. |
| Ravenclaw | **Fund the Charm Laboratory / Профінансувати лабораторію чарів**: −50 money → +6 mana. | **Automate the Scriptorium / Автоматизувати скрипторій**: −14 mana, −100 money → +1 factory. | **Share the Ward Atlas / Поділитися атласом оберегів**: choose one foreign faction next move, then confirm −5 mana → +5 influence to the bound faction. Access/protection agreements are manual. |
| Hufflepuff | **Greenhouse Harvest / Урожай теплиць**: −4 mana → +70 money, +2 happiness. | **Enchanted Relief Convoys / Зачаровані конвої допомоги**: −80 money, −6 mana → +6 oil, +2 exempt Ships. | **Alumni Relief Appeal / Звернення до випускників**: −20 money, +2 influence at consumption; +90 money two moves after the source move. |
| Ministry | **Public Safety Hearing / Відкрите слухання з безпеки**: −60 money, −3 influence → +8 happiness. | **Equip the Auror Reserve / Спорядити резерв аврорів**: −120 money, −6 influence → +10 steel, +4 exempt Divisions. | **Declare the Dark-Magic Alert / Оголосити тривогу темної магії**: −5 influence, +25 Global Tension. First crossing of 25 costs every faction 100 money and gives the Ministry 2 influence. Neither war nor World War is declared. |
| Death Eaters | **Distil Forbidden Reserves / Перегнати заборонені запаси**: −45 money, −2 happiness → +8 mana. | **Forge Cursed Wands / Викувати прокляті палички**: −12 mana, −60 money → +8 steel, +5 exempt Divisions. | **Supervised Disclosure / Підконтрольне розкриття**: −6 mana; open ordinary trade, deactivate Clandestine Workshops, receive +2 influence from its transition Trigger. Amnesty requires a human agreement. |

Each faction has two distinct internal Deals. Mana orders have a maximum of two
units per move; contracts for exempt Divisions have no per-move limit. Both charge
per quantity and are subject to current resources, caps and enabled-resource
checks. Foreign trade restrictions do not block these internal Deals.

| Faction | Mana order (Money → Mana) | Contract for exempt Divisions (Money → Divisions) |
| --- | --- | --- |
| Gryffindor | Duelling club supplies / Припаси клубу дуелей: 35 → 4 | Volunteer night patrol / Добровольчий нічний патруль: 50 → 3 |
| Slytherin | Patron potion stock / Запас зілля покровителів: 30 → 4 | Contracted ward guards / Наймані охоронці оберегів: 65 → 2 |
| Ravenclaw | Library reagent order / Замовлення реагентів бібліотеки: 25 → 5 | Research escort / Науковий супровід: 55 → 2 |
| Hufflepuff | Greenhouse essence / Теплична есенція: 20 → 4 | Cooperative convoy guards / Охоронці кооперативних конвоїв: 40 → 2 |
| Ministry | Approved potion requisition / Схвалена заявка на зілля: 40 → 5 | Reserve Auror contract / Контракт резервного аврора: 60 → 3 |
| Death Eaters | Hidden reagent cache / Прихована схованка реагентів: 30 → 6 | Masked recruits / Новобранці в масках: 45 → 3 |

## Trigger inventory and timing

| Source | Named Trigger and consequence |
| --- | --- |
| Explicit initialization at move 1 | Cup Welcome Feast / Вітальний бенкет Кубка: Gryffindor +2 mana. Never fired by loading, switching or reset. |
| Active Ravenclaw Spirit, entering moves 2, 4, … | Tower Research Stipend / Наукова виплата вежі: +2 mana. |
| Hufflepuff Decision 3, delay 2 | Alumni Relief Delivery / Надходження допомоги випускників: +90 money. Consumption in source move 1 enters move 2; entering move 3 delivers it. |
| Each two Slytherin Factory/Military Factory purchases | Patron Infrastructure Recognition / Визнання інфраструктури покровителями: +2 influence. Buildings granted by Decisions do not increment the purchase counter. |
| Each completed Hufflepuff standard trade | Cooperative Trust Dividend / Винагорода за кооперативну довіру: +1 influence. All live controller signatures are required. |
| Gryffindor war recorded / ended | Castle Defence Muster / Збір захисників замку: +2 mana; Return to the Common Room / Повернення до вітальні: +2 happiness. |
| World War changed to 1 | Emergency Auror Mobilisation / Надзвичайна мобілізація аврорів: activates Ministry emergency Spirit once. |
| First WT 25 threshold | Safety Commission Alert / Тривога комісії безпеки: Ministry +2 influence. |
| Death Eaters workshop Spirit deactivated | Disclosure Acknowledged / Розкриття визнано: +2 influence once. |
| Entering move 3 | A Distress Owl at the Tower / Сова з тривожною звісткою біля вежі: private Ravenclaw Resolution **The Library Alarm / Тривога бібліотеки**. Choose −30 money/+4 happiness or −5 mana/+3 exempt Divisions. Investigation and combat remain manual. |

Global Tension retains all four existing one-time thresholds and live inflation
rules. It never sets World War. War age and the ordinary flat long-war happiness
penalty remain available; multiple long wars do not stack it. Loading does not
replay paid effects, completed choices, counters or threshold receipts.

## Localization and display-field inventory

No definition schema changes were required. Definition names/descriptions and
country lore/goals remain English strings; canonical country names and definition
IDs remain gameplay identities. The existing persisted `locale_overrides` stores
EN/UK campaign text in a **`campaign` context keyed by stable identity and field**,
for example `decision:gryffindor-decision-1.name`, `spirit:ravenclaw-tradition.description`
and `country:Gryffindor.national_goal`. Campaign-local `countries` holds faction display labels; `resources` holds only
Mana and Influence. Standard resources and all buildings use global locale
definitions without Showcase overrides.

`campaign_text` in [bot/campaign_localization.py](../bot/campaign_localization.py)
resolves an authored display field through the current viewer's Translator.
The English catalogue maps immutable stored source prose back to its stable key,
so saved requests, historical source snapshots and move broadcasts can be
localized without changing their IDs or rewriting accepted records. Catalogue
source strings must be unique. An Admin's new prose without a corresponding
catalogue entry displays as stored instead of silently showing an obsolete
translation. To author a new translation, keep the stable key and both catalogue
values synchronized with the new canonical source text; the ordinary Admin
locale editor can edit those database-local entries. The English source entry
is the lookup anchor, not a translated identifier.

| Stored user-visible field/reference | Resolution at presentation |
| --- | --- |
| Country name, `description`, `national_goal` | Campaign-local country label; catalogue for prose. Player selectors, country pages and Admin country/goal/description screens use the viewer's language. |
| Decision `name`, `description` | Catalogue before HTML escaping, keyboard truncation or pagination; includes Admin previews/edit summaries, pending requests, move broadcasts and public outcomes. |
| Spirit `name`, `description` | Catalogue in country summaries, Spirit lists/details, effect/condition references and Admin views/selectors. |
| Deal `label` | Catalogue in player buttons, quantity prompts, purchase responses and Admin lists/details. Inputs/outputs use localized resource labels. Deals have no separate description field. |
| Trigger `name`; scheduled-effect and conditional-modifier `name` | Catalogue in Admin definitions, occurrences, lists and details. Engine IDs and explicit authoring/source JSON remain canonical. |
| Branch `options[].label`; Trigger Resolution `title`, `description`, stage option labels | Existing native `{en, uk}` maps, resolved per viewer by the Resolution engine. No slash-concatenated translations. |
| `manual_action` explanations when authored | Existing native EN/UK contract. The seed's manual-only consequences are explicitly explained in its localized lore, goals, Spirits, Decisions and Trigger request. |
| Fixed/bound country references, approvals, trades and signatures, wars/opponents, ownership rosters, resource-change notifications and history/log targets | Resolve display names only. Target binding, signatures, ownership, history and callbacks keep canonical names/IDs. |

The catalogue is loaded from the active database's existing overrides, not added
to global EN/UK locale files. Ordinary campaigns retain their stored-text fallback
and existing 1910 country-label behavior. Language changes affect every newly
rendered player view and recipient-specific notification. Supported language /
configuration-default / English / stored-default fallback remains the ordinary
I18nManager contract. Explicit translation-authoring controls may show separate
EN/UK input fields, and technical Admin IDs/source JSON remain canonical; they
are not translated campaign display labels.

Showcase validation allows only its complete campaign display contexts, with
matching EN/UK fields, no overrides for standard resources/buildings, English
source equality, unique source prose and complete
native localized maps. It still rejects players, credentials, histories, opening
facts, progressed counters, unknown references and noncanonical definitions, then
proves exact normalization and reload. Testing's validator remains strict about
its own unchanged pristine source.

## EN/UK demonstration walkthrough

1. SysAdmin → Showcase Mode → Switch to Showcase → Confirm. Verify **Active
   database: Showcase**. If a prior session exists, it is preserved; use the
   confirmed reset procedure below to activate the new seed. Switching expires
   old drafts/buttons and rebinds trade timers; it does not initialize the Cup.
2. Participants use `/start`, then `/language` to select English or Українська.
   Admin → Assign player assigns factions; one participant may control several.
   Open My Country: selectors show **Gryffindor / Ґрифіндор**, etc., in only the
   chosen language. Inspect the goal, lore, resource labels, exemption pools and
   Spirits. In English, **Duelling Club Volunteers** appears; in Ukrainian,
   **Добровольці клубу дуелей** appears. Reopen after changing language.
3. Purchase one Deal through its emitted button and quantity prompt. Buy two mana
   orders, then verify the per-move limit rejects another without charging.
   Inspect the Deal for exempt Divisions and Death Eaters' absent shipyard button.
4. Open Decisions and inspect every faction's three different options. Select
   **Train the Defence League / Навчити оборонну лігу**; Admin → Next move →
   Confirm consumes −60 money/−4 mana and adds six exempt Divisions. No tactical
   outcome is decided. For the welcome feast's +2 mana, explicitly initialize
   campaign Triggers at move 1 before advancing; it is optional and once-only.
5. In a fresh run, select Gryffindor Decision 3. On the next move the private
   request offers **Public relief rally / Збір допомоги** or **Night watch
   volunteers / Добровольці нічної варти**. Select and confirm one; repeat/stale
   buttons cannot pay twice. Switch language and reopen pending or terminal views.
6. Select Slytherin Decision 3. Ravenclaw's current controller accepts/declines,
   then a SysAdmin accepts/declines. The engine's Admin Approval scope means a
   SysAdmin response, not a new role. Payment and both rewards apply only at final
   acceptance. A failed payment leaves the request pending; no partial rewards.
7. Select Ravenclaw Decision 3, choose another faction in the next-move selector,
   then confirm the saved proposal. Inspect translated target and effect labels;
   bindings and revisions remain canonical through reload/navigation.
8. Select Hufflepuff Decision 3 in move 1. Entering move 2 retains a pending grant;
   entering move 3 delivers +90 money. Ravenclaw receives the distress-owl
   notification at move 3. In its inbox choose **Public library briefing /
   Відкрите пояснення бібліотеки** or **Reinforce the tower wards / Посилити
   обереги вежі**; both messages and options use the recipient's current language.
9. Try an ordinary Death Eaters trade: blocked. Consume Disclosure to open it and
   remove the workshop Spirit. Separately create a Hufflepuff↔Ministry standard
   trade, e.g. 2 steel for 1 oil, and obtain real controller signatures. Inspect
   country labels in drafts, summaries and signatures; completion grants
   Hufflepuff one influence. Repeat with a silent offer: all controllers must sign,
   and the offer stays private to them without the standard-trade influence reward.
   After Admin records a human-decided Hufflepuff–Ministry war, a fully signed peace
   offer ends that war and publicly announces its end; the offer remains private.
   Leave another offer unsigned or partly signed until its timeout: it expires
   without moving resources. Switch to Testing or Normal while an offer is pending,
   then return to Showcase to check retained signatures and the rescheduled timeout.
10. Buy two Factories/Military Factories for Slytherin to cross its infrastructure counter.
    Observe Ravenclaw's mana ticks and peace-time income modifier. Inspect the
    Ministry schedule in Admin; its aid starts when processing move 2.
11. With a human ruling, Admin records a Gryffindor–Death Eaters war and later peace
    to demonstrate its two Triggers and translated opponent references. Consume
    the Ministry alert to reach WT 25; inspect the threshold receipt. Set World
    War separately to activate its dormant Spirit, disable Ravenclaw's peace
    modifier and suppress apprentice aid. No combat or territorial result is
    automatically generated.
12. Export the active database with its Showcase filename/caption. Switch to
    Testing or Normal with confirmation and back; each retains its own state and
    translations. Old callbacks cannot mutate a newly selected database.

## Safe activation, backup and reset

The standard-terminology refinement becomes active in an existing session only
after an explicitly confirmed Showcase Reset with its normal pre-reset backup.
Updating the committed seed, startup, deployment or mode switching **never replaces
an existing Showcase session**. Updating the seed does not perform a running reset.
A new local Showcase file uses the validated seed on first entry; an existing
file continues its prior campaign until an operator explicitly resets it.

To activate this campaign on an existing session:

1. Install the reviewed source through your separately authorized release process.
   Seed verification does not deploy it. Confirm the running code has dataset
   `hogwarts-showcase-v2` and the new committed seed.
2. Switch to Showcase with the existing confirmation and verify the active mode.
   Use SysAdmin → Database export and retain the downloaded
   `showcase_database.json` outside the runtime disk as an additional recovery copy.
3. SysAdmin → Showcase Mode → Reset Showcase. Read the replacement prompt and
   explicitly confirm. Cancel leaves the session untouched. Reset saves the
   complete pre-reset session to a unique
   `data/showcase_backups/showcase-<UTC timestamp>-<unique id>.json`, validates the
   new source and writes `data/showcase_baseline.json`, then atomically replaces
   only Showcase.
   Current SysAdmins are retained; participants, assignments, Admin roles,
   preferences and game progress are reset to the pristine source.
4. Retain the reported backup path and export. Verify six factions, no participants
   or histories, move 1 and dataset `hogwarts-showcase-v2`. Register/assign real
   demonstrators again. Initialize opening Triggers only if explicitly desired.

A backup/baseline/replacement failure leaves authoritative Showcase state intact.
Duplicate/stale confirmations do not reset again. Recovery upload targets only
the visible active database and invalidates old workflows; use your saved export
or a retained backup for authorized recovery. General Delete clears game data;
use **Showcase Reset**, not Delete, to restore this campaign. Never overwrite
Normal or Testing with a Showcase export.

Local-only sandbox files and backups require retained disk storage or an external
copy to survive an ephemeral host restart. Showcase has no R2 backup path.

## Validation and limits

[tests/test_showcase_localization.py](../tests/test_showcase_localization.py) uses
temporary databases and fake Telegram transports for registration, Admin assignment,
all faction country/Decision/Spirit/Deal screens, country selection, language
changes, delayed choices/approvals/targets, Trigger notices, dormant-Spirit viewing,
Admin definitions, trades/signatures, wars and Global references. It checks HTML,
UTF-16 message limits, callback answer length and callback-data bytes, rejects
unintended alternate campaign labels, and verifies stable saved identities.
Resource and building labels are checked against the authoritative EN/UK locale
dictionaries, including purchases, confirmations and language changes. A seed
fingerprint protects mechanics and campaign identities from `d86357eeed92`,
excluding only removed standard aliases and reviewed description fields.
Alias rejection and confirmed-reset tests protect the terminology correction and
the exact backup of a previous session.
[Campaign baselines](../tests/test_campaign_baselines.py) execute representative
costs, conditions, branches, approvals, caps, counters, schedules, production,
trade restrictions, wars and tension effects with exact balances and reload.
[Showcase mode tests](../tests/test_showcase_mode.py) protect confirmed reset,
pre-reset backup, failure atomicity, restart/session preservation, stale authority,
mode serialization, no remote use and untouched other-mode files.
[Showcase trade tests](../tests/test_showcase_trades.py) use the versioned seed,
Admin's war application service, routed signatures and scheduled timeouts in EN/UK.
They verify private silent/peace offers, all-controller consent, final-save rollback,
completion facts/receipts, once-only war closure, expiry and reload. Confirmed mode
round trips test overlapping trade IDs, stale jobs, retained pending/overdue state
and isolation from other database files and remote mirrors.

See [TESTING](TESTING.md) for the broader hermetic suite, JSON/config validation
and compilation entrypoints. These automated checks do not claim a hands-on live
Telegram session or multiplayer balance playtest. Campaign goals and narrative
outcomes remain human-adjudicated. Production player import, other roadmap
mechanics and deployment remain separate tasks.
