"""
EPI CLI Shared Utilities - Common helpers used by record.py and run.py.

Centralised here to avoid duplication and ensure bug fixes apply everywhere.
"""

import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import List

import typer
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from epi_core.workspace import create_recording_workspace


console = Console()


def resolve_capture_scope(flag_values) -> list[str] | None:
    """Effective capture-scope declaration for CLI entry points.

    Explicit `--capture-scope` values win; otherwise `EPI_CAPTURE_SCOPE`
    (comma-separated) supplies them — the same fallback `record()` uses,
    so a child process recording through the SDK declares the same scope.
    Validates with the SDK's own rules (unknown names raise ValueError
    listing the valid surfaces). Returns None when nothing is declared.
    """
    # Direct-call tolerance: invoking the command function without Typer
    # leaves the OptionInfo default in place — that is not a value.
    if not isinstance(flag_values, (list, tuple)):
        flag_values = None
    if flag_values:
        declared = [str(v).strip() for v in flag_values if str(v).strip()]
    elif os.environ.get("EPI_CAPTURE_SCOPE"):
        declared = [
            s.strip() for s in os.environ["EPI_CAPTURE_SCOPE"].split(",") if s.strip()
        ]
    else:
        return None
    if not declared:
        return None
    from epi_core.capture_scope import normalize_declaration

    normalize_declaration(declared)  # validate; raises with the valid names
    return declared


def seal_capture_scope_declaration(workspace: Path, declared: list[str] | None) -> None:
    """Write the declaration sidecar into a recording workspace for pack()."""
    if not declared:
        return
    from epi_core.capture_scope import normalize_declaration, write_declaration

    write_declaration(Path(workspace), normalize_declaration(declared))


def http_url_only(url: str) -> str:
    """Return the URL if its scheme is http(s), else raise.

    urlopen() also accepts file: and other schemes, which turns a reachability
    probe into a local-file read. The operator controls these URLs, so this is
    hardening rather than a live exploit, but it costs one check.
    """
    from urllib.parse import urlparse

    scheme = (urlparse(url).scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"refusing non-http URL scheme: {scheme or '(none)'}")
    return url


def report_witness_for_cli(epi_path: Path | str) -> str | None:
    """Report a sealed file to the customer witness (CLI record/run flows).

    Reads EPI_WITNESS_URL / EPI_WITNESS_SECRET. Outbox-first, exactly like
    the Python API seal path, so a queued report is HMAC-signed at send
    time with the CURRENT secret (rotation-safe). Never raises: returns a
    one-line status, or None when no witness is configured.
    """
    try:
        from epi_core.webhook import short_reason as _short_reason
        from epi_core.webhook import read_outbox, report_seal, split_witness_urls
    except Exception:
        return None
    try:
        urls = split_witness_urls(os.environ.get("EPI_WITNESS_URL"))
        secret = os.environ.get("EPI_WITNESS_SECRET") or None
        from_cloud_json = False
        if not urls:
            # Simple onboarding: fall back to the witness settings saved by
            # `epi cloud login` (or `epi cloud use`) when no env URL is set.
            # Same-source rule: an explicit/ENV url pairs only with an
            # explicit/ENV secret; a saved url pairs only with the saved
            # secret. Never mix a stale ENV secret with a fresh saved url.
            try:
                from epi_cli.cloud import saved_customer as _saved_preset
            except Exception:
                _saved_preset = None  # type: ignore
            if _saved_preset is not None:
                try:
                    preset = _saved_preset() or {}
                except Exception:
                    preset = {}
                if isinstance(preset.get("witness_url"), str) and preset["witness_url"].strip():
                    urls = split_witness_urls(preset["witness_url"])
                    secret = preset.get("witness_secret") or None
                    from_cloud_json = True
        if not urls:
            return None
        key_name: str | None = None
        signer = None
        try:
            from epi_cli.keys import KeyManager

            signer = KeyManager().load_private_key("default")
            key_name = "default"
        except Exception:
            key_name, signer = None, None
        entry = report_seal(
            Path(epi_path), urls=urls, secret=secret,
            key_name=key_name, signer=signer,
        )
        if entry is None:
            return "Witness: QUEUED (could not stage report) — run epi witness flush"
        stored = next((e for e in read_outbox() if e.get("id") == entry.get("id")), entry)
        pending = list(stored.get("pending") or [])
        if not pending:
            return f"Witness: delivered to {', '.join(urls)}"
        reason = _short_reason(stored.get("last_error"), urls)
        hint = ""
        if "401" in reason:
            # Rejected by the witness: the secret does not match the inbox.
            if from_cloud_json:
                hint = " — re-run epi cloud login to refresh this computer's witness secret"
            elif not secret:
                hint = " — no secret set: export with EPI_WITNESS_SECRET (or --witness-secret)"
            else:
                hint = " — witness secret changed — update EPI_WITNESS_SECRET"
        elif "403" in reason:
            # Cloudflare (or a firewall) blocked the stamp before it reached
            # EPI Cloud — the Worker never answers 403. Nothing is wrong with
            # the secret; the report stays queued for `epi witness flush`.
            hint = " — blocked before reaching EPI Cloud (network/firewall); queued, not lost"
        return f"Witness: QUEUED ({reason}){hint} — run epi witness flush"
    except Exception:
        return None


def require_extra(
    extra_name: str,
    module_name: str | None = None,
    command: str | None = None,
) -> None:
    """
    Verify that an optional dependency extra is installed.

    If the import fails, print a friendly message explaining how to install the
    required extra and exit the CLI cleanly.
    """
    module = module_name or extra_name
    try:
        __import__(module)
    except ImportError as exc:
        cmd = command or "This command"
        message = Text.assemble(
            (cmd, "bold red"),
            " requires the ",
            (extra_name, "cyan"),
            " extra.\n\nInstall it with:\n",
            ("pip install epi-recorder[", "bold"),
            (extra_name, "bold cyan"),
            ("]", "bold"),
        )
        console.print(
            Panel.fit(
                message,
                title="Missing optional dependency",
                border_style="red",
            )
        )
        raise typer.Exit(1) from exc


def require_service(url: str, timeout: float = 5.0, label: str | None = None) -> None:
    """
    Check that a remote service is reachable.

    Prints a clear error and exits if the service cannot be reached. HTTP error
    responses (4xx/5xx) are treated as reachable; only network-level failures
    trigger an exit, because the CLI command will handle the HTTP error itself.
    """
    display = label or url
    try:
        from epi_core.useragent import user_agent

        req = urllib.request.Request(
            http_url_only(url), method="HEAD", headers={"User-Agent": user_agent()}
        )
        # Bandit cannot see that http_url_only() already rejected non-http
        # schemes, so the suppression is justified by the call above.
        urllib.request.urlopen(req, timeout=timeout)  # nosec B310
    except urllib.error.HTTPError:
        # Service is reachable; let the command handle the HTTP status.
        return
    except urllib.error.URLError as exc:
        console.print(f"[red][FAIL][/red] Cannot reach {display} ({url})")
        console.print(
            "[dim]If you are offline or running a self-hosted service, "
            "set the appropriate EPI_*_URL environment variable.[/dim]"
        )
        raise typer.Exit(1) from exc


def ensure_python_command(cmd: List[str]) -> List[str]:
    """
    Prepend the current Python executable if the first arg is a .py file.
    If the user already typed 'python script.py', leave it as-is.
    """
    if not cmd:
        return cmd
    if cmd[0].lower().endswith(".py"):
        return [sys.executable] + cmd
    return cmd


def build_env_for_child(steps_dir: Path, enable_redaction: bool) -> dict:
    """
    Build the environment for the child recording process.

    Injects EPI_RECORD, EPI_STEPS_DIR, and EPI_REDACT, then prepends a
    temporary bootstrap directory containing sitecustomize.py so that
    epi_recorder patches LLM libraries before the user script runs.
    """
    env = os.environ.copy()

    env["EPI_RECORD"] = "1"
    env["EPI_STEPS_DIR"] = str(steps_dir)
    env["EPI_REDACT"] = "1" if enable_redaction else "0"
    env["EPI_CAPTURE_PRINTS"] = "1"

    # Force UTF-8 I/O in the child process.
    # On Windows the default is cp1252 which corrupts any non-ASCII output
    # (e.g. LLM responses containing Unicode) written to stdout/stderr logs.
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"  # PEP 540 — also covers open() calls in child

    # Temporary sitecustomize.py bootstrap
    bootstrap_dir = create_recording_workspace("epi_bootstrap_")
    (bootstrap_dir / "sitecustomize.py").write_text(
        "from epi_recorder.bootstrap import initialize_recording\n",
        encoding="utf-8",
    )

    project_root = Path(__file__).resolve().parent.parent
    existing = env.get("PYTHONPATH", "")
    sep = os.pathsep
    env["PYTHONPATH"] = (
        f"{bootstrap_dir}{sep}{project_root}{sep + existing if existing else ''}"
    )

    return env
