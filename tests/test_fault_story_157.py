"""Issue #157: one story for a low-severity finding on every surface.

A low/info finding (for example P11b, an orphaned tool call) is a *note*, not a
fault. The seal summary, analysis.json, `epi analyze`, `epi review` and the case
store must all say so; none of them may say FAULT DETECTED or ask for a review.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_core.fault_analyzer import analysis_has_fault, flag_is_fault


def _seal_p11b(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    from epi_recorder import record

    out = tmp_path / "p11b.epi"
    with record(str(out), goal="p11b note") as s:
        s.log("tool.call", tool="lookup", id="A-1")
        s.log("tool.response", ok=True, balance=250)  # no tool= -> P11b
        s.log("decision", action="approve", reason="within limit")
    if not out.exists():
        found = list(tmp_path.rglob("p11b*.epi"))
        assert found, "sealed file not found"
        out = found[0]
    return out


def _analysis(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        return json.loads(z.read("analysis.json"))


@pytest.mark.parametrize(
    ("severity", "expected"),
    [("info", False), ("low", False), ("LOW", False), ("medium", True), ("high", True), ("critical", True)],
)
def test_one_rule_for_what_counts_as_a_fault(severity, expected):
    assert flag_is_fault({"severity": severity}) is expected
    assert analysis_has_fault({"primary_fault": {"severity": severity}}) is expected


def test_explicit_fault_detected_true_still_wins():
    assert analysis_has_fault({"fault_detected": True, "primary_fault": {"severity": "low"}}) is True
    assert analysis_has_fault({}) is False
    assert analysis_has_fault(None) is False


def test_sealed_analysis_reads_as_a_note_not_a_fault(tmp_path, monkeypatch):
    a = _analysis(_seal_p11b(tmp_path, monkeypatch))
    assert a["primary_fault"]["rule_id"] == "P11b"
    assert a["primary_fault"]["severity"] == "low"
    assert a["fault_detected"] is False
    assert "No fault" in a["verdict_short"]
    assert a["summary"]["headline"].startswith("No fault detected. Note: P11b")
    assert "WARNING" not in a.get("verdict", "")


def test_analyze_and_review_agree(tmp_path, monkeypatch):
    path = _seal_p11b(tmp_path, monkeypatch)
    from epi_cli.main import app

    runner = CliRunner()
    analyzed = runner.invoke(app, ["analyze", str(path)])
    assert analyzed.exit_code == 0, analyzed.output
    assert "FAULT DETECTED" not in analyzed.output
    assert "not a fault" in analyzed.output

    reviewed = runner.invoke(app, ["review", str(path)], input="tester\n")
    assert reviewed.exit_code == 0, reviewed.output
    assert "fault(s) to review" not in reviewed.output
    assert "Nothing to review" in reviewed.output


def test_case_store_does_not_rank_a_note_as_high_risk():
    from epi_core import case_store

    src = Path(case_store.__file__).read_text(encoding="utf-8")
    assert "analysis_has_fault(analysis)" in src


def test_review_trust_label_says_signed_when_the_signature_is_valid(capsys):
    from epi_cli import review

    review._print_review_trust_summary(
        {"trust_level": "MEDIUM", "signature_valid": True, "trust_message": "Seal OK; signer not pinned"}
    )
    out = capsys.readouterr().out
    assert "Signed, signer not pinned" in out
    assert "there is no signature" not in out

    review._print_review_trust_summary(
        {"trust_level": "MEDIUM", "signature_valid": None, "trust_message": "No signature"}
    )
    assert "Unsigned" in capsys.readouterr().out
