"""Stream tests must use the real SDK clients, not stand-ins.

`inspect.iscoroutinefunction()` returns False for the real SDKs because they
decorate ``create``, so a stub-based test passed while
``await AsyncAnthropic().messages.create(stream=True)`` still raised
``TypeError: _StreamHandle can't be used in 'await' expression``.

These build genuine ``Anthropic``/``AsyncAnthropic``/``OpenAI``/``AsyncOpenAI``
clients against an ``httpx.MockTransport`` — real resources, real decorators,
no network.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path

import httpx
import pytest

anthropic = pytest.importorskip("anthropic")
openai = pytest.importorskip("openai")

from tests._sdk_http import http_for  # noqa: E402

AHTTP = http_for(anthropic)
OHTTP = http_for(openai)

pytestmark = pytest.mark.unit

ANTHROPIC_SSE = (
    "event: message_start\n"
    'data: {"type":"message_start","message":{"id":"msg_1","type":"message","role":"assistant",'
    '"model":"claude-test","content":[],"stop_reason":null,"stop_sequence":null,'
    '"usage":{"input_tokens":1,"output_tokens":1}}}\n\n'
    "event: content_block_start\n"
    'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"APPROVE"}}\n\n'
    "event: message_stop\n"
    'data: {"type":"message_stop"}\n\n'
)

OPENAI_SSE = (
    'data: {"id":"c1","object":"chat.completion.chunk","created":1,"model":"gpt-test",'
    '"choices":[{"index":0,"delta":{"content":"APPROVE"},"finish_reason":null}]}\n\n'
    'data: {"id":"c1","object":"chat.completion.chunk","created":1,"model":"gpt-test",'
    '"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
    "data: [DONE]\n\n"
)


def _anthropic_handler(request):
    return AHTTP.Response(200, text=ANTHROPIC_SSE, headers={"content-type": "text/event-stream"})


def _openai_handler(request):
    return OHTTP.Response(200, text=OPENAI_SSE, headers={"content-type": "text/event-stream"})


def _async_anthropic():
    return anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=AHTTP.AsyncClient(transport=AHTTP.MockTransport(_anthropic_handler)),
    )


def _sync_anthropic():
    return anthropic.Anthropic(
        api_key="test-key",
        http_client=AHTTP.Client(transport=AHTTP.MockTransport(_anthropic_handler)),
    )


def _async_openai():
    return openai.AsyncOpenAI(
        api_key="test-key",
        http_client=OHTTP.AsyncClient(transport=OHTTP.MockTransport(_openai_handler)),
    )


def _steps(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as archive:
        return [json.loads(line) for line in archive.read("steps.jsonl").splitlines() if line]


def test_async_anthropic_create_stream_is_awaitable():
    from epi_recorder.wrappers.anthropic import wrap_anthropic

    client = wrap_anthropic(_async_anthropic())

    async def scenario():
        stream = await client.messages.create(
            model="claude-test",
            max_tokens=8,
            messages=[{"role": "user", "content": "hello"}],
            stream=True,
        )
        return [event async for event in stream]

    events = asyncio.run(scenario())
    assert events, "the awaited stream must yield the provider's events"


def test_async_openai_create_stream_is_awaitable():
    from epi_recorder.wrappers.openai import wrap_openai

    client = wrap_openai(_async_openai())

    async def scenario():
        stream = await client.chat.completions.create(
            model="gpt-test",
            messages=[{"role": "user", "content": "hello"}],
            stream=True,
        )
        return [chunk async for chunk in stream]

    chunks = asyncio.run(scenario())
    assert chunks, "the awaited stream must yield the provider's chunks"


def test_sync_anthropic_create_stream_records_the_answer(tmp_path: Path):
    from epi_recorder.api import record
    from epi_recorder.wrappers.anthropic import wrap_anthropic

    out = tmp_path / "sync-anthropic-stream.epi"
    client = wrap_anthropic(_sync_anthropic())

    with record(str(out), goal="sync anthropic stream"):
        stream = client.messages.create(
            model="claude-test",
            max_tokens=8,
            messages=[{"role": "user", "content": "hello"}],
            stream=True,
        )
        list(stream)

    response = next(s for s in _steps(out) if s["kind"] == "llm.response")
    text = "".join(b.get("text", "") for b in response["content"]["content"])
    assert text == "APPROVE", "create(stream=True) must record what the stream delivered"
