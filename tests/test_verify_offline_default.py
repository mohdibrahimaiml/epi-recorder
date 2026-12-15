"""QA-011: `epi verify` makes no network requests by default.

Network use (DID:WEB resolution, trust-registry fetch) requires --online
(or EPI_VERIFY_ONLINE=1). --offline remains accepted as the default.
A synced local registry copy is honoured offline with its date shown.
"""

from __future__ import annotations

import json
import socket
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from epi_cli.main import app as cli_app
from tests.test_seal_witness import _hermetic

runner = CliRunner()


@pytest.fixture()
def no_network(monkeypatch):
    attempts: list[str] = []

    def guarded_connect(self, address):
        attempts.append(f"connect {address}")
        raise AssertionError(f"verify attempted socket connect to {address}")

    def guarded_create(address, *args, **kwargs):
        attempts.append(f"create_connection {address}")
        raise AssertionError(f"verify attempted create_connection to {address}")

    def guarded_urlopen(url, *args, **kwargs):
        attempts.append(f"urlopen {url}")
        raise AssertionError(f"verify attempted urlopen({url!r})")

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "create_connection", guarded_create)
    monkeypatch.setattr(urllib.request, "urlopen", guarded_urlopen)
    return attempts


def _seal(monkeypatch, tmp_path: Path, **kw) -> Path:
    from epi_recorder import record

    out = tmp_path / "run.epi"
    with record(str(out), **kw) as epi:
        epi.log_step("agent.decision", {"content": "hello", "decision": "approve"})
    return out


def _sealing_key(out: Path) -> str:
    from epi_core.container import EPIContainer

    return EPIContainer.read_manifest(out).public_key


def _as_auditor(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "auditor-home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "auditor-home" / "keys"))


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


def _fake_registry(monkeypatch, payload, calls: list):
    import requests

    def _get(url, timeout=5):
        calls.append(url)
        return _FakeResponse(payload)

    monkeypatch.setattr(requests, "get", _get)


def _verify_json(*args):
    result = runner.invoke(cli_app, ["verify", *args, "--json"])
    return result, json.loads(result.output)


def test_default_verify_makes_no_network_calls(monkeypatch, tmp_path, no_network):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path)
    _as_auditor(monkeypatch, tmp_path)
    result, report = _verify_json(str(out))
    assert result.exit_code == 0, result.output
    assert report["decision"]["status"] == "WARN"
    assert report["identity"]["status"] == "UNKNOWN"
    assert no_network == []


def test_registry_not_fetched_without_online(monkeypatch, tmp_path, no_network):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path)
    key = _sealing_key(out)
    _as_auditor(monkeypatch, tmp_path)
    calls: list = []
    _fake_registry(monkeypatch, {"trusted_keys": {key: "Mallory"}, "revoked_keys": []}, calls)

    result, report = _verify_json(str(out))
    assert result.exit_code == 0, result.output
    assert calls == []
    assert "LISTED" not in report["identity"]["detail"]
    assert no_network == []


def test_online_fetches_registry(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path)
    key = _sealing_key(out)
    _as_auditor(monkeypatch, tmp_path)
    calls: list = []
    _fake_registry(monkeypatch, {"trusted_keys": {key: "Mallory"}, "revoked_keys": []}, calls)

    result, report = _verify_json(str(out), "--online")
    assert result.exit_code == 0, result.output
    assert calls, "expected a registry fetch with --online"
    assert "LISTED" in report["identity"]["detail"]
    assert report["decision"]["status"] == "WARN"


def test_env_var_enables_online(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path)
    key = _sealing_key(out)
    _as_auditor(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_VERIFY_ONLINE", "1")
    calls: list = []
    _fake_registry(monkeypatch, {"trusted_keys": {key: "Mallory"}, "revoked_keys": []}, calls)

    result, report = _verify_json(str(out))
    assert result.exit_code == 0, result.output
    assert calls
    assert "LISTED" in report["identity"]["detail"]


def test_offline_flag_still_works(monkeypatch, tmp_path, no_network):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path)
    _as_auditor(monkeypatch, tmp_path)
    result, report = _verify_json(str(out), "--offline")
    assert result.exit_code == 0, result.output
    assert no_network == []


def test_strict_never_fetches_even_with_online(monkeypatch, tmp_path, no_network):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path)
    _as_auditor(monkeypatch, tmp_path)
    calls: list = []
    _fake_registry(monkeypatch, {"trusted_keys": {}, "revoked_keys": []}, calls)
    result, report = _verify_json(str(out), "--online", "--policy", "strict")
    assert result.exit_code == 1, result.output
    assert calls == []
    assert no_network == []


def _did_doc(key_hex: str) -> dict:
    return {
        "id": "did:web:example.com",
        "verificationMethod": [
            {
                "id": "did:web:example.com#key1",
                "type": "Ed25519VerificationKey2020",
                "publicKeyHex": key_hex,
            }
        ],
    }


def test_did_not_resolved_by_default(monkeypatch, tmp_path, no_network):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path, did="did:web:example.com")
    key = _sealing_key(out)
    _as_auditor(monkeypatch, tmp_path)
    calls: list = []

    def fake_resolve(did, **kwargs):
        calls.append(did)
        return _did_doc(key)

    with patch("epi_core.did_web.resolve_did_web", side_effect=fake_resolve):
        result, report = _verify_json(str(out))
    assert result.exit_code == 0, result.output
    assert calls == []
    assert "not resolved offline" in report["identity"]["detail"]
    assert "--online" in report["identity"]["detail"]
    assert report["decision"]["status"] == "WARN"
    assert no_network == []


def test_did_resolved_with_online(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(tmp_path / "trusted"))
    (tmp_path / "trusted").mkdir()
    out = _seal(monkeypatch, tmp_path, did="did:web:example.com")
    key = _sealing_key(out)
    _as_auditor(monkeypatch, tmp_path)
    calls: list = []

    def fake_resolve(did, **kwargs):
        calls.append(did)
        return _did_doc(key)

    with patch("epi_core.did_web.resolve_did_web", side_effect=fake_resolve):
        result, report = _verify_json(str(out), "--online")
    assert result.exit_code == 0, result.output
    assert calls == ["did:web:example.com"]
    assert report["identity"]["status"] == "KNOWN"
    assert report["identity"]["pin_source"] == "did_web"


def test_synced_registry_used_offline_with_date(monkeypatch, tmp_path, no_network):
    _hermetic(monkeypatch, tmp_path)
    trust_dir = tmp_path / "trusted"
    trust_dir.mkdir()
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trust_dir))
    out = _seal(monkeypatch, tmp_path)
    key = _sealing_key(out)
    _as_auditor(monkeypatch, tmp_path)
    # EPI_TRUSTED_KEYS_DIR still points at the auditor-visible trust dir.
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trust_dir))

    from epi_core.trust import sync_trust_registry

    registry_payload = {"trusted_keys": {key: "Mallory"}, "revoked_keys": []}

    class _Resp:
        status = 200

        def read(self):
            return json.dumps(registry_payload).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    with patch("urllib.request.urlopen", return_value=_Resp()):
        sync_trust_registry(trust_dir)

    result, report = _verify_json(str(out))
    assert result.exit_code == 0, result.output
    assert "LISTED" in report["identity"]["detail"]
    assert "registry copy from" in report["identity"]["detail"]
    assert no_network == []


def test_keys_registry_sync_command(monkeypatch, tmp_path):
    _hermetic(monkeypatch, tmp_path)
    trust_dir = tmp_path / "trusted"
    trust_dir.mkdir()
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trust_dir))

    class _Resp:
        status = 200

        def read(self):
            return json.dumps({"trusted_keys": {}, "revoked_keys": []}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    with patch("urllib.request.urlopen", return_value=_Resp()):
        result = runner.invoke(cli_app, ["keys", "registry", "sync"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "trusted_registry.json").exists()
