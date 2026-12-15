"""QA-008: `epi analyze` must not present tampered content as a clean
analysis, and must be usable as a CI gate with --fail-on-fault.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as main_app
from epi_recorder.api import record

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))


def _seal(tmp_path: Path, name: str, *, faulty: bool) -> Path:
    epi_file = tmp_path / name
    with record(str(epi_file), goal="analyze gate") as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"id": "A-1"})
        agent.tool_result("lookup", {"ok": True})
        if faulty:
            agent.tool_call("charge", {"amount": 900})
            agent.tool_result("charge", {"ok": False, "error": "card declined"})
            agent.decision("proceeded anyway")
        else:
            agent.decision("done")
    return epi_file


def _tamper(src: Path, dst: Path) -> Path:
    with zipfile.ZipFile(src) as zf:
        members = [
            (i.filename, i.compress_type, i.external_attr, i.date_time, zf.read(i.filename))
            for i in zf.infolist()
        ]
    with zipfile.ZipFile(dst, "w") as zf:
        for name, ct, ea, dt, data in members:
            if name == "steps.jsonl":
                data = data.replace(b"lookup", b"lookuX", 1)
            zi = zipfile.ZipInfo(name, date_time=dt)
            zi.compress_type = ct
            zi.external_attr = ea
            zf.writestr(zi, data)
    return dst


def test_analyze_tampered_exits_1_without_analysis(tmp_path):
    clean = _seal(tmp_path, "clean.epi", faulty=False)
    tampered = _tamper(clean, tmp_path / "tampered.epi")
    result = runner.invoke(main_app, ["analyze", str(tampered)])
    assert result.exit_code == 1, result.output
    assert "changed after sealing" in result.output.lower()
    assert "No anomalies detected" not in result.output
    assert "FAULT DETECTED" not in result.output


def test_analyze_allow_tampered_warns_twice_and_exits_1(tmp_path):
    clean = _seal(tmp_path, "clean.epi", faulty=False)
    tampered = _tamper(clean, tmp_path / "tampered.epi")
    result = runner.invoke(main_app, ["analyze", str(tampered), "--allow-tampered"])
    assert result.exit_code == 1, result.output
    assert result.output.lower().count("changed after sealing") >= 2
    # Analysis body is shown under --allow-tampered.
    assert "Verdict:" in result.output


def test_analyze_fail_on_fault_exits_2(tmp_path):
    faulty = _seal(tmp_path, "faulty.epi", faulty=True)
    plain = runner.invoke(main_app, ["analyze", str(faulty)])
    assert plain.exit_code == 0, plain.output
    gated = runner.invoke(main_app, ["analyze", str(faulty), "--fail-on-fault"])
    assert gated.exit_code == 2, gated.output


def test_analyze_clean_exits_0(tmp_path):
    clean = _seal(tmp_path, "clean.epi", faulty=False)
    for extra in ([], ["--fail-on-fault"]):
        result = runner.invoke(main_app, ["analyze", str(clean), *extra])
        assert result.exit_code == 0, result.output


def test_analyze_json_includes_integrity_ok(tmp_path):
    clean = _seal(tmp_path, "clean.epi", faulty=False)
    ok = runner.invoke(main_app, ["analyze", str(clean), "--json"])
    assert ok.exit_code == 0, ok.output
    report = json.loads(ok.output)
    assert report["integrity_ok"] is True

    tampered = _tamper(clean, tmp_path / "tampered.epi")
    bad = runner.invoke(main_app, ["analyze", str(tampered), "--json"])
    assert bad.exit_code == 1, bad.output
    report = json.loads(bad.output)
    assert report["integrity_ok"] is False
