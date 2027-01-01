"""
EPI CLI View - Open .epi file in browser viewer.

Extracts the artifact contents, regenerates viewer.html, and opens it in the
default browser. No code execution, all data is pre-rendered JSON.

Features (v2.8.0):
  - Unicode-safe path handling via pathlib
  - Stem resolution picks most recent match
  - Persistent viewer cache (Docker-volume approach) — no temp-file race condition
  - Clear error messages for corrupt/missing files
"""

import hashlib
import os
import shutil
import tempfile
import threading
import time
import webbrowser
import json
import re
import base64
import subprocess
import sys
import importlib.util
import zipfile
from pathlib import Path

import typer
from rich.console import Console

from epi_core.container import EPIContainer, _html_safe_json_dumps
from epi_core.jsonl import iter_jsonl_lines
from epi_core.workspace import RecordingWorkspaceError, create_recording_workspace
from epi_core.trust import create_verification_report, verify_embedded_manifest_signature
from epi_core.viewer_assets import allow_script, inline_viewer_assets, load_viewer_assets

console = Console()

DEFAULT_DIR = Path("epi-recordings")
# Full .epi is inlined for Model A browser Sign & Seal (artifact-bound review).
# Raised from 4 MiB so typical sealed demos + notarization still qualify.
_MAX_INLINE_ARCHIVE_BYTES = 32 * 1024 * 1024


def _print_share_hint() -> None:
    """Show follow-up paths after opening or extracting a case file."""
    console.print("")
    console.print("[bold]Share / review this case file:[/bold]")
    console.print("  [cyan]epi export-html <file.epi>[/cyan] standalone HTML — no install required")
    console.print("  [cyan]epi share <file.epi>[/cyan]       7-day download link anyone can check")
    console.print(
        "  [cyan]https://epilabs.org/verify[/cyan]  browser check, no install (device-local)"
    )


def _resolve_epi_file(name_or_path: str) -> Path:
    """
    Resolve a name or path to an .epi file.

    Resolution order:
    1. Exact path if it exists
    2. Add .epi extension if missing
    3. Look in ./epi-recordings/ directory by exact name
    4. Glob ./epi-recordings/ for stem matches → pick most recent by mtime

    Args:
        name_or_path: User input (name, stem, or full path)

    Returns:
        Resolved Path object

    Raises:
        FileNotFoundError if file cannot be found
    """
    path = Path(name_or_path)

    # 1. Exact path
    if path.exists() and path.is_file():
        return path

    # 2. Try adding .epi extension
    if not str(path).endswith(".epi"):
        with_ext = path.with_suffix(".epi")
        if with_ext.exists():
            return with_ext

    # 3. Try CWD first (for files downloaded from browser / other sources)
    cwd_name = Path.cwd() / path.name
    if cwd_name.exists():
        return cwd_name
    cwd_ext = Path.cwd() / f"{path.stem}.epi"
    if cwd_ext.exists():
        return cwd_ext

    # 4. Try exact name in default directory
    in_default = DEFAULT_DIR / path.name
    if in_default.exists():
        return in_default

    in_default_with_ext = DEFAULT_DIR / f"{path.stem}.epi"
    if in_default_with_ext.exists():
        return in_default_with_ext

    # 4. Glob for stem matches → pick most recent by mtime
    if DEFAULT_DIR.exists():
        stem = path.stem if path.suffix == ".epi" else path.name
        candidates = sorted(
            DEFAULT_DIR.glob(f"{stem}*.epi"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            return candidates[0]

    # Not found
    raise FileNotFoundError(f"Recording not found: {name_or_path}")


def _get_persistent_viewer_dir(epi_path: Path) -> Path:
    """Return a stable cache directory for this .epi file's viewer.

    Inspired by Docker volumes: content persists until explicitly cleared,
    so the browser always has a valid file:// URL regardless of how long
    it takes to render. The directory is keyed by absolute path + mtime,
    so modifying the .epi file automatically regenerates the viewer on
    next open without any manual cleanup.
    """
    try:
        mtime = int(epi_path.stat().st_mtime)
    except Exception:
        mtime = 0
    # MD5 as a cache key for path+mtime, not a security primitive.
    cache_key = hashlib.md5(  # nosec B324
        f"{epi_path.absolute()}|{mtime}".encode(), usedforsecurity=False
    ).hexdigest()[:10]
    from epi_core.paths import view_cache_dir

    cache_dir = view_cache_dir() / f"{epi_path.stem}_{cache_key}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def _make_temp_dir() -> Path | None:
    """Try multiple locations for temp dir creation."""
    try:
        return create_recording_workspace("epi_view_")
    except RecordingWorkspaceError:
        candidates = [
            lambda: Path(tempfile.gettempdir()) / f"epi_view_{id(object())}",
            lambda: Path.cwd() / f".epi_temp_{id(object())}",
        ]
        for make in candidates:
            try:
                p = make()
                p.mkdir(parents=True, exist_ok=True)
                return p
            except Exception:
                continue
        return None


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _find_native_viewer_command(epi_path: Path) -> tuple[list[str], Path] | None:
    """Return a native desktop viewer command when one is available."""
    repo_root = _repo_root()
    viewer_root = repo_root / "epi-viewer"
    file_arg = str(epi_path)

    if sys.platform == "win32":
        packaged = viewer_root / "dist" / "win-unpacked" / "EPI Viewer.exe"
        if packaged.exists():
            return [str(packaged), file_arg], packaged.parent

        dev_electron = viewer_root / "node_modules" / "electron" / "dist" / "electron.exe"
        main_js = viewer_root / "main.js"
        if dev_electron.exists() and main_js.exists():
            return [str(dev_electron), str(main_js), file_arg], viewer_root

    elif sys.platform == "darwin":
        packaged = viewer_root / "dist" / "mac" / "EPI Viewer.app" / "Contents" / "MacOS" / "EPI Viewer"
        if packaged.exists():
            return [str(packaged), file_arg], packaged.parent

        dev_electron = viewer_root / "node_modules" / "electron" / "dist" / "Electron.app" / "Contents" / "MacOS" / "Electron"
        main_js = viewer_root / "main.js"
        if dev_electron.exists() and main_js.exists():
            return [str(dev_electron), str(main_js), file_arg], viewer_root

    else:
        packaged = viewer_root / "dist" / "linux-unpacked" / "epi-viewer"
        if packaged.exists():
            return [str(packaged), file_arg], packaged.parent

        dev_electron = viewer_root / "node_modules" / "electron" / "dist" / "electron"
        main_js = viewer_root / "main.js"
        if dev_electron.exists() and main_js.exists():
            return [str(dev_electron), str(main_js), file_arg], viewer_root

    if importlib.util.find_spec("webview") is not None:
        python_exe = Path(sys.executable)
        viewer_script = repo_root / "epi_viewer.py"
        if viewer_script.exists():
            if sys.platform == "win32":
                pythonw = python_exe.parent / "pythonw.exe"
                launcher = pythonw if pythonw.exists() else python_exe
            else:
                launcher = python_exe
            return [str(launcher), str(viewer_script), file_arg], repo_root

    return None


def _open_native_viewer(epi_path: Path) -> bool:
    """Open `.epi` in a native desktop window when a viewer app is available."""
    launch = _find_native_viewer_command(epi_path)
    if not launch:
        return False

    command, cwd = launch
    popen_kwargs = {
        "cwd": str(cwd),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        creationflags = 0
        creationflags |= getattr(subprocess, "DETACHED_PROCESS", 0)
        creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if creationflags:
            popen_kwargs["creationflags"] = creationflags

    try:
        subprocess.Popen(command, **popen_kwargs)
        return True
    except Exception:
        return False

def _pick_free_localhost_port() -> int | None:
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])
    except OSError:
        return None


def _wait_for_port(port: int, timeout_seconds: float = 15.0, _connect=None) -> bool:
    """Block until something accepts on 127.0.0.1:port (or timeout).

    The viewer server is a cold Python process: imports alone take longer
    than any fixed sleep. Double-click launches (`epi view file.epi`) used to
    open the browser after a flat 0.35 s, so on cold starts Chrome loaded
    ERR_CONNECTION_REFUSED and stayed on the error page. Never open the
    browser at a port that isn't serving yet.

    `_connect` is an injectable stand-in for socket.create_connection (unit
    tests script it: loopback SYNs can be blackholed for seconds on filtered
    Windows hosts, which no real-socket timing test survives deterministically).
    """
    import socket
    import time

    connect = _connect or socket.create_connection
    deadline = time.monotonic() + max(0.5, timeout_seconds)
    while True:
        try:
            with connect(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


_LAST_VIEWER_PROC = None


def _stop_last_viewer_server() -> None:
    """Stop the viewer process started by this command (best effort)."""
    global _LAST_VIEWER_PROC
    proc, _LAST_VIEWER_PROC = _LAST_VIEWER_PROC, None
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _spawn_detached_viewer_server(
    viewer_path: Path,
    *,
    lifetime_seconds: float = 900.0,
) -> str | None:
    """
    Start a background process that serves the viewer over localhost.

    Simple UX: `epi view` opens the browser and returns to the prompt immediately.
    No "leave this window open / press Enter" ceremony.
    """
    port = _pick_free_localhost_port()
    if port is None:
        return None

    directory = viewer_path.parent.resolve()
    filename = viewer_path.name
    url = f"http://127.0.0.1:{port}/{filename}"

    cmd = [
        sys.executable,
        "-m",
        "epi_cli.view_server",
        str(directory),
        str(port),
        str(int(lifetime_seconds)),
    ]

    popen_kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        # Detach so closing the user's PowerShell does not kill the server.
        create_flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        create_flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        create_flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        popen_kwargs["creationflags"] = create_flags
    else:
        popen_kwargs["start_new_session"] = True

    global _LAST_VIEWER_PROC
    try:
        _LAST_VIEWER_PROC = subprocess.Popen(cmd, **popen_kwargs)
    except Exception:
        return None

    # Brief wait so the first browser request does not race bind()
    time.sleep(0.35)
    return url


def _open_in_browser(viewer_path: Path, *, keep_viewer: bool = False) -> bool:
    """Open the viewer; return True only when a browser was actually opened.

    If no browser can be opened, the URL is printed and the viewer server is
    stopped unless the caller asked to keep it. A background server left after
    the command exits is a surprise, not a feature.
    """
    opened = False

    # 1) Detached localhost HTTP (reliable in Edge/Chrome; CLI can exit)
    http_url = _spawn_detached_viewer_server(viewer_path)
    if http_url:
        import urllib.parse

        try:
            port = urllib.parse.urlparse(http_url).port
        except Exception:
            port = None
        server_ready = _wait_for_port(port, timeout_seconds=15.0) if port else False
        if server_ready:
            try:
                opened = bool(webbrowser.open(http_url))
            except Exception:
                opened = False
            if opened:
                console.print(f"[green]Opened viewer[/green]  {http_url}")
            else:
                console.print(
                    "[yellow]No browser was found.[/yellow] "
                    f"The viewer is running at {http_url}"
                )
                console.print("  Open that URL yourself in a browser.")
                if not keep_viewer:
                    _stop_last_viewer_server()
                    console.print("  [dim]The local viewer has been stopped.[/dim]")
        else:
            _stop_last_viewer_server()
            console.print(
                "[yellow]Local viewer server did not start in time; "
                "falling back to opening the file directly.[/yellow]"
            )

    # 2) Windows file association / startfile
    if not opened and sys.platform == "win32":
        try:
            os.startfile(str(viewer_path))  # type: ignore[attr-defined]
            opened = True
            console.print(f"[green]Opened viewer[/green]  {viewer_path}")
        except Exception:
            pass

    # 3) file:// last resort
    if not opened:
        try:
            opened = bool(webbrowser.open(viewer_path.as_uri()))
            if opened:
                console.print(f"[green]Opened viewer[/green]  {viewer_path}")
        except Exception:
            pass

    if not opened:
        console.print("[yellow]Could not open the browser automatically.[/yellow]")
        console.print(f"  Open this file yourself: {viewer_path}")
        console.print("  Or check the artifact in a browser: https://epilabs.org/verify")
        console.print("  [dim](device-local; `epi verify` stays authoritative)[/dim]")
    return opened


def _cleanup_after_delay(temp_dir: Path, delay_seconds: float = 30.0) -> None:
    """
    Remove a temp directory after a delay (gives browser time to load).

    Uses a non-daemon thread so the process stays alive long enough for the
    browser to fully load the HTML file before cleanup, even when launched
    from Windows Explorer via double-click (where the process would otherwise
    exit immediately after opening the browser).
    """
    def _do_cleanup():
        time.sleep(delay_seconds)
        shutil.rmtree(temp_dir, ignore_errors=True)

    cleanup_thread = threading.Thread(target=_do_cleanup, daemon=False)
    cleanup_thread.start()


def _build_viewer_context(epi_path: Path) -> dict:
    """Build verification context for the extracted viewer."""
    manifest = EPIContainer.read_manifest(epi_path)
    # In two parts, because the page has a line of its own for the steps.
    parts_ok, mismatches = EPIContainer.verify_members(epi_path)
    step_check = EPIContainer.check_steps(epi_path, manifest)

    signature_valid, signer_name, _sig_message = verify_embedded_manifest_signature(manifest)

    report = create_verification_report(
        integrity_ok=parts_ok and step_check.fit_the_seal,
        signature_valid=signature_valid,
        signer_name=signer_name,
        mismatches=mismatches,
        manifest=manifest,
        **step_check.facts(),
    )
    report["viewer_version"] = getattr(manifest, "viewer_version", None)
    # This context comes from the CLI's own verification of the file on disk,
    # so it IS bound to the signed manifest. The viewer uses this flag to
    # decide whether it may paint a verdict: a double-clicked polyglot file
    # has no such context and must show "not verified here" instead of green.
    report["authoritative"] = True
    # Same rule as `epi verify --require-human-approval`. The viewer must not
    # re-implement it: green is painted only when this says a pinned approver
    # signed, and the requirement is met.
    try:
        from epi_core.review import verify_human_approvals

        report["human_approval"] = verify_human_approvals(epi_path)
    except Exception as exc:  # never break opening the viewer over this
        report["human_approval"] = {
            "status": "none",
            "requirement_met": False,
            "approvals": [],
            "requests": [],
            "detail": f"human approval not evaluated: {exc}",
        }
    # The same for decisions people signed before an action ran.
    try:
        from epi_core.pre_action import analyze

        report["pre_action"] = analyze(
            EPIContainer.read_steps(epi_path), sealing_key=getattr(manifest, "public_key", None)
        )
    except Exception:  # never break opening the viewer over this
        pass
    # T4-S4: inject key_binding so the viewer can label contents-only timestamps.
    # _build_timestamps_block is expensive; read imprinted_public_key directly.
    try:
        from epi_core.container import EPIContainer as _EPI

        _notar = _EPI.read_member_json(epi_path, "artifacts/notarization/notarization.json")
        if isinstance(_notar, dict):
            _imp_key = _notar.get("imprinted_public_key")
            _has_tsa = bool(_notar.get("tsa_token_available") or _notar.get("tsa_tokens"))
            if _has_tsa:
                _kb = "key-bound" if _imp_key else "contents-only"
                report.setdefault("timestamps", {})["key_binding"] = _kb
    except Exception:
        pass
    # Completeness facts for the viewer. This reuses the verifier's own
    # contracts; the viewer only displays what the CLI computed and never
    # re-derives a verdict in JavaScript.
    try:
        from epi_core.capture_scope import assess_capture_scope
        from epi_core.operation_identity import audit_event_sequence

        _steps = EPIContainer.read_steps(epi_path)
        _answered: set[str] = set()
        _case_level = False
        _human = report.get("human_approval") or {}
        if isinstance(_human, dict):
            for _req in _human.get("requests") or []:
                if _req.get("approval_id") and _req.get("status") in ("approved", "denied"):
                    _answered.add(str(_req["approval_id"]))
            _case_level = any(
                item.get("case_level")
                and item.get("classification") == "human_signed"
                for item in _human.get("approvals") or []
            )
        _audit = audit_event_sequence(_steps, _answered, _case_level)
        report["facts"]["event_audit"] = {
            key: value
            for key, value in _audit.items()
            if key not in ("gaps", "warnings")
        }
        try:
            _capture = EPIContainer.read_member_json(epi_path, "artifacts/manifest.json")
        except Exception:
            _capture = None
        report["facts"]["capture_scope"] = assess_capture_scope(
            _capture if isinstance(_capture, dict) else None,
            getattr(manifest, "spec_version", None),
        )
    except Exception:
        # Completeness display is additive; never break opening the viewer.
        pass

    return report


def _as_sealed(context: dict) -> bool:
    """The answer of ``epi verify``: parts, links, number and order of the steps are right."""
    return (context.get("summary") or {}).get("integrity") == "VALID"


def _print_seal_verdict(epi_path: Path, context: dict) -> bool:
    """One honest line about the seal; never a fixed "Seal OK"."""
    facts = context.get("facts") or {}
    signature_valid = facts.get("signature_valid", context.get("signature_valid"))
    if not _as_sealed(context):
        console.print(
            "[bold red][FAIL] This file was ALTERED after it was sealed — "
            "do not rely on what the viewer shows.[/bold red]"
        )
        console.print(f'[red]  Details: epi verify "{epi_path}"[/red]')
        return True
    elif signature_valid is False:
        console.print("[bold red][FAIL] Signature INVALID — do not rely on this file.[/bold red]")
        console.print(f'[red]  Details: epi verify "{epi_path}"[/red]')
        return True
    elif signature_valid is None:
        console.print(
            "[yellow]Unsigned file — contents are intact but anyone could have made it.[/yellow]"
        )
    else:
        console.print(
            "[dim]Seal intact (not altered). To check who sealed it: "
            f'[cyan]epi verify "{epi_path}"[/cyan].[/dim]'
        )
    return False


def _inject_viewer_context(viewer_path: Path, context: dict) -> None:
    """Inject verification context into extracted viewer.html."""
    html = viewer_path.read_text(encoding="utf-8")
    context_json = _html_safe_json_dumps(context, indent=2)
    script_tag = f'<script id="epi-view-context" type="application/json">{context_json}</script>'
    placeholder_tag = '<script id="epi-view-context" type="application/json">{}</script>'

    if placeholder_tag in html:
        html = html.replace(placeholder_tag, script_tag, 1)
    else:
        head_close_index = html.find("</head>")
        if head_close_index != -1:
            head_html = html[:head_close_index]
            existing_pattern = r'<script id="epi-view-context" type="application/json">[\s\S]*?</script>'
            if re.search(existing_pattern, head_html, flags=re.DOTALL):
                head_html = re.sub(existing_pattern, script_tag, head_html, count=1, flags=re.DOTALL)
                html = f"{head_html}{html[head_close_index:]}"
            else:
                html = html.replace("</head>", f"{script_tag}\n</head>", 1)
        else:
            html = f"{script_tag}\n{html}"
    viewer_path.write_text(html, encoding="utf-8")


def _read_json_if_exists(path: Path) -> dict | list | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _read_checkpoints_if_exist(extracted_dir: Path) -> list[dict]:
    cp_dir = extracted_dir / "artifacts" / "checkpoints"
    if not cp_dir.is_dir():
        return []
    records: list[dict] = []
    for p in sorted(cp_dir.glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict):
            records.append(rec)
    return sorted(records, key=lambda r: int(r.get("index", 0) or 0))


def _read_text_if_exists(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return None


def _read_steps_if_exists(path: Path) -> list[dict]:
    if not path.exists():
        return []
    steps: list[dict] = []
    try:
        for line in iter_jsonl_lines(path.read_text(encoding="utf-8")):
            if not line.strip():
                continue
            try:
                steps.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        return []
    return steps


def _extract_tsr_gen_time(tsr_path: Path) -> str | None:
    """
    Best-effort parse of RFC 3161 TSTInfo.genTime (UTCTime 0x17 / GeneralizedTime 0x18).
    Handles fractional seconds and Z / ±HHMM / ±HH:MM offsets.
    Returns ISO-8601 UTC string (e.g. 2026-07-19T23:29:46Z) or None.
    """
    if not tsr_path.exists():
        return None
    try:
        data = tsr_path.read_bytes()
    except Exception:
        return None
    try:
        from epi_core.notarize import _parse_tsr_gen_time as _parse_token_time

        return _parse_token_time(data)
    except Exception:
        pass
    import re

    i = 0
    while i < len(data) - 2:
        if data[i] == 0x18:  # GeneralizedTime
            length = data[i + 1]
            if 10 <= length <= 32 and i + 2 + length <= len(data):
                raw = data[i + 2 : i + 2 + length]
                try:
                    text = raw.decode("ascii")
                except UnicodeDecodeError:
                    i += 1
                    continue
                m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})Z", text)
                if m:
                    return (
                        f"{m.group(1)}-{m.group(2)}-{m.group(3)}T"
                        f"{m.group(4)}:{m.group(5)}:{m.group(6)}Z"
                    )
        i += 1
    return None


def _build_preloaded_case_payload(extracted_dir: Path, resolved_path: Path) -> dict:
    manifest = EPIContainer.read_manifest(resolved_path)
    integrity_ok, mismatches = EPIContainer.verify_integrity(resolved_path)
    signature_valid, signer_name, signature_message = verify_embedded_manifest_signature(manifest)

    archive_base64 = None
    try:
        if resolved_path.stat().st_size <= _MAX_INLINE_ARCHIVE_BYTES:
            archive_base64 = base64.b64encode(resolved_path.read_bytes()).decode("ascii")
    except Exception:
        archive_base64 = None

    _steps = _read_steps_if_exists(extracted_dir / "steps.jsonl")
    _session_start = next(
        (s for s in _steps if isinstance(s, dict) and s.get("kind") == "session.start"), None
    )
    _raw_wn = (_session_start or {}).get("content", {}).get("workflow_name") or getattr(
        manifest, "workflow_name", None
    )
    _placeholders = {"", "untitled", "unnamed", "workflow", "unknown"}
    if not _raw_wn or str(_raw_wn).strip().lower() in _placeholders:
        _workflow_name = (
            getattr(manifest, "goal", None)
            or resolved_path.name
        )
    else:
        _workflow_name = _raw_wn
    # Prefer real on-disk file name for verify/copy commands
    _source_name = resolved_path.name if resolved_path.suffix.lower() == ".epi" else (
        _workflow_name or resolved_path.name
    )
    # Embed source files so the browser viewer can rebuild the artifact
    # after in-browser review (Sign & Seal)
    _files = {}
    try:
        for filename in sorted(manifest.file_manifest.keys()):
            fp = extracted_dir / filename
            if fp.exists() and fp.is_file():
                _files[filename] = base64.b64encode(fp.read_bytes()).decode("ascii")
        # manifest.json is written directly to the ZIP during packing and is not
        # listed in file_manifest. The browser viewer needs its raw bytes to
        # preserve the cryptographic signature during Sign & Seal.
        mf_path = extracted_dir / "manifest.json"
        if mf_path.exists() and mf_path.is_file():
            _files["manifest.json"] = base64.b64encode(mf_path.read_bytes()).decode("ascii")
        # Same for viewer.html — it's a generated file not tracked in file_manifest
        # but needed by the browser to rebuild the full artifact.
        vh_path = extracted_dir / "viewer.html"
        if vh_path.exists() and vh_path.is_file():
            _files["viewer.html"] = base64.b64encode(vh_path.read_bytes()).decode("ascii")
    except Exception:
        pass

    # Notarization members may be absent from older file_manifests; always surface
    # them when present so the viewer can show TSA/OTS without a broken empty panel.
    for rel in (
        "artifacts/notarization/notarization.json",
        "artifacts/notarization/tsa_reply.tsr",
        "artifacts/notarization/digest.ots",
    ):
        fp = extracted_dir / rel
        if fp.exists() and fp.is_file() and rel not in _files:
            try:
                _files[rel] = base64.b64encode(fp.read_bytes()).decode("ascii")
            except Exception:
                pass

    _notarization_evidence = _read_json_if_exists(
        extracted_dir / "artifacts" / "notarization" / "notarization.json"
    )
    _notarization_tsa_time = (_notarization_evidence or {}).get("tsa_genTime") or (
        _extract_tsr_gen_time(extracted_dir / "artifacts" / "notarization" / "tsa_reply.tsr")
    )

    return {
        "source_name": _source_name,
        "file_size": resolved_path.stat().st_size if resolved_path.exists() else 0,
        "archive_base64": archive_base64,
        "manifest": manifest.model_dump(mode="json"),
        "steps": _steps,
        "analysis": _read_json_if_exists(extracted_dir / "analysis.json"),
        "policy": _read_json_if_exists(extracted_dir / "policy.json"),
        "policy_evaluation": _read_json_if_exists(extracted_dir / "policy_evaluation.json"),
        "review": _read_json_if_exists(extracted_dir / "review.json"),
        "environment": _read_json_if_exists(extracted_dir / "environment.json")
        or _read_json_if_exists(extracted_dir / "env.json"),
        # Optional seal-time notarization (RFC 3161 / OTS). Absent when EPI_NOTARIZE=0
        # or older artifacts — viewer hides the panel when null.
        "notarization": _notarization_evidence,
        "notarization_tsa_time": _notarization_tsa_time,
        # Stated capture scope + forward-secure checkpoints, as the pack-time
        # viewer carries them. Omitting these made every artifact opened via
        # `epi view` read "scope undeclared (pre-v artifact)".
        "capture_manifest": _read_json_if_exists(extracted_dir / "artifacts" / "manifest.json"),
        "checkpoints": _read_checkpoints_if_exist(extracted_dir),
        "stdout": _read_text_if_exists(extracted_dir / "stdout.log"),
        "stderr": _read_text_if_exists(extracted_dir / "stderr.log"),
        "files": _files,
        "integrity": {
            "ok": integrity_ok,
            "checked": len(manifest.file_manifest),
            "mismatches": sorted(mismatches.keys()),
        },
        "signature": {
            "valid": signature_valid is True,
            "reason": signature_message,
            "signer": signer_name,
        },
    }


def _create_decision_ops_viewer(extracted_dir: Path, resolved_path: Path) -> str:
    assets = load_viewer_assets()
    template_html = assets["template_html"]
    jszip_js = assets["jszip_js"]
    app_js = assets["app_js"]
    css_styles = assets["css_styles"]
    crypto_js = assets["crypto_js"]

    if not template_html or jszip_js is None or app_js is None or css_styles is None or crypto_js is None:
        raise FileNotFoundError("Decision viewer assets are not available in this install.")

    payload = {
        "cases": [_build_preloaded_case_payload(extracted_dir, resolved_path)],
        "ui": {
            "view": "case",
            "embeddedArtifactMode": True,
        },
    }
    payload_json = _html_safe_json_dumps(payload, indent=2)
    preload_tag = f'<script id="epi-preloaded-cases" type="application/json">{payload_json}</script>'

    html = inline_viewer_assets(
        template_html,
        css_styles=css_styles,
        jszip_js=jszip_js,
        crypto_js=crypto_js,
        app_js=app_js,
        prepend_html=preload_tag,
    )

    from epi_core._version import get_version

    # Display the SEAL-time producer version from the manifest, not the
    # verifier's installed version. Fall back to spec_version for artifacts
    # sealed before producer_version existed.
    try:
        _manifest = EPIContainer.read_manifest(resolved_path)
        _seal_version = (
            getattr(_manifest, "producer_version", None)
            or getattr(_manifest, "spec_version", None)
            or get_version()
        )
    except Exception:
        _seal_version = get_version()
    current_version_marker = f"v{_seal_version}"
    if "__EPI_VERSION__" in html:
        return html.replace("__EPI_VERSION__", current_version_marker)
    return html


def _refresh_viewer_html(extracted_dir: Path, resolved_path: Path) -> Path:
    """
    Regenerate viewer.html from the extracted artifact contents.

    This keeps the viewer aligned with append-only files like review.json that
    may have been added after the original viewer was baked into the artifact.
    """
    viewer_path = extracted_dir / "viewer.html"
    try:
        manifest = EPIContainer.read_manifest(resolved_path)
        viewer_version = getattr(manifest, "viewer_version", "minimal")
        viewer_html = EPIContainer._create_embedded_viewer(
            extracted_dir, manifest, viewer_version=viewer_version
        )
        viewer_path.write_text(viewer_html, encoding="utf-8")
        return viewer_path
    except (FileNotFoundError, OSError):
        if viewer_path.exists():
            return viewer_path
        raise


def _emit_view_telemetry(resolved_path: Path, *, success: bool = True) -> None:
    """Emit a privacy-safe epi.view.completed event."""
    try:
        from epi_core.telemetry import track_event
        track_event(
            "epi.view.completed",
            {
                "command": "view",
                "source": "cli",
                "success": success,
                "artifact_count": 1,
                "artifact_bytes": resolved_path.stat().st_size,
            },
        )
    except Exception:
        pass


def _windows_choose_file() -> str | None:
    """Ask Windows for a .epi file with the standard Open dialog.

    Used when `epi view` is launched with no file — the Start menu entry does
    exactly that. Returns None on non-Windows, when the dialog is cancelled, or
    when PowerShell cannot be started.
    """
    if os.name != "nt":
        return None
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$d=New-Object System.Windows.Forms.OpenFileDialog;"
        "$d.Title='Open an EPI decision record';"
        "$d.Filter='EPI records (*.epi)|*.epi|All files (*.*)|*.*';"
        "$d.CheckFileExists=$true;"
        "if($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK)"
        "{[Console]::Out.Write($d.FileName)}"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", script],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    chosen = (result.stdout or "").strip()
    return chosen or None


def _choose_epi_file() -> str | None:
    """Pick a file for a bare `epi view`, or None when there is nothing to do.

    A packaged app launched from the Start menu runs `epi view` with no
    argument. Exiting with a usage error there looks like a crash to the Store
    and to the person who clicked the icon, so offer the file dialog first and
    fall back to a prompt when a keyboard is attached.
    """
    chosen = _windows_choose_file()
    if chosen:
        return chosen
    if not sys.stdin.isatty():
        return None
    console.print("[bold]EPI Recorder[/bold] — open a sealed decision record.")
    console.print(
        "[dim]Drag a .epi file into this window and press Enter, or "
        "press Enter on its own to quit.[/dim]"
    )
    try:
        typed = input("Path to .epi file: ").strip().strip('"')
    except (EOFError, KeyboardInterrupt):
        return None
    return typed or None


def view(
    ctx: typer.Context,
    epi_file: str = typer.Argument(None, help="Path or name of .epi file to view"),
    extract: str = typer.Option(None, "--extract", help="Destination directory to extract the viewer.html and assets instead of opening browser"),
    browser: bool = typer.Option(False, "--browser", help="Open in the browser review flow (default behavior)."),
    native: bool = typer.Option(False, "--native", help="Force the native desktop viewer instead of the browser review flow."),
    keep_viewer: bool = typer.Option(
        False,
        "--keep-viewer",
        help="Keep the local viewer server running after the command exits.",
    ),
):
    """
    Open .epi file in browser viewer.

    Accepts file path, name, or base name. Automatically resolves:
    - foo -> ./epi-recordings/foo.epi (or most recent foo*.epi)
    - foo.epi -> ./epi-recordings/foo.epi
    - /path/to/file.epi -> /path/to/file.epi

    With no file and a keyboard attached (for example the Start menu entry in
    the Windows app), it offers a file picker instead of exiting with an error.

    Example:
        epi view my_script_20251121_231501
        epi view my_recording.epi
    """
    if not epi_file:
        epi_file = _choose_epi_file()
        if not epi_file:
            if not sys.stdin.isatty():
                console.print("[red]Missing argument 'epi_file'.[/red]")
                console.print("[dim]Usage: epi view [OPTIONS] {epi_file}[/dim]")
                raise typer.Exit(2)
            raise typer.Exit(0)
    # Resolve the file path
    try:
        resolved_path = _resolve_epi_file(epi_file)
    except FileNotFoundError:
        console.print(f"[red][X] File not found:[/red] {epi_file}")
        console.print(f"[dim]   Current folder: {Path.cwd()}[/dim]")
        console.print("[dim]   Searched in: current folder & ./epi-recordings/[/dim]")
        console.print(
            "[dim]   Fix (order matters): [cyan]cd[/cyan] into the folder with the file, "
            "THEN [cyan]epi view your.epi[/cyan][/dim]"
        )
        console.print(
            '[dim]   Or from any folder use a full path:[/dim]'
        )
        console.print(
            '[dim]   epi view "C:\\path\\to\\your.epi"[/dim]'
        )
        raise typer.Exit(1)

    try:
        EPIContainer.detect_container_format(resolved_path)
    except Exception as exc:
        console.print(f"[red][X] Not a valid .epi file:[/red] {resolved_path.name}")
        console.print(f"[dim]   {exc}[/dim]")
        raise typer.Exit(1)

    if extract:
        # Verify before writing anything: an altered file is still extractable
        # for forensics, but its output folder is marked so nobody mistakes it
        # for a clean export.
        _context = _build_viewer_context(resolved_path)
        _altered = _print_seal_verdict(resolved_path, _context)
        dest = Path(extract)
        if _altered:
            dest = dest.with_name(dest.name + "_ALTERED")
            console.print(
                "[yellow]   Output folder marked _ALTERED because the seal failed.[/yellow]"
            )
        dest.mkdir(parents=True, exist_ok=True)
        EPIContainer.unpack(resolved_path, dest)
        viewer_path = dest / "viewer.html"
        try:
            viewer_html = _create_decision_ops_viewer(dest, resolved_path)
            viewer_path.write_text(viewer_html, encoding="utf-8")
            _inject_viewer_context(viewer_path, _context)
        except Exception:
            viewer_path = _refresh_viewer_html(dest, resolved_path)
            _inject_viewer_context(viewer_path, _context)
        console.print(f"[green][OK][/green] Extracted to: {dest}")
        console.print(f"   File: {dest / 'viewer.html'}")
        console.print(
            "[dim]Tip: run [cyan]epi view file.epi[/cyan] (no --extract) to open via "
            "http://127.0.0.1 — more reliable than double-clicking the HTML.[/dim]"
        )
        _print_share_hint()
        _emit_view_telemetry(resolved_path)
        raise typer.Exit(1 if _altered else 0)

    if native and _open_native_viewer(resolved_path):
        console.print(f"[green][OK][/green] Opened native viewer: {resolved_path.name}")
        console.print("[dim]Use [cyan]epi view[/cyan] to open the browser review flow instead.[/dim]")
        _print_share_hint()
        _emit_view_telemetry(resolved_path)
        return

    # Use a persistent viewer cache (Docker-volume approach): no race condition
    # between browser rendering and temp-file deletion.
    viewer_dir = _get_persistent_viewer_dir(resolved_path)

    try:
        viewer_context = _build_viewer_context(resolved_path)

        EPIContainer.unpack(resolved_path, viewer_dir)

        # Use the full decision-ops viewer (preloads all case data) unless
        # a specific single-page shell like "forensic" is requested.
        viewer = viewer_dir / "viewer.html"
        manifest = EPIContainer.read_manifest(resolved_path)
        viewer_version = getattr(manifest, "viewer_version", "minimal")
        try:
            if viewer_version == "forensic":
                # Force single-page forensic document shell
                raise ValueError("Forensic shell requested")
            viewer_html = _create_decision_ops_viewer(viewer_dir, resolved_path)
            viewer.write_text(viewer_html, encoding="utf-8")
            # Always inject host-side verify results so the UI does not depend
            # solely on browser self-check (which fails for some users on file://).
            _inject_viewer_context(viewer, viewer_context)
        except Exception:
            viewer = _refresh_viewer_html(viewer_dir, resolved_path)
            _inject_viewer_context(viewer, viewer_context)

        opened = _open_in_browser(viewer, keep_viewer=keep_viewer)
        if opened:
            console.print(f"[green][OK][/green] Opened: {resolved_path.name}")
        _altered = _print_seal_verdict(resolved_path, viewer_context)
        _print_share_hint()
        _emit_view_telemetry(resolved_path)
        if _altered:
            raise typer.Exit(1)  # scripts must see it too

    except typer.Exit:
        raise  # Re-raise typer exits cleanly
    except KeyboardInterrupt:
        console.print("\n[yellow]Cancelled[/yellow]")
        raise typer.Exit(130)
    except PermissionError as e:
        console.print(f"[red][X] Permission denied:[/red] {e}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red][X] Unexpected error:[/red] {e}")
        raise typer.Exit(1)


def export_html(
    ctx: typer.Context,
    epi_file: str = typer.Argument(..., help="Path or name of .epi file to export as HTML"),
    output: str = typer.Option(None, "--output", "-o", help="Output HTML file path (default: <stem>.html in current directory)"),
):
    """
    Export an .epi file to a standalone HTML file that opens in any browser.

    The exported HTML contains the full embedded viewer with preloaded case data.
    Recipients can double-click it to open — no Python, pip, or GitHub required.
    Works completely offline after the file is transferred.

    Example:
        epi export-html my_recording.epi
        epi export-html my_recording.epi --output ~/Desktop/shared_case.html
    """
    try:
        resolved_path = _resolve_epi_file(epi_file)
    except FileNotFoundError:
        console.print(f"[red][X] File not found:[/red] {epi_file}")
        console.print("[dim]   Searched in: CWD & ./epi-recordings/[/dim]")
        raise typer.Exit(1)

    try:
        EPIContainer.detect_container_format(resolved_path)
    except Exception as exc:
        console.print(f"[red][X] Not a valid .epi file:[/red] {resolved_path.name}")
        console.print(f"[dim]   {exc}[/dim]")
        raise typer.Exit(1)

    # Never package an altered or badly signed file as a shareable page.
    try:
        _ctx = _build_viewer_context(resolved_path)
    except Exception as e:
        console.print(f"[red][X] Could not verify the file before export:[/red] {e}")
        raise typer.Exit(1)
    if not _as_sealed(_ctx) or (_ctx.get("facts") or {}).get("signature_valid") is False:
        console.print(
            "[bold red][FAIL] Not exported: this file was altered after sealing "
            "or its signature is invalid.[/bold red]"
        )
        console.print(f'[red]  Details: epi verify "{resolved_path}"[/red]')
        raise typer.Exit(1)

    # Determine output path
    if output:
        out_path = Path(output)
    else:
        out_path = Path(f"{resolved_path.stem}.html")

    # Always generate a *fresh* standalone viewer with current client crypto
    # (verifyCaseInBrowser). Older polyglot-embedded viewers may still contain
    # the "OPEN VIA EPI VIEW TO VERIFY" punt — that path is not acceptable for
    # zero-install share delivery.
    temp_dir = _make_temp_dir()
    if temp_dir is None:
        console.print("[red][X] Could not create temporary directory.[/red]")
        raise typer.Exit(1)
    try:
        EPIContainer.unpack(resolved_path, temp_dir)
        viewer_html = _create_decision_ops_viewer(temp_dir, resolved_path)
    except Exception as e:
        console.print(f"[red][X] Failed to generate viewer:[/red] {e}")
        raise typer.Exit(1)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # Inject a banner that tells the recipient this is a shared EPI case
    banner_script = (
        "(function(){"
        "  if(window.location.protocol==='file:'){"
        "    var d=document.createElement('div');"
        "    d.style.cssText='position:fixed;top:0;left:0;right:0;z-index:9999;background:#0f172a;color:#e2e8f0;padding:8px 16px;font-family:system-ui;font-size:13px;border-bottom:1px solid #334155;display:flex;align-items:center;gap:8px;';"
        "    d.innerHTML='<span style=\"background:#10b981;color:#fff;padding:2px 8px;border-radius:4px;font-size:11px;font-weight:600;\">SHARED</span><span>This is an EPI forensic case file. It opens without any installation.</span>';"
        "    document.addEventListener('DOMContentLoaded',function(){document.body.appendChild(d);});"
        "  }"
        "})();"
    )
    share_banner = f"<script>{banner_script}</script>"
    viewer_html = allow_script(viewer_html, banner_script)

    # Insert banner before closing </head> tag if present
    if "</head>" in viewer_html:
        viewer_html = viewer_html.replace("</head>", f"{share_banner}\n</head>", 1)
    else:
        viewer_html = share_banner + "\n" + viewer_html

    out_path.write_text(viewer_html, encoding="utf-8")
    console.print(f"[green][OK][/green] Exported to: {out_path.absolute()}")
    console.print(f"[dim]   Share this file — recipients can open it in any browser without installing anything.[/dim]")
    raise typer.Exit(0)
