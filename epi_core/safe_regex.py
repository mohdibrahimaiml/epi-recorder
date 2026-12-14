"""Timeout-bounded regex for *user-supplied* patterns.

User rulebooks and custom redaction patterns are untrusted input: with the
stdlib ``re`` a pattern like ``(a|aa)+$`` against attacker-controlled tool
output backtracks forever and hangs sealing. The ``regex`` module supports
a per-call ``timeout=``; a timeout is raised as :class:`PatternTimeout` so
callers can fail closed (``not_checked`` for policy, whole-value redaction
for secrets) instead of hanging. Built-in reviewed patterns stay on ``re``.

Belt and braces: inputs are also bounded to the first
:data:`MAX_PATTERN_INPUT` characters before a user pattern is applied.
"""

from __future__ import annotations

import regex as _regex

MAX_PATTERN_INPUT = 1024 * 1024
DEFAULT_TIMEOUT = 1.0


class PatternTimeout(TimeoutError):
    """A user-supplied pattern exceeded its time budget on this input."""


def compile_user_pattern(pattern: str, flags: int = 0) -> _regex.Pattern:
    """Compile a user-supplied pattern, raising ``regex.error`` if invalid."""
    return _regex.compile(pattern, flags)


def bound_text(text: str, limit: int = MAX_PATTERN_INPUT) -> tuple[str, bool]:
    """Return ``(text[:limit], truncated)``."""
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def search(pattern: _regex.Pattern, text: str, timeout: float = DEFAULT_TIMEOUT):
    """``pattern.search`` on the bounded text, raising PatternTimeout."""
    bounded, _truncated = bound_text(text)
    try:
        return pattern.search(bounded, timeout=timeout)
    except TimeoutError as exc:
        raise PatternTimeout(str(exc) or "pattern timed out") from exc


def sub_with_timeout(pattern, repl, text: str, timeout: float = DEFAULT_TIMEOUT):
    """``pattern.sub`` on the bounded text, raising PatternTimeout."""
    bounded, _truncated = bound_text(text)
    try:
        return pattern.sub(repl, bounded, timeout=timeout)
    except TimeoutError as exc:
        raise PatternTimeout(str(exc) or "pattern timed out") from exc
