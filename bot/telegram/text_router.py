"""Text-update routing across player, admin, and sysadmin workflows."""
from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from ..config import BotConfig
from ..database import Database
from ..runtime_database import database_manager, serialized_database_update
from . import player_router
from .admin_common import (
    _admin_translator, _clear_admin_state, _clear_awaiting_input,
    _clear_sysadmin_state, _display_input_prompt, _message_text_with_entities,
    _panel_state, _sysadmin_translator,
)
from .admin_campaign_effects import (
    _apply_campaign_effect_changes,
    _apply_campaign_effect_conditions,
    _apply_campaign_effect_end,
    _apply_campaign_effect_every,
    _apply_campaign_effect_name,
    _apply_campaign_effect_start,
)
from .admin_campaign_modifiers import (
    _apply_campaign_modifier_conditions,
    _apply_campaign_modifier_multiplier,
    _apply_campaign_modifier_name,
)
from .admin_countries import (
    _apply_admin_promotion, _apply_country_description, _apply_disabled_resources,
    _apply_extra_resources, _apply_national_goal, _apply_player_assignment,
    _apply_player_unassignment,
    _apply_resource_adjustment, _handle_custom_country_input,
)
from .admin_deals import (_apply_deal_bundle, _apply_deal_label, _apply_deal_max,
                          _apply_deal_price, _apply_deal_resource)
from .admin_decision_branches import (_apply_control_decision_branch_effects,
                                      _apply_control_decision_branch_conditions,
                                      _apply_control_decision_branch_name)
from .admin_decision_approvals import apply_effects as _apply_control_decision_approval_effects
from .admin_decision_slots import apply_effects as _apply_control_decision_slot_effects
from .admin_decision_bound_effects import apply_value as _apply_control_decision_bound_value
from .admin_decisions import (
    _apply_control_decision_change_value, _apply_control_decision_changes,
    _apply_control_decision_conditions, _apply_control_decision_description,
    _apply_control_decision_manual_action,
    _apply_control_decision_exact, _apply_control_decision_name, _apply_control_decision_uses,
    _apply_war_id_end,
)
from .admin_localization import (
    _apply_edit_text_add_category, _apply_edit_text_add_key,
    _apply_edit_text_add_value, _apply_edit_text_update,
    _apply_locale_override_name, _apply_registration_password,
)
from .admin_country_caps import apply_country_cap_input
from .admin_economy import (
    _apply_modifier_update, _apply_resource_cap_add, _apply_resource_cap_bound,
    _apply_resource_cap_ratio_add, _apply_resource_cap_ratio_update,
)
from .admin_settings import _apply_global_variable_value, _handle_global_variable_name_input
from .admin_triggers import apply_trigger_input
from .admin_spirits import apply_spirit_input
from .announcements import _apply_sysadmin_announcement
from .auth import is_admin, is_sysadmin
from .common import get_translator as _get_translator
from .sysadmin_roles import _render_role_assignment, _update_role_membership


@serialized_database_update
async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    manager = database_manager(context)
    if manager is not None and not manager.message_is_current(update.message):
        await update.message.reply_text(_get_translator(context, update.effective_user.id)("test_mode", "stale_message"))
        return

    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    message = update.message
    state = context.user_data.get("admin_state", {})
    awaiting = context.user_data.get("awaiting_input")
    user_id = update.effective_user.id
    translate_user = _get_translator(context, user_id)

    if await player_router.handle_text(update, context):
        return

    if awaiting and awaiting.get("flow") in {"admin", "sysadmin"}:
        flow = awaiting.get("flow")
        state_key = awaiting.get("state_key") or (
            "sysadmin_state" if flow == "sysadmin" else "admin_state"
        )
        translator_factory = (
            _admin_translator if flow == "admin" else _sysadmin_translator
        )
        panel_state = _panel_state(context, state_key)
        panel_translate = translator_factory(context, user_id)
        panel_state["translator"] = panel_translate
        if flow == "admin" and not (is_admin(update.effective_user.id, config, db)
                                     or (awaiting.get("handler") == "war_id_end"
                                         and is_sysadmin(update.effective_user.id, config, db))):
            await message.reply_text(
                panel_translate(
                    "errors",
                    "not_admin",
                    default="You are not an administrator.",
                )
            )
            _clear_admin_state(context)
            _clear_awaiting_input(context)
            return
        if flow == "sysadmin" and not is_sysadmin(update.effective_user.id, config, db):
            await message.reply_text(
                panel_translate(
                    "errors",
                    "not_admin",
                    default="You are not an administrator.",
                )
            )
            _clear_sysadmin_state(context)
            _clear_awaiting_input(context)
            return

        raw_text = _message_text_with_entities(message)
        text_value = (raw_text if awaiting.get("handler") == "spirit_input"
                      and panel_state.get("spirit_input") in {"description", "append"}
                      else raw_text.strip())
        if awaiting.get("handler") == "deal_guided":
            from .deal_editor import apply_input
            await apply_input(context, db, text_value, message)
            return
        if awaiting.get("handler") == "target_role_label":
            from .target_role_editor import apply_input
            await apply_input(context, db, text_value, message)
            return
        if awaiting.get("handler") == "guided_condition":
            from .condition_editor import apply_input
            await apply_input(context, db, text_value, message)
            return
        if awaiting.get("handler") == "guided_effect":
            from .effect_editor import apply_input
            await apply_input(context, db, text_value, message)
            return
        if awaiting.get("handler") == "trigger_source_field":
            from .trigger_source_editor import apply_input
            await apply_input(context, db, text_value, message)
            return
        if awaiting.get("handler") == "control_decision_branch_label":
            from .admin_decision_branches import _apply_control_decision_branch_label
            await _apply_control_decision_branch_label(context, db, text_value, message)
            return
        input_type = awaiting.get("input_type", "string")
        parsed_value = text_value
        error_prompt = awaiting.get("error_message")

        if input_type == "int":
            try:
                parsed_value = int(text_value)
            except ValueError:
                await message.reply_text(
                    error_prompt
                    or panel_translate(
                        "validation",
                        "invalid_integer",
                        default="Please provide a valid integer.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return
        elif input_type == "float":
            try:
                parsed_value = float(text_value.replace(",", "."))
            except ValueError:
                await message.reply_text(
                    error_prompt
                    or panel_translate(
                        "validation",
                        "invalid_number",
                        default="Please provide a valid number.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return
        else:
            if not text_value:
                await message.reply_text(
                    error_prompt
                    or panel_translate(
                        "validation",
                        "value_required",
                        default="Value cannot be empty.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return

        handler = awaiting.get("handler")
        if handler == "trigger_input":
            await apply_trigger_input(context, db, text_value, message)
            return
        if handler == "spirit_input":
            await apply_spirit_input(context, db, text_value, message)
            return
        if handler == "resource_adjust":
            if input_type == "string":
                await _apply_resource_adjustment(context, config, db, text_value, message)
            else:
                await _apply_resource_adjustment(context, config, db, int(parsed_value), message)
            return
        if handler == "country_resource_cap_input":
            await apply_country_cap_input(context, config, db, parsed_value, user_id, message)
            return
        if handler == "resource_caps_add":
            await _apply_resource_cap_add(context, config, db, text_value, message)
            return
        if handler == "resource_caps_set_min":
            await _apply_resource_cap_bound(context, config, db, int(parsed_value), "min", message)
            return
        if handler == "resource_caps_set_max":
            await _apply_resource_cap_bound(context, config, db, int(parsed_value), "max", message)
            return
        if handler == "resource_caps_ratio_add":
            await _apply_resource_cap_ratio_add(context, config, db, text_value, message)
            return
        if handler == "resource_caps_ratio_update":
            await _apply_resource_cap_ratio_update(context, config, db, float(parsed_value), message)
            return
        if handler == "modifier_value":
            await _apply_modifier_update(context, config, db, text_value.replace(",", "."), message)
            return
        if handler == "extra_resources":
            await _apply_extra_resources(context, config, db, text_value, message)
            return
        if handler == "disabled_resources":
            await _apply_disabled_resources(context, config, db, text_value, message)
            return
        if handler == "deal_label":
            await _apply_deal_label(context, db, text_value, message)
            return
        if handler == "deal_bundle":
            await _apply_deal_bundle(context, db, text_value, message)
            return
        if handler == "deal_resource":
            await _apply_deal_resource(context, db, text_value, message)
            return
        if handler == "deal_price":
            await _apply_deal_price(context, db, int(parsed_value), message)
            return
        if handler == "deal_max":
            await _apply_deal_max(context, db, int(parsed_value), message)
            return
        if handler == "control_decision_name":
            await _apply_control_decision_name(context, db, text_value, message)
            return
        if handler == "war_id_end":
            await _apply_war_id_end(context, db, text_value, message)
            return
        if handler == "control_decision_manual_action":
            await _apply_control_decision_manual_action(context, db, text_value, message)
            return
        if handler == "control_decision_description":
            await _apply_control_decision_description(context, db, text_value, message)
            return
        if handler == "control_decision_changes":
            await _apply_control_decision_changes(context, db, text_value, message)
            return
        if handler == "control_decision_change_value":
            await _apply_control_decision_change_value(context, db, int(parsed_value), message)
            return
        if handler == "control_decision_conditions":
            await _apply_control_decision_conditions(context, db, text_value, message)
            return
        if handler == "control_decision_exact":
            await _apply_control_decision_exact(context, db, text_value, message)
            return
        if handler == "control_decision_branch_name":
            await _apply_control_decision_branch_name(context, db, text_value, message)
            return
        if handler == "control_decision_branch_effects":
            await _apply_control_decision_branch_effects(context, db, text_value, message)
            return
        if handler == "control_decision_branch_conditions":
            await _apply_control_decision_branch_conditions(context, db, text_value, message)
            return
        if handler == "control_decision_approval_effects":
            await _apply_control_decision_approval_effects(context, db, text_value, message)
            return
        if handler == "control_decision_slot_effects":
            await _apply_control_decision_slot_effects(context, db, text_value, message)
            return
        if handler == "control_decision_bound_value":
            await _apply_control_decision_bound_value(context, db, int(parsed_value), message)
            return
        if handler == "control_decision_uses":
            await _apply_control_decision_uses(context, db, int(parsed_value), message)
            return
        if handler == "campaign_effect_name":
            await _apply_campaign_effect_name(context, db, text_value, message)
            return
        if handler == "campaign_effect_start":
            await _apply_campaign_effect_start(context, db, int(parsed_value), message)
            return
        if handler == "campaign_effect_end":
            await _apply_campaign_effect_end(context, db, text_value, message)
            return
        if handler == "campaign_effect_every":
            await _apply_campaign_effect_every(context, db, int(parsed_value), message)
            return
        if handler == "campaign_effect_conditions":
            await _apply_campaign_effect_conditions(context, db, text_value, message)
            return
        if handler == "campaign_effect_changes":
            await _apply_campaign_effect_changes(context, db, text_value, message)
            return
        if handler == "campaign_modifier_name":
            await _apply_campaign_modifier_name(context, db, text_value, message)
            return
        if handler == "campaign_modifier_multiplier":
            await _apply_campaign_modifier_multiplier(
                context, db, text_value.replace(",", "."), message
            )
            return
        if handler == "campaign_modifier_conditions":
            await _apply_campaign_modifier_conditions(
                context, db, text_value, message
            )
            return
        if handler == "assign_role_manual":
            role = panel_state.get("role")
            if not role:
                await message.reply_text(
                    panel_translate(
                        "errors", "not_admin", default="Selection expired."
                    )
                )
                _clear_sysadmin_state(context)
                _clear_awaiting_input(context)
                return
            try:
                target_id = int(parsed_value)
            except Exception:
                await message.reply_text(
                    panel_translate(
                        "validation",
                        "invalid_integer",
                        default="Please provide a valid integer.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return
            _, result = await _update_role_membership(
                context, config, db, role, target_id, actor_user=message.from_user
            )
            await message.reply_text(result)
            _clear_awaiting_input(context)
            await _render_role_assignment(
                context,
                panel_translate,
                panel_state,
                config,
                db,
                role,
            )
            return
        if handler == "global_variable_name":
            await _handle_global_variable_name_input(context, db, text_value, message)
            return
        if handler == "global_variable_value":
            await _apply_global_variable_value(context, db, text_value, message)
            return
        if handler == "locale_override_name":
            await _apply_locale_override_name(context, db, text_value, message)
            return
        if handler == "add_player_manual":
            await _apply_player_assignment(context, config, db, int(parsed_value), message)
            return
        if handler == "remove_player_manual":
            await _apply_player_unassignment(context, config, db, int(parsed_value), message)
            return
        if handler == "add_admin_manual":
            await _apply_admin_promotion(
                context,
                config,
                db,
                int(parsed_value),
                message=message,
                toggle=True,
            )
            return
        if handler == "registration_password":
            await _apply_registration_password(
                context,
                config,
                db,
                text_value,
                message=message,
                state_key=state_key,
                translator_factory=translator_factory,
            )
            return
        if handler == "announcement":
            await _apply_sysadmin_announcement(
                context,
                db,
                text_value,
                panel_translate,
                state_key=state_key,
                message=message,
            )
            return
        if handler == "edit_texts_value":
            await _apply_edit_text_update(context, db, text_value, message)
            return
        if handler == "edit_texts_add_category":
            await _apply_edit_text_add_category(context, db, text_value, message)
            return
        if handler == "edit_texts_add_key":
            await _apply_edit_text_add_key(context, db, text_value, message)
            return
        if handler == "edit_texts_add_value":
            await _apply_edit_text_add_value(context, db, text_value, message)
            return
        if handler == "national_goal":
            await _apply_national_goal(context, db, text_value, message)
            return
        if handler == "country_description":
            await _apply_country_description(context, db, text_value, message)
            return
        _clear_awaiting_input(context)
        return

    if (
        state.get("flow") == "create_country"
        and state.get("custom_stage") in {"name", "flag"}
        and is_admin(update.effective_user.id, config, db)
    ):
        translate = state.get("translator") or _get_translator(
            context, update.effective_user.id if update and update.effective_user else None
        )
        state["translator"] = translate
        await _handle_custom_country_input(update, context, state, translate, config, db)
        return

    await update.message.reply_text(
        translate_user(
            "guidance",
            "use_menu_buttons",
            default="Use the menu buttons to interact with the bot.",
        )
    )
