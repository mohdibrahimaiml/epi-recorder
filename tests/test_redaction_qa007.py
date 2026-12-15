"""QA-007: hyphenated sk- keys, field-name secrets, manifest metadata."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from epi_core.redactor import Redactor
from epi_recorder.api import record


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))
    monkeypatch.setenv("EPI_REDACTION_SECRET", "test-secret-for-qa007")


def _redactor() -> Redactor:
    return Redactor(enabled=True)


@pytest.mark.parametrize(
    "secret",
    [
        "sk-" + "live-0123456789abcdefghijklmnop",
        "sk-" + "test-0123456789abcdefghijklmnop",
        "sk" + "_live_0123456789abcdefghijklmnop",
        "sk-" + "proj-0123456789abcdefghijklmnop",
    ],
)
def test_hyphenated_sk_keys_redacted_in_text(secret):
    out, count = _redactor().redact(f"the key is {secret} ok")
    assert secret not in out
    assert count >= 1


def test_hyphenated_sk_key_redacted_nested():
    suffix = "0123456789abcdefghijklmnop"
    data = {
        "outer": [{"inner": "sk-" + "live-" + suffix}],
        "list": ["sk-" + "test-" + suffix],
    }
    out, count = _redactor().redact(data)
    assert "sk-live-" not in str(out)
    assert "sk-test-" not in str(out)
    assert count >= 2


@pytest.mark.parametrize(
    "key",
    [
        "api_key",
        "ApiKey",
        "API-KEY",
        "x-api-key",
        "secret",
        "client_secret",
        "secret_key",
        "access_token",
        "refresh_token",
        "id_token",
        "auth_token",
        "token",
        "password",
        "passwd",
        "pwd",
        "passphrase",
        "private_key",
        "Authorization",
        "Proxy-Authorization",
        "cookie",
        "set-cookie",
        "session_id",
        "sessionId",
        "credentials",
    ],
)
def test_field_name_secrets_redacted(key):
    out, count = _redactor().redact({key: "hunter2hunter2-value"})
    assert out[key] != "hunter2hunter2-value"
    assert "hunter2hunter2" not in str(out)
    assert count >= 1


def test_password_field_without_known_prefix():
    out, _count = _redactor().redact({"password": "correct horse battery staple"})
    assert "correct horse" not in str(out)


@pytest.mark.parametrize(
    "key,value",
    [
        ("max_tokens", 4096),
        ("token_count", 12),
        ("prompt_tokens", 99),
        ("tokens_used", 1234),
        ("password_policy", "must-be-12-chars"),
        ("secret_santa_count", 3),
    ],
)
def test_non_secret_fields_kept(key, value):
    out, count = _redactor().redact({key: value})
    assert out[key] == value
    assert count == 0


def test_header_pair_redacted():
    data = {"headers": [["Authorization", "Bearer abcdefghijklmnopqrst"], ["X-Ok", "yes"]]}
    out, count = _redactor().redact(data)
    assert "abcdefghijklmnopqrst" not in str(out)
    assert out["headers"][1][1] == "yes"
    assert count >= 1


def test_redaction_disabled_keeps_values():
    secret = "sk-" + "live-0123456789abcdefghijklmnop"
    out, count = Redactor(enabled=False).redact({"password": "hunter2-value", "api_key": secret})
    assert out["password"] == "hunter2-value"
    assert out["api_key"] == secret
    assert count == 0


def _sealed_bytes(epi_file: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(epi_file) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def test_goal_and_manifest_metadata_redacted(tmp_path):
    secret = "sk-" + "live-0123456789abcdefghijklmnop"
    epi_file = tmp_path / "run.epi"
    with record(
        str(epi_file),
        goal=f"deploy with token {secret}",
        workflow_name="qa007",
        tags=[f"tag-{secret}"],
        metrics={"accuracy": 0.9, "note": secret},
    ) as epi:
        agent = epi.agent_run("a")
        agent.tool_call("deploy", {"api_key": secret, "password": "correct horse battery"})
        agent.tool_result("deploy", {"ok": True})
        agent.decision("done")

    members = _sealed_bytes(epi_file)
    for name, blob in members.items():
        assert secret.encode() not in blob, name
        assert b"correct horse" not in blob, name


def test_declared_secret_in_goal_redacted(tmp_path):
    declared = "CUSTOMSECRETVALUE12345"
    epi_file = tmp_path / "run2.epi"
    with record(str(epi_file), goal=f"goal {declared}", redact_secrets=[declared]) as epi:
        agent = epi.agent_run("a")
        agent.decision("done")
    members = _sealed_bytes(epi_file)
    for name, blob in members.items():
        assert declared.encode() not in blob, name


def test_redact_false_keeps_goal_secret(tmp_path):
    secret = "sk-" + "live-0123456789abcdefghijklmnop"
    epi_file = tmp_path / "run3.epi"
    with record(str(epi_file), goal=f"goal {secret}", redact=False) as epi:
        agent = epi.agent_run("a")
        agent.decision("done")
    members = _sealed_bytes(epi_file)
    assert secret.encode() in members["manifest.json"]
