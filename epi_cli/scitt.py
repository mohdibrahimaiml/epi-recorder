"""
SCITT (Supply Chain Integrity, Transparency and Trust) CLI commands.

Provides:
  epi scitt register <file.epi> --service <url> [--out <new_file.epi>]
  epi scitt verify <file.epi> [--service <url>]
"""

from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path
from typing import Any

import cbor2
import typer
from rich.console import Console
from rich.panel import Panel

from epi_cli.keys import KeyManager
from epi_core.container import EPI_CONTAINER_FORMAT_LEGACY, EPIContainer
from epi_core.local_scitt import LOCAL_SCITT_SERVICE_URL
from epi_core.local_scitt import register_statement as register_local_statement
from epi_core.manifest_members import manifest_storage_json
from epi_core.schemas import ManifestModel
from epi_core.scitt import (
    SCITTRegistrationError,
    SCITTServiceClient,
    SCITTServiceInfo,
    SCITTVerificationError,
    create_scitt_statement,
    scitt_governance_from_info,
    verify_scitt_receipt,
    verify_scitt_statement,
)
from epi_core.trust import sign_manifest

console = Console()
app = typer.Typer(
    help="Register and verify SCITT transparency receipts for .epi artifacts."
)



def _resolve_input_epi(epi_file) -> Path:
    """Find the file the same way `epi verify` / `epi view` do.

    `record("demo.epi")` writes to ./epi-recordings/demo.epi, so a bare name
    must resolve there too, or the README's `epi-register demo.epi` fails.
    """
    from epi_cli.view import _resolve_epi_file

    try:
        found = _resolve_epi_file(str(epi_file)).resolve()
    except FileNotFoundError:
        console.print(f"[red][FAIL][/red] File not found: {Path(epi_file).resolve()}")
        console.print("[dim]   Searched in: current folder & ./epi-recordings/[/dim]")
        raise typer.Exit(1)
    if found != Path(epi_file).resolve():
        console.print(f"[dim]Using {found}[/dim]")
    return found

def _load_signing_key(key_name: str = "default"):
    """Load an Ed25519 private key from the EPI key manager."""
    try:
        key_manager = KeyManager()
        return key_manager.load_private_key(key_name)
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not load signing key '{key_name}': {exc}")
        raise typer.Exit(1)


def _derive_issuer(manifest: ManifestModel) -> str:
    """Derive the issuer identifier from manifest metadata."""
    gov = manifest.governance or {}
    if gov.get("did"):
        return gov["did"]
    if manifest.public_key:
        return f"epi:pubkey:{manifest.public_key[:16]}"
    return "epi:anonymous"


def _register_offline(
    epi_path: Path,
    output_path: Path,
    manifest: ManifestModel,
    private_key: Any,
    key_name: str,
    issuer: str,
    service_label: str,
) -> None:
    """Register the artifact with the local SCITT service and embed the receipt."""
    statement_bytes = create_scitt_statement(manifest, private_key, issuer=issuer)
    console.print(
        f"  [green][OK][/green] Created COSE_Sign1 statement ({len(statement_bytes)} bytes)"
    )

    receipt_bytes, info = register_local_statement(statement_bytes)
    info = SCITTServiceInfo(
        service_url=service_label,
        entry_id=info.entry_id,
        registered_at=info.registered_at,
    )
    console.print("  [green][OK][/green] Registered with local SCITT transparency service")
    console.print(
        "  [dim]This receipt is self-issued (signed on this machine). It is not an "
        "independent ledger entry; use --service URL for that.[/dim]"
    )
    console.print(f"  Entry ID: {info.entry_id}")

    _build_scitt_artifact(
        epi_path, output_path, manifest, statement_bytes, receipt_bytes,
        info, private_key, key_name,
    )

    panel = Panel(
        f"[bold]Input:[/bold]  {epi_path}\n"
        f"[bold]Output:[/bold] {output_path}\n"
        f"[bold]Service:[/bold] {service_label}\n"
        f"[bold]Entry:[/bold]  {info.entry_id}\n"
        f"[bold]Issuer:[/bold] {issuer}",
        title="[OK] Local SCITT Registration Complete",
        border_style="green",
    )
    console.print(panel)


@app.command("register")
def scitt_register(
    epi_file: Path = typer.Argument(..., help="Path to the .epi file to register."),
    service: str | None = typer.Option(
        None, "--service", "-s", help="SCITT transparency service URL."
    ),
    out: Path | None = typer.Option(
        None, "--out", "-o",
        help="Output path for the new .epi file. Defaults to overwriting input.",
    ),
    key: str = typer.Option(
        "default", "--key", "-k",
        help="Name of the Ed25519 key to use for signing.",
    ),
    local: bool = typer.Option(
        False, "--local",
        help="Create a local self-signed SCITT receipt without contacting a service.",
    ),
) -> None:
    """
    Register an .epi artifact with a SCITT transparency service.

    This creates a SCITT Signed Statement (COSE_Sign1) for the manifest,
    submits it to the transparency service, and embeds the returned receipt
    into a new .epi file.

    Defaults to local (offline) registration if neither --service nor --local
    is specified. Use --service to register with a remote SCITT transparency
    service for full public verification.

    Use --local to explicitly create an offline self-signed receipt. This is
    useful for CI, air-gapped environments, or testing without a live SCITT
    service. --local is the implicit default when --service is omitted.

    Note: Public endpoints such as https://epilabs.org/scitt may be protected
    by Cloudflare and can return 403 in automated/CLI contexts. For CI or
    offline testing, use --local or a local SCITT service.
    """
    epi_path = _resolve_input_epi(epi_file)

    output_path = Path(out).resolve() if out else epi_path

    try:
        manifest = EPIContainer.read_manifest(epi_path)
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not read manifest: {exc}")
        raise typer.Exit(1)

    if not manifest.public_key:
        console.print(
            "[yellow][WARN][/yellow] Artifact is unsigned. SCITT registration requires "
            "an Ed25519 signature. Sign first with: epi sign <file.epi>"
        )
        raise typer.Exit(1)

    private_key = _load_signing_key(key)
    issuer = _derive_issuer(manifest)

    if local:
        service_label = service or LOCAL_SCITT_SERVICE_URL
        console.print("[bold]Local SCITT Registration[/bold]")
        console.print(f"  Artifact: {epi_path}")
        console.print(f"  Service:  {service_label}")
        console.print(f"  Issuer:   {issuer}")
        _register_offline(epi_path, output_path, manifest, private_key, key, issuer, service_label)
        raise typer.Exit(0)

    if not service:
        console.print("[yellow][WARN][/yellow] No --service URL provided. Defaulting to --local (offline SCITT receipt).")
        service_label = LOCAL_SCITT_SERVICE_URL
        console.print("[bold]Local SCITT Registration[/bold]")
        console.print(f"  Artifact: {epi_path}")
        console.print(f"  Service:  {service_label}")
        console.print(f"  Issuer:   {issuer}")
        _register_offline(epi_path, output_path, manifest, private_key, key, issuer, service_label)
        raise typer.Exit(0)

    from epi_cli._shared import require_service

    require_service(service, label="SCITT service")

    console.print("[bold]SCITT Registration[/bold]")
    console.print(f"  Artifact: {epi_path}")
    console.print(f"  Service:  {service}")
    console.print(f"  Issuer:   {issuer}")

    # Create SCITT Signed Statement
    try:
        statement_bytes = create_scitt_statement(manifest, private_key, issuer=issuer)
        console.print(
            f"  [green][OK][/green] Created COSE_Sign1 statement ({len(statement_bytes)} bytes)"
        )
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not create SCITT statement: {exc}")
        raise typer.Exit(1)

    # Register with transparency service
    client = SCITTServiceClient(service)
    try:
        receipt_bytes, info = client.register(statement_bytes)
        console.print("  [green][OK][/green] Registered with transparency service")
        console.print(f"  Entry ID: {info.entry_id}")
    except SCITTRegistrationError as exc:
        console.print(f"[red][FAIL][/red] Registration failed: {exc}")
        raise typer.Exit(1)

    # Build new .epi with SCITT artifacts embedded
    try:
        _build_scitt_artifact(
            epi_path, output_path, manifest, statement_bytes, receipt_bytes,
            info, private_key, key,
        )
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not build SCITT artifact: {exc}")
        raise typer.Exit(1)

    panel = Panel(
        f"[bold]Input:[/bold]  {epi_path}\n"
        f"[bold]Output:[/bold] {output_path}\n"
        f"[bold]Service:[/bold] {service}\n"
        f"[bold]Entry:[/bold]  {info.entry_id}\n"
        f"[bold]Issuer:[/bold] {issuer}",
        title="[OK] SCITT Registration Complete",
        border_style="green",
    )
    console.print(panel)


@app.command("anchor")
def scitt_anchor(
    epi_file: Path = typer.Argument(..., help="Path to the .epi file to anchor."),
    service: str = typer.Option(
        None, "--service", "-s",
        help="SCITT transparency service URL (overrides EPI_SCITT_URL env var).",
    ),
    key: str = typer.Option(
        "default", "--key", "-k",
        help="Name of the Ed25519 key to use for signing.",
    ),
    local: bool = typer.Option(
        False, "--local",
        help="Create a local self-signed SCITT receipt without contacting a service.",
    ),
) -> None:
    """
    Manually anchor a signed .epi artifact to a SCITT Transparency Service.

    This is useful when auto-anchoring was disabled or failed during recording.
    Requires EPI_SCITT_URL env var or --service flag, unless --local is used.
    """
    epi_path = _resolve_input_epi(epi_file)

    try:
        manifest = EPIContainer.read_manifest(epi_path)
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not read manifest: {exc}")
        raise typer.Exit(1)

    if not manifest.signature:
        console.print(
            "[yellow][WARN][/yellow] Artifact is unsigned. Sign first with: epi sign <file.epi>"
        )
        raise typer.Exit(1)

    private_key = _load_signing_key(key)
    issuer = _derive_issuer(manifest)

    if local:
        service_label = service or "local"
        console.print("[bold]Local SCITT Anchor[/bold]")
        console.print(f"  Artifact: {epi_path}")
        console.print(f"  Service:  {service_label}")
        console.print(f"  Issuer:   {issuer}")
        _register_offline(epi_path, epi_path, manifest, private_key, key, issuer, service_label)
        raise typer.Exit(0)

    import os

    from epi_recorder.auto_scitt import AutoSCITTAnchor

    service_url = service or os.environ.get("EPI_SCITT_URL")
    if not service_url:
        console.print(
            "[red][FAIL][/red] No SCITT service URL. Set EPI_SCITT_URL or use --service."
        )
        raise typer.Exit(1)

    from epi_cli._shared import require_service

    require_service(service_url, label="SCITT service")

    anchor = AutoSCITTAnchor(service_url=service_url)
    console.print(f"[bold]Anchoring to SCITT:[/bold] {service_url}")

    success = anchor.anchor_if_configured(manifest, epi_path, private_key, key)
    if success:
        console.print("[green][OK][/green] SCITT anchor complete")
    else:
        console.print("[red][FAIL][/red] SCITT anchor failed")
        raise typer.Exit(1)


@app.command("verify")
def scitt_verify(
    epi_file: Path = typer.Argument(..., help="Path to the .epi file to verify."),
    service: str | None = typer.Option(
        None, "--service", "-s",
        help="SCITT transparency service URL (optional, for receipt refresh).",
    ),
) -> None:
    """
    Verify the SCITT receipt embedded in an .epi artifact.

    Checks:
    1. COSE_Sign1 statement structure and signature
    2. Statement payload matches the manifest hash
    3. Receipt structure and service signature
    """
    epi_path = _resolve_input_epi(epi_file)

    try:
        manifest = EPIContainer.read_manifest(epi_path)
    except Exception as exc:
        console.print(f"[red][FAIL][/red] Could not read manifest: {exc}")
        raise typer.Exit(1)

    scitt_gov = (manifest.governance or {}).get("scitt") if manifest.governance else None
    if not scitt_gov:
        console.print("[yellow][WARN][/yellow] No SCITT metadata found in this artifact.")
        raise typer.Exit(1)

    stmt_path = scitt_gov.get("statement_path", "artifacts/scitt/statement.cbor")
    rcpt_path = scitt_gov.get("receipt_path", "artifacts/scitt/receipt.cbor")

    # Extract artifacts through the validated container reader.
    statement_bytes: bytes | None = None
    receipt_bytes: bytes | None = None
    try:
        statement_bytes = EPIContainer.read_member_bytes(epi_path, stmt_path)
    except Exception:
        console.print(f"[red][FAIL][/red] Statement not found in archive: {stmt_path}")
        raise typer.Exit(1)
    try:
        receipt_bytes = EPIContainer.read_member_bytes(epi_path, rcpt_path)
    except Exception:
        console.print(f"[red][FAIL][/red] Receipt not found in archive: {rcpt_path}")
        raise typer.Exit(1)

    # Verify statement against manifest
    try:
        verify_scitt_statement(statement_bytes, manifest)
        console.print("  [green][OK][/green] SCITT statement valid (payload matches manifest hash)")
    except SCITTVerificationError as exc:
        console.print(f"  [red][FAIL][/red] SCITT statement invalid: {exc}")
        raise typer.Exit(1)

    # Verify receipt — first structurally, then cryptographically.
    try:
        receipt = cbor2.loads(receipt_bytes)
        if not (isinstance(receipt, cbor2.CBORTag) and receipt.tag == 18):
            raise SCITTVerificationError("Invalid receipt structure")
        console.print("  [green][OK][/green] SCITT receipt structurally valid")
    except Exception as exc:
        console.print(f"  [red][FAIL][/red] SCITT receipt invalid: {exc}")
        raise typer.Exit(1)

    # Full cryptographic verification against the *pinned* service key only.
    # No fetch: a service this machine has not pinned is NOT CHECKED.
    service_url = scitt_gov.get("service_url") or service
    receipt_checked = False
    if service_url:
        from epi_cli.verify import _pinned_scitt_service_key

        service_pub_key = _pinned_scitt_service_key(service_url)
        if service_pub_key:
            try:
                verify_scitt_receipt(receipt_bytes, statement_bytes, service_pub_key)
            except SCITTVerificationError as exc:
                console.print(f"  [red][FAIL][/red] SCITT receipt signature invalid: {exc}")
                raise typer.Exit(1)
            receipt_checked = True
            _is_local = str(service_url).strip().lower() == "local"
            if _is_local:
                console.print("  [green][OK][/green] SCITT receipt signature verified (Ed25519, local service)")
            else:
                from epi_core.scitt_trust import pinned_scitt_service

                _entry = pinned_scitt_service(service_url)
                _pname = (_entry or {}).get("name") or "pinned service"
                console.print(f"  [green][OK][/green] SCITT receipt signature verified (Ed25519, {_pname})")
        else:
            from urllib.parse import urlsplit as _urlsplit

            from epi_cli.verify import _rich_escape

            _host = _urlsplit(str(service_url)).hostname or str(service_url)
            console.print(
                f"  [yellow][WARN][/yellow] SCITT receipt NOT CHECKED — service {_rich_escape(_host, 200)} is not "
                f"trusted here (epi scitt trust {_rich_escape(service_url, 200)})."
            )
    else:
        console.print(
            "  [yellow][WARN][/yellow] No service URL known; receipt not checked."
        )

    from epi_cli.verify import _rich_escape

    panel = Panel(
        f"[bold]Artifact:[/bold] {_rich_escape(epi_path)}\n"
        f"[bold]Service:[/bold]  {_rich_escape(scitt_gov.get('service_url', 'unknown'), 200)}\n"
        f"[bold]Entry:[/bold]   {_rich_escape(scitt_gov.get('entry_id', 'unknown'))}\n"
        f"[bold]Issuer:[/bold]  {_rich_escape(scitt_gov.get('issuer', 'unknown'))}",
        title="[OK] SCITT Verification Complete" if receipt_checked else "[WARN] SCITT Verification Complete (receipt NOT CHECKED)",
        border_style="green" if receipt_checked else "yellow",
    )
    console.print(panel)


def _is_localhost_url(url: str) -> bool:
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1")


@app.command("trust")
def scitt_trust(
    service_url: str = typer.Argument(..., help="SCITT service URL to pin (e.g. https://scitt.example.org)."),
    name: str | None = typer.Option(None, "--name", help="Label for this service (default: the host)."),
    key: str | None = typer.Option(None, "--key", help="Service public key: 64-hex string, or a path to a file containing it."),
    fetch: bool = typer.Option(False, "--fetch", help="Fetch the key from <url>/keys, then confirm its fingerprint before saving."),
    fingerprint: str | None = typer.Option(None, "--fingerprint", help="Expected key fingerprint (from out of band) the fetched key must match."),
) -> None:
    """
    Pin a SCITT transparency service key locally.

    This is the ONLY command that fetches a service key. Pinning with --key
    needs no network; --fetch contacts the service explicitly and requires
    --fingerprint confirmation (or a TTY confirm prompt) before saving.
    """
    from urllib.parse import urlsplit

    from epi_core.keys import key_fingerprint
    from epi_core.scitt_trust import normalize_service_url, pin_scitt_service

    normalized = normalize_service_url(service_url)
    if not normalized or normalized == "local":
        console.print(f"[red][FAIL][/red] Invalid SCITT service URL: {service_url!r}")
        raise typer.Exit(1)
    if bool(key) == bool(fetch):
        console.print("[red][FAIL][/red] Give exactly one of --key <hex|path> or --fetch.")
        raise typer.Exit(1)

    if fetch:
        scheme = (urlsplit(normalized).scheme or "").lower()
        if scheme != "https" and not _is_localhost_url(normalized):
            console.print(
                "[red][FAIL][/red] Refusing to fetch a SCITT key over non-HTTPS from a remote host. "
                "Pin it out of band instead: epi scitt trust <url> --key <hex>."
            )
            raise typer.Exit(1)
        try:
            key_bytes = SCITTServiceClient(normalized).get_public_key()
        except Exception as exc:
            console.print(f"[red][FAIL][/red] Could not fetch service key: {exc}")
            raise typer.Exit(1)
        key_hex = key_bytes.hex()
        expected_fp = key_fingerprint(key_hex, grouped=False)
        display_fp = key_fingerprint(key_hex)
        if fingerprint:
            given = re.sub(r"[^0-9a-fA-F]", "", fingerprint).lower()
            if given != expected_fp:
                console.print(
                    f"[red][FAIL][/red] Fetched key fingerprint {display_fp} does not match "
                    "the --fingerprint you gave. Nothing was pinned."
                )
                raise typer.Exit(1)
        elif sys.stdin.isatty():
            from rich.prompt import Confirm

            if not Confirm.ask(
                f"Pin SCITT service key with fingerprint {display_fp} for {normalized}?",
                default=False,
            ):
                console.print("[yellow][!][/yellow] Not pinned (confirmation declined).")
                raise typer.Exit(1)
        else:
            console.print(
                "[red][FAIL][/red] --fetch needs --fingerprint <fp> confirmation "
                "(no terminal available to prompt). Nothing was pinned."
            )
            raise typer.Exit(1)
    else:
        raw_key = str(key or "")
        if Path(raw_key).is_file():
            raw_key = Path(raw_key).read_text(encoding="utf-8", errors="replace")
        key_hex = re.sub(r"[^0-9a-fA-F]", "", raw_key).lower()
        if len(key_hex) != 64:
            console.print("[red][FAIL][/red] --key must be a 64-char hex Ed25519 public key (or a file containing one).")
            raise typer.Exit(1)
        display_fp = key_fingerprint(key_hex)

    try:
        entry = pin_scitt_service(normalized, key_hex, name=name)
    except ValueError as exc:
        console.print(f"[red][FAIL][/red] {exc}")
        raise typer.Exit(1)
    from epi_cli.verify import _rich_escape

    console.print(f"[green][OK][/green] Pinned SCITT service [bold]{_rich_escape(entry['name'])}[/bold] ({_rich_escape(normalized)})")
    console.print(f"  [cyan]Fingerprint:[/cyan] {display_fp}")
    console.print("  [dim]Receipts from this service will now verify as VERIFIED (SCITT).[/dim]")


@app.command("trusted")
def scitt_trusted() -> None:
    """List locally pinned SCITT transparency services."""
    from epi_core.keys import key_fingerprint
    from epi_core.scitt_trust import list_trusted_scitt_services

    entries = list_trusted_scitt_services()
    if not entries:
        console.print("[dim]No SCITT services pinned. Pin one: epi scitt trust <url> --key <hex>[/dim]")
        return
    from epi_cli.verify import _rich_escape

    for entry in entries:
        console.print(
            f"{_rich_escape(entry['service_url'], 200)}  {_rich_escape(entry['name'])}  "
            f"{key_fingerprint(entry['public_key'])}  added {entry['added_at']}"
        )


@app.command("untrust")
def scitt_untrust(
    service_url: str = typer.Argument(..., help="SCITT service URL to unpin."),
) -> None:
    """Remove a locally pinned SCITT transparency service."""
    from epi_core.scitt_trust import normalize_service_url, unpin_scitt_service

    normalized = normalize_service_url(service_url)
    if unpin_scitt_service(normalized):
        from epi_cli.verify import _rich_escape

        console.print(f"[green][OK][/green] Unpinned SCITT service {_rich_escape(normalized)}.")
    else:
        console.print(f"[red][FAIL][/red] No pinned SCITT service matches {service_url!r}.")
        raise typer.Exit(1)


def _rewrite_payload_with_updates(
    input_payload: Path,
    output_payload: Path,
    manifest_json: bytes,
    extra_files: dict[str, bytes],
) -> None:
    """Copy a payload ZIP, replacing manifest.json and adding/updating extra files."""
    import zipfile

    with zipfile.ZipFile(input_payload, "r") as zf_in, zipfile.ZipFile(
        output_payload, "w", zipfile.ZIP_DEFLATED
    ) as zf_out:
        for item in zf_in.infolist():
            name = item.filename
            if name == "manifest.json" or name in extra_files:
                continue
            zf_out.writestr(item, zf_in.read(name))
        zf_out.writestr("manifest.json", manifest_json)
        for name, data in extra_files.items():
            zf_out.writestr(name, data)


def _build_scitt_artifact(
    input_epi: Path,
    output_epi: Path,
    manifest: ManifestModel,
    statement_bytes: bytes,
    receipt_bytes: bytes,
    info,
    private_key,
    key_name: str,
) -> None:
    """
    Build a new .epi artifact with SCITT artifacts embedded.

    The existing payload is rewritten in-place so that file_manifest and the
    SCITT statement hash stay consistent with the original artifact.
    """
    import shutil
    import zipfile

    scitt_gov = scitt_governance_from_info(info, issuer=_derive_issuer(manifest))

    # Build updated manifest
    manifest_dict = manifest.model_dump(mode="json")
    if not manifest_dict.get("governance"):
        manifest_dict["governance"] = {}
    manifest_dict["governance"]["scitt"] = scitt_gov

    updated_manifest = ManifestModel(**manifest_dict)

    # Re-sign the manifest
    signed_manifest = sign_manifest(updated_manifest, private_key, key_name)

    # Keep the statement/receipt the service actually issued. The statement
    # hash excludes governance+signature (see create_scitt_statement), so it
    # remains valid for the updated manifest — replacing the receipt with a
    # local self-issued one (the old behaviour) silently discarded the
    # remote registration while governance still claimed the remote URL.

    manifest_json = manifest_storage_json(signed_manifest).encode("utf-8")
    extra_files = {
        "artifacts/scitt/statement.cbor": statement_bytes,
        "artifacts/scitt/receipt.cbor": receipt_bytes,
    }

    output_epi.parent.mkdir(parents=True, exist_ok=True)
    in_place = input_epi.resolve() == output_epi.resolve()
    work_output = output_epi.with_suffix(output_epi.suffix + ".tmp") if in_place else output_epi
    shutil.copyfile(input_epi, work_output)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)
        payload_path = tmpdir_path / "payload.zip"
        EPIContainer.extract_inner_payload(work_output, payload_path)

        updated_payload = tmpdir_path / "payload_updated.zip"
        _rewrite_payload_with_updates(payload_path, updated_payload, manifest_json, extra_files)

        fmt = EPIContainer.detect_container_format(work_output)
        if fmt == EPI_CONTAINER_FORMAT_LEGACY:
            shutil.copyfile(updated_payload, work_output)
        else:
            viewer_html = None
            try:
                with zipfile.ZipFile(updated_payload, "r") as zf:
                    viewer_html = zf.read("viewer.html").decode("utf-8")
            except Exception:
                pass
            EPIContainer._write_artifact_from_payload(
                updated_payload,
                work_output,
                container_format=fmt,
                manifest=signed_manifest,
                viewer_html=viewer_html,
            )

    if in_place:
        shutil.move(str(work_output), str(output_epi))
