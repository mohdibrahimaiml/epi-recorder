"""Async AgentRun helpers must mint operation identity like their sync
twins (addendum G): `tool_call()`/`tool_result()` fall back to
`__epi_auto_tool__:<tool>` when no id is given, so manual pairs pair by
identity. The async versions used to skip correlation entirely without an
id, so an async agent recorded the documented way could never reach a
strict PASS.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.container import EPIContainer
from epi_core.keys import KeyManager
from epi_recorder.api import record

runner = CliRunner()


@pytest.fixture()
def pinned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    keys = home / "keys"
    trusted = home / "trusted"
    keys.mkdir(parents=True)
    trusted.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("EPI_HOME", str(home / "state"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(keys))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trusted))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    km = KeyManager(keys_dir=keys)
    km.generate_keypair("default", overwrite=True)
    (trusted / "default.pub").write_text(
        km.load_public_key("default").hex(), encoding="utf-8"
    )
    return tmp_path


def _steps(path: Path) -> list[dict]:
    return EPIContainer.read_steps(path)


def test_async_tool_pair_without_id_carries_identity(pinned: Path):
    path = pinned / "async.epi"

    async def _run():
        with record(str(path), goal="async-identity") as epi:
            agent = epi.agent_run("a")
            await agent.atool_call("lookup", {"q": "x"})
            await agent.atool_result("lookup", {"ok": True})
            await agent.adecision("done")

    asyncio.run(_run())
    steps = _steps(path)
    call = next(s for s in steps if s["kind"] == "tool.call")
    result = next(s for s in steps if s["kind"] == "tool.response")
    assert call["content"]["correlation"]["operation_id"]
    assert (
        result["content"]["correlation"]["operation_id"]
        == call["content"]["correlation"]["operation_id"]
    )


def test_async_tool_pair_strict_pass(pinned: Path):
    path = pinned / "async-strict.epi"

    async def _run():
        with record(
            str(path), goal="async-strict", capture_scope=["agent framework"]
        ) as epi:
            agent = epi.agent_run("a")
            await agent.atool_call("lookup", {"q": "x"})
            await agent.atool_result("lookup", {"ok": True})
            await agent.adecision("done")

    asyncio.run(_run())
    result = runner.invoke(app, ["verify", str(path), "--policy", "strict", "--json"])
    report = json.loads(result.output[result.output.find("{") : result.output.rfind("}") + 1])
    assert result.exit_code == 0, report["decision"]
    assert report["decision"]["status"] == "PASS"
    assert report["facts"]["event_audit"]["basis"] == "operation_identity"


def test_async_approval_pair_without_id_carries_identity(pinned: Path):
    """Regression pin: the approval async twins already mirrored sync."""
    path = pinned / "async-approval.epi"

    async def _run():
        with record(str(path), goal="async-approval") as epi:
            agent = epi.agent_run("a")
            await agent.aapproval_request(
                "approve_refund", approval_id="r-1", reason="over threshold"
            )
            await agent.aapproval_response(
                "approve_refund", approved=True, reviewer="acme", approval_id="r-1"
            )

    asyncio.run(_run())
    steps = _steps(path)
    req = next(s for s in steps if s["kind"] == "agent.approval.request")
    resp = next(s for s in steps if s["kind"] == "agent.approval.response")
    assert req["content"]["correlation"]["operation_id"]
    assert (
        resp["content"]["correlation"]["operation_id"]
        == req["content"]["correlation"]["operation_id"]
    )
