"""Focused contextual guidance for non-obvious admin configuration."""
from __future__ import annotations

from typing import Literal

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..i18n import Translator


AdminHelpTopic = Literal[
    "control_decisions",
    "decision_branches",
    "decision_approvals",
    "decision_targets",
    "campaign_effects",
    "campaign_modifiers",
    "resource_caps",
    "resource_pools",
    "resource_adjust_single",
    "resource_adjust_exempt",
    "resource_adjust_bulk",
    "trade_access",
    "deals",
    "triggers",
    "spirits",
    "wt_rules",
    "wars",
]


def _condition_help(translate: Translator) -> str:
    legacy = translate(
        "admin_help",
        "condition_syntax",
        default=(
            "<b>Condition syntax</b>\n"
            "• Put one condition on each line. Lines are AND: every condition must pass.\n"
            "• Operators: <code>&gt;</code>, <code>&gt;=</code>, <code>&lt;</code>, "
            "<code>&lt;=</code>, <code>==</code>, <code>!=</code>.\n"
            "• Local resource: <code>happiness &gt;= 100</code>\n"
            "• Global variable: <code>global.tension &gt;= 3</code>\n"
            "• Another country: <code>Germany.oil &lt; 10</code>\n"
            "• Compare countries: <code>France.money &lt; Germany.money</code>\n"
            "• War state: <code>at war</code> or <code>at war with Germany</code>\n"
            "Country matching is case-insensitive, but the country must exist. Resource and "
            "global names are case-insensitive; spaces, hyphens, and underscores normalize "
            "the same way. Send <code>none</code> to clear/no conditions where supported.\n"
            "No arithmetic, scripting, or code execution is available."
        ),
    )
    structured = translate("admin_help", "phase2_conditions", default="")
    return f"{legacy}\n\n{structured}" if structured else legacy


def _global_condition_help(translate: Translator) -> str:
    return translate(
        "admin_help",
        "global_condition_syntax",
        default=(
            "<b>Global-effect restriction</b>\n"
            "Only comparisons between numbers and <code>global.&lt;name&gt;</code> variables are "
            "valid. Country resources and war conditions are not available."
        ),
    )


def admin_help_text(translate: Translator, topic: AdminHelpTopic) -> str:
    if topic in {"resource_adjust_single", "resource_adjust_exempt", "resource_adjust_bulk"}:
        return translate("admin_help", topic)
    if topic == "wars":
        return translate("admin_help", "wars")
    if topic == "wt_rules":
        return translate("admin_help", "wt_rules")
    if topic == "deals":
        return translate("admin_help", "deals", default=(
            "<b>Fixed Deals</b>\n"
            "• Add exchange accepts <code>money:75, steel:2 -&gt; influence:1</code>. "
            "Each side needs one or more positive fixed amounts; quantity multiplies every amount. "
            "Max per move is in purchases (0 means unlimited).\n"
            "• Grant exempt military outputs with <code>money:100, happiness:20 -&gt; "
            "cap-exempt: divisions:20</code>. Only divisions and ships are supported. "
            "Combine outputs: <code>oil:1 ; cap-exempt: ships:5</code>.\n"
            "• All inputs must be available in regular balances. Exempt divisions/ships cannot pay. "
            "Disabled resources and capped outputs block the whole purchase. "
            "Editing a Deal invalidates an open player quantity prompt.\n"
            "• Add deal keeps the old money-for-one-resource form. Deals are internal exchanges: "
            "they are not completed trades or construction events."
        ))
    if topic == "trade_access":
        access = translate("admin_help", "trade_access", default=(
            "<b>Country trade access</b>\n"
            "• Both countries need trade access to send, sign, and complete standard, silent, or peace trades. "
            "Blocked pending trades keep their signatures until expiry; revocation remains available. "
            "Restore access before expiry to let a live trade continue. Completed trades stay completed.\n"
            "• A typed effect can set the flag: "
            "<code>effects: [{\"type\":\"set_country_flag\",\"target\":\"acting\",\"flag\":\"can_trade\",\"value\":false}]</code>. "
            "Use <code>true</code> to restore access. Spirit state does not change this flag automatically."
        ))
        return f"{access}\n\n{translate('admin_help', 'completed_trade_conditions', default='Completed bot resource trades are counted from the committed ledger; political agreements and Deals are excluded. Older campaigns may have incomplete history.')}"
    if topic == "spirits":
        return translate("admin_help", "spirits")
    if topic == "triggers":
        return translate("admin_help", "triggers", default=(
            "<b>Control Decision Triggers</b>\n"
            "• Trigger v1 schedules only from committed Control Decision uses. A use in move N with delay d is due on entry to N+d. No wall-clock timers or background jobs run.\n"
            "• A definition controls future scheduling. Each accepted occurrence keeps its own snapshot; editing or disabling the definition affects future uses only. Referenced definitions cannot be deleted.\n"
            "• Conditions are checked once at due time. False conditions become permanently skipped; invalid targets or configuration become permanently failed.\n"
            "• An effect action applies a typed bundle. A Resolution action creates a normal Phase-3 request, actionable immediately in its due move through the usual inbox.\n\n"
            "<b>Example: now and later</b>\n"
            "For France, set the source Decision's immediate changes to <code>money:20</code>. "
            "Create a Trigger for that exact Decision, delay <code>3</code>, condition <code>at war with Germany</code>, "
            "and effect <code>add money:-30</code>. This checks that exact opponent at the due move.\n\n"
            "<b>Example: delayed choice or approval</b>\n"
            "Choose the source Decision and delay <code>1</code>, select Resolution action, enter "
            "<code>Decision | Рішення</code> for the title and <code>Choose now | Оберіть зараз</code> "
            "for the description. Add a Player choice or Country/Admin approval stage; edit its option "
            "effects with <code>add money:5</code> or <code>none</code>. For player-selected countries, "
            "add target slots and bound effects with the buttons. The resulting request uses the normal Resolution inbox."
        ))
    if topic == "decision_targets":
        return translate("admin_help", "target_slots", default=(
            "<b>Next-move targets</b>\n"
            "• Declare one country or a group of distinct countries. Choose the minimum and maximum; effects on optional bindings apply only when selected.\n"
            "• A controller selects targets in the N+1 Resolution, then confirms the complete branch and target proposal once. Help and Back keep the persisted selection.\n"
            "• Self targeting is allowed by default and can be excluded per slot. Missing countries and disabled resources block final application.\n"
            "• Add bound effects by choosing a declared binding, current resource, operation and amount; validated Phase 2 effect JSON remains available. Own-resource selection is unavailable.\n"
            "• Costs and gains apply together after the last approval. Manual political, map, and combat outcomes stay descriptive."
        ))
    if topic == "decision_approvals":
        return translate("admin_help", "decision_approvals", default=(
            "<b>Ordered approvals</b>\n"
            "• A Country Approval asks one current controller of its fixed target country to Accept or Decline. "
            "With zero controllers, one SysAdmin may respond; that fallback ends when a controller returns. "
            "These are single responses, not trade signatures.\n"
            "• An Admin Approval asks one SysAdmin. Ordinary Admins cannot resolve it.\n"
            "• After a player choice, approvals continue in the same N+1 move. Earlier accept effects "
            "and branch costs wait for final success. A Decline applies only its explicit failure bundle; "
            "the default is no effects.\n"
            "• The Decision use stays consumed after failure. A mistaken rejection can be hot-fixed "
            "by editing allowed uses; there is no automatic refund.\n"
            "• Territory, politics, combat, and other Commander judgments remain manual."
        ))
    if topic == "decision_branches":
        return translate("admin_help", "branch_choices", default=(
            "<b>Next-move player choices</b>\n"
            "• Selection is replaceable until move N closes. Consumption uses the Decision in N; the choice opens in N+1.\n"
            "• Top-level effects are immediate. Branch gains and costs apply only when one current controller responds.\n"
            "• Removed controllers lose access, new controllers gain it. One SysAdmin may respond only while no controllers exist.\n"
            "• Acting-country, fixed-country, and declared target-slot country bindings are supported. Runtime resource selection is not available.\n"
            "• A failed later choice does not refund the consumed use. Example: +1 factory or +1 military factory."
        ))
    if topic == "control_decisions":
        introduction = translate(
            "admin_help",
            "control_decisions",
            default=(
                "<b>Control Decisions</b>\n"
                "• A decision belongs to one country; its controllers select it for the current move.\n"
                "• Enabled status, maximum uses, sufficient resources for costs, and conditions "
                "determine availability. All conditions must still pass when it is applied.\n\n"
                "<b>Changes</b> are the resource/global deltas applied by the decision. Prefer "
                "the button editor. Optional text input supports local and global deltas only: "
                "<code>money:100</code>, <code>oil:-5</code>, "
                "<code>global.tension:2</code>. Use the Country resources button for "
                "cross-country changes.\n\n"
                "<b>Conditions</b> only decide whether the configured changes may be applied.\n\n"
                "A player may control Austria-Hungary and Hungary. Each country has its own "
                "decision slot for the move; a trade starts by choosing its origin country."
            ),
        )
        exact = translate("admin_help", "phase2_exact", default="")
        return f"{introduction}\n\n{_condition_help(translate)}\n\n{exact}"
    if topic == "campaign_effects":
        introduction = translate(
            "admin_help",
            "campaign_effects",
            default=(
                "<b>Scheduled Campaign Effects</b>\n"
                "• Country scope changes resources for one, selected, or all countries.\n"
                "• Global scope changes global variables once per eligible move.\n"
                "• <code>start_move</code> is the first eligible move; <code>end_move</code> is "
                "optional; <code>every_moves</code> is counted from the start.\n"
                "Example: start 2, every 3 → moves <code>2, 5, 8…</code>, while within the "
                "optional end move.\n"
                "• Changes use <code>name:delta</code>, one per line or comma.\n"
                "• Country effects use the normal condition grammar. Global effects use only "
                "the restricted global grammar below. With no conditions, an effect is always "
                "eligible when its schedule and target are eligible."
            ),
        )
        return (
            f"{introduction}\n\n{_condition_help(translate)}\n\n"
            f"{_global_condition_help(translate)}\n\n"
            f"{translate('admin_help', 'phase2_exact', default='')}"
        )
    if topic == "campaign_modifiers":
        introduction = translate(
            "admin_help",
            "campaign_modifiers",
            default=(
                "<b>Conditional Campaign Modifiers</b>\n"
                "• A modifier applies one capability offered by the editor. It is active only "
                "while enabled, targeted to the country, and every condition passes.\n"
                "• There is no separate schedule. Use a condition such as "
                "<code>global.move_number &gt;= 5</code> when timing is needed.\n"
                "• <code>2</code> doubles, <code>0.5</code> halves, and <code>1</code> leaves the "
                "value unchanged.\n"
                "• The Base country modifier and every matching Campaign Modifier multiply "
                "together; matching modifiers do not override one another. Effective values are "
                "calculated temporarily and are not written into Base country modifiers.\n"
                "Example: all countries with <code>happiness &gt;= 100</code> get Factory "
                "Production ×2."
            ),
        )
        return f"{introduction}\n\n{_condition_help(translate)}"
    if topic == "resource_caps":
        return translate(
            "admin_help",
            "resource_caps",
            default=(
                "<b>Resource Caps</b>\n"
                "• Minimum is a floor; maximum is a fixed ceiling.\n"
                "• A per-resource ratio adds a dynamic ceiling: "
                "<code>target &lt;= base_resource × ratio</code>.\n"
                "• With several ratios, the tightest limit wins. With both fixed and dynamic "
                "maximums, the lower effective maximum wins.\n"
                "• Existing Division/Ship cap modifiers multiply the applicable dynamic ratio "
                "cap.\n"
                "Example: divisions per steel = <code>1.5</code>, steel = <code>20</code> → "
                "dynamic division cap = <code>30</code> before cap modifiers and any fixed maximum. "
                "Division and ship caps limit only regular units; cap-exempt units remain intact.\n"
                "Global caps are defaults. Country fixed limits replace only the configured "
                "minimum/maximum for that country. Clearing a bound restores its global default.\n"
                "Changing a cap does not decide political status. After the human gameplay "
                "decision, an Admin may manually update the cap in Country limits."
            ),
        )
    if topic == "resource_pools":
        return translate("admin_help", "resource_pools", default=(
            "<b>Military resource pools</b>\n"
            "• Regular divisions and ships count toward steel/oil caps and are the only units available for trades. "
            "Cap-exempt units add to displayed total strength and survive cap changes.\n"
            "• Ordinary Give adds regular units. Ordinary Take and negative effects consume regular units first, "
            "then cap-exempt units. A loss above the total fails.\n"
            "• Exact set of divisions/ships assigns total strength, preserving as many exempt units as fit; "
            "set zero clears both pools.\n"
            "• Select a cap-exempt pool to inspect it, Give/Take directly, or send <code>=N</code> "
            "to set that pool exactly. Typed effects support <code>add_cap_exempt</code> and "
            "<code>set_cap_exempt</code> for divisions/ships."
        ))
    raise ValueError(f"Unsupported admin help topic: {topic}")


async def render_admin_help(
    query,
    translate: Translator,
    topic: AdminHelpTopic,
    *,
    back_callback: str,
    extra_text: str = "",
    cancel_callback: str | None = None,
) -> None:
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data=back_callback,
                )
            ]
        ]
    )
    if cancel_callback:
        markup = InlineKeyboardMarkup([*markup.inline_keyboard, [InlineKeyboardButton(
            translate("general", "cancel", default="Cancel"), callback_data=cancel_callback)]])
    await query.edit_message_text(
        admin_help_text(translate, topic) + (f"\n\n{extra_text}" if extra_text else ""),
        parse_mode=ParseMode.HTML,
        reply_markup=markup,
    )
