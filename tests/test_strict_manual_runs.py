"""Proof for the documented strict path for manual runs.

docs/KNOWN_LIMITATIONS.md ("Release rule: strict mode" and the completeness
section) claims:

* a run recorded only with bare `log_step` pairs can never pass
  `--policy strict` (exit 2, name-based completeness) — whatever capture
  scope it declares;
* a manual run *can* pass strict (exit 0, PASS) when it records with
  `agent.tool_call()` / `agent.tool_result()`, declares
  `capture_scope=["agent framework"]`, and is verified with a pinned sealer;
* an invented surface name such as `agent.my-agent` is not observable for a
  manual run, so the declaration is unmet and strict WARNs (exit 2).

These tests were probed against clean main first: all three outcomes below
matched the claims, so the fix in this change is the proof itself plus the
docs corrections the probe exposed (the strict-WARN exit-code sentence).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.keys import KeyManager
from epi_recorder.api import record

runner = CliRunner()


@pytest.fixture()
def pinned_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Throwaway keyring + trust dir with the sealer key generated and pinned
    as `default` (the name `record()` signs with by default)."""
    home = tmp_path / "home"
    keys = home / "keys"
    trusted = home / "trusted_keys"
    trusted.mkdir(parents=True)
    monkeypatch.setenv("EPI_HOME", str(home))
    monkeypatch.setenv("EPI_KEYS_DIR", str(keys))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trusted))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    km = KeyManager(keys_dir=keys)
    km.generate_keypair("default", overwrite=True)
    (trusted / "default.pub").write_text(
        km.load_public_key("default").hex(), encoding="utf-8"
    )
    return tmp_path


def _verify_strict(epi_path: Path):
    result = runner.invoke(
        app, ["verify", str(epi_path), "--policy", "strict", "--json"]
    )
    text = result.output or ""
    report = json.loads(text[text.find("{") : text.rfind("}") + 1])
    return result, report


def _seal_bare_logs(tmp_path: Path, *, capture_scope: list[str]) -> Path:
    path = tmp_path / "bare.epi"
    with record(
        str(path), goal="strict-proof", capture_scope=capture_scope
    ) as epi:
        epi.log_step("tool.call", {"tool": "lookup", "input": {"q": "x"}})
        epi.log_step("tool.response", {"tool": "lookup", "output": {"ok": True}})
        epi.log_step("agent.decision", {"decision": "done"})
    return path


def _seal_helper_run(tmp_path: Path, *, capture_scope: list[str]) -> Path:
    path = tmp_path / "helpers.epi"
    with record(
        str(path), goal="strict-proof", capture_scope=capture_scope
    ) as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"q": "x"})
        agent.tool_result("lookup", {"ok": True})
        agent.decision("done")
    return path


def test_bare_log_pairs_can_never_pass_strict(pinned_home: Path):
    """Bare pairs have no operation identity: strict WARNs (exit 2) with the
    name-based reason even when the declared scope itself is satisfied."""
    path = _seal_bare_logs(pinned_home, capture_scope=["agent framework"])

    result, report = _verify_strict(path)
    assert report["identity"]["status"] == "KNOWN"  # sealer really is pinned
    assert result.exit_code == 2, result.output
    assert report["decision"]["status"] == "WARN"
    assert "name-based" in report["decision"]["reason"]
    assert "EVIDENCE_NOT_EVALUATED" in report["decision"]["failure_codes"]
    # The scope declaration was satisfied — completeness is the blocker.
    assert report["facts"]["capture_scope"]["verdict"] == "consistent_with_declaration"
    assert report["facts"]["event_audit"]["basis"] == "name_based"


def test_helper_run_with_framework_scope_passes_strict(pinned_home: Path):
    """The documented path: operation identity + declared-and-observed
    scope + pinned sealer → strict PASS, exit 0."""
    path = _seal_helper_run(pinned_home, capture_scope=["agent framework"])

    result, report = _verify_strict(path)
    assert result.exit_code == 0, result.output
    assert report["decision"]["status"] == "PASS", report["decision"]
    assert report["identity"]["status"] == "KNOWN"
    assert report["facts"]["event_audit"]["basis"] == "operation_identity"
    assert report["facts"]["capture_scope"]["verdict"] == "consistent_with_declaration"


def test_invented_surface_name_is_unmet_and_warns(pinned_home: Path):
    """`agent.my-agent` is not an observable surface for a manual run:
    strict WARNs (exit 2) with the declaration unmet, as documented."""
    path = _seal_helper_run(pinned_home, capture_scope=["agent.my-agent"])

    result, report = _verify_strict(path)
    assert result.exit_code == 2, result.output
    assert report["decision"]["status"] == "WARN"
    # Wording and code vary by which assessment branch fires ("not fully
    # observed" + EVIDENCE_DECLARATION_UNMET vs "never instrumented" +
    # INSTRUMENTATION_NOT_ACTIVATED); the documented outcome is exit 2 +
    # declaration unmet either way.
    assert "agent.my-agent" in report["decision"]["reason"]
    assert set(report["decision"]["failure_codes"]) & {
        "EVIDENCE_DECLARATION_UNMET",
        "INSTRUMENTATION_NOT_ACTIVATED",
    }
    # Verdict follows the same branch: declaration_unmet (Windows) or
    # declaration_not_instrumented (Ubuntu) — both exit 2 + WARN.
    assert report["facts"]["capture_scope"]["verdict"] in {
        "declaration_unmet",
        "declaration_not_instrumented",
    }
    # Everything else about the run is in order.
    assert report["facts"]["event_audit"]["basis"] == "operation_identity"
