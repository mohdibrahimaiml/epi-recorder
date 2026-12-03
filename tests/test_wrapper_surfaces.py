"""Every documented SDK call shape must work wrapped, and must be recorded.

Before this, ``wrap_openai`` broke three normal call shapes — structured outputs
(``.parse``), the ``.stream`` context manager — and silently recorded none of
the Responses API, while ``wrap_anthropic`` raised ``TypeError`` on Anthropic's
own documented ``with client.messages.stream(...)`` pattern.

These use stub clients with the same shapes as the SDKs, inside a real
``record()`` session, and then read the sealed timeline.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from epi_recorder.api import record
from epi_recorder.wrappers.anthropic import wrap_anthropic
from epi_recorder.wrappers.openai import wrap_openai


from types import SimpleNamespace


def _terminal_chunk():
    """One streamed chunk carrying the provider's end-of-answer signal."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(content=None, tool_calls=None),
                finish_reason="stop",
            )
        ]
    )


class _Resp:
    model = "gpt-test"
    id = "resp_1"
    output_text = "hi from responses"

    def __getattr__(self, name):
        return getattr(
            {
                "model": self.model,
                "id": self.id,
                "choices": [
                    {"message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
            name,
        )


class _StreamCtx:
    def __enter__(self):
        return iter([_terminal_chunk()])

    def __exit__(self, *a):
        return False


class _Completions:
    def create(self, **kw):
        return iter([_terminal_chunk()]) if kw.get("stream") else _Resp()

    def parse(self, **kw):
        return _Resp()

    def stream(self, **kw):
        return _StreamCtx()


class _Chat:
    completions = _Completions()


class _Responses:
    def create(self, **kw):
        return _Resp()


class _OpenAIClient:
    chat = _Chat()
    responses = _Responses()


class _Messages:
    def create(self, **kw):
        return iter([]) if kw.get("stream") else _Resp()


class _AnthropicClient:
    messages = _Messages()


def _steps(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as archive:
        return [json.loads(line) for line in archive.read("steps.jsonl").splitlines() if line]


def test_openai_call_shapes_work_and_are_recorded(tmp_path: Path):
    out = tmp_path / "openai.epi"
    client = wrap_openai(_OpenAIClient())

    with record(str(out), goal="wrapper shapes"):
        client.chat.completions.create(model="m", messages=[])
        client.chat.completions.parse(model="m", messages=[], response_format={})
        with client.chat.completions.stream(model="m", messages=[]) as stream:
            list(stream)
        client.responses.create(model="m", input="hi")

    steps = _steps(out)
    kinds = [step["kind"] for step in steps]
    assert kinds.count("llm.request") >= 4, kinds
    assert kinds.count("llm.response") >= 4, kinds

    responses_steps = [
        s for s in steps if s["kind"] == "llm.request" and s["content"].get("api") == "responses"
    ]
    assert responses_steps, "Responses API calls must be recorded, not silently forwarded"
    assert responses_steps[0]["content"]["model"] == "m"


def test_anthropic_stream_context_manager_works_and_is_recorded(tmp_path: Path):
    out = tmp_path / "anthropic.epi"
    client = wrap_anthropic(_AnthropicClient())

    with record(str(out), goal="anthropic stream"):
        with client.messages.stream(model="claude-test", messages=[]) as stream:
            list(stream)

    steps = _steps(out)
    requests = [s for s in steps if s["kind"] == "llm.request"]
    assert requests, "the documented stream() form must record the request"
    assert requests[0]["content"]["model"] == "claude-test"
