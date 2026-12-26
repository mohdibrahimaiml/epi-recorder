"""
EPI Verify Portal — FastAPI backend for web-based .epi verification.

Endpoints:
    POST /verify  — Upload .epi file, receive verification report + AIUC-1 mapping
    GET  /        — Serve static HTML frontend
    GET  /health  — Health check
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from pydantic import BaseModel

from cryptography.hazmat.primitives import serialization

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, Query
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from epi_core.aiuc1_mapping import aiuc1_summary, map_verification_to_aiuc1
from epi_core.container import EPIContainer
from epi_core.keys import KeyManager
from epi_core.trust import (
    TrustRegistry,
    VerificationPolicy,
    apply_policy,
    create_verification_report,
    verify_embedded_manifest_signature,
)
from epi_core.telemetry import (
    TelemetryError,
    validate_event_payload,
    validate_pilot_signup_payload,
)
from verify_portal import auth as auth_module
from verify_portal import contact_store
from verify_portal import telemetry_metrics
from verify_portal.scitt_routes import router as scitt_router
from verify_portal.share_routes import router as share_router
from verify_portal.blog_routes import router as blog_router
from verify_portal.billing import router as billing_router, init_billing_columns, get_user_plan
from verify_portal.dashboard import router as dashboard_router
from verify_portal.tier_gating import get_plan, get_rate_limit

def _sync_website_static() -> None:
    """Copy website/ (source of truth) into verify_portal/static on startup."""
    try:
        repo_root = Path(__file__).resolve().parent.parent
        sync_script = repo_root / "scripts" / "sync_website.py"
        if not sync_script.exists():
            return
        # Import and run without spawning a process
        import importlib.util

        spec = importlib.util.spec_from_file_location("sync_website", sync_script)
        if not spec or not spec.loader:
            return
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if hasattr(mod, "sync"):
            mod.sync()
    except Exception as exc:
        # Non-fatal: portal can still serve existing static/
        print(f"[epi] website sync skipped: {exc}")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    _sync_website_static()
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    auth_module.init_auth_for_app(storage_dir)
    try:
        contact_store.init_contact_table()
    except Exception as exc:  # never block startup on the contact table
        print(f"[epi] contact store init skipped: {exc}")
    purge_expired_shares()
    _start_share_purge_thread()
    yield


app = FastAPI(
    title="EPI Verify Portal",
    description="Verify .epi artifacts in your browser. No installation required.",
    version="1.0.0",
    # 10.3: no interactive docs and no schema. /docs, /redoc and /openapi.json
    # are unreachable, so an unauthenticated caller cannot enumerate every
    # endpoint and parameter of the API behind epilabs.org.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)

# Our own old address of the website. This app still answers API calls there, and
# it also serves a copy of every page. Search engines kept that copy and showed
# it instead of epilabs.org, so its pages redirect. Portals that other people
# run have another host name and keep their pages.
_OLD_ADDRESS = "epi-verify-portal.onrender.com"
_WEBSITE = "https://epilabs.org"


@lru_cache(maxsize=1)
def _website_pages() -> dict[str, str]:
    """{"/plans": "/plans", "/faq": "/faq/"}: every page in the sitemap, by its bare path."""
    try:
        sitemap = (STATIC_DIR / "sitemap.xml").read_text(encoding="utf-8")
    except OSError:
        return {}
    pages = re.findall(rf"<loc>{re.escape(_WEBSITE)}(/[^<]*)</loc>", sitemap)
    return {page.rstrip("/"): page for page in pages}


@app.middleware("http")
async def _one_address(request: Request, call_next):
    if (request.url.hostname or "").lower() != _OLD_ADDRESS:
        return await call_next(request)
    if request.method in ("GET", "HEAD"):
        page = _website_pages().get(re.sub(r"(/index)?(\.html)?/?$", "", request.url.path))
        if page:
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(f"{_WEBSITE}{page}{query}", status_code=301)
    response = await call_next(request)
    response.headers.setdefault("X-Robots-Tag", "noindex")
    return response


# 10.1: applied to every response. CSP is report-only on purpose: a strict
# policy would block this app's own inline scripts, so it starts by reporting
# and can be enforced after a week of clean reports.
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Content-Security-Policy-Report-Only": (
        "default-src 'self'; img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
        "connect-src 'self' https://cloud.epilabs.org; "
        "frame-ancestors 'self'; base-uri 'self'; form-action 'self'"
    ),
}


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        # setdefault: a route that already sets its own (e.g. a download with
        # its own CSP) keeps it.
        response.headers.setdefault(name, value)
    return response

# Static files directory
STATIC_DIR = Path(__file__).parent / "static"

# Origins allowed to drive the API from a browser: the marketing site and the
# portal's own hosts. Used for CORS and for the CSRF check below, so the two
# cannot drift apart.
_ALLOWED_ORIGINS = [
    "https://epilabs.org",
    "https://www.epilabs.org",
    "https://verify.epilabs.org",
]


def _origin_of(url: str) -> str:
    """Scheme://host[:port] of a URL, or "" if it is not a usable origin."""
    from urllib.parse import urlparse

    try:
        parts = urlparse(url)
    except ValueError:
        return ""
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}"


@app.middleware("http")
async def _csrf_guard(request: Request, call_next):
    """Refuse cookie-authenticated state changes coming from another site.

    The session cookie is SameSite=None, so a browser attaches it to cross-site
    requests. Without this check any page could POST to /api/keys or /api/share
    as the logged-in user. A Bearer client is not CSRF-able — it has to set the
    header itself, which a cross-site page cannot do — so those requests pass.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return await call_next(request)
    if (request.headers.get("authorization") or "").lower().startswith("bearer "):
        return await call_next(request)
    if not (request.cookies.get(auth_module.COOKIE_NAME) or "").strip():
        return await call_next(request)
    source = request.headers.get("origin") or request.headers.get("referer") or ""
    if _origin_of(source) not in _ALLOWED_ORIGINS:
        return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
    return await call_next(request)


# CORS - allow browser requests from epilabs.org (Render backend is cross-origin)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)


app.include_router(scitt_router, prefix="/scitt")

# Simple in-memory rate limiting: IP -> (count, reset_time)
_RATE_LIMIT_FREE = 3  # free verifications per IP per day
_rate_limit_store: dict[str, tuple[int, float]] = {}


def _check_rate_limit(client_ip: str) -> bool:
    """Return True if client is within rate limit."""
    now = time.time()
    count, reset_time = _rate_limit_store.get(client_ip, (0, now + 86400))
    if now > reset_time:
        _rate_limit_store[client_ip] = (1, now + 86400)
        return True
    if count >= _RATE_LIMIT_FREE:
        return False
    _rate_limit_store[client_ip] = (count + 1, reset_time)
    return True


# WP-SEC-6: epi share retention. The privacy page promises 7 days by default
# (max 30), then deletion — so the code must enforce what the page says.
_SHARE_DEFAULT_DAYS = 7
_SHARE_MAX_DAYS = 30
_SHARE_UPLOAD_LIMIT = 10  # anonymous uploads per IP per hour
_SHARE_UPLOAD_WINDOW = 3600
_share_upload_hits: dict[str, list[float]] = {}


def _share_dir() -> Path:
    return Path("shared_cases")


def _check_share_upload_limit(client_ip: str) -> bool:
    """Return True if this IP may upload another share within the hour."""
    now = time.time()
    hits = [t for t in _share_upload_hits.get(client_ip, []) if now - t < _SHARE_UPLOAD_WINDOW]
    if len(hits) >= _SHARE_UPLOAD_LIMIT:
        _share_upload_hits[client_ip] = hits
        return False
    hits.append(now)
    _share_upload_hits[client_ip] = hits
    return True


def _share_is_expired(meta: dict) -> bool:
    """Fail closed: missing or unparsable expires_at counts as expired."""
    try:
        return datetime.now(UTC) >= datetime.fromisoformat(str(meta.get("expires_at", "")))
    except Exception:
        return True


def purge_expired_shares(share_dir: Path | None = None) -> list[str]:
    """Delete the .epi and .json of every share past expires_at.

    Returns the removed share ids. Never raises (purge must not break serving).
    """
    removed: list[str] = []
    try:
        directory = Path(share_dir) if share_dir is not None else _share_dir()
        if not directory.is_dir():
            return removed
        for meta_path in directory.glob("*.json"):
            try:
                meta = json.loads(meta_path.read_text())
            except Exception:
                continue
            if not _share_is_expired(meta):
                continue
            share_id = meta_path.stem
            try:
                meta_path.unlink()
            except OSError:
                pass
            try:
                (directory / f"{share_id}.epi").unlink()
            except OSError:
                pass
            removed.append(share_id)
    except Exception:
        pass
    return removed


_SHARE_PURGE_STARTED = False


def _start_share_purge_thread() -> None:
    """Delete expired shares hourly, so the retention promise holds on a quiet server."""
    import threading

    global _SHARE_PURGE_STARTED
    if _SHARE_PURGE_STARTED:
        return
    _SHARE_PURGE_STARTED = True

    def _loop() -> None:
        while True:
            time.sleep(3600)
            try:
                purge_expired_shares()
            except Exception:
                pass

    threading.Thread(target=_loop, name="epi-share-purge", daemon=True).start()

# API key storage: key_hash -> (tier, name, created_at)
_api_keys: dict = {}

def _init_api_keys_store():
    global _api_keys
    import sqlite3
    db_path = Path(os.environ.get("EPI_STORAGE_DIR", "./data")) / "api_keys.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS api_keys (
        id INTEGER PRIMARY KEY,
        key_hash TEXT UNIQUE,
        tier TEXT DEFAULT 'free',
        name TEXT,
        created_at REAL,
        last_used_at REAL,
        active INTEGER DEFAULT 1,
        user_id TEXT
    )""")
    try:
        conn.execute("ALTER TABLE api_keys ADD COLUMN user_id TEXT")
    except sqlite3.OperationalError:
        pass
    conn.execute("""CREATE TABLE IF NOT EXISTS api_usage (
        key_hash TEXT,
        year INTEGER,
        month INTEGER,
        count INTEGER DEFAULT 0,
        PRIMARY KEY (key_hash, year, month)
    )""")
    conn.commit()
    for row in conn.execute("SELECT key_hash, tier, name, created_at FROM api_keys WHERE active = 1"):
        _api_keys[row["key_hash"]] = (row["tier"], row["name"], row["created_at"])
    return conn

# Legacy constants kept for tests/docs; live limits come from tier_gating.
_PRO_MONTHLY_LIMIT = 10_000
_ENTERPRISE_MONTHLY_LIMIT = 100_000  # fallback only if plan features missing


def _get_usage_count(key_hash: str) -> int:
    """Current calendar-month verification count for an API key."""
    now_dt = datetime.now(UTC)
    db = _init_api_keys_store()
    row = db.execute(
        "SELECT count FROM api_usage WHERE key_hash = ? AND year = ? AND month = ?",
        (key_hash, now_dt.year, now_dt.month),
    ).fetchone()
    return int(row["count"]) if row else 0


def _increment_and_check_usage(key_hash: str, limit: int | None = None) -> bool:
    """Increment monthly usage; return False if over limit.

    limit=None means unlimited (enterprise custom).
    """
    now = time.time()
    now_dt = datetime.fromtimestamp(now, tz=UTC)
    year, month = now_dt.year, now_dt.month
    db = _init_api_keys_store()
    row = db.execute(
        "SELECT count FROM api_usage WHERE key_hash = ? AND year = ? AND month = ?",
        (key_hash, year, month),
    ).fetchone()
    current = row["count"] if row else 0
    if limit is not None and current >= int(limit):
        return False
    db.execute(
        "INSERT OR REPLACE INTO api_usage (key_hash, year, month, count) VALUES (?, ?, ?, ?)",
        (key_hash, year, month, current + 1),
    )
    db.commit()
    return True


def _load_api_key_record(request) -> dict | None:
    """Return {key_hash, tier, name, user_id} for X-API-Key, or None."""
    api_key = request.headers.get("X-API-Key")
    if not api_key or not api_key.startswith("epi_"):
        return None
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    _init_api_keys_store()
    if key_hash not in _api_keys:
        # DB may have been updated out of process — reload once
        db = _init_api_keys_store()
        row = db.execute(
            "SELECT key_hash, tier, name, created_at, user_id FROM api_keys WHERE key_hash = ? AND active = 1",
            (key_hash,),
        ).fetchone()
        if not row:
            return None
        _api_keys[key_hash] = (row["tier"], row["name"], row["created_at"])
        return {
            "key_hash": key_hash,
            "tier": auth_module.normalize_plan(row["tier"]),
            "name": row["name"],
            "user_id": row["user_id"],
        }
    tier, name, _ = _api_keys[key_hash]
    db = _init_api_keys_store()
    row = db.execute(
        "SELECT user_id FROM api_keys WHERE key_hash = ? AND active = 1",
        (key_hash,),
    ).fetchone()
    user_id = row["user_id"] if row else None
    # Keep key tier in sync with user plan when possible
    if user_id:
        storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
        try:
            init_billing_columns(storage_dir)
            live_plan = auth_module.normalize_plan(
                get_user_plan(storage_dir, user_id)
            )
            if live_plan != auth_module.normalize_plan(tier):
                db.execute(
                    "UPDATE api_keys SET tier = ? WHERE key_hash = ?",
                    (live_plan, key_hash),
                )
                db.commit()
                _api_keys[key_hash] = (live_plan, name, _api_keys[key_hash][2])
                tier = live_plan
        except Exception:
            pass
    return {
        "key_hash": key_hash,
        "tier": auth_module.normalize_plan(tier),
        "name": name,
        "user_id": user_id,
    }


def _load_api_key_tier(request) -> tuple | None:
    rec = _load_api_key_record(request)
    if not rec:
        return None
    return (rec["tier"], rec["name"])


def effective_plan(request: Request) -> str:
    """Plan from session cookie/token, or from API key tier if higher/present."""
    from verify_portal.tier_gating import PLAN_RANK

    plan = get_plan(request)
    rec = _load_api_key_record(request)
    if rec:
        key_plan = rec["tier"]
        if PLAN_RANK.get(key_plan, 0) >= PLAN_RANK.get(plan, 0):
            return key_plan
    return plan



def _load_attestation_private_key():
    """
    Load the Ed25519 private key for signing attestations.

    Priority:
    1. EPI_ATTESTATION_PRIVATE_KEY env var (base64-encoded raw 32-byte key)
    2. EPI_ATTESTATION_PRIVATE_KEY_PEM env var (base64-encoded PEM)
    3. ~/.epi/keys/default.key (local development fallback)
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    # Option 1: Raw 32-byte key from env (production — Railway secret)
    raw_b64 = os.environ.get("EPI_ATTESTATION_PRIVATE_KEY")
    if raw_b64:
        try:
            key_bytes = base64.b64decode(raw_b64)
            if len(key_bytes) == 32:
                return Ed25519PrivateKey.from_private_bytes(key_bytes)
        except Exception as _forensic_err:
            import logging
            logging.getLogger(__name__).warning("Step forensics skipped (non-blocking): %s", _forensic_err)

    # Option 2: PEM-encoded key from env
    pem_b64 = os.environ.get("EPI_ATTESTATION_PRIVATE_KEY_PEM")
    if pem_b64:
        try:
            from cryptography.hazmat.primitives import serialization

            pem_bytes = base64.b64decode(pem_b64)
            return serialization.load_pem_private_key(pem_bytes, password=None)
        except Exception as _forensic_err:
            import logging
            logging.getLogger(__name__).warning("Step forensics skipped (non-blocking): %s", _forensic_err)

    # Option 3: Local key file (development)
    try:
        km = KeyManager()
        return km.load_private_key("default")
    except Exception:
        return None


def _load_signer_key() -> bytes | None:
    """Load the EPI Labs public key for attestations."""
    private_key = _load_attestation_private_key()
    if private_key is None:
        return None
    try:
        return private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    except Exception:
        return None


def _load_scitt_service_public_key() -> bytes | None:
    """Load the SCITT service public key from env var (derives from private key)."""
    raw_b64 = os.environ.get("EPI_SCITT_SERVICE_PRIVATE_KEY")
    if not raw_b64:
        return None
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        key_bytes = base64.b64decode(raw_b64)
        if len(key_bytes) != 32:
            return None
        private_key = Ed25519PrivateKey.from_private_bytes(key_bytes)
        return private_key.public_key().public_bytes_raw()
    except Exception:
        return None


def _load_revoked_registry_keys() -> frozenset[str]:
    """Hex keys that EPI Labs' own public registry lists as revoked."""
    registry_path = STATIC_DIR / ".well-known" / "epi-trust-registry.json"
    data = json.loads(registry_path.read_text(encoding="utf-8"))
    return frozenset(str(k).strip().lower() for k in data.get("revoked_keys") or [])


def _sign_attestation(payload: dict) -> str | None:
    """Sign an attestation payload with the EPI Labs Ed25519 key.

    Never with a revoked one: the server may still hold a key that the registry
    has already withdrawn. Then the report goes out without an attestation.
    """
    private_key = _load_attestation_private_key()
    if private_key is None:
        return None
    try:
        if private_key.public_key().public_bytes_raw().hex() in _load_revoked_registry_keys():
            import logging

            logging.getLogger(__name__).error("The attestation key is revoked. Nothing is signed with it.")
            return None
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        signature = private_key.sign(canonical.encode("utf-8"))
        return signature.hex()
    except Exception:
        return None


@app.get("/portal")
async def verify_page():
    """Serve the server-side verify portal frontend."""
    portal_path = STATIC_DIR / "portal.html"
    if portal_path.exists():
        return FileResponse(portal_path)
    raise HTTPException(status_code=404, detail="Portal frontend not found")


@app.get("/.well-known/did.json")
async def did_document():
    """Serve the DID document for did:web:epilabs.org."""
    did_path = STATIC_DIR / ".well-known" / "did.json"
    if did_path.exists():
        return FileResponse(did_path, media_type="application/json")
    raise HTTPException(status_code=404, detail="DID document not found")


@app.get("/.well-known/epi-trust-registry.json")
async def trust_registry_file():
    """Serve the EPI trust registry."""
    reg_path = STATIC_DIR / ".well-known" / "epi-trust-registry.json"
    if reg_path.exists():
        return FileResponse(reg_path, media_type="application/json")
    raise HTTPException(status_code=404, detail="Trust registry not found")



@app.get("/")
async def root():
    """Serve the EPI-OFFICIAL landing page."""
    return FileResponse(STATIC_DIR / "index.html")

@app.get("/health")
async def health():
    return {"status": "ok", "service": "epi-verify-portal", "version": "1.0.0"}


@app.get("/api/ping")
async def api_ping():
    """Ultra-cheap keep-warm endpoint (no DB). Used by GitHub Actions keep-warm."""
    return {"ok": True, "pong": True, "ts": datetime.now(UTC).isoformat()}

def _static_page(name: str, *, fallback_index: bool = False):
    """Serve STATIC_DIR/<name>.html (or 404 / index fallback)."""
    path = STATIC_DIR / f"{name}.html"
    if path.exists():
        return FileResponse(path)
    if fallback_index:
        return FileResponse(STATIC_DIR / "index.html")
    raise HTTPException(status_code=404, detail=f"{name} page not found")


@app.get("/pricing")
async def pricing_page():
    return _static_page("pricing")


@app.get("/account")
async def account_page():
    """User account dashboard. Auth is client-side via localStorage token."""
    return _static_page("account")


@app.get("/terms")
async def terms_page():
    return _static_page("terms")


@app.get("/privacy")
async def privacy_page():
    return _static_page("privacy")


@app.get("/refund")
async def refund_page():
    return _static_page("refund")


@app.get("/how-it-works")
async def how_it_works_page():
    return _static_page("how-it-works")


@app.get("/auth/success")
async def auth_success_page():
    """OAuth success landing. Saves token from URL (client) or redirect to /account."""
    success_path = STATIC_DIR / "auth" / "success.html"
    if success_path.exists():
        return FileResponse(success_path)
    return RedirectResponse(url="/account")


@app.get("/agt")
async def agt_page():
    """Serve the AGT -> EPI integration page."""
    return _static_page("agt", fallback_index=True)


@app.get("/aiuc1")
async def aiuc1_page():
    """Serve the AIUC-1 trust domains page."""
    return _static_page("aiuc1", fallback_index=True)

# /api/contact is defined once below (JSON ContactSubmission + optional SMTP).
# Do not add a second form-based handler — FastAPI would register both.
@app.post("/api/keys")
async def create_api_key(request: Request):
    """Create an API key for the authenticated user. Tier comes from their plan."""
    from verify_portal.tier_gating import features_for_plan

    try:
        body = await request.json()
    except Exception:
        body = {}
    name = (body.get("name") or "default").strip()[:64] or "default"
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    init_billing_columns(storage_dir)
    token = auth_module.extract_token(request)
    user = auth_module.verify_token(storage_dir, token) if token else None
    if not user:
        raise HTTPException(status_code=401, detail="Sign in required to create an API key.")

    tier = auth_module.normalize_plan(get_user_plan(storage_dir, user["id"]))
    feats = features_for_plan(tier)
    if not feats.get("api_keys"):
        raise HTTPException(
            status_code=402,
            detail="API keys require a paid plan. Upgrade at /pricing.",
        )

    db = _init_api_keys_store()
    existing = db.execute(
        "SELECT COUNT(*) AS c FROM api_keys WHERE active = 1 AND user_id = ?",
        (user["id"],),
    ).fetchone()["c"]
    limit = feats.get("api_key_limit")
    if limit is not None and existing >= int(limit):
        raise HTTPException(
            status_code=402,
            detail=f"Your {feats.get('label', tier)} plan allows {limit} API key(s). Upgrade at /pricing for more.",
        )

    api_key = "epi_" + secrets.token_hex(24)
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    now = time.time()
    db.execute(
        "INSERT INTO api_keys (key_hash, tier, name, created_at, last_used_at, active, user_id) VALUES (?, ?, ?, ?, 0, 1, ?)",
        (key_hash, tier, name, now, user["id"]),
    )
    db.commit()
    _api_keys[key_hash] = (tier, name, now)
    return JSONResponse(content={
        "api_key": api_key,
        "key": api_key,
        "tier": tier,
        "name": name,
        "note": "Store this key securely. It will not be shown again.",
    })


@app.get("/api/keys")
async def list_api_keys(request: Request):
    """List the authenticated user's active API keys (hashed)."""
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    token = auth_module.extract_token(request)
    user = auth_module.verify_token(storage_dir, token) if token else None
    if not user:
        raise HTTPException(status_code=401, detail="Sign in required.")

    db = _init_api_keys_store()
    rows = db.execute(
        """
        SELECT key_hash, tier, name, created_at, last_used_at
        FROM api_keys
        WHERE active = 1 AND user_id = ?
        ORDER BY created_at DESC
        """,
        (user["id"],),
    ).fetchall()
    return JSONResponse(content={
        "keys": [
            {
                "key_hash": r["key_hash"][:16] + "...",
                "tier": r["tier"],
                "name": r["name"],
                "created_at": r["created_at"],
                "last_used_at": r["last_used_at"] or None,
            }
            for r in rows
        ]
    })


def _client_ip_for_limit(request: Request) -> str:
    """Best-effort client IP for rate limiting behind proxies.

    cf-connecting-ip / x-real-ip are trusted only when the request came
    through our Cloudflare proxy (epilabs.org host). Direct requests
    (e.g. onrender.com) can spoof those headers, so for them use
    X-Forwarded-For peeled by EPI_TRUSTED_PROXY_COUNT, else the direct peer.
    """
    host = (request.headers.get("host") or "").split(":")[0].lower()
    if host in ("epilabs.org", "www.epilabs.org"):
        client_ip = request.headers.get("cf-connecting-ip") or request.headers.get("x-real-ip")
        if client_ip:
            return client_ip
    xff = request.headers.get("x-forwarded-for")
    if xff:
        # XFF is "client, proxy1, proxy2" — first is most spoofable, last is closest to trusted proxy
        # Use EPI_TRUSTED_PROXY_COUNT to peel trusted proxies (default 1 for Render/Cloudflare)
        try:
            trusted = int(os.getenv("EPI_TRUSTED_PROXY_COUNT", "1"))
        except Exception:
            trusted = 1
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            if trusted >= len(parts):
                return parts[0]
            return parts[-trusted] if trusted > 0 else parts[-1]
    return request.client.host if request.client else "unknown"


@app.post("/api/verify")
async def verify(
    request: Request,
    file: UploadFile = File(...),
    aiuc1: bool = True,
) -> JSONResponse:
    """
    Verify an uploaded .epi file.

    Args:
        file: The .epi artifact to verify.
        aiuc1: Include AIUC-1 trust domain mapping (default true).

    Returns:
        JSON verification report with optional AIUC-1 mapping and signed attestation.
    """
    # Rate limiting — shared proxy-aware helper (cf-connecting-ip only
    # trusted via Cloudflare; XFF peeled by EPI_TRUSTED_PROXY_COUNT).
    client_ip = _client_ip_for_limit(request)
    # Quotas (simplest path first):
    # 1) API key → monthly plan limit
    # 2) Signed-in session (Pro/Team/Enterprise) → monthly plan limit by user
    # 3) Anonymous → free IP day-cap
    key_rec = _load_api_key_record(request)
    if key_rec:
        tier = key_rec["tier"]
        limit = get_rate_limit(tier)  # None = unlimited
        if not _increment_and_check_usage(key_rec["key_hash"], limit=limit):
            cap_txt = "∞" if limit is None else f"{limit:,}"
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Monthly verification limit reached ({cap_txt}). "
                    "Upgrade at /pricing or try again next month."
                ),
            )
        try:
            db = _init_api_keys_store()
            db.execute(
                "UPDATE api_keys SET last_used_at = ? WHERE key_hash = ?",
                (time.time(), key_rec["key_hash"]),
            )
            db.commit()
        except Exception:
            pass
    else:
        storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
        token = auth_module.extract_token(request)
        user = auth_module.verify_token(storage_dir, token) if token else None
        if user:
            init_billing_columns(storage_dir)
            plan = auth_module.normalize_plan(get_user_plan(storage_dir, user["id"]))
            from verify_portal.tier_gating import PLAN_RANK

            if PLAN_RANK.get(plan, 0) >= PLAN_RANK.get("hosted", 1):
                limit = get_rate_limit(plan)
                user_bucket = "user:" + hashlib.sha256(
                    str(user["id"]).encode()
                ).hexdigest()
                if not _increment_and_check_usage(user_bucket, limit=limit):
                    cap_txt = "∞" if limit is None else f"{limit:,}"
                    raise HTTPException(
                        status_code=429,
                        detail=(
                            f"Monthly verification limit reached ({cap_txt}). "
                            "Upgrade at /pricing or try again next month."
                        ),
                    )
            elif not _check_rate_limit(client_ip):
                raise HTTPException(
                    status_code=429,
                    detail="Free limit reached. Upgrade at /pricing for more online checks.",
                )
        elif not _check_rate_limit(client_ip):
            raise HTTPException(
                status_code=429,
                detail="Free limit reached. Sign in at /account, or run: epi verify offline.",
            )

    # Validate file extension
    if not file.filename or not file.filename.endswith(".epi"):
        raise HTTPException(status_code=400, detail="File must have .epi extension")

    # Check Content-Length header first to reject oversized uploads early
    MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail=f"File too large. Max {MAX_UPLOAD_BYTES // (1024*1024)} MB.")
        except ValueError:
            pass

    # Stream to temp file in 64KB chunks - never buffer entire upload in RAM
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".epi", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            total = 0
            while chunk := await file.read(1024 * 64):
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"File too large. Max {MAX_UPLOAD_BYTES // (1024*1024)} MB.")
                tmp.write(chunk)

        report = _run_verification(tmp_path, aiuc1=aiuc1)
        return JSONResponse(content=report)
    except HTTPException:
        raise
    except Exception as exc:
        import logging

        logging.getLogger(__name__).exception("Verification failed")
        raise HTTPException(
            status_code=500,
            detail="The check could not be finished. Check the file on your own computer with: epi verify",
        ) from exc
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _load_public_registry_keys() -> frozenset[str]:
    """Hex keys listed in EPI Labs' *public* registry.

    This is informational only. It is the operator's list of keys it has
    published, not a pin chosen by the person verifying the file. Merging it
    into the trust directory would turn the vendor's registry into every
    visitor's trust decision — exactly what a hosted verifier must not do.
    """
    registry_path = STATIC_DIR / ".well-known" / "epi-trust-registry.json"
    if not registry_path.exists():
        return frozenset()
    try:
        data = json.loads(registry_path.read_text(encoding="utf-8"))
        trusted = data.get("trusted_keys", {})
        if not isinstance(trusted, dict):
            return frozenset()
        return frozenset(str(k).strip().lower() for k in trusted)
    except Exception:
        return frozenset()


def _user_trusted_keys_dir() -> Path:
    """The verifier's own pins (env override or ~/.epi/trusted_keys)."""
    env_dir = os.environ.get("EPI_TRUSTED_KEYS_DIR")
    return Path(env_dir) if env_dir else Path.home() / ".epi" / "trusted_keys"


def _run_verification(epi_file: Path, aiuc1: bool = True) -> dict:
    """Run the full EPI verification pipeline."""
    public_registry_keys = _load_public_registry_keys()
    try:
        registry = TrustRegistry(trusted_keys_dir=_user_trusted_keys_dir())
    except Exception:
        registry = TrustRegistry()
    manifest = None
    integrity_ok = False
    signature_valid = None
    signer_name = None
    mismatches = {}
    steps: list[dict] = []
    # Structural + integrity
    try:
        manifest = EPIContainer.read_manifest(epi_file)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Cannot read manifest: {exc}")

    integrity_ok, mismatches = EPIContainer.verify_integrity(epi_file)

    # Load steps for forensic checks
    sequence_ok = True
    completeness_ok = True
    chain_ok = True
    chain_breaks = []
    seq_comp_gaps = []
    step_count_ok = True
    transparency_ok = None

    try:
        import hashlib as _hashlib
        steps = EPIContainer.read_steps(epi_file)

        if steps:
            indices = [s.get("index", 0) for s in steps]
            sequence_ok = (
                (indices[0] == 0)
                and all(indices[i] == indices[i - 1] + 1 for i in range(1, len(indices)))
                if indices else True
            )
            times = []
            for s in steps:
                t_ns = s.get("content", {}).get("timestamp_ns")
                times.append(t_ns if t_ns is not None else s.get("timestamp", ""))
            is_time_monotonic = (
                all(times[i] >= times[i - 1] for i in range(1, len(times))) if times else True
            )
            sequence_ok = sequence_ok and is_time_monotonic
            from epi_cli.verify import _audit_step_sequence_completeness, _verify_step_chain
            seq_comp_ok, seq_comp_gaps = _audit_step_sequence_completeness(steps)
            completeness_ok = seq_comp_ok
            chain_ok, chain_breaks = _verify_step_chain(
                steps, spec_version=getattr(manifest, "spec_version", None)
            )
            actual_step_count = len(steps)
            claimed_step_count = manifest.total_steps
            if claimed_step_count is not None:
                step_count_ok = actual_step_count == claimed_step_count
    except Exception as _forensic_err:
        # Fail closed. A forensic pass that could not run is not a pass:
        # leaving chain_ok/step_count_ok at their optimistic defaults
        # would let a malformed steps.jsonl verify cleanly.
        import logging
        logging.getLogger(__name__).warning(
            "Step forensics failed (fail-closed): %s", _forensic_err
        )
        chain_ok = False
        step_count_ok = False
        completeness_ok = False
        chain_breaks = [f"forensics could not run: {_forensic_err}"]
        seq_comp_gaps = [f"forensics could not run: {_forensic_err}"]

    integrity_ok = integrity_ok and chain_ok and step_count_ok

    # Signature verification
    if manifest.signature:
        signature_valid, signer_name, _ = verify_embedded_manifest_signature(manifest)
    else:
        signature_valid = None
        signer_name = None

    # SCITT receipt check — full cryptographic verification
    transparency_ok = None
    try:
        from epi_core.scitt import (
            extract_scitt_artifacts,
            verify_scitt_receipt,
            verify_scitt_statement,
        )
        stmt_bytes, rcpt_bytes, scitt_gov = extract_scitt_artifacts(epi_file)
        if stmt_bytes and rcpt_bytes and scitt_gov:
            # 1. Verify statement structure and payload hash match
            verify_scitt_statement(stmt_bytes, manifest, public_key_bytes=None)

            # 2. Load SCITT service public key
            service_pub_key = _load_scitt_service_public_key()
            if service_pub_key:
                # 3. Verify receipt signature cryptographically
                verify_scitt_receipt(rcpt_bytes, stmt_bytes, service_pub_key)
                transparency_ok = True
            else:
                # Service key unavailable — no cryptographic proof, mark MISSING not PASS
                transparency_ok = None
        elif stmt_bytes or rcpt_bytes:
            transparency_ok = False
    except Exception:
        transparency_ok = False

    # Build report
    report = create_verification_report(
        integrity_ok=integrity_ok,
        signature_valid=signature_valid,
        signer_name=signer_name,
        mismatches=mismatches,
        manifest=manifest,
        trusted_registry=registry,
        sequence_ok=sequence_ok,
        completeness_ok=completeness_ok,
        chain_ok=chain_ok,
        transparency_ok=transparency_ok,
    )
    apply_policy(report, VerificationPolicy.STANDARD)

    # Public registry is an annotation, never a trust decision. The
    # vendor listing a key must not read as "the verifier pinned it".
    if manifest is not None and getattr(manifest, "public_key", None):
        listed = manifest.public_key.strip().lower() in public_registry_keys
        identity = report.get("identity")
        if isinstance(identity, dict):
            identity["public_registry_listed"] = listed
            if listed and identity.get("status") != "KNOWN":
                identity["public_registry_note"] = (
                    "This key is listed in EPI Labs' public registry. That is "
                    "the operator's list, not your pin — pin the key yourself "
                    "(epi keys trust) to mark it KNOWN."
                )

    # AIUC-1 mapping
    if aiuc1:
        aiuc1_statuses = map_verification_to_aiuc1(report, manifest=manifest, steps=steps)
        report["aiuc1"] = aiuc1_summary(aiuc1_statuses)

    # Signed attestation
    attestation_payload = {
        "verified_at": datetime.now(UTC).isoformat(),
        "workflow_id": str(manifest.workflow_id),
        "trust_level": report.get("trust_level", "NONE"),
        "integrity": report["summary"].get("integrity", "FAILED"),
        "identity": report["identity"].get("status", "UNKNOWN"),
        "transparency": report["summary"].get("transparency", "MISSING"),
        "aiuc1_overall": report.get("aiuc1", {}).get("overall", "N/A"),
    }
    attestation_sig = _sign_attestation(attestation_payload)
    if attestation_sig:
        report["attestation"] = {
            "payload": attestation_payload,
            "signature": f"ed25519:epilabs:{attestation_sig}",
            "did": "did:web:epilabs.org",
        }

    return report


# Directory-based pages (verify / single-case epi-viewer live under subfolders).
# Explicit routes avoid StaticFiles trailing-slash redirect surprises.
# Hosted multi-case Decision Ops (/viewer/) was removed — redirect to verify.

@app.get("/verify")
async def verify_html_page():
    return FileResponse(STATIC_DIR / "verify" / "index.html")


@app.get("/viewer")
async def viewer_legacy_redirect():
    return RedirectResponse(url="/verify/", status_code=301)


@app.get("/viewer/")
async def viewer_legacy_slash_redirect():
    return RedirectResponse(url="/verify/", status_code=301)


@app.get("/epi-viewer")
async def epi_viewer_redirect():
    return RedirectResponse(url="/epi-viewer/")


@app.get("/epi-viewer/")
async def epi_viewer_page():
    epi_viewer_index = STATIC_DIR / "epi-viewer" / "index.html"
    if epi_viewer_index.exists():
        return FileResponse(epi_viewer_index)
    raise HTTPException(status_code=404, detail="EPI viewer not found")

@app.get("/scitt")
async def scitt_page():
    return _static_page("scitt")

app.include_router(share_router)
app.include_router(blog_router)
app.include_router(billing_router)


# ── Tier-gated endpoints (must be BEFORE static mount) ──

@app.get("/api/plan/features")
async def plan_features(request: Request):
    from verify_portal.tier_gating import features_for_plan

    plan = effective_plan(request)
    feats = features_for_plan(plan)
    usage = None
    key_rec = _load_api_key_record(request)
    if key_rec:
        usage = {
            "used": _get_usage_count(key_rec["key_hash"]),
            "limit": get_rate_limit(plan),
            "key_tier": key_rec["tier"],
        }
    else:
        # Sum usage across user's keys + browser (session) bucket
        storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
        token = auth_module.extract_token(request)
        user = auth_module.verify_token(storage_dir, token) if token else None
        if user:
            db = _init_api_keys_store()
            rows = db.execute(
                "SELECT key_hash FROM api_keys WHERE active = 1 AND user_id = ?",
                (user["id"],),
            ).fetchall()
            user_bucket = "user:" + hashlib.sha256(str(user["id"]).encode()).hexdigest()
            used = sum(_get_usage_count(r["key_hash"]) for r in rows) + _get_usage_count(
                user_bucket
            )
            usage = {"used": used, "limit": get_rate_limit(plan), "keys": len(rows)}
    return {
        "plan": plan,
        "features": feats,
        "rate_limit": get_rate_limit(plan),
        "label": feats.get("label", plan),
        "usage": usage,
    }


@app.get("/api/usage")
async def usage_summary(request: Request):
    """Hosted verification usage for the signed-in user (all active keys this month)."""
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    token = auth_module.extract_token(request)
    user = auth_module.verify_token(storage_dir, token) if token else None
    if not user:
        raise HTTPException(status_code=401, detail="Sign in required.")
    init_billing_columns(storage_dir)
    plan = auth_module.normalize_plan(get_user_plan(storage_dir, user["id"]))
    limit = get_rate_limit(plan)
    db = _init_api_keys_store()
    rows = db.execute(
        "SELECT key_hash, name, tier FROM api_keys WHERE active = 1 AND user_id = ?",
        (user["id"],),
    ).fetchall()
    per_key = [
        {
            "name": r["name"],
            "tier": r["tier"],
            "used": _get_usage_count(r["key_hash"]),
        }
        for r in rows
    ]
    user_bucket = "user:" + hashlib.sha256(str(user["id"]).encode()).hexdigest()
    session_used = _get_usage_count(user_bucket)
    total = sum(k["used"] for k in per_key) + session_used
    return {
        "plan": plan,
        "limit": limit,
        "used": total,
        "session_used": session_used,
        "keys": per_key,
        "scitt": bool(features_for_plan_safe(plan).get("scitt")),
    }


def features_for_plan_safe(plan: str) -> dict:
    from verify_portal.tier_gating import features_for_plan

    return features_for_plan(plan)


@app.post("/api/admin/set-plan")
async def admin_set_plan(request: Request):
    """Set a user's plan without Paddle (QA / manual Pro enablement).

    Header: X-Admin-Key: $EPI_ADMIN_API_KEY
    Body: {"plan": "pro", "email": "..."} or {"plan": "pro", "user_id": "..."}
    """
    _require_admin_key(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    plan = auth_module.normalize_plan(body.get("plan") or "free")
    email = (body.get("email") or "").strip() or None
    user_id = (body.get("user_id") or "").strip() or None
    if not email and not user_id:
        raise HTTPException(status_code=400, detail="Provide email or user_id.")
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    init_billing_columns(storage_dir)
    ok = auth_module.set_user_plan(
        storage_dir, plan=plan, email=email, user_id=user_id
    )
    if not ok:
        raise HTTPException(status_code=404, detail="User not found.")
    # Sync API key tiers for this user
    db = _init_api_keys_store()
    uid = user_id
    if not uid and email:
        try:
            from verify_portal.db import connect_auth

            conn = connect_auth(storage_dir)
            row = conn.execute(
                "SELECT id FROM users WHERE lower(email) = lower(?)", (email,)
            ).fetchone()
            conn.close()
            if row:
                uid = row["id"] if not isinstance(row, tuple) else row[0]
        except Exception:
            uid = None
    if uid:
        db.execute(
            "UPDATE api_keys SET tier = ? WHERE user_id = ? AND active = 1",
            (plan, uid),
        )
        db.commit()
    # refresh memory cache
    global _api_keys
    _api_keys.clear()
    _init_api_keys_store()
    return {"ok": True, "plan": plan, "email": email, "user_id": uid}


@app.post("/api/reports/pdf")
async def generate_pdf_report(request: Request):
    """Hosted PDF is not implemented. Annex PDF is free in the CLI.

    Kept as an explicit 501 so clients are not sold a fake success response.
    """
    raise HTTPException(
        status_code=501,
        detail=(
            "Hosted PDF reports are not available. "
            "Generate Annex PDF offline with: epi annex report --format pdf. "
            "See /pricing — paid plans cover hosted verify volume, API keys, and remote SCITT only."
        ),
    )


# ── SCITT gate already defined at app level above the scitt_router include


# --- Telemetry ingestion endpoints ---
# These mirror the gateway's /api/telemetry endpoints so the hosted
# verify portal can receive opt-in telemetry and pilot signups.

_VERIFY_TELEMETRY_ENABLED = str(
    os.getenv("EPI_VERIFY_TELEMETRY_ENABLED", "true")
).strip().lower() not in {"0", "false", "no", "off"}


def _append_telemetry_record(filename: str, payload: dict[str, Any]) -> Path:
    telemetry_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data")) / "telemetry"
    telemetry_dir.mkdir(parents=True, exist_ok=True)
    output = telemetry_dir / filename
    record = {"ts": datetime.now(UTC).isoformat(), "payload": payload}
    with output.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")
    return output


@app.post("/api/telemetry/events", status_code=202)
async def telemetry_event(payload: dict[str, Any]):
    """Receive an anonymous telemetry event from opted-in clients."""
    if not _VERIFY_TELEMETRY_ENABLED:
        raise HTTPException(status_code=404, detail="Telemetry ingestion is not enabled.")
    try:
        normalized = validate_event_payload(payload)
        _append_telemetry_record("events.jsonl", normalized)
        return {"ok": True, "status": "accepted"}
    except TelemetryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Internal Server Error") from exc


@app.post("/api/telemetry/pilot-signups", status_code=202)
async def telemetry_pilot_signup(payload: dict[str, Any]):
    """Receive a pilot signup linked to an opted-in install."""
    if not _VERIFY_TELEMETRY_ENABLED:
        raise HTTPException(status_code=404, detail="Telemetry ingestion is not enabled.")
    try:
        normalized = validate_pilot_signup_payload(payload)
        _append_telemetry_record("pilot_signups.jsonl", normalized)
        return {"ok": True, "status": "accepted"}
    except TelemetryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Internal Server Error") from exc


# --- Admin telemetry dashboard endpoints ---

def _require_admin_key(request: Request) -> None:
    expected = os.getenv("EPI_ADMIN_API_KEY", "")
    if not expected:
        raise HTTPException(status_code=403, detail="Admin access is not configured.")
    provided = request.headers.get("X-Admin-Key")
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Invalid admin key.")


@app.get("/api/admin/telemetry/metrics")
async def admin_telemetry_metrics(request: Request):
    """Return aggregated telemetry metrics for the admin dashboard."""
    _require_admin_key(request)
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    return telemetry_metrics.compute_telemetry_metrics(storage_dir)


# --- GitHub OAuth login endpoints ---

@app.get("/api/auth/github/start")
async def github_auth_start(
    state: str = Query(..., description="Opaque state used to correlate the callback"),
    redirect_uri: str | None = Query(None, description="Where to send the token after login (CLI only)"),
):
    """Redirect the browser to GitHub OAuth authorization."""
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    auth_module.init_auth_db(storage_dir)
    url = auth_module.start_github_oauth(storage_dir, state=state, redirect_uri=redirect_uri)
    return RedirectResponse(url, status_code=302)


@app.get("/api/auth/github/callback")
async def github_auth_callback(
    code: str | None = Query(None),
    state: str | None = Query(None),
    error: str | None = Query(None),
    error_description: str | None = Query(None),
):
    """GitHub OAuth callback. Issues a bearer token, sets cookie, redirects to frontend."""
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    auth_module.init_auth_db(storage_dir)
    # error_description unused but accepted so GitHub query strings don't 422
    _ = error_description
    return await auth_module.handle_github_callback(
        storage_dir, code=code, state=state, error=error
    )


@app.get("/api/auth/me")
async def auth_me(request: Request):
    """Return the authenticated user for a bearer token or session cookie."""
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    auth_module.init_auth_db(storage_dir)
    token = auth_module.extract_token(request)
    user = auth_module.verify_token(storage_dir, token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired session. Please sign in again.")
    plan = get_user_plan(storage_dir, user["id"])
    return auth_module.user_public_dict(user, plan)


@app.post("/api/auth/session")
async def auth_session(request: Request):
    """Establish/refresh session after OAuth hash handoff (sets cookie, returns user)."""
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    auth_module.init_auth_db(storage_dir)
    token = auth_module.extract_token(request)
    if not token:
        try:
            body = await request.json()
            token = (body.get("token") or "").strip()
        except Exception:
            token = ""
    return auth_module.session_from_token(storage_dir, token or None)


@app.post("/api/auth/logout")
async def auth_logout(request: Request):
    """Revoke the current bearer token and clear the session cookie."""
    storage_dir = Path(os.environ.get("EPI_STORAGE_DIR", "./data"))
    token = auth_module.extract_token(request)
    return auth_module.logout_response(storage_dir, token)


@app.get("/api/auth/status")
async def auth_status():
    """Lightweight readiness for keep-warm and client health checks."""
    from verify_portal.db import db_status

    configured = bool(os.getenv("GITHUB_CLIENT_ID") and os.getenv("GITHUB_CLIENT_SECRET"))
    db = db_status()
    return {
        "ok": True,
        "oauth_configured": configured,
        "service": "epi-verify-portal",
        "db_backend": db.get("backend"),
        "db_durable": db.get("durable"),
        "turso_configured": db.get("turso_configured"),
        "turso_url_present": db.get("turso_url_present"),
        "turso_token_present": db.get("turso_token_present"),
        "turso_host_hint": db.get("turso_host_hint"),
        "hint": (
            "Set TURSO_DATABASE_URL + TURSO_AUTH_TOKEN on this Render service, then Manual Deploy."
            if not db.get("turso_configured")
            else "Turso durable auth is active."
        ),
    }


# --- Contact Form Endpoint (single route; accepts JSON or form) ---
class ContactSubmission(BaseModel):
    name: str
    email: str
    company: str = ""
    tier: str = ""
    use_case: str = ""


@app.post("/api/contact")
async def submit_contact(request: Request):
    """Receive contact form submissions (JSON body or form fields) and forward to admin."""
    content_type = (request.headers.get("content-type") or "").lower()
    data: dict = {}
    if "application/json" in content_type:
        try:
            body = await request.json()
            if isinstance(body, dict):
                data = body
        except Exception:
            data = {}
    else:
        try:
            form = await request.form()
            data = {k: str(form.get(k) or "") for k in ("name", "email", "company", "tier", "use_case")}
        except Exception:
            data = {}

    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip()
    if not name or not email:
        raise HTTPException(status_code=422, detail="name and email are required")

    submission = ContactSubmission(
        name=name,
        email=email,
        company=str(data.get("company") or ""),
        tier=str(data.get("tier") or ""),
        use_case=str(data.get("use_case") or ""),
    )
    import logging as _logging
    _logging.getLogger("epi.contact").info(
        f"CONTACT | {submission.tier} | {submission.name} ({submission.email}) "
        f"from {submission.company}: {submission.use_case[:200]}"
    )

    smtp_host = os.getenv("SMTP_HOST", "")
    if smtp_host:
        _send_contact_email(submission)

    # Durable first: Turso when configured, else local SQLite. The disk
    # fallback below only runs if the DB write fails, so a Render restart
    # cannot silently drop a lead.
    stored = False
    try:
        contact_store.save_submission(submission)
        stored = True
    except Exception as exc:
        print(f"[epi] contact store write failed: {exc}")

    if not stored:
        log_dir = Path("contact_submissions")
        log_dir.mkdir(exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        safe = submission.name.replace(" ", "_")
        log_file = log_dir / f"{ts}_{safe}.json"
        log_file.write_text(submission.model_dump_json(indent=2), encoding="utf-8")

    return {
        "status": "ok",
        "message": "Thank you for your inquiry. We will respond within 1 business day.",
    }

def _send_contact_email(submission: ContactSubmission):
    """Send contact form data via SMTP with SendGrid fallback."""
    import smtplib
    from email.mime.text import MIMEText
    
    body = f"""New EPI Inquiry

Plan: {submission.tier}
Name: {submission.name}
Email: {submission.email}
Company: {submission.company}

Use Case:
{submission.use_case}
"""
    msg = MIMEText(body)
    msg["Subject"] = f"EPI Contact: {submission.tier} - {submission.company}"
    msg["From"] = os.getenv("SMTP_FROM", "noreply@epilabs.org")
    msg["To"] = os.getenv("SMTP_TO", "mohdibrahim@epilabs.org")
    
    try:
        # Try SendGrid first if key present
        sg_key = os.getenv("SENDGRID_API_KEY")
        if sg_key:
            import urllib.request, json
            data = json.dumps({
                "personalizations": [{"to": [{"email": os.getenv("SMTP_TO", "mohdibrahim@epilabs.org")}]}],
                "from": {"email": os.getenv("SMTP_FROM", "noreply@epilabs.org")},
                "subject": f"EPI Contact: {submission.tier} - {submission.company}",
                "content": [{"type": "text/plain", "value": body}]
            }).encode()
            req = urllib.request.Request("https://api.sendgrid.com/v3/mail/send", data=data,
                headers={"Authorization": f"Bearer {sg_key}", "Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10)
        else:
            # Fallback SMTP
            smtp_host = os.getenv("SMTP_HOST", "localhost")
            with smtplib.SMTP(smtp_host, int(os.getenv("SMTP_PORT", "587")), timeout=10) as server:
                server.starttls()
                server.login(os.getenv("SMTP_USER", ""), os.getenv("SMTP_PASS", ""))
                server.send_message(msg)
        import logging as _logging
        _logging.getLogger("epi.contact").info("CONTACT email sent successfully")
    except Exception as e:
        import logging as _logging
        _logging.getLogger("epi.contact").warning(
            f"CONTACT email failed (submission saved to disk): {e}"
        )


# --- EPI Share Endpoint ---
@app.post("/api/share")
async def share_epi_file(
    request: Request,
    expires_days: int = Query(7, ge=1, le=30),
):
    """Accept uploaded .epi files and return a hosted share link."""
    import uuid
    import json
    import logging as _logging

    purge_expired_shares()
    client_ip = _client_ip_for_limit(request)
    if not _check_share_upload_limit(client_ip):
        raise HTTPException(429, "Too many share uploads — try again in an hour.")

    body = await request.body()
    filename = request.headers.get("X-EPI-Filename", "untitled.epi")
    
    # Validate size
    max_bytes = 5 * 1024 * 1024
    if len(body) > max_bytes:
        raise HTTPException(413, f"File too large. Max {max_bytes // 1024 // 1024} MB")
    
    # Generate share ID and save
    share_id = uuid.uuid4().hex[:12]
    share_dir = Path("shared_cases")
    share_dir.mkdir(exist_ok=True)
    
    share_path = share_dir / f"{share_id}.epi"
    share_path.write_bytes(body)
    
    # Save metadata
    meta = {
        "share_id": share_id,
        "filename": filename,
        "size": len(body),
        "created_at": datetime.now(UTC).isoformat(),
        "expires_at": (datetime.now(UTC) + timedelta(days=expires_days)).isoformat(),
        "downloads": 0,
    }
    meta_path = share_dir / f"{share_id}.json"
    meta_path.write_text(json.dumps(meta, indent=2))
    
    share_url = f"https://epilabs.org/cases/?id={share_id}"
    _logging.getLogger("epi.share").info(f"SHARE | {share_id} | {filename} | {len(body)} bytes")
    
    return {
        "share_id": share_id,
        "url": share_url,
        "expires_in_days": expires_days,
    }

@app.get("/api/share/{share_id}")
async def download_shared_epi(share_id: str):
    """Download a shared .epi file."""
    share_path = Path(f"shared_cases/{share_id}.epi")
    meta_path = Path(f"shared_cases/{share_id}.json")
    
    if not share_path.exists():
        raise HTTPException(404, "Share not found or expired")

    if meta_path.exists():
        import json
        try:
            if _share_is_expired(json.loads(meta_path.read_text())):
                raise HTTPException(410, "This link has expired")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(410, "This link has expired")
    
    # Update download count
    if meta_path.exists():
        import json
        meta = json.loads(meta_path.read_text())
        meta["downloads"] = meta.get("downloads", 0) + 1
        meta_path.write_text(json.dumps(meta, indent=2))
    
    return FileResponse(
        share_path,
        media_type="application/vnd.epi+zip",
        filename=f"{share_id}.epi",
        headers={"Content-Disposition": f'attachment; filename="{share_id}.epi"'}
    )

@app.get("/api/share/{share_id}/meta")
async def get_share_meta(share_id: str):
    """Get metadata about a shared file."""
    meta_path = Path(f"shared_cases/{share_id}.json")
    if not meta_path.exists():
        raise HTTPException(404, "Share not found or expired")
    try:
        meta = json.loads(meta_path.read_text())
    except Exception:
        raise HTTPException(410, "This link has expired")
    if _share_is_expired(meta):
        raise HTTPException(410, "This link has expired")
    return meta



# Catch-all static mount MUST be last so explicit API and page routes win.
# html=True serves foo.html for /foo when no directory conflict exists.
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
