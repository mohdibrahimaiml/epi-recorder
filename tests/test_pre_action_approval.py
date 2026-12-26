"""What ``epi verify`` says about an approval given before the action.

Asking and signing is EPI Approvals, and its tests are in that package. These
write the same steps by hand and check what a reader of the file is told.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core import pre_action as pa
from epi_core.approvers import ApproverRegistry
from epi_core.container import EPIContainer
from epi_core.serialize import get_canonical_hash
from epi_core.webhook import build_witness_payload, witness_content_digest
from tests.helpers.approval_writer import build_request, public_hex, seal, sign_with_key_file, steps

REFUND = {"amount": 5000, "customer": "CUST-1"}
IN_ORDER = (pa.WITNESS_REQUEST, pa.WITNESS_RESPONSE, pa.WITNESS_EXECUTED)


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """The company pinned Alice. Her key is not the key that seals the file."""
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_TRUSTED_APPROVERS_DIR", str(tmp_path / "approvers"))
    alice, sealer = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    ApproverRegistry(tmp_path / "approvers").add("alice", public_hex(alice))
    request = build_request(tool="refund", arguments=REFUND)
    return SimpleNamespace(path=tmp_path, alice=alice, sealer=sealer, request=request)


def _log(desk, file: Path, order, *, stamped: bool = True) -> Path:
    """The customer's own log: what it received, in this order, on its own clock."""
    manifest = EPIContainer.read_manifest(file)
    sealed = build_witness_payload(
        workflow_id=str(manifest.workflow_id),
        manifest_hash=get_canonical_hash(manifest, exclude_fields=["signature"]),
        file_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
        content_digest=witness_content_digest(manifest),
        public_key=manifest.public_key,
        key_fingerprint=None,
        steps=len(EPIContainer.read_steps(file)),
        sealed_at="2027-03-01T10:00:09+00:00",
        seal_timestamp={"status": "none", "gen_time": None},
    )
    reports = [{"type": kind, "request_id": desk.request["request_id"]} for kind in order] + [sealed]
    if stamped:
        reports = [report | {"received_at": f"2027-03-01T10:00:0{n}+00:00"} for n, report in enumerate(reports)]
    path = desk.path / "received.jsonl"
    path.write_text("\n".join(json.dumps(report) for report in reports) + "\n", encoding="utf-8")
    return path


def _verify(desk, record: list[dict], order=(), **options) -> tuple[dict, int]:
    file = seal(desk.path / "run.epi", record, key=desk.sealer)
    asked = ["verify", str(file), "--json", "--require-pre-action-approval"]
    if order:
        asked += ["--witness-log", str(_log(desk, file, order, **options))]
    result = CliRunner().invoke(app, asked)
    return json.loads(result.stdout), result.exit_code


def _approved(desk) -> list[dict]:
    return steps(desk.request, sign_with_key_file(desk.request, desk.alice), ran=True)


def test_the_customers_own_clock_proves_the_order(desk) -> None:
    report, code = _verify(desk, _approved(desk), IN_ORDER)
    item = report["pre_action_approval"]["requests"][0]
    assert (item["status"], item["approver"], code) == (pa.APPROVED, "alice", 0), report["decision"]
    assert item["independent"] is True and item["basis"] == "witness received_at (independent)"


@pytest.mark.parametrize(
    "order", [(pa.WITNESS_REQUEST, pa.WITNESS_EXECUTED, pa.WITNESS_RESPONSE), (pa.WITNESS_REQUEST, pa.WITNESS_EXECUTED)]
)
def test_an_approval_after_the_action_is_caught_by_that_clock(desk, order) -> None:
    report, code = _verify(desk, _approved(desk), order)
    assert report["pre_action_approval"]["requests"][0]["status"] == pa.ACTION_BEFORE_APPROVAL
    assert code == 1


def test_a_log_without_the_customers_clock_is_not_independent(desk) -> None:
    """A copy exported by the vendor has no receive times, so it proves no order."""
    report, code = _verify(desk, _approved(desk), IN_ORDER, stamped=False)
    item = report["pre_action_approval"]["requests"][0]
    assert item["independent"] is False and "not independent" in item["basis"]
    assert any("no received_at" in finding for finding in item["findings"])
    assert code == 1


def test_a_key_that_the_agent_could_read_is_shown(desk) -> None:
    record = _approved(desk)
    record[1]["content"]["approver_key_colocated"] = True
    report, code = _verify(desk, record, IN_ORDER)
    item = report["pre_action_approval"]["requests"][0]
    assert item["status"] == pa.APPROVED and item["approver_key_colocated"] is True
    assert code == 1
    shown = CliRunner().invoke(app, ["verify", str(desk.path / "run.epi"), "-v"]).output
    assert "approver key on agent host" in shown


def _changed_after(desk) -> list[dict]:
    """Alice said yes to 5,000. The agent then tried 7,200, and the gate stopped it."""
    answer = sign_with_key_file(desk.request, desk.alice)
    tried = {
        "request_id": desk.request["request_id"],
        "expected_args_digest": desk.request["args_digest"],
        "actual_args_digest": pa.args_digest("refund", REFUND | {"amount": 7200}),
    }
    return steps(desk.request, answer) + [{"kind": pa.STEP_ARGS_MISMATCH, "content": tried}]


def test_a_stopped_action_is_no_fault(desk) -> None:
    report, code = _verify(desk, _changed_after(desk))
    item = report["pre_action_approval"]["requests"][0]
    assert item["status"] == pa.BLOCKED and any("arguments changed" in finding for finding in item["findings"])
    assert report["pre_action_approval"]["status"] == "ok" and code == 0, report["decision"]


def test_a_stopped_action_that_the_customer_saw_running_is_a_fault(desk) -> None:
    ran = [{"type": pa.WITNESS_EXECUTED, "request_id": "r1", "received_at": "2027-03-01T10:00:00+00:00"}]
    registry = ApproverRegistry()
    assert pa.analyze(_changed_after(desk), [], registry=registry)["requests"][0]["status"] == pa.BLOCKED
    seen = pa.analyze(_changed_after(desk), ran, registry=registry)
    assert seen["status"] == "problems" and seen["requests"][0]["status"] == pa.ACTION_WITHOUT_APPROVAL


def test_auto_approve_is_never_a_person(desk) -> None:
    record = steps(desk.request, sign_with_key_file(desk.request, None, name="auto (not a person)"), ran=True)
    assert pa.analyze(record, registry=ApproverRegistry())["requests"][0]["status"] == pa.AUTO_APPROVED


def test_a_run_that_never_asked_makes_no_claim() -> None:
    result = pa.analyze([{"index": 0, "kind": "tool.call", "content": {"tool": "refund"}}])
    assert (result["status"], result["requests"]) == (pa.NOT_USED, [])


def test_the_witness_audit_reports_an_approval_used_twice() -> None:
    from epi_core.seal_ledger import analyze

    entry = {
        "schema": "epi-witness/v1",
        "type": pa.WITNESS_EXECUTED,
        "request_id": "aprq_1",
        "request_digest": "a",
        "args_digest": "b",
        "response_signature_hash": "c",
        "executed_at": "2026-11-08T10:00:00+00:00",
        "received_at": "2026-11-08T10:00:01+00:00",
    }
    again = {**entry, "executed_at": "2026-11-08T10:00:02+00:00", "received_at": "2026-11-08T10:00:03+00:00"}
    result = analyze([entry, again])
    assert result["problems"]["approval_reuse"] == 1
    assert result["ok"] is False
    # Sent again word for word, because the network dropped the first answer: one run, not two.
    assert analyze([entry, {**entry, "received_at": "2026-11-08T10:05:00+00:00"}])["problems"]["approval_reuse"] == 0


def test_a_signed_witness_document_uses_its_own_time_not_the_vendors(tmp_path: Path) -> None:
    from epi_cli.witness import _load_witness_entries

    payload = {
        "schema": "epi-witness/v1",
        "type": pa.WITNESS_EXECUTED,
        "request_id": "r1",
        "received_at": "2020-01-01T00:00:00+00:00",  # forged by the vendor
    }
    receipt = {"received_at": "2026-12-03T10:00:00+00:00"}
    path = tmp_path / "witness.json"
    path.write_text(json.dumps({"lines": [{"payload_raw": json.dumps(payload), "receipt": receipt}]}), encoding="utf-8")
    entries, error = _load_witness_entries(path, include_heartbeats=True)
    assert error is None
    assert entries[0]["received_at"] == receipt["received_at"]
