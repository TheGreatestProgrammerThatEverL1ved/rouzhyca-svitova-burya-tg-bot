"""Top-level callback routing for admin workflows."""
from __future__ import annotations

from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..keyboards import ADMIN_GROUPS, admin_group_keyboard, admin_panel_keyboard
from .admin_common import _admin_state, _admin_translator, _clear_admin_state, _reset_keyboard_tokens
from .admin_countries import (
    _admin_add_admin, _admin_add_player, _admin_check_country,
    _admin_countries_table, _admin_country_description, _admin_create_country,
    _admin_disabled_resources, _admin_extra_resources, _admin_national_goal,
    _admin_remove_country, _admin_remove_player, _admin_resource_adjust,
)
from .admin_campaign_effects import _admin_campaign_effects
from .admin_campaign_modifiers import _admin_campaign_modifiers
from .admin_deals import _admin_deals
from .admin_decisions import _admin_control_decisions, _admin_wars
from .admin_localization import _admin_change_password, _admin_edit_texts, _admin_i18n
from .admin_moves import _admin_next_move
from .admin_economy import _admin_modifiers, _admin_resource_caps
from .admin_settings import _admin_global_variables, _admin_tradable_resources
from .admin_help import render_admin_help
from .admin_triggers import handle_admin_triggers
from .admin_spirits import handle_admin_spirits
from .admin_trade_access import handle_admin_trade_access
from .admin_wt_rules import handle_admin_wt_rules
from .spirit_authoring import handle as handle_spirit_authoring
from .announcements import (
    _sysadmin_announcement, _sysadmin_prompt_announcement_input,
    _sysadmin_toggle_announcement_role,
)
from .auth import is_admin, is_sysadmin
from .common import get_translator as _get_translator


async def handle_admin_actions(query, action: str, context, config: BotConfig, db: Database) -> None:
    user_id = query.from_user.id
    translate = _get_translator(context, user_id)
    if not (is_admin(user_id, config, db) or is_sysadmin(user_id, config, db)):
        if action.startswith("resource_adjust:"):
            _clear_admin_state(context)
        await query.edit_message_text(
            translate("admin_panel", "not_admin", default="You are not an administrator.")
        )
        return

    state = _admin_state(context)
    state["translator"] = translate
    parts = action.split(":")
    command = parts[0]
    if command == "country_hub":
        from .country_hub import handle
        await handle(query, parts[1:], context, config, db)
        return
    if command == "target_roles":
        from .target_role_editor import handle
        await handle(query, parts[1:], context, db)
        return
    if command != "conditions_page" and parts[:2] != ["triggers", "read"]:
        _reset_keyboard_tokens(state, "target_roles")
    if parts[:2] not in (["triggers", "guided"], ["triggers", "guided_begin"]):
        _reset_keyboard_tokens(state, "trigger_source_editor")
    if command == "help_topic":
        from .admin_help import handle_help_topic
        await handle_help_topic(query, parts[1:], context, db)
        return
    if command == "field_help":
        from .admin_help import handle_field_help
        await handle_field_help(query, parts[1:], context, db)
        return
    _reset_keyboard_tokens(state, "help_topics")
    state.pop("help_session", None)
    if command == "conditions_page":
        from .condition_editor import handle_page
        await handle_page(query, parts[1:], context, db)
        return
    _reset_keyboard_tokens(state, "condition_pages")
    if command == "conditions":
        from .condition_editor import handle
        await handle(query, parts[1:], context, db)
        return
    _reset_keyboard_tokens(state, "guided_conditions")
    if command == "effects":
        from .effect_editor import handle
        await handle(query, parts[1:], context, db)
        return
    _reset_keyboard_tokens(state, "guided_effects")
    if command == "option_fields":
        from .option_editor import handle
        await handle(query, parts[1:], context, db)
        return
    _reset_keyboard_tokens(state, "option_fields")
    if command == "noop":
        return

    if command == "group":
        group = parts[1] if len(parts) == 2 else ""
        if group not in ADMIN_GROUPS:
            await query.answer(translate("admin_panel", "group_expired"), show_alert=True)
            return
        _clear_admin_state(context)
        _admin_state(context)["translator"] = translate
        await query.edit_message_text(
            translate("admin_panel", f"group_{group}"),
            reply_markup=admin_group_keyboard(group, translate),
        )
        return

    if command == "panel":
        _clear_admin_state(context)
        _admin_state(context)["translator"] = translate
        await query.edit_message_text(
            translate("admin_panel", "heading", default="Admin panel"),
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
            parse_mode=ParseMode.HTML,
        )
        return

    if command == "change_password":
        await _admin_change_password(query, context, config, db)
        return

    if command == "i18n":
        await _admin_i18n(
            query,
            parts[1:],
            context,
            config,
            db,
            prefix="admin",
            state_key="admin_state",
            translator_factory=_admin_translator,
            back_callback="admin:panel:back",
        )
        return

    if command == "announcement":
        prefix = "admin"
        state_key = "admin_state"
        back_callback = "admin:panel"
        if len(parts) > 1:
            subcommand = parts[1]
            if subcommand == "role" and len(parts) > 2:
                await _sysadmin_toggle_announcement_role(
                    query,
                    context,
                    translate,
                    parts[2],
                    prefix=prefix,
                    state_key=state_key,
                    back_callback=back_callback,
                )
                return
            if subcommand == "compose":
                await _sysadmin_prompt_announcement_input(
                    query,
                    context,
                    translate,
                    prefix=prefix,
                    state_key=state_key,
                    back_callback=back_callback,
                )
                return
        await _sysadmin_announcement(
            query,
            context,
            translate,
            prefix=prefix,
            state_key=state_key,
            back_callback=back_callback,
        )
        return

    if command == "globals":
        await _admin_global_variables(query, parts[1:], context, config, db)
        return

    if command == "wt_rules":
        await handle_admin_wt_rules(query, parts[1:], context, config, db)
        return

    if command == "create_country":
        await _admin_create_country(query, parts[1:], context, config, db)
        return

    if command == "trade_access":
        await handle_admin_trade_access(query, parts[1:], context, config, db)
        return

    if command == "remove_country":
        await _admin_remove_country(query, parts[1:], context, config, db)
        return

    if command == "add_player":
        await _admin_add_player(query, parts[1:], context, config, db)
        return

    if command == "remove_player":
        await _admin_remove_player(query, parts[1:], context, config, db)
        return

    if command == "control_decisions":
        await _admin_control_decisions(query, parts[1:], context, config, db)
        return

    if command == "triggers":
        await handle_admin_triggers(query, parts[1:], context, config, db)
        return

    if command == "spirits":
        await handle_admin_spirits(query, parts[1:], context, config, db)
        return

    if command == "spirit_pick":
        await handle_spirit_authoring(query, parts[1:], context, db)
        return

    if command == "campaign_effects":
        await _admin_campaign_effects(query, parts[1:], context, config, db)
        return

    if command == "campaign_modifiers":
        await _admin_campaign_modifiers(query, parts[1:], context, config, db)
        return

    if command == "edit_texts":
        await _admin_edit_texts(query, parts[1:], context, config, db)
        return

    if command in {"give_resources", "take_resources"}:
        mode = "give" if command == "give_resources" else "take"
        await _admin_resource_adjust(query, parts[1:], context, config, db, mode=mode, scope="single")
        return

    if command in {"give_all", "take_all"}:
        mode = "give" if command == "give_all" else "take"
        await _admin_resource_adjust(query, parts[1:], context, config, db, mode=mode, scope="all")
        return

    if command == "resource_adjust":
        state = _admin_state(context)
        mode = state.get("mode")
        scope = state.get("scope")
        if not mode or not scope:
            await query.answer(
                translate(
                    "admin_panel",
                    "resource_adjustment_expired",
                    default="Resource adjustment session expired",
                ),
                show_alert=True,
            )
            return
        if len(parts) > 1 and parts[1] == "help":
            topic = ("resource_adjust_bulk" if scope != "single" else
                     "resource_adjust_exempt" if state.get("pool") == "cap_exempt" else
                     "resource_adjust_single" if state.get("stage") == "amount" else "resource_pools")
            await render_admin_help(query, translate, topic,
                                    back_callback=("admin:resource_adjust:amount" if state.get("stage") == "amount"
                                                   else "admin:resource_adjust:resource:page:0"), context=context)
            return
        await _admin_resource_adjust(query, parts[1:], context, config, db, mode=mode, scope=scope)
        return

    if command == "modifiers":
        await _admin_modifiers(query, parts[1:], context, config, db)
        return

    if command == "extra_resources":
        await _admin_extra_resources(query, parts[1:], context, config, db)
        return

    if command == "disabled_resources":
        await _admin_disabled_resources(query, parts[1:], context, config, db)
        return

    if command == "deals":
        await _admin_deals(query, parts[1:], context, config, db)
        return

    if command == "tradable_resources":
        await _admin_tradable_resources(query, parts[1:], context, config, db)
        return

    if command == "resource_caps":
        await _admin_resource_caps(query, parts[1:], context, config, db)
        return

    if command == "countries_table":
        page = 0
        if len(parts) == 3 and parts[1] == "page":
            try:
                page = int(parts[2])
            except ValueError:
                pass
        await _admin_countries_table(query, config, db, context, page=page)
        return

    if command == "check_country":
        await _admin_check_country(query, parts[1:], context, config, db)
        return

    if command == "national_goal":
        await _admin_national_goal(query, parts[1:], context, config, db)
        return

    if command == "country_description":
        await _admin_country_description(query, parts[1:], context, config, db)
        return

    if command == "wars":
        await _admin_wars(query, parts[1:], context, config, db)
        return

    if command == "add_admin":
        await _admin_add_admin(query, parts[1:], context, config, db)
        return

    if command == "next_move":
        await _admin_next_move(query, parts[1:], context, config, db)
        return

    await query.answer()
