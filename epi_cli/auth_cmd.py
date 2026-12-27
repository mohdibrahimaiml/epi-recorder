"""CLI commands for EPI cloud identity: login, logout, whoami/status.

Authentication is strictly optional. Core local workflows never require it.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from epi_core.telemetry import telemetry_url

app = typer.Typer(help="EPI cloud identity (optional).")
console = Console()


def _state_dir() -> Path:
    from epi_core.paths import state_dir

    return state_dir()


def _auth_path() -> Path:
    return _state_dir() / "auth.json"


def _base_portal_url() -> str:
    return telemetry_url().replace("/api/telemetry/events", "")


def save_auth(
    token: str,
    user_id: str,
    org: str | None = None,
    *,
    local: bool = False,
) -> None:
    path = _auth_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "token": token,
                "user_id": user_id,
                "org": org or "",
                "local": bool(local),
                "saved_at": _utc_now_iso(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def load_auth() -> dict[str, Any] | None:
    path = _auth_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("token") and data.get("user_id"):
            return data
    except Exception:
        pass
    return None


def clear_auth() -> None:
    path = _auth_path()
    if path.exists():
        path.unlink()


def _utc_now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


@app.command("login")
def login(
    local: bool = typer.Option(
        False,
        "--local",
        help="Create a local-only development session without contacting EPI Cloud.",
    ),
) -> None:
    """Log in (single account system: EPI Cloud).

    This is an alias of `epi cloud login` (browser device flow, push-only
    key). The old Render login is retired.
    """
    if local:
        token = "dev-" + secrets.token_urlsafe(32)
        save_auth(token, "local-dev", "local", local=True)
        console.print("[green][OK][/green] Local development session created")
        console.print("[dim]User ID: local-dev[/dim]")
        console.print(
            "[yellow][!][/yellow] This session is local-only and cannot access EPI Cloud features."
        )
        return

    console.print("[dim]epi auth login is now epi cloud login (one account system).[/dim]")
    from epi_cli.cloud import _device_login

    base = (os.getenv("EPI_CLOUD_URL") or "https://cloud.epilabs.org").rstrip("/")
    _device_login(base)


@app.command("logout")
def logout() -> None:
    """Log out locally (clears old session and EPI Cloud key)."""
    clear_auth()
    try:
        from epi_cli.cloud import _config_path as _cloud_path

        p = _cloud_path()
        if p.exists():
            p.unlink()
    except Exception:
        pass
    console.print("[green][OK][/green] Logged out")


@app.command("status")
@app.command("whoami")
def whoami() -> None:
    """Show login status (single account system: EPI Cloud)."""
    # New system first: ~/.epi/cloud.json from `epi cloud login`.
    try:
        from epi_cli.cloud import load_config as _load_cloud

        cfg = _load_cloud()
        if cfg.get("org_id") and cfg.get("api_key"):
            console.print("[bold]Logged in (EPI Cloud)[/bold]")
            org_id = str(cfg.get("org_id"))
            workspace = str(cfg.get("org_name") or "").strip()
            console.print(
                f"  Workspace: {escape(workspace + ' (' + org_id + ')' if workspace else org_id)}"
            )
            console.print(f"  URL: {escape(str(cfg.get('url') or ''))}")
            customer = str(cfg.get("customer") or "").strip()
            console.print(
                f"  Customer: {escape(customer or 'none yet - run epi cloud login')}"
            )
            console.print(f"  Auto-push: {'on' if cfg.get('auto_push') is True else 'off'}")
            witness_url = str(cfg.get("witness_url") or "").strip()
            has_witness = bool(witness_url and cfg.get("witness_secret")) or bool(
                os.getenv("EPI_WITNESS_URL")
            )
            console.print(
                f"  Witness: {'set up' if has_witness else 'not set up - run epi cloud login'}"
            )
            console.print("[dim]More: epi cloud status[/dim]")
            return
    except Exception:
        pass
    auth = load_auth()
    if not auth:
        console.print("[dim]Not logged in. Run [cyan]epi cloud login[/cyan] to connect.[/dim]")
        return
    if auth.get("local"):
        console.print("[bold]Local-only session[/bold] (no cloud access).")
        return
    console.print("[dim]Old Render login is retired. Run [cyan]epi cloud login[/cyan].[/dim]")
