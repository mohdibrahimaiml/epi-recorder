"""`epi keys export` / `epi keys trust` papercuts (addendum E):

* the full output of `epi keys export` (header lines, blank lines,
  fingerprint) piped into a file must be acceptable to `epi keys trust`
  — it finds the single base64 line that decodes to 32 bytes;
* anything else unparseable gets a plain message listing the accepted
  forms, never a raw cryptography library error;
* `epi keys export --out <path>` writes the PEM public key to the path
  (mode 0644) instead of being silently ignored.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.keys import KeyManager, key_fingerprint

runner = CliRunner()


@pytest.fixture()
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    keys = home / "keys"
    trusted = home / "trusted"
    keys.mkdir(parents=True)
    trusted.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("EPI_HOME", str(home / "state"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(keys))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trusted))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    km = KeyManager(keys_dir=keys)
    km.generate_keypair("default", overwrite=True)
    return home, keys, trusted, km


def test_trust_accepts_full_export_output(homes, tmp_path: Path):
    _home, _keys, trusted, km = homes
    exported = runner.invoke(app, ["keys", "export"])
    assert exported.exit_code == 0, exported.output
    vendor = tmp_path / "vendor.pub"
    vendor.write_text(exported.output, encoding="utf-8")

    result = runner.invoke(app, ["keys", "trust", str(vendor), "--name", "acme"])
    assert result.exit_code == 0, result.output
    assert "Fingerprint:" in result.output
    expected_hex = km.load_public_key("default").hex()
    assert key_fingerprint(expected_hex) in result.output
    assert (trusted / "acme.pub").read_text(encoding="utf-8").strip() == expected_hex


def test_trust_garbage_file_gets_plain_message(homes, tmp_path: Path):
    _home, _keys, _trusted, _km = homes
    garbage = tmp_path / "garbage.pub"
    garbage.write_text("this is not a key\njust some words\n", encoding="utf-8")

    result = runner.invoke(app, ["keys", "trust", str(garbage), "--name", "acme"])
    assert result.exit_code == 1
    out = result.output
    assert "PEM" in out and "did.json" in out and "base64" in out
    assert "MalformedFraming" not in out
    assert "Unable to load PEM" not in out
    assert "cryptography.io" not in out


def test_export_out_writes_pem_file(homes, tmp_path: Path):
    _home, _keys, _trusted, km = homes
    out_path = tmp_path / "vendor.pem"
    result = runner.invoke(app, ["keys", "export", "default", "--out", str(out_path)])
    assert result.exit_code == 0, result.output
    assert out_path.is_file()
    # Rich may wrap the long path across lines; the file name stays intact.
    assert out_path.name in result.output

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    pub = serialization.load_pem_public_key(out_path.read_bytes())
    assert isinstance(pub, Ed25519PublicKey)
    assert pub.public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ) == km.load_public_key("default")
    if os.name == "posix":
        assert stat.S_IMODE(out_path.stat().st_mode) == 0o644
