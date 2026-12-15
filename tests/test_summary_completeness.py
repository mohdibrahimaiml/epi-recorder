"""QA-003: summary.integrity is about bytes; completeness is separate.

Files whose record has gaps (e.g. an approval request with no response)
are intact but incomplete. ``summary.integrity`` must not say FAILED for
them, and ``summary.completeness`` says GAPS with the issues listed.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as main_app

runner = CliRunner()
REPO = Path(__file__).resolve().parents[1]

GAP_FILES = [
    REPO / "challenge" / "challenge-original.epi",
    REPO / "website" / "assets" / "demo" / "decision-example.epi",
    REPO / "website" / "assets" / "demo" / "decision-example-approved.epi",
    REPO / "website" / "assets" / "demo" / "decision-example-escalated.epi",
    REPO / "website" / "assets" / "demo" / "naic-claim-override.epi",
]


def _verify_json(path: Path):
    result = runner.invoke(main_app, ["verify", str(path), "--json"])
    text = result.output or ""
    return result, json.loads(text[text.find("{") : text.rfind("}") + 1])


@pytest.mark.parametrize("path", GAP_FILES, ids=[p.name for p in GAP_FILES])
def test_gap_files_are_valid_but_incomplete(path):
    assert path.exists(), path
    result, report = _verify_json(path)
    assert result.exit_code == 0, result.output
    assert report["facts"]["integrity_ok"] is True
    assert report["summary"]["integrity"] == "VALID"
    assert report["summary"]["completeness"] == "GAPS"
    assert report["summary"]["completeness_issues"], report["summary"]
    # Decision unchanged from before the fix (WARN under standard).
    assert report["decision"]["status"] == "WARN"


def test_complete_sample_is_valid_and_complete():
    path = REPO / "docs" / "assets" / "sample-hello.epi"
    _result, report = _verify_json(path)
    assert report["summary"]["integrity"] == "VALID"
    assert report["summary"]["completeness"] == "COMPLETE"
    assert report["summary"]["completeness_issues"] == []


def test_tampered_gap_file_still_fails_integrity(tmp_path):
    src = GAP_FILES[1]
    with zipfile.ZipFile(src) as zf:
        members = [(i, zf.read(i.filename)) for i in zf.infolist()]
    out = tmp_path / "tampered.epi"
    with zipfile.ZipFile(out, "w") as zf:
        for info, data in members:
            if info.filename == "steps.jsonl":
                data = (
                    data.replace(b"denial", b"deniaX", 1)
                    if b"denial" in data
                    else data[:-2] + b"X\n"
                )
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zf.writestr(zi, data)
    result, report = _verify_json(out)
    assert result.exit_code == 1, result.output
    assert report["summary"]["integrity"] == "FAILED"
