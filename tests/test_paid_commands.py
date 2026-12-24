"""A command that moved into the paid package must explain itself.

Click's default is `No such command 'gateway'.` plus a usage dump, which reads
like a typo. Someone who used the command yesterday deserves one line telling
them what happened and where the plan is.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from epi_cli.main import PAID_COMMANDS, _paid_command_hint, _registered_names, app


def test_moved_command_explains_itself(capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit) as stop:
        _paid_command_hint(["enterprise", "status"], known=set())
    assert stop.value.code == 2
    out = capsys.readouterr().out
    assert "enterprise" in out
    assert "https://epilabs.org/plans" in out


def test_installed_plugin_is_never_intercepted():
    # When epi-enterprise is installed the real command is registered, so the
    # hint must do nothing at all.
    _paid_command_hint(["enterprise"], known={"enterprise"})


def test_free_commands_and_flags_pass_through():
    for argv in (["--help"], ["--version"], ["verify", "run.epi"], ["record", "-o", "x.epi"]):
        _paid_command_hint(argv, known=set())


def test_the_real_app_still_has_the_free_surface():
    names = _registered_names()
    for free in ("verify", "record", "view", "witness", "cloud", "review", "approvers", "demo", "dev"):
        assert free in names, f"{free} disappeared from the free CLI"
    # Guard against the list going stale: every entry still names something.
    assert all(name and plan for name, plan in PAID_COMMANDS.items())


def test_gateway_and_connect_moved_to_epi_enterprise(capsys: pytest.CaptureFixture[str]):
    names = _registered_names()
    for moved in ("gateway", "connect"):
        assert moved not in names, f"{moved} is still in the free CLI"
        with pytest.raises(SystemExit) as stop:
            _paid_command_hint([moved, "serve"], known=names)
        assert stop.value.code == 2
        out = capsys.readouterr().out
        assert moved in out
        assert "epi-enterprise package" in out
        assert "https://epilabs.org/plans" in out


@pytest.mark.parametrize(
    "command",
    [
        ["approvals", "start"],
        ["approval", "sign", "request.json", "--as", "alice"],
        ["oversight", "report", "--cases", "cases"],
    ],
    ids=lambda command: command[0],
)
def test_approvals_moved_to_epi_enterprise(command, capsys: pytest.CaptureFixture[str]):
    names = _registered_names()
    assert command[0] not in names, f"{command[0]} is still in the free CLI"
    with pytest.raises(SystemExit) as stop:
        _paid_command_hint(command, known=names)
    assert stop.value.code == 2
    out = " ".join(capsys.readouterr().out.split())
    assert command[0] in out and "EPI Approvals" in out and "https://epilabs.org/plans" in out


@pytest.mark.parametrize(
    ("command", "where"),
    [
        (["release", "approve", "release.epi", "--as", "alice", "--decision", "approve"], "release approve"),
        (["review", "run.epi", "approve", "--approval-id", "a1"], "review approve"),
    ],
    ids=["release", "review"],
)
def test_approving_says_where_it_went(command, where, tmp_path, monkeypatch):
    """Whatever options yesterday's script used, the answer is one plain line."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "run.epi").write_bytes(b"")
    result = CliRunner().invoke(app, command)
    out = " ".join(result.output.split())
    assert result.exit_code == 2, out
    assert where in out and "EPI Approvals" in out and "https://epilabs.org/plans" in out


@pytest.mark.parametrize("module", ["epi_recorder.trust", "epi_recorder.trust.approval"])
@pytest.mark.parametrize("name", ["ApprovalGate", "PreActionApprovalBlocked", "PreActionGrant"])
def test_importing_the_gate_says_where_it_went(module, name):
    """In a new process: once, the gate as the very first import never came to an end."""
    code = (
        "import sys; sys.modules['epi_enterprise'] = None\n"
        f"try:\n    from {module} import {name}\n"
        "except ImportError as why:\n    print(why)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env={**os.environ, "NO_COLOR": "1"}
    )
    assert done.stdout.startswith(f"{name} is in EPI Approvals"), done.stdout + done.stderr[-600:]
    assert "https://epilabs.org/plans" in done.stdout


def test_the_free_names_of_the_trust_package_still_import():
    import epi_recorder.trust as trust

    everything: dict = {}
    exec("from epi_recorder.trust import *", everything)
    assert {"RuntimePolicyEngine", "TrustInterceptor", "EnforcementAction"} <= everything.keys()
    assert "ApprovalGate" not in trust.__all__
    for module in (trust, trust.approval):
        with pytest.raises(AttributeError):
            getattr(module, "NoSuchName")


def test_a_rule_that_needs_a_person_stops_the_action_and_says_how_to_ask(tmp_path):
    """Without EPI Approvals the free engine still protects: the action does not run."""
    import json

    from epi_recorder.trust import RuntimePolicyEngine, TrustInterceptor
    from epi_recorder.trust.engine import TrustEnforcementError

    rule = {
        "id": "R1", "name": "Approval required", "severity": "critical", "description": "A person approves it first.",
        "type": "approval_guard", "mode": "require_approval", "approval_action": "refund", "approval_policy_ref": "a1",
    }
    policy = {
        "policy_format_version": "2.0", "policy_id": "p", "system_name": "claims", "system_version": "1.0",
        "policy_version": "1.0", "rules": [rule],
    }
    (tmp_path / "policy.json").write_text(json.dumps(policy), encoding="utf-8")
    ran = []
    engine = RuntimePolicyEngine(str(tmp_path / "policy.json"), enable_blocking=True)
    refund = TrustInterceptor(engine).wrap_tool(lambda amount: ran.append(amount), "refund")
    with pytest.raises(TrustEnforcementError) as stop:
        refund(amount=5000)
    assert ran == []
    assert stop.value.violation.rule_id == "R1"
    assert "needs a person's approval first" in str(stop.value) and "https://epilabs.org/plans" in str(stop.value)


def test_the_gateway_package_is_gone_from_the_public_tree():
    import importlib.util

    assert importlib.util.find_spec("epi_gateway") is None, "epi_gateway still importable from the public install"


def test_framework_adapters_ship_as_stubs_only():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "epi_recorder" / "integrations"
    for name in ("langchain", "langgraph", "litellm", "openai_agents", "opentelemetry", "guardrails"):
        text = (root / f"{name}.py").read_text(encoding="utf-8")
        assert "raise ImportError" in text, f"{name} no longer explains the move"
        assert len(text) < 1500, f"{name} looks like real adapter code ({len(text)} bytes)"
    # Readers and converters stay in the free core.
    for free in ("agt", "agt_adapter"):
        assert (root / free / "__init__.py").exists(), f"{free} must stay free"
    assert (root / "trace_exporter.py").stat().st_size > 1000


def test_guardrails_runtime_ships_as_a_stub():
    from pathlib import Path

    pkg = Path(__file__).resolve().parents[1] / "epi_guardrails"
    files = sorted(p.name for p in pkg.glob("*.py"))
    assert files == ["__init__.py"], f"the guardrails runtime is still in the free wheel: {files}"
    text = (pkg / "__init__.py").read_text(encoding="utf-8")
    assert "raise ImportError" in text
    assert "epi_enterprise.guardrails" in text




def test_installed_but_broken_plugin_says_so_not_buy(monkeypatch, capsys: pytest.CaptureFixture[str]):
    """A paying customer whose epi-enterprise fails to import must not be told to buy it."""
    import epi_core.plugins as plugins

    monkeypatch.setattr(plugins, "_FAILED", {"enterprise": "ModuleNotFoundError: No module named 'fastapi'"})
    monkeypatch.setattr(plugins, "_LOADED", [])
    with pytest.raises(SystemExit):
        _paid_command_hint(["audit", "run.epi"], known=set())
    out = capsys.readouterr().out
    assert "installed but failed to load" in out
    assert "fastapi" in out
    assert "epilabs.org/plans" not in out


def test_installed_and_loaded_but_inactive_points_at_licence_status(monkeypatch, capsys: pytest.CaptureFixture[str]):
    import epi_core.plugins as plugins

    monkeypatch.setattr(plugins, "_FAILED", {})
    monkeypatch.setattr(plugins, "_LOADED", ["enterprise"])
    with pytest.raises(SystemExit):
        _paid_command_hint(["annex"], known={"enterprise"})
    out = capsys.readouterr().out
    assert "not active on this computer" in out
    assert "epi enterprise" in out
    assert "epilabs.org/plans" not in out


def test_inactive_licence_reason_is_in_the_refusal(monkeypatch, capsys: pytest.CaptureFixture[str]):
    """An expired customer is told it expired, not only that the package is inactive."""
    import sys
    import types

    import epi_core.plugins as plugins

    fake = types.ModuleType("epi_enterprise.licensing")
    fake.status = lambda: (False, "licence expired on 2026-11-09")
    monkeypatch.setitem(sys.modules, "epi_enterprise.licensing", fake)
    monkeypatch.setattr(plugins, "_FAILED", {})
    monkeypatch.setattr(plugins, "_LOADED", ["enterprise"])
    with pytest.raises(SystemExit):
        _paid_command_hint(["gateway", "serve"], known={"enterprise"})
    out = " ".join(capsys.readouterr().out.split())
    assert "licence expired on 2026-11-09" in out
    assert "epi enterprise" in out


def test_dev_review_reports_an_inactive_enterprise_licence(monkeypatch):
    """`epi dev --review` asks the installed paid package and relays its reason."""
    import sys
    import types

    import epi_cli.dev as dev

    fake = types.ModuleType("epi_enterprise.licensing")
    fake.status = lambda: (False, "No EPI Enterprise licence found at /x/license.json.")
    monkeypatch.setitem(sys.modules, "epi_enterprise.licensing", fake)
    assert "No EPI Enterprise licence" in dev._enterprise_licence_problem()

    fake.status = lambda: (True, "licensed")
    assert dev._enterprise_licence_problem() is None
