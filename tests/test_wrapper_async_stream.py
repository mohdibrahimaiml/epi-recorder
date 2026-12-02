"""Async clients' ``create(stream=True)`` must stay awaitable.

The wrappers delegate ``create(stream=True)`` to the streaming path. On an async
client that returned the sync ``_StreamHandle``, so ``await client.create(...)``
raised ``TypeError: object _StreamHandle can't be used in 'await' expression`` —
a regression the 4.12.2 release does not have for Anthropic, and an older
version of the same bug for OpenAI.

Async *recording* of streamed calls is the SDK-interface work; this test pins
only the contract that must not break again: the call returns an awaitable that
yields an async iterator.
"""

from __future__ import annotations

import asyncio

import pytest

pytestmark = pytest.mark.unit


class _AsyncStream:
    def __init__(self, events):
        self._events = list(events)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._events:
            raise StopAsyncIteration
        return self._events.pop(0)


class _AsyncAnthropicMessages:
    async def create(self, **kwargs):
        return _AsyncStream([{"type": "content_block_delta"}])


class _AsyncAnthropicClient:
    messages = _AsyncAnthropicMessages()


class _AsyncOpenAICompletions:
    async def create(self, **kwargs):
        return _AsyncStream([{"choices": [{"delta": {"content": "hi"}}]}])


class _AsyncOpenAIClient:
    chat = type("C", (), {"completions": _AsyncOpenAICompletions()})()


def test_async_anthropic_create_stream_is_awaitable():
    from epi_recorder.wrappers.anthropic import wrap_anthropic

    client = wrap_anthropic(_AsyncAnthropicClient())

    async def scenario():
        stream = await client.messages.create(model="m", messages=[], stream=True)
        seen = [event async for event in stream]
        return seen

    events = asyncio.run(scenario())
    assert events == [{"type": "content_block_delta"}]


def test_async_openai_create_stream_is_awaitable():
    from epi_recorder.wrappers.openai import wrap_openai

    client = wrap_openai(_AsyncOpenAIClient())

    async def scenario():
        stream = await client.chat.completions.create(model="m", messages=[], stream=True)
        seen = [event async for event in stream]
        return seen

    events = asyncio.run(scenario())
    assert events == [{"choices": [{"delta": {"content": "hi"}}]}]
