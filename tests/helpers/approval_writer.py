"""Write signed approvals, for tests and for the sample files in this repository.

The free package reads and checks approvals. Asking for one and signing one is
EPI Approvals, in the licensed epi-enterprise package. This writes the same public
format, so the checker can be tested without that package.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core import passkey, pre_action

ORIGIN, RP_ID = "https://approvals.example.com", "approvals.example.com"


def _iso(moment: datetime) -> str:
    return moment.isoformat()


# --- requests ------------------------------------------------------------------


def review_block(
    question: str = "Refund Ana Ruiz for a lost parcel?",
    *,
    documents: dict[str, bytes] | None = None,
    change: list[str] | None = None,
    people: int = 1,
    rules: dict[str, Any] | None = None,
    test: str | None = None,
    **shown: Any,
) -> tuple[dict[str, Any], dict[str, str]]:
    """What the person sees, and the note that opens the seal ("real" or "check")."""
    note = {"kind": "check" if test else "real", "expected": test or "", "salt": secrets.token_hex(16)}
    block = {
        "question": question,
        "documents": [
            {"name": name, "media_type": "text/plain", "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}
            for name, body in (documents or {}).items()
        ],
        "editable": sorted(change or []),
        "approvals_needed": people,
        "rules": {"open_all_documents": True, "min_seconds": 0, "reason_required": ["change", "deny"], **(rules or {})},
        "seal": pre_action.seal_of_kind(note["kind"], note["expected"], note["salt"]),
        **shown,
    }
    return block, note


def build_request(
    *,
    tool: str,
    arguments: dict[str, Any],
    workflow_id: str = "refunds",
    request_id: str = "r1",
    nonce: str = "n1",
    timeout_seconds: float = 300,
    release_ref: dict[str, Any] | None = None,
    producer_public_key: str | None = None,
    review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    shown, hidden = pre_action.args_display(arguments)
    now = datetime.now(timezone.utc)
    request = {
        "version": pre_action.REVIEW_REQUEST_VERSION if review else pre_action.PRE_ACTION_VERSION,
        "request_id": request_id,
        "nonce": nonce,
        "workflow_id": workflow_id,
        "agent_host": socket.gethostname(),
        "tool": tool,
        "args_digest": pre_action.args_digest(tool, arguments),
        "args_display": shown,
        "redacted_fields": hidden,
        "context_digest": None,
        "vendor_description": None,
        "release_ref": release_ref,
        "requested_at": _iso(now),
        "expires_at": _iso(now + timedelta(seconds=timeout_seconds)),
        "producer_public_key": producer_public_key,
        **({"review": review} if review else {}),
    }
    request["request_digest"] = pre_action.request_digest(request)
    return request


# --- a key file (machines without a phone or browser) ----------------------------


def public_hex(key: Ed25519PrivateKey) -> str:
    return key.public_key().public_bytes_raw().hex()


def sign_with_key_file(
    request: dict[str, Any],
    key: Ed25519PrivateKey | None,
    *,
    name: str = "alice",
    decision: str = "approve",
    reason: str = "",
    signed_at: str | None = None,
    names_key: str | None = None,
) -> dict[str, Any]:
    """``key=None`` writes what auto-approve writes: an answer nobody signed."""
    public = names_key or (public_hex(key) if key else "")
    response: dict[str, Any] = {
        "version": pre_action.PRE_ACTION_VERSION,
        "request_id": request["request_id"],
        "request_digest": request["request_digest"],
        "decision": decision,
        "approver": name,
        "key_fingerprint": "",
        "public_key": public,
        "signed_on_host": socket.gethostname(),
        "reason": reason,
        "signed_at": signed_at or _iso(datetime.now(timezone.utc)),
        "auto": key is None,
    }
    sealed = key.sign(bytes.fromhex(pre_action.response_digest(response))).hex() if key else ""
    response["signature"] = f"ed25519:{public_hex(key)}:{sealed}" if key else None
    return response


# --- a phone or laptop -------------------------------------------------------------


class Server:
    """The company's approvals server: its own clock and its own key."""

    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.public = public_hex(self.key)

    def receipt(self, response: dict[str, Any]) -> dict[str, Any]:
        receipt = {
            "type": "epi-approval-receipt/v1",
            "request_id": response["request_id"],
            "response_signature_hash": pre_action.response_signature_hash(response),
            "review_digest": passkey.digest(response["review"]),
            "received_at": response["review"]["decided_at"],
            "server_public_key": self.public,
        }
        return {**receipt, "signature": self.key.sign(passkey.receipt_payload(receipt)).hex()}

    def team_card(self, *people: Device, team: str = "Northwind") -> dict[str, Any]:
        card = {
            "type": passkey.TEAM_CARD_TYPE,
            "team": team,
            "origin": ORIGIN,
            "rp_id": RP_ID,
            "issued_at": _iso(datetime.now(timezone.utc)),
            "server_public_key": self.public,
            "people": [person.card() for person in people],
        }
        return {**card, "signature": self.key.sign(passkey.team_card_payload(card)).hex()}


class Device:
    """One person's phone (P-256 key) or Windows laptop (RSA key)."""

    def __init__(self, name: str = "Tom Becker", *, windows: bool = False, **card: Any) -> None:
        self.name, self.extra, self.flags = name, card, 0x05  # touched, and checked who is holding it
        self.key: Any = rsa.generate_private_key(65537, 2048) if windows else ec.generate_private_key(ec.SECP256R1())
        numbers = self.key.public_key().public_numbers()
        if windows:
            self.jwk = {"kty": "RSA", "n": passkey.b64u(numbers.n.to_bytes(256, "big")), "e": "AQAB"}
        else:
            x, y = (passkey.b64u(n.to_bytes(32, "big")) for n in (numbers.x, numbers.y))
            self.jwk = {"kty": "EC", "crv": "P-256", "x": x, "y": y}
        self.credential_id = passkey.b64u(secrets.token_bytes(16))

    def card(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "key_type": passkey.approval_type(self.jwk),
            "credential_id": self.credential_id,
            "public_key_jwk": self.jwk,
            "origin": ORIGIN,
            "rp_id": RP_ID,
            **self.extra,
        }

    def client_data(self, challenge: str) -> dict[str, Any]:
        return {"type": "webauthn.get", "challenge": challenge, "origin": ORIGIN, "crossOrigin": False}

    def sign(self, challenge: str) -> tuple[bytes, bytes, bytes]:
        """What a browser returns: client data, authenticator data, signature."""
        client = json.dumps(self.client_data(challenge), separators=(",", ":")).encode()
        device = hashlib.sha256(RP_ID.encode()).digest() + bytes([self.flags]) + (7).to_bytes(4, "big")
        message = device + hashlib.sha256(client).digest()
        if self.jwk["kty"] == "RSA":
            return client, device, self.key.sign(message, padding.PKCS1v15(), hashes.SHA256())
        return client, device, self.key.sign(message, ec.ECDSA(hashes.SHA256()))

    def answer(
        self,
        request: dict[str, Any],
        decision: str = "approve",
        *,
        server: Server | None = None,
        reason: str = "",
        changes: dict[str, Any] | None = None,
        opened: list[str] | None = None,
        seconds: int = 95,
        decided_at: str | None = None,
        **facts: Any,
    ) -> dict[str, Any]:
        documents = [item["sha256"] for item in request["review"]["documents"]]
        asked = datetime.fromisoformat(request["requested_at"])
        review = {
            "opened_at": _iso(asked),
            "decided_at": decided_at or _iso(asked + timedelta(seconds=seconds)),
            "seconds": seconds,
            "opened": documents if opened is None else opened,
            "documents_total": len(documents),
            **facts,
        }
        signed = passkey.challenge_preimage(
            request, decision=decision, reason=reason, approver=self.name,
            origin=ORIGIN, rp_id=RP_ID, changes=changes, review=review,
        )
        client, device, signature = self.sign(passkey.challenge(signed))
        kind = passkey.approval_type(self.jwk)
        response = {
            "version": passkey.RESPONSE_VERSION,
            "approval_type": kind,
            "request_id": request["request_id"],
            "request_digest": request["request_digest"],
            "decision": decision,
            "reason": reason,
            "approver": self.name,
            **({"changes": changes} if changes else {}),
            "review": review,
            "origin": ORIGIN,
            "rp_id": RP_ID,
            "credential_id": self.credential_id,
            "credential_public_key_jwk": self.jwk,
            "public_key": passkey.credential_key_id(self.jwk),
            "client_data_json": passkey.b64u(client),
            "authenticator_data": passkey.b64u(device),
            "signature": f"{kind}:{self.credential_id}:{passkey.b64u(signature)}",
        }
        if server:
            response["receipt"] = server.receipt(response)
        return response


# --- an answer added to a sealed run -----------------------------------------------------


def make_approval_entry(
    *,
    approval_id: str | None,
    decision: str,
    action: str,
    reason: str | None,
    approver_name: str,
    key_fingerprint_hex: str,
    case_level: bool = False,
    signed_at: str | None = None,
    demo_key: bool = False,
) -> dict[str, Any]:
    """The ``reviews[]`` entry with one person's answer about a run.

    ``demo_key`` marks a throwaway key in a sample file, so nobody takes the
    sample for a real person's answer.
    """
    from epi_core.review import APPROVAL_ENTRY_TYPE, APPROVAL_VERSION

    return {
        "entry_type": APPROVAL_ENTRY_TYPE,
        "approval_version": APPROVAL_VERSION,
        "approval_id": None if case_level else approval_id,
        "case_level": case_level,
        "decision": decision,
        "action": action,
        "reason": reason or "",
        "signed_at": signed_at or _iso(datetime.now(timezone.utc)),
        "approver": {"name": approver_name, "key_fingerprint": key_fingerprint_hex},
        **({"demo_key": True} if demo_key else {}),
    }


# --- a version of the AI ---------------------------------------------------------------


def _write_version_answer(path: Path, name: str, answer: dict[str, Any], key: Ed25519PrivateKey | None) -> Any:
    from epi_core.container import EPIContainer
    from epi_core.review import ReviewRecord, add_review_to_artifact

    release = EPIContainer.read_manifest(path).release
    entry = {
        "entry_type": "release_approval",
        "approval_version": "1.0.0",
        "release_id": release.release_id,
        "release_digest": release.release_digest,
        **answer,
    }
    record = ReviewRecord(reviewed_by=name, reviews=[entry])
    add_review_to_artifact(path, record, private_key=key)
    return record


def sign_version(
    path: Path,
    key: Ed25519PrivateKey,
    *,
    name: str = "alice",
    decision: str = "approve",
    signed_at: str | None = None,
) -> Any:
    """One person's answer about a version, signed with a key file."""
    answer = {
        "decision": decision,
        "reason": "",
        "signed_at": signed_at or _iso(datetime.now(timezone.utc)),
        "approver": {"name": name, "key_fingerprint": ""},
    }
    return _write_version_answer(path, name, answer, key)


def answer_version(
    path: Path, person: Device, server: Server, decision: str = "approve", **options: Any
) -> Any:
    """One person's answer about a version, signed on their phone."""
    from epi_core.container import EPIContainer

    release = EPIContainer.read_manifest(path).release
    block, _note = review_block(f"Put {release.name} {release.version} into use?")
    request = build_request(
        tool="epi.version.approve",
        arguments={"version": release.version, "release_digest": release.release_digest},
        review=block,
    )
    options.setdefault("reason", "tested on last month's cases")
    response = person.answer(request, decision, server=server, **options)
    return _write_version_answer(
        path, person.name, {"decision": decision, "phone_approval": {"request": request, "response": response}}, None
    )


# --- the record ----------------------------------------------------------------------


def steps(
    request: dict[str, Any],
    *answers: dict[str, Any],
    ran: dict[str, Any] | bool | None = None,
    blocked: str | None = None,
    test: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """``ran=True`` runs with the approved values; a dict runs with those values."""
    request_id = request["request_id"]
    out = [{"kind": pre_action.STEP_REQUEST, "content": request}]
    out += [
        {"kind": pre_action.STEP_RESPONSE, "content": {"request_id": request_id, "response": answer}}
        for answer in answers
    ]
    if test:
        out.append({"kind": pre_action.STEP_CHECK, "content": {"request_id": request_id, **test}})
    if ran:
        values = dict(request["args_display"])
        for answer in answers:
            values.update(answer.get("changes") or {})
        digest = pre_action.args_digest(request["tool"], values if ran is True else ran)
        out.append({"kind": pre_action.STEP_EXECUTED, "content": {"request_id": request_id, "args_digest": digest}})
    if blocked:
        out.append({"kind": pre_action.STEP_BLOCKED, "content": {"request_id": request_id, "reason": blocked}})
    return out


def seal(
    path: Path, *records: list[dict[str, Any]], key: Ed25519PrivateKey, card: dict[str, Any] | None = None
) -> Path:
    """Put records in one signed ``.epi`` file, with the team card if given."""
    from epi_core.container import EPIContainer
    from epi_core.jsonl import dumps_jsonl_line
    from epi_core.schemas import ManifestModel, StepModel
    from epi_core.serialize import get_canonical_hash
    from epi_core.trust import sign_manifest

    work = path.with_suffix(".work")
    work.mkdir()
    previous, lines = "CHAIN_START", []
    for index, step in enumerate(step for record in records for step in record):
        model = StepModel(index=index, timestamp=datetime.now(timezone.utc), prev_hash=previous, **step)
        lines.append(dumps_jsonl_line(model.model_dump(mode="json", exclude_none=True)))
        previous = get_canonical_hash(model, format="json")
    (work / "steps.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if card:
        target = work / passkey.TEAM_CARD_FILE
        target.parent.mkdir()
        target.write_text(json.dumps(card), encoding="utf-8")
    EPIContainer.pack(
        work, ManifestModel(goal="Decisions reviewed by people"), path,
        signer_function=lambda manifest: sign_manifest(manifest, key, "approvals-server"),
        preserve_generated=True, generate_analysis=False, notarize=False,
    )
    return path
