"""MCP tool implementations (transport-independent).

Pure functions returning JSON-serializable dicts, registered by both the
stdio server (``server.py``) and the Streamable HTTP server (``http.py``.

File delivery: ``epi_seal_record`` returns the artifact bytes as base64
plus filename and SHA-256. A server-side filesystem path is meaningless
to a remote host, so the bytes — not the path — are the primary result.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from epi_mcp.records import SCOPE_NOTE, export_summary, seal_record, verify_artifact

NOT_CAPTURED = [
    "content the caller did not supply",
    "system state not visible to the caller",
    "unobserved external actions",
]

REDACTED_MARKER = "[REDACTED]"


# Step kinds counted as tool activity in seal summaries.
def _trust_command(sealed: dict) -> str | None:
    """`epi keys trust` for this signer. Pinning from a .epi needs the
    fingerprint (epi-recorder >= 4.6.0), so the command carries it."""
    if "filename" not in sealed:
        return None
    try:
        from epi_core.container import EPIContainer
        from epi_core.keys import key_fingerprint

        pk = EPIContainer.read_manifest(Path(sealed["epi_path"])).public_key
        if pk:
            return (
                f"epi keys trust {sealed['filename']} --name <label> "
                f'--fingerprint "{key_fingerprint(pk)}"'
            )
    except Exception:
        pass
    return f"epi keys trust {sealed['filename']} --name <label>"


TOOL_KINDS = {"tool.call", "tool.response"}

# Step kinds counted as artifacts in seal summaries.
ARTIFACT_KINDS = {"artifact.attached", "artifact.produced"}

# Declared omissions are not redactions: they say what was left out, in words.
OMISSION_KIND = "redaction.omitted"


def _count_occurrences(value: Any, marker: str) -> int:
    if isinstance(value, str):
        return value.count(marker)
    if isinstance(value, dict):
        return sum(_count_occurrences(v, marker) for v in value.values())
    if isinstance(value, (list, tuple)):
        return sum(_count_occurrences(v, marker) for v in value)
    return 0


# A seal must never be held hostage by a free public time-stamp service: wait a few seconds, then
# seal without the token and say so. (The local CLI keeps its own longer default.)
os.environ.setdefault("EPI_TSA_TIMEOUT", "3")

# In-process registry of sealed artifacts, so the HTTP layer can serve
# them back as downloads. Maps artifact_id -> absolute .epi path.
ARTIFACTS: dict[str, str] = {}

# Unguessable, expiring capability tokens for human download links. A person
# clicking a link in a chat has no Bearer token, and the artifact can hold a
# whole conversation, so the link carries its own secret instead of a
# guessable id.
DOWNLOAD_TTL_SECONDS = 24 * 3600
_DOWNLOAD_TOKENS: dict[str, tuple[str, float]] = {}


# artifact_id -> expiry (epoch seconds) for files the sealer wrote into its own
# temp directory. Those files can hold a whole conversation, so they are
# deleted when the link expires instead of living on the host forever.
_ARTIFACT_EXPIRY: dict[str, float] = {}
# artifact_id -> (owner hash, size in bytes) for retention-managed files, so one
# caller cannot fill the host's disk.
_ARTIFACT_OWNER: dict[str, tuple[str, int]] = {}
MAX_LIVE_ARTIFACTS_PER_CALLER = 50
MAX_LIVE_BYTES_PER_CALLER = 200 * 1024 * 1024
MAX_LIVE_BYTES_TOTAL = 1024 * 1024 * 1024
_SEAL_DIR_PREFIX = "epi_mcp_seal_"

# Root for operator-chosen output_path values (QA-013). Precedence:
# EPI_MCP_OUTPUT_DIR, then an embedding/test override (_OUTPUT_ROOT, set by
# tests), then $EPI_HOME/output when EPI_HOME is set, else the fixed
# ~/Documents/EPI. The start-up working directory is deliberately NOT used:
# MCP clients start servers in arbitrary folders (the .mcpb bundle folder
# via `uv run --directory`, `/`, $HOME), which would confine writes to the
# wrong place — or, from `/`, not confine them at all. The .mcpb bundle
# passes the user's chosen folder in as EPI_MCP_OUTPUT_DIR (see
# mcp_package/bundle/manifest.json user_config).
_OUTPUT_ROOT: Path | None = None


def _output_dir() -> Path:
    """The folder for sealed files. It may not exist yet."""
    env = os.environ.get("EPI_MCP_OUTPUT_DIR") or ""
    # Someone who keeps the suggested folder in Claude Desktop can arrive here as the bare text
    # "${HOME}/Documents/EPI": Anthropic's bundle library does not fill in a placeholder that is
    # part of a default. Taken as it is, that is a folder called "${HOME}" inside the extension.
    if "${HOME}" in env:
        env = env.replace("${HOME}", str(Path.home()))
    if env and "${" not in env:
        return Path(env).expanduser().resolve()
    if _OUTPUT_ROOT is not None:
        return Path(_OUTPUT_ROOT).expanduser().resolve()
    if os.environ.get("EPI_HOME"):
        return (Path(os.environ["EPI_HOME"]).expanduser() / "output").resolve()
    return (Path.home() / "Documents" / "EPI").resolve()


def _output_root() -> Path:
    root = _output_dir()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def _validate_output_path(output_path: str) -> Path:
    """Resolve an operator output_path inside the output root, or refuse.

    Refuses traversal outside the root, non-.epi suffixes, symlink
    components, and existing non-regular/non-.epi targets. Existing regular
    .epi files are overwritten only by seal_record's own no-overwrite
    renaming downstream.
    """
    root = _output_root()
    raw = Path(output_path)
    lexical = (
        Path(os.path.normpath(root / raw)) if not raw.is_absolute() else Path(os.path.normpath(raw))
    )
    if not lexical.is_relative_to(root):
        raise ValueError(
            f"output_path {output_path!r} escapes the server's output directory ({root}); "
            "choose a path inside it, or set EPI_MCP_OUTPUT_DIR to a different folder."
        )
    if lexical.suffix != ".epi":
        raise ValueError("output_path must end in .epi")
    current = root
    for part in lexical.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(
                f"output_path {output_path!r} contains a symbolic link; refusing to write through it."
            )
    resolved = lexical.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(
            f"output_path {output_path!r} escapes the server's output directory ({root}); "
            "set EPI_MCP_OUTPUT_DIR to change it."
        )
    if resolved.exists() and (resolved.is_symlink() or not resolved.is_file()):
        raise ValueError(f"output_path {output_path!r} exists and is not a regular file.")
    return resolved


def _new_file_in_folder() -> str:
    """A new name in the person's folder for sealed files. OSError when that folder is not usable."""
    import tempfile
    from datetime import datetime

    with tempfile.TemporaryFile(dir=_output_root()):
        pass  # find out now, before anything is sealed
    return str(_validate_output_path(f"sealed-{datetime.now():%Y-%m-%d-%H%M%S}.epi"))


def _sealed_file_in_folder(artifact_id: str) -> str | None:
    """Find a file in the folder by its id, which is the start of the file's SHA-256."""
    try:
        for path in _output_dir().glob("*.epi"):
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()[:16] == artifact_id:
                return str(path)
    except (OSError, RuntimeError):
        pass
    return None


def purge_expired_artifacts(now: float | None = None) -> int:
    """Delete sealed files (and their temp dirs) past their retention. Returns count.

    Tracking is dropped only once the bytes are gone. A failed delete keeps its
    entry so the next sweep retries it: forgetting a file that is still on disk
    would silently break the 24-hour retention the privacy page promises.
    """
    import shutil
    import time

    now = time.time() if now is None else now
    purged = 0
    for aid, expires in list(_ARTIFACT_EXPIRY.items()):
        if expires > now:
            continue
        path = ARTIFACTS.pop(aid, None)
        if path:
            target = Path(path)
            try:
                if target.parent.name.startswith(_SEAL_DIR_PREFIX):
                    shutil.rmtree(target.parent)
                else:
                    target.unlink(missing_ok=True)
            except OSError:
                # Put the entry back: retry on the next sweep rather than orphaning it.
                ARTIFACTS[aid] = path
                continue
        _ARTIFACT_EXPIRY.pop(aid, None)
        _ARTIFACT_OWNER.pop(aid, None)
        purged += 1
    return purged


def sweep_orphaned_seals(max_age_seconds: float = DOWNLOAD_TTL_SECONDS) -> int:
    """Delete leftover seal directories from a previous process. Returns count.

    The artifact registry lives in memory, so a restart loses track of every
    temp directory it wrote. Without this sweep those directories, each holding
    a whole conversation, would never be deleted at all.
    """
    import shutil
    import tempfile
    import time

    root = Path(tempfile.gettempdir())
    if not root.is_dir():
        return 0
    deadline = time.time() - max_age_seconds
    removed = 0
    try:
        candidates = list(root.glob(_SEAL_DIR_PREFIX + "*"))
    except OSError:
        return 0
    for path in candidates:
        try:
            if not path.is_dir() or path.stat().st_mtime > deadline:
                continue
            shutil.rmtree(path)
            removed += 1
        except OSError:
            continue
    return removed


def _no_trusted_timestamp(epi_path: str | Path) -> bool:
    """True when notarization was attempted but produced no RFC 3161 token (service down or slow).

    Only a missing notarization member or an explicit
    ``tsa_token_available=False`` counts. Any other failure to read or
    parse the just-sealed file is unexpected: return False rather than
    warn falsely that the timestamp service did not answer.
    """
    import json as _json

    from epi_core.container import EPIContainer

    if os.environ.get("EPI_NOTARIZE", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    name = "artifacts/notarization/notarization.json"
    try:
        if name not in EPIContainer.list_members(epi_path):
            # No notarization member: no timestamp token was recorded.
            return True
        data = EPIContainer.read_member_bytes(epi_path, name)
    except Exception:
        return False
    try:
        return not _json.loads(data).get("tsa_token_available")
    except Exception:
        return False


def _check_quota(owner: str) -> None:
    """Refuse a new seal when the caller (or the whole server) holds too much live data."""
    mine = [size for o, size in _ARTIFACT_OWNER.values() if o == owner]
    total = sum(size for _, size in _ARTIFACT_OWNER.values())
    if len(mine) >= MAX_LIVE_ARTIFACTS_PER_CALLER or sum(mine) >= MAX_LIVE_BYTES_PER_CALLER:
        raise ValueError(
            "Storage quota reached for this caller. Nothing was sealed. Download your existing "
            "files; the server removes them 24 h after sealing, which frees space."
        )
    if total >= MAX_LIVE_BYTES_TOTAL:
        raise ValueError(
            "The server's temporary storage is full. Nothing was sealed. Try again later."
        )


def artifact_owner(artifact_id: str) -> str | None:
    """Owner hash for a retention-managed artifact, or None when unmanaged."""
    rec = _ARTIFACT_OWNER.get(artifact_id)
    return rec[0] if rec else None


def _issue_download_token(artifact_id: str) -> str:
    import secrets
    import time

    now = time.time()
    for tok, (_, exp) in list(_DOWNLOAD_TOKENS.items()):
        if exp < now:
            del _DOWNLOAD_TOKENS[tok]
    token = secrets.token_urlsafe(24)
    _DOWNLOAD_TOKENS[token] = (artifact_id, now + DOWNLOAD_TTL_SECONDS)
    return token


def download_token_valid(artifact_id: str, token: str | None) -> bool:
    import hmac
    import time

    if not token:
        return False
    rec = _DOWNLOAD_TOKENS.get(token)
    if rec is None or rec[1] < time.time():
        return False
    return hmac.compare_digest(rec[0], artifact_id)


def epi_delete_artifact_tool(artifact_id: str) -> dict[str, Any]:
    """Delete a sealed file this caller owns, before its retention window ends.

    The privacy page promises early deletion on request; this makes it
    self-serve so it does not depend on someone answering email. A caller may
    only delete their own artifact, and a refusal is worded exactly like a miss
    so this cannot be used to discover that someone else's id exists.
    """
    import hashlib
    import shutil

    aid = (artifact_id or "").strip()
    if not aid:
        raise ValueError("Pass the artifact_id returned by epi_seal_record.")
    subject = get_current_subject()
    if subject is None:
        raise PermissionError("Deleting requires an authenticated caller.")

    owner = hashlib.sha256(subject.encode("utf-8")).hexdigest()[:16]
    record = _ARTIFACT_OWNER.get(aid)
    path = ARTIFACTS.get(aid)
    if record is None and subject == "operator" and not (path and Path(path).is_file()):
        path = _sealed_file_in_folder(aid)  # sealed before the last restart, or renamed since
    if path is None and record is None:
        raise ValueError("That sealed file is no longer on the server.")
    if record is not None:
        # Ownership is checked for everyone, operator included (QA-012):
        # the operator's owner hash is sha256("operator")[:16], the same
        # formula used at seal time, so it can still delete its own files.
        if record[0] != owner:
            raise ValueError("That sealed file is no longer on the server.")
    elif subject != "operator":
        # No owner record: a file the operator wrote with its own
        # output_path. Only the operator may delete those.
        raise ValueError("That sealed file is no longer on the server.")

    target = Path(path) if path else None
    own_file = target is not None and not target.parent.name.startswith(_SEAL_DIR_PREFIX)
    if own_file:
        target.unlink(missing_ok=True)
    elif target is not None:
        shutil.rmtree(target.parent)
    ARTIFACTS.pop(aid, None)
    _ARTIFACT_EXPIRY.pop(aid, None)
    _ARTIFACT_OWNER.pop(aid, None)
    return {
        "deleted": True,
        "artifact_id": aid,
        "note": (
            "The file is deleted from this computer. If you made no other copy, it is gone."
            if own_file
            else "The server's copy is gone. A copy you already downloaded is yours and is unaffected."
        ),
    }


def _stable_signer() -> bool:
    import os as _os

    return bool(
        (_os.environ.get("EPI_SIGNING_SEED") or _os.environ.get("EPI_OAUTH_SECRET") or "").strip()
    )


def _resolve_epi_path(epi_path: str) -> str:
    """Accept a sealed artifact_id (as returned by epi_seal_record).

    A file path is accepted only for the local operator (stdio, or a loopback dev server with no
    authentication). Over the network a caller can only name files this server sealed, so the tools
    cannot be pointed at other files on the host.
    """
    key = epi_path.strip()
    if key in ARTIFACTS and Path(ARTIFACTS[key]).is_file():
        return ARTIFACTS[key]
    if get_current_subject() in (None, "operator"):
        if re.fullmatch(r"[0-9a-f]{16}", key) and not Path(epi_path).is_file():
            # Claude Desktop starts this server anew each time, and people rename files.
            # The file is then still in their folder, only this process does not know it.
            found = _sealed_file_in_folder(key)
            if found:
                ARTIFACTS[key] = found
                return found
            raise ValueError(
                "That sealed file is no longer on the server. If the file is on this computer, "
                "pass its path as epi_path."
            )
        if not Path(epi_path).is_file():
            raise ValueError(f"No .epi file at {epi_path}.")
        return epi_path
    if re.fullmatch(r"[0-9a-f]{16}", key):
        raise ValueError(
            "That sealed file is no longer on the server (files are kept for at most 24 hours, "
            "and less if the server restarts)."
        )
    raise ValueError(
        "Pass the artifact_id returned by epi_seal_record. File paths are not accepted over the network."
    )


# Caller identity for the current seal operation. The HTTP layer sets
# this from the verified credential; stdio runs are the server operator.
# Bindings stay honest: a seal is always attributable to someone.
from contextvars import ContextVar as _ContextVar

_current_subject: _ContextVar[str | None] = _ContextVar("epi_mcp_subject", default=None)
_current_identity: _ContextVar[dict | None] = _ContextVar("epi_mcp_identity", default=None)


def get_current_subject() -> str | None:
    """Subject bound to this call, or None for anonymous/operator use."""
    return _current_subject.get()


def _artifact_payload(epi_path: str | Path) -> dict[str, Any]:
    raw = Path(epi_path).read_bytes()
    return {
        "filename": Path(epi_path).name,
        "epi_b64": base64.b64encode(raw).decode("ascii"),
        "size_bytes": len(raw),
    }


# Largest base64 payload returned inline; leaves room under the 1 MiB MCP event limit.
MAX_INLINE_B64 = 700_000
MAX_EVENTS = 5000
MAX_RECORD_BYTES = 8 * 1024 * 1024


def _check_size(events: list[dict[str, Any]]) -> None:
    """Refuse records the host cannot reliably deliver, with a way forward."""
    import json

    if len(events) > MAX_EVENTS:
        raise ValueError(
            f"Too many events ({len(events)} > {MAX_EVENTS}). Seal the conversation in "
            "parts, or send long tool output as fidelity=hash_only with its sha256."
        )
    size = len(json.dumps(events, default=str).encode("utf-8"))
    if size > MAX_RECORD_BYTES:
        raise ValueError(
            f"Record too large ({size // (1024 * 1024)} MB > {MAX_RECORD_BYTES // (1024 * 1024)} MB). "
            "Seal in parts, or send large attachments and tool output as "
            "fidelity=hash_only with their sha256."
        )


def epi_seal_record_tool(
    events: list[dict[str, Any]],
    goal: str = "MCP caller-provided record",
    output_path: str | None = None,
    include_bytes: bool | None = None,
    *,
    local: bool = False,
) -> dict[str, Any]:
    """Seal caller-provided observable events. Returns the file or where it is, + verdicts.

    ``local`` means that the server runs on the person's own computer (stdio, for example
    Claude Desktop). There is nothing to download from, so the file goes into the person's
    folder for sealed files and stays there.

    Sealing requires an authenticated caller: the seal is bound to the
    caller's subject via a per-subject key (auto-created on first use),
    so identity is attributable instead of anonymous server-key LOW.
    """
    from epi_mcp.auth import subject_key

    _check_size(events)
    subject = get_current_subject()
    if subject is None:
        raise PermissionError(
            "Sealing requires an authenticated caller. Anonymous callers "
            "may verify and export, but not seal."
        )
    if subject != "operator" and (os.environ.get("EPI_MCP_PUBLIC_URL") or "").strip():
        # The view and download links carry the file; sending it back as text would only fill the chat
        # model's context (a small chat is over half a megabyte of base64) and can exceed a host's limit.
        include_bytes = False
    if subject != "operator":
        # Choosing where the server writes is for the local operator. A caller over the network
        # gets a server-managed file (which is also what the quota and retention apply to).
        output_path = None
    if include_bytes is None:
        # As text, even a chat of two messages is over 650,000 characters. Claude accepts about
        # 150,000 per answer, so sealing looked broken in Claude Desktop. The file is in the
        # person's folder there, so nobody needs it as text.
        include_bytes = not local
    folder_problem = ""
    if output_path is not None:
        output_path = str(_validate_output_path(output_path))
    elif local:
        try:
            output_path = _new_file_in_folder()
        except (OSError, RuntimeError) as exc:
            reason = getattr(exc, "strerror", None) or exc
            folder_problem = (
                f"The folder for sealed files could not be used ({reason}). The file is in a "
                "temporary folder instead and is deleted after "
                f"{DOWNLOAD_TTL_SECONDS // 3600} hours: copy it to a folder of your own now."
            )
    owner = hashlib.sha256(subject.encode("utf-8")).hexdigest()[:16]
    purge_expired_artifacts()
    if output_path is None:
        _check_quota(owner)
    sealed = seal_record(
        events,
        goal=goal,
        output_path=output_path,
        key_name=subject_key(subject),
        identity=_current_identity.get(),
    )
    sealed["sealed_for_subject"] = owner
    from epi_mcp.idp import describe_identity as _describe

    _who = _describe(_current_identity.get())
    sealed["sealer_identity"] = (
        {
            "verified": True,
            "who": _who.get("email")
            or (f"@{_who['username']}" if _who.get("username") else "")
            or f"account {_who.get('account_id', '')[:8]}",
            "via": _who.get("verified_by"),
            "note": _who["statement"],
        }
        if _who.get("verified")
        else {"verified": False, "note": _who["statement"]}
    )
    check = verify_artifact(sealed["epi_path"])
    sealed["seal_check"] = {
        "integrity_ok": check["integrity_ok"],
        "signature_valid": check["signature_valid"],
        "trust_level": check["trust_level"],
    }
    payload = _artifact_payload(sealed["epi_path"])
    # MCP clients cap a single event at 1 MiB. The file travels as base64 (+33%),
    # so past this size it is not inlined: the download link (and the server path
    # on stdio) carry it instead. Keeps every response deliverable.
    inline = include_bytes and len(payload["epi_b64"]) <= MAX_INLINE_B64
    if inline:
        sealed.update(payload)
    else:
        sealed.update({k: v for k, v in payload.items() if k != "epi_b64"})
        if include_bytes:
            sealed["bytes_omitted"] = (
                "The file is too large to include in this response. "
                "Use download_url (or epi_path when running locally)."
            )
    sealed["artifact_id"] = sealed["sha256"][:16]
    purge_expired_artifacts()
    _epi = Path(sealed["epi_path"]).resolve()
    ARTIFACTS[sealed["artifact_id"]] = str(_epi)
    if output_path is None and _epi.parent.name.startswith(_SEAL_DIR_PREFIX):
        import time as _time

        _ARTIFACT_EXPIRY[sealed["artifact_id"]] = _time.time() + DOWNLOAD_TTL_SECONDS
        _ARTIFACT_OWNER[sealed["artifact_id"]] = (owner, _epi.stat().st_size)
        sealed["retention"] = folder_problem or (
            f"The server keeps this file for at most {DOWNLOAD_TTL_SECONDS // 3600} hours, and then deletes this "
            "file. It is gone earlier if the server restarts, which can be within the hour. "
            "Download it now; after that only your copy exists."
        )
    if not local:
        sealed["download_path"] = f"/artifacts/{sealed['artifact_id']}"
    import os as _os

    _public = "" if local else (_os.environ.get("EPI_MCP_PUBLIC_URL") or "").strip().rstrip("/")
    if _public:
        token = _issue_download_token(sealed["artifact_id"])
        # The capability rides in the URL fragment, not the query string: a
        # fragment is never sent to a server, so it stays out of access logs,
        # proxy logs and Referer headers. The link's page trades it for an
        # HttpOnly cookie (POST /link/<id>), and the file itself is then fetched
        # from a URL that carries no secret.
        sealed["download_url"] = f"{_public}{sealed['download_path']}#k={token}"
        sealed["view_url"] = f"{_public}/view/{sealed['artifact_id']}#k={token}"
        sealed["download_expires_in_seconds"] = DOWNLOAD_TTL_SECONDS
        sealed["share_text"] = (
            f"View: {sealed['view_url']}\n"
            f"Download: {sealed['download_url']}\n"
            f"SHA-256: {sealed['sha256']}\n"
            f"Download it now: the server keeps it for at most {DOWNLOAD_TTL_SECONDS // 3600} hours, "
            "and less if it restarts."
        )
        sealed["how_to_view"] = (
            "Open view_url in any browser to read and check the sealed record now; nothing "
            "needs installing. Use download_url to keep the file. Anyone can also check a "
            "downloaded file by uploading it at https://epilabs.org/verify. Installing "
            "epi-recorder is optional and only needed for command-line checks."
        )
    else:
        sealed["download_url"] = None
        sealed["view_url"] = None
    if local:
        sealed["saved_to"] = sealed["epi_path"]
        sealed["share_text"] = (
            f"Saved on this computer: {sealed['saved_to']}\nSHA-256: {sealed['sha256']}"
        )
        sealed["how_to_view"] = (
            "There is no link: the file is on the user's own computer, at saved_to. To read and "
            "check it, open https://epilabs.org/verify and choose the file. The check runs in the "
            "browser and nothing is uploaded. Anyone who gets the file can do the same."
        )
    sealed["warnings"] = list(sealed.get("fidelity", {}).get("warnings", []))
    if folder_problem:
        sealed["warnings"].insert(0, folder_problem)
    if _no_trusted_timestamp(sealed["epi_path"]):
        sealed["warnings"].append(
            "No trusted timestamp: the public time-stamp service did not answer in time, so this record "
            "carries only the server's own receive time. The signature and hash chain are unaffected."
        )
    sealed["trust_command"] = _trust_command(sealed)
    sealed["signer_stability"] = (
        "stable: signing key is derived from a server seed, so this signer is the same "
        "after restarts and can be pinned with `epi keys trust`"
        if _stable_signer()
        else "not stable: the signing key lives on the server's disk and changes if the "
        "disk is reset, so pinning it will not last. Set EPI_OAUTH_SECRET or EPI_SIGNING_SEED."
    )
    sealed["how_to_verify"] = (
        f"Independent check, no connector needed: {'' if local else 'download the file and '}run "
        f"`epi verify {sealed['filename']}`. Editing any byte makes it fail."
        if "filename" in sealed
        else "Download the file and run `epi verify <file>.epi`."
    )
    sealed["summary_counts"] = summarize_steps(events)
    sealed["sealed_at"] = datetime.now(timezone.utc).isoformat()
    sealed["not_captured"] = NOT_CAPTURED
    return sealed


def get_artifact_path(artifact_id: str) -> Path | None:
    """Resolve a download id to its sealed file, or None."""
    purge_expired_artifacts()
    raw = (artifact_id or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw:
        return None
    hit = ARTIFACTS.get(raw)
    if not hit:
        return None
    path = Path(hit)
    return path if path.is_file() else None


def epi_verify_tool(epi_path: str) -> dict[str, Any]:
    """Verify a sealed file by artifact_id (from epi_seal_record) or server path."""
    epi_path = _resolve_epi_path(epi_path)
    return verify_artifact(epi_path)


def epi_export_summary_tool(epi_path: str, max_steps: int = 50) -> dict[str, Any]:
    """Read back a sealed timeline (artifact_id or server path)."""
    epi_path = _resolve_epi_path(epi_path)
    return export_summary(epi_path, max_steps=max_steps)


def summarize_steps(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Server-computed counts for the sealed summary block.

    Counts are derived from sealed step kinds, never narrated by the
    caller: tool activity, artifacts, and redaction markers.
    """
    from epi_mcp.records import _KIND_ALIASES

    kinds: dict[str, int] = {}
    for step in steps:
        kind = str(step.get("kind", "custom"))
        kind = _KIND_ALIASES.get(kind.strip().lower(), kind)  # same names the sealed record uses
        kinds[kind] = kinds.get(kind, 0) + 1
    redactions = sum(_count_occurrences(s.get("content"), REDACTED_MARKER) for s in steps)
    return {
        "events": len(steps),
        "tool_calls": sum(kinds.get(k, 0) for k in TOOL_KINDS),
        "artifacts": sum(kinds.get(k, 0) for k in ARTIFACT_KINDS),
        "redactions": redactions,
        "omissions_declared": kinds.get(OMISSION_KIND, 0),
        "by_kind": kinds,
    }


def _semantic(timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop per-run sealer metadata (``_epi_*``) so two runs are compared on
    what the caller recorded, not on when each was sealed."""
    out = []
    for step in timeline:
        content = step.get("content")
        if isinstance(content, dict):
            content = {k: v for k, v in content.items() if not str(k).startswith("_epi_")}
        out.append({**step, "content": content})
    return out


def _decisions(timeline: list[dict[str, Any]]) -> list[Any]:
    out = []
    for step in timeline:
        if str(step.get("kind", "")).endswith("decision"):
            content = step.get("content")
            out.append(content.get("decision") if isinstance(content, dict) else content)
    return out


def compare_runs(epi_path_a: str | Path, epi_path_b: str | Path) -> dict[str, Any]:
    """Compare two sealed timelines: deltas, decisions, first divergence.

    Compares sealed records only — never the runs behind them.
    """
    from epi_mcp.records import export_summary

    epi_path_a = _resolve_epi_path(str(epi_path_a))
    epi_path_b = _resolve_epi_path(str(epi_path_b))
    a = export_summary(epi_path_a, max_steps=100000)
    b = export_summary(epi_path_b, max_steps=100000)
    ta, tb = _semantic(a["timeline"]), _semantic(b["timeline"])
    kinds_a = sorted({str(s.get("kind")) for s in ta})
    kinds_b = sorted({str(s.get("kind")) for s in tb})
    decisions_a, decisions_b = _decisions(ta), _decisions(tb)
    first_divergence: int | None = None
    for i, (sa, sb) in enumerate(zip(ta, tb)):
        if sa.get("kind") != sb.get("kind") or sa.get("content") != sb.get("content"):
            first_divergence = i
            break
    if first_divergence is None and len(ta) != len(tb):
        first_divergence = min(len(ta), len(tb))
    return {
        "run_a": {"steps": a["steps_total"], "kinds": kinds_a, "decisions": decisions_a},
        "run_b": {"steps": b["steps_total"], "kinds": kinds_b, "decisions": decisions_b},
        "delta_steps": b["steps_total"] - a["steps_total"],
        "kinds_only_in_b": sorted(set(kinds_b) - set(kinds_a)),
        "kinds_only_in_a": sorted(set(kinds_a) - set(kinds_b)),
        "decisions_match": decisions_a == decisions_b,
        "first_divergence_index": first_divergence,
        "scope_note": "Compares sealed records only, not the runs behind them.",
    }
