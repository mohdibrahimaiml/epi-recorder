"""The CLI must fail closed when the forensic pass cannot run.

Before this, an exception anywhere in the step audit left ``chain_ok`` and
``step_count_ok`` at their optimistic ``True`` defaults, so a malformed
``steps.jsonl`` could verify clean.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_core.container import EPIContainer
from tests.helpers.artifacts import make_decision_epi

runner = CliRunner()


@pytest.mark.experimental
def test_verify_json_fails_closed_when_forensics_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from epi_cli.main import app

    epi_path, _ = make_decision_epi(tmp_path, signed=True)

    def _boom(_path):
        raise RuntimeError("simulated parser failure")

    monkeypatch.setattr(EPIContainer, "read_steps", staticmethod(_boom))

    result = runner.invoke(app, ["verify", str(epi_path), "--offline", "--json"])
    assert result.exit_code != 0
    report = json.loads(result.stdout)
    assert report["facts"]["chain_ok"] is False
    assert report["summary"]["integrity"] == "FAILED"
