"""Regression tests for the GitHub Action verifier.

The Action used to read ``manifest["file_hashes"]`` (a field that does not
exist) and skip every chain/step-count/hash check, so a tampered
``steps.jsonl`` reported "✅ VERIFIED". These tests pin the Action to the same
verdict as ``epi verify``.
"""

from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from tests.helpers.repo_paths import require_repo_file

ACTION_SCRIPT = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "actions"
    / "verify-epi"
    / "verify.py"
)


def _load_action_module():
    spec = importlib.util.spec_from_file_location("epi_action_verify", ACTION_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _signed_sample() -> Path:
    return require_repo_file("verify_portal", "static", "assets", "sample.epi")


def _rewrite_zip(source: Path, dest: Path, transform) -> None:
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            data = transform(item.filename, data)
            zout.writestr(item, data)


@pytest.mark.experimental
def test_clean_artifact_passes_action(tmp_path: Path) -> None:
    action = _load_action_module()
    result = action.verify_single(_signed_sample())
    assert result["tampered"] is False
    assert result["integrity_ok"] is True
    assert result["chain_ok"] is True
    assert result["signature_valid"] is True


@pytest.mark.experimental
def test_tampered_steps_fail_action(tmp_path: Path) -> None:
    """The exact bypass: change a step, keep the signature valid, Action says OK."""
    dest = tmp_path / "tampered.epi"

    def transform(name: str, data: bytes) -> bytes:
        if name != "steps.jsonl":
            return data
        lines = data.decode("utf-8").splitlines()
        step = json.loads(lines[0])
        step.setdefault("content", {})["INJECTED_BY_ATTACKER"] = True
        lines[0] = json.dumps(step)
        return ("\n".join(lines) + "\n").encode("utf-8")

    _rewrite_zip(_signed_sample(), dest, transform)

    action = _load_action_module()
    result = action.verify_single(dest)
    assert result["tampered"] is True
    assert result["integrity_ok"] is False


@pytest.mark.experimental
def test_repacked_zip_without_mimetype_rejected(tmp_path: Path) -> None:
    """A plain re-zip is not a sealed .epi container, even if contents match."""
    dest = tmp_path / "repacked.epi"
    with zipfile.ZipFile(_signed_sample()) as zin, zipfile.ZipFile(
        dest, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            if item.filename == "manifest.json":
                continue
            zout.writestr(item, zin.read(item.filename))
    action = _load_action_module()
    result = action.verify_single(dest)
    assert result["tampered"] is True
    assert "manifest" in (result["error"] or "").lower()
