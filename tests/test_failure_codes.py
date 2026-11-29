"""Stable machine-readable failure codes on the decision.

Scripts branch on ``decision.failure_codes``; the human ``reason`` string is
prose and may change. Codes are additive: a new one may appear, an existing
one's meaning must not change.
"""

from __future__ import annotations

import json

from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.schemas import ManifestModel
from epi_core.trust import (
    FAILURE_CODES,
    VerificationPolicy,
    apply_policy,
    create_verification_report,
)
from epi_recorder.api import record

runner = CliRunner()


def _report(*, policy=VerificationPolicy.STRICT, **facts_overrides) -> dict:
    facts = {
        "integrity_ok": True,
        "signature_valid": True,
        "signer_name": "k",
        "mismatches": {},
        "manifest": ManifestModel(spec_version="4.12.0", file_manifest={}),
        "event_audit": {
            "status": "complete",
            "scheme": "epi-operation/v1",
            "basis": "operation_identity",
            "families": {"llm": {"status": "complete", "basis": "operation_identity"}},
            "counts": {"started": 1, "completed": 1, "orphaned": 0},
        },
    }
    facts.update(facts_overrides)
    report = create_verification_report(**facts)
    report["identity"]["status"] = "KNOWN"
    return apply_policy(report, policy)


def test_pass_has_no_codes():
    assert _report()["decision"]["failure_codes"] == []


def test_integrity_failure():
    decision = _report(integrity_ok=False)["decision"]
    assert decision["status"] == "FAIL"
    assert "ARTIFACT_INTEGRITY_FAILED" in decision["failure_codes"]


def test_unsigned_artifact():
    decision = _report(
        signature_valid=None, policy=VerificationPolicy.STANDARD
    )["decision"]
    assert decision["status"] == "WARN"
    assert "UNSIGNED_ARTIFACT" in decision["failure_codes"]


def test_invalid_signature():
    decision = _report(signature_valid=False)["decision"]
    assert "SIGNATURE_INVALID" in decision["failure_codes"]


def test_identity_unknown_is_reported():
    report = create_verification_report(
        integrity_ok=True,
        signature_valid=True,
        signer_name=None,
        mismatches={},
        manifest=ManifestModel(spec_version="4.12.0", file_manifest={}),
    )
    report["identity"]["status"] = "UNKNOWN"
    decision = apply_policy(report, VerificationPolicy.STANDARD)["decision"]
    assert decision["status"] == "WARN"
    assert "IDENTITY_NOT_TRUSTED" in decision["failure_codes"]


def test_chain_absent():
    decision = _report(chain_present=False)["decision"]
    assert decision["status"] == "FAIL"
    assert "CHAIN_ABSENT" in decision["failure_codes"]


def test_evidence_incomplete_from_audit():
    decision = _report(
        completeness_ok=False,
        event_audit={
            "status": "incomplete",
            "scheme": "epi-operation/v1",
            "basis": "operation_identity",
            "families": {"llm": {"status": "incomplete", "basis": "operation_identity"}},
            "counts": {"started": 1, "completed": 0, "orphaned": 0},
            "missing_terminals": [{"family": "llm", "kind": "llm.request", "index": 0}],
        },
    )["decision"]
    assert "EVIDENCE_INCOMPLETE" in decision["failure_codes"]


def test_legacy_audit_is_not_evaluated():
    decision = _report(
        event_audit={
            "status": "consistent_scope_unknown",
            "scheme": None,
            "basis": "name_based",
            "families": {"llm": {"status": "consistent_scope_unknown", "basis": "name_based"}},
            "counts": {"started": 1, "completed": 1, "orphaned": 0},
        },
    )["decision"]
    assert decision["status"] == "WARN"
    assert "EVIDENCE_NOT_EVALUATED" in decision["failure_codes"]


def test_scope_unknown_after_the_gate():
    decision = _report(
        capture_scope={
            "status": "unknown",
            "declared": [],
            "enforced": True,
            "verdict": "unknown",
        },
    )["decision"]
    assert decision["status"] == "WARN"
    assert "EVIDENCE_SCOPE_UNKNOWN" in decision["failure_codes"]


def test_declaration_unmet():
    decision = _report(
        capture_scope={
            "status": "declared",
            "declared": ["langchain.tools"],
            "enforced": True,
            "verdict": "declaration_unmet",
            "declared_not_observed": ["langchain.tools"],
            "declared_not_activated": [],
        },
    )["decision"]
    assert "EVIDENCE_DECLARATION_UNMET" in decision["failure_codes"]


def test_declaration_not_instrumented():
    decision = _report(
        capture_scope={
            "status": "declared",
            "declared": ["integration.langgraph"],
            "enforced": True,
            "verdict": "declaration_not_instrumented",
            "declared_not_observed": ["integration.langgraph"],
            "declared_not_activated": ["integration.langgraph"],
        },
    )["decision"]
    assert "INSTRUMENTATION_NOT_ACTIVATED" in decision["failure_codes"]


def test_witness_codes():
    """Witness status is applied after policy; codes must be recomputed then."""
    from epi_core.trust import stamp_failure_codes

    report = create_verification_report(
        integrity_ok=True,
        signature_valid=True,
        signer_name="k",
        mismatches={},
        manifest=ManifestModel(spec_version="4.12.0", file_manifest={}),
    )
    report["identity"]["status"] = "KNOWN"
    report = apply_policy(report, VerificationPolicy.STANDARD)
    # verify_command's witness escalation, then the final stamp.
    report["witness"] = {"status": "NOT IN WITNESS LOG"}
    report["decision"]["status"] = "WARN"
    stamp_failure_codes(report)
    assert "WITNESS_NOT_IN_LOG" in report["decision"]["failure_codes"]


def test_unknown_reason_still_carries_a_code():
    """A WARN with no matching fact must not look like a pass."""
    report = create_verification_report(
        integrity_ok=True,
        signature_valid=True,
        signer_name="local",
        mismatches={},
        manifest=ManifestModel(spec_version="4.12.0", file_manifest={}),
    )
    report["identity"]["status"] = "LOCAL"
    decision = apply_policy(report, VerificationPolicy.STANDARD)["decision"]
    assert decision["status"] == "WARN"
    assert decision["failure_codes"] == ["VERIFICATION_NOT_CLEAN"]


def test_codes_are_sorted_and_known():
    decision = _report(
        integrity_ok=False,
        chain_present=False,
        completeness_ok=False,
    )["decision"]
    codes = decision["failure_codes"]
    assert codes == sorted(codes)
    assert set(codes) <= set(FAILURE_CODES) | {"VERIFICATION_NOT_CLEAN"}


# ---------------------------------------------------------------- end to end


def test_verify_json_always_carries_failure_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    path = tmp_path / "run.epi"
    with record(str(path), goal="codes", auto_sign=True) as epi:
        epi.log_step("tool.call", {"tool": "x", "call_id": "c"})
        epi.log_step("tool.response", {"tool": "x", "call_id": "c"})

    result = runner.invoke(app, ["verify", str(path), "--offline", "--json"])
    decision = json.loads(result.stdout)["decision"]
    assert isinstance(decision["failure_codes"], list)
    assert decision["failure_codes"] == sorted(decision["failure_codes"])


def test_unreadable_artifact_has_a_code(tmp_path):
    bad = tmp_path / "not-an-epi.epi"
    bad.write_bytes(b"not a zip and not an envelope")
    result = runner.invoke(app, ["verify", str(bad), "--json"])
    payload = json.loads(result.stdout)
    assert payload["decision"]["status"] == "FAIL"
    assert payload["decision"]["failure_codes"]
