"""
Pinned SCITT transparency services — the only keys verify may trust.

A SCITT receipt is only worth something against a service key the verifier
already knows. Keys fetched from a URL found in the file being verified are
worthless (anyone can run a "transparency service" and sign with their own
key), and fetching at all makes verify contact a host chosen by the file's
author. So verification never fetches: it looks the service up in this
local pin store, populated only by an explicit `epi scitt trust` action
(with out-of-band fingerprint confirmation for fetched keys).

Store: ``~/.epi/trusted_scitt_services.json`` (override with
``EPI_TRUSTED_SCITT_SERVICES``), shaped as::

    {"services": [{"service_url": ..., "public_key": <hex>,
                   "name": ..., "added_at": ...}, ...]}

Matching is by normalised URL (lowercase scheme+host, no trailing slash;
an explicit port is part of the identity).
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

ENV_VAR = "EPI_TRUSTED_SCITT_SERVICES"


def trusted_scitt_services_path() -> Path:
    override = os.environ.get(ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".epi" / "trusted_scitt_services.json"


def normalize_service_url(service_url: object) -> str:
    """Normalise a service URL for pin matching (``""`` when unusable)."""
    if not isinstance(service_url, str) or not service_url.strip():
        return ""
    text = service_url.strip()
    if text.lower() == "local":
        return "local"
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").lower()
    if not scheme or not host:
        return ""
    port = parts.port
    netloc = host if port is None else f"{host}:{port}"
    path = (parts.path or "").rstrip("/")
    return f"{scheme}://{netloc}{path}"


def _load_raw(path: Optional[Path] = None) -> list[dict]:
    store_path = path or trusted_scitt_services_path()
    try:
        data = json.loads(store_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, list):
        return []
    return [s for s in services if isinstance(s, dict)]


def list_trusted_scitt_services(path: Optional[Path] = None) -> list[dict]:
    entries = []
    for entry in _load_raw(path):
        url = normalize_service_url(entry.get("service_url"))
        if not url or url == "local":
            continue
        entries.append({
            "service_url": url,
            "public_key": str(entry.get("public_key") or "").strip().lower(),
            "name": str(entry.get("name") or url),
            "added_at": str(entry.get("added_at") or ""),
        })
    return sorted(entries, key=lambda e: e["service_url"])


def pinned_scitt_service(service_url: object, path: Optional[Path] = None) -> Optional[dict]:
    """The pinned entry for a service URL (normalised match), or None."""
    normalized = normalize_service_url(service_url)
    if not normalized or normalized == "local":
        return None
    for entry in list_trusted_scitt_services(path):
        if entry["service_url"] == normalized:
            return entry
    return None


def pinned_scitt_service_key(service_url: object, path: Optional[Path] = None) -> Optional[bytes]:
    entry = pinned_scitt_service(service_url, path)
    if entry is None:
        return None
    try:
        key = bytes.fromhex(entry["public_key"])
    except ValueError:
        return None
    return key if len(key) == 32 else None


def _save(services: list[dict], path: Optional[Path] = None) -> Path:
    store_path = path or trusted_scitt_services_path()
    store_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"services": services}
    tmp = store_path.with_suffix(store_path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(store_path)
    return store_path


def pin_scitt_service(
    service_url: str,
    public_key_hex: str,
    name: Optional[str] = None,
    *,
    path: Optional[Path] = None,
) -> dict:
    """Pin (or replace) a service key. Returns the stored entry."""
    normalized = normalize_service_url(service_url)
    if not normalized or normalized == "local":
        raise ValueError(f"invalid SCITT service URL: {service_url!r}")
    key_hex = re.sub(r"[^0-9a-fA-F]", "", str(public_key_hex or "")).lower()
    if len(key_hex) != 64:
        raise ValueError("SCITT service public key must be 64 hex chars (32-byte Ed25519 key)")
    bytes.fromhex(key_hex)  # validate hex
    services = [e for e in list_trusted_scitt_services(path) if e["service_url"] != normalized]
    entry = {
        "service_url": normalized,
        "public_key": key_hex,
        "name": (name or normalized).strip() or normalized,
        "added_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    services.append(entry)
    _save(sorted(services, key=lambda e: e["service_url"]), path)
    return entry


def unpin_scitt_service(service_url: object, *, path: Optional[Path] = None) -> bool:
    """Remove a pin. Returns True when an entry was removed."""
    normalized = normalize_service_url(service_url)
    services = list_trusted_scitt_services(path)
    kept = [e for e in services if e["service_url"] != normalized]
    if len(kept) == len(services):
        return False
    _save(kept, path)
    return True
