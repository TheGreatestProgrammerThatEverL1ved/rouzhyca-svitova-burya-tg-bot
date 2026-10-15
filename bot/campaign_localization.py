"""Read-only campaign prose localization using per-database stable locale keys.

The English catalogue also identifies immutable source text in accepted requests
and history. An Admin's changed prose falls back to the stored value until an
explicit catalogue entry is authored for it. No gameplay identity is translated.
"""
from typing import Mapping


def campaign_text(value, translate):
    """Resolve one authored display field; ordinary campaigns keep stored prose."""
    if not isinstance(value, str) or translate is None:
        return value
    return translate("campaign", value, default=value)


def campaign_key(value: str, overrides: Mapping) -> str:
    catalogue = overrides.get("en", {}).get("campaign", {})
    return next((key for key, source in catalogue.items() if source == value), value)
