"""B1's five stream gaps, with real SDK clients.

1. async ``.stream()`` + ``async for t in s.text_stream`` (property, no call)
2. sync ``get_final_text()`` must record completed, not cancelled
3. Anthropic text_stream cut mid-stream must be incomplete
4. OpenAI cut stream must keep the partial text on the error step
5. async abandon (break + ``await s.close()``) must leave a cancelled terminal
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

from epi_recorder.api import record  # noqa: E402
from epi_recorder.wrappers.anthropic import wrap_anthropic  # noqa: E402
from epi_recorder.wrappers.openai import wrap_openai  # noqa: E402

pytestmark = pytest.mark.unit

ANTHROPIC_FULL = (
    "event: message_start\n"
    'data: {"type":"message_start","message":{"id":"msg_1","type":"message","role":"assistant",'
    '"model":"claude-test","content":[],"stop_reason":null,"usage":{"input_tokens":2,"output_tokens":1}}}\n\n'
    "event: content_block_start\n"
    'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"APPROVE"}}\n\n'
    "event: message_delta\n"
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":2}}\n\n'
    "event: message_stop\n"
    'data: {"type":"message_stop"}\n\n'
)

# No message_delta / message_stop: the connection ends mid-answer.
ANTHROPIC_CUT = (
    "event: message_start\n"
    'data: {"type":"message_start","message":{"id":"msg_1","type":"message","role":"assistant",'
    '"model":"claude-test","content":[],"stop_reason":null,"usage":{"input_tokens":2,"output_tokens":1}}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"APPROVE"}}\n\n'
)


def _openai_body(text: str, *, finish: bool = True, done: bool = True) -> str:
    chunks = [
        {
            "id": "c1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "gpt-test",
            "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}],
        }
    ]
    if finish:
        chunks.append(
            {
                "id": "c1",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "gpt-test",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }
        )
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks)
    if done:
        body += "data: [DONE]\n\n"
    return body


def _transport(body: str, lib=httpx):
    def handler(request):
        return lib.Response(200, text=body, headers={"content-type": "text/event-stream"})

    return lib.MockTransport(handler)


def _steps(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as archive:
        return [json.loads(line) for line in archive.read("steps.jsonl").splitlines() if line]


def _terminals(steps: list[dict]) -> list[dict]:
    return [s for s in steps if s["kind"] in ("llm.response", "llm.error")]


def test_async_anthropic_stream_text_stream_is_a_property(tmp_path: Path):
    out = tmp_path / "m8.epi"
    client = wrap_anthropic(
        anthropic.AsyncAnthropic(
            api_key="x", http_client=AHTTP.AsyncClient(transport=_transport(ANTHROPIC_FULL, AHTTP))
        )
    )

    async def scenario():
        async with client.messages.stream(
            model="claude-test", max_tokens=8, messages=[{"role": "user", "content": "hi"}]
        ) as stream:
            return "".join([t async for t in stream.text_stream])

    with record(str(out), goal="async text_stream"):
        text = asyncio.run(scenario())

    assert text == "APPROVE"
    terminal = _terminals(_steps(out))[0]
    assert terminal["kind"] == "llm.response"


def test_get_final_text_records_completed(tmp_path: Path):
    out = tmp_path / "final-text.epi"
    client = wrap_anthropic(
        anthropic.Anthropic(
            api_key="x", http_client=AHTTP.Client(transport=_transport(ANTHROPIC_FULL, AHTTP))
        )
    )

    with record(str(out), goal="get_final_text"):
        with client.messages.stream(
            model="claude-test", max_tokens=8, messages=[{"role": "user", "content": "hi"}]
        ) as stream:
            text = stream.get_final_text()

    assert text == "APPROVE"
    terminal = _terminals(_steps(out))[0]
    assert terminal["kind"] == "llm.response", "a final getter means the stream completed"
    assert terminal["content"].get("cancelled") is not True
    assert "APPROVE" in json.dumps(terminal["content"])


def test_anthropic_text_stream_cut_is_incomplete(tmp_path: Path):
    out = tmp_path / "cut-an.epi"
    client = wrap_anthropic(
        anthropic.Anthropic(
            api_key="x", http_client=AHTTP.Client(transport=_transport(ANTHROPIC_CUT, AHTTP))
        )
    )

    with record(str(out), goal="anthropic cut"):
        with client.messages.stream(
            model="claude-test", max_tokens=8, messages=[{"role": "user", "content": "hi"}]
        ) as stream:
            try:
                "".join(stream.text_stream)
            except Exception:
                pass

    terminal = _terminals(_steps(out))
    assert len(terminal) == 1
    assert terminal[0]["kind"] == "llm.error", "a cut stream must not look complete"


def test_openai_cut_keeps_partial_text(tmp_path: Path):
    out = tmp_path / "cut-oa.epi"
    body = _openai_body("APPROVE", finish=False, done=False)
    client = wrap_openai(
        openai.OpenAI(api_key="x", http_client=OHTTP.Client(transport=_transport(body, OHTTP)))
    )

    with record(str(out), goal="openai cut"):
        list(
            client.chat.completions.create(
                model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
            )
        )

    terminal = _terminals(_steps(out))[0]
    assert terminal["kind"] == "llm.error"
    assert terminal["content"].get("partial_text") == "APPROVE"


def test_async_abandon_records_cancelled(tmp_path: Path):
    out = tmp_path / "abandon-async.epi"
    body = _openai_body("partial", finish=False, done=False)
    client = wrap_openai(
        openai.AsyncOpenAI(
            api_key="x", http_client=OHTTP.AsyncClient(transport=_transport(body, OHTTP))
        )
    )

    async def scenario():
        stream = await client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        )
        async for _chunk in stream:
            break
        await stream.close()

    with record(str(out), goal="async abandon"):
        asyncio.run(scenario())

    terminal = _terminals(_steps(out))
    assert len(terminal) == 1, [s["kind"] for s in _steps(out)]
    assert terminal[0]["content"].get("cancelled") is True
