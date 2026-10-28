"""Shared Telegram adapter concerns used by multiple player workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from datetime import datetime, timezone
import asyncio
from html import escape
import logging
import math
import re
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, NetworkError, RetryAfter

from ..config import BotConfig, resource_caps_to_dict
from ..database import Database
from ..domain.deals import normalize_deal
from ..domain.state_changes import (
    condition_key as _normalise_condition_key,
    conditions as _normalise_condition_entries,
    parse_condition_comparison,
)
from ..i18n import I18nManager, Translator
from ..models import DEFAULT_TRADABLE_RESOURCES
from ..presentation import render_markdown_html
from ..runtime_config import runtime_config
from ..utils import _humanize_resource_name, format_resource_label
from .admin_primitives import render_condition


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

    translate.language = resolved_language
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


def format_war_timing(
    entry: Mapping[str, Any], current_move: int | None,
    translator: Optional[Translator] = None,
) -> str:
    if current_move is None or entry.get("ended_at") is not None:
        return ""
    started_move = entry.get("started_move")
    if type(started_move) is not int or started_move < 1 or started_move > current_move:
        return ""
    age = current_move - started_move + 1
    next_move = current_move + 1
    eligible = next_move - started_move >= 3
    if translator:
        return translator(
            "wars", "timing", active_moves=age, next_move=next_move,
            eligibility=translator("wars", "eligible" if eligible else "not_eligible"),
        )
    return f"active move {age}; move {next_move} penalty: {'eligible' if eligible else 'not eligible'}"


def format_war_lines(
    wars: Iterable[Dict[str, Any]],
    country_name: str,
    translator: Optional[Translator] = None,
    *,
    country_flags: Optional[Dict[str, str]] = None,
    current_move: int | None = None,
    html_escape: bool = False,
    include_timestamps: bool = False,
) -> List[str]:
    """Format player-facing wars by move; admins may opt into clock timestamps."""
    lines: List[str] = []
    for entry in wars:
        countries = entry.get("countries", [])
        if country_name not in countries or len(countries) != 2:
            continue
        opponent = countries[0] if countries[1] == country_name else countries[1]
        flag = country_flags.get(opponent, "🏳️") if country_flags else "🏳️"
        opponent_label = f"{flag} {campaign_text(opponent, translator)}".strip()
        war_key = str(entry.get("id") or "")
        identifier = f"{war_key if html_escape else escape(war_key)} · " if war_key else ""
        ended = entry.get("ended_at") is not None
        timing = format_war_timing(entry, current_move, translator)
        status = (
            translator("wars", "status_ended" if ended else "status_active",
                       default="Ended" if ended else "Active")
            if translator else ("Ended" if ended else "Active")
        )
        versus = translator("wars", "versus", default="vs") if translator else "vs"

        if include_timestamps:
            started_at = _format_timestamp(entry.get("started_at"))
            ended_at = _format_timestamp(entry.get("ended_at"))
            start_text = (
                translator("wars", "started", default="started {date}", date=started_at)
                if translator and started_at
                else (f"started {started_at}" if started_at else "")
            )
            end_text = (
                translator("wars", "ended", default="ended {date}", date=ended_at)
                if translator and ended_at
                else (f"ended {ended_at}" if ended_at else "")
            )
        else:
            started_move = entry.get("started_move")
            ended_move = entry.get("ended_move")
            start_text = (
                translator("wars", "started_move", default="started move {move}",
                           move=started_move) if translator else f"started move {started_move}"
            ) if type(started_move) is int and started_move >= 1 else ""
            end_text = (
                translator("wars", "ended_move", default="ended move {move}",
                           move=ended_move) if translator else f"ended move {ended_move}"
            ) if type(ended_move) is int and ended_move >= 1 else ""

        reason = entry.get("end_reason")
        reason_text = (
            translator("wars", "end_reason", default="Reason: {reason}", reason=reason)
            if translator and reason
            else (f"Reason: {reason}" if reason else "")
        )
        if ended:
            meta = ", ".join(part for part in (start_text, end_text, reason_text) if part)
            lines.append(
                f"🕊️ {identifier}{versus} {opponent_label} "
                f"({status}{f', {meta}' if meta else ''})"
            )
        else:
            meta = ", ".join(part for part in (start_text, timing) if part)
            lines.append(
                f"⚔️ {identifier}{versus} {opponent_label} "
                f"({status}{f', {meta}' if meta else ''})"
            )
    return [escape(line) for line in lines] if html_escape else lines


def format_war_status_lines(
    wars: Iterable[Dict[str, Any]],
    countries: Dict[str, Any],
    translator: Optional[Translator] = None,
    *,
    current_move: int | None = None,
) -> List[str]:
    flags = {
        name: info.get("flag", "🏳️")
        for name, info in countries.items()
        if isinstance(info, dict)
    }
    lines: List[str] = []
    for country_name in sorted(countries):
        country_lines = format_war_lines(
            wars, country_name, translator, country_flags=flags,
            current_move=current_move,
        )
        label = f"{flags.get(country_name, '🏳️')} {campaign_text(country_name, translator)}".strip()
        lines.extend(f"{label} {line}" for line in country_lines)
    return lines


def _render_stored_text(text: str, *, allow_markdown: bool = False) -> str:
    if not text:
        return ""
    if allow_markdown:
        return render_markdown_html(text)
    if _HTML_TAG_RE.search(text):
        return text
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
    try:
        return normalize_deal(entry)
    except ValueError:
        return None


def format_deal_bundle(bundle: Mapping[str, int], emoji_map=None, *, translator=None,
                       cap_exempt: Mapping[str, int] | None = None) -> str:
    parts = [
        f"{amount} {format_resource_label(resource, emoji_map, translator=translator)}"
        for resource, amount in bundle.items()
    ]
    if cap_exempt:
        label = (translator("admin_primitives", "cap_exempt", default="cap-exempt")
                 if translator else "cap-exempt")
        parts.extend(
            f"{amount} {format_resource_label(resource, emoji_map, translator=translator)} ({label})"
            for resource, amount in cap_exempt.items()
        )
    return ", ".join(parts)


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
    condition: str | Mapping[str, Any], translator: Optional[Translator],
    spirit_names: Mapping[str, str] | None = None,
) -> str:
    if isinstance(condition, Mapping):
        return render_condition(condition, translator, spirit_names)
    comparison = parse_condition_comparison(condition)
    if not comparison:
        return condition
    left_token, operator_token, right_token = comparison
    left_text = _format_condition_operand(left_token, translator)
    right_text = _format_condition_operand(right_token, translator)
    return f"{left_text} {operator_token} {right_text}"


def _control_decision_usage_counts(state: Mapping[str, Any], country: str, decisions: list[dict[str, Any]]) -> Dict[int, int]:
    from ..domain.decision_history import count, legacy_definition_id

    return {int(entry["number"]): count(
        state, country, int(entry["number"]),
        definition_id=entry.get("id") or legacy_definition_id(country, int(entry["number"])),
    ) for entry in decisions}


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
    for pid, entry in players.items():
        if not isinstance(entry, dict) or entry.get("registered") is not True:
            continue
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
    from ..domain.resources import is_reserved_pool_name
    runtime = runtime_config(context)
    if runtime is not None:
        return [resource for resource in runtime.tradable_resources if not is_reserved_pool_name(resource)]
    if context.application:
        resources = context.application.bot_data.get("tradable_resources")
        if isinstance(resources, (list, tuple)):
            return [resource for resource in resources if not is_reserved_pool_name(resource)]
    return list(DEFAULT_TRADABLE_RESOURCES)


async def send_html_pages(context, chat_id, text, *, page_heading=None, retry_transient=False):
    from ..presentation import paginate_html
    pages = paginate_html(text)
    failed = []
    for index, page in enumerate(pages, 1):
        # The existing 3500-unit splitter leaves 596 units for an identifying
        # heading. Never repaginate the numbered envelope or lose country text.
        if page_heading is not None:
            heading = f"<b>{escape(page_heading(index, len(pages)))}</b>\n\n"
            if len(heading.encode("utf-16-le")) // 2 > 596:
                raise ValueError("HTML page heading exceeds reserved space")
            page = heading + page
        attempts = 3 if retry_transient else 1
        for attempt in range(attempts):
            try:
                await context.bot.send_message(chat_id=chat_id, text=page, parse_mode="HTML")
                break
            except Exception as exc:
                delay = None
                if isinstance(exc, RetryAfter):
                    seconds = exc.retry_after
                    seconds = seconds.total_seconds() if hasattr(seconds, "total_seconds") else seconds
                    if 0 <= seconds <= 30:
                        delay = float(seconds) + 0.1
                elif isinstance(exc, NetworkError) and not isinstance(exc, BadRequest):
                    delay = float(attempt + 1)
                if delay is not None and attempt + 1 < attempts:
                    logger.warning("Retrying HTML delivery to %s page %s/%s (attempt %s): %s",
                                   chat_id, index, len(pages), attempt + 1, exc)
                    await asyncio.sleep(delay)
                    continue
                failed.append(index)
                logger.warning("Incomplete HTML delivery to %s: page %s/%s failed after %s attempt(s): %s",
                               chat_id, index, len(pages), attempt + 1, exc)
                break
    if failed:
        raise RuntimeError(f"Incomplete HTML delivery to {chat_id}: failed pages {failed} of {len(pages)}")


async def edit_html_pages(query, context, text, *, reply_markup=None):
    from ..presentation import paginate_html
    pages = paginate_html(text)
    await query.edit_message_text(pages[0], parse_mode="HTML", reply_markup=reply_markup)
    for page in pages[1:]:
        await context.bot.send_message(chat_id=query.from_user.id, text=page, parse_mode="HTML")


async def edit_detail_page(query, text, *, translate, prefix, reply_markup,
                           page=0, heading="", markup_transform=None):
    """Keep one navigable detail message, using the shared safe HTML splitter."""
    from ..presentation import paginate_html
    pages = paginate_html(text)
    page = max(0, min(page, len(pages) - 1))
    rows = list(reply_markup.inline_keyboard)
    content = pages[page]
    if len(pages) > 1:
        navigation = []
        if page:
            navigation.append(InlineKeyboardButton(
                translate("admin_list_navigation", "prev"),
                callback_data=f"{prefix}:{page - 1}"))
        if page + 1 < len(pages):
            navigation.append(InlineKeyboardButton(
                translate("admin_list_navigation", "next"),
                callback_data=f"{prefix}:{page + 1}"))
        rows.insert(0, navigation)
        label = translate("admin_list_navigation", "page_indicator",
                          current=page + 1, total=len(pages))
        content = f"<b>{escape(heading[:80], quote=False)}</b> · {escape(label)}\n\n" + content
    markup = InlineKeyboardMarkup(rows)
    if markup_transform is not None:
        markup = markup_transform(markup)
    await query.edit_message_text(content, parse_mode="HTML", reply_markup=markup)
