"""Integration tests for the Python API (`epi_recorder.api.record`).

These used to be a script with module-level code: pytest collected it
(because the name matches `test_*.py`), so every xdist worker ran four
`record(...)` blocks at import time, writing fixed file names into the
shared current working directory — racing each other and polluting the
repo root. They are real tests now: each scenario writes under `tmp_path`
and asserts what the script only printed (file exists, `epi verify`
integrity OK, expected step kinds). The manual script lives on, guarded,
at `scripts/api_integration_smoke.py`.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app
from epi_recorder.api import record

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))


def _steps(epi_path: Path) -> list[dict]:
    with zipfile.ZipFile(epi_path) as zf:
        raw = zf.read("steps.jsonl").decode("utf-8")
    return [json.loads(line) for line in raw.split("\n") if line.strip()]


def _assert_verifies(epi_path: Path) -> None:
    assert epi_path.exists(), f"recording did not create {epi_path}"
    result = runner.invoke(cli_app, ["verify", str(epi_path), "--json"])
    text = result.output or ""
    report = json.loads(text[text.find("{") : text.rfind("}") + 1])
    assert result.exit_code == 0, result.output
    assert report["facts"]["integrity_ok"] is True, report["facts"]


def test_basic_recording(tmp_path: Path):
    epi_path = tmp_path / "epi-recordings" / "test_integration_basic.epi"
    with record(str(epi_path), workflow_name="Integration Test"):
        result = 42 * 2
        assert result == 84

    _assert_verifies(epi_path)
    kinds = [s.get("kind") for s in _steps(epi_path)]
    assert kinds == ["session.start", "environment.captured", "session.end"]


def test_manual_logging(tmp_path: Path):
    epi_path = tmp_path / "epi-recordings" / "test_integration_manual.epi"
    with record(str(epi_path), workflow_name="Manual Log Test") as epi:
        epi.log_step("data.load", {"rows": 1000, "columns": 10})
        epi.log_step("processing.complete", {"status": "success", "duration": 1.5})

    _assert_verifies(epi_path)
    kinds = [s.get("kind") for s in _steps(epi_path)]
    assert kinds == [
        "session.start",
        "data.load",
        "processing.complete",
        "environment.captured",
        "session.end",
    ]
    load = next(s for s in _steps(epi_path) if s.get("kind") == "data.load")
    assert load["content"]["rows"] == 1000


def test_artifact_capture(tmp_path: Path):
    epi_path = tmp_path / "epi-recordings" / "test_integration_artifact.epi"
    test_file = tmp_path / "test_artifact.txt"
    test_file.write_text("This is a test artifact", encoding="utf-8")

    with record(str(epi_path), workflow_name="Artifact Test") as epi:
        epi.log_artifact(test_file)

    _assert_verifies(epi_path)
    kinds = [s.get("kind") for s in _steps(epi_path)]
    assert "artifact.captured" in kinds
    with zipfile.ZipFile(epi_path) as zf:
        assert "artifacts/test_artifact.txt" in zf.namelist()
        captured = zf.read("artifacts/test_artifact.txt").decode("utf-8")
    assert captured == "This is a test artifact"


def test_error_handling_records_the_error(tmp_path: Path):
    epi_path = tmp_path / "epi-recordings" / "test_integration_error.epi"
    with pytest.raises(ValueError, match="Test error"):
        with record(str(epi_path), workflow_name="Error Test") as epi:
            epi.log_step("before.error", {"status": "ok"})
            raise ValueError("Test error")

    _assert_verifies(epi_path)
    kinds = [s.get("kind") for s in _steps(epi_path)]
    assert "before.error" in kinds
    assert "session.error" in kinds
