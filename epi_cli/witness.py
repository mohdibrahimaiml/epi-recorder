"""`epi witness` — customer witness outbox management and receiver.

Every seal (with EPI_WITNESS_URL or witness_url= set) appends a hash-only
payload to the outbox and delivers it from a daemon thread. `flush` retries
whatever is undelivered; `status` lists pending, delivered and failed entries;
`drop` removes entries that can never be delivered (e.g. a wrong URL).
`heartbeat` reports the last committed seal number so a withheld tail shows
up, and `audit` finds gaps, forks and broken links in a received log.

`serve` is the customer side: a small receiver that checks the HMAC and
appends each report to the log that `epi verify --witness-log` reads.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from epi_core.jsonl import iter_jsonl_lines

app = typer.Typer(help="Customer witness: run the receiver, retry and inspect seal reports.")
console = Console()


def _secret() -> str | None:
    return os.environ.get("EPI_WITNESS_SECRET")


def _plain(text: str) -> None:
    console.print(text, markup=False, highlight=False, soft_wrap=True)


def _auth_status(error: str) -> str | None:
    """'401' / '403' when a delivery error is the receiver rejecting the secret."""
    import re

    match = re.search(r"\bHTTP(?: Error)? (401|403)\b", error)
    return match.group(1) if match else None


@app.command(name="flush")
def flush(
    secret: str | None = typer.Option(
        None, "--secret", help="HMAC secret for delivery (default: EPI_WITNESS_SECRET)."
    ),
    timeout: int = typer.Option(10, "--timeout", help="Per-request timeout in seconds."),
) -> None:
    """Retry every undelivered witness entry."""
    from epi_core.webhook import flush_outbox, outbox_path, split_witness_urls

    _effective_secret = secret if secret is not None else _secret()
    # Cloud-login fallback (same-source rule): with no explicit --secret or
    # env secret, use the secret saved by `epi cloud login` — but only for
    # outbox entries whose URL matches the saved witness_url. The saved
    # secret is never sent to any other URL.
    _resolver = None
    if _effective_secret is None:
        try:
            from epi_cli.cloud import saved_customer as _saved_preset_fn
        except Exception:
            _saved_preset_fn = None  # type: ignore
        if _saved_preset_fn is not None:
            try:
                _preset = _saved_preset_fn() or {}
            except Exception:
                _preset = {}
            _saved_urls = set(split_witness_urls(_preset.get("witness_url")))
            _saved_secret = _preset.get("witness_secret") or None
            if _saved_urls and _saved_secret:
                def _resolver(url: str, _urls=_saved_urls, _sec=_saved_secret):  # type: ignore[misc]
                    return _sec if str(url) in _urls else None
    result = flush_outbox(
        secret=_effective_secret,
        timeout_seconds=timeout,
        path=outbox_path(),
        secret_for_url=_resolver,
    )
    if not result["entries"]:
        console.print("[dim]Nothing pending — every report in the outbox was delivered.[/dim]")
        return
    for url in result["delivered"]:
        console.print(f"[green]Delivered:[/green] {escape(url)}")
    # Map failing urls back to outbox entry ids (for the drop hint on 400s).
    from epi_core.webhook import read_outbox as _read_outbox

    _url_to_id: dict[str, str] = {}
    _url_to_kind: dict[str, str] = {}
    try:
        for _e in _read_outbox(outbox_path()):
            for _u in _e.get("pending") or []:
                _url_to_id.setdefault(str(_u), str(_e.get("id")))
                _url_to_kind.setdefault(
                    str(_u), str((_e.get("payload") or {}).get("type") or "")
                )
    except Exception:
        _url_to_id = {}
        _url_to_kind = {}
    import re as _re

    _saved_urls_for_hint: set[str] = set()
    _saved_customer: str | None = None
    if _effective_secret is None:
        try:
            from epi_core.webhook import split_witness_urls as _split
            from epi_cli.cloud import saved_customer as _hint_preset_fn
            _hint_preset = (_hint_preset_fn() or {}) if _hint_preset_fn else {}
            _saved_urls_for_hint = set(_split(_hint_preset.get("witness_url")))
            _saved_customer = _hint_preset.get("customer") or None
        except Exception:
            _saved_urls_for_hint = set()
    from epi_core.webhook import describe_witness_failure

    _summaries: list[str] = []
    for url, error in result["failed"].items():
        console.print(f"[red]Failed:[/red] {escape(url)} ({escape(str(error))})")
        code = _auth_status(str(error))
        _cloud = str(url) in _saved_urls_for_hint
        if _re.search(r"\bHTTP(?: Error)? 400\b", str(error)):
            _drop = f"epi witness drop {_url_to_id[url]}" if url in _url_to_id else "epi witness drop <id>"
            _plain(
                "  Rejected as malformed (HTTP 400): the stamp's format was refused, "
                f"so retrying won't help — remove it with `{_drop}`."
            )
            _summaries.append(
                "Nothing to retry: malformed stamps stay rejected. Remove "
                "them with `epi witness drop <id>` (see ids above)."
            )
            continue
        if code == "401" and not _effective_secret and not _cloud:
            _plain(
                f"  No secret set, so the receiver refused the report (HTTP {code}). "
                "Set EPI_WITNESS_SECRET or pass --secret (same secret as the receiver)."
            )
            _summaries.append(
                "Still pending. Fix the URL/secret and flush again, or remove an entry "
                "with: epi witness drop <id>"
            )
            continue
        info = describe_witness_failure(
            error,
            cloud_login=_cloud,
            customer=_saved_customer,
            kind=_url_to_kind.get(url) or None,
        )
        _plain(f"  Not delivered: {info['reason']} — {info['fix']}")
        if info["status"] == 410:
            _summaries.append("Not retried: a closed customer can't receive reports.")
        elif info["status"] == 401 and _cloud:
            _summaries.append(
                "Still pending. Run epi cloud login — it sends the waiting reports for you."
            )
        elif info["status"] == 401:
            _summaries.append(
                "Still pending. Fix the URL/secret and flush again, or remove an entry "
                "with: epi witness drop <id>"
            )
        else:
            _summaries.append(
                "Still queued — flush again when it's reachable, or remove an entry "
                "with: epi witness drop <id>"
            )
    if not result["delivered"] and not result["failed"]:
        console.print("[dim]Nothing pending.[/dim]")
    if result["failed"]:
        for _line in dict.fromkeys(_summaries):
            _plain(_line)
        # Scripts and CI must see that reports are still undelivered.
        raise typer.Exit(1)


def _short_status_error(entry: dict, cloud_urls: set[str]) -> str:
    """One short line for the outbox table instead of a wrapped raw URL + HTTP error."""
    raw = str(entry.get("last_error") or "").strip()
    if not raw:
        return ""
    url, sep, error = raw.partition(": ")
    if not sep or not url.startswith(("http://", "https://")):
        return raw[:160]
    import re

    match = re.search(r"\bHTTP(?: Error)? (\d{3})\b", error)
    status = int(match.group(1)) if match else None
    if status == 402:
        return "HTTP 402: hosted witness needs a paid plan (still queued)"
    if status == 401:
        if url in cloud_urls:
            return "HTTP 401: run epi cloud login (secret rotated)"
        return "HTTP 401: update EPI_WITNESS_SECRET, then flush"
    return error[:160] or raw[:160]


@app.command(name="status")
def status() -> None:
    """List pending, delivered and failed witness entries."""
    from epi_core.webhook import outbox_path, read_outbox

    entries = read_outbox(outbox_path())
    if not entries:
        console.print("[dim]Witness outbox is empty.[/dim]")
        return
    cloud_urls: set[str] = set()
    try:
        from epi_cli.cloud import saved_customer as _saved_customer

        preset = _saved_customer() or {}
        cloud_urls = {u.strip() for u in str(preset.get("witness_url") or "").split(",") if u.strip()}
    except Exception:
        cloud_urls = set()
    table = Table(title=f"Witness outbox ({outbox_path()})")
    table.add_column("id", no_wrap=True, min_width=8)  # needed for `epi witness drop`
    table.add_column("created (UTC)", no_wrap=True)
    table.add_column("workflow", no_wrap=True, min_width=8)
    table.add_column("case / file", overflow="fold")
    table.add_column("pending", no_wrap=True)
    table.add_column("delivered", no_wrap=True)
    table.add_column("last error", overflow="fold", ratio=1)
    for entry in entries:
        payload = entry.get("payload") or {}
        is_heartbeat = str(payload.get("type") or "") == "epi.heartbeat"
        table.add_row(
            str(entry.get("id", ""))[:8],
            str(entry.get("created_at", ""))[5:19].replace("T", " "),
            "heartbeat" if is_heartbeat else str(payload.get("workflow_id", ""))[:8],
            (
                "chain " + str(payload.get("ledger_id") or "")[:8]
                if is_heartbeat
                else str(payload.get("case_id") or ("sha " + str(payload.get("file_sha256") or "")[:8]))
            ),
            str(len(entry.get("pending") or [])),
            str(len(entry.get("delivered") or {})),
            _short_status_error(entry, cloud_urls),
        )
    console.print(table)
    pending = sum(len(e.get("pending") or []) for e in entries)
    console.print(f"[dim]{len(entries)} entries, {pending} URLs pending.[/dim]")
    try:
        from epi_core.webhook import (
            format_witness_capabilities,
            witness_capabilities,
        )

        console.print(
            "[dim]This witness accepts: "
            f"{format_witness_capabilities(witness_capabilities(entries))}[/dim]"
        )
    except Exception:
        pass
    if pending:
        console.print(
            "[dim]Retry with `epi witness flush`; remove an undeliverable entry with "
            "`epi witness drop <id>`.[/dim]"
        )


def _print_entry(verb: str, entry: dict) -> None:
    payload = entry.get("payload") or {}
    pending = entry.get("pending") or []
    _plain(
        f"{verb} {str(entry.get('id', ''))[:8]} "
        f"(workflow {str(payload.get('workflow_id', ''))[:8]}, "
        f"pending: {', '.join(pending) or 'none'})"
    )


def _load_witness_entries(
    log_path: Path, *, include_heartbeats: bool = False
) -> tuple[list[dict], str | None]:
    """Every seal report in a witness log, newest shape or legacy JSONL.

    Returns ``(entries, error)``. Each entry is the report payload plus the
    ``received_at`` the receiver stamped. Signed docs (``witness.json`` with a
    ``lines`` array) and plain JSONL (``epi witness serve --out``) both work.
    Heartbeats are skipped unless ``include_heartbeats`` (the auditor needs
    them; the report/matching paths must not treat one as a seal).
    """
    import json as _json

    try:
        raw = log_path.read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        return [], f"{log_path} could not be read ({exc})"

    def _is_heartbeat(item: dict) -> bool:
        return str(item.get("type") or "") in (
            "epi.heartbeat",
            "epi.release",
            "epi.release_approval",
            "epi.approval_request",
            "epi.approval_response",
            "epi.approval_executed",
        )

    def _from_item(item: dict) -> dict | None:
        payload_raw = item.get("payload_raw")
        receipt = item.get("receipt")
        if isinstance(payload_raw, str) and isinstance(receipt, dict):
            try:
                inner = _json.loads(payload_raw)
            except Exception:
                return None
            if not isinstance(inner, dict):
                return None
            if _is_heartbeat(inner) and not include_heartbeats:
                return None
            inner = dict(inner)
            # The witness's stamp, never one the vendor put in its own payload.
            stamp = receipt.get("received_at") or item.get("received_at")
            if stamp:
                inner["received_at"] = stamp
            else:
                inner.pop("received_at", None)
            return inner
        if _is_heartbeat(item):
            return item if include_heartbeats else None
        return item if item.get("workflow_id") else None

    items: list[dict] = []
    try:
        doc = _json.loads(raw) if raw.strip() else None
    except Exception:
        doc = None
    if isinstance(doc, dict) and isinstance(doc.get("lines"), list):
        items = [item for item in doc["lines"] if isinstance(item, dict)]
    else:
        for line in iter_jsonl_lines(raw):
            line = line.strip()
            if not line:
                continue
            try:
                parsed = _json.loads(line)
            except Exception:
                continue
            if isinstance(parsed, dict):
                items.append(parsed)

    entries = [entry for item in items if (entry := _from_item(item)) is not None]
    if not entries:
        return [], (
            f"{log_path} contains no witness reports — is it the --out file of "
            "`epi witness serve`?"
        )
    return entries, None


def _case_key(entry: dict) -> str:
    """The customer's grouping key: case id when the vendor sent one, else workflow."""
    return str(entry.get("case_id") or entry.get("workflow_id") or "")


def _expand_cases(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(path.rglob("*.epi")))
        elif path.suffix.lower() == ".epi" and path.exists():
            files.append(path)
        elif path.exists():
            files.extend(sorted(path.rglob("*.epi")))
    # De-duplicate while keeping the caller's order.
    seen: set[Path] = set()
    unique: list[Path] = []
    for file in files:
        resolved = file.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(file)
    return unique

def _read_expectations(path: Path) -> list[str]:
    """Claim/case IDs the customer expects to find. First cell of each row."""
    import csv

    try:
        rows = list(csv.reader(path.read_text(encoding="utf-8-sig").splitlines()))
    except Exception:
        return []
    header = {"case_id", "claim_id", "claim", "claim_number", "id", "case"}
    values: list[str] = []
    for index, row in enumerate(rows):
        cells = [cell.strip() for cell in row if cell.strip()]
        if not cells:
            continue
        if index == 0 and cells[0].lower() in header:
            continue
        values.append(cells[0])
    return values


def _entries_for_expectation(value: str, entries: list[dict]) -> list[dict]:
    """Reports that speak to this claim id: an exact case_id, or the goal text."""
    needle = value.strip().lower()
    found = []
    for entry in entries:
        case_id = str(entry.get("case_id") or "").strip().lower()
        goal = str(entry.get("goal") or "").strip().lower()
        if case_id == needle or (needle and needle in goal):
            found.append(entry)
    return found

def _print_expectations(expectations: list[dict], source: object) -> list[dict]:
    """Table of expected claim/case ids. Returns the MISSING rows."""
    missing = [item for item in expectations if item["status"] == "MISSING"]
    if not expectations:
        return missing
    table = Table(title=f"Expected cases ({source})")
    table.add_column("case", no_wrap=True)
    table.add_column("reports", justify="right")
    table.add_column("status", no_wrap=True)
    table.add_column("last received (UTC)")
    for item in expectations:
        ok = item["status"] == "FOUND"
        status = f"[green]{item['status']}[/green]" if ok else f"[red]{item['status']}[/red]"
        table.add_row(
            escape(item["case"]),
            str(item["reports"]),
            status,
            str(item["last_received"] or "-")[:19].replace("T", " "),
        )
    console.print(table)
    if missing:
        console.print(
            f"[red]{len(missing)} expected case(s) have no witnessed record:[/red] "
            + escape(", ".join(item["case"] for item in missing[:12]))
        )
    return missing


@app.command(name="report")
def report(
    log: Path | None = typer.Option(
        None,
        "--log",
        envvar="EPI_WITNESS_LOG",
        help="Witness log to read (default: EPI_WITNESS_LOG, then ./received.jsonl).",
    ),
    cases: list[Path] | None = typer.Option(
        None,
        "--cases",
        help="A .epi file or a directory of them, checked against the log. Repeatable.",
    ),
    witness_pubkey: str | None = typer.Option(
        None,
        "--witness-pubkey",
        envvar="EPI_WITNESS_PUBKEY",
        help="Pinned EPI witness key, for logs that carry signed receipts.",
    ),
    expect: Path | None = typer.Option(
        None,
        "--expect",
        help="CSV of claim/case IDs the customer expects. Any with no witnessed "
        "record is reported MISSING, not silently absent.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    fail_on_unwitnessed: bool = typer.Option(
        False,
        "--fail-on-unwitnessed",
        help="Exit 1 when a case file is not in the log (scripted checks, CI gates).",
    ),
):
    """What the customer's witness knows, by case.

    Without ``--cases``: every case in the log, with how many times it was
    witnessed and when. With ``--cases``: each sealed file is matched to the log
    and reported as WITNESSED, NOT IN WITNESS LOG, MISMATCH or NOT CONFIRMED.

    This is the check a signature cannot make. A vendor who re-seals a changed
    decision signs a perfectly valid file; only the customer's own record shows
    that the bytes they were handed are not the bytes that were reported.
    """
    import json as _json

    from epi_core.container import EPIContainer

    log_path = Path(log) if log else Path(os.environ.get("EPI_WITNESS_LOG") or "received.jsonl")
    entries, error = _load_witness_entries(log_path)
    if error:
        console.print(f"[red]{escape(error)}[/red]")
        raise typer.Exit(2)

    by_case: dict[str, list[dict]] = {}
    by_workflow: dict[str, list[dict]] = {}
    for entry in entries:
        by_case.setdefault(_case_key(entry), []).append(entry)
        workflow = str(entry.get("workflow_id") or "")
        if workflow:
            by_workflow.setdefault(workflow, []).append(entry)

    requested_cases = list(cases or [])
    case_files: list[Path] = _expand_cases(requested_cases)
    results: list[dict] = []
    # A path the caller named that does not exist is a failed check, not silence.
    for missing_path in [p for p in requested_cases if not p.exists()]:
        results.append(
            {
                "path": str(missing_path),
                "workflow_id": "",
                "case_id": "",
                "status": "UNREADABLE",
                "received_at": None,
                "detail": "file or directory not found",
            }
        )
    for file in case_files:
        try:
            manifest = EPIContainer.read_manifest(file)
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "path": str(file),
                    "workflow_id": "",
                    "case_id": "",
                    "status": "UNREADABLE",
                    "received_at": None,
                    "detail": f"not a readable .epi ({exc})",
                }
            )
            continue
        from epi_cli.verify import _check_witness_log

        check = _check_witness_log(file, manifest, log_path, witness_pubkey)
        workflow_id = str(getattr(manifest, "workflow_id", "") or "")
        matching = by_workflow.get(workflow_id) or []
        goal = str(getattr(manifest, "goal", "") or "").strip()
        status = str(check.get("status") or "")
        detail = str(check.get("detail") or "")

        # A vendor who re-seals a forged decision under a NEW workflow id is
        # "not in the log" by id alone - but the customer's log still names the
        # case they were told about. Match on the goal and say that instead.
        if status == "NOT IN WITNESS LOG" and goal:
            same_goal = [
                entry for entry in entries
                if str(entry.get("goal") or "").strip() == goal
            ]
            if same_goal:
                latest = max(
                    (str(entry.get("received_at") or "") for entry in same_goal),
                    default="",
                )
                status = "MISMATCH"
                detail = (
                    f"a different version of {goal!r} was reported to you "
                    f"({len(same_goal)} report(s), latest {latest or 'unknown time'}); "
                    "this copy was never reported"
                )

        label = str((matching[0].get("case_id") if matching else "") or "").strip() or goal
        results.append(
            {
                "path": str(file),
                "workflow_id": workflow_id,
                "case_id": label,
                "goal": goal,
                "status": status,
                "received_at": check.get("received_at"),
                "matches": check.get("matches", 0),
                "detail": detail,
            }
        )

    unwitnessed = [r for r in results if r["status"] != "WITNESSED"]
    unreadable = [r for r in results if r["status"] == "UNREADABLE"]

    expectations: list[dict] = []
    for value in _read_expectations(expect) if expect is not None else []:
        hits = _entries_for_expectation(value, entries)
        latest = max((str(entry.get("received_at") or "") for entry in hits), default="")
        expectations.append(
            {
                "case": value,
                "reports": len(hits),
                "status": "FOUND" if hits else "MISSING",
                "last_received": latest,
            }
        )
    missing = [item for item in expectations if item["status"] == "MISSING"]

    if as_json:
        payload = {
            "log": str(log_path),
            "reports": len(entries),
            "cases_in_log": {
                key: {
                    "reports": len(items),
                    "first_received": min(
                        (str(e.get("received_at") or "") for e in items), default=""
                    ),
                    "last_received": max(
                        (str(e.get("received_at") or "") for e in items), default=""
                    ),
                    "steps": max((int(e.get("steps") or 0) for e in items), default=0),
                }
                for key, items in sorted(by_case.items())
            },
            "checked_files": results,
            "unwitnessed": len(unwitnessed),
            "unreadable": len(unreadable),
            "expected": expectations,
            "missing": len(missing),
        }
        console.print_json(_json.dumps(payload))
        raise typer.Exit(
            1 if (unreadable or (fail_on_unwitnessed and (unwitnessed or missing))) else 0
        )

    if not case_files and not results:
        table = Table(title=f"Witness cases ({log_path})")
        table.add_column("case", no_wrap=True, min_width=8)
        table.add_column("reports", justify="right")
        table.add_column("steps", justify="right")
        table.add_column("first received (UTC)")
        table.add_column("last received (UTC)")
        for key, items in sorted(by_case.items()):
            times = sorted(str(e.get("received_at") or "") for e in items)
            table.add_row(
                escape(key[:8]),
                str(len(items)),
                str(max((int(e.get("steps") or 0) for e in items), default=0)),
                times[0][:19].replace("T", " ") if times else "-",
                times[-1][:19].replace("T", " ") if times else "-",
            )
        console.print(table)
        console.print(
            f"[dim]{len(entries)} report(s) across {len(by_case)} case(s). "
            "Check specific files with --cases <file-or-dir>.[/dim]"
        )
        if expectations:
            _print_expectations(expectations, expect)
            raise typer.Exit(1 if (fail_on_unwitnessed and missing) else 0)
        return

    if results:
        table = Table(title=f"Witness report ({log_path})")
        table.add_column("file", overflow="fold")
        table.add_column("case", overflow="fold")
        table.add_column("status", no_wrap=True)
        table.add_column("received (UTC)")
        table.add_column("detail", overflow="fold", ratio=1)
        for row in results:
            ok = row["status"] == "WITNESSED"
            status = f"[green]{row['status']}[/green]" if ok else f"[red]{row['status']}[/red]"
            table.add_row(
                escape(Path(row["path"]).name),
                escape((row["case_id"] or row["workflow_id"] or "-")[:60]),
                status,
                str(row["received_at"] or "-")[:19].replace("T", " "),
                escape(str(row["detail"] or "")),
            )
        console.print(table)
        console.print(
            f"[dim]{len(results)} file(s) checked against {len(entries)} report(s); "
            f"{len(results) - len(unwitnessed)} witnessed, {len(unwitnessed)} not.[/dim]"
        )

    if expectations:
        _print_expectations(expectations, expect)

    if unreadable:
        console.print(
            f"[red]{len(unreadable)} file(s) could not be read; the report is incomplete.[/red]"
        )
    if (unwitnessed or missing) and not fail_on_unwitnessed:
        console.print(
            "[dim]A file that is not in the customer's log is not necessarily a forgery "
            "- but it was never reported to the customer. Re-run with "
            "--fail-on-unwitnessed to make that a non-zero exit.[/dim]"
        )
    raise typer.Exit(
        1 if (unreadable or (fail_on_unwitnessed and (unwitnessed or missing))) else 0
    )


@app.command(name="drop")
def drop(
    entry_id: str | None = typer.Argument(
        None,
        help="Outbox entry id, or a unique prefix such as the 8-char id `epi witness status` shows.",
    ),
    all_failed: bool = typer.Option(
        False, "--all-failed", help="Drop every entry that still has pending URLs (needs --yes)."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm --all-failed."),
) -> None:
    """Remove undeliverable entries from the witness outbox (e.g. a wrong URL).

    Dropping only stops the local retry: the sealed .epi file is unchanged,
    and the receiver never gets the dropped report.
    """
    from epi_core.webhook import drop_outbox_entries, match_outbox_ids, outbox_path, read_outbox

    path = outbox_path()
    if all_failed and entry_id:
        _plain("Give an entry id or --all-failed, not both.")
        raise typer.Exit(2)
    if not all_failed and not entry_id:
        _plain("Give an entry id (see `epi witness status`) or --all-failed.")
        raise typer.Exit(2)

    if all_failed:
        targets = [e for e in read_outbox(path) if e.get("pending")]
        if not targets:
            console.print("[dim]No entries with pending URLs — nothing to drop.[/dim]")
            return
        if not yes:
            for entry in targets:
                _print_entry("Would drop", entry)
            _plain(f"{len(targets)} entries would be dropped. Re-run with --yes to drop them.")
            raise typer.Exit(1)
        removed = drop_outbox_entries([str(e.get("id")) for e in targets], path)
        for entry in removed:
            _print_entry("Dropped", entry)
        _plain(f"Dropped {len(removed)} entries.")
        return

    matches = match_outbox_ids(entry_id or "", path)
    if not matches:
        _plain(f"No witness entry matches id {entry_id!r}. List ids with: epi witness status")
        raise typer.Exit(1)
    if len(matches) > 1:
        _plain(
            f"Id prefix {entry_id!r} is ambiguous; it matches {len(matches)} entries: "
            + ", ".join(m[:12] for m in matches)
            + ". Give more characters."
        )
        raise typer.Exit(1)
    _entry = next((e for e in read_outbox(path) if str(e.get("id")) == matches[0]), {})
    if not _entry.get("pending"):
        _plain(
            "That entry was already delivered; there is nothing to drop. "
            "(drop is for reports that can never be delivered.)"
        )
        return
    removed = drop_outbox_entries(matches, path)
    if not removed:  # pragma: no cover - removed by a concurrent drop
        _plain("Entry already gone.")
        return
    _print_entry("Dropped", removed[0])


@app.command(name="serve")
def serve(
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="Interface to listen on (default: this machine only). Use 0.0.0.0 only "
        "behind a TLS-terminating reverse proxy.",
    ),
    port: int = typer.Option(8099, "--port", help="Port to listen on."),
    out: Path = typer.Option(
        Path("received.jsonl"), "--out", help="Append-only witness log to write."
    ),
    secret: str | None = typer.Option(
        None,
        "--secret",
        help="Shared HMAC secret agreed with the vendor (default: EPI_WITNESS_SECRET).",
    ),
    insecure_no_secret: bool = typer.Option(
        False,
        "--insecure-no-secret",
        help="Run without an HMAC secret: anyone who can reach the port can add entries.",
    ),
) -> None:
    """Run the customer witness receiver (the vendor's EPI_WITNESS_URL points here).

    Each hash-only seal report is HMAC-checked, stamped with received_at and
    appended to --out. Check a file later with
    `epi verify run.epi --policy strict --witness-log received.jsonl`.
    """
    from epi_core import witness_receiver

    secret = secret if secret is not None else _secret()
    if not secret and not insecure_no_secret:
        _plain(
            "Refusing to start without a shared secret: set EPI_WITNESS_SECRET or pass "
            "--secret (the vendor uses the same value). For a local trial only, pass "
            "--insecure-no-secret."
        )
        raise typer.Exit(2)

    out = out.expanduser().resolve()
    try:
        server = witness_receiver.make_server(host, port, out=out, secret=secret or None)
    except OSError as exc:
        _plain(witness_receiver.bind_error_message(host, port, exc))
        raise typer.Exit(2) from exc

    url = witness_receiver.vendor_url(host, server.server_port)
    _plain(
        f"Witness receiver listening on {host}:{server.server_port} "
        f"(HMAC check {'on' if secret else 'OFF'})"
    )
    _plain(f"Give the vendor:  EPI_WITNESS_URL={url}")
    if secret:
        _plain("                  EPI_WITNESS_SECRET=<the same secret this receiver uses>")
    if host in ("", "0.0.0.0", "::"):
        _plain(
            "                  (replace <this-host> with your public https:// address "
            "behind a TLS reverse proxy)"
        )
    _plain(f"Witness log:      {out}")
    _plain(f"Check a file:     epi verify run.epi --policy strict --witness-log {out}")
    if not secret:
        _plain("WARNING: no secret - any well-formed report from anyone is kept.")
    _plain("Press Ctrl-C to stop.")
    witness_receiver.serve_forever(server)


class CheckError(Exception):
    """A failed audit step (message is shown to the reviewer)."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _fetch(url: str, timeout: int, accept: str, headers: dict[str, str] | None) -> str:
    """GET over HTTPS (stdlib). Raises CheckError on any failure."""
    import urllib.request

    from epi_core.useragent import user_agent

    req = urllib.request.Request(
        url, headers={"Accept": accept, "User-Agent": user_agent(), **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.read().decode("utf-8")
    except Exception as exc:
        raise CheckError(f"GET {url} failed: {exc}", getattr(exc, "code", None)) from exc


def _fetch_json(url: str, timeout: int, headers: dict[str, str] | None = None) -> dict:
    text = _fetch(url, timeout, "application/json", headers)
    try:
        return json.loads(text)
    except ValueError as exc:
        raise CheckError(f"GET {url} failed: the answer is not JSON") from exc


def _open_link(link: str, timeout: int, allow_http: bool) -> tuple[str, dict, dict[str, str]]:
    """What a vendor's link shows: (address of EPI Cloud, its content, the header that opens it).

    The secret after ``#k=`` goes to EPI Cloud only, never to the host named in the link.
    """
    from urllib.parse import parse_qs, quote, urlsplit

    parts = urlsplit(link.strip())
    name = parts.path.rstrip("/").rsplit("/", 1)[-1]
    secret = (parse_qs(parts.fragment).get("k") or [""])[0]
    if not name or not secret:
        raise CheckError("this is not the whole link. It ends with #k= and a long code; put it in quotes")
    cloud = (os.environ.get("EPI_CLOUD_URL") or "https://cloud.epilabs.org").rstrip("/")
    if not _https(cloud, allow_http):
        raise CheckError(f"EPI_CLOUD_URL is {cloud}: https:// is needed to send the code of a link")
    headers = {"X-EPI-Share-Token": secret}
    try:
        shown = _fetch_json(f"{cloud}/v1/trust/{quote(name, safe='')}", timeout, headers)
    except CheckError as exc:
        if exc.status in (401, 403, 404, 410):
            raise CheckError("this link has ended, or a part of it is missing. Ask for a new one") from exc
        raise
    return cloud, shown, headers


def _https(url: str, allow_http: bool) -> bool:
    return url.startswith("https://") or (allow_http and url.startswith("http://"))


def _chain_verify(envelopes: list[dict]) -> dict[str, dict]:
    """Recompute the hash chain. Returns per-day {count, head}. Raises CheckError."""
    import hashlib

    prev = "GENESIS"
    by_day: dict[str, dict] = {}
    for index, env in enumerate(envelopes):
        seq = env.get("seq")
        if seq != index + 1:
            raise CheckError(f"chain broken at line {index + 1}: seq is {seq}, want {index + 1}")
        if env.get("prev_hash") != prev:
            raise CheckError(f"chain broken at seq {seq}: prev_hash does not link")
        inner = hashlib.sha256(str(env.get("payload_raw", "")).encode()).hexdigest()
        stamp = str(env.get("received_at", ""))
        recomputed = hashlib.sha256(f"{prev}{inner}{stamp}".encode()).hexdigest()
        if recomputed != env.get("entry_hash"):
            raise CheckError(f"chain broken at seq {seq}: entry_hash mismatch (edited line?)")
        prev = str(env.get("entry_hash"))
        day = str(env.get("received_at", ""))[:10]
        slot = by_day.setdefault(day, {"count": 0, "head": ""})
        slot["count"] += 1
        slot["head"] = prev
    return by_day


def _canonical_checkpoint(inbox: str, day: str, count: int, head: str) -> bytes:
    return json.dumps(
        {"inbox": inbox, "day": day, "count": count, "head_hash": head},
        separators=(",", ":"),
    ).encode("utf-8")


def _verify_ed25519(pub_hex: str, message: bytes, sig_hex: str) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(
            bytes.fromhex(sig_hex), message
        )
        return True
    except (InvalidSignature, ValueError):
        return False


def _verify_anchor(anchor_pem: str, message: bytes, sig_der: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    try:
        key = load_pem_public_key(anchor_pem.encode("utf-8"))
        assert isinstance(key, ec.EllipticCurvePublicKey)
        key.verify(sig_der, message, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, AssertionError):
        return False


def _load_mirror(mirror: str, inbox_id: str, timeout: int) -> tuple[dict, dict]:
    """Load the public mirror: an https base URL or a local directory clone."""
    base = str(mirror).rstrip("/")
    local = Path(base)
    if local.is_dir():
        cp_path = local / "checkpoints" / f"{inbox_id}.json"
        key_path = local / "witness-key.json"
        if not cp_path.is_file():
            raise CheckError(f"mirror has no checkpoints for {inbox_id} ({cp_path})")
        try:
            cp_doc = json.loads(cp_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise CheckError(f"mirror checkpoints unreadable: {exc}") from exc
        keys: dict = {}
        if key_path.is_file():
            try:
                keys = json.loads(key_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise CheckError(f"mirror witness key unreadable: {exc}") from exc
        return cp_doc, keys
    return (
        _fetch_json(f"{base}/checkpoints/{inbox_id}.json", timeout),
        _fetch_json(f"{base}/witness-key.json", timeout),
    )


def _rotation_documented(
    live_keys: dict, mirror_keys: dict, live_pub: str, mirror_pub: str
) -> bool:
    """A key change is acceptable only if one side names the other as a previous key."""
    for doc, other in ((live_keys or {}, mirror_pub), (mirror_keys or {}, live_pub)):
        previous = doc.get("previous_witness_ed25519_pub_hexes") or []
        if isinstance(previous, list) and any(
            str(item).lower() == str(other).lower() for item in previous
        ):
            return True
    return False


def _compare_mirror(
    live_cps: list[dict], mirror_cps: list[dict], live_keys: dict, mirror_keys: dict
) -> list[str]:
    """Cross-check the mirror against the live witness. Days only on the live
    side are fine (the mirror lags by up to a day); anything else is history."""
    failures: list[str] = []
    live_by_day = {str(cp.get("day")): cp for cp in live_cps}
    for mirrored in mirror_cps:
        day = str(mirrored.get("day"))
        live = live_by_day.get(day)
        if live is None:
            failures.append(
                f"mirror day {day} is missing from the live witness (history rewritten)"
            )
            continue
        if (live.get("count"), live.get("head_hash")) != (
            mirrored.get("count"),
            mirrored.get("head_hash"),
        ):
            failures.append(f"mirror day {day} differs from the live witness (history rewritten)")
        elif str(live.get("signature")) != str(mirrored.get("signature")):
            failures.append(f"mirror day {day}: signature differs from the live witness")
    live_pub = str((live_keys or {}).get("witness_ed25519_pub_hex") or "")
    mirror_pub = str((mirror_keys or {}).get("witness_ed25519_pub_hex") or "")
    if live_pub and mirror_pub and live_pub.lower() != mirror_pub.lower():
        if not _rotation_documented(live_keys or {}, mirror_keys or {}, live_pub, mirror_pub):
            failures.append(
                "witness key changed without a key-rotation entry "
                f"(live {live_pub[:16]}…, mirror {mirror_pub[:16]}…)"
            )
    return failures


def _known_witness_keys() -> list[str]:
    """The witness keys this computer knows without asking the server: EPI_WITNESS_PUBKEY, then
    the ones that came with this package."""
    from epi_core.witness_keys import pinned_witness_pubkeys

    own = str(os.environ.get("EPI_WITNESS_PUBKEY") or "").strip().lower().removeprefix("0x")
    return [key for key in (own, *pinned_witness_pubkeys()) if key]


def _public_log_time(uuid: str, day: str, message: bytes, anchor_pem: str, timeout: int):
    """Since when the public log (Sigstore Rekor) has this signed total. Raises CheckError when
    its entry is about something else, or not signed by the witness."""
    import base64
    import hashlib
    from datetime import datetime, timezone
    from urllib.parse import quote

    url = f"https://rekor.sigstore.dev/api/v1/log/entries/{quote(uuid, safe='')}"
    # The log answers {number: entry}. The number may carry the log's own id in front.
    found = [
        entry
        for number, entry in _fetch_json(url, timeout).items()
        if isinstance(entry, dict) and str(number)[-64:] == uuid[-64:]
    ]
    if len(found) != 1:
        raise CheckError(f"checkpoint {day}: the public log does not know entry {uuid[:12]}")
    try:
        spec = json.loads(base64.b64decode(found[0]["body"]))["spec"]
        digest = spec["data"]["hash"]["value"]
        signature = base64.b64decode(spec["signature"]["content"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CheckError(f"checkpoint {day}: Rekor entry is not readable") from exc
    if digest != hashlib.sha256(message).hexdigest():
        raise CheckError(f"checkpoint {day}: Rekor entry hash does not match")
    if not _verify_anchor(anchor_pem, message, signature):
        raise CheckError(f"checkpoint {day}: Rekor anchor signature INVALID")
    since = found[0].get("integratedTime")
    return datetime.fromtimestamp(since, timezone.utc) if isinstance(since, int) else None


def _entries(count: int) -> str:
    return f"{count} entry" if count == 1 else f"{count} entries"


def _audit_log(
    inbox_id: str, cp_doc: dict, envelopes: list[dict], keys: dict, *, offline: bool, timeout: int
) -> list[str]:
    """Check one log and print what holds. Returns what is still open; raises CheckError for what
    is wrong."""
    from datetime import date, datetime, timedelta, timezone

    notes: list[str] = []
    if cp_doc.get("inbox", inbox_id) != inbox_id:
        raise CheckError("checkpoints are for a different inbox")
    cps = cp_doc.get("checkpoints", [])
    by_day = _chain_verify(envelopes)
    _plain(f"Chain: {_entries(len(envelopes))} recomputed, links intact.")

    known = _known_witness_keys()
    published = str(keys.get("witness_ed25519_pub_hex") or "").lower()
    if not known and not published:
        raise CheckError("witness public key is not published yet")
    if published and published not in known:
        notes.append(
            f"The server signs with the key {published[:16]}…, which this package does not know. "
            "Ask EPI Labs about it in another way, for example with the one in your contract."
        )
    in_log = 0
    for cp in cps:
        day = str(cp["day"])
        canonical = _canonical_checkpoint(inbox_id, day, cp["count"], cp["head_hash"])
        if not any(_verify_ed25519(key, canonical, cp["signature"]) for key in {published, *known} if key):
            raise CheckError(f"checkpoint {day}: Ed25519 signature INVALID")
        have = by_day.get(day) or {"count": 0, "head": ""}
        if (have["count"], have["head"]) != (cp["count"], cp["head_hash"]):
            raise CheckError(
                f"checkpoint {day}: chain has {_entries(have['count'])}, checkpoint says {cp['count']}"
                if have["count"] != cp["count"]
                else f"checkpoint {day}: the last entry of the day is another one"
            )
        text = f"Checkpoint {day}: signature valid, {_entries(cp['count'])}, head matches."
        uuid = str(cp.get("rekor_uuid") or "")
        if not uuid:
            notes.append(f"The total of {day} is signed, but not in the public log yet.")
        elif offline:
            text += f" Rekor entry {uuid[:12]}… not asked (offline)."
        else:
            since = _public_log_time(uuid, day, canonical, str(keys.get("anchor_p256_pem") or ""), timeout)
            in_log += 1
            text += " In the public log" + (f" since {since:%Y-%m-%d %H:%M} UTC." if since else ".")
            late = (since.date() - date.fromisoformat(day)).days if since else 0
            if late > 2:
                notes.append(f"The total of {day} came into the public log {late} days later.")
        _plain(text)

    # The day of the last line can still go on: online that is today, in files it is their last day.
    today = datetime.now(timezone.utc).date()
    if offline and by_day:
        today = date.fromisoformat(max(by_day))
    for day in sorted(set(by_day) - {str(cp["day"]) for cp in cps}):
        lines = _entries(by_day[day]["count"])
        if day < str(today - timedelta(days=1)):
            raise CheckError(f"{day} has {lines} and no signed total")
        notes.append(f"{day} has {lines} and no signed total yet: a day is signed when it is over, at 00:05 UTC.")

    if cps and in_log == len(cps):
        _plain(f"Every signed total ({in_log}) is in the public log.")
    return notes


@app.command(name="check")
def check(
    link: str | None = typer.Option(
        None,
        "--link",
        help='The link a vendor sent you, in quotes: "https://epilabs.org/t/acme#k=...". Checks every log it covers.',
    ),
    inbox_url: str | None = typer.Option(
        None,
        "--inbox-url",
        help="Instead of --link: one log by its address, e.g. https://cloud.epilabs.org/w/inb_abc, with --chain.",
    ),
    export: Path | None = typer.Option(
        None, "--export", help="Local export.jsonl to cross-check with the chain."
    ),
    chain: Path | None = typer.Option(None, "--chain", help="Local chain.jsonl (default: fetched)."),
    checkpoints: Path | None = typer.Option(
        None, "--checkpoints", help="Local checkpoints JSON (offline mode)."
    ),
    offline: bool = typer.Option(False, "--offline", help="Verify local files only; no network."),
    mirror: str | None = typer.Option(
        None,
        "--mirror",
        help=(
            "Public mirror base URL or local directory clone to cross-check against "
            "(checkpoints/<inbox>.json + witness-key.json)."
        ),
    ),
    allow_http: bool = typer.Option(
        False, "--allow-http", help="Allow http:// addresses (local trials only)."
    ),
    timeout: int = typer.Option(15, "--timeout", help="Per-request timeout in seconds."),
) -> None:
    """Audit EPI Labs itself: does the outside witness still show what it heard?

    Recomputes the chain of a hosted log, checks the signed total of each day, and asks the public
    log (Sigstore Rekor) for the same totals.

    With the link a vendor sent you: epi witness check --link "https://epilabs.org/t/acme#k=..."
    Without a network: --offline --chain FILE --checkpoints FILE (--export optional). "Download
    everything" in EPI Cloud gives a company these files.
    """
    files = [name for name, path in (("--export", export), ("--chain", chain), ("--checkpoints", checkpoints)) if path]
    alone = bool(offline and chain and checkpoints and not inbox_url and not link)
    if bool(link) == bool(inbox_url) and not alone:
        _plain('Give the link you were sent: epi witness check --link "https://epilabs.org/t/...#k=..."')
        _plain("(or one log by its address, with --inbox-url)")
        raise typer.Exit(2)
    if link and (files or offline):
        _plain(f"--link asks EPI Cloud. Use --inbox-url together with {files[0] if files else '--offline'}.")
        raise typer.Exit(2)
    if inbox_url and not _https(inbox_url, allow_http):
        _plain("Give an https:// inbox URL (or pass --allow-http for a local trial).")
        raise typer.Exit(2)

    notes: list[str] = []
    try:
        headers: dict[str, str] = {}
        if link:
            origin, shown, headers = _open_link(link, timeout, allow_http)
            logs = [(str(box["id"]), str(box.get("label") or "")) for box in shown.get("inboxes") or []]
            _plain(f"Vendor: {shown.get('vendor')}. The link covers {len(logs)} log(s) of the outside witness.")
            if not logs:
                raise CheckError("there is no log to check: this vendor does not use the outside witness")
        elif inbox_url:
            origin, _, inbox_id = inbox_url.rstrip("/").partition("/w/")
            logs = [(inbox_id, "")]
        else:
            # Files alone name their log themselves, and the signature of each total covers that name.
            origin, logs = "", [("", "")]
        keys = {} if offline else _fetch_json(f"{origin}/.well-known/epi-witness-key.json", timeout)

        for inbox_id, label in logs:
            from urllib.parse import quote

            base = f"{origin}/w/{quote(inbox_id, safe='')}"
            if label:
                _plain(f"Log: {label}")
            if checkpoints is not None:
                cp_doc = json.loads(checkpoints.read_text(encoding="utf-8"))
            elif offline:
                raise CheckError("offline mode needs --checkpoints FILE")
            else:
                cp_doc = _fetch_json(f"{base}/checkpoints", timeout)
            if alone:
                inbox_id = str(cp_doc.get("inbox") or "")
                _plain(f"Log: {inbox_id or 'no name'} (from the file).")
            if chain is not None:
                text = chain.read_text(encoding="utf-8")
            elif offline:
                raise CheckError("offline mode needs --chain FILE")
            else:
                try:
                    text = _fetch(f"{base}/chain.jsonl", timeout, "application/x-ndjson", headers)
                except CheckError as exc:
                    if exc.status in (401, 403) and not link:
                        raise CheckError(
                            "the lines of a log open only for the company and for those it sends a link. "
                            "Use --link with the link you were sent, or --chain with the file"
                        ) from exc
                    raise
            envelopes = [json.loads(line) for line in iter_jsonl_lines(text) if line.strip()]
            notes += _audit_log(inbox_id, cp_doc, envelopes, keys, offline=offline, timeout=timeout)

            if export is not None:
                raw_lines = list(iter_jsonl_lines(export.read_text(encoding="utf-8")))
                if raw_lines != [str(e.get("payload_raw")) for e in envelopes]:
                    raise CheckError("export.jsonl does not match the audited chain payloads")
                _plain(f"Export: {len(raw_lines)} lines match the chain byte for byte.")

            if mirror:
                mirror_doc, mirror_keys = _load_mirror(mirror, inbox_id, timeout)
                mirror_cps = mirror_doc.get("checkpoints", [])
                if not isinstance(mirror_cps, list):
                    raise CheckError("mirror checkpoints document is malformed")
                mismatches = _compare_mirror(cp_doc.get("checkpoints", []), mirror_cps, keys, mirror_keys)
                if mismatches:
                    raise CheckError("; ".join(mismatches))
                _plain(
                    f"Mirror: {len(mirror_cps)} checkpoint(s) match the live witness "
                    "(history not rewritten)."
                )
    except CheckError as exc:
        _plain(f"FAIL: {exc}")
        raise typer.Exit(1) from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _plain(f"FAIL: a file or an answer cannot be read ({type(exc).__name__}: {exc})")
        raise typer.Exit(1) from None

    for note in notes:
        _plain(f"NOTE: {note}")
    if notes:
        _plain("OK so far: hosted witness audited, nothing is wrong. The notes above say what is still open.")
    else:
        _plain("OK: hosted witness audited — signatures, chain and anchoring all check out.")


def _short(value: object, width: int = 8) -> str:
    text = str(value or "")
    return text[:width] if text else "?"


def _render_audit(log_path: Path, result: dict) -> None:
    _plain(f"Witness log: {log_path}")
    _plain(
        f"{result['reports']} seal report(s), {result['heartbeats']} heartbeat(s), "
        f"{len(result['chains'])} chain(s)."
    )
    for chain in result.get("chains") or []:
        ledger = _short(chain.get("ledger_id"))
        key = _short(chain.get("key_fingerprint"))
        span = f"#{chain['first_seq']}..#{chain['last_seq']}"
        shape = "contiguous" if chain.get("contiguous") else "has gaps"
        _plain(
            f"\nChain {ledger} (key {key}): {chain['count']} seal(s), "
            f"{span} — {shape}"
        )
        empty = True
        missing = chain.get("missing") or []
        if missing:
            empty = False
            shown = ", ".join(f"#{s}" for s in missing[:20])
            more = f" (+{len(missing) - 20} more)" if len(missing) > 20 else ""
            _plain(f"  MISSING {shown}{more}")
        for fork in chain.get("forks") or []:
            empty = False
            _plain(
                f"  FORK at #{fork['seq']}: "
                f"{max(2, len(fork.get('digests') or []) or 2)} different seals "
                "reported with the same number"
            )
        for broken in chain.get("chain_breaks") or []:
            empty = False
            _plain(
                f"  CHAIN BREAK at #{broken['seq']}: prev_content_digest does not "
                f"match #{broken['prev_seq']}"
            )
        gap = chain.get("tail_gap")
        if gap:
            empty = False
            _plain(
                f"  TAIL GAP: heartbeat says sealed through #{gap['heartbeat_last_seq']}, "
                f"log ends at #{gap['received_last_seq']} "
                f"({gap['missing_count']} not reported)"
            )
        for seq in chain.get("burned") or []:
            empty = False
            _plain(f"  BURNED #{seq} (vendor-declared, not verifiable)")
        if chain.get("burned"):
            _plain(
                f"  Burn rate: {len(chain['burned'])}/{chain.get('denominator') or 1} "
                f"({(chain.get('burn_rate') or 0) * 100:.1f}%) — a high or rising "
                "burn rate is something to ask the vendor about"
            )
        if chain.get("new_chain"):
            _plain(
                f"  WARNING NEW CHAIN: key {key} also has this chain starting at "
                f"#{chain['first_seq']} — ledger reset, restored state, or a second machine?"
            )
        for seq in chain.get("burn_conflicts") or []:
            _plain(
                f"  WARNING: heartbeat calls #{seq} burned, but a seal for it was received"
            )
        if chain.get("unverified_links"):
            _plain(
                f"  NOTE: {chain['unverified_links']} link(s) could not be checked "
                "(the number they link to was not received)"
            )
        if empty:
            _plain("  clean")

    unsequenced = int(result.get("unsequenced") or 0)
    if result.get("reports") and not result.get("heartbeats"):
        _plain(
            "\nTail-gap check not available on this receiver: no heartbeat reports "
            "in this log. The seal numbers above are still checked."
        )
    reuse = result.get("approval_reuse") or []
    for item in reuse:
        _plain(
            f"\nAPPROVAL REUSED: request {item.get('request_id')} was executed "
            f"{item.get('count')} times in this log"
        )
    if unsequenced:
        _plain(
            f"\nUnsequenced: {unsequenced} report(s) from before sequence numbers "
            "(or from a browser seal) — not an error."
        )

    problems = result.get("problems") or {}
    warnings = result.get("warnings") or {}
    if result.get("ok"):
        _plain("\nOK: every seal the vendor reported links up.")
    else:
        _plain(
            "\nProblems found: "
            f"{problems.get('missing', 0)} missing, {problems.get('forks', 0)} fork(s), "
            f"{problems.get('chain_breaks', 0)} chain break(s), "
            f"{problems.get('tail_gaps', 0)} tail gap(s), "
            f"{problems.get('approval_reuse', 0)} approval reuse."
        )
    if any(warnings.values()):
        _plain(
            f"Warnings: {warnings.get('burned', 0)} vendor-declared burn(s), "
            f"{warnings.get('new_chains', 0)} new chain(s), "
            f"{warnings.get('unverified_links', 0)} unchecked link(s)."
        )


@app.command(name="audit")
def audit(
    log: Path = typer.Argument(..., help="The witness log to audit (received.jsonl)."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Exit 1 for vendor-declared burns and new chains too (they are warnings by default).",
    ),
) -> None:
    """Find seals the vendor never reported: gaps, forks, broken links, tail gaps.

    Reads the customer's own log, groups by (key fingerprint, ledger id) and
    reports a missing number, two different seals with the same number, a link
    that does not point at the seal it claims, and a heartbeat that says more
    seals exist than were received. A vendor-declared burn is shown as its own
    finding, never as clean: withholding seal #57 and calling it burned must
    still be visible. Entries from before sequence numbers are "unsequenced",
    never errors.
    """
    import json as _json

    from epi_core.seal_ledger import analyze

    entries, error = _load_witness_entries(log, include_heartbeats=True)
    if error:
        _plain(error)
        raise typer.Exit(2)
    result = analyze(entries)
    result["heartbeat_check"] = (
        "present"
        if result.get("heartbeats")
        else ("not_available" if result.get("reports") else "no_seals")
    )

    if as_json:
        payload = {"log": str(log), **result}
        console.print_json(_json.dumps(payload))
        raise typer.Exit(_audit_exit_code(result, strict))

    _render_audit(log, result)
    raise typer.Exit(_audit_exit_code(result, strict))


def _audit_exit_code(result: dict, strict: bool) -> int:
    if not result.get("ok"):
        return 1
    warnings = result.get("warnings") or {}
    if strict and any(warnings.values()):
        return 1
    return 0


def _resolve_witness_targets(
    url: str | None, secret: str | None
) -> tuple[list[str], str | None]:
    """Explicit --url/--secret > env > the settings saved by `epi cloud login`."""
    from epi_core.webhook import split_witness_urls

    explicit_secret = secret if secret is not None else _secret()
    if url:
        return split_witness_urls(url), explicit_secret
    env_url = os.environ.get("EPI_WITNESS_URL")
    if env_url:
        return split_witness_urls(env_url), explicit_secret
    try:
        from epi_cli.cloud import saved_customer

        preset = saved_customer() or {}
        urls = split_witness_urls(preset.get("witness_url"))
        if urls:
            return urls, (secret if secret is not None else preset.get("witness_secret"))
    except Exception:
        pass
    return [], None


def _key_name_for_fingerprint(km, fingerprint: str) -> str | None:
    from epi_core.keys import key_fingerprint

    for item in km.list_keys():
        if not item.get("has_private"):
            continue
        try:
            public_hex = km.load_public_key(item["name"]).hex()
        except Exception:
            continue
        if key_fingerprint(public_hex, grouped=False) == fingerprint:
            return str(item["name"])
    return None


@app.command(name="heartbeat")
def heartbeat(
    key: str = typer.Option(
        "default", "--key", help="Signing key whose seal chain to report."
    ),
    all_ledgers: bool = typer.Option(
        False, "--all", help="Report every ledger whose private key is on this machine."
    ),
    url: str | None = typer.Option(
        None, "--url", envvar="EPI_WITNESS_URL", help="Customer witness URL."
    ),
    secret: str | None = typer.Option(
        None, "--secret", envvar="EPI_WITNESS_SECRET", help="Shared HMAC secret."
    ),
    timeout: int = typer.Option(10, "--timeout", help="Per-request timeout in seconds."),
) -> None:
    """Send a signed "I have sealed up to #N" report through the witness outbox.

    Run it hourly from cron so a vendor cannot withhold the last few seals
    without the customer seeing a tail gap:

      EPI_WITNESS_URL=https://witness.customer.example/ \\
      EPI_WITNESS_SECRET=... epi witness heartbeat --key default
    """
    from epi_core import seal_ledger
    from epi_core.keys import KeyManager, key_fingerprint
    from epi_core.webhook import describe_witness_failure, report_heartbeat

    km = KeyManager()
    targets: list[tuple[str, dict]] = []
    if all_ledgers:
        for state in seal_ledger.all_states():
            name = _key_name_for_fingerprint(km, str(state.get("key_fingerprint") or ""))
            if name:
                targets.append((name, state))
        if not targets:
            _plain("No seal ledgers with a local private key — nothing to report.")
            return
    else:
        if not km.has_key(key):
            _plain(f"No key named {key!r}. Generate one with: epi keys generate --name {key}")
            raise typer.Exit(2)
        fingerprint = key_fingerprint(km.load_public_key(key).hex(), grouped=False)
        states = [
            st
            for st in seal_ledger.all_states()
            if str(st.get("key_fingerprint") or "") == fingerprint
            and int(st.get("last_committed_seq") or 0)
        ]
        if not states:
            _plain("No sealed runs recorded for this key yet - nothing to report.")
            return
        for st in states:
            targets.append((key, st))

    urls, effective_secret = _resolve_witness_targets(url, secret)
    if not urls:
        _plain(
            "No witness URL configured. Set EPI_WITNESS_URL, pass --url, or run: "
            "epi cloud login"
        )
        raise typer.Exit(2)

    failed = False
    from epi_core.audience import urls_for_audience

    for key_name, state in targets:
        audience_urls = (
            urls
            if (url and str(url).strip())
            else urls_for_audience(str(state.get("audience") or ""), urls)
        )
        if not audience_urls:
            _plain(
                f"{key_name}: no witness URL for audience {state.get('audience') or 'unknown'}; skipped"
            )
            continue
        fields = seal_ledger.heartbeat_fields(state)
        try:
            signer = km.load_private_key(key_name)
            public_hex = km.load_public_key(key_name).hex()
        except Exception as exc:  # noqa: BLE001
            _plain(f"{key_name}: cannot load the signing key ({exc})")
            failed = True
            continue
        entry = report_heartbeat(
            urls=audience_urls,
            ledger_id=fields["ledger_id"],
            audience=state.get("audience"),
            key_fingerprint=fields["key_fingerprint"],
            last_seq=fields["last_seq"],
            last_content_digest=fields.get("last_content_digest"),
            burned_seqs=fields.get("burned_seqs"),
            public_key=public_hex,
            key_name=key_name,
            signer=signer,
            secret=effective_secret,
            timeout_seconds=timeout,
        )
        outcome = (entry or {}).get("_outcome") or {}
        if outcome.get("delivered") and not outcome.get("failed"):
            _plain(
                f"Heartbeat delivered: chain {_short(fields['ledger_id'])} "
                f"sealed through #{fields['last_seq']} ({key_name})."
            )
            continue
        failed = True
        error = next(iter((outcome.get("failed") or {}).values()), None) or outcome.get("error")
        if error:
            info = describe_witness_failure(error, kind="epi.heartbeat")
            _plain(f"{key_name}: not delivered — {info['reason']}. {info['fix']}")
        else:
            _plain(
                f"{key_name}: heartbeat queued; run `epi witness flush` when the "
                "receiver is reachable."
            )
    if failed:
        raise typer.Exit(1)
