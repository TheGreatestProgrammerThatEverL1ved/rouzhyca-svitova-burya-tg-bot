"""Private effect notifications and the single-call PTB adapter."""
from __future__ import annotations

from datetime import timedelta
from hashlib import sha256
from html import escape

from telegram.error import BadRequest, Forbidden, InvalidToken, NetworkError, RetryAfter, TimedOut

from ..application.notification_worker import SendFailure
from ..campaign_localization import campaign_text
from ..domain.resources import MILITARY_RESOURCES
from ..domain.trigger_notifications import disclosed_spirit
from ..domain.wt_rules import building_base_increment
from ..i18n import I18nManager
from ..presentation import paginate_html
from ..utils import format_resource_label


def notification_pages(content, snapshot, translate, emojis):
    """Immutable applied rows, preserving order and pools; no foreign state joins."""
    if content["family"] == "production":
        return production_notification_pages(content, translate, emojis)
    if content["family"] == "trigger":
        return trigger_notification_pages(content, snapshot, translate, emojis)
    if content["family"] == "resolution":
        return resolution_notification_pages(content, translate, emojis)
    if content["family"] != "wt":
        raise ValueError("unsupported private notification family")

    def text(key, **values):
        return escape(translate("private_wt", key, **values))

    metadata = content["source_metadata"]
    lines = ["<b>" + text("heading", threshold=metadata["threshold"]) + "</b>",
             text("context", move=content["move"], country=campaign_text(content["country"], translate)),
             text("manual" if metadata["firing"] == "manual" else "automatic"),
             text("applied")]
    for change in content["changes"]:
        delta = change["applied_delta"]
        if delta == 0:
            continue
        resource = change["resource"]
        label = format_resource_label(resource, emojis, translator=translate)
        pool = ""
        if resource in MILITARY_RESOURCES:
            pool = " · " + translate("private_wt", "pool_" + change["pool"])
        lines.append(escape(f"• {label}{pool}: {delta:+d}"))
        if change["requested_delta"] != delta:
            lines.append(text("adjusted"))
    # Historical stored increments have uncertain provenance: never use them as
    # historical pricing. Current validated definitions are explicitly labelled.
    for resource in ("factories", "military_factories", "shipyards"):
        lines.append(text("pricing", resource=format_resource_label(resource, emojis, translator=translate),
                          increment=building_base_increment(snapshot, resource)))
    lines.append(text("pricing_modifiers"))
    lines.append(text("world_war"))
    return _pages(content, lines, text)


def production_notification_pages(content, translate, emojis):
    def text(key, **values):
        return escape(translate("private_production", key, **values))

    lines = ["<b>" + text("heading") + "</b>",
             text("context", move=content["move"], country=campaign_text(content["country"], translate)),
             text("applied")]
    buildings = {"money": "factories", "divisions": "military_factories", "ships": "shipyards"}
    for change in content["changes"]:
        delta = change["applied_delta"]
        if delta == 0:
            continue
        resource = change["resource"]
        lines.append("• " + text("row",
            building=format_resource_label(buildings[resource], emojis, translator=translate),
            resource=format_resource_label(resource, emojis, translator=translate), applied=f"{delta:+d}"))
        if change["requested_delta"] != delta:
            lines.append(text("adjusted", requested=f"{change['requested_delta']:+d}", applied=f"{delta:+d}"))
    return _pages(content, lines, text)


def trigger_notification_pages(content, snapshot, translate, emojis):
    def text(key, **values):
        return escape(translate("private_trigger", key, **values))

    metadata = content["source_metadata"]
    lines = ["<b>" + text("heading") + "</b>",
             text("context", move=content["move"], country=campaign_text(content["country"], translate))]
    if disclosed_spirit(content, snapshot):
        lines.append(text("spirit", name=campaign_text(metadata["spirit"]["label"], translate)))
    else:
        lines.append(text("generic"))
    lines.extend([text("timing_" + metadata["timing"]), text("applied")])
    for change in content["changes"]:
        delta = change["applied_delta"]
        if delta == 0:
            continue
        resource = change["resource"]
        label = format_resource_label(resource, emojis, translator=translate)
        pool = ""
        if resource in MILITARY_RESOURCES:
            pool = " · " + translate("private_wt", "pool_" + change["pool"])
        lines.append(escape(f"• {label}{pool}: {delta:+d}"))
        if change["requested_delta"] != delta:
            lines.append(text("adjusted"))
    return _pages(content, lines, text)


def resolution_notification_pages(content, translate, emojis):
    def text(key, **values):
        return escape(translate("private_resolution", key, **values))

    # Only frozen affected-country rows are presented. Accepted source snapshots,
    # choices and current Trigger/Spirit definitions never grant label disclosure.
    lines = ["<b>" + text("heading") + "</b>",
             text("context", move=content["move"], country=campaign_text(content["country"], translate)),
             text("generic"), text("applied")]
    for change in content["changes"]:
        delta = change["applied_delta"]
        if delta == 0:
            continue
        resource = change["resource"]
        label = format_resource_label(resource, emojis, translator=translate)
        pool = ""
        if resource in MILITARY_RESOURCES:
            pool = " · " + translate("private_wt", "pool_" + change["pool"])
        lines.append(escape(f"• {label}{pool}: {delta:+d}"))
        if change["requested_delta"] != delta:
            lines.append(text("adjusted"))
    return _pages(content, lines, text)


def _pages(content, lines, text):
    reference = sha256(content["id"].encode()).hexdigest()[:12]
    pages = paginate_html("\n".join(lines), limit=3500)
    return [text("reference", reference=reference) + (
        " · " + text("part", part=index, total=len(pages)) if len(pages) > 1 else "")
        + "\n" + page for index, page in enumerate(pages, 1)]


class PrivateWtTelegramAdapter:
    def __init__(self, application, config):
        self.application, self.config = application, config.copy(deep=True)

    def render(self, content, db, recipient):
        state = db.snapshot()
        config = self.config.copy(deep=True)
        config.default_language = state.get("settings", {}).get("default_language", db.default_language)
        config.enable_i18n = state.get("settings", {}).get("enable_i18n", config.enable_i18n)
        manager = I18nManager(config)
        language = manager.resolve_language(state.get("players", {}).get(str(recipient), {}).get("language"))
        overrides = state.get("locale_overrides", {})
        def translate(context, key, **values):
            return manager.translate(context, key, language=language, overrides=overrides, **values)
        emojis = dict(manager.available_translations().get(language, {}).get("resource_emojis", {}))
        emojis.update(config.resource_emojis)
        return notification_pages(content, state, translate, emojis)

    async def send(self, *, chat_id, text):
        if type(chat_id) is not int or chat_id <= 0:
            raise SendFailure("permanent", "invalid_destination")
        try:
            result = await self.application.bot.send_message(
                chat_id=chat_id, text=text, parse_mode="HTML",
                read_timeout=30, write_timeout=30, connect_timeout=30, pool_timeout=30,
                # Retain PTB limiting, explicitly forbid its retry loop here.
                rate_limit_args=0)
            return result.message_id
        except InvalidToken:
            raise SendFailure("global", "unknown_acceptance") from None
        except RetryAfter as exc:
            seconds = exc.retry_after.total_seconds() if isinstance(exc.retry_after, timedelta) else exc.retry_after
            raise SendFailure("rate", "rate_limited", seconds) from None
        except TimedOut:
            raise SendFailure("ambiguous", "timeout") from None
        except Forbidden as exc:
            # Only explicit Telegram evidence supports a permanent recipient fault.
            if "bot was blocked by the user" in str(exc).lower():
                raise SendFailure("permanent", "bot_blocked") from None
            if "user is deactivated" in str(exc).lower():
                raise SendFailure("permanent", "invalid_destination") from None
            raise SendFailure("global", "unknown_acceptance") from None
        except BadRequest as exc:
            message = str(exc).lower()
            if "chat not found" in message or "user not found" in message:
                raise SendFailure("permanent", "invalid_destination") from None
            if "can't parse entities" in message or "message is too long" in message or "message text is empty" in message:
                raise SendFailure("rendering", "rendering_invalid") from None
            raise SendFailure("ambiguous", "unknown_acceptance") from None
        except NetworkError:
            # PTB NetworkError does not prove absence of server acceptance.
            raise SendFailure("ambiguous", "connection_lost") from None
        except Exception:
            raise SendFailure("ambiguous", "unknown_acceptance") from None
