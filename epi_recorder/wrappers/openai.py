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
        """``with client.chat.completions.stream(...)``.

        The SDK's helper returns a manager that is also an iterator; the
        streaming handler below already returns exactly that, so there is one
        code path for both spellings.
        """
        return self.create(*args, **kwargs, stream=True)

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
            if is_async_resource(self._completions):
                # AsyncOpenAI: the coroutine resolves to the SDK's async
                # stream. _ManagedStream is not awaitable, and iscoroutinefunction
                # is False because both SDKs decorate create().
                return self._completions.create(*args, **kwargs)
            return _ManagedStream(self._create_streaming(*args, **kwargs))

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
        """
        Create a streaming chat completion with automatic EPI tracing.
        
        Yields chunks while accumulating the full response for logging.
        After streaming completes, logs the assembled response.
        """
        session = self._get_session()
        
        # Extract request info
        model = kwargs.get("model", "unknown")
        messages = kwargs.get("messages", [])
        request_fields = openai_request_fields(kwargs)

        correlation = make_correlation(new_group_id(), new_operation_id())

        # Log request + pre_commit for streaming (was missing)
        if session:
            import hashlib as _hashlib2
            import json as _json2
            try:
                _canonical_msg2 = _json2.dumps(messages, sort_keys=True, ensure_ascii=False, default=str)
            except Exception:
                _canonical_msg2 = str(messages)
            pre_hash_hex2 = _hashlib2.sha256((_canonical_msg2 + str(model)).encode("utf-8")).hexdigest()
            session.log_step("llm.request", {
                "provider": self._provider,
                "model": model,
                "messages": messages,
                "stream": True,
                "timestamp": utc_now_iso(),
                "pre_commit_hash": pre_hash_hex2,
                "correlation": correlation,
                **request_fields,
            })
            session.log_step("llm.pre_commit", {
                "provider": self._provider,
                "model": model,
                "messages_hash": pre_hash_hex2,
                "message_count": len(messages),
                "stream": True,
                "timestamp": utc_now_iso(),
                "correlation": correlation,
            })
            # NOTE: per-call TSA anchoring was attempted here and deliberately
            # removed — see note above. Heartbeat checkpoints supersede it.
        
        # Force stream=True
        kwargs["stream"] = True
        
        start_time = time.time()
        accumulated_content = []
        accumulated_tool_calls: dict[int, dict] = {}
        accumulated_reasoning: list[str] = []
        finish_reason = None
        usage = None
        served_model = None
        response_id = None
        system_fingerprint = None
        created = None
        terminal_logged = False
        
        try:
            stream = self._completions.create(*args, **kwargs)
            
            for chunk in stream:
                # Accumulate content + tool_calls + reasoning from delta
                if hasattr(chunk, "choices") and chunk.choices:
                    delta = chunk.choices[0].delta
                    if hasattr(delta, "content") and delta.content:
                        accumulated_content.append(delta.content)
                    # Tool calls in streaming delta
                    if hasattr(delta, "tool_calls") and delta.tool_calls:
                        for tc in delta.tool_calls:
                            idx = getattr(tc, "index", 0) or 0
                            entry = accumulated_tool_calls.setdefault(idx, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                            if getattr(tc, "id", None):
                                entry["id"] = tc.id
                            if getattr(tc, "type", None):
                                entry["type"] = tc.type
                            if getattr(tc, "function", None):
                                fn = tc.function
                                if getattr(fn, "name", None):
                                    entry["function"]["name"] = fn.name
                                if getattr(fn, "arguments", None):
                                    entry["function"]["arguments"] += fn.arguments
                    # Legacy function_call
                    if hasattr(delta, "function_call") and delta.function_call:
                        fc = delta.function_call
                        accumulated_tool_calls.setdefault(0, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                        if getattr(fc, "name", None):
                            accumulated_tool_calls[0]["function"]["name"] = fc.name
                        if getattr(fc, "arguments", None):
                            accumulated_tool_calls[0]["function"]["arguments"] += fc.arguments
                    # Reasoning / refusal
                    if hasattr(delta, "reasoning") and getattr(delta, "reasoning", None):
                        accumulated_reasoning.append(str(delta.reasoning))
                    if hasattr(delta, "refusal") and getattr(delta, "refusal", None):
                        accumulated_reasoning.append(str(delta.refusal))
                    if hasattr(chunk.choices[0], "finish_reason") and chunk.choices[0].finish_reason:
                        finish_reason = chunk.choices[0].finish_reason
                
                # Server-side identity arrives on every chunk; keep the first
                # non-empty value seen.
                served_model = served_model or scalar(getattr(chunk, "model", None))
                response_id = response_id or scalar(getattr(chunk, "id", None))
                system_fingerprint = system_fingerprint or scalar(
                    getattr(chunk, "system_fingerprint", None)
                )
                created = created if created is not None else scalar(
                    getattr(chunk, "created", None)
                )

                # Check for usage in final chunk (OpenAI sends it with stream_options)
                reported_usage = _openai_usage(getattr(chunk, "usage", None))
                if reported_usage:
                    usage = reported_usage
                
                yield chunk
            
            latency = time.time() - start_time
            
            # Log assembled response after streaming completes
            if session:
                msg: dict = {
                    "role": "assistant",
                    "content": "".join(accumulated_content),
                }
                tool_calls = [accumulated_tool_calls[k] for k in sorted(accumulated_tool_calls)]
                if tool_calls:
                    msg["tool_calls"] = tool_calls
                if accumulated_reasoning:
                    msg["reasoning"] = "".join(accumulated_reasoning)
                response_data = {
                    "provider": self._provider,
                    "model": model,
                    "choices": [{
                        "message": msg,
                        "finish_reason": finish_reason,
                    }],
                    "stream": True,
                    "latency_seconds": round(latency, 3),
                    "timestamp": utc_now_iso(),
                }
                if served_model:
                    response_data["served_model"] = served_model
                if response_id:
                    response_data["response_id"] = response_id
                if system_fingerprint:
                    response_data["system_fingerprint"] = system_fingerprint
                if created is not None:
                    response_data["created"] = created
                if tool_calls:
                    response_data["tool_calls"] = tool_call_summary(tool_calls)
                if usage:
                    response_data["usage"] = usage
                response_data["correlation"] = correlation
                
                session.log_step("llm.response", response_data)
                terminal_logged = True
        
        except Exception as e:
            latency = time.time() - start_time
            
            if session:
                session.log_step("llm.error", {
                    "provider": self._provider,
                    "model": model,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "stream": True,
                    "latency_seconds": round(latency, 3),
                    "timestamp": utc_now_iso(),
                    "correlation": correlation,
                })
                terminal_logged = True
            
            raise
        finally:
            # A consumer that stops iterating (break / close / GeneratorExit)
            # never reaches the success block. The operation DID start, so it
            # must end in a recorded terminal event — otherwise the verifier
            # correctly reports a missing terminal, which is a real gap, not
            # a cancelled stream.
            if session and not terminal_logged:
                try:
                    session.log_step("llm.response", {
                        "provider": self._provider,
                        "model": model,
                        "choices": [],
                        "stream": True,
                        "finish_reason": "cancelled",
                        "cancelled": True,
                        "latency_seconds": round(time.time() - start_time, 3),
                        "timestamp": utc_now_iso(),
                        "correlation": correlation,
                    })
                except Exception:
                    # Closing a generator must never raise into the caller.
                    pass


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
