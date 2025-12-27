"""Internationalisation helpers for the Telegram bot."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Protocol

from .config import BotConfig


class Translator(Protocol):
    """Callable protocol describing a translator function."""

    def __call__(self, context: str, key: str, **kwargs: Any) -> str:
        ...


_TRANSLATIONS: Dict[str, Dict[str, Dict[str, str]]] = {
    "en": {
        "welcome": {
            "intro": (
                "<b>Welcome to the Strategy Bot!</b>\n"
                "Coordinate with your allies, negotiate trades, and manage your nation."
            ),
            "registration_hint": (
                "To get started, please register using "
                "<code>/password &lt;your_password&gt;</code>."
            ),
        },
        "registration": {
            "closed": "Registration is currently closed. Please contact an administrator for help.",
            "prompt": "Please provide the registration password, e.g. /password <token>.",
            "incorrect_password": (
                "Incorrect registration password. Please double-check or contact an administrator."
            ),
            "already_registered": (
                "You are already registered. We'll keep your details up to date for the admins."
            ),
            "success": "Registration successful! An administrator will assign you a country soon.",
        },
        "menu": {
            "my_country": "🏰 My Country",
            "trades": "🔁 Trades",
            "admin_panel": "🛠️ Admin Panel",
            "language_settings": "🌐 Language",
            "trade_hub_title": "🔁 Trade Hub",
        },
        "general": {
            "back": "⬅️ Back",
            "cancel": "❌ Cancel",
            "none": "None",
        },
        "admin_list_navigation": {
            "prev": "⬅️ Prev",
            "next": "Next ➡️",
            "page_indicator": "{current}/{total}",
        },
        "admin_country_list": {
            "empty": "No countries available",
        },
        "admin_countries_table": {
            "title": "<b>Countries overview</b>",
            "empty": "No countries are currently registered.",
            "unknown_country": "Unknown",
            "extras_label": "Extra: {extras}",
            "disabled_label": "Disabled: {resources}",
        },
        "resources": {
            "money": "Money",
            "happiness": "Happiness",
            "factories": "Factories",
            "military_factories": "Military Factories",
            "shipyards": "Shipyards",
            "divisions": "Divisions",
            "ships": "Ships",
            "steel": "Steel",
            "oil": "Oil",
            "uranium": "Uranium",
            "aluminium": "Aluminium",
            "copper": "Copper",
        },
        "modifiers": {
            "income_multiplier": "\n💵 Income multiplier\n",
            "division_cap_multiplier": "🪖 Division cap multiplier\n",
            "ship_cap_multiplier": "🚢 Ship cap multiplier\n",
            "factory_cost_multiplier": "🏭 Factory cost multiplier\n",
            "military_factory_cost_multiplier": "⚔️ Military factory cost multiplier\n",
            "shipyard_cost_multiplier": "⚓️ Shipyard cost multiplier\n",
        },
        "language": {
            "feature_disabled": "🌐 Language selection is currently disabled.",
            "prompt": "🌐 Choose your preferred language:",
            "updated": "✅ Language updated to {language_name}.",
            "current_suffix": " (current)",
            "registration_required": "Please register before choosing a language.",
        },
        "validation": {
            "invalid_integer": "Please provide a valid integer.",
            "invalid_number": "Please provide a valid number.",
            "value_required": "Value cannot be empty.",
            "invalid_trade_amount": "Please provide a valid integer amount.",
            "amount_positive": "Amount must be positive.",
            "modifier_key_required": "Please provide a modifier key.",
            "variable_name_required": "Please provide a variable name.",
            "password_required": "Password cannot be empty.",
            "resource_entry_format": "Provide entries like 'uranium 5' or 'aluminium:3'.",
            "resource_list_format": "List resources separated by commas (use '-' prefix to enable).",
        },
        "admin_flow": {
            "input_instructions": "{header}\n\nSend the value as a message.",
        },
        "guidance": {
            "use_menu_buttons": "Use the menu buttons to interact with the bot.",
        },
        "trade_flow": {
            "resource_added": "Added {amount} {resource_label} to side {side}.",
        },
        "trade_draft": {
            "heading": "🤝 Trade Draft",
            "countries_line": "{origin_flag} <b>{origin}</b> ⇄ {target_flag} <b>{target}</b>",
            "unknown_country": "Unknown",
        },
        "trade": {
            "send_trade": "📨 Send Trade",
            "send_trade_disabled": "📨 Send Trade ✖",
            "current_trades": "📃 Current Trades",
            "no_countries": "📭 No other countries available for trading.",
            "no_trade": "No trade in progress.",
            "cancelled": "❌ Trade creation cancelled.",
            "incomplete": "Incomplete trade information.",
            "not_in_country": "🚫 You are not part of any country.",
            "add_side_one": "➕ Side 1",
            "add_side_two": "➕ Side 2",
            "retract_signature": "↩️ Retract Signature",
            "sign_trade": "✍️ Sign Trade",
            "must_have_country": "You must belong to a country to create trades.",
            "select_country": "🤝 Select a Country to Trade With:",
            "unable_to_start": "Unable to start trade. Try again from the trades menu.",
            "start_from_menu": "Start a trade first from the trades menu.",
            "select_resource_side": "📦 Select Resource for Side {side}:",
            "input_amount": "Input the amount",
            "trade_sent": "📨 Trade #{trade_id} sent to {target}.",
            "open_trade": "Open Trade #{trade_id}",
            "no_active_trades": "📭 No active trades for your country.",
        },
        "trade_errors": {
            "trade_missing": "Trade no longer exists",
            "not_part_of_trade": "You are not part of this trade.",
            "invalid_resource": "Invalid resource",
            "status_only": "Status only",
            "draft_incomplete": "Add resources before sending the trade.",
        },
        "trade_notifications": {
            "timeout_expired": "Trade expired without all signatures.",
            "missing_country": "Trade failed due to missing country.",
            "no_resources_exchanged": "Trade executed (no resources exchanged).",
            "insufficient_resources": "Trade failed because a country lacks offered resources.",
            "executed_success": "Trade executed successfully!",
            "signature_updated": "Signature updated",
        },
        "trade_templates": {
            "section_header": "==== {flag} {country} ====",
            "sends_header": "➡️ {sends_label}:",
            "sends_label": "Sends",
            "resource_line": "{label}: {amount}",
            "nothing": "🚫 Nothing offered",
        },
        "trade_summary": {
            "title": "Trade #{trade_id}",
            "countries_line": "{from_flag} {from_country} ⇄ {to_flag} {to_country}",
            "signatures_label": "Signatures:",
            "no_players": "No players",
        },
        "country": {
            "resources_heading": "Resources",
            "disabled_resources_heading": "Disabled Resources",
            "modifiers_heading": "Modifiers",
            "global_variables_heading": "Global Variables",
        },
        "country_view": {
            "buy_button": "{prefix}Buy {building} (-{cost})",
            "back_button": "⬅️ Back",
            "main_menu_button": "🏠 Main Menu",
            "admin_button": "🏠 Admin",
        },
        "country_purchase": {
            "unknown_option": "Unknown purchase option",
            "not_assigned": "You are not assigned to any country.",
            "country_not_found": "Country not found.",
            "purchase_unavailable": "Purchasing not available.",
            "insufficient_funds_alert": (
                "Not enough {money} to buy {building}. Need {cost}."
            ),
            "insufficient_funds_reply": (
                "❌ Insufficient {money} to purchase {building}. Need {cost}."
            ),
            "country_missing_alert": "Country not available.",
            "purchase_success_alert": "Purchased {building} for {cost}.",
            "purchase_success_reply": "✅ Purchased {building} for {cost}.",
            "unable_to_process": "Unable to process purchase.",
        },
        "admin_panel": {
            "create_country": "🆕 Create Country",
            "remove_country": "🗑️ Remove Country",
            "add_player": "👥 Add Player",
            "remove_player": "🚫 Remove Player",
            "give_resources": "🎁 Give Resources",
            "take_resources": "📉 Take Resources",
            "extra_resources": "➕ Extra resources",
            "disable_resources": "🚫 Disable resources",
            "tradable_resources": "💱 Tradable resources",
            "give_all": "🌍 Give to all",
            "take_all": "🧮 Take from all",
            "countries_table": "📊 Countries Table",
            "check_country": "🔍 Check country",
            "country_modifiers": "🛠️ Country modifiers",
            "add_admin": "🛡️ Add admin",
            "announcement": "📢 Announcement",
            "edit_texts": "📝 Edit texts",
            "i18n_settings": "🌐 Language selection",
            "global_variables": "🌐 Global variables",
            "next_move": "⏭️ Next move",
            "resource_caps": "📏 Resource caps",
            "global_rules": "⚖️ Global rules",
            "change_password": "🔐 Change password",
            "heading": "🛠️ Admin Panel",
            "not_admin": "You are not an administrator.",
            "template_not_found": "⚠️ Template not found.",
            "country_exists": "⚠️ A country with this template already exists.",
            "country_created": "✅ Country <b>{country}</b> created.",
            "country_created_default": (
                "✅ Country <b>{country}</b> created with the default configuration."
            ),
            "country_unavailable": "⚠️ Selected country is no longer available.",
            "country_removed": "🗑️ Country <b>{country}</b> removed.",
            "resource_adjustment_expired": "⏳ Resource adjustment session expired.",
            "player_assigned": "Player <b>{player}</b> assigned to <b>{country}</b>.",
            "player_unassigned": (
                "Player <b>{player}</b> unassigned from <b>{country}</b>."
            ),
            "admin_removed": "User <b>{user}</b> removed from the admin list.",
        },
        "sysadmin_panel": {
            "announcement_no_roles_selected": "No roles selected. Please choose at least one audience.",
            "logs_unknown_action": "Unknown action",
            "logs_actor": "Actor: {actor}",
            "logs_country": "Country: {country}",
            "logs_before": "Before",
            "logs_after": "After",
            "logs_metadata": "Metadata",
        },
        "sysadmin_roles": {
            "admin_label": "Admin role",
            "sysadmin_label": "SysAdmin role",
            "overview": (
                "Choose a role to manage.\n\nAdmins: {admin_count}\nSysAdmins: {sysadmin_count}"
            ),
            "role_heading": "Manage {role} assignments",
            "current_assignees": "Currently assigned: {assignees}. Tap to toggle.",
            "manual_entry": "✍️ Enter ID",
            "manual_prompt": "Enter the Telegram user ID to toggle {role} access.",
            "locked_role": "This role assignment cannot be changed for this user.",
            "role_assigned": "Assigned {role} role to {user}.",
            "role_removed": "Removed {role} role from {user}.",
        },
        "sysadmin_panel": {
            "announcement_no_roles_selected": "No roles selected. Please choose at least one audience.",
            "logs_unknown_action": "Unknown action",
            "logs_actor": "Actor: {actor}",
            "logs_country": "Country: {country}",
            "logs_before": "Before",
            "logs_after": "After",
            "logs_metadata": "Metadata",
        },
        "sysadmin_roles": {
            "admin_label": "Admin role",
            "sysadmin_label": "SysAdmin role",
            "overview": (
                "Choose a role to manage.\n\nAdmins: {admin_count}\nSysAdmins: {sysadmin_count}"
            ),
            "role_heading": "Manage {role} assignments",
            "current_assignees": "Currently assigned: {assignees}. Tap to toggle.",
            "manual_entry": "✍️ Enter ID",
            "manual_prompt": "Enter the Telegram user ID to toggle {role} access.",
            "locked_role": "This role assignment cannot be changed for this user.",
            "role_assigned": "Assigned {role} role to {user}.",
            "role_removed": "Removed {role} role from {user}.",
        },
        "admin_remove_country": {
            "prompt": (
                "Select a country to remove (players and trades linked to it will also be removed):"
            ),
            "empty_state": "No countries available",
            "confirmation": "🗑️ Country <b>{country}</b> removed.",
        },
        "admin_check_country": {
            "prompt_select": "Choose a country to inspect:",
            "country_unavailable": "Country not available",
            "country_missing": "Country not found",
            "players_heading": "<b>Players</b>",
            "no_players": "No players assigned.",
            "player_entry": "• {name}",
        },
        "admin_players": {
            "empty_list": "No known players",
            "manual_entry_button": "✍️ Enter ID",
        },
        "admin_assign_player": {
            "select_country_prompt": "Select a country to assign a player to:",
            "assign_player_prompt": "Assign a player to <b>{country}</b>:",
            "manual_entry_header": (
                "Enter the Telegram user ID to assign to <b>{country}</b>."
            ),
            "manual_entry_button": "✍️ Enter ID",
            "back_button": "⬅️ Back",
            "country_unavailable_alert": "Country not available",
            "select_country_first_alert": "Select a country first",
            "select_country_before_assign": "Select a country before assigning a player.",
            "invalid_player_alert": "Invalid player",
            "already_assigned_alert": "Player is already assigned to this country.",
        },
        "admin_remove_player": {
            "prompt": "Select a player to unassign from their country:",
            "errors.invalid_player": "Invalid player",
            "back_button": "⬅️ Back",
        },
        "edit_texts": {
            "heading": "📝 Edit texts",
            "empty": "No editable texts available.",
            "summary": "Category: <code>{category}</code>\nLanguage: <code>{language_label}</code>",
            "empty_category": "No entries in this category.",
            "selection_expired": "Selection expired.",
            "detail_heading": "Edit text entry",
            "detail_context": "Context: <code>{context}</code>",
            "detail_key": "Key: <code>{key}</code>",
            "detail_current": "Current value:",
            "detail_default": "Default value:",
            "edit": "✏️ Edit",
            "remove_override": "🗑️ Remove override",
            "back": "⬅️ Back",
            "prompt": "Send the new value for <b>{context}.{key}</b>:",
            "prompt_preview": "Current value:\n<pre>{value}</pre>",
            "updated": "Updated <b>{context}.{key}</b>.\n\n<pre>{value}</pre>",
            "removed": "Override removed for <b>{context}.{key}</b>.\n\n<pre>{value}</pre>",
            "remove_failed": "Unable to remove override.",
            "no_override": "No override to remove.",
            "prev_page": "⬅️ Prev",
            "next_page": "Next ➡️",
        },
        "admin_add_admin": {
            "prompt": "Manage admin access (🛡️ = admin). Tap to add or remove admin rights.",
            "manual_entry_header": "Enter the Telegram user ID to toggle admin rights.",
            "manual_entry_button": "✍️ Enter ID",
            "back_button": "⬅️ Back",
            "invalid_player_alert": "Invalid player",
            "already_admin_alert": "Already an admin",
            "already_admin_reply": "User is already an admin.",
            "locked_admin_alert": "This admin entry cannot be removed.",
            "not_admin_alert": "User is not in the admin list.",
        },
        "admin_i18n": {
            "heading": "🌐 Language selection",
            "status_enabled": "Language selection is currently enabled.",
            "status_disabled": "Language selection is currently disabled.",
            "default_language": "Default language: <b>{language_name}</b>.",
            "toggle_enable": "✅ Enable language selection",
            "toggle_disable": "❌ Disable language selection",
            "set_default": "🌐 Set default language",
            "choose_default": "Choose a default language:",
            "languages_missing": "No languages are configured.",
            "language_unavailable": "Language not available.",
            "updated_enabled": "Language selection enabled.",
            "updated_disabled": "Language selection disabled.",
            "default_updated": "Default language updated to {language_name}.",
        },
        "admin_resource_adjust": {
            "verb_give": "give",
            "verb_take": "take",
            "prompt_country_single": (
                "Select a country to {verb} resources (extras can only be adjusted per country):"
            ),
            "prompt_country": "Select a country to {verb} resources:",
            "prompt_resource_single": (
                "Select a resource (base or extra) to {verb} for <b>{country}</b>:"
            ),
            "prompt_resource_global": (
                "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
            ),
            "prompt_input_single": (
                "Enter the amount to {verb} for <b>{country}</b> (<code>{resource}</code>)."
                " Extras are managed per country."
            ),
            "prompt_input_global": (
                "Enter the amount to {verb} across eligible countries (<code>{resource}</code>)."
                " Disabled countries will be skipped."
            ),
            "prompt_input_default": "Enter the amount.",
            "prompt_value_default": "Enter a value.",
            "country_unavailable": "Country not available.",
            "country_missing": "Country not found.",
            "resource_unavailable": "Resource not available.",
            "global_base_only": (
                "Global adjustments are limited to base resources. Please start over and pick a base resource."
            ),
            "nothing_to_change": "Nothing to change.",
            "no_resources": "No resources",
            "no_countries": "No countries registered to adjust.",
            "action_added": "added to",
            "action_removed": "removed from",
            "noun_country": "country",
            "noun_countries": "countries",
            "result_single": "{amount} {resource} {action} <b>{country}</b>.",
            "result_global": "{amount} {resource} {action} all countries.",
            "result_global_limited": "{amount} {resource} {action} {count} eligible {noun}.",
            "result_global_disabled": (
                "No eligible countries to adjust — <b>{resource}</b> is disabled everywhere."
            ),
            "country_expired": (
                "Country selection is no longer valid. Please reopen the admin panel."
            ),
            "notification_player": (
                "📢 <b>{country}</b>: {resource} {before} → {after} ({delta})."
            ),
        },
        "admin_modifiers": {
            "prompt_country": "Select a country to adjust modifiers:",
            "prompt_modifier": "Select a modifier for <b>{country}</b>:",
            "country_unavailable": "Country not available.",
            "modifier_unavailable": "Modifier not available.",
            "selection_invalid": "Modifier selection is no longer valid. Please try again.",
            "input_header_value": (
                "Set the value for <b>{modifier}</b> in <b>{country}</b> (current: {current})."
            ),
            "input_header_manual": "Type the modifier key to adjust for <b>{country}</b>.",
            "input_header_manual_default": "Enter the modifier key",
            "input_header_value_default": "Enter a value",
            "keyboard_empty": "No modifiers",
            "keyboard_manual_entry": "⌨️ Enter modifier key",
            "keyboard_back": "⬅️ Back",
            "error_value_between": "Please provide a value between {min} and {max}.",
            "error_value_min": "Please provide a value greater than or equal to {min}.",
            "error_value_max": "Please provide a value less than or equal to {max}.",
            "update_confirmation": (
                "Modifier <b>{modifier}</b> for <b>{country}</b> set to <b>{value}</b>."
            ),
        },
        "admin_extra_resources": {
            "prompt_country": "Select a country to manage extra resources:",
            "country_unavailable": "Country not available.",
            "country_missing": "Country not found.",
            "input_header": (
                "<b>{country}</b> – extra resources.\n"
                "Current extras: {extras}.\n"
                "Disabled resources: {disabled}.\n"
                "Active resources: {active}.\n\n"
                "Send updates as <code>resource amount</code> pairs separated by commas or new lines. "
                "You can also use <code>resource:amount</code>. Use zero or negative values to remove an entry."
            ),
            "input_header_default": "Enter resource updates.",
            "parse_missing": "Provide at least one resource and amount, e.g. <code>uranium 5</code>.",
            "parse_invalid_entry": (
                "Couldn't parse entry <code>{token}</code>. Use 'resource amount'."
            ),
            "parse_invalid_amount": (
                "Amounts must be integers. Example: <code>aluminium 3</code>."
            ),
            "country_expired": (
                "Country selection is no longer valid. Please reopen the admin panel."
            ),
            "country_removed": (
                "Country no longer exists. Returning to the admin panel."
            ),
            "update_success": (
                "Extra resources for <b>{country}</b> updated. Current extras: {extras}."
            ),
        },
        "admin_disabled_resources": {
            "prompt_country": "Select a country to manage disabled resources:",
            "country_unavailable": "Country not available.",
            "country_missing": "Country not found.",
            "input_header": (
                "<b>{country}</b> – disabled resources.\n"
                "Currently disabled: {disabled}.\n"
                "Active resources: {active}.\n\n"
                "Send resource names separated by commas or new lines to toggle their disabled state. "
                "Prefix with '-' to re-enable a resource or '+' to disable explicitly. Send 'clear' to remove all disabled entries."
            ),
            "input_header_default": "Enter resource names.",
            "parse_missing_name": "Please specify resource names to disable or enable.",
            "parse_missing_entries": (
                "Provide resource names separated by commas or use 'clear' to remove all."
            ),
            "country_expired": (
                "Country selection is no longer valid. Please reopen the admin panel."
            ),
            "country_removed": (
                "Country no longer exists. Returning to the admin panel."
            ),
            "update_success": (
                "Disabled resources for <b>{country}</b> updated: {disabled}."
            ),
            "inline_overview": (
                "<b>{country}</b> – disabled resources.\n"
                "Currently disabled: {disabled}.\n"
                "Active resources: {active}.\n\n"
                "Tap a resource to toggle its disabled state."
            ),
            "resource_unavailable": "Resource not available.",
        },
        "admin_tradable_resources": {
            "heading": "<b>Tradable resources</b>",
            "highlight_enabled": "<i>{label}</i> enabled for trading.",
            "highlight_disabled": "<i>{label}</i> disabled for trading.",
            "currently_enabled": "Currently enabled:",
            "empty_state": "No tradable resources are currently enabled.",
            "instruction": "Select a resource below to toggle its tradable status.",
            "no_resources": "No resources available",
            "resource_not_available": "Resource not available",
        },
        "admin_globals": {
            "overview_title": "<b>Global variables</b>",
            "highlight": "<i>{name}</i> set to {value}.",
            "empty_state": "No global variables defined.",
            "select_prompt": "Select a variable to update or add a new entry.",
            "variable_entry": "• <code>{name}</code>: {value}",
            "variable_button": "{name} ({value})",
            "empty_keyboard": "No variables yet",
            "add_button": "➕ Add variable",
            "back_button": "⬅️ Back",
            "set_value_button": "✏️ Set value",
            "delete_button": "🗑️ Delete",
            "enter_name": "Enter the name for the global variable.",
            "enter_value": "Enter the value for the global variable.",
            "set_value_existing": "Set the value for <b>{name}</b> (current: {value}).",
            "set_value_new": "Set the value for new variable <b>{name}</b>.",
            "value_updated": "Global variable <b>{name}</b> set to {value}.",
            "selection_expired": (
                "Global variable selection expired. Please reopen the admin menu."
            ),
            "variable_unavailable": "Variable not available",
            "unset": "unset",
            "boolean_true": "true",
            "boolean_false": "false",
        },
        "admin_password": {
            "enter_new": "Enter the new registration password.",
            "updated": "Registration password updated.",
            "expired": "Password update session expired. Please reopen the admin panel.",
        },
        "admin_rules": {
            "overview_title": "<b>Global rules</b>",
            "no_rules": "No rules configured.",
            "select_prompt": "Select a rule to toggle it or edit its modifiers.",
            "status_enabled": "Enabled",
            "status_disabled": "Disabled",
            "no_modifiers": "No modifiers configured.",
            "toggle_enable": "✅ Enable rule",
            "toggle_disable": "❌ Disable rule",
            "no_modifiers_available": "No modifiers available",
            "back_to_list": "⬅️ Rule list",
            "selection_invalid": "Rule selection is no longer valid. Please reopen the admin panel.",
            "selection_expired": "Rule selection expired",
            "rule_unavailable": "Rule not available",
            "rule_not_found": "Rule not found",
            "modifier_unavailable": "Modifier not available",
            "status_toggle_highlight": "<i>Rule is now {status}.</i>",
            "modifier_unset": "unset",
            "input_header_modifier": (
                "Enter a new value for <b>{modifier}</b> in <b>{rule}</b> (current: <code>{current}</code>)."
            ),
            "input_header_default": "Enter a value",
            "error_value_min": "Value must be at least {min}.",
            "error_value_max": "Value must be at most {max}.",
            "rule_missing_message": "Rule no longer exists. Please reopen the admin panel.",
            "rule_missing_highlight": "is no longer available",
            "modifier_update_confirmation": (
                "<b>{modifier}</b> for <b>{rule}</b> set to <code>{value}</code>."
            ),
            "modifier_update_highlight": "<i>{modifier} updated to <code>{value}</code>.</i>",
        },
        "admin_resource_caps": {
            "overview_heading": "<b>Resource caps</b>",
            "overview_empty": "No resource caps configured yet. Use the button below to add one.",
            "overview_current_heading": "Current caps:",
            "summary_line": "• <b>{label}</b>: {detail}",
            "summary_min": "min <code>{value}</code>",
            "summary_max": "max <code>{value}</code>",
            "summary_ratios_prefix": "ratios: ",
            "summary_ratio_item": "{base} × <code>{value}</code>",
            "summary_no_limits": "No limits configured",
            "detail_heading": "<b>{label}</b> cap configuration:",
            "detail_min_set": "• Minimum: <code>{value}</code>",
            "detail_min_unset": "• Minimum: <i>not set</i>",
            "detail_max_set": "• Maximum: <code>{value}</code>",
            "detail_max_unset": "• Maximum: <i>not set</i>",
            "detail_ratios_heading": "• Ratios:",
            "detail_ratio_item": "&nbsp;&nbsp;• {base} × <code>{value}</code>",
            "detail_ratios_empty": "• Ratios: <i>none</i>",
            "list_empty": "No resource caps",
            "list_add_button": "➕ Add cap",
            "detail_ratio_button": "{base} × {value}",
            "detail_add_ratio_button": "➕ Add ratio",
            "detail_remove_button": "🗑️ Remove cap",
            "button_set_min": "Set min",
            "button_clear_min": "Clear min",
            "button_set_max": "Set max",
            "button_clear_max": "Clear max",
            "button_set_ratio": "Set ratio",
            "button_remove_ratio": "Remove ratio",
            "ratio_heading": (
                "Adjust cap ratio for <b>{target}</b> based on <b>{base}</b>.\n"
                "Current value: <code>{value}</code>"
            ),
            "ratio_help": "Use the buttons below to update or remove this ratio.",
            "alerts.selection_expired": "Resource selection expired",
            "alerts.not_available": "Resource cap not available",
            "alerts.select_first": "Select a resource first",
            "alerts.already_removed": "Resource cap already removed",
            "alerts.minimum_not_set": "Minimum not set",
            "alerts.maximum_not_set": "Maximum not set",
            "alerts.ratio_not_available": "Ratio not available",
            "alerts.ratio_select_first": "Select a ratio first",
            "alerts.ratio_not_found": "Ratio not found",
            "alerts.selection_invalid": (
                "Resource selection is no longer valid. Please reopen the admin panel."
            ),
            "alerts.ratio_selection_invalid": (
                "Ratio selection is no longer valid. Please reopen the admin panel."
            ),
            "inputs.add_header": (
                "Enter the resource name to configure caps for:\n"
                "Use lowercase words separated by spaces or underscores."
            ),
            "inputs.set_min_header": "Enter a minimum value for <b>{label}</b>:",
            "inputs.set_max_header": "Enter a maximum value for <b>{label}</b>:",
            "inputs.ratio_add_header": (
                "Enter the base resource and ratio (e.g. <code>steel 1.5</code>):"
            ),
            "inputs.ratio_edit_header": (
                "Enter a new ratio for <b>{target}</b> per <b>{base}</b>:"
            ),
            "ratio.input_prompt": "Enter the ratio",
            "ratio.instructions": (
                "Please provide a base resource and ratio, e.g. <code>steel 1.5</code>."
            ),
            "ratio.base_required": "Please specify a valid base resource name.",
            "ratio.number_required": "Ratio must be a number, e.g. <code>1.25</code>.",
            "highlights.cap_removed": "<i>{label} cap removed.</i>",
            "highlights.minimum_cleared": "<i>Minimum removed.</i>",
            "highlights.maximum_cleared": "<i>Maximum removed.</i>",
            "highlights.minimum_set": "<i>Minimum set to <code>{value}</code>.</i>",
            "highlights.maximum_set": "<i>Maximum set to <code>{value}</code>.</i>",
            "highlights.ratio_removed": "<i>Ratio for {base} removed.</i>",
            "highlights.ratio_set": (
                "<i>Ratio for {base} set to <code>{value}</code>.</i>"
            ),
            "highlights.ratio_updated": (
                "<i>Ratio updated to <code>{value}</code>.</i>"
            ),
        },
        "errors": {
            "not_admin": "You are not an administrator.",
            "no_country_assignment": "You are not assigned to any country yet.",
        },
        "admin": {
            "next_move_executed": "Next move executed for all countries.",
        },
        "admin_create_country": {
            "keyboard_back_to_templates": "⬅️ Back to templates",
            "keyboard_admin_panel": "🏠 Admin",
            "prompt_name": (
                "✏️ <b>Custom country creation</b>\n\n"
                "Send the name for the new country as a text message."
            ),
            "prompt_flag": (
                "✏️ <b>Custom country creation</b>\n\n"
                "Name: <b>{name}</b>\n"
                "Send the flag emoji or text for this country."
            ),
            "prompt_name_in_use": (
                "✏️ <b>Custom country creation</b>\n\n"
                "The chosen name is already in use. Send a new name for the country."
            ),
            "message_non_text": "Please send text input for this step.",
            "message_empty_input": "Input cannot be empty. Please try again.",
            "message_name_exists": (
                "A country with that name already exists. Please choose another name."
            ),
            "message_name_set": (
                "Name set to <b>{name}</b>. Now send the flag emoji or text."
            ),
            "message_name_missing": (
                "Country name missing. Please provide the name first."
            ),
            "message_name_in_use": (
                "A country with that name already exists. Please provide a different name."
            ),
            "summary_created": (
                "✅ <b>Country created</b>\n\n"
                "Name: <b>{name}</b>\n"
                "Flag: {flag}"
            ),
            "message_country_created": (
                "Country <b>{name}</b> ({flag}) created with default resources and modifiers."
            ),
            "message_unexpected_step": (
                "Unexpected step. Please use the admin menu to start again."
            ),
            "awaiting_name": "Awaiting name input",
            "template_list_empty": "All templates created",
            "default_country_button": "🆕 Default country",
            "custom_country_button": "✏️ Custom country",
            "prompt_template_selection": (
                "Select a configured template to create a country or use the default setup:"
            ),
        },
    },
    "uk": {
        "welcome": {
            "intro": (
                "Кожен хоче керувати світом. Але чи можеш <b>ТИ</b> змінити життя мільярдів людей на краще?\n"
                "Вітаємо тебе у твоєму просторі вирішальних стратегій.\nВ цьому місці ти можеш аналізувати стан країни, купувати й продавати товари, укладати угоди, наносити незворотні удари своїми контрольними рішеннями та створити щось знаменне.\nПриймайте рішення спокійно й без імпульсів, адже дипломатія та помста - це ті речі, які подаються холодними.\nАле врахуйте, що загравшись ви можете отримати наслідки, які вже потім виправити буде неможливо"
            ),
            "registration_hint": (
                "Щоб розпочати, зареєструйтеся за допомогою "
                "<code>/password &lt;your_password&gt;</code>."
            ),
        },
        "registration": {
            "closed": "Реєстрація наразі закрита. Зверніться до адміністратора за допомогою.",
            "prompt": "Будь ласка, вкажіть реєстраційний пароль, наприклад /password <token>.",
            "incorrect_password": (
                "Неправильний реєстраційний пароль. Будь ласка, перевірте або зверніться до адміністратора."
            ),
            "already_registered": "Ви вже зареєстровані. Ми оновлюватимемо ваші дані для адміністраторів.",
            "success": "Реєстрацію завершено! Адміністратор незабаром призначить вам країну.",
        },
        "menu": {
            "my_country": "🏰 Моя країна",
            "trades": "🔁 Угоди",
            "admin_panel": "🛠️ Панель адміністратора",
            "language_settings": "🌐 Мова",
            "trade_hub_title": "🔁 Вітаю, Друже, у світі можливостей. Ти можеш домовлятися про усе, що підвладно твоїй уяві: купівля-продаж, передача територій, військових, ресурсів, обмін культурами і тим, що підкажуть розум та стратегія.\nТа не забудь вказати, чи варто нам зберегти цю домовленість в секреті",
        },
        "general": {
            "back": "⬅️ Назад",
            "cancel": "❌ Скасувати",
            "none": "Немає",
        },
        "admin_list_navigation": {
            "prev": "⬅️ Поперед.",
            "next": "Далі ➡️",
            "page_indicator": "{current}/{total}",
        },
        "admin_country_list": {
            "empty": "Немає доступних країн",
        },
        "admin_countries_table": {
            "title": "<b>Огляд країн</b>",
            "empty": "Наразі жодної країни не зареєстровано.",
            "unknown_country": "Невідомо",
            "extras_label": "Додаткові: {extras}",
            "disabled_label": "Вимкнені: {resources}",
        },
        "resources": {
            "money": "Гроші",
            "happiness": "Щастя",
            "factories": "Заводи",
            "military_factories": "Військові заводи",
            "shipyards": "Верфі",
            "divisions": "Дивізії",
            "ships": "Кораблі",
            "steel": "Сталь",
            "oil": "Нафта",
            "uranium": "Уран",
            "aluminium": "Алюміній",
            "copper": "Мідь",
        },
        "modifiers": {
            "income_multiplier": "\n💵 Множник доходу\n",
            "division_cap_multiplier": "🪖 Ліміт дивізій\n",
            "ship_cap_multiplier": "🚢 Ліміт кораблів\n",
            "factory_cost_multiplier": "🏭 Вартість заводів\n",
            "military_factory_cost_multiplier": "⚔️ Вартість військових заводів\n",
            "shipyard_cost_multiplier": "⚓️ Вартість верфей\n",
        },
        "language": {
            "feature_disabled": "🌐 Вибір мови наразі вимкнено.",
            "prompt": "🌐 Якою мовою будеш виголошувати свої ходи?",
            "updated": "✅ Мову змінено на {language_name}.",
            "current_suffix": " (поточна)",
            "registration_required": "Зареєструйтеся, перш ніж обирати мову.",
        },
        "validation": {
            "invalid_integer": "Будь ласка, вкажіть коректне ціле число.",
            "invalid_number": "Будь ласка, вкажіть коректне число.",
            "value_required": "Значення не може бути порожнім.",
            "invalid_trade_amount": "Будь ласка, вкажіть коректну цілу кількість.",
            "amount_positive": "Кількість має бути додатною.",
            "modifier_key_required": "Будь ласка, вкажіть ключ модифікатора.",
            "variable_name_required": "Будь ласка, вкажіть назву змінної.",
            "password_required": "Пароль не може бути порожнім.",
            "resource_entry_format": "Вкажіть записи у форматі 'uranium 5' або 'aluminium:3'.",
            "resource_list_format": "Перелічіть ресурси через кому (використовуйте префікс '-' щоб увімкнути).",
        },
        "admin_flow": {
            "input_instructions": "{header}\n\nНадішліть значення повідомленням.",
        },
        "guidance": {
            "use_menu_buttons": "Скористайтеся кнопками меню для взаємодії з ботом.",
        },
        "trade_flow": {
            "resource_added": "Додано {amount} {resource_label} до сторони {side}.",
        },
        "trade_draft": {
            "heading": "🤝 Чернетка угоди",
            "countries_line": "{origin_flag} <b>{origin}</b> ⇄ {target_flag} <b>{target}</b>",
            "unknown_country": "Невідомо",
        },
        "trade": {
            "send_trade": "📨 Надіслати угоду",
            "send_trade_disabled": "📨 Надіслати угоду ✖",
            "current_trades": "📃 Поточні угоди",
            "no_countries": "📭 Немає інших країн для торгівлі.",
            "no_trade": "Угод немає.",
            "cancelled": "❌ Створення угоди скасовано.",
            "incomplete": "Неповна інформація про угоду.",
            "not_in_country": "🚫 Ви не належите до жодної країни.",
            "add_side_one": "➕ Сторона 1",
            "add_side_two": "➕ Сторона 2",
            "retract_signature": "↩️ Відкликати підпис",
            "sign_trade": "✍️ Підписати угоду",
            "must_have_country": "Ви маєте належати до країни, щоб створювати угоди.",
            "select_country": "🤝 Оберіть країну для торгівлі:",
            "unable_to_start": "Не вдалося розпочати угоду. Спробуйте ще раз із меню угод.",
            "start_from_menu": "Спершу розпочніть угоду з меню угод.",
            "select_resource_side": "📦 Оберіть ресурс для сторони {side}:",
            "input_amount": "Вкажіть кількість",
            "trade_sent": "📨 Угоду №{trade_id} надіслано до {target}.",
            "no_active_trades": "📭 Немає активних угод для вашої країни.",
        },
        "trade_templates": {
            "section_header": "==== {flag} {country} ====",
            "sends_header": "➡️ {sends_label}:",
            "sends_label": "Надсилає",
            "resource_line": "{label}: {amount}",
            "nothing": "🚫 Нічого не пропонує",
        },
        "admin_globals": {
            "overview_title": "<b>Глобальні змінні</b>",
            "highlight": "<i>{name}</i> встановлено на {value}.",
            "empty_state": "Глобальні змінні не визначено.",
            "select_prompt": "Оберіть змінну для оновлення або додайте новий запис.",
            "variable_entry": "• <code>{name}</code>: {value}",
            "variable_button": "{name} ({value})",
            "empty_keyboard": "Змінних поки немає",
            "add_button": "➕ Додати змінну",
            "back_button": "⬅️ Назад",
            "set_value_button": "✏️ Встановити значення",
            "delete_button": "🗑️ Видалити",
            "enter_name": "Вкажіть назву глобальної змінної.",
            "enter_value": "Вкажіть значення глобальної змінної.",
            "set_value_existing": "Встановіть значення для <b>{name}</b> (поточне: {value}).",
            "set_value_new": "Встановіть значення для нової змінної <b>{name}</b>.",
            "value_updated": "Глобальну змінну <b>{name}</b> встановлено на {value}.",
            "selection_expired": (
                "Вибір глобальної змінної прострочено. Відкрийте меню адміністратора знову."
            ),
            "variable_unavailable": "Змінна недоступна",
            "unset": "не встановлено",
            "boolean_true": "так",
            "boolean_false": "ні",
        },
        "admin_password": {
            "enter_new": "Введіть новий реєстраційний пароль.",
            "updated": "Реєстраційний пароль оновлено.",
            "expired": "Сесію зміни пароля завершено. Відкрийте панель адміністратора знову.",
        },
        "trade_summary": {
            "title": "Угода №{trade_id}",
            "countries_line": "{from_flag} {from_country} ⇄ {to_flag} {to_country}",
            "signatures_label": "Підписи:",
            "no_players": "Немає гравців",
        },
        "country": {
            "resources_heading": "Ресурси",
            "disabled_resources_heading": "Вимкнені ресурси",
            "modifiers_heading": "Модифікатори",
            "global_variables_heading": "Глобальні змінні",
        },
        "country_view": {
            "buy_button": "{prefix}Купити {building} (-{cost})",
            "back_button": "⬅️ Назад",
            "main_menu_button": "🏠 Головне меню",
            "admin_button": "🏠 Адмін",
        },
        "country_purchase": {
            "unknown_option": "Невідомий варіант покупки",
            "not_assigned": "Вас не призначено до жодної країни.",
            "country_not_found": "Країну не знайдено.",
            "purchase_unavailable": "Придбання недоступне.",
            "insufficient_funds_alert": (
                "Недостатньо {money}, щоб купити {building}. Потрібно {cost}."
            ),
            "insufficient_funds_reply": (
                "❌ Недостатньо {money}, щоб придбати {building}. Потрібно {cost}."
            ),
            "country_missing_alert": "Країна недоступна.",
            "purchase_success_alert": "Придбано {building} за {cost}.",
            "purchase_success_reply": "✅ Придбано {building} за {cost}.",
            "unable_to_process": "Не вдалося опрацювати покупку.",
        },
        "admin_panel": {
            "create_country": "🆕 Створити країну",
            "remove_country": "🗑️ Видалити країну",
            "add_player": "👥 Додати гравця",
            "remove_player": "🚫 Видалити гравця",
            "give_resources": "🎁 Надати ресурси",
            "take_resources": "📉 Забрати ресурси",
            "extra_resources": "➕ Додаткові ресурси",
            "disable_resources": "🚫 Вимкнути ресурси",
            "tradable_resources": "💱 Торгові ресурси",
            "give_all": "🌍 Надати всім",
            "take_all": "🧮 Забрати у всіх",
            "countries_table": "📊 Таблиця країн",
            "check_country": "🔍 Перевірити країну",
            "country_modifiers": "🛠️ Модифікатори країни",
            "add_admin": "🛡️ Додати адміна",
            "announcement": "📢 Оголошення",
            "edit_texts": "📝 Редагувати тексти",
            "i18n_settings": "🌐 Налаштування мови",
            "global_variables": "🌐 Глобальні змінні",
            "next_move": "⏭️ Наступний хід",
            "resource_caps": "📏 Межі ресурсів",
            "global_rules": "⚖️ Глобальні правила",
            "change_password": "🔐 Змінити пароль",
            "heading": "🛠️ Панель адміністратора",
            "not_admin": "Ви не є адміністратором.",
            "template_not_found": "⚠️ Шаблон не знайдено.",
            "country_exists": "⚠️ Країна з таким шаблоном вже існує.",
            "country_created": "✅ Країну <b>{country}</b> створено.",
            "country_created_default": (
                "✅ Країну <b>{country}</b> створено з типовою конфігурацією."
            ),
            "country_unavailable": "⚠️ Обрана країна більше недоступна.",
            "country_removed": "🗑️ Країну <b>{country}</b> видалено.",
            "resource_adjustment_expired": "⏳ Сесію зміни ресурсів завершено.",
            "player_assigned": "Гравця <b>{player}</b> закріплено за <b>{country}</b>.",
            "player_unassigned": (
                "Гравця <b>{player}</b> відкріплено від <b>{country}</b>."
            ),
            "admin_removed": "Користувача <b>{user}</b> прибрано зі списку адмінів.",
        },
        "sysadmin_panel": {
            "announcement_no_roles_selected": "Не вибрано жодної ролі. Будь ласка, оберіть хоча б одну аудиторію.",
            "logs_unknown_action": "Невідома дія",
            "logs_actor": "Учасник: {actor}",
            "logs_country": "Країна: {country}",
            "logs_before": "До",
            "logs_after": "Після",
            "logs_metadata": "Метадані",
        },
        "sysadmin_roles": {
            "admin_label": "Роль адміна",
            "sysadmin_label": "Роль сисадміна",
            "overview": (
                "Оберіть роль для керування.\n\nАдміни: {admin_count}\nСисадміни: {sysadmin_count}"
            ),
            "role_heading": "Керування роллю {role}",
            "current_assignees": "Наразі призначено: {assignees}. Натискайте, щоб перемкнути.",
            "manual_entry": "✍️ Ввести ID",
            "manual_prompt": "Вкажіть ID користувача Telegram, щоб перемкнути доступ {role}.",
            "locked_role": "Призначення цієї ролі для цього користувача неможливо змінити.",
            "role_assigned": "Роль {role} призначено користувачу {user}.",
            "role_removed": "Роль {role} прибрано у користувача {user}.",
        },
        "sysadmin_panel": {
            "announcement_no_roles_selected": "Не вибрано жодної ролі. Будь ласка, оберіть хоча б одну аудиторію.",
            "logs_unknown_action": "Невідома дія",
            "logs_actor": "Учасник: {actor}",
            "logs_country": "Країна: {country}",
            "logs_before": "До",
            "logs_after": "Після",
            "logs_metadata": "Метадані",
        },
        "sysadmin_roles": {
            "admin_label": "Роль адміна",
            "sysadmin_label": "Роль сисадміна",
            "overview": (
                "Оберіть роль для керування.\n\nАдміни: {admin_count}\nСисадміни: {sysadmin_count}"
            ),
            "role_heading": "Керування роллю {role}",
            "current_assignees": "Наразі призначено: {assignees}. Натискайте, щоб перемкнути.",
            "manual_entry": "✍️ Ввести ID",
            "manual_prompt": "Вкажіть ID користувача Telegram, щоб перемкнути доступ {role}.",
            "locked_role": "Призначення цієї ролі для цього користувача неможливо змінити.",
            "role_assigned": "Роль {role} призначено користувачу {user}.",
            "role_removed": "Роль {role} прибрано у користувача {user}.",
        },
        "admin_remove_country": {
            "prompt": (
                "Оберіть країну для видалення (пов'язані з нею гравці та угоди також будуть видалені):"
            ),
            "empty_state": "Немає доступних країн",
            "confirmation": "🗑️ Країну <b>{country}</b> видалено.",
        },
        "edit_texts": {
            "heading": "📝 Редагувати тексти",
            "empty": "Немає доступних текстів для редагування.",
            "summary": "Категорія: <code>{category}</code>\nМова: <code>{language_label}</code>",
            "empty_category": "У цій категорії немає записів.",
            "selection_expired": "Вибір застарів.",
            "detail_heading": "Редагування тексту",
            "detail_context": "Контекст: <code>{context}</code>",
            "detail_key": "Ключ: <code>{key}</code>",
            "detail_current": "Поточне значення:",
            "detail_default": "Значення за замовчуванням:",
            "edit": "✏️ Редагувати",
            "remove_override": "🗑️ Прибрати перевизначення",
            "back": "⬅️ Назад",
            "prompt": "Надішліть нове значення для <b>{context}.{key}</b>:",
            "prompt_preview": "Поточне значення:\n<pre>{value}</pre>",
            "updated": "Оновлено <b>{context}.{key}</b>.\n\n<pre>{value}</pre>",
            "removed": "Перевизначення прибрано для <b>{context}.{key}</b>.\n\n<pre>{value}</pre>",
            "remove_failed": "Не вдалося прибрати перевизначення.",
            "no_override": "Немає перевизначення для видалення.",
            "prev_page": "⬅️ Поперед.",
            "next_page": "Далі ➡️",
        },
        "admin_tradable_resources": {
            "heading": "<b>Торгові ресурси</b>",
            "highlight_enabled": "<i>{label}</i> увімкнено для торгівлі.",
            "highlight_disabled": "<i>{label}</i> вимкнено для торгівлі.",
            "currently_enabled": "Зараз увімкнено:",
            "empty_state": "Наразі не увімкнено жодного торгового ресурсу.",
            "instruction": "Оберіть ресурс нижче, щоб перемкнути його торговий статус.",
            "no_resources": "Немає доступних ресурсів",
            "resource_not_available": "Ресурс недоступний",
        },
        "admin_resource_caps": {
            "overview_heading": "<b>Межі ресурсів</b>",
            "overview_empty": "Межі ресурсів ще не налаштовано. Скористайтеся кнопкою нижче, щоб додати.",
            "overview_current_heading": "Поточні межі:",
            "summary_line": "• <b>{label}</b>: {detail}",
            "summary_min": "мін <code>{value}</code>",
            "summary_max": "макс <code>{value}</code>",
            "summary_ratios_prefix": "співвідношення: ",
            "summary_ratio_item": "{base} × <code>{value}</code>",
            "summary_no_limits": "Обмеження не налаштовані",
            "detail_heading": "<b>Налаштування межі для {label}</b>:",
            "detail_min_set": "• Мінімум: <code>{value}</code>",
            "detail_min_unset": "• Мінімум: <i>не задано</i>",
            "detail_max_set": "• Максимум: <code>{value}</code>",
            "detail_max_unset": "• Максимум: <i>не задано</i>",
            "detail_ratios_heading": "• Співвідношення:",
            "detail_ratio_item": "&nbsp;&nbsp;• {base} × <code>{value}</code>",
            "detail_ratios_empty": "• Співвідношення: <i>немає</i>",
            "list_empty": "Межі ресурсів відсутні",
            "list_add_button": "➕ Додати межу",
            "detail_ratio_button": "{base} × {value}",
            "detail_add_ratio_button": "➕ Додати співвідн.",
            "detail_remove_button": "🗑️ Видалити межу",
            "button_set_min": "Встановити мін.",
            "button_clear_min": "Скинути мін.",
            "button_set_max": "Встановити макс.",
            "button_clear_max": "Скинути макс.",
            "button_set_ratio": "Встановити співвідн.",
            "button_remove_ratio": "Прибрати співвідн.",
            "ratio_heading": (
                "Змінити співвідношення межі для <b>{target}</b> на основі <b>{base}</b>.\n"
                "Поточне значення: <code>{value}</code>"
            ),
            "ratio_help": "Використайте кнопки нижче, щоб оновити або прибрати це співвідношення.",
            "alerts.selection_expired": "Вибір ресурсу застарів",
            "alerts.not_available": "Межа ресурсу недоступна",
            "alerts.select_first": "Спершу оберіть ресурс",
            "alerts.already_removed": "Межу ресурсу вже видалено",
            "alerts.minimum_not_set": "Мінімум не задано",
            "alerts.maximum_not_set": "Максимум не задано",
            "alerts.ratio_not_available": "Співвідношення недоступне",
            "alerts.ratio_select_first": "Спершу оберіть співвідношення",
            "alerts.ratio_not_found": "Співвідношення не знайдено",
            "alerts.selection_invalid": (
                "Вибір ресурсу більше не дійсний. Відкрийте панель адміністратора знову."
            ),
            "alerts.ratio_selection_invalid": (
                "Вибір співвідношення більше не дійсний. Відкрийте панель адміністратора знову."
            ),
            "inputs.add_header": (
                "Вкажіть назву ресурсу, щоб налаштувати межі:\n"
                "Використовуйте малі літери, слова розділяйте пробілами або підкресленням."
            ),
            "inputs.set_min_header": "Вкажіть мінімальне значення для <b>{label}</b>:",
            "inputs.set_max_header": "Вкажіть максимальне значення для <b>{label}</b>:",
            "inputs.ratio_add_header": (
                "Вкажіть базовий ресурс і співвідношення (наприклад, <code>steel 1.5</code>):"
            ),
            "inputs.ratio_edit_header": (
                "Вкажіть нове співвідношення для <b>{target}</b> на одиницю <b>{base}</b>:"
            ),
            "ratio.input_prompt": "Вкажіть співвідношення",
            "ratio.instructions": (
                "Будь ласка, вкажіть базовий ресурс і співвідношення, наприклад <code>steel 1.5</code>."
            ),
            "ratio.base_required": "Будь ласка, зазначте коректну назву базового ресурсу.",
            "ratio.number_required": "Співвідношення має бути числом, наприклад <code>1.25</code>.",
            "highlights.cap_removed": "<i>Межу для {label} видалено.</i>",
            "highlights.minimum_cleared": "<i>Мінімум скасовано.</i>",
            "highlights.maximum_cleared": "<i>Максимум скасовано.</i>",
            "highlights.minimum_set": "<i>Мінімум встановлено на <code>{value}</code>.</i>",
            "highlights.maximum_set": "<i>Максимум встановлено на <code>{value}</code>.</i>",
            "highlights.ratio_removed": "<i>Співвідношення з {base} видалено.</i>",
            "highlights.ratio_set": (
                "<i>Співвідношення з {base} встановлено на <code>{value}</code>.</i>"
            ),
            "highlights.ratio_updated": (
                "<i>Співвідношення оновлено до <code>{value}</code>.</i>"
            ),
        },
        "admin_resource_adjust": {
            "verb_give": "надати",
            "verb_take": "забрати",
            "prompt_country_single": (
                "Оберіть країну, щоб {verb} ресурси (додаткові можна змінювати лише для окремих країн):"
            ),
            "prompt_country": "Оберіть країну, щоб {verb} ресурси:",
            "prompt_resource_single": (
                "Оберіть ресурс (базовий або додатковий), щоб {verb} для <b>{country}</b>:"
            ),
            "prompt_resource_global": (
                "Оберіть базовий ресурс, щоб {verb} у відповідних країнах (вимкнені записи буде пропущено):"
            ),
            "prompt_input_single": (
                "Вкажіть кількість, щоб {verb} для <b>{country}</b> (<code>{resource}</code>)."
                " Додаткові ресурси керуються окремо для кожної країни."
            ),
            "prompt_input_global": (
                "Вкажіть кількість, щоб {verb} у відповідних країнах (<code>{resource}</code>)."
                " Вимкнені країни буде пропущено."
            ),
            "prompt_input_default": "Введіть кількість.",
            "prompt_value_default": "Введіть значення.",
            "country_unavailable": "Країна недоступна.",
            "country_missing": "Країну не знайдено.",
            "resource_unavailable": "Ресурс недоступний.",
            "global_base_only": (
                "Глобальні зміни доступні лише для базових ресурсів. Почніть спочатку та оберіть базовий ресурс."
            ),
            "nothing_to_change": "Немає чого змінювати.",
            "no_resources": "Немає ресурсів",
            "no_countries": "Немає зареєстрованих країн для зміни.",
            "action_added": "додано для",
            "action_removed": "забрано у",
            "noun_country": "відповідної країни",
            "noun_countries": "відповідних країн",
            "result_single": "{amount} {resource} {action} <b>{country}</b>.",
            "result_global": "{amount} {resource} {action} усіх країн.",
            "result_global_limited": "{amount} {resource} {action} {count} {noun}.",
            "result_global_disabled": (
                "Немає відповідних країн для зміни — <b>{resource}</b> вимкнено всюди."
            ),
            "country_expired": (
                "Вибір країни більше не дійсний. Відкрийте панель адміністратора знову."
            ),
            "notification_player": (
                "📢 Оновлено ресурси для <b>{country}</b>: {resource} {before} → {after} ({delta})."
            ),
        },
        "admin_check_country": {
            "prompt_select": "Оберіть країну для перегляду:",
            "country_unavailable": "Країна недоступна",
            "country_missing": "Країну не знайдено",
            "players_heading": "<b>Гравці</b>",
            "no_players": "Гравців не призначено.",
            "player_entry": "• {name}",
        },
        "admin_players": {
            "empty_list": "Немає відомих гравців",
            "manual_entry_button": "✍️ Ввести ID",
        },
        "admin_assign_player": {
            "select_country_prompt": "Оберіть країну, щоб призначити до неї гравця:",
            "assign_player_prompt": "Призначте гравця до <b>{country}</b>:",
            "manual_entry_header": "Вкажіть ID користувача Telegram для призначення до <b>{country}</b>.",
            "manual_entry_button": "✍️ Ввести ID",
            "back_button": "⬅️ Назад",
            "country_unavailable_alert": "Країна недоступна",
            "select_country_first_alert": "Спершу оберіть країну",
            "select_country_before_assign": "Спершу оберіть країну, щоб призначити гравця.",
            "invalid_player_alert": "Некоректний гравець",
            "already_assigned_alert": "Гравця вже призначено до цієї країни.",
        },
        "admin_remove_player": {
            "prompt": "Оберіть гравця, якого відкріпити від країни:",
            "errors.invalid_player": "Некоректний гравець",
            "back_button": "⬅️ Назад",
        },
        "admin_add_admin": {
            "prompt": "Керуйте доступом адмінів (🛡️ = адмін). Натисніть, щоб додати або прибрати права.",
            "manual_entry_header": "Вкажіть ID користувача Telegram, щоб перемкнути права адміністратора.",
            "manual_entry_button": "✍️ Ввести ID",
            "back_button": "⬅️ Назад",
            "invalid_player_alert": "Некоректний гравець",
            "already_admin_alert": "Вже адміністратор",
            "already_admin_reply": "Користувач уже є адміністратором.",
            "locked_admin_alert": "Цього адміністратора не можна прибрати.",
            "not_admin_alert": "Користувача немає у списку адміністраторів.",
        },
        "admin_i18n": {
            "heading": "🌐 Налаштування мови",
            "status_enabled": "Вибір мови наразі увімкнено.",
            "status_disabled": "Вибір мови наразі вимкнено.",
            "default_language": "Мова за замовчуванням: <b>{language_name}</b>.",
            "toggle_enable": "✅ Увімкнути вибір мови",
            "toggle_disable": "❌ Вимкнути вибір мови",
            "set_default": "🌐 Задати мову за замовчуванням",
            "choose_default": "Оберіть мову за замовчуванням:",
            "languages_missing": "Немає налаштованих мов.",
            "language_unavailable": "Мова недоступна.",
            "updated_enabled": "Вибір мови увімкнено.",
            "updated_disabled": "Вибір мови вимкнено.",
            "default_updated": "Мову за замовчуванням змінено на {language_name}.",
        },
        "admin_modifiers": {
            "prompt_country": "Оберіть країну для налаштування модифікаторів:",
            "prompt_modifier": "Оберіть модифікатор для <b>{country}</b>:",
            "country_unavailable": "Країна недоступна.",
            "modifier_unavailable": "Модифікатор недоступний.",
            "selection_invalid": "Вибір модифікатора більше не дійсний. Будь ласка, спробуйте ще раз.",
            "input_header_value": (
                "Задайте значення для <b>{modifier}</b> у <b>{country}</b> (поточне: {current})."
            ),
            "input_header_manual": "Введіть ключ модифікатора для налаштування <b>{country}</b>.",
            "input_header_manual_default": "Введіть ключ модифікатора",
            "input_header_value_default": "Введіть значення",
            "keyboard_empty": "Немає модифікаторів",
            "keyboard_manual_entry": "⌨️ Ввести ключ модифікатора",
            "keyboard_back": "⬅️ Назад",
            "error_value_between": "Вкажіть значення між {min} та {max}.",
            "error_value_min": "Вкажіть значення не менше {min}.",
            "error_value_max": "Вкажіть значення не більше {max}.",
            "update_confirmation": (
                "Модифікатор <b>{modifier}</b> для <b>{country}</b> встановлено на <b>{value}</b>."
            ),
        },
        "admin_extra_resources": {
            "prompt_country": "Оберіть країну для керування додатковими ресурсами:",
            "country_unavailable": "Країна недоступна.",
            "country_missing": "Країну не знайдено.",
            "input_header": (
                "<b>{country}</b> – додаткові ресурси.\n"
                "Поточні додаткові: {extras}.\n"
                "Вимкнені ресурси: {disabled}.\n"
                "Активні ресурси: {active}.\n\n"
                "Надішліть оновлення у вигляді пар <code>ресурс кількість</code>, розділених комами або новими рядками. "
                "Можна також використовувати <code>resource:amount</code>. Використовуйте нуль або від'ємні значення, щоб прибрати запис."
            ),
            "input_header_default": "Введіть оновлення ресурсів.",
            "parse_missing": "Надайте принаймні один ресурс і кількість, наприклад <code>uranium 5</code>.",
            "parse_invalid_entry": (
                "Не вдалося обробити запис <code>{token}</code>. Використовуйте 'resource amount'."
            ),
            "parse_invalid_amount": (
                "Кількість має бути цілим числом. Приклад: <code>aluminium 3</code>."
            ),
            "country_expired": (
                "Вибір країни більше не дійсний. Відкрийте панель адміністратора знову."
            ),
            "country_removed": (
                "Країни більше не існує. Повертаємось до панелі адміністратора."
            ),
            "update_success": (
                "Додаткові ресурси для <b>{country}</b> оновлено. Поточні додаткові: {extras}."
            ),
        },
        "admin_disabled_resources": {
            "prompt_country": "Оберіть країну для керування вимкненими ресурсами:",
            "country_unavailable": "Країна недоступна.",
            "country_missing": "Країну не знайдено.",
            "input_header": (
                "<b>{country}</b> – вимкнені ресурси.\n"
                "Наразі вимкнено: {disabled}.\n"
                "Активні ресурси: {active}.\n\n"
                "Надішліть назви ресурсів, розділені комами або новими рядками, щоб перемкнути їхній стан. "
                "Додавайте префікс '-' щоб знову увімкнути ресурс або '+' щоб явно вимкнути. Надішліть 'clear', щоб прибрати всі вимкнені записи."
            ),
            "input_header_default": "Введіть назви ресурсів.",
            "parse_missing_name": "Будь ласка, вкажіть назви ресурсів для вимкнення чи ввімкнення.",
            "parse_missing_entries": (
                "Надайте назви ресурсів, розділені комами, або використовуйте 'clear', щоб прибрати всі."
            ),
            "country_expired": (
                "Вибір країни більше не дійсний. Відкрийте панель адміністратора знову."
            ),
            "country_removed": (
                "Країни більше не існує. Повертаємось до панелі адміністратора."
            ),
            "update_success": (
                "Вимкнені ресурси для <b>{country}</b> оновлено: {disabled}."
            ),
            "inline_overview": (
                "<b>{country}</b> – вимкнені ресурси.\n"
                "Наразі вимкнено: {disabled}.\n"
                "Активні ресурси: {active}.\n\n"
                "Натисніть на ресурс, щоб перемкнути його стан."
            ),
            "resource_unavailable": "Ресурс недоступний.",
        },
        "admin_rules": {
            "overview_title": "<b>Глобальні правила</b>",
            "no_rules": "Правила ще не налаштовані.",
            "select_prompt": "Оберіть правило, щоб увімкнути/вимкнути його або змінити модифікатори.",
            "status_enabled": "Увімкнено",
            "status_disabled": "Вимкнено",
            "no_modifiers": "Модифікатори не налаштовано.",
            "toggle_enable": "✅ Увімкнути правило",
            "toggle_disable": "❌ Вимкнути правило",
            "no_modifiers_available": "Немає доступних модифікаторів",
            "back_to_list": "⬅️ Список правил",
            "selection_invalid": "Вибір правила більше не дійсний. Відкрийте панель адміністратора знову.",
            "selection_expired": "Вибір правила застарів",
            "rule_unavailable": "Правило недоступне",
            "rule_not_found": "Правило не знайдено",
            "modifier_unavailable": "Модифікатор недоступний",
            "status_toggle_highlight": "<i>Правило тепер {status}.</i>",
            "modifier_unset": "не задано",
            "input_header_modifier": (
                "Вкажіть нове значення для <b>{modifier}</b> у <b>{rule}</b> (поточне: <code>{current}</code>)."
            ),
            "input_header_default": "Вкажіть значення",
            "error_value_min": "Значення має бути не менше {min}.",
            "error_value_max": "Значення має бути не більше {max}.",
            "rule_missing_message": "Правила більше не існує. Відкрийте панель адміністратора знову.",
            "rule_missing_highlight": "більше недоступне",
            "modifier_update_confirmation": (
                "<b>{modifier}</b> для <b>{rule}</b> встановлено на <code>{value}</code>."
            ),
            "modifier_update_highlight": "<i>{modifier} оновлено до <code>{value}</code>.</i>",
        },
        "errors": {
            "not_admin": "Ви не є адміністратором.",
            "no_country_assignment": "Вас ще не призначено до жодної країни.",
        },
        "admin": {
            "next_move_executed": "Наступний хід виконано для всіх країн.",
        },
        "admin_create_country": {
            "keyboard_back_to_templates": "⬅️ Назад до шаблонів",
            "keyboard_admin_panel": "🏠 Адмін",
            "prompt_name": (
                "✏️ <b>Створення власної країни</b>\n\n"
                "Надішліть назву нової країни текстовим повідомленням."
            ),
            "prompt_flag": (
                "✏️ <b>Створення власної країни</b>\n\n"
                "Назва: <b>{name}</b>\n"
                "Надішліть емодзі прапора або текст для цієї країни."
            ),
            "prompt_name_in_use": (
                "✏️ <b>Створення власної країни</b>\n\n"
                "Обрану назву вже використано. Надішліть іншу назву для країни."
            ),
            "message_non_text": "Будь ласка, надішліть текст для цього кроку.",
            "message_empty_input": "Поле не може бути порожнім. Спробуйте ще раз.",
            "message_name_exists": (
                "Країна з такою назвою вже існує. Будь ласка, оберіть іншу назву."
            ),
            "message_name_set": (
                "Назву встановлено на <b>{name}</b>. Тепер надішліть емодзі прапора або текст."
            ),
            "message_name_missing": (
                "Назву країни не вказано. Спочатку, будь ласка, надайте назву."
            ),
            "message_name_in_use": (
                "Країна з такою назвою вже існує. Будь ласка, надайте іншу назву."
            ),
            "summary_created": (
                "✅ <b>Країну створено</b>\n\n"
                "Назва: <b>{name}</b>\n"
                "Прапор: {flag}"
            ),
            "message_country_created": (
                "Країну <b>{name}</b> ({flag}) створено з типовими ресурсами та модифікаторами."
            ),
            "message_unexpected_step": (
                "Неочікуваний крок. Скористайтеся меню адміністратора, щоб почати знову."
            ),
            "awaiting_name": "Очікуємо на введення назви",
            "template_list_empty": "Усі шаблони вже створено",
            "default_country_button": "🆕 Типова країна",
            "custom_country_button": "✏️ Власна країна",
            "prompt_template_selection": (
                "Оберіть налаштований шаблон для створення країни або скористайтеся типовою конфігурацією:"
            ),
        },
    },
}


def list_editable_locale_categories(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Optional[Mapping[str, Mapping[str, str]]] = None,
) -> List[str]:
    categories = set()
    if isinstance(translations, Mapping):
        categories.update(translations.keys())
    if isinstance(overrides, Mapping):
        categories.update(overrides.keys())
    return sorted(categories)


def list_editable_locale_keys(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Optional[Mapping[str, Mapping[str, str]]],
    category: str,
) -> List[str]:
    keys = set()
    if isinstance(translations, Mapping):
        entries = translations.get(category, {})
        if isinstance(entries, Mapping):
            keys.update(entries.keys())
    if isinstance(overrides, Mapping):
        entries = overrides.get(category, {})
        if isinstance(entries, Mapping):
            keys.update(entries.keys())
    return sorted(keys)


class I18nManager:
    """Translation management tied to the bot configuration."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self._translations = {
            code.lower(): contexts for code, contexts in _TRANSLATIONS.items()
        }

    def available_translations(self) -> Mapping[str, Mapping[str, str]]:
        """Return the available translation table."""

        return self._translations

    def resolve_language(self, preferred: Optional[str]) -> str:
        """Resolve the language code to use for a user."""

        default_language = (self.config.default_language or "en").strip().lower() or "en"
        if not self.config.enable_i18n:
            return "en" if "en" in self._translations else default_language

        candidates = []
        if preferred:
            code = preferred.strip().lower()
            if code:
                candidates.append(code)
        if default_language not in candidates:
            candidates.append(default_language)
        if "en" not in candidates:
            candidates.append("en")

        for code in candidates:
            if code in self._translations:
                return code
        return "en"

    def translate(
        self,
        context: str,
        key: str,
        *,
        language: Optional[str] = None,
        overrides: Optional[Mapping[str, Mapping[str, Mapping[str, str]]]] = None,
        default: Optional[str] = None,
        **kwargs: Any,
    ) -> str:
        """Translate *key* within *context* for *language*.

        Fallback order is user language -> config default -> English -> provided default -> key.
        """

        candidates = []
        resolved = self.resolve_language(language)
        if resolved:
            candidates.append(resolved)
        default_language = self.resolve_language(self.config.default_language)
        if default_language not in candidates:
            candidates.append(default_language)
        if "en" not in candidates:
            candidates.append("en")

        for code in candidates:
            if overrides:
                language_overrides = overrides.get(code)
                if isinstance(language_overrides, Mapping):
                    context_overrides = language_overrides.get(context)
                    if isinstance(context_overrides, Mapping):
                        override_value = context_overrides.get(key)
                        if isinstance(override_value, str):
                            try:
                                return override_value.format(**kwargs)
                            except (KeyError, IndexError, ValueError):  # pragma: no cover - defensive
                                return override_value
            contexts = self._translations.get(code)
            if not contexts:
                continue
            messages = contexts.get(context)
            if not messages:
                continue
            message = messages.get(key)
            if not message:
                continue
            try:
                return message.format(**kwargs)
            except (KeyError, IndexError):  # pragma: no cover - defensive
                return message

        if default is not None:
            try:
                return default.format(**kwargs)
            except (KeyError, IndexError, ValueError):  # pragma: no cover - defensive
                return default
        return key

    def get_translator(self, preferred: Optional[str] = None) -> Translator:
        """Return a callable translating into the resolved language."""

        language = self.resolve_language(preferred)

        def _translator(context: str, key: str, **kwargs: Any) -> str:
            return self.translate(context, key, language=language, **kwargs)

        return _translator


__all__ = ["I18nManager", "Translator"]
