"""Capture scope from every entry point (addendum F): `record()` env var,
`epi run` / `epi record --capture-scope`, `pytest --epi-capture-scope`, and
the demo — so a strict PASS (exit 0) is reachable without the SDK.

Unknown surfaces are rejected with the valid names listed (same validation
as the SDK's `capture_scope=` argument).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.container import EPIContainer
from epi_core.keys import KeyManager
from epi_recorder.api import record

runner = CliRunner()
REPO = Path(__file__).resolve().parents[1]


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
    monkeypatch.delenv("EPI_CAPTURE_SCOPE", raising=False)
    km = KeyManager(keys_dir=keys)
    km.generate_keypair("default", overwrite=True)
    (trusted / "default.pub").write_text(
        km.load_public_key("default").hex(), encoding="utf-8"
    )
    return tmp_path


def _seal_helpers(path: Path, **kw) -> Path:
    with record(str(path), goal="scope-cli", **kw) as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"q": "x"})
        agent.tool_result("lookup", {"ok": True})
        agent.decision("done")
    return path


def _strict(path: Path):
    result = runner.invoke(app, ["verify", str(path), "--policy", "strict", "--json"])
    report = json.loads(result.output[result.output.find("{") : result.output.rfind("}") + 1])
    return result, report


def _declared(path: Path) -> list[str]:
    capture = EPIContainer.read_member_json(path, "artifacts/manifest.json")
    return capture.get("declared_surfaces") or []


# --------------------------------------------------------------- record() env


def test_record_env_capture_scope_used(pinned: Path, monkeypatch):
    monkeypatch.setenv("EPI_CAPTURE_SCOPE", "agent framework")
    path = _seal_helpers(pinned / "env.epi")
    assert _declared(path) == ["agent framework"]
    result, report = _strict(path)
    assert result.exit_code == 0, report["decision"]
    assert report["decision"]["status"] == "PASS"


def test_record_explicit_capture_scope_wins_over_env(pinned: Path, monkeypatch):
    monkeypatch.setenv("EPI_CAPTURE_SCOPE", "agent.my-agent")
    path = _seal_helpers(pinned / "explicit.epi", capture_scope=["agent framework"])
    assert _declared(path) == ["agent framework"]


def test_record_env_unknown_surface_rejected(pinned: Path, monkeypatch):
    monkeypatch.setenv("EPI_CAPTURE_SCOPE", "banana")
    with pytest.raises(ValueError, match="Unknown capture surface"):
        _seal_helpers(pinned / "bad.epi")


def test_operation_ids_are_not_context_entities():
    """Identity-carrying steps must not false-positive CONTEXT_DROP: the
    correlation operation/group ids are pairing metadata, not entities."""
    from epi_core.fault_analyzer import _extract_entity_ids

    steps = [
        {
            "kind": "tool.call",
            "content": {
                "tool": "lookup",
                "correlation": {
                    "operation_id": "opo_0123456789abcdef0123456789abcdef",
                    "group_id": "grp_0123456789abcdef0123456789abcdef",
                },
            },
        }
    ]
    assert _extract_entity_ids(steps) == set()


# ------------------------------------------------------------------ epi run


_CHILD = '''
from epi_recorder import get_current_session

session = get_current_session()
agent = session.agent_run("a")
agent.tool_call("lookup", {"q": "x"})
agent.tool_result("lookup", {"ok": True})
agent.decision("done")
'''


def test_epi_run_capture_scope_flag_strict_pass(pinned: Path, monkeypatch):
    monkeypatch.chdir(pinned)
    script = pinned / "child.py"
    script.write_text(_CHILD, encoding="utf-8")
    result = runner.invoke(
        app, ["run", str(script), "--no-open", "--capture-scope", "agent framework"]
    )
    assert result.exit_code == 0, result.output
    epi_files = sorted((pinned / "epi-recordings").glob("*.epi"))
    assert epi_files, result.output
    strict, report = _strict(epi_files[-1])
    assert strict.exit_code == 0, report["decision"]
    assert report["decision"]["status"] == "PASS"


def test_epi_run_unknown_capture_scope_rejected(pinned: Path, monkeypatch):
    monkeypatch.chdir(pinned)
    script = pinned / "child.py"
    script.write_text(_CHILD, encoding="utf-8")
    result = runner.invoke(
        app, ["run", str(script), "--no-open", "--capture-scope", "banana"]
    )
    assert result.exit_code == 1
    assert "Unknown capture surface" in result.output
    assert "agent framework" in result.output


# ---------------------------------------------------------------- epi record


def test_epi_record_capture_scope_flag_seals_declaration(pinned: Path, monkeypatch):
    monkeypatch.chdir(pinned)
    script = pinned / "child.py"
    script.write_text(_CHILD, encoding="utf-8")
    out = pinned / "recorded.epi"
    result = runner.invoke(
        app,
        [
            "record",
            "--out",
            str(out),
            "--capture-scope",
            "agent framework",
            "--",
            sys.executable,
            str(script),
        ],
    )
    assert result.exit_code == 0, result.output
    assert _declared(out) == ["agent framework"]


def test_epi_record_unknown_capture_scope_rejected(pinned: Path, monkeypatch):
    monkeypatch.chdir(pinned)
    script = pinned / "child.py"
    script.write_text(_CHILD, encoding="utf-8")
    result = runner.invoke(
        app,
        [
            "record",
            "--out",
            str(pinned / "x.epi"),
            "--capture-scope",
            "banana",
            "--",
            sys.executable,
            str(script),
        ],
    )
    assert result.exit_code == 1
    assert "Unknown capture surface" in result.output


# ------------------------------------------------------------------ demo


def test_demo_strict_pass_after_trust_default(pinned: Path, monkeypatch):
    monkeypatch.chdir(pinned)
    result = runner.invoke(app, ["demo", "--no-browser"])
    assert result.exit_code == 0, result.output
    epi = pinned / "epi-recordings" / "demo_refund.epi"
    assert _declared(epi) == ["agent framework"]
    # Simulate the evaluator flow: sealer key exists but is not pinned yet.
    (pinned / "home" / "trusted" / "default.pub").unlink(missing_ok=True)
    trust = runner.invoke(app, ["keys", "trust", "default"])
    assert trust.exit_code == 0, trust.output
    strict, report = _strict(epi)
    assert strict.exit_code == 0, report["decision"]
    assert report["decision"]["status"] == "PASS"


# ------------------------------------------------------------------ pytest


def test_pytest_plugin_capture_scope_strict_pass(pinned: Path, monkeypatch):
    monkeypatch.chdir(pinned)
    test_file = pinned / "test_sample.py"
    test_file.write_text(
        "from epi_recorder import get_current_session\n\n"
        "def test_tool_pair():\n"
        "    agent = get_current_session().agent_run('a')\n"
        "    agent.tool_call('lookup', {'q': 'x'})\n"
        "    agent.tool_result('lookup', {'ok': True})\n"
        "    agent.decision('done')\n"
        "    assert True\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    # Mirror tests/integration/test_end_to_end_foundation.py: load the
    # plugin explicitly (CI disables plugin autoload in the child env).
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "pytest_epi.plugin",
            str(test_file),
            "--epi",
            "--epi-on-pass",
            "--epi-capture-scope",
            "agent framework",
            "--epi-dir",
            str(pinned / "evidence"),
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "-q",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(pinned),
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    epis = sorted((pinned / "evidence").glob("*.epi"))
    assert epis, proc.stdout + proc.stderr
    strict, report = _strict(epis[-1])
    assert strict.exit_code == 0, report["decision"]
    assert report["decision"]["status"] == "PASS"


def test_pytest_plugin_unknown_capture_scope_rejected(pinned: Path, monkeypatch):
    monkeypatch.chdir(pinned)
    test_file = pinned / "test_sample.py"
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "pytest_epi.plugin",
            str(test_file),
            "--epi",
            "--epi-capture-scope",
            "banana",
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "-q",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(pinned),
        timeout=300,
    )
    assert proc.returncode != 0
    assert "Unknown capture surface" in proc.stdout + proc.stderr
