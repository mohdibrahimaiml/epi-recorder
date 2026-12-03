"""record() exit must not wait for EPI Cloud or the time-stamp service.

Task A: the sealed file is queued in a durable outbox and delivered from a
daemon thread; `epi cloud flush` and the next record() exit retry it.

Task B: the RFC 3161 timestamp is bounded to one ~3 s attempt. A timeout
seals without a token; the seal stays valid and verification says "none".
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli import cloud
from epi_recorder import record

runner = CliRunner()


# ---------------------------------------------------------------------------
# A local server that accepts the connection and then says nothing. A local
# hang is deterministic and needs no external network.
# ---------------------------------------------------------------------------


class _HangingHandler(BaseHTTPRequestHandler):
    delay = 5.0

    def _hang(self) -> None:
        time.sleep(self.delay)
        try:
            self.send_response(503)
            self.end_headers()
        except Exception:
            pass

    do_POST = _hang  # noqa: N815 - http.server's required method names
    do_PUT = _hang  # noqa: N815
    do_GET = _hang  # noqa: N815

    def log_message(self, *args) -> None:  # keep test output clean
        return


class _HangingServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


@contextmanager
def _hanging_server(delay: float = 5.0):
    handler = type("_Handler", (_HangingHandler,), {"delay": delay})
    server = _HangingServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, name="epi-test-hang", daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture()
def home(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_AUTO_PUSH", "1")
    for var in (
        "EPI_CLOUD_URL",
        "EPI_CLOUD_ORG",
        "EPI_CLOUD_API_KEY",
        "EPI_TSA_URL",
        "EPI_TSA_URLS",
    ):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def _login(home: Path, url: str, *, customer: str | None = "Acme Bank") -> None:
    cfg = {"url": url, "org_id": "o1", "api_key": "epik_x", "auto_push": True}
    if customer:
        cfg["customer"] = customer
    (home / "cloud.json").write_text(json.dumps(cfg), encoding="utf-8")


def _seal(out: Path, *, auto_sign: bool = False) -> Path:
    with record(str(out), goal="non-blocking exit", auto_sign=auto_sign):
        pass
    return out


def _exit_seconds(session) -> float:
    """Time only for ``__exit__`` (the seal, not the agent's work)."""
    session.__enter__()
    started = time.perf_counter()
    session.__exit__(None, None, None)
    return time.perf_counter() - started


def _tampered_copy(src: Path, dst: Path) -> Path:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "steps.jsonl":
                data += b"\n"
            zout.writestr(item, data)
    return dst


# ---------------------------------------------------------------------------
# Task A: cloud auto-push outbox
# ---------------------------------------------------------------------------


def test_exit_does_not_wait_for_a_hanging_cloud_host(home: Path, monkeypatch):
    with _hanging_server(delay=10.0) as url:
        _login(home, url)
        session = record(str(home / "run.epi"), goal="cloud hang", auto_sign=False)
        elapsed = _exit_seconds(session)

    assert elapsed < 3.0, f"record() exit waited {elapsed:.2f}s on the cloud host"
    entries = cloud.read_cloud_outbox()
    assert len(entries) == 1
    entry = entries[0]
    out = home / "run.epi"
    assert Path(entry["path"]) == out.resolve()
    assert entry["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert entry["customer"] == "Acme Bank"
    assert entry["created_at"]
    assert entry.get("pending") is True


def test_cloud_flush_delivers_and_removes_the_entry(home: Path, monkeypatch):
    from tests.test_cloud_push import FakeResponse, _client_with

    out = _seal(home / "run.epi")
    _login(home, "https://cloud.test")
    entry = cloud.queue_cloud_push(out)
    assert entry is not None
    assert len(cloud.read_cloud_outbox()) == 1

    routes = {
        ("POST", "init"): FakeResponse(
            201,
            {
                "id": "art_1",
                "put_url": "/v1/orgs/o1/artifacts/art_1/content",
                "witness_status": "witnessed",
            },
        ),
        ("PUT", "content"): FakeResponse(200, {"stored": True}),
    }
    import httpx

    monkeypatch.setattr(httpx, "Client", _client_with(routes))
    result = runner.invoke(cloud.app, ["flush"])
    assert result.exit_code == 0, result.output
    assert "Pushed run.epi" in result.output
    assert cloud.read_cloud_outbox() == []


def test_cloud_flush_failure_keeps_the_entry(home: Path):
    from tests.test_cloud_push import FakeResponse, _client_with

    out = _seal(home / "run.epi")
    _login(home, "https://cloud.test")
    assert cloud.queue_cloud_push(out) is not None

    import httpx

    with pytest.MonkeyPatch().context() as mp:
        mp.setattr(
            httpx,
            "Client",
            _client_with({("POST", "init"): FakeResponse(500, {"error": "boom"})}),
        )
        result = runner.invoke(cloud.app, ["flush"])
    assert result.exit_code == 1
    assert "Still queued" in result.output
    entries = cloud.read_cloud_outbox()
    assert len(entries) == 1
    assert entries[0]["last_error"]
    assert entries[0]["attempts"] == 1


def test_tampered_file_is_never_sent(home: Path, monkeypatch):
    from tests.test_cloud_push import FakeClient, FakeResponse, _client_with

    good = _seal(home / "good.epi")
    bad = _tampered_copy(good, home / "bad.epi")
    _login(home, "https://cloud.test")

    # An entry may exist (staging is local and cheap), but delivery runs the
    # same local seal check the synchronous push did and refuses to send it.
    entry = cloud.queue_cloud_push(bad)
    assert entry is not None
    routes = {
        ("POST", "init"): FakeResponse(
            201, {"id": "art_1", "put_url": "/content"}
        ),
        ("PUT", "content"): FakeResponse(200, {"stored": True}),
    }
    FakeClient.instances.clear()
    import httpx

    monkeypatch.setattr(httpx, "Client", _client_with(routes))
    result = runner.invoke(cloud.app, ["flush"])
    assert result.exit_code == 1
    assert "changed after it was sealed" in result.output
    assert FakeClient.instances == []
    assert len(cloud.read_cloud_outbox()) == 1


def test_kill_before_delivery_leaves_a_retryable_entry(home: Path, monkeypatch):
    from tests.test_cloud_push import FakeResponse, _client_with

    out = _seal(home / "run.epi")
    _login(home, "https://cloud.test")

    # Model a process that exits before its daemon delivery ran: staging has
    # already happened, the upload has not.
    monkeypatch.setattr(cloud, "deliver_cloud_outbox_in_background", lambda **kw: None)
    assert cloud.auto_push_sealed(out, wait=False) is not None
    entries = cloud.read_cloud_outbox()
    assert len(entries) == 1 and entries[0]["pending"] is True

    # The next flush (what the next record() exit also does) delivers it.
    routes = {
        ("POST", "init"): FakeResponse(
            201,
            {"id": "art_1", "put_url": "/v1/orgs/o1/artifacts/art_1/content",
             "witness_status": "witnessed"},
        ),
        ("PUT", "content"): FakeResponse(200, {"stored": True}),
    }
    import httpx

    monkeypatch.setattr(httpx, "Client", _client_with(routes))
    result = runner.invoke(cloud.app, ["flush"])
    assert result.exit_code == 0, result.output
    assert cloud.read_cloud_outbox() == []


def test_next_record_exit_retries_pending_entries(home: Path, monkeypatch):
    from tests.test_cloud_push import FakeResponse, _client_with

    out = _seal(home / "first.epi")
    _login(home, "https://cloud.test")

    # First exit stages but does not deliver (models a process that died).
    monkeypatch.setattr(cloud, "deliver_cloud_outbox_in_background", lambda **kw: None)
    assert cloud.auto_push_sealed(out, wait=False) is not None
    assert len(cloud.read_cloud_outbox()) == 1

    routes = {
        ("POST", "init"): FakeResponse(
            201,
            {"id": "art_1", "put_url": "/v1/orgs/o1/artifacts/art_1/content",
             "witness_status": "witnessed"},
        ),
        ("PUT", "content"): FakeResponse(200, {"stored": True}),
    }
    import httpx

    monkeypatch.setattr(httpx, "Client", _client_with(routes))
    # Run the next exit's delivery synchronously so this assertion does not
    # depend on thread scheduling under a loaded full-suite run.
    monkeypatch.setattr(
        cloud,
        "deliver_cloud_outbox_in_background",
        lambda **kw: cloud.flush_cloud_outbox(timeout=5),
    )

    # The next record() exit retries the old entry.
    _seal(home / "second.epi")
    assert cloud.read_cloud_outbox() == []


def test_async_exit_queues_without_waiting(home: Path):
    with _hanging_server(delay=10.0) as url:
        _login(home, url)

        async def run() -> float:
            session = record(str(home / "async.epi"), goal="async cloud hang", auto_sign=False)
            await session.__aenter__()
            started = time.perf_counter()
            await session.__aexit__(None, None, None)
            return time.perf_counter() - started

        elapsed = asyncio.run(run())

    assert elapsed < 3.5, f"async exit waited {elapsed:.2f}s on the cloud host"
    entries = cloud.read_cloud_outbox()
    assert len(entries) == 1
    assert Path(entries[0]["path"]) == (home / "async.epi").resolve()


def test_epi_cloud_outbox_lists_pending(home: Path):
    out = _seal(home / "run.epi")
    _login(home, "https://cloud.test")
    assert cloud.queue_cloud_push(out) is not None
    result = runner.invoke(cloud.app, ["outbox"])
    assert result.exit_code == 0, result.output
    assert "run.epi" in result.output
    assert "1 pending" in result.output


# ---------------------------------------------------------------------------
# Task B: bounded RFC 3161 timestamp
# ---------------------------------------------------------------------------


def test_default_timestamp_budget_is_about_three_seconds(monkeypatch):
    from epi_core.notarize import _tsa_timeout

    monkeypatch.delenv("EPI_TSA_TIMEOUT", raising=False)
    timeout = _tsa_timeout()
    assert timeout.read == 3.0
    monkeypatch.setenv("EPI_TSA_TIMEOUT", "1.5")
    assert _tsa_timeout().read == 1.5


def test_hanging_timestamp_service_seals_without_token(home: Path, monkeypatch):
    from epi_cli.main import app as cli_app
    from epi_core import notarize

    monkeypatch.setenv("EPI_NOTARIZE", "1")
    monkeypatch.setenv("EPI_AUTO_PUSH", "0")
    monkeypatch.setenv("EPI_TSA_TIMEOUT", "1")
    monkeypatch.setattr(
        notarize, "_submit_opentimestamps", lambda _digest: (None, "")
    )
    with _hanging_server(delay=6.0) as url:
        monkeypatch.setenv("EPI_TSA_URLS", url)
        session = record(str(home / "stamped.epi"), goal="tsa hang", auto_sign=False)
        elapsed = _exit_seconds(session)

    assert elapsed < 3.0, f"seal waited {elapsed:.2f}s on the timestamp service"

    from epi_core.container import EPIContainer

    notar = EPIContainer.read_member_json(
        home / "stamped.epi", "artifacts/notarization/notarization.json"
    )
    assert notar is not None
    assert notar["tsa_token_available"] is False

    verified = runner.invoke(cli_app, ["verify", str(home / "stamped.epi"), "--offline", "--json"])
    assert verified.exit_code == 0, verified.stdout
    report = json.loads(verified.stdout)
    assert report["timestamps"]["seal"] == []
    assert report["facts"]["timestamp_verified"] is False

    text = runner.invoke(cli_app, ["verify", str(home / "stamped.epi"), "--offline"])
    assert text.exit_code == 0
    assert "Timestamp: none" in " ".join(text.output.split())
