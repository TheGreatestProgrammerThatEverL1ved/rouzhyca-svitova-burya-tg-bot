"""Sanitized exception rendering for unhandled errors and their alert delivery."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sys
import traceback
from urllib.parse import quote, quote_plus


_REDACTED = "[REDACTED]"
_SECRET_KEY = re.compile(r"token|password|passwd|secret|credential|api.?key|access.?key|private.?key|authorization", re.I)
_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s<>\"']+", re.I)
_BOT_TOKEN = re.compile(r"\b\d{5,}:[A-Za-z0-9_-]{20,}\b")
_SECRET_VALUE = re.compile(
    r"\b((?:[\w-]*(?:token|password|passwd|secret|credential|api_key|access_key)[\w-]*|authorization)"
    r"[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\n,;}]+)", re.I
)
_BOT_ROOT = Path(__file__).resolve().parents[1]


def utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le", errors="replace")) // 2


def _prefix(text: str, units: int) -> str:
    return text.encode("utf-16-le", errors="replace")[:max(0, units) * 2].decode("utf-16-le", errors="ignore")


def bounded(text: str, units: int, marker: str = " … ") -> str:
    """Keep both the type/beginning and the useful tail of oversized messages."""
    if units <= 0:
        return ""
    if utf16_length(text) <= units:
        return text
    marker = _prefix(marker, min(80, units // 3))
    remaining = max(0, units - utf16_length(marker))
    head = remaining // 2
    tail = remaining - head
    ending = text.encode("utf-16-le", errors="replace")[-tail * 2:].decode("utf-16-le", errors="ignore") if tail else ""
    return _prefix(text, head) + marker + ending


class DiagnosticRedactor:
    """Remove known credentials/input before text reaches any logging handler."""

    def __init__(self, private_values=()):
        values = list(private_values)
        values.extend(value for key, value in os.environ.items() if _SECRET_KEY.search(key))
        variants = set()
        for value in {item for item in values if isinstance(item, str) and item}:
            for part in (value, value.strip(), *value.splitlines()):
                if part:
                    variants.update((part, repr(part)[1:-1], quote(part, safe=""), quote_plus(part)))
        self._values = sorted(variants, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for value in self._values:
            text = text.replace(value, _REDACTED)
        text = _URL.sub("[REDACTED_URL]", text)
        text = _BOT_TOKEN.sub(_REDACTED, text)
        text = _SECRET_VALUE.sub(lambda match: match[1] + _REDACTED, text)
        # Strip control characters while preserving traceback layout.
        return "".join(char if char in "\n\t" or ord(char) >= 32 else "�" for char in text)


def exception_signature(error: BaseException | None) -> str:
    if error is None:
        return "unknown"
    # Suppression must distinguish messages without retaining secrets in its cache/logs.
    return type(error).__name__ + ":" + hashlib.sha256(str(error).encode("utf-8", errors="replace")).hexdigest()


def _snapshot(error: BaseException) -> traceback.TracebackException:
    snapshot = traceback.TracebackException.from_exception(
        error, capture_locals=False, lookup_lines=False,
        max_group_width=sys.maxsize, max_group_depth=sys.maxsize,
    )
    pending = [snapshot]
    while pending:
        node = pending.pop()
        # Source lines can contain literal credentials; retain every location, not source/locals.
        node.stack = traceback.StackSummary.from_list([
            traceback.FrameSummary(frame.filename, frame.lineno, frame.name, line="")
            for frame in node.stack
        ])
        pending.extend(child for child in (node.__cause__, node.__context__) if child is not None)
        pending.extend(node.exceptions or ())
    return snapshot


def format_exception_details(
    error: BaseException | None, redactor: DiagnosticRedactor | None = None,
    *, limit: int | None = None, omitted: str = "[diagnostic details omitted]",
) -> str:
    if error is None:
        return "No exception information available."
    redact = redactor or DiagnosticRedactor()
    snapshot = _snapshot(error)
    full = redact("".join(snapshot.format()).strip())
    if limit is None or utf16_length(full) <= limit:
        return full

    # Budget context before formatting, keeping recent bot frames as well as the tail.
    chain = []
    node = snapshot
    while node is not None:
        chain.append(node)
        node = node.__cause__ or (node.__context__ if not node.__suppress_context__ else None)
    selected = chain[:3]
    parts = []
    remaining = limit - utf16_length(omitted) - 2
    for index, node in enumerate(selected):
        budget = remaining if index == len(selected) - 1 else remaining * 2 // 3
        remaining -= budget + 2
        description = redact("".join(node.format_exception_only()).strip())
        description = bounded(description, min(800, budget // 2), omitted)
        frames = list(node.stack)
        available = budget - utf16_length(description) - utf16_length(omitted) - 2
        picked = {}
        bot_indices = [i for i, frame in enumerate(frames) if Path(frame.filename).is_relative_to(_BOT_ROOT)]
        # Prefer the newest application frame, then the actual failure location and tail.
        priority = (bot_indices[-1:] + [len(frames) - 1]
                    + list(reversed(bot_indices[-3:])) + list(reversed(range(len(frames))))) if frames else []
        for i in dict.fromkeys(priority):
            frame = frames[i]
            line = bounded(redact(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}'), 240)
            cost = utf16_length(line) + 1
            if cost <= available:
                picked[i] = line
                available -= cost
        lines = [picked[i] for i in sorted(picked)]
        parts.append("\n".join([omitted, *lines, description]))
        if index + 1 < len(selected):
            relation = "Caused by:" if node.__cause__ is not None else "During handling of:"
            parts.append(relation)
            remaining -= utf16_length(relation) + 2
    # Newest exception first guarantees its message survives even huge chains.
    return bounded("\n\n".join(parts), limit, omitted)


def log_exception(logger, label: str, error: BaseException | None, redactor=None) -> None:
    # Explicit exception argument works outside except and never attaches raw exc_info.
    logger.error("%s\n%s", label, format_exception_details(error, redactor))
