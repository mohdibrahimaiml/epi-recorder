"""
EPI Core Trust - Cryptographic signing and verification using Ed25519.

Implements the trust layer for .epi files, ensuring authenticity and integrity
through digital signatures.
"""

import base64
import hashlib
import re
from enum import StrEnum
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from epi_core.schemas import ManifestModel, SealChainModel
from epi_core.serialize import get_canonical_hash


def _get_verifier_version() -> str:
    """Return the installed epi-recorder package version, or 'unknown'."""
    try:
        from importlib.metadata import version
        return version("epi-recorder")
    except Exception:
        return "unknown"


class SigningError(Exception):
    """Raised when signing operations fail."""

    pass


class VerificationError(Exception):
    """Raised when signature verification fails."""

    pass


def _attach_seal_chain(
    original: ManifestModel, copy: ManifestModel, public_key_hex: str
) -> None:
    """Give a first seal its ledger position, *before* the signature preimage.

    Rules:
      * already carries a chain for THIS key -> reuse it (calls 2 and 3 of one
        pack, viewer refresh, re-sign after a transparency receipt)
      * carries a chain for a DIFFERENT key -> allocate on the new key
      * no chain and no signature -> first seal: allocate
      * no chain but already signed -> sealed before sequence numbers existed;
        leave it untouched so its signature and verdict are unchanged
    """
    try:
        from epi_core.keys import key_fingerprint
        from epi_core.seal_ledger import allocate

        fingerprint = key_fingerprint(public_key_hex, grouped=False)
    except Exception:
        return

    existing = getattr(original, "seal_chain", None)
    existing_fingerprint = None
    if existing is not None:
        existing_fingerprint = (
            existing.get("key_fingerprint")
            if isinstance(existing, dict)
            else getattr(existing, "key_fingerprint", None)
        )
    if existing is not None and str(existing_fingerprint or "").lower() == fingerprint:
        return
    if existing is None and getattr(original, "signature", None):
        return

    if existing is not None:
        # Signing key changed: never carry the old key's chain into this
        # signature. A failed allocation leaves the seal unsequenced, which is
        # honest, rather than pointing at a chain on another key.
        copy.seal_chain = None
    try:
        chain = allocate(fingerprint)
        if chain:
            copy.seal_chain = SealChainModel(**chain)
    except Exception:
        pass


def sign_manifest(
    manifest: ManifestModel, private_key: Ed25519PrivateKey, key_name: str = "default"
) -> ManifestModel:
    """
    Sign a manifest using Ed25519 private key.

    The signing process:
    1. Compute canonical JSON hash of manifest (excluding signature field)
    2. Sign the hash with Ed25519 private key
    3. Encode signature as hex
    4. Return new manifest with signature field populated

    Args:
        manifest: Manifest to sign
        private_key: Ed25519 private key
        key_name: Name of the key used (for verification reference)

    Returns:
        ManifestModel: New manifest with signature

    Raises:
        SigningError: If signing fails
    """
    try:
        # Derive public key and add to manifest
        public_key_obj = private_key.public_key()
        public_key_hex = public_key_obj.public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
        ).hex()

        # We must update the manifest BEFORE hashing so the public key is signed
        manifest_copy = manifest.model_copy(deep=True)
        manifest_copy.public_key = public_key_hex

        _attach_seal_chain(manifest, manifest_copy, public_key_hex)

        # Compute canonical hash (excluding signature field)
        manifest_hash = get_canonical_hash(manifest_copy, exclude_fields={"signature"})
        hash_bytes = bytes.fromhex(manifest_hash)

        # Sign the hash
        signature_bytes = private_key.sign(hash_bytes)

        # Encode as hex with derived key name prefix (cryptographically bound to public key)
        signature_hex = signature_bytes.hex()
        derived_key_name = hashlib.sha256(public_key_hex.encode("utf-8")).hexdigest()[:16]
        signature_str = f"ed25519:{derived_key_name}:{signature_hex}"

        # Create new manifest with signature
        manifest_dict = manifest_copy.model_dump()
        manifest_dict["signature"] = signature_str

        return ManifestModel(**manifest_dict)

    except Exception as e:
        raise SigningError(f"Failed to sign manifest: {e}") from e


def verify_signature(manifest: ManifestModel, public_key_bytes: bytes) -> tuple[bool, str]:
    """
    Verify manifest signature using Ed25519 public key.

    Args:
        manifest: Manifest to verify
        public_key_bytes: Raw Ed25519 public key bytes (32 bytes)

    Returns:
        tuple: (is_valid: bool, message: str)
    """
    # Check if manifest has signature
    if not manifest.signature:
        return (False, "No signature present")

    try:
        # Parse signature (format: "ed25519:keyname:hexsig")
        parts = manifest.signature.split(":", 2)
        if len(parts) != 3:
            return (False, "Invalid signature format")

        algorithm, key_name, signature_hex = parts

        if algorithm != "ed25519":
            return (False, f"Unsupported signature algorithm: {algorithm}")

        # Cryptographically bind key_name to public key
        expected_key_name = hashlib.sha256(public_key_bytes.hex().encode("utf-8")).hexdigest()[:16]
        if key_name != expected_key_name:
            return (False, "Key name does not match public key")

        # Decode signature — hex (current format) or base64 (legacy format)
        try:
            signature_bytes = bytes.fromhex(signature_hex)
        except ValueError:
            try:
                signature_bytes = base64.b64decode(signature_hex, validate=True)
            except Exception:
                return (False, "Invalid signature encoding (not hex or base64)")
        if len(signature_bytes) != 64:
            return (False, f"Invalid signature length: expected 64 bytes, got {len(signature_bytes)}")
        if len(public_key_bytes) != 32:
            return (False, f"Invalid public key length: expected 32 bytes, got {len(public_key_bytes)}")

        # Dispatch by spec_version: CBOR (1.x) vs legacy json vs JCS (no trial).
        # Single source of truth: serialize.canonical_format_for — the same
        # function the sign path uses, so both sides always agree.
        from epi_core.serialize import canonical_format_for

        fmt = canonical_format_for(getattr(manifest, "spec_version", ""))
        is_cbor = fmt == "cbor"
        is_legacy = fmt == "legacy"
        if is_cbor:
            # CBOR path — 1.x artifacts (guardrails)
            try:
                cbor_hash = get_canonical_hash(manifest, exclude_fields={"signature"}, format="cbor")
                public_key = Ed25519PublicKey.from_public_bytes(public_key_bytes)
                public_key.verify(signature_bytes, bytes.fromhex(cbor_hash))
                return (True, f"Signature valid (CBOR legacy, key: {key_name})")
            except InvalidSignature:
                return (False, "Invalid signature - data may have been tampered (CBOR)")
            except Exception as exc:
                return (False, f"Verification error (CBOR): {exc}")
        elif is_legacy:
            # Legacy path only — old json sort_keys
            try:
                from epi_core.serialize import model_dict_for_hash, hash_normalized_dict
                from epi_core._version import JCS_INTRODUCED_VERSION

                d = model_dict_for_hash(manifest)
                d.pop("signature", None)
                legacy_hash = hash_normalized_dict(d, "legacy")
                public_key = Ed25519PublicKey.from_public_bytes(public_key_bytes)
                public_key.verify(signature_bytes, bytes.fromhex(legacy_hash))
                # Visible legacy warning — reviewer can see which path ran
                import warnings

                warnings.warn(
                    f"Verified via legacy canonicalization (spec_version={getattr(manifest,'spec_version','unknown')} <{JCS_INTRODUCED_VERSION})",
                    UserWarning,
                )
                return (True, f"Signature valid (legacy pre-{JCS_INTRODUCED_VERSION}, key: {key_name})")
            except InvalidSignature:
                return (False, "Invalid signature - data may have been tampered (legacy)")
            except Exception as exc:
                return (False, f"Verification error (legacy): {exc}")
        else:
            # JCS path only — current
            manifest_hash = get_canonical_hash(manifest, exclude_fields={"signature"})
            hash_bytes = bytes.fromhex(manifest_hash)
            public_key = Ed25519PublicKey.from_public_bytes(public_key_bytes)
            try:
                public_key.verify(signature_bytes, hash_bytes)
                return (True, f"Signature valid (key: {key_name})")
            except InvalidSignature:
                return (False, "Invalid signature - data may have been tampered")
    except InvalidSignature:
        return (False, "Invalid signature - data may have been tampered")
    except Exception as exc:
        return (False, f"Verification error: {exc}")


def decode_embedded_public_key(public_key_value: str) -> bytes:
    """
    Decode an embedded manifest public key.

    Public keys must be hex-encoded raw Ed25519 key bytes (64 hex chars = 32 bytes).
    """
    try:
        raw = bytes.fromhex(public_key_value.strip())
    except ValueError as e:
        raise VerificationError(f"Invalid embedded public key: {e}") from e
    if len(raw) != 32:
        raise VerificationError(f"Invalid embedded public key length: expected 32 bytes, got {len(raw)}")
    return raw


def verify_embedded_manifest_signature(
    manifest: ManifestModel,
) -> tuple[bool | None, str | None, str]:
    """
    Verify a manifest using the public key embedded inside the manifest itself.

    Returns:
        tuple:
            signature_valid: True, False, or None when no signature exists
            signer_name: extracted signer key name when present
            message: human-readable verification result
    """
    signer_name = get_signer_name(manifest.signature)

    if not manifest.signature:
        return (None, signer_name, "No signature present")

    if not manifest.public_key:
        return (False, signer_name, "No public key embedded in manifest")

    try:
        public_key_bytes = decode_embedded_public_key(manifest.public_key)
    except VerificationError as exc:
        return (False, signer_name, str(exc))

    signature_valid, message = verify_signature(manifest, public_key_bytes)
    return (signature_valid, signer_name, message)


def sign_manifest_inplace(
    manifest_path: Path, private_key: Ed25519PrivateKey, key_name: str = "default"
) -> None:
    """
    Sign a manifest file in-place.

    This reads the manifest JSON, signs it, and writes back the updated version
    with the signature field populated.

    Args:
        manifest_path: Path to manifest.json file
        private_key: Ed25519 private key
        key_name: Name of the key used

    Raises:
        FileNotFoundError: If manifest doesn't exist
        SigningError: If signing fails
    """
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    try:
        # Read manifest
        import json

        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = ManifestModel(**manifest_data)

        # Sign manifest
        signed_manifest = sign_manifest(manifest, private_key, key_name)

        # Write back
        manifest_path.write_text(signed_manifest.model_dump_json(indent=2), encoding="utf-8")

    except Exception as e:
        raise SigningError(f"Failed to sign manifest in-place: {e}") from e


def get_signer_name(signature: str | None) -> str | None:
    """
    Extract signer key name from signature string.

    Args:
        signature: Signature string (format: "ed25519:keyname:hexsig")

    Returns:
        str: Key name, or None if signature is invalid/missing
    """
    if not signature:
        return None

    parts = signature.split(":", 2)
    if len(parts) != 3:
        return None

    return parts[1]


DEFAULT_REGISTRY_URL = "https://epilabs.org/.well-known/epi-trust-registry.json"


def _env_wants_online() -> bool:
    import os

    return os.environ.get("EPI_VERIFY_ONLINE", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def synced_registry_path(trusted_keys_dir: Path) -> Path:
    """Local copy of the public trust registry (``epi keys registry sync``)."""
    import os

    override = os.environ.get("EPI_SYNCED_REGISTRY_FILE")
    if override:
        return Path(override).expanduser()
    return Path(trusted_keys_dir).parent / "trusted_registry.json"


def load_synced_registry(trusted_keys_dir: Path) -> tuple[dict | None, str | None]:
    """Return ``(registry_data, synced_date)`` from the local copy, if any."""
    import json

    path = synced_registry_path(trusted_keys_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None, None
    if not isinstance(data, dict):
        return None, None
    if isinstance(data.get("registry"), dict):
        synced_at = str(data.get("synced_at") or "")[:10] or None
        return data["registry"], synced_at
    return data, None


def sync_trust_registry(trusted_keys_dir: Path, registry_url: str | None = None) -> Path:
    """Download the public trust registry once into the local synced copy."""
    import json
    import os
    import urllib.request
    from datetime import datetime, timezone

    url = (
        registry_url
        or os.environ.get("EPI_TRUSTED_REGISTRY_URL")
        or DEFAULT_REGISTRY_URL
    )
    req = urllib.request.Request(url, headers={"User-Agent": "epi-recorder"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        status = getattr(resp, "status", 200)
        if status != 200:
            raise ValueError(f"registry fetch failed: HTTP {status} from {url}")
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("registry response is not a JSON object")
    path = synced_registry_path(trusted_keys_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    wrapped = {
        "synced_at": datetime.now(timezone.utc).isoformat(),
        "registry_url": url,
        "registry": data,
    }
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_text(json.dumps(wrapped, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
    return path


class TrustRegistry:
    """
    Registry of trusted public keys for independent verification.

    Now supports:
    1. Local Trusted Keys (~/.epi/trusted_keys/*.pub)
    2. Local Revocation List (~/.epi/trusted_keys/*.revoked)
    3. DID:WEB Resolution (W3C standard, zero-cost hosting)
    4. Remote Anchoring (via registry_url fetching)
    """

    def __init__(
        self,
        trusted_keys_dir: Path | None = None,
        registry_url: str | None = None,
        online: bool | None = None,
    ):
        import os
        import warnings

        from epi_core import paths as _paths

        self.trusted_keys_dir = trusted_keys_dir or _paths.trusted_keys_dir()
        # Offline by default (QA-011): no network at all — no DID
        # resolution, no remote registry fetch — unless the caller opts in
        # with online=True or EPI_VERIFY_ONLINE=1. Local pins and a synced
        # local registry copy still apply. (`epi verify --online` sets this;
        # strict policy forces offline again in the CLI.)
        if online is None:
            online = _env_wants_online()
        self.offline = not online
        # Default to EPI Labs public trust registry if no URL provided
        self.registry_url = registry_url or os.environ.get(
            "EPI_TRUSTED_REGISTRY_URL",
            DEFAULT_REGISTRY_URL,
        )

        # AUD-IA-04: Warn when the trust registry is stored in the same directory as the signing key
        try:
            from epi_core.keys import _resolve_default_keys_dir
            keys_dir = _resolve_default_keys_dir()
            if keys_dir and self.trusted_keys_dir:
                if keys_dir.resolve() == self.trusted_keys_dir.resolve():
                    warnings.warn(
                        f"Trust registry directory '{self.trusted_keys_dir}' matches "
                        f"signing keys directory '{keys_dir}'. This violates AUD-IA-04 trust registry independence.",
                        UserWarning,
                    )
        except Exception:
            pass

    def pinned_names(self) -> list[str]:
        """Names of pinned (non-revoked) keys of OTHER parties, for verify output.

        Pins of this machine's own signing keys are left out (``epi demo``
        pins ``default`` automatically): they say nothing about which
        senders the user decided to trust, so they must not turn every
        file from someone else into "NOT A KEY YOU TRUST".
        """
        names: list[str] = []
        try:
            if self.trusted_keys_dir.exists():
                from epi_core.keys import revoked_key_hexes

                revoked = {
                    p.stem
                    for p in self.trusted_keys_dir.glob("*.revoked")
                }
                revoked_hex = revoked_key_hexes(self.trusted_keys_dir)
                for pub_file in sorted(self.trusted_keys_dir.glob("*.pub")):
                    if pub_file.stem in revoked:
                        continue
                    try:
                        if pub_file.read_text().strip().lower() in revoked_hex:
                            continue
                    except Exception:
                        pass
                    try:
                        if _match_local_signing_key_name(pub_file.read_text().strip()):
                            continue
                    except Exception:
                        pass
                    names.append(pub_file.stem)
        except Exception:
            pass
        return names

    def _verify_did_web(self, did: str, public_key_hex: str) -> tuple[bool, str | None, str]:
        """
        Resolve did:web and compare the resolved public key.

        Accepts ANY Ed25519 key listed in the document (key rotation is
        listing several verificationMethod entries). Offline: no resolution;
        the verdict falls back to local pins only.

        Returns:
            (is_trusted, identity_name, status_detail)
        """
        if self.offline:
            pinned = self.pinned_names()
            if self._is_locally_pinned(public_key_hex):
                return True, self._local_pin_name(public_key_hex), (
                    f"DID declared ({did}), not resolved offline; "
                    "pinned key matches. Re-run with --online to resolve it."
                )
            return False, None, (
                f"DID declared ({did}), not resolved offline; "
                "pinned key does not match. Re-run with --online to resolve it."
                if pinned else
                f"DID declared ({did}), not resolved offline. "
                "Re-run with --online to resolve it."
            )
        try:
            from epi_core.did_web import (
                DidResolutionError,
                KeyNotFoundError,
                extract_ed25519_keys,
                resolve_did_web,
            )

            did_document = resolve_did_web(did)
            resolved_keys = extract_ed25519_keys(did_document)
        except DidResolutionError as exc:
            return False, None, f"DID resolution failed: {exc.reason}"
        except KeyNotFoundError as exc:
            return False, None, f"DID document valid but no Ed25519 key: {exc.reason}"
        except Exception as exc:
            return False, None, f"DID verification error: {type(exc).__name__}"

        if public_key_hex.lower() in [k.lower() for k in resolved_keys]:
            # A local pin name beats the DID document's own id: the pin is
            # the name the verifier chose.
            did_name = self._local_pin_name(public_key_hex) or did_document.get("id", did)
            return True, did_name, f"Verified via DID:WEB ({did})"

        return False, None, "DID resolved but public key mismatch — possible impersonation"

    def _local_pin_name(self, public_key_hex: str) -> str | None:
        """The local pin file stem for this key, or None (revoked excluded)."""
        try:
            if not self.trusted_keys_dir.exists():
                return None
            revoked = set()
            for rev_file in self.trusted_keys_dir.glob("*.revoked"):
                try:
                    revoked.add(rev_file.read_text().strip().lower())
                except Exception:
                    return None  # fail closed, like _is_locally_pinned
            want = public_key_hex.strip().lower()
            for pub_file in sorted(self.trusted_keys_dir.glob("*.pub")):
                try:
                    if pub_file.read_text().strip().lower() == want and want not in revoked:
                        return pub_file.stem
                except Exception:
                    continue
        except Exception:
            pass
        return None

    def _is_locally_pinned(self, public_key_hex: str) -> bool:
        """True when the key matches a local .pub pin (revoked pins excluded)."""
        try:
            if not self.trusted_keys_dir.exists():
                return False
            revoked = set()
            for rev_file in self.trusted_keys_dir.glob("*.revoked"):
                try:
                    revoked.add(rev_file.read_text().strip().lower())
                except Exception:
                    return False  # unreadable revocation list: fail closed
            want = public_key_hex.strip().lower()
            for pub_file in self.trusted_keys_dir.glob("*.pub"):
                try:
                    if pub_file.read_text().strip().lower() == want:
                        if want not in revoked:
                            return True
                except Exception:
                    continue
        except Exception:
            pass
        return False

    def verify_key_trust(
        self,
        public_key_hex: str,
        governance: dict | None = None,
    ) -> tuple[bool, str | None, str]:
        """
        Check if a public key is trusted, revoked, or unknown.

        Args:
            public_key_hex: Hex-encoded public key from the manifest.
            governance: Optional governance dict (may contain 'did' field).

        Returns:
            tuple: (is_trusted: bool, identity_name: str, status_detail: str)
        """
        is_trusted, identity_name, status_detail, _source = self.verify_key_trust_with_source(
            public_key_hex, governance
        )
        return is_trusted, identity_name, status_detail

    def verify_key_trust_with_source(
        self,
        public_key_hex: str,
        governance: dict | None = None,
    ) -> tuple[bool, str | None, str, str]:
        """Check trust AND report where the trust decision came from.

        The source matters. A key matched in the local trust registry is a real
        pin chosen by the verifier. A key that only appears in a ``did:web``
        document published by the file's own author is **self-asserted** — the
        signer vouches for themselves. Both can make ``identity.status`` KNOWN,
        but they must never be described with the same words.

        Returns:
            (is_trusted, identity_name, status_detail, source) where source is
            one of: ``revoked``, ``local_pin``, ``did_web``, ``remote_registry``,
            ``none``.
        """
        # 1. Check Revocation First (exact match — substring would false-hit)
        if self.trusted_keys_dir.exists():
            for rev_file in self.trusted_keys_dir.glob("*.revoked"):
                try:
                    if public_key_hex.strip().lower() == rev_file.read_text().strip().lower():
                        return (
                            False,
                            rev_file.stem,
                            "REVOKED: This key has been explicitly compromised or retired.",
                            "revoked",
                        )
                except Exception:
                    return (
                        False,
                        rev_file.stem,
                        "Revocation list unreadable; key not trusted.",
                        "revoked",
                    )

        # 2. Local trusted keys (exact match)
        if self.trusted_keys_dir.exists():
            for pub_file in self.trusted_keys_dir.glob("*.pub"):
                try:
                    if public_key_hex.strip().lower() == pub_file.read_text().strip().lower():
                        # Offline with a declared DID: report the DID context
                        # (declared, unresolved, pin match) rather than the
                        # generic local-registry line.
                        if self.offline and isinstance(governance, dict):
                            _did = (governance or {}).get("did")
                            if isinstance(_did, str) and _did.startswith("did:web:"):
                                trusted, name, detail = self._verify_did_web(_did, public_key_hex)
                                # The key matched a LOCAL pin — that is a pin,
                                # whatever the DID context says.
                                return trusted, name, detail, "local_pin"
                        return True, pub_file.stem, "Verified via local trusted registry", "local_pin"
                except Exception:
                    continue

        # 3. DID:WEB Resolution (zero-cost, issuer-independent)
        if governance and isinstance(governance, dict):
            did = governance.get("did")
            if did and isinstance(did, str) and did.startswith("did:web:"):
                trusted, name, detail = self._verify_did_web(did, public_key_hex)
                # The trust anchor here is a server the file's own author
                # controls — that is self-assertion, not a verifier-chosen pin.
                return trusted, name, detail, "did_web"

        # 4. Remote Registry (Bootstrap / Anchor). Fetched only when online
        # (QA-011); offline, a synced local copy (`epi keys registry sync`)
        # is honoured instead, with its date shown.
        # WP-SEC-4: this file is unsigned static JSON, so it can NEVER grant
        # trust — anyone who controls it could otherwise make every verifier
        # accept their key. A listing is information only (status stays
        # UNKNOWN, so standard WARNs and strict FAILs). Revocation is safe to
        # honour and is checked first so it always wins over a listing.
        def _registry_lookup(data: dict, date_note: str):
            if public_key_hex in (data.get("revoked_keys") or []):
                return (
                    False,
                    "Unknown",
                    f"REVOKED via remote anchor{date_note}",
                    "remote_registry",
                )
            trusted = data.get("trusted_keys") or {}
            if public_key_hex in trusted:
                return (
                    False,
                    trusted[public_key_hex],
                    "LISTED: in EPI Labs public registry "
                    f"(informational; not a pin{date_note})",
                    "remote_registry",
                )
            return None

        _fetched_ok = False
        if self.registry_url and not self.offline:
            try:
                import requests

                resp = requests.get(self.registry_url, timeout=5)
                if resp.status_code == 200:
                    _fetched_ok = True
                    _hit = _registry_lookup(resp.json(), "")
                    if _hit is not None:
                        return _hit
            except Exception:
                # Network or parsing failure — don't block verification.
                # Fall through to the synced copy / UNKNOWN below.
                pass
        if not _fetched_ok:
            _synced, _synced_date = load_synced_registry(self.trusted_keys_dir)
            if _synced is not None:
                _note = (
                    f"; registry copy from {_synced_date}"
                    if _synced_date
                    else "; registry copy (undated)"
                )
                _hit = _registry_lookup(_synced, _note)
                if _hit is not None:
                    return _hit

        return False, None, "UNKNOWN: Identity not found in any trusted registry", "none"


class VerificationPolicy(StrEnum):
    """Governance policies for artifact acceptance."""

    PERMISSIVE = "permissive"  # Valid integrity only
    STANDARD = "standard"  # Valid integrity + not revoked
    STRICT = "strict"  # Valid integrity + trusted identity + completeness


def _key_fingerprint(public_key_hex: str) -> str | None:
    try:
        from epi_core.keys import key_fingerprint

        return key_fingerprint(public_key_hex)
    except Exception:
        return None


def _match_local_signing_key_name(public_key_hex: str) -> str | None:
    """Return local key name if *public_key_hex* matches a key under KeyManager.keys_dir."""
    if not public_key_hex or len(public_key_hex) < 64:
        return None
    want = public_key_hex.strip().lower()
    try:
        from epi_core.keys import KeyManager

        km = KeyManager()
        for info in km.list_keys():
            name = info.get("name") or ""
            try:
                raw = km.load_public_key(name)
                if raw.hex().lower() == want:
                    return name
            except Exception:
                continue
    except Exception:
        return None
    return None


def sealed_payload_gate(manifest: ManifestModel, integrity_ok: bool) -> bool:
    """Fail integrity when the sealer admits it truncated step content."""
    if manifest.content_truncated is True:
        return False
    return integrity_ok


def _pin_source_from_detail(status_detail: str) -> str:
    """Fallback trust source when a registry only returns the 3-tuple result.

    Used when a custom registry (or a test double) implements the older
    `verify_key_trust` signature. The detail strings are stable and are
    produced by `TrustRegistry.verify_key_trust_with_source` itself.
    """
    detail = (status_detail or "").lower()
    if "revoked" in detail:
        return "revoked"
    if "did:web" in detail or "did_web" in detail:
        return "did_web"
    if "local trusted registry" in detail:
        return "local_pin"
    if "public registry" in detail:
        return "remote_registry"
    return "none"


def create_verification_report(
    integrity_ok: bool,
    signature_valid: bool | None,
    signer_name: str | None,
    mismatches: dict[str, str],
    manifest: ManifestModel,
    trusted_registry: TrustRegistry | None = None,
    # New forensic facts
    sequence_ok: bool = True,
    completeness_ok: bool = True,
    chain_ok: bool = True,
    chain_present: bool = True,
    transparency_ok: bool | None = None,
    scitt_service_trusted: bool | None = None,
    scitt_service_name: str | None = None,
    completeness_gaps: list[str] | None = None,
    forensic_reason: str | None = None,
    event_audit: dict | None = None,
    capture_scope: dict | None = None,
    step_count_legacy_miscount: bool = False,
) -> dict:
    """
    Create a structured verification report separating Facts and Identity.
    Matches the 'Truth Engine' design pattern.
    """
    # 1. Identity Layer
    is_trusted_identity = False
    identity_name = None
    status_detail = "Registry check not performed"
    identity_status = "UNKNOWN"
    local_key_name: str | None = None
    # Where the trust decision came from: "local_pin" (the verifier chose it),
    # "did_web" (the file's own author published the key at their own domain),
    # "remote_registry", "revoked" or "none". A did_web source is
    # self-assertion, never a pin.
    pin_source: str = "none"

    if manifest.public_key and not trusted_registry:
        # Artifact is signed but caller supplied no registry to check against.
        # Make this explicit so operators know they should configure one.
        status_detail = (
            "No trusted keys registry configured — cannot verify signer identity. "
            "Populate ~/.epi/trusted_keys/ with the signer's .pub file or pass a "
            "TrustRegistry instance to enable identity verification."
        )

    if manifest.public_key and trusted_registry:
        # Prefer the source-aware call, but stay compatible with registries
        # (and test doubles) that only implement the 3-tuple verify_key_trust.
        try:
            is_trusted_identity, identity_name, status_detail, pin_source = (
                trusted_registry.verify_key_trust_with_source(
                    manifest.public_key,
                    governance=manifest.governance,
                )
            )
        except (TypeError, ValueError, AttributeError):
            is_trusted_identity, identity_name, status_detail = (
                trusted_registry.verify_key_trust(
                    manifest.public_key,
                    governance=manifest.governance,
                )
            )
            pin_source = _pin_source_from_detail(status_detail)
        if "REVOKED" in status_detail:
            identity_status = "REVOKED"
        elif "mismatch" in status_detail.lower() or "impersonation" in status_detail.lower():
            identity_status = "MISMATCH"
        elif is_trusted_identity:
            identity_status = "KNOWN"

    # Local self-recognition: sealer key present on this machine (not org-pinned)
    if (
        identity_status == "UNKNOWN"
        and manifest.public_key
        and signature_valid is not False
    ):
        local_key_name = _match_local_signing_key_name(manifest.public_key)
        if local_key_name:
            identity_status = "LOCAL"
            identity_name = identity_name or local_key_name
            status_detail = (
                f"Matches local signing key '{local_key_name}' on this computer "
                "(not an org trust-list pin). To pin your own key: "
                f"epi keys trust {local_key_name}"
            )

    # 2. Fact Layer (Objective Evidence)
    scitt_gov = (manifest.governance or {}).get("scitt") if manifest.governance else None
    # A SCITT receipt only counts (and only upgrades trust) against a service
    # key this machine pinned locally (epi scitt trust). Callers may pass the
    # resolved values (verify_command does); otherwise resolve the pin store
    # here — a pure local lookup, never a fetch.
    if scitt_service_trusted is None:
        _pinned_entry = None
        if scitt_gov and str(scitt_gov.get("service_url") or "").strip().lower() != "local":
            try:
                from epi_core.scitt_trust import pinned_scitt_service

                _pinned_entry = pinned_scitt_service(scitt_gov.get("service_url"))
            except Exception:
                _pinned_entry = None
        scitt_service_trusted = _pinned_entry is not None
        if _pinned_entry is not None and not scitt_service_name:
            scitt_service_name = _pinned_entry.get("name")
    pk = (manifest.public_key or "").strip().lower()
    resolved_name = identity_name or signer_name
    embedded_key_id = (
        hashlib.sha256(pk.encode("utf-8")).hexdigest()[:16] if pk else None
    )
    if (
        not identity_name
        and signer_name
        and embedded_key_id
        and len(signer_name) == 16
        and all(c in "0123456789abcdef" for c in signer_name.lower())
        and signer_name.lower() != embedded_key_id
    ):
        # The signature string claims a 16-hex key id (sha256 of the public
        # key hex, as sign_manifest derives it) that is not the id of the key
        # embedded in the manifest, e.g. public_key was swapped after
        # sealing. Name the embedded key, not the claim, so the report header
        # cannot mix one key's name with another's fingerprint.
        resolved_name = embedded_key_id
    gaps = list(completeness_gaps or [])
    if not forensic_reason and gaps:
        forensic_reason = gaps[0]
    report = {
        "facts": {
            "integrity_ok": integrity_ok,
            "signature_valid": signature_valid,
            "sequence_ok": sequence_ok,
            "completeness_ok": completeness_ok,
            "chain_ok": chain_ok,
            # False means the steps carry no prev_hash links at all: the chain
            # check passed *vacuously* and nothing in the file proves the
            # recorded order. Distinct from chain_ok=False (a broken chain).
            "chain_present": chain_present,
            # True when the signed total_steps was the old splitlines()
            # miscount (U+2028/U+2029/U+0085 counted as line breaks) and the
            # hash-verified steps text explains the difference exactly.
            "step_count_legacy_miscount": bool(step_count_legacy_miscount),
            "transparency_ok": transparency_ok,
            "has_signature": manifest.signature is not None,
            "mismatches": mismatches,
            "completeness_gaps": gaps,
            "forensic_reason": forensic_reason,
            # Additive: per-family operation-lifecycle audit. Recomputed by the
            # verifier; never a producer-written verdict. Absent (None) on
            # reports built by callers that predate this contract.
            "event_audit": event_audit,
            # Additive: declared capture scope vs observed evidence (P1).
            # Computed by verify_command after the capture manifest is read;
            # None on reports built by callers that predate this contract.
            "capture_scope": capture_scope,
            "content_truncated": manifest.content_truncated,
            "content_complete_asserted": manifest.content_truncated is False,
            # Timestamp validation happens in verify_command, which overwrites
            # this. Factory-only consumers (view/ls/audit/review/portal) never
            # validated tokens, so the honest default is False.
            "timestamp_verified": False,
            # T4 caveat flags (additive; verify_command may overwrite some).
            # signer_not_confirmed: True when the signature is valid but the
            # key is neither locally pinned nor org-trusted (UNKNOWN / LOCAL).
            # Callers must label this clearly — a valid sig by an unknown key
            # only proves the file wasn't changed, not who made it.
            "signer_not_confirmed": (
                signature_valid is True
                and identity_status in ("UNKNOWN", "LOCAL")
            ),
            # scitt_self_issued: True when the SCITT receipt comes from the
            # local service (epi-register without --service). That is not an
            # independent ledger entry and must not read as one.
            "scitt_self_issued": bool(
                scitt_gov
                and str(scitt_gov.get("service_url") or "").strip().lower() == "local"
            ),
            # scitt_service_trusted: the receipt's service is pinned locally
            # (epi scitt trust). Only then may transparency_ok upgrade trust.
            "scitt_service_trusted": bool(scitt_service_trusted),
            "scitt_service_name": scitt_service_name,
            # timestamp_key_bound: None = not evaluated yet (default);
            # True = timestamp binds the signing key; False = contents-only.
            # verify_command overwrites this after _build_timestamps_block runs.
            "timestamp_key_bound": None,
        },
        "identity": {
            "status": identity_status,
            "name": resolved_name,
            "detail": status_detail,
            "registry_verified": is_trusted_identity,
            # Explicit, machine-readable trust source. "local_pin" is a real
            # pin; "did_web" means the signer published their own key at their
            # own domain (self-asserted). Consumers must not describe the
            # latter as pinned.
            "pin_source": pin_source,
            "public_key_id": pk[:16] if pk else None,
            "public_key_fingerprint": pk[:32] if pk else None,
            "fingerprint": _key_fingerprint(pk) if pk else None,
            "local_key_name": local_key_name,
            "did": (manifest.governance or {}).get("did") if manifest.governance else None,
            "pinned_names": (
                trusted_registry.pinned_names()
                if trusted_registry is not None
                else []
            ),
            "scitt": {
                "service_url": scitt_gov.get("service_url") if scitt_gov else None,
                "entry_id": scitt_gov.get("entry_id") if scitt_gov else None,
                "registered_at": scitt_gov.get("registered_at") if scitt_gov else None,
            }
            if scitt_gov
            else None,
        },
        "metadata": {
            "spec_version": manifest.spec_version,
            "workflow_id": str(manifest.workflow_id),
            "created_at": manifest.created_at.isoformat(),
            "files_checked": len(manifest.file_manifest),
                    "steps_count": manifest.total_steps or 0,
            "verifier_version": _get_verifier_version(),
        },
    }

    # 3. Summary Layer (Unified state for quick lookup)
    # Swapped or missing steps are a changed file too, whatever the file hashes say.
    as_sealed = bool(integrity_ok and sequence_ok and chain_ok)
    _completeness_issues = list(gaps)
    if not completeness_ok and not _completeness_issues and forensic_reason:
        _completeness_issues = [forensic_reason]
    report["summary"] = {
        # Integrity is about the sealed bytes (hashes, sequence, chain).
        # Completeness — gaps in the recorded evidence — is reported
        # separately below and never makes an intact file read FAILED.
        "integrity": "VALID" if as_sealed else "FAILED",
        "completeness": "COMPLETE" if completeness_ok else "GAPS",
        "completeness_issues": _completeness_issues if not completeness_ok else [],
        "trust": (
            identity_status
            if signature_valid is True
            else ("UNTRUSTED" if signature_valid is False else "UNSIGNED")
        ),
        "transparency": (
            "VERIFIED"
            if transparency_ok is True
            else ("FAILED" if transparency_ok is False else "MISSING")
        ),
    }

    # Legacy field support for backward compatibility with existing tests/UI
    # Note: These are now derived from the structured data above.
    report["integrity_ok"] = integrity_ok
    report["signature_valid"] = signature_valid
    report["identity_trusted"] = is_trusted_identity
    report["has_signature"] = manifest.signature is not None
    # Trust level requires both valid signature AND known trusted identity
    if identity_status == "MISMATCH":
        report["trust_level"] = "FAIL"  # Active impersonation attack detected
    elif identity_status == "REVOKED":
        report["trust_level"] = "INVALID"
    elif as_sealed and signature_valid is True and identity_status == "KNOWN":
        report["trust_level"] = "HIGH"
    elif as_sealed and signature_valid is True and identity_status == "LOCAL":
        # Sealer key is on this machine; not an org registry pin
        report["trust_level"] = "MEDIUM"
    elif (
        as_sealed and signature_valid is True
        and transparency_ok is True and scitt_service_trusted is True
    ):
        # Valid sig + unknown identity + SCITT verified against a *pinned*
        # service = upgraded from LOW. An unpinned service's receipt never
        # upgrades trust (anyone can mint one with their own key).
        report["trust_level"] = "MEDIUM"
    elif as_sealed and signature_valid is True:
        report["trust_level"] = "LOW"  # Valid signature but unknown identity
    elif as_sealed and signature_valid is None:
        report["trust_level"] = "LOW"  # Unsigned ranks LOW, not above valid-unknown
    else:
        report["trust_level"] = "NONE"
    report["mismatches_count"] = len(mismatches)
    report["signer"] = signer_name
    report["files_checked"] = len(manifest.file_manifest)
    report["steps_count"] = manifest.total_steps or 0
    report["workflow_id"] = str(manifest.workflow_id)
    report["created_at"] = manifest.created_at.isoformat()
    report["spec_version"] = manifest.spec_version

    # Human-readable trust message for backward compatibility
    if identity_status == "MISMATCH":
        report["trust_message"] = "Identity mismatch - possible impersonation attack"
    elif identity_status == "REVOKED":
        report["trust_message"] = "Identity revoked - do not trust"
    elif report["trust_level"] == "HIGH":
        report["trust_message"] = "Cryptographically verified and integrity intact"
    elif report["trust_level"] == "MEDIUM" and identity_status == "LOCAL":
        report["trust_message"] = (
            "Seal OK; sealer matches a key on this computer (not org-pinned)"
        )
    elif report["trust_level"] == "MEDIUM":
        report["trust_message"] = "Seal OK with transparency anchor (SCITT) — identity not pinned"
    elif report["trust_level"] == "LOW" and signature_valid is None:
        report["trust_message"] = "Unsigned but integrity intact (no signature) — lower trust than signed-unknown"
    elif report["trust_level"] == "LOW":
        report["trust_message"] = (
            "Seal OK (valid signature); signer not pinned — pin the sender's key "
            "obtained from them directly, not from this file"
        )
    elif report["trust_level"] == "INVALID":
        report["trust_message"] = "Invalid signature - do not trust"
    else:
        report["trust_message"] = "Integrity compromised - do not trust"

    # Capture-manifest + checkpoint surface (one frozen shape for every
    # producer). verify_command overwrites these with the artifact's real
    # values; direct factory consumers (view/audit/review/portal) get honest
    # defaults instead of missing keys.
    report.setdefault("capture_manifest", None)
    report.setdefault("capture_manifest_present", False)
    report.setdefault("enforcement_downgraded", False)
    report.setdefault("enforcement_downgrade_count", 0)
    report.setdefault("checkpoints", {"ok": True, "messages": [], "count": 0})
    # Capture-checkpoint surface (gateway exports): verify_command overwrites
    # with the artifact's real values; other consumers get honest defaults.
    report.setdefault("capture_checkpoints", {"ok": True, "messages": [], "count": 0})
    # Witness surface: verify_command overwrites this when --witness-log is
    # given; direct factory consumers get an honest "not checked" default.
    report.setdefault(
        "witness",
        {
            "status": "NOT CHECKED",
            "received_at": None,
            "matches": 0,
            "detail": "no witness log supplied (--witness-log)",
        },
    )
    # Signed release surface: verify_command overwrites this with the real
    # comparison; direct factory consumers get an honest "not declared" default.
    report.setdefault(
        "release",
        {
            "status": "not_declared",
            "present": False,
            "detail": "this decision declares no release (`release=` was not used)",
            "components": [],
            "undeclared": [],
            "approvals": {"have": 0, "required": 0, "approvers": []},
        },
    )
    # Pre-action approval surface: verify_command overwrites this.
    report.setdefault(
        "pre_action_approval",
        {"status": "not_used", "requests": [], "problems": 0},
    )
    # Timestamp surface: verify_command overwrites this with validated data;
    # direct factory consumers get an honest "not evaluated" default so the
    # human report never implies validation happened.
    report.setdefault(
        "timestamps",
        {
            "seal": [],
            "checkpoints": [],
            "earliest_verified": None,
            "statement": "timestamps not evaluated in this report",
            "clock_warning": None,
        },
    )
    # Human-approval surface: verify_command overwrites this with the real
    # classification. Direct factory consumers (view/audit/review/portal) get
    # None — honest, because they never evaluated it — never a claim that a
    # person approved something.
    report.setdefault("human_approval", None)

    return report


def _event_audit_status(facts: dict) -> str | None:
    """Operation-lifecycle audit status, or None when the report predates it."""
    audit = facts.get("event_audit")
    if isinstance(audit, dict):
        status = audit.get("status")
        if isinstance(status, str):
            return status
    return None


def _name_based_families(facts: dict) -> list[str]:
    """Event families whose pairing was decided by name, not identity."""
    audit = facts.get("event_audit")
    if not isinstance(audit, dict):
        return []
    families = audit.get("families")
    if not isinstance(families, dict):
        return []
    return sorted(
        str(name)
        for name, entry in families.items()
        if isinstance(entry, dict) and entry.get("basis") == "name_based"
    )


def _pending_approval_only(facts: dict) -> bool:
    """True when the only incompleteness is an approval awaiting a human.

    ``approval_request()`` documents that the agent never answers its own
    request: a person approves after sealing with ``epi review``. Until that
    happens the request has no in-run terminal, which must read as
    "awaiting human approval", not as a lost response.
    """
    audit = facts.get("event_audit")
    if not isinstance(audit, dict) or audit.get("status") != "incomplete":
        return False
    for key in (
        "orphan_terminals",
        "duplicate_operations",
        "duplicate_terminals",
        "unresolved_commitments",
        "unbound_commitments",
        "ambiguous_correlations",
        "family_mismatches",
        "ungoverned_steps",
    ):
        if audit.get(key):
            return False
    missing = audit.get("missing_terminals")
    if not isinstance(missing, list) or not missing:
        return False
    return all(
        isinstance(item, dict) and item.get("family") == "approval" for item in missing
    )


def _version_at_least(value: object, floor: str) -> bool:
    """Compare dotted versions without importing packaging."""
    def _parts(raw: object) -> tuple[int, ...] | None:
        if not isinstance(raw, str):
            return None
        out: list[int] = []
        for chunk in raw.split("."):
            digits = "".join(ch for ch in chunk if ch.isdigit())
            if not digits:
                break
            out.append(int(digits))
        return tuple(out) if out else None

    current = _parts(value)
    target = _parts(floor)
    if current is None or target is None:
        return False
    width = max(len(current), len(target))
    return current + (0,) * (width - len(current)) >= target + (0,) * (width - len(target))


def _scope_note(facts: dict) -> str:
    """One clause describing the declared capture scope, without contradictions."""
    scope = facts.get("capture_scope")
    if not isinstance(scope, dict) or scope.get("status") != "declared":
        return " Capture scope was not declared, so coverage is unknown."
    verdict = scope.get("verdict")
    if verdict == "declaration_unmet":
        missing = ", ".join(scope.get("declared_not_observed") or [])
        return f" Declared capture scope was not fully observed ({missing})."
    if verdict == "declaration_not_instrumented":
        missing = ", ".join(scope.get("declared_not_activated") or [])
        return f" Declared capture surface was never instrumented ({missing})."
    return " Declared capture scope was satisfied."


#: Stable, machine-readable reasons a verification is not a clean PASS.
#: Scripts should branch on these, never on the human `reason` string. Codes are
#: additive: a new code may appear, an existing code's meaning must not change.
FAILURE_CODES: tuple[str, ...] = (
    "ARTIFACT_INTEGRITY_FAILED",
    "ARTIFACT_UNREADABLE",
    "SIGNATURE_INVALID",
    "UNSIGNED_ARTIFACT",
    "IDENTITY_REVOKED",
    "IDENTITY_MISMATCH",
    "IDENTITY_NOT_TRUSTED",
    "CHAIN_ABSENT",
    "CHAIN_BROKEN",
    "SEQUENCE_INVALID",
    "EVIDENCE_INCOMPLETE",
    "EVIDENCE_NOT_EVALUATED",
    "NO_LIFECYCLE_EVENTS",
    "EVIDENCE_SCOPE_UNKNOWN",
    "EVIDENCE_DECLARATION_UNMET",
    "INSTRUMENTATION_NOT_ACTIVATED",
    "WITNESS_MISMATCH",
    "WITNESS_NOT_IN_LOG",
    "WITNESS_NOT_CONFIRMED",
    "CONTENT_TRUNCATED",
    "ENFORCEMENT_DOWNGRADED",
)


def _derive_failure_codes(facts: dict, identity: dict, report: dict) -> list[str]:
    """Map the report's facts to stable codes. Deterministic and sorted."""
    codes: set[str] = set()

    if facts.get("integrity_ok") is False:
        codes.add("ARTIFACT_INTEGRITY_FAILED")
    signature = facts.get("signature_valid")
    if signature is False:
        codes.add("SIGNATURE_INVALID")
    elif signature is None:
        codes.add("UNSIGNED_ARTIFACT")

    status = identity.get("status")
    if status == "REVOKED":
        codes.add("IDENTITY_REVOKED")
    elif status == "MISMATCH":
        codes.add("IDENTITY_MISMATCH")
    elif status == "UNKNOWN":
        codes.add("IDENTITY_NOT_TRUSTED")

    if facts.get("chain_ok") is False:
        codes.add("CHAIN_BROKEN")
    if facts.get("chain_present") is False:
        codes.add("CHAIN_ABSENT")
    if facts.get("sequence_ok") is False:
        codes.add("SEQUENCE_INVALID")
    if facts.get("completeness_ok") is False:
        codes.add("EVIDENCE_INCOMPLETE")

    audit_status = _event_audit_status(facts)
    if audit_status == "incomplete":
        codes.add("EVIDENCE_INCOMPLETE")
    elif audit_status == "consistent_scope_unknown":
        codes.add("EVIDENCE_NOT_EVALUATED")
    elif audit_status == "no_observed_lifecycle_events":
        codes.add("NO_LIFECYCLE_EVENTS")

    scope = facts.get("capture_scope")
    if isinstance(scope, dict) and scope.get("enforced"):
        if scope.get("status") != "declared":
            codes.add("EVIDENCE_SCOPE_UNKNOWN")
        elif scope.get("verdict") == "declaration_not_instrumented":
            codes.add("INSTRUMENTATION_NOT_ACTIVATED")
        elif scope.get("verdict") == "declaration_unmet":
            codes.add("EVIDENCE_DECLARATION_UNMET")

    if facts.get("transparency_ok") is False and facts.get("scitt_service_trusted") is True:
        codes.add("SCITT_RECEIPT_INVALID")

    witness = report.get("witness") or {}
    witness_status = witness.get("status") if isinstance(witness, dict) else None
    if witness_status == "MISMATCH":
        codes.add("WITNESS_MISMATCH")
    elif witness_status == "NOT IN WITNESS LOG":
        codes.add("WITNESS_NOT_IN_LOG")
    elif witness_status == "NOT CONFIRMED":
        codes.add("WITNESS_NOT_CONFIRMED")

    if facts.get("content_truncated") is True:
        codes.add("CONTENT_TRUNCATED")
    if report.get("enforcement_downgraded"):
        codes.add("ENFORCEMENT_DOWNGRADED")

    return sorted(codes)


def stamp_failure_codes(report: dict) -> dict:
    """Attach ``decision.failure_codes`` to a finished report.

    A clean PASS carries an empty list. Everything else carries at least one
    code; if nothing matched, ``VERIFICATION_NOT_CLEAN`` says so rather than
    leaving an empty list that would read like a pass.
    """
    decision = report.get("decision")
    if not isinstance(decision, dict):
        return report
    if decision.get("status") == "PASS":
        decision["failure_codes"] = []
        return report
    facts = report.get("facts") or {}
    identity = report.get("identity") or {}
    codes = _derive_failure_codes(facts, identity, report)
    decision["failure_codes"] = codes or ["VERIFICATION_NOT_CLEAN"]
    return report


def apply_policy(report: dict, policy: VerificationPolicy = VerificationPolicy.STANDARD) -> dict:
    """
    Evaluate a verification report against a specific governance policy.
    Separates the 'Decision' from the 'Proof'.
    """
    facts = report["facts"]
    identity = report["identity"]

    decision = {"policy": policy.value, "status": "FAIL", "reason": "Policy requirements not met"}

    # Base requirements: Integrity must always be valid
    if not facts["integrity_ok"]:
        decision["reason"] = "Integrity compromised (file tampering detected)"
    elif not facts["sequence_ok"]:
        decision["reason"] = "Audit failure (steps missing or out of order)"
    elif facts["signature_valid"] is False:
        decision["reason"] = "Invalid signature"
    elif (
        policy != VerificationPolicy.PERMISSIVE
        and facts.get("transparency_ok") is False
        and facts.get("scitt_service_trusted") is True
    ):
        # The receipt names a SCITT service the user pinned, but it was not
        # signed by that service's key. That is a forgery signal against an
        # explicitly trusted service, not a soft warning: FAIL under both
        # STANDARD and STRICT. PERMISSIVE stays integrity-only (documented).
        # Unpinned services (transparency_ok None) and missing receipts are
        # unaffected — only "pinned and wrong" fails.
        decision["reason"] = (
            "Transparency receipt invalid — the receipt names a SCITT service you "
            "pinned, but it was not signed by that service's key. Treat this file "
            "as forged until the sender explains it."
        )

    # Policy-specific logic
    elif policy == VerificationPolicy.PERMISSIVE:
        # Integrity is enough
        decision["status"] = "PASS"
        decision["reason"] = "Integrity verified (Permissive Policy)"

    elif policy == VerificationPolicy.STANDARD:
        # Integrity + not revoked + not mismatched.
        # A valid self-signature proves internal consistency only — not who
        # signed. Unpinned (UNKNOWN) and machine-local (LOCAL) sealers are both
        # WARN so a forger cannot skim "PASS" / "SEAL OK" without an org pin.
        # Claim / insurer acceptance must use STRICT (KNOWN identity required).
        if identity["status"] == "REVOKED":
            decision["reason"] = (
                "Identity revoked — this key was revoked in your trust registry "
                f"({identity.get('name') or 'revoked key'}). Undo only if that was a mistake: "
                "epi keys unrevoke <name>"
            )
        elif identity["status"] == "MISMATCH":
            decision["status"] = "FAIL"
            decision["reason"] = "Identity mismatch - possible impersonation attack"
        elif (
            facts["signature_valid"] is True
            and identity["status"] == "UNKNOWN"
            and identity.get("pinned_names")
        ):
            # The verifier HAS pinned keys and this file was sealed by none of
            # them. That is the impersonation case pinning exists to catch, so
            # it must not read as a soft first-look WARN (exit 0).
            decision["status"] = "FAIL"
            decision["reason"] = (
                "Not a key you trust — signature valid but sealed by a key other "
                f"than the one(s) you pinned ({', '.join(identity['pinned_names'])}). "
                "Do not pin the key from this file; confirm the sender's key out "
                "of band (epi keys trust --from-did <did>)."
            )
        elif facts["signature_valid"] is True and identity["status"] == "UNKNOWN":
            decision["status"] = "WARN"
            decision["reason"] = (
                "Unverified identity — signature valid but signer not pinned in any "
                "trusted registry. Anyone can generate a key and re-sign a rebuilt "
                "chain. Pin the sender's key obtained from them directly (not from this "
                "file): epi keys trust --from-did <did> or epi keys trust <their-key-file>. "
                "For claims / audit: epi verify --policy strict (FAIL until org pin)."
            )
        elif facts["signature_valid"] is True and identity["status"] == "LOCAL":
            decision["status"] = "WARN"
            decision["reason"] = (
                "Local sealer only — signature valid and matches a key on this computer "
                f"({identity.get('name') or 'local'}), but this is not an org trust-list "
                f"pin. To pin your own key: epi keys trust {identity.get('local_key_name') or identity.get('name') or 'default'}. "
                "For claims / audit: epi verify --policy strict."
            )
        elif facts["signature_valid"] is None:
            # Unsigned but intact. This must NEVER outrank a signed artifact:
            # anyone can produce an unsigned file, so PASS would reward
            # stripping a signature. (Previously this fell through to PASS.)
            decision["status"] = "WARN"
            decision["reason"] = (
                "Unsigned artifact — integrity intact but there is no authorship: "
                "anyone could have produced this file. "
                "For claims / audit: require a signed seal (epi verify --policy strict)."
            )
        elif not facts.get("completeness_ok", True):
            # Seal and signer fine, but the evidence has gaps (e.g. a request
            # with no recorded response). Never a clean PASS next to a
            # "Forensic: FAIL" line.
            decision["status"] = "WARN"
            decision["reason"] = (
                "Evidence incomplete — seal and signer are valid, but the record has "
                "gaps (see Forensic). --policy strict FAILs this."
            )
        elif not facts.get("chain_present", True):
            # The steps carry no prev_hash links at all. The chain check passed
            # vacuously, so nothing here proves the recorded order: a producer
            # could reorder or drop steps and re-sign. That is not a clean
            # PASS — the ordering guarantee is simply absent.
            decision["status"] = "WARN"
            decision["reason"] = (
                "Step hash chain absent — the seal and signer are valid, but the steps "
                "carry no prev_hash links, so the recorded order is not provable. "
                "--policy strict FAILs this."
            )
        else:
            decision["status"] = "PASS"
            decision["reason"] = "Integrity verified and identity not revoked"

    elif policy == VerificationPolicy.STRICT:
        # Integrity + known identity + completeness.
        # Strict is local-only: did:web is never resolved here, so a declared
        # DID still needs a pin — and the reason must say exactly how.
        _did = identity.get("did")
        _did_hint = (
            f" Pin it with: epi keys trust --from-did {_did} --name <sender>, "
            "then confirm its fingerprint by phone."
            # From the file, and people paste this command: only a plain address.
            if isinstance(_did, str) and re.fullmatch(r"did:web:\w[\w.:%-]*", _did)
            else ""
        )
        if facts["signature_valid"] is None:
            # No signer at all — say so, instead of the generic identity
            # wording (or the "not a key you trust" branch, which would
            # misleadingly imply a signature exists).
            decision["reason"] = (
                "Unsigned — strict requires a signature from a key you pinned"
            )
        elif identity["status"] == "REVOKED":
            decision["reason"] = (
                "Identity revoked — this key was revoked in your trust registry "
                f"({identity.get('name') or 'revoked key'}). Undo only if that was a mistake: "
                "epi keys unrevoke <name>"
            )
        elif identity["status"] == "UNKNOWN" and identity.get("pinned_names"):
            decision["reason"] = (
                "Not a key you trust — sealed by a key other than the one(s) you pinned "
                f"({', '.join(identity['pinned_names'])}). Do not pin the key from this file."
                f"{_did_hint}"
            )
        elif identity["status"] not in ("KNOWN",):
            decision["reason"] = (
                "Identity unknown or revoked (Strict Policy requires trusted signer; "
                "LOCAL self-match is not enough — pin the sender's key obtained from them "
                "directly, then confirm its fingerprint by phone)"
                f"{_did_hint}"
            )
        elif _pending_approval_only(facts):
            # The agent asked a person and the answer (a signed review) has not
            # been attached yet. That is an expected state, not a lost response.
            decision["status"] = "WARN"
            decision["reason"] = (
                "Awaiting human approval — the approval request has no in-run "
                "response by design. Add the person's signed decision (EPI Approvals "
                "collects it), then verify with --require-human-approval."
            )
        elif not facts["completeness_ok"]:
            decision["reason"] = (
                "Evidence incomplete (Strict Policy requires full telemetry coverage)"
            )
        elif not facts.get("chain_present", True):
            # The chain is what proves the recorded order. Without it, "Integrity,
            # Identity, Completeness" would be a claim about a file whose step
            # order can be rewritten and re-signed without detection. Strict is
            # the claim-ready policy, so it must not certify that.
            decision["reason"] = (
                "Step hash chain absent (Strict Policy requires a provable step "
                "order). The steps carry no prev_hash links, so the recorded order "
                "could be rewritten and re-signed without detection."
            )
        elif _event_audit_status(facts) == "consistent_scope_unknown":
            # Events may pair, but operation identity was never recorded, so
            # pairing was decided by name only. Never a clean PASS. The wording
            # must be actionable: a file sealed seconds ago by the current
            # recorder is not a "legacy artifact" and cannot be fixed by
            # re-sealing the same code.
            decision["status"] = "WARN"
            families = _name_based_families(facts)
            family_text = ", ".join(families) if families else "some events"
            from epi_core.capture_scope import SCOPE_ENFORCED_VERSION

            if _version_at_least(report.get("spec_version"), SCOPE_ENFORCED_VERSION):
                decision["reason"] = (
                    "Event completeness is name-based for: "
                    f"{family_text}. These steps carry no epi-operation/v1 identity, "
                    "so request/response pairing is not proven. Record pairs with "
                    "session.tool_call()/tool_result(), "
                    "session.approval_request()/approval_response(), or "
                    "session.log_llm_request()/log_llm_response() (or include "
                    "operation_id in session.log() content)."
                    f"{_scope_note(facts)}"
                )
            else:
                from epi_core.capture_scope import SCOPE_ENFORCED_VERSION as _current

                decision["reason"] = (
                    "Event completeness audited by name only; operation identity is not "
                    "proven (sealed by an older recorder, before epi-operation/v1). "
                    f"Re-seal with recorder {_current} or later to obtain a provable audit."
                    f"{_scope_note(facts)}"
                )
        elif _event_audit_status(facts) == "no_observed_lifecycle_events":
            # Nothing was audited, so nothing failed. `event_audit.status`
            # already says so; the decision must not invent a gap it never
            # detected. This is still not a completeness claim — the reason
            # states plainly that coverage is not established (P1/P2 work).
            decision["status"] = "PASS"
            decision["reason"] = (
                "All strict criteria met (Integrity, Identity). No audited lifecycle "
                "events were present, so this does not establish that every "
                "operation was captured."
                f"{_scope_note(facts)}"
            )
        else:
            decision["status"] = "PASS"
            decision["reason"] = (
                "All strict criteria met (Integrity, Identity, Event completeness)."
                f"{_scope_note(facts)}"
            )

        # P1 declared capture scope. Dormant until SCOPE_ENFORCED_VERSION, so
        # every artifact sealed today keeps its verdict; the data is reported
        # regardless. Never overrides a FAIL.
        _scope = facts.get("capture_scope")
        if (
            decision["status"] == "PASS"
            and isinstance(_scope, dict)
            and _scope.get("enforced")
        ):
            if _scope.get("status") != "declared":
                decision["status"] = "WARN"
                decision["reason"] = (
                    "No declared capture scope. Event completeness was audited, "
                    "but whether every operation was captured is not established."
                )
            elif _scope.get("verdict") == "declaration_not_instrumented":
                missing = ", ".join(_scope.get("declared_not_activated") or [])
                decision["status"] = "WARN"
                decision["reason"] = (
                    "Declared capture surface was never instrumented "
                    f"({missing}). The recorder did not install it in this run, so "
                    "its evidence could not have been captured."
                )
            elif _scope.get("verdict") == "declaration_unmet":
                missing = ", ".join(_scope.get("declared_not_observed") or [])
                decision["status"] = "WARN"
                decision["reason"] = (
                    "Declared capture scope was not fully observed "
                    f"({missing}). The declaration may be broader than this run."
                )

    report["decision"] = decision
    return stamp_failure_codes(report)
