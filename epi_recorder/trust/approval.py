"""Where a person's approval attaches to the free policy engine.

Asking a person before an action and signing the answer is EPI Approvals, in the
licensed epi-enterprise package. The policy engine and :class:`TrustInterceptor`
stay free and take its ``ApprovalGate``. ``epi verify`` checks what it wrote for
everybody, free and offline.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

logger = logging.getLogger("epi.approval")

PAID_NAMES = ("ApprovalGate", "PreActionApprovalBlocked", "PreActionGrant")


def __getattr__(name: str) -> Any:
    """``ApprovalGate`` and its friends, when epi-enterprise is installed."""
    if name not in PAID_NAMES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    try:
        from epi_enterprise.approvals import gate
    except ImportError as exc:
        raise ImportError(
            f"{name} is in EPI Approvals, part of the licensed epi-enterprise package. "
            "Install or update that package. See https://epilabs.org/plans"
        ) from exc
    return getattr(gate, name)


def auto_approve_enabled() -> bool:
    return os.environ.get("EPI_AUTO_APPROVE", "0") == "1"


def warn_auto_approve() -> None:
    if auto_approve_enabled():
        message = (
            "EPI_AUTO_APPROVE=1: approvals are recorded as 'auto (not a person)' "
            "and never count as human. Use only for tests/dev."
        )
        logger.warning(message)
        print(f"[EPI] WARNING: {message}", file=sys.stderr)
