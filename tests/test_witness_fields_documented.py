"""A reviewer relies on the page that lists what leaves the company. It must name every field.

Until December 2026 it said that a witness never gets a person's name. That was right for a sealed
file and wrong for a decision.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from epi_core import webhook

REPO = Path(__file__).resolve().parents[1]
PAGE = (REPO / "docs" / "trust" / "ZERO-DATA-DEPLOYMENT.md").read_text(encoding="utf-8")
LEAVES = PAGE[PAGE.index("### Exactly what leaves") : PAGE.index("### What EPI Labs can and cannot see")]

QUESTION = {
    "request_id": "aprq_1", "request_digest": "a" * 64, "tool": "pay_claim", "args_digest": "b" * 64,
    "requested_at": "2026-12-26T09:00:00Z", "expires_at": "2026-12-26T10:00:00Z", "release_ref": {"name": "claims"},
}
ANSWER = {
    "decision": "approve", "approver": "Maya Lind", "key_fingerprint": "", "signed_at": "2026-12-26T09:01:00Z",
    "signature": "ed25519:aa:bb", "reason": "The invoice fits.", "auto": False,
}


def _reports() -> dict[str, dict]:
    return {
        "asked": webhook.build_approval_request_payload(QUESTION),
        "answered": webhook.build_approval_response_payload(QUESTION, ANSWER),
        "ran": webhook.build_approval_executed_payload(QUESTION, ANSWER, chain_head="c" * 64),
        "sealed": webhook.build_witness_payload(
            workflow_id="w", manifest_hash="a" * 64, file_sha256="b" * 64, content_digest="c" * 64, public_key="d" * 64,
            key_fingerprint="e" * 16, steps=3, sealed_at="2026-12-26T09:00:00Z", seal_timestamp={"status": "none"},
            goal="Refund", case_id="C-1", seal_seq=1, ledger_id="l", prev_seq=0, prev_content_digest="genesis",
            audience="a", nonce="n",
        ),
    }


@pytest.mark.parametrize("which", ["asked", "answered", "ran", "sealed"])
def test_every_field_that_leaves_is_on_the_page(which: str) -> None:
    named = set(re.findall(r"`([a-z_0-9]+)`", LEAVES))
    missing = set(_reports()[which]) - named - {"schema", "type"}
    assert not missing, f"docs/trust/ZERO-DATA-DEPLOYMENT.md does not name {sorted(missing)}"


def test_what_the_page_says_never_leaves_does_not_leave() -> None:
    """The reasons, the values and the question itself."""
    for name, report in _reports().items():
        said = repr(report)
        assert "The invoice fits." not in said, name
        assert "args_display" not in said and "question" not in report, name


def test_no_page_says_that_the_witness_never_gets_a_name() -> None:
    assert "| `approver` | **The name of the person who decided.** Personal data |" in LEAVES
    dpa = (REPO / "docs" / "DPA.md").read_text(encoding="utf-8")
    assert "**name of the person who decided**" in dpa
    for path in [*REPO.glob("docs/*.md"), *REPO.glob("docs/trust/*.md"), REPO / "scripts" / "build_trust_pack.py"]:
        text = " ".join(path.read_text(encoding="utf-8").lower().split())
        for wrong in ("witness receipts are hash-only", "witness entries are hash-only", "containing hashes only, never content"):
            assert wrong not in text, (path.name, wrong)
