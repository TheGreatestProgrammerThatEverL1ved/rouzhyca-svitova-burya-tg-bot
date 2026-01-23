"""Core models for the Telegram strategy bot."""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
import re
from typing import Dict, List, Optional, TYPE_CHECKING

from markdown import markdown as render_markdown

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .i18n import I18nManager, Translator

DEFAULT_TRADABLE_RESOURCES = [
    "money",
    "steel",
    "oil",
    "divisions",
    "ships",
]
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
MODIFIER_ALIASES = {"income_multiplier": "factory_production"}


def render_markdown_html(text: str) -> str:
    if not text:
        return ""
    html = render_markdown(text, extensions=["extra"], output_format="xhtml")
    html = html.replace("<strong>", "<b>").replace("</strong>", "</b>")
    html = html.replace("<em>", "<i>").replace("</em>", "</i>")
    html = html.replace("<pre><code>", "<pre>").replace("</code></pre>", "</pre>")
    html = re.sub(r"<h[1-6]>(.*?)</h[1-6]>", r"<b>\1</b>", html, flags=re.DOTALL)
    html = re.sub(r"</?(ul|ol)>", "", html)
    html = html.replace("<li>", "• ").replace("</li>", "\n")
    html = html.replace("</p>\n<p>", "\n\n").replace("</p><p>", "\n\n")
    html = html.replace("<p>", "").replace("</p>", "")
    html = html.replace("<br />", "\n").replace("<br/>", "\n").replace("<br>", "\n")
    html = re.sub(r"\n{3,}", "\n\n", html)
    return html.strip()


def modifier_label(modifier: str, translator: Optional["Translator"] = None) -> str:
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
BASE_RESOURCES = [
    "money",
    "happiness",
    "factories",
    "military_factories",
    "shipyards",
    "divisions",
    "ships",
    "steel",
    "oil",
]


@dataclass
class Deal:
    id: str
    label: str
    resource: str
    price_per_unit: int
    max_per_move: int


@dataclass
class Country:
    name: str
    flag: str
    resources: Dict[str, int]
    national_goal: str = ""
    description: str = ""
    extra_resources: Dict[str, int] = field(default_factory=dict)
    disabled_resources: List[str] = field(default_factory=list)
    modifiers: Dict[str, float] = field(default_factory=dict)
    players: List[int] = field(default_factory=list)
    deals: List[Deal] = field(default_factory=list)

    def all_resources(self, *, include_disabled: bool = False) -> Dict[str, int]:
        disabled = set(self.disabled_resources)
        if include_disabled:
            base = dict(self.resources)
            extras = dict(self.extra_resources)
        else:
            base = {key: value for key, value in self.resources.items() if key not in disabled}
            extras = {
                key: value for key, value in self.extra_resources.items() if key not in disabled
            }
        base.update(extras)
        return base

    def describe(
        self,
        global_vars: Dict[str, int],
        *,
        resource_emojis: Optional[Dict[str, str]] = None,
        translator: Optional["Translator"] = None,
        i18n: Optional["I18nManager"] = None,
        language: Optional[str] = None,
    ) -> str:
        from .utils import format_resource_label  # local import to avoid circular dependency

        if translator is None and i18n is not None:
            translator = i18n.get_translator(language)

        def _label(context: str, key: str, default: str) -> str:
            if translator:
                value = translator(context, key)
                if value != key:
                    return value
            return default

        goal_heading = _label("country", "national_goal_heading", "National Goal")
        description_heading = _label("country", "description_heading", "Description")
        resources_heading = _label("country", "resources_heading", "Resources")
        disabled_heading = _label("country", "disabled_resources_heading", "Disabled Resources")
        modifiers_heading = _label("country", "modifiers_heading", "Modifiers")
        globals_heading = _label("country", "global_variables_heading", "Global Variables")
        none_label = _label("general", "none", "None")

        def _global_label(key: str) -> str:
            default = key.replace("_", " ").title()
            if translator:
                value = translator("global_variables", key)
                if value != key:
                    return value
            return default

        goal_text = escape(self.national_goal) if self.national_goal else none_label
        description_value = self.description.strip()
        description_text = (
            render_markdown_html(description_value) if description_value else none_label
        )
        resource_lines = [
            f"{escape(format_resource_label(key, resource_emojis, translator=translator))}: {value}"
            for key, value in self.all_resources().items()
        ]
        disabled_entries = [
            f"{escape(format_resource_label(name, resource_emojis, translator=translator))} (<code>{escape(name)}</code>)"
            for name in sorted(self.disabled_resources)
        ]
        disabled_text = ", ".join(disabled_entries) if disabled_entries else none_label
        modifiers = (
            "\n".join(
                f"<b>{modifier_label(key, translator)}</b>: x{value}"
                for key, value in self.modifiers.items()
            )
            or none_label
        )
        globals_text = "\n".join(
            f"{escape(_global_label(k))}: {v}" for k, v in global_vars.items()
        )
        return (
            f"{self.flag} <b>{self.name}</b>\n\n"
            f"<b>{goal_heading}</b>: {goal_text}\n\n"
            f"<b>{description_heading}</b>:\n{description_text}\n\n"
            f"<b>{resources_heading}</b>:\n" + "\n".join(resource_lines) + "\n\n"
            f"<b>{disabled_heading}</b>: {disabled_text}\n\n"
            f"<b>{modifiers_heading}</b>:\n{modifiers}\n\n"
            f"<b>{globals_heading}</b>:\n{globals_text}"
        )


@dataclass
class Player:
    user_id: int
    country: Optional[str] = None


@dataclass
class Trade:
    trade_id: str
    from_country: str
    to_country: str
    offer_from: Dict[str, int]
    offer_to: Dict[str, int]
    signatures: Dict[str, Dict[int, bool]]
    created_at: float
    expires_at: float
    trade_type: str = "silent"
    notifications: List[Dict[str, int]] = field(default_factory=list)
    broadcasted_at: Optional[float] = None

    def mark_signature(self, user_id: int, country: str, signed: bool) -> None:
        if country not in self.signatures:
            return
        if user_id not in self.signatures[country]:
            return
        self.signatures[country][user_id] = signed

    def is_fully_signed(self) -> bool:
        return all(all(status for status in players.values()) for players in self.signatures.values())

    def summary(
        self,
        *,
        country_flags: Optional[Dict[str, str]] = None,
        player_names: Optional[Dict[int, str]] = None,
        resource_emojis: Optional[Dict[str, str]] = None,
        translator: Optional["Translator"] = None,
        i18n: Optional["I18nManager"] = None,
        language: Optional[str] = None,
    ) -> str:
        from .utils import _format_trade_block, _resolved_resource_emojis  # local import to avoid circular dependency

        country_flags = country_flags or {}
        player_names = player_names or {}
        emoji_map = _resolved_resource_emojis(resource_emojis)

        if translator is None and i18n is not None:
            translator = i18n.get_translator(language)

        def _translate(context: str, key: str, default: str, **kwargs: object) -> str:
            if translator:
                value = translator(context, key, **kwargs)
                if value != key:
                    return value
            if kwargs:
                try:
                    return default.format(**kwargs)
                except (KeyError, IndexError):  # pragma: no cover - defensive
                    return default
            return default

        trade_title = _translate(
            "trade_summary", "title", "Trade #{trade_id}", trade_id=self.trade_id
        )
        if self.trade_type == "peace":
            type_label = _translate("trade_summary", "type_peace", "🕊️ Peace deal")
        elif self.trade_type == "silent":
            type_label = _translate("trade_summary", "type_silent", "🤫 Silent trade")
        else:
            type_label = _translate("trade_summary", "type_standard", "🤝 Standard trade")
        type_line = _translate(
            "trade_summary",
            "type_line",
            "Type: {trade_type}",
            trade_type=type_label,
        )
        countries_line = _translate(
            "trade_summary",
            "countries_line",
            "{from_flag} {from_country} ⇄ {to_flag} {to_country}",
            from_flag=country_flags.get(self.from_country, "🏳️"),
            from_country=self.from_country,
            to_flag=country_flags.get(self.to_country, "🏳️"),
            to_country=self.to_country,
        )
        signatures_heading = _translate(
            "trade_summary", "signatures_label", "Signatures:"
        )
        no_players_label = _translate(
            "trade_summary", "no_players", "No players"
        )

        header = f"{trade_title}\n{countries_line}\n{type_line}"

        offer_sections = [
            _format_trade_block(
                self.from_country,
                self.offer_from,
                country_flags=country_flags,
                resource_emojis=emoji_map,
                translator=translator,
            ),
            _format_trade_block(
                self.to_country,
                self.offer_to,
                country_flags=country_flags,
                resource_emojis=emoji_map,
                translator=translator,
            ),
        ]

        signature_lines: List[str] = []
        for country, players in self.signatures.items():
            flag = country_flags.get(country, "🏳️")
            entries = []
            for player_id, signed in players.items():
                name = player_names.get(player_id, str(player_id))
                status = "✅" if signed else "❌"
                entries.append(f"{status} {name}")
            if not entries:
                entries.append(no_players_label)
            signature_lines.append(f"{flag} {country}: " + ", ".join(entries))

        body = "\n\n".join(offer_sections)
        signature_text = "\n".join(signature_lines)
        if signature_text:
            return f"{header}\n\n{body}\n\n{signatures_heading}\n{signature_text}"
        return f"{header}\n\n{body}"


__all__ = [
    "Country",
    "Player",
    "Trade",
    "DEFAULT_TRADABLE_RESOURCES",
    "BASE_RESOURCES",
]
