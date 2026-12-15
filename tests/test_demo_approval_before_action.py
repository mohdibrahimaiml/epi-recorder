"""Issue #437: `epi demo --with-approval` must record the approval *before*
the action, linked to the signed per-request approval by `approval_id`.

These are the non-browser counterparts of
tests/test_demo_human_approval.py::test_with_approval_demo_shows_a_named_human_signer
and ::test_signed_approval_is_not_trusted_on_another_machine (which must pass
unmodified in the viewer CI job): they pin the step order, the shared
`approval_id`, the approver identity, the approval_guard grade, and that
`verify_human_approvals` sees the requirement met.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app

runner = CliRunner()

DEMO_APPROVAL_ID = "demo-refund-ORD-9001"
DEMO_APPROVER = "refund-manager"
APPROVAL_RULE_ID = "DEMO-APPROVAL-BEFORE-REFUND"


@pytest.fixture(autouse=True)
def _offline_only(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_TELEMETRY", "0")
    monkeypatch.delenv("EPI_DEMO_WITH_APPROVAL", raising=False)
    monkeypatch.delenv("EPI_DEMO_APPROVER_NAME", raising=False)


@pytest.fixture()
def demo_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway HOME + cwd, so no real key or approver registry is touched."""
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "epi_home"
    home.mkdir()
    monkeypatch.setenv("EPI_HOME", str(home))
    monkeypatch.setenv("EPI_KEYS_DIR", str(home / "keys"))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(home / "trusted_keys"))
    monkeypatch.setenv("EPI_APPROVER_KEYS_DIR", str(home / "approver_keys"))
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", str(home / "trusted_approvers"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_TELEMETRY", "0")
    monkeypatch.setenv("EPI_TELEMETRY_HINTS", "0")
    return tmp_path


def _steps(epi: Path) -> list[dict]:
    with zipfile.ZipFile(epi) as zf:
        raw = zf.read("steps.jsonl").decode("utf-8")
    return [json.loads(line) for line in raw.split("\n") if line.strip()]


def _policy_results(epi: Path) -> dict[str, dict]:
    with zipfile.ZipFile(epi) as zf:
        pe = json.loads(zf.read("policy_evaluation.json"))
    return {r["rule_id"]: r for r in pe["results"]}


def _run_demo(demo_cwd: Path, *args: str) -> Path:
    result = runner.invoke(cli_app, ["demo", "--no-browser", *args])
    assert result.exit_code == 0, result.output
    epi = demo_cwd / "epi-recordings" / "demo_refund.epi"
    assert epi.exists(), list(demo_cwd.rglob("*.epi"))
    return epi


def test_with_approval_records_approval_before_action(demo_cwd: Path):
    epi = _run_demo(demo_cwd, "--with-approval")
    steps = _steps(epi)
    by_kind = {}
    for step in steps:
        by_kind.setdefault(step.get("kind"), []).append(step)

    request = by_kind["agent.approval.request"][0]
    response = by_kind["agent.approval.response"][0]
    decision = by_kind["agent.decision"][0]

    # Order: request and response both precede the decision they approve.
    assert request["index"] < decision["index"]
    assert response["index"] < decision["index"]
    assert decision["content"]["decision"] == "approve_refund"

    # Linked by approval_id, same approver identity as the signed review.
    assert request["content"]["approval_id"] == DEMO_APPROVAL_ID
    assert response["content"]["approval_id"] == DEMO_APPROVAL_ID
    assert response["content"]["approved"] is True
    assert response["content"]["reviewer"] == DEMO_APPROVER
    assert request["content"]["action"] == "approve_refund"
    assert response["content"]["action"] == "approve_refund"


def test_with_approval_signed_review_satisfies_the_request(demo_cwd: Path):
    from epi_core.approvers import ApproverRegistry
    from epi_core.review import verify_human_approvals

    epi = _run_demo(demo_cwd, "--with-approval")
    approvers_dir = demo_cwd / ".epi-demo-approver" / "approvers"
    report = verify_human_approvals(
        epi, registry=ApproverRegistry(approvers_dir=approvers_dir)
    )
    assert report["requirement_met"] is True, report
    assert report["requests"], report
    assert all(r["status"] == "approved" for r in report["requests"]), report
    assert report["requests"][0]["approval_id"] == DEMO_APPROVAL_ID
    human = [a for a in report["approvals"] if a["classification"] == "human_signed"]
    assert human and human[0]["approver_name"] == DEMO_APPROVER, report
    assert human[0]["approval_id"] == DEMO_APPROVAL_ID, report


def test_with_approval_policy_rule_passes(demo_cwd: Path):
    epi = _run_demo(demo_cwd, "--with-approval")
    results = _policy_results(epi)
    assert results[APPROVAL_RULE_ID]["status"] == "passed", results


def test_without_approval_demo_is_unchanged(demo_cwd: Path):
    epi = _run_demo(demo_cwd)
    steps = _steps(epi)
    kinds = [s.get("kind") for s in steps]
    assert "agent.approval.request" not in kinds
    assert "agent.approval.response" not in kinds
    # Baseline step-kind sequence of the pre-fix demo (captured on clean main;
    # unchanged without the flag).
    assert kinds == [
        "session.start",
        "agent.run.start",
        "policy.check",
        "tool.call",
        "tool.response",
        "tool.call",
        "tool.response",
        "security.redaction",
        "config.note",
        "llm.request",
        "stdout.print",
        "stdout.print",
        "stdout.print",
        "llm.response",
        "agent.decision",
        "review.handoff",
        "agent.run.end",
        "environment.captured",
        "session.end",
    ], kinds
    results = _policy_results(epi)
    assert APPROVAL_RULE_ID not in results, results
