"""
EPI Recorder Python API - User-friendly library interface.

Provides a context manager for recording EPI packages programmatically
with minimal code changes.
"""

import asyncio
import atexit
import functools
import hashlib
import json
import os
import shutil
import sys
import threading
import warnings
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, TextIO, Union
from uuid import uuid4

from cryptography.hazmat.primitives import serialization

from epi_core.capture_scope import (
    normalize_declaration,
    write_declaration,
)
from epi_core.container import (
    EPIContainer,
    EPI_CONTAINER_FORMAT_ENVELOPE,
    EPI_CONTAINER_FORMAT_LEGACY,
)
from epi_core.operation_identity import (
    make_correlation,
    new_group_id,
    new_operation_id,
)
from epi_core.jsonl import iter_jsonl_lines
from epi_core.policy import EPIPolicy
from epi_core.schemas import ManifestModel
from epi_core.time_utils import utc_now, utc_now_iso
from epi_core.workspace import RecordingWorkspaceError, create_recording_workspace
from epi_recorder.patcher import (
    RecordingContext,
    get_recording_context,
    set_recording_context,
)
from epi_recorder.environment import capture_full_environment
from epi_recorder.wrappers._extract import (
    anthropic_blocks,
    anthropic_response_meta,
    openai_choice,
    openai_response_meta,
    scalar,
    tool_call_summary,
)


def _allow_unsigned_artifacts() -> bool:
    """Opt-out for callers that explicitly accept unsigned output.

    Default is fail-closed: when ``auto_sign=True`` was requested but signing
    failed, the context manager raises instead of silently leaving an
    unsigned artifact. Set ``EPI_ALLOW_UNSIGNED=1`` to restore the old
    warn-and-continue behaviour (e.g. offline demos).
    """
    return os.getenv("EPI_ALLOW_UNSIGNED", "0").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _sign_failure_guidance(detail: str) -> str:
    """Next step that matches why signing failed.

    The archive expansion guard is not a key problem, and telling the
    caller to fix/generate keys sends them the wrong way (found by the
    December 2026 QA pass: a huge repetitive step failed with key advice).
    """
    lowered = detail.lower()
    if "expansion" in lowered or "exceeds" in lowered or "too large" in lowered:
        return (
            "This looks like the archive safety limits, not a key problem. "
            "If the content is legitimate, raise EPI_MAX_EXPANSION_RATIO, "
            "EPI_MAX_MEMBER_BYTES, or EPI_MAX_EXPANDED_BYTES "
            "(see docs/KNOWN_LIMITATIONS.md), or set "
            "EPI_ALLOW_UNSIGNED=1 to accept unsigned output."
        )
    return (
        "Fix keys (epi keys generate, or epi keys link for an HSM/KMS key) or set "
        "EPI_ALLOW_UNSIGNED=1 to accept unsigned output."
    )


# Thread-local storage for active recording sessions
_thread_local = threading.local()

# Process-wide registry of sessions currently inside record().
#
# contextvars and thread-locals are not inherited by threads that the agent
# starts itself (ThreadPoolExecutor, threading.Thread). Without a fallback a
# wrapped client used from such a worker silently captured nothing while the
# sealed file still verified PASS. When exactly one recording is active in
# the process we can safely attribute a call from an unpropagated thread to
# it; when more than one is active we refuse to guess (the caller must use
# contextvars.copy_context().run or the documented executor helper).
_active_sessions: list[Any] = []
_active_sessions_lock = threading.Lock()


def _register_active_session(session: Any) -> None:
    with _active_sessions_lock:
        if session not in _active_sessions:
            _active_sessions.append(session)


def _unregister_active_session(session: Any) -> None:
    with _active_sessions_lock:
        try:
            _active_sessions.remove(session)
        except ValueError:
            pass


def _sole_active_session() -> Optional[Any]:
    with _active_sessions_lock:
        if len(_active_sessions) == 1:
            return _active_sessions[0]
    return None


def has_active_recordings() -> bool:
    """True when at least one record() session is open in this process."""
    with _active_sessions_lock:
        return bool(_active_sessions)

_RESERVED_ARCHIVE_ROOT_NAMES = {
    "mimetype",
    "manifest.json",
    "viewer.html",
    "steps.jsonl",
    "environment.json",
    "env.json",
    "analysis.json",
    "policy.json",
    "policy_evaluation.json",
    "review.json",
    "stdout.log",
    "stderr.log",
}


def _normalize_archive_path(archive_path: str) -> str:
    candidate = (archive_path or "").strip().replace("\\", "/")
    pure = PurePosixPath(candidate)

    if not candidate or pure == PurePosixPath("."):
        raise ValueError("archive_path must not be empty")

    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ValueError("archive_path must be a relative path inside the .epi archive")

    if pure.parts and ":" in pure.parts[0]:
        raise ValueError("archive_path must not include a drive prefix")

    if pure.parts and pure.parts[0] in _RESERVED_ARCHIVE_ROOT_NAMES:
        raise ValueError(
            f"archive_path root '{pure.parts[0]}' is reserved by the EPI container; "
            "store custom files under a non-reserved path such as artifacts/ or evidence/"
        )

    return pure.as_posix()


def _warn_if_local_policy_invalid(search_dir: Path | None = None) -> None:
    policy_path = (search_dir or Path.cwd()) / "epi_policy.json"
    if not policy_path.exists():
        return
    try:
        EPIPolicy.model_validate(json.loads(policy_path.read_text(encoding="utf-8")))
    except Exception as exc:
        warnings.warn(
            f"epi_policy.json is invalid and will be ignored: {exc}. Run `epi policy validate` to fix it.",
            stacklevel=3,
        )


class _StdStreamCapture:
    """Tee stdout/stderr to console while logging printable lines as EPI steps."""

    def __init__(self, session: "EpiRecorderSession", stream: TextIO, stream_name: str):
        self._session = session
        self._stream = stream
        self._stream_name = stream_name
        self._buffer = ""

    def write(self, data: str) -> int:
        text = data if isinstance(data, str) else str(data)
        written = self._stream.write(text)
        self._buffer += text

        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._emit_line(line.rstrip("\r"))
        return written

    def flush(self) -> None:
        self._stream.flush()

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return bool(getattr(self._stream, "isatty", lambda: False)())

    def fileno(self) -> int:
        return self._stream.fileno()

    @property
    def encoding(self) -> Optional[str]:
        return getattr(self._stream, "encoding", None)

    @property
    def errors(self) -> Optional[str]:
        return getattr(self._stream, "errors", None)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._stream, item)

    def emit_pending(self) -> None:
        if self._buffer:
            self._emit_line(self._buffer.rstrip("\r"))
            self._buffer = ""

    def _emit_line(self, line: str) -> None:
        if not line.strip():
            return

        payload: Dict[str, Any] = {
            "stream": self._stream_name,
            "text": line,
            "timestamp": utc_now_iso(),
        }
        try:
            parsed = json.loads(line)
            if isinstance(parsed, (dict, list)):
                payload["parsed"] = parsed
        except Exception:
            pass

        try:
            self._session.log_step("stdout.print", payload)
        except Exception as _log_err:
            # Never break user stdout writes because step logging failed.
            # But warn once so the developer knows evidence is not being captured.
            if not getattr(self, "_log_warn_sent", False):
                self._log_warn_sent = True
                self._stream.write(
                    f"\n[EPI] Warning: step logging failed ({_log_err}). "
                    "Evidence capture may be incomplete. "
                    "Check disk space and file permissions.\n"
                )


def _compact_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Drop None values while preserving falsy-but-meaningful fields like False or 0."""
    return {key: value for key, value in payload.items() if value is not None}


class Operation:
    """One observed execution unit with an EPI-owned ``epi-operation/v1`` id.

    Start and terminal are emitted by the same object, so pairing never depends
    on event order. ``complete()`` is idempotent; leaving the ``with`` block
    without an exception records a successful terminal.
    """

    _START_KIND = {
        "tool": "tool.call",
        "llm": "llm.request",
        "approval": "agent.approval.request",
    }

    def __init__(
        self,
        run: "AgentRun",
        family: str,
        name: str,
        *,
        payload: Optional[Any] = None,
        external_id: Optional[str] = None,
        group_id: Optional[str] = None,
        operation_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        if family not in self._START_KIND:
            raise ValueError(
                f"unknown operation family {family!r}; expected one of "
                f"{sorted(self._START_KIND)}"
            )
        self._run = run
        self.family = family
        self.name = name
        self.payload = payload
        self._metadata = metadata or {}
        self.correlation = run._begin_operation(
            operation_id,
            external_id=external_id,
            group_id=group_id,
            operation_id=operation_id,
        )
        self._done = False

    @property
    def operation_id(self) -> str:
        return str(self.correlation["operation_id"])

    def _content(self) -> Dict[str, Any]:
        content = dict(self._metadata)
        if self.family == "tool":
            content.update({"tool": self.name, "input": self.payload})
        elif self.family == "llm":
            content.update({"model": self.name, "messages": self.payload})
        else:
            content.update({"action": self.name, "reason": self.payload})
        content["correlation"] = self.correlation
        return content

    def start(self) -> "Operation":
        self._run._log(self._START_KIND[self.family], self._content())
        return self

    def complete(
        self,
        result: Optional[Any] = None,
        *,
        error: Optional[BaseException] = None,
        **extra: Any,
    ) -> None:
        if self._done:
            return
        self._done = True
        self._run._operations.pop(self.operation_id, None)
        content: Dict[str, Any] = dict(self._metadata)
        if self.family == "tool":
            kind = "tool.response"
            content.update(
                {"tool": self.name, "ok": error is None,
                 "status": "error" if error is not None else "success"}
            )
            if error is not None:
                content["error"] = str(error)
            else:
                content["output"] = result
        elif self.family == "llm":
            kind = "llm.error" if error is not None else "llm.response"
            content.update({"model": self.name})
            if error is not None:
                content.update(
                    {"error": str(error), "error_type": type(error).__name__}
                )
            else:
                content["choices"] = result if isinstance(result, list) else []
        else:
            kind = "agent.approval.response"
            content.update({"action": self.name, "approved": bool(result)})
            if error is not None:
                content["error"] = str(error)
        content.update(extra)
        content["correlation"] = self.correlation
        self._run._log(kind, content)

    def __enter__(self) -> "Operation":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc is not None:
            self.complete(error=exc)
        else:
            self.complete()
        return False


class AgentRun:
    """
    High-level helper for recording AI-agent execution as readable EPI steps.

    This gives agent developers a stable, product-shaped surface:

        with record("agent.epi") as epi:
            with epi.agent_run("refund-agent", user_input="Refund order 123") as agent:
                agent.message("user", "Refund order 123")
                agent.tool_call("lookup_order", {"order_id": "123"})
                agent.tool_result("lookup_order", {"status": "paid"})
                agent.decision("approve_refund", confidence=0.94)

    The helper intentionally reuses EPI's existing step kinds where that helps
    downstream policy/fault analysis (`tool.call`, `tool.response`) while adding
    agent-specific context for the viewer and human review experience.
    """

    def __init__(
        self,
        step_logger: Callable[[str, Dict[str, Any]], None],
        async_step_logger: Callable[[str, Dict[str, Any]], Any],
        agent_name: str,
        *,
        agent_type: str = "agent",
        user_input: Optional[Any] = None,
        goal: Optional[str] = None,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
        parent_run_id: Optional[str] = None,
        attempt: int = 1,
        resume_from: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self._step_logger = step_logger
        self._async_step_logger = async_step_logger
        self.agent_name = agent_name
        self.agent_type = agent_type
        self.user_input = user_input
        self.goal = goal
        self.session_id = session_id or str(uuid4())
        self.task_id = task_id or str(uuid4())
        self.parent_run_id = parent_run_id
        self.attempt = attempt
        self.resume_from = resume_from
        self.metadata = metadata or {}
        self.run_id = str(uuid4())
        self.started_at: Optional[datetime] = None
        self._entered = False
        # operation key (operation_id / call_id) -> epi-operation/v1 identity
        self._operations: Dict[str, Dict[str, Any]] = {}

    def _payload(self, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = dict(self.metadata)
        payload.update(
            {
                "agent_name": self.agent_name,
                "agent_type": self.agent_type,
                "session_id": self.session_id,
                "task_id": self.task_id,
                "run_id": self.run_id,
                "parent_run_id": self.parent_run_id,
                "attempt": self.attempt,
                "resume_from": self.resume_from,
                "timestamp": utc_now_iso(),
            }
        )
        if extra:
            payload.update(extra)
        return _compact_payload(payload)

    def _log(self, kind: str, payload: Optional[Dict[str, Any]] = None) -> None:
        self._step_logger(kind, self._payload(payload))

    async def _alog(self, kind: str, payload: Optional[Dict[str, Any]] = None) -> None:
        await self._async_step_logger(kind, self._payload(payload))

    # ------------------------------------------------------ operation identity

    def _begin_operation(
        self,
        key: Optional[str],
        *,
        external_id: Optional[str] = None,
        group_id: Optional[str] = None,
        operation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Mint one ``epi-operation/v1`` identity and remember it under ``key``."""
        corr = make_correlation(
            group_id or new_group_id(),
            operation_id or new_operation_id(),
            external_id=external_id,
        )
        if key:
            self._operations[key] = corr
        return corr

    def _end_operation(
        self,
        key: Optional[str],
        *,
        external_id: Optional[str] = None,
        group_id: Optional[str] = None,
        operation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return the identity bound to ``key``; mint one if the start was missed.

        A terminal whose start never arrived becomes a reported *orphan*; it is
        never paired with whatever operation happens to be open.
        """
        corr = self._operations.pop(key, None) if key else None
        if corr is not None:
            return corr
        return make_correlation(
            group_id or new_group_id(),
            operation_id or new_operation_id(),
            external_id=external_id,
        )

    def operation(
        self,
        family: str,
        name: str,
        *,
        payload: Optional[Any] = None,
        external_id: Optional[str] = None,
        group_id: Optional[str] = None,
        operation_id: Optional[str] = None,
        **metadata: Any,
    ) -> "Operation":
        """Record one operation's full lifecycle without manual pairing.

        Example::

            with agent.operation("tool", "payment.execute", payload=args) as op:
                op.complete(payment.execute(**args))
        """
        return Operation(
            self,
            family,
            name,
            payload=payload,
            external_id=external_id,
            group_id=group_id,
            operation_id=operation_id,
            metadata=metadata,
        )

    def start(self) -> "AgentRun":
        if self._entered:
            raise RuntimeError("AgentRun cannot be re-entered")

        self._entered = True
        self.started_at = utc_now()
        self._log(
            "agent.run.start",
            {
                "user_input": self.user_input,
                "goal": self.goal,
            },
        )
        return self

    async def astart(self) -> "AgentRun":
        if self._entered:
            raise RuntimeError("AgentRun cannot be re-entered")

        self._entered = True
        self.started_at = utc_now()
        await self._alog(
            "agent.run.start",
            {
                "user_input": self.user_input,
                "goal": self.goal,
            },
        )
        return self

    def plan(self, summary: str, *, steps: Optional[List[str]] = None, **metadata: Any) -> None:
        self._log("agent.plan", {"summary": summary, "steps": steps, **metadata})

    async def aplan(self, summary: str, *, steps: Optional[List[str]] = None, **metadata: Any) -> None:
        await self._alog("agent.plan", {"summary": summary, "steps": steps, **metadata})

    def finish(self, success: bool = True, **metadata: Any) -> None:
        duration = None
        if self.started_at is not None:
            duration = (utc_now() - self.started_at).total_seconds()

        self._log(
            "agent.run.end",
            {
                "success": success,
                "duration_seconds": duration,
                **metadata,
            },
        )

    async def afinish(self, success: bool = True, **metadata: Any) -> None:
        duration = None
        if self.started_at is not None:
            duration = (utc_now() - self.started_at).total_seconds()

        await self._alog(
            "agent.run.end",
            {
                "success": success,
                "duration_seconds": duration,
                **metadata,
            },
        )

    def message(self, role: str, content: Any, **metadata: Any) -> None:
        self._log("agent.message", {"role": role, "content": content, **metadata})

    async def amessage(self, role: str, content: Any, **metadata: Any) -> None:
        await self._alog("agent.message", {"role": role, "content": content, **metadata})

    def tool_call(
        self,
        tool: str,
        tool_input: Optional[Any] = None,
        *,
        operation_id: Optional[str] = None,
        call_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> Optional[Dict[str, Any]]:
        content: Dict[str, Any] = {"tool": tool, "input": tool_input, **metadata}
        if call_id is not None:
            content["call_id"] = call_id
        key = operation_id or call_id
        if key is None:
            # Documented manual path: a matching tool_result() must pair by
            # identity without the caller having to invent an id. Namespace
            # the synthetic key so it cannot collide with caller values.
            key = f"__epi_auto_tool__:{tool}"
        content["correlation"] = self._begin_operation(
            key,
            external_id=call_id,
            group_id=group_id,
            operation_id=operation_id,
        )
        self._log("tool.call", content)
        return content.get("correlation")

    async def atool_call(
        self,
        tool: str,
        tool_input: Optional[Any] = None,
        *,
        operation_id: Optional[str] = None,
        call_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> Optional[Dict[str, Any]]:
        content: Dict[str, Any] = {"tool": tool, "input": tool_input, **metadata}
        if call_id is not None:
            content["call_id"] = call_id
        key = operation_id or call_id
        if key is None:
            # Mirror tool_call(): manual pairs pair by identity without
            # the caller having to invent an id.
            key = f"__epi_auto_tool__:{tool}"
        content["correlation"] = self._begin_operation(
            key,
            external_id=call_id,
            group_id=group_id,
            operation_id=operation_id,
        )
        await self._alog("tool.call", content)
        return content.get("correlation")

    def tool_result(
        self,
        tool: str,
        output: Optional[Any] = None,
        *,
        status: str = "success",
        operation_id: Optional[str] = None,
        call_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        content: Dict[str, Any] = {
            "tool": tool,
            "output": output,
            "status": status,
            **metadata,
        }
        if call_id is not None:
            content["call_id"] = call_id
        key = operation_id or call_id
        if key is None:
            key = f"__epi_auto_tool__:{tool}"
        content["correlation"] = self._end_operation(
            key,
            external_id=call_id,
            group_id=group_id,
            operation_id=operation_id,
        )
        self._log("tool.response", content)

    async def atool_result(
        self,
        tool: str,
        output: Optional[Any] = None,
        *,
        status: str = "success",
        operation_id: Optional[str] = None,
        call_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        content: Dict[str, Any] = {
            "tool": tool,
            "output": output,
            "status": status,
            **metadata,
        }
        if call_id is not None:
            content["call_id"] = call_id
        key = operation_id or call_id
        if key is None:
            key = f"__epi_auto_tool__:{tool}"
        content["correlation"] = self._end_operation(
            key,
            external_id=call_id,
            group_id=group_id,
            operation_id=operation_id,
        )
        await self._alog("tool.response", content)

    def decision(
        self,
        decision: str,
        *,
        output: Optional[Any] = None,
        confidence: Optional[float] = None,
        rationale: Optional[str] = None,
        basis: Optional[Any] = None,
        review_required: Optional[bool] = None,
        **metadata: Any,
    ) -> None:
        self._log(
            "agent.decision",
            {
                "decision": decision,
                "output": output,
                "confidence": confidence,
                "rationale": rationale,
                "basis": basis,
                "review_required": review_required,
                **metadata,
            },
        )

    async def adecision(
        self,
        decision: str,
        *,
        output: Optional[Any] = None,
        confidence: Optional[float] = None,
        rationale: Optional[str] = None,
        basis: Optional[Any] = None,
        review_required: Optional[bool] = None,
        **metadata: Any,
    ) -> None:
        await self._alog(
            "agent.decision",
            {
                "decision": decision,
                "output": output,
                "confidence": confidence,
                "rationale": rationale,
                "basis": basis,
                "review_required": review_required,
                **metadata,
            },
        )

    def approval_request(
        self,
        action: str,
        *,
        reason: Optional[str] = None,
        risk_level: Optional[str] = None,
        requested_by: Optional[str] = None,
        approval_id: Optional[str] = None,
        operation_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        content: Dict[str, Any] = {
            "action": action,
            "reason": reason,
            "risk_level": risk_level,
            "requested_by": requested_by or self.agent_name,
            "approval_id": approval_id,
            **metadata,
        }
        key = operation_id or f"__epi_auto_approval__:{approval_id or action}"
        content["correlation"] = self._begin_operation(
            key, group_id=group_id, operation_id=operation_id
        )
        self._log("agent.approval.request", content)

    async def aapproval_request(
        self,
        action: str,
        *,
        reason: Optional[str] = None,
        risk_level: Optional[str] = None,
        requested_by: Optional[str] = None,
        approval_id: Optional[str] = None,
        operation_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        content: Dict[str, Any] = {
            "action": action,
            "reason": reason,
            "risk_level": risk_level,
            "requested_by": requested_by or self.agent_name,
            "approval_id": approval_id,
            **metadata,
        }
        key = operation_id or f"__epi_auto_approval__:{approval_id or action}"
        content["correlation"] = self._begin_operation(
            key, group_id=group_id, operation_id=operation_id
        )
        await self._alog("agent.approval.request", content)

    def approval_response(
        self,
        action: str,
        *,
        approved: bool,
        reviewer: Optional[str] = None,
        notes: Optional[str] = None,
        approval_source: str = "raw_api_unverified",
        approval_id: Optional[str] = None,
        operation_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        content: Dict[str, Any] = {
            "action": action,
            "approved": approved,
            "reviewer": reviewer,
            "notes": notes,
            "approval_source": approval_source,
            **metadata,
        }
        if approval_id is not None:
            content["approval_id"] = approval_id
        key = operation_id or f"__epi_auto_approval__:{approval_id or action}"
        content["correlation"] = self._end_operation(
            key, group_id=group_id, operation_id=operation_id
        )
        self._log("agent.approval.response", content)

    async def aapproval_response(
        self,
        action: str,
        *,
        approved: bool,
        reviewer: Optional[str] = None,
        notes: Optional[str] = None,
        approval_source: str = "raw_api_unverified",
        approval_id: Optional[str] = None,
        operation_id: Optional[str] = None,
        group_id: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        content: Dict[str, Any] = {
            "action": action,
            "approved": approved,
            "reviewer": reviewer,
            "notes": notes,
            "approval_source": approval_source,
            **metadata,
        }
        if approval_id is not None:
            content["approval_id"] = approval_id
        key = operation_id or f"__epi_auto_approval__:{approval_id or action}"
        content["correlation"] = self._end_operation(
            key, group_id=group_id, operation_id=operation_id
        )
        await self._alog("agent.approval.response", content)

    def handoff(self, to_agent: str, *, reason: Optional[str] = None, **metadata: Any) -> None:
        self._log(
            "agent.handoff",
            {
                "from_agent": self.agent_name,
                "to_agent": to_agent,
                "reason": reason,
                **metadata,
            },
        )

    async def ahandoff(self, to_agent: str, *, reason: Optional[str] = None, **metadata: Any) -> None:
        await self._alog(
            "agent.handoff",
            {
                "from_agent": self.agent_name,
                "to_agent": to_agent,
                "reason": reason,
                **metadata,
            },
        )

    def memory_read(
        self,
        memory_key: str,
        *,
        query: Optional[str] = None,
        source: Optional[str] = None,
        result_count: Optional[int] = None,
        value: Optional[Any] = None,
        **metadata: Any,
    ) -> None:
        self._log(
            "agent.memory.read",
            {
                "memory_key": memory_key,
                "query": query,
                "source": source,
                "result_count": result_count,
                "value": value,
                **metadata,
            },
        )

    async def amemory_read(
        self,
        memory_key: str,
        *,
        query: Optional[str] = None,
        source: Optional[str] = None,
        result_count: Optional[int] = None,
        value: Optional[Any] = None,
        **metadata: Any,
    ) -> None:
        await self._alog(
            "agent.memory.read",
            {
                "memory_key": memory_key,
                "query": query,
                "source": source,
                "result_count": result_count,
                "value": value,
                **metadata,
            },
        )

    def memory_write(
        self,
        memory_key: str,
        value: Optional[Any] = None,
        *,
        operation: str = "set",
        destination: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        self._log(
            "agent.memory.write",
            {
                "memory_key": memory_key,
                "value": value,
                "operation": operation,
                "destination": destination,
                **metadata,
            },
        )

    async def amemory_write(
        self,
        memory_key: str,
        value: Optional[Any] = None,
        *,
        operation: str = "set",
        destination: Optional[str] = None,
        **metadata: Any,
    ) -> None:
        await self._alog(
            "agent.memory.write",
            {
                "memory_key": memory_key,
                "value": value,
                "operation": operation,
                "destination": destination,
                **metadata,
            },
        )

    def state(self, state: str, **metadata: Any) -> None:
        self._log("agent.state", {"state": state, **metadata})

    async def astate(self, state: str, **metadata: Any) -> None:
        await self._alog("agent.state", {"state": state, **metadata})

    def pause(self, *, reason: Optional[str] = None, waiting_for: Optional[str] = None, **metadata: Any) -> None:
        self._log(
            "agent.run.pause",
            {
                "reason": reason,
                "waiting_for": waiting_for,
                **metadata,
            },
        )

    async def apause(self, *, reason: Optional[str] = None, waiting_for: Optional[str] = None, **metadata: Any) -> None:
        await self._alog(
            "agent.run.pause",
            {
                "reason": reason,
                "waiting_for": waiting_for,
                **metadata,
            },
        )

    def resume(self, *, reason: Optional[str] = None, resumed_from: Optional[str] = None, **metadata: Any) -> None:
        self._log(
            "agent.run.resume",
            {
                "reason": reason,
                "resumed_from": resumed_from or self.resume_from,
                **metadata,
            },
        )

    async def aresume(self, *, reason: Optional[str] = None, resumed_from: Optional[str] = None, **metadata: Any) -> None:
        await self._alog(
            "agent.run.resume",
            {
                "reason": reason,
                "resumed_from": resumed_from or self.resume_from,
                **metadata,
            },
        )

    def error(self, error: Union[str, BaseException], **metadata: Any) -> None:
        if isinstance(error, BaseException):
            payload = {
                "error_type": type(error).__name__,
                "error_message": str(error),
            }
        else:
            payload = {
                "error_type": "AgentError",
                "error_message": str(error),
            }
        payload.update(metadata)
        self._log("agent.run.error", payload)

    async def aerror(self, error: Union[str, BaseException], **metadata: Any) -> None:
        if isinstance(error, BaseException):
            payload = {
                "error_type": type(error).__name__,
                "error_message": str(error),
            }
        else:
            payload = {
                "error_type": "AgentError",
                "error_message": str(error),
            }
        payload.update(metadata)
        await self._alog("agent.run.error", payload)

    def __enter__(self) -> "AgentRun":
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        if exc_type is not None:
            if exc_val is not None:
                self.error(exc_val)
            else:
                self._log(
                    "agent.run.error",
                    {
                        "error_type": getattr(exc_type, "__name__", "AgentError"),
                        "error_message": f"Exception of type {getattr(exc_type, '__name__', 'AgentError')} raised with no value",
                    },
                )
        self.finish(success=exc_type is None)
        return False

    async def __aenter__(self) -> "AgentRun":
        return await self.astart()

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> bool:
        if exc_type is not None:
            if exc_val is not None:
                await self.aerror(exc_val)
            else:
                await self._alog(
                    "agent.run.error",
                    {
                        "error_type": getattr(exc_type, "__name__", "AgentError"),
                        "error_message": f"Exception of type {getattr(exc_type, '__name__', 'AgentError')} raised with no value",
                    },
                )
        await self.afinish(success=exc_type is None)
        return False


_PLACEHOLDER_WORKFLOW_NAMES = frozenset(
    {"", "untitled", "unnamed", "workflow", "unknown", "unknown artifact"}
)


def _resolve_workflow_display_name(
    workflow_name: Optional[str] = None,
    *,
    goal: Optional[str] = None,
    output_path: Optional[Path | str] = None,
) -> str:
    """
    Pick a human-visible workflow title for session.start / viewer header.

    Prefer an explicit non-placeholder name, then goal, then the output file stem.
    """
    name = (workflow_name or "").strip()
    if name and name.lower() not in _PLACEHOLDER_WORKFLOW_NAMES:
        return name
    goal_text = (goal or "").strip()
    if goal_text:
        # Keep titles readable in the forensic header
        return goal_text if len(goal_text) <= 96 else goal_text[:93].rstrip() + "..."
    if output_path is not None:
        stem = Path(output_path).stem.strip()
        if stem and stem.lower() not in _PLACEHOLDER_WORKFLOW_NAMES:
            return stem.replace("_", " ").replace("-", " ")
    return "untitled"


class EpiRecorderSession:
    """
    Context manager for recording EPI packages.
    
    Usage:
        with EpiRecorderSession("my_run.epi", workflow_name="Demo") as epi:
            # Your AI code here - automatically recorded
            response = openai.chat.completions.create(...)
            
            # Optional manual logging
            epi.log_step("custom.event", {"data": "value"})
            epi.log_artifact(Path("output.txt"))
    """
    
    def __init__(
        self,
        output_path: Path | str,
        workflow_name: Optional[str] = None,
        tags: Optional[List[str]] = None,
        auto_sign: bool = True,
        redact: bool = True,
        default_key_name: str = "default",
        # New metadata fields
        goal: Optional[str] = None,
        notes: Optional[str] = None,
        metrics: Optional[Dict[str, Union[float, str]]] = None,
        approved_by: Optional[str] = None,
        metadata_tags: Optional[List[str]] = None,  # Renamed to avoid conflict with tags parameter
        # Legacy mode (deprecated)
        legacy_patching: bool = False,
        capture_prints: bool = True,
        capture_stderr: bool = False,
        did_web: Optional[str] = None,
        did: Optional[str] = None,
        redact_secrets: Optional[List[str]] = None,
        org_root: Optional[str] = None,
        witness_url: Optional[str] = None,
        witness_secret: Optional[str] = None,
        witness_include_goal: bool = False,
        customer: Optional[str] = None,
        case_id: Optional[str] = None,
        storage_url: Optional[str] = None,
        with_viewer: bool = False,
        release_document: Optional[Dict[str, Any]] = None,
        release_strict: bool = False,
        policy: Optional[Union[Dict[str, str], List[str], str]] = None,
        prompts: Optional[Union[Dict[str, str], List[str], str]] = None,
        tools: Optional[Union[Dict[str, str], List[str], str]] = None,
        config: Optional[Union[Dict[str, str], List[str], str]] = None,
        git_commit: Optional[str] = None,
        capture_scope: Optional[Union[Dict[str, Any], List[str]]] = None,
    ):
        """
        Initialize EPI recording session.
        
        Args:
            output_path: Path for output .epi file
            workflow_name: Descriptive name for this workflow
            tags: Optional tags for categorization
            auto_sign: Whether to automatically sign on exit (default: True)
            redact: Whether to redact secrets (default: True)
            default_key_name: Name of key to use for signing (default: "default")
            goal: Goal or objective of this workflow execution
            notes: Additional notes or context about this workflow
            metrics: Key-value metrics for this workflow (accuracy, latency, etc.)
            approved_by: Person or entity who approved this workflow execution
            metadata_tags: Tags for categorizing this workflow (renamed from tags to avoid conflict)
            legacy_patching: Enable deprecated monkey patching mode (default: False)
            did_web: Optional DID:WEB identifier for zero-cost identity binding (e.g. "did:web:example.com")
            did: Alias for did_web (explicit param wins, then did_web, then EPI_DID env).
            redact_secrets: Optional exact secret values to redact in addition to
                built-in patterns (also merged from EPI_REDACT_SECRETS env).
            org_root: Optional SHA-256 fingerprint (64 hex) of the customer org
                root public key, bound into manifest.governance at seal time
                for offline bundle verification (EPI_ORG_ROOT env fallback).
            witness_url: Customer witness endpoint(s) reported at seal time
                (comma-separated for several systems; EPI_WITNESS_URL fallback).
                Hash-only payload, never content. Delivery never fails/slows seal.
            witness_secret: Shared secret for the witness HMAC header
                (EPI_WITNESS_SECRET fallback). Never persisted; flush re-reads it.
            witness_include_goal: Include the run goal in the witness payload
                (default False — goals may be sensitive; hashes suffice).
            storage_url: Customer-owned bucket for every sealed `.epi`
                (`s3://bucket[/prefix]`; EPI_STORAGE_URL fallback, endpoint via
                EPI_STORAGE_ENDPOINT). Uploaded outbox-first; never fails/slows seal.
            with_viewer: Embed the self-opening HTML viewer (envelope-v2, larger
                file). Default False seals a small data-only ``legacy-zip``
                artifact that still opens via ``epi view`` and verifies identically.
        """
        if did_web is not None and not did_web.startswith("did:web:"):
            raise ValueError(f"did_web must start with 'did:web:', got: {did_web}")

        self.output_path = Path(output_path)
        # Prefer explicit name, then goal, then output stem — never silent "untitled"
        # when the caller already gave a goal or path (viewer title / verify cmd).
        self.workflow_name = _resolve_workflow_display_name(
            workflow_name, goal=goal, output_path=self.output_path
        )
        self.tags = tags or []
        self.auto_sign = auto_sign
        self.redact = redact
        if not redact:
            warnings.warn(
                "EPI recording started with redact=False. Secrets in steps may be "
                "written into the .epi artifact. Prefer redact=True (default) or "
                "set EPI_REDACT=1.",
                UserWarning,
                stacklevel=2,
            )
        self.default_key_name = default_key_name
        self.redact_secrets = list(redact_secrets) if redact_secrets else []
        
        # New metadata fields
        self.goal = goal
        self.notes = notes
        self.metrics = metrics
        self.approved_by = approved_by
        self.metadata_tags = metadata_tags

        # Declared capture scope (P1): the surfaces the application owner says
        # should be inside the boundary. Sealed beside the artifact; assessed
        # by the verifier against what this run actually observed. Absent means
        # "unknown", never an invented boundary. An explicit argument wins;
        # otherwise EPI_CAPTURE_SCOPE (comma-separated) supplies it, so CLI
        # and CI entry points (epi run/record, pytest plugin) can declare a
        # scope without code changes.
        if capture_scope is None:
            _env_scope = os.environ.get("EPI_CAPTURE_SCOPE")
            if _env_scope:
                capture_scope = [
                    s.strip() for s in _env_scope.split(",") if s.strip()
                ]
        self.declared_capture_scope = normalize_declaration(capture_scope)
        
        # DID:WEB identity binding (zero-cost, issuer-independent).
        # Explicit `did` wins, then `did_web`, then EPI_DID env.
        _did_value = did if did is not None else (
            did_web if did_web is not None else os.getenv("EPI_DID")
        )
        if _did_value is not None and not str(_did_value).startswith("did:web:"):
            raise ValueError(f"did must start with 'did:web:', got: {_did_value}")
        self.did_web = _did_value

        # Org trust bundle binding (design internal/design/org-trust-bundle.md).
        # Fingerprint (sha256 hex) of the customer root public key, bound
        # into manifest.governance at seal time. Explicit param wins, then
        # EPI_ORG_ROOT env. Validated eagerly so typos fail fast, not silent.
        self.org_root = self._resolve_org_root(org_root)

        # Customer witness (docs/WITNESS.md): hash-only seal report to
        # endpoint(s) the customer controls. Explicit params win, then
        # EPI_WITNESS_URL / EPI_WITNESS_SECRET env. Empty means no witness.
        self.witness_url = witness_url if witness_url is not None else os.getenv("EPI_WITNESS_URL")
        self.witness_secret = witness_secret if witness_secret is not None else os.getenv("EPI_WITNESS_SECRET")
        self.witness_include_goal = bool(witness_include_goal)
        self.customer = (str(customer).strip() or None) if customer else None
        self.seal_entries: dict[str, dict] = {}
        self.audiences = ["local:unwitnessed"]
        # The customer's own identifier for this case (a claim number, a
        # ticket). Sent to the witness so its log speaks the customer's
        # language; an id, never case content.
        self.case_id = case_id

        # Customer-owned storage (docs/STORAGE.md): every sealed `.epi` also
        # goes to the customer's own S3-compatible bucket. Explicit param
        # wins, then EPI_STORAGE_URL env. Empty means no customer bucket.
        self.storage_url = storage_url if storage_url is not None else os.getenv("EPI_STORAGE_URL")

        # Signed release records (docs/RELEASES.md). The release is resolved and
        # verified before the run starts, so a bad config fails before any
        # decision is taken. Files are hashed now and re-hashed at seal.
        self.release_document = release_document
        self.release_strict = bool(release_strict)
        self._declared_components: list[dict[str, Any]] = []
        if release_document is not None:
            from epi_core.release import code_component, parse_component_specs

            for component_type, values in (
                ("policy", policy),
                ("prompt", prompts),
                ("tool_schema", tools),
                ("config", config),
            ):
                self._declared_components.extend(
                    parse_component_specs(values, component_type)
                )
            if git_commit:
                observed_code = code_component(git_commit)
                if observed_code:
                    self._declared_components.append(observed_code)

        # Legacy mode flag (deprecated)
        self.legacy_patching = legacy_patching
        self.capture_prints = capture_prints
        self.capture_stderr = capture_stderr

        # Sealed container shape: data-only by default, viewer is opt-in.
        self.with_viewer = with_viewer
        
        # Runtime state
        self.temp_dir: Optional[Path] = None
        # Streams from wrapped clients that have not written their end step.
        self._open_streams: set = set()
        self.recording_context: Optional[RecordingContext] = None
        self.start_time: Optional[datetime] = None
        self._entered = False
        self._stdout_capture: Optional[_StdStreamCapture] = None
        self._stderr_capture: Optional[_StdStreamCapture] = None
        self._original_stdout: Optional[TextIO] = None
        self._original_stderr: Optional[TextIO] = None

    @staticmethod
    def _resolve_org_root(org_root: Optional[str]) -> Optional[str]:
        import os as _os

        value = org_root if org_root is not None else _os.getenv("EPI_ORG_ROOT")
        if value is None:
            return None
        text = str(value).strip().lower()
        if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
            raise ValueError(
                "org_root must be the 64-hex SHA-256 fingerprint of the org "
                f"root public key, got: {value!r}"
            )
        return text

        
    def __enter__(self) -> "EpiRecorderSession":
        """
        Enter the recording context.
        
        Sets up temporary directory, initializes recording context,
        and patches LLM libraries.
        """
        if self._entered:
            raise RuntimeError("EpiRecorderSession cannot be re-entered")
        
        self._entered = True
        self.start_time = utc_now()
        
        try:
            # Create temporary directory for recording
            self.temp_dir = create_recording_workspace("epi_recording_")

            # Seal the declared capture scope into the workspace before any
            # evidence is written, so packing carries it into the archive.
            if self.declared_capture_scope:
                write_declaration(self.temp_dir, self.declared_capture_scope)

            _warn_if_local_policy_invalid()

            # Initialize recording context
            self.recording_context = RecordingContext(
                output_dir=self.temp_dir,
                enable_redaction=self.redact,
                literal_secrets=self.redact_secrets,
            )
        except RecordingWorkspaceError:
            if self.temp_dir and self.temp_dir.exists():
                shutil.rmtree(self.temp_dir, ignore_errors=True)
            self._entered = False
            raise
        
        # Set as active recording context
        set_recording_context(self.recording_context)
        _thread_local.active_session = self
        try:
            from epi_recorder.trust.approval import warn_auto_approve
            from epi_recorder.trust.context import set_step_sink

            warn_auto_approve()
            self._step_sink_token = set_step_sink(self)
        except Exception:
            self._step_sink_token = None
        
        # Only patch LLM libraries if legacy mode is enabled (deprecated)
        if self.legacy_patching:
            import warnings
            warnings.warn(
                "legacy_patching is deprecated and will be removed in the next major release. "
                "Use epi.log_llm_call() or wrapper clients (wrap_openai) instead.",
                DeprecationWarning,
                stacklevel=2
            )
            from epi_recorder.patcher import patch_all
            patch_all()
        
        # Log session start
        self.log_step("session.start", {
            "workflow_name": self.workflow_name,
            "tags": self.tags,
            "timestamp": self.start_time.isoformat()
        })

        if self.capture_prints:
            self._install_stdio_capture()

        # Last: a failure earlier in __enter__ must not leave a half-open
        # session in the process registry that worker threads would inherit.
        _register_active_session(self)

        # docker stop / Kubernetes send SIGTERM, which would kill the process
        # before __exit__ could seal. Turn it into an exception so the seal
        # below still runs; restored on exit, and skipped when the application
        # already handles the signal.
        from epi_recorder.signals import install_termination_guard

        self._restore_sigterm = install_termination_guard()

        return self
    
    def _finish_abandoned_streams(self) -> None:
        for stream in list(getattr(self, "_open_streams", ()) or ()):
            try:
                stream.abandon()
            except Exception:
                pass

    def __exit__(self, exc_type, exc_val, exc_tb):
        """
        Exit the recording context (sync version).
        
        Finalizes recording, captures environment, packs .epi file,
        and signs it if auto_sign is enabled.
        """
        # Put the application's SIGTERM behaviour back first, so a second
        # signal during sealing cannot re-enter this method.
        restore_sigterm = getattr(self, "_restore_sigterm", None)
        if restore_sigterm is not None:
            self._restore_sigterm = None
            restore_sigterm()

        try:
            from epi_recorder.trust.context import reset_step_sink

            reset_step_sink(getattr(self, "_step_sink_token", None))
        except Exception:
            pass
        try:
            # A stream the app stopped reading without closing gets its end
            # step now, before session.end, so the record never shows a call
            # that simply stops.
            self._finish_abandoned_streams()

            # Capture environment snapshot BEFORE session.end
            self._capture_environment()
            
            # Log exception if one occurred (before session.end)
            if exc_type is not None:
                self.log_step("session.error", {
                    "error_type": exc_type.__name__,
                    "error_message": str(exc_val),
                    "timestamp": utc_now_iso()
                })
            
            # Log session end LAST to ensure it's the final step
            end_time = utc_now()
            duration = (end_time - self.start_time).total_seconds()
            
            self.log_step("session.end", {
                "timestamp": end_time.isoformat(),
                "duration_seconds": duration,
                "success": exc_type is None
            })
            
            # Finalize SQLite storage → export steps.jsonl before packing
            if self.recording_context:
                self.recording_context.finalize()

            _release_ref, _runtime_components = self._release_manifest_fields()

            # Create manifest with metadata.
            # Org root binding lives here (not in _sign_epi_file) so it
            # applies to unsigned artifacts too — it is an identity claim
            # about the run, verifiable only when the artifact is signed.
            manifest = ManifestModel(
                created_at=self.start_time,
                goal=self._redact_text(self.goal),
                notes=self._redact_text(self.notes),
                metrics=self._redact_value(self.metrics),
                approved_by=self.approved_by,
                tags=self._redact_value(self.metadata_tags),
                case_id=self.case_id,
                governance={"org_root": self.org_root} if self.org_root else None,
                release_ref=_release_ref,
                runtime_components=_runtime_components,
            )

            # Pack into .epi file. When we are about to sign, defer the
            # timestamp: stamping the unsigned first pack would imprint no key
            # (public_key is None). _sign_epi_file() repacks and takes the
            # timestamp there, once the signing key exists.
            EPIContainer.pack(
                source_dir=self.temp_dir,
                manifest=manifest,
                output_path=self.output_path,
                notarize=False if self.auto_sign else None,
                container_format=(
                    EPI_CONTAINER_FORMAT_ENVELOPE
                    if self.with_viewer
                    else EPI_CONTAINER_FORMAT_LEGACY
                ),
                embed_viewer=self.with_viewer,
            )

            # Resolve the audiences ONCE, before any pack. The sealing step and
            # the reporter must use the same object: a second derivation after
            # sealing can disagree and leave a report without its chain.
            self._resolve_audiences()

            # Sign if requested - fail closed so callers never mistake an
            # unsigned artifact for a signed one.
            signed = False
            if self.auto_sign:
                signed = self._sign_epi_file()
                if not signed and not _allow_unsigned_artifacts():
                    detail = getattr(self, "_last_sign_error", None) or "unknown error"
                    raise RuntimeError(
                        "EPI auto_sign=True but signing failed "
                        f"({detail}); artifact left unsigned. "
                        f"{_sign_failure_guidance(detail)}"
                    )

            # Anchor, customer witness, customer storage, telemetry. Shared
            # with __aexit__ so the two paths cannot drift apart.
            self._after_seal(signed, exc_type is None)

            self._print_session_summary(signed)

            # EPI Cloud auto-push (`epi cloud login --auto-push`). After the
            # witness report on purpose, so the server can match this file
            # against the customer's witness. Never fails the seal.
            self._auto_push_cloud()

        finally:
            self._restore_stdio_capture()
            # Clean up temporary directory
            if self.temp_dir and self.temp_dir.exists():
                shutil.rmtree(self.temp_dir, ignore_errors=True)

            # Free the output name for later runs (sealed or failed).
            _release_unused_claim(getattr(self, "output_path", None))

            # Clear recording context
            set_recording_context(None)
            if hasattr(_thread_local, 'active_session'):
                delattr(_thread_local, 'active_session')
            _unregister_active_session(self)

    # ==================== ASYNC CONTEXT MANAGER SUPPORT ====================
    
    async def __aenter__(self) -> "EpiRecorderSession":
        """
        Enter the recording context (async version).
        
        Identical to __enter__ but async-compatible for use with
        'async with' statements in async agent frameworks.
        """
        # Reuse sync __enter__ logic (no I/O, just setup)
        return self.__enter__()
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """
        Exit the recording context (async version).
        
        Async-compatible version of __exit__ for modern agent frameworks.
        Uses run_in_executor for I/O operations to avoid blocking.
        """
        try:
            from epi_recorder.trust.context import reset_step_sink

            reset_step_sink(getattr(self, "_step_sink_token", None))
        except Exception:
            pass
        try:
            loop = asyncio.get_running_loop()

            # A stream the app stopped reading without closing gets its end
            # step now, before session.end, so the record never shows a call
            # that simply stops.
            self._finish_abandoned_streams()

            # Capture environment snapshot BEFORE session.end
            await loop.run_in_executor(None, self._capture_environment)

            # Log exception if one occurred (before session.end)
            if exc_type is not None:
                self.log_step("session.error", {
                    "error_type": exc_type.__name__,
                    "error_message": str(exc_val),
                    "timestamp": utc_now_iso()
                })

            # Log session end LAST to ensure it's the final step
            end_time = utc_now()
            duration = (end_time - self.start_time).total_seconds()

            self.log_step("session.end", {
                "timestamp": end_time.isoformat(),
                "duration_seconds": duration,
                "success": exc_type is None
            })

            # Finalize SQLite storage → export steps.jsonl before packing
            if self.recording_context:
                await loop.run_in_executor(None, self.recording_context.finalize)

            _release_ref, _runtime_components = self._release_manifest_fields()

            # Create manifest with metadata.
            # Org root binding lives here (not in _sign_epi_file) so it
            # applies to unsigned artifacts too — it is an identity claim
            # about the run, verifiable only when the artifact is signed.
            manifest = ManifestModel(
                created_at=self.start_time,
                goal=self._redact_text(self.goal),
                notes=self._redact_text(self.notes),
                metrics=self._redact_value(self.metrics),
                approved_by=self.approved_by,
                tags=self._redact_value(self.metadata_tags),
                case_id=self.case_id,
                governance={"org_root": self.org_root} if self.org_root else None,
                release_ref=_release_ref,
                runtime_components=_runtime_components,
            )

            # Pack into .epi file (run in executor to avoid blocking).
            # Timestamp is deferred to the signed repack (see __exit__).
            await loop.run_in_executor(
                None,
                functools.partial(
                    EPIContainer.pack,
                    self.temp_dir,
                    manifest,
                    self.output_path,
                    notarize=False if self.auto_sign else None,
                ),
            )

            # Same audiences as the sync path, resolved before signing so
            # the seal carries the entries the witness report needs.
            await loop.run_in_executor(None, self._resolve_audiences)

            # Sign if requested (run in executor) — fail closed, same as sync.
            signed = False
            if self.auto_sign:
                signed = await loop.run_in_executor(None, self._sign_epi_file)
                if not signed and not _allow_unsigned_artifacts():
                    detail = getattr(self, "_last_sign_error", None) or "unknown error"
                    raise RuntimeError(
                        "EPI auto_sign=True but signing failed "
                        f"({detail}); artifact left unsigned. "
                        f"{_sign_failure_guidance(detail)}"
                    )

            await loop.run_in_executor(
                None, functools.partial(self._after_seal, signed, exc_type is None)
            )

            self._print_session_summary(signed)

            await loop.run_in_executor(None, self._auto_push_cloud)

        finally:
            self._restore_stdio_capture()
            # Clean up temporary directory
            if self.temp_dir and self.temp_dir.exists():
                await asyncio.get_running_loop().run_in_executor(
                    None,
                    shutil.rmtree,
                    self.temp_dir,
                    True  # ignore_errors
                )
            
            # Free the output name for later runs (sealed or failed).
            _release_unused_claim(getattr(self, "output_path", None))

            # Clear recording context
            set_recording_context(None)
            if hasattr(_thread_local, 'active_session'):
                delattr(_thread_local, 'active_session')
            _unregister_active_session(self)
    
    def _install_stdio_capture(self) -> None:
        self._original_stdout = sys.stdout
        self._original_stderr = sys.stderr
        self._stdout_capture = _StdStreamCapture(self, self._original_stdout, "stdout")
        self._stderr_capture = None
        if self.capture_stderr:
            self._stderr_capture = _StdStreamCapture(self, self._original_stderr, "stderr")
        sys.stdout = self._stdout_capture
        if self._stderr_capture is not None:
            sys.stderr = self._stderr_capture

    def _restore_stdio_capture(self) -> None:
        if self._stdout_capture:
            self._stdout_capture.emit_pending()
        if self._stderr_capture:
            self._stderr_capture.emit_pending()
        if self._original_stdout is not None:
            sys.stdout = self._original_stdout
        if self._stderr_capture is not None and self._original_stderr is not None:
            sys.stderr = self._original_stderr
        self._stdout_capture = None
        self._stderr_capture = None
        self._original_stdout = None
        self._original_stderr = None
    
    def chain_head(self) -> str:
        """Hash of the latest sealed step (used by pre-action approval)."""
        if self.recording_context is None:
            return "CHAIN_START"
        return self.recording_context.chain_head()

    @property
    def release_ref(self) -> Dict[str, str] | None:
        if not self.release_document:
            return None
        return {
            "release_id": str(self.release_document.get("release_id") or ""),
            "release_digest": str(self.release_document.get("release_digest") or ""),
        }

    def _operation_store(self) -> Dict[str, Dict[str, Any]]:
        """Pending identities for split request/response logging methods."""
        store = getattr(self, "_pending_llm_operations", None)
        if store is None:
            store = {}
            self._pending_llm_operations = store
        return store

    def log_step_unredacted(self, kind: str, content: Dict[str, Any]) -> None:
        """Log evidence that must survive byte-exact (signed approvals).

        Only used for pre-action approval steps: their contents are already
        redacted/secret-free, and redacting them would break the approver's
        signature over the response.
        """
        if self.recording_context is None:
            raise RuntimeError("recording context is not active")
        self.recording_context.add_step(kind, content, redact=False)

    def log_step(self, kind: str, content: Dict[str, Any]) -> None:
        """
        Manually log a custom step.
        
        Args:
            kind: Step type (e.g., "custom.calculation", "user.action")
            content: Step data as dictionary
            
        Example:
            epi.log_step("data.processed", {
                "rows": 1000,
                "columns": 5,
                "output": "results.csv"
            })
        """
        if not self._entered:
            raise RuntimeError("Cannot log step outside of context manager")
        
        self.recording_context.add_step(kind, content)

    def log(self, kind: str, content: Dict[str, Any] | None = None, **kwargs: Any) -> None:
        """Alias for log_step. Accepts content dict or keyword fields."""
        if content is None:
            content = dict(kwargs)
        elif kwargs:
            merged = dict(content)
            merged.update(kwargs)
            content = merged
        self.log_step(kind, content)

    def approval_request(
        self,
        action: str,
        *,
        approval_id: str | None = None,
        reason: str | None = None,
        risk_level: str | None = None,
        requested_by: str | None = None,
        operation_id: str | None = None,
        group_id: str | None = None,
        **metadata: Any,
    ) -> None:
        """Ask a person to approve ``action`` — the front door for human sign-off.

        Records an ``agent.approval.request``. The agent never answers it: the
        answer is a signed approval the person adds *after* sealing with their
        own key (``epi review <file.epi> approve --approval-id <id> --as <name>``).
        Pass the same ``approval_id`` here and there to bind the two, then check
        the claim with ``epi verify <file.epi> --require-human-approval``.

        The request always carries an ``epi-operation/v1`` identity, so a
        matching ``approval_response()`` (or a signed review added later with
        ``epi review --approval-id``) can be tied to it by identity rather than
        by action name. A human decision recorded after sealing satisfies the
        request; it does not need an in-run terminal.

        Example::

            with record("run.epi") as session:
                session.approval_request(
                    "refund REF-7",
                    approval_id="refund-7",
                    reason="over the auto-approve limit",
                )
        """
        key = operation_id or f"__epi_auto_approval__:{approval_id or action}"
        correlation = make_correlation(
            group_id or new_group_id(), operation_id or new_operation_id()
        )
        self._operation_store()[key] = correlation
        metadata["correlation"] = correlation
        self.log(
            "agent.approval.request",
            action=action,
            reason=reason,
            risk_level=risk_level,
            requested_by=requested_by,
            approval_id=approval_id,
            **metadata,
        )

    def approval_response(
        self,
        action: str,
        *,
        approved: bool,
        reviewer: str | None = None,
        notes: str | None = None,
        approval_source: str = "raw_api_unverified",
        approval_id: str | None = None,
        operation_id: str | None = None,
        group_id: str | None = None,
        **metadata: Any,
    ) -> None:
        """Record the answer to a matching :meth:`approval_request`.

        Pairs by identity automatically; pass ``operation_id`` only to override
        the synthetic key (for example when several requests share an action).
        """
        key = operation_id or f"__epi_auto_approval__:{approval_id or action}"
        correlation = self._operation_store().pop(key, None) or make_correlation(
            group_id or new_group_id(), operation_id or new_operation_id()
        )
        metadata["correlation"] = correlation
        self.log(
            "agent.approval.response",
            action=action,
            approved=approved,
            reviewer=reviewer,
            notes=notes,
            approval_source=approval_source,
            approval_id=approval_id,
            **metadata,
        )

    def tool_call(
        self,
        tool: str,
        tool_input: Any | None = None,
        *,
        operation_id: str | None = None,
        call_id: str | None = None,
        group_id: str | None = None,
        **metadata: Any,
    ) -> None:
        """Record a tool invocation with operation identity (pairs with :meth:`tool_result`)."""
        key = operation_id or call_id or f"__epi_auto_tool__:{tool}"
        correlation = make_correlation(
            group_id or new_group_id(),
            operation_id or new_operation_id(),
            external_id=call_id,
        )
        self._operation_store()[key] = correlation
        self.log(
            "tool.call",
            tool=tool,
            input=tool_input,
            correlation=correlation,
            **({"call_id": call_id} if call_id is not None else {}),
            **metadata,
        )

    def tool_result(
        self,
        tool: str,
        output: Any | None = None,
        *,
        status: str = "success",
        operation_id: str | None = None,
        call_id: str | None = None,
        group_id: str | None = None,
        **metadata: Any,
    ) -> None:
        """Record a tool result, paired to :meth:`tool_call` by identity."""
        key = operation_id or call_id or f"__epi_auto_tool__:{tool}"
        correlation = self._operation_store().pop(key, None) or make_correlation(
            group_id or new_group_id(),
            operation_id or new_operation_id(),
            external_id=call_id,
        )
        self.log(
            "tool.response",
            tool=tool,
            output=output,
            status=status,
            correlation=correlation,
            **({"call_id": call_id} if call_id is not None else {}),
            **metadata,
        )

    async def alog_step(self, kind: str, content: Dict[str, Any]) -> None:
        """
        Async version of log_step for async agent frameworks.
        
        Args:
            kind: Step type
            content: Step data as dictionary
        """
        # Logging is CPU-bound, not I/O-bound, so just call sync version
        self.log_step(kind, content)

    def agent_run(
        self,
        agent_name: str,
        *,
        agent_type: str = "agent",
        user_input: Optional[Any] = None,
        goal: Optional[str] = None,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
        parent_run_id: Optional[str] = None,
        attempt: int = 1,
        resume_from: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentRun:
        """
        Create a high-level agent-run helper for AI systems and agent frameworks.

        Example:
            with record("refund.epi") as epi:
                with epi.agent_run("refund-agent", user_input="Refund order 123") as agent:
                    agent.message("user", "Refund order 123")
                    agent.tool_call("lookup_order", {"order_id": "123"})
                    agent.tool_result("lookup_order", {"status": "paid"})
                    agent.decision("approve_refund", confidence=0.93)
        """
        if not self._entered:
            raise RuntimeError("Cannot create agent run outside of context manager")

        return AgentRun(
            self.log_step,
            self.alog_step,
            agent_name,
            agent_type=agent_type,
            user_input=user_input,
            goal=goal,
            session_id=session_id,
            task_id=task_id,
            parent_run_id=parent_run_id,
            attempt=attempt,
            resume_from=resume_from,
            metadata=metadata,
        )

    def agent(
        self,
        agent_name: str,
        *,
        agent_type: str = "agent",
        user_input: Optional[Any] = None,
        goal: Optional[str] = None,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
        parent_run_id: Optional[str] = None,
        attempt: int = 1,
        resume_from: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentRun:
        """Alias for agent_run() to keep agent code concise."""
        return self.agent_run(
            agent_name,
            agent_type=agent_type,
            user_input=user_input,
            goal=goal,
            session_id=session_id,
            task_id=task_id,
            parent_run_id=parent_run_id,
            attempt=attempt,
            resume_from=resume_from,
            metadata=metadata,
        )
    
    def log_llm_request(
        self,
        model: str,
        payload: Dict[str, Any],
        *,
        operation_id: Optional[str] = None,
        call_id: Optional[str] = None,
        group_id: Optional[str] = None,
    ) -> None:
        """
        Log an LLM API request.
        
        Args:
            model: Model name (e.g., "gpt-4")
            payload: Request payload
            operation_id: Optional pairing id; pass the same value to
                ``log_llm_response`` to make the pair auditable by identity.
            call_id: Optional provider/tool identifier used as the pairing key.
            
        Note:
            This is typically called automatically by patchers.
            Manual use is for custom integrations.
        """
        content: Dict[str, Any] = {
            "provider": "custom",
            "model": model,
            "timestamp": utc_now_iso(),
            **payload,
        }
        if call_id is not None:
            content["call_id"] = call_id
        key = operation_id or call_id or "__epi_auto_llm__"
        corr = make_correlation(
            group_id or new_group_id(),
            operation_id or new_operation_id(),
            external_id=call_id,
        )
        self._operation_store()[key] = corr
        content["correlation"] = corr
        self.log_step("llm.request", content)
    
    def log_llm_response(
        self,
        response_payload: Dict[str, Any],
        *,
        operation_id: Optional[str] = None,
        call_id: Optional[str] = None,
        group_id: Optional[str] = None,
    ) -> None:
        """
        Log an LLM API response.

        Args:
            response_payload: Response data
            operation_id: Pairing id supplied to ``log_llm_request``.
            call_id: Optional provider/tool identifier used as the pairing key.

        Note:
            This is typically called automatically by patchers.
            Manual use is for custom integrations.
        """
        content: Dict[str, Any] = {
            "timestamp": utc_now_iso(),
            **response_payload,
        }
        key = operation_id or call_id or "__epi_auto_llm__"
        corr = self._operation_store().pop(key, None)
        content["correlation"] = corr or make_correlation(
            group_id or new_group_id(),
            operation_id or new_operation_id(),
            external_id=call_id,
        )
        self.log_step("llm.response", content)

    def log_validation(
        self,
        validator: str,
        result: str,
        input_ref: Optional[int] = None,
        output_ref: Optional[int] = None,
        score: Optional[float] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Log a validation event from Guardrails, Pydantic, Outlines, or custom validator.

        Args:
            validator: Name of validator (e.g., "guardrails", "pydantic", "outlines")
            result: Validation outcome: "pass", "fail", or "corrected"
            input_ref: Optional reference to input step index (0-indexed)
            output_ref: Optional reference to output step index or artifact path
            score: Optional confidence/severity score (0.0-1.0)
            details: Optional validator-specific details (error_type, message, suggestions, etc.)

        Example (fail with details):
            epi.log_validation(
                validator="guardrails",
                result="fail",
                score=0.1,
                input_ref=5,
                details={
                    "error_type": "RefusalValidationError",
                    "message": "Output contains refused topic"
                }
            )

        Example (corrected):
            epi.log_validation(
                validator="guardrails",
                result="corrected",
                input_ref=5,
                output_ref=6
            )
        """
        if not self._entered:
            raise RuntimeError("Cannot log validation outside of context manager")

        content = {"validator": validator, "result": result}

        if input_ref is not None:
            content["input_ref"] = input_ref
        if output_ref is not None:
            content["output_ref"] = output_ref
        if score is not None:
            content["score"] = score
        if details is not None:
            content["details"] = details

        kind = f"validation.{result}"
        self.log_step(kind, content)

    def log_llm_call(
        self, 
        response: Any, 
        messages: Optional[List[Dict[str, str]]] = None,
        provider: str = "auto"
    ) -> None:
        """
        Log a complete LLM call (request + response) from any provider.
        
        Auto-detects OpenAI, Anthropic, and Gemini response objects.
        This is the RECOMMENDED way to log LLM calls without monkey patching.
        
        Args:
            response: The LLM response object (OpenAI, Anthropic, Gemini, etc.)
            messages: Optional original messages (for request logging)
            provider: Provider name ("auto" to detect, or "openai", "anthropic", etc.)
            
        Example:
            with record("my_agent.epi") as epi:
                response = client.chat.completions.create(
                    model="gpt-4",
                    messages=[{"role": "user", "content": "Hello"}]
                )
                epi.log_llm_call(response, messages=[{"role": "user", "content": "Hello"}])
        """
        if not self._entered:
            raise RuntimeError("Cannot log LLM call outside of context manager")
        
        # Auto-detect provider and extract data
        model = "unknown"
        content = ""
        usage = None
        choices = []
        
        # Try OpenAI format
        if hasattr(response, "choices") and hasattr(response, "model"):
            provider = "openai" if provider == "auto" else provider
            served_model = scalar(getattr(response, "model", None))
            model = served_model or "unknown"
            
            raw_choices = getattr(response, "choices", None)
            raw_choices = raw_choices if isinstance(raw_choices, (list, tuple)) else []
            choices = []
            for choice in raw_choices:
                entry = openai_choice(choice)
                choices.append(entry)
                if not content:
                    text = entry["message"].get("content")
                    content = text if isinstance(text, str) else ""
            
            usage_obj = getattr(response, "usage", None)
            if usage_obj is not None:
                usage = {
                    "prompt_tokens": scalar(getattr(usage_obj, "prompt_tokens", None)),
                    "completion_tokens": scalar(getattr(usage_obj, "completion_tokens", None)),
                    "total_tokens": scalar(getattr(usage_obj, "total_tokens", None)),
                }
                if all(v is None for v in usage.values()):
                    usage = None
        
        # Try Anthropic format
        elif hasattr(response, "content") and hasattr(response, "model"):
            provider = "anthropic" if provider == "auto" else provider
            served_model = scalar(getattr(response, "model", None))
            model = served_model or "unknown"
            
            # Anthropic returns content as a list of blocks; tool_use blocks are
            # the decision and used to be dropped here too.
            blocks = anthropic_blocks(response)
            text_parts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
            content = "".join(text_parts)
            choices = [{"message": {"role": "assistant", "content": content}}]
            tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
            if tool_uses:
                choices[0]["message"]["tool_uses"] = tool_uses
            
            usage_obj = getattr(response, "usage", None)
            if usage_obj is not None:
                usage = {
                    "input_tokens": scalar(getattr(usage_obj, "input_tokens", None)),
                    "output_tokens": scalar(getattr(usage_obj, "output_tokens", None)),
                }
                if all(v is None for v in usage.values()):
                    usage = None
        
        # Try Gemini format
        elif hasattr(response, "text") and hasattr(response, "candidates"):
            provider = "gemini" if provider == "auto" else provider
            model = "gemini"
            content = getattr(response, "text", "")
            choices = [{"message": {"role": "assistant", "content": content}}]
        
        # Fallback: try to extract as dict or string
        else:
            provider = provider if provider != "auto" else "unknown"
            if isinstance(response, dict):
                content = str(response.get("content", response))
            else:
                content = str(response)
            choices = [{"message": {"role": "assistant", "content": content}}]
        
        # Log request if messages provided. The identity is only emitted when
        # both sides of the pair are recorded: a response-only call would
        # otherwise look like a governed orphan.
        correlation = (
            make_correlation(new_group_id(), new_operation_id())
            if messages
            else None
        )
        if messages:
            self.log_step("llm.request", {
                "provider": provider,
                "model": model,
                "messages": messages,
                "timestamp": utc_now_iso(),
                "correlation": correlation,
            })
        
        # Log response
        response_data = {
            "provider": provider,
            "model": model,
            "choices": choices,
            "timestamp": utc_now_iso(),
        }
        if usage:
            response_data["usage"] = usage

        # Provider-side identity of this exact answer (request id, model
        # snapshot, fingerprint), so a reader can trace it back.
        try:
            if provider == "openai":
                meta = openai_response_meta(response)
                meta.pop("served_model", None)  # already in "model"
                response_data.update(meta)
            elif provider == "anthropic":
                meta = anthropic_response_meta(response)
                meta.pop("served_model", None)
                response_data.update(meta)
        except Exception:  # noqa: BLE001 - identity is a bonus, not a reason to drop the step
            pass

        # Flat, readable decisions: for most agents the tool call is the answer.
        decisions = [
            call
            for choice in choices
            for call in (choice.get("message", {}).get("tool_calls") or [])
        ]
        if decisions:
            response_data["tool_calls"] = tool_call_summary(decisions)
        tool_uses = [
            block
            for choice in choices
            for block in (choice.get("message", {}).get("tool_uses") or [])
        ]
        if tool_uses:
            response_data["tool_uses"] = tool_uses

        if correlation is not None:
            response_data["correlation"] = correlation
        self.log_step("llm.response", response_data)
    
    def decision(
        self,
        decision: str,
        *,
        output: Optional[Any] = None,
        confidence: Optional[float] = None,
        rationale: Optional[str] = None,
        basis: Optional[Any] = None,
        review_required: Optional[bool] = None,
        **metadata: Any,
    ) -> None:
        """Record one agent decision, without opening an ``agent_run`` block.

        The same step ``agent.decision()`` writes, for the flat style:

            with record("claim.epi") as epi:
                epi.tool_call("lookup_policy", {"policy": "HO3"})
                epi.decision("deny_claim", rationale="excluded peril",
                             basis={"policy": "HO3-4.2"})

        ``decision`` is the outcome, ``rationale`` the reason, ``basis`` the data
        it relied on.
        """
        if not self._entered:
            raise RuntimeError("Cannot log a decision outside of context manager")
        self.log_step(
            "agent.decision",
            _compact_payload(
                {
                    "decision": decision,
                    "output": output,
                    "confidence": confidence,
                    "rationale": rationale,
                    "basis": basis,
                    "review_required": review_required,
                    **metadata,
                }
            ),
        )

    def log_chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        response_content: str,
        provider: str = "custom",
        usage: Optional[Dict[str, int]] = None,
        **metadata
    ) -> None:
        """
        Simplified logging for chat completions.
        
        Use this when you have the raw data instead of response objects.
        
        Args:
            model: Model name (e.g., "gpt-4", "claude-3")
            messages: The messages sent to the model
            response_content: The assistant's response text
            provider: Provider name (default: "custom")
            usage: Optional token usage dict
            **metadata: Additional metadata to include
            
        Example:
            epi.log_chat(
                model="gpt-4",
                messages=[{"role": "user", "content": "Hello"}],
                response_content="Hi there!",
                tokens=150
            )
        """
        if not self._entered:
            raise RuntimeError("Cannot log chat outside of context manager")
        
        correlation = make_correlation(new_group_id(), new_operation_id())

        # Log request
        self.log_step("llm.request", {
            "provider": provider,
            "model": model,
            "messages": messages,
            "timestamp": utc_now_iso(),
            "correlation": correlation,
            **metadata
        })
        
        # Log response
        response_data = {
            "provider": provider,
            "model": model,
            "choices": [{"message": {"role": "assistant", "content": response_content}}],
            "timestamp": utc_now_iso(),
            "correlation": correlation,
        }
        if usage:
            response_data["usage"] = usage
        
        self.log_step("llm.response", response_data)
    
    def log_artifact(
        self,
        file_path: Path,
        archive_path: Optional[str] = None
    ) -> None:
        """
        Log a file artifact.
        
        Copies the file into the recording's artifacts directory.
        
        Args:
            file_path: Path to file to capture
            archive_path: Optional path within .epi archive (default: artifacts/<filename>)
            
        Example:
            # Capture output file
            with open("results.json", "w") as f:
                json.dump(data, f)
            
            epi.log_artifact(Path("results.json"))
        """
        if not self._entered:
            raise RuntimeError("Cannot log artifact outside of context manager")
        
        if not file_path.exists():
            raise FileNotFoundError(f"Artifact file not found: {file_path}")
        
        # Determine archive path
        if archive_path is None:
            archive_path = f"artifacts/{file_path.name}"
        archive_path = _normalize_archive_path(archive_path)

        # Copy file to the path inside the workspace that matches archive_path
        dest_path = self.temp_dir.joinpath(*PurePosixPath(archive_path).parts)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file_path, dest_path)
        
        # Log artifact step
        self.log_step("artifact.captured", {
            "source_path": str(file_path),
            "archive_path": archive_path,
            "size_bytes": file_path.stat().st_size,
            "timestamp": utc_now_iso()
        })
    
    # ---- Internal step kinds that are not meaningful to show in the summary ----
    _INTERNAL_STEP_KINDS = frozenset({
        "session.start", "session.end", "session.error",
        "environment.captured", "environment.capture_failed",
        "security.redaction",
    })

    def _print_session_summary(self, signed: bool) -> None:
        """Print a concise post-run summary to stderr."""
        if os.getenv("EPI_QUIET", "0") == "1":
            return

        counts = {}
        if self.recording_context:
            counts = dict(self.recording_context._step_counts)

        # Filter out infrastructure-only kinds for the count
        user_counts = {k: v for k, v in counts.items() if k not in self._INTERNAL_STEP_KINDS}
        total_user_steps = sum(user_counts.values())

        # Build a short breakdown of the most meaningful kinds
        DISPLAY_GROUPS = [
            ("llm", ["llm.response", "llm.request", "llm.error"]),
            ("tool", ["tool.call", "tool.response"]),
            ("decision", ["agent.decision"]),
            ("message", ["agent.message"]),
            ("approval", ["agent.approval.request", "agent.approval.response"]),
            ("print", ["stdout.print", "stderr.print"]),
        ]
        parts = []
        shown_kinds: set = set()
        for label, kinds in DISPLAY_GROUPS:
            group_count = sum(user_counts.get(k, 0) for k in kinds)
            shown_kinds.update(kinds)
            if group_count:
                parts.append(f"{group_count}x {label}")

        # Any remaining user-defined kinds
        remaining = {k: v for k, v in user_counts.items() if k not in shown_kinds}
        if remaining:
            other_total = sum(remaining.values())
            parts.append(f"{other_total}x custom")

        trust = "Signed \u2713" if signed else "Unsigned"
        path_str = str(self.output_path)

        # Print to the real stderr (may have been swapped during capture)
        target = self._original_stderr if self._original_stderr is not None else sys.stderr
        total_records = getattr(self.recording_context, "step_index", total_user_steps)
        print(
            f"\n[EPI] {total_user_steps} decision steps "
            f"({total_records} records incl. session/environment) \u2192 "
            f"{path_str}  {trust}",
            file=target,
        )
        if parts:
            breakdown = " \u00b7 ".join(parts)
            print(f"      {breakdown}", file=target)
        if os.getenv("EPI_COMPACT_SUMMARY", "0") == "1":
            # `epi demo` stays readable: skip the policy/heuristic detail
            # lines below. `epi record` still prints them.
            print(file=target)
            return
        # Seal-time policy/fault snapshot (reads sealed analysis — no extra user command)
        try:
            from epi_core.artifact_summary import format_artifact_run_summary_lines

            for line in format_artifact_run_summary_lines(
                self.output_path, signed=signed
            ):
                print(f"      {line}", file=target)
        except Exception:
            print(f"      epi view {self.output_path.name}", file=target)
        print(file=target)

    def _observed_model_components(self) -> list[dict[str, Any]]:
        """Distinct model ids that actually answered, read from the sealed steps."""
        if not self.temp_dir:
            return []
        steps_path = Path(self.temp_dir) / "steps.jsonl"
        found: dict[str, dict[str, Any]] = {}
        try:
            lines = list(iter_jsonl_lines(steps_path.read_text(encoding="utf-8")))
        except Exception:
            return []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                step = json.loads(line)
            except Exception:
                continue
            kind = str(step.get("kind") or "")
            if not (kind.startswith("llm.") or kind in ("agent.decision", "agent.run.start")):
                continue
            content = step.get("content") if isinstance(step.get("content"), dict) else {}
            nested = []
            for key in ("request", "response"):
                if isinstance(content.get(key), dict):
                    nested.append(content[key])
            candidates = [content, *nested]
            model = None
            provider = None
            for source in candidates:
                for key in ("model", "model_id", "model_name"):
                    value = source.get(key)
                    if isinstance(value, str) and value.strip():
                        model = value.strip()
                        break
                for key in ("provider", "vendor", "api_provider"):
                    value = source.get(key)
                    if isinstance(value, str) and value.strip():
                        provider = value.strip()
                        break
                if model:
                    break
            if not model:
                continue
            identifier = model if ":" in model else (f"{provider}:{model}" if provider else model)
            found.setdefault(
                identifier,
                {
                    "type": "model",
                    "name": identifier,
                    "identifier": identifier,
                    "observed": True,
                },
            )
        return list(found.values())

    def _release_manifest_fields(
        self,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]] | None]:
        """release_ref + runtime_components, computed before signing.

        Never raises on a changed file unless the caller opted into
        ``release_strict=True``: a prompt edited mid-run is recorded as DRIFT
        and a capture gap, not as a failure of the decision.
        """
        if not self.release_document:
            return None, None
        from epi_core.release import sha256_file

        ref = {
            "release_id": str(self.release_document.get("release_id") or ""),
            "release_digest": str(self.release_document.get("release_digest") or ""),
        }
        runtime: list[dict[str, Any]] = []
        drift = False
        for component in self._declared_components:
            entry: dict[str, Any] = {
                "type": component.get("type"),
                "name": component.get("name"),
                "observed": True,
            }
            if component.get("path"):
                entry["path"] = component.get("path")
            if component.get("sha256"):
                path = Path(str(component.get("path") or ""))
                try:
                    at_seal = sha256_file(path) if path.is_file() else ""
                except Exception:
                    at_seal = ""
                entry["sha256"] = at_seal or component["sha256"]
                entry["sha256_at_start"] = component["sha256"]
                entry["sha256_at_seal"] = at_seal
                if not at_seal:
                    entry["observed"] = False
                    entry["drift_reason"] = "file disappeared during the run"
                    drift = True
                elif at_seal != component["sha256"]:
                    entry["drift"] = True
                    entry["drift_reason"] = "changed during the run"
                    drift = True
            if component.get("identifier"):
                entry["identifier"] = component.get("identifier")
            if component.get("dirty"):
                entry["dirty"] = True
            runtime.append(entry)

        # The policy EPI actually loaded: an explicitly declared policy wins;
        # otherwise the same epi_policy.json load_policy() would read.
        if not any(item.get("type") == "policy" for item in runtime):
            candidate = Path.cwd() / "epi_policy.json"
            if candidate.is_file():
                try:
                    runtime.append(
                        {
                            "type": "policy",
                            "name": candidate.name,
                            "path": str(candidate),
                            "sha256": sha256_file(candidate),
                            "observed": True,
                        }
                    )
                except Exception:
                    pass

        runtime.extend(self._observed_model_components())

        if drift:
            try:
                from epi_core.checkpoints import record_gap

                record_gap(
                    Path(self.temp_dir),
                    "a release component changed between record start and seal "
                    "(see manifest.runtime_components)",
                )
            except Exception:
                pass
        if drift and self.release_strict:
            raise RuntimeError(
                "a release component changed during the run and release_strict=True"
            )
        return ref, runtime

    def _witness_sources(self) -> tuple[list[str], str | None]:
        """Witness URLs and secret, explicit first, then the saved Cloud config."""
        from epi_core.webhook import split_witness_urls

        urls = split_witness_urls(
            getattr(self, "witness_url", None) or os.environ.get("EPI_WITNESS_URL")
        )
        secret = getattr(self, "witness_secret", None) or os.environ.get("EPI_WITNESS_SECRET") or None
        if urls:
            return urls, secret
        try:
            import json as _json
            import os as _os
            from pathlib import Path as _Path

            from epi_core.paths import cloud_config_path as _cloud_config_path

            _cfg = _cloud_config_path()
            if _cfg.exists():
                _saved = _json.loads(_cfg.read_text(encoding="utf-8"))
                if isinstance(_saved, dict):
                    if isinstance(_saved.get("witness_url"), str) and _saved["witness_url"].strip():
                        return split_witness_urls(_saved["witness_url"]), _saved.get("witness_secret") or None
        except Exception:
            pass
        return [], secret

    def _witness_seal(self, signed: bool) -> None:
        """Report the sealed file to customer witness endpoint(s).

        Hash-only payload (never content). Outbox-first with a bounded
        background delivery, so this never fails or slows the seal.
        """
        try:
            from epi_core.webhook import report_seal

            urls, secret = self._witness_sources()
            if not urls:
                return
            # The entries the pack allocated are the only ones we may report.
            # A mismatch is a wiring bug, never a silent fallback: say so and
            # record a capture gap on the artifact's evidence.
            try:
                from epi_core.audience import audience_for_url

                expected = (
                    set(self.audiences)
                    if self.customer
                    else {audience_for_url(u) for u in urls}
                )
                missing = sorted(a for a in expected if a not in self.seal_entries)
                if missing:
                    import logging

                    logging.getLogger("epi_recorder").warning(
                        "witness audience missing from the sealed pack: %s", missing
                    )
                    try:
                        from epi_core.checkpoints import record_gap

                        record_gap(Path(self.temp_dir), f"witness audience missing: {missing}")
                    except Exception:
                        pass
            except Exception:
                pass
            key_name: str | None = None
            signer = None
            if signed:
                try:
                    from epi_core.keys import KeyManager

                    km = KeyManager()
                    key_name = self.default_key_name
                    signer = km.load_private_key(key_name)
                except Exception:
                    key_name, signer = None, None
            entry = report_seal(
                self.output_path,
                urls=urls,
                secret=secret,
                key_name=key_name,
                signer=signer,
                goal=(
                    self._redact_text(self.goal, force=True)
                    if getattr(self, "witness_include_goal", False)
                    else None
                ),
                case_id=getattr(self, "case_id", None),
                customer=self.customer,
                audience_entries=self.seal_entries,
            )
            _print_witness_outcome(entry)
        except Exception:
            pass

    def _redact_text(self, text: Optional[str], *, force: bool = False) -> Optional[str]:
        """Redact free text that goes into the manifest or leaves the machine.

        ``goal`` and ``notes`` are written by the caller, so they can hold
        names, emails or account numbers just like captured steps. They get
        the same redaction as steps when ``redact`` is on. ``force`` applies
        it even with ``redact=False``: used for the witness report, which
        leaves the customer's environment and should never carry raw text.
        """
        if not text or not isinstance(text, str):
            return text
        if not (self.redact or force):
            return text
        try:
            redactor = getattr(self.recording_context, "redactor", None)
            if redactor is None or not getattr(redactor, "enabled", False):
                from epi_core.redactor import get_default_redactor

                redactor = get_default_redactor(literal_secrets=self.redact_secrets)
            redacted, _count = redactor.redact(text)
            return redacted
        except Exception:
            # Fail closed for anything leaving the machine.
            return "[goal withheld: redaction failed]" if force else text

    def _redact_value(self, value):
        """Redact structured manifest metadata (tags, metrics) like steps.

        Caller-written strings reach the signed manifest, so they get the
        same pattern + field-name redaction as captured steps. Respects
        ``redact=False`` (returns the value unchanged, as _redact_text does
        without ``force``).
        """
        if value is None or not getattr(self, "redact", True):
            return value
        try:
            redactor = getattr(self.recording_context, "redactor", None)
            if redactor is None or not getattr(redactor, "enabled", False):
                from epi_core.redactor import get_default_redactor

                redactor = get_default_redactor(literal_secrets=self.redact_secrets)
            redacted, _count = redactor.redact(value)
            return redacted
        except Exception:
            return value

    def _resolve_audiences(self) -> None:
        """Decide which witnesses this run is sealed for (before signing)."""
        try:
            from epi_core.audience import derive_audiences

            _witness_urls, _ = self._witness_sources()
            self.audiences = derive_audiences(self.customer, _witness_urls)
        except Exception:
            self.audiences = ["local:unwitnessed"]

    def _after_seal(self, signed: bool, success: bool) -> None:
        """Everything that follows a seal, in order. Never raises."""
        # Auto-SCITT anchor if configured
        if signed:
            self._auto_scitt_anchor()

        # Customer witness: hash-only seal report to endpoint(s) the
        # customer controls. Never fails or slows the seal (outbox +
        # daemon thread, bounded wait).
        self._witness_seal(signed)

        # Customer-owned storage: full `.epi` to the customer's own
        # bucket. Outbox-first, same guarantee as the witness.
        self._store_customer_copy()

        # Privacy-first opt-in telemetry: record that an artifact was created.
        # This is a no-op unless the user ran `epi telemetry enable`.
        try:
            from epi_core import telemetry as telemetry_core
            telemetry_core.record_first_use()
            telemetry_core.track_event(
                "epi.record.completed",
                {
                    "command": "record",
                    "source": "sdk",
                    "success": success,
                    "artifact_count": 1,
                    "artifact_bytes": self.output_path.stat().st_size,
                },
            )
        except Exception:
            # Telemetry must never break recording.
            pass

    def _auto_push_cloud(self) -> None:
        """Queue the sealed file for EPI Cloud auto-push. Never raises.

        The entry is durable before this returns; a daemon thread attempts the
        upload within ``EPI_AUTO_PUSH_TIMEOUT``. A failed/aborted attempt stays
        in the outbox and is retried on the next record() exit or by
        ``epi cloud flush``, so leaving the block never waits on the network.
        """
        try:
            from epi_cli.cloud import auto_push_sealed

            auto_push_sealed(
                self.output_path, wait=False, customer=self.customer
            )
        except Exception:
            pass

    def _store_customer_copy(self) -> None:
        """Upload the sealed file to the customer's own bucket, if configured.

        Outbox-first with a bounded background delivery, so this never fails
        or slows the seal. EPI Cloud never sees these bytes or credentials.
        """
        try:
            if not getattr(self, "storage_url", None):
                return
            from epi_core.storage_sink import store_customer_copy

            store_customer_copy(str(self.output_path), storage_url=self.storage_url)
        except Exception:
            pass

    def _capture_environment(self) -> None:
        """Capture environment snapshot and save to temp directory."""
        try:
            env_data = capture_full_environment(include_all_env_vars=False, redact_env_vars=True)
            env_file = self.temp_dir / "environment.json"
            env_file.write_text(json.dumps(env_data, indent=2), encoding="utf-8")
            
            # Log environment capture
            self.log_step("environment.captured", {
                "platform": env_data.get("os", {}).get("platform"),
                "python_version": env_data.get("python", {}).get("version"),
                "timestamp": utc_now_iso()
            })
        except Exception as e:
            # Non-fatal: log but continue
            self.log_step("environment.capture_failed", {
                "error": str(e),
                "timestamp": utc_now_iso()
            })
    
    def _auto_scitt_anchor(self) -> None:
        """Automatically anchor to SCITT if EPI_SCITT_AUTO_ANCHOR=1 is set."""
        try:
            from epi_recorder.auto_scitt import AutoSCITTAnchor
            from epi_core.keys import KeyManager
            from epi_core.container import EPIContainer

            anchor = AutoSCITTAnchor()
            if not anchor.is_configured():
                return

            km = KeyManager()
            if not km.has_key(self.default_key_name):
                return

            private_key = km.load_private_key(self.default_key_name)
            manifest = EPIContainer.read_manifest(self.output_path)
            anchor.anchor_if_configured(
                manifest, self.output_path, private_key, self.default_key_name
            )
        except Exception as exc:
            # Fail-open but visible: log + deadletter (opt-in) so transparency gap is auditable
            import warnings as _warnings
            _warnings.warn(f"EPI SCITT auto-anchor failed: {exc}", RuntimeWarning, stacklevel=3)
            import os as _os
            if _os.getenv("EPI_DEADLETTER", "0") == "1":
                try:
                    import json as _json
                    from pathlib import Path as _Path
                    p = _Path.cwd() / ".epi-deadletter.jsonl"
                    with open(p, "a", encoding="utf-8") as _f:
                        _f.write(_json.dumps({"kind": "scitt.auto_anchor", "deadletter": True, "error": str(exc)}) + "\n")
                except Exception:
                    pass

    def _sign_epi_file(self) -> bool:
        """Sign the .epi file with default key. Returns True if signed successfully.

        On failure the detail is kept on ``self._last_sign_error`` and also
        printed to stderr; callers that requested ``auto_sign=True`` fail
        closed in ``__exit__``/``__aexit__`` unless ``EPI_ALLOW_UNSIGNED=1``.
        """
        self._last_sign_error: str | None = None
        try:
            from epi_core.keys import (
                KeyManager,
                external_key_required,
                fingerprint_for_private_key,
                no_vault_key_message,
            )
            from epi_core.trust import sign_manifest
            
            # Load key manager
            km = KeyManager()
            
            # Check if default key exists
            if not km.has_key(self.default_key_name):
                # A vault key is required, so never write a file key here: it is
                # unusable for sealing, it blocks a later `epi keys link` (which
                # refuses when a key file exists), and it could be picked up
                # silently if the variable is unset later.
                if external_key_required():
                    self._last_sign_error = no_vault_key_message(self.default_key_name)
                    print(f"[EPI] {self._last_sign_error}", file=sys.stderr)
                    return False
                # Try to generate default key
                try:
                    km.generate_keypair(self.default_key_name)
                except Exception:
                    # If generation fails, skip signing
                    return False
            
            # Load private key
            private_key = km.load_private_key(self.default_key_name)
            
            # Extract, sign, and repack while preserving the current outer container format
            current_format = EPIContainer.detect_container_format(self.output_path)
            manifest = EPIContainer.read_manifest(self.output_path)
            
            # Embed DID:WEB identity binding if configured (merged, so a
            # construction-time org_root binding survives).
            if self.did_web:
                public_key_bytes = private_key.public_key().public_bytes(
                    encoding=serialization.Encoding.Raw,
                    format=serialization.PublicFormat.Raw,
                )
                fingerprint = hashlib.sha256(public_key_bytes).hexdigest()[:16]
                existing_gov = manifest.governance or {}
                if not isinstance(existing_gov, dict):
                    existing_gov = {}
                manifest.governance = {**existing_gov, "did": self.did_web}
                manifest.trust = {
                    "public_key_id": self.default_key_name,
                    "fingerprint": fingerprint,
                }
            # NOTE: org_root binding is applied at manifest construction
            # (__exit__/__aexit__), not here, so unsigned artifacts carry it.
            
            tmp_path = create_recording_workspace("epi_signing_")
            try:
                EPIContainer.unpack(self.output_path, tmp_path)

                # Re-pack from the extracted workspace so file manifests, viewer content,
                # and the outer envelope stay coherent after signing.
                # Notarization runs in this pack, after signer_function has set
                # public_key, so the RFC 3161 imprint binds the signing key.
                # record() skips the timestamp on its unsigned first pack for
                # exactly this reason (see __exit__).
                # Suppress checkpoints: a repacked/resealed artifact must not
                # silently generate new checkpoints that paper over missing ones.
                old_checkpoints = os.environ.get("EPI_CHECKPOINTS_ENABLED")
                os.environ["EPI_CHECKPOINTS_ENABLED"] = "0"
                try:
                    temp_output = self.output_path.with_suffix('.epi.tmp')
                    EPIContainer.pack(
                        tmp_path,
                        manifest,
                        temp_output,
                        signer_function=lambda current: sign_manifest(
                            current, private_key, self.default_key_name
                        ),
                        preserve_generated=True,
                        container_format=current_format,
                        embed_viewer=(current_format == EPI_CONTAINER_FORMAT_ENVELOPE),
                        generate_analysis=False,
                        seal_fingerprint=fingerprint_for_private_key(private_key),
                        audiences=self.audiences,
                        seal_entries=self.seal_entries,
                    )
                finally:
                    if old_checkpoints is None:
                        os.environ.pop("EPI_CHECKPOINTS_ENABLED", None)
                    else:
                        os.environ["EPI_CHECKPOINTS_ENABLED"] = old_checkpoints
                
                # Successfully created signed file, now replace the original
                # in one step (no window where the evidence is missing).
                os.replace(temp_output, self.output_path)
            finally:
                shutil.rmtree(tmp_path, ignore_errors=True)

            return True

        except Exception as e:
            self._last_sign_error = str(e)
            print(f"Warning: Failed to sign .epi file: {e}", file=sys.stderr)
            return False


def _print_witness_outcome(entry) -> None:
    """One line telling the sealer whether the customer got the seal report.

    With EPI_WITNESS_RESULT_FILE set (used by `epi demo`), the outcome is
    written there as JSON instead, so the caller shows it in its own output.
    """
    if not isinstance(entry, dict):
        return
    from urllib.parse import urlparse

    out = entry.get("_outcome") or {}
    host = lambda u: urlparse(u).netloc or u  # noqa: E731
    import os as _os

    try:
        _env_url = _os.getenv("EPI_WITNESS_URL")
    except Exception:
        _env_url = None
    _cloud_login_user = False
    _customer = None
    if not _env_url:
        # A cloud-login user never sets env vars: if cloud.json holds witness
        # settings, the stamp travelled password-free via `epi cloud login`.
        # With neither env nor saved settings we know nothing — keep the env hints.
        try:
            import json as _json
            from pathlib import Path as _Path

            from epi_core.paths import cloud_config_path as _cloud_config_path

            _cfg = _cloud_config_path()
            if _cfg.exists():
                _saved = _json.loads(_cfg.read_text(encoding="utf-8"))
                if isinstance(_saved, dict):
                    _cloud_login_user = bool(str(_saved.get("witness_url") or "").strip())
                    _customer = str(_saved.get("customer") or "").strip() or None
        except Exception:
            pass
    try:
        from epi_core.webhook import describe_witness_failure
    except Exception:  # pragma: no cover - same package
        describe_witness_failure = None  # type: ignore[assignment]
    delivered = [host(u) for u in out.get("delivered") or []]
    failed = out.get("failed") or {}
    still_sending = bool(out.get("pending") or out.get("error"))
    problems = []
    for url, err in failed.items():
        if describe_witness_failure is not None:
            info = describe_witness_failure(err, cloud_login=_cloud_login_user, customer=_customer)
        else:  # pragma: no cover
            info = {"status": None, "reason": str(err)[:120], "fix": "run: epi witness flush", "retry_helps": True}
        problems.append({"host": host(url), "error": str(err)[:200], **info})

    result_file = _os.getenv("EPI_WITNESS_RESULT_FILE")
    if result_file:
        try:
            import json as _json

            with open(result_file, "w", encoding="utf-8") as fh:
                _json.dump(
                    {
                        "delivered": delivered,
                        "failed": problems,
                        "still_sending": still_sending,
                        "cloud_login": _cloud_login_user,
                    },
                    fh,
                )
            return
        except Exception:
            pass

    if delivered:
        print(f"[EPI] Witness: delivered to {', '.join(delivered)}", file=sys.stderr)
    for item in problems:
        # QUEUED only when a later retry can deliver it; otherwise say plainly
        # that it was not delivered and give the one fix that works.
        lead = f"QUEUED for {item['host']}" if item.get("retry_helps") else f"NOT delivered to {item['host']}"
        print(f"[EPI] Witness: {lead}: {item['reason']} — {item['fix']}", file=sys.stderr)
    if still_sending:
        print(
            "[EPI] Witness: still sending in the background; "
            "check `epi witness status`.",
            file=sys.stderr,
        )


def _auto_generate_output_path(name_hint: Optional[str] = None) -> Path:
    """
    Auto-generate output path in ./epi-recordings/ directory.
    
    Args:
        name_hint: Optional base name hint (script name, function name, etc.)
        
    Returns:
        Path object for the .epi file
    """
    # Get recordings directory from env or default
    recordings_dir = Path(os.getenv("EPI_RECORDINGS_DIR", "epi-recordings"))
    recordings_dir.mkdir(parents=True, exist_ok=True)
    
    # Generate base name
    if name_hint:
        base = Path(name_hint).stem if "." in name_hint else name_hint
    else:
        base = "recording"
    
    # Generate timestamp
    timestamp = utc_now().strftime("%Y%m%d_%H%M%S")
    
    # Ensure .epi extension
    filename = f"{base}_{timestamp}.epi"

    # Two runs in the same second get -2, -3 ... instead of one file.
    return _avoid_overwrite(recordings_dir / filename, announce=False)


def _resolve_output_path(output_path: Optional[Path | str]) -> Path:
    """
    Resolve output path, adding .epi extension and default directory if needed.
    
    Args:
        output_path: User-provided path or None for auto-generation
        
    Returns:
        Resolved Path object
    """
    if output_path is None:
        return _auto_generate_output_path()
    return _avoid_overwrite(_place_output_path(output_path))


def _place_output_path(output_path: Path | str) -> Path:
    """Where a user-given name lands.

    A bare file name (``"demo.epi"``) goes to ``./epi-recordings/``. Anything
    with a folder in it (``"./demo.epi"``, ``"out/demo.epi"``, an absolute
    path) is written exactly where the user said.
    """
    raw = str(output_path)
    path = Path(output_path)

    # Add .epi extension if missing
    if path.suffix != ".epi":
        path = path.with_suffix(".epi")

    if path.is_absolute():
        return path

    recordings_dir = Path(os.getenv("EPI_RECORDINGS_DIR", "epi-recordings"))

    # Already under the recordings directory: use as-is (no double prefix).
    path_parts = path.parts
    if path_parts and path_parts[0] == recordings_dir.name:
        recordings_dir.mkdir(parents=True, exist_ok=True)
        return path

    explicit_dir = len(path_parts) > 1 or raw.startswith(("./", ".\\"))
    if explicit_dir:
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    recordings_dir.mkdir(parents=True, exist_ok=True)
    return recordings_dir / path


# While a run is going, its output name is held by ``<name>.epi.lock`` in the
# same folder, created atomically. A second run started at the same moment
# sees the lock and moves on to ``-2``. The output file itself is not touched
# until the seal, so a crashed run never leaves a fake .epi behind.
_claimed_locks: "set[str]" = set()
_claim_lock = threading.Lock()


def _lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _is_evidence(path: Path) -> bool:
    try:
        # An empty placeholder (e.g. a pre-created temp file) is not evidence.
        return path.exists() and path.stat().st_size > 0
    except OSError:
        return False


def _claim(path: Path) -> bool:
    """Atomically reserve ``path`` for this run. False if it is taken."""
    if _is_evidence(path):
        return False
    lock = _lock_path(path)
    try:
        fd = os.open(str(lock), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return False
    except OSError:
        # Cannot create here (read-only folder, missing drive...). Let the
        # seal report that with its own clear error.
        return True
    try:
        os.write(fd, f"EPI run in progress (pid {os.getpid()})\n".encode())
    finally:
        os.close(fd)
    if _is_evidence(path):  # sealed by another run between our two checks
        _remove_quietly(lock)
        return False
    with _claim_lock:
        _claimed_locks.add(str(lock))
    return True


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _release_unused_claim(path: Optional[Path]) -> None:
    """Drop this run's hold on its output name (after sealing, or on failure)."""
    if path is None:
        return
    lock = _lock_path(Path(path))
    with _claim_lock:
        if str(lock) not in _claimed_locks:
            return
        _claimed_locks.discard(str(lock))
    _remove_quietly(lock)


def _release_all_unused_claims() -> None:
    with _claim_lock:
        pending = list(_claimed_locks)
        _claimed_locks.clear()
    for key in pending:
        _remove_quietly(Path(key))


atexit.register(_release_all_unused_claims)


def _avoid_overwrite(path: Path, announce: bool = True) -> Path:
    """Never silently replace earlier evidence.

    The name is reserved atomically, so two runs started at the same moment
    with the same name get ``name.epi`` and ``name-2.epi``, never one file.
    If the file exists, seal to ``name-2.epi`` (``-3`` …) and say so.
    ``EPI_OVERWRITE=1`` restores replace-in-place.
    """
    if os.getenv("EPI_OVERWRITE", "").strip().lower() in ("1", "true", "yes"):
        return path
    candidate = path
    n = 1
    while not _claim(candidate):
        n += 1
        candidate = path.with_name(f"{path.stem}-{n}{path.suffix}")
    if candidate != path and announce:
        if _is_evidence(path):
            print(
                f"[EPI] kept the existing {path}; this run sealed to {candidate} instead "
                "(nothing overwritten; set EPI_OVERWRITE=1 to replace).",
                file=sys.stderr,
            )
        else:
            print(
                f"[EPI] {path} is being written by another run, so this run seals to "
                f"{candidate}. If no other run is going, a stopped run left "
                f"{_lock_path(path)} behind; delete it.",
                file=sys.stderr,
            )
    return candidate


# Convenience function for users (supports zero-config)
def record(
    output_path: Optional[Path | str] = None,
    workflow_name: Optional[str] = None,
    tags: Optional[List[str]] = None,
    auto_sign: bool = True,
    redact: bool = True,
    default_key_name: str = "default",
    # New metadata fields
    goal: Optional[str] = None,
    notes: Optional[str] = None,
    metrics: Optional[Dict[str, Union[float, str]]] = None,
    approved_by: Optional[str] = None,
    metadata_tags: Optional[List[str]] = None,  # Renamed to avoid conflict
    legacy_patching: bool = False,
    capture_prints: bool = True,
    capture_stderr: bool = False,
    redact_secrets: Optional[List[str]] = None,
    org_root: Optional[str] = None,
    did: Optional[str] = None,
    witness_url: Optional[str] = None,
    witness_secret: Optional[str] = None,
    witness_include_goal: bool = False,
    customer: Optional[str] = None,
    case_id: Optional[str] = None,
    storage_url: Optional[str] = None,
    with_viewer: bool = False,
    # Signed release records (docs/RELEASES.md)
    release: Optional[Union[str, Path]] = None,
    release_dir: Optional[Union[str, Path]] = None,
    release_strict: bool = False,
    policy: Optional[Union[Dict[str, str], List[str], str]] = None,
    prompts: Optional[Union[Dict[str, str], List[str], str]] = None,
    tools: Optional[Union[Dict[str, str], List[str], str]] = None,
    config: Optional[Union[Dict[str, str], List[str], str]] = None,
    git_commit: Optional[str] = None,
    capture_scope: Optional[Union[Dict[str, Any], List[str]]] = None,
) -> Union[EpiRecorderSession, Callable]:
    """
    Create an EPI recording session (context manager).
    
    Args:
        output_path: Path for output .epi file (optional - auto-generates if None)
        workflow_name: Descriptive name for workflow
        tags: Tags for categorization
        auto_sign: Whether to automatically sign on exit (default: True)
        redact: Whether to redact secrets (default: True)
        default_key_name: Name of key to use for signing (default: "default")
        goal: Goal or objective of this workflow execution
        notes: Additional notes or context about this workflow
        metrics: Key-value metrics for this workflow (accuracy, latency, etc.)
        approved_by: Person or entity who approved this workflow execution
        metadata_tags: Tags for categorizing this workflow (renamed from tags to avoid conflict)
        did: DID:WEB identifier bound at seal time (EPI_DID fallback)
        witness_url: Customer witness endpoint(s), comma-separated (EPI_WITNESS_URL fallback)
        witness_secret: HMAC secret for witness delivery (EPI_WITNESS_SECRET fallback)
        witness_include_goal: Include the goal in the witness payload (default False)
        customer: Stable audience for the seal chain (e.g. "acme-bank"). Keeps
            one chain continuous when the witness URL changes; without it the
            audience is derived from the witness destination.
        storage_url: Customer-owned bucket (s3://bucket[/prefix]) for every
            sealed `.epi` (EPI_STORAGE_URL fallback, endpoint via
            EPI_STORAGE_ENDPOINT). Outbox-first; never fails/slows the seal.
        **kwargs: Additional arguments (backward compatibility)
        
    Returns:
        EpiRecorderSession context manager or decorated function
        
    Example:
        from epi_recorder import record
        
        # Zero-config (auto-generates filename in ./epi-recordings/)
        with record():
            # Your code here
            pass
        
        # With custom name
        with record("my_workflow"):
            # Your code here
            pass
        
        # With metadata
        with record(
            goal="reduce hallucinations",
            notes="switched to GPT-4",
            metrics={"accuracy": 0.89},
            approved_by="alice@company.com",
            metadata_tags=["prod-candidate"]
        ):
            # Your code here
            pass
        
        # Decorator usage
        @record
        def main():
            # Your code here
            pass
            
        # Decorator with metadata
        @record(goal="decorator test", metrics={"test_score": 0.95})
        def main():
            # Your code here
            pass
    """
    def _release_doc() -> Optional[Dict[str, Any]]:
        if release is None:
            return None
        from epi_core.release import ReleaseError, load_release, resolve_release

        release_path: Path | None = None
        candidate = Path(str(release)).expanduser()
        if candidate.is_file():
            release_path = candidate
        elif release_dir is not None or os.environ.get("EPI_RELEASE_DIR"):
            resolved = resolve_release(
                {"release_id": str(release), "release_digest": ""},
                release_dir=release_dir or os.environ.get("EPI_RELEASE_DIR"),
            )
            if resolved.get("status") != "found":
                raise ReleaseError(
                    f"cannot resolve release {release!r}: {resolved.get('detail')}"
                )
            release_path = Path(resolved["path"])
        else:
            raise ReleaseError(
                f"release {release!r} is not a .epi file and no release_dir/ "
                "EPI_RELEASE_DIR was given"
            )
        return load_release(release_path)["document"]

    def _make_session(name_hint: str) -> EpiRecorderSession:
        auto_path = _auto_generate_output_path(name_hint)
        release_document = _release_doc()
        return EpiRecorderSession(
            auto_path,
            workflow_name or name_hint,
            tags=tags,
            auto_sign=auto_sign,
            redact=redact,
            default_key_name=default_key_name,
            goal=goal,
            notes=notes,
            metrics=metrics,
            approved_by=approved_by,
            metadata_tags=metadata_tags,
            legacy_patching=legacy_patching,
            capture_prints=capture_prints,
            capture_stderr=capture_stderr,
            redact_secrets=redact_secrets,
            org_root=org_root,
            did=did,
            witness_url=witness_url,
            witness_secret=witness_secret,
            witness_include_goal=witness_include_goal,
            customer=customer,
            case_id=case_id,
            storage_url=storage_url,
            with_viewer=with_viewer,
            release_document=release_document,
            release_strict=release_strict,
            policy=policy,
            prompts=prompts,
            tools=tools,
            config=config,
            git_commit=git_commit,
            capture_scope=capture_scope,
        )

    def _wrap(func: Callable) -> Callable:
        """Wrap sync or async function for EPI recording."""
        if asyncio.iscoroutinefunction(func):
            @functools.wraps(func)
            async def async_wrapper(*args, **kwargs):
                async with _make_session(func.__name__):
                    return await func(*args, **kwargs)
            return async_wrapper
        else:
            @functools.wraps(func)
            def sync_wrapper(*args, **kwargs):
                with _make_session(func.__name__):
                    return func(*args, **kwargs)
            return sync_wrapper

    class _RecordHandle:
        """Supports both `with record(...)` and `@record(...)` for the same call."""

        def __init__(self, name_hint: str = "workflow"):
            self._name_hint = name_hint
            self._session: EpiRecorderSession | None = None

        def __enter__(self):
            self._session = _make_session(self._name_hint)
            return self._session.__enter__()

        def __exit__(self, exc_type, exc, tb):
            assert self._session is not None
            return self._session.__exit__(exc_type, exc, tb)

        def __call__(self, func: Callable) -> Callable:
            return _wrap(func)

    # Bare decorator: @record
    if callable(output_path):
        return _wrap(output_path)

    # Path provided: normal context manager
    if output_path is not None:
        resolved_path = _resolve_output_path(output_path)
        return EpiRecorderSession(
            resolved_path,
            workflow_name,
            tags=tags,
            auto_sign=auto_sign,
            redact=redact,
            default_key_name=default_key_name,
            goal=goal,
            notes=notes,
            metrics=metrics,
            approved_by=approved_by,
            metadata_tags=metadata_tags,
            legacy_patching=legacy_patching,
            capture_prints=capture_prints,
            capture_stderr=capture_stderr,
            redact_secrets=redact_secrets,
            org_root=org_root,
            did=did,
            witness_url=witness_url,
            witness_secret=witness_secret,
            witness_include_goal=witness_include_goal,
            customer=customer,
            case_id=case_id,
            storage_url=storage_url,
            with_viewer=with_viewer,
            release_document=_release_doc(),
            release_strict=release_strict,
            policy=policy,
            prompts=prompts,
            tools=tools,
            config=config,
            git_commit=git_commit,
            capture_scope=capture_scope,
        )

    # Zero-config / metadata-only: works as both context manager and decorator
    #   with record(goal="..."): ...
    #   @record(goal="...")
    #   def main(): ...
    hint = workflow_name or "workflow"
    return _RecordHandle(hint)


class _BootstrapSessionProxy:
    """Minimal session proxy exposed when recording is active via bootstrap."""

    def __init__(self, recording_context: RecordingContext):
        self._recording_context = recording_context

    def log_step(self, kind: str, content: Dict[str, Any]) -> None:
        self._recording_context.add_step(kind, content)

    def log(self, kind: str, content: Dict[str, Any] | None = None, **kwargs: Any) -> None:
        if content is None:
            content = dict(kwargs)
        elif kwargs:
            merged = dict(content)
            merged.update(kwargs)
            content = merged
        self.log_step(kind, content)

    async def alog_step(self, kind: str, content: Dict[str, Any]) -> None:
        self.log_step(kind, content)

    def agent_run(
        self,
        agent_name: str,
        *,
        agent_type: str = "agent",
        user_input: Optional[Any] = None,
        goal: Optional[str] = None,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
        parent_run_id: Optional[str] = None,
        attempt: int = 1,
        resume_from: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentRun:
        return AgentRun(
            self.log_step,
            self.alog_step,
            agent_name,
            agent_type=agent_type,
            user_input=user_input,
            goal=goal,
            session_id=session_id,
            task_id=task_id,
            parent_run_id=parent_run_id,
            attempt=attempt,
            resume_from=resume_from,
            metadata=metadata,
        )

    def agent(
        self,
        agent_name: str,
        *,
        agent_type: str = "agent",
        user_input: Optional[Any] = None,
        goal: Optional[str] = None,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
        parent_run_id: Optional[str] = None,
        attempt: int = 1,
        resume_from: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentRun:
        return self.agent_run(
            agent_name,
            agent_type=agent_type,
            user_input=user_input,
            goal=goal,
            session_id=session_id,
            task_id=task_id,
            parent_run_id=parent_run_id,
            attempt=attempt,
            resume_from=resume_from,
            metadata=metadata,
        )


# Make it easy to get current session
def get_current_session() -> Optional[Any]:
    """
    Get the currently active recording session (if any).
    
    Returns:
        EpiRecorderSession or None
    """
    active = getattr(_thread_local, 'active_session', None)
    if active is not None:
        return active

    # epi run/bootstrap mode: expose a minimal manual logging surface.
    context = get_recording_context()
    if context is not None:
        return _BootstrapSessionProxy(context)

    # Threads started by the application do not inherit thread-locals or
    # contextvars. If exactly one recording is active in this process, a
    # wrapped call on such a thread belongs to it; attribute it rather than
    # silently dropping the evidence. With several recordings active we
    # cannot know which one, so keep returning None (the wrapper warns).
    return _sole_active_session()



 
