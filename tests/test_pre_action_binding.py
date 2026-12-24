"""An approval counts only for the person who signed it and the action they saw."""

from __future__ import annotations

import copy

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from epi_core import pre_action as pa
from epi_core.approvers import ApproverRegistry


@pytest.fixture
def world(tmp_path):
    alice = Ed25519PrivateKey.generate()
    public = alice.public_key().public_bytes_raw().hex()
    registry = ApproverRegistry(tmp_path / "approvers")
    registry.add("alice", public)
    request = pa.build_request(
        tool="pay",
        arguments={"amount": 50, "to": "Bob"},
        workflow_id="refund",
        request_id="r1",
        nonce="n1",
        timeout_seconds=300,
    )
    return alice, public, registry, request


def _answer(request, key, public, decision="approve"):
    return pa.sign_response(
        request,
        decision=decision,
        approver="alice",
        key_fingerprint="",
        public_key=public,
        private_key=key,
    )


def _steps(request, response=None, *, ran=None, blocked=None):
    steps = [{"kind": "approval.request", "content": request}]
    if response is not None:
        steps.append({"kind": "approval.response", "content": {"request_id": "r1", "response": response}})
    if ran is not None:
        digest = pa.args_digest("pay", {"amount": ran, "to": "Bob"})
        steps.append({"kind": "approval.executed", "content": {"request_id": "r1", "args_digest": digest}})
    if blocked is not None:
        steps.append({"kind": "approval.blocked", "content": {"request_id": "r1", "reason": blocked}})
    return steps


def _status(steps, registry, **kwargs):
    result = pa.analyze(steps, registry=registry, **kwargs)
    return result["status"], result["requests"][0]["status"]


def test_an_honest_approval_still_passes(world):
    alice, public, registry, request = world
    answer = _answer(request, alice, public)
    assert pa.verify_response(request, answer, registry=registry) == (True, "ok")
    assert _status(_steps(request, answer, ran=50), registry) == ("ok", pa.APPROVED)


def test_signing_with_another_key_and_naming_alice_is_refused(world):
    _alice, public, registry, request = world
    other = Ed25519PrivateKey.generate()
    forged = _answer(request, other, public)
    other_public = other.public_key().public_bytes_raw().hex()
    forged["signature"] = f"ed25519:{other_public}:" + other.sign(
        bytes.fromhex(pa.response_digest(forged))
    ).hex()
    ok, why = pa.verify_response(request, forged, registry=registry)
    assert not ok
    assert "different key" in why
    status, item = _status(_steps(request, forged, ran=50), registry)
    assert status == "problems"
    assert item != pa.APPROVED


@pytest.mark.parametrize("keep_old_digest", [True, False])
def test_an_approval_cannot_be_moved_to_a_bigger_amount(world, keep_old_digest):
    alice, public, registry, request = world
    answer = _answer(request, alice, public)
    swapped = copy.deepcopy(request)
    swapped["args_display"] = {"amount": 5000, "to": "Bob"}
    swapped["args_digest"] = pa.args_digest("pay", {"amount": 5000, "to": "Bob"})
    if not keep_old_digest:
        swapped["request_digest"] = pa.request_digest(swapped)
    status, item = _status(_steps(swapped, answer, ran=5000), registry)
    assert status == "problems"
    assert item == pa.REQUEST_ALTERED


def test_showing_one_amount_and_binding_another_is_refused(world):
    alice, public, registry, request = world
    request = copy.deepcopy(request)
    request["args_digest"] = pa.args_digest("pay", {"amount": 5000, "to": "Bob"})
    request["request_digest"] = pa.request_digest(request)
    answer = _answer(request, alice, public)
    ok, why = pa.verify_response(request, answer, registry=registry)
    assert not ok
    assert "displayed arguments do not match" in why
    assert _status(_steps(request, answer, ran=5000), registry) == ("problems", pa.REQUEST_ALTERED)


def test_a_no_that_was_respected_is_not_a_fault(world):
    alice, public, registry, request = world
    no = _answer(request, alice, public, "deny")
    steps = _steps(request, no, blocked="approver decision was 'deny'")
    assert _status(steps, registry) == ("ok", pa.BLOCKED)
    assert _status(steps, registry, witness_entries=[]) == ("ok", pa.BLOCKED)


def test_a_no_that_was_ignored_is_a_fault(world):
    alice, public, registry, request = world
    no = _answer(request, alice, public, "deny")
    assert _status(_steps(request, no, ran=50), registry) == ("problems", pa.DENIED_BUT_EXECUTED)
    call = {"kind": "tool.call", "content": {"approval_request_id": "r1", "tool": "pay"}}
    assert _status([*_steps(request, no), call], registry) == ("problems", pa.DENIED_BUT_EXECUTED)


def test_nobody_answered_and_nothing_ran_is_not_a_fault(world):
    _alice, _public, registry, request = world
    steps = _steps(request, blocked="expired before a response arrived")
    assert _status(steps, registry) == ("ok", pa.BLOCKED)


def test_nobody_answered_and_it_ran_is_a_fault(world):
    _alice, _public, registry, request = world
    steps = _steps(request, ran=50, blocked="expired before a response arrived")
    assert _status(steps, registry) == ("problems", pa.ACTION_WITHOUT_APPROVAL)


def test_hidden_values_are_still_reported_as_hidden(world):
    alice, public, registry, _request = world
    request = pa.build_request(
        tool="pay",
        arguments={"amount": 50, "api_key": "sk-ant-REDACTED"},
        workflow_id="refund",
        request_id="r1",
        nonce="n1",
        timeout_seconds=300,
    )
    assert request["redacted_fields"], "the fixture must contain a hidden field"
    answer = _answer(request, alice, public)
    assert pa.verify_response(request, answer, registry=registry) == (True, "ok")


def test_the_pinned_name_is_shown_not_the_typed_one(world):
    _alice, _public, registry, request = world
    junior = Ed25519PrivateKey.generate()
    junior_public = junior.public_key().public_bytes_raw().hex()
    registry.add("bob", junior_public)
    answer = _answer(request, junior, junior_public)  # bob signs, and types "alice"
    result = pa.analyze(_steps(request, answer, ran=50), registry=registry)
    item = result["requests"][0]
    assert item["approver"] == "bob"
    assert any("signed as 'alice'" in line and "pinned as 'bob'" in line for line in item["findings"])


@pytest.mark.parametrize("original_first", [True, False])
def test_two_requests_cannot_share_one_approval(world, original_first):
    alice, public, registry, request = world
    answer = _answer(request, alice, public)
    bigger = copy.deepcopy(request)
    bigger["args_display"] = {"amount": 5000, "to": "Bob"}
    bigger["args_digest"] = pa.args_digest("pay", {"amount": 5000, "to": "Bob"})
    bigger["request_digest"] = pa.request_digest(bigger)
    pair = [request, bigger] if original_first else [bigger, request]
    steps = [{"kind": "approval.request", "content": item} for item in pair]
    steps += _steps(request, answer, ran=50)[1:]
    status, item = _status(steps, registry)
    assert status == "problems"
    assert item != pa.APPROVED


@pytest.mark.parametrize("value", [2**60, float("nan"), "\ud800"], ids=["huge number", "not a number", "broken text"])
def test_a_value_that_breaks_the_check_cannot_hide_a_missing_approval(world, value):
    """It used to stop the check, and the file then looked like one without approvals."""
    _alice, _public, registry, request = world
    broken = copy.deepcopy(request)
    broken["args_display"]["amount"] = value
    assert pa.verify_response(broken, {"decision": "approve"}, registry=registry)[0] is False
    assert _status(_steps(broken, ran=50), registry) == ("problems", pa.REQUEST_ALTERED)


def test_a_missing_request_is_reported(world):
    alice, public, registry, request = world
    record = _steps(request, _answer(request, alice, public), ran=50)
    unnamed = copy.deepcopy(record)
    unnamed[0]["content"]["request_id"] = ""
    for steps in (record[1:], record[2:], unnamed):
        result = pa.analyze(steps, registry=registry)
        assert result["requests"][0]["status"] == pa.REQUEST_ALTERED


def test_an_action_must_say_which_values_it_ran_with(world):
    alice, public, registry, request = world
    steps = _steps(request, _answer(request, alice, public), ran=50)
    del steps[-1]["content"]["args_digest"]
    result = pa.analyze(steps, registry=registry)["requests"][0]
    assert result["status"] == pa.ACTION_WITHOUT_APPROVAL
    assert "does not say which values" in result["findings"][0]


def test_a_no_cannot_be_borrowed_from_another_request(world):
    alice, public, registry, request = world
    other = pa.build_request(
        tool="pay", arguments={"amount": 1}, workflow_id="refund", request_id="r1", nonce="n2", timeout_seconds=300
    )
    honest = pa.analyze(_steps(request, _answer(request, alice, public, "deny"), blocked="no"), registry=registry)
    borrowed = pa.analyze(_steps(request, _answer(other, alice, public, "deny"), blocked="no"), registry=registry)
    assert honest["requests"][0]["findings"] == ["alice said no; nothing ran"]
    assert "the no itself is not proven" in " ".join(borrowed["requests"][0]["findings"])


@pytest.mark.parametrize("flag", [[], ["--require-pre-action-approval"]], ids=["default", "required"])
def test_a_check_that_cannot_finish_is_shown_and_fails_when_required(tmp_path, monkeypatch, flag):
    from typer.testing import CliRunner

    from epi_cli.main import app
    from tests.helpers.artifacts import make_decision_epi

    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    path, _key = make_decision_epi(tmp_path)

    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(pa, "analyze", broken)
    result = CliRunner().invoke(app, ["verify", str(path), "-v", *flag])
    assert "APPROVAL CANNOT BE CHECKED" in result.output
    assert (result.exit_code != 0) is bool(flag)
