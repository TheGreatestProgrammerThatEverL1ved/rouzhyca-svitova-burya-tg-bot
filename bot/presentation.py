"""Localized HTML and text presentation for bot models."""
from __future__ import annotations

from .campaign_localization import campaign_text

from html import escape, unescape
import re
from typing import Dict, List, Optional

from .domain.campaign_modifiers import MODIFIER_ALIASES, SUPPORTED_MODIFIER_KEYS
from .domain.building_purchase import BuildingPurchaseAssessment
from .domain.economy import assess_resource_limits
from .domain.resources import INFRASTRUCTURE_RESOURCES, MILITARY_RESOURCES, resource_value
from .i18n import I18nManager, Translator
from .models import Country, Trade
from .telegram_markdown import render_markdown_html
from .player_presentation import manual_marker, country_label, global_label, spirit_status_label
from .utils import _format_trade_block, _resolved_resource_emojis, format_resource_label


MODIFIER_LABELS = {
    "factory_production": {"label": "Factory production"},
    "military_factory_production": {"label": "Military factory production"},
    "shipyard_production": {"label": "Shipyard production"},
    "division_cap_multiplier": {"label": "Division cap multiplier"},
    "ship_cap_multiplier": {"label": "Ship cap multiplier"},
    "factory_cost_multiplier": {"label": "Factory cost multiplier"},
    "military_factory_cost_multiplier": {
        "label": "Military factory cost multiplier",
    },
    "shipyard_cost_multiplier": {"label": "Shipyard cost multiplier"},
}


def paginate_markdown_html(description: str) -> list[str]:
    """Render untrusted Markdown as bounded, balanced Telegram HTML pages."""
    if not description:
        return [""]
    rendered = render_markdown_html(description)
    return paginate_html(rendered, limit=1800)


def paginate_html(rendered: str, *, limit: int = 3500) -> list[str]:
    """Split application-generated HTML, reserving space for reopened tags.

    Count UTF-16 units conservatively, including markup, so astral characters
    and the tags added at page boundaries cannot exceed Telegram's limit.
    """
    if not 32 <= limit <= 4096:
        raise ValueError("HTML page limit must be between 32 and 4096")

    def size(value: str) -> int:
        return len(value.encode("utf-16-le")) // 2

    def plain_pages() -> list[str]:
        plain = unescape(re.sub(r"<[^>]*>", "", rendered))
        pages, page, used = [], "", 0
        for character in plain:
            token = escape(character, quote=False)
            if used + size(token) > limit:
                pages.append(page)
                page, used = "", 0
            page += token
            used += size(token)
        return pages + ([page] if page else []) or [""]

    tokens = re.findall(r"<[^>]*>|&(?:#[0-9]+|#x[0-9a-fA-F]+|[A-Za-z]+);|.",
                        rendered, flags=re.DOTALL)
    pages = []
    current = ""
    used = 0
    open_tags: list[tuple[str, str]] = []
    for token in tokens:
        next_tags = list(open_tags)
        tag = re.match(r"<(/?)([A-Za-z][A-Za-z0-9]*)\b", token)
        if tag:
            name = tag.group(2).lower()
            if tag.group(1):
                if next_tags and next_tags[-1][0] == name:
                    next_tags.pop()
            elif not token.endswith("/>") and name not in {"br", "hr"}:
                next_tags.append((name, token))
        closing = "".join(f"</{name}>" for name, _ in reversed(next_tags))
        if used + size(token) + size(closing) > limit:
            pages.append(current + "".join(f"</{name}>" for name, _ in reversed(open_tags)))
            current = "".join(opening for _, opening in open_tags)
            used = size(current)
        if used + size(token) + size(closing) > limit:
            # An exceptionally long link or deeply nested formatting envelope
            # cannot fit; retain all visible text in escaped, bounded pages.
            return plain_pages()
        current += token
        used += size(token)
        open_tags = next_tags
    if current:
        pages.append(current)
    return pages or [""]


def modifier_label(modifier: str, translator: Optional[Translator] = None) -> str:
    canonical = MODIFIER_ALIASES.get(modifier, modifier)
    meta = MODIFIER_LABELS.get(canonical, {})
    default = meta.get("label") or canonical.replace("_", " ").title()
    label = (
        translator("modifiers", canonical, default=default)
        if translator is not None
        else default
    )
    emoji = None
    if translator:
        translated = translator("modifier_emojis", canonical)
        if translated and translated != canonical:
            emoji = translated
    return f"{emoji} {label}" if emoji else label


_RESOURCE_LIMIT_TEXT = {
    'heading': 'Resource Limits',
    'balance': 'Current balance: {current}',
    'regular': 'Regular: {current}',
    'pools': 'Cap-exempt: {exempt}; total strength: {total}',
    'disabled': 'Resource disabled; saved limits still apply to its regular balance.',
    'min': 'Fixed minimum: {value} — {source}',
    'max': 'Fixed maximum: {value} — {source}',
    'override': 'Country setting overrides the matching global bound.',
    'country': 'Country-specific setting.',
    'global': 'Global policy (inherited).',
    'ratio': 'Inherited global ratio: {base} {balance} × {ratio} × {multiplier} cap multiplier → ceiling {maximum}',
    'projected': '{base}: saved balance {current}; ratio uses {balance} after preceding limits, in enforcement order.',
    'range': 'Effective minimum: {minimum}; current ceiling: {maximum}',
    'unbounded': 'unbounded',
    'regular_headroom': 'Regular headroom: {value}',
    'headroom': 'Headroom: {value}',
    'above': 'Saved balance exceeds the current ceiling by {value}; viewing does not adjust it.',
    'below': 'Saved balance is below the minimum by {value}; viewing does not adjust it.',
    'ordering': 'The ceiling is tighter than the minimum; enforcement applies the minimum first, then the ceiling.',
    'admin': 'Authorized Admins can edit global policy and country fixed overrides. Clearing an override restores the global bound.',
    'dynamic': 'Ratio ceilings use the tightest result and change with their base resources and effective military cap multipliers. Headroom is not purchase affordability.',
    'infrastructure': 'Infrastructure has a built-in zero floor, applied after configured bounds.',
}


def describe_building_purchases(
    assessments: list[BuildingPurchaseAssessment], labels: dict[str, str],
    translator: Translator,
) -> str:
    """Private purchase information; escape templates as well as interpolated data."""
    lines = ["<b>" + escape(translator(
        "country_purchase", "heading", default="Buy one building")) + "</b>"]
    for item in assessments:
        label = escape(labels[item.resource])
        if item.unit_price is not None:
            label += " — " + str(item.unit_price)
        if item.status == "available":
            reason = translator("country_purchase", "available", default="Available.")
        elif item.status == "disabled":
            reason = translator("country_purchase", "disabled",
                                default="Disabled by the current country configuration.")
        elif item.status == "insufficient":
            reason = translator("country_purchase", "insufficient", money=item.money,
                                default="Insufficient funds; current money {money}.")
        elif item.status == "capped" and item.ceiling is not None and item.current >= item.ceiling:
            reason = translator("country_purchase", "cap_reached", current=item.current,
                                maximum=item.ceiling,
                                default="Building cap reached or exceeded ({current} / {maximum}; ceiling after payment).")
        elif item.status == "capped":
            reason = translator("country_purchase", "cap_prevents",
                                default="Resource limits prevent adding one building.")
        else:
            reason = translator("country_purchase", "unpriced",
                                default="Price unavailable: no valid current purchase price.")
        lines.append("• " + label + ": " + escape(reason))
        if item.wt_surcharge and item.unit_price is not None:
            lines.append(escape(translator(
                "country_purchase", "wt_price", base=str(item.base_price).removesuffix(".0"),
                surcharge=item.wt_surcharge, price=item.unit_price,
                default="Base {base} + current WT surcharge {surcharge}, then price modifiers and rounding → {price}.")))
    lines.append(escape(translator(
        "country_purchase", "live_note",
        default="Availability is for one building now; checked again when buying. WT surcharges apply while tension qualifies, separately from one-time threshold effects.")))
    return "\n".join(lines)


def describe_resource_limits(
    country: Country, global_caps: dict, effective_modifiers: Dict[str, float],
    resource_emojis: Optional[Dict[str, str]], translator: Optional[Translator],
) -> str:
    record = {"resources": country.resources, "extra_resources": country.extra_resources,
              "resource_caps": country.resource_caps, "modifiers": country.modifiers}
    limits = assess_resource_limits(record, global_caps, effective_modifiers)
    if not limits:
        return ""

    def message(key, **values):
        default = _RESOURCE_LIMIT_TEXT[key]
        return (translator("country", "limits_" + key, default=default, **values)
                if translator else default.format(**values))

    def text(key, **values):
        # Escape the completed message, including translated templates and names.
        return escape(message(key, **values))

    def resource_label(resource):
        return format_resource_label(resource, resource_emojis, translator=translator)

    lines = ["<b>" + text("heading") + "</b>"]
    for limit in limits:
        resource = limit.resource
        military = resource in MILITARY_RESOURCES
        lines.append("• <b>" + escape(resource_label(resource)) + "</b>: "
                     + text("regular" if military else "balance", current=limit.current))
        if military:
            exempt = country.cap_exempt.get(resource, 0)
            lines.append(text("pools", exempt=exempt, total=limit.current + exempt))
        if resource in country.disabled_resources:
            lines.append(text("disabled"))
        for bound, value in (("min", limit.minimum), ("max", limit.fixed_maximum)):
            if value is None:
                continue
            local = country.resource_caps.get(resource, {}).get(bound) not in (None, "")
            default = global_caps.get(resource, {}).get(bound)
            source = ("override" if default not in (None, "") else "country") if local else "global"
            lines.append(text(bound, value=value, source=message(source)))
        for ratio in limit.ratios:
            # Values reflect preceding cap operations in the authoritative order.
            lines.append(text("ratio", base=resource_label(ratio.resource), balance=ratio.balance,
                              ratio=str(ratio.ratio), multiplier=str(ratio.multiplier),
                              maximum=ratio.maximum))
            if ratio.balance != resource_value(record, ratio.resource):
                lines.append(text("projected", base=resource_label(ratio.resource),
                                  current=resource_value(record, ratio.resource), balance=ratio.balance))
        lines.append(text("range", minimum=limit.floor if limit.floor is not None else message("unbounded"),
                          maximum=limit.ceiling if limit.ceiling is not None else message("unbounded")))
        if resource in INFRASTRUCTURE_RESOURCES:
            lines.append(text("infrastructure"))
        if limit.maximum is not None:
            lines.append(text("regular_headroom" if military else "headroom", value=limit.headroom))
            if limit.current > limit.ceiling:
                lines.append(text("above", value=limit.current - limit.ceiling))
        if limit.minimum is not None and limit.current < limit.minimum:
            lines.append(text("below", value=limit.minimum - limit.current))
        if limit.minimum is not None and limit.maximum is not None and limit.minimum > limit.maximum:
            lines.append(text("ordering"))
    lines.append(text("admin"))
    if any(limit.ratios for limit in limits):
        lines.append(text("dynamic"))
    return "\n".join(lines) + "\n\n"


def describe_country(
    country: Country,
    global_vars: Dict[str, int],
    *,
    resource_emojis: Optional[Dict[str, str]] = None,
    translator: Optional[Translator] = None,
    i18n: Optional[I18nManager] = None,
    language: Optional[str] = None,
    effective_modifiers: Optional[Dict[str, float]] = None,
    visible_spirits: Optional[List[dict]] = None,
    modifier_breakdown: str = "",
    global_caps: Optional[dict] = None,
) -> str:
    if translator is None and i18n is not None:
        translator = i18n.get_translator(language)

    def label(context: str, key: str, default: str) -> str:
        if translator:
            value = translator(context, key)
            if value != key:
                return value
        return default

    none_label = label("general", "none", "None")
    goal_text = escape(campaign_text(country.national_goal, translator)) if country.national_goal else none_label
    description_value = campaign_text(country.description, translator).strip()
    description_text = render_markdown_html(description_value) if description_value else none_label
    resource_lines = []
    for key, value in country.all_resources().items():
        if key in {"divisions", "ships"}:
            exempt = country.cap_exempt.get(key, 0)
            if exempt:
                pool_text = label("country", "military_pool_breakdown",
                                  "{regular} regular + {exempt} cap-exempt")
                value = f"{value + exempt} ({pool_text.format(regular=value, exempt=exempt)})"
        resource_lines.append(
            f"{escape(format_resource_label(key, resource_emojis, translator=translator))}: {value}"
        )
    disabled_entries = [
        f"{escape(format_resource_label(name, resource_emojis, translator=translator))} (<code>{escape(name)}</code>)"
        for name in sorted(country.disabled_resources)
    ]
    disabled_text = ", ".join(disabled_entries) if disabled_entries else none_label
    values = effective_modifiers if effective_modifiers is not None else {
        key: country.modifiers.get(key, country.modifiers.get("income_multiplier", 1)
                                   if key == "factory_production" else 1)
        for key in SUPPORTED_MODIFIER_KEYS
    }
    modifiers = "\n".join(
        f"<b>{escape(modifier_label(key, translator))}</b>: ×{value:g}"
        for key, value in values.items() if value != 1
    )
    modifier_section = (f"<b>{label('country', 'modifiers_heading', 'Modifiers')}</b>:\n{modifiers}\n\n"
                        if modifiers else "")
    if modifier_breakdown:
        modifier_section = modifier_breakdown + "\n\n"
    limit_section = (describe_resource_limits(country, global_caps, values, resource_emojis, translator)
                     if global_caps is not None else "")
    globals_text = "\n".join(
        f"{escape(global_label(key, translator) if translator else key.replace('_', ' ').title())}: {value}"
        for key, value in global_vars.items()
    )
    spirits_text = ""
    if visible_spirits is None:
        visible_spirits = [dict(name=s.name, active=True, manual_action=s.manual_action)
                           for s in country.active_spirits]
    if visible_spirits:
        names = "\n".join(
            f"• {escape(campaign_text(spirit['name'], translator))} — "
            f"{escape(spirit_status_label(spirit['active'], translator))}{manual_marker(spirit)}"
            for spirit in visible_spirits)
        spirits_text = (f"\n\n<b>{escape(label('country_view', 'spirits_heading', 'National Spirits'))}</b>:\n"
                        f"{names}\n" + escape(label('country_view', 'spirits_details_hint',
                            'Open National Spirits and choose a Spirit to read its complete rules.')))
    return (
        f"{escape(country.flag)} <b>{escape(country_label(country.name, {}, translator, flag=False) if translator else country.name)}</b>\n\n"
        f"<b>{label('country', 'national_goal_heading', 'National Goal')}</b>: {goal_text}\n\n"
        f"<b>{label('country', 'description_heading', 'Description')}</b>:\n{description_text}\n\n"
        f"<b>{label('country', 'trade_access', 'Trade access')}</b>: "
        f"{label('country', 'trade_allowed' if country.can_trade else 'trade_blocked', 'Allowed' if country.can_trade else 'Blocked')}\n\n"
        f"<b>{label('country', 'resources_heading', 'Resources')}</b>:\n"
        + "\n".join(resource_lines)
        + "\n\n"
        f"<b>{label('country', 'disabled_resources_heading', 'Disabled Resources')}</b>: {disabled_text}\n\n"
        f"{limit_section}{modifier_section}"
        f"<b>{label('country', 'global_variables_heading', 'Global Variables')}</b>:\n{globals_text}"
        f"{spirits_text}"
    )


def format_trade_summary(
    trade: Trade,
    *,
    country_flags: Optional[Dict[str, str]] = None,
    player_names: Optional[Dict[int, str]] = None,
    resource_emojis: Optional[Dict[str, str]] = None,
    translator: Optional[Translator] = None,
    i18n: Optional[I18nManager] = None,
    language: Optional[str] = None,
) -> str:
    country_flags = country_flags or {}
    player_names = player_names or {}
    emoji_map = _resolved_resource_emojis(resource_emojis)
    if translator is None and i18n is not None:
        translator = i18n.get_translator(language)

    def translate(context: str, key: str, default: str, **kwargs: object) -> str:
        if translator:
            value = translator(context, key, **kwargs)
            if value != key:
                return value
        if kwargs:
            try:
                return default.format(**kwargs)
            except (KeyError, IndexError):
                return default
        return default

    trade_title = translate("trade_summary", "title", "Trade #{trade_id}", trade_id=trade.trade_id)
    if trade.trade_type == "peace":
        type_label = translate("trade_summary", "type_peace", "🕊️ Peace deal")
    elif trade.trade_type == "silent":
        type_label = translate("trade_summary", "type_silent", "🤫 Silent trade")
    else:
        type_label = translate("trade_summary", "type_standard", "🤝 Standard trade")
    type_line = translate("trade_summary", "type_line", "Type: {trade_type}", trade_type=type_label)
    countries_line = translate(
        "trade_summary",
        "countries_line",
        "{from_flag} {from_country} ⇄ {to_flag} {to_country}",
        from_flag=country_flags.get(trade.from_country, "🏳️"),
        from_country=campaign_text(trade.from_country, translator),
        to_flag=country_flags.get(trade.to_country, "🏳️"),
        to_country=campaign_text(trade.to_country, translator),
    )
    header = f"{trade_title}\n{countries_line}\n{type_line}"
    offer_sections = [
        _format_trade_block(
            trade.from_country,
            trade.offer_from,
            country_flags=country_flags,
            resource_emojis=emoji_map,
            translator=translator,
        ),
        _format_trade_block(
            trade.to_country,
            trade.offer_to,
            country_flags=country_flags,
            resource_emojis=emoji_map,
            translator=translator,
        ),
    ]
    no_players_label = translate("trade_summary", "no_players", "No players")
    signature_lines: List[str] = []
    for country, players in trade.signatures.items():
        entries = [
            f"{'✅' if signed else '❌'} {player_names.get(player_id, str(player_id))}"
            for player_id, signed in players.items()
        ]
        if not entries:
            entries.append(no_players_label)
        signature_lines.append(f"{country_flags.get(country, '🏳️')} {campaign_text(country, translator)}: " + ", ".join(entries))

    body = "\n\n".join(offer_sections)
    signature_text = "\n".join(signature_lines)
    if signature_text:
        signatures_heading = translate("trade_summary", "signatures_label", "Signatures:")
        return f"{header}\n\n{body}\n\n{signatures_heading}\n{signature_text}"
    return f"{header}\n\n{body}"
