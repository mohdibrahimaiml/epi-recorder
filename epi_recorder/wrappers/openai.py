"""
OpenAI wrapper for EPI tracing.

Provides a proxy wrapper that automatically logs all LLM calls
without monkey patching.
"""

import inspect
import os
import time
import warnings
from typing import Any

from epi_core.operation_identity import (
    make_correlation,
    new_group_id,
    new_operation_id,
)
from epi_core.time_utils import utc_now_iso
from epi_recorder.wrappers.base import TracedClientBase, is_async_resource
from epi_recorder.wrappers._streams import AsyncManager, AsyncStream, StreamRecorder, SyncManager, SyncStream
from epi_recorder.wrappers._extract import (
    openai_choice,
    openai_request_fields,
    openai_response_meta,
    scalar,
    tool_call_summary,
)


class _ManagedStream:
    """Iterator that finalizes the recording when closed, broken out of or GC'd.

    A bare generator only runs its ``finally`` when it is closed or collected.
    ``for chunk in stream: break`` leaves the generator alive, so the cancelled
    terminal was delayed until garbage collection. This wrapper closes
    deterministically and supports ``with client...create(stream=True) as s``.
    """

    def __init__(self, generator: Any) -> None:
        self._generator = generator
        self._closed = False

    def __iter__(self) -> "_ManagedStream":
        return self

    def __next__(self) -> Any:
        return next(self._generator)

    def __enter__(self) -> "_ManagedStream":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        close = getattr(self._generator, "close", None)
        if close is not None:
            close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            # Finalization must never raise during interpreter shutdown.
            pass


def _openai_usage(usage_obj: Any) -> dict | None:
    """Token counts, or ``None`` when the provider did not report any."""
    if usage_obj is None:
        return None
    usage = {
        "prompt_tokens": scalar(getattr(usage_obj, "prompt_tokens", None)),
        "completion_tokens": scalar(getattr(usage_obj, "completion_tokens", None)),
        "total_tokens": scalar(getattr(usage_obj, "total_tokens", None)),
    }
    return usage if any(v is not None for v in usage.values()) else None


class TracedCompletions:
    """Proxy wrapper for openai.chat.completions."""
    
    def __init__(self, completions: Any, provider: str = "openai"):
        self._completions = completions
        self._provider = provider
    
    def _get_session(self):
        """Get the current active EPI recording session."""
        from epi_recorder.api import get_current_session
        return get_current_session()
    
    def create(self, *args, **kwargs) -> Any:
        """
        Create a chat completion with automatic EPI tracing.

        All arguments are passed through to the underlying client.
        Automatically routes to streaming handler when stream=True.
        """
        return self._invoke(self._completions.create, *args, **kwargs)

    def parse(self, *args, **kwargs) -> Any:
        """Structured outputs (``client.chat.completions.parse``).

        Same recording as ``create`` — the difference is only which SDK method
        fires — so the parsed object comes back untouched.
        """
        return self._invoke(self._completions.parse, *args, **kwargs)

    def stream(self, *args, **kwargs) -> Any:
        """``with client.chat.completions.stream(...)``, recorded as it goes.

        Wraps the SDK's own manager so ``get_final_completion()`` and the SDK's
        event objects behave exactly as they do unwrapped.
        """
        stream_helper = getattr(self._completions, "stream", None)
        if stream_helper is None:
            return self._create_streaming(*args, **kwargs)
        ctx = self._begin_stream(kwargs)
        recorder = self._make_recorder(ctx)
        if is_async_resource(self._completions):
            return AsyncManager(stream_helper(*args, **kwargs), recorder)
        return SyncManager(stream_helper(*args, **kwargs), recorder)

    def _invoke(self, call, *args, **kwargs) -> Any:
        session = self._get_session()

        # Warn on every call path (non-streaming and streaming) so the
        # developer sees the message regardless of how they use the client.
        if session is None:
            from epi_recorder.api import has_active_recordings

            # If recordings are open but this call cannot be attributed to one
            # (several are active and this thread did not inherit a context),
            # the call WILL be lost. That must never be silenced by EPI_QUIET.
            ambiguous = has_active_recordings()
            if os.getenv("EPI_ENFORCE") == "1":
                raise RuntimeError("EPI_ENFORCE=1: wrap_openai() call rejected - no record() context")
            elif ambiguous or os.getenv("EPI_QUIET", "0") != "1":
                if ambiguous:
                    warnings.warn(
                        "wrap_openai() call could not be attributed to a recording: "
                        "several record() sessions are active and this thread has no "
                        "propagated context. This call is NOT captured. Use "
                        "contextvars.copy_context().run(...) in worker threads.",
                        stacklevel=2,
                    )
                else:
                    warnings.warn(
                    "wrap_openai() call detected outside a record() context — no evidence will be captured. "
                    "Did you forget `with record('my_agent.epi'):`? "
                    "Set EPI_QUIET=1 to suppress this warning.",
                    stacklevel=2,
                )

        # Route streaming calls to dedicated handler. The wrapper is both an
        # iterator and a context manager, and closes deterministically.
        if kwargs.get("stream", False):
            return self._create_streaming(*args, **kwargs)

        # Extract request info
        model = kwargs.get("model", "unknown")
        messages = kwargs.get("messages", [])
        # Settings that changed the answer, and the tools the model could pick
        # from. Without these a reader cannot tell what the model was allowed
        # to decide.
        request_fields = openai_request_fields(kwargs)

        # One observed attempt gets one EPI-owned identity. The provider's own
        # retries are invisible to this wrapper and are not represented.
        correlation = make_correlation(new_group_id(), new_operation_id())

        # Log request if session is active
        if session:
            import hashlib as _hashlib
            import json as _json
            try:
                _canonical_msg = _json.dumps(messages, sort_keys=True, ensure_ascii=False, default=str)
            except Exception:
                _canonical_msg = str(messages)
            pre_hash_hex = _hashlib.sha256((_canonical_msg + str(model)).encode("utf-8")).hexdigest()
            session.log_step("llm.request", {
                "provider": self._provider,
                "model": model,
                "messages": messages,
                "timestamp": utc_now_iso(),
                "pre_commit_hash": pre_hash_hex,
                "correlation": correlation,
                **request_fields,
            })
            # Pre-execution commitment: log intent before the API call fires.
            session.log_step("llm.pre_commit", {
                "provider": self._provider,
                "model": model,
                "messages_hash": pre_hash_hex,
                "message_count": len(messages),
                "timestamp": utc_now_iso(),
                "correlation": correlation,
            })
            # NOTE: per-call TSA anchoring was attempted here (notarize the
            # pre-commit hash on every LLM call) and deliberately removed.
            # A network round-trip to an external authority in the path of
            # every model call makes recorder reliability hostage to TSA
            # uptime. Heartbeat checkpoints (epi_core/checkpoints.py) provide
            # the same forward-security property at a fraction of the
            # coupling. See docs/THREAT_MODEL.md Assumptions.
        
        # Call original method
        start_time = time.time()
        try:
            response = call(*args, **kwargs)
            if inspect.isawaitable(response):
                # AsyncOpenAI returns a coroutine: the answer does not exist
                # until the caller awaits, so log it there. Logging here wrote
                # the coroutine into the record and the file showed no answer.
                return self._await_and_log(
                    response,
                    session=session,
                    model=model,
                    start_time=start_time,
                    correlation=correlation,
                )
            latency = time.time() - start_time
            self._log_response(
                session, response, model=model, latency=latency, correlation=correlation
            )
            return response

        except Exception as e:
            latency = time.time() - start_time
            
            # Log error if session is active
            if session:
                session.log_step("llm.error", {
                    "provider": self._provider,
                    "model": model,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "latency_seconds": round(latency, 3),
                    "timestamp": utc_now_iso(),
                    "correlation": correlation,
                })
            
            raise

    def _log_response(self, session, response, *, model, latency, correlation) -> None:
        """Record the answer the caller received (sync or already awaited)."""
        if not session:
            return
        # Extract response content, including tool calls: for most
        # agents the tool call *is* the decision.
        raw_choices = getattr(response, "choices", None)
        if not isinstance(raw_choices, (list, tuple)):
            raw_choices = []
        choices = [openai_choice(choice) for choice in raw_choices]

        decisions = [
            call
            for choice in choices
            for call in choice["message"].get("tool_calls", [])
        ]

        usage = _openai_usage(getattr(response, "usage", None))

        response_data = {
            "provider": self._provider,
            "model": model,
            "choices": choices,
            "usage": usage,
            "latency_seconds": round(latency, 3),
            "timestamp": utc_now_iso(),
        }
        # Which provider request answered, and which model version.
        response_data.update(openai_response_meta(response))
        if decisions:
            response_data["tool_calls"] = tool_call_summary(decisions)
        response_data["correlation"] = correlation

        session.log_step("llm.response", response_data)

    async def _await_and_log(
        self, awaitable, *, session, model, start_time, correlation
    ):
        """Await an AsyncOpenAI call, then record the answer it returned."""
        try:
            response = await awaitable
        except Exception as e:
            if session:
                session.log_step("llm.error", {
                    "provider": self._provider,
                    "model": model,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "latency_seconds": round(time.time() - start_time, 3),
                    "timestamp": utc_now_iso(),
                    "correlation": correlation,
                })
            raise
        self._log_response(
            session,
            response,
            model=model,
            latency=time.time() - start_time,
            correlation=correlation,
        )
        return response

    def _create_streaming(self, *args, **kwargs) -> Any:
        """``create(stream=True)``: record the request, then wrap the stream."""
        ctx = self._begin_stream(kwargs)
        recorder = self._make_recorder(ctx)
        call_kwargs = dict(kwargs)
        call_kwargs["stream"] = True
        try:
            call = self._completions.create(*args, **call_kwargs)
        except Exception as exc:
            recorder.finish("error", error=exc)
            raise
        if inspect.isawaitable(call):
            return self._await_stream(call, recorder)
        return SyncStream(call, recorder)

    async def _await_stream(self, call, recorder):
        try:
            raw = await call
        except Exception as exc:
            recorder.finish("error", error=exc)
            raise
        return AsyncStream(raw, recorder)

    def _begin_stream(self, kwargs):
        """Write llm.request + llm.pre_commit before the SDK call is made."""
        session = self._get_session()
        model = kwargs.get("model", "unknown")
        messages = kwargs.get("messages", [])
        correlation = make_correlation(new_group_id(), new_operation_id())
        if session:
            import hashlib as _hashlib
            import json as _json

            try:
                canonical = _json.dumps(messages, sort_keys=True, ensure_ascii=False, default=str)
            except Exception:
                canonical = str(messages)
            pre_hash = _hashlib.sha256((canonical + str(model)).encode("utf-8")).hexdigest()
            session.log_step("llm.request", {
                "provider": self._provider,
                "model": model,
                "messages": messages,
                "stream": True,
                "timestamp": utc_now_iso(),
                "pre_commit_hash": pre_hash,
                "correlation": correlation,
                **openai_request_fields(kwargs),
            })
            session.log_step("llm.pre_commit", {
                "provider": self._provider,
                "model": model,
                "messages_hash": pre_hash,
                "message_count": len(messages),
                "stream": True,
                "timestamp": utc_now_iso(),
                "correlation": correlation,
            })
        return {
            "session": session,
            "model": model,
            "correlation": correlation,
            "started": time.time(),
        }

    def _emit_response(self, session, content):
        """Emit the terminal llm.response for a streamed call."""
        if session:
            session.log_step("llm.response", content)

    def _make_recorder(self, ctx):
        return StreamRecorder(
            ctx["session"],
            provider=self._provider,
            model=ctx["model"],
            correlation=ctx["correlation"],
            started=ctx["started"],
            shape="openai",
            log_response=self._log_response,
            log_error=self._log_error,
            emit_response=self._emit_response,
        )

    def _log_error(self, session, model, exc, *, latency, correlation, partial_text=None):
        if not session:
            return
        session.log_step("llm.error", {
            "provider": self._provider,
            "model": model,
            "error": str(exc),
            "error_type": type(exc).__name__,
            "latency_seconds": round(latency, 3),
            "timestamp": utc_now_iso(),
            "correlation": correlation,
            **({"partial_text": partial_text} if partial_text else {}),
        })



class TracedChat:
    """Proxy wrapper for openai.chat."""
    
    def __init__(self, chat: Any, provider: str = "openai"):
        self._chat = chat
        self._provider = provider
        self.completions = TracedCompletions(chat.completions, provider)


class TracedResponses:
    """Proxy wrapper for the OpenAI Responses API (``client.responses``).

    Forwarded calls were silently unrecorded before: ``TracedOpenAI``
    delegates unknown attributes to the raw SDK, so ``responses.create`` looked
    like it worked while producing no evidence at all.
    """

    def __init__(self, responses: Any, provider: str = "openai"):
        self._responses = responses
        self._provider = provider

    def __getattr__(self, name: str) -> Any:
        return getattr(self._responses, name)

    def create(self, *args, **kwargs) -> Any:
        from epi_recorder.api import get_current_session

        session = get_current_session()
        model = kwargs.get("model", "unknown")
        request_payload = kwargs.get("input", kwargs.get("instructions"))

        if session:
            session.log_step("llm.request", {
                "provider": self._provider,
                "api": "responses",
                "model": model,
                "input": request_payload,
                "timestamp": utc_now_iso(),
            })

        start_time = time.time()
        response = self._responses.create(*args, **kwargs)
        latency = time.time() - start_time

        if session:
            session.log_step("llm.response", {
                "provider": self._provider,
                "api": "responses",
                "model": getattr(response, "model", model),
                "output_text": getattr(response, "output_text", None),
                "latency_seconds": round(latency, 4),
                "timestamp": utc_now_iso(),
            })
        return response


class TracedOpenAI(TracedClientBase):
    """
    Traced OpenAI client wrapper.
    
    Wraps an OpenAI client and automatically logs all LLM calls
    to the active EPI recording session.
    
    Usage:
        from openai import OpenAI
        from epi_recorder.wrappers import wrap_openai
        
        client = wrap_openai(OpenAI())
        
        with record("my_agent.epi"):
            response = client.chat.completions.create(
                model="gpt-4",
                messages=[{"role": "user", "content": "Hello"}]
            )
    """
    
    def __init__(self, client: Any, provider: str = "openai"):
        """
        Initialize traced OpenAI client.
        
        Args:
            client: OpenAI client instance
            provider: Provider name for logging (default: "openai")
        """
        super().__init__(client)
        self._provider = provider
        self.chat = TracedChat(client.chat, provider)
        responses = getattr(client, "responses", None)
        if responses is not None:
            self.responses = TracedResponses(responses, provider)
    
    def __getattr__(self, name: str) -> Any:
        """
        Forward attribute access to underlying client.
        
        This allows access to non-chat APIs (embeddings, files, etc.)
        without explicit wrapping.
        """
        return getattr(self._client, name)


def wrap_openai(client: Any, provider: str = "openai") -> TracedOpenAI:
    """
    Wrap an OpenAI client for EPI tracing.
    
    Args:
        client: OpenAI client instance
        provider: Provider name for logging (default: "openai")
        
    Returns:
        TracedOpenAI wrapper
        
    Usage:
        from openai import OpenAI
        from epi_recorder.wrappers import wrap_openai
        
        # Wrap the client once
        client = wrap_openai(OpenAI())
        
        # Use normally - calls are automatically traced when inside record()
        with record("my_agent.epi"):
            response = client.chat.completions.create(...)
    """
    from epi_recorder.instrumentation import activate

    activate("openai.chat.completions", detail=f"provider={provider}")
    return TracedOpenAI(client, provider)
