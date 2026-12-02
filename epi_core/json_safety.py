"""Make a captured payload safe for RFC 8785 (JCS) without losing it.

The canonicaliser signs with JSON Canonicalization Scheme, which represents
numbers as IEEE-754 doubles. An integer outside ±(2**53 - 1) has no exact
double, so ``rfc8785.dumps`` raises ``IntegerDomainError`` — and because that
happens while the caller is inside ``session.log(...)``, it used to abort the
program the recorder was supposed to observe. Nanosecond timestamps, database
ids and social-media-style ids all reach that range easily.

``make_json_safe`` rewrites only the values JCS cannot represent, into tagged
objects that JCS can:

    {"$number": "9007199254740992"}     # int outside the double range
    {"$number": "NaN"}                  # non-finite float
    {"$bytes": "<base64>"}              # bytes, which JSON cannot hold at all

The exact digits survive, the file stays plain JSON, and an ordinary verifier
that knows nothing about EPI still hashes it correctly because by the time the
value is hashed it is an ordinary object. Anything already representable is
returned untouched (same object, no copy), so this costs one walk per step.

The tag is a JSON object, not a string prefix, so ``"9007199254740992"`` and
``9007199254740992`` cannot collide: they canonicalise to different bytes.
"""

from __future__ import annotations

import base64
import math
from typing import Any

# Largest integer a JSON number can hold exactly as an IEEE-754 double.
MAX_SAFE_INTEGER = 2**53 - 1

_NON_FINITE = {
    "nan": "NaN",
    "inf": "Infinity",
    "-inf": "-Infinity",
}


def _safe_int(value: int) -> Any:
    if -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
        return value
    return {"$number": str(value)}


def _safe_float(value: float) -> Any:
    if math.isfinite(value):
        return value
    tag = _NON_FINITE["nan" if math.isnan(value) else ("inf" if value > 0 else "-inf")]
    return {"$number": tag}


def _safe_key(key: Any) -> str:
    if isinstance(key, str):
        return key
    if isinstance(key, bool):
        return "true" if key else "false"
    if key is None:
        return "null"
    return str(key)


def make_json_safe(value: Any) -> Any:
    """Return ``value`` with anything JCS cannot encode replaced by a tag.

    Scalars that are already representable are returned unchanged, and
    containers are rebuilt only when a child changed, so a plain payload is
    returned as the same object.
    """
    if isinstance(value, bool):
        # bool is an int subclass; leave it alone.
        return value
    if isinstance(value, int):
        return _safe_int(value)
    if isinstance(value, float):
        return _safe_float(value)
    if isinstance(value, (bytes, bytearray)):
        return {"$bytes": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, dict):
        changed = False
        out: dict[str, Any] = {}
        for key, item in value.items():
            safe_key = _safe_key(key)
            safe_item = make_json_safe(item)
            if safe_key != key or safe_item is not item:
                changed = True
            out[safe_key] = safe_item
        return out if changed else value
    if isinstance(value, (list, tuple)):
        changed = False
        items = []
        for item in value:
            safe_item = make_json_safe(item)
            if safe_item is not item:
                changed = True
            items.append(safe_item)
        if not changed:
            return value
        return items
    if isinstance(value, (set, frozenset)):
        # Sets have no order; sort so the same payload signs the same bytes.
        return [make_json_safe(item) for item in sorted(value, key=repr)]
    return value
