"""
EPI CLI Verify - Verify .epi file integrity and authenticity.

Performs comprehensive verification including:
- Structural validation (ZIP format, mimetype, manifest schema)
- Integrity checks (file hashes match manifest)
- Authenticity checks (Ed25519 signature verification)
"""

import os
import json
import sys
import warnings
from datetime import UTC
from pathlib import Path
from typing import Annotated

import cbor2
import typer
from rich.console import Console
from rich.panel import Panel

from epi_cli.view import _resolve_epi_file
from epi_core._version import JCS_INTRODUCED_VERSION, get_version
from epi_core.aiuc1_mapping import aiuc1_summary, map_verification_to_aiuc1
from epi_core.container import EPIContainer
from epi_core.jsonl import iter_jsonl_lines
from epi_core.operation_identity import (
    audit_event_sequence,
    compatibility_completeness_ok,
)
from epi_core.review import verify_review_trust
from epi_core.trust import (
    TrustRegistry,
    VerificationPolicy,
    apply_policy,
    create_verification_report,
    sealed_payload_gate,
    verify_embedded_manifest_signature,
)

console = Console()


_TIMESTAMP_TAMPER_STATUSES = ("imprint_mismatch", "bad_signature", "cert_invalid")


def _tsa_trust_roots(tsa_root_paths: list[Path] | None = None) -> list:
    """Build the TSA trust list once: pinned + --tsa-root + env roots.

    Shared by the seal path (_build_timestamps_block) and both checkpoint
    verifiers so a custom TSA trusted via --tsa-root is trusted everywhere.
    Never raises; every load failure yields fewer roots, not a crash.
    """
    from epi_core.tsa_verify import (
        load_pem_roots,
        load_pinned_tsa_roots,
        load_user_tsa_roots,
    )

    try:
        pinned = load_pinned_tsa_roots()
    except Exception:
        pinned = []
    try:
        extra_pems = load_pem_roots([str(p) for p in (tsa_root_paths or [])])
    except Exception:
        extra_pems = []
    try:
        env_pems = load_user_tsa_roots()
    except Exception:
        env_pems = []
    trust_roots: list = list(pinned)
    for cert in list(extra_pems) + list(env_pems):
        try:
            trust_roots.append((cert.subject.rfc4514_string(), cert))
        except Exception:
            continue
    return trust_roots


def _build_timestamps_block(
    epi_file: Path,
    manifest,
    cp_records: list[dict],
    tsa_root_paths: list[Path] | None = None,
) -> dict:
    """Validate seal-time and checkpoint RFC 3161 tokens (offline).

    Returns report["timestamps"]: {seal, checkpoints, earliest_verified,
    statement, clock_warning}. Never raises; every failure mode becomes data.
    """
    from epi_core.notarize import (
        IMPRINT_SCHEME,
        _parse_tsr_gen_time,
        compute_seal_imprint,
        normalize_imprint_time,
    )
    from epi_core.tsa_verify import validate_tsr

    trust_roots = _tsa_trust_roots(tsa_root_paths)

    block: dict = {
        "seal": [],
        "checkpoints": [],
        "earliest_verified": None,
        "key_binding": "none",
        "statement": "no timestamps collected",
        "clock_warning": None,
    }

    try:
        notar = EPIContainer.read_member_json(
            epi_file, "artifacts/notarization/notarization.json"
        )
    except Exception:
        notar = None
    if isinstance(notar, dict):
        scheme = notar.get("imprint_scheme")
        entries = list(notar.get("tsa_tokens") or [])
        if not entries and notar.get("tsa_token_available"):
            entries = [
                {
                    "url": ((notar.get("notarized_at") or {}).get("url") or ""),
                    "member": "artifacts/notarization/tsa_reply.tsr",
                }
            ]
        new_scheme = scheme == IMPRINT_SCHEME and notar.get("imprinted_digest")
        from epi_core.keys import key_fingerprint

        imprinted_key = notar.get("imprinted_public_key")
        manifest_key = getattr(manifest, "public_key", None)
        imprinted_key_fp = (
            key_fingerprint(str(imprinted_key), grouped=False) if imprinted_key else None
        )
        # "Key-bound" means the timestamp was taken over an imprint that named
        # a sealing key. Old seals (imprinted_public_key null) are contents-only.
        key_bound = bool(imprinted_key)
        expected: bytes | None = None
        recomputed: str | None = None
        if new_scheme:
            try:
                recomputed = compute_seal_imprint(
                    str(manifest.workflow_id),
                    normalize_imprint_time(manifest.created_at),
                    notar.get("imprinted_public_key"),
                    dict(manifest.file_manifest or {}),
                )
                expected = bytes.fromhex(str(notar["imprinted_digest"]))
            except Exception:
                expected = None
        for entry in entries:
            url = (entry.get("url") if isinstance(entry, dict) else "") or ""
            member = (
                (entry.get("member") if isinstance(entry, dict) else "")
                or "artifacts/notarization/tsa_reply.tsr"
            )
            if not new_scheme:
                try:
                    present = EPIContainer.read_member_bytes(epi_file, member)
                except Exception:
                    present = None
                block["seal"].append(
                    {
                        "url": url,
                        "status": "legacy" if present else "absent",
                        "gen_time": _parse_tsr_gen_time(present),
                        "tsa_subject": None,
                        "tsa_root": None,
                        "imprint_scheme": None,
                        "key_bound": False,
                        "imprinted_key_fingerprint": None,
                        "detail": (
                            "legacy token: imprint not recomputable "
                            "(sealed before 4.6); presence only"
                        ),
                    }
                )
                continue
            if expected is None:
                block["seal"].append(
                    {
                        "url": url,
                        "status": "malformed",
                        "gen_time": None,
                        "tsa_subject": None,
                        "tsa_root": None,
                        "imprint_scheme": IMPRINT_SCHEME,
                        "key_bound": key_bound,
                        "imprinted_key_fingerprint": imprinted_key_fp,
                        "detail": "seal imprint cannot be recomputed from this manifest",
                    }
                )
                continue
            try:
                token = EPIContainer.read_member_bytes(epi_file, member)
            except Exception:
                token = None
            if not token:
                block["seal"].append(
                    {
                        "url": url,
                        "status": "absent",
                        "gen_time": None,
                        "tsa_subject": None,
                        "tsa_root": None,
                        "imprint_scheme": IMPRINT_SCHEME,
                        "key_bound": key_bound,
                        "imprinted_key_fingerprint": imprinted_key_fp,
                        "detail": "notarization record lists a token that is not in the file",
                    }
                )
                continue
            try:
                validation = validate_tsr(token, expected, trust_roots=trust_roots)
            except Exception as exc:
                block["seal"].append(
                    {
                        "url": url,
                        "status": "malformed",
                        "gen_time": None,
                        "tsa_subject": None,
                        "tsa_root": None,
                        "imprint_scheme": IMPRINT_SCHEME,
                        "key_bound": key_bound,
                        "imprinted_key_fingerprint": imprinted_key_fp,
                        "detail": f"timestamp validation crashed ({exc})",
                    }
                )
                continue
            status = validation.status
            detail = validation.detail
            entry_key_bound = key_bound
            # The imprint was recomputed with the key RECORDED at seal time,
            # so a swapped signing key would still reproduce it. Bind the
            # timestamp to the key this file actually carries.
            key_changed = False
            if imprinted_key:
                if not manifest_key:
                    key_changed = True
                    detail = (
                        "the timestamp binds signing key "
                        f"{imprinted_key_fp} but this file carries no signing key"
                    )
                elif (
                    str(imprinted_key).strip().lower()
                    != str(manifest_key).strip().lower()
                ):
                    key_changed = True
                    detail = (
                        "signing key changed after the timestamp was taken: "
                        f"the timestamp binds key {imprinted_key_fp}, the file "
                        "is signed by key "
                        f"{key_fingerprint(str(manifest_key), grouped=False)}"
                    )
            if key_changed and status not in ("absent", "malformed"):
                status = "imprint_mismatch"
                entry_key_bound = False
            elif recomputed != notar.get("imprinted_digest") and status == "valid":
                # Payload drifted after stamping and was re-signed with the
                # key: the old token no longer covers these bytes.
                status = "imprint_mismatch"
                detail = (
                    "sealed bytes no longer match the timestamped imprint "
                    "(modified and re-signed after sealing)"
                )
            block["seal"].append(
                {
                    "url": url,
                    "status": status,
                    "gen_time": validation.gen_time,
                    "tsa_subject": validation.tsa_subject,
                    "tsa_root": validation.tsa_root,
                    "imprint_scheme": IMPRINT_SCHEME,
                    "key_bound": entry_key_bound,
                    "imprinted_key_fingerprint": imprinted_key_fp,
                    "detail": detail,
                }
            )

    for rec in cp_records or []:
        try:
            idx = int((rec or {}).get("index", 0))
        except Exception:
            idx = 0
        try:
            count = int((rec or {}).get("event_count", 0))
        except Exception:
            count = 0
        if not (rec or {}).get("tsa_available"):
            block["checkpoints"].append(
                {"index": idx, "event_count": count, "status": "absent", "gen_time": None}
            )
            continue
        validation = (rec or {}).get("tsa_validation") or {}
        block["checkpoints"].append(
            {
                "index": idx,
                "event_count": count,
                "status": validation.get("status") or "absent",
                "gen_time": validation.get("gen_time"),
            }
        )

    valid_seal = [e for e in block["seal"] if e["status"] == "valid"]
    valid_cp = sorted(
        (c for c in block["checkpoints"] if c["status"] == "valid"),
        key=lambda c: (c["index"], c["event_count"]),
    )
    keyed_seal = [e for e in valid_seal if e.get("key_bound")]
    block["key_binding"] = (
        "key-bound" if keyed_seal else ("contents-only" if valid_seal else "none")
    )
    earliest: str | None = None
    for entry in valid_seal + valid_cp:
        gen = entry.get("gen_time")
        if gen and (earliest is None or gen < earliest):
            earliest = gen
    block["earliest_verified"] = earliest

    clauses: list[str] = []
    if valid_cp:
        last = valid_cp[-1]
        if last.get("gen_time"):
            clauses.append(
                f"steps 1-{last['event_count']} existed no later than "
                f"{last['gen_time']} (checkpoint {last['index']})"
            )
    if valid_seal:
        seal_times = [e["gen_time"] for e in valid_seal if e.get("gen_time")]
        if seal_times:
            earliest_seal = min(seal_times)
            if keyed_seal:
                clauses.append(
                    "sealed by key "
                    f"{keyed_seal[0].get('imprinted_key_fingerprint')} "
                    f"no later than {earliest_seal}"
                )
            else:
                clauses.append(
                    f"the sealed contents existed no later than {earliest_seal} "
                    "(contents-only timestamp; signing key not bound)"
                )
    if any(e["status"] == "legacy" for e in block["seal"]):
        clauses.append("legacy seal token present (imprint not recomputable); presence only")
    if any(e["status"] in _TIMESTAMP_TAMPER_STATUSES for e in block["seal"]):
        clauses.append("a seal-time token is INVALID (see detail)")
    block["statement"] = (
        "; ".join(clauses) + "." if clauses else "no verified timestamps."
    )

    # Sanity check: a creation time later than the TSA's attested time is
    # impossible for honest data — the sealer's clock and the TSA disagree.
    try:
        if earliest and manifest.created_at is not None:
            from datetime import datetime, timezone

            created = manifest.created_at
            if isinstance(created, str):
                created = datetime.fromisoformat(created)
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            earliest_dt = datetime.fromisoformat(str(earliest).replace("Z", "+00:00"))
            if (created - earliest_dt).total_seconds() > 600:
                block["clock_warning"] = (
                    f"sealer clock ({created.strftime('%Y-%m-%dT%H:%M:%SZ')}) is more "
                    f"than 10 minutes after the earliest verified timestamp "
                    f"({earliest}); the sealer's clock and the TSA disagree"
                )
    except Exception:
        pass
    return block


# Neutral colours: missing evidence is information for the reader, not a failed check.
_AIUC1_COLORS = {"FOUND": "green", "PARTIAL": "yellow", "NOT_FOUND": "dim"}
_AIUC1_WORDS = {
    "FOUND": "evidence found",
    "PARTIAL": "some evidence found",
    "NOT_FOUND": "no evidence found",
}


def _pinned_scitt_service_key(service_url: str | None, *, offline: bool = False) -> bytes | None:
    """The locally pinned SCITT service key for ``service_url``, or None.

    Pure local lookup — verify never fetches a key from a URL found in the
    file being verified (anyone can run a "transparency service" and sign
    receipts with their own key), and never contacts the service at all.
    ``offline`` is accepted for call-site compatibility and ignored: there
    is no network path left to gate. ``"local"`` keeps its existing
    behaviour (the issuing machine's own local service key, if present).
    Keys previously cached under ~/.epi/scitt_service_keys/ from fetched
    URLs are deliberately ignored — they were never pinned.
    """
    if not service_url:
        return None

    if service_url.lower() == "local":
        from epi_core.local_scitt import _service_public_key_path, service_public_key

        # Only the machine that issued a local receipt has its key. Never
        # create one here as a side effect of verifying.
        if not _service_public_key_path().exists():
            return None
        return service_public_key()

    from epi_core.scitt_trust import pinned_scitt_service_key

    return pinned_scitt_service_key(service_url)


def _is_cbor_spec(sv: str | None) -> bool:
    from epi_core.serialize import canonical_format_for

    return canonical_format_for(sv) == "cbor"


def _is_legacy_spec(sv: str | None) -> bool:
    from epi_core.serialize import canonical_format_for

    return canonical_format_for(sv) == "legacy"


def _warn_legacy_canonicalizer_dispatch(spec_version: str | None) -> None:
    """Emit at dispatch, not inside the chain loop — short artifacts still announce."""
    if not spec_version or _is_cbor_spec(spec_version) or not _is_legacy_spec(spec_version):
        return
    warnings.warn(
        f"Verified via legacy canonicalization (spec_version={spec_version} <{JCS_INTRODUCED_VERSION})",
        UserWarning,
        stacklevel=3,
    )


def _verify_step_chain(steps: list[dict], spec_version: str | None = None) -> tuple[bool, list[str]]:
    """
    Verify the prev_hash cryptographic chain in a list of steps.

    Dispatch by manifest spec_version via serialize.canonical_format_for —
    the same function the sign path uses. No trial, one path per artifact.
    Emits a visible warning when legacy path is used, even if the chain loop does not run.

    Genesis contract (strict): index 0 must carry None or "CHAIN_START" —
    there is no previous step to link to. A genesis marker at index > 0
    means the chain was restarted (possible truncation) and is reported as
    a break. Steps without any hash are skipped ONLY for pre-chain
    artifacts where no step carries a verifiable link at all.
    """
    from epi_core.serialize import canonical_format_for

    fmt = canonical_format_for(spec_version)
    _warn_legacy_canonicalizer_dispatch(spec_version)

    if not steps:
        return True, []

    if len(steps) == 1:
        # A single step has no link to check. Read the raw dict (no model
        # parse: minimal producers like the browser pack script omit fields
        # such as kind) and enforce only the genesis contract.
        first = steps[0] if isinstance(steps[0], dict) else {}
        if first.get("prev_hash") not in (None, "CHAIN_START"):
            return False, ["step 0: invalid genesis marker (expected CHAIN_START)"]
        return True, []

    try:
        from epi_core.schemas import StepModel
        from epi_core.serialize import hash_normalized_dict, model_dict_for_hash

        chain_breaks: list[str] = []
        step_models = [StepModel(**s) for s in steps]

        if step_models[0].prev_hash not in (None, "CHAIN_START"):
            chain_breaks.append("step 0: invalid genesis marker (expected CHAIN_START)")

        markers_present = any(m.prev_hash == "CHAIN_START" for m in step_models)
        hashes_present = any(m.prev_hash not in (None, "CHAIN_START") for m in step_models)
        if not markers_present and not hashes_present:
            # Pre-chain artifact: no step carries any link at all. Nothing
            # to check — pass loudly rather than silently.
            warnings.warn(
                "steps carry no prev_hash links (pre-chain artifact); chain check passes vacuously",
                UserWarning,
                stacklevel=3,
            )
            return len(chain_breaks) == 0, chain_breaks

        for i in range(1, len(step_models)):
            claimed_prev = step_models[i].prev_hash
            if claimed_prev in (None, "CHAIN_START"):
                chain_breaks.append(
                    f"step {i}: chain restarted with genesis marker (possible truncation)"
                )
                continue
            expected = hash_normalized_dict(model_dict_for_hash(step_models[i - 1]), fmt)
            if claimed_prev != expected:
                chain_breaks.append(f"step {i}: prev_hash mismatch")
        return len(chain_breaks) == 0, chain_breaks
    except (ValueError, TypeError) as exc:
        # Malformed steps must fail loudly — a silent True here would let a
        # corrupted steps.jsonl verify clean. (Old CBOR-hash mismatches surface
        # as normal "prev_hash mismatch" breaks above, not as exceptions.)
        return False, [f"chain verification error: malformed step ({exc})"]
    except Exception as exc:  # noqa: BLE001
        # Unexpected error: do not silently pass — report it as a chain break
        # so operators are aware something went wrong during chain validation.
        return False, [f"chain verification error: {exc}"]


def _chain_links_present(steps: list[dict]) -> bool:
    """True when the steps carry at least one prev_hash link.

    A file with no links at all is a *pre-chain* artifact: the chain check
    passes vacuously, so nothing in it proves the recorded order. Fewer than
    two steps cannot be reordered, so there is nothing to prove either way.
    """
    if len(steps) < 2:
        return True
    for s in steps:
        if not isinstance(s, dict):
            continue
        prev = s.get("prev_hash")
        if prev not in (None, "CHAIN_START"):
            return True
    return False


def _human_answered_approval_ids(
    human_report: dict | None,
) -> tuple[set[str], bool]:
    """What a human-signed approval has already answered, from the audit report.

    Returns ``(approval_ids, case_level)``. A per-request approval answers the
    request it names. A case-level approval counts for every request — that is
    already what ``--require-human-approval`` means by "or a case-level
    approval", and strict completeness must not contradict it.
    """
    if not isinstance(human_report, dict):
        return set(), False
    answered = {
        str(req["approval_id"])
        for req in human_report.get("requests") or []
        if req.get("approval_id") and req.get("status") in ("approved", "denied")
    }
    case_level = any(
        item.get("case_level") and item.get("classification") == "human_signed"
        for item in human_report.get("approvals") or []
    )
    return answered, case_level


def _audit_step_sequence_completeness(
    steps: list[dict],
    answered_approval_ids: set[str] | None = None,
    case_level_answered: bool = False,
) -> tuple[bool, list[str]]:
    """AUD-CO-01 compatibility adapter over ``audit_event_sequence``.

    Returns ``(ok, human_gaps)`` unchanged for callers that predate the
    ``facts.event_audit`` contract. Pairing is decided by operation identity,
    never by event order - see ``epi_core.operation_identity``.
    """
    audit = audit_event_sequence(
        steps,
        answered_approval_ids=answered_approval_ids,
        case_level_answered=case_level_answered,
    )
    return compatibility_completeness_ok(audit), list(audit.get("gaps") or [])


def _print_share_hint() -> None:
    """One neutral pointer after a verification (the reader may be a third party).

    No vendor-side steps here (sharing, team workspace): whoever runs
    `epi verify` is often the customer or an auditor, not the sender.
    """
    console.print("")
    console.print(
        "[dim]Anyone can re-check this file in a browser, no install: "
        "[cyan]https://epilabs.org/verify[/cyan][/dim]"
    )


def _print_qr_code(url: str) -> None:
    """Print a QR code in the terminal. Falls back to URL box if qrcode not installed."""
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make()
        # Print compact ASCII QR
        for row in qr.modules:
            line = ""
            for cell in row:
                line += "██" if cell else "  "
            console.print(f"[bold]{line}[/bold]")
    except Exception:
        # Fallback: draw a nice box with the URL
        console.print("┌" + "─" * 50 + "┐")
        console.print("│" + " " * 50 + "│")
        console.print("│" + url.center(50) + "│")
        console.print("│" + " " * 50 + "│")
        console.print("└" + "─" * 50 + "┘")


def _clean_witness_pubkey(value) -> str | None:
    """Normalise a witness pubkey hex string; None when absent."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in ("null", "none"):
        return None
    if text.lower().startswith("0x"):
        text = text[2:]
    text = text.strip()
    return text or None


def _canonical_witness_receipt_bytes(receipt: dict) -> bytes:
    """Canonical bytes the witness signs (M6 evidence pack contract).

    canonical = JSON.stringify({artifact_sha256, inbox_id, line_sha256,
    received_at, seq}) with EXACTLY this key order, compact separators,
    UTF-8 bytes. Raises KeyError when a field is missing.
    """
    ordered = {
        "artifact_sha256": receipt["artifact_sha256"],
        "inbox_id": receipt["inbox_id"],
        "line_sha256": receipt["line_sha256"],
        "received_at": receipt["received_at"],
        "seq": receipt["seq"],
    }
    return json.dumps(ordered, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _verify_witness_receipt(
    payload_raw, receipt, pubkey, file_sha256: str
) -> tuple[bool, str]:
    """Verify one signed witness receipt. Returns (ok, failure_reason)."""
    import hashlib as _hashlib

    from cryptography.exceptions import InvalidSignature

    if not isinstance(payload_raw, str):
        return False, "receipt check failed: payload_raw is not a string"
    if not isinstance(receipt, dict):
        return False, "receipt check failed: receipt is not an object"
    for _field in ("artifact_sha256", "inbox_id", "line_sha256", "received_at", "seq", "signature"):
        if receipt.get(_field) is None and _field not in receipt:
            return False, f"receipt check failed: receipt missing field '{_field}'"
        if _field != "seq" and receipt.get(_field) is None:
            return False, f"receipt check failed: receipt missing field '{_field}'"
    if receipt.get("seq") is None:
        return False, "receipt check failed: receipt missing field 'seq'"
    try:
        want_line = _hashlib.sha256(payload_raw.encode("utf-8")).hexdigest()
    except Exception as exc:
        return False, f"receipt check failed: cannot hash payload_raw ({exc})"
    if str(receipt.get("line_sha256") or "") != want_line:
        return False, (
            "receipt check failed: line_sha256 mismatch "
            f"(sha256(payload_raw)={want_line} != receipt.line_sha256={receipt.get('line_sha256')})"
        )
    try:
        canonical = _canonical_witness_receipt_bytes(receipt)
    except KeyError as exc:
        return False, f"receipt check failed: receipt missing field {exc}"
    except Exception as exc:
        return False, f"receipt check failed: cannot build canonical receipt ({exc})"
    try:
        sig_hex = str(receipt.get("signature") or "").strip().removeprefix("0x")
        pubkey.verify(bytes.fromhex(sig_hex), canonical)
    except InvalidSignature:
        return False, "receipt check failed: signature invalid (Ed25519 verification failed)"
    except Exception as exc:
        return False, f"receipt check failed: signature malformed ({exc})"
    if str(receipt.get("artifact_sha256") or "") != str(file_sha256 or ""):
        return False, (
            "receipt check failed: artifact_sha256 mismatch "
            f"(receipt.artifact_sha256={receipt.get('artifact_sha256')} != "
            f"sha256(file bytes)={file_sha256})"
        )
    return True, ""


def _members_match_manifest(epi_file: Path) -> bool:
    """True when the file's members still match the signed manifest.

    A genuine re-package after the seal (``epi scitt register`` adds a
    transparency receipt and re-signs the outer file) leaves every member
    untouched: only the envelope changes. Edited evidence does not — the
    members stop matching the manifest they were signed with.

    The distinction matters because "re-packaged" reads as harmless. Calling a
    tampered file "WITNESSED, re-packaged" would hand the forger the vendor's
    own reassurance.
    """
    try:
        from epi_core.container import EPIContainer

        ok, _mismatches = EPIContainer.verify_integrity(epi_file)
        return bool(ok)
    except Exception:
        # Fail closed: an unreadable file is not a re-package.
        return False


def _fail_closed(report: dict, reason: str) -> None:
    """Force FAIL when a downgrade step itself errors. Never leave a PASS standing."""
    dec = report.get("decision") if isinstance(report, dict) else None
    if not isinstance(dec, dict):
        dec = {}
        report["decision"] = dec
    dec["status"] = "FAIL"
    dec["reason"] = f"Internal verification error ({reason}); result not trusted."

def _sealed_tsa_time(epi_path: Path, manifest) -> str | None:
    """Earliest validated RFC 3161 gen_time for this artifact, or None."""
    try:
        block = _build_timestamps_block(Path(epi_path), manifest, [])
    except Exception:
        return None
    times = [
        str(entry.get("gen_time"))
        for entry in block.get("seal") or []
        if entry.get("status") == "valid" and entry.get("gen_time")
    ]
    return min(times) if times else None


def _check_release_report(
    epi_file: Path,
    manifest,
    *,
    release: Path | None,
    release_dir: Path | None,
    min_approvals: int | None,
    witness_log: Path | None,
) -> dict:
    """Compare a decision with its release. Never raises."""
    from epi_core.release import check_decision_release, resolve_release

    entries: list[dict] = []
    if witness_log:
        try:
            from epi_cli.witness import _load_witness_entries

            entries, _error = _load_witness_entries(
                Path(witness_log), include_heartbeats=True
            )
        except Exception:
            entries = []

    release_tsa = None
    try:
        resolved = resolve_release(
            getattr(manifest, "release_ref", None),
            release_path=release,
            release_dir=release_dir,
            decision_path=epi_file,
        )
        if resolved.get("status") == "found":
            release_tsa = _sealed_tsa_time(resolved["path"], resolved["manifest"])
    except Exception:
        pass

    return check_decision_release(
        decision_manifest=manifest,
        release_path=release,
        release_dir=release_dir,
        decision_path=epi_file,
        min_approvals=min_approvals,
        witness_entries=entries,
        decision_tsa_time=_sealed_tsa_time(epi_file, manifest),
        release_tsa_time=release_tsa,
    )


_RELEASE_FAIL_STATUSES = {
    "drift",
    "undeclared",
    "unapproved",
    "ambiguous",
    "dirty",
    "verification_failed",
}
_RELEASE_NEUTRAL_STATUSES = {"not_declared", "not_found"}
_RELEASE_WARN_STATUSES = {
    "not_observed",
    "approved_after_use",
    "release_after_decision",
}


def _format_release_lines(info: dict) -> list[str]:
    if not info or info.get("status") == "not_declared":
        return [
            "  [dim]- Release:      not declared (this decision has no release_ref)[/dim]"
        ]
    status = str(info.get("status") or "")
    approvals = info.get("approvals") or {}
    label = f"{info.get('name') or info.get('release_id') or 'release'} {info.get('version') or ''}".strip()
    text = {
        "match": "MATCHES",
        "drift": "DRIFT",
        "undeclared": "UNDECLARED",
        "unapproved": "UNAPPROVED RELEASE",
        "approver_not_pinned": "APPROVER NOT PINNED",
        "not_found": "RELEASE DECLARED - NOT SUPPLIED",
        "ambiguous": "AMBIGUOUS RELEASE",
        "dirty": "DIRTY RELEASE",
        "approved_after_use": "APPROVED AFTER USE",
        "release_after_decision": "RELEASE SEALED AFTER DECISION",
        "not_observed": "NOT FULLY OBSERVED",
        "verification_failed": "RELEASE DOES NOT VERIFY",
    }.get(status, status.upper() or "UNKNOWN")
    color = (
        "green"
        if status == "match"
        else ("dim" if status in _RELEASE_NEUTRAL_STATUSES else ("red" if status in _RELEASE_FAIL_STATUSES else "yellow"))
    )
    detail = str(info.get("detail") or "")
    line = f"  [{color}]- Release:      {_rich_escape(label)}  {_rich_escape(text)}[/{color}]"
    if info.get("release_discovery") == "next_to_decision" and info.get("path"):
        line += (
            "\n  [dim]                using release file next to the decision: "
            f"{_rich_escape(Path(str(info['path'])).name)}[/dim]"
        )
    if int(info.get("release_duplicates_skipped") or 0) > 0:
        line += (
            "\n  [dim]                ignored "
            f"{int(info['release_duplicates_skipped'])} identical copy(ies) of the release file[/dim]"
        )
    if status == "not_found":
        line += (
            "\n  [dim]                the release file was not supplied (not a tamper "
            "finding). Add --release-dir <dir> (or --release <file>) to check it.[/dim]"
        )
    # No release was chosen for these, so an "approved by 0/0" count would be
    # misleading. Show the approval count only once a release was resolved.
    if status not in (
        "ambiguous",
        "not_found",
        "verification_failed",
        "approver_not_pinned",
    ) and int(approvals.get("required") or 0) > 0:
        line += (
            f"\n  [dim]                approved by "
            f"{approvals.get('have', 0)}/{approvals.get('required', 0)}[/dim]"
        )
    if detail and status != "match":
        line += f"\n  [dim]                {_rich_escape(detail)}[/dim]"
    if status == "dirty" and not detail:
        line += "\n  [dim]                built from uncommitted code[/dim]"
    order = info.get("order") or {}
    if order:
        basis = order.get("basis") or "vendor clock"
        independent = "" if order.get("independent") else ", not independent"
        line += (
            f"\n  [dim]- Order:        {str(order.get('status') or '').replace('_', ' ')} "
            f"(basis: {_rich_escape(basis)}{independent})[/dim]"
        )
    return [line]


def _check_pre_action_approval(
    epi_file: Path, manifest, witness_log: Path | None
) -> dict:
    """Verify pre-action approvals. Never raises."""
    from epi_core.approvers import ApproverRegistry
    from epi_core.container import EPIContainer
    from epi_core.pre_action import analyze

    steps = EPIContainer.read_steps(epi_file)
    entries = None
    if witness_log:
        try:
            from epi_cli.witness import _load_witness_entries

            entries, _error = _load_witness_entries(
                Path(witness_log), include_heartbeats=True
            )
        except Exception:
            entries = []
    return analyze(
        steps,
        entries,
        registry=ApproverRegistry(),
        sealing_key=getattr(manifest, "public_key", None),
    )


#: Statuses that are a correct outcome, not a fault.
_PRE_ACTION_CLEAN = (
    "approved_before_action",
    "blocked_before_action",
    "planted_check",
    "signed_permission",
    "allowed_by_permission",
    "not_used",
)

_PRE_ACTION_LABELS = {
    "approved_before_action": "APPROVED BEFORE ACTION",
    "action_before_approval": "ACTION BEFORE APPROVAL",
    "action_without_approval": "ACTION WITHOUT APPROVAL",
    "denied_but_executed": "DENIED BUT EXECUTED",
    "request_altered": "APPROVAL IS NOT FOR THIS ACTION",
    "approval_unreadable": "APPROVAL CANNOT BE CHECKED",
    "unknown_approval_type": "UNKNOWN KIND OF APPROVAL (update epi-recorder)",
    "approvals_missing": "NOT ENOUGH PEOPLE APPROVED",
    "review_rules_not_met": "APPROVED WITHOUT THE REQUIRED REVIEW",
    "planted_check": "TEST DECISION (no action)",
    "signed_permission": "SIGNED PERMISSION FOR THE AI TO ACT ALONE",
    "allowed_by_permission": "DONE BY THE AI ALONE (no person saw it)",
    "allowed_by_unknown_approver": "DONE BY THE AI ALONE (permission not confirmed yet)",
    "args_changed_after_approval": "ARGS CHANGED AFTER APPROVAL",
    "approval_expired": "APPROVAL EXPIRED",
    "approval_reused": "APPROVAL REUSED",
    "not_as_witnessed": "NOT WHAT THE WITNESS HEARD",
    "signed_by_sealing_key": "SIGNED BY SEALING KEY",
    "unknown_approver": "APPROVER NOT PINNED",
    "auto_approved": "AUTO-APPROVED (NOT HUMAN)",
    "execution_not_witnessed": "EXECUTION NOT WITNESSED",
    "blocked_before_action": "BLOCKED BEFORE ACTION (nothing ran)",
    "not_used": "not used",
}


def _pre_action_reason(item: dict) -> str:
    """Why an approval is not clean, for the one-line result."""
    if item.get("status") == "approved_before_action" and not item.get("approver_key_colocated"):
        said = f"approved, but no outside witness confirms the order ({item.get('basis')})"
    else:
        said = "; ".join(item.get("findings") or [])
    return f"pre-action approval: {said or item.get('status')}"


def _short_pre_action_line(info: dict) -> str | None:
    """The approvals in one line for the short output, or ``None``."""
    items = info.get("requests") or []
    if not items:
        return "Approval: none is recorded in this file" if info.get("requested") else None
    if len(items) == 1:
        item = items[0]
        status, who = str(item.get("status") or ""), item.get("approver")
        changed = any(a.get("changes") for a in item.get("answers") or [])
        if status == "unknown_approver":
            return f"Approval: signed by {who or 'someone'}, who is not on your trusted list yet"
        if status == "approved_before_action":
            button = "" if changed else (item.get("buttons") or {}).get("approve")
            how = "approved with changes" if changed else f'approved ("{button}")' if button else "approved"
            return f"Approval: {who} {how} before it ran"
        if status in ("blocked_before_action", "planted_check", "allowed_by_permission") and item.get("findings"):
            return f"Approval: {item['findings'][0]}"
        label = _PRE_ACTION_LABELS.get(status, status)
        return f"Approval: {label}" + (f" ({who})" if who else "")
    counts: dict[str, int] = {}
    for item in items:
        status = str(item.get("status") or "")
        counts[status] = counts.get(status, 0) + 1
    words = {
        "approved_before_action": "approved before the action",
        "blocked_before_action": "stopped, nothing ran",
        "planted_check": "planted as a test",
        "signed_permission": "signed permission for the AI to act alone",
        "allowed_by_permission": "done by the AI alone, no person saw it",
        "allowed_by_unknown_approver": "done by the AI alone, under a permission you have not confirmed yet",
        "unknown_approver": "signed by people not on your trusted list yet",
    }
    parts = [
        f"{count} {words.get(status, _PRE_ACTION_LABELS.get(status, status))}"
        for status, count in counts.items()
    ]
    return f"Approvals: {len(items)} decisions ({'; '.join(parts)})"


def _team_pin_hint(epi_file: Path, sealer: str | None) -> tuple[str | None, bool]:
    """How to trust the people in a file from an approvals server.

    Returns the instruction and whether that server also sealed the file.
    """
    from epi_core.passkey import read_team_card

    card = read_team_card(epi_file)
    if card is None:
        return None, False
    team = str(card.get("team") or "the company")
    same = str(card.get("server_public_key") or "").lower() == str(sealer or "").lower()
    return (
        f"ask {team} for their approvals fingerprint by phone (not from this file), then: "
        f'epi approvers add "{epi_file}" --fingerprint "<what they read to you>"'
    ), same


def _format_pre_action_lines(info: dict) -> list[str]:
    from epi_core.approvers import name_for_command

    if not info or info.get("status") == "not_used":
        return ["  [dim]- Pre-action:  not used[/dim]"]
    lines: list[str] = []
    for item in info.get("requests") or []:
        status = str(item.get("status") or "")
        label = _PRE_ACTION_LABELS.get(status, status.upper() or "UNKNOWN")
        if status == "approved_before_action" and item.get("approver_key_colocated"):
            label = "APPROVED BEFORE ACTION (approver key on agent host — not independent)"
        color = (
            "green"
            if status == "approved_before_action"
            and item.get("independent")
            and not item.get("approver_key_colocated")
            else (
                "red"
                if status not in _PRE_ACTION_CLEAN
                else "yellow"
            )
        )
        approver = item.get("approver") or "an unknown approver"
        if status == "unknown_approver":
            lines.append(
                f"  [{color}]- Pre-action:  signed by {_rich_escape(approver)} - APPROVER NOT PINNED[/{color}]"
            )
            how = info.get("pin_hint") or (
                "signature is valid; pin the approver to count it: "
                f"epi approvers add <their-key-file> --name '{name_for_command(approver)}'"
            )
            lines.append(f"  [dim]                {_rich_escape(how)}[/dim]")
        else:
            # Nobody answered: there is no approver to name.
            nobody = status in (
                "blocked_before_action", "allowed_by_permission", "allowed_by_unknown_approver"
            ) and not item.get("approver")
            who = "" if nobody else f" ({_rich_escape(approver)})"
            lines.append(f"  [{color}]- Pre-action:  {_rich_escape(label)}{who}[/{color}]")
        lines.append(
            f"  [dim]                basis: {_rich_escape(item.get('basis') or '')}[/dim]"
        )
        for answer in item.get("answers") or []:
            if answer.get("method") != "passkey":
                continue
            from epi_core.passkey import describe

            for text in describe(answer, before=item.get("arguments_shown"), buttons=item.get("buttons")):
                lines.append(f"  [dim]                {_rich_escape(text)}[/dim]")
        for finding in item.get("findings") or []:
            lines.append(f"  [dim]                {_rich_escape(finding)}[/dim]")
    return lines


def _format_sequence_line(info: dict) -> str:
    """One display line for the seal's chain position (never a verdict)."""
    if not info or not info.get("present"):
        return "  [dim]- Sequence:     not present (sealed before seal sequence numbers)[/dim]"
    seq = info.get("seq")
    chain = str(info.get("ledger_id") or "")[:4]
    per_audience = bool(info.get("per_audience"))
    if not info.get("in_log"):
        if per_audience:
            # A log was supplied (this line is only built after one), it just
            # does not carry this customer's seal. Saying "supply --witness-log"
            # here blamed the wrong thing.
            return (
                "  [yellow]- Sequence:     not in this witness log — the file "
                "carries per-customer commitments; check the log from this "
                "customer's own witness[/yellow]"
            )
        return (
            f"  [yellow]- Sequence:     #{seq} of chain {_rich_escape(chain)}… — this seal is "
            "not in the log[/yellow]"
        )
    if per_audience and info.get("contiguous") is None:
        return (
            f"  [green]- Sequence:     #{seq} of chain {_rich_escape(chain)}…, present in this "
            "log[/green]"
        )
    if info.get("contiguous"):
        return (
            f"  [green]- Sequence:     #{seq} of chain {_rich_escape(chain)}…, log contiguous "
            f"{_rich_escape(info.get('range'))}[/green]"
        )
    return (
        f"  [yellow]- Sequence:     #{seq} — log has gaps "
        "(see epi witness audit)[/yellow]"
    )


def _about_a_decision(report: object) -> bool:
    return isinstance(report, dict) and str(report.get("type") or "").startswith("epi.approval_")


def _decisions_in_witness_log(
    epi_file: Path, manifest, unsigned: list[dict], signed: list[dict], trusted: list[str], explicit: bool
) -> dict | None:
    """The witness log for a file that people's decisions are in.

    An approvals server makes such a file when somebody asks for it. The witness never heard of the
    file, but of every decision when it happened, so that is what is compared. ``None`` when the
    file holds no decision, or the log nothing about one.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    from epi_core.approvers import ApproverRegistry
    from epi_core.container import EPIContainer
    from epi_core.pre_action import STEP_REQUEST, analyze

    try:
        steps = EPIContainer.read_steps(epi_file)
    except Exception:
        return None
    numbers = {
        str((step.get("content") or {}).get("request_id") or "")
        for step in steps
        if step.get("kind") == STEP_REQUEST and isinstance(step.get("content"), dict)
    }

    def ours(report: object) -> bool:
        return _about_a_decision(report) and str(report.get("request_id") or "") in numbers

    unsigned = [report for report in unsigned if ours(report)]
    signed = [item for item in signed if ours(item.get("inner"))]
    if not unsigned and not signed:
        return None

    entries, failed, own_log = [], [], not signed and not explicit
    if own_log:
        entries = unsigned
    else:
        failed = ["missing witness receipt" for _report in unsigned]
        keys = []
        for text in trusted:
            try:
                keys.append(Ed25519PublicKey.from_public_bytes(bytes.fromhex(text)))
            except Exception:
                continue
        for item in signed:
            receipt = item.get("receipt") or {}
            about = str(receipt.get("artifact_sha256") or "")  # what the report is about, not this file
            checks = [_verify_witness_receipt(item.get("payload_raw"), receipt, key, about) for key in keys]
            if any(ok for ok, _why in checks):
                entries.append({**item["inner"], "received_at": receipt["received_at"]})
            else:
                failed.append(checks[0][1] if checks else "no trusted witness key was given")
    if not entries:
        return {
            "status": "NOT CONFIRMED",
            "explicit_key": explicit,
            "receipt_verified": 0,
            "receipt_failures": len(failed),
            "detail": (
                f"WITNESS STAMP NOT CONFIRMED: {len(failed)} report(s) about the decisions in this file, "
                f"and no stamp could be checked ({failed[0]}). A key that arrives inside the file proves "
                "nothing: a forger swaps in their own. Get the EPI witness key from "
                "https://cloud.epilabs.org/.well-known/epi-witness-key.json, confirm it another way, for "
                "example from your contract, and re-run with --witness-pubkey <key> (or EPI_WITNESS_PUBKEY)."
            ),
        }

    found = analyze(steps, entries, registry=ApproverRegistry(), sealing_key=getattr(manifest, "public_key", None))
    told = [(item, item["witness"]) for item in found["requests"] if item.get("witness")]
    names = {
        str(step["content"].get("request_id")): str((step["content"].get("review") or {}).get("question") or step["content"].get("tool"))
        for step in steps
        if step.get("kind") == STEP_REQUEST and isinstance(step.get("content"), dict)
    }

    def line(state: str) -> str:
        some = [f"{names.get(item['request_id'], item['request_id'])!r}: {one['why']}" for item, one in told if one["state"] == state]
        return "; ".join(some[:3]) + (f"; and {len(some) - 3} more" if len(some) > 3 else "")

    same = sum(one["state"] == "same" for _item, one in told)
    result: dict = {
        "matches": len(entries),
        "decisions": {"heard": same, "of": len(told)},
        "received_at": max((str(one["last_heard"]) for _item, one in told if one["last_heard"]), default=None),
        **({} if own_log else {"receipt_verified": len(entries), "receipt_failures": len(failed)}),
    }
    if different := line("different"):
        return {**result, "status": "MISMATCH", "detail": different}
    if missing := line("missing"):
        return {**result, "status": "NOT IN WITNESS LOG", "detail": f"{same} of {len(told)} decisions heard; {missing}"}
    return {
        **result,
        "status": "WITNESSED",
        "mode": "own-log-unsigned" if own_log else "verified-receipt",
        "detail": (
            ("WITNESSED - YOUR OWN LOG (unsigned)" if own_log else "WITNESSED - verified witness receipt")
            + f": every decision in this file was heard when it happened ({same} of {len(told)})"
        ),
    }


def _check_witness_log(epi_file: Path, manifest, witness_log, witness_pubkey: str | None = None) -> dict:
    """Compare the sealed file against the customer's witness log.

    Returns {"status", "received_at", "matches", "detail"} with status one of
    NOT CHECKED (no log supplied), WITNESSED, NOT IN WITNESS LOG, MISMATCH.
    Never raises.
    """
    result: dict = {
        "status": "NOT CHECKED",
        "received_at": None,
        "matches": 0,
        "detail": "no witness log supplied (--witness-log)",
    }
    if not witness_log:
        return result
    try:
        raw_text = Path(witness_log).read_text(encoding="utf-8")
    except Exception as exc:
        # The verifier asked for this check; a typo in the path must not
        # silently drop it.
        result["status"] = "UNREADABLE"
        result["detail"] = f"witness log {witness_log} could not be read ({exc})"
        return result
    lines = list(iter_jsonl_lines(raw_text))
    # --- Detect the NEW signed doc (M6 witness.json): a single JSON object
    # with a "lines" array. Anything else falls through to legacy JSONL.
    doc_pubkey_raw = None
    doc_lines_raw: list | None = None
    try:
        _doc = json.loads(raw_text) if raw_text.strip() else None
    except Exception:
        _doc = None
    if isinstance(_doc, dict) and isinstance(_doc.get("lines"), list):
        doc_pubkey_raw = _doc.get("witness_pubkey")
        doc_lines_raw = _doc.get("lines")
    entries: list[dict] = []
    signed_items: list[dict] = []  # {payload_raw, receipt, line_received_at, top_received_at, inner}
    legacy_entries: list[dict] = []

    def _parse_inner(payload_raw):
        try:
            if not isinstance(payload_raw, str):
                return None
            inner = json.loads(payload_raw)
            return inner if isinstance(inner, dict) else None
        except Exception:
            return None

    if doc_lines_raw is not None:
        for item in doc_lines_raw:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("payload_raw"), str) and isinstance(item.get("receipt"), dict):
                signed_items.append(
                    {
                        "payload_raw": item.get("payload_raw"),
                        "receipt": item.get("receipt"),
                        "line_received_at": item.get("received_at"),
                        "top_received_at": None,
                        "inner": _parse_inner(item.get("payload_raw")),
                        "raw": item,
                    }
                )
            elif item.get("workflow_id") or _about_a_decision(item):
                legacy_entries.append(item)
            else:
                # Unknown shape inside a signed doc: keep it visible for the
                # UNREADABLE count but never matchable.
                entries.append(item)
        _reports_count = len(signed_items) + len(legacy_entries)
        if not signed_items and not legacy_entries:
            result["status"] = "UNREADABLE"
            result["detail"] = (
                f"{witness_log} contains no witness reports ({len(doc_lines_raw)} lines, "
                "0 JSON objects) — is it the --out file of `epi witness serve`?"
            )
            return result
    else:
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except Exception:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
        for entry in entries:
            if isinstance(entry.get("payload_raw"), str) and isinstance(entry.get("receipt"), dict):
                signed_items.append(
                    {
                        "payload_raw": entry.get("payload_raw"),
                        "receipt": entry.get("receipt"),
                        "line_received_at": entry.get("received_at"),
                        "top_received_at": entry.get("received_at"),
                        "inner": _parse_inner(entry.get("payload_raw")),
                        "raw": entry,
                    }
                )
            else:
                legacy_entries.append(entry)
        _reports = [
            e for e in legacy_entries
            if (e.get("workflow_id") and e.get("manifest_hash")) or _about_a_decision(e)
        ]
        if not _reports and not signed_items:
            # Wrong file, empty file or not a witness log: the check could not be
            # done. Never let that read as "the vendor never reported this".
            result["status"] = "UNREADABLE"
            result["detail"] = (
                f"{witness_log} contains no witness reports ({len(lines)} lines, "
                f"{len(entries)} JSON objects) — is it the --out file of `epi witness serve`?"
            )
            return result
        _reports_count = len(_reports) + len(signed_items)
    # --- Seal-chain position (display/inspection only; NEVER changes the
    # verdict). Files sealed before sequence numbers simply have no chain.
    try:
        from epi_core.seal_ledger import analyze

        _seq_records: list[dict] = list(legacy_entries)
        _seq_records += [
            item["inner"]
            for item in signed_items
            if isinstance(item.get("inner"), dict)
        ]
        _sequence: dict = {"present": False}
        _seal_chain = getattr(manifest, "seal_chain", None)
        _commitments = getattr(manifest, "seal_chains", None)
        if _seal_chain is None and _commitments:
            # More than one audience: the file carries commitments only. Match
            # the customer's log by recomputing the commitment from each entry.
            from epi_core.audience import entry_from_report, verify_commitment

            _match = None
            for _record in _seq_records:
                if not isinstance(_record, dict):
                    continue
                for _candidate in (_record, entry_from_report(_record)):
                    if verify_commitment(_candidate, _commitments):
                        _match = _candidate
                        break
                if _match is not None:
                    break
            _sequence = {
                "present": True,
                "per_audience": True,
                "seq": (_match or {}).get("seal_seq", (_match or {}).get("seq")),
                "ledger_id": (_match or {}).get("ledger_id"),
                "in_log": _match is not None,
                "contiguous": None,
                "range": None,
            }
            if _match is not None:
                _group = next(
                    (
                        chain
                        for chain in analyze(_seq_records).get("chains") or []
                        if chain.get("ledger_id") == _match.get("ledger_id")
                    ),
                    None,
                )
                if _group:
                    _sequence["range"] = (
                        f"{_group['first_seq']}..{_group['last_seq']}"
                    )
                    _sequence["contiguous"] = bool(
                        not _group["missing_all"]
                        and not _group["forks"]
                        and not _group["chain_breaks"]
                    )
        if _seal_chain is not None:
            _chain = (
                _seal_chain.model_dump()
                if hasattr(_seal_chain, "model_dump")
                else dict(_seal_chain)
            )
            _sequence = {
                "present": True,
                "seq": _chain.get("seq"),
                "ledger_id": _chain.get("ledger_id"),
                "key_fingerprint": _chain.get("key_fingerprint"),
                "contiguous": None,
                "in_log": False,
                "range": None,
            }
            _group = next(
                (
                    chain
                    for chain in analyze(_seq_records).get("chains") or []
                    if chain.get("ledger_id") == _sequence["ledger_id"]
                ),
                None,
            )
            if _group:
                _sequence["range"] = (
                    f"{_group['first_seq']}..{_group['last_seq']}"
                )
                _sequence["contiguous"] = bool(
                    not _group["missing_all"]
                    and not _group["forks"]
                    and not _group["chain_breaks"]
                )
            _workflow = str(getattr(manifest, "workflow_id", "") or "")
            _sequence["in_log"] = any(
                str(entry.get("workflow_id") or "") == _workflow
                and str(entry.get("seal_seq")) == str(_sequence.get("seq"))
                for entry in _seq_records
                if entry.get("seal_seq") is not None
            )
        result["sequence"] = _sequence
    except Exception:
        result["sequence"] = {"present": getattr(manifest, "seal_chain", None) is not None}

    # --- Trusted keys: --witness-pubkey flag > EPI_WITNESS_PUBKEY env >
    # package-pinned keys (epi_core/witness_keys.py). The witness_pubkey
    # shipped INSIDE the file (witness.json) is NEVER trust: a forger
    # self-stamps any run with their own key and swaps it in — a passport
    # printing its own stamp sample. It is kept only to name the key in the
    # NOT CONFIRMED message below.
    from epi_core.witness_keys import pinned_witness_pubkeys

    # Explicit auditor keys (flag/env) vs package pins. Package pins count
    # for RECEIPTS but never turn a plain unsigned log into auditor mode:
    # the customer's own received.jsonl must keep verifying after pinning.
    _explicit_hexes: list[str] = []
    for _candidate in (
        [_clean_witness_pubkey(witness_pubkey)]
        + [_clean_witness_pubkey(os.environ.get("EPI_WITNESS_PUBKEY"))]
    ):
        if _candidate and _candidate not in _explicit_hexes:
            _explicit_hexes.append(_candidate)
    _trusted_hexes: list[str] = list(_explicit_hexes)
    for _candidate in pinned_witness_pubkeys():
        if _candidate and _candidate not in _trusted_hexes:
            _trusted_hexes.append(_candidate)
    doc_key = _clean_witness_pubkey(doc_pubkey_raw)
    workflow_id = str(getattr(manifest, "workflow_id", ""))
    same_legacy = [e for e in legacy_entries if str(e.get("workflow_id") or "") == workflow_id]
    same_signed = [
        s
        for s in signed_items
        if isinstance(s.get("inner"), dict)
        and str((s["inner"] or {}).get("workflow_id") or "") == workflow_id
    ]
    # Signed lines whose payload_raw is not valid JSON (or has no
    # workflow_id) can never match, but they are still evidence that the
    # log was consulted: keep them out of `same` exactly like legacy
    # entries with a foreign workflow id.
    same = same_legacy + same_signed  # type: ignore[operator]
    result["matches"] = len(same)
    if not same:
        decided = _decisions_in_witness_log(
            epi_file, manifest, legacy_entries, signed_items, _trusted_hexes, bool(_explicit_hexes)
        )
        if decided is not None:
            return {**result, **decided}
        # The workflow id is not in the log. That is NOT the strongest thing we
        # can say: if the customer's log holds a report for the SAME CASE (by
        # goal), this is a different version of a case they were told about -
        # a re-sealed record, not a case that never happened.
        goal = str(getattr(manifest, "goal", "") or "").strip()
        goal_hits: list[dict] = []
        if goal:
            goal_hits = [
                entry for entry in legacy_entries
                if str(entry.get("goal") or "").strip() == goal
            ]
            goal_hits += [
                item["inner"]
                for item in signed_items
                if isinstance(item.get("inner"), dict)
                and str(item["inner"].get("goal") or "").strip() == goal
            ]
        if goal_hits:
            latest = max(
                (str(entry.get("received_at") or entry.get("_witness_received_at") or "")
                 for entry in goal_hits),
                default="",
            )
            result["status"] = "MISMATCH"
            result["matches"] = len(goal_hits)
            result["received_at"] = latest or None
            result["matched_by"] = "goal"
            result["detail"] = (
                f"a different version of {goal!r} was reported to you "
                f"({len(goal_hits)} report(s), latest {latest or 'unknown time'}); "
                "this copy was never reported"
            )
            return result
        result["status"] = "NOT IN WITNESS LOG"
        result["detail"] = (
            f"workflow {workflow_id} not found in {_reports_count} witness reports; "
            "a missing entry for a case the customer knows happened is itself evidence"
        )
        return result
    try:
        from epi_core.serialize import get_canonical_hash
        import hashlib as _hashlib

        manifest_hash = get_canonical_hash(manifest, exclude_fields=["signature"])
        file_sha256 = _hashlib.sha256(Path(epi_file).read_bytes()).hexdigest()
    except Exception as exc:
        result["detail"] = f"could not hash sealed file ({exc})"
        return result
    try:
        from epi_core.webhook import witness_content_digest

        content_digest = witness_content_digest(manifest)
    except Exception:
        content_digest = None

    def _signed_received_at(item: dict) -> str | None:
        receipt = item.get("receipt") or {}
        return (
            (receipt.get("received_at") if isinstance(receipt, dict) else None)
            or item.get("line_received_at")
            or item.get("top_received_at")
            or ((item.get("inner") or {}).get("received_at") if isinstance(item.get("inner"), dict) else None)
        )

    if signed_items and not _trusted_hexes:
        # FAIL CLOSED: this file carries witness receipts, so WITNESSED
        # is only meaningful against a key the reviewer pinned OUT OF
        # BAND. No trusted key was provided (flag, env, or package pin),
        # so the stamps were not checked at all. A key arriving inside
        # the file proves nothing — self-signed packs verify against
        # their own forgery. Never WITNESSED here, never silent.
        try:
            _times = []
            for item in same_signed:
                _t = _signed_received_at(item)
                if _t:
                    _times.append(str(_t))
            if _times:
                result["received_at"] = max(_times)
        except Exception:
            pass
        result["receipt_verified"] = 0
        result["receipt_failures"] = len(same_signed)
        _names_key = f" The file names key {doc_key[:16]}…;" if doc_key else ""
        result["status"] = "NOT CONFIRMED"
        result["detail"] = (
            "WITNESS STAMP NOT CONFIRMED: this file carries witness receipts but no "
            "trusted EPI witness key was provided, so no stamp was checked."
            f"{_names_key} a key that arrives inside the file proves nothing — a forger "
            "swaps in their own. Pin the EPI witness key out of band (fetch it from "
            "https://cloud.epilabs.org/.well-known/epi-witness-key.json and confirm the "
            "fingerprint through an independent channel, such as a prior signed "
            "checkpoint or your contract) and re-run with "
            "--witness-pubkey <key> (or EPI_WITNESS_PUBKEY)."
        )
        return result
    if not signed_items and not _explicit_hexes:
        # Pure unsigned log, no auditor key: the operator's OWN log (e.g.
        # their `epi witness serve --out` file). Package pins deliberately do
        # NOT apply here — otherwise pinning would break every customer's
        # self-hosted flow. The verdict says whose log it is: a file handed
        # over by someone else proves nothing without signed receipts.
        candidates: list[dict] = list(same_legacy)
        for entry in candidates:
            if (
                entry.get("manifest_hash") == manifest_hash
                and entry.get("file_sha256") == file_sha256
            ):
                _at = entry.get("_witness_received_at", entry.get("received_at"))
                result["status"] = "WITNESSED"
                result["mode"] = "own-log-unsigned"
                result["received_at"] = _at
                result["detail"] = (
                    "WITNESSED — YOUR OWN LOG (unsigned): customer record matches "
                    f"(received {_at or 'unknown time'}). Trusted only because you kept "
                    "this log yourself; a file received from someone else proves "
                    "nothing — demand signed receipts and pin the EPI witness key."
                )
                return result
        for entry in candidates:
            # Re-packaged after the witness (e.g. `epi-register` added a
            # transparency receipt and re-signed): the sealed evidence is what the
            # customer was told about, the outer file is not byte-identical.
            if content_digest and entry.get("content_digest") == content_digest:
                _at = entry.get("_witness_received_at", entry.get("received_at"))
                if not _members_match_manifest(epi_file):
                    # Same manifest, different members: the evidence was edited
                    # after the report. That is the forgery, not a re-package.
                    result["status"] = "MISMATCH"
                    result["received_at"] = _at
                    result["detail"] = (
                        f"a report for this case exists (received {_at or 'unknown time'}), "
                        "but THIS file's contents differ from the manifest that was "
                        "reported — it was altered after the report, not re-packaged"
                    )
                    return result
                result["status"] = "WITNESSED"
                result["mode"] = "own-log-unsigned"
                result["received_at"] = _at
                result["repackaged"] = True
                result["detail"] = (
                    "WITNESSED — YOUR OWN LOG (unsigned): sealed contents match the "
                    "customer record "
                    f"(received {_at or 'unknown time'}); the file was "
                    "re-packaged afterwards (e.g. viewer refreshed or transparency receipt "
                    "added, and re-signed). Trusted only because you kept this log "
                    "yourself."
                )
                return result
        result["status"] = "MISMATCH"
        _latest = max(
            (str(e.get("_witness_received_at", e.get("received_at")) or "") for e in candidates),
            default="",
        ) or "unknown time"
        result["received_at"] = _latest
        result["detail"] = (
            f"a different version of this case (same workflow id) was reported to you "
            f"({len(same)} report(s), latest {_latest}); this copy was never reported"
        )
        return result
    # --- Trusted key(s) configured: only verified receipts count. Every
    # workflow-matched line without a passing receipt (unsigned legacy
    # entries included) is skipped; if none verify the answer is MISMATCH
    # naming the receipt failure, never WITNESSED.
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        pubkeys = []
        for _hx in _trusted_hexes:
            try:
                pubkeys.append(Ed25519PublicKey.from_public_bytes(bytes.fromhex(_hx)))
            except Exception:
                continue
        pubkey_error: str | None = None
        if not pubkeys:
            pubkey_error = "invalid witness public key (no configured key parses)"
    except Exception as exc:
        pubkeys = []
        pubkey_error = f"invalid witness public key ({exc})"
    verified: list[dict] = []
    failures: list[str] = []
    for entry in same_legacy:
        failures.append(
            "missing witness receipt (unsigned entry; a witness public key is "
            "configured so only signed receipts count)"
        )
    for item in same_signed:
        if not pubkeys:
            failures.append(pubkey_error or "invalid witness public key")
            continue
        if not isinstance(item.get("inner"), dict):
            failures.append("receipt check failed: payload_raw is not valid JSON")
            continue
        _ok = False
        _reason = "receipt check failed"
        _key_reasons: list[str] = []
        for _pub in pubkeys:
            _ok, _reason = _verify_witness_receipt(
                item.get("payload_raw"), item.get("receipt"), _pub, file_sha256
            )
            if _ok:
                break
            _key_reasons.append(_reason or "receipt check failed")
        if _ok:
            verified.append(item)
        else:
            # With several trusted keys the loop tries each in turn, so the
            # last reason may blame the wrong key while an earlier key proved
            # the content differs. A proven content mismatch must win: it is
            # the MISMATCH signal, never a wrong-key artefact. Only the
            # artifact comparison is signature-proven (the signature is
            # verified first, then the receipt's file hash is compared), so
            # only it counts here; line_sha256 is checked before any
            # signature verifies and proves nothing about the file.
            _content = next(
                (r for r in _key_reasons if "artifact_sha256 mismatch" in r),
                None,
            )
            failures.append(_content or _reason or "receipt check failed")
    result["receipt_verified"] = len(verified)
    result["receipt_failures"] = len(failures)
    if not verified:
        _first = failures[0] if failures else "no verifiable receipt"
        # Key mismatch is NOT content alteration: every receipt failed only
        # because no trusted key verifies its signature, so the stamp is not
        # from the EPI witness. MISMATCH must mean the file content differs
        # (a verified receipt for a different version), never a wrong key —
        # telling an auditor "altered" when nothing was altered is a
        # trust-critical false positive.
        _sig_only = bool(failures) and all(
            ("signature invalid" in f)
            or ("signature malformed" in f)
            or ("invalid witness public key" in f)
            for f in failures
        )
        if _sig_only:
            result["status"] = "NOT CONFIRMED"
            # An explicitly pinned key (flag/env) that verifies nothing is a
            # forgery signal, not an unchecked stamp: the auditor named the
            # key and the stamp is not from it. The decision step FAILs this
            # in every mode; with only package pins (no explicit key) it
            # stays WARN outside strict.
            result["explicit_key"] = bool(_explicit_hexes)
            _names_key = f" The file names key {doc_key[:16]}…;" if doc_key else ""
            result["detail"] = (
                "WITNESS STAMP NOT CONFIRMED — NOT FROM THE EPI WITNESS: this file "
                f"carries witness receipts but none verifies against a trusted key ({len(failures)} "
                f"receipt failure(s)): {_first}.{_names_key} Pin the EPI witness key "
                "out of band (fetch it from "
                "https://cloud.epilabs.org/.well-known/epi-witness-key.json and confirm "
                "the fingerprint through an independent channel, such as a prior signed "
                "checkpoint or your contract) and re-run with "
                "--witness-pubkey <key> (or EPI_WITNESS_PUBKEY)."
            )
            return result
        result["status"] = "MISMATCH"
        result["received_at"] = None
        # Try to surface a reported time even when nothing verified.
        try:
            _times = []
            for item in same_signed:
                _t = _signed_received_at(item)
                if _t:
                    _times.append(str(_t))
            for entry in same_legacy:
                if entry.get("received_at"):
                    _times.append(str(entry.get("received_at")))
            if _times:
                result["received_at"] = max(_times)
        except Exception:
            pass
        result["detail"] = (
            f"witness receipt verification failed for {len(same)} matched line(s) "
            f"({len(failures)} receipt failure(s)): {_first}; "
            "this copy was never reported with a valid receipt"
        )
        return result
    for item in verified:
        inner = item.get("inner") or {}
        if inner.get("manifest_hash") == manifest_hash and inner.get("file_sha256") == file_sha256:
            _at = _signed_received_at(item)
            result["status"] = "WITNESSED"
            result["mode"] = "verified-receipt"
            result["received_at"] = _at
            result["detail"] = (
                "WITNESSED — verified witness receipt: customer record matches "
                f"(received {_at or 'unknown time'})"
            )
            return result
    for item in verified:
        inner = item.get("inner") or {}
        if content_digest and inner.get("content_digest") == content_digest:
            _at = _signed_received_at(item)
            if not _members_match_manifest(epi_file):
                # Same manifest, different members: altered after the report.
                result["status"] = "MISMATCH"
                result["received_at"] = _at
                result["detail"] = (
                    f"a report for this case exists (received {_at or 'unknown time'}), "
                    "but THIS file's contents differ from the manifest that was "
                    "reported — it was altered after the report, not re-packaged"
                )
                return result
            result["status"] = "WITNESSED"
            result["mode"] = "verified-receipt"
            result["received_at"] = _at
            result["repackaged"] = True
            result["detail"] = (
                "WITNESSED — verified witness receipt: sealed contents match the "
                "customer record "
                f"(received {_at or 'unknown time'}); the file was "
                "re-packaged afterwards (e.g. viewer refreshed or transparency receipt "
                "added, and re-signed)"
            )
            return result
    result["status"] = "MISMATCH"
    _latest = max((_signed_received_at(v) or "" for v in verified), default="") or "unknown time"
    result["received_at"] = _latest
    result["detail"] = (
        f"a different version of this case (same workflow id) was reported to you "
        f"({len(verified)} verified receipt(s), latest {_latest}); this copy was never reported"
    )
    return result


def _emit_json_report(report: dict) -> None:
    """Write a machine-readable verification report directly to stdout."""
    try:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    except BrokenPipeError:
        pass
    sys.stdout.flush()


def _build_failure_report(
    message: str,
    *,
    error_type: str,
    signature_valid: bool | None = None,
    signer_name: str | None = None,
    has_signature: bool = False,
    mismatches: dict[str, str] | None = None,
) -> dict:
    """Return a consistent JSON failure payload for pre-manifest verification errors."""
    mismatch_map = mismatches or {}
    return {
        "facts": {
            "integrity_ok": False,
            "signature_valid": signature_valid,
            "has_signature": has_signature,
            "sequence_ok": False,
            "completeness_ok": False,
            "mismatches": mismatch_map,
        },
        "identity": {
            "status": "UNKNOWN",
            "name": signer_name,
            "detail": message,
        },
        "summary": {
            "integrity": "FAILED",
            "trust": "NONE",
        },
        "decision": {
            "status": "FAIL",
            "policy": "none",
            "reason": message,
            "failure_codes": (
                ["ARTIFACT_INTEGRITY_FAILED"]
                if error_type == "integrity_failed"
                else ["ARTIFACT_UNREADABLE"]
            ),
        },
        # Legacy flat fields for backward compatibility
        "integrity_ok": False,
        "signature_valid": signature_valid,
        "trust_level": "NONE",
        "has_signature": has_signature,
        "mismatches_count": len(mismatch_map),
        "signer": signer_name,
        "files_checked": 0,
        "workflow_id": None,
        "created_at": None,
        "spec_version": None,
        "error": message,
        "error_type": error_type,
    }


def _handle_verification_error(
    *,
    message: str,
    json_output: bool,
    console_message: str | None = None,
    error_type: str = "verification_failed",
    signature_valid: bool | None = None,
    signer_name: str | None = None,
    has_signature: bool = False,
    mismatches: dict[str, str] | None = None,
    report_out: Path | None = None,
    epi_file: Path | None = None,
) -> None:
    """Emit a user-facing or JSON verification failure and exit 1."""
    if report_out is not None:
        # The auditor asked for a report file: write one even when the file
        # could not be read far enough for a full report.
        try:
            from datetime import datetime, timezone

            report_out.parent.mkdir(parents=True, exist_ok=True)
            report_out.write_text(
                "EPI VERIFICATION REPORT\n"
                f"File:      {epi_file}\n"
                f"Checked:   {datetime.now(timezone.utc).isoformat()}\n"
                "DECISION:  FAIL\n"
                f"Reason:    {message}\n",
                encoding="utf-8",
            )
            if not json_output:
                console.print(f"[green][OK][/green] Verification report written: {report_out}")
        except OSError:
            pass
    if json_output:
        _emit_json_report(
            _build_failure_report(
                message,
                error_type=error_type,
                signature_valid=signature_valid,
                signer_name=signer_name,
                has_signature=has_signature,
                mismatches=mismatches,
            )
        )
    else:
        console.print(console_message or message)
    raise typer.Exit(1)


def _write_verification_report(report: dict, epi_file: Path, report_out: Path) -> None:
    """Serialise a verification report dict to a plain-text file."""
    from datetime import datetime

    generated = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    result_line = (
        "VERIFIED ✓"
        if report["trust_level"] == "HIGH"
        else (
            "VERIFIED (unsigned) ✓"
            if report["trust_level"] == "MEDIUM"
            else (
                "VALID SIGNATURE (unknown identity) ⚠"
                if report["trust_level"] == "LOW"
                else (
                    "IDENTITY MISMATCH — IMPERSONATION DETECTED ✗"
                    if report["trust_level"] == "FAIL"
                    else "FAILED ✗"
                )
            )
        )
    )
    integrity_line = (
        f"PASSED — {report['files_checked']} files verified (SHA-256)"
        if report["integrity_ok"]
        else f"FAILED — {report['mismatches_count']} file(s) modified"
    )
    if report["signature_valid"]:
        sig_line = f"VALID — Ed25519, signed by key '{report['signer']}'"
    elif report["signature_valid"] is None:
        sig_line = "NOT SIGNED — no signature present"
    else:
        sig_line = "INVALID — signature does not match"

    if report["trust_level"] == "HIGH":
        suitable = (
            "\nThis artifact has not been modified since it was signed.\n"
            "It is suitable for submission as evidence to regulators,\n"
            "auditors, or legal proceedings."
        )
    elif report["trust_level"] == "MEDIUM":
        suitable = (
            "\nIntegrity intact but artifact is unsigned.\nConsider signing with: epi keys generate"
        )
    elif report["trust_level"] == "LOW":
        suitable = (
            "\nSignature is valid but signer identity is UNKNOWN.\n"
            "This may be a key substitution attack. Do not trust without\n"
            "independent identity verification (e.g. DID:WEB or trust registry)."
        )
    elif report["trust_level"] == "FAIL":
        suitable = (
            "\nIDENTITY MISMATCH DETECTED. The signer claims an identity\n"
            "that does not match their cryptographic key. This is an\n"
            "active impersonation attempt. Do not trust this artifact."
        )
    else:
        suitable = "\nThis artifact FAILED verification and should not be trusted."

    lines = [
        "EPI VERIFICATION REPORT",
        f"Generated: {generated}",
        f"File: {_single_line(epi_file.name)}",
        "",
        f"RESULT: {result_line}",
        f"Trust Level: {report['trust_level']}",
        "",
        f"Integrity Check:  {integrity_line}",
        f"Signature Check:  {sig_line}",
        "",
        "ARTIFACT DETAILS",
        f"Workflow:     {_single_line(report['workflow_id'])}",
        f"Created:      {report['created_at']}",
        f"Spec Version: {report['spec_version']}",
        suitable,
        "",
        "---",
        "Verified by EPI (Evidence Packaged Infrastructure)",
        f"epi verify {_single_line(epi_file.name)}",
    ]
    report_out.parent.mkdir(parents=True, exist_ok=True)
    report_out.write_text("\n".join(lines), encoding="utf-8")


def _option_flag(value: object) -> bool:
    """Return a plain bool for a Typer bool option.

    ``typer.Option(False, "--web")`` evaluates to a truthy ``OptionInfo``
    object when the command function is called directly (tests, library use)
    instead of being invoked by Typer. Without this coercion a direct call
    behaved as if every flag had been passed — most visibly, it opened
    ``https://epilabs.org/verify`` in the user's browser during test runs.
    """
    from typer.models import OptionInfo

    if isinstance(value, OptionInfo):
        return bool(value.default)
    return bool(value)


def verify_command(
    ctx: typer.Context,
    epi_file: Path,
    json_output: bool = False,
    verbose: bool = False,
    report_out: Path | None = None,
    review: bool = False,
    strict: bool = False,
    aiuc1: bool = typer.Option(
        False,
        "--aiuc1",
        help="Include AIUC-1 trust domain mapping in the verification report",
    ),
    policy: Annotated[
        VerificationPolicy,
        typer.Option(
            "--policy",
            help="Governance policy: permissive, standard (default), strict (claims/audit: unknown sealer FAILs).",
        ),
    ] = VerificationPolicy.STANDARD,
    fail_on_warn: bool = typer.Option(
        False,
        "--fail-on-warn",
        help="Exit 1 on WARN as well as FAIL. Use this in CI and audit scripts.",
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
    witness_log: Path | None = None,
    witness_pubkey: str | None = None,
    tsa_root: list[Path] | None = None,
    require_timestamp: bool = False,
    require_human_approval: bool = False,
    release: Path | None = None,
    release_dir: Path | None = None,
    min_approvals: int | None = None,
    require_release: bool = False,
    require_pre_action_approval: bool = False,
    expect_policy: str | None = typer.Option(
        None,
        "--expect-policy",
        help="Require the sealed rulebook fingerprint to equal this value (grouped or ungrouped hex). Offline.",
    ),
) -> None:
    """
    Verify .epi file integrity and authenticity.

    Performs three levels of verification:
    1. Structural: ZIP format, mimetype, manifest schema
    2. Integrity: File hashes match manifest
    3. Authenticity: Ed25519 signature validation
    """
    # Direct callers (tests, tools) receive OptionInfo objects for every
    # typer.Option parameter. Resolve them to their declared defaults so a
    # direct call cannot silently enable --web (browser pop-up), --qr,
    # --aiuc1 or --offline.
    aiuc1 = _option_flag(aiuc1)
    # Same OptionInfo trap as the flags above: a direct call leaves the
    # default object in place, and that object is truthy, so every WARN
    # would exit 1 unless this is coerced back to the declared False.
    fail_on_warn = _option_flag(fail_on_warn)
    web = _option_flag(web)
    qr = _option_flag(qr)
    offline = _option_flag(offline)
    online = _option_flag(online)
    from typer.models import OptionInfo as _OptionInfo

    if isinstance(expect_policy, _OptionInfo):
        expect_policy = expect_policy.default

    try:
        epi_file = _resolve_epi_file(str(epi_file))
    except (FileNotFoundError, PermissionError, OSError):
        tip = (
            f"[red][FAIL] Error:[/red] File not found: {epi_file}\n"
            "[dim]Tip: epi looks relative to your current folder. Use a full path, e.g.[/dim]\n"
            + (
                '[dim]  epi verify "C:\\Users\\you\\project\\artifact.epi"[/dim]\n'
                if os.name == "nt"
                else '[dim]  epi verify "$HOME/project/artifact.epi"[/dim]\n'
            )
            + "[dim]Recordings made with record() are in ./epi-recordings/ (list them: epi ls).[/dim]\n"
            + "[dim]Browser check (no install, device-local): https://epilabs.org/verify[/dim]"
        )
        _handle_verification_error(
            message=f"File not found: {epi_file}",
            json_output=json_output,
            console_message=tip,
            error_type="file_not_found",
        )

    # --expect-policy: the sealed rulebook must fingerprint-match (offline).
    # "Given" means not None: an empty/whitespace-only value (e.g. an unset
    # CI variable expanded into the flag) must FAIL, never silently skip.
    if expect_policy is not None:
        from epi_core.policy import normalize_fingerprint, policy_fingerprint_hex

        if not normalize_fingerprint(expect_policy):
            _handle_verification_error(
                message="--expect-policy was given but empty",
                json_output=json_output,
                console_message="[red][FAIL] --expect-policy was given but empty.[/red]",
                error_type="policy_fingerprint_mismatch",
                report_out=report_out,
                epi_file=epi_file,
            )

        try:
            _sealed_policy = EPIContainer.read_member_json(epi_file, "policy.json")
        except Exception:
            _sealed_policy = None
        if not isinstance(_sealed_policy, dict) or not _sealed_policy:
            _handle_verification_error(
                message="--expect-policy given but no policy.json is sealed in this file",
                json_output=json_output,
                console_message="[red][FAIL] --expect-policy: no sealed rulebook (policy.json) in this file.[/red]",
                error_type="policy_fingerprint_mismatch",
                report_out=report_out,
                epi_file=epi_file,
            )
        if _sealed_policy.get("auto_generated") is True or _sealed_policy.get("policy_id") == "epi.auto":
            # Sealed without a user epi_policy.json: policy.json holds only
            # EPI's automatic checks, which are not a fingerprintable user
            # rulebook. Always fail, whatever fingerprint was passed.
            _handle_verification_error(
                message="no user rulebook sealed (automatic policy only)",
                json_output=json_output,
                console_message=(
                    "[red][FAIL] --expect-policy: this file was not graded against a rulebook of yours. "
                    "It only has EPI's automatic checks (no epi_policy.json was present when it was "
                    "sealed), so it cannot match a rulebook fingerprint.[/red]"
                ),
                error_type="policy_fingerprint_mismatch",
                report_out=report_out,
                epi_file=epi_file,
            )
        try:
            _actual_hex = policy_fingerprint_hex(_sealed_policy)
        except Exception as _exc:
            # Never dump the raw (multiline, markup-bearing) exception: show
            # at most the first validation error, escaped, on a dim line.
            _first_error = ""
            try:
                _errs = _exc.errors()  # pydantic ValidationError
                if _errs:
                    _e0 = _errs[0]
                    _loc = ".".join(str(p) for p in _e0.get("loc", ())) or "rulebook"
                    _first_error = f"{_loc}: {_e0.get('msg', '')}"
            except Exception:
                pass
            if not _first_error:
                _first_error = str(_exc).strip().splitlines()[0] if str(_exc).strip() else "invalid rulebook"
            _console_lines = (
                "[red][FAIL] --expect-policy: the sealed rulebook is not a valid rulebook, "
                "so it cannot be fingerprinted.[/red]\n"
                f"[dim]{_rich_escape(_first_error, 200)}[/dim]"
            )
            _handle_verification_error(
                message=f"sealed rulebook could not be fingerprinted: {_exc}",
                json_output=json_output,
                console_message=_console_lines,
                error_type="policy_fingerprint_mismatch",
                report_out=report_out,
                epi_file=epi_file,
            )
        if normalize_fingerprint(_actual_hex) != normalize_fingerprint(expect_policy):
            _handle_verification_error(
                message="sealed rulebook fingerprint does not match --expect-policy",
                json_output=json_output,
                console_message=(
                    "[red][FAIL] --expect-policy: sealed rulebook fingerprint does not match.[/red]\n"
                    f"[dim]Expected: {_rich_escape(expect_policy, 200)}\nActual:   {_actual_hex}[/dim]"
                ),
                error_type="policy_fingerprint_mismatch",
                report_out=report_out,
                epi_file=epi_file,
            )
        if not json_output:
            console.print("[green][OK][/green] Sealed rulebook fingerprint matches --expect-policy")

    # Initialize verification state
    manifest = None
    integrity_ok = False
    signature_valid = None
    signer_name = None
    mismatches = {}
    review_report = None
    # The human-approval audit, computed once and reused: strict completeness
    # needs it (a signed approval answers the request it names) and so does the
    # human-approval report further down.
    _human_cached = None
    # QA-011: offline by default. Network identity checks (DID:WEB, remote
    # registry) happen only with --online / EPI_VERIFY_ONLINE=1, and never
    # under strict. --offline wins over --online when both are given.
    _online_effective = (
        (online or os.environ.get("EPI_VERIFY_ONLINE", "").strip().lower() in ("1", "true", "yes", "on"))
        and not offline
    )
    registry = TrustRegistry(online=_online_effective)
    # WP-SEC-4: strict is always local-only — no network at all. A remote
    # listing can never satisfy a strict identity requirement.
    registry.offline = (
        not _online_effective or bool(strict) or policy == VerificationPolicy.STRICT
    )

    try:
        # ========== STEP 1: STRUCTURAL VALIDATION ==========
        if verbose:
            console.print("\n[bold]Step 1: Structural Validation[/bold]")

        # Read manifest (validates ZIP format and mimetype)
        try:
            manifest = EPIContainer.read_manifest(epi_file)
            if verbose:
                console.print("  [green][OK][/green] Valid ZIP format")
                console.print("  [green][OK][/green] Valid mimetype")
                console.print("  [green][OK][/green] Valid manifest schema")

            _warn_legacy_canonicalizer_dispatch(getattr(manifest, "spec_version", None))

            # Version compatibility check
            supported_versions = [get_version()]
            if manifest.spec_version not in supported_versions:
                if verbose:
                    console.print(
                        f"  [yellow]![/yellow] Unsupported spec_version "
                        f"'{manifest.spec_version}' (supported: {supported_versions})"
                    )
                # We still continue but this can be checked by policy later
        except Exception as e:
            _has_sig = False
            try:
                _has_sig = bool(
                    json.loads(EPIContainer.read_member_bytes(epi_file, "manifest.json")).get("signature")
                )
            except Exception:
                pass
            _handle_verification_error(
                message=f"Structural validation failed: {e}",
                json_output=json_output,
                console_message=f"[red][FAIL] Structural validation failed:[/red] {e}",
                error_type="structural_validation_failed",
                has_signature=_has_sig,
                report_out=report_out,
                epi_file=epi_file,
            )

        # ========== STEP 2: INTEGRITY CHECKS (Facts) ==========
        if verbose:
            console.print("\n[bold]Step 2: Integrity Checks (Facts)[/bold]")

        integrity_ok, mismatches = EPIContainer.verify_integrity(epi_file)

        if verbose:
            # Coverage honesty: name what integrity does NOT cover. Review
            # files are mutable-by-design, SCITT receipts are verified
            # cryptographically (not by file hash), and an unsigned
            # manifest vouches for its own file list.
            try:
                import zipfile as _zf

                with EPIContainer._payload_zip_path(epi_file) as _payload:
                    with _zf.ZipFile(_payload, "r") as _z:
                        _names = [n for n in _z.namelist() if not n.endswith("/")]
                _reviews = [n for n in _names if n == "review.json" or n == "review_index.json" or n.startswith("reviews/")]
                _scitt = [n for n in _names if n.startswith("artifacts/scitt/")]
                if _reviews:
                    console.print(
                        f"  [yellow]![/yellow] {len(_reviews)} review file(s) exempt from "
                        "file hashes (additive, verified via review ledger instead)"
                    )
                if _scitt:
                    console.print(
                        f"  [yellow]![/yellow] {len(_scitt)} SCITT file(s) exempt from "
                        "file hashes (verified via receipt instead)"
                    )
            except Exception:
                pass
            if manifest.signature is None:
                console.print(
                    "  [yellow]![/yellow] Unsigned artifact: manifest.json vouches for "
                    "its own file list — hashes prove self-consistency, not authorship"
                )

        if verbose:
            poly_ok, poly_detail = EPIContainer.verify_polyglot_viewer(epi_file)
            if not poly_ok:
                console.print(f"  [red][FAIL][/red] Polyglot viewer: {poly_detail}")
            elif poly_detail and "legacy" in poly_detail:
                console.print(f"  [yellow]![/yellow] Polyglot viewer: {poly_detail}")
            elif "__polyglot_viewer__" not in mismatches:
                console.print("  [green][OK][/green] Polyglot viewer HTML integrity verified")

        # ========== STEP 3: FORENSIC AUDIT (Facts) ==========
        # Moved forward as these are objective 'facts'
        if verbose:
            console.print("\n[bold]Step 3: Forensic Audit (Facts)[/bold]")
        sequence_ok = True
        completeness_ok = True
        steps_hash_ok = True
        chain_ok = True
        chain_breaks = []
        chain_present = True
        seq_comp_gaps = []
        event_audit: dict = {}
        step_count_ok = True  # AUD-CO-02: safe default for old artifacts
        step_count_legacy_miscount = False
        _steps_raw_bytes: bytes | None = None
        steps: list[dict] = []
        actual_step_count = 0
        claimed_step_count = manifest.total_steps
        audit_result = {}

        try:
            import hashlib as _hashlib

            steps = EPIContainer.read_steps(epi_file)
            spec_ver = getattr(manifest, "spec_version", None) if manifest else None
            chain_ok, chain_breaks = _verify_step_chain(steps, spec_version=spec_ver)
            chain_present = _chain_links_present(steps)
            if steps:

                    # 1. Index Sequence Audit (Monotonicity, anchored at 0).
                    # A truncated prefix ([5,6,7]) is monotonic but not complete.
                    indices = [s.get("index", 0) for s in steps]
                    sequence_ok = (
                        (indices[0] == 0)
                        and all(indices[i] == indices[i - 1] + 1 for i in range(1, len(indices)))
                        if indices
                        else True
                    )

                    # 2. Timestamp Monotonicity Audit
                    # Check both OTel-style ns and standard ISO timestamps
                    times = []
                    for s in steps:
                        t_ns = s.get("content", {}).get("timestamp_ns")
                        if t_ns is not None:
                            times.append(t_ns)
                        else:
                            # Fallback to ISO timestamp string comparison (safe for monotonicity)
                            times.append(s.get("timestamp", ""))

                    is_time_monotonic = (
                        all(times[i] >= times[i - 1] for i in range(1, len(times)))
                        if times
                        else True
                    )
                    sequence_ok = sequence_ok and is_time_monotonic

                    # 3. Semantic Completeness Audit
                    # Only applies to guardrails-style recordings; passes when none present.
                    iteration_steps = [
                        s for s in steps if s.get("content", {}).get("subtype") == "guardrails"
                    ]
                    completeness_ok = len(iteration_steps) == 0 or all(
                        len(s.get("content", {}).get("validators", [])) > 0 for s in iteration_steps
                    )

                    # AUD-CO-01: Step Sequence Completeness Audit. A person signs
                    # off after sealing, so a bound human-signed approval answers
                    # the request it names — otherwise an honest run (no
                    # self-reported response) fails its own strict check.
                    if _human_cached is None:
                        try:
                            from epi_core.review import verify_human_approvals

                            _human_cached = verify_human_approvals(epi_file)
                        except Exception:
                            _human_cached = None
                    _answered_ids, _case_level_answered = _human_answered_approval_ids(
                        _human_cached
                    )
                    event_audit = audit_event_sequence(
                        steps,
                        answered_approval_ids=_answered_ids,
                        case_level_answered=_case_level_answered,
                    )
                    seq_comp_ok = compatibility_completeness_ok(event_audit)
                    seq_comp_gaps = list(event_audit.get("gaps") or [])
                    completeness_ok = completeness_ok and seq_comp_ok
                    # An approval request has no in-run answer by design. Say
                    # what is actually happening instead of "missing a
                    # response", which reads like lost evidence.
                    try:
                        from epi_core.trust import _pending_approval_only

                        if _pending_approval_only({"event_audit": event_audit}):
                            actions = []
                            for item in event_audit.get("missing_terminals") or []:
                                idx = item.get("index") if isinstance(item, dict) else None
                                content = (
                                    steps[idx].get("content")
                                    if isinstance(idx, int) and 0 <= idx < len(steps)
                                    else None
                                )
                                action = (
                                    content.get("action")
                                    if isinstance(content, dict)
                                    else None
                                )
                                if action:
                                    actions.append(f"for '{action}'")
                            detail = (" " + ", ".join(actions)) if actions else ""
                            seq_comp_gaps = [
                                f"awaiting human approval{detail} (the agent does "
                                "not answer its own approval request)"
                            ]
                    except Exception:
                        pass

                    # 4. Steps Hash Verification
                    execution_data = {}
                    try:
                        execution_data = EPIContainer.read_member_json(epi_file, "execution.json")
                    except Exception:
                        execution_data = {}  # unreadable: fall back to the signed manifest.trust steps_hash below

                    claimed_hash = execution_data.get("steps_hash") or (manifest.trust or {}).get(
                        "steps_hash"
                    )
                    if claimed_hash:
                        _steps_raw_bytes = EPIContainer.read_member_bytes(epi_file, "steps.jsonl")
                        actual_hash = _hashlib.sha256(_steps_raw_bytes).hexdigest()
                        steps_hash_ok = actual_hash == claimed_hash

                    # 5. prev_hash chain: dispatched above even when steps is empty

                                        # 5.5 AUD-CO-05: Verification Class Classification
                    # Classify steps as recomputable (deterministic, verifiable by re-execution)
                    # or attested_only (non-deterministic, must trust the recorder).
                    recomputable_count = 0
                    attested_count = 0
                    for s in steps:
                        vc = s.get("verification_class") if isinstance(s, dict) else None
                        if not vc and isinstance(s, dict):
                            vc = (s.get("content") or {}).get("verification_class")
                        if vc == "recomputable":
                            recomputable_count += 1
                        elif vc == "attested_only":
                            attested_count += 1
                    unclassified_count = len(steps) - recomputable_count - attested_count
                    if recomputable_count + attested_count > 0:
                        vc_summary = f"{recomputable_count} recomputable, {attested_count} attested"
                        if unclassified_count > 0:
                            vc_summary += f", {unclassified_count} unclassified"
                    else:
                        vc_summary = "not classified"
                    audit_result["verification_class"] = {
                        "status": "not_classified" if (recomputable_count + attested_count == 0) else "classified",
                        "recomputable": recomputable_count,
                        "attested_only": attested_count,
                        "unclassified": unclassified_count,
                        "summary": vc_summary,
                    }

                    # 6. AUD-CO-02: Step Count Attestation
                    # Compare actual step count against the signed manifest.total_steps.
                    # Only checked when the manifest has total_steps set (new artifacts).
                    # Old artifacts without total_steps are silently skipped.
                    claimed_step_count = manifest.total_steps
                    actual_step_count = len(steps)
                    if claimed_step_count is not None:
                        step_count_ok = actual_step_count == claimed_step_count
                        if not step_count_ok and steps_hash_ok:
                            # Legacy miscount (pre-QA-009 writers): the signed
                            # total_steps was computed with str.splitlines(),
                            # which also splits on U+2028/U+2029/U+0085 inside
                            # step text. steps.jsonl is hash-covered above, so
                            # the legacy count is a fixed function of signed
                            # bytes — accepting an exact match cannot hide
                            # added/removed steps.
                            if _steps_raw_bytes is None:
                                _steps_raw_bytes = EPIContainer.read_member_bytes(
                                    epi_file, "steps.jsonl"
                                )
                            _legacy_count = sum(
                                1
                                for _l in _steps_raw_bytes.decode(
                                    "utf-8", errors="replace"
                                ).splitlines()
                                if _l.strip()
                            )
                            if _legacy_count == claimed_step_count:
                                step_count_ok = True
                                step_count_legacy_miscount = True

        except Exception as _e:
            # Fail closed. A forensic pass that could not run is not a pass:
            # leaving chain_ok/step_count_ok at their optimistic defaults
            # would let a malformed steps.jsonl verify cleanly.
            if not json_output:
                console.print(
                    f"  [yellow]![/yellow] Forensic audit failed (fail-closed): {_e}"
                )
            chain_ok = False
            step_count_ok = False
            completeness_ok = False
            steps_hash_ok = False
            chain_breaks = [f"forensic audit could not run: {_e}"]
            seq_comp_gaps = [f"forensic audit could not run: {_e}"]

        if not event_audit:
            # No audited lifecycle events (or the step block could not read
            # them). Still report the honest status rather than implying a
            # completeness result we did not compute.
            event_audit = audit_event_sequence(steps)

        integrity_ok = integrity_ok and steps_hash_ok and chain_ok and step_count_ok

        if verbose:
            if chain_ok and not chain_breaks:
                console.print("  [green][OK][/green] prev_hash chain verified")
            elif chain_breaks:
                for cb in chain_breaks:
                    console.print(f"  [red][FAIL][/red] Chain broken: {cb}")
            else:
                console.print(
                    "  [yellow]![/yellow] Chain check skipped (old artifact or malformed)"
                )

            # Report sequence completeness
            if completeness_ok and not seq_comp_gaps:
                console.print("  [green][OK][/green] Step sequence completeness verified")
            elif seq_comp_gaps:
                for gap in seq_comp_gaps:
                    console.print(f"  [red][FAIL][/red] Sequence incomplete: {gap}")

            # Report step count check
            if manifest.total_steps is not None:
                if step_count_legacy_miscount:
                    console.print(
                        f"  [green][OK][/green] Step count verified: "
                        f"{actual_step_count} steps (the manifest says {claimed_step_count} "
                        f"because an older EPI version counted lines containing "
                        f"U+2028/U+2029 twice)"
                    )
                elif step_count_ok:
                    console.print(
                        f"  [green][OK][/green] Step count verified: "
                        f"{actual_step_count} of {claimed_step_count} steps present"
                    )
                else:
                    console.print(
                        f"  [red][FAIL][/red] Step count mismatch: "
                        f"manifest says {claimed_step_count}, found {actual_step_count}"
                    )

        # ========== STEP 4: AUTHENTICITY CHECKS (Trust) ==========
        if verbose:
            console.print("\n[bold]Step 4: Authenticity Checks (Trust)[/bold]")

        signature_valid, signer_name, sig_message = verify_embedded_manifest_signature(manifest)

        # ========== STEP 4.5: TRANSPARENCY CHECKS (SCITT) ==========
        transparency_ok: bool | None = None
        scitt_service_trusted = False
        scitt_service_name: str | None = None
        scitt_info = (manifest.governance or {}).get("scitt") if manifest.governance else None
        if scitt_info:
            if verbose:
                console.print("\n[bold]Step 4.5: Transparency Checks (SCITT)[/bold]")
            try:
                from epi_core.scitt import verify_scitt_statement

                stmt_path = scitt_info.get("statement_path", "artifacts/scitt/statement.cbor")
                rcpt_path = scitt_info.get("receipt_path", "artifacts/scitt/receipt.cbor")

                statement_bytes: bytes | None = None
                receipt_bytes: bytes | None = None
                # Use EPIContainer.read_member_bytes for container-format safety
                try:
                    statement_bytes = EPIContainer.read_member_bytes(epi_file, stmt_path)
                except (ValueError, KeyError):
                    statement_bytes = None
                try:
                    receipt_bytes = EPIContainer.read_member_bytes(epi_file, rcpt_path)
                except (ValueError, KeyError):
                    receipt_bytes = None
                if statement_bytes is None:
                    raise Exception(f"SCITT statement not found in archive: {stmt_path}")
                if receipt_bytes is None:
                    raise Exception(f"SCITT receipt not found in archive: {rcpt_path}")

                # Verify statement against manifest (structure + payload hash)
                verify_scitt_statement(statement_bytes, manifest, public_key_bytes=None)

                # Verify receipt signature against the *pinned* service key.
                # No fetch: a service the verifier has not pinned with
                # `epi scitt trust` is NOT CHECKED (transparency_ok stays
                # None), never verified from a key the file's author chose.
                _scitt_url = scitt_info.get("service_url")
                if _scitt_url and str(_scitt_url).strip().lower() != "local":
                    from epi_core.scitt_trust import pinned_scitt_service

                    _pinned_entry = pinned_scitt_service(_scitt_url)
                    if _pinned_entry is not None:
                        scitt_service_trusted = True
                        scitt_service_name = _pinned_entry.get("name")
                service_pub_key = _pinned_scitt_service_key(_scitt_url)
                if service_pub_key:
                    try:
                        from epi_core.scitt import verify_scitt_receipt
                        verify_scitt_receipt(receipt_bytes, statement_bytes, service_pub_key)
                        transparency_ok = True
                        if verbose:
                            console.print("  [green][OK][/green] SCITT receipt cryptographically verified")
                    except Exception as exc:
                        # A local receipt is signed by the issuing machine's
                        # own service key; on any other machine it simply
                        # cannot be checked (unknown), not proven invalid.
                        _is_local = str(scitt_info.get("service_url") or "").lower() == "local"
                        transparency_ok = None if _is_local else False
                        if verbose:
                            console.print(f"  [red][FAIL][/red] SCITT receipt signature invalid: {exc}")
                else:
                    # No pinned (or local) key: structural shape alone is NOT
                    # proof. Report unknown (None, NOT CHECKED) so callers
                    # cannot mistake it for a cryptographic verification.
                    receipt = cbor2.loads(receipt_bytes)
                    if isinstance(receipt, cbor2.CBORTag) and receipt.tag == 18:
                        transparency_ok = None
                        if verbose:
                            console.print("  [yellow][WARN][/yellow] SCITT receipt NOT CHECKED (service not pinned here; epi scitt trust <service>)")
                    else:
                        transparency_ok = False

                if verbose:
                    if transparency_ok is True:
                        console.print("  [green][OK][/green] SCITT receipt cryptographically verified")
                    elif transparency_ok is None:
                        console.print("  [yellow][WARN][/yellow] SCITT transparency unverified (receipt present, no service key)")
                    else:
                        console.print("  [red][FAIL][/red] SCITT receipt invalid")
            except Exception as exc:
                transparency_ok = False
                if verbose:
                    console.print(f"  [yellow][WARN][/yellow] SCITT verification failed: {exc}")

        
        # ========== STEP 4.75: ANNEX IV COMPLIANCE CHECK ==========
        annex_iv_ok = True
        try:
            annex_members = [m for m in EPIContainer.list_members(epi_file) if m.startswith("artifacts/annex_iv/")]
            if annex_members:
                if verbose:
                    console.print("\n[bold]Step 4.75: Annex IV Compliance[/bold]")
                for am in annex_members:
                    sig = EPIContainer.read_member_text(epi_file, am)
                    data = json.loads(sig)
                    appr = data.get("approval",{})
                    if appr.get("signature"):
                        parts = appr["signature"].split(":",2)
                        if len(parts)==3 and parts[0]=="ed25519":
                            ac = {k:v for k,v in appr.items() if k!="signature"}
                            cd = dict(data); cd["approval"] = ac; cd.pop("signature",None)
                            can = json.dumps(cd, sort_keys=True, separators=(",",":"), default=str)
                            try:
                                from epi_core.keys import KeyManager
                                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
                                pb = KeyManager().load_public_key(parts[1])
                                ed = Ed25519PublicKey.from_public_bytes(pb)
                                ed.verify(bytes.fromhex(parts[2]), can.encode("utf-8"))
                                if verbose:
                                    color = "green"
                                    console.print(f"  [green][OK][/green] Signed: {am}")
                            except Exception:
                                annex_iv_ok = False
                                if verbose:
                                    console.print(f"  [red][FAIL][/red] Invalid signature: {am}")
                        else:
                            annex_iv_ok = False
                            if verbose:
                                console.print(f"  [red][FAIL][/red] Bad signature format: {am}")
                    else:
                        if verbose:
                            console.print(f"  [yellow][INFO][/yellow] Unsigned: {am}")
        except Exception as exc:
            annex_iv_ok = False
            if verbose:
                console.print(f"  [red][FAIL][/red] Annex IV check error: {exc}")
        if annex_iv_ok and verbose:
            console.print(f"  [green]All Annex IV sections validated.[/green]")

        # Sealed payload completeness (not capture completeness).
        # true = recorder truncated before seal → fail.
        # None = artifact sealed through 4.4.1; may have truncated strings at 2000 chars → warn.
        # false = this seal asserts full step payloads.
        content_truncated = manifest.content_truncated
        integrity_ok = sealed_payload_gate(manifest, integrity_ok)
        if content_truncated is True:
            if verbose:
                console.print(
                    "  [red][FAIL][/red] Manifest content_truncated=true — "
                    "step payloads were shortened before seal"
                )
        elif content_truncated is None:
            if verbose:
                console.print(
                    "  [yellow][WARN][/yellow] Manifest has no content_truncated field — "
                    "artifacts sealed through 4.4.1 may have truncated step strings at 2000 characters. "
                    "Do not treat those payloads as complete."
                )
        elif verbose:
            console.print(
                "  [green][OK][/green] content_truncated=false — sealed step payloads are full "
                "(viewer previews may still shorten display)"
            )

        # ========== STEP 5: CREATE REPORT & APPLY POLICY ==========
        forensic_reason: str | None = None
        if not completeness_ok and seq_comp_gaps:
            forensic_reason = seq_comp_gaps[0]
        elif not chain_ok and chain_breaks:
            forensic_reason = chain_breaks[0]
        elif not sequence_ok:
            forensic_reason = "step sequence invalid"
        elif not completeness_ok:
            forensic_reason = "step sequence incomplete (e.g. tool.call without tool.response)"
        elif content_truncated is True:
            forensic_reason = "manifest content_truncated=true (payload shortened before seal)"

        # Human-facing strings stay out of the report schema: facts carries the
        # structured findings, facts.completeness_gaps carries the messages.
        # (A "step N" string inside an unrelated warning would collide with the
        # CLI/viewer parity contract that step references are findings only.)
        event_audit_facts = {
            key: value
            for key, value in event_audit.items()
            if key not in ("gaps", "warnings")
        }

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
            chain_present=chain_present,
            transparency_ok=transparency_ok,
            scitt_service_trusted=scitt_service_trusted,
            scitt_service_name=scitt_service_name,
            completeness_gaps=seq_comp_gaps,
            forensic_reason=forensic_reason,
            event_audit=event_audit_facts,
            step_count_legacy_miscount=step_count_legacy_miscount,
        )

        # ========== STEP 4.8: CAPTURE MANIFEST (Feature 1) ==========
        # Machine-readable scope declaration; absent on pre-v artifacts.
        _cap_manifest: dict | None = None
        _cap_downgrade_n = 0
        try:
            _cap_manifest = EPIContainer.read_member_json(epi_file, "artifacts/manifest.json")
        except Exception:
            _cap_manifest = None
        if isinstance(_cap_manifest, dict):
            try:
                _cap_downgrade_n = len(_cap_manifest.get("fail_open_events") or [])
            except Exception:
                _cap_downgrade_n = 0
            report["capture_manifest"] = _cap_manifest
            report["capture_manifest_present"] = True
            report["enforcement_downgraded"] = _cap_downgrade_n > 0
            report["enforcement_downgrade_count"] = _cap_downgrade_n
            if _cap_downgrade_n > 0:
                # Top-line warning-level flag — never render identically to fully-enforced.
                report["summary"]["integrity"] = (
                    f"VERIFIED (enforcement downgraded for {_cap_downgrade_n} events)"
                    if integrity_ok else report["summary"].get("integrity", "FAILED")
                )
        else:
            report["capture_manifest"] = None
            report["capture_manifest_present"] = False
            report["enforcement_downgraded"] = False
            report["enforcement_downgrade_count"] = 0

        # P1: declared capture scope vs observed evidence. Disclosure, not proof:
        # a declared surface that was never observed means the declaration was
        # broader than the run, not that evidence was lost.
        from epi_core.capture_scope import assess_capture_scope

        report["facts"]["capture_scope"] = assess_capture_scope(
            _cap_manifest if isinstance(_cap_manifest, dict) else None,
            getattr(manifest, "spec_version", None),
        )
        if verbose:
            _sc = report["facts"]["capture_scope"]
            if _sc.get("status") == "declared":
                _verdict = _sc.get("verdict")
                _declared = _sc.get("declared") or []
                if _verdict == "consistent_with_declaration":
                    console.print(
                        f"  [green][OK][/green] Capture scope satisfied "
                        f"({len(_declared)} declared surface(s) all observed)"
                    )
                elif _verdict == "declaration_unmet":
                    _missing = ", ".join(_sc.get("declared_not_observed") or [])
                    console.print(
                        "  [yellow][WARN][/yellow] Capture scope declared but not "
                        f"observed: {_missing}"
                    )
                elif _verdict == "declaration_not_instrumented":
                    _missing = ", ".join(_sc.get("declared_not_activated") or [])
                    console.print(
                        "  [yellow][WARN][/yellow] Capture scope declared but not "
                        f"instrumented in this run: {_missing}"
                    )
                else:
                    console.print(
                        "  [yellow][WARN][/yellow] Capture scope declared; "
                        f"assessment: {_verdict}"
                    )
            else:
                console.print(
                    "  [yellow]![/yellow] Capture scope not declared "
                    "(coverage unknown)"
                )
        if verbose:
            if _cap_manifest is None:
                console.print(
                    "  [yellow]![/yellow] No capture manifest (pre-v artifact, scope undeclared)"
                )
            else:
                _cp = _cap_manifest.get("capture_path", "unknown")
                _ce = _cap_manifest.get("gateway_enforcement", "not_applicable")
                console.print(f"  [green][OK][/green] Capture manifest: path={_cp} enforcement={_ce}")
                if _cap_downgrade_n > 0:
                    console.print(
                        f"  [yellow][WARN][/yellow] INTEGRITY: VERIFIED "
                        f"(enforcement downgraded for {_cap_downgrade_n} events)"
                    )

        # ========== STEP 4.9: FORWARD-SECURE CHECKPOINTS (Feature 2) ==========
        _cp_ok = True
        _cp_messages: list[str] = []
        _cp_records: list[dict] = []
        try:
            _tsa_roots = _tsa_trust_roots(tsa_root)
        except Exception:
            _tsa_roots = []
        try:
            from epi_core.checkpoints import verify_checkpoints

            _cp_ok, _cp_messages, _cp_records = verify_checkpoints(
                epi_file, steps, trust_roots=_tsa_roots
            )
        except Exception as _cp_err:
            _cp_ok = False
            _cp_messages = [f"checkpoint verification error: {_cp_err}"]
            _cp_records = []
        report["checkpoints"] = {
            "ok": _cp_ok,
            "messages": _cp_messages,
            "count": len(_cp_records),
        }
        if not _cp_ok:
            integrity_ok = False
            # Specific message matters — never a generic failure alone.
            # Keep facts/report consistent: the local integrity_ok feeds nothing
            # else after report creation, so update the report fields directly.
            for _key in ("facts",):
                try:
                    report[_key]["integrity_ok"] = False
                    report[_key]["chain_ok"] = False
                except Exception as exc:
                    _fail_closed(report, f"integrity flag update: {exc}")
            try:
                report["integrity_ok"] = False
            except Exception as exc:
                _fail_closed(report, f"integrity flag update: {exc}")
            try:
                report["summary"]["integrity"] = _cp_messages[0] if _cp_messages else "FAILED"
            except Exception:
                pass
        if verbose:
            if _cp_records:
                console.print(
                    f"  [green][OK][/green] Checkpoints: {len(_cp_records)} record(s) present"
                    if _cp_ok else
                    f"  [red][FAIL][/red] Checkpoints: {len(_cp_records)} record(s), issues found"
                )
                for _m in _cp_messages:
                    if _m.startswith("CHECKPOINT TIMESTAMP UNVERIFIED"):
                        console.print(f"  [yellow][WARN][/yellow] {_m}")
                    else:
                        console.print(f"  [red][FAIL][/red] {_m}")
            else:
                console.print("  [dim]Checkpoints: none (seal-time notarization only)[/dim]")

        # ========== STEP 4.9b: CAPTURE-TIME CHECKPOINTS (gateway exports) ==========
        # Raw-event chain from artifacts/capture/events.jsonl vs capture
        # checkpoints. Old exports and SDK seals carry no capture evidence
        # and pass vacuously with their prior verdicts.
        _cc_ok = True
        _cc_messages: list[str] = []
        _cc_records: list[dict] = []
        try:
            from epi_core.case_store import verify_capture_checkpoints

            _cc_ok, _cc_messages, _cc_records = verify_capture_checkpoints(
                epi_file, trust_roots=_tsa_roots
            )
        except Exception as _cc_err:
            _cc_ok = False
            _cc_messages = [f"capture checkpoint verification error: {_cc_err}"]
            _cc_records = []
        report["capture_checkpoints"] = {
            "ok": _cc_ok,
            "messages": _cc_messages,
            "count": len(_cc_records),
        }
        if not _cc_ok:
            integrity_ok = False
            try:
                report["facts"]["integrity_ok"] = False
                report["facts"]["chain_ok"] = False
            except Exception as exc:
                _fail_closed(report, f"integrity flag update: {exc}")
            try:
                report["integrity_ok"] = False
            except Exception as exc:
                _fail_closed(report, f"integrity flag update: {exc}")
            try:
                report["summary"]["integrity"] = _cc_messages[0] if _cc_messages else "FAILED"
            except Exception:
                pass
        if verbose:
            if _cc_records:
                console.print(
                    f"  [green][OK][/green] Capture checkpoints: {len(_cc_records)} record(s) present"
                    if _cc_ok else
                    f"  [red][FAIL][/red] Capture checkpoints: {len(_cc_records)} record(s), issues found"
                )
                for _m in _cc_messages:
                    if _m.startswith("CAPTURE TIMESTAMP UNVERIFIED"):
                        console.print(f"  [yellow][WARN][/yellow] {_m}")
                    else:
                        console.print(f"  [red][FAIL][/red] {_m}")
            else:
                console.print("  [dim]Capture checkpoints: none (not a gateway export)[/dim]")
        # ========== STEP 4.95: RFC 3161 TIMESTAMP VALIDATION ==========
        # Offline validation of seal-time and checkpoint tokens against pinned
        # TSA roots. Old artifacts (no imprint_scheme) report legacy/presence
        # only and never change the decision.
        try:
            _timestamps = _build_timestamps_block(epi_file, manifest, _cp_records, tsa_root)
        except Exception as _ts_err:
            _timestamps = {
                "seal": [],
                "checkpoints": [],
                "earliest_verified": None,
                "statement": "timestamps not evaluated in this report",
                "clock_warning": None,
            }
            if verbose:
                console.print(f"  [yellow]![/yellow] Timestamp validation skipped: {_ts_err}")
        report["timestamps"] = _timestamps
        try:
            report["facts"]["timestamp_verified"] = bool(
                any(e.get("status") == "valid" for e in _timestamps.get("seal", []))
                or any(c.get("status") == "valid" for c in _timestamps.get("checkpoints", []))
            )
        except Exception:
            pass
        # Update timestamp_key_bound now that we have the evaluated block.
        # key_binding: "key-bound" | "contents-only" | "none"
        try:
            _kb = _timestamps.get("key_binding", "none")
            if _kb == "key-bound":
                report["facts"]["timestamp_key_bound"] = True
            elif _kb == "contents-only":
                report["facts"]["timestamp_key_bound"] = False
            else:
                report["facts"]["timestamp_key_bound"] = None
        except Exception:
            pass

        # ========== STEP 4.96: SIGNED RELEASE RECORD ==========
        # Compare the decision with the release it names. Display/JSON only
        # unless --require-release turns a mismatch into a failure.
        try:
            report["release"] = _check_release_report(
                epi_file,
                manifest,
                release=release,
                release_dir=release_dir,
                min_approvals=min_approvals,
                witness_log=witness_log,
            )
            report["release"]["requested"] = bool(
                release or release_dir or require_release
            )
        except Exception as _rel_err:
            report["release"] = {
                "status": "verification_failed",
                "present": True,
                "detail": f"release check crashed: {_rel_err}",
            }

        # ========== STEP 4.97: PRE-ACTION APPROVAL ==========
        try:
            report["pre_action_approval"] = _check_pre_action_approval(
                epi_file, manifest, witness_log
            )
            report["pre_action_approval"]["requested"] = bool(
                require_pre_action_approval
            )
            if report["pre_action_approval"]["requests"]:
                _hint, _own_seal = _team_pin_hint(epi_file, getattr(manifest, "public_key", None))
                if _hint:
                    report["pre_action_approval"]["pin_hint"] = _hint
                    report["pre_action_approval"]["pin_hint_covers_signer"] = _own_seal
        except Exception as _pre_err:
            # An unfinished check is a problem to show, not a file without approvals.
            _pre_detail = f"the approval check could not finish ({_pre_err})"
            report["pre_action_approval"] = {
                "status": "error",
                "requests": [{"status": "approval_unreadable", "findings": [_pre_detail]}],
                "problems": 1,
                "detail": _pre_detail,
                "requested": bool(require_pre_action_approval),
            }

        # Apply the selected governance policy
        active_policy = VerificationPolicy.STRICT if strict else policy
        apply_policy(report, active_policy)
        # Preserve checkpoint failure through policy application.
        if not _cp_ok:
            try:
                report["decision"]["status"] = "FAIL"
                _rs = report["decision"].get("reason", "")
                _cp_first = _cp_messages[0] if _cp_messages else "checkpoint verification failed"
                if _cp_first not in _rs:
                    report["decision"]["reason"] = f"{_rs} {_cp_first}".strip()
            except Exception as exc:
                _fail_closed(report, f"checkpoint failure: {exc}")
        # Preserve capture-checkpoint failure the same way.
        if not _cc_ok:
            try:
                report["decision"]["status"] = "FAIL"
                _rs = report["decision"].get("reason", "")
                _cc_first = _cc_messages[0] if _cc_messages else "capture checkpoint verification failed"
                if _cc_first not in _rs:
                    report["decision"]["reason"] = f"{_rs} {_cc_first}".strip()
            except Exception as exc:
                _fail_closed(report, f"capture checkpoint failure: {exc}")
        # Signed release: MATCHES never changes a verdict. A mismatch is a
        # warning by default and a FAIL with --require-release (one consistent
        # exit-code rule for drift, undeclared, unapproved, after-use, etc.).
        _rel_status = str((report.get("release") or {}).get("status") or "")
        if _rel_status and _rel_status != "match":
            try:
                if _rel_status == "not_declared":
                    if require_release:
                        report["decision"]["status"] = "FAIL"
                        report["decision"]["reason"] = (
                            "no signed release was declared for this decision "
                            "(--require-release)"
                        )
                elif require_release:
                    report["decision"]["status"] = "FAIL"
                    report["decision"]["reason"] = (
                        f"release check: {(report.get('release') or {}).get('detail') or _rel_status}"
                    )
                elif report["decision"].get("status") == "PASS":
                    report["decision"]["status"] = "WARN"
                    report["decision"]["reason"] = (
                        f"release check: {(report.get('release') or {}).get('detail') or _rel_status}"
                    )
            except Exception as exc:
                _fail_closed(report, f"release check: {exc}")
        # Pre-action approval: only an independent, non-colocated approval that
        # precedes the action is clean. Default WARN; FAIL with the flag.
        _pre = report.get("pre_action_approval") or {}
        _pre_requests = _pre.get("requests") or []
        _pre_bad = [
            item
            for item in _pre_requests
            if item.get("status") not in _PRE_ACTION_CLEAN
        ]
        _pre_colocated = [
            item for item in _pre_requests if item.get("approver_key_colocated")
        ]
        _pre_chain_only = [
            item
            for item in _pre_requests
            if item.get("status") in ("approved_before_action", "allowed_by_permission")
            and not item.get("independent")
        ]
        # The AI's own record of its own order deserves a warning. A record kept
        # by the company's approvals server, which the AI cannot write to, is
        # shown with its basis. --require-pre-action-approval accepts neither.
        _pre_ai_wrote_it = [
            item for item in _pre_chain_only if not item.get("recorded_by_approvals_server")
        ]
        if _pre_bad or _pre_colocated or _pre_chain_only:
            try:
                if require_pre_action_approval:
                    report["decision"]["status"] = "FAIL"
                    report["decision"]["reason"] = _pre_action_reason(
                        (_pre_bad or _pre_colocated or _pre_chain_only)[0]
                    )
                elif report["decision"].get("status") == "PASS" and (
                    _pre_bad or _pre_colocated or _pre_ai_wrote_it
                ):
                    report["decision"]["status"] = "WARN"
                    report["decision"]["reason"] = _pre_action_reason(
                        (_pre_bad or _pre_colocated or _pre_ai_wrote_it)[0]
                    )
            except Exception as exc:
                _fail_closed(report, f"pre-action approval check: {exc}")
        elif require_pre_action_approval and not _pre_requests:
            try:
                report["decision"]["status"] = "FAIL"
                report["decision"]["reason"] = (
                    "pre-action approval required, but none is recorded in this file "
                    "(--require-pre-action-approval)"
                )
            except Exception as exc:
                _fail_closed(report, f"pre-action approval check: {exc}")
        # A new-scheme seal token that fails validation means tampering: FAIL
        # in every policy. Missing or legacy tokens never change the decision
        # (unless --require-timestamp is set). The tamper detail REPLACES the
        # policy reason (which may still read "Integrity verified ..."), and
        # file integrity is left as measured: the hashes verified, it is the
        # time attestation that is broken.
        _ts_invalid = [
            e for e in _timestamps.get("seal", [])
            if e.get("status") in _TIMESTAMP_TAMPER_STATUSES
        ]
        if _ts_invalid:
            try:
                report["decision"]["status"] = "FAIL"
                report["decision"]["reason"] = str(
                    _ts_invalid[0].get("detail") or "seal timestamp invalid"
                )
            except Exception as exc:
                _fail_closed(report, f"seal timestamp check: {exc}")
        if require_timestamp and not any(
            e.get("status") == "valid" for e in _timestamps.get("seal", [])
        ):
            try:
                _prior = report["decision"].get("status")
                report["decision"]["status"] = "FAIL"
                _rs = report["decision"].get("reason", "")
                _msg = "no valid seal-time timestamp (--require-timestamp)"
                if _msg not in _rs:
                    if _prior == "FAIL":
                        report["decision"]["reason"] = f"{_rs}; {_msg}".strip("; ")
                    else:
                        # Only the timestamp requirement failed; say so plainly
                        # rather than appending to a "verified" sentence.
                        report["decision"]["reason"] = (
                            f"{_msg[0].upper()}{_msg[1:]}. The seal itself is intact."
                        )
            except Exception as exc:
                _fail_closed(report, f"--require-timestamp check: {exc}")
        if _timestamps.get("clock_warning") and report.get("decision", {}).get("status") == "PASS":
            try:
                report["decision"]["status"] = "WARN"
                _rs = report["decision"].get("reason", "")
                report["decision"]["reason"] = (
                    f"{_rs} {_timestamps['clock_warning']}".strip()
                )
            except Exception as exc:
                _fail_closed(report, f"clock warning check: {exc}")
        # Preserve downgrade flag through policy application (apply_policy rewrites decision).
        if _cap_downgrade_n > 0 and integrity_ok:
            try:
                if report.get("decision", {}).get("status") == "PASS":
                    report["decision"]["status"] = "WARN"
                    _rs = report["decision"].get("reason", "")
                    report["decision"]["reason"] = (
                        f"{_rs} INTEGRITY: VERIFIED (enforcement downgraded for {_cap_downgrade_n} events)".strip()
                    )
            except Exception as exc:
                _fail_closed(report, f"enforcement downgrade check: {exc}")
        # ========== CUSTOMER WITNESS LOG (--witness-log) ==========
        # MISMATCH means the file differs from what the customer was told at
        # seal time: FAIL in every policy. A missing entry is WARN (FAIL under
        # strict); an unreadable log FAILs.
        try:
            _witness = _check_witness_log(epi_file, manifest, witness_log, witness_pubkey)
        except Exception:
            _witness = {"status": "NOT CHECKED", "received_at": None, "matches": 0,
                        "detail": "witness check crashed"}
        report["witness"] = _witness
        if _witness.get("status") == "UNREADABLE":
            try:
                _prior = report["decision"].get("status")
                report["decision"]["status"] = "FAIL"
                _rs = report["decision"].get("reason", "")
                _msg = str(_witness.get("detail"))
                report["decision"]["reason"] = (
                    f"{_rs}; {_msg}" if _prior == "FAIL" else
                    f"Witness check not done: {_msg}. The seal itself is intact."
                )
            except Exception as exc:
                _fail_closed(report, f"witness unreadable check: {exc}")
        elif _witness.get("status") == "NOT IN WITNESS LOG":
            # A seal the vendor never reported is exactly what a re-run or
            # re-sealed case looks like. Never a clean PASS.
            try:
                _prior = report["decision"].get("status")
                # Strict is the auditor acceptance command: a seal the customer
                # never received must FAIL even when the base verdict is WARN
                # (e.g. legacy artifacts whose event pairing is name-based only).
                if _prior == "PASS" or (
                    active_policy == VerificationPolicy.STRICT and _prior == "WARN"
                ):
                    # strict = claim/audit acceptance (scripts rely on exit 1).
                    report["decision"]["status"] = (
                        "FAIL" if active_policy == VerificationPolicy.STRICT else "WARN"
                    )
                    report["decision"]["reason"] = (
                        f"Seal and signer are valid, but not every decision was reported to the witness "
                        f"when it happened ({_witness.get('detail')}). Ask why."
                    ) if _witness.get("decisions") else (
                        "Seal and signer are valid, but this seal was never reported to "
                        f"your witness log ({_witness.get('detail')}). It may be a re-run "
                        "or re-sealed copy; ask the vendor for the copy that is in your "
                        "witness log."
                    )
            except Exception as exc:
                _fail_closed(report, f"witness log check: {exc}")
        elif _witness.get("status") == "NOT CONFIRMED":
            # Receipt-bearing file, no trusted key: the stamps are UNCHECKED.
            # Never a clean PASS; FAIL under strict (the auditor acceptance
            # command), WARN otherwise. Exception: the auditor explicitly
            # pinned a key and the stamp is not from it — a forged stamp.
            # That FAILs in every mode; "unconfirmed" would understate a fake.
            try:
                _prior = report["decision"].get("status")
                if _witness.get("explicit_key"):
                    if _prior != "FAIL":
                        _rs = report["decision"].get("reason", "")
                        _msg = (
                            "Witness stamp is NOT FROM THE EPI WITNESS: a key was "
                            "explicitly pinned and no receipt verifies against it."
                        )
                        report["decision"]["status"] = "FAIL"
                        report["decision"]["reason"] = (
                            f"{_rs}; {_msg}".strip("; ") if _prior == "WARN" else _msg
                        )
                elif _prior == "PASS" or (
                    active_policy == VerificationPolicy.STRICT and _prior == "WARN"
                ):
                    report["decision"]["status"] = (
                        "FAIL" if active_policy == VerificationPolicy.STRICT else "WARN"
                    )
                    report["decision"]["reason"] = (
                        "Seal and signer are valid, but the witness stamps were not "
                        f"checked ({_witness.get('detail')})"
                    )
            except Exception as exc:
                _fail_closed(report, f"witness stamp check: {exc}")
        if _witness.get("status") == "MISMATCH":
            # The file's own seal may be perfectly valid (a re-export or a
            # re-signed copy). What failed is: it is not what you were told.
            # FAIL in every policy, but never mislabelled as "file altered".
            try:
                _prior = report["decision"].get("status")
                report["decision"]["status"] = "FAIL"
                _rs = report["decision"].get("reason", "")
                _msg = str(_witness.get("detail") or "witness mismatch")
                report["decision"]["reason"] = (
                    f"{_rs}; {_msg}" if _prior == "FAIL" else
                    f"The witness heard something else. {_msg}. Do not rely on this file." if _witness.get("decisions") else
                    f"Not the version reported to you: {_msg}. Ask the vendor for the "
                    "copy that is in your witness log."
                )
            except Exception as exc:
                _fail_closed(report, f"witness mismatch check: {exc}")

        # ========== HUMAN APPROVAL (who approved, if anyone) ==========
        # Computed whenever the file carries reviews or agent approval steps,
        # so nobody needs a second flag to see it. Never trusts the file's own
        # claim: only a key pinned as an approver, distinct from the sealing
        # key, counts as human_signed. An invalid approval FAILs (fail-closed).
        try:
            from epi_core.review import verify_human_approvals

            _human = (
                _human_cached
                if _human_cached is not None
                else verify_human_approvals(epi_file)
            )
        except Exception as _human_err:
            _human = {
                "status": "none",
                "approvals": [],
                "requests": [],
                "present": False,
                "requirement_met": False,
                "detail": f"human approval not evaluated: {_human_err}",
            }
        _human["required"] = bool(require_human_approval)
        report["human_approval"] = _human
        if _human.get("status") == "failed":
            try:
                _prior = report["decision"].get("status")
                _rs = report["decision"].get("reason", "")
                _msg = str(_human.get("detail") or "an approval is invalid")
                report["decision"]["status"] = "FAIL"
                report["decision"]["reason"] = (
                    f"{_rs}; approval invalid: {_msg}" if _prior == "FAIL"
                    else f"Approval invalid — {_msg}. The seal itself is intact."
                )
            except Exception as exc:
                _fail_closed(report, f"human approval check: {exc}")
        if require_human_approval and not _human.get("requirement_met"):
            try:
                _prior = report["decision"].get("status")
                _rs = report["decision"].get("reason", "")
                _detail = _human.get("detail") or "no human-signed approval"
                _msg = f"Human approval required: {_detail}"
                report["decision"]["status"] = "FAIL"
                report["decision"]["reason"] = f"{_rs}; {_msg}" if _prior == "FAIL" else _msg
            except Exception as exc:
                _fail_closed(report, f"human approval requirement: {exc}")

        # ========== AIUC-1 DOMAIN MAPPING ==========
        if aiuc1:
            aiuc1_statuses = map_verification_to_aiuc1(report, manifest=manifest, steps=steps, epi_path=epi_file)
            report["aiuc1"] = aiuc1_summary(aiuc1_statuses)
            if verbose:
                console.print("\n[bold]Evidence by AIUC-1 domain[/bold] [dim](EPI's own checks, not an AIUC-1 result)[/dim]")
                for domain_id, status in aiuc1_statuses.items():
                    color = _AIUC1_COLORS.get(status.status, "dim")
                    words = _AIUC1_WORDS.get(status.status, status.status)
                    console.print(f"  [{color}]{domain_id}. {status.label}: {words}[/{color}]")

        # ========== STEP 5: REVIEW TRUST CHECKS ==========
        try:
            from epi_core.review import read_review

            _latest_review = read_review(epi_file)
        except Exception:
            _latest_review = None

        if review:
            if verbose:
                console.print("\n[bold]Step 5: Review Trust Checks[/bold]")
            review_report = verify_review_trust(epi_file, strict=strict)
            report["review_trust"] = review_report
            if verbose:
                if review_report["status"] == "verified":
                    console.print(
                        "  [green][OK][/green] Review ledger, binding, and signatures verified"
                    )
                elif review_report["status"] == "warnings":
                    console.print("  [yellow][WARN][/yellow] Review trust warnings present")
                else:
                    console.print("  [red][FAIL][/red] Review trust verification failed")

        # ========== OUTPUT REPORT ==========
        # Recompute after every late override (witness, enforcement, review) so
        # the machine-readable codes always describe the final decision.
        from epi_core.trust import stamp_failure_codes

        stamp_failure_codes(report)
        if json_output:
            # JSON output (write directly to stdout to avoid Rich line-wrapping
            # inserted newlines that would corrupt machine-readable JSON).
            _emit_json_report(report)
        else:
            # Rich formatted output
            gov = getattr(manifest, "governance", None) or {}
            org_root = gov.get("org_root") if isinstance(gov, dict) else None
            if verbose:
                print_trust_report(report, epi_file, verbose, org_root=org_root)
                if review_report is not None:
                    print_review_trust_report(review_report)
                elif _latest_review is not None:
                    # Discoverability: surface that a review exists without failing the run
                    who = getattr(_latest_review, "reviewed_by", None) or "reviewer"
                    console.print(
                        f"\n[dim]Human review present (by {who}). "
                        f"Full binding check: [cyan]epi verify \"{epi_file}\" --review[/cyan][/dim]"
                    )
            else:
                print_short_verification(report, epi_file)

        # ========== WRITE REPORT FILE ==========
        if report_out is not None:
            dest = report_out
            _write_verification_report(report, epi_file, dest)
            if not json_output:
                console.print(f"[green][OK][/green] Verification report written: {dest}")

        if verbose and not json_output and integrity_ok and signature_valid is not False:
            _print_share_hint()
            try:
                from epi_cli.telemetry_hint import maybe_print_telemetry_hint

                maybe_print_telemetry_hint(console, "verify")
            except Exception:
                pass

        # ========== WEB / QR BRIDGE ==========
        if web and not json_output:
            portal_url = "https://epilabs.org/verify"
            console.print(f"\n[bold cyan]Opening {portal_url}...[/bold cyan]")
            console.print("[dim]Upload this file to verify in your browser:[/dim]")
            console.print(f"[green]{epi_file.resolve()}[/green]\n")
            try:
                import webbrowser
                webbrowser.open(portal_url)
            except Exception:
                console.print("[yellow]Could not open browser automatically.[/yellow]")
                console.print(f"[cyan]Please visit: {portal_url}[/cyan]")

        if qr and not json_output:
            portal_url = "https://epilabs.org/verify"
            console.print("\n[bold cyan]Scan this QR code to verify on your phone:[/bold cyan]")
            _print_qr_code(portal_url)
            console.print(f"[dim]Or visit: {portal_url}[/dim]\n")

        try:
            from epi_core.telemetry import track_event

            review_failed = bool(review_report and review_report.get("status") == "failed")
            track_event(
                "epi.verify.completed",
                {
                    "command": "verify",
                    "success": bool(
                        integrity_ok and signature_valid is not False and not review_failed
                    ),
                    "artifact_bytes": epi_file.stat().st_size,
                    "artifact_count": 1,
                },
            )
        except Exception:
            pass

        # Exit code based on policy decision.
        #
        # Strict (and --strict) is the pass/fail gate the README/doc contract
        # points scripts at, so a WARN must not exit 0 there: a CI check could
        # otherwise pass a run that captured nothing. WARN under strict uses a
        # distinct code (2) so callers can tell "not proven" from "failed" (1).
        status = report["decision"]["status"]
        if status == "FAIL" or (
            review_report is not None and review_report.get("status") == "failed"
        ):
            raise typer.Exit(1)
        if status == "WARN":
            if active_policy == VerificationPolicy.STRICT:
                if not json_output:
                    typer.echo(
                        f"Note: strict policy treats WARN as a failure (exit 2): "
                        f"{report['decision'].get('reason', '')}",
                        err=True,
                    )
                raise typer.Exit(2)
            if fail_on_warn:
                raise typer.Exit(1)
            # Human runs only. --json is one document on stdout; a stderr note
            # is merged into CliRunner's .output and breaks json.loads.
            if not json_output:
                typer.echo(
                    "Note: result is WARN but exit code is 0. Use --fail-on-warn or --policy strict "
                    "if a script relies on the exit code.",
                    err=True,
                )

    except typer.Exit:
        raise
    except KeyboardInterrupt:
        if json_output:
            _emit_json_report(
                _build_failure_report(
                    "Verification interrupted",
                    error_type="interrupted",
                )
            )
        else:
            console.print("\n[yellow]Verification interrupted[/yellow]")
        raise typer.Exit(130)
    except Exception as e:
        if json_output:
            _emit_json_report(
                _build_failure_report(
                    f"Verification failed: {e}",
                    error_type="verification_failed",
                    signature_valid=signature_valid,
                    signer_name=signer_name,
                    has_signature=bool(getattr(manifest, "signature", None)),
                    mismatches=mismatches,
                )
            )
        elif verbose:
            console.print_exception()
        else:
            console.print(f"[red][FAIL] Verification failed:[/red] {e}")
        raise typer.Exit(1)


def _single_line(text: object, limit: int | None = None) -> str:
    """One-line text: control characters (incl. ESC/newlines) become spaces.

    So do the characters that make a terminal show text in another order.
    """
    cleaned = "".join(
        " " if ch < " " or "\x7f" <= ch <= "\x9f" or ch in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069" else ch
        for ch in str(text)
    )
    if limit is not None and len(cleaned) > limit:
        cleaned = cleaned[:limit].rstrip() + "…"
    return cleaned


def _rich_escape(text: object, limit: int | None = None) -> str:
    """Literal text for a rich-markup line (a decision may contain brackets).

    Also strips control characters (newlines/tabs/CR become spaces): a
    manifest-sourced string must never be able to start a fake new line or
    inject a markup tag into the report. With ``limit``, the displayed text
    is capped (plus an ellipsis) so a huge file-supplied value cannot flood
    the report.
    """
    cleaned = _single_line(text, limit)
    try:
        from rich.markup import escape as _escape

        return _escape(cleaned)
    except Exception:
        return cleaned.replace("[", "\\[")


def _sealed_decision_summary(steps: list) -> str | None:
    """One line: what the AI decided, read from the sealed steps.

    A tool call is the decision when the agent acts through tools; otherwise the
    explicit agent.decision step. Returns None when the run recorded neither, so
    the report says nothing rather than guessing.
    """
    import json as _json

    tool_call = None
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        kind = step.get("kind")
        content = step.get("content") if isinstance(step.get("content"), dict) else {}
        if kind in ("agent.decision", "decision"):
            decision = content.get("decision") or content.get("verdict") or content.get("outcome")
            if decision:
                reason = content.get("rationale") or content.get("reason")
                line = str(decision)
                if reason:
                    line += f" — {str(reason).strip()}"
                return line
        if kind == "llm.response" and tool_call is None:
            calls = content.get("tool_calls") or []
            if calls and isinstance(calls[0], dict):
                call = calls[0]
                args = call.get("arguments_parsed")
                if args is None:
                    args = call.get("arguments")
                if isinstance(args, str):
                    rendered = args
                else:
                    try:
                        rendered = _json.dumps(args, ensure_ascii=False, sort_keys=True)
                    except Exception:
                        rendered = str(args)
                tool_call = f"{call.get('name') or 'tool'}({rendered})"
    return tool_call


def print_short_verification(report: dict, epi_file: Path) -> None:
    """A first-run summary: the verdict, who signed, one next step.

    Deliberately reads only report fields; it never changes them. `-v` keeps
    the full report, and `--json` is untouched.
    """
    facts = report.get("facts", {})
    identity = report.get("identity", {})
    decision = report.get("decision", {})

    integrity_ok = bool(facts.get("integrity_ok"))
    signature_valid = facts.get("signature_valid")
    status = str(decision.get("status") or "FAIL").upper()
    reason = str(decision.get("reason") or "").strip()
    id_status = str(identity.get("status") or "UNKNOWN").upper()
    pin_source = str(identity.get("pin_source") or "none").lower()
    signer = identity.get("name") or identity.get("public_key_id") or "unknown signer"
    fingerprint = identity.get("fingerprint") or identity.get("public_key_fingerprint") or ""
    timestamp_ok = bool(facts.get("timestamp_verified"))
    _pre = report.get("pre_action_approval") or {}
    _rel_hdr = report.get("release") if isinstance(report.get("release"), dict) else {}

    if not integrity_ok:
        verdict = "✘ Changed after sealing — do not rely on it"
    elif signature_valid is False:
        verdict = "✘ Signature invalid — do not rely on it"
    elif signature_valid is None:
        verdict = "? Unsigned — authorship is not established"
    elif status == "PASS":
        verdict = "✔ Intact — not changed since it was sealed"
    elif status == "WARN":
        verdict = "! Intact — but not fully proven"
    else:
        verdict = "✘ Intact, but the requirement was not met"

    if id_status == "KNOWN" and pin_source == "did_web":
        signer_state = "self-asserted, not pinned"
    elif id_status == "KNOWN":
        signer_state = "pinned"
    elif id_status == "LOCAL":
        signer_state = "key on this computer, not pinned"
    elif id_status == "REVOKED":
        signer_state = "REVOKED"
    elif id_status == "MISMATCH":
        signer_state = "identity mismatch"
    else:
        signer_state = "not pinned"

    signer_line = f"Signer: {signer}"
    if fingerprint:
        signer_line += f" ({fingerprint})"
    signer_line += f" — {signer_state}"

    _human_hdr = report.get("human_approval") if isinstance(report.get("human_approval"), dict) else {}
    _reason_low = reason.lower()
    if not integrity_ok or signature_valid is False:
        next_step = f'Next step: epi verify "{epi_file}" -v for the full report'
    elif signature_valid is None:
        if str(decision.get("policy") or "").lower() == "strict":
            next_step = (
                "Next step: ask the sender for a signed file — strict requires "
                "a signature from a key you pinned"
            )
        else:
            next_step = (
                "Next step: ask the sender for a signed file — without a "
                "signature anyone could have produced it"
            )
    elif status == "FAIL" and (
        "human approval required" in _reason_low
        or (_human_hdr.get("required") and not _human_hdr.get("requirement_met"))
    ):
        next_step = (
            "Next step: obtain a signed approval from a pinned approver "
            "(pin approvers with: epi approvers add)"
        )
    elif status == "FAIL" and "pre-action approval" in _reason_low:
        next_step = (
            "Next step: verify this run against an independent pre-action "
            "approval and witness log (--witness-log)"
        )
    elif status == "FAIL" and (
        "release check" in _reason_low
        or "no signed release" in _reason_low
        or ("signed release" in _reason_low and "require-release" in _reason_low)
    ):
        # A release failure on a local signer is about the release record,
        # not about pinning the signer's own key.
        _rel_state = str(_rel_hdr.get("status") or "")
        if _rel_state in ("not_declared", "not_found", "") or "no signed release" in _reason_low:
            next_step = (
                "Next step: seal a signed release record that names this decision "
                "(epi release create), then verify again with "
                "--release-dir <dir> --require-release"
            )
        else:
            next_step = (
                "Next step: this decision does not match its signed release record; "
                "check it with epi release history or create a new release "
                "(epi release create), then verify again with --require-release"
            )
    elif id_status == "LOCAL":
        # The reason already carries the exact command for the user's own
        # key; the next step must use it, not the pin-the-sender line.
        _own = identity.get("local_key_name") or identity.get("name") or "default"
        next_step = f"Next step: pin your own key (epi keys trust {_own})"
    elif _pre.get("pin_hint") and (
        any(item.get("status") == "unknown_approver" for item in _pre.get("requests") or [])
        or (id_status not in ("KNOWN",) and _pre.get("pin_hint_covers_signer"))
    ):
        next_step = f"Next step: {_pre['pin_hint']}"
    elif id_status not in ("KNOWN",) or pin_source == "did_web":
        # Never point at pinning from the file itself.
        next_step = (
            "Next step: confirm the sender's current key out of band; if they "
            "rotated keys, pin the new key from them "
            "(epi keys trust <their .pub or did.json>)"
        )
    elif status == "PASS":
        next_step = f'Next step: epi view "{epi_file}" to review the decision'
    else:
        next_step = f'Next step: epi verify "{epi_file}" -v for the full report'

    # Wrap rather than ellipsize: on a narrow terminal the reason/next step
    # must stay readable whole (the -v panel is unchanged). Names and reasons
    # can come from the file, so no line may carry terminal codes.
    def say(line: str) -> None:
        console.print(_single_line(line), markup=False)

    say(verdict)
    say(signer_line)
    say(f"Result: {status} - {reason}" if reason else f"Result: {status}")
    say("Timestamp: verified" if timestamp_ok else "Timestamp: none")
    _wit = report.get("witness") if isinstance(report.get("witness"), dict) else {}
    _wit_status = str(_wit.get("status") or "")
    if _wit_status and _wit_status != "NOT CHECKED":
        _heard = _wit.get("decisions") or {}
        if not integrity_ok or signature_valid is False:
            # It heard of the file that was signed. What this one says proves nothing.
            say("Witness: not counted, because the seal is broken")
        elif _wit_status == "WITNESSED" and _heard:
            _all = "this decision when it" if _heard["of"] == 1 else f"all {_heard['of']} decisions when they"
            say(f"Witness: WITNESSED (heard of {_all} happened)")
        elif _wit_status == "NOT IN WITNESS LOG" and _heard:
            say(f"Witness: HEARD OF {_heard['heard']} OF {_heard['of']} DECISIONS")
        elif _wit_status == "MISMATCH" and _heard:
            say("Witness: HEARD SOMETHING ELSE")
        elif _wit_status == "WITNESSED":
            _received = _wit.get("received_at") or "unknown time"
            say(f"Witness: WITNESSED (received {_received})")
        elif _wit_status == "NOT IN WITNESS LOG":
            say("Witness: NOT IN YOUR LOG")
        elif _wit_status == "MISMATCH":
            say("Witness: DIFFERENT VERSION")
        elif _wit_status == "NOT CONFIRMED":
            say("Witness: STAMP NOT CONFIRMED")
        else:
            say(f"Witness: {_wit_status}")
    _pre_line = _short_pre_action_line(_pre)
    _human = report.get("human_approval") if isinstance(report.get("human_approval"), dict) else {}
    _has_human = bool(_human.get("present") or _human.get("required"))
    if (_pre_line or _has_human) and (not integrity_ok or signature_valid is False):
        # Whatever a changed file says about its approvals proves nothing.
        say("Approval: not counted, because the seal is broken")
        _pre_line, _has_human = None, False
    if _pre_line:
        if _has_human and _pre_line.startswith("Approval: "):
            say("Pre-action " + _pre_line[0].lower() + _pre_line[1:])
        else:
            say(_pre_line)
    if _has_human:
        _h_status = str(_human.get("status") or "none").upper()
        _reqs = _human.get("requests") or []
        _approvals = [
            a for a in (_human.get("approvals") or []) if isinstance(a, dict)
        ]
        _classes = {a.get("classification") for a in _approvals}
        if (
            _h_status != "VERIFIED"
            and _approvals
            and _classes <= {"signed_unknown_key"}
        ):
            # Signed, but by a key this machine has not pinned: that is not
            # a missing sign-off, so don't read INCOMPLETE (0 of N).
            say("Approval: SIGNED, APPROVER NOT PINNED — pin with: epi approvers add")
        elif _reqs:
            _approved = sum(1 for r in _reqs if r.get("status") == "approved")
            say(f"Approval: {_h_status} — {_approved} of {len(_reqs)} requests")
        elif _human.get("detail"):
            say(f"Approval: {_h_status} — {_human['detail']}")
        else:
            say(f"Approval: {_h_status}")
    say(next_step)
    console.print("[dim]Full detail: add -v[/dim]", markup=True)


def print_trust_report(report: dict, epi_file: Path, verbose: bool = False, org_root: str | None = None):
    """Print the human-readable verification results with Facts/Identity/Decision separation.

    Supports both the new nested report format (facts/identity/decision) and
    the legacy flat format for backward compatibility.
    """
    # Normalise: detect new nested vs old flat format
    if "facts" in report:
        facts = report["facts"]
        identity = report.get("identity", {})
        decision = report.get("decision", {})
        integrity_ok = facts["integrity_ok"]
        signature_valid = facts["signature_valid"]
        sequence_ok = facts.get("sequence_ok", True)
        completeness_ok = facts.get("completeness_ok", True)
        chain_ok = facts.get("chain_ok", True)
        identity_status = identity.get("status", "UNKNOWN")
        identity_name = identity.get("name")
        identity_detail = identity.get("detail", "")
        public_key_id = identity.get("public_key_id")
        decision_status = decision.get("status", "FAIL")
        decision_policy = decision.get("policy", "none")
        decision_reason = decision.get("reason", "")
    else:
        # Legacy flat format
        integrity_ok = report.get("integrity_ok", False)
        signature_valid = report.get("signature_valid", None)
        sequence_ok = True
        completeness_ok = True
        chain_ok = True
        identity_status = "KNOWN" if report.get("identity_trusted") else "UNKNOWN"
        identity_name = report.get("signer")
        identity_detail = report.get("trust_message", "")
        public_key_id = None
        identity = {}
        facts = {}
        decision_status = "PASS" if (integrity_ok and signature_valid is not False) else "FAIL"
        decision_policy = "none"
        decision_reason = report.get("trust_message", "")

    # Header chrome: green only for org-trusted PASS. Unpinned seal is yellow
    # UNVERIFIED IDENTITY — never "SEAL OK" (skim must not imply claim safety).
    #
    # "PINNED" is reserved for a key the VERIFIER pinned. A key that only
    # appears in a did:web document published by the file's own author is
    # self-asserted — the signer vouches for themselves — and must never be
    # described with the word "pinned" (red-team F-19).
    id_upper = str(identity_status).upper()
    pin_source = str((identity or {}).get("pin_source") or "none").lower()
    self_asserted = id_upper == "KNOWN" and pin_source == "did_web"
    if decision_status == "PASS" and id_upper == "KNOWN" and not self_asserted:
        status_symbol = "[bold green]✔ SEAL · IDENTITY PINNED[/bold green]"
        panel_style = "green"
    elif decision_status == "PASS" and self_asserted:
        status_symbol = "[bold yellow]✔ SEAL · SIGNER SELF-ASSERTED (DID)[/bold yellow]"
        panel_style = "yellow"
    elif decision_status == "PASS":
        status_symbol = "[bold green]✔ PASS[/bold green]"
        panel_style = "green"
    elif decision_status == "WARN" and id_upper == "KNOWN" and self_asserted:
        status_symbol = "[bold yellow]⚠ SIGNER SELF-ASSERTED (DID) · SEE WARNING[/bold yellow]"
        panel_style = "yellow"
    elif decision_status == "WARN" and id_upper == "KNOWN":
        # Signer is pinned; something else (witness log, clock) needs a look.
        _wit_hdr = (report.get("witness") or {}).get("status") if isinstance(report, dict) else None
        if _wit_hdr == "NOT IN WITNESS LOG":
            status_symbol = "[bold yellow]⚠ NOT IN YOUR WITNESS LOG · SIGNER PINNED[/bold yellow]"
        elif not completeness_ok:
            status_symbol = "[bold yellow]⚠ EVIDENCE INCOMPLETE · SIGNER PINNED[/bold yellow]"
        else:
            status_symbol = "[bold yellow]⚠ SIGNER PINNED · SEE WARNING[/bold yellow]"
        panel_style = "yellow"
    elif decision_status == "WARN" and id_upper == "LOCAL":
        status_symbol = "[bold yellow]⚠ LOCAL SEALER · NOT ORG-PINNED[/bold yellow]"
        panel_style = "yellow"
    elif decision_status == "WARN":
        status_symbol = "[bold yellow]⚠ UNVERIFIED IDENTITY[/bold yellow]"
        panel_style = "yellow"
    elif not (integrity_ok and sequence_ok and chain_ok):
        status_symbol = "[bold red]✘ SEAL FAIL — FILE ALTERED[/bold red]"
        panel_style = "red"
    elif signature_valid is False:
        status_symbol = "[bold red]✘ SEAL FAIL — SIGNATURE INVALID[/bold red]"
        panel_style = "red"
    elif ((report.get("witness") or {}).get("status") if isinstance(report, dict) else None) == "MISMATCH":
        status_symbol = "[bold red]✘ FAIL — NOT THE VERSION REPORTED TO YOU[/bold red]"
        panel_style = "red"
    elif signature_valid is True and id_upper == "UNKNOWN" and (
        "facts" in report and (report.get("identity") or {}).get("pinned_names")
    ):
        status_symbol = "[bold red]✘ FAIL — NOT A KEY YOU TRUST[/bold red]"
        panel_style = "red"
    else:
        # Seal intact; a policy requirement (identity, timestamp, ...) failed.
        status_symbol = "[bold red]✘ FAIL — SEAL INTACT, REQUIREMENT NOT MET[/bold red]"
        panel_style = "red"

    content_lines = []

    # Capture Manifest — prominent, never buried. Downgraded artifacts must
    # not render identically to fully-enforced ones.
    _cap = report.get("capture_manifest")
    _downgrade_n = int(report.get("enforcement_downgrade_count") or 0)
    if _cap is None and not report.get("capture_manifest_present", True):
        content_lines.append(
            "[bold]INTEGRITY: scope undeclared[/bold]  "
            "[dim]— No capture manifest (pre-v artifact, scope undeclared)[/dim]"
        )
        content_lines.append("")
    elif isinstance(_cap, dict):
        _cp = _cap.get("capture_path", "unknown")
        _ce = _cap.get("gateway_enforcement", "not_applicable")
        content_lines.append(
            f"[bold]CAPTURE: path={_rich_escape(_cp)} enforcement={_rich_escape(_ce)}[/bold]"
        )
        if _downgrade_n > 0 and decision_status != "FAIL":
            content_lines.append(
                f"[bold yellow]INTEGRITY: VERIFIED "
                f"(enforcement downgraded for {_downgrade_n} events)[/bold yellow]"
            )
            # Downgrade top-line chrome to warning-level even if identity is pinned.
            status_symbol = (
                f"[bold yellow]⚠ VERIFIED (enforcement downgraded for {_downgrade_n} events)[/bold yellow]"
            )
            panel_style = "yellow"
        content_lines.append("")

    # Decision Layer — identity failure mode first when unpinned
    if decision_status == "WARN" and signature_valid is True and integrity_ok and id_upper != "KNOWN":
        if id_upper == "LOCAL":
            content_lines.append(
                "[bold]DECISION: WARN[/bold]  "
                "[dim]— LOCAL SEALER (seal valid · not org-pinned)[/dim]"
            )
        else:
            content_lines.append(
                "[bold]DECISION: WARN[/bold]  "
                "[dim]— UNVERIFIED IDENTITY (seal valid · signer unknown)[/dim]"
            )
    else:
        content_lines.append(f"[bold]DECISION: {_rich_escape(decision_status)}[/bold]")
    content_lines.append(f"Policy: {_rich_escape(decision_policy)}")
    content_lines.append(f"Reason: {_rich_escape(decision_reason)}")
    sealed_decision = report.get("sealed_decision")
    if sealed_decision is None:
        try:
            from epi_core.container import EPIContainer

            sealed_decision = _sealed_decision_summary(EPIContainer.read_steps(epi_file))
        except Exception:
            sealed_decision = None
    if sealed_decision:
        content_lines.append(
            f"[bold]  Decision:[/bold] {_rich_escape(sealed_decision)}"
        )
    content_lines.append("")

    # Identity Layer FIRST — trust context before green seal proofs
    content_lines.append(
        "[bold underline]IDENTITY (who sealed — required for claim trust)[/bold underline]"
    )
    id_status_display = identity_status
    pinned_names = identity.get("pinned_names") if isinstance(identity, dict) else None
    pinned_names = [str(n) for n in (pinned_names or []) if str(n).strip()]
    untrusted_despite_pins = bool(id_upper == "UNKNOWN" and pinned_names)
    if id_upper == "UNKNOWN":
        if untrusted_despite_pins:
            id_status_display = f"NOT A KEY YOU TRUST (you have pinned: {', '.join(pinned_names)})"
        else:
            id_status_display = "NOT_PINNED"
    if identity_status == "KNOWN":
        id_color = "green"
    elif identity_status == "LOCAL":
        id_color = "yellow"
    elif identity_status in ("REVOKED", "MISMATCH") or untrusted_despite_pins:
        id_color = "red"
    else:
        id_color = "yellow"
    if identity_status == "KNOWN" and self_asserted:
        # Self-asserted identity must not read as green/pinned (red-team F-19).
        id_color = "yellow"
        id_status_display = "SELF-ASSERTED (not pinned)"
    content_lines.append(f"  [{id_color}]- Status:       {_rich_escape(id_status_display)}[/{id_color}]")
    if self_asserted:
        content_lines.append(
            "  [yellow]- Trust:        The signer published this key in their own DID "
            "document at their own domain.[/yellow]"
        )
        content_lines.append(
            "  [yellow]                That is self-assertion, not a pin you chose. "
            "Require an org pin with: epi verify --policy strict[/yellow]"
        )
    if untrusted_despite_pins:
        content_lines.append(
            "  [red]- Trust:        This file was not sealed by a key you trust.[/red]"
        )
    # T4-S1: signer-not-confirmed caveat — one visible yellow line when the
    # signature is valid but the key hasn't been pinned by the verifier.
    if signature_valid is True and id_upper in ("UNKNOWN", "LOCAL") and not untrusted_despite_pins:
        if id_upper == "LOCAL":
            content_lines.append(
                "  [yellow]![/yellow] [yellow]Signer not confirmed: this key is on this computer but "
                "not org-pinned. Pin it with `epi keys trust` if you obtained it from the "
                "sender another way.[/yellow]"
            )
        else:
            content_lines.append(
                "  [yellow]![/yellow] [yellow]Signer not confirmed: this key isn't one you've pinned. "
                "Pin it with `epi keys trust` if you got it from the sender another way.[/yellow]"
            )
    _canon_fp = identity.get("fingerprint") if isinstance(identity, dict) else None
    _name_is_fp = bool(
        _canon_fp and identity_name
        and str(identity_name).replace(" ", "") == _canon_fp.replace(" ", "")
    )
    content_lines.append(f"  - Name:         {'—' if _name_is_fp else _rich_escape(identity_name or '—')}")
    if _canon_fp:
        content_lines.append(
            f"  - Fingerprint:  {_rich_escape(_canon_fp)}  [dim](confirm with the sender by phone)[/dim]"
        )
    else:
        fp = None
        if isinstance(identity, dict):
            fp = identity.get("public_key_fingerprint") or identity.get("public_key_id")
        if not fp:
            fp = public_key_id
        if fp:
            content_lines.append(f"  - Fingerprint:  {_rich_escape(fp)}…")
    local_name = identity.get("local_key_name") if isinstance(identity, dict) else None
    if local_name:
        content_lines.append(f"  - Local key:    {_rich_escape(local_name)} (matches this computer — not org pin)")
    did_identity = identity.get("did") if isinstance(identity, dict) else None
    if did_identity:
        _det = str(identity.get("detail") or "") if isinstance(identity, dict) else ""
        if "Verified via DID:WEB" in _det:
            _did_note = "(resolved; key listed in the DID document)"
        elif "DID" in _det:
            _did_note = ""  # the Detail line already says what happened
        else:
            _did_note = "(claimed by the file; not checked)"
        content_lines.append(f"  - DID:          {_rich_escape(did_identity)} {_did_note}".rstrip())
    if org_root:
        # Named only — this command never verifies a bundle. Point at the
        # command that does, same honesty as the browser viewer tooltip.
        # Two lines, command first on its own: a narrow terminal can only
        # wrap after the variable tail, never inside the command phrase.
        content_lines.append(
            f"  - Org root:     {_rich_escape(str(org_root)[:16])}… (named, not verified here)"
        )
        file_name = Path(epi_file).name if hasattr(epi_file, "name") or isinstance(epi_file, str) else str(epi_file)
        content_lines.append(
            f"  confirm: epi org bundle verify {_rich_escape(file_name)} <bundle.json>"
        )
    content_lines.append(f"  - Detail:       {_rich_escape(identity_detail)}")
    if "LISTED" in str(identity_detail) and identity_name:
        # WP-SEC-4: the key appears in the public registry file, which is
        # unsigned and informational only — never a pin. Say so explicitly.
        content_lines.append(
            f'  - Registry:     listed as "{_rich_escape(identity_name)}" by epilabs.org (not a pin)'
        )
    content_lines.append("")

    # Fact Layer (seal) — objective proofs; valid seal alone is not identity
    content_lines.append("[bold underline]SEAL (Objective Proofs — not identity)[/bold underline]")
    i_color = "green" if integrity_ok else "red"
    content_lines.append(
        f"  [{i_color}]- Integrity:    {'Verified' if integrity_ok else 'FAILED'}[/{i_color}]"
    )

    s_color = "green" if signature_valid else ("yellow" if signature_valid is None else "red")
    s_text = "Valid" if signature_valid else ("Unsigned" if signature_valid is None else "INVALID")
    content_lines.append(f"  [{s_color}]- Signature:    {s_text}[/{s_color}]")

    f_ok = sequence_ok and completeness_ok and chain_ok
    f_color = "green" if f_ok else "red"
    f_text = "PASS" if f_ok else "FAIL"
    f_reason = (
        facts.get("forensic_reason")
        or report.get("forensic_reason")
        or ""
    )
    if not f_ok and not f_reason:
        gaps = facts.get("completeness_gaps") or report.get("completeness_gaps") or []
        if gaps:
            f_reason = str(gaps[0])
        elif not chain_ok:
            f_reason = "prev_hash chain broken"
        elif not sequence_ok:
            f_reason = "step sequence invalid"
        elif not completeness_ok:
            f_reason = "step sequence incomplete (e.g. tool.call without tool.response)"
    if f_ok:
        content_lines.append(f"  [{f_color}]- Forensic:     {f_text}[/{f_color}]")
    else:
        detail = f" — {_rich_escape(f_reason)}" if f_reason else ""
        content_lines.append(f"  [{f_color}]- Forensic:     {f_text}{detail}[/{f_color}]")

    # Timestamp status — validated offline by epi verify against pinned TSA
    # roots. New-scheme tokens never render "presence only"; legacy tokens
    # (sealed before imprints existed) and reports that never evaluated
    # timestamps keep the honest presence-only wording.
    _ts_block = report.get("timestamps") or {}
    _seal_entries = _ts_block.get("seal") or []
    if not _seal_entries and str(_ts_block.get("statement", "")).startswith(
        "timestamps not evaluated"
    ):
        # Notarization status — RFC 3161 token presence only. The token's CMS
        # signature, chain, and messageImprint are NOT validated (see
        # KNOWN_LIMITATIONS.md), so this never renders green.
        notarization_status = "dim]Not available"
        _notar_present = False
        try:
            epi_path = Path(epi_file) if isinstance(epi_file, str) else epi_file
            notar_data = json.loads(
                EPIContainer.read_member_bytes(
                    epi_path, "artifacts/notarization/notarization.json"
                )
            )
            _notar_present = True
            provider = (notar_data.get("notarized_at") or {}).get("provider", "unknown")
            tsa_url = (notar_data.get("notarized_at") or {}).get("url", "")
            gen_time = notar_data.get("tsa_genTime") or ""
            notarization_status = f"yellow]RFC 3161 token present ({_rich_escape(provider)}"
            if tsa_url:
                notarization_status += f" via {_rich_escape(tsa_url)}"
            if gen_time:
                notarization_status += f" · genTime {_rich_escape(gen_time)}"
            notarization_status += "; signature not validated)"
        except Exception:
            pass
        content_lines.append(f"  - Notarized:    [{notarization_status}")
        # T4-S3: when a token is present but was not validated, say so explicitly.
        if _notar_present:
            content_lines.append(
                "  [yellow]![/yellow] [yellow]Timestamp not checked here. "
                "Run `epi verify` to validate it.[/yellow]"
            )
    else:
        _ts_invalid = [
            e for e in _seal_entries
            if e.get("status") in ("imprint_mismatch", "bad_signature", "cert_invalid")
        ]
        _ts_valid = [e for e in _seal_entries if e.get("status") == "valid"]
        _ts_legacy = [e for e in _seal_entries if e.get("status") == "legacy"]
        if _ts_invalid:
            content_lines.append(
                f"  [red]- Timestamp:    INVALID — {_rich_escape(_ts_invalid[0].get('detail') or '')}[/red]"
            )
        elif _ts_valid:
            _ts_earliest = min(e["gen_time"] for e in _ts_valid if e.get("gen_time"))
            _ts_roots = sorted(
                {str(e.get("tsa_root") or e.get("url") or "?") for e in _ts_valid}
            )
            _ts_where = "; ".join(f'chain to pinned root "{r}"' for r in _ts_roots)
            _ts_keyed = [e for e in _ts_valid if e.get("key_bound")]
            if _ts_keyed:
                _raw_fp = str(_ts_keyed[0].get("imprinted_key_fingerprint") or "?")
                _ts_fp = " ".join(
                    _raw_fp[i : i + 4] for i in range(0, len(_raw_fp), 4)
                )
                _ts_what = f"sealed by key {_ts_fp} no later than {_ts_earliest}"
            else:
                _ts_what = (
                    f"contents existed no later than {_ts_earliest} "
                    "(CONTENTS-ONLY — signing key not bound)"
                )
            content_lines.append(
                f"  [green]- Timestamp:    VERIFIED — {_rich_escape(_ts_what)} ({_rich_escape(_ts_where)})[/green]"
            )
            # T4-S4: separate caveat line when the timestamp doesn't bind the key.
            if not _ts_keyed:
                content_lines.append(
                    "  [yellow]![/yellow] [yellow]Older seal format: the timestamp covers "
                    "the contents, not the signing key.[/yellow]"
                )
        elif _ts_legacy:
            content_lines.append(
                "  [yellow]- Timestamp:    legacy token — imprint not recomputable "
                "(sealed before 4.6); presence only[/yellow]"
            )
        else:
            content_lines.append("  - Timestamp:    none")
        if _ts_block.get("clock_warning"):
            content_lines.append(
                f"  [yellow]- Clock:       {_rich_escape(_ts_block['clock_warning'])}[/yellow]"
            )

    # Customer witness log check (--witness-log). Silent unless requested.
    _wit = report.get("witness") or {}
    _wit_status = _wit.get("status") or "NOT CHECKED"
    _file_ok = bool(integrity_ok and sequence_ok and chain_ok and signature_valid is not False)
    if _wit_status == "WITNESSED" and not _file_ok:
        _received = _wit.get("received_at") or "unknown time"
        content_lines.append(
            f"  [red]- Witness:      a report for this case exists (received {_rich_escape(_received)}), "
            "but THIS file was altered — it is not what was reported[/red]"
        )
    elif _wit_status == "WITNESSED":
        _received = _wit.get("received_at") or "unknown time"
        if _wit.get("mode") == "verified-receipt":
            content_lines.append(
                f"  [green]- Witness:      WITNESSED — verified witness receipt (received {_rich_escape(_received)})[/green]"
            )
        else:
            content_lines.append(
                f"  [green]- Witness:      WITNESSED — YOUR OWN LOG (unsigned) (received {_rich_escape(_received)})[/green]"
            )
            content_lines.append(
                "  [dim]                Trusted only because you kept this log yourself; a file "
                "received from someone else proves nothing.[/dim]"
            )
        if _wit.get("repackaged"):
            content_lines.append(
                "  [dim]                re-packaged after the witness; sealed contents unchanged[/dim]"
            )
    elif _wit.get("decisions") and _wit_status in ("NOT IN WITNESS LOG", "MISMATCH"):
        _tone, _what = ("yellow", "NOT EVERYTHING WAS REPORTED") if _wit_status != "MISMATCH" else ("red", "HEARD SOMETHING ELSE")
        content_lines.append(f"  [{_tone}]- Witness:      {_what} — {_rich_escape(_wit.get('detail') or '')}[/{_tone}]")
    elif _wit_status == "NOT IN WITNESS LOG":
        content_lines.append(
            "  [yellow]- Witness:      NOT IN WITNESS LOG — this file was never reported "
            "to this witness log when it was sealed (re-run or re-sealed copy?)[/yellow]"
        )
    elif _wit_status == "UNREADABLE":
        content_lines.append(
            f"  [red]- Witness:      NOT CHECKED — {_rich_escape(_wit.get('detail') or '')}[/red]"
        )
    elif _wit_status == "NOT CONFIRMED":
        content_lines.append(
            f"  [red]- Witness:      STAMP NOT CONFIRMED — {_rich_escape(_wit.get('detail') or '')}[/red]"
        )
    elif _wit_status == "MISMATCH":
        content_lines.append(
            f"  [red]- Witness:      DIFFERENT VERSION — {_rich_escape(_wit.get('detail') or '')}[/red]"
        )

    # Seal-chain position, only when a witness log was checked (or attempted).
    _wit_sequence = _wit.get("sequence")
    if _wit_sequence is not None:
        content_lines.append(_format_sequence_line(_wit_sequence))

    # Signed release record, when the decision declares one (or the caller
    # asked for the check).
    _release_block = report.get("release")
    if isinstance(_release_block, dict) and (
        _release_block.get("requested")
        or _release_block.get("status") not in (None, "not_declared")
    ):
        content_lines.extend(_format_release_lines(_release_block))

    # Pre-action approvals, when the run recorded any (or the caller asked).
    _pre_block = report.get("pre_action_approval")
    if isinstance(_pre_block, dict) and (
        _pre_block.get("requested") or _pre_block.get("requests")
    ):
        content_lines.extend(_format_pre_action_lines(_pre_block))

    # Human approval (step 3a). One line, and only when the run carries reviews
    # or approval steps, or the operator asked with --require-human-approval.
    _human = report.get("human_approval") if isinstance(report, dict) else None
    if isinstance(_human, dict) and (_human.get("present") or _human.get("required")):
        _h_status = str(_human.get("status") or "none").upper()
        _h_color = {
            "VERIFIED": "green",
            "NONE": "dim",
            "UNVERIFIED": "yellow",
            "INCOMPLETE": "yellow",
            "DENIED": "red",
            "FAILED": "red",
        }.get(_h_status, "yellow")
        content_lines.append(
            f"  [{_h_color}]- Human approval: {_h_status} — {_rich_escape(_human.get('detail') or '')}[/{_h_color}]"
        )

    # Who signed in when the sealer ran (EPI evidence server, optional sign-in).
    # Read from environment.json, which the file hashes cover, and shown only
    # when integrity and signature both passed.
    if isinstance(report, dict) and report.get("integrity_ok") and report.get("signature_valid"):
        try:
            from zipfile import ZipFile as _Zip

            with _Zip(Path(epi_file), "r") as _zf:
                if "environment.json" in _zf.namelist():
                    _who = (json.loads(_zf.read("environment.json")) or {}).get("sealer_identity") or {}
                    if _who.get("verified") is True:
                        _label = (
                            _who.get("email")
                            or (f"@{_who['username']}" if _who.get("username") else "")
                            or f"account {str(_who.get('account_id', ''))[:8]}"
                        )
                        content_lines.append(
                            f"  - Signed in:    {_rich_escape(_label)} via {_rich_escape(_who.get('verified_by', 'identity provider'))} "
                            "[dim](asserted by the sealing server; not proof of who typed the chat)[/dim]"
                        )
        except Exception:
            pass

    # Capture scope details (known gaps etc.) — part of SEAL facts.
    if isinstance(_cap, dict):
        _gaps = _cap.get("known_gaps") or []
        _surfaces = _cap.get("instrumented_surfaces") or []
        _stream = _cap.get("streaming", False)
        content_lines.append(f"  - Capture:      path={_rich_escape(_cap.get('capture_path', 'unknown'))} streaming={str(_stream).lower()}")
        if _surfaces and verbose:
            # Internal hook names: useful to engineers, noise to reviewers.
            content_lines.append(f"  - Surfaces:     {_rich_escape(', '.join([str(s) for s in _surfaces[:6]]))}{' …' if len(_surfaces) > 6 else ''}")
        _active = _cap.get("active_surfaces") or []
        if _active:
            content_lines.append(f"  - Active:       {_rich_escape(', '.join([str(s) for s in _active[:6]]))}{' …' if len(_active) > 6 else ''}")
        else:
            content_lines.append(
                "  - Active:       no auto-captured calls (steps were logged by the program itself)"
            )
        if _gaps:
            content_lines.append(f"  - Known gaps:   {len(_gaps)} declared (not captured by this recording)")
            for _g in (_gaps if verbose else _gaps[:3]):
                content_lines.append(f"      · {_rich_escape(str(_g))}")
            if len(_gaps) > 3 and not verbose:
                content_lines.append(f"      · … {len(_gaps) - 3} more (epi verify -v)")

    # Checkpoints — specific messages, never generic alone.
    _cps = report.get("checkpoints") if isinstance(report, dict) else None
    if isinstance(_cps, dict):
        _cp_count = int(_cps.get("count") or 0)
        _cp_ok = bool(_cps.get("ok", True))
        _cp_msgs = list(_cps.get("messages") or [])
        if _cp_count > 0 and _cp_ok:
            content_lines.append(f"  - Checkpoints:  { _cp_count} verified (forward-secure)")
        elif _cp_count > 0:
            content_lines.append(f"  [red]- Checkpoints:  {_cp_count} record(s), ISSUES FOUND[/red]")
            for _m in _cp_msgs[:3]:
                content_lines.append(f"  [red]  {_rich_escape(_m)}[/red]")
        else:
            content_lines.append("  - Checkpoints:  none (seal-time notarization only)")


    if not chain_ok:
        content_lines.append("  [red]- Chain:        BROKEN (prev_hash mismatch)[/red]")

    # Transparency (SCITT)
    transparency_ok = facts.get("transparency_ok")
    _scitt_self_issued = bool(facts.get("scitt_self_issued"))
    _scitt_url_any = (
        ((report.get("identity") or {}).get("scitt") or {}).get("service_url")
        if isinstance(report, dict) else None
    )
    _is_local_scitt = _scitt_self_issued or (
        str(_scitt_url_any or "").strip().lower() == "local"
    )
    if transparency_ok is not None and not _is_local_scitt:
        # Independent service: one clear VERIFIED / FAILED line.
        if transparency_ok:
            _pname = facts.get("scitt_service_name") or "pinned service"
            content_lines.append(f"  [green]- Transparency: VERIFIED (SCITT, {_rich_escape(_pname)})[/green]")
        else:
            content_lines.append("  [red]- Transparency: FAILED (SCITT)[/red]")
    elif transparency_ok is None and not _is_local_scitt and _scitt_url_any:
        # Receipt present but its service is not pinned here: not checked,
        # never verified from a key the file's author chose. (Host extracted
        # with plain string ops: verify.py must not import urllib at all —
        # test_open_core_boundary keeps the verifier import-clean/offline.)
        _host = str(_scitt_url_any).split("://", 1)[-1].split("/")[0].rsplit("@", 1)[-1].split(":")[0] or str(_scitt_url_any)
        content_lines.append(
            f"  [yellow]- Transparency: NOT CHECKED — receipt from {_rich_escape(_host, 200)}, a service you haven't "
            f"trusted (epi scitt trust {_rich_escape(_scitt_url_any, 200)})[/yellow]"
        )
    if _is_local_scitt:
        # A local receipt that failed validation keeps its own FAIL line first:
        # the caveat below must never soften or replace a hard failure.
        if transparency_ok is False:
            content_lines.append(
                "  [red]- Transparency: FAILED (local SCITT receipt did not validate)[/red]"
            )
        # Self-issued receipt: always a caveat, never an independent-ledger proof.
        content_lines.append(
            "  [yellow]![/yellow] [yellow]Receipt is self-issued (local), not from an independent "
            "transparency service (only checkable on the machine that issued it).[/yellow]"
        )

    # AIUC-1 Domain Layer
    aiuc1_data = report.get("aiuc1")
    if aiuc1_data:
        content_lines.append("")
        content_lines.append("[bold underline]EVIDENCE BY AIUC-1 DOMAIN[/bold underline]")
        content_lines.append("[dim]  EPI's own evidence checks, not an AIUC-1 result or certification.[/dim]")
        domains = aiuc1_data.get("domains", {})
        for domain_id in ["A", "B", "C", "D", "E", "F"]:
            domain = domains.get(domain_id)
            if not domain:
                continue
            d_status = domain.get("status", "UNKNOWN")
            d_label = domain.get("label", domain_id)
            d_color = _AIUC1_COLORS.get(d_status, "dim")
            d_text = _AIUC1_WORDS.get(d_status, d_status)
            content_lines.append(f"  [{d_color}]{domain_id}. {_rich_escape(d_label)}: {_rich_escape(d_text)}[/{d_color}]")
        overall = aiuc1_data.get("overall", "UNKNOWN")
        o_color = _AIUC1_COLORS.get(overall, "dim")
        o_text = _AIUC1_WORDS.get(overall, overall)
        content_lines.append(f"  [{o_color}]All domains: {_rich_escape(o_text)}[/{o_color}]")

    if "warnings" in report and report["warnings"]:
        content_lines.append("")
        content_lines.append("[bold yellow]Warnings:[/bold yellow]")
        for w in report["warnings"]:
            content_lines.append(f"  [yellow]![/yellow] {_rich_escape(w)}")

    # Pin / strict guidance when seal is valid but signer is not org-pinned
    if (
        signature_valid is True
        and id_upper in ("UNKNOWN", "LOCAL", "")
        and decision_status in ("WARN", "PASS")
    ):
        content_lines.append("")
        if id_upper == "LOCAL":
            content_lines.append(
                "[dim]Seal is cryptographically valid. Identity is LOCAL (key on this PC) — "
                "not an org trust pin. A full re-sign forgery also looks like this.[/dim]"
            )
        else:
            content_lines.append(
                "[dim]Seal is cryptographically valid. Identity is not pinned — "
                "anyone can re-sign a rebuilt chain with a fresh key.[/dim]"
            )
        if id_upper == "LOCAL":
            _own = (identity.get("local_key_name") if isinstance(identity, dict) else None) or "default"
            content_lines.append(f"[dim]  Your own key: epi keys trust {_rich_escape(_own)}[/dim]")
        else:
            content_lines.append(
                "[dim]  Pin the sender's key obtained from them directly — never from this file:[/dim]"
            )
            content_lines.append(
                "[dim]    epi keys trust --from-did did:web:<their-domain> --name <sender>[/dim]"
            )
            content_lines.append(
                "[dim]    epi keys trust <their-key-file> --name <sender>[/dim]"
            )
            content_lines.append(
                '[dim]        --fingerprint "<the fingerprint they read you by phone>"[/dim]'
            )
            content_lines.append(
                "[dim]  Never copy the fingerprint printed above: it is the file's own claim. "
                "Type the one the sender reads to you; the command refuses if they differ.[/dim]"
            )
        content_lines.append(
            f'[dim]  epi verify "{_rich_escape(epi_file)}" --policy strict[/dim]'
        )
        content_lines.append(
            "[dim]For insurers / claim acceptance: always use --policy strict "
            "(FAIL until org pin).[/dim]"
        )

    # One sentence for a reader who will not parse Facts / Seal / Policy.
    # The panel is dense by design; this line is the answer to "can I rely on
    # this file?", which is the only question most recipients actually have.
    if not (integrity_ok and sequence_ok and chain_ok):
        one_line = "This file was changed after it was sealed - do not rely on it."
    elif signature_valid is False:
        one_line = "The signature on this file is invalid - do not rely on it."
    elif signature_valid is None:
        one_line = (
            "This file is unsigned — strict requires a signature from a key "
            "you pinned; do not rely on it."
        )
    elif decision_status == "FAIL":
        one_line = (
            "The file is intact, but nobody you trust has vouched for who sealed it - "
            "confirm the sender's key before relying on it."
        )
    elif decision_status == "WARN":
        # Name the actual gap from the decision's failure codes / facts,
        # not a canned identity sentence: a pinned signer WARNing on
        # completeness or scope must not read as "who sealed it" again.
        _codes = set(decision.get("failure_codes") or [])
        _ea = facts.get("event_audit") if isinstance(facts.get("event_audit"), dict) else {}
        _scope = facts.get("capture_scope") if isinstance(facts.get("capture_scope"), dict) else {}
        _human = report.get("human_approval") if isinstance(report.get("human_approval"), dict) else {}
        if id_upper in ("UNKNOWN", "LOCAL", "") or self_asserted:
            one_line = (
                "The file is intact since sealing; what is not yet proven is who sealed it. "
                "Pin the sender's key before relying on it."
            )
        elif "EVIDENCE_NOT_EVALUATED" in _codes or _ea.get("basis") == "name_based":
            one_line = (
                "The file is intact since sealing; what is not yet proven is that every "
                "recorded request/response pair is complete (completeness is name-based, "
                "with no operation identity)."
            )
        elif _codes & {"EVIDENCE_DECLARATION_UNMET", "INSTRUMENTATION_NOT_ACTIVATED"} or str(
            _scope.get("verdict") or ""
        ) in ("declaration_unmet", "declaration_not_instrumented"):
            one_line = (
                "The file is intact since sealing; what is not yet proven is that everything "
                "was captured — the declared capture scope was not fully observed."
            )
        elif "EVIDENCE_SCOPE_UNKNOWN" in _codes or _scope.get("status") == "unknown":
            one_line = (
                "The file is intact since sealing; what is not yet proven is that everything "
                "was captured (no capture scope was declared)."
            )
        elif (_human.get("required") and not _human.get("requirement_met")) or str(
            decision_reason or ""
        ).lower().startswith("awaiting human approval"):
            one_line = (
                "The file is intact since sealing; what is not yet proven is final because "
                "a human approval is still pending."
            )
        else:
            one_line = (
                "The file is intact since sealing, but not everything required is "
                "proven yet — see the Reason line above."
            )
    else:
        one_line = (
            f"The file is intact and was sealed by {identity_name or 'a key you trust'}; "
            f"policy {decision_policy} is satisfied."
        )

    content_lines.insert(0, "")
    content_lines.insert(0, f"[bold]In one sentence:[/bold] {one_line}")

    content = "\n".join(content_lines)

    # Print panel
    panel = Panel(
        content,
        title=f"{status_symbol} EPI Verification Report",
        border_style=panel_style,
        expand=False,
    )
    console.print("\n")
    console.print(panel)
    console.print("")


def print_review_trust_report(review_report: dict):
    """Print the optional review trust verification result."""
    status = review_report.get("status")
    if status == "verified":
        style = "green"
        title = "[OK] Review Trust"
    elif status == "warnings":
        style = "yellow"
        title = "[WARN] Review Trust"
    else:
        style = "red"
        title = "[FAIL] Review Trust"

    lines = [
        f"[bold]Status:[/bold] {status}",
        f"[bold]Reviews:[/bold] {review_report.get('review_count', 0)}",
        f"[bold]Latest review:[/bold] {review_report.get('latest_review_id') or 'none'}",
        f"[bold]Binding:[/bold] {review_report.get('binding_valid')}",
        f"[bold]Signature:[/bold] {review_report.get('signature_valid')}",
        f"[bold]Chain:[/bold] {review_report.get('chain_valid')}",
    ]

    failures = list(review_report.get("failures") or [])
    warnings = list(review_report.get("warnings") or [])
    if failures:
        lines.append("")
        lines.append("[bold red]Failures:[/bold red]")
        lines.extend(f"  [red]-[/red] {item}" for item in failures[:5])
    if warnings:
        lines.append("")
        lines.append("[bold yellow]Warnings:[/bold yellow]")
        lines.extend(f"  [yellow]-[/yellow] {item}" for item in warnings[:5])

    console.print(Panel("\n".join(lines), title=title, border_style=style, expand=False))
    console.print("")
