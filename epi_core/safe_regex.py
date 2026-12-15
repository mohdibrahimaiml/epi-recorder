"""Timeout-bounded regex for *user-supplied* patterns.

User rulebooks and custom redaction patterns are untrusted input: with the
stdlib ``re`` a pattern like ``(a|aa)+$`` against attacker-controlled tool
output backtracks forever and hangs sealing. The ``regex`` module supports
a per-call ``timeout=``; a timeout is raised as :class:`PatternTimeout` so
callers can fail closed (``not_checked`` for policy, whole-value redaction
for secrets) instead of hanging. Built-in reviewed patterns stay on ``re``.

Belt and braces: inputs are also bounded to the first
:data:`MAX_PATTERN_INPUT` characters before a user pattern is applied.

``regex`` is a core dependency, but the backward-compatibility gate runs
HEAD code against last-release dependencies, so the import is optional:
without it, compilation falls back to stdlib ``re`` (no timeout available)
rather than crashing the import.
"""

from __future__ import annotations

import re as _re

try:
    import regex as _regex
except ImportError:  # pragma: no cover - exercised only on old dep sets
    _regex = None  # type: ignore[assignment]

MAX_PATTERN_INPUT = 1024 * 1024
DEFAULT_TIMEOUT = 1.0


class PatternTimeout(TimeoutError):
    """A user-supplied pattern exceeded its time budget on this input."""


def compile_user_pattern(pattern: str, flags: int = 0):
    """Compile a user-supplied pattern, raising ``regex.error`` if invalid."""
    if _regex is not None:
        return _regex.compile(pattern, flags)
    return _re.compile(pattern, flags)


def is_timed_pattern(pattern) -> bool:
    """True when *pattern* supports the timeout kwarg (regex module)."""
    return _regex is not None and isinstance(pattern, _regex.Pattern)


def bound_text(text: str, limit: int = MAX_PATTERN_INPUT) -> tuple[str, bool]:
    """Return ``(text[:limit], truncated)``."""
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def search(pattern, text: str, timeout: float | None = None):
    """``pattern.search`` on the bounded text, raising PatternTimeout.

    ``timeout=None`` reads :data:`DEFAULT_TIMEOUT` at call time (not def
    time), so tests and operators can monkeypatch the module constant."""
    if timeout is None:
        timeout = DEFAULT_TIMEOUT
    bounded, _truncated = bound_text(text)
    if is_timed_pattern(pattern):
        try:
            return pattern.search(bounded, timeout=timeout)
        except TimeoutError as exc:
            raise PatternTimeout(str(exc) or "pattern timed out") from exc
    return pattern.search(bounded)


def sub_with_timeout(pattern, repl, text: str, timeout: float | None = None):
    """``pattern.sub`` on the bounded text, raising PatternTimeout.

    ``timeout=None`` reads :data:`DEFAULT_TIMEOUT` at call time."""
    if timeout is None:
        timeout = DEFAULT_TIMEOUT
    bounded, _truncated = bound_text(text)
    if is_timed_pattern(pattern):
        try:
            return pattern.sub(repl, bounded, timeout=timeout)
        except TimeoutError as exc:
            raise PatternTimeout(str(exc) or "pattern timed out") from exc
    return pattern.sub(repl, bounded)
