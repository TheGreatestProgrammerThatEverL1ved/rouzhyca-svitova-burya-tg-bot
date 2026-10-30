import ast
import html
import json
import re
import string
from collections import defaultdict
from pathlib import Path

from bot.config import BotConfig
from bot.domain.campaign_modifiers import SUPPORTED_MODIFIER_KEYS
from bot.i18n import I18nManager


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = PROJECT_ROOT / "bot" / "locales"
PRODUCTION_PATHS = (
    PROJECT_ROOT / "bot" / "main.py",
    PROJECT_ROOT / "bot" / "keyboards.py",
    PROJECT_ROOT / "bot" / "presentation.py",
    PROJECT_ROOT / "bot" / "player_presentation.py",
    PROJECT_ROOT / "bot" / "modifier_presentation.py",
    PROJECT_ROOT / "bot" / "utils.py",
    *sorted((PROJECT_ROOT / "bot" / "telegram").glob("*.py")),
)

TRANSLATOR_CALL_NAMES = {
    "_resolve",
    "_translate",
    "admin_translate",
    "label",
    "panel_translate",
    "player_translator",
    "translate",
    "translate_user",
    "translator",
}
FIXED_WRAPPER_CONTEXTS = {
    "admin_campaign_effects.py": "campaign_effects",
    "admin_campaign_modifiers.py": "campaign_modifiers",
    "admin_triggers.py": "triggers",
    "admin_spirits.py": "spirits",
}
IGNORED_DYNAMIC_WRAPPERS = {
    ("bot/player_presentation.py", "tr"),
    ("bot/keyboards.py", "_resolve_text"),
    ("bot/presentation.py", "label"),
    ("bot/presentation.py", "translate"),
    ("bot/telegram/admin_campaign_effects.py", "_tr"),
    ("bot/telegram/admin_campaign_modifiers.py", "_tr"),
    ("bot/telegram/admin_triggers.py", "_tr"),
    ("bot/telegram/admin_spirits.py", "_tr"),
    ("bot/telegram/admin_countries.py", "_translate"),
    ("bot/telegram/common.py", "translate"),
    ("bot/telegram/trades.py", "_resolve"),
}

# These call sites choose from a finite runtime key set. Keeping the inventory
# explicit gives dynamic calls the same missing-key protection as literal calls.
HELP_TOPIC_KEYS = {
    'approvals',
    'bilingual',
    'bindings',
    'bounds',
    'branch_effects',
    'bulk',
    'bulk_conditions',
    'bulk_review',
    'campaign',
    'campaign_changes',
    'conditions',
    'deal_pools',
    'deals',
    'decision_changes',
    'decisions',
    'delay',
    'exact',
    'global_changes',
    'global_conditions',
    'global_typed',
    'modifier',
    'modifiers',
    'multiplier',
    'name',
    'options',
    'pools',
    'ratios',
    'resource_adjust_exempt',
    'resource_adjust_single',
    'schedule_end',
    'schedule_every',
    'schedule_start',
    'scope',
    'source',
    'source_counters',
    'source_gain',
    'source_tick',
    'source_war',
    'spirit_references',
    'spirit_state',
    'spirits',
    'target_mode',
    'targets',
    'trade',
    'trade_effect',
    'trade_history',
    'tree_history',
    'tree_or',
    'trees',
    'trigger_example',
    'triggers',
    'typed',
    'wars',
    'wt_rules',
}

DYNAMIC_KEYS_BY_SLOT = {
    ("bot/keyboards.py", "sysadmin_panel_keyboard", "sysadmin_panel"): {
        "group_access", "group_communication", "group_database", "group_diagnostics"},
    ("bot/telegram/sysadmin_router.py", "handle_sysadmin_actions", "sysadmin_panel"): {
        "group_access", "group_communication", "group_database", "group_diagnostics"},
    ("bot/telegram/country_hub.py", "_render", "admin_panel"): {
        "check_country", "add_player", "national_goal", "country_description",
        "country_modifiers", "resource_caps", "extra_resources", "disable_resources"},
    ("bot/telegram/target_role_editor.py", "_tr", "target_roles"): {
        "edit", "preview", "heading", "draft", "prompt", "apply", "cancel", "back", "help", "page",
        "help_text", "stale", "invalid", "empty", "invalid_preview",
    },
    ("bot/telegram/target_presentation.py", "bound_preview", "effect_editor"): {
        "add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt", "set_country_flag", "true", "false",
    },
    ("bot/telegram/trigger_source_editor.py", "_tr", "trigger_source_editor"): {
        "non_player_country", "timing_matches", "activation_offset_prompt", "invalid_activation_offset",
        'accumulation', 'activation', 'active', 'active_no', 'active_yes',
        'admin_extra_resource', 'admin_resource', 'aggregate', 'anchor', 'apply',
        'back', 'building_purchase', 'campaign', 'cancel', 'cap_exempt',
        'choose', 'completed_trade', 'completed_trade_count', 'conditions_note', 'construction_count',
        'counterparty', 'country', 'deal_purchase', 'decision_used', 'done',
        'draft_only', 'each_move', 'each_threshold', 'factories', 'first_move',
        'heading', 'help', 'help_text', 'interval_moves', 'invalid',
        'invalid_number', 'kind', 'long_war_penalty', 'matching_wars', 'military_factories',
        'minimum_moves', 'move', 'multi_hint', 'no', 'number_prompt',
        'omit', 'omitted', 'once', 'once_per_war', 'open',
        'opening_move', 'peace', 'pool', 'positive_applied_per_move', 'positive_requested_per_move',
        'preview', 'preview_heading', 'prior_progress', 'production', 'prospective',
        'prospective_cursor', 'receipts', 'references_missing', 'references_ok', 'regular',
        'repeat', 'resolution', 'resource', 'resource_gain', 'rule_completed_trade_count',
        'rule_construction_count', 'rule_opening_move', 'rule_resource_gain', 'rule_spirit_changed', 'rule_spirit_tick',
        'rule_war_duration', 'rule_war_ended', 'rule_war_started', 'rule_world_war_changed', 'rule_world_war_war_active',
        'rule_wt_threshold_fired', 'scheduled_effect', 'shipyards', 'silent', 'snapshot',
        'source_kinds', 'spirit_changed', 'spirit_id', 'spirit_state', 'spirit_tick',
        'stale', 'standard', 'threshold', 'to', 'trigger_occurrence',
        'types', 'war_duration', 'war_ended', 'war_started', 'with',
        'world_off', 'world_on', 'world_war_changed', 'world_war_war_active', 'wt_consumed',
        'wt_threshold', 'wt_threshold_fired', 'yes',
    },
    ("bot/telegram/effect_editor.py", "_tr", "effect_editor"): {
        'open', 'heading', 'add', 'inspect', 'resume', 'discard_form',
        'apply', 'back', 'cancel', 'help', 'choose', 'operation',
        'save_operation', 'edit', 'up', 'down', 'remove', 'add_resource',
        'set_resource', 'add_cap_exempt', 'set_cap_exempt', 'add_global', 'set_country_flag', 'activate_spirit',
        'deactivate_spirit', 'target', 'resource', 'value', 'name', 'flag',
        'spirit_id', 'clamp_at_zero', 'default', 'acting', 'binding', 'can_trade',
        'true', 'false', 'value_prompt', 'binding_prompt', 'stale', 'invalid',
        'label', 'omit_conditions', 'help_text', 'clamp_true', 'clamp_false', 'unfinished',
    },
    ("bot/telegram/option_editor.py", "controls", "effect_editor"): {"up", "down", "label", "open", "omit_conditions"},
    ("bot/telegram/condition_editor.py", "_tr", "condition_editor"): {
        'open', 'heading', 'draft', 'root', 'add', 'edit',
        'wrap', 'remove', 'inspect', 'advanced', 'help', 'back',
        'apply', 'cancel', 'apply_predicate', 'predicate', 'choose', 'acting',
        'binding', 'enter', 'omit', 'advanced_prompt', 'value_prompt', 'stale',
        'invalid', 'help_text', 'all', 'any', 'not', 'compare',
        'war', 'war_duration', 'spirit', 'decision', 'completed_trade_count', 'left',
        'right', 'op', 'country', 'with', 'moves', 'id',
        'state', 'test', 'number', 'definition_id', 'value', 'move',
        'type', 'counterparty', 'global', 'resource', 'name', 'current',
        'source', 'since_source', 'active', 'inactive', 'used', 'not_used',
        'count', 'total_count', 'used_in_move', 'trade_standard', 'trade_silent', 'trade_peace', 'resume_predicate', 'discard_predicate',
    },
    ("bot/modifier_presentation.py", "tr", "modifier_breakdown"): {
        "heading", "note", "base", "base_alias", "base_canonical", "campaign", "spirit",
        "active", "disabled", "wrong_target", "conditions", "invalid", "core_duplicate",
        "product", "production", "happiness_note", "unavailable",
    },
    ("bot/telegram/admin_help.py", "topic_text", "admin_help_topics"): HELP_TOPIC_KEYS,
    ("bot/telegram/admin_help.py", "body", "admin_help"): {
        "control_decisions", "branch_choices", "decision_approvals", "target_slots",
        "campaign_effects", "campaign_modifiers", "resource_caps", "resource_pools",
        "resource_adjust_bulk", "trade_access", "condition_syntax", "global_condition_syntax",
        "phase2_conditions", "phase2_exact", "completed_trade_conditions",
        "deals", "triggers", "spirits", "wt_rules", "wars",
        "resource_adjust_single", "resource_adjust_exempt",
    },
    **{("bot/telegram/admin_help.py", function, "admin_help_topics"):
       {"title_" + key for key in HELP_TOPIC_KEYS}
       for function in ("_render", "render_admin_help", "handle_field_help")},
    ("bot/telegram/admin_help.py", "validation_text", "admin_validation"): {
        'bilingual',
        'binding',
        'changes',
        'conditions',
        'definition',
        'effects',
        'exact',
        'name',
        'positive',
        'source',
        'source_reference',
        'stale',
    },
    ("bot/telegram/admin_countries.py", "_render_resource_preview", "admin_resource_adjust"): {
        "skip_disabled", "skip_condition_zero",
    },
    ("bot/telegram/world_overview.py", "text", "world_overview"): {
        "heading", "tension", "war_on", "war_off", "independent", "pricing",
        "pricing_explanation", "thresholds", "preview", "empty", "threshold",
        "receipt", "no_once", "upcoming", "reached_unfired", "once", "threshold_pricing",
    },
    ("bot/telegram/private_wt_notifications.py", "text", "private_resolution"): {
        "heading", "context", "generic", "applied", "adjusted", "reference", "part",
    },
    ("bot/telegram/private_wt_notifications.py", "resolution_notification_pages", "private_wt"): {
        "pool_regular", "pool_cap_exempt", "pool_aggregate",
    },
    ("bot/telegram/private_wt_notifications.py", "text", "private_trigger"): {
        "heading", "context", "generic", "spirit", "timing_direct", "timing_delayed",
        "timing_recurring", "applied", "adjusted", "reference", "part",
    },
    ("bot/telegram/private_wt_notifications.py", "trigger_notification_pages", "private_wt"): {
        "pool_regular", "pool_cap_exempt", "pool_aggregate",
    },
    ("bot/telegram/private_wt_notifications.py", "text", "private_production"): {
        "heading", "context", "applied", "row", "adjusted", "reference", "part",
    },
    ("bot/telegram/private_wt_notifications.py", "text", "private_wt"): {
        "heading", "context", "manual", "automatic", "applied", "adjusted",
        "pricing", "pricing_modifiers", "world_war", "reference", "part",
    },
    ("bot/telegram/private_wt_notifications.py", "notification_pages", "private_wt"): {
        "pool_regular", "pool_cap_exempt", "pool_aggregate",
    },
    ("bot/presentation.py", "message", "country"): {
        "limits_infrastructure", "limits_heading", "limits_balance", "limits_regular", "limits_pools",
        "limits_disabled", "limits_min", "limits_max", "limits_override",
        "limits_country", "limits_global", "limits_ratio", "limits_projected",
        "limits_range", "limits_unbounded", "limits_regular_headroom", "limits_headroom",
        "limits_above", "limits_below", "limits_ordering", "limits_admin",
        "limits_dynamic",
    },
    ("bot/telegram/trades.py", "terminate_peace_offer", "trade_notifications"): {
        "rejected", "withdrawn",
    },
    ("bot/telegram/trades.py", "terminate_peace_offer", "trade_errors"): {
        "trade_missing", "trade_expired", "missing_country", "peace_action_not_authorized", "not_peace", "draft_invalid",
    },
    ("bot/telegram/decision_notifications.py", "notification_html", "control_decisions"): {
        "failure_local_requirements", "failure_hidden_requirements", "failure_nonfinancial_payment",
        "failure_disabled", "failure_exhausted", "failure_unavailable", "failure_configuration",
        "failure_scheduling",
    },
    ("bot/telegram/resolutions.py", "show_inbox", "resolution"): {
        "choice", "country_approval", "admin_approval", "action_available", "action_later",
    },
    ("bot/player_presentation.py", "spirit_status_label", "country_view"): {
        "spirit_active", "spirit_inactive",
    },
    ("bot/telegram/sysadmin_test_mode.py", "active_mode_text", "database_modes"): {
        "normal", "testing", "showcase",
    },
    ("bot/telegram/sysadmin_test_mode.py", "show_test_mode", "database_modes"): {
        "switch_normal", "switch_testing", "switch_showcase",
    },
    **{("bot/telegram/sysadmin_test_mode.py", "_sandbox_text", section): {
        "status_on", "status_off", "guidance", "reset", "confirm_reset", "reset_done",
    } for section in ("test_mode", "showcase_mode")},
    ("bot/telegram/resolution_notifications.py", "notification_html", "resolution"): {
        "action_choice", "action_country_approval", "action_admin_approval",
    },
    ("bot/player_presentation.py", "player_condition_text", "trade_summary"): {"type_standard", "type_peace"},
    ("bot/telegram/sysadmin_test_mode.py", "handle_test_mode", "test_mode"): {
        "confirm_testing", "confirm_normal",
    },
    ("bot/keyboards.py", "admin_panel_keyboard", "admin_panel"): {
        "group_countries", "group_economy", "group_mechanics", "group_world", "group_communication",
    },
    ("bot/keyboards.py", "admin_group_keyboard", "admin_panel"): {
        "country_hub", "create_country", "remove_country", "add_player", "remove_player", "countries_table",
        "check_country", "national_goal", "country_description", "give_resources", "take_resources",
        "give_all", "take_all", "extra_resources", "disable_resources", "country_modifiers", "resource_caps",
        "country_deals", "tradable_resources", "trade_access", "control_decisions", "spirits", "triggers",
        "campaign_effects", "campaign_modifiers", "wars", "global_variables", "wt_rules", "announcement", "edit_texts",
    },
    ("bot/telegram/admin_router.py", "handle_admin_actions", "admin_panel"): {
        "group_countries", "group_economy", "group_mechanics", "group_world", "group_communication",
    },
    ("bot/telegram/admin_country_caps.py", "_tr", "admin_resource_caps"): {
        "country_prompt", "country_heading", "country_defaults", "country_overrides",
        "country_global", "country_effective", "list_empty", "list_add_button",
        "button_set_min", "button_set_max", "button_clear_min", "button_clear_max",
        "detail_remove_button", "alerts.selection_expired", "inputs.add_header",
        "inputs.set_min_header", "inputs.set_max_header", "country_updated",
        "country_invalid_bounds", "country_save_failed", "inputs.invalid_resource_name",
    },
    ("bot/telegram/admin_wt_rules.py", "handle_admin_wt_rules", "wt_rules"): {
        "active", "inactive", "political_25", "political_75", "political_100",
    },
    ("bot/telegram/country.py", "_process_country_deal_purchase", "country_deals"): {
        "deal_stale", "bundle_capped",
    },
    ("bot/telegram/admin_spirits.py", "_reference_text", "spirits"): {
        "reference_trigger_definition", "reference_trigger_occurrence",
        "reference_resolution", "reference_scheduled_effect",
        "reference_campaign_modifier",
    },
    ("bot/telegram/admin_spirits.py", "_button", "spirits"): {
        "choose_country_button", "all_countries_button", "help", "new",
        "edit_name", "edit_description", "append_description", "view_description",
        "view_reference", "edit_modifiers", "save", "activate",
        "deactivate", "delete", "confirm_delete", "back_to_editor",
    },
    ("bot/telegram/admin_spirits.py", "_prompt", "spirits"): {
        "prompt_name", "prompt_description", "prompt_append", "prompt_modifier",
    },
    ("bot/telegram/admin_spirits.py", "field_label", "spirits"): {
        "name", "description", "modifiers", "manual_action",
    },
    ("bot/telegram/admin_spirits.py", "handle_admin_spirits", "spirits"): {
        "created", "updated", "unchanged", "stale_revision", "referenced",
        "id_reserved", "not_found", "unauthorized",
    },
    ("bot/telegram/admin_triggers.py", "_selector", "triggers"): {
        "select_source_country", "select_source_decision", "select_stage_country",
    },
    ("bot/telegram/admin_triggers.py", "_prompt", "triggers"): {
        "prompt_name", "prompt_delay", "prompt_source", "prompt_conditions", "prompt_effects",
        "prompt_title", "prompt_description", "prompt_option_label",
        "prompt_option_effects", "prompt_bound_value",
    },
    ("bot/telegram/admin_triggers.py", "handle_admin_triggers", "triggers"): {
        "initialize_initialized", "initialize_already_initialized",
        "initialize_stale", "initialize_unauthorized",
    },
    ("bot/telegram/admin_primitives.py", "_label", "admin_primitives"): {
        "acting", "target_binding", "move_current", "move_source",
        "move_since_source", "and", "or", "not", "at_war", "with",
        "uses", "used_in", "used", "not_used", "set", "add",
        "spirit", "spirit_active", "spirit_inactive",
        "activate_spirit", "deactivate_spirit",
    },
    ("bot/telegram/trades.py", "set_trade_signature", "trade_errors"): {
        "not_part_of_trade", "missing_country", "stale_electorate",
    },
    ("bot/keyboards.py", "status_icon", "control_decisions"): {
        "status_available",
        "status_selected",
        "status_unavailable",
    },
    ("bot/keyboards.py", "_sysadmin_action_keyboard", "sysadmin_panel"): {
        "password_required_status_off",
        "password_required_status_on",
    },
    ("bot/presentation.py", "modifier_label", "modifiers"): set(
        SUPPORTED_MODIFIER_KEYS
    ),
    ("bot/presentation.py", "modifier_label", "modifier_emojis"): set(
        SUPPORTED_MODIFIER_KEYS
    ),
    (
        "bot/telegram/admin_countries.py",
        "_admin_resource_adjust",
        "admin_resource_adjust",
    ): {"verb_give", "verb_take"},
    (
        "bot/telegram/admin_deals.py",
        "_show_deal_list",
        "admin_deals",
    ): {"select_prompt_delete", "select_prompt_edit"},
    (
        "bot/telegram/admin_decisions.py",
        "_render_control_decision_change_options",
        "control_decisions",
    ): {"changes_select_country_prompt"},
    (
        "bot/telegram/admin_economy.py",
        "_format_global_variable_value",
        "admin_globals",
    ): {"boolean_false", "boolean_true"},
    (
        "bot/telegram/admin_economy.py",
        "_admin_resource_caps",
        "admin_resource_caps",
    ): {"inputs.set_max_header", "inputs.set_min_header"},
    (
        "bot/telegram/admin_settings.py",
        "_tradable_resources_overview",
        "admin_tradable_resources",
    ): {"highlight_disabled", "highlight_enabled"},
    (
        "bot/telegram/announcements.py",
        "_sysadmin_announcement_role_label",
        "sysadmin_panel",
    ): {
        "announcement_role_admins",
        "announcement_role_players",
        "announcement_role_sysadmins",
    },
    (
        "bot/telegram/common.py",
        "_control_decision_player_status_icon",
        "control_decisions",
    ): {"status_available", "status_selected", "status_unavailable"},
    ("bot/telegram/common.py", "_building_label_parts", "buildings"): {
        "factory",
        "military_factory",
        "shipyard",
    },
    (
        "bot/telegram/decisions.py",
        "show_country_decisions",
        "control_decisions",
    ): {
        "unavailable_reason_conditions",
        "unavailable_reason_disabled",
        "unavailable_reason_resources",
        "unavailable_reason_used",
        "configuration_not_met",
    },
    ("bot/telegram/registration.py", "password", "registration"): {
        "already_registered",
        "success",
    },
    (
        "bot/telegram/sysadmin_logs.py",
        "_format_audit_log_lines",
        "sysadmin_panel",
    ): {"logs_after", "logs_before", "logs_metadata"},
    (
        "bot/telegram/sysadmin_logs.py",
        "_send_application_logs",
        "sysadmin_panel",
    ): {
        "app_logs_file",
        "app_logs_file_from",
        "app_logs_heading",
        "app_logs_heading_from",
    },
    (
        "bot/telegram/sysadmin_roles.py",
        "_role_label",
        "sysadmin_roles",
    ): {"admin_label", "sysadmin_label"},
    (
        "bot/telegram/sysadmin_roles.py",
        "_update_role_membership",
        "sysadmin_roles",
    ): {"role_assigned", "role_removed"},
    (
        "bot/telegram/sysadmin_router.py",
        "handle_sysadmin_actions",
        "sysadmin_panel",
    ): {"password_required_status_off", "password_required_status_on"},
    (
        "bot/telegram/trades.py",
        "notify_trade_state",
        "trade_notifications",
    ): {
        "executed_peace",
        "executed_peace_war_ended",
        "executed_success",
        "insufficient_resources",
        "missing_country",
        "no_resources_exchanged",
        "timeout_expired",
    },
    ("bot/utils.py", "_format_trade_block", "trade_templates"): {
        "nothing",
        "resource_line",
        "section_header",
        "sends_header",
        "sends_label",
    },
}
DYNAMIC_KEYS_BY_SLOT.update({
    ("bot/telegram/deal_presentation.py", "definition_text", "deal_editor"): {"inputs", "outputs", "cap_exempt_outputs"},
    ("bot/telegram/deal_editor.py", "render", "deal_editor"): {
        "label", "inputs", "outputs", "cap_exempt_outputs", "max_per_move", "advanced", "amount_help"},
})
OPEN_ENDED_DYNAMIC_SLOTS = {
    ("bot/player_presentation.py", "global_label", "global_variables"),
    ("bot/player_presentation.py", "country_label", "countries"),
    (
        "bot/telegram/common.py",
        "_localize_condition_resource_name",
        "resources",
    ),
    ("bot/utils.py", "format_resource_label", "resource_emojis"),
    ("bot/utils.py", "format_resource_label", "resources"),
}
_HTML_TAG_RE = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)


def _load_locale(name: str) -> dict[str, dict[str, str]]:
    return json.loads((LOCALES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _flatten(locale: dict[str, dict[str, str]]) -> dict[str, str]:
    return {
        f"{context}.{key}": value
        for context, messages in locale.items()
        for key, value in messages.items()
    }


def _literal_values(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _literal_values(node.body) | _literal_values(node.orelse)
    return set()


def _literal_text_fragments(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return [
            fragment
            for value in node.values
            if not isinstance(value, ast.FormattedValue)
            for fragment in _literal_text_fragments(value)
        ]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _literal_text_fragments(node.left) + _literal_text_fragments(
            node.right
        )
    return []


def _has_alphabetic_literal_fragment(node: ast.AST) -> bool:
    for fragment in _literal_text_fragments(node):
        visible_fragment = html.unescape(_HTML_TAG_RE.sub("", fragment))
        if any(character.isalpha() for character in visible_fragment):
            return True
    return False


class _TranslationCallVisitor(ast.NodeVisitor):
    def __init__(self, path: Path) -> None:
        self.path = path
        self.relative_path = path.relative_to(PROJECT_ROOT).as_posix()
        self.static_keys: set[str] = set()
        self.dynamic_slots: set[tuple[str, str, str]] = set()
        self._function_names: list[str] = []
        self._local_wrappers: list[dict[str, str]] = []
        self._wrapper_definition_calls: set[int] = set()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        wrappers: dict[str, str] = {}
        for child in node.body:
            if (
                not isinstance(child, ast.Assign)
                or len(child.targets) != 1
                or not isinstance(child.targets[0], ast.Name)
                or not isinstance(child.value, ast.Lambda)
            ):
                continue
            for call in ast.walk(child.value):
                if not isinstance(call, ast.Call) or not call.args:
                    continue
                context_values = _literal_values(call.args[0])
                if len(context_values) == 1:
                    wrappers[child.targets[0].id] = next(iter(context_values))
                    self._wrapper_definition_calls.add(id(call))
                    break

        self._function_names.append(node.name)
        self._local_wrappers.append(wrappers)
        for child in node.body:
            self.visit(child)
        self._local_wrappers.pop()
        self._function_names.pop()

    def visit_Call(self, node: ast.Call) -> None:
        if id(node) in self._wrapper_definition_calls:
            return
        pair = self._translation_pair(node)
        if pair is not None:
            context_node, key_node = pair
            contexts = _literal_values(context_node)
            keys = _literal_values(key_node)
            if contexts and keys:
                self.static_keys.update(
                    f"{context}.{key}" for context in contexts for key in keys
                )
            else:
                function_name = self._function_names[-1] if self._function_names else ""
                wrapper = (self.relative_path, function_name)
                if wrapper not in IGNORED_DYNAMIC_WRAPPERS and len(contexts) == 1:
                    self.dynamic_slots.add(
                        (self.relative_path, function_name, next(iter(contexts)))
                    )
        self.generic_visit(node)

    def _translation_pair(self, node: ast.Call) -> tuple[ast.AST, ast.AST] | None:
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            name = node.func.attr
        else:
            name = ""

        if name in TRANSLATOR_CALL_NAMES and len(node.args) >= 2:
            return node.args[0], node.args[1]
        if name == "_resolve_text" and len(node.args) >= 3:
            return node.args[1], node.args[2]
        if name == "_tr" and len(node.args) >= 2:
            context = FIXED_WRAPPER_CONTEXTS.get(self.path.name)
            if context:
                return ast.Constant(context), node.args[1]
        if self._local_wrappers and name in self._local_wrappers[-1] and node.args:
            return ast.Constant(self._local_wrappers[-1][name]), node.args[0]
        if (
            isinstance(node.func, ast.Subscript)
            and ast.unparse(node.func) == "state['translator']"
            and len(node.args) >= 2
        ):
            return node.args[0], node.args[1]
        return None


def _production_translation_usage() -> tuple[set[str], set[tuple[str, str, str]]]:
    static_keys: set[str] = set()
    dynamic_slots: set[tuple[str, str, str]] = set()
    for path in PRODUCTION_PATHS:
        visitor = _TranslationCallVisitor(path)
        visitor.visit(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        static_keys.update(visitor.static_keys)
        dynamic_slots.update(visitor.dynamic_slots)
    return static_keys, dynamic_slots


def _format_fields(value: str) -> set[str]:
    return {
        field_name.split(".", 1)[0].split("[", 1)[0]
        for _, field_name, _, _ in string.Formatter().parse(value)
        if field_name
    }


def test_locale_json_and_en_uk_contract() -> None:
    en = _flatten(_load_locale("en"))
    uk = _flatten(_load_locale("uk"))

    assert en.keys() == uk.keys()
    mismatches = {
        key: (_format_fields(en[key]), _format_fields(uk[key]))
        for key in en.keys()
        if _format_fields(en[key]) != _format_fields(uk[key])
    }
    assert mismatches == {}
    default_option_keys = {"option_yes", "option_no", "option_accept", "option_decline", "new_option"}
    assert default_option_keys <= _load_locale("en")["triggers"].keys()
    assert default_option_keys <= _load_locale("uk")["triggers"].keys()


def test_production_translation_keys_exist_in_both_languages() -> None:
    en = _flatten(_load_locale("en"))
    uk = _flatten(_load_locale("uk"))
    shared = _flatten(_load_locale("international"))
    static_keys, dynamic_slots = _production_translation_usage()
    dynamic_keys = {
        f"{context}.{key}"
        for (_, _, context), keys in DYNAMIC_KEYS_BY_SLOT.items()
        for key in keys
    }
    required = static_keys | dynamic_keys

    assert required - (en.keys() | shared.keys()) == set()
    assert required - (uk.keys() | shared.keys()) == set()
    assert dynamic_slots == DYNAMIC_KEYS_BY_SLOT.keys() | OPEN_ENDED_DYNAMIC_SLOTS


def test_international_keys_remain_shared_and_available() -> None:
    en = _flatten(_load_locale("en"))
    uk = _flatten(_load_locale("uk"))
    shared = _flatten(_load_locale("international"))
    manager = I18nManager(BotConfig(bot_token="token", enable_i18n=True))

    for language, locale in (("en", en), ("uk", uk)):
        translations = _flatten(dict(manager.available_translations()[language]))
        expected = {key: locale.get(key, value) for key, value in shared.items()}
        assert {key: translations[key] for key in shared} == expected


def test_runtime_override_still_precedes_locale_text() -> None:
    manager = I18nManager(BotConfig(bot_token="token", enable_i18n=True))
    overrides = {"uk": {"menu": {"my_country": "🏰 Власна держава"}}}

    assert manager.translate(
        "menu",
        "my_country",
        language="uk",
        overrides=overrides,
    ) == "🏰 Власна держава"


def test_direct_sink_literal_detection_handles_composed_strings() -> None:
    def expression(source: str) -> ast.AST:
        return ast.parse(source, mode="eval").body

    assert _has_alphabetic_literal_fragment(expression('f"Hard-coded text {value}"'))
    assert _has_alphabetic_literal_fragment(expression('"Hard-coded text " + value'))
    assert not _has_alphabetic_literal_fragment(
        expression('f"🔔 {translated_label} {user_value}"')
    )
    assert not _has_alphabetic_literal_fragment(
        expression('f"<b>{translated_label}</b>"')
    )


def test_no_direct_user_visible_text_literals_in_telegram_sinks() -> None:
    positional_text_sinks = {
        "InlineKeyboardButton",
        "KeyboardButton",
        "answer",
        "edit_message_caption",
        "edit_message_text",
        "reply_text",
        "send_message",
    }
    keyword_text_sinks = positional_text_sinks | {
        "reply_document",
        "send_document",
        "send_photo",
    }
    violations: dict[str, list[int]] = defaultdict(list)

    for path in PRODUCTION_PATHS:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr
            else:
                continue
            candidates: list[ast.AST] = []
            if name in positional_text_sinks and node.args:
                candidates.append(node.args[0])
            if name in keyword_text_sinks:
                candidates.extend(
                    keyword.value
                    for keyword in node.keywords
                    if keyword.arg in {"caption", "text"}
                )
            for candidate in candidates:
                if _has_alphabetic_literal_fragment(candidate):
                    relative = path.relative_to(PROJECT_ROOT).as_posix()
                    violations[relative].append(node.lineno)

    assert dict(violations) == {}


def _trigger_ui_literal_lines(source: str) -> list[int]:
    tree = ast.parse(source)
    violations = []

    def check(node: ast.AST) -> None:
        if _has_alphabetic_literal_fragment(node):
            violations.append(node.lineno)

    def check_button_pairs(node: ast.AST) -> None:
        for child in ast.walk(node):
            if isinstance(child, ast.Tuple) and len(child.elts) == 2:
                check(child.elts[0])

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            names = {target.id for target in node.targets if isinstance(target, ast.Name)}
            if names & {"lines", "heading", "title", "error"}:
                if isinstance(node.value, ast.List):
                    for item in node.value.elts:
                        check(item)
                else:
                    check(node.value)
            if names & {"rows", "controls"}:
                check_button_pairs(node.value)
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else (
            node.func.attr if isinstance(node.func, ast.Attribute) else "")
        positional = {"_show": 3, "_alert": 1, "_button": 0, "Button": 0,
                      "_display_input_prompt": 2, "reply_text": 0}
        if name in positional and len(node.args) > positional[name]:
            check(node.args[positional[name]])
        if name == "append" and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "lines" and node.args:
                check(node.args[0])
        if name in {"append", "extend"} and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "rows" and node.args:
                check_button_pairs(node.args[0])
        if name == "_markup":
            check_button_pairs(node)
    return sorted(set(violations))


def test_trigger_ui_wrappers_require_localized_text() -> None:
    source = (PROJECT_ROOT / "bot/telegram/admin_triggers.py").read_text(encoding="utf-8")
    assert _trigger_ui_literal_lines(source) == []
    assert _trigger_ui_literal_lines('await _show(query, context, state, "Hardcoded", markup)')
    assert _trigger_ui_literal_lines('rows.append([("Hardcoded", "route")])')
    assert _trigger_ui_literal_lines('await _alert(query, "Hardcoded")')
    assert _trigger_ui_literal_lines('Button("Hardcoded", callback_data="route")')
