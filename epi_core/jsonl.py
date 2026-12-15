"""The one place JSON-lines splitting and writing lives.

JSONL lines are separated by ``"\\n"`` only. ``str.splitlines()`` must not
be used on JSONL text: it also splits on U+2028, U+2029, U+0085, ``\\x0b``,
``\\x0c``, ``\\x1c``-``\\x1e`` and ``\\r``, so a step whose text contains one
of those characters becomes several broken lines and fails verification.

Writers escape raw U+2028/U+2029/U+0085 in the serialized line (as
``\\u2028``/``\\u2029``/``\\u0085``) so new files never contain them raw,
while readers accept both the raw and escaped forms — they parse to the
same string, so step hashes (computed over parsed values) are unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

_ESCAPES = (
    ("\u2028", "\\u2028"),
    ("\u2029", "\\u2029"),
    ("\u0085", "\\u0085"),
)


def iter_jsonl_lines(text: str) -> Iterator[str]:
    """Yield the non-blank lines of *text*, splitting on ``"\\n"`` only.

    One trailing ``"\\r"`` is stripped from each line (Windows files), and
    lines that are empty after ``strip()`` are skipped.
    """
    for raw in text.split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        if line.strip():
            yield line


def iter_jsonl_records(text: str) -> Iterator[Any]:
    """Yield ``json.loads`` of each line from :func:`iter_jsonl_lines`."""
    for line in iter_jsonl_lines(text):
        yield json.loads(line)


def escape_jsonl_text(text: str) -> str:
    """Escape raw U+2028/U+2029/U+0085 in already-serialized JSON text.

    Safe on JSON text: those characters are not JSON whitespace, so they
    can only occur inside string literals, where the ``\\uXXXX`` escape
    denotes the same character.
    """
    for raw, escaped in _ESCAPES:
        text = text.replace(raw, escaped)
    return text


def dumps_jsonl_line(value: Any) -> str:
    """Serialize one JSONL line.

    Accepts a Python object (serialized with ``ensure_ascii=False``, the
    same as the existing writers) or an already-serialized JSON string
    (e.g. ``model_dump_json()`` output). The result never contains a raw
    U+2028/U+2029/U+0085.
    """
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return escape_jsonl_text(text)
