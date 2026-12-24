"""
EPI Trust Layer — Runtime policy enforcement for AI agents.

Transforms EPI from a post-hoc evidence system into an active trust layer
that intercepts, evaluates, and enforces policies at runtime.

Usage:
    with record("agent.epi", enforce_trust=True) as epi:
        with epi.agent_run("my-agent") as agent:
            # tool calls are automatically permission-checked
            agent.tool_call("search", {"query": "..."})
"""

from __future__ import annotations

from typing import Any

from epi_recorder.trust import approval as _approval
from epi_recorder.trust.engine import EnforcementAction, RuntimePolicyEngine
from epi_recorder.trust.interceptor import TrustInterceptor
from epi_recorder.trust.context import (
    current_step_sink,
    reset_step_sink,
    set_step_sink,
)

__all__ = [
    "EnforcementAction",
    "RuntimePolicyEngine",
    "TrustInterceptor",
    "current_step_sink",
    "set_step_sink",
    "reset_step_sink",
]


def __getattr__(name: str) -> Any:
    """``ApprovalGate`` comes from EPI Approvals (see ``trust/approval.py``)."""
    if name not in _approval.PAID_NAMES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(_approval, name)
