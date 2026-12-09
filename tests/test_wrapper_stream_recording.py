"""Bug 4 acceptance: every stream shape records, and keeps the SDK's interface.

Real SDK clients against ``httpx.MockTransport`` (no stand-ins): the SDK's own
decorators and resource classes are what hid the previous async bug.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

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


def _sse_openai(chunks: list[dict], *, done: bool = True) -> str:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks)
    if done:
        body += "data: [DONE]\n\n"
    return body


def _openai_chunk(content=None, finish=None, tool_calls=None) -> dict:
    delta = {}
    if content is not None:
        delta["content"] = content
    if tool_calls is not None:
        delta["tool_calls"] = tool_calls
    return {
        "id": "c1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "gpt-test",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


ANTHROPIC_SSE = (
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


def _transport(body: str, lib=httpx):
    def handler(request):
        return lib.Response(200, text=body, headers={"content-type": "text/event-stream"})

    return lib.MockTransport(handler)


def _openai_sync(body: str):
    return openai.OpenAI(
        api_key="sk-test", http_client=OHTTP.Client(transport=_transport(body, OHTTP))
    )


def _openai_async(body: str):
    return openai.AsyncOpenAI(
        api_key="sk-test", http_client=OHTTP.AsyncClient(transport=_transport(body, OHTTP))
    )


def _anthropic_sync(body: str = ANTHROPIC_SSE):
    return anthropic.Anthropic(
        api_key="sk-test", http_client=AHTTP.Client(transport=_transport(body, AHTTP))
    )


def _anthropic_async(body: str = ANTHROPIC_SSE):
    return anthropic.AsyncAnthropic(
        api_key="sk-test", http_client=AHTTP.AsyncClient(transport=_transport(body, AHTTP))
    )


def _chunk_text(chunk) -> str:
    """Text carried by one SDK chunk (attribute access: these are pydantic)."""
    choices = getattr(chunk, "choices", None) or []
    if not choices:
        return ""
    delta = getattr(choices[0], "delta", None)
    return (getattr(delta, "content", None) or "") if delta is not None else ""


def _steps(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as archive:
        return [json.loads(line) for line in archive.read("steps.jsonl").splitlines() if line]


def _responses(steps: list[dict]) -> list[dict]:
    return [s for s in steps if s["kind"] == "llm.response"]


def _text_of(step: dict) -> str:
    content = step["content"]
    if "choices" in content:
        return content["choices"][0]["message"].get("content") or ""
    return "".join(b.get("text", "") for b in content.get("content", []))


def _assert_single_terminal(steps: list[dict]) -> None:
    terminal = [s for s in steps if s["kind"] in ("llm.response", "llm.error")]
    assert len(terminal) == 1, [s["kind"] for s in steps]


OPENAI_BODY = _sse_openai(
    [_openai_chunk("APPROVE"), _openai_chunk(finish="stop")]
)


def test_openai_sync_create_stream_records_request_and_answer(tmp_path: Path):
    out = tmp_path / "oa.epi"
    client = wrap_openai(_openai_sync(OPENAI_BODY))

    with record(str(out), goal="openai sync stream"):
        stream = client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        )
        seen = "".join(_chunk_text(c) for c in stream)

    steps = _steps(out)
    assert any(s["kind"] == "llm.request" for s in steps)
    assert _text_of(_responses(steps)[0]) == seen
    _assert_single_terminal(steps)


def test_openai_sync_stream_helper_and_final_completion(tmp_path: Path):
    out = tmp_path / "oa2.epi"
    client = wrap_openai(_openai_sync(OPENAI_BODY))

    with record(str(out), goal="openai helper"):
        with client.chat.completions.stream(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}]
        ) as stream:
            list(stream)
            final = stream.get_final_completion()
        assert final.choices[0].message.content == "APPROVE"

    steps = _steps(out)
    assert _text_of(_responses(steps)[0]) == "APPROVE"
    _assert_single_terminal(steps)


def test_anthropic_sync_stream_text_stream_and_final_message(tmp_path: Path):
    out = tmp_path / "an.epi"
    client = wrap_anthropic(_anthropic_sync())

    with record(str(out), goal="anthropic text_stream"):
        with client.messages.stream(
            model="claude-test", max_tokens=8, messages=[{"role": "user", "content": "hi"}]
        ) as stream:
            text = "".join(stream.text_stream)
            final = stream.get_final_message()
        assert text == "APPROVE"

    steps = _steps(out)
    assert _text_of(_responses(steps)[0]) == "APPROVE"
    _assert_single_terminal(steps)


def test_async_openai_create_stream_records(tmp_path: Path):
    out = tmp_path / "aoa.epi"
    client = wrap_openai(_openai_async(OPENAI_BODY))

    async def scenario():
        stream = await client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        )
        return [chunk async for chunk in stream]

    with record(str(out), goal="async openai stream"):
        asyncio.run(scenario())

    steps = _steps(out)
    assert _text_of(_responses(steps)[0]) == "APPROVE"
    _assert_single_terminal(steps)


def test_async_anthropic_create_stream_records(tmp_path: Path):
    out = tmp_path / "aan.epi"
    client = wrap_anthropic(_anthropic_async())

    async def scenario():
        stream = await client.messages.create(
            model="claude-test", max_tokens=8, messages=[{"role": "user", "content": "hi"}], stream=True
        )
        return [event async for event in stream]

    with record(str(out), goal="async anthropic stream"):
        asyncio.run(scenario())

    steps = _steps(out)
    assert _text_of(_responses(steps)[0]) == "APPROVE"
    _assert_single_terminal(steps)


def test_cut_stream_is_recorded_as_incomplete(tmp_path: Path):
    out = tmp_path / "cut.epi"
    body = _sse_openai([_openai_chunk("APPROVE")], done=False)
    client = wrap_openai(_openai_sync(body))

    with record(str(out), goal="cut"):
        stream = client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        )
        list(stream)

    steps = _steps(out)
    terminal = [s for s in steps if s["kind"] in ("llm.response", "llm.error")]
    assert len(terminal) == 1
    assert terminal[0]["kind"] == "llm.error", "a stream with no completion signal is not completed"
    assert terminal[0]["content"].get("error_type")


def test_openai_tool_call_deltas_are_recorded(tmp_path: Path):
    out = tmp_path / "tools.epi"
    body = _sse_openai(
        [
            _openai_chunk(tool_calls=[{"index": 0, "id": "call_1", "type": "function",
                                       "function": {"name": "lookup", "arguments": '{"id":'}}]),
            _openai_chunk(tool_calls=[{"index": 0, "function": {"arguments": '"A-1"}'}}]),
            _openai_chunk(finish="tool_calls"),
        ]
    )
    client = wrap_openai(_openai_sync(body))

    with record(str(out), goal="tools"):
        list(client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "TOOL"}], stream=True
        ))

    message = _responses(_steps(out))[0]["content"]["choices"][0]["message"]
    assert message["tool_calls"][0]["function"]["name"] == "lookup"
    assert json.loads(message["tool_calls"][0]["function"]["arguments"]) == {"id": "A-1"}


def test_abandoned_stream_does_not_call_final(tmp_path: Path):
    out = tmp_path / "abandon.epi"
    body = _sse_openai([_openai_chunk("partial"), _openai_chunk("never")])
    client = wrap_openai(_openai_sync(body))

    with record(str(out), goal="abandon"):
        stream = client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        )
        next(stream)
        stream.close()

    terminal = [s for s in _steps(out) if s["kind"] in ("llm.response", "llm.error")]
    assert len(terminal) == 1
    assert terminal[0]["content"].get("cancelled") is True
    assert terminal[0]["content"].get("partial_text") == "partial"


def test_recorder_failure_does_not_stop_the_stream(tmp_path: Path, monkeypatch):
    out = tmp_path / "boom.epi"
    client = wrap_openai(_openai_sync(OPENAI_BODY))

    with record(str(out), goal="recorder failure") as session:
        original = session.log_step

        def exploding(kind, content):
            if kind == "llm.response":
                raise RuntimeError("journal full")
            return original(kind, content)

        monkeypatch.setattr(session, "log_step", exploding)
        chunks = list(client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        ))

    assert chunks, "the app must still receive every chunk"


# --------------------------------------------------------------------------
# QA pass: a stream the app stops reading and never closes still gets an end
# step, marked abandoned, instead of a request with no answer.
# --------------------------------------------------------------------------

LONG_BODY = _sse_openai(
    [_openai_chunk("one "), _openai_chunk("two "), _openai_chunk("three"), _openai_chunk(finish="stop")]
)


def test_abandoned_stream_is_recorded_at_seal(tmp_path: Path):
    out = tmp_path / "abandoned.epi"
    client = wrap_openai(_openai_sync(LONG_BODY))
    keep = []
    with record(str(out), goal="abandoned stream"):
        stream = client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        )
        next(iter(stream))  # read one chunk, never close
        keep.append(stream)  # still referenced at seal: no garbage collection
    steps = _steps(out)
    _assert_single_terminal(steps)
    end = _responses(steps)[0]["content"]
    assert end.get("cancelled") is True and end.get("abandoned") is True, end
    assert "one" in end.get("partial_text", "")
    kinds = [s["kind"] for s in steps]
    assert kinds.index("llm.response") < kinds.index("session.end")


def test_dropped_stream_is_recorded_when_released(tmp_path: Path):
    import gc

    out = tmp_path / "dropped.epi"
    client = wrap_openai(_openai_sync(LONG_BODY))
    with record(str(out), goal="dropped stream"):
        stream = client.chat.completions.create(
            model="gpt-test", messages=[{"role": "user", "content": "hi"}], stream=True
        )
        next(iter(stream))
        del stream
        gc.collect()
    steps = _steps(out)
    _assert_single_terminal(steps)
    assert _responses(steps)[0]["content"].get("cancelled") is True
