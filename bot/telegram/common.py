"""Shared Telegram adapter concerns used by multiple player workflows."""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape
import logging
import math
import re
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from ..config import BotConfig, resource_caps_to_dict
from ..database import Database
from ..domain.decisions import (
    condition_failures as domain_condition_failures,
    projection_has_negative as domain_projection_has_negative,
)
from ..i18n import I18nManager, Translator
from ..models import DEFAULT_TRADABLE_RESOURCES
from ..presentation import render_markdown_html
from ..runtime_config import runtime_config
from ..utils import _humanize_resource_name, format_resource_label


ADMIN_PAGE_SIZE = 10
logger = logging.getLogger(__name__)
WELCOME_INTRO = (
    "<b>Welcome to the Strategy Bot!</b>\n"
    "Coordinate with your allies, negotiate trades, and manage your nation."
)
WELCOME_REGISTRATION_HINT = (
    "To get started, please register using <code>/password &lt;your_password&gt;</code>."
)
_HTML_TAG_RE = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)
_CONTROL_DECISION_EXPRESSION = re.compile(
    r"^(.+?)\s*(>=|<=|==|!=|>|<)\s*(.+)$"
)
_CONTROL_DECISION_WAR = re.compile(
    r"^at\s+war(?:\s+with\s+(.+))?$", re.IGNORECASE
)
PURCHASABLE_BUILDINGS = {
    "factories": {
        "fallback_label": "Factory",
        "label_key": "factory",
        "modifier_key": "factory_cost_multiplier",
    },
    "military_factories": {
        "fallback_label": "Military Factory",
        "label_key": "military_factory",
        "modifier_key": "military_factory_cost_multiplier",
    },
    "shipyards": {
        "fallback_label": "Shipyard",
        "label_key": "shipyard",
        "modifier_key": "shipyard_cost_multiplier",
    },
}


def message_text_with_entities(message) -> str:
    if message is None:
        return ""
    text_html = getattr(message, "text_html", None)
    if isinstance(text_html, str):
        return text_html
    text = getattr(message, "text", None)
    return text if isinstance(text, str) else ""


def get_translator(context, user_id: Optional[int] = None) -> Translator:
    application = context.application if context else None

    def fallback(*_args, **kwargs):
        default_value = kwargs.get("default", "")
        if not isinstance(default_value, str):
            return default_value
        try:
            values = {key: value for key, value in kwargs.items() if key != "default"}
            return default_value.format(**values)
        except Exception:
            return default_value

    if application is None:
        return fallback
    manager = application.bot_data.get("i18n")
    if not isinstance(manager, I18nManager):
        return fallback
    preferred = None
    db_candidate = None
    if user_id is not None:
        db_candidate = application.bot_data.get("db")
        if isinstance(db_candidate, Database):
            try:
                preferred = db_candidate.get_player_language(user_id)
            except Exception:
                preferred = None
    resolved_language = manager.resolve_language(preferred)
    overrides: Dict[str, Dict[str, Dict[str, str]]] = {}
    runtime = runtime_config(context)
    if runtime is not None:
        overrides = runtime.locale_overrides
    elif isinstance(application.bot_data.get("locale_overrides"), dict):
        overrides = application.bot_data["locale_overrides"]
    elif isinstance(application.bot_data.get("text_overrides"), dict):
        overrides = application.bot_data.get("text_overrides", {})
    if not overrides and isinstance(db_candidate, Database):
        try:
            overrides = db_candidate.get_locale_overrides()
            application.bot_data["locale_overrides"] = overrides
        except Exception:
            overrides = {}

    def translate(context_name: str, key: str, **kwargs: Any) -> str:
        return manager.translate(
            context_name,
            key,
            language=resolved_language,
            overrides=overrides,
            **kwargs,
        )

    return translate


def welcome_intro_text(translate: Translator) -> str:
    text = translate("welcome", "intro", default=WELCOME_INTRO)
    return text or WELCOME_INTRO


def welcome_hint_text(translate: Translator) -> str:
    text = translate(
        "welcome", "registration_hint", default=WELCOME_REGISTRATION_HINT
    )
    return text or WELCOME_REGISTRATION_HINT


def resource_emojis(context) -> Dict[str, str]:
    runtime = runtime_config(context)
    if runtime is not None:
        return runtime.resource_emojis
    if context.application:
        mapping = context.application.bot_data.get("resource_emojis")
        if isinstance(mapping, dict) and mapping:
            return mapping
    return {}


def _format_timestamp(timestamp: Optional[float]) -> str:
    if timestamp is None:
        return ""
    try:
        value = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return ""
    return value.strftime("%Y-%m-%d %H:%M UTC")


def format_war_lines(
    wars: Iterable[Dict[str, Any]],
    country_name: str,
    translator: Optional[Translator] = None,
    *,
    country_flags: Optional[Dict[str, str]] = None,
) -> List[str]:
    lines: List[str] = []
    for entry in wars:
        countries = entry.get("countries", [])
        if country_name not in countries or len(countries) != 2:
            continue
        opponent = countries[0] if countries[1] == country_name else countries[1]
        flag = country_flags.get(opponent, "🏳️") if country_flags else "🏳️"
        opponent_label = f"{flag} {opponent}".strip()
        started_at = _format_timestamp(entry.get("started_at"))
        ended_at = _format_timestamp(entry.get("ended_at"))
        status = translator("wars", "status_active", default="Active") if translator else "Active"
        if ended_at:
            status = translator("wars", "status_ended", default="Ended") if translator else "Ended"
        start_text = (
            translator("wars", "started", default="started {date}", date=started_at)
            if translator and started_at
            else (f"started {started_at}" if started_at else "")
        )
        end_reason = entry.get("end_reason")
        reason_text = (
            translator("wars", "end_reason", default="Reason: {reason}", reason=end_reason)
            if translator and end_reason
            else (f"Reason: {end_reason}" if end_reason else "")
        )
        if ended_at:
            end_text = (
                translator("wars", "ended", default="ended {date}", date=ended_at)
                if translator
                else f"ended {ended_at}"
            )
            meta = ", ".join(
                part for part in (start_text, end_text, reason_text) if part
            )
            lines.append(f"🕊️ vs {opponent_label} ({status}{f', {meta}' if meta else ''})")
        else:
            lines.append(
                f"⚔️ vs {opponent_label} ({status}{f', {start_text}' if start_text else ''})"
            )
    return lines


def format_war_status_lines(
    wars: Iterable[Dict[str, Any]],
    countries: Dict[str, Any],
    translator: Optional[Translator] = None,
) -> List[str]:
    flags = {
        name: info.get("flag", "🏳️")
        for name, info in countries.items()
        if isinstance(info, dict)
    }
    lines: List[str] = []
    for country_name in sorted(countries):
        country_lines = format_war_lines(
            wars, country_name, translator, country_flags=flags
        )
        label = f"{flags.get(country_name, '🏳️')} {country_name}".strip()
        lines.extend(f"{label} {line}" for line in country_lines)
    return lines


def _render_stored_text(text: str, *, allow_markdown: bool = False) -> str:
    if not text:
        return ""
    if _HTML_TAG_RE.search(text):
        return text
    if allow_markdown:
        return render_markdown_html(text)
    return escape(text)


def _paginate(items: Iterable, page: int, per_page: int = ADMIN_PAGE_SIZE) -> Tuple[List, int, int]:
    sequence = list(items)
    if not sequence:
        return [], 1, 0
    total_pages = max(1, math.ceil(len(sequence) / per_page))
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * per_page
    end = start + per_page
    return sequence[start:end], total_pages, current_page


def _set_awaiting_input(context, descriptor: Dict) -> None:
    context.user_data["awaiting_input"] = descriptor


def _current_move_number(snapshot: Mapping[str, Any]) -> int:
    try:
        move_number = int(snapshot.get("global_variables", {}).get("move_number", 1))
    except (TypeError, ValueError):
        move_number = 1
    return max(1, move_number)


def _normalise_deal_entry(entry: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    deal_id = str(entry.get("id", "")).strip()
    label = str(entry.get("label", "")).strip()
    resource = str(entry.get("resource", "")).strip()
    if not deal_id or not label or not resource:
        return None
    try:
        price_per_unit = int(entry.get("price_per_unit", 0))
    except (TypeError, ValueError):
        price_per_unit = 0
    try:
        max_per_move = int(entry.get("max_per_move", 0))
    except (TypeError, ValueError):
        max_per_move = 0
    return {
        "id": deal_id,
        "label": label,
        "resource": resource,
        "price_per_unit": price_per_unit,
        "max_per_move": max_per_move,
    }


def _deal_purchase_count(
    snapshot: Mapping[str, Any], country: str, deal_id: str, *, move: Optional[int] = None
) -> int:
    if move is None:
        move = _current_move_number(snapshot)
    data = snapshot.get("deal_purchases", {})
    if not isinstance(data, dict):
        return 0
    country_data = data.get(country, {})
    if not isinstance(country_data, dict):
        return 0
    move_data = country_data.get(str(move), {})
    if not isinstance(move_data, dict):
        return 0
    try:
        return int(move_data.get(deal_id, 0))
    except (TypeError, ValueError):
        return 0


def _normalise_country_resource_changes(raw: Any) -> Dict[str, Dict[str, int]]:
    country_changes: Dict[str, Dict[str, int]] = {}
    if isinstance(raw, list):
        entries = raw
    elif isinstance(raw, Mapping):
        entries = [
            {"country": country, "resources": resources}
            for country, resources in raw.items()
        ]
    else:
        return country_changes
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        country = str(entry.get("country", "")).strip()
        if not country:
            continue
        resources = entry.get("resources")
        if isinstance(resources, Mapping):
            resource_items = resources.items()
        else:
            resource_items = [(entry.get("resource"), entry.get("delta"))]
        for resource, delta in resource_items:
            if resource is None:
                continue
            resource_name = str(resource).strip()
            if not resource_name:
                continue
            try:
                delta_value = int(delta)
            except (TypeError, ValueError):
                continue
            country_changes.setdefault(country, {})[resource_name] = delta_value
    return country_changes


def _format_decision_changes(
    resource_changes: Mapping[str, int],
    global_changes: Mapping[str, int],
    country_resource_changes: Optional[Mapping[str, Mapping[str, int]]],
    resource_emojis: Optional[Dict[str, str]],
    translator: Optional[Translator],
) -> str:
    has_country_changes = bool(country_resource_changes)
    if not resource_changes and not global_changes and not has_country_changes:
        return translator("general", "none", default="None") if translator else "None"
    parts: List[str] = []
    for resource, delta in resource_changes.items():
        label = format_resource_label(resource, resource_emojis, translator=translator)
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"{label}: {prefix}{int(delta)}")
    for name, delta in global_changes.items():
        label = f"🌐 {name}"
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"{label}: {prefix}{int(delta)}")
    if country_resource_changes:
        for country, changes in country_resource_changes.items():
            if not isinstance(changes, Mapping):
                continue
            for resource, delta in changes.items():
                label = format_resource_label(
                    resource, resource_emojis, translator=translator
                )
                prefix = "+" if int(delta) >= 0 else ""
                parts.append(f"{country}: {prefix}{int(delta)} {label}")
    return ", ".join(parts)


def _normalise_condition_entries(raw: Any) -> List[str]:
    if isinstance(raw, str):
        raw_entries = [raw]
    elif isinstance(raw, list):
        raw_entries = raw
    else:
        return []
    conditions: List[str] = []
    for entry in raw_entries:
        if entry is None:
            continue
        text = str(entry).strip()
        if text:
            conditions.append(text)
    return conditions


def _normalise_condition_key(token: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_\s-]", "", token.lower())
    cleaned = cleaned.replace("-", " ")
    cleaned = re.sub(r"\s+", "_", cleaned).strip("_")
    return cleaned


def _localize_condition_resource_name(
    resource_name: str, translator: Optional[Translator]
) -> str:
    normalized = _normalise_condition_key(resource_name)
    label = None
    if translator:
        translated = translator("resources", normalized)
        if translated and translated != normalized:
            label = translated
    if not label:
        label = _humanize_resource_name(normalized)
    if not label:
        label = resource_name.strip()
    return label


def _format_condition_operand(token: str, translator: Optional[Translator]) -> str:
    raw = token.strip()
    if not raw:
        return raw
    try:
        float(raw)
    except ValueError:
        pass
    else:
        return raw
    if re.match(r"^global[\s.-]+", raw, re.IGNORECASE):
        return raw
    if "." in raw:
        country_part, resource_part = raw.split(".", 1)
        resource_label = _localize_condition_resource_name(resource_part, translator)
        return f"{country_part.strip()}.{resource_label}"
    return _localize_condition_resource_name(raw, translator)


def _format_control_decision_condition(
    condition: str, translator: Optional[Translator]
) -> str:
    stripped = condition.strip()
    if _CONTROL_DECISION_WAR.match(stripped):
        return condition
    expression = _CONTROL_DECISION_EXPRESSION.match(stripped)
    if not expression:
        return condition
    left_token, operator_token, right_token = expression.groups()
    left_text = _format_condition_operand(left_token, translator)
    right_text = _format_condition_operand(right_token, translator)
    return f"{left_text} {operator_token} {right_text}"


def _control_decision_condition_failures(
    decision: Mapping[str, Any], snapshot: Mapping[str, Any], country: str
) -> Tuple[bool, bool]:
    return domain_condition_failures(decision, snapshot, country)


def _control_decision_usage_counts(history_entry: Any) -> Dict[int, int]:
    counts: Dict[int, int] = {}
    if isinstance(history_entry, dict):
        for key, value in history_entry.items():
            try:
                number = int(key)
                count = int(value)
            except (TypeError, ValueError):
                continue
            if count <= 0:
                continue
            counts[number] = count
    elif isinstance(history_entry, list):
        for value in history_entry:
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            counts[number] = counts.get(number, 0) + 1
    return counts


def _control_decision_max_uses(entry: Mapping[str, Any]) -> int:
    try:
        max_uses = int(entry.get("max_uses", 1))
    except (TypeError, ValueError):
        max_uses = 1
    if max_uses < 0:
        max_uses = 0
    return max_uses


def _control_decision_uses_remaining(
    entry: Mapping[str, Any], usage_counts: Dict[int, int]
) -> Optional[int]:
    max_uses = _control_decision_max_uses(entry)
    if max_uses == 0:
        return None
    number = entry.get("number")
    try:
        number_value = int(number)
    except (TypeError, ValueError):
        return 0
    used = usage_counts.get(number_value, 0)
    return max(max_uses - used, 0)


def _control_decision_is_available(
    entry: Mapping[str, Any], usage_counts: Dict[int, int]
) -> bool:
    if entry.get("enabled", True) is False:
        return False
    remaining = _control_decision_uses_remaining(entry, usage_counts)
    return remaining is None or remaining > 0


def _control_decision_player_status_icon(translate: Translator, status: str) -> str:
    defaults = {
        "available": "⚪️",
        "selected": "🟢",
        "unavailable": "🔴",
    }
    key = f"status_{status}"
    return translate("control_decisions", key, default=defaults.get(status, "⚪️"))


def _control_decision_projection_has_negative(
    snapshot: Mapping[str, Any],
    country: str,
    decision: Mapping[str, Any],
) -> bool:
    return domain_projection_has_negative(snapshot, country, decision)


def _building_label_parts(
    resource: str,
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    translator: Optional[Translator] = None,
) -> Tuple[str, str]:
    meta = PURCHASABLE_BUILDINGS.get(resource, {})
    fallback = meta.get("fallback_label") if isinstance(meta, dict) else None
    if not fallback:
        fallback = resource.replace("_", " ").title()
    building_key = meta.get("label_key") if isinstance(meta, dict) else None
    translated = ""
    if translator and building_key:
        translated = translator("buildings", building_key)
        if translated == building_key:
            translated = ""
    name = translated or fallback
    formatted = format_resource_label(
        resource, resource_emojis, translator=translator
    )
    if not formatted:
        return "", name
    emoji = formatted.split(" ", 1)[0]
    return emoji, name


def _resource_emoji(
    resource: str, resource_emojis: Optional[Dict[str, str]] = None
) -> str:
    formatted = format_resource_label(resource, resource_emojis)
    if not formatted:
        return ""
    return formatted.split(" ", 1)[0]


def _menu_history(context) -> List[str]:
    return context.user_data.setdefault("menu_history", [])


def _record_menu_action(context, action: str) -> None:
    history = _menu_history(context)
    if not history or history[-1] != action:
        history.append(action)
    if len(history) > 20:
        del history[:-20]


def _all_player_ids(db: Database) -> set[int]:
    snapshot = db.snapshot()
    players = snapshot.get("players", {}) if isinstance(snapshot, dict) else {}
    recipients: set[int] = set()
    for pid in players.keys():
        try:
            recipients.add(int(pid))
        except Exception:
            continue
    return recipients


async def _broadcast_to_all_players(
    context,
    db: Database,
    send_fn: Callable[[int], Awaitable[None]],
    *,
    label: str,
) -> int:
    recipients = set(_all_player_ids(db))
    if not recipients:
        return 0
    sent = 0
    for player_id in recipients:
        try:
            await send_fn(player_id)
            sent += 1
        except Exception as exc:  # pragma: no cover - best effort broadcast
            logger.warning(
                "Failed to broadcast %s to player %s: %s",
                label,
                player_id,
                exc,
            )
    return sent


def _collect_country_flags(snapshot: Dict) -> Dict[str, str]:
    return {
        name: info.get("flag", "🏳️")
        for name, info in snapshot.get("countries", {}).items()
    }


def _collect_player_names(snapshot: Dict) -> Dict[int, str]:
    players_lookup: Dict[int, str] = {}
    for pid, info in snapshot.get("players", {}).items():
        pid_int = int(pid)
        players_lookup[pid_int] = info.get("name") or info.get("username") or pid
    return players_lookup


def _runtime_resource_caps(
    context, config: BotConfig, db: Optional[Database] = None
) -> Dict[str, Dict[str, Any]]:
    runtime = runtime_config(context)
    if runtime is not None:
        return runtime.resource_caps
    if context and context.application:
        cached = context.application.bot_data.get("resource_caps")
        if isinstance(cached, dict):
            return cached
    if db is not None:
        caps = db.get_resource_caps()
        if caps:
            if context and context.application:
                context.application.bot_data["resource_caps"] = caps
            return caps
    if config.resource_caps:
        return resource_caps_to_dict(config.resource_caps)
    return {}


def _tradable_resources(context) -> List[str]:
    runtime = runtime_config(context)
    if runtime is not None:
        return runtime.tradable_resources
    if context.application:
        resources = context.application.bot_data.get("tradable_resources")
        if isinstance(resources, (list, tuple)):
            return list(resources)
    return list(DEFAULT_TRADABLE_RESOURCES)
