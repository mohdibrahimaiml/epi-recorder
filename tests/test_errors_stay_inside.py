"""The reasons of a failed check are sentences we wrote.

Servers show them to people who sent them a file. The text of an unexpected error can name folders
of the computer that ran the check, so it stays in that computer's log.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from epi_core import did_web
from epi_core.container import EPIContainer
from epi_core.trust import TrustRegistry

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "website" / "t" / "acme-demo" / "denial.epi"
INSIDE = "/srv/inside/of/the/server"


@pytest.mark.parametrize("step", ["the header", "the page"])
def test_an_unexpected_error_fails_the_check_and_keeps_its_text(monkeypatch, step):
    manifest, broke = EPIContainer.read_manifest(SAMPLE), PermissionError(13, "Permission denied", INSIDE)
    monkeypatch.setattr(EPIContainer, "read_manifest", staticmethod(lambda *_: manifest))

    def broken(*args, **kwargs):
        monkeypatch.undo()  # only this one step fails
        raise broke

    name = "detect_container_format" if step == "the header" else "verify_polyglot_viewer"
    monkeypatch.setattr(EPIContainer, name, staticmethod(broken))
    if step == "the header":
        monkeypatch.setattr(EPIContainer, "_unsigned_manifest_entries", staticmethod(lambda *_: {}))
    ok, reasons = EPIContainer.verify_integrity(SAMPLE)
    assert not ok
    assert "PermissionError" in str(reasons) and INSIDE not in str(reasons)


def test_our_own_reason_is_told(tmp_path):
    longer = tmp_path / "longer.epi"
    longer.write_bytes(SAMPLE.read_bytes() + b"<p>Approved</p>")
    ok, reasons = EPIContainer.verify_integrity(longer)
    assert not ok
    assert "could not be read" not in reasons["__container__"] and " " in reasons["__container__"]


@pytest.mark.parametrize(("error", "told"), [
    (did_web.DidResolutionError("no such domain"), "DID resolution failed: no such domain"),
    (did_web.KeyNotFoundError("three keys, none of them fits"), "three keys, none of them fits"),
    (RuntimeError(INSIDE), "DID verification error: RuntimeError"),
])
def test_the_check_of_a_web_identity(monkeypatch, tmp_path, error, told):
    def broken(*args, **kwargs):
        raise error

    monkeypatch.setattr(did_web, "resolve_did_web", broken)
    trusted, _, detail = TrustRegistry(trusted_keys_dir=tmp_path, online=True)._verify_did_web("did:web:example.org", "00" * 32)
    assert not trusted and told in detail and INSIDE not in detail


def test_the_server_says_what_to_do_and_logs_the_error(monkeypatch, caplog):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from verify_portal import main

    def broken(*args, **kwargs):
        raise RuntimeError(INSIDE)

    monkeypatch.setattr(main, "_run_verification", broken)
    with caplog.at_level(logging.ERROR):
        answer = TestClient(main.app).post("/api/verify", files={"file": ("a.epi", SAMPLE.read_bytes())})
    assert answer.status_code == 500 and INSIDE not in answer.text and "epi verify" in answer.json()["detail"]
    assert INSIDE in caplog.text
