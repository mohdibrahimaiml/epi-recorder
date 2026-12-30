"""An outside witness and decisions to tell it about, for tests.

The witness is EPI Cloud, or ``epi witness serve`` of a customer. This writes the same lines, with
the same signed receipts, so that a reader's side can be tested without a server.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core import pre_action, webhook
from epi_core.container import EPIContainer
from epi_core.keys import key_fingerprint
from epi_core.serialize import get_canonical_hash
from tests.helpers.approval_writer import Device, Server, build_request, public_hex, review_block, steps


class Witness:
    """One line per report, each with a signed receipt."""

    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.public = public_hex(self.key)
        self.lines: list[dict[str, Any]] = []

    def hear(self, report: dict[str, Any], at: str) -> None:
        raw = json.dumps(report)
        about = report.get("file_sha256") or report.get("signature_hash") or report.get("response_signature_hash")
        receipt = {
            "artifact_sha256": about or report["request_digest"],
            "inbox_id": "inb_1",
            "line_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "received_at": at,
            "seq": len(self.lines) + 1,
        }
        signed = json.dumps(receipt, separators=(",", ":"), ensure_ascii=False).encode()
        self.lines.append(
            {
                "inbox": "inb_1",
                "seq": receipt["seq"],
                "received_at": at,
                "payload_raw": raw,
                "receipt": {**receipt, "signature": self.key.sign(signed).hex()},
            }
        )

    def heard(self, asked: dict[str, list[str]]) -> list[dict[str, Any]]:
        """The lines about some decisions (by number) and files (by hash), as EPI Cloud gives them out."""

        def fits(line: dict[str, Any]) -> bool:
            report = json.loads(line["payload_raw"])
            return report.get("request_id") in asked["requests"] or report.get("file_sha256") in asked["files"]

        return [line for line in self.lines if fits(line)]

    def document(self) -> dict[str, Any]:
        """The witness.json that a reader downloads."""
        return {"witness_pubkey": self.public, "lines": self.lines}

    def own_log(self) -> str:
        """The received.jsonl of a customer who runs ``epi witness serve``: their own, so unsigned."""
        return "".join(
            json.dumps({**json.loads(line["payload_raw"]), "received_at": line["received_at"]}) + "\n" for line in self.lines
        )


def later(iso: str, seconds: float) -> str:
    return (datetime.fromisoformat(iso) + timedelta(seconds=seconds)).isoformat()


def decision(
    server: Server, person: Device, number: str, amount: int, answer: str = "approve",
    *, new: int | None = None, reason: str = "", question: str = "Refund a lost parcel?", **shown: Any,
) -> SimpleNamespace:
    """One decision as EPI Approvals writes it, and the reports about it with the time they arrived."""
    block, _note = review_block(question, change=["amount"], **{"because": ["No scan for 21 days"], **shown})
    request = build_request(
        tool="refund", arguments={"order": f"A-{number}", "amount": amount}, review=block, request_id=f"aprq_{number}"
    )
    response = person.answer(
        request, "change" if new else answer, server=server, reason=reason,
        changes={"amount": new} if new else None, role="Support lead",
    )
    ran_at = later(response["review"]["decided_at"], 1)
    refused = answer == "deny"
    record = steps(request, response, ran=not refused, blocked="a person said no" if refused else None)
    reports = [
        (webhook.build_approval_request_payload(request), later(request["requested_at"], 1)),
        (webhook.build_approval_response_payload(request, response), later(response["review"]["decided_at"], 1)),
    ]
    if not refused:
        record[-1]["content"]["executed_at"] = ran_at
        ran = {**request, "args_digest": pre_action.args_digest("refund", {"order": f"A-{number}", "amount": new or amount})}
        reports.append((webhook.build_approval_executed_payload(ran, response), later(ran_at, 1)))
    return SimpleNamespace(record=record, request=request, response=response, reports=reports)


def told(*decisions: SimpleNamespace, without: str = "") -> Witness:
    """A witness that heard of these decisions, but of no report of the kind ``without``."""
    witness = Witness()
    for one in decisions:
        for report, at in one.reports:
            if report["type"] != without:
                witness.hear(report, at)
    return witness


def sealed_report(file: Path, at: str = "2026-10-15T12:00:01+00:00") -> tuple[dict[str, Any], str]:
    """What the software reports when it seals a record, and when it arrived."""
    manifest = EPIContainer.read_manifest(file)
    return webhook.build_witness_payload(
        workflow_id=str(manifest.workflow_id),
        manifest_hash=get_canonical_hash(manifest, exclude_fields=["signature"]),
        file_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
        public_key=manifest.public_key,
        content_digest=webhook.witness_content_digest(manifest),
        key_fingerprint=key_fingerprint(str(manifest.public_key), grouped=False),
        steps=1,
        sealed_at="2026-10-15T12:00:00+00:00",
        seal_timestamp={"status": "none", "gen_time": None},
        goal=manifest.goal,
    ), at
