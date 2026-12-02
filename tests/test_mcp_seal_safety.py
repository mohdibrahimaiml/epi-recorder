"""The MCP seal tool must not destroy files or persist secrets.

Two things the review demonstrated on the local server, which takes a caller
chosen ``output_path``:

  - it wrote over an existing file (``precious.txt``) instead of adding a
    numbered copy the way the CLI does, so a prompt-injected client could
    overwrite anything the server process could reach;
  - it stored card numbers and API keys from chat text unredacted, and a sealed
    file can never be edited afterwards.

Both are fixed in ``epi_mcp.records.seal_record``; these tests drive that entry
point directly, which is what the tool calls.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from epi_mcp.records import seal_record

CARD = "4111 1111 1111 1111"
API_KEY = "sk-abcdef0123456789abcdef0123456789"


@pytest.fixture()
def sealed_key(tmp_path, monkeypatch):
    """Isolate the server key store so the test never touches a real one."""
    from epi_core.keys import KeyManager

    mgr = KeyManager(keys_dir=tmp_path / "keys")
    mgr.generate_keypair("mcp-test")
    monkeypatch.setattr("epi_mcp.records._key_manager", lambda: mgr)
    return "mcp-test"


def _events():
    return [
        {"kind": "message.user", "content": {"text": "my card is " + CARD}},
        {"kind": "tool.call", "content": {"tool": "charge", "key": API_KEY}},
    ]


def test_seal_never_overwrites_an_existing_file(tmp_path: Path, sealed_key):
    target = tmp_path / "precious.txt"
    target.write_text("do not lose me", encoding="utf-8")

    result = seal_record(_events(), output_path=target, key_name=sealed_key)

    assert target.read_text(encoding="utf-8") == "do not lose me"
    # A non-.epi target is never the artifact: the seal lands beside it.
    assert Path(result["epi_path"]).name == "precious.epi"
    assert Path(result["epi_path"]).is_file()


def test_second_seal_gets_the_next_number(tmp_path: Path, sealed_key):
    target = tmp_path / "claim.epi"

    first = seal_record(_events(), output_path=target, key_name=sealed_key)
    second = seal_record(_events(), output_path=target, key_name=sealed_key)

    assert Path(first["epi_path"]).name == "claim.epi"
    assert Path(second["epi_path"]).name == "claim-2.epi"


def test_secrets_are_redacted_before_they_are_sealed(tmp_path: Path, sealed_key):
    result = seal_record(_events(), output_path=tmp_path / "chat.epi", key_name=sealed_key)

    assert result["redactions"] >= 2, "the card number and the API key must both be caught"

    with zipfile.ZipFile(result["epi_path"]) as archive:
        raw = archive.read("steps.jsonl").decode("utf-8")

    assert CARD not in raw, "card number survived into the signed file"
    assert API_KEY not in raw, "API key survived into the signed file"
    assert "REDACTED" in raw

    kinds = [json.loads(line)["kind"] for line in raw.splitlines() if line]
    assert "security.redaction" in kinds, "the file must say that it redacted"


def test_clean_text_is_left_alone(tmp_path: Path, sealed_key):
    result = seal_record(
        [{"kind": "message.user", "content": {"text": "refund order 123"}}],
        output_path=tmp_path / "clean.epi",
        key_name=sealed_key,
    )

    assert result["redactions"] == 0
    with zipfile.ZipFile(result["epi_path"]) as archive:
        raw = archive.read("steps.jsonl").decode("utf-8")
    assert "refund order 123" in raw
