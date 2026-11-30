"""J3 — AI-agent engineer journey, run against an installed wheel.

Uses a local OpenAI-compatible fake (no API key). Deliberately does NOT
`import httpx` before importing openai: on 4.12.0 that import order crashed at
the 17th wrapped call. Also exercises streaming and worker threads.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = tempfile.mkdtemp(prefix="epi-j3-")
os.environ.setdefault("EPI_NOTARIZE", "0")
os.environ.setdefault("EPI_CHECKPOINT_DRAIN_SECONDS", "0.5")
os.environ["EPI_KEYS_DIR"] = os.path.join(ROOT, "keys")
os.environ["EPI_HOME"] = os.path.join(ROOT, "home")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in (
                {"choices": [{"delta": {"content": "APPROVE"}}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            ):
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        data = json.dumps(
            {
                "id": "chatcmpl-x",
                "object": "chat.completion",
                "model": body.get("model", "m"),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "APPROVE"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1"

    from openai import OpenAI

    from epi_core.container import EPIContainer
    from epi_recorder import record
    from epi_recorder.wrappers import wrap_openai

    client = wrap_openai(OpenAI(base_url=base, api_key="test", max_retries=0))

    print("== 100 wrapped calls in one record()")
    out = os.path.join(ROOT, "run.epi")
    with record(out, capture_prints=False):
        for _ in range(100):
            client.chat.completions.create(
                model="m", messages=[{"role": "user", "content": "x"}]
            )
    steps = EPIContainer.read_steps(out)
    requests = sum(1 for s in steps if s.get("kind") == "llm.request")
    if requests != 100:
        print(f"FAIL: {requests} requests captured, expected 100")
        return 1
    print("PASS: 100/100 calls, no crash")

    print("== 5 wrapped calls from worker threads")
    threaded = os.path.join(ROOT, "threads.epi")

    def call(_):
        return client.chat.completions.create(
            model="m", messages=[{"role": "user", "content": "x"}]
        )

    with record(threaded, capture_prints=False):
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(call, range(5)))
    steps = EPIContainer.read_steps(threaded)
    captured = sum(1 for s in steps if s.get("kind") == "llm.request")
    if captured != 5:
        print(f"FAIL: {captured}/5 worker-thread calls captured")
        return 1
    print("PASS: 5/5 worker-thread calls captured")

    print("== streaming used as a context manager")
    streamed = os.path.join(ROOT, "stream.epi")
    with record(streamed, capture_prints=False):
        with client.chat.completions.create(
            model="m", messages=[{"role": "user", "content": "x"}], stream=True
        ) as stream:
            next(stream)
    steps = EPIContainer.read_steps(streamed)
    terminal = [s for s in steps if s.get("kind") == "llm.response"][-1]
    if terminal.get("content", {}).get("finish_reason") != "cancelled":
        print("FAIL: abandoned stream did not record a cancelled terminal")
        return 1
    print("PASS: abandoned stream recorded cancelled")

    server.shutdown()
    print("J3 PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
