"""Tests for EPI CLI local auth storage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from epi_cli import auth_cmd


def test_save_and_load_auth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    auth_cmd.save_auth("token_abc", "usr_123", "acme.com")
    data = auth_cmd.load_auth()
    assert data["token"] == "token_abc"
    assert data["user_id"] == "usr_123"
    assert data["org"] == "acme.com"


def test_clear_auth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    auth_cmd.save_auth("token", "user", "")
    auth_cmd.clear_auth()
    assert auth_cmd.load_auth() is None


def test_load_auth_returns_none_when_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    assert auth_cmd.load_auth() is None


def test_load_auth_returns_none_for_malformed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    path = auth_cmd._auth_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not json", encoding="utf-8")
    assert auth_cmd.load_auth() is None


def test_base_portal_url_derived_from_telemetry(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_TELEMETRY_URL", "https://api.example.com/api/telemetry/events")
    assert auth_cmd._base_portal_url() == "https://api.example.com"


def test_auth_status_alias_and_whoami_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    monkeypatch.delenv("EPI_WITNESS_URL", raising=False)
    (tmp_path / "cloud.json").write_text(
        json.dumps(
            {
                "url": "https://cloud.test",
                "org_id": "o1",
                "api_key": "k",
                "org_name": "Acme AI",
                "customer": "Test Bank",
                "auto_push": True,
                "witness_url": "https://cloud.test/w/1",
                "witness_secret": "s",
            }
        ),
        encoding="utf-8",
    )
    from typer.testing import CliRunner

    for name in ("whoami", "status"):
        result = CliRunner().invoke(auth_cmd.app, [name])
        assert result.exit_code == 0, result.output
        flat = " ".join(result.output.split())
        assert "Workspace: Acme AI (o1)" in flat
        assert "Customer: Test Bank" in flat
        assert "Auto-push: on" in flat
        assert "Witness: set up" in flat
