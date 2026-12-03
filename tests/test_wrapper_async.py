"""Async clients must record the answer, not the coroutine.

The wrappers had no async path: with AsyncOpenAI or AsyncAnthropic the call
returned a coroutine, the wrapper "logged" that coroutine, and the sealed file
showed ``choices: []`` with a 0.0 s latency while the application received the
real answer. A signed record that says the model returned nothing is worse than
no record, and most production services are async.

Anthropic's ``create(stream=True)`` had the same shape: it returns a stream, so
logging it at call time recorded ``content: []``.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

from epi_recorder.api import record, get_current_session
from epi_recorder.wrappers.anthropic import wrap_anthropic
from epi_recorder.wrappers.openai import wrap_openai


class _OpenAIResp:
    model = "gpt-test"
    id = "resp_1"

    def __getattr__(self, name):
        data = {
            "model": self.model,
            "id": self.id,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "APPROVE the claim"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
        }
        if name in data:
            return data[name]
        raise AttributeError(name)


class _AnthropicResp:
    model = "claude-test"
    id = "msg_1"
    role = "assistant"

    def __getattr__(self, name):
        data = {
            "model": self.model,
            "id": self.id,
            "role": self.role,
            "content": [{"type": "text", "text": "APPROVE the claim"}],
            "usage": {"input_tokens": 3, "output_tokens": 4},
        }
        if name in data:
            return data[name]
        raise AttributeError(name)


class _AsyncOpenAICompletions:
    async def create(self, **kwargs):
        await asyncio.sleep(0)
        return _OpenAIResp()


class _AsyncOpenAIClient:
    chat = SimpleNamespace(completions=_AsyncOpenAICompletions())


class _AsyncAnthropicMessages:
    async def create(self, **kwargs):
        await asyncio.sleep(0)
        return _AnthropicResp()


class _AsyncAnthropicClient:
    messages = _AsyncAnthropicMessages()


class _SyncStreamingAnthropicMessages:
    def create(self, **kwargs):
        assert kwargs.get("stream") is True
        return iter(
            [
                SimpleNamespace(delta=SimpleNamespace(text="APPROVE")),
                SimpleNamespace(delta=SimpleNamespace(text=" the claim")),
                # The SDK always ends with a stop reason / message_stop; without
                # one the stream is a cut answer and is recorded as incomplete.
                SimpleNamespace(delta=SimpleNamespace(stop_reason="end_turn")),
            ]
        )


class _SyncStreamingAnthropicClient:
    messages = _SyncStreamingAnthropicMessages()


def _steps(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as archive:
        return [json.loads(line) for line in archive.read("steps.jsonl").splitlines() if line]


def _response_text(steps: list[dict]) -> str:
    response = next(s for s in steps if s["kind"] == "llm.response")
    content = response["content"]
    if "choices" in content:  # OpenAI shape
        return content["choices"][0]["message"]["content"]
    return "".join(b.get("text", "") for b in content.get("content", []))


def test_async_openai_records_the_answer(tmp_path: Path):
    out = tmp_path / "async-openai.epi"
    client = wrap_openai(_AsyncOpenAIClient())

    async def call():
        return await client.chat.completions.create(model="m", messages=[])

    with record(str(out), goal="async openai") as session:
        response = asyncio.run(call())
        assert getattr(response, "choices") is not None  # the app got the answer
        session.log_step("app.received", {"text": response.choices[0]["message"]["content"]})

    steps = _steps(out)
    assert _response_text(steps) == "APPROVE the claim", "the sealed file must hold the answer"


def test_async_anthropic_records_the_answer(tmp_path: Path):
    out = tmp_path / "async-anthropic.epi"
    client = wrap_anthropic(_AsyncAnthropicClient())

    async def call():
        return await client.messages.create(model="m", messages=[], max_tokens=8)

    with record(str(out), goal="async anthropic"):
        asyncio.run(call())

    steps = _steps(out)
    assert _response_text(steps) == "APPROVE the claim"


def test_anthropic_create_stream_records_the_answer(tmp_path: Path):
    out = tmp_path / "anthropic-stream.epi"
    client = wrap_anthropic(_SyncStreamingAnthropicClient())

    with record(str(out), goal="anthropic create stream"):
        stream = client.messages.create(model="m", messages=[], max_tokens=8, stream=True)
        list(stream)

    steps = _steps(out)
    assert _response_text(steps) == "APPROVE the claim", (
        "create(stream=True) must record what the stream delivered, not content: []"
    )
