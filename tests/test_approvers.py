"""Human-signed approvals (step 3a): registry, classification, verification.

These tests pin the two properties that matter most:

* a 1.2.0 approval must not look like tampering to an older (4.6.x) reader —
  the approval rides inside `reviews`, so the old content hash is unchanged;
* nothing is `human_signed` unless the key is pinned as an approver AND differs
  from the sealing key.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
import typer
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from typer.testing import CliRunner

from epi_cli.review import app as review_app
from epi_cli.verify import verify_command
from epi_core.approvers import ApproverRegistry, reserved_key_reason
from epi_core.container import EPIContainer
from epi_core.keys import KeyManager, key_fingerprint
from epi_core.review import (
    APPROVAL_ENTRY_TYPE,
    ReviewRecord,
    add_review_to_artifact,
    canonical_review_json,
    make_approval_entry,
    read_review_records,
    verify_human_approvals,
    verify_review_trust,
)
from epi_core.schemas import ManifestModel
from epi_core.time_utils import utc_now
from epi_core.trust import sign_manifest, verify_embedded_manifest_signature

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolate_epi_dirs(tmp_path, monkeypatch):
    """Never read the developer's real approver registry or agent keys."""
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", str(tmp_path / "trusted_approvers"))
    monkeypatch.setenv("EPI_APPROVER_KEYS_DIR", str(tmp_path / "approver_keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.delenv("EPI_KEYS_DIR", raising=False)


# ---------------------------------------------------------------------------
# Frozen 4.6.x reader — what an already-deployed verifier does with our record
# ---------------------------------------------------------------------------

_OLD_V11_FIELDS = (
    "review_id",
    "review_version",
    "reviewer_identity",
    "reviewed_by",
    "reviewed_at",
    "reviews",
    "artifact_binding",
    "previous_review_hash",
    "review_hash",
    "review_signature",
)


def _old_from_dict(data: dict) -> dict:
    """epi-recorder 4.6.x ReviewRecord.from_dict — silently drops unknown keys."""
    return {
        "reviewed_by": str(data.get("reviewed_by") or "reviewer"),
        "reviews": list(data.get("reviews") or []),
        "reviewed_at": data.get("reviewed_at"),
        "review_version": str(data.get("review_version") or "1.0.0"),
        "review_id": data.get("review_id"),
        "reviewer_identity": data.get("reviewer_identity"),
        "artifact_binding": data.get("artifact_binding"),
        "previous_review_hash": data.get("previous_review_hash"),
        "review_hash": data.get("review_hash"),
        "review_signature": data.get("review_signature"),
        "case_level_review": bool(data.get("case_level_review")),
        "certification_level": "audit",  # 4.6.x never reads the stored value
    }


def _old_to_dict(record: dict) -> dict:
    payload = {field: record.get(field) for field in _OLD_V11_FIELDS}
    if record.get("case_level_review"):
        payload["case_level_review"] = True
    payload["certification_level"] = record.get("certification_level", "audit")
    return payload


def _old_content_hash(record: dict) -> str:
    payload = _old_to_dict(record)
    payload.pop("review_hash", None)
    payload.pop("review_signature", None)
    return hashlib.sha256(canonical_review_json(payload).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _pub_hex(private_key) -> str:
    return private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()


def _save_key(keys_dir: Path, name: str, private_key: Ed25519PrivateKey) -> None:
    manager = KeyManager(keys_dir=keys_dir)
    manager._key_file_path(name, ".key").write_bytes(
        private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    manager._key_file_path(name, ".pub").write_bytes(
        private_key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )


def _pin(tmp_path: Path, name: str, private_key) -> str:
    directory = tmp_path / "trusted_approvers"
    ApproverRegistry(directory).add(name, _pub_hex(private_key))
    return str(directory)


def _sealed_epi(
    tmp_path: Path, *, requests=(), name="case.epi", chained=False
) -> tuple[Path, Ed25519PrivateKey]:
    """A sealed artifact with a known sealing key and optional approval requests.

    ``chained=True`` writes real ``prev_hash`` links, which strict policy
    requires (a pre-chain artifact FAILs on "Step hash chain absent" before the
    approval rules are ever reached).
    """
    source = tmp_path / f"{name}.src"
    source.mkdir(parents=True, exist_ok=True)
    steps: list[dict] = [
        {"index": 0, "kind": "agent.decision", "content": {"result": "approved"}}
    ]
    for offset, (approval_id, action) in enumerate(requests, start=1):
        steps.append(
            {
                "index": offset,
                "kind": "agent.approval.request",
                "content": {"action": action, "approval_id": approval_id},
            }
        )
    if chained:
        from epi_core.schemas import StepModel
        from epi_core.serialize import get_canonical_hash

        prev_hash = "CHAIN_START"
        chained_steps: list[dict] = []
        for step in steps:
            model = StepModel(
                index=step["index"],
                timestamp=utc_now(),
                kind=step["kind"],
                content=step["content"],
                prev_hash=prev_hash,
            )
            chained_steps.append(model.model_dump(mode="json"))
            prev_hash = get_canonical_hash(model, format="json")
        steps = chained_steps
    (source / "steps.jsonl").write_text(
        "\n".join(json.dumps(step) for step in steps) + "\n", encoding="utf-8"
    )

    sealing_key = Ed25519PrivateKey.generate()
    epi_path = tmp_path / name
    EPIContainer.pack(
        source,
        ManifestModel(workflow_id=uuid4(), created_at=utc_now(), cli_command="pytest"),
        epi_path,
        signer_function=lambda manifest: sign_manifest(manifest, sealing_key, "test"),
        preserve_generated=True,
        generate_analysis=False,
    )
    return epi_path, sealing_key


def _approval_record(
    *,
    signing_key,
    approval_id: str | None = "refund-7",
    decision: str = "approve",
    action: str = "refund REF-7",
    name: str = "alice@bank.com",
    fingerprint: str | None = None,
    case_level: bool = False,
) -> ReviewRecord:
    return ReviewRecord(
        reviewed_by=name,
        reviews=[
            make_approval_entry(
                approval_id=approval_id,
                decision=decision,
                action=action,
                reason="checked against ledger",
                approver_name=name,
                key_fingerprint_hex=(
                    fingerprint
                    if fingerprint is not None
                    else key_fingerprint(_pub_hex(signing_key), grouped=False)
                ),
                case_level=case_level,
            )
        ],
        reviewer_identity={
            "type": "email",
            "value": name,
            "role": "Approver",
            "org": "Unknown",
            "verified": False,
        },
    )


def _classifications(state: dict) -> list[str]:
    return [item["classification"] for item in state["approvals"]]


def _flat(text: str) -> str:
    """Collapse the panel's box drawing and line wrapping for substring checks."""
    return " ".join(text.replace("│", " ").split())


# ---------------------------------------------------------------------------
# BLOCKING: old readers must not see a false tamper alarm
# ---------------------------------------------------------------------------


def test_old_reader_hash_is_stable_for_1_2_0_approval(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)

    record = _approval_record(signing_key=approver)
    add_review_to_artifact(epi_path, record, private_key=approver)

    stored = read_review_records(epi_path)[0]
    assert stored.review_version == "1.2.0"
    assert "approval" not in stored.to_dict()  # no top-level approval field
    assert stored.reviewer_identity["verified"] is False

    old_hash = _old_content_hash(dict(stored.to_dict()))
    assert old_hash == stored.review_hash == stored.content_hash()

    parts = stored.review_signature.split(":")
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(parts[1])).verify(
        bytes.fromhex(parts[2]), bytes.fromhex(old_hash)
    )


def test_approval_never_adds_a_top_level_field(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)
    payload = dict(read_review_records(epi_path)[0].to_dict())
    assert "approval" not in payload
    assert payload["reviews"][0]["entry_type"] == APPROVAL_ENTRY_TYPE
    assert payload["certification_level"] == "audit"


def test_sealed_evidence_unchanged_by_an_approval(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    before = EPIContainer.read_manifest(epi_path).model_dump()
    approver = Ed25519PrivateKey.generate()
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)
    after = EPIContainer.read_manifest(epi_path).model_dump()
    assert before == after
    ok, _, message = verify_embedded_manifest_signature(EPIContainer.read_manifest(epi_path))
    assert ok is True, message


# ---------------------------------------------------------------------------
# Classification shortcut matrix
# ---------------------------------------------------------------------------


def test_signed_by_a_pinned_approver_is_human_signed(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)

    state = verify_human_approvals(epi_path)
    assert state["status"] == "verified"
    assert state["requirement_met"] is True
    assert _classifications(state) == ["human_signed"]
    assert state["approvals"][0]["approver_name"] == "alice@bank.com"
    assert state["approvals"][0]["approval_id_present"] is True


def test_unpinned_key_is_signed_unknown_key(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)

    state = verify_human_approvals(epi_path)
    assert state["status"] == "incomplete"  # the sealed request is not covered
    assert state["requirement_met"] is False
    assert _classifications(state) == ["signed_unknown_key"]
    assert "unpinned key" in state["detail"]


def test_pinned_signer_is_not_an_approver(tmp_path, monkeypatch):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    vendor = Ed25519PrivateKey.generate()
    trusted_keys = tmp_path / "trusted_keys"
    trusted_keys.mkdir()
    vendor_pub = tmp_path / "vendor.pub"
    vendor_pub.write_text(_pub_hex(vendor), encoding="utf-8")
    KeyManager().trust_key(vendor_pub, trusted_keys_dir=trusted_keys, trusted_name="vendor")
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trusted_keys))

    add_review_to_artifact(epi_path, _approval_record(signing_key=vendor), private_key=vendor)
    state = verify_human_approvals(epi_path)
    assert state["status"] == "incomplete"
    assert _classifications(state) == ["signed_unknown_key"]


def test_sealing_key_signed_approval_is_not_independent(tmp_path):
    epi_path, sealing_key = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    # The sealing key is also pinned as an approver: the sealing-key rule wins.
    _pin(tmp_path, "the-agent", sealing_key)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=sealing_key, name="the-agent"),
        private_key=sealing_key,
    )
    state = verify_human_approvals(epi_path)
    assert _classifications(state) == ["signed_by_sealing_key"]
    assert state["status"] == "incomplete"
    assert "sealing key" in state["detail"]


def test_tampered_approval_is_invalid(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)

    member = _ledger_member(epi_path)
    payload = EPIContainer.read_member_json(epi_path, member)
    payload["reviews"][0]["decision"] = "deny"
    _replace_members(epi_path, {member: json.dumps(payload)})

    state = verify_human_approvals(epi_path)
    assert state["status"] == "failed"
    assert "review_hash" in state["detail"]


def test_fingerprint_claim_mismatch_is_invalid(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    other = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(
            signing_key=approver, fingerprint=key_fingerprint(_pub_hex(other), grouped=False)
        ),
        private_key=approver,
    )
    state = verify_human_approvals(epi_path)
    assert state["status"] == "failed"
    assert "key_fingerprint" in state["detail"]


def test_unsigned_approval_is_unsigned(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver))  # no private key
    assert _classifications(verify_human_approvals(epi_path)) == ["unsigned"]


def test_approval_copied_to_another_file_is_invalid(tmp_path):
    source, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")], name="source.epi")
    target, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")], name="target.epi")
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(source, _approval_record(signing_key=approver), private_key=approver)
    _copy_review_members(source, target)
    state = verify_human_approvals(target)
    assert state["status"] == "failed"
    assert "binding" in state["detail"]


def test_cli_verify_rejects_a_copied_approval(tmp_path, capsys):
    """`epi verify --require-human-approval` exits 1 and names the binding."""
    source, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")], name="source.epi")
    target, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")], name="target.epi")
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(source, _approval_record(signing_key=approver), private_key=approver)
    _copy_review_members(source, target)

    with pytest.raises(typer.Exit) as exit_info:
        verify_command(ctx=MagicMock(), verbose=True, epi_file=target, require_human_approval=True)

    assert exit_info.value.exit_code == 1
    assert "does not match this artifact binding" in _flat(capsys.readouterr().out)


def test_broken_chain_makes_the_approval_invalid(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)
    add_review_to_artifact(
        epi_path, _approval_record(signing_key=approver, decision="deny"), private_key=approver
    )
    member = _ledger_member(epi_path)
    payload = EPIContainer.read_member_json(epi_path, member)
    payload["previous_review_hash"] = "0" * 64
    _replace_members(epi_path, {member: json.dumps(payload)})

    state = verify_human_approvals(epi_path)
    assert state["status"] == "failed"
    assert "chain" in state["detail"].lower()


def test_approver_name_comes_from_the_verifiers_registry(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    # The record claims to be the CEO; the verifier's registry says otherwise.
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, name="ceo@bank.com"),
        private_key=approver,
    )
    state = verify_human_approvals(epi_path)
    assert state["status"] == "verified"
    assert state["approvals"][0]["approver_name"] == "alice@bank.com"
    assert state["approvals"][0]["claimed_approver_name"] == "ceo@bank.com"
    assert state["warnings"]


# ---------------------------------------------------------------------------
# --require-human-approval: per request, not "latest decision overall"
# ---------------------------------------------------------------------------


def test_require_human_approval_is_per_request(tmp_path):
    epi_path, _ = _sealed_epi(
        tmp_path, requests=[("refund-7", "refund REF-7"), ("refund-8", "refund REF-8")]
    )
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)

    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, approval_id="refund-7"),
        private_key=approver,
    )
    state = verify_human_approvals(epi_path)
    assert [item["status"] for item in state["requests"]] == ["approved", "missing"]
    assert state["requirement_met"] is False
    with pytest.raises(typer.Exit):
        verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path, require_human_approval=True)

    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, approval_id="refund-8"),
        private_key=approver,
    )
    state = verify_human_approvals(epi_path)
    assert [item["status"] for item in state["requests"]] == ["approved", "approved"]
    assert state["requirement_met"] is True
    verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path, require_human_approval=True)


def test_deny_on_a_request_fails_the_requirement(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, decision="deny"),
        private_key=approver,
    )
    state = verify_human_approvals(epi_path)
    assert state["status"] == "denied"  # a person really signed it, and said no
    assert state["requirement_met"] is False
    with pytest.raises(typer.Exit):
        verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path, require_human_approval=True)


def test_case_level_approval_satisfies_a_run_with_requests(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, approval_id=None, case_level=True, action=""),
        private_key=approver,
    )
    assert verify_human_approvals(epi_path)["requirement_met"] is True
    verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path, require_human_approval=True)


def test_no_requests_and_no_approval_fails_the_requirement(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path)
    state = verify_human_approvals(epi_path)
    assert state["status"] == "none"
    assert state["requirement_met"] is False
    with pytest.raises(typer.Exit):
        verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path, require_human_approval=True)


def test_agent_reported_only_is_never_verified(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    _append_step(
        epi_path,
        {
            "index": 99,
            "kind": "agent.approval.response",
            "content": {"action": "refund REF-7", "approved": True, "reviewer": "ceo@bank.com"},
        },
    )
    state = verify_human_approvals(epi_path)
    assert state["status"] == "none"
    assert state["agent_reported_approvals"] == 1
    assert "agent" in state["detail"]


def test_approval_id_not_a_sealed_request_does_not_satisfy(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, approval_id="not-a-request"),
        private_key=approver,
    )
    state = verify_human_approvals(epi_path)
    assert state["approvals"][0]["approval_id_present"] is False
    assert state["requirement_met"] is False


def test_verify_is_silent_for_a_run_with_no_approvals(tmp_path, capsys):
    epi_path, _ = _sealed_epi(tmp_path)
    verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path)
    assert "Human approval" not in capsys.readouterr().out


def test_verify_headline_summarises_the_requests(tmp_path, capsys):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)
    verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path)
    assert (
        "Human approval: VERIFIED — 1 of 1 requests signed off by pinned approvers after sealing"
        in _flat(capsys.readouterr().out)
    )


def test_verify_prints_the_approvers_own_clock_for_a_case_level_run(tmp_path, capsys):
    epi_path, _ = _sealed_epi(tmp_path)  # no sealed requests
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, approval_id=None, case_level=True, action=""),
        private_key=approver,
    )
    verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path)
    out = _flat(capsys.readouterr().out)
    assert "Human approval: VERIFIED" in out
    assert "approver's clock" in out


# ---------------------------------------------------------------------------
# Approver registry + `epi approvers add` refuses reserved keys (item 7)
# ---------------------------------------------------------------------------


def test_registry_add_list_remove(tmp_path):
    registry = ApproverRegistry(tmp_path / "approvers")
    key = Ed25519PrivateKey.generate()
    registry.add("alice@bank.com", _pub_hex(key), roles=["approver"])
    entries = registry.list()
    assert [entry["name"] for entry in entries] == ["alice@bank.com"]
    assert entries[0]["key_fingerprint"] == key_fingerprint(_pub_hex(key), grouped=False)
    assert registry.get_by_key(_pub_hex(key))["name"] == "alice@bank.com"
    assert registry.remove("alice@bank.com") is True
    assert registry.list() == []


def test_registry_refuses_name_collision_with_a_different_key(tmp_path):
    registry = ApproverRegistry(tmp_path / "approvers")
    registry.add("alice@bank.com", _pub_hex(Ed25519PrivateKey.generate()))
    with pytest.raises(FileExistsError):
        registry.add("alice@bank.com", _pub_hex(Ed25519PrivateKey.generate()))


def test_registry_refuses_a_name_that_is_not_a_file_stem(tmp_path):
    registry = ApproverRegistry(tmp_path / "approvers")
    with pytest.raises(ValueError):
        registry.add("..", _pub_hex(Ed25519PrivateKey.generate()))


def test_reserved_key_reason_flags_agent_and_pinned_signer(tmp_path, monkeypatch):
    agent_dir = tmp_path / "agent_keys"
    monkeypatch.setenv("EPI_KEYS_DIR", str(agent_dir))
    agent_key = Ed25519PrivateKey.generate()
    _save_key(agent_dir, "default", agent_key)
    assert reserved_key_reason(_pub_hex(agent_key)) is not None

    trusted = tmp_path / "trusted_keys"
    trusted.mkdir()
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trusted))
    vendor = Ed25519PrivateKey.generate()
    (trusted / "vendor.pub").write_text(_pub_hex(vendor), encoding="utf-8")
    assert reserved_key_reason(_pub_hex(vendor)) is not None

    assert reserved_key_reason(_pub_hex(Ed25519PrivateKey.generate())) is None


def test_approvers_add_refuses_a_reserved_key(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", str(tmp_path / "target_approvers"))
    agent_dir = tmp_path / "agent_keys"
    monkeypatch.setenv("EPI_KEYS_DIR", str(agent_dir))
    agent_key = Ed25519PrivateKey.generate()
    _save_key(agent_dir, "default", agent_key)
    pub_file = tmp_path / "agent.pub"
    pub_file.write_text(_pub_hex(agent_key), encoding="utf-8")

    from epi_cli.approvers import app as approvers_app

    agent_fp = key_fingerprint(_pub_hex(agent_key))
    result = runner.invoke(
        approvers_app,
        ["add", str(pub_file), "--name", "the-agent", "--fingerprint", agent_fp],
    )
    assert result.exit_code == 1
    assert "Refusing" in result.output
    assert ApproverRegistry(tmp_path / "target_approvers").list() == []

    forced = runner.invoke(
        approvers_app,
        [
            "add", str(pub_file), "--name", "the-agent",
            "--fingerprint", agent_fp, "--force",
        ],
    )
    assert forced.exit_code == 0
    assert len(ApproverRegistry(tmp_path / "target_approvers").list()) == 1


def test_approvers_add_requires_a_matching_fingerprint(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", str(tmp_path / "target_approvers"))
    key = Ed25519PrivateKey.generate()
    pub_file = tmp_path / "alice.pub"
    pub_file.write_text(_pub_hex(key), encoding="utf-8")

    from epi_cli.approvers import app as approvers_app

    refused = runner.invoke(
        approvers_app,
        ["add", str(pub_file), "--name", "alice@bank.com", "--fingerprint", "deadbeef"],
    )
    assert refused.exit_code == 1
    assert ApproverRegistry(tmp_path / "target_approvers").list() == []

    accepted = runner.invoke(
        approvers_app,
        [
            "add", str(pub_file), "--name", "alice@bank.com",
            "--fingerprint", key_fingerprint(_pub_hex(key)),
        ],
    )
    assert accepted.exit_code == 0, accepted.output


def test_approvers_echo_bracketed_input_literally(tmp_path, monkeypatch):
    """Typed names and paths are shown as text; Rich used to parse them as
    markup, so a `[/bold]` in them crashed the command with a MarkupError."""
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", str(tmp_path / "target_approvers"))
    key = Ed25519PrivateKey.generate()
    pub_file = tmp_path / "alice.pub"
    pub_file.write_text(_pub_hex(key), encoding="utf-8")

    from epi_cli.approvers import app as approvers_app

    def flat(output: str) -> str:
        return " ".join(output.split())

    unreadable = runner.invoke(
        approvers_app, ["add", "[/red]missing.pub", "--name", "a", "--fingerprint", "x"]
    )
    assert isinstance(unreadable.exception, SystemExit), repr(unreadable.exception)
    assert unreadable.exit_code == 1
    assert "[/red]missing.pub" in flat(unreadable.output)

    refused = runner.invoke(
        approvers_app,
        ["add", str(pub_file), "--name", "[/bold]alice", "--fingerprint", "[/bold] 00"],
    )
    assert isinstance(refused.exception, SystemExit), repr(refused.exception)
    assert refused.exit_code == 1
    assert "Not pinned" in refused.output
    assert "--name [/bold]alice" in flat(refused.output)
    assert ApproverRegistry(tmp_path / "target_approvers").list() == []

    accepted = runner.invoke(
        approvers_app,
        [
            "add", str(pub_file), "--name", "[/bold]alice",
            "--fingerprint", key_fingerprint(_pub_hex(key)),
        ],
    )
    assert accepted.exit_code == 0, accepted.output
    assert "[/bold]alice" in accepted.output
    listed = runner.invoke(approvers_app, ["list"])
    assert listed.exit_code == 0, listed.output
    assert "[/bold]alice" in listed.output


# ---------------------------------------------------------------------------
# Browser-shaped records (epi_viewer_static/crypto.js epiBuildSignedReviewRecord)
# ---------------------------------------------------------------------------


def _browser_review(approver, *, with_approval: bool) -> ReviewRecord:
    if with_approval:
        entries = [
            make_approval_entry(
                approval_id="refund-7",
                decision="approve",
                action="refund REF-7",
                reason="ok",
                approver_name="browser",
                key_fingerprint_hex=key_fingerprint(_pub_hex(approver), grouped=False),
            )
        ]
    else:
        entries = [
            {
                "fault_step": None,
                "rule_id": None,
                "fault_type": None,
                "outcome": "dismissed",
                "notes": "browser review",
                "reviewer": "browser",
                "timestamp": utc_now().isoformat(),
            }
        ]
    return ReviewRecord(
        reviewed_by="browser",
        reviews=entries,
        review_version="1.1.0",  # crypto.js EPI_REVIEW_VERSION
        case_level_review=True,
    )


def test_browser_review_record_is_not_an_approval(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    browser_key = Ed25519PrivateKey.generate()
    add_review_to_artifact(
        epi_path, _browser_review(browser_key, with_approval=False), private_key=browser_key
    )
    assert verify_human_approvals(epi_path)["status"] == "none"


def test_browser_approval_counts_only_when_pinned_and_not_the_sealer(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    browser_key = Ed25519PrivateKey.generate()
    add_review_to_artifact(
        epi_path, _browser_review(browser_key, with_approval=True), private_key=browser_key
    )
    assert _classifications(verify_human_approvals(epi_path)) == ["signed_unknown_key"]

    _pin(tmp_path, "browser", browser_key)
    assert _classifications(verify_human_approvals(epi_path)) == ["human_signed"]

    sealing_epi, sealing_key = _sealed_epi(
        tmp_path, requests=[("refund-7", "refund REF-7")], name="sealed.epi"
    )
    _pin(tmp_path, "sealer", sealing_key)
    add_review_to_artifact(
        sealing_epi, _browser_review(sealing_key, with_approval=True), private_key=sealing_key
    )
    assert _classifications(verify_human_approvals(sealing_epi)) == ["signed_by_sealing_key"]


# ---------------------------------------------------------------------------
# `epi review approve` end to end
# ---------------------------------------------------------------------------


def _approver_env(tmp_path, monkeypatch, name="alice@bank.com", *, private_key=None):
    keys_dir = tmp_path / "approver_keys"
    monkeypatch.setenv("EPI_APPROVER_KEYS_DIR", str(keys_dir))
    key = private_key or Ed25519PrivateKey.generate()
    _save_key(keys_dir, name, key)
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", _pin(tmp_path, name, key))
    return key


def test_review_approve_end_to_end(tmp_path, monkeypatch):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    _approver_env(tmp_path, monkeypatch)
    manifest_before = EPIContainer.read_manifest(epi_path).model_dump()

    result = runner.invoke(
        review_app,
        [
            str(epi_path), "approve",
            "--approval-id", "refund-7",
            "--decision", "approve",
            "--as", "alice@bank.com",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "Signed approval written" in result.output

    state = verify_human_approvals(epi_path)
    assert state["status"] == "verified"
    assert state["requirement_met"] is True
    assert state["approvals"][0]["approval_id_present"] is True

    assert EPIContainer.read_manifest(epi_path).model_dump() == manifest_before
    ok, _, message = verify_embedded_manifest_signature(EPIContainer.read_manifest(epi_path))
    assert ok is True, message


def test_review_approve_refuses_unknown_approval_id(tmp_path, monkeypatch):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    _approver_env(tmp_path, monkeypatch)
    result = runner.invoke(
        review_app,
        [str(epi_path), "approve", "--approval-id", "nope", "--as", "alice@bank.com", "--yes"],
    )
    assert result.exit_code == 1
    assert "No agent.approval.request" in result.output


def test_review_approve_refuses_self_approval(tmp_path, monkeypatch):
    epi_path, sealing_key = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    _approver_env(tmp_path, monkeypatch, "the-agent", private_key=sealing_key)
    result = runner.invoke(
        review_app,
        [str(epi_path), "approve", "--approval-id", "refund-7", "--as", "the-agent", "--yes"],
    )
    assert result.exit_code == 1
    assert "separation of duties" in result.output


def test_review_approve_refuses_bad_decision(tmp_path, monkeypatch):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    _approver_env(tmp_path, monkeypatch)
    result = runner.invoke(
        review_app,
        [str(epi_path), "approve", "--approval-id", "refund-7", "--decision", "maybe", "--as",
         "alice@bank.com", "--yes"],
    )
    assert result.exit_code == 1
    assert "approve or deny" in result.output


def test_review_approve_writes_a_claim_not_a_verdict(tmp_path, monkeypatch):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    _approver_env(tmp_path, monkeypatch)
    runner.invoke(
        review_app,
        [str(epi_path), "approve", "--approval-id", "refund-7", "--as", "alice@bank.com", "--yes"],
    )
    identity = read_review_records(epi_path)[0].reviewer_identity
    assert identity["verified"] is False
    assert identity["role"] == "Approver"


def test_bind_does_not_copy_an_approval_into_an_agent_signed_record(tmp_path, monkeypatch):
    """`epi review bind` re-signs with the agent key; it must not carry an approval."""
    epi_path, sealing_key = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)

    agent_dir = tmp_path / "agent_keys"
    monkeypatch.setenv("EPI_KEYS_DIR", str(agent_dir))
    _save_key(agent_dir, "default", sealing_key)

    result = runner.invoke(
        review_app,
        [str(epi_path), "bind", "--reviewer", "qa@example.com", "--key", "default"],
    )
    assert result.exit_code == 0, result.output
    assert "Nothing to bind" in result.output

    # The approval is untouched and the file is not poisoned into FAILED.
    state = verify_human_approvals(epi_path)
    assert state["status"] == "verified"
    assert _classifications(state) == ["human_signed"]


def test_plain_fault_review_never_reports_human_approval(tmp_path):
    epi_path, sealing_key = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    _pin(tmp_path, "sealer", sealing_key)
    record = ReviewRecord(
        reviewed_by="qa@example.com",
        reviews=[{"outcome": "dismissed", "notes": "fault review", "reviewer": "qa@example.com"}],
    )
    add_review_to_artifact(epi_path, record, private_key=sealing_key)
    assert verify_review_trust(epi_path)["human_approval"]["status"] == "none"


# ---------------------------------------------------------------------------
# Review round 2: roles, unknown ids, failed≠met, request-summary headline
# ---------------------------------------------------------------------------


def test_registry_approver_lookup_requires_the_role(tmp_path):
    registry = ApproverRegistry(tmp_path / "approvers")
    auditor = Ed25519PrivateKey.generate()
    registry.add("bob", _pub_hex(auditor), roles=["auditor"])
    assert registry.get_by_key(_pub_hex(auditor)) is not None  # display only
    assert registry.get_approver_by_key(_pub_hex(auditor)) is None
    assert registry.is_approver(_pub_hex(auditor)) is False

    alice = Ed25519PrivateKey.generate()
    registry.add("alice", _pub_hex(alice), roles=["auditor", "approver"])
    assert registry.is_approver(_pub_hex(alice)) is True


def test_a_key_pinned_without_the_approver_role_is_never_human_signed(tmp_path):
    """Repro: pin Bob with --role auditor, approve every request, expect FAIL."""
    epi_path, _ = _sealed_epi(
        tmp_path, requests=[("refund-7", "refund REF-7"), ("refund-8", "refund REF-8")]
    )
    bob = Ed25519PrivateKey.generate()
    ApproverRegistry(tmp_path / "trusted_approvers").add("bob", _pub_hex(bob), roles=["auditor"])
    for approval_id in ("refund-7", "refund-8"):
        add_review_to_artifact(
            epi_path,
            _approval_record(signing_key=bob, approval_id=approval_id, name="bob"),
            private_key=bob,
        )

    state = verify_human_approvals(epi_path)
    assert _classifications(state) == ["signed_unknown_key", "signed_unknown_key"]
    assert "not with the approver role" in state["approvals"][0]["reason"]
    assert state["requirement_met"] is False
    assert state["status"] == "incomplete"
    with pytest.raises(typer.Exit):
        verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path, require_human_approval=True)


def test_an_approval_for_a_request_not_in_the_run_is_not_verified(tmp_path):
    """Repro: Alice signs refund-999 on a run whose requests are 7 and 8."""
    epi_path, _ = _sealed_epi(
        tmp_path, requests=[("refund-7", "refund REF-7"), ("refund-8", "refund REF-8")]
    )
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, approval_id="refund-999"),
        private_key=approver,
    )

    state = verify_human_approvals(epi_path)
    assert state["status"] == "incomplete"  # never "verified"
    assert state["approvals"][0]["classification"] == "human_signed"
    assert state["approvals"][0]["approval_id_present"] is False
    assert [item["approval_id"] for item in state["approvals_not_in_run"]] == ["refund-999"]
    assert state["requirement_met"] is False
    assert any("not in this run" in warning for warning in state["warnings"])


def test_requirement_met_is_false_when_an_approval_record_is_invalid(tmp_path):
    """Repro: a satisfying approval, plus a record with an extra entry.

    The valid approval alone would meet the requirement, so before the fix the
    core function returned ``status="failed"`` together with
    ``requirement_met=True``.
    """
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(epi_path, _approval_record(signing_key=approver), private_key=approver)
    entry = make_approval_entry(
        approval_id="refund-7",
        decision="approve",
        action="refund REF-7",
        reason="ok",
        approver_name="alice@bank.com",
        key_fingerprint_hex=key_fingerprint(_pub_hex(approver), grouped=False),
    )
    record = ReviewRecord(
        reviewed_by="alice@bank.com",
        reviews=[entry, {"outcome": "dismissed", "reviewer": "alice@bank.com"}],
        reviewer_identity={"type": "email", "value": "alice@bank.com", "verified": False},
    )
    add_review_to_artifact(epi_path, record, private_key=approver)

    state = verify_human_approvals(epi_path)
    assert state["status"] == "failed"
    assert state["requirement_met"] is False


def test_headline_reports_incomplete_and_denied(tmp_path, capsys):
    epi_path, _ = _sealed_epi(
        tmp_path, requests=[("refund-7", "refund REF-7"), ("refund-8", "refund REF-8")]
    )
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, approval_id="refund-7"),
        private_key=approver,
    )
    verify_command(ctx=MagicMock(), verbose=True, epi_file=epi_path)
    assert (
        "Human approval: INCOMPLETE — 1 of 2 requests signed off; missing: refund-8"
        in _flat(capsys.readouterr().out)
    )

    denied_epi, _ = _sealed_epi(
        tmp_path, requests=[("refund-7", "refund REF-7")], name="denied.epi"
    )
    add_review_to_artifact(
        denied_epi, _approval_record(signing_key=approver, decision="deny"), private_key=approver
    )
    verify_command(ctx=MagicMock(), verbose=True, epi_file=denied_epi)
    assert (
        "Human approval: DENIED — refund-7 denied by alice@bank.com"
        in _flat(capsys.readouterr().out)
    )


def test_two_sealed_requests_sharing_an_approval_id_warn(tmp_path):
    epi_path, _ = _sealed_epi(
        tmp_path, requests=[("refund-7", "refund REF-7"), ("refund-7", "refund REF-7 again")]
    )
    state = verify_human_approvals(epi_path)
    assert any("used by 2 requests" in warning for warning in state["warnings"])


def test_signed_action_text_differing_from_the_sealed_request_warns(tmp_path):
    epi_path, _ = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver = Ed25519PrivateKey.generate()
    _pin(tmp_path, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(signing_key=approver, action="refund REF-7 (edited)"),
        private_key=approver,
    )
    state = verify_human_approvals(epi_path)
    assert state["status"] == "verified"
    assert state["requests"][0]["action"] == "refund REF-7"  # authority: the sealed step
    assert state["requests"][0]["approved_action"] == "refund REF-7 (edited)"
    assert state["requests"][0]["action_mismatch"] is True
    assert any(
        "approval text differs from the sealed request" in warning
        for warning in state["warnings"]
    )


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _ledger_member(epi_path: Path) -> str:
    names = sorted(
        name for name in EPIContainer.list_members(epi_path)
        if name.startswith("reviews/") and name.endswith(".json")
    )
    assert names
    return names[-1]


def _replace_members(epi_path: Path, replacements: dict[str, str | bytes]) -> None:
    container_format = EPIContainer.detect_container_format(epi_path)
    temp_dir = EPIContainer._make_temp_dir("test_approvers_")
    payload_path = temp_dir / "payload.zip"
    next_payload = temp_dir / "next.zip"
    try:
        EPIContainer.extract_inner_payload(epi_path, payload_path)
        with zipfile.ZipFile(payload_path, "r") as src, zipfile.ZipFile(next_payload, "w") as dst:
            for item in src.infolist():
                if item.filename in replacements:
                    continue
                dst.writestr(item, src.read(item.filename))
            for name, value in replacements.items():
                data = value.encode("utf-8") if isinstance(value, str) else value
                dst.writestr(name, data)
        EPIContainer.write_from_payload(next_payload, epi_path, container_format=container_format)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _copy_review_members(source: Path, dest: Path) -> None:
    replacements: dict[str, bytes] = {}
    for name in EPIContainer.list_members(source):
        if name in ("review.json", "review_index.json") or name.startswith("reviews/"):
            replacements[name] = EPIContainer.read_member_bytes(source, name)
    _replace_members(dest, replacements)


def _append_step(epi_path: Path, step: dict) -> None:
    raw = EPIContainer.read_member_text(epi_path, "steps.jsonl")
    _replace_members(epi_path, {"steps.jsonl": raw + json.dumps(step) + "\n"})


# ---------------------------------------------------------------------------
# Strict completeness must accept a bound human signed approval as the response
# ---------------------------------------------------------------------------


def _pin_sealer(tmp_path: Path, monkeypatch, sealing_key) -> None:
    """Pin the vendor's sealing key out of band, the way the bank does.

    Without this, strict policy FAILs on identity and the completeness check is
    never the reason the run fails.
    """
    trusted = tmp_path / "trusted_keys"
    trusted.mkdir(exist_ok=True)
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(trusted))
    (trusted / "vendor.pub").write_text(_pub_hex(sealing_key), encoding="utf-8")


def _verify_strict(epi_path: Path, *, allow_warn: bool = False) -> None:
    """`epi verify --policy strict --require-human-approval` (raises on FAIL).

    Strict now exits 2 on WARN (4.12.1). Tests that examine a legitimately
    name-based/undeclared artifact pass allow_warn=True; a FAIL (1) always
    propagates.
    """
    try:
        verify_command(
            ctx=MagicMock(), verbose=True,
            epi_file=epi_path,
            strict=True,
            require_human_approval=True,
        )
    except typer.Exit as exc:
        if allow_warn and exc.exit_code == 2:
            return
        raise


def _approve(epi_path: Path, *, approval_id, action, case_level=False):
    approver = Ed25519PrivateKey.generate()
    _pin(epi_path.parent, "alice@bank.com", approver)
    add_review_to_artifact(
        epi_path,
        _approval_record(
            signing_key=approver,
            approval_id=approval_id,
            action=action,
            case_level=case_level,
        ),
        private_key=approver,
    )


def test_bound_human_approval_answers_the_request_in_strict_completeness(
    tmp_path, capsys, monkeypatch
):
    """The honest flow: the agent asks, the person signs after sealing, and no
    `agent.approval.response` is self-reported by the agent.

    Before this fix the bank's documented command FAILed on exactly this run
    ("is missing a response"), so the pilot could only pass by having the agent
    write the very self-reported response step 3a exists to replace.
    """
    epi_path, sealing = _sealed_epi(
        tmp_path, requests=[("claim-4417-pay", "pay claim 4417")], chained=True
    )
    _pin_sealer(tmp_path, monkeypatch, sealing)
    _approve(epi_path, approval_id="claim-4417-pay", action="pay claim 4417")

    # The hand-built artifact is name-based and declares no capture scope, so
    # strict exits 2 (WARN). This test is about the approval being answered,
    # not about the honest WARN that replaces the old false PASS.
    _verify_strict(epi_path, allow_warn=True)

    text = _flat(capsys.readouterr().out)
    assert "missing a response" not in text
    assert "VERIFIED" in text


def test_unanswered_request_is_awaiting_not_lost(tmp_path, capsys, monkeypatch):
    """No signed approval yet: strict reports "awaiting human approval" (WARN).

    It must not say the evidence is lost ("missing a response"): the agent is
    documented never to answer its own request, and the person signs after
    sealing.
    """
    epi_path, sealing = _sealed_epi(
        tmp_path, requests=[("claim-4417-pay", "pay claim 4417")], chained=True
    )
    _pin_sealer(tmp_path, monkeypatch, sealing)

    with pytest.raises(typer.Exit) as exc:
        _verify_strict(epi_path)
    # --require-human-approval is still a hard FAIL (no signed approval yet);
    # the forensic wording is what must change from "lost" to "awaiting".
    assert exc.value.exit_code == 1
    text = _flat(capsys.readouterr().out)
    assert "awaiting human approval" in text
    assert "missing a response" not in text


def test_approval_for_one_request_does_not_answer_another(tmp_path, capsys, monkeypatch):
    """`approval_id` is the binding, not the action or a wildcard."""
    epi_path, sealing = _sealed_epi(
        tmp_path,
        requests=[
            ("claim-4417-pay", "pay claim 4417"),
            ("claim-4418-pay", "pay claim 4418"),
        ],
        chained=True,
    )
    _pin_sealer(tmp_path, monkeypatch, sealing)
    _approve(epi_path, approval_id="claim-4417-pay", action="pay claim 4417")

    with pytest.raises(typer.Exit):
        _verify_strict(epi_path)

    text = _flat(capsys.readouterr().out)
    assert "for 'pay claim 4418'" in text
    assert "for 'pay claim 4417'" not in text


def test_approve_screen_shows_the_real_sealer_fingerprint(tmp_path):
    """The approver checks this against the number the vendor read aloud.

    It used to print the first 16 characters of the *raw* key, which never
    matches the fingerprint `epi keys list` and `epi verify` print — so an
    honest approver saw a mismatch every time.
    """
    epi_path, sealing = _sealed_epi(tmp_path, requests=[("refund-7", "refund REF-7")])
    approver_dir = tmp_path / "approver_keys"
    _save_key(approver_dir, "alice@bank.com", Ed25519PrivateKey.generate())

    result = runner.invoke(
        review_app,
        [
            str(epi_path),
            "approve",
            "--approval-id",
            "refund-7",
            "--decision",
            "approve",
            "--as",
            "alice@bank.com",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.output

    sealing_hex = _pub_hex(sealing)
    text = _flat(result.output)
    assert key_fingerprint(sealing_hex) in text
    raw_prefix = " ".join(sealing_hex[i : i + 4] for i in range(0, 16, 4))
    assert raw_prefix not in text


def test_case_level_approval_answers_every_request(tmp_path, capsys, monkeypatch):
    """`--require-human-approval` already treats a case-level approval as
    satisfying every request; strict completeness must not contradict it."""
    epi_path, sealing = _sealed_epi(
        tmp_path, requests=[("claim-4417-pay", "pay claim 4417")], chained=True
    )
    _pin_sealer(tmp_path, monkeypatch, sealing)
    _approve(epi_path, approval_id=None, action="pay claim 4417", case_level=True)

    # Name-based/undeclared under strict is an honest WARN (exit 2), not PASS.
    _verify_strict(epi_path, allow_warn=True)

    assert "missing a response" not in _flat(capsys.readouterr().out)
