"""
Human approver registry and approver-held keys (step 3a).

Who counts as a *human approver* is a decision the verifier makes locally, kept
in its own directory. It is separate by construction from the trusted *signer*
keys in :mod:`epi_core.trust`: pinning a vendor's sealing key must never make
that key an approver. An approval is reported as human-signed only when the key
that signed it is pinned here **and** differs from the key that sealed the run.

Fingerprints use :func:`epi_core.keys.key_fingerprint` only (SHA-256 over the
lowercase hex key text), never a raw-bytes variant.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from epi_core.keys import key_fingerprint

APPROVER_VERSION = "1.0.0"
APPROVER_ROLE = "approver"

_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _resolve_default_approvers_dir() -> Path:
    """Directory of pinned approver public keys (see epi_core.paths)."""
    from epi_core.paths import trusted_approvers_dir

    return trusted_approvers_dir()


def _resolve_default_approver_keys_dir() -> Path:
    """Directory of approver-held private keys (never the agent keys dir)."""
    from epi_core.paths import approver_keys_dir

    return approver_keys_dir()


def name_for_command(name: Any) -> str:
    """A name for a command that people paste into a terminal.

    Names in a file are written by whoever made the file. One that is not
    plainly a name is left for the reader to fill in, so that a file can never
    add a command of its own.
    """
    text = str(name or "")
    return text if re.fullmatch(r"\w[\w @.+-]{0,79}", text) else "<their name>"


def _slug(value: str) -> str:
    """Restrict an approver name to a safe file stem (no path traversal)."""
    token = _SLUG_RE.sub("-", str(value or "").strip())
    token = token.strip("-.")
    if not token or token in (".", ".."):
        raise ValueError(f"Approver name is not usable as a file name: {value!r}")
    return token


def normalize_fingerprint(value: Any) -> str:
    """Whitespace- and case-insensitive fingerprint form for comparison."""
    return "".join(str(value or "").split()).lower()


class ApproverRegistry:
    """One JSON file per approver under ``approvers_dir``."""

    def __init__(self, approvers_dir: Path | None = None):
        self.approvers_dir = (
            Path(approvers_dir) if approvers_dir else _resolve_default_approvers_dir()
        )

    def _path_for(self, name: str) -> Path:
        return self.approvers_dir / f"{_slug(name)}.json"

    def load(self, name: str) -> dict[str, Any] | None:
        path = self._path_for(name)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    def list(self) -> list[dict[str, Any]]:
        """All approvers, sorted by name. Unreadable files are skipped."""
        if not self.approvers_dir.exists():
            return []
        entries: list[dict[str, Any]] = []
        for path in sorted(self.approvers_dir.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(payload, dict) and payload.get("name"):
                entries.append(payload)
        return sorted(entries, key=lambda item: str(item.get("name", "")))

    def add(
        self,
        name: str,
        public_key_hex: str,
        *,
        roles: list[str] | None = None,
        overwrite: bool = False,
    ) -> Path:
        """Pin *public_key_hex* under *name*. Refuses a name holding a different key."""
        key_hex = str(public_key_hex or "").strip().lower()
        if len(key_hex) != 64:
            raise ValueError(f"Approver public key must be 64 hex chars (got {len(key_hex)})")
        path = self._path_for(name)
        if path.exists() and not overwrite:
            existing = self.load(name) or {}
            if str(existing.get("public_key", "")).strip().lower() != key_hex:
                raise FileExistsError(
                    f"Approver '{name}' is already pinned to a different key. "
                    "Use --overwrite to replace it."
                )
        self.approvers_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "approver_version": APPROVER_VERSION,
            "name": str(name),
            "public_key": key_hex,
            "key_fingerprint": key_fingerprint(key_hex, grouped=False),
            "roles": list(roles or [APPROVER_ROLE]),
            "added_at": _utc_now(),
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return path

    def add_passkey(
        self,
        card: dict[str, Any],
        *,
        name: str | None = None,
        roles: list[str] | None = None,
        uv_required: bool = True,
        allow_backup_eligible: bool = True,
        pinned_through: str | None = None,
    ) -> Path:
        """Pin a person's passkey from their approver card.

        One file per passkey, so a phone and a laptop can both be pinned for the
        same person. The entry has no ``public_key``: a passkey must never match
        where an Ed25519 key is expected.
        """
        from epi_core import passkey

        checked = passkey.validate_card(card)
        who = str(name or checked["name"])
        key_id = passkey.credential_key_id(checked["public_key_jwk"])
        self.approvers_dir.mkdir(parents=True, exist_ok=True)
        path = self.approvers_dir / f"{_slug(who)}.passkey-{key_id[:12]}.json"
        payload = {
            "approver_version": passkey.CARD_VERSION,
            **checked,
            "name": who,
            "key_fingerprint": passkey.credential_fingerprint(checked["public_key_jwk"], grouped=False),
            "uv_required": bool(uv_required),
            "allow_backup_eligible": bool(allow_backup_eligible),
            "roles": list(roles or [APPROVER_ROLE]),
            "added_at": _utc_now(),
        }
        if pinned_through:
            payload["pinned_through"] = str(pinned_through)
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return path

    def get_approver_by_credential(self, credential_id: str) -> dict[str, Any] | None:
        """The passkey pin for a credential, only if it carries the approver role."""
        want = str(credential_id or "")
        if not want:
            return None
        for entry in self.list():
            if entry.get("credential_id") == want:
                roles = {str(role).strip().lower() for role in (entry.get("roles") or [])}
                return entry if APPROVER_ROLE in roles else None
        return None

    def remove(self, name: str) -> bool:
        """Unpin every key held under *name* (key file and passkeys)."""
        paths = {self._path_for(name)}
        paths.update(self.approvers_dir.glob(f"{_slug(name)}.passkey-*.json"))
        found = [path for path in paths if path.exists()]
        for path in found:
            path.unlink()
        return bool(found)

    def get_by_key(self, public_key_hex: str) -> dict[str, Any] | None:
        """The pinned entry for a key, whatever its roles. Display only.

        A key pinned without the ``approver`` role is **not** an approver: use
        :meth:`get_approver_by_key` (or :meth:`is_approver`) wherever the
        answer decides whether a record is human-signed.
        """
        want = "".join(str(public_key_hex or "").split()).lower()
        if len(want) != 64:
            return None
        for entry in self.list():
            if str(entry.get("public_key", "")).strip().lower() == want:
                return entry
        return None

    def get_approver_by_key(self, public_key_hex: str) -> dict[str, Any] | None:
        """The entry for a key **only if** it carries the ``approver`` role."""
        entry = self.get_by_key(public_key_hex)
        if entry is None:
            return None
        roles = {str(role).strip().lower() for role in (entry.get("roles") or [])}
        return entry if APPROVER_ROLE in roles else None

    def name_for_key(self, public_key_hex: str) -> str | None:
        entry = self.get_by_key(public_key_hex)
        return str(entry["name"]) if entry else None

    def is_approver(self, public_key_hex: str) -> bool:
        return self.get_approver_by_key(public_key_hex) is not None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def reserved_key_reason(public_key_hex: str) -> str | None:
    """Why *public_key_hex* must not be pinned as an approver, or ``None``.

    An approver key held by the agent host proves nothing about a person, so a
    key that is a local agent key, or already pinned as a trusted *signer*, is
    refused (``epi approvers add`` overridable only with ``--force``).
    """
    key_hex = str(public_key_hex or "").strip().lower()
    if len(key_hex) != 64:
        return None
    try:
        from epi_core.trust import _match_local_signing_key_name

        local_name = _match_local_signing_key_name(key_hex)
        if local_name:
            return f"it is a key in the local agent keys directory (key '{local_name}')"
    except Exception:
        pass
    try:
        from epi_core.trust import TrustRegistry

        if TrustRegistry()._is_locally_pinned(key_hex):
            return "it is already pinned as a trusted signer (epi keys trust)"
    except Exception:
        pass
    return None
