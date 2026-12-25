"""The keys EPI Labs publishes: a revoked one is trusted nowhere, and nothing signs with it."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core.did_web import extract_ed25519_keys
from epi_core.trust import TrustRegistry

ROOT = Path(__file__).resolve().parents[1]
PLACES = [ROOT / p / ".well-known" for p in ("website", "site", "epi-official", "verify_portal/static", "")]
PLACES += [ROOT / "assets" / "well-known"]
OLD_OFFICIAL = "b9c61599ef007f9cb23a527d735dfd9192b9b3f9305a03f598296a7e8943c364"


def _read(folder: Path, name: str) -> dict:
    return json.loads((folder / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("folder", [p for p in PLACES if p.exists()], ids=lambda p: str(p.relative_to(ROOT)))
def test_a_revoked_key_is_listed_as_trusted_nowhere(folder: Path) -> None:
    registry = _read(folder, "epi-trust-registry.json")
    assert OLD_OFFICIAL in registry["revoked_keys"]
    in_did = set(extract_ed25519_keys(_read(folder, "did.json")))
    for key in registry["revoked_keys"]:
        assert key == key.lower() and len(bytes.fromhex(key)) == 32
        assert key not in registry["trusted_keys"]
        assert key not in in_did
        assert key in registry["revocations"], "say when and why"


def test_a_file_that_claims_to_be_from_epi_labs_with_the_old_key_is_not_believed(tmp_path, monkeypatch) -> None:
    """With the published files, online: the way in which the old key counted as EPI Labs."""
    did = _read(ROOT / "website" / ".well-known", "did.json")
    monkeypatch.setattr("epi_core.did_web.resolve_did_web", lambda *_a, **_k: did)
    registry = TrustRegistry(trusted_keys_dir=tmp_path / "trusted", online=True)
    trusted, _name, _detail = registry.verify_key_trust(OLD_OFFICIAL, {"did": "did:web:epilabs.org"})
    assert trusted is False


def test_a_saved_copy_of_the_registry_says_revoked(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("EPI_SYNCED_REGISTRY_FILE", str(ROOT / "website" / ".well-known" / "epi-trust-registry.json"))
    registry = TrustRegistry(trusted_keys_dir=tmp_path / "trusted", online=False)
    trusted, _name, detail = registry.verify_key_trust(OLD_OFFICIAL)
    assert trusted is False and "REVOKED" in detail


def test_the_old_portal_signs_nothing_with_a_revoked_key(monkeypatch) -> None:
    pytest.importorskip("fastapi")
    from verify_portal import main as portal

    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv("EPI_ATTESTATION_PRIVATE_KEY", base64.b64encode(key.private_bytes_raw()).decode())
    assert portal._sign_attestation({"a": 1})
    monkeypatch.setattr(portal, "_load_revoked_registry_keys", lambda: frozenset({key.public_key().public_bytes_raw().hex()}))
    assert portal._sign_attestation({"a": 1}) is None
    assert OLD_OFFICIAL in frozenset(_read(portal.STATIC_DIR / ".well-known", "epi-trust-registry.json")["revoked_keys"])
