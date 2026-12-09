"""Record through the SDK's own stream objects.

Two rules shaped this module:

* **Never replace the stream.** The app must keep the SDK's event objects,
  ``text_stream``, ``get_final_message()``, ``get_final_completion()`` and any
  other attribute; the proxy forwards them untouched.
* **Exactly one end step**, written when the stream is exhausted, closed, or its
  ``with`` block exits — whichever happens first, and never twice. A stream that
  ends without the provider's completion signal is *incomplete*, not completed.

The request step is written by the caller before the SDK call, so the record
shows the call even when the stream errors or is abandoned immediately.
"""

from __future__ import annotations

import sys
import time
from typing import Any, Callable

from epi_core.time_utils import utc_now_iso

from epi_recorder.wrappers._extract import parse_arguments, scalar, tool_call_summary


def _confirm_terminal(final: Any) -> bool:
    """A final object with a stop reason / choices is a completed stream."""
    if final is None:
        return False
    if getattr(final, "stop_reason", None):
        return True
    if getattr(final, "choices", None):
        return True
    return False


class StreamRecorder:
    """Accumulates what a stream delivered and writes one terminal step."""

    def __init__(
        self,
        session: Any,
        *,
        provider: str,
        model: str,
        correlation: dict[str, Any],
        started: float,
        shape: str,
        log_response: Callable[..., None],
        log_error: Callable[..., None],
        emit_response: Callable[..., None],
    ) -> None:
        self.session = session
        self.provider = provider
        self.model = model
        self.correlation = correlation
        self.started = started
        self.shape = shape
        self._log_response = log_response
        self._log_error = log_error
        self._emit_response = emit_response

        self.text: list[str] = []
        self.tools: list[dict[str, Any]] = []
        self.usage: Any = None
        self.finish_reason: str | None = None
        self.served_model: str | None = None
        self.response_id: str | None = None
        self.system_fingerprint: str | None = None
        self.saw_terminal = False
        self._current_tool: dict[str, Any] | None = None
        self._finished = False
        self._abandoned = False
        # The session closes any stream still open when it seals, so a stream
        # the app stopped reading without closing still gets its end step.
        open_streams = getattr(session, "_open_streams", None)
        if open_streams is not None:
            open_streams.add(self)

    # ---------------------------------------------------------------- absorb
    def absorb(self, event: Any) -> None:
        try:
            if self.shape == "anthropic":
                self._absorb_anthropic(event)
            else:
                self._absorb_openai(event)
        except Exception:
            # Recording must never break the app's stream.
            import os as _os

            if _os.getenv("EPI_STREAM_DEBUG"):
                raise

    def absorb_text(self, text: Any) -> None:
        if text:
            self.text.append(str(text))

    def _absorb_openai(self, event: Any) -> None:
        # The .stream() helper yields SDK events (ChunkEvent, ...), each
        # carrying the chunk; a plain create(stream=True) yields the chunk.
        event = getattr(event, "chunk", None) or event
        for choice in getattr(event, "choices", None) or []:
            delta = getattr(choice, "delta", None)
            if delta is not None:
                self.absorb_text(getattr(delta, "content", None))
                for call in getattr(delta, "tool_calls", None) or []:
                    index = getattr(call, "index", 0) or 0
                    slot = self._tool_slot(index)
                    if getattr(call, "id", None):
                        slot["id"] = call.id
                    function = getattr(call, "function", None)
                    if function is not None:
                        if getattr(function, "name", None):
                            slot["function"]["name"] += function.name
                        if getattr(function, "arguments", None):
                            slot["function"]["arguments"] += function.arguments
            finish_reason = getattr(choice, "finish_reason", None)
            if finish_reason:
                self.finish_reason = str(finish_reason)
                self.saw_terminal = True
        self.served_model = getattr(event, "model", None) or self.served_model
        self.response_id = getattr(event, "id", None) or self.response_id
        self.system_fingerprint = getattr(event, "system_fingerprint", None) or self.system_fingerprint
        usage = getattr(event, "usage", None)
        if usage is not None:
            self.usage = usage

    def _absorb_anthropic(self, event: Any) -> None:
        # Real SDK events carry .type; test doubles and some wrappers only carry
        # the fields. Absorb by shape so both are recorded.
        event_type = getattr(event, "type", None)
        block = getattr(event, "content_block", None)
        delta = getattr(event, "delta", None)
        message = getattr(event, "message", None)

        if getattr(block, "type", None) == "tool_use":
            self._current_tool = {
                "type": "tool_use",
                "id": getattr(block, "id", ""),
                "name": getattr(block, "name", ""),
                "input_json": "",
            }
            self.tools.append(self._current_tool)

        if delta is not None:
            self.absorb_text(getattr(delta, "text", None))
            partial = getattr(delta, "partial_json", None)
            if partial and self._current_tool is not None:
                self._current_tool["input_json"] += str(partial)
            stop_reason = getattr(delta, "stop_reason", None)
            if stop_reason:
                self.finish_reason = str(stop_reason)
                self.saw_terminal = True

        if event_type == "message_stop":
            self.saw_terminal = True

        if message is not None:
            self.served_model = getattr(message, "model", None) or self.served_model
            self.response_id = getattr(message, "id", None) or self.response_id

        usage = getattr(event, "usage", None) or getattr(message, "usage", None)
        if usage is not None:
            self.usage = usage

    def _tool_slot(self, index: int) -> dict[str, Any]:
        while len(self.tools) <= index:
            self.tools.append(
                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
            )
        return self.tools[index]

    # ---------------------------------------------------------------- finish
    def finish(
        self,
        outcome: str = "completed",
        *,
        error: BaseException | None = None,
        final: Any = None,
    ) -> None:
        """Write the single terminal step. Safe to call more than once."""
        if self._finished or self.session is None:
            self._finished = True
            return
        self._finished = True
        open_streams = getattr(self.session, "_open_streams", None)
        if open_streams is not None:
            open_streams.discard(self)
        latency = time.time() - self.started
        try:
            if final is not None:
                self._log_response(
                    self.session,
                    final,
                    model=self.model,
                    latency=latency,
                    correlation=self.correlation,
                )
                return
            if outcome == "completed" and not self.saw_terminal:
                # The provider never signalled the end: a cut stream, not a
                # short answer. Same rule the gateway applies.
                outcome = "incomplete"
            if outcome == "completed":
                self._log_assembled(latency)
            elif outcome == "cancelled":
                self._log_cancelled(latency)
            else:
                self._log_error(
                    self.session,
                    self.model,
                    error or RuntimeError(outcome),
                    latency=latency,
                    correlation=self.correlation,
                    partial_text="".join(self.text) or None,
                )
        except Exception:
            # Evidence must never take the app's stream down with it.
            import os as _os

            if _os.getenv("EPI_STREAM_DEBUG"):
                raise


    def abandon(self) -> None:
        """The app stopped reading and never closed the stream."""
        if self._finished:
            return
        if self.saw_terminal:
            self.finish("completed")
            return
        self._abandoned = True
        self.finish("cancelled")

    def _confirm_terminal(self, final: Any) -> bool:
        return _confirm_terminal(final)

    def _log_assembled(self, latency: float) -> None:
        if self.shape == "anthropic":
            blocks: list[dict[str, Any]] = []
            if self.text:
                blocks.append({"type": "text", "text": "".join(self.text)})
            for tool in self.tools:
                block = dict(tool)
                raw_json = block.pop("input_json", None)
                if raw_json:
                    parsed = parse_arguments(raw_json)
                    if parsed is not None:
                        block["input"] = parsed
                blocks.append(block)
            content: dict[str, Any] = {
                "provider": self.provider,
                "model": self.model,
                "role": "assistant",
                "content": blocks,
                "usage": self._usage_dict(),
                "latency_seconds": round(latency, 3),
                "timestamp": utc_now_iso(),
                "stream": True,
                "correlation": self.correlation,
            }
            if self.finish_reason:
                content["stop_reason"] = self.finish_reason
            if self.served_model:
                content["served_model"] = self.served_model
            if self.response_id:
                content["response_id"] = self.response_id
            tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
            if tool_uses:
                content["tool_uses"] = [
                    {"id": b.get("id", ""), "name": b.get("name", ""), "input": b.get("input")}
                    for b in tool_uses
                ]
            self._emit_response(self.session, content)
            return

        message: dict[str, Any] = {"role": "assistant", "content": "".join(self.text)}
        if self.tools:
            message["tool_calls"] = list(self.tools)
        content = {
            "provider": self.provider,
            "model": self.model,
            "choices": [{"index": 0, "message": message, "finish_reason": self.finish_reason or "stop"}],
            "usage": self._usage_dict(),
            "latency_seconds": round(latency, 3),
            "timestamp": utc_now_iso(),
            "stream": True,
            "correlation": self.correlation,
        }
        if self.finish_reason:
            content["finish_reason"] = self.finish_reason
        if self.served_model:
            content["served_model"] = self.served_model
        if self.response_id:
            content["response_id"] = self.response_id
        if self.system_fingerprint:
            content["system_fingerprint"] = self.system_fingerprint
        if self.tools:
            message["tool_calls"] = list(self.tools)
            content["tool_calls"] = tool_call_summary(self.tools)
        self._emit_response(self.session, content)

    def _log_cancelled(self, latency: float) -> None:
        content = {
            "provider": self.provider,
            "model": self.model,
            "cancelled": True,
            "finish_reason": "cancelled",
            "partial_text": "".join(self.text),
            "latency_seconds": round(latency, 3),
            "timestamp": utc_now_iso(),
            "stream": True,
            "correlation": self.correlation,
        }
        if self._abandoned:
            content["abandoned"] = True
            content["note"] = (
                "The app stopped reading this stream and never closed it; "
                "recorded when it was released or when the run sealed."
            )
        if self.shape == "anthropic":
            content["stop_reason"] = "cancelled"
        self._emit_response(self.session, content)

    def _usage_dict(self) -> dict[str, Any] | None:
        usage = self.usage
        if usage is None:
            return None
        if self.shape == "anthropic":
            return {
                "input_tokens": scalar(getattr(usage, "input_tokens", None)),
                "output_tokens": scalar(getattr(usage, "output_tokens", None)),
            }
        return {
            "prompt_tokens": scalar(getattr(usage, "prompt_tokens", None)),
            "completion_tokens": scalar(getattr(usage, "completion_tokens", None)),
            "total_tokens": scalar(getattr(usage, "total_tokens", None)),
        }


class SyncStream:
    """Iterator + context manager over the SDK's stream, recording as it goes."""

    def __init__(self, raw: Any, recorder: StreamRecorder) -> None:
        self._raw = raw
        self._rec = recorder
        self._iterator = None
        self._closed = False

    def __iter__(self):
        return self

    def __next__(self):
        if self._iterator is None:
            self._iterator = iter(self._raw)
        try:
            event = next(self._iterator)
        except StopIteration:
            self._rec.finish("completed")
            raise
        except Exception as exc:
            self._rec.finish("error", error=exc)
            raise
        self._rec.absorb(event)
        return event

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if getattr(self._rec, "saw_terminal", False):
            self._rec.finish("completed")
        else:
            self._rec.finish("cancelled")
        close = getattr(self._raw, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                pass

    @property
    def text_stream(self):
        """The SDK's text stream, recording each piece as it passes.

        The SDK yields plain strings, so the provider's terminal event is not
        visible here: an iterator that simply stops is NOT a completion signal.
        Ask the SDK for its final message and require a stop reason.
        """
        completed = False
        try:
            for text in self._raw.text_stream:
                self._rec.absorb_text(text)
                yield text
            completed = True
        finally:
            if completed:
                self._rec.saw_terminal = _confirm_terminal(self._final_object())
                self._rec.finish("completed")
            else:
                # A consumer that stops early closes the generator (GeneratorExit);
                # a provider that drops the connection raises. Only the first is
                # a cancellation.
                self._rec.finish("cancelled" if sys.exc_info()[0] is GeneratorExit else "incomplete")

    def _final_object(self):
        getter = getattr(self._raw, "get_final_message", None) or getattr(
            self._raw, "get_final_completion", None
        )
        if getter is None:
            return None
        try:
            return getter()
        except Exception:
            return None

    def get_final_text(self):
        text = self._raw.get_final_text()
        if not self._rec.text and text:
            self._rec.absorb_text(text)
        if not self._rec.saw_terminal and self._final_object() is not None:
            self._rec.saw_terminal = True
        self._rec.finish("completed")
        return text

    def until_done(self, *args, **kwargs):
        result = self._raw.until_done(*args, **kwargs)
        final = self._final_object()
        if final is not None:
            self._rec.saw_terminal = True
            self._rec.finish("completed", final=final)
        else:
            self._rec.finish("completed")
        return result

    def get_final_message(self):
        message = self._raw.get_final_message()
        self._rec.finish("completed", final=message)
        return message

    def get_final_completion(self):
        completion = self._raw.get_final_completion()
        self._rec.finish("completed", final=completion)
        return completion

    def __del__(self) -> None:
        # Dropped without being closed: record it as abandoned. Never raise
        # here, and never touch the SDK stream (it may already be gone).
        try:
            rec = self.__dict__.get("_rec")
            if rec is not None and not self.__dict__.get("_closed", True):
                rec.abandon()
        except Exception:
            pass

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class AsyncStream:
    """Async twin of :class:`SyncStream`."""

    def __init__(self, raw: Any, recorder: StreamRecorder) -> None:
        self._raw = raw
        self._rec = recorder
        self._iterator = None
        self._closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._iterator is None:
            self._iterator = self._raw.__aiter__()
        try:
            event = await self._iterator.__anext__()
        except StopAsyncIteration:
            self._rec.finish("completed")
            raise
        except Exception as exc:
            self._rec.finish("error", error=exc)
            raise
        self._rec.absorb(event)
        return event

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.aclose()
        return False

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        if getattr(self._rec, "saw_terminal", False):
            self._rec.finish("completed")
        else:
            self._rec.finish("cancelled")
        close = getattr(self._raw, "aclose", None) or getattr(self._raw, "close", None)
        if close is not None:
            try:
                result = close()
                if hasattr(result, "__await__"):
                    await result
            except Exception:
                pass

    @property
    def text_stream(self):
        """The SDK's async text stream (a property, as the SDK exposes it)."""

        async def _iterate():
            completed = False
            try:
                async for text in self._raw.text_stream:
                    self._rec.absorb_text(text)
                    yield text
                completed = True
            finally:
                if completed:
                    final = await self._final_object()
                    self._rec.saw_terminal = _confirm_terminal(final)
                    self._rec.finish("completed")
                else:
                    self._rec.finish("cancelled" if sys.exc_info()[0] is GeneratorExit else "incomplete")

        return _iterate()

    async def _final_object(self):
        getter = getattr(self._raw, "get_final_message", None) or getattr(
            self._raw, "get_final_completion", None
        )
        if getter is None:
            return None
        try:
            return await getter()
        except Exception:
            return None

    async def get_final_text(self):
        text = await self._raw.get_final_text()
        if not self._rec.text and text:
            self._rec.absorb_text(text)
        if not self._rec.saw_terminal and await self._final_object() is not None:
            self._rec.saw_terminal = True
        self._rec.finish("completed")
        return text

    async def until_done(self, *args, **kwargs):
        result = await self._raw.until_done(*args, **kwargs)
        final = await self._final_object()
        if final is not None:
            self._rec.saw_terminal = True
            self._rec.finish("completed", final=final)
        else:
            self._rec.finish("completed")
        return result

    async def close(self):
        """The SDK's async close is a coroutine: record, then forward."""
        if not self._closed:
            if getattr(self._rec, "saw_terminal", False):
                self._rec.finish("completed")
            else:
                self._rec.finish("cancelled")
        await self.aclose()

    async def get_final_message(self):
        message = await self._raw.get_final_message()
        self._rec.finish("completed", final=message)
        return message

    async def get_final_completion(self):
        completion = await self._raw.get_final_completion()
        self._rec.finish("completed", final=completion)
        return completion

    def __del__(self) -> None:
        # Dropped without being closed: record it as abandoned. Never raise
        # here, and never touch the SDK stream (it may already be gone).
        try:
            rec = self.__dict__.get("_rec")
            if rec is not None and not self.__dict__.get("_closed", True):
                rec.abandon()
        except Exception:
            pass

    def __getattr__(self, name: str) -> Any:
        return getattr(self._raw, name)


class SyncManager:
    """Context manager wrapper for the SDK's ``.stream()`` helper (sync)."""

    def __init__(self, manager: Any, recorder: StreamRecorder) -> None:
        self._manager = manager
        self._rec = recorder
        self._stream: SyncStream | None = None

    def __enter__(self):
        raw = self._manager.__enter__()
        self._stream = SyncStream(raw, self._rec)
        return self._stream

    def __exit__(self, exc_type, exc, tb):
        try:
            if self._stream is not None:
                self._stream.close()
        finally:
            return self._manager.__exit__(exc_type, exc, tb)

    def __iter__(self):
        # `for chunk in client.messages.stream(...)` without a with-block.
        if self._stream is None:
            self.__enter__()
        return iter(self._stream)

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._manager, name)


class AsyncManager:
    """Context manager wrapper for the SDK's ``.stream()`` helper (async)."""

    def __init__(self, manager: Any, recorder: StreamRecorder) -> None:
        self._manager = manager
        self._rec = recorder
        self._stream: AsyncStream | None = None

    async def __aenter__(self):
        raw = await self._manager.__aenter__()
        self._stream = AsyncStream(raw, self._rec)
        return self._stream

    async def __aexit__(self, exc_type, exc, tb):
        try:
            if self._stream is not None:
                await self._stream.aclose()
        finally:
            return await self._manager.__aexit__(exc_type, exc, tb)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._manager, name)