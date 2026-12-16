"""examples/record_external_api_call.py records what its docstring says.

The script is linked from outreach and docs as the minimal "record an external
API call and its outcome" example, so it runs here end to end against a local
HTTP server (no network): a 200 is sealed as ``status: success`` with an
``accept_result`` decision, a 404 as ``status: error`` with ``reject_result``,
and both files verify.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from epi_core.container import EPIContainer

REPO = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = REPO / "examples" / "record_external_api_call.py"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        if self.path == "/ok":
            body = json.dumps({"info": {"version": "9.9.9"}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


@pytest.fixture()
def server():
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _run(url: str, tmp_path: pathlib.Path) -> pathlib.Path:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "NO_PROXY": "127.0.0.1",
        "no_proxy": "127.0.0.1",
    }
    env.pop("EPI_CAPTURE_SCOPE", None)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), url],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    artifact = tmp_path / "epi-recordings" / "api-call.epi"
    assert artifact.is_file(), list(tmp_path.rglob("*.epi"))
    return artifact


def _steps(artifact: pathlib.Path) -> dict[str, dict]:
    return {step["kind"]: step["content"] for step in EPIContainer.read_steps(artifact)}


def test_success_is_recorded_as_success(server, tmp_path):
    steps = _steps(_run(f"{server}/ok", tmp_path))
    assert steps["tool.call"]["input"] == {"url": f"{server}/ok"}
    assert steps["tool.response"]["status"] == "success"
    assert steps["tool.response"]["output"] == {"http_status": 200, "latest_version": "9.9.9"}
    assert steps["agent.decision"]["decision"] == "accept_result"
    assert steps["agent.decision"]["rationale"] == "HTTP request completed successfully"


def test_failure_is_recorded_as_error(server, tmp_path):
    steps = _steps(_run(f"{server}/missing", tmp_path))
    assert steps["tool.response"]["status"] == "error"
    assert "404" in steps["tool.response"]["output"]["error"]
    assert steps["agent.decision"]["decision"] == "reject_result"
    assert steps["agent.decision"]["rationale"] == "HTTP request failed"
