"""``epi approvers`` — pin human approvers and hold their own keys (step 3a).

Approver keys live in a directory separate from the agent keys dir, and the
approver registry is separate from the trusted *signer* keys. Pinning a
vendor's sealing key can never make it an approver.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from epi_core.approvers import (
    APPROVER_ROLE,
    ApproverRegistry,
    _resolve_default_approver_keys_dir,
    name_for_command,
    normalize_fingerprint,
    reserved_key_reason,
)
from epi_core.keys import KeyManager, key_fingerprint
from epi_core.passkey import TEAM_CARD_TYPE, read_team_card

app = typer.Typer(
    help="Human approver registry and approver-held keys.",
    no_args_is_help=True,
)
console = Console()


def _load_public_key_hex(source: str) -> str:
    """Accept a key file (PEM/.pub/.epi), a 64-hex key, or an agent key name."""
    candidate = Path(str(source))
    if candidate.exists():
        return KeyManager()._load_public_key_raw_bytes_from_any(candidate).hex()
    text = str(source).strip()
    if len(text) == 64 and all(char in "0123456789abcdefABCDEF" for char in text):
        return text.lower()
    return KeyManager().load_public_key(text).hex()


def _approval_key_for_fingerprint(source: str, fingerprint: str | None) -> str | None:
    """An approval key inside a .epi whose fingerprint matches the one read aloud.

    `approvers add <file.epi>` otherwise takes the *sealing* key from the
    manifest, which is the wrong key when what you want to pin is the human who
    approved. The fingerprint is still the check: a key is only accepted when
    its fingerprint is the one the operator supplied.
    """
    if not fingerprint:
        return None
    candidate = Path(str(source))
    if not candidate.exists() or candidate.suffix.lower() != ".epi":
        return None
    try:
        from epi_core.review import read_review_records
    except Exception:
        return None
    try:
        records = read_review_records(candidate)
    except Exception:
        return None
    wanted = normalize_fingerprint(fingerprint)
    for record in records:
        signature = str(record.review_signature or "")
        parts = signature.split(":", 2)
        if len(parts) != 3 or parts[0] != "ed25519" or len(parts[1]) != 64:
            continue
        public_hex = parts[1].lower()
        if normalize_fingerprint(key_fingerprint(public_hex)) == wanted:
            return public_hex
    return None


def _approver_keys_dir() -> Path:
    return _resolve_default_approver_keys_dir()


def _refuse_if_not_separate(keys_dir: Path) -> None:
    try:
        agent_dir = Path(KeyManager().keys_dir).resolve()
    except Exception:
        agent_dir = None
    if agent_dir is not None and Path(keys_dir).resolve() == agent_dir:
        console.print(
            "[red][FAIL] Refusing: the approver keys directory is the agent keys "
            f"directory ({escape(str(agent_dir))}).[/red]"
        )
        console.print(
            "[dim]Set EPI_APPROVER_KEYS_DIR (or unset EPI_KEYS_DIR) so the approver's "
            "key is not the key that seals runs.[/dim]"
        )
        raise typer.Exit(1)


def _read_card(source: str) -> dict | None:
    """An approver card or team card: a JSON file, or carried in a proof ``.epi``."""
    path = Path(source)
    if path.suffix.lower() == ".epi":
        return read_team_card(path) if path.is_file() else None
    try:
        if not path.is_file() or path.stat().st_size > 4_000_000:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return data if "public_key_jwk" in data or data.get("type") == TEAM_CARD_TYPE else None


def _why_the_file_cannot_be_used(source: str) -> str | None:
    """Say it is the file, before asking for a name or a fingerprint.

    A source may also be a key in hex or the name of a key on this computer, so
    only something written like a file counts as one.
    """
    path = Path(source)
    written_like_a_file = path.suffix.lower() in {".json", ".epi", ".pub", ".pem"} or any(
        mark in source for mark in "/\\"
    )
    if written_like_a_file and not path.exists():
        return f"There is no file called {escape(source)}."
    if path.suffix.lower() == ".json" and path.is_file():
        return (
            f"{escape(source)} is not an approver's card or a company's list of approvers. "
            "Both come from an approvals server."
        )
    return None


def _pin_card(
    card: dict, *, source: str, name: str | None, role: list[str], fingerprint: str | None
) -> None:
    from epi_core import passkey

    if card.get("type") == TEAM_CARD_TYPE:
        _pin_team(card, source=source, role=role, fingerprint=fingerprint)
        return
    shown = escape(name) if name else name_for_command(card.get("name"))
    name = name or str(card.get("name") or "")
    try:
        checked = passkey.validate_card(card)
        actual = passkey.credential_fingerprint(checked["public_key_jwk"])
    except Exception as exc:
        console.print(f"[red][FAIL] Could not read the approver card:[/red] {escape(str(exc))}")
        raise typer.Exit(1)
    if not fingerprint or normalize_fingerprint(fingerprint) != normalize_fingerprint(actual):
        console.print(
            "[red][FAIL] Not pinned.[/red] Pin an approver only against the fingerprint "
            "the person read to you (it is on their approvals page)."
        )
        console.print(f"  Passkey fingerprint: [bold]{actual}[/bold]")
        console.print(
            f'  If it matches what they read: epi approvers add "{escape(source)}" '
            f'--name "{shown}" --fingerprint "{actual}"'
        )
        raise typer.Exit(1)
    path = ApproverRegistry().add_passkey(checked, name=name, roles=role)
    console.print(f"\n[bold green][OK] Pinned approver:[/bold green] {escape(name)} (passkey)")
    console.print(f"  [cyan]Fingerprint:[/cyan] {actual}")
    console.print(f"  [cyan]Signs at:[/cyan]    {escape(checked['origin'])}")
    console.print(f"  [cyan]Registry:[/cyan]    {escape(str(path))}")


def _pin_team(card: dict, *, source: str, role: list[str], fingerprint: str | None) -> None:
    """Pin everyone on a company's signed list against one fingerprint."""
    from epi_core import passkey

    try:
        checked = passkey.validate_team_card(card)
    except ValueError as exc:
        console.print(f"[red][FAIL] Could not use this team card:[/red] {escape(str(exc))}")
        raise typer.Exit(1)
    team = str(checked.get("team") or "this company")
    actual = key_fingerprint(str(checked["server_public_key"]))
    if not fingerprint or normalize_fingerprint(fingerprint) != normalize_fingerprint(actual):
        console.print(
            f"[red][FAIL] Nobody pinned.[/red] Ask {escape(team)} for their fingerprint another "
            "way (by phone, or from a contract), and compare."
        )
        console.print(f"  This file says: [bold]{actual}[/bold]")
        console.print(
            f'  If it matches:  epi approvers add "{escape(source)}" --fingerprint "{actual}"'
        )
        raise typer.Exit(1)
    registry = ApproverRegistry()
    for person in checked["people"]:
        registry.add_passkey(person, roles=role, pinned_through=actual)
    names = sorted({str(person["name"]) for person in checked["people"]})
    console.print(
        f"\n[bold green][OK] Pinned {len(names)} "
        f"{'person' if len(names) == 1 else 'people'} from {escape(team)}:[/bold green] "
        f"{escape(', '.join(names))}"
    )
    console.print(f"  [cyan]Fingerprint:[/cyan] {actual}")
    console.print(f"  [cyan]Registry:[/cyan]    {escape(str(registry.approvers_dir))}")
    # The key just confirmed is also the one that seals this company's proof
    # files. Asking for the same fingerprint twice would add no safety.
    signer = _trust_server(str(checked["server_public_key"]), team)
    console.print(f"  [cyan]Also:[/cyan]        {signer}")


def _trust_server(public_key: str, team: str) -> str:
    """Pin the approvals server as a trusted sealer. Returns what happened."""
    from epi_core.keys import revoked_key_hexes
    from epi_core.trust import TrustRegistry

    registry = TrustRegistry()
    if public_key.lower() in revoked_key_hexes(registry.trusted_keys_dir):
        return "the approvals server's key is REVOKED on this computer, so its files stay untrusted"
    known = registry._local_pin_name(public_key)
    if known:
        return f"files from this company's approvals server were already trusted (as {escape(known)})"
    name = "".join(c if c.isalnum() or c in " -_." else "-" for c in f"{team} approvals").strip(" .")
    folder = Path(registry.trusted_keys_dir)
    if (folder / f"{name}.pub").exists():
        # Same company, new server key. Keep both: old files must still check.
        name = f"{name} {key_fingerprint(public_key, grouped=False)[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.pub").write_text(public_key.lower(), encoding="utf-8")
    return f"files from this company's approvals server are now trusted (as {escape(name)})"


@app.command("add")
def add(
    source: str = typer.Argument(
        ...,
        help=(
            "A proof file (.epi) or team card (.json) from an approvals server, a public key file "
            "(.pub / PEM / signed .epi), a 64-hex key, or an agent key name."
        ),
    ),
    name: str | None = typer.Option(
        None,
        "--name",
        help="Approver identity, e.g. alice@bank.com. Not needed for a card, which carries its names.",
    ),
    role: list[str] = typer.Option(
        [APPROVER_ROLE],
        "--role",
        help="Role(s) for this approver. Only 'approver' counts for human_signed.",
    ),
    fingerprint: str | None = typer.Option(
        None,
        "--fingerprint",
        help="The fingerprint the approver read aloud. Required; must match the key.",
    ),
    overwrite: bool = typer.Option(
        False, "--overwrite", help="Replace an existing pin for this name."
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Pin a key that is a local agent key or a trusted signer anyway (not recommended).",
    ),
):
    """Pin a person's public key as a human approver."""
    card = _read_card(source)
    if card is not None:
        _pin_card(card, source=source, name=name, role=list(role), fingerprint=fingerprint)
        return
    unusable = _why_the_file_cannot_be_used(source)
    if unusable:
        console.print(f"[red][FAIL][/red] {unusable}")
        raise typer.Exit(1)
    if not name:
        raise typer.BadParameter("say whose key this is, e.g. --name alice@bank.com", param_hint="--name")
    try:
        public_hex = _load_public_key_hex(source)
    except Exception as exc:
        approval_key = _approval_key_for_fingerprint(source, fingerprint)
        if approval_key is None:
            console.print(
                f"[red][FAIL] Could not read a public key from {escape(repr(source))}:[/red] "
                f"{escape(str(exc))}"
            )
            raise typer.Exit(1)
        public_hex = approval_key
    else:
        # A signed .epi carries two keys: the sealer (manifest) and, if the run
        # was approved, the approver (review signature). When the fingerprint the
        # operator read aloud belongs to the approval, pin that one instead.
        if fingerprint and normalize_fingerprint(fingerprint) != normalize_fingerprint(
            key_fingerprint(public_hex)
        ):
            approval_key = _approval_key_for_fingerprint(source, fingerprint)
            if approval_key is not None:
                public_hex = approval_key

    actual_fp = key_fingerprint(public_hex)
    if not fingerprint or normalize_fingerprint(fingerprint) != normalize_fingerprint(actual_fp):
        console.print(
            "[red][FAIL] Not pinned.[/red] Pin an approver only against the fingerprint "
            "the person read to you (by phone, not from the same machine)."
        )
        console.print(f"  Key fingerprint: [bold]{actual_fp}[/bold]")
        console.print(
            "  If it matches what they read: epi approvers add "
            f'"{escape(source)}" --name "{escape(name)}" '
            f'--fingerprint "{actual_fp}"'
        )
        raise typer.Exit(1)

    reason = reserved_key_reason(public_hex)
    if reason:
        if not force:
            console.print(f"[red][FAIL] Refusing: {escape(reason)}.[/red]")
            console.print(
                "[dim]An approver key must be the person's own key, not the agent's or a "
                "pinned signer's. Use --force only if you are sure.[/dim]"
            )
            raise typer.Exit(1)
        console.print(
            f"[bold yellow]Warning:[/bold yellow] pinning a reserved key — {escape(reason)}."
        )

    try:
        path = ApproverRegistry().add(name, public_hex, roles=list(role), overwrite=overwrite)
    except Exception as exc:
        console.print(
            f"[red][FAIL] Could not pin approver '{escape(name)}':[/red] {escape(str(exc))}"
        )
        raise typer.Exit(1)

    console.print(f"\n[bold green][OK] Pinned approver:[/bold green] {escape(name)}")
    console.print(f"  [cyan]Fingerprint:[/cyan] {actual_fp}")
    console.print(f"  [cyan]Registry:[/cyan]    {escape(str(path))}")


def _entry_fingerprint(entry: dict) -> str:
    if entry.get("public_key_jwk"):
        from epi_core import passkey

        try:
            return passkey.credential_fingerprint(entry["public_key_jwk"]) + " (passkey)"
        except Exception:
            return "unreadable passkey"
    return key_fingerprint(str(entry.get("public_key", "")))


@app.command("list")
def list_approvers():
    """List pinned approvers."""
    entries = ApproverRegistry().list()
    if not entries:
        console.print("[dim]No approvers pinned yet.[/dim]")
        console.print(
            "[dim]Add one: epi approvers add <key-file> --name <id> --fingerprint \"<fp>\"[/dim]"
        )
        return
    table = Table(title="Approvers (pinned)", show_header=True, header_style="bold magenta")
    table.add_column("Name", style="cyan")
    table.add_column("Fingerprint", style="green")
    table.add_column("Roles")
    table.add_column("Added", style="dim")
    for entry in entries:
        table.add_row(
            escape(str(entry.get("name", ""))),
            _entry_fingerprint(entry),
            escape(", ".join(str(r) for r in (entry.get("roles") or []))),
            str(entry.get("added_at", ""))[:19],
        )
    console.print(table)


@app.command("remove")
def remove(
    name: str = typer.Option(..., "--name", help="Approver name to unpin."),
):
    """Unpin an approver. Files they signed then report signed_unknown_key."""
    if ApproverRegistry().remove(name):
        console.print(f"[green][OK][/green] Removed approver: {escape(name)}")
    else:
        console.print(f"[yellow]No approver named '{escape(name)}'.[/yellow]")
        raise typer.Exit(1)


@app.command("keygen")
def keygen(
    name: str | None = typer.Argument(
        None, help="Approver identity, e.g. alice@bank.com (same as --name)."
    ),
    name_option: str | None = typer.Option(
        None, "--name", help="Approver identity, e.g. alice@bank.com (kept for older scripts)."
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Replace an existing key."),
    password_stdin: bool = typer.Option(
        False,
        "--password-stdin",
        help="Read the key password from standard input (for pipes and CI).",
    ),
):
    """Generate an approver's key in the approver keys dir (never the agent's).

    Encrypts the private key at rest. Give the password with --password-stdin
    (pipes, CI), set EPI_KEY_PASSWORD, or type it at the prompt. The password
    is never written into your environment.
    """
    identity = (name or name_option or "").strip()
    if not identity:
        console.print(
            "[red][FAIL][/red] Say whose key this is: "
            "epi approvers keygen <name> (or --name <name>)."
        )
        raise typer.Exit(2)
    keys_dir = _approver_keys_dir()
    _refuse_if_not_separate(keys_dir)

    password: str | None
    if password_stdin:
        password = sys.stdin.readline().rstrip("\r\n") if sys.stdin is not None else ""
        if not password:
            console.print("[red][FAIL] --password-stdin got no password on standard input.[/red]")
            raise typer.Exit(1)
    else:
        password = os.environ.get("EPI_KEY_PASSWORD") or None
        if not password:
            if not sys.stdin or not sys.stdin.isatty():
                console.print(
                    "[red][FAIL] No password given.[/red] "
                    "Use --password-stdin, set EPI_KEY_PASSWORD, or run in a terminal."
                )
                raise typer.Exit(1)
            password = typer.prompt(
                "Password for the approver key (encrypted at rest)",
                hide_input=True,
                confirmation_prompt=True,
            )
            if not password:
                console.print("[red][FAIL] An approver key must be encrypted at rest.[/red]")
                raise typer.Exit(1)

    try:
        manager = KeyManager(keys_dir=keys_dir)
        private_path, public_path = manager.generate_keypair(
            identity, overwrite=overwrite, password=password
        )
    except Exception as exc:
        console.print(f"[red][FAIL] Could not generate approver key:[/red] {escape(str(exc))}")
        raise typer.Exit(1)

    public_hex = manager.load_public_key(identity).hex()
    console.print(f"\n[bold green][OK] Generated approver key:[/bold green] {escape(identity)}")
    console.print(
        f"  [cyan]Private:[/cyan] {escape(str(private_path))}  [dim](encrypted at rest)[/dim]"
    )
    console.print(f"  [cyan]Public:[/cyan]  {escape(str(public_path))}")
    console.print(
        f"  [cyan]Fingerprint:[/cyan] {key_fingerprint(public_hex)}  "
        "[dim](read this to the verifier's admin by phone)[/dim]"
    )


@app.command("link")
def link(
    name: str = typer.Option(..., "--name", help="Approver identity, e.g. alice@bank.com"),
    uri: str = typer.Option(
        ...,
        "--uri",
        help="Key held in an HSM/KMS: pkcs11:... | awskms:... | gcpkms:...",
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Re-link an existing key."),
):
    """Link an approver's key held in an HSM or cloud KMS."""
    keys_dir = _approver_keys_dir()
    _refuse_if_not_separate(keys_dir)
    try:
        manager = KeyManager(keys_dir=keys_dir)
        signer_path, public_hex = manager.link_external_key(name, uri, overwrite=overwrite)
    except Exception as exc:
        console.print(f"[red][FAIL] Could not link approver key:[/red] {escape(str(exc))}")
        raise typer.Exit(1)

    console.print(
        f"\n[bold green][OK] Linked approver key:[/bold green] {escape(name)} -> {escape(uri)}"
    )
    console.print(
        f"  [cyan]Link file:[/cyan]   {escape(str(signer_path))}  [dim](no secrets)[/dim]"
    )
    console.print(f"  [cyan]Fingerprint:[/cyan] {key_fingerprint(public_hex)}")
