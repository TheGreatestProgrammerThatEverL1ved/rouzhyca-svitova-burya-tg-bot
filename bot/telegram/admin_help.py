"""Bounded, contextual Admin guidance; navigation never changes an editor draft."""
from __future__ import annotations

from copy import deepcopy
from typing import Literal

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..i18n import Translator
from ..presentation import paginate_html
from .admin_common import (_admin_state, _register_keyboard_token,
                           _reset_keyboard_tokens, _resolve_keyboard_token)

AdminHelpTopic = Literal[
    "control_decisions", "decision_branches", "decision_approvals", "decision_targets",
    "campaign_effects", "campaign_modifiers", "resource_caps", "resource_pools",
    "resource_adjust_single", "resource_adjust_exempt", "resource_adjust_bulk",
    "trade_access", "deals", "triggers", "spirits", "wt_rules", "wars",
    "guided_conditions", "guided_effects",
]

# These are presentation topics, not new input grammars or definition fields.
TOPICS = {
    "control_decisions": ("decisions", "decision_changes", "conditions", "trees", "tree_or", "tree_history", "exact", "typed", "bindings", "options"),
    "decision_branches": ("options", "branch_effects", "conditions", "trees", "bindings"),
    "decision_approvals": ("approvals", "branch_effects", "bindings"),
    "decision_targets": ("bindings", "branch_effects"),
    "campaign_effects": ("campaign", "schedule_start", "schedule_end", "schedule_every", "campaign_changes", "typed", "conditions", "trees"),
    "campaign_modifiers": ("modifiers", "multiplier", "conditions", "trees", "tree_or", "tree_history"),
    "resource_caps": ("bounds", "ratios"),
    "resource_pools": ("pools", "resource_adjust_exempt"),
    "resource_adjust_single": ("resource_adjust_single", "pools"),
    "resource_adjust_exempt": ("resource_adjust_exempt", "pools"),
    "resource_adjust_bulk": ("bulk", "bulk_conditions", "bulk_review"),
    "trade_access": ("trade", "trade_effect", "trade_history"),
    "deals": ("deals", "deal_pools"),
    "triggers": ("triggers", "source", "source_tick", "source_war", "source_gain", "source_counters", "trigger_example", "delay", "conditions", "branch_effects", "options", "bilingual", "bindings"),
    "spirits": ("spirits", "spirit_state", "multiplier", "spirit_references"),
    "wt_rules": ("wt_rules",),
    "wars": ("wars",),
    "guided_conditions": ("conditions", "trees", "tree_or", "tree_history", "bindings"),
    "guided_effects": ("typed", "exact", "bindings", "branch_effects"),
}
NAMESPACE = "help_topics"
LEGACY_TOPIC_KEYS = {
    "decisions": "control_decisions", "options": "branch_choices",
    "approvals": "decision_approvals", "bindings": "target_slots",
    "campaign": "campaign_effects", "modifiers": "campaign_modifiers",
    "bounds": "resource_caps", "pools": "resource_pools",
    "bulk": "resource_adjust_bulk", "trade": "trade_access",
    "conditions": "condition_syntax", "global_conditions": "global_condition_syntax",
    "trees": "phase2_conditions", "exact": "phase2_exact",
    "trade_history": "completed_trade_conditions",
    **{key: key for key in ("deals", "triggers", "spirits", "wt_rules", "wars",
                           "resource_adjust_single", "resource_adjust_exempt")},
}


def help_topics(topic: AdminHelpTopic, field: str = "", *, global_only=False) -> tuple[str, ...]:
    topics = TOPICS[topic]
    if global_only:
        topics = tuple("global_conditions" if t == "conditions" else
                       "global_changes" if t == "campaign_changes" else
                       "global_typed" if t == "typed" else t
                       for t in topics if t not in {"trees", "tree_or", "tree_history", "bindings", "exact", "branch_effects"})
    selected = {
        "changes": "global_changes" if global_only else "campaign_changes",
        "conditions": "global_conditions" if global_only else "conditions",
        "option_conditions": "conditions", "effects": "branch_effects",
        "option_effects": "branch_effects", "option_label": "bilingual",
        "title": "bilingual", "description": "bilingual", "bound_value": "bindings",
        "editor": "decision_changes" if topic == "control_decisions" else topics[0],
    }.get(field, field)
    if selected in topics:
        return (selected, *(t for t in topics if t != selected))
    # Simple text/selector fields have their own small guidance page.
    if field in {"name", "scope", "target_mode", "targets", "modifier"}:
        return (field, *topics)
    return topics


def admin_help_text(translate: Translator, topic: AdminHelpTopic, field: str = "", *, global_only=False) -> str:
    return topic_text(translate, help_topics(topic, field, global_only=global_only)[0])


def topic_text(translate: Translator, topic: str) -> str:
    return translate("admin_help_topics", topic)


def validation_text(translate: Translator, field: str = "definition", *, error: Exception | None = None) -> str:
    """Finite public summaries only: never interpolate an exception or input value."""
    key = {
        "conditions": "conditions", "option_conditions": "conditions",
        "effects": "effects", "option_effects": "effects", "exact": "exact",
        "changes": "changes", "source": "source", "delay": "positive",
        "bound_value": "binding", "binding": "binding", "name": "name",
        "title": "bilingual", "description": "bilingual", "option_label": "bilingual",
    }.get(field, "definition")
    if key == "definition" and error is not None:
        reason = str(error)
        if reason in {
            "control decision was changed by another Admin", "control decision identity changed",
            "control decision no longer exists", "scheduled effect was changed by another Admin",
            "scheduled effect no longer exists", "campaign modifier was changed by another Admin",
            "campaign modifier no longer exists",
        }:
            key = "stale"
        elif reason in {
            "source country is missing", "source Decision identity is missing or ambiguous",
            "source Spirit identity is missing or belongs to another country",
            "watched resource is missing", "trade counterparty is missing",
            "source war opponent is missing", "source WT threshold is missing",
        }:
            key = "source_reference"
    text = translate("admin_validation", key)
    # The same summary is used in message replies and 200-unit callback alerts.
    if len(text.encode("utf-16-le")) // 2 > 200:
        text = text.encode("utf-16-le")[:398].decode("utf-16-le", errors="ignore") + "…"
    return text


def _editor_context(state):
    # Do not copy helper sessions: those contain database objects and live owner
    # references. Capture the owning fields, selections and prompt destinations.
    captured = {key: value for key, value in state.items()
                     if key in {"flow", "stage", "country", "draft", "pending_decision",
                                "trigger_draft", "spirit_draft", "branch_option_id",
                                "trigger_option", "trigger_bound", "bound_effect",
                                "approval_effect_target", "decision_edit", "editing",
                                "resource", "mode", "scope", "pool", "preview_page",
                                "spirit_editor_nonce", "spirit_input", "spirit_modifier",
                                "spirit_country", "trigger_expected_revision", "trigger_stage_target_index"}
                     or key.startswith(("selected_", "input_", "decision_change_", "country_cap_"))}
    for name in ("condition_editor", "effect_editor"):
        if name in state:
            captured[name] = {key: state[name].get(key) for key in
                              ("items", "path", "form", "form_index", "input")}
    return deepcopy(captured)


def _capture(context, session):
    state = _admin_state(context)
    db = context.application.bot_data["db"]
    session.update(db=db, i18n=context.application.bot_data["i18n"],
                   snapshot=db.snapshot(), state=_editor_context(state),
                   owners={key: value for key, value in state.items() if key in
                           {"draft", "pending_decision", "trigger_draft", "spirit_draft",
                            "condition_editor", "effect_editor"}},
                   awaiting=deepcopy(context.user_data.get("awaiting_input")))
    return session


def _live(session, context, db):
    return (session and session["db"] is db
            and all(_admin_state(context).get(key) is owner for key, owner in session["owners"].items())
            and session["state"] == _editor_context(_admin_state(context))
            and session["snapshot"] == db.snapshot()
            and session["awaiting"] == context.user_data.get("awaiting_input"))


def attach_input_help(context, state):
    """Attach only to known authoring grammars, without replacing their handlers."""
    awaiting = context.user_data.get("awaiting_input", {})
    handler = awaiting.get("handler", "")
    field = {
        "control_decision_conditions": "conditions",
        "control_decision_changes": "decision_changes",
        "control_decision_exact": "exact",
        "control_decision_branch_conditions": "conditions",
        "control_decision_branch_effects": "branch_effects",
        "control_decision_branch_name": "bilingual",
        "control_decision_branch_label": "bilingual",
        "control_decision_approval_effects": "branch_effects",
        "control_decision_slot_effects": "branch_effects",
        "control_decision_bound_value": "bindings",
    }.get(handler)
    topic = "control_decisions"
    if handler == "trigger_input":
        topic, field = "triggers", awaiting.get("field", "")
    if not field:
        return None
    topics = help_topics(topic, field)
    if field not in topics and field in {"branch_effects", "bilingual"}:
        topics = (field, *topics)
    _reset_keyboard_tokens(state, "field_help")
    token = _register_keyboard_token(state, "field_help", _capture(context, {"topics": topics}))
    return Button(state["translator"]("admin_help", "button"), callback_data=f"admin:field_help:{token}")


async def handle_field_help(query, params, context, db):
    state = _admin_state(context)
    session = _resolve_keyboard_token(context, "field_help", params[0]) if len(params) == 1 else None
    if not _live(session, context, db):
        await query.answer(state["translator"]("admin_help_topics", "expired"), show_alert=True)
        return
    session = dict(session, back=state["input_back_callback"], cancel=state.get("input_cancel_callback"),
                   extra="", return_label=state["translator"]("admin_help_topics", "title_" + session["topics"][0]))
    state["help_session"] = session
    await _render(query, state["translator"], session, state)


async def _render(query, translate, session, state=None, page=0):
    overrides = {}
    if "db" in session:
        manager = session["i18n"]
        language = manager.resolve_language(session["db"].get_player_language(query.from_user.id))
        overrides = session["db"].get_locale_overrides().get(language, {})

    def body(topic):
        legacy_key = LEGACY_TOPIC_KEYS.get(topic)
        if (legacy_key in overrides.get("admin_help", {})
                and topic not in overrides.get("admin_help_topics", {})):
            return translate("admin_help", legacy_key)
        return topic_text(translate, topic)

    pages = [(topic, part) for topic in session["topics"]
             for part in paginate_html(body(topic)
                                       + ("\n\n" + session["extra"] if session["extra"] else ""), limit=1400)]
    rows = []
    if state is not None:
        _reset_keyboard_tokens(state, NAMESPACE)
    if state is not None and len(pages) > 1:
        # At most two neighboring topics keeps both text and keyboard bounded.
        row = []
        for index, arrow in ((page - 1, "‹"), (page + 1, "›")):
            if 0 <= index < len(pages):
                token = _register_keyboard_token(state, NAMESPACE, index)
                title = translate("admin_help_topics", "title_" + pages[index][0])
                row.append(Button(f"{arrow} {title}"[:56], callback_data=f"admin:help_topic:{token}"))
        if row:
            rows.append(row)
    back, cancel = session["back"], session["cancel"]
    if state is not None:
        token = _register_keyboard_token(state, NAMESPACE, "back")
        back = f"admin:help_topic:{token}"
        if cancel:
            token = _register_keyboard_token(state, NAMESPACE, "back")
            cancel = f"admin:help_topic:{token}"
    rows.append([Button(translate("admin_help_topics", "return_to", field=session["return_label"]),
                        callback_data=back)])
    if session["cancel"]:
        rows.append([Button(translate("admin_help_topics", "return_cancel"), callback_data=cancel)])
    # A language/override refresh can change the number of fragments.
    text = pages[min(page, len(pages) - 1)][1]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=Markup(rows))


async def render_admin_help(query, translate: Translator, topic: AdminHelpTopic, *,
                            back_callback: str, extra_text: str = "",
                            cancel_callback: str | None = None, context=None,
                            field: str = "", global_only=False) -> None:
    topics = help_topics(topic, field, global_only=global_only)
    session = {"topics": topics, "back": back_callback, "cancel": cancel_callback,
               "extra": extra_text, "return_label": translate("admin_help_topics", "title_" + topics[0])}
    state = _admin_state(context) if context is not None else None
    if state is not None:
        _capture(context, session)
        state["help_session"] = session
    await _render(query, translate, session, state)


async def handle_help_topic(query, params, context, db):
    state = _admin_state(context)
    session = state.get("help_session")
    page = _resolve_keyboard_token(context, NAMESPACE, params[0]) if len(params) == 1 else None
    if page is None or not _live(session, context, db):
        await query.answer(state["translator"]("admin_help_topics", "expired"), show_alert=True)
        return
    if page == "back":
        _reset_keyboard_tokens(state, NAMESPACE)
        state.pop("help_session", None)
        if session["awaiting"] and not session["back"].startswith(("admin:conditions:", "admin:effects:")):
            from .admin_common import _display_input_prompt
            await _display_input_prompt(context, state, state["input_header"], query=query)
        else:
            from .admin_router import handle_admin_actions
            await handle_admin_actions(query, session["back"].removeprefix("admin:"), context,
                                       context.application.bot_data["config"], db)
        return
    await _render(query, state["translator"], session, state, page)
