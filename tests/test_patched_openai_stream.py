"""The recorded OpenAI stream stays the stream of the SDK (used by `epi run` and `epi record`)."""

import json

import pytest

from epi_recorder import record

openai = pytest.importorskip("openai")
httpx = pytest.importorskip("httpx")


def _client():
    def answer(request):
        assert json.loads(request.content)["stream"] is True
        base = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": "gpt-4o"}
        chunks = [
            {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Hel"}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {"content": "lo"}, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        ]
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    return openai.OpenAI(
        api_key="test", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(answer))
    )


ASK = {"model": "gpt-4o", "messages": [{"role": "user", "content": "Hi"}]}


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    import epi_recorder.patcher as patcher

    steps = []
    context = type("Context", (), {"add_step": lambda self, kind, content: steps.append((kind, content))})()
    monkeypatch.setattr(patcher, "is_recording", lambda: True)
    monkeypatch.setattr(patcher, "get_recording_context", lambda: context)
    patcher.patch_openai()
    try:
        yield steps
    finally:
        patcher.unpatch_all()


def _answer(steps):
    json.dumps([c for _, c in steps])  # nothing of the SDK's own types is left in the record
    return [c["choices"][0]["message"]["content"] for k, c in steps if k == "llm.response"]


def test_stream_helper_works_and_is_recorded(recorded):
    with _client().chat.completions.stream(**ASK) as stream:
        for _ in stream:
            pass
        assert stream.get_final_completion().choices[0].message.content == "Hello"
    assert _answer(recorded) == ["Hello"]


def test_stream_true_keeps_with_close_and_response(recorded):
    with _client().chat.completions.create(**ASK, stream=True) as stream:
        assert stream.response.status_code == 200
        text = "".join(c.choices[0].delta.content or "" for c in stream)
    assert text == "Hello"
    assert _answer(recorded) == ["Hello"]


def test_a_stream_left_early_is_recorded_as_cancelled(recorded):
    stream = _client().chat.completions.create(**ASK, stream=True)
    next(stream)
    stream.close()
    ends = [c for k, c in recorded if k == "llm.response"]
    assert len(ends) == 1 and ends[0]["cancelled"] is True


def test_patching_twice_records_once(recorded):
    from epi_recorder.patcher import patch_openai

    patch_openai()
    list(_client().chat.completions.create(**ASK, stream=True))
    assert [k for k, _ in recorded].count("llm.request") == 1


def test_record_still_works_after_a_stream(tmp_path):
    target = tmp_path / "run.epi"
    with pytest.warns(DeprecationWarning):
        with record(str(target), goal="stream", legacy_patching=True):
            with _client().chat.completions.stream(**ASK) as stream:
                list(stream)
    assert target.is_file()
