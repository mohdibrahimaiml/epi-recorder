"""
EPI CLI Main - Entry point for the EPI command-line interface.

Provides the main CLI application with frictionless first-run experience.
"""

import json
import os
import sys
import tempfile
import time

import typer
from pathlib import Path
from rich.console import Console

from epi_core.container import (
    EPIContainer,
    EPI_CONTAINER_FORMAT_ENVELOPE,
    EPI_CONTAINER_FORMAT_LEGACY,
)

def _is_interactive() -> bool:
    return sys.stdin.isatty() if sys.stdin else False


# Create callback that handles --version
def version_callback(value: bool):
    if value:
        from epi_core import __version__
        console.print(f"[bold]EPI[/bold] version [cyan]{__version__}[/cyan]")
        raise typer.Exit()

# Create Typer app
app = typer.Typer(
    name="epi",
    help="""EPI — sealed portable evidence for AI agent runs.

Start here:  epi demo   epi verify FILE   epi view FILE
Also:        run/record, export, share, keys, ls, status, doctor

Run `epi --help --all` for all commands.
""",
    add_completion=False,
    no_args_is_help=True,
    rich_markup_mode="rich",
    # Add version option
    callback=None  # Will set via decorator below
)

console = Console()

_KEY_BOOTSTRAP_COMMANDS = {"run", "record", "review", "import", "init", "doctor"}
# Commands that should verify/repair Windows file association on every run.
# 'view' is critical: users install epi-recorder and immediately run 'epi view'
# to open artifacts. If the registry points to a deleted Python path, double-click
# will be broken forever unless we detect and fix it here.
_WINDOWS_ASSOCIATION_COMMANDS = {"doctor", "view", "run", "init"}
_WINDOWS_ASSOCIATION_PROBE_TTL_SECONDS = 6 * 60 * 60


def _analysis_has_fault(analysis: dict) -> bool:
    """One rule for every surface (issue #157): low/info findings are notes."""
    from epi_core.fault_analyzer import analysis_has_fault

    return analysis_has_fault(analysis)


def _count_steps_in_artifact(epi_path: Path) -> int:
    if not epi_path.exists():
        return 0
    try:
        return EPIContainer.count_steps(epi_path)
    except Exception:
        return 0


def _step_kinds_in_artifact(epi_path: Path) -> set[str]:
    if not epi_path.exists():
        return set()
    try:
        return {
            kind
            for kind in (
                step.get("kind")
                for step in EPIContainer.read_steps(epi_path)
            )
            if isinstance(kind, str) and kind
        }
    except Exception:
        return set()


def _analyze_reviewer_guidance(has_fault: bool, steps_recorded: int) -> tuple[str, str, str]:
    """Return plain-language reviewer guidance for analyze output."""
    if has_fault:
        return (
            "Needs review before trust",
            "A policy-linked issue was detected in this run.",
            "Run 'epi review <file.epi>' to confirm or dismiss this fault.",
        )
    if steps_recorded == 0:
        return (
            "No decision possible",
            "No execution steps were captured, so risk cannot be assessed.",
            "Re-run with EPI instrumentation (record()/log_step wrappers) and analyze again.",
        )
    return (
        "No fault detected",
        "No rule or heuristic anomalies were flagged in captured steps.",
        "Proceed with normal review process; keep the case file for audit traceability.",
    )


def _resolve_cli_state_dir() -> Path:
    """Resolve a writable state dir for lightweight CLI probe markers."""
    from epi_core.paths import state_dir as _state_dir

    candidates = [
        _state_dir() / "state",
        Path(tempfile.gettempdir()) / "epi" / "state",
        Path.cwd() / ".epi" / "state",
    ]
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            continue
    return Path.cwd()


def _windows_association_probe_marker() -> Path:
    return _resolve_cli_state_dir() / "windows_association_probe.marker"


def _windows_association_probe_due(now: float | None = None) -> bool:
    """Return True when the next Windows association probe should run."""
    marker = _windows_association_probe_marker()
    now = time.time() if now is None else now
    try:
        last_checked = marker.stat().st_mtime
    except FileNotFoundError:
        return True
    except Exception:
        return True
    return (now - last_checked) >= _WINDOWS_ASSOCIATION_PROBE_TTL_SECONDS


def _mark_windows_association_probe() -> None:
    marker = _windows_association_probe_marker()
    try:
        marker.write_text(str(int(time.time())), encoding="ascii")
    except Exception:
        pass


def _command_needs_default_keys(command_name: str | None) -> bool:
    """Only bootstrap keys for commands that can actually use them."""
    return command_name in _KEY_BOOTSTRAP_COMMANDS


def _auto_repair_windows_association(interactive: bool, command_name: str | None) -> None:
    """Best-effort Windows association repair.

    Critical commands ('view', 'run', 'init', 'doctor') always verify the
    association is healthy. If the registry points to a deleted Python path
    (common after venv switches or uninstalls), we detect it and re-register
    silently so double-click keeps working.

    Non-critical commands only probe when the TTL expires.
    """
    import sys as _sys

    if _sys.platform != "win32":
        return

    if command_name in {"associate", "unassociate", "help", "version"}:
        return

    # command_name=None means "entry-point call" (cli_main) — always check.
    is_entry_point = command_name is None
    is_critical = command_name in {"view", "run", "init", "doctor"}

    if not is_entry_point and command_name not in _WINDOWS_ASSOCIATION_COMMANDS:
        return

    # Critical commands always get a health check, but the probe TTL still
    # controls how often we *write* the marker (so we don't spam the state dir).
    probe_due = _windows_association_probe_due()

    if not is_entry_point and not is_critical and not probe_due:
        return

    from epi_core.platform.associate import (
        get_association_diagnostics,
        register_file_association,
        _is_association_broken,
    )

    # Fast path: if probe is not due but this is an entry-point call or a
    # critical command, do a quick live health check. This catches stale
    # registry entries (e.g., pointing to a deleted Python install) instantly
    # without the overhead of full diagnostics.
    if (is_entry_point or is_critical) and not probe_due:
        try:
            if not _is_association_broken():
                return  # Healthy — nothing to do
        except Exception:
            pass  # Fall through to full diagnostics/repair

    # Full diagnostics + silent repair
    diag = get_association_diagnostics()
    if diag.get("status") == "OK" and diag.get("extension_progid") == "EPIRecorder.File":
        _mark_windows_association_probe()
        if interactive and is_critical:
            console.print("[green][OK][/green] .epi file association registered. Double-click .epi files to open them.")
        return

    register_file_association(silent=True)

    diag = get_association_diagnostics()
    _mark_windows_association_probe()
    if diag.get("status") == "OK" and diag.get("extension_progid") == "EPIRecorder.File":
        if interactive and is_critical:
            console.print("[green][OK][/green] .epi file association registered. Double-click .epi files to open them.")
        return

    if interactive:
        console.print("[yellow][!][/yellow] Windows .epi double-click support is not fully registered yet.")
        console.print("[dim]Run [cyan]epi associate[/cyan] to repair the per-user association.[/dim]")
        console.print("[dim]For the most reliable Windows experience, use the packaged installer.[/dim]")


@app.callback()
def main_callback(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        help="Show version and exit",
        callback=version_callback,
        is_eager=True
    )
):
    """
    Main callback - runs before any command.

    Implements frictionless first run by auto-generating a default key pair.
    For pip installs we also try to register `.epi` as a convenience, but the
    recommended Windows double-click path is the packaged installer.
    """
    import sys as _sys
    # Auto-generate default keypair if missing (frictionless first run)
    # Only print welcome message when running in an interactive terminal
    interactive = _sys.stdout.isatty()
    if _command_needs_default_keys(ctx.invoked_subcommand):
        from epi_cli.keys import generate_default_keypair_if_missing
        generate_default_keypair_if_missing(console_output=interactive)

    # Auto-register .epi file association (idempotent — skips if already done)
    _auto_repair_windows_association(interactive=interactive, command_name=ctx.invoked_subcommand)

    # If telemetry is enabled, emit a cli_started event. No install_id is
    # created here: build_event() makes one only after the user opts in, as
    # docs/TELEMETRY-PRIVACY.md promises.
    try:
        from epi_core import telemetry as telemetry_core
        telemetry_core.track_event(
            "cli_started",
            {"command": ctx.invoked_subcommand or "unknown", "source": "cli"},
        )
    except Exception:
        pass


@app.command(rich_help_panel="Start here")
def version():
    """Show EPI version information."""
    from epi_core import __version__
    console.print(f"[bold]EPI[/bold] version [cyan]{__version__}[/cyan]")
    console.print("[dim]Portable repro and trust review for AI workflows[/dim]")


@app.command(name="help", rich_help_panel="Start here")
def show_help():
    """Show extended quickstart help."""
    help_text = """[bold cyan]EPI — Portable repro artifacts for AI agent runs[/bold cyan]

[bold]Try it now (no API key needed):[/bold]
  [green]epi demo[/green]

[bold]Already have Microsoft AGT evidence:[/bold]
  [green]epi import agt <bundle-or-dir-or-manifest> --out sample.epi[/green]
  [green]epi verify sample.epi[/green]

[bold]Share a sealed file (no account needed):[/bold]
  [green]epi share my_agent.epi[/green]

[bold]Add to your code:[/bold]
  [green]from epi_recorder import record, wrap_openai[/green]
  [green]from openai import OpenAI[/green]
  [green]client = wrap_openai(OpenAI())[/green]
  [green]with record("my_agent.epi"):[/green]
  [green]    client.chat.completions.create(...)[/green]
  [green]epi view my_agent.epi[/green]
  [green]epi share my_agent.epi[/green]

[bold]pytest — one flag, evidence per test:[/bold]
  [green]pytest --epi[/green]

[bold]Commands:[/bold]
  [cyan]demo[/cyan]       Capture one sample run, open it, and verify it. [bold]Start here.[/bold]
  [cyan]init[/cyan]       First-time setup wizard.
  [cyan]run[/cyan]        <script.py>   Record an instrumented script.
  [cyan]view[/cyan]       <file.epi>    Open a case file in the browser review view.
  [cyan]verify[/cyan]     <file.epi>    Cryptographic integrity check.
  [cyan]share[/cyan]      <file.epi>    Upload a hosted share link for browser review.
  [cyan]review[/cyan]     <file.epi>    Add human review notes to a case file.
  [cyan]import[/cyan]     agt ...       Convert AGT evidence into a portable .epi case file.
  [cyan]analyze[/cyan]    <file.epi>    Show fault analysis summary.
  [cyan]policy[/cyan]     init          Create epi_policy.json.
  [cyan]debug[/cyan]      <file.epi>    Debug agent recordings.
  [cyan]ls[/cyan]                       List local recordings.
  [cyan]doctor[/cyan]                   Self-healing health check.

[bold]EPI Enterprise only[/bold] [dim](paid epi-enterprise package):[/dim]
  [cyan]chat[/cyan], [cyan]connect[/cyan], [cyan]gateway[/cyan], [cyan]audit[/cyan], [cyan]annex[/cyan], [cyan]notify[/cyan], [cyan]integrate[/cyan], [cyan]enterprise[/cyan]

[bold]Tips:[/bold]
  - [cyan]epi demo[/cyan] = [cyan]epi dev[/cyan] (same thing, friendlier name).
  - Local LLMs: [dim]wrap_openai(OpenAI(base_url="http://localhost:11434/v1", api_key="ollama"))[/dim]
  - Windows double-click: use the packaged installer or [cyan]epi associate[/cyan].
"""
    console.print(help_text)


# Import and register subcommands
# These will be added as they're implemented

# Export subcommands (epi export ...)
export_app = typer.Typer(help="Export helpers")
app.add_typer(export_app, name="export", rich_help_panel="Advanced")


def _export_input_or_exit(epi_file: Path) -> None:
    """One plain line, not a traceback, when the file to export is missing."""
    if not epi_file.exists():
        console.print(f"[red][X] No .epi file at {epi_file}[/red]")
        console.print("[dim]Check the path, or run `epi ls` to list your recordings.[/dim]")
        raise typer.Exit(1)
    if not epi_file.is_file():
        console.print(f"[red][X] {epi_file} is a folder, not an .epi file[/red]")
        raise typer.Exit(1)


@export_app.command(name="agt")
def export_agt(
    epi_file: Path = typer.Argument(..., help="Path to .epi file to export"),
    out: Path | None = typer.Option(None, "--out", "-o", help="Output AGT JSON file path"),
    include_raw: bool = typer.Option(False, "--include-raw", help="Include raw manifest and steps in export"),
):
    """Export a sealed .epi artifact into an AGT-style audit JSON.

    Example: `epi export agt my_case.epi --out my_case.agt.json`
    """
    from epi_recorder.integrations.agt.exporter import export_epi_to_agt

    import zipfile

    _export_input_or_exit(epi_file)
    out_path = Path(out) if out is not None else epi_file.with_suffix(".agt.json")
    try:
        export_epi_to_agt(epi_file, out_path, include_raw=include_raw)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        console.print(f"[red][X] Could not export {epi_file}: {exc}[/red]")
        raise typer.Exit(1)
    console.print(f"Wrote AGT-style export to [cyan]{out_path}[/cyan]")


@export_app.command(name="trace")
def export_trace(
    epi_file: Path = typer.Argument(..., help="Path to .epi file to export as TRACE Trust Record"),
    out: Path | None = typer.Option(None, "--out", "-o", help="Output TRACE JSON file path"),
    transcript_uri: str | None = typer.Option(None, "--transcript-uri", help="URI where the .epi transcript is hosted (required when --sign; placeholder only with --no-sign)"),
    sign: bool = typer.Option(True, "--sign/--no-sign", help="Sign the record (default: sign with sealing identity key; requires --transcript-uri)"),
    ephemeral: bool = typer.Option(False, "--ephemeral", help="Force ephemeral key (demo only — not verifiable as sealer)"),
    key_name: str | None = typer.Option(None, "--key", help="Local key name that sealed the .epi (default: auto-match sealing key)"),
    references: str = typer.Option("auto", "--references", help="Emit behavior-trace references: auto (schema-detected), on (force), off (omit)"),
):
    """Export a sealed .epi artifact as a TRACE v0.2 Trust Record (log-import).

    The .epi file is the transcript; the TRACE record commits to it via
    tool_transcript.hash. Uses software-only / declared — honest for EPI.

    Signing uses the SAME Ed25519 identity that sealed the .epi (continuity).
    Use --ephemeral only for demos.

    Example: `epi export trace my_case.epi --out my_case.trace.json --transcript-uri https://host/my_case.epi`
    """
    import json

    from epi_recorder.integrations.trace_exporter import (
        epi_to_trace_record,
        _find_sealing_private_key,
        _load_trace_private_key_pem,
    )
    from epi_core.container import EPIContainer

    if references not in ("auto", "on", "off"):
        console.print("[red][X] --references must be auto|on|off[/red]")
        raise typer.Exit(1)
    import zipfile

    _export_input_or_exit(epi_file)
    out_path = Path(out) if out is not None else epi_file.with_suffix(".trace.json")
    try:
        # Fail-closed when signing: placeholder URLs raise ValueError.
        # Demo path (--no-sign) keeps soft warnings.
        rec = epi_to_trace_record(
            epi_file, transcript_uri=transcript_uri, references=references, strict=sign
        )
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        console.print(f"[red][X] {exc}[/red]")
        raise typer.Exit(1)

    # Surface placeholder warnings
    for w in rec.pop("_epi_warnings", []):
        console.print(f"[yellow][!] {w}[/yellow]")

    # Validate before signing — strip internal _epi_warnings already
    try:
        from agentrust_trace import iter_errors

        errs = iter_errors(rec)
        if errs:
            console.print(f"[red][X] TRACE record invalid:[/red] {errs[0].message} at {list(errs[0].path)}")
            raise typer.Exit(1)
    except ImportError:
        console.print("[yellow][!] agentrust-trace not installed — skipping schema validation[/yellow]")

    if sign:
        try:
            from agentrust_trace import sign_record, generate_key
            from epi_core.keys import KeyManager

            # Key order: --key → .epi sealing key → TRACE_PRIVATE_KEY_PEM → ephemeral.
            manifest = EPIContainer.read_manifest(epi_file)
            sealing = None
            source = None
            if not ephemeral:
                if key_name:
                    try:
                        km = KeyManager()
                        priv = km.load_private_key(key_name)
                        sealing = (priv, key_name)
                        source = f"--key {key_name}"
                    except Exception as exc:
                        console.print(f"[yellow][!] --key {key_name} not found: {exc} — falling back to sealing key match[/yellow]")
                if sealing is None:
                    sealing = _find_sealing_private_key(manifest)
                    if sealing is not None:
                        source = f"sealing key {sealing[1]}"
                if sealing is None:
                    env_key = _load_trace_private_key_pem()
                    if env_key is not None:
                        sealing = (env_key, "TRACE_PRIVATE_KEY_PEM")
                        source = "TRACE_PRIVATE_KEY_PEM"

            if sealing is not None:
                priv, name = sealing
                rec = sign_record(rec, priv)
                console.print(
                    f"[green][OK][/green] Signed with [cyan]{source or name}[/cyan] "
                    f"(self-consistency + binding to this key; not an issuer attestation)"
                )
            else:
                if not ephemeral:
                    console.print(
                        "[yellow][!] No --key, sealing key, or TRACE_PRIVATE_KEY_PEM — "
                        "using ephemeral key. Records cannot be re-verified after this process exits.[/yellow]"
                    )
                key = generate_key()
                rec = sign_record(rec, key)
                console.print("[dim]Signed with ephemeral Ed25519 key (demo only — not bound to sealer).[/dim]")
                console.print("[dim]For continuity: epi export trace --key <sealing-key-name> or set TRACE_PRIVATE_KEY_PEM[/dim]")
        except ImportError:
            console.print("[red][X] agentrust-trace not installed — cannot sign. Use --no-sign[/red]")
            raise typer.Exit(1)

    out_path.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    console.print(f"Wrote TRACE Trust Record to [cyan]{out_path}[/cyan]")
    console.print(f"[dim]tool_transcript.hash={rec.get('tool_transcript',{}).get('hash','')[:24]}… call_count={rec.get('tool_transcript',{}).get('call_count')}[/dim]")
    if rec.get("policy", {}).get("bundle_hash", "").startswith("sha256:00"):
        console.print("[dim]policy.bundle_hash is all-zero (no policy bound) — honest for heuristic artifacts[/dim]")
    else:
        console.print(f"[dim]policy.bundle_hash={rec['policy']['bundle_hash'][:24]}…[/dim]")


# Identity management (epi identity ...)
identity_app = typer.Typer(help="Identity map commands (register/export/import)")
app.add_typer(identity_app, name="identity", rich_help_panel="Advanced")


@identity_app.command(name="register")
def identity_register(
    agent_name: str = typer.Argument(..., help="Local agent name to map"),
    did: str = typer.Argument(..., help="DID (e.g. did:key:...)"),
    public_key: str | None = typer.Option(None, "--public-key", help="Optional Ed25519 public key"),
    trust_tier: str | None = typer.Option(None, "--trust-tier", help="Optional trust tier label"),
):
    """Register a local agent name -> DID mapping in `~/.epi/identity_map.json`.
    """
    from epi_cli.identity import register_agent

    register_agent(agent_name, did, public_key, trust_tier)
    console.print(f"Registered identity mapping: [cyan]{agent_name}[/cyan] → [green]{did}[/green]")


@identity_app.command(name="export")
def identity_export(out: Path = typer.Argument(..., help="Path to write mapping JSON")):
    from epi_cli.identity import export_mapping

    path = export_mapping(out)
    console.print(f"Exported identity mapping to [cyan]{path}[/cyan]")


@identity_app.command(name="import")
def identity_import(infile: Path = typer.Argument(..., help="Path to mapping JSON to import")):
    from epi_cli.identity import import_mapping

    import_mapping(infile)
    console.print(f"Imported identity mapping from [cyan]{infile}[/cyan]")

# NEW: run command (zero-config) - lazy import to keep read-only CLI startup fast
@app.command(
    name="run",
    help="Record a Python workflow that already emits EPI steps.",
    rich_help_panel="Everyday",
)
def run(
    script: Path = typer.Argument(None, help="Python script to record (Optional - Interactive if missing)"),
    no_verify: bool = typer.Option(False, "--no-verify", help="Skip verification"),
    no_open: bool = typer.Option(False, "--no-open", help="Don't open viewer automatically"),
    goal: str | None = typer.Option(None, "--goal", help="Goal or objective of this workflow"),
    notes: str | None = typer.Option(None, "--notes", help="Additional notes about this workflow"),
    metric: list[str] | None = typer.Option(None, "--metric", help="Key=value metrics (can be used multiple times)"),
    approved_by: str | None = typer.Option(None, "--approved-by", help="Person who approved this workflow"),
    tag: list[str] | None = typer.Option(None, "--tag", help="Tags for categorizing this workflow (can be used multiple times)"),
    capture_scope: list[str] | None = typer.Option(
        None,
        "--capture-scope",
        help="Declared capture surface (can be used multiple times; or set EPI_CAPTURE_SCOPE).",
    ),
    with_viewer: bool = typer.Option(
        False,
        "--with-viewer",
        help="Embed the self-opening HTML viewer (envelope-v2, larger file). "
        "Default seals a small data-only .epi that still opens via `epi view`.",
    ),
):
    from epi_cli.run import run as run_command

    return run_command(
        script=script,
        no_verify=no_verify,
        no_open=no_open,
        goal=goal,
        notes=notes,
        metric=metric,
        approved_by=approved_by,
        tag=tag,
        capture_scope=capture_scope,
        with_viewer=with_viewer,
    )

# Phase 1: verify command
from typing import Annotated, Optional

from epi_cli.verify import verify_command
from epi_core.trust import VerificationPolicy

@app.command(
    name="verify",
    help="Verify .epi file integrity, forensics, and policy-based trust",
    rich_help_panel="Start here",
)
def verify(
    ctx: typer.Context,
    epi_files: list[str] = typer.Argument(..., help="Path to one or more .epi files to verify"),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),
    report_out: Path | None = typer.Option(
        None,
        "--report",
        help="Write a verification report to this file (e.g. verification_report.txt).",
    ),
    review: bool = typer.Option(
        False,
        "--review",
        help="Verify embedded human review ledger, signature, chain, and artifact binding.",
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Enforce STRICT policy: exit 2 on any warning (unsigned, unknown signer, forensic gap), 1 on fail.",
    ),
    policy: Annotated[VerificationPolicy, typer.Option(
        "--policy",
        help=(
            "Governance policy: PERMISSIVE (integrity only), "
            "STANDARD (dev default — unpinned identity is WARN, not claim-ready), "
            "STRICT (enterprise/insurance — requires org-pinned sealer; use for claim acceptance)."
        ),
    )] = VerificationPolicy.STANDARD,
    aiuc1: bool = typer.Option(
        False,
        "--aiuc1",
        help="Include AIUC-1 trust domain mapping in the verification report",
    ),
    fail_on_warn: bool = typer.Option(
        False,
        "--fail-on-warn",
        help="Exit 1 on WARN as well as FAIL. Use this in CI and audit scripts.",
    ),
    tsa_root: list[Path] | None = typer.Option(
        None,
        "--tsa-root",
        help="Extra TSA trust root (PEM). Repeatable. Adds to the pinned roots for timestamp validation.",
    ),
    require_timestamp: bool = typer.Option(
        False,
        "--require-timestamp",
        help="FAIL unless at least one seal-time RFC 3161 token validates.",
    ),
    require_human_approval: bool = typer.Option(
        False,
        "--require-human-approval",
        help=(
            "FAIL unless every sealed approval request has a human-signed approval "
            "(or a case-level approval)."
        ),
    ),
    release: Path | None = typer.Option(
        None,
        "--release",
        help="The signed release .epi this decision was produced under.",
    ),
    release_dir: Path | None = typer.Option(
        None,
        "--release-dir",
        help="Directory to resolve release_ref by id (never guesses between two matches).",
    ),
    min_approvals: int | None = typer.Option(
        None,
        "--min-approvals",
        help="Verifier's minimum release approvals; wins when higher than the release's.",
    ),
    require_release: bool = typer.Option(
        False,
        "--require-release",
        help="FAIL when no release is declared, or the release does not match.",
    ),
    require_pre_action_approval: bool = typer.Option(
        False,
        "--require-pre-action-approval",
        help="FAIL unless every gated action has an independent, pre-action approval.",
    ),
    web: bool = typer.Option(
        False,
        "--web",
        help="Open verification results in browser at verify.epilabs.org after CLI check",
    ),
    qr: bool = typer.Option(
        False,
        "--qr",
        help="Print a QR code that opens the artifact on verify.epilabs.org",
    ),
    offline: bool = typer.Option(
        False,
        "--offline",
        help="No network (the default): skip DID resolution and remote fetches (local pins still apply).",
    ),
    online: bool = typer.Option(
        False,
        "--online",
        help="Allow network identity checks (DID:WEB resolution and trust-registry fetch). Off by default; EPI_VERIFY_ONLINE=1 is equivalent. Strict policy never goes online.",
    ),
    witness_log: Path | None = typer.Option(
        None,
        "--witness-log",
        help="Customer witness log (received.jsonl) to check this file against.",
    ),
    witness_pubkey: str | None = typer.Option(
        None,
        "--witness-pubkey",
        help="Witness Ed25519 public key (hex) for signed receipts. Overrides EPI_WITNESS_PUBKEY and package-pinned keys. A key shipped inside the log file itself is never trusted.",
    ),
    expect_policy: str | None = typer.Option(
        None,
        "--expect-policy",
        help="Require the sealed rulebook fingerprint to equal this value (grouped or ungrouped hex). Offline.",
    ),
):
    if len(epi_files) > 1 and json_output:
        console.print("[red][FAIL][/red] --json accepts one file at a time.")
        raise typer.Exit(2)

    exit_codes: list[int] = []
    signers: list[str] = []
    for item in epi_files:
        path = Path(item)
        try:
            from epi_core.container import EPIContainer as _EC
            from epi_core.keys import key_fingerprint as _fp

            _pk = getattr(_EC.read_manifest(path), "public_key", None)
            if _pk:
                fp = _fp(_pk)
                if fp and fp not in signers:
                    signers.append(fp)
        except Exception:
            pass
        try:
            verify_command(
                ctx, path, json_output, verbose, report_out,
                review=review, strict=strict, policy=policy, aiuc1=aiuc1,
                fail_on_warn=fail_on_warn, web=web, qr=qr,
                offline=offline, online=online,
                witness_log=witness_log,
                witness_pubkey=witness_pubkey,
                tsa_root=tsa_root, require_timestamp=require_timestamp,
                require_human_approval=require_human_approval,
                release=release,
                release_dir=release_dir,
                min_approvals=min_approvals,
                require_release=require_release,
                require_pre_action_approval=require_pre_action_approval,
                expect_policy=expect_policy,
            )
        except typer.Exit as exc:
            exit_codes.append(int(exc.exit_code or 0))

    if len(signers) > 1 and not json_output:
        console.print(
            f"[yellow]These files were signed by {len(signers)} different keys:[/yellow] "
            + ", ".join(signers)
        )
    if not exit_codes:
        return
    raise typer.Exit(max(exit_codes))

# Phase 2: record command (legacy/advanced) - lazy import to avoid loading the
# recording engine for simple read-only commands like version/ls/verify.
@app.command(
    name="record",
    help="Advanced: record any command, exact output file.",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    rich_help_panel="Everyday",
)
def record(
    ctx: typer.Context,
    out: Path = typer.Option(..., "--out", help="Output .epi file path"),
    name: str | None = typer.Option(None, "--name", help="Optional run name"),
    tag: str | None = typer.Option(None, "--tag", help="Optional tag/label"),
    no_sign: bool = typer.Option(False, "--no-sign", help="Do not sign the manifest"),
    no_redact: bool = typer.Option(False, "--no-redact", help="Disable secret redaction"),
    include_all_env: bool = typer.Option(False, "--include-all-env", help="Capture all env vars (redacted)"),
    with_viewer: bool = typer.Option(
        False,
        "--with-viewer",
        help="Embed the self-opening HTML viewer (envelope-v2, larger file). "
        "Default seals a small data-only .epi that still opens via `epi view`.",
    ),
    capture_scope: list[str] | None = typer.Option(
        None,
        "--capture-scope",
        help="Declared capture surface (can be used multiple times; or set EPI_CAPTURE_SCOPE).",
    ),
    command: list[str] = typer.Argument(..., help="Command to execute after --"),
):
    from epi_cli.record import record as record_command

    return record_command(
        ctx=ctx,
        out=out,
        name=name,
        tag=tag,
        no_sign=no_sign,
        no_redact=no_redact,
        include_all_env=include_all_env,
        with_viewer=with_viewer,
        capture_scope=capture_scope,
        command=command,
    )

# Phase 3: view command
from epi_cli.view import view as view_command
from epi_cli.view import export_html as export_html_command

@app.command(
    name="view",
    help="Open a case file in the browser review view by default. Use --native to force the desktop viewer.",
    rich_help_panel="Start here",
)
def view(
    ctx: typer.Context,
    epi_file: str = typer.Argument(None, help="Path or name of .epi file to view (omit to choose one)"),
    extract: str = typer.Option(None, "--extract", help="Destination directory to extract the viewer.html and assets instead of opening browser"),
    browser: bool = typer.Option(False, "--browser", help="Open in the browser review flow (default behavior)."),
    native: bool = typer.Option(False, "--native", help="Force the native desktop viewer instead of the browser review flow."),
    keep_viewer: bool = typer.Option(
        False,
        "--keep-viewer",
        help="Keep the local viewer server running after the command exits.",
    ),
):
    return view_command(ctx, epi_file, extract, browser, native, keep_viewer)


@app.command(
    name="export-html",
    help="Export a .epi file to a standalone HTML file that opens in any browser without installation.",
    rich_help_panel="Everyday",
)
def export_html(
    ctx: typer.Context,
    epi_file: str = typer.Argument(..., help="Path or name of .epi file to export as HTML"),
    output: str = typer.Option(None, "--output", "-o", help="Output HTML file path (default: <stem>.html in current directory)"),
):
    return export_html_command(ctx, epi_file, output)


@app.command(
    name="migrate",
    help="Convert a .epi artifact between legacy ZIP and envelope container formats.",
    rich_help_panel="Advanced",
)
def migrate(
    epi_file: str = typer.Argument(..., help="Path or name of the source .epi file"),
    out: Path = typer.Option(..., "--out", help="Destination .epi file path"),
    legacy_zip: bool = typer.Option(
        False,
        "--legacy-zip",
        help="Write a legacy ZIP-based .epi instead of the envelope format.",
    ),
):
    from epi_cli.view import _resolve_epi_file

    try:
        resolved = _resolve_epi_file(epi_file)
    except FileNotFoundError:
        console.print(f"[red][X] File not found:[/red] {epi_file}")
        raise typer.Exit(1)

    target_format = (
        EPI_CONTAINER_FORMAT_LEGACY if legacy_zip else EPI_CONTAINER_FORMAT_ENVELOPE
    )

    try:
        source_format = EPIContainer.detect_container_format(resolved)
        EPIContainer.migrate(resolved, out, container_format=target_format)
    except Exception as exc:
        console.print(f"[red][X] Could not migrate artifact:[/red] {exc}")
        raise typer.Exit(1) from exc

    console.print(f"[green][OK][/green] Migrated {resolved.name} -> {out}")
    console.print(f"[dim]From:[/dim] {source_format}")
    console.print(f"[dim]To:[/dim] {target_format}")


@app.command(
    name="refresh-viewer",
    help="Regenerate embedded viewer.html. Re-seals signed artifacts (or writes --out unsigned).",
    rich_help_panel="Advanced",
)
def refresh_viewer(
    target: Path = typer.Argument(..., help="A .epi file or a directory containing .epi files"),
    recursive: bool = typer.Option(False, "--recursive", help="Recurse into subdirectories when the target is a directory."),
    out: Path | None = typer.Option(
        None,
        "--out",
        "-o",
        help="Write refreshed artifact to this path instead of overwriting in place (single-file only).",
    ),
    key: str = typer.Option(
        "default",
        "--key",
        "-k",
        help="Local key name used to re-seal after refresh (signed artifacts).",
    ),
    resign: bool = typer.Option(
        True,
        "--resign/--no-resign",
        help="Re-sign after refresh when a local key is available (default: on).",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Allow unsigned result when re-sign is not possible (drops the old signature).",
    ),
    with_viewer: bool = typer.Option(
        False,
        "--with-viewer",
        help="Add a self-opening viewer to a data-only .epi (upgrades it to envelope-v2). "
        "Without this flag, data-only artifacts are refused.",
    ),
):
    """Regenerate embedded viewer.html while keeping integrity hashes consistent.

    Signed artifacts are re-sealed with the local key by default. Use
    ``--no-resign --force`` only if you intentionally want an unsigned file, or
    write a copy with ``--out``.
    """
    files: list[Path] = []

    if target.is_file():
        if target.suffix.lower() != ".epi":
            console.print(f"[red][X][/red] Not a .epi file: {target}")
            raise typer.Exit(1)
        files = [target]
    elif target.is_dir():
        if out is not None:
            console.print("[red][X][/red] --out is only supported for a single .epi file, not a directory.")
            raise typer.Exit(1)
        pattern = "**/*.epi" if recursive else "*.epi"
        files = sorted(path for path in target.glob(pattern) if path.is_file())
        if not files:
            console.print(f"[yellow][!][/yellow] No .epi files found in {target}")
            raise typer.Exit(1)
    else:
        console.print(f"[red][X][/red] Target not found: {target}")
        raise typer.Exit(1)

    if out is not None and len(files) != 1:
        console.print("[red][X][/red] --out requires exactly one input .epi file.")
        raise typer.Exit(1)

    refreshed = 0
    failures: list[tuple[Path, str]] = []
    unsigned_results = 0

    for artifact in files:
        try:
            manifest = EPIContainer.read_manifest(artifact)
            was_signed = bool(getattr(manifest, "signature", None))
            signer_fn = None
            clear_signature = False

            # Never re-seal evidence that no longer matches its seal: that
            # would turn an altered file into a freshly signed one.
            _intact, _ = EPIContainer.verify_integrity(artifact)
            if not _intact:
                raise ValueError(
                    "file was altered after sealing; refusing to refresh and re-sign it "
                    "(epi verify shows what changed)"
                )
            if was_signed:
                from epi_core.trust import verify_embedded_manifest_signature

                _sig_ok, _, _ = verify_embedded_manifest_signature(manifest)
                if _sig_ok is False:
                    raise ValueError("signature is invalid; refusing to refresh and re-sign it")

            if was_signed:
                if resign:
                    try:
                        from epi_core.keys import KeyManager
                        from epi_core.trust import sign_manifest

                        km = KeyManager()
                        if not km.has_key(key):
                            raise FileNotFoundError(f"No local key named '{key}'")
                        priv = km.load_private_key(key)
                        _own_pk = km.load_public_key(key).hex().lower()
                        if (manifest.public_key or "").lower() not in ("", _own_pk) and not force:
                            raise PermissionError(
                                "sealed by a different key than your local key "
                                f"'{key}'; re-signing would replace the sender's seal "
                                "(use --force only for your own files)"
                            )

                        def _sign(m, _priv=priv, _key=key):
                            return sign_manifest(m, _priv, _key)

                        signer_fn = _sign
                    except Exception as key_exc:
                        if force or out is not None:
                            clear_signature = True
                            console.print(
                                f"[yellow][!][/yellow] {artifact.name}: could not re-sign "
                                f"({key_exc}); writing without signature."
                            )
                        else:
                            raise ValueError(
                                f"Signed artifact needs re-seal after viewer refresh. "
                                f"Install/use key '{key}', or pass --force / --out to drop the signature. "
                                f"({key_exc})"
                            ) from key_exc
                else:
                    if not force and out is None:
                        raise ValueError(
                            "Refusing to break a signed seal in place. "
                            "Use --resign (default), or --no-resign --force, or --out."
                        )
                    clear_signature = True

            destination = out if out is not None else artifact
            EPIContainer.refresh_viewer(
                artifact,
                output_path=destination,
                signer_function=signer_fn,
                clear_signature=clear_signature,
                with_viewer=with_viewer,
            )
            if was_signed and signer_fn is None:
                unsigned_results += 1
            refreshed += 1
        except Exception as exc:
            failures.append((artifact, str(exc)))

    if refreshed:
        console.print(f"[green][OK][/green] Refreshed embedded viewer in {refreshed} .epi file(s).")
        if unsigned_results:
            console.print(
                f"[yellow][!][/yellow] {unsigned_results} file(s) are now unsigned "
                "(signature cleared after viewer refresh)."
            )
    if failures:
        for artifact, error in failures[:10]:
            console.print(f"[red][X][/red] {artifact}: {error}")
        if len(failures) > 10:
            console.print(f"[dim]... plus {len(failures) - 10} more failures[/dim]")
        raise typer.Exit(1)

from epi_cli.share import share as share_command
app.command(
    name="share",
    help="Upload a hosted share link for a portable .epi case file.",
    rich_help_panel="Everyday",
)(share_command)

# NEW: ls command
from epi_cli.ls import ls as ls_command
app.command(name="ls", help="List local recordings (./epi-recordings/)", rich_help_panel="Everyday")(ls_command)

# NEW: debug command (v2.2.0 - AI-powered mistake detection)
from epi_cli.debug import debug as debug_command
app.command(name="debug", help="Debug AI agent recordings for mistakes", rich_help_panel="Advanced")(debug_command)

# NEW: install/uninstall commands (v2.6.0 - global auto-recording)
from epi_cli.install import app as install_app
app.add_typer(
    install_app,
    name="global",
    help="Install/uninstall EPI auto-recording globally",
    rich_help_panel="Advanced",
)

from epi_cli.policy import app as policy_app
app.add_typer(
    policy_app,
    name="policy",
    help="Create, explain, and validate epi_policy.json rule files",
    rich_help_panel="Everyday",
)

# NEW: fault intelligence commands (v2.8.0)
from epi_cli.review import app as review_app
app.add_typer(
    review_app,
    name="review",
    help="Review fault analysis results for a saved case file",
    invoke_without_command=True,
    no_args_is_help=False,
    rich_help_panel="Everyday",
)

from epi_cli.approvers import app as approvers_app
app.add_typer(
    approvers_app,
    name="approvers",
    help="Pin human approvers and hold their own keys (human sign-off)",
    rich_help_panel="Everyday",
)

from epi_cli.witness import app as witness_app
app.add_typer(
    witness_app,
    name="witness",
    help="Customer witness: seal reports (status/flush/drop), gap audit, heartbeat, and the receiver (serve)",
    rich_help_panel="Everyday",
)

from epi_cli.release import app as release_app
app.add_typer(
    release_app,
    name="release",
    help="Signed release records: pin policy/prompts/models/code, approve, and list versions",
    rich_help_panel="Everyday",
)

from epi_cli.approval import app as approval_app
app.add_typer(
    approval_app,
    name="approval",
    help="Pre-action approvals: list requests, sign on the approver's machine, export/import",
    rich_help_panel="Everyday",
)

from epi_cli.oversight import app as oversight_app
app.add_typer(
    oversight_app,
    name="oversight",
    help="Oversight: decisions by outcome, model and approval over a period, from your files and your witness log",
    rich_help_panel="Everyday",
)

from epi_cli.cloud import app as cloud_app
app.add_typer(
    cloud_app,
    name="cloud",
    help="EPI Cloud: connect this computer (epi cloud login), push runs, check status",
    rich_help_panel="Start here",
)

# `gateway` and `connect` live in EPI Enterprise (epi-enterprise).
# PAID_COMMANDS explains their absence instead of a bare parse error.

from epi_cli.dev import app as dev_app
app.add_typer(
    dev_app,
    name="dev",
    help="Zero-friction sample AI run -> browser repro -> verify flow",
    rich_help_panel="Advanced",
)
# 'epi demo' is an alias for 'epi dev' for discoverability
app.add_typer(
    dev_app,
    name="demo",
    help="Try EPI in 60s: record → seal → verify → view (no API key). Use --review for team inbox UI.",
    rich_help_panel="Start here",
)

from epi_cli.export_summary import export_summary_command
app.command(
    name="export-summary",
    help="Export a human-readable HTML or text summary of a .epi case file",
    rich_help_panel="Everyday",
)(export_summary_command)

from epi_cli.importer import app as import_app
app.add_typer(
    import_app,
    name="import",
    help="Import external evidence into a sealed .epi case file",
    rich_help_panel="Advanced",
)

from epi_cli.telemetry import app as telemetry_app
app.add_typer(
    telemetry_app,
    name="telemetry",
    help="Manage opt-in telemetry and pilot signup",
    rich_help_panel="Team",
)

from epi_cli.auth_cmd import app as auth_app
app.add_typer(auth_app, name="auth", help="EPI Cloud identity (optional)", rich_help_panel="Team")


@app.command("join-pilot", rich_help_panel="Team")
def join_pilot(
    email: str = typer.Option("", "--email", help="Your email"),
    name: str = typer.Option("", "--name", help="Your full name"),
    org: str = typer.Option("", "--org", help="Your organization"),
    role: str = typer.Option("", "--role", help="Your role"),
    use_case: str = typer.Option(
        "",
        "--use-case",
        help="Pilot use case: debugging | governance | compliance | agt integration | ci/cd | other",
    ),
    consent_to_contact: bool = typer.Option(False, "--consent-to-contact", help="Allow EPI to contact you"),
) -> None:
    """Join the EPI Pilot program. Telemetry will be enabled so we can link your install ID."""
    from rich.prompt import Confirm, Prompt
    from epi_core import telemetry as telemetry_core

    telemetry_core.enable()

    if _is_interactive():
        if not email:
            email = Prompt.ask("Email")
        if not name:
            name = Prompt.ask("Name", default="")
        if not org:
            org = Prompt.ask("Organization", default="")
        if not role:
            role = Prompt.ask("Role", default="")
        if not use_case:
            use_case = Prompt.ask(
                "Use case",
                choices=["debugging", "governance", "compliance", "agt integration", "ci/cd", "other"],
                default="other",
            )
        if not consent_to_contact:
            consent_to_contact = Confirm.ask("Allow EPI to contact you about the pilot", default=False)

    try:
        signup = telemetry_core.build_pilot_signup(
            email=email,
            org=org,
            role=role,
            use_case=use_case,
            consent_to_contact=consent_to_contact,
            link_telemetry=True,
        )
        if name:
            signup["name"] = name.strip()[:200]
    except telemetry_core.TelemetryError as exc:
        console.print(f"[red][FAIL][/red] {exc}")
        raise typer.Exit(1) from exc

    delivered = telemetry_core.submit_pilot_signup(signup)
    if delivered:
        console.print("[green][OK][/green] Pilot signup submitted")
    else:
        console.print("[yellow][!][/yellow] Pilot signup saved locally; backend submission will retry later.")
    console.print(f"[dim]Local signup: {telemetry_core.pilot_signup_path()}[/dim]")

try:
    from epi_cli.scitt import app as scitt_app
    app.add_typer(
        scitt_app,
        name="scitt",
        help="Register and verify SCITT transparency receipts",
        rich_help_panel="Advanced",
    )
except ImportError:
    pass  # cbor2 missing — should never happen since it's a core dependency

try:
    from epi_cli.org_cmd import app as org_app
    app.add_typer(
        org_app,
        name="org",
        help="Org trust bundles: customer-signed key history for offline verification",
        rich_help_panel="Team",
    )
except ImportError:
    pass

try:
    from epi_cli.agt_cmd import app as agt_cmd_app
    app.add_typer(
        agt_cmd_app,
        name="agt",
        help="AGT adapter — evidence receipts and raw audit imports",
        rich_help_panel="Advanced",
    )
except ImportError:
    pass

# `epi integrate` lives in EPI Enterprise; PAID_COMMANDS explains its absence.


@app.command(rich_help_panel="Everyday")
def analyze(
    epi_file: str = typer.Argument(..., help="Path or name of .epi file"),
    policy: Path | None = typer.Option(
        None,
        "--policy",
        help="Simulate a different policy against this artifact (read-only, does not modify the artifact).",
    ),
    fail_on_not_checked: bool = typer.Option(
        False,
        "--fail-on-not-checked",
        help="Exit 1 when any policy rule was not checked against this run (its action or field never appeared), for CI.",
    ),
    allow_tampered: bool = typer.Option(
        False,
        "--allow-tampered",
        help="Analyse even when the file was changed after sealing (forensics). The warning is printed at the top and bottom, and the exit code is still 1.",
    ),
    fail_on_fault: bool = typer.Option(
        False,
        "--fail-on-fault",
        help="Exit 2 when the analysis finds a fault, for CI (1 still means tampered/not-checked). Without this flag faults exit 0 as before.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Print a JSON object (including integrity_ok) instead of the human summary.",
    ),
):
    """Show fault analysis summary without opening the viewer.

    Use --policy <file> to test a new policy against an existing recording
    without re-running the agent workflow.
    """

    # Direct-call tests bypass Typer, leaving OptionInfo objects in place of
    # booleans; normalise to their declared defaults.
    def _flag(value) -> bool:
        return bool(getattr(value, "default", value))

    allow_tampered = _flag(allow_tampered)
    fail_on_fault = _flag(fail_on_fault)
    fail_on_not_checked = _flag(fail_on_not_checked)
    json_output = _flag(json_output)

    from epi_cli.view import _resolve_epi_file

    try:
        epi_path = _resolve_epi_file(epi_file)
    except FileNotFoundError:
        console.print(f"[red][X] File not found:[/red] {epi_file}")
        raise typer.Exit(1)

    try:
        EPIContainer.detect_container_format(epi_path)
    except Exception:
        console.print(f"[red][X] Not a valid .epi file.[/red]")
        raise typer.Exit(1)

    # Integrity gate (QA-008): analysis of a changed file describes content
    # that is not the original record, so refuse before analysing unless
    # --allow-tampered was given for forensics. Reuses verify's own
    # integrity + chain checks.
    _integrity_ok = True
    _integrity_detail = ""
    try:
        _ok, _mismatches = EPIContainer.verify_integrity(epi_path)
        if not _ok:
            _integrity_ok = False
            _integrity_detail = "; ".join(
                f"{name}: {msg}" for name, msg in sorted(_mismatches.items())
            )
        else:
            from epi_cli.verify import _verify_step_chain

            _spec = None
            try:
                _spec = EPIContainer.read_manifest(epi_path).spec_version
            except Exception:
                _spec = None
            _chain_ok, _breaks = _verify_step_chain(
                EPIContainer.read_steps(epi_path), spec_version=_spec
            )
            if not _chain_ok:
                _integrity_ok = False
                _integrity_detail = "; ".join(_breaks)
    except Exception as _exc:  # container-level failure is an integrity failure
        _integrity_ok = False
        _integrity_detail = str(_exc)

    _tamper_warning = (
        "This file was changed after sealing — the analysis below describes "
        "content that is not the original record."
        + (f" ({_integrity_detail})" if _integrity_detail else "")
    )

    def _finish(code: int) -> None:
        if allow_tampered and not _integrity_ok:
            console.print(f"[red][!] {_tamper_warning}[/red]")
        raise typer.Exit(code)

    def _exit_for(*, fault: bool, not_checked: bool) -> int:
        if not _integrity_ok:
            return 1
        if fail_on_not_checked and not_checked:
            return 1
        if fail_on_fault and fault:
            return 2
        return 0

    if not _integrity_ok and not allow_tampered:
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "integrity_ok": False,
                        "fault_detected": None,
                        "detail": _integrity_detail,
                    }
                )
            )
        else:
            console.print(f"[red][!] {_tamper_warning}[/red]")
        raise typer.Exit(1)
    if not _integrity_ok and allow_tampered and not json_output:
        console.print(f"[red][!] {_tamper_warning}[/red]")

    try:
        analysis = EPIContainer.read_member_json(epi_path, "analysis.json")
    except ValueError:
        if json_output:
            typer.echo(
                json.dumps(
                    {
                        "integrity_ok": _integrity_ok,
                        "fault_detected": None,
                        "detail": "no analysis.json in artifact",
                    }
                )
            )
            _finish(1 if not _integrity_ok else 0)
        console.print(f"[yellow]No analysis.json in {epi_path.name}[/yellow]")
        console.print("[dim]This case file predates the Fault Intelligence layer.[/dim]")
        _finish(1 if not _integrity_ok else 0)

    if not isinstance(analysis, dict):
        console.print(f"[red][X] analysis.json is not a JSON object in {epi_path.name}.[/red]")
        _finish(1)

    from rich.markup import escape as _rich_escape

    def _not_checked_items(pe) -> list[dict]:
        if not isinstance(pe, dict):
            return []
        return [
            r for r in (pe.get("results") or [])
            if isinstance(r, dict) and r.get("status") == "not_checked"
        ]

    def _print_not_checked(items: list[dict]) -> None:
        if not items:
            return
        console.print(
            f"[bold yellow]\u26a0 {len(items)} policy rule(s) were NOT checked against this run "
            "(not a pass — the rule's action or field never appeared):[/bold yellow]"
        )
        for _r in items:
            _label = f"{_r.get('rule_id', '?')} {_r.get('rule_name', '')}".strip()
            _reason = _r.get("not_checked_reason") or _r.get("plain_english") or ""
            console.print(f"  [yellow]{_rich_escape(_label)}[/yellow] [dim]{_rich_escape(str(_reason))}[/dim]")
            _sugs = _r.get("suggestions") or []
            if _sugs:
                console.print(f"  [dim]Suggestions: {_rich_escape(', '.join(str(s) for s in _sugs))}[/dim]")
        console.print("[dim]Run [bold]epi policy test[/bold] on real runs to fix rule names.[/dim]")

    # Dry-run: re-analyze with a different policy (read-only)
    if policy and isinstance(policy, Path):
        if not policy.exists():
            console.print(f"[red][X] Policy file not found:[/red] {policy}")
            raise typer.Exit(1)
        try:
            import json as _json
            from epi_core.policy import EPIPolicy as _EPIPolicy
            from epi_core.fault_analyzer import FaultAnalyzer as _FaultAnalyzer
            sim_policy = _EPIPolicy.model_validate_json(policy.read_text(encoding="utf-8"))
            steps_list = EPIContainer.read_steps(epi_path)
            steps_jsonl = "\n".join(_json.dumps(s) for s in steps_list)
            sim_result = _FaultAnalyzer(policy=sim_policy).analyze(steps_jsonl)
            sim_dict = sim_result.to_dict()
            if json_output:
                _sim_pe = sim_result.to_policy_evaluation_dict()
                _sim_items = _not_checked_items(_sim_pe)
                typer.echo(
                    json.dumps(
                        {
                            "integrity_ok": _integrity_ok,
                            "fault_detected": bool(sim_dict.get("fault_detected")),
                            "not_checked_rules": len(_sim_items),
                            "policy_fingerprint": _sim_pe.get("policy_fingerprint")
                            if isinstance(_sim_pe, dict)
                            else None,
                            "policy_simulation": True,
                            "warning": _tamper_warning
                            if allow_tampered and not _integrity_ok
                            else None,
                        }
                    )
                )
                _finish(
                    _exit_for(
                        fault=bool(sim_dict.get("fault_detected")),
                        not_checked=bool(_sim_items),
                    )
                )
            console.print(f"\n[bold cyan]Policy simulation[/bold cyan] — [bold]{policy.name}[/bold] against [bold]{epi_path.name}[/bold]")
            console.print(f"[dim](Read-only. The artifact is not modified.)[/dim]\n")
            sim_fault = sim_dict.get("primary_fault")
            if sim_dict.get("fault_detected") and sim_fault:
                sev = sim_fault.get("severity", "").upper()
                sev_color = {"CRITICAL": "red", "HIGH": "yellow", "MEDIUM": "blue"}.get(sev, "white")
                console.print(f"  Verdict:    [bold red]{sim_dict.get('verdict_short', 'FAILED')}[/bold red]")
                console.print(f"  Severity:   [{sev_color}]{sev}[/{sev_color}]")
                if sim_fault.get("rule_id"):
                    console.print(f"  Rule:       {sim_fault['rule_id']} — {sim_fault.get('rule_name', '')}")
                console.print(f"  Step:       {sim_fault.get('step_number', '?')}")
                console.print(f"\n  {sim_fault.get('plain_english', '')}")
                secondary = sim_dict.get("secondary_flags", [])
                if secondary:
                    console.print(f"\n  [dim]{len(secondary)} secondary flag(s) also found.[/dim]")
            else:
                console.print(f"  Verdict:    [bold green]{sim_dict.get('verdict_short', 'No fault')}[/bold green]")
                console.print("  No violations detected with the simulated policy.")
            _sim_pe = sim_result.to_policy_evaluation_dict()
            _sim_items = _not_checked_items(_sim_pe)
            _print_not_checked(_sim_items)
            if isinstance(_sim_pe, dict) and _sim_pe.get("policy_fingerprint"):
                typer.echo(f"Policy fingerprint: {_sim_pe['policy_fingerprint']}")
            console.print()
            _finish(
                _exit_for(
                    fault=bool(sim_dict.get("fault_detected")),
                    not_checked=bool(_sim_items),
                )
            )
        except typer.Exit:
            raise
        except Exception as exc:
            console.print(f"[red][X] Policy simulation failed:[/red] {exc}")
            raise typer.Exit(1)

    fault_detected = _analysis_has_fault(analysis)
    detector_errors = analysis.get("detector_errors") or []
    mode = analysis.get("mode", "unknown")
    coverage = analysis.get("coverage", {})
    primary_fault = analysis.get("primary_fault")
    secondary_flags = analysis.get("secondary_flags", []) or []
    display_fault = primary_fault or (secondary_flags[0] if secondary_flags else None)

    steps_recorded = coverage.get("steps_recorded")
    if steps_recorded is None:
        steps_recorded = 0

    # Show no-policy nudge when running in heuristic-only mode
    if mode == "heuristic_only" and not json_output:
        console.print(
            "[yellow][!][/yellow] No [bold]epi_policy.json[/bold] was found for this run. "
            "EPI used heuristic analysis only [dim](less precise)[/dim].\n"
            "    \u2192 Run [bold cyan]epi policy init[/bold cyan] to define compliance rules for your workflow.\n"
        )

    if detector_errors and not json_output:
        console.print(
            f"[yellow][!][/yellow] Analysis incomplete: {len(detector_errors)} detector(s) failed "
            "— a clean-looking result may be missing a fault category.\n"
        )

    # Rules that never applied to this run are not a pass: show them in
    # amber on every path (sealed evaluation, or the analysis counter for
    # files sealed by a version without per-rule detail).
    try:
        _sealed_pe = EPIContainer.read_member_json(epi_path, "policy_evaluation.json")
    except Exception:
        _sealed_pe = None
    not_checked_items = _not_checked_items(_sealed_pe)
    if isinstance(_sealed_pe, dict) and _sealed_pe.get("policy_fingerprint") and not json_output:
        typer.echo(f"Policy fingerprint: {_sealed_pe['policy_fingerprint']}")
    if not_checked_items:
        if not json_output:
            _print_not_checked(not_checked_items)
    elif analysis.get("controls_not_checked"):
        if not json_output:
            console.print(
                f"[bold yellow]\u26a0 {analysis.get('controls_not_checked')} policy rule(s) were NOT checked "
                "against this run (not a pass).[/bold yellow]"
            )
        not_checked_items = [{"rule_id": "?"}]

    if json_output:
        typer.echo(
            json.dumps(
                {
                    "file": epi_path.name,
                    "integrity_ok": _integrity_ok,
                    "fault_detected": fault_detected,
                    "mode": mode,
                    "steps_recorded": steps_recorded,
                    "primary_fault": display_fault,
                    "secondary_flags": len(secondary_flags),
                    "not_checked_rules": len(not_checked_items),
                    "detector_errors": len(detector_errors),
                    "policy_fingerprint": _sealed_pe.get("policy_fingerprint")
                    if isinstance(_sealed_pe, dict)
                    else None,
                    "warning": _tamper_warning
                    if allow_tampered and not _integrity_ok
                    else None,
                }
            )
        )
        _finish(_exit_for(fault=fault_detected, not_checked=bool(not_checked_items)))

    if fault_detected:
        if display_fault is None:
            console.print(f"\n[bold red]FAULT DETECTED[/bold red] — [bold]{epi_path.name}[/bold]")
            verdict, impact, action = _analyze_reviewer_guidance(True, steps_recorded)
            console.print(f"  Verdict:    [bold red]{verdict}[/bold red]")
            console.print(f"  Impact:     {impact}")
            console.print(f"  Action:     {action}")
            console.print(f"  Mode:       {mode}")
            console.print("  Details:    The analyzer marked this run for review, but no primary fault summary was embedded.")
            console.print(f"\n  [dim]Run: [cyan]epi view {epi_path.name}[/cyan] to inspect the full case file[/dim]\n")
            _finish(_exit_for(fault=True, not_checked=bool(not_checked_items)))

        fault = display_fault
        sev = fault.get("severity", "").upper()
        sev_color = {"CRITICAL": "red", "HIGH": "yellow", "MEDIUM": "blue"}.get(sev, "white")
        console.print(f"\n[bold red]FAULT DETECTED[/bold red] — [bold]{epi_path.name}[/bold]")
        verdict, impact, action = _analyze_reviewer_guidance(True, steps_recorded)
        console.print(f"  Verdict:    [bold red]{verdict}[/bold red]")
        console.print(f"  Impact:     {impact}")
        console.print(f"  Action:     {action}")
        console.print(f"  Severity:   [{sev_color}]{sev}[/{sev_color}]")
        console.print(f"  Type:       {fault.get('fault_type')}")
        if fault.get("rule_id"):
            console.print(f"  Rule:       {fault['rule_id']} — {fault.get('rule_name', '')}")
        console.print(f"  Step:       {fault.get('step_number', fault.get('step_index', '?'))}")
        console.print(f"\n  {fault.get('plain_english', '')}")

        secondary_count = len(secondary_flags) - (1 if primary_fault is None and secondary_flags else 0)
        if secondary_count > 0:
            console.print(f"\n  [dim]{secondary_count} secondary flag(s) — run [cyan]epi view[/cyan] to inspect[/dim]")

        console.print(f"\n  [dim]Run: [cyan]epi review {epi_path.name}[/cyan] to confirm or dismiss[/dim]\n")
    else:
        if steps_recorded == 0:
            console.print(f"\n[yellow][!][/yellow] [bold]{epi_path.name}[/bold] — No data to analyze")
            verdict, impact, action = _analyze_reviewer_guidance(False, 0)
            console.print(f"  Verdict:    [bold yellow]{verdict}[/bold yellow]")
            console.print(f"  Impact:     {impact}")
            console.print(f"  Action:     {action}")
            console.print(f"  Mode:       {mode}")
            console.print("  Steps:      0 recorded")
            console.print("  Analysis:   Skipped meaningful fault review because no execution steps were captured")
            console.print("\n  [dim]Fix: instrument the workflow with record() or a supported integration, then rerun it.[/dim]\n")
        else:
            if detector_errors:
                console.print(
                    f"\n[yellow][!][/yellow] [bold]{epi_path.name}[/bold] — "
                    "Analysis incomplete (no fault found among detectors that ran)"
                )
            else:
                console.print(f"\n[green][OK][/green] [bold]{epi_path.name}[/bold] — No anomalies detected")
            verdict, impact, action = _analyze_reviewer_guidance(False, steps_recorded)
            if not_checked_items:
                console.print(f"  Verdict:    [bold yellow]{verdict} (some rules not checked)[/bold yellow]")
            else:
                console.print(f"  Verdict:    [bold green]{verdict}[/bold green]")
            console.print(f"  Impact:     {impact}")
            console.print(f"  Action:     {action}")
            console.print(f"  Mode:       {mode}")
            console.print(f"  Steps:      {steps_recorded} recorded, "
                          f"{coverage.get('coverage_percentage', '?')}% coverage")
            # Low/info heuristic observations are notes, not faults (issue #157).
            notes = [
                f for f in ([primary_fault] if primary_fault else []) + secondary_flags
                if isinstance(f, dict) and str(f.get("severity", "")).lower() in ("info", "low")
            ]
            if notes:
                console.print(
                    f"  [dim]Observations: {len(notes)} low-severity heuristic note(s)"
                    " — not a fault[/dim]"
                )
                top = notes[0]
                rid = top.get("rule_id") or ""
                msg = str(top.get("plain_english") or "").strip()
                if rid or msg:
                    console.print(f"  [dim]  {rid} {msg}[/dim]")
            console.print()

    _finish(_exit_for(fault=fault_detected, not_checked=bool(not_checked_items)))


# Windows file association commands
@app.command(rich_help_panel="Everyday")
def associate(
    force: bool = typer.Option(False, "--force", help="Re-register even if already done"),
    system: bool = typer.Option(
        False, "--system",
        help="Write to HKLM (system-wide, all users). Triggers UAC admin prompt. "
             "Permanent — survives Windows updates and Python reinstalls."
    ),
    elevated: bool = typer.Option(False, "--elevated", hidden=True),  # internal flag
):
    """Register .epi file type with the OS so double-clicking opens the viewer.

    By default writes to HKCU (current user only). Use --system for a permanent,
    system-wide association identical to what Docker and VS Code install.
    """
    import sys
    from epi_core.platform.associate import (
        register_file_association, _needs_registration, get_association_diagnostics,
        register_windows_system, _elevate_and_register_system,
    )

    # ── System-wide (HKLM) path ────────────────────────────────────────────
    if system and sys.platform == "win32":
        import ctypes
        if elevated or ctypes.windll.shell32.IsUserAnAdmin():
            # Already elevated — write HKLM directly
            try:
                register_windows_system()
                console.print("[green][OK][/green] .epi registered system-wide (HKLM). Double-click will work for all users.")
                _print_association_diagnostics(console)
            except Exception as e:
                console.print(f"[red][FAIL][/red] {e}")
                raise typer.Exit(1)
        else:
            # Not admin — trigger UAC elevation and re-launch
            console.print("[yellow]→[/yellow] Requesting administrator privileges (UAC prompt)…")
            try:
                _elevate_and_register_system()
                console.print("[green][OK][/green] Elevated process launched. Check the new window for results.")
            except Exception as e:
                console.print(f"[red][FAIL][/red] {e}")
                raise typer.Exit(1)
        return

    # ── Per-user (HKCU) path ───────────────────────────────────────────────
    drift_repair = False
    if sys.platform == "win32" and not force:
        diag = get_association_diagnostics()
        issues = [str(i).lower() for i in diag.get("issues", [])]
        drift_repair = any("does not match the current installation" in issue for issue in issues)
        if drift_repair:
            console.print("[yellow][!][/yellow] Detected stale .epi open command; attempting per-user repair.")

    if not force and not drift_repair and not _needs_registration():
        console.print("[green][OK][/green] .epi file association already registered.")
        _print_association_diagnostics(console)
        return

    success = register_file_association(silent=False, force=(force or drift_repair))

    # Always show post-registration diagnostics so the user can see what was written
    _print_association_diagnostics(console)

    if sys.platform == "win32":
        console.print()
        console.print("[dim]Tip: for a permanent system-wide association (like Docker/VS Code):[/dim]")
        console.print("[dim]  epi associate --system[/dim]")
        console.print("[dim]  (triggers one UAC prompt, then works forever for all users)[/dim]")

    if not success:
        raise typer.Exit(1)


def _print_association_diagnostics(console):
    """Print a summary of the current file association state."""
    import sys
    from epi_core.platform.associate import get_association_diagnostics

    if sys.platform != "win32":
        return

    diag = get_association_diagnostics()
    console.print()

    ext_progid = diag.get("extension_progid")
    reg_cmd = diag.get("registered_command")
    user_choice = diag.get("user_choice")
    assoc_scope = diag.get("association_scope")

    if ext_progid == "EPIRecorder.File":
        console.print(f"  [green][OK][/green] .epi -> {ext_progid}")
    else:
        console.print(f"  [red][X][/red] .epi extension key: {ext_progid or 'MISSING'}")

    if reg_cmd:
        console.print(f"  [green][OK][/green] Open command: {reg_cmd}")
    else:
        console.print("  [red][X][/red] Open command: MISSING")

    if assoc_scope:
        console.print(f"  [green][OK][/green] Association scope: {assoc_scope}")

    if user_choice:
        if user_choice == "EPIRecorder.File":
            console.print(f"  [green][OK][/green] UserChoice: {user_choice}")
        else:
            console.print(f"  [yellow][!][/yellow] UserChoice override: [bold]{user_choice}[/bold]")
            console.print("     [dim]Windows is forcing this file type to open with another app.[/dim]")
            console.print("     [dim]Use 'Open with' -> 'Choose another app' to override.[/dim]")
    else:
        console.print("  [dim]  UserChoice: not set (Windows will use our registration)[/dim]")

    if diag.get("issues"):
        console.print()
        for issue in diag["issues"]:
            console.print(f"  [yellow]![/yellow] {issue}")


@app.command(rich_help_panel="Everyday")
def unassociate():
    """Remove .epi file association from the OS."""
    from epi_core.platform.associate import unregister_file_association
    success = unregister_file_association(silent=False)
    if not success:
        raise typer.Exit(1)

# Phase 1: keys command (for manual key management)
@app.command(rich_help_panel="Everyday")
def keys(
    action: str = typer.Argument(
        ...,
        help="Action: generate, link, list, export, trust, revoke, unrevoke, bundle-export, bundle-import, did, remove-data, registry",
    ),
    key: Optional[str] = typer.Argument(None, help="Key name, path, or bundle path"),
    name: str = typer.Option("default", "--name", "-n", help="Key pair or trusted key name"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing keys"),
    export_format: str = typer.Option("base64", "--format", "-f", help="Export format: base64 or hex"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output path (bundle-export; for export, writes the PEM public key)"),
    domain: Optional[str] = typer.Option(None, "--domain", help="Domain for 'did' action (e.g. vendor.com)"),
    did_path: Optional[str] = typer.Option(None, "--path", help="Optional path for 'did' action (e.g. agents/claims)"),
    key_name: Optional[str] = typer.Option(None, "--key", help="Local signing key for 'did' action (default: default)"),
    from_did: Optional[str] = typer.Option(None, "--from-did", help="DID to resolve and pin for 'trust' action"),
    from_cloud: Optional[str] = typer.Option(
        None, "--from-cloud", help="EPI Cloud org slug to fetch keys from for 'trust' action",
    ),
    cloud_url: Optional[str] = typer.Option(
        None, "--cloud-url", help="EPI Cloud base URL (default: EPI_CLOUD_URL or https://cloud.epilabs.org).",
    ),
    fingerprint: Optional[str] = typer.Option(
        None,
        "--fingerprint",
        help=(
            "'trust': the fingerprint you confirmed with the sender. Required from an .epi "
            "file or --from-cloud; with any other source a key that does not match is refused."
        ),
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="'remove-data': confirm deletion. Without it the command only lists what it would remove.",
    ),
    include_recordings: bool = typer.Option(
        False,
        "--include-recordings",
        help=(
            "'remove-data': also delete ./epi-recordings/ and ./evidence_vault/ "
            "(sealed .epi evidence). Without it, recordings are kept."
        ),
    ),
    uri: Optional[str] = typer.Option(
        None,
        "--uri",
        help="'link': Ed25519 key in an HSM or KMS (pkcs11:..., awskms:..., gcpkms:...). See docs/KEY-CUSTODY.md.",
    ),
    registry_url: Optional[str] = typer.Option(
        None,
        "--registry-url",
        help="'registry sync': registry URL to download (default: EPI_TRUSTED_REGISTRY_URL or the EPI Labs public registry).",
    ),
):
    """Manage Ed25519 key pairs and the local trust registry.

    Trust a sender (the safe routes):
      epi keys trust vendor.pub --name acme --fingerprint "6090 c0d9 4782 bb06"
      epi keys trust file.epi --name acme --fingerprint "6090 c0d9 4782 bb06"
        (use the fingerprint the sender read to you, never one copied from the file)
      epi keys trust --from-did did:web:vendor.example --name acme
    With --fingerprint, a key that does not match is refused and nothing is pinned.

    Other actions: generate, list, export, revoke, unrevoke, bundle-export,
    bundle-import, did, remove-data, registry (sync the public trust
    registry into a local copy that offline verify can use).

    Where data lives: private keys live in EPI_KEYS_DIR or $EPI_HOME/keys
    (else ~/.epi/keys), trust pins in EPI_TRUSTED_KEYS_DIR or
    $EPI_HOME/trusted_keys (else ~/.epi/trusted_keys); recordings are in ./epi-recordings/ and
    gateway evidence in ./evidence_vault/. `epi keys remove-data` deletes only
    rebuildable caches (the view cache) by default; add
    --include-recordings to delete recordings too. It lists every file first,
    requires --yes, and never deletes keys, trust pins, the seal ledger, witness
    state or configuration.
    """
    from epi_cli.keys import KeyManager, print_keys_table
    from epi_core.keys import FingerprintMismatchError
    from epi_core.trust import TrustRegistry

    # Direct-call tolerance: when this function is invoked without typer
    # (tests/test_main.py calls it directly), the new Option params arrive as
    # typer OptionInfo sentinels instead of resolved values.
    def _resolve_opt(value, default=None):
        if isinstance(value, typer.models.OptionInfo):
            return default
        return value

    domain = _resolve_opt(domain)
    did_path = _resolve_opt(did_path)
    key_name = _resolve_opt(key_name)
    from_did = _resolve_opt(from_did)
    from_cloud = _resolve_opt(from_cloud)
    cloud_url = _resolve_opt(cloud_url)
    fingerprint = _resolve_opt(fingerprint)
    uri = _resolve_opt(uri)
    registry_url = _resolve_opt(registry_url)
    yes = bool(_resolve_opt(yes, False))
    include_recordings = bool(_resolve_opt(include_recordings, False))

    key_manager = KeyManager()
    trusted_keys_dir = TrustRegistry().trusted_keys_dir

    if action == "registry":
        from epi_core.trust import (
            load_synced_registry,
            sync_trust_registry,
            synced_registry_path,
        )

        sub = (key or "").strip().lower()
        if sub == "sync":
            try:
                synced_path = sync_trust_registry(trusted_keys_dir, registry_url)
            except Exception as exc:
                console.print(f"[red][FAIL][/red] Registry sync failed: {exc}")
                raise typer.Exit(1)
            console.print(f"[green][OK][/green] Trust registry synced to {synced_path}")
            console.print(
                "[dim]Offline `epi verify` now honours this copy (listings stay "
                "informational; revocations apply).[/dim]"
            )
            return
        if sub in ("", "status", "list"):
            synced_path = synced_registry_path(trusted_keys_dir)
            _data, _date = load_synced_registry(trusted_keys_dir)
            if _data is None:
                console.print(f"No synced registry copy at {synced_path}.")
                console.print("[dim]Run: epi keys registry sync[/dim]")
            else:
                console.print(f"[green][OK][/green] Synced registry copy: {synced_path}")
                console.print(f"  Synced: {_date or 'unknown date'}")
            return
        console.print(f"[red][FAIL][/red] Unknown registry action: {key!r} (use sync or status)")
        raise typer.Exit(1)

    if action == "remove-data":
        # Allow-list only: delete just true caches that EPI can rebuild without
        # changing any future seal or verification. Seal ledgers, witness state,
        # keys, trust/approver registries, credentials and configuration are
        # integrity state and are never deleted, in any mode.
        import shutil as _shutil

        from epi_core.paths import approver_keys_dir as _approver_keys_dir
        from epi_core.paths import keys_dir as _keys_dir
        from epi_core.paths import legacy_home_state_dir as _legacy_home_state_dir
        from epi_core.paths import state_dir as _state_dir
        from epi_core.paths import trusted_approvers_dir as _trusted_approvers_dir
        from epi_core.paths import trusted_keys_dir as _trusted_keys_dir

        state = _state_dir()
        real_epi = _legacy_home_state_dir()
        # Cache targets: the resolved state dir, plus the legacy real-home
        # locations EPI wrote before EPI_HOME was honoured everywhere
        # (view cache, fetched SCITT keys). Integrity state under either
        # root is protected below and never deleted.
        _roots = [state] if state.resolve() == real_epi.resolve() else [state, real_epi]
        allowed_cache_paths: list[Path] = [
            *(root / "view-cache" for root in _roots),
            # Legacy fetched SCITT keys: verify no longer reads or writes
            # this cache (keys must be pinned), so it is safe to delete.
            *(root / "scitt_service_keys" for root in _roots),
        ]

        protected = {
            _keys_dir(),
            _trusted_keys_dir(),
            _trusted_approvers_dir(),
            _approver_keys_dir(),
            real_epi / "keys",
            real_epi / "trusted_keys",
            real_epi / "trusted_approvers",
            real_epi / "approver_keys",
            key_manager.keys_dir,
            trusted_keys_dir,
        }
        protected = {p.expanduser().resolve() for p in protected}

        def _unsafe(path: Path) -> bool:
            rp = path.expanduser().resolve()
            if rp == Path(rp.anchor) or rp == Path.home().resolve():
                return True
            for protect in protected:
                if rp == protect or protect in rp.parents or rp in protect.parents:
                    return True
            return False

        unique_cache: list[Path] = []
        seen: set[str] = set()
        for path in allowed_cache_paths:
            key = str(path.expanduser().resolve())
            if key in seen or not path.exists() or _unsafe(path):
                continue
            seen.add(key)
            unique_cache.append(path)
        cache_targets = sorted(unique_cache)

        recording_targets: list[Path] = []
        if include_recordings:
            for path in (
                Path(os.getenv("EPI_RECORDINGS_DIR", "epi-recordings")),
                Path(os.getenv("EPI_GATEWAY_STORAGE_DIR", "evidence_vault")),
            ):
                if path.exists() and not _unsafe(path):
                    recording_targets.append(path)

        def _files_under(path: Path) -> list[Path]:
            if path.is_file():
                return [path]
            if path.is_dir():
                return sorted(p for p in path.rglob("*") if p.is_file())
            return []

        if not cache_targets and not recording_targets:
            console.print("Nothing to remove.")
            if not include_recordings:
                console.print(
                    "  [dim]Recordings in ./epi-recordings/ and ./evidence_vault/ are "
                    "kept. Add --include-recordings to delete them.[/dim]"
                )
            return

        console.print(
            "[bold]This would delete local caches"
            + (" and recordings" if include_recordings else "")
            + ":[/bold]"
        )
        for path in cache_targets + recording_targets:
            for item in _files_under(path):
                console.print(f"  {item}", soft_wrap=True, markup=False)
        if include_recordings:
            console.print(
                "  [dim]Recordings requested with --include-recordings.[/dim]"
            )
        else:
            console.print(
                "  [dim]Recordings in ./epi-recordings/ and ./evidence_vault/ are "
                "kept. Add --include-recordings to delete them.[/dim]"
            )
        console.print(
            "  [dim]Keys, trust pins, credentials, configuration and integrity "
            "state (seal ledger, witness outbox, trust/approver registries) are "
            "NEVER deleted.[/dim]"
        )
        if not yes:
            # A preview is a success: exit 0 whether or not there is anything
            # to list, so scripts can run it safely.
            console.print(
                "[yellow]Nothing was deleted: this was a preview, run without --yes.[/yellow] "
                "Re-run the same command with --yes to delete the files listed."
            )
            return
        for path in cache_targets + recording_targets:
            if path.is_dir():
                _shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        console.print(
            "[green][OK][/green] Local caches removed."
            + (" Recordings removed." if include_recordings else " Recordings kept.")
        )
        return

    if action == "generate":
        try:
            private_path, public_path = key_manager.generate_keypair(name, overwrite=overwrite)
            console.print(f"\n[bold green][OK] Generated key pair:[/bold green] {name}")
            console.print(f"  [cyan]Private:[/cyan] {private_path}")
            console.print(f"  [cyan]Public:[/cyan]  {public_path}")
            try:
                from epi_core.keys import key_fingerprint as _key_fp

                console.print(
                    f"  [cyan]Fingerprint:[/cyan] {_key_fp(key_manager.load_public_key(name).hex())}"
                )
            except Exception:
                pass
            console.print(
                "\n[dim]Tip: customers pin this key to see IDENTITY PINNED. Send them "
                "[cyan]epi keys export[/cyan] (or publish [cyan]epi keys did --domain ...[/cyan]) "
                "and read them the fingerprint by phone.[/dim]\n"
            )
        except (FileExistsError, ValueError) as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)

    elif action == "link":
        from epi_core.keys import key_fingerprint as _key_fp
        from epi_core.signers import ExternalSignerError

        link_uri = uri or key
        if not link_uri:
            console.print("[red][FAIL][/red] Give the vault key: epi keys link --name default --uri <uri>")
            raise typer.Exit(1)
        try:
            signer_path, public_hex = key_manager.link_external_key(name, link_uri, overwrite=overwrite)
        except (FileExistsError, ExternalSignerError, ValueError) as e:
            console.print(f"[red][FAIL][/red] {e}")
            raise typer.Exit(1)
        console.print(f"\n[bold green][OK] Linked key:[/bold green] {name} -> {link_uri}")
        console.print(f"  [cyan]Link file:[/cyan]   {signer_path}  [dim](no secrets)[/dim]")
        console.print(f"  [cyan]Fingerprint:[/cyan] {_key_fp(public_hex)}")
        console.print(
            "\n[dim]The private key stays in the vault; EPI signs through it. Check this "
            "fingerprint against the public key your vault reports (see docs/KEY-CUSTODY.md).[/dim]\n"
        )

    elif action == "list":
        keys_list = key_manager.list_keys()
        print_keys_table(keys_list)
        try:
            from epi_cli.keys import print_trusted_keys_table
            from epi_core.trust import TrustRegistry

            print_trusted_keys_table(TrustRegistry().trusted_keys_dir)
        except Exception:
            pass

    elif action == "export":
        try:
            effective_name = key if key and name == "default" else name
            public_key_b64 = key_manager.export_public_key(effective_name)
            fmt = export_format.lower().strip()
            if fmt == "hex":
                import base64
                public_key_out = base64.b64decode(public_key_b64).hex()
                label = "hex-encoded Ed25519 raw public key (64 hex chars)"
            elif fmt in ("base64", "b64"):
                public_key_out = public_key_b64
                label = "base64-encoded Ed25519 raw public key, 32 bytes"
            else:
                console.print(f"[red][FAIL] Unknown export format:[/red] {export_format}")
                console.print("[dim]Valid formats: base64, hex[/dim]")
                raise typer.Exit(1)
            if isinstance(out, Path):
                # --out (export only; bundle-export has its own): write the
                # PEM public key to the path instead of printing key
                # material. The fingerprint below still prints for phones.
                import base64 as _b64mod

                from cryptography.hazmat.primitives import serialization as _ser
                from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                    Ed25519PublicKey as _EdPub,
                )

                _pem = _EdPub.from_public_bytes(
                    _b64mod.b64decode(public_key_b64)
                ).public_bytes(
                    encoding=_ser.Encoding.PEM,
                    format=_ser.PublicFormat.SubjectPublicKeyInfo,
                )
                out.write_bytes(_pem)
                try:
                    os.chmod(out, 0o644)
                except OSError:
                    pass
                console.print(
                    f"[green][OK][/green] Wrote public key for "
                    f"'{effective_name}' to [cyan]{out}[/cyan]"
                )
            else:
                console.print(f"\n[bold]Public key for '{effective_name}':[/bold] [dim]({label})[/dim]")
                console.print(f"[cyan]{public_key_out}[/cyan]")
            try:
                import base64 as _b64

                from epi_core.keys import key_fingerprint as _key_fp

                console.print(
                    f"[bold]Fingerprint:[/bold] {_key_fp(_b64.b64decode(public_key_b64).hex())}  "
                    "[dim](customers see this in epi verify; confirm it with them by phone)[/dim]\n"
                )
            except Exception:
                console.print()
        except (FileNotFoundError, ValueError) as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)

    elif action == "trust":
        # Everything typed on the command line, read from a key file or from
        # an .epi (e.g. its claimed DID) is shown literally: square brackets in
        # it must not be parsed as Rich markup (dropped text, injected styles,
        # or a MarkupError traceback instead of the refusal message).
        from rich.markup import escape as _esc

        if from_did:
            # Customer onboarding: resolve once, pin the vendor key locally.
            _did = from_did.strip()
            if not _did.startswith("did:web:"):
                console.print(
                    f"[red][FAIL] --from-did must be a did:web DID, got:[/red] {_esc(_did)}"
                )
                raise typer.Exit(1)
            try:
                from epi_core.did_web import (
                    DidResolutionError,
                    KeyNotFoundError,
                    extract_ed25519_key,
                    resolve_did_web,
                )

                doc = resolve_did_web(_did)
                if fingerprint:
                    # A DID may list several keys (rotation). Pin the one the
                    # vendor confirmed, and nothing if none matches.
                    from epi_core.did_web import extract_ed25519_keys
                    from epi_core.keys import fingerprint_matches as _fp_matches

                    _matching = [
                        k for k in extract_ed25519_keys(doc) if _fp_matches(fingerprint, k)
                    ]
                    if not _matching:
                        console.print(
                            "[bold red][FAIL] Not pinned.[/bold red] "
                            f"No key in {_esc(_did)} has the "
                            f"fingerprint you gave ({_esc(fingerprint)})."
                        )
                        console.print(
                            "  Confirm the fingerprint with the vendor by phone before pinning anything."
                        )
                        raise typer.Exit(1)
                    resolved_hex = _matching[0]
                else:
                    resolved_hex = extract_ed25519_key(doc)
            except (DidResolutionError, KeyNotFoundError) as e:
                console.print(f"[red][FAIL] DID resolution failed:[/red] {_esc(str(e))}")
                console.print(
                    "[dim]Offline? Get the vendor's did.json (or their exported key) out of band "
                    "and pin it with: epi keys trust did.json --name <vendor>[/dim]"
                )
                raise typer.Exit(1)
            except Exception as e:
                console.print(f"[red][FAIL] Error:[/red] {_esc(str(e))}")
                raise typer.Exit(1)
            import hashlib as _hashlib
            import tempfile as _tempfile

            from epi_core.keys import key_fingerprint as _key_fp

            _fingerprint = _key_fp(resolved_hex)
            _pin_name = name if name != "default" else _did.replace("did:web:", "").replace(":", "-")[:32]
            _hex_path = Path(_tempfile.mkdtemp()) / f"{_pin_name}.pub"
            try:
                _hex_path.write_text(resolved_hex + "\n", encoding="utf-8")
                target = key_manager.trust_key(
                    _hex_path,
                    trusted_keys_dir=trusted_keys_dir,
                    trusted_name=_pin_name,
                    overwrite=overwrite,
                    expected_fingerprint=fingerprint,
                )
            except (FileExistsError, FileNotFoundError, ValueError) as e:
                console.print(f"[red][FAIL] Error:[/red] {_esc(str(e))}")
                raise typer.Exit(1)
            finally:
                try:
                    _hex_path.unlink(missing_ok=True)
                except Exception:
                    pass
            console.print(
                f"\n[bold green][OK] Trusted key from {_esc(_did)}:[/bold green] "
                f"{_esc(str(target))}"
            )
            if fingerprint:
                # trust_key already refused anything else: this is the key
                # whose fingerprint was confirmed, so don't ask to check it again.
                console.print(
                    f"  [cyan]Fingerprint:[/cyan] {_fingerprint}  "
                    "[green](matches the fingerprint you typed)[/green]"
                )
            else:
                console.print(
                    f"  [cyan]Fingerprint (confirm with the vendor):[/cyan] {_fingerprint}"
                )
            console.print(
                "[dim]Files sealed by any other key now report NOT A KEY YOU TRUST. "
                "For key rotation, pin each key in the vendor did.json.[/dim]\n"
            )
            return
        elif from_cloud:
            # Pin from the vendor's EPI Cloud key registry. The registry is
            # informational only, so this still requires the fingerprint you
            # confirmed with the sender — fetching alone never pins anything.
            import json as _json
            import os as _os
            import tempfile as _tempfile2
            import urllib.request as _urlreq

            _slug = str(from_cloud).strip().strip("/")
            if not fingerprint:
                console.print(
                    "[red][FAIL] Not pinned.[/red] A cloud key registry only lists keys — "
                    "anyone can read it, so reading it trusts no one."
                )
                console.print(
                    "  1. Ask the sender (by phone, not by email from the same source) "
                    "to read you THEIR fingerprint."
                )
                console.print(
                    "  2. Only if theirs matches a key below: "
                    f"epi keys trust --from-cloud {_esc(_slug)} "
                    '--fingerprint "<the fingerprint the sender read to you>" --name <sender>'
                )
                raise typer.Exit(1)
            from epi_cli._shared import http_url_only

            _base = http_url_only(
                cloud_url or _os.environ.get("EPI_CLOUD_URL") or "https://cloud.epilabs.org"
            ).rstrip("/")
            try:
                # Scheme is checked by http_url_only above.
                with _urlreq.urlopen(f"{_base}/o/{_slug}/keys.json", timeout=15) as _res:  # nosec B310
                    _doc = _json.loads(_res.read().decode("utf-8"))
            except Exception as e:
                console.print(f"[red][FAIL] Could not fetch the key registry:[/red] {_esc(str(e))}")
                raise typer.Exit(1) from e
            from epi_core.keys import fingerprint_matches as _fp_matches

            # Match on the fingerprint computed here from each listed key. The
            # registry's own "fingerprint" field is ignored: a registry could
            # list the sender's fingerprint next to somebody else's key.
            _match = None
            for _entry in (_doc.get("keys") or []):
                _pk = str(_entry.get("public_key") or "").strip().lower()
                if len(_pk) == 64 and _fp_matches(fingerprint, _pk):
                    _match = _entry
                    break
            if _match is None:
                console.print(
                    "[red][FAIL] Not pinned.[/red] No key in the vendor registry matches "
                    "the fingerprint you confirmed. Do not pin anything else."
                )
                raise typer.Exit(1)
            if _match.get("revoked_at"):
                console.print(
                    "[red][FAIL] Not pinned.[/red] The matching key is revoked in the registry. "
                    "Ask the sender for their current key."
                )
                raise typer.Exit(1)
            _pin_name = name if name != "default" else _slug.replace("/", "-")[:32]
            _hex_path = Path(_tempfile2.mkdtemp()) / f"{_pin_name}.pub"
            try:
                _hex_path.write_text(str(_match.get("public_key", "")).strip().lower() + "\n", encoding="utf-8")
                target = key_manager.trust_key(
                    _hex_path,
                    trusted_keys_dir=trusted_keys_dir,
                    trusted_name=_pin_name,
                    overwrite=overwrite,
                    expected_fingerprint=fingerprint,
                )
            except (FileExistsError, FileNotFoundError, ValueError) as e:
                console.print(f"[red][FAIL] Error:[/red] {_esc(str(e))}")
                raise typer.Exit(1)
            finally:
                try:
                    _hex_path.unlink(missing_ok=True)
                except Exception:
                    pass
            console.print(
                f"\n[bold green][OK] Trusted key from {_esc(_slug)} (cloud registry):[/bold green] "
                f"{_esc(str(target))}"
            )
            console.print(
                "[dim]Pinned because the fingerprint matched what the sender confirmed — "
                "not because the registry listed it.[/dim]\n"
            )
            return
        elif not key:
            console.print("[red][FAIL] trust requires a key name, PEM path, or .epi path.[/red]")
            console.print(
                "[dim]Usage:[/dim]\n"
                "[dim]  epi keys trust default[/dim]\n"
                "[dim]  epi keys trust sealer.pub --name sealer[/dim]\n"
                '[dim]  epi keys trust "C:\\path\\artifact.epi" --name sealer[/dim]\n'
                "[dim]  epi keys trust --from-did did:web:vendor.com --name vendor[/dim]\n"
                "[dim]  (from .epi: pins manifest.public_key into ~/.epi/trusted_keys/)[/dim]"
            )
            raise typer.Exit(1)
        try:
            # For .epi sources, default trusted name to workflow/stem if --name left at default
            trusted_name = None if name == "default" else name
            source_path = Path(key)
            if source_path.exists() and source_path.suffix.lower() == ".epi":
                # Pinning the key a file carries proves nothing unless the
                # sender confirmed it: an attacker's file carries the
                # attacker's key. Require the confirmed fingerprint.
                from epi_core.container import EPIContainer
                from epi_core.keys import key_fingerprint as _key_fp

                _file_pk = getattr(EPIContainer.read_manifest(source_path), "public_key", None)
                if not _file_pk:
                    console.print("[red][FAIL] This file is unsigned; there is no key to trust.[/red]")
                    raise typer.Exit(1)
                _file_fp = _key_fp(_file_pk)
                _norm = lambda v: "".join(str(v or "").split()).lower()  # noqa: E731
                if not fingerprint or _norm(fingerprint) != _norm(_file_fp):
                    if fingerprint:
                        console.print(
                            "[bold red][FAIL] Not pinned.[/bold red] The fingerprint you typed "
                            "does NOT match the key that signed this file."
                        )
                        console.print(f"  You typed:      [bold]{_esc(fingerprint)}[/bold]")
                        console.print(f"  This file's key: [bold]{_file_fp}[/bold]")
                        console.print(
                            "  Do not trust this file. Confirm the sender's fingerprint by phone "
                            "before pinning anything."
                        )
                    else:
                        console.print(
                            "[red][FAIL] Not pinned.[/red] A file can carry anyone's key, so pinning "
                            "from a file needs the fingerprint you confirmed with the sender."
                        )
                        console.print(f"  This file's key fingerprint: [bold]{_file_fp}[/bold]")
                    console.print(
                        "  1. Ask the sender (by phone, not by email from the same source) to read "
                        "you THEIR fingerprint. Do not copy the one above."
                    )
                    console.print(
                        "  2. Only if theirs matches: "
                        f'epi keys trust "{_esc(key)}" --name <sender> '
                        '--fingerprint "<the fingerprint the sender read to you>"'
                    )
                    console.print(
                        "  Better: pin from the sender directly — epi keys trust --from-did "
                        "did:web:<their-domain>, or their key file."
                    )
                    raise typer.Exit(1)
                # Already trusting someone else? An attacker's file claiming a
                # known sender is the classic way to get pinned.
                try:
                    _others = []
                    for _p in sorted(Path(trusted_keys_dir).glob("*.pub")):
                        _h = _p.read_text(encoding="utf-8").strip().lower()
                        if _h != _file_pk.strip().lower():
                            _others.append(f"{_esc(_p.stem)} ({_key_fp(_h)})")
                    _claimed = ((EPIContainer.read_manifest(source_path).governance or {}).get("did"))
                    if _others:
                        console.print(
                            "[bold yellow]Note:[/bold yellow] you already trust "
                            + ", ".join(_others)
                            + ". This file's key is different"
                            + (f" although it claims {_esc(str(_claimed))}" if _claimed else "")
                            + ". If this is the same sender, ask why their key changed."
                        )
                except Exception:
                    pass
            if source_path.exists() and source_path.suffix.lower() == ".epi" and trusted_name is None:
                try:
                    from epi_core.container import EPIContainer

                    man = EPIContainer.read_manifest(source_path)
                    sig = getattr(man, "signature", None) or ""
                    if isinstance(sig, str) and sig.startswith("ed25519:") and sig.count(":") >= 2:
                        trusted_name = sig.split(":")[1][:32]
                    else:
                        trusted_name = source_path.stem[:32]
                except Exception:
                    trusted_name = source_path.stem[:32]

            _intended = Path(trusted_keys_dir) / f"{trusted_name or Path(key).stem}.pub"
            _old_hex = None
            if overwrite and _intended.exists():
                try:
                    _old_hex = _intended.read_text(encoding="utf-8").strip().lower()
                except OSError:
                    _old_hex = None
            if (
                _old_hex
                and source_path.exists()
                and source_path.suffix.lower() == ".epi"
                and _old_hex != str(getattr(
                    __import__("epi_core.container", fromlist=["EPIContainer"])
                    .EPIContainer.read_manifest(source_path), "public_key", "") or "").strip().lower()
            ):
                # Replacing a trusted sender's key with the key some file
                # carries is exactly how an attacker gets pinned. A real key
                # rotation comes from the sender, not from a case file.
                console.print(
                    f"[red][FAIL] Not replaced.[/red] '{_esc(_intended.stem)}' is already "
                    "pinned to a different key, and a case file is not a safe source for a "
                    "new one."
                )
                console.print(
                    "  If the sender really rotated their key, pin the new key from them: "
                    "epi keys trust --from-did did:web:<their-domain> --overwrite, or their "
                    "key file / did.json with --overwrite."
                )
                raise typer.Exit(1)
            target = key_manager.trust_key(
                key,
                trusted_keys_dir=trusted_keys_dir,
                trusted_name=trusted_name,
                overwrite=overwrite,
                expected_fingerprint=fingerprint,
            )
            console.print(f"\n[bold green][OK] Trusted key:[/bold green] {_esc(str(target))}")
            try:
                _new_hex = target.read_text(encoding="utf-8").strip().lower()
                if _old_hex and _old_hex != _new_hex:
                    from epi_core.keys import key_fingerprint as _kfp

                    console.print(
                        "  [bold yellow]Replaced[/bold yellow] the key pinned as "
                        f"'{_esc(target.stem)}': "
                        f"{_kfp(_old_hex)} → {_kfp(_new_hex)}. Files sealed by the old key no "
                        "longer show IDENTITY PINNED."
                    )
            except Exception:
                pass
            try:
                from epi_core.keys import key_fingerprint as _key_fp

                _pinned_hex = target.read_text(encoding="utf-8").strip()
                console.print(
                    f"  [cyan]Fingerprint:[/cyan] {_key_fp(_pinned_hex)}  "
                    + (
                        "[green](matches the fingerprint you typed)[/green]"
                        if fingerprint
                        else "[dim](read it to the sender by phone; it must match theirs)[/dim]"
                    )
                )
                from epi_core.keys import revoked_key_hexes

                if _pinned_hex.lower() in revoked_key_hexes(trusted_keys_dir):
                    console.print(
                        "  [yellow]This key is revoked, so files it sealed still FAIL. "
                        f"Undo the revocation with: epi keys unrevoke {_esc(target.stem)}[/yellow]"
                    )
            except Exception:
                pass
            _is_revoked_now = False
            try:
                from epi_core.keys import revoked_key_hexes as _rkh

                _is_revoked_now = target.read_text(encoding="utf-8").strip().lower() in _rkh(trusted_keys_dir)
            except Exception:
                pass
            if not _is_revoked_now:
                _witness_hint = ""
                try:
                    if Path("received.jsonl").exists():
                        _witness_hint = " --witness-log received.jsonl"
                except Exception:
                    pass
                console.print(
                    f"[dim]Next:[/dim] [cyan]epi verify <file.epi> --policy strict{_witness_hint}[/cyan]"
                    "  — files sealed by this key now show IDENTITY PINNED.\n"
                )
        except FingerprintMismatchError as e:
            console.print(
                "[bold red][FAIL] Not pinned.[/bold red] The fingerprint you typed does NOT "
                "match this key."
            )
            console.print(f"  You typed:      [bold]{_esc(str(e.expected))}[/bold]")
            console.print(f"  This key:       [bold]{e.actual}[/bold]")
            console.print(
                "  Do not trust this key. Confirm the sender's fingerprint by phone "
                "before pinning anything."
            )
            raise typer.Exit(1)
        except (FileExistsError, FileNotFoundError, ValueError) as e:
            console.print(f"[red][FAIL] Error:[/red] {_esc(str(e))}")
            raise typer.Exit(1)

    elif action == "revoke":
        target_name = key or name
        try:
            target = key_manager.revoke_key(target_name, trusted_keys_dir=trusted_keys_dir)
            console.print(f"\n[bold green][OK] Revoked key:[/bold green] {target}")
            try:
                _hex = target.read_text(encoding="utf-8").strip().lower()
                _same = sorted(
                    p.stem for p in trusted_keys_dir.glob("*.pub")
                    if p.read_text(encoding="utf-8").strip().lower() == _hex
                )
                if _same:
                    console.print(
                        f"  Revocation applies to the key: pins {', '.join(_same)} now show revoked."
                    )
            except Exception:
                pass
            console.print(f"  Undo with: [cyan]epi keys unrevoke {target_name}[/cyan]\n")
        except (FileNotFoundError, ValueError) as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)

    elif action == "unrevoke":
        target_name = key or name
        try:
            removed = key_manager.unrevoke_key(target_name, trusted_keys_dir=trusted_keys_dir)
        except FileNotFoundError as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)
        if removed:
            console.print(
                f"\n[bold green][OK] Revocation removed[/bold green] for '{target_name}' "
                f"({len(removed)} marker(s)). Pins with this key are trusted again.\n"
            )
        else:
            console.print(f"[dim]'{target_name}' was not revoked.[/dim]")

    elif action in ("bundle-export", "bundle_export", "bundle"):
        # bundle-export [names...]  OR  bundle as alias when --out set
        from epi_core.keys import export_trust_bundle

        names: list[str] = []
        if key:
            names.append(key)
        # Additional free args not available easily; support comma-separated in key
        if key and "," in key:
            names = [n.strip() for n in key.split(",") if n.strip()]
        out_path = out or Path("epi-trust-bundle.zip")
        try:
            written = export_trust_bundle(
                key_manager,
                out_path,
                names=names or None,
                trusted_keys_dir=trusted_keys_dir,
            )
            console.print(f"\n[bold green][OK] Trust bundle written:[/bold green] {written}")
            console.print(
                "[dim]Share this zip with auditors (public keys only). "
                "They run: [cyan]epi keys bundle-import "
                f"{written.name}[/cyan][/dim]\n"
            )
        except (FileNotFoundError, ValueError) as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)

    elif action in ("bundle-import", "bundle_import"):
        from epi_core.keys import import_trust_bundle

        if not key:
            console.print("[red][FAIL] bundle-import requires a path to the zip.[/red]")
            console.print("[dim]Usage: epi keys bundle-import epi-trust-bundle.zip[/dim]")
            raise typer.Exit(1)
        try:
            imported = import_trust_bundle(
                Path(key),
                trusted_keys_dir=trusted_keys_dir,
                overwrite=overwrite,
            )
            console.print(f"\n[bold green][OK] Imported {len(imported)} trusted key(s):[/bold green]")
            for p in imported:
                console.print(f"  [cyan]{p}[/cyan]")
            console.print(
                "\n[dim]Now [cyan]epi verify file.epi --policy strict[/cyan] can PASS for those sealers.[/dim]\n"
            )
        except (FileNotFoundError, ValueError) as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)

    elif action == "did":
        # Vendor onboarding: publish this machine's key under the vendor domain.
        if not domain:
            console.print("[red][FAIL] did requires --domain.[/red]")
            console.print("[dim]Usage: epi keys did --domain vendor.com [--path agents/claims] [--key default][/dim]")
            raise typer.Exit(1)
        _did_domain = domain.strip().lower()
        if "://" in _did_domain or "/" in _did_domain or " " in _did_domain:
            console.print(f"[red][FAIL] --domain must be a bare domain, got:[/red] {domain}")
            raise typer.Exit(1)
        _key_name = str(key_name or key or "default").strip() or "default"
        _did_path = (did_path or "").strip().strip("/")
        try:
            public_hex = key_manager.load_public_key(_key_name).hex()
        except FileNotFoundError as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)
        if _did_path:
            _did_suffix = ":" + ":".join(_did_path.split("/"))
            _host_url = f"https://{_did_domain}/{_did_path}/did.json"
        else:
            _did_suffix = ""
            _host_url = f"https://{_did_domain}/.well-known/did.json"
        _did = f"did:web:{_did_domain}{_did_suffix}"
        try:
            from epi_core.did_web import did_to_url, generate_did_document

            doc = generate_did_document(_did, public_hex)
            out_path = Path("did.json")
            if out_path.exists() and not overwrite:
                console.print("[red][FAIL] did.json exists here; re-run with --overwrite.[/red]")
                raise typer.Exit(1)
            import json as _json

            out_path.write_text(_json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            assert did_to_url(_did) == _host_url  # hosting URL sanity check
        except typer.Exit:
            raise
        except Exception as e:
            console.print(f"[red][FAIL] Error:[/red] {e}")
            raise typer.Exit(1)
        console.print(f"\n[bold green][OK] Wrote did.json for:[/bold green] {_did}")
        console.print(f"  [cyan]Host it at:[/cyan] {_host_url}")
        try:
            from epi_core.keys import key_fingerprint as _key_fp

            console.print(
                f"  [cyan]Fingerprint:[/cyan] {_key_fp(public_hex)}  "
                "[dim](customers confirm this with you by phone)[/dim]"
            )
        except Exception:
            pass
        console.print("  [dim]Free hosting: GitHub Pages or Cloudflare Pages (any static host works).[/dim]")
        console.print(
            "[dim]Then seal with: [cyan]record(..., did=\"" + _did + "\")[/cyan] "
            "(or EPI_DID), so verifiers bind your key to your domain.[/dim]\n"
        )

    else:
        console.print(f"[red][FAIL] Unknown action:[/red] {action}")
        console.print(
            "[dim]Valid actions: generate, link, list, export, trust, revoke, unrevoke, "
            "bundle-export, bundle-import, did, remove-data, registry[/dim]"
        )
        raise typer.Exit(1)


@app.command(rich_help_panel="Start here")
def init(
    demo_filename: str = typer.Option("epi_demo.py", "--name", "-n", help="Name of the demo script"),
    no_open: bool = typer.Option(False, "--no-open", help="Don't open viewer automatically (for testing)"),
    framework: str = typer.Option(
        "",
        "--framework",
        "-f",
        help="Skip the interactive picker: openai | litellm | langchain | langgraph | generic",
    ),
    github_action: bool = typer.Option(False, "--github-action", help="Add a GitHub Actions EPI evidence workflow."),
    force: bool = typer.Option(False, "--force", help="Overwrite generated onboarding files when they already exist."),
):
    """
    [Wizard] First-time setup wizard. Creates keys, an instrumented demo script, and runs it.
    """
    if not isinstance(demo_filename, str):
        demo_filename = "epi_demo.py"
    if not isinstance(no_open, bool):
        no_open = False
    if not isinstance(github_action, bool):
        github_action = False
    if not isinstance(force, bool):
        force = False

    _known_frameworks = ("openai", "anthropic", "litellm", "langchain", "langgraph", "generic", "plain", "other")
    _fw_flag = framework.strip().lower() if isinstance(framework, str) else ""
    if _fw_flag and _fw_flag not in _known_frameworks and _fw_flag not in {"1", "2", "3", "4", "5"}:
        console.print(
            f"[red][X] Unknown --framework {framework!r}.[/red] "
            "Use one of: openai, anthropic, litellm, langchain, langgraph, generic."
        )
        raise typer.Exit(2)

    console.print("\n[bold magenta]EPI Setup Wizard[/bold magenta]\n")

    # 1. Keys
    from epi_cli.keys import generate_default_keypair_if_missing
    console.print("1. [dim]Checking security keys...[/dim]", end=" ")
    if generate_default_keypair_if_missing(console_output=False):
         console.print("[green]Created![/green]")
    else:
         console.print("[green]Found! [OK][/green]")

    # 2. Demo Script — framework picker
    # Map friendly --framework names to numeric choices
    _FRAMEWORK_ALIASES = {
        "openai": "1", "anthropic": "1",
        "litellm": "2",
        "langchain": "3",
        "langgraph": "4",
        "generic": "5", "plain": "5", "other": "5",
    }
    import sys as _sys
    _interactive = _sys.stdin.isatty() if hasattr(_sys.stdin, "isatty") else False

    # Guard: Typer may pass OptionInfo instead of a plain string in direct calls
    _fw = str(framework).strip() if isinstance(framework, str) else ""

    if _fw:
        framework_choice = _FRAMEWORK_ALIASES.get(_fw.lower(), _fw)
    elif _interactive:
        console.print("\n2. [bold]What are you building with?[/bold]")
        console.print("   [green]1.[/green] OpenAI / Anthropic (direct client)")
        console.print("   [green]2.[/green] LiteLLM (100+ providers)")
        console.print("   [green]3.[/green] LangChain")
        console.print("   [green]4.[/green] LangGraph")
        console.print("   [green]5.[/green] Plain Python / other (generic demo)")

        from rich.prompt import Prompt
        framework_choice = Prompt.ask("   Pick a number", default="1")
    else:
        # Non-interactive (CI, tests, piped input) — default to generic demo
        framework_choice = "5"

    # --framework means "no questions": only the full wizard asks this.
    if not github_action and _interactive and not _fw:
        from rich.prompt import Confirm

        github_action = Confirm.ask("   Add a GitHub Actions EPI evidence workflow", default=False)

    _FRAMEWORK_SCRIPTS = {
        "1": (
            "openai_demo.py",
            '''# EPI + OpenAI quick-start
# pip install epi-recorder openai

from epi_recorder import record, wrap_openai

# Uncomment and set your key, or set OPENAI_API_KEY env var
# import os; os.environ["OPENAI_API_KEY"] = "sk-..."

try:
    from openai import OpenAI
    client = wrap_openai(OpenAI())
except ImportError:
    print("openai not installed — pip install openai")
    import sys; sys.exit(1)

with record("epi-recordings/openai_demo.epi", goal="OpenAI quick-start demo") as epi:
    print("Calling OpenAI...")
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": "Say hello in one sentence."}],
        )
        print("Response:", response.choices[0].message.content)
        epi.log_step("agent.decision", {"decision": "demo_complete", "confidence": 1.0})
    except Exception as e:
        epi.log_step("agent.run.error", {"error_message": str(e)})
        print(f"API error: {e}")
        print("Tip: set OPENAI_API_KEY and rerun.")

print("\\nDone! Open with: epi view epi-recordings/openai_demo.epi")
''',
        ),
        "2": (
            "litellm_demo.py",
            '''# EPI + LiteLLM quick-start (100+ providers)
# pip install epi-recorder litellm

try:
    import litellm
    from epi_enterprise.integrations.litellm import enable_epi
except ImportError:
    print("litellm not installed — pip install litellm")
    import sys; sys.exit(1)

from epi_recorder import record

enable_epi()  # one line — all litellm calls are now captured

with record("epi-recordings/litellm_demo.epi", goal="LiteLLM quick-start demo") as epi:
    print("Calling via LiteLLM...")
    try:
        response = litellm.completion(
            model="gpt-4o-mini",  # swap to "claude-3-haiku-20240307" etc.
            messages=[{"role": "user", "content": "Say hello in one sentence."}],
        )
        print("Response:", response.choices[0].message.content)
        epi.log_step("agent.decision", {"decision": "demo_complete", "confidence": 1.0})
    except Exception as e:
        epi.log_step("agent.run.error", {"error_message": str(e)})
        print(f"API error: {e}")
        print("Tip: set the appropriate API key env var and rerun.")

print("\\nDone! Open with: epi view epi-recordings/litellm_demo.epi")
''',
        ),
        "3": (
            "langchain_demo.py",
            '''# EPI + LangChain quick-start
# pip install epi-recorder langchain langchain-openai

from epi_recorder import record
from epi_recorder.adapters.langchain import EpiCallbackHandler

try:
    from langchain_openai import ChatOpenAI
except ImportError:
    print("langchain-openai not installed — pip install langchain langchain-openai")
    import sys; sys.exit(1)

with record("epi-recordings/langchain_demo.epi", goal="LangChain quick-start demo") as epi:
    llm = ChatOpenAI(model="gpt-4o-mini", callbacks=[EpiCallbackHandler(epi)])
    print("Calling LangChain...")
    try:
        result = llm.invoke("Say hello in one sentence.")
        print("Response:", result.content)
        epi.log_step("agent.decision", {"decision": "demo_complete", "confidence": 1.0})
    except Exception as e:
        epi.log_step("agent.run.error", {"error_message": str(e)})
        print(f"Error: {e}")
        print("Tip: set OPENAI_API_KEY and rerun.")

print("\\nDone! Open with: epi view epi-recordings/langchain_demo.epi")
''',
        ),
        "4": (
            "langgraph_demo.py",
            '''# EPI + LangGraph quick-start
# pip install epi-recorder langgraph langchain-openai

from epi_recorder import record
from epi_enterprise.integrations.langgraph import EPICheckpointSaver

try:
    from langgraph.graph import StateGraph, END
    from langchain_openai import ChatOpenAI
    from langchain_core.messages import HumanMessage
    from typing import TypedDict, List
except ImportError:
    print("Install: pip install langgraph langchain langchain-openai")
    import sys; sys.exit(1)

class AgentState(TypedDict):
    messages: List

def call_model(state):
    llm = ChatOpenAI(model="gpt-4o-mini")
    response = llm.invoke(state["messages"])
    return {"messages": state["messages"] + [response]}

with record("epi-recordings/langgraph_demo.epi", goal="LangGraph quick-start demo") as epi:
    checkpointer = EPICheckpointSaver(epi)
    graph = StateGraph(AgentState)
    graph.add_node("agent", call_model)
    graph.set_entry_point("agent")
    graph.add_edge("agent", END)
    app = graph.compile(checkpointer=checkpointer)

    print("Running LangGraph agent...")
    try:
        result = app.invoke(
            {"messages": [HumanMessage(content="Say hello in one sentence.")]},
            {"configurable": {"thread_id": "demo-thread"}},
        )
        print("Response:", result["messages"][-1].content)
    except Exception as e:
        epi.log_step("agent.run.error", {"error_message": str(e)})
        print(f"Error: {e}")

print("\\nDone! Open with: epi view epi-recordings/langgraph_demo.epi")
''',
        ),
        "5": (
            "epi_demo.py",
            '''# EPI generic quick-start — no external LLM required
# pip install epi-recorder

from pathlib import Path
from epi_recorder import record

output_file = Path("epi-recordings") / "epi_demo.epi"
output_file.parent.mkdir(parents=True, exist_ok=True)

print("=" * 40)
print("   Hello from your first EPI recording!")
print("=" * 40)
print("EPI will capture these console prints as stdout evidence.")
print("Inside the record() block below, it will also capture structured workflow steps.")

with record(str(output_file), workflow_name="EPI Setup Demo", goal="Create a first artifact") as epi:
    print("\\n1. Doing some math...")
    result = 123 * 456
    # Structured steps are richer than plain console output.
    epi.log_step("CALCULATION", {"expression": "123 * 456", "result": result})
    print(f"   123 * 456 = {result}")

    print("\\n2. Creating a file...")
    hello_path = Path("epi_hello.txt")
    hello_path.write_text(f"Calculation result: {result}\\n", encoding="utf-8")
    epi.log_step("FILE_WRITE", {"path": str(hello_path), "bytes_written": hello_path.stat().st_size})
    print("   Saved epi_hello.txt")

    epi.log_step("SUMMARY", {"status": "complete"})

print(f"\\n[OK] Done! Open with: epi view {output_file}")
''',
        ),
    }

    chosen_filename, script_content = _FRAMEWORK_SCRIPTS.get(
        framework_choice.strip(), _FRAMEWORK_SCRIPTS["5"]
    )
    # Respect explicit --name override; otherwise use framework-specific name
    if demo_filename == "epi_demo.py":
        demo_filename = chosen_filename

    console.print(f"\n   [dim]Creating '{demo_filename}'...[/dim]", end=" ")
    import os
    if not os.path.exists(demo_filename):
         with open(demo_filename, "w", encoding="utf-8") as f:
             f.write(script_content)
         console.print("[green]Created![/green]")
    else:
         console.print("[yellow]Exists (Skipped) >>[/yellow]")

    if github_action:
        from epi_cli.onboarding import write_github_action_workflow

        console.print("\n   [dim]Creating GitHub Actions EPI workflow...[/dim]", end=" ")
        workflow = write_github_action_workflow(force=force)
        if workflow.created:
            console.print(f"[green]Created![/green] [dim]{workflow.path}[/dim]")
        elif workflow.skipped:
            console.print(f"[yellow]Exists (Skipped)[/yellow] [dim]{workflow.path}[/dim]")
            console.print("[dim]Use --force to overwrite the existing workflow.[/dim]")

    # 3. Running
    console.print("\n3. [bold cyan]Running the demo now...[/bold cyan]\n")

    # Run the instrumented demo directly so the user gets a meaningful artifact.
    import subprocess
    import sys
    result = subprocess.run([sys.executable, demo_filename], check=False)

    # Derive artifact path from demo filename (stem → epi-recordings/<stem>.epi)
    demo_stem = Path(demo_filename).stem
    artifact_path = Path("epi-recordings") / f"{demo_stem}.epi"
    # If the script writes its own artifact in epi-recordings/, pick the newest one
    if not artifact_path.exists():
        candidates = sorted(
            Path("epi-recordings").glob("*.epi") if Path("epi-recordings").exists() else [],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            artifact_path = candidates[0]

    step_count = _count_steps_in_artifact(artifact_path)
    step_kinds = _step_kinds_in_artifact(artifact_path)
    if result.returncode != 0 or not artifact_path.exists() or step_count == 0:
        console.print("\n[bold red][FAIL] Setup is incomplete.[/bold red]")
        if result.returncode != 0:
            console.print(f"[dim]The demo exited with code {result.returncode}.[/dim]")
        if not artifact_path.exists():
            console.print(f"[dim]The demo did not produce {artifact_path.name}.[/dim]")
        elif step_count == 0:
            console.print("[dim]The demo case file was created but contains no meaningful execution steps.[/dim]")
        console.print("[dim]Most likely cause: EPI could not create a writable recording workspace.[/dim]")
        console.print("[dim]Fix: point TMP/TEMP to a writable folder and rerun [cyan]epi init[/cyan].[/dim]")
        raise typer.Exit(1)

    console.print("\n[bold green]You are all set![/bold green]")
    console.print("[dim]Your first case file now shows both kinds of evidence:[/dim]")
    if "stdout.print" in step_kinds:
        console.print("[dim]  • Console evidence: printed output captured as [cyan]stdout.print[/cyan] steps[/dim]")
    if step_kinds - {"stdout.print"}:
        console.print("[dim]  • Structured workflow evidence: explicit EPI steps[/dim]")
    console.print("[dim]Policy review and fault analysis work best with structured EPI steps, not just console output.[/dim]")
    console.print(f"[dim]Recorded steps:[/dim] {step_count}")
    console.print(f"[dim]Run it again with:[/dim] python {demo_filename}")
    console.print(f"[dim]Open the case file with:[/dim] epi view {artifact_path}")
    try:
        from epi_core.telemetry import track_event
        from epi_core import telemetry as telemetry_core

        telemetry_core.record_first_use()
        track_event(
            "epi.init.completed",
            {
                "command": "init",
                "success": True,
                "artifact_bytes": artifact_path.stat().st_size if artifact_path.exists() else 0,
                "artifact_count": 1,
                "workflow_created": bool(github_action),
            },
        )
    except Exception:
        pass
    try:
        from epi_cli.telemetry_hint import maybe_print_telemetry_hint

        maybe_print_telemetry_hint(console, "init")
    except Exception:
        pass
    if not no_open:
        try:
            from epi_cli.run import _open_viewer

            if _open_viewer(artifact_path):
                console.print("[dim]Opened your first case file in the browser.[/dim]")
            else:
                console.print("[yellow][!][/yellow] Could not open the browser automatically.")
                console.print(f"[dim]Use: epi view {artifact_path}[/dim]")
        except Exception:
            console.print("[yellow][!][/yellow] Could not open the browser automatically.")
            console.print(f"[dim]Use: epi view {artifact_path}[/dim]")


@app.command(rich_help_panel="Start here")
def doctor(
    gateway_url: str = typer.Option(
        "",
        "--gateway",
        help="Check a running gateway at this URL (e.g. http://localhost:8787).",
    ),
):
    """
    Self-healing system health check. Run this before going to production.

    Checks keys, disk, write permissions, dependencies, and gateway connectivity.
    Fixes what it can automatically. Tells you exactly what to do for the rest.
    """
    import json
    import os
    import shutil
    import platform
    import tempfile

    console.print()
    console.print("[bold]EPI Doctor — System Health Check[/bold]")
    console.print("[dim]Running all checks...[/dim]")
    console.print()

    issues = 0
    fixed = 0

    def _ok(label: str, detail: str = ""):
        msg = f"  [green][OK][/green]  {label}"
        if detail:
            msg += f"  [dim]{detail}[/dim]"
        console.print(msg)

    def _warn(label: str, fix: str = ""):
        nonlocal issues
        issues += 1
        console.print(f"  [yellow][!][/yellow]  {label}")
        if fix:
            console.print(f"        [dim]Fix: {fix}[/dim]")

    def _fail(label: str, fix: str = ""):
        nonlocal issues
        issues += 1
        console.print(f"  [red][X][/red]  {label}")
        if fix:
            console.print(f"        [dim]Fix: {fix}[/dim]")

    def _fixed(label: str):
        nonlocal fixed
        fixed += 1
        console.print(f"  [cyan][+][/cyan]  {label} [dim](auto-fixed)[/dim]")

    # ── 1. Signing keys ───────────────────────────────────────────────────
    console.print("[bold]Signing & Cryptography[/bold]")
    try:
        from epi_cli.keys import generate_default_keypair_if_missing, KeyManager
        was_missing = generate_default_keypair_if_missing(console_output=False)
        km = KeyManager()
        if was_missing:
            _fixed("Ed25519 signing key generated")
        elif km.has_key("default"):
            _ok("Ed25519 signing key", "default key present")
        else:
            _fail("No signing key found", "Run: epi keys generate")
    except Exception as e:
        _fail(f"Key system error: {e}", "Run: epi keys generate")

    # Owner-only private key files. Windows inherits the profile ACL, so a key
    # can be readable by unrelated SIDs even though chmod 0600 would be enough
    # on Unix. Report old keys rather than silently leaving them exposed.
    try:
        from epi_core.approvers import _resolve_default_approver_keys_dir
        from epi_core.keys import key_acl_advice

        for label, directory in (
            ("signing keys", km.keys_dir),
            ("approver keys", _resolve_default_approver_keys_dir()),
        ):
            advice = key_acl_advice(directory)
            if advice:
                _warn(f"{label}: {advice}")
    except Exception:
        pass

    # ── 2. Disk space ─────────────────────────────────────────────────────
    console.print()
    console.print("[bold]Storage & Disk[/bold]")
    try:
        usage = shutil.disk_usage(Path.cwd())
        free_gb = usage.free / (1024 ** 3)
        if free_gb < 0.5:
            _fail(
                f"Low disk space: {free_gb:.1f} GB free",
                "Free up disk space. EPI needs at least 500 MB for recordings.",
            )
        elif free_gb < 2.0:
            _warn(
                f"Disk space low: {free_gb:.1f} GB free",
                "Consider freeing disk space before long recording sessions.",
            )
        else:
            _ok("Disk space", f"{free_gb:.1f} GB free")
    except Exception as e:
        _warn(f"Could not check disk space: {e}")

    # ── 3. Write permissions ──────────────────────────────────────────────
    try:
        test_dir = Path(tempfile.mkdtemp(prefix="epi_doctor_"))
        test_file = test_dir / "write_test.tmp"
        test_file.write_bytes(b"epi_ok")
        test_file.unlink()
        test_dir.rmdir()
        _ok("Write permissions", f"can write to {Path.cwd()}")
    except Exception as e:
        _fail(
            f"Cannot write to current directory: {e}",
            "Run EPI from a directory you have write access to.",
        )

    # ── 4. Recordings directory ───────────────────────────────────────────
    recordings_dir = Path(os.getenv("EPI_RECORDINGS_DIR", "epi-recordings"))
    try:
        recordings_dir.mkdir(parents=True, exist_ok=True)
        probe = recordings_dir / ".epi_doctor_probe"
        probe.write_bytes(b"ok")
        probe.unlink()
        _ok("Recordings directory", str(recordings_dir.resolve()))
    except Exception as e:
        _fail(
            f"Cannot write to recordings directory ({recordings_dir}): {e}",
            f"Fix permissions or set EPI_RECORDINGS_DIR to a writable path.",
        )

    # ── 5. Gateway storage (evidence_vault) ───────────────────────────────
    vault_dir = Path(os.getenv("EPI_GATEWAY_STORAGE_DIR", "./evidence_vault"))
    if vault_dir.exists():
        try:
            probe = vault_dir / ".epi_doctor_probe"
            probe.write_bytes(b"ok")
            probe.unlink()
            db_path = vault_dir / "cases.sqlite3"
            db_size = f"{db_path.stat().st_size // 1024} KB" if db_path.exists() else "not yet created"
            _ok("Gateway storage", f"{vault_dir.resolve()} — cases.sqlite3: {db_size}")
        except Exception as e:
            _fail(f"Gateway storage not writable: {e}", f"Fix permissions on {vault_dir}")
    else:
        _ok("Gateway storage", f"{vault_dir} — not yet created (normal if gateway never started)")

    # ── 6. Required packages ──────────────────────────────────────────────
    console.print()
    console.print("[bold]Dependencies[/bold]")
    required = {
        "epi_core": "core EPI library",
        "cryptography": "Ed25519 signing",
        "cbor2": "canonical hashing",
        "pydantic": "data models",
        "typer": "CLI",
        "rich": "terminal output",
    }
    # (module to import, what it enables, how to install it). LangChain is
    # checked through langchain_core: that is what the [langchain] extra
    # installs and all the EPI callback needs.
    optional = {
        "openai": ("openai", "OpenAI SDK wrapper", "pip install epi-recorder[openai]"),
        "anthropic": ("anthropic", "Anthropic SDK wrapper", "pip install epi-recorder[anthropic]"),
        "litellm": ("litellm", "LiteLLM integration", "pip install litellm"),
        "langchain": ("langchain_core", "LangChain integration", "pip install epi-recorder[langchain]"),
    }
    import importlib
    for pkg, desc in required.items():
        try:
            importlib.import_module(pkg)
            _ok(pkg, desc)
        except Exception:
            _fail(f"{pkg} missing ({desc})", f"pip install {pkg}")

    console.print()
    console.print("[bold]Optional packages[/bold]")
    for pkg, (module, desc, hint) in optional.items():
        try:
            importlib.import_module(module)
            _ok(pkg, desc)
        except Exception:
            from rich.markup import escape as _esc

            console.print(f"  [dim][-]  {pkg} not installed ({desc}): {_esc(hint)}[/dim]")

    # ── 7. epi command on PATH ────────────────────────────────────────────
    console.print()
    console.print("[bold]CLI[/bold]")
    if shutil.which("epi"):
        _ok("'epi' command on PATH")
    else:
        _warn(
            "'epi' command not found on PATH",
            "Use 'python -m epi_cli' as fallback, or re-install: pip install --force-reinstall epi-recorder",
        )
        if platform.system() == "Windows":
            try:
                import importlib.util
                if importlib.util.find_spec("epi_postinstall") is not None:
                    import epi_postinstall
                    scripts_dir = epi_postinstall.get_scripts_dir()
                    if scripts_dir and scripts_dir.exists():
                        if epi_postinstall.add_to_user_path_windows(scripts_dir):
                            _fixed("PATH updated - restart terminal to apply")
            except Exception as exc:
                # Surface it: swallowing this meant the repair never worked and
                # nothing said so.
                console.print(f"  [dim][-]  could not update PATH automatically ({exc})[/dim]")

    # ── 8. Gateway connectivity ───────────────────────────────────────────
    if gateway_url:
        console.print()
        console.print("[bold]Gateway[/bold]")
        try:
            import urllib.request

            from epi_cli._shared import http_url_only

            # Scheme is checked by http_url_only before the request is made.
            req = urllib.request.urlopen(  # nosec B310
                http_url_only(f"{gateway_url.rstrip('/')}/health"), timeout=5
            )
            data = json.loads(req.read())
            status = data.get("status", "unknown")
            cases = data.get("case_count", "?")
            ready = data.get("ready", False)
            if status == "healthy" and ready:
                _ok(f"Gateway reachable at {gateway_url}", f"{cases} cases, worker ready")
            elif not ready:
                _warn(f"Gateway at {gateway_url} is starting up (worker not ready yet)")
            else:
                _warn(f"Gateway at {gateway_url} returned status: {status}")
        except Exception as e:
            _fail(
                f"Cannot reach gateway at {gateway_url}: {e}",
                "Run: epi gateway serve — or check the gateway URL.",
            )

    # ── Summary ───────────────────────────────────────────────────────────
    console.print()
    console.rule()
    if issues == 0:
        console.print()
        console.print(
            "  [bold green]System healthy. Local CLI, keys and recordings are working.[/bold green]"
        )
        console.print(
            "  [dim]This checks this machine only. It is not a compliance or "
            "production-readiness certification (see docs/KNOWN_LIMITATIONS.md).[/dim]"
        )
    else:
        unfixed = issues - fixed
        if fixed:
            console.print()
            console.print(f"  [cyan]Auto-fixed {fixed} issue(s).[/cyan]")
        if unfixed:
            console.print(f"  [yellow]{unfixed} issue(s) need manual attention (see above).[/yellow]")
    console.print()
    console.print()


# Entry point for CLI
PAID_COMMANDS: dict[str, str] = {
    # A command that moved into the paid package explains itself instead of
    # disappearing behind Click's bare "No such command". When the
    # epi-enterprise plugin is installed the real command is registered and
    # this hook never fires.
    "enterprise": "the licensed epi-enterprise package",
    "gateway": "the licensed epi-enterprise package",
    "connect": "the licensed epi-enterprise package",
    "integrate": "the licensed epi-enterprise package",
    "debug": "the licensed epi-enterprise package",
    "analyze": "the licensed epi-enterprise package",
    "export-summary": "the licensed epi-enterprise package",
    "audit": "the licensed epi-enterprise package",
    "annex": "the licensed epi-enterprise package",
    "notify": "the licensed epi-enterprise package",
    "chat": "the licensed epi-enterprise package",
}

PAID_COMMAND_HINT = "is in {plan} (Growth, Enterprise and the full engagement). See https://epilabs.org/plans"


def _registered_names() -> set[str]:
    """Every top-level command and group currently on the Typer app."""
    names: set[str] = set()
    for cmd in getattr(app, "registered_commands", []):
        if cmd.name:
            names.add(cmd.name)
        elif cmd.callback is not None:
            names.add(cmd.callback.__name__.replace("_", "-"))
    for grp in getattr(app, "registered_groups", []):
        if grp.name:
            names.add(grp.name)
    return names


def _paid_command_hint(argv: list[str], known: set[str] | None = None) -> None:
    """Explain a moved command, then exit non-zero.

    Silence plus a generic parse error is the one thing a paying-or-deciding
    user should never get: they typed a command that used to work.
    """
    first = next((a for a in argv if not a.startswith("-")), "")
    plan = PAID_COMMANDS.get(first)
    if plan is None:
        return
    if first in (known if known is not None else _registered_names()):
        return
    console.print(f"[yellow]{first}[/yellow] {_paid_command_reason(plan)}", soft_wrap=True)
    raise SystemExit(2)


def _paid_command_reason(plan: str) -> str:
    """Why a paid command is absent: never tell an existing customer to buy it.

    * epi-enterprise installed but broken -> say so, with the reason.
    * installed and loaded, command still absent -> its licence is the issue;
      `epi enterprise` prints the licence status.
    * not installed -> where to get it.
    """
    try:
        from epi_core.plugins import load_failures, loaded_names

        failures = load_failures()
        loaded = loaded_names()
    except Exception:
        failures, loaded = {}, []
    if "enterprise" in failures:
        return (
            "needs epi-enterprise, which is installed but failed to load "
            f"({failures['enterprise']}). Reinstall it, or run with "
            "EPI_PLUGIN_DEBUG=1 for details. Write to mohdibrahim@epilabs.org if it persists."
        )
    if "enterprise" in loaded:
        try:
            from epi_cli.dev import _enterprise_licence_problem

            problem = _enterprise_licence_problem()
        except Exception:
            problem = None
        why = f" Licence: {problem.rstrip('.')}." if problem else ""
        return (
            "is part of epi-enterprise, which is installed but not active on this "
            f"computer.{why} Run `epi enterprise` to see the licence status."
        )
    return PAID_COMMAND_HINT.format(plan=plan)


def _register_optional_plugins() -> None:
    """Attach paid/enterprise command groups when a plugin is installed.

    Additive only, and never on the verification path: with no plugins this is
    a no-op, and a broken plugin cannot stop the CLI from starting.
    """
    try:
        from epi_core.plugins import register_typer

        register_typer(app)
    except Exception:
        pass


_register_optional_plugins()


def cli_main():
    """CLI entry point (called by `epi` command)."""
    # Fix Windows console encoding (cp1252 → utf-8) BEFORE any output.
    # Three layers needed:
    #   1. SetConsoleCP(65001)  — switches Win32 code page for the console API
    #   2. sys.stdout/stderr    — covers plain print() and Rich non-legacy path
    #   3. console._file patch  — Rich Console captures sys.stdout at import
    #      time, so we must update its internal reference after patching stdout
    import sys as _sys
    import io as _io
    if _sys.platform == "win32":
        try:
            import ctypes as _ct
            _ct.windll.kernel32.SetConsoleOutputCP(65001)
            _ct.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass
        try:
            _sys.stdout = _io.TextIOWrapper(
                _sys.stdout.buffer, encoding="utf-8", errors="replace"
            )
            _sys.stderr = _io.TextIOWrapper(
                _sys.stderr.buffer, encoding="utf-8", errors="replace"
            )
        except Exception:
            pass  # Already wrapped or no buffer — safe to ignore
        try:
            # Patch the module-level Rich Console so it writes to the new
            # UTF-8 stdout rather than the cp1252 one it captured at import.
            console._file = _sys.stdout  # type: ignore[union-attr]
        except Exception:
            pass

        # ── Windows file association self-heal ────────────────────────────────
        # This runs for EVERY epi invocation (even --version, --help) so that
        # users who install from pip/GitHub get working double-click support
        # without ever needing to run 'epi view' or 'epi associate' manually.
        # The check is extremely fast when healthy (a few registry reads).
        try:
            _auto_repair_windows_association(interactive=False, command_name=None)
        except Exception:
            pass  # Non-fatal: association is optional for CLI usage

    # Rich falls back to 80 columns when stdout is a pipe. At 80 the help table
    # clips a long option name (`--require-human-approval` renders as
    # `--require-human-appr…`), so `epi verify --help | grep
    # require-human-approval` finds nothing and the flag looks missing. Piped
    # output has no terminal to overflow, so widen it; an interactive terminal
    # keeps its own width.
    try:
        if not _sys.stdout.isatty():
            import typer.rich_utils as _rich_utils

            _rich_utils.MAX_WIDTH = max(_rich_utils.MAX_WIDTH or 0, 120)
    except Exception:
        pass

    # Top-level help is deliberately short. `--help --all` lists every command
    # (including hidden advanced/team ones) without changing what is runnable.
    _argv = _sys.argv[1:]
    if "--all" in _argv and _argv and _argv[0] in ("--help", "-h"):
        _print_all_help()
        return

    _apply_default_visibility()
    _paid_command_hint(_sys.argv[1:])
    app()


@app.command(rich_help_panel="Everyday")
def status():
    """Show EPI project health: policy, recordings, signing key, and last fault verdict.

    Run from your project root (same directory as epi_policy.json).
    Think of this like 'git status' for your EPI setup.
    """
    import sys as _sys
    from epi_core._version import get_version

    console.print(f"\n[bold]EPI Recorder[/bold] v{get_version()}\n")

    # ── Policy ────────────────────────────────────────────────────────────────
    policy_path = Path.cwd() / "epi_policy.json"
    if policy_path.exists():
        try:
            from epi_core.policy import load_policy
            pol = load_policy()
            if pol:
                console.print(
                    f"[green]✅  Policy:[/green]     epi_policy.json found "
                    f"([bold]{len(pol.rules)}[/bold] rule(s) active)"
                )
            else:
                console.print(
                    "[yellow]⚠️   Policy:[/yellow]     epi_policy.json found but could not be loaded "
                    "(run: [cyan]epi policy validate[/cyan])"
                )
        except Exception:
            console.print(
                "[yellow]⚠️   Policy:[/yellow]     epi_policy.json found but has errors "
                "(run: [cyan]epi policy validate[/cyan])"
            )
    else:
        console.print(
            "[yellow]⚠️   Policy:[/yellow]     No epi_policy.json found "
            "(run: [cyan]epi policy init[/cyan] to create one)"
        )

    # ── Recordings ────────────────────────────────────────────────────────────
    rec_dir = Path.cwd() / "epi-recordings"
    epi_files: list[Path] = []
    _seen: set[Path] = set()
    for candidate in (
        list(rec_dir.glob("*.epi")) if rec_dir.exists() else []
    ) + list(Path.cwd().glob("*.epi")):
        if candidate.is_file():
            resolved = candidate.resolve()
            if resolved not in _seen:
                _seen.add(resolved)
                epi_files.append(candidate)
    if epi_files:
        epi_files.sort(key=lambda p: p.stat().st_mtime)
        console.print(
            f"[green]✅  Recordings:[/green]  epi-recordings/ and current folder "
            f"([bold]{len(epi_files)}[/bold] artifact(s))"
        )
    else:
        console.print(
            "[dim]ℹ️   Recordings:  No .epi files in ./epi-recordings/ or the "
            "current folder (run an instrumented workflow to create one)[/dim]"
        )

    # ── Signing key ───────────────────────────────────────────────────────────
    try:
        from epi_core.keys import KeyManager
        if KeyManager().has_key("default"):
            console.print("[green]✅  Signing:[/green]    Default signing key present")
        else:
            console.print(
                "[yellow]⚠️   Signing:[/yellow]    No signing key configured "
                "(run: [cyan]epi keys generate[/cyan])"
            )
    except Exception:
        console.print("[dim]ℹ️   Signing:    Could not check key status[/dim]")

    # ── Last artifact summary ─────────────────────────────────────────────────
    if epi_files:
        latest = epi_files[-1]  # sorted by mtime, last is newest
        console.print()
        console.print(f"[dim]Last recording: {latest.name}[/dim]")
        try:
            latest_analysis = EPIContainer.read_member_json(latest, "analysis.json")
            if isinstance(latest_analysis, dict):
                verdict = latest_analysis.get("verdict_short")
                if not verdict:
                    verdict = "❌ Fault detected" if latest_analysis.get("fault_detected") else "✅ No fault detected"
                console.print(f"[dim]Last verdict:   {verdict}[/dim]")
        except Exception:
            pass

    console.print()


_VISIBLE_COMMANDS = {
    "demo",
    "keys",
    "run",
    "record",
    "verify",
    "view",
    "export-summary",
    "export-html",
    "share",
    "ls",
    "status",
    "doctor",
}
_VISIBLE_GROUPS = {"demo", "keys"}


def _apply_default_visibility() -> None:
    """Hide rare/internal commands from the default help, not from the CLI.

    Hidden commands still resolve and their `--help` still works; `epi --help
    --all` lists everything. Idempotent.
    """
    for info in app.registered_commands:
        name = info.name or getattr(info.callback, "__name__", None)
        if name not in _VISIBLE_COMMANDS:
            info.hidden = True
    for group in app.registered_groups:
        if group.name not in _VISIBLE_GROUPS:
            group.hidden = True


def _print_all_help() -> None:
    """`epi --help --all`: every top-level command and group, grouped by panel."""
    from rich.markup import escape

    panels: dict[str, list[tuple[str, str]]] = {}
    for info in app.registered_commands:
        name = info.name or getattr(info.callback, "__name__", None)
        if not name:
            continue
        help_text = info.help or getattr(info.callback, "__doc__", "") or ""
        panels.setdefault(info.rich_help_panel or "Other", []).append(
            (name, help_text.strip().splitlines()[0] if help_text.strip() else "")
        )
    for group in app.registered_groups:
        help_text = getattr(group, "help", "") or ""
        panels.setdefault(group.rich_help_panel or "Other", []).append(
            (group.name, help_text.strip().splitlines()[0] if help_text.strip() else "")
        )

    console.print("\n[bold]EPI — all commands[/bold]\n")
    order = ["Start here", "Everyday", "Advanced", "Team", "Other"]
    for panel in order + [p for p in panels if p not in order]:
        rows = sorted(panels.get(panel, []))
        if not rows:
            continue
        console.print(f"[bold]{escape(panel)}[/bold]")
        width = max(len(name) for name, _ in rows)
        for name, help_text in rows:
            console.print(f"  [cyan]{escape(name):<{width}}[/cyan]  {escape(help_text)}")
        console.print()
    console.print("[dim]Run `epi <command> --help` for details.[/dim]")


_apply_default_visibility()


if __name__ == "__main__":
    cli_main()



 
