"""
EPI Recorder Patcher - Runtime interception of LLM API calls.

Provides transparent monkey-patching for OpenAI and other LLM providers
to capture requests and responses for workflow recording.
"""

import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional
from functools import wraps

from epi_core.operation_identity import (
    make_correlation,
    new_group_id,
    new_operation_id,
)
from epi_core.schemas import StepModel
from epi_core.redactor import get_default_redactor
from epi_core.storage import EpiStorage
from epi_core.time_utils import utc_now
from epi_core.workspace import ensure_workspace_writable


# Display-only preview length. Sealed step content is stored in full.
# The embedded viewer truncates summaries; steps.jsonl is the evidence.
VIEWER_PREVIEW_MAX_LENGTH = 2000
MAX_CONTENT_STRING_LENGTH = VIEWER_PREVIEW_MAX_LENGTH  # alias for existing tests


def _truncate_content(data: Any, max_length: int = VIEWER_PREVIEW_MAX_LENGTH) -> Any:
    """Recursively shorten strings for *display*. Do not use on sealed steps."""
    if isinstance(data, dict):
        return {k: _truncate_content(v, max_length) for k, v in data.items()}
    elif isinstance(data, list):
        return [_truncate_content(item, max_length) for item in data]
    elif isinstance(data, str) and len(data) > max_length:
        return data[:max_length] + f" [...truncated: {len(data)} chars total]"
    else:
        return data



def _compute_verification_class(kind: str, content: dict) -> str | None:
    # Single source — delegates to epi_core.schemas to avoid drift (KNOWN_LIMITATIONS #37-42)
    try:
        from epi_core.schemas import compute_verification_class as _core_vc
        return _core_vc(kind, content)
    except Exception:
        # Fallback local (never silently None for unknown)
        if not kind:
            return None
        if kind in ("tool.call", "tool.response", "shell.command", "python.call", "file.write", "validation.check"):
            is_deterministic = (content or {}).get("epi_deterministic") is True
            return "recomputable" if is_deterministic else "attested_only"
        return "attested_only"


class RecordingContext:
    """
    Global recording context for capturing LLM calls.
    
    Stores steps during recording and provides thread-safe access.
    """
    
    def __init__(self, output_dir: Path, enable_redaction: bool = True,
                 literal_secrets: list | None = None):
        """
        Initialize recording context.

        Args:
            output_dir: Directory where steps.jsonl will be written
            enable_redaction: Whether to redact secrets (default: True)
            literal_secrets: Optional exact secret values to redact
        """
        self.output_dir = output_dir
        self.step_index = 0
        self.enable_redaction = enable_redaction
        self.redactor = get_default_redactor(literal_secrets=literal_secrets) if enable_redaction else None
        self._lock = threading.Lock()
        # Tracks count of each step kind for the post-run summary
        self._step_counts: Dict[str, int] = {}
        # Chronological chain anchor (Merkle-style)
        self._last_step_hash: str = "CHAIN_START"

        # Ensure output directory exists
        ensure_workspace_writable(self.output_dir)

        # Initialize SQLite storage (crash-safe, atomic)
        import uuid
        session_id = str(uuid.uuid4())[:8]
        self.storage = EpiStorage(session_id, self.output_dir)

        # Forward-secure checkpoints: heartbeat state. Checkpoints are
        # additive, not a new hard requirement — a run with zero successful
        # checkpoints just seals with seal-time notarization only, same as today.
        import time as _time

        self._checkpoint_index = 0
        self._checkpoint_last_count = 0
        self._checkpoint_last_time = _time.time()
        # Background TSA submitter (WP1a-2): add_step only enqueues, so a slow
        # timestamp service never blocks the agent's step. Created lazily on
        # the first checkpoint heartbeat; drained in finalize().
        self._checkpoint_submitter = None
        # Resume index if workspace already has checkpoints (e.g. resumed run).
        try:
            _cp_dir = Path(self.output_dir) / "artifacts" / "checkpoints"
            if _cp_dir.is_dir():
                _existing = sorted(_cp_dir.glob("*.json"))
                if _existing:
                    try:
                        self._checkpoint_index = max(
                            int(p.stem) for p in _existing
                        ) + 1
                    except Exception:
                        self._checkpoint_index = len(_existing)
        except Exception:
            pass
    
    def chain_head(self) -> str:
        """Canonical hash of the latest step (the chain anchor for the next one)."""
        with self._lock:
            return self._last_step_hash

    def add_step(self, kind: str, content: Dict[str, Any], trace_id: Optional[str] = None, span_id: Optional[str] = None, parent_span_id: Optional[str] = None, redact: bool = True) -> None:
        """
        Add a step to the recording.
        
        Args:
            kind: Step type (e.g., "llm.request", "llm.response")
            content: Step content data
            trace_id: Global W3C execution trace identifier
            span_id: Specific W3C execution span identifier
            parent_span_id: Parent W3C execution span identifier
        """
        from epi_core.serialize import get_canonical_hash

        with self._lock:
            # Live capture tagging (Capture Manifest): SDK wrapper path.
            # Determined per-call as calls happen — not reconstructed from logs.
            try:
                _cap = (content or {}).get("_epi_capture") if isinstance(content, dict) else None
                if not isinstance(_cap, dict):
                    _streaming = bool((content or {}).get("stream", False)) if isinstance(content, dict) else False
                    content = dict(content or {}) if isinstance(content, dict) else {"value": content}
                    content["_epi_capture"] = {
                        "capture_path": "sdk_wrapper",
                        "gateway_enforcement": "not_applicable",
                        "streaming": _streaming,
                    }
                else:
                    # Enforce invariant: streaming=true implies sdk_wrapper
                    # (gateway returns 501 for streaming).
                    if bool(_cap.get("streaming") or (content or {}).get("stream", False)):
                        _cap["streaming"] = True
                        if _cap.get("capture_path") == "gateway":
                            _cap["capture_path"] = "sdk_wrapper"
            except Exception:
                pass

            # Redact if enabled
            if self.redactor and redact:
                redacted_content, redaction_count = self.redactor.redact(content)

                # Add redaction step if secrets were found
                if redaction_count > 0:
                    redaction_step = StepModel(
                        index=self.step_index,
                        timestamp=utc_now(),
                        kind="security.redaction",
                        content={
                            "count": redaction_count,
                            "target_step": kind,
                            "_epi_capture": {
                                "capture_path": "sdk_wrapper",
                                "gateway_enforcement": "not_applicable",
                                "streaming": False,
                            },
                        },
                        prev_hash=self._last_step_hash
                    )
                    self._write_step(redaction_step)
                    self.step_index += 1
                    # Update chain anchor so the next step links to the redaction step
                    self._last_step_hash = get_canonical_hash(redaction_step, format="json")

                content = redacted_content

            # JCS cannot represent integers outside the IEEE-754 double range
            # (and it rejects NaN/Infinity and bytes). Do this before the step
            # is hashed, so a caller's unusual value can never raise out of
            # session.log() and abort the program being recorded.
            from epi_core.json_safety import make_json_safe

            content = make_json_safe(content)

            # Create step
            step = StepModel(
                index=self.step_index,
                timestamp=utc_now(),
                kind=kind,
                content=content,
                trace_id=trace_id, verification_class=_compute_verification_class(kind, content),
                span_id=span_id,
                parent_span_id=parent_span_id,
                prev_hash=self._last_step_hash
            )

            # Compute hash for next step's anchor (JSON, same format as steps.jsonl)
            self._last_step_hash = get_canonical_hash(step, format="json")

            self._write_step(step)
            self.step_index += 1
            self._step_counts[kind] = self._step_counts.get(kind, 0) + 1

            # Forward-secure checkpoint heartbeat (best-effort, never blocks).
            # Suppressed during repack via EPI_CHECKPOINTS_ENABLED=0.
            # The TSA submit runs on a background thread: add_step only
            # enqueues (index, event_count, chain_head) and returns, so a slow
            # timestamp service (up to 30 s timeout) never stalls the agent.
            # Each checkpoint stays bound to the chain head at enqueue time.
            try:
                from epi_core.checkpoints import (
                    CheckpointSubmitter,
                    checkpoints_enabled,
                    checkpoint_intervals,
                    should_checkpoint,
                )

                if checkpoints_enabled():
                    import time as _htime

                    _ev, _sec = checkpoint_intervals()
                    if should_checkpoint(
                        self._checkpoint_last_count,
                        self.step_index,
                        self._checkpoint_last_time,
                        _htime.time(),
                        interval_events=_ev,
                        interval_seconds=_sec,
                    ):
                        _head = self._last_step_hash
                        _idx = self._checkpoint_index
                        _count = self.step_index
                        try:
                            if self._checkpoint_submitter is None:
                                self._checkpoint_submitter = CheckpointSubmitter(
                                    Path(self.output_dir)
                                )
                            self._checkpoint_submitter.submit(_idx, _count, _head)
                        except Exception:
                            pass
                        self._checkpoint_index = _idx + 1
                        self._checkpoint_last_count = _count
                        self._checkpoint_last_time = _htime.time()
            except Exception:
                pass

    def _write_step(self, step: StepModel) -> None:
        """Write step atomically to SQLite storage."""
        self.storage.add_step(step)

    def finalize(self) -> None:
        """Export SQLite storage to steps.jsonl and clean up."""
        self.storage.finalize()
        # Drain background checkpoint submissions before sealing: wait at most
        # EPI_CHECKPOINT_DRAIN_SECONDS for in-flight TSA timestamps, then
        # record whatever is unfinished as a runtime gap (never fail the run).
        try:
            submitter = self._checkpoint_submitter
            if submitter is not None:
                from epi_core.checkpoints import checkpoint_drain_seconds, record_gap

                leftover = submitter.drain(checkpoint_drain_seconds())
                if leftover > 0:
                    record_gap(
                        Path(self.output_dir),
                        f"checkpoint submitter drain timed out with {leftover} "
                        "checkpoint(s) unfinished; sealed without those timestamps",
                    )
        except Exception:
            pass


import contextvars

# Thread-safe and async-safe recording context storage
_recording_context: contextvars.ContextVar[Optional[RecordingContext]] = contextvars.ContextVar(
    'epi_recording_context',
    default=None
)


def set_recording_context(context: Optional[RecordingContext]) -> contextvars.Token:
    """
    Set recording context for current execution context (thread or async task).
    
    Args:
        context: RecordingContext instance or None to clear
        
    Returns:
        Token for resetting context later
    """
    return _recording_context.set(context)


def get_recording_context() -> Optional[RecordingContext]:
    """Get recording context for current execution context."""
    return _recording_context.get()


def is_recording() -> bool:
    """Check if recording is active in current execution context."""
    return _recording_context.get() is not None


# ==================== OpenAI Patcher ====================

def patch_openai() -> bool:
    """
    Patch OpenAI library to intercept API calls.
    
    Returns:
        bool: True if patching succeeded, False otherwise
    """
    try:
        import openai
        
        # Get version for compatibility
        openai_version = openai.__version__
        major_version = int(openai_version.split('.')[0])
        
        if major_version >= 1:
            # OpenAI >= 1.0 (new client-based API)
            return _patch_openai_v1()
        else:
            # OpenAI < 1.0 (legacy API)
            return _patch_openai_legacy()
    
    except ImportError:
        # OpenAI not installed
        return False
    except Exception as e:
        print(f"Warning: Failed to patch OpenAI: {e}")
        return False


class _RecordedStream:
    """The SDK's own stream, whose events are recorded while the app reads them.

    A plain generator is not enough: ``client.chat.completions.stream()`` and apps that use
    ``with`` or ``close()`` need the other attributes of the stream, such as ``response``.
    """

    def __init__(self, raw: Any, events: Any) -> None:
        self._raw = raw
        self._events = events

    def __iter__(self) -> "_RecordedStream":
        return self

    def __next__(self) -> Any:
        return next(self._events)

    def __enter__(self) -> "_RecordedStream":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._events.close()
        close = getattr(self._raw, "close", None)
        if callable(close):
            close()

    def __getattr__(self, name: str) -> Any:
        if name in ("_raw", "_events"):
            raise AttributeError(name)
        return getattr(self._raw, name)


def _patch_openai_v1() -> bool:
    """
    Patch OpenAI v1+ (client-based API).
    
    Patches the chat.completions.create method.
    """
    try:
        from openai.resources.chat import completions
        
        # Store original method for unpatching; guard against double-patching.
        original_create = completions.Completions.create
        if getattr(original_create, "_epi_patched", False):
            return True
        _original_methods["openai.chat.completions.create"] = original_create

        def _is_omitted_sentinel(value: Any) -> bool:
            if value is None:
                return True
            t = type(value)
            return t.__module__.startswith("openai") and t.__name__ in ("Omit", "NotGiven")
        
        @wraps(original_create)
        def wrapped_create(self, *args, **kwargs):
            """Wrapped OpenAI chat completion with recording."""
            
            # Only record if context is active
            if not is_recording():
                return original_create(self, *args, **kwargs)
            
            context = get_recording_context()
            start_time = time.time()
            
            # Capture request
            request_data = {
                "provider": "openai",
                "method": "chat.completions.create",
                "model": kwargs.get("model", args[0] if args else None),
                "messages": kwargs.get("messages", args[1] if len(args) > 1 else None),
                "temperature": kwargs.get("temperature"),
                "max_tokens": kwargs.get("max_tokens"),
                "top_p": kwargs.get("top_p"),
                "frequency_penalty": kwargs.get("frequency_penalty"),
                "presence_penalty": kwargs.get("presence_penalty"),
            }
            
            # Capture full request including tools (was missing)
            for extra in ("tools", "tool_choice", "response_format", "stream_options", "functions", "function_call", "n", "stop", "seed", "response_format"):
                if extra in kwargs and not _is_omitted_sentinel(kwargs[extra]):
                    request_data[extra] = kwargs[extra]
            # Remove None / OpenAI Omit / NotGiven sentinels
            request_data = {k: v for k, v in request_data.items() if not _is_omitted_sentinel(v)}
            
            # Canonical pre_commit hash (was vacuous len+time, now messages+model)
            try:
                import hashlib as _hl
                import json as _js
                _canon = _js.dumps(request_data.get("messages", []), sort_keys=True, ensure_ascii=False, default=str)
                _pre_hash = _hl.sha256((_canon + str(request_data.get("model", ""))).encode("utf-8")).hexdigest()
                request_data["pre_commit_hash"] = _pre_hash
            except Exception:
                _pre_hash = None
            # Log request step
            correlation = make_correlation(new_group_id(), new_operation_id())
            request_data["correlation"] = correlation
            context.add_step("llm.request", request_data)
            if _pre_hash:
                context.add_step("llm.pre_commit", {"model": request_data.get("model"), "messages_hash": _pre_hash, "message_count": len(request_data.get("messages") or []), "correlation": correlation})
            
            # Streaming branch (was missing — fell through to response.model AttributeError)
            if kwargs.get("stream"):
                try:
                    stream = original_create(self, *args, **kwargs)
                    # Return iterator wrapper that accumulates and logs on completion
                    def _iter():
                        acc = []
                        tcs: dict = {}
                        terminal_logged = False
                        try:
                            for chunk in stream:
                                if hasattr(chunk, "choices") and chunk.choices:
                                    d = chunk.choices[0].delta
                                    if getattr(d, "content", None):
                                        acc.append(d.content)
                                    if getattr(d, "tool_calls", None):
                                        for tc in d.tool_calls:
                                            idx = getattr(tc, "index", 0) or 0
                                            e = tcs.setdefault(idx, {"function": {"name": "", "arguments": ""}})
                                            if getattr(tc, "function", None):
                                                if getattr(tc.function, "name", None):
                                                    e["function"]["name"] = tc.function.name
                                                if getattr(tc.function, "arguments", None):
                                                    e["function"]["arguments"] += tc.function.arguments
                                yield chunk
                            msg = {"role": "assistant", "content": "".join(acc)}
                            if tcs:
                                msg["tool_calls"] = [tcs[k] for k in sorted(tcs)]
                            context.add_step("llm.response", {"model": request_data.get("model"), "choices": [{"message": msg}], "stream": True, "correlation": correlation})
                            terminal_logged = True
                        finally:
                            # Abandoned stream: record a terminal so the operation
                            # is not left looking like a missing response.
                            if not terminal_logged:
                                try:
                                    context.add_step("llm.response", {
                                        "model": request_data.get("model"),
                                        "choices": [],
                                        "stream": True,
                                        "finish_reason": "cancelled",
                                        "cancelled": True,
                                        "correlation": correlation,
                                    })
                                except Exception:
                                    pass
                    return _RecordedStream(stream, _iter())
                except Exception as e:
                    context.add_step("llm.error", {"provider": "openai", "error": str(e), "error_type": type(e).__name__, "stream": True, "correlation": correlation})
                    raise

            # Execute original call
            try:
                response = original_create(self, *args, **kwargs)
                elapsed = time.time() - start_time
                
                # Capture response
                response_data = {
                    "provider": "openai",
                    "model": response.model,
                    "choices": [
                        {
                            "message": {
                                "role": choice.message.role,
                                "content": choice.message.content
                            },
                            "finish_reason": choice.finish_reason
                        }
                        for choice in response.choices
                    ],
                    "usage": {
                        "prompt_tokens": response.usage.prompt_tokens,
                        "completion_tokens": response.usage.completion_tokens,
                        "total_tokens": response.usage.total_tokens
                    } if response.usage else None,
                    "latency_seconds": round(elapsed, 3),
                    "correlation": correlation,
                }
                
                # Log response step
                context.add_step("llm.response", response_data)
                
                return response
            
            except Exception as e:
                # Log error step
                context.add_step("llm.error", {
                    "provider": "openai",
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "correlation": correlation,
                })
                raise
        
        # Apply patch
        wrapped_create._epi_patched = True
        completions.Completions.create = wrapped_create
        
        return True
    
    except Exception as e:
        print(f"Warning: Failed to patch OpenAI v1: {e}")
        return False


def _patch_openai_legacy() -> bool:
    """
    Patch OpenAI < 1.0 (legacy API).
    
    Patches openai.ChatCompletion.create method.
    """
    try:
        import openai
        
        # Store original method for unpatching
        original_create = openai.ChatCompletion.create
        _original_methods["openai.ChatCompletion.create"] = original_create

        @wraps(original_create)
        def wrapped_create(*args, **kwargs):
            """Wrapped OpenAI chat completion (legacy) with recording."""
            
            # Only record if context is active
            if not is_recording():
                return original_create(*args, **kwargs)
            
            context = get_recording_context()
            start_time = time.time()
            
            # Capture request
            request_data = {
                "provider": "openai",
                "method": "ChatCompletion.create",
                "model": kwargs.get("model"),
                "messages": kwargs.get("messages"),
                "temperature": kwargs.get("temperature"),
                "max_tokens": kwargs.get("max_tokens"),
            }
            
            # Remove None values
            request_data = {k: v for k, v in request_data.items() if v is not None}
            
            # Log request step
            correlation = make_correlation(new_group_id(), new_operation_id())
            request_data["correlation"] = correlation
            context.add_step("llm.request", request_data)
            
            # Execute original call
            try:
                response = original_create(*args, **kwargs)
                elapsed = time.time() - start_time
                
                # Capture response
                response_data = {
                    "provider": "openai",
                    "model": response.model,
                    "choices": [
                        {
                            "message": {
                                "role": choice.message.role,
                                "content": choice.message.content
                            },
                            "finish_reason": choice.finish_reason
                        }
                        for choice in response.choices
                    ],
                    "usage": dict(response.usage) if hasattr(response, 'usage') else None,
                    "latency_seconds": round(elapsed, 3),
                    "correlation": correlation,
                }
                
                # Log response step
                context.add_step("llm.response", response_data)
                
                return response
            
            except Exception as e:
                # Log error step
                context.add_step("llm.error", {
                    "provider": "openai",
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "correlation": correlation,
                })
                raise
        
        # Apply patch
        openai.ChatCompletion.create = wrapped_create
        
        return True
    
    except Exception as e:
        print(f"Warning: Failed to patch OpenAI legacy: {e}")
        return False


# ==================== Google Gemini Patcher ====================

def patch_gemini() -> bool:
    """
    Patch Google Generative AI library to intercept Gemini API calls.
    
    Returns:
        bool: True if patching succeeded, False otherwise
    """
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import google.generativeai as genai
        
        # Get the GenerativeModel class
        GenerativeModel = genai.GenerativeModel
        
        # Store original method for unpatching
        original_generate_content = GenerativeModel.generate_content
        _original_methods["gemini.generate_content"] = original_generate_content

        @wraps(original_generate_content)
        def wrapped_generate_content(self, *args, **kwargs):
            """Wrapped Gemini generate_content with recording."""
            
            # Only record if context is active
            if not is_recording():
                return original_generate_content(self, *args, **kwargs)
            
            context = get_recording_context()
            start_time = time.time()
            
            # Extract prompt from args/kwargs
            contents = args[0] if args else kwargs.get("contents", "")
            contents_str = str(contents)
            if len(contents_str) > 2000:
                contents_str = (
                    contents_str[:2000]
                    + f" [...truncated: {len(contents_str)} chars total]"
                )

            # Capture request
            request_data = {
                "provider": "google",
                "method": "GenerativeModel.generate_content",
                "model": getattr(self, '_model_name', getattr(self, 'model_name', 'gemini')),
                "contents": contents_str,
                "generation_config": str(kwargs.get("generation_config", {})),
            }
            
            # Log request step
            correlation = make_correlation(new_group_id(), new_operation_id())
            request_data["correlation"] = correlation
            context.add_step("llm.request", request_data)
            
            # Execute original call
            try:
                response = original_generate_content(self, *args, **kwargs)
                elapsed = time.time() - start_time
                
                # Capture response (truncation is marked, never silent)
                response_text = ""
                try:
                    if hasattr(response, 'text'):
                        _raw = response.text
                        if not isinstance(_raw, str):
                            _raw = str(_raw)
                        response_text = (
                            _raw[:2000] + f" [...truncated: {len(_raw)} chars total]"
                            if len(_raw) > 2000
                            else _raw
                        )
                    elif hasattr(response, 'parts'):
                        _raw_parts = str(response.parts)
                        response_text = (
                            _raw_parts[:2000]
                            + f" [...truncated: {len(_raw_parts)} chars total]"
                            if len(_raw_parts) > 2000
                            else _raw_parts
                        )
                except Exception:
                    response_text = "[Response text extraction failed]"
                
                response_data = {
                    "provider": "google",
                    "model": getattr(self, '_model_name', getattr(self, 'model_name', 'gemini')),
                    "response": response_text,
                    "latency_seconds": round(elapsed, 3)
                }
                
                # Try to get usage info if available
                try:
                    if hasattr(response, 'usage_metadata'):
                        usage = response.usage_metadata
                        response_data["usage"] = {
                            "prompt_tokens": getattr(usage, 'prompt_token_count', None),
                            "completion_tokens": getattr(usage, 'candidates_token_count', None),
                            "total_tokens": getattr(usage, 'total_token_count', None)
                        }
                except Exception:
                    pass
                
                # Log response step
                response_data["correlation"] = correlation
                context.add_step("llm.response", response_data)
                
                return response
            
            except Exception as e:
                # Log error step
                context.add_step("llm.error", {
                    "provider": "google",
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "correlation": correlation,
                })
                raise
        
        # Apply patch
        GenerativeModel.generate_content = wrapped_generate_content
        
        return True
    
    except ImportError:
        # google-generativeai not installed
        return False
    except Exception as e:
        print(f"Warning: Failed to patch Gemini: {e}")
        return False


def patch_requests() -> bool:
    """
    Patch the requests library to intercept all HTTP calls.
    
    Returns:
        bool: True if patching succeeded, False otherwise
    """
    try:
        from requests.sessions import Session
        
        # Store original method for unpatching
        original_request = Session.request
        _original_methods["requests.Session.request"] = original_request

        @wraps(original_request)
        def wrapped_request(self, method, url, *args, **kwargs):
            """Wrapped requests.Session.request with recording."""
            
            # Only record if context is active
            if not is_recording():
                return original_request(self, method, url, *args, **kwargs)
            
            context = get_recording_context()
            start_time = time.time()
            
            # Capture request
            # We don't capture full body by default to avoid massive logs, 
            # but we capture metadata
            request_data = {
                "provider": "http",
                "method": method,
                "url": url,
                "headers": dict(kwargs.get("headers", {})),
            }
            
            # Log request step
            context.add_step("http.request", request_data)
            
            # Execute original call
            try:
                response = original_request(self, method, url, *args, **kwargs)
                elapsed = time.time() - start_time
                
                # Capture response
                response_data = {
                    "provider": "http",
                    "status_code": response.status_code,
                    "reason": response.reason,
                    "url": response.url,
                    "headers": dict(response.headers),
                    "latency_seconds": round(elapsed, 3)
                }
                
                # Log response step
                context.add_step("http.response", response_data)
                
                return response
            
            except Exception as e:
                # Log error step
                context.add_step("http.error", {
                    "provider": "http",
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "url": url
                })
                raise
        
        # Apply patch
        Session.request = wrapped_request
        return True
        
    except ImportError:
        return False
    except Exception as e:
        print(f"Warning: Failed to patch requests: {e}")
        return False


def patch_all() -> Dict[str, bool]:
    """
    Patch all supported LLM providers and HTTP libraries.
    
    Returns:
        dict: Provider name -> success status
    """
    results = {}
    
    # Patch OpenAI
    results["openai"] = patch_openai()
    
    # Patch Google Gemini
    results["gemini"] = patch_gemini()
    
    # Patch generic requests (covers LangChain, Anthropic, etc.)
    results["requests"] = patch_requests()
    
    return results


# Store original methods for unpatching
_original_methods: Dict[str, Any] = {}


def unpatch_all() -> None:
    """
    Unpatch all providers (restore original methods).
    
    Restores any methods that were patched by patch_all(), patch_openai(),
    patch_gemini(), or patch_requests().
    """
    global _original_methods
    
    # Restore OpenAI v1+ if patched
    if "openai.chat.completions.create" in _original_methods:
        try:
            from openai.resources.chat import completions
            completions.Completions.create = _original_methods["openai.chat.completions.create"]
        except ImportError:
            pass
    
    # Restore OpenAI legacy if patched
    if "openai.ChatCompletion.create" in _original_methods:
        try:
            import openai
            openai.ChatCompletion.create = _original_methods["openai.ChatCompletion.create"]
        except (ImportError, AttributeError):
            pass
    
    # Restore Gemini if patched
    if "gemini.generate_content" in _original_methods:
        try:
            import google.generativeai as genai
            genai.GenerativeModel.generate_content = _original_methods["gemini.generate_content"]
        except ImportError:
            pass
    
    # Restore requests if patched
    if "requests.Session.request" in _original_methods:
        try:
            import requests
            requests.Session.request = _original_methods["requests.Session.request"]
        except ImportError:
            pass
    
    # Clear stored originals
    _original_methods.clear()


 
