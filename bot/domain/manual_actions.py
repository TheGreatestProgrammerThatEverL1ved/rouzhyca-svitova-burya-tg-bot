"""Optional localized operator instructions; never executed as effects."""
from collections.abc import Mapping


def normalize_manual_action(value):
    """Validate without rewriting persisted narrative text."""
    if value is None or value == {}:
        return {}
    if (not isinstance(value, Mapping) or set(value) != {"en", "uk"}
            or any(not isinstance(text, str) or not text.strip() or len(text) > 2000 for text in value.values())):
        raise ValueError("manual_action requires nonempty EN and UK text (up to 2000 characters each)")
    return dict(value)


def recover_manual_action(value):
    """Invalid optional presentation metadata is absent, not a broken mechanic.

    Authoring must still use the strict validator. Recovery and presentation of
    immutable source snapshots can ignore malformed metadata without inventing text.
    """
    try:
        return normalize_manual_action(value)
    except ValueError:
        return {}


def parse_manual_action(text):
    if text.strip().casefold() in {"clear", "none"}:
        return {}
    values = {}
    language = None
    for line in text.splitlines():
        if line.startswith(("uk:", "en:")):
            language = line[:2]
            if language in values:
                raise ValueError("duplicate language")
            values[language] = line[3:].strip()
        elif language:
            values[language] += "\n" + line
        else:
            raise ValueError("start each language with uk: or en:")
    return normalize_manual_action({language: value.strip() for language, value in values.items()})
