"""Instrumentation provenance: what the recorder actually installed.

`active_surfaces` is inferred from evidence, so an uninstrumented surface can
never appear there. This registry records the other half: which integrations
were *installed* in this process, and how strongly they enforce their boundary.

It is a process-level registry, not per-recording, because wrappers are normally
installed once at import time and may predate any ``record()`` block. Activation
is self-attestation: it says the recorder installed a wrapper, not that
application code could not bypass it. The enforcement mode is what distinguishes
"the SDK saw it" from "the traffic had to pass through a gateway".

Design contract: docs/rfcs/operation-identity-and-event-completeness.md (P2).
"""

from __future__ import annotations

import threading
from typing import Any

#: The recorder installed an in-process wrapper/adapter. Application code can
#: still bypass it (direct HTTP, a different SDK).
ENFORCEMENT_SELF_ATTESTED = "self_attested"

#: The gateway observed this traffic. Stronger than self-attestation, but only
#: for calls routed through it.
ENFORCEMENT_GATEWAY = "gateway"

#: The gateway refuses to proxy unobserved traffic (fail-closed).
ENFORCEMENT_GATEWAY_FAIL_CLOSED = "gateway_fail_closed"

#: The caller supplied the events; the sealer never saw the originating run.
ENFORCEMENT_CALLER_PROVIDED = "caller_provided"

_ENFORCEMENT_RANK = {
    ENFORCEMENT_CALLER_PROVIDED: 0,
    ENFORCEMENT_SELF_ATTESTED: 1,
    ENFORCEMENT_GATEWAY: 2,
    ENFORCEMENT_GATEWAY_FAIL_CLOSED: 3,
}

_ACTIVATIONS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()


def activate(
    surface: str,
    *,
    enforcement: str = ENFORCEMENT_SELF_ATTESTED,
    detail: str | None = None,
) -> None:
    """Record that ``surface`` was installed in this process.

    Idempotent per surface; re-activation keeps the strongest enforcement seen.
    Never raises — instrumentation must not break the application.
    """
    if not isinstance(surface, str) or not surface.strip():
        return
    name = surface.strip()
    with _LOCK:
        existing = _ACTIVATIONS.get(name)
        if existing is not None:
            current = str(existing.get("enforcement") or "")
            if _ENFORCEMENT_RANK.get(enforcement, 0) <= _ENFORCEMENT_RANK.get(current, 0):
                return
        _ACTIVATIONS[name] = {
            "surface": name,
            "enforcement": enforcement,
            "detail": detail,
        }


def snapshot() -> list[dict[str, Any]]:
    """Activated surfaces, strongest enforcement first, stable order."""
    with _LOCK:
        items = [dict(value) for value in _ACTIVATIONS.values()]
    return sorted(
        items,
        key=lambda item: (
            -_ENFORCEMENT_RANK.get(str(item.get("enforcement")), 0),
            str(item.get("surface")),
        ),
    )


def activated_surfaces() -> list[str]:
    return [str(item["surface"]) for item in snapshot()]


def weakest_enforcement(surfaces: list[str] | None = None) -> str | None:
    """The weakest enforcement among the given surfaces (default: all)."""
    items = snapshot()
    if surfaces is not None:
        wanted = set(surfaces)
        items = [item for item in items if item["surface"] in wanted]
    if not items:
        return None
    return min(
        (str(item["enforcement"]) for item in items),
        key=lambda value: _ENFORCEMENT_RANK.get(value, 0),
    )


def reset() -> None:
    """Clear the registry (tests only)."""
    with _LOCK:
        _ACTIVATIONS.clear()
