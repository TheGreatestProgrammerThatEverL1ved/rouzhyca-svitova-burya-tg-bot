"""Bounded authoring examples using synthetic values only, never runtime records."""
from __future__ import annotations

from html import escape
import re
from string import Formatter

from ..i18n import Translator

_FORMATTER = Formatter()


def template_fields(template: str) -> set[tuple[str, str, str | None]]:
    """Recognize simple named fields and keep their exact formatting contract."""
    fields = set()
    for _, name, spec, conversion in _FORMATTER.parse(template):
        if name is None:
            continue
        # Attribute/index traversal and nested specs cannot be sampled without
        # inventing object contracts. Bound widths before calling str.format.
        if (not name.isidentifier() or len(spec) > 40
                or "{" in spec or "}" in spec or conversion not in (None, "s", "r", "a")
                or any(int(number) > 200 for number in re.findall(r"\d+", spec))):
            raise ValueError("unsupported placeholder")
        fields.add((name, spec, conversion))
    return fields


def render_example(template: str, translate: Translator) -> tuple[str, str]:
    """Return recognized literal fields and a sample, or raise a safe ValueError."""
    fields = template_fields(template)
    values = {}
    for name, spec, conversion in sorted(fields, key=repr):
        if spec and spec[-1] in "bcdoxXn":
            value = 12
        elif spec and spec[-1] in "eEfFgG%":
            value = 12.5
        else:
            value = translate("edit_texts", "synthetic_value", name=name)
        values[name] = value
    try:
        result = template.format(**values)
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, OverflowError):
        raise ValueError("unsupported formatting") from None
    labels = ", ".join("{" + name + ("!" + conv if conv else "")
                       + (":" + spec if spec else "") + "}"
                       for name, spec, conv in sorted(fields, key=repr))
    return labels, result


def compatible_template(template: str, default: str, translate: Translator) -> bool:
    try:
        fields = template_fields(template)
        if default and fields != template_fields(default):
            return False
        render_example(template, translate)
    except ValueError:
        return False
    return True


def literal(text: str, budget: int = 480) -> str:
    """Escape before bounding, without cutting an HTML entity or UTF-16 pair."""
    parts = []
    used = 0
    for char in text:
        part = escape(char)
        size = len(part.encode("utf-16-le")) // 2
        if used + size > budget - 1:
            return "".join(parts) + "…"
        parts.append(part)
        used += size
    return "".join(parts)


def preview_guidance(translate: Translator, language: str, key: str,
                     default: str, override: str | None) -> str:
    """Literal templates remain visible even when an existing override is invalid."""
    lines = [translate("edit_texts", "preview_identity", language_label=literal(language, 40),
                       text_key=literal(key, 180)),
             translate("edit_texts", "detail_default"),
             f"<pre>{literal(default)}</pre>"]
    if override is not None:
        lines.extend([translate("edit_texts", "active_override"),
                      f"<pre>{literal(override)}</pre>"])
    active = override if override is not None else default
    try:
        labels, example = render_example(active, translate)
        if not compatible_template(active, default, translate):
            raise ValueError("incompatible placeholders")
        lines.extend([translate("edit_texts", "placeholders", fields=literal(labels or '—', 400)),
                      translate("edit_texts", "example_heading"),
                      f"<pre>{literal(example)}</pre>"])
    except ValueError:
        try:
            labels = ", ".join("{" + name + "}" for name, _, _ in sorted(template_fields(default), key=repr))
        except ValueError:
            labels = "—"
        lines.extend([translate("edit_texts", "placeholders", fields=literal(labels or '—', 400)),
                      translate("edit_texts", "placeholder_problem")])
    lines.append(translate("edit_texts", "preview_help"))
    return "\n".join(lines)
