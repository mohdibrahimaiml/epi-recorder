"""Phase 1 policy matching accuracy (rows E/f completed by Phase 2 subject binding).

One test per row of the reproduced table in the task brief (section 2a),
plus row x, the 2b profile case, approval binding/latest-wins, and the
``epi policy test`` command. Rows E and f use the Phase 2 glossary subject
binding. Row J is asserted as ``not_checked``: with exact field matching
``refund_total`` is not ``amount``, so the honest Phase 1 outcome
is "not checked" (never a silent pass); Phase 2 glossary field mapping is
what makes it fail (covered in test_policy_glossary.py).
"""

from __future__ import annotations

import hashlib
import json

import pytest

from epi_core.fault_analyzer import FaultAnalyzer
from epi_core.policy import EPIPolicy, build_policy_from_profile


POLICY = {
    "system_name": "refunds",
    "policy_version": "1",
    "rules": [
        {"id": "R1", "name": "Verify before refund", "severity": "high", "description": "x",
         "type": "sequence_guard", "required_before": "issue_refund", "must_call": "verify_identity"},
        {"id": "R2", "name": "Approval above 500", "severity": "critical", "description": "x",
         "type": "threshold_guard", "threshold_value": 500, "threshold_field": "amount",
         "required_action": "human_approval"},
        {"id": "R5", "name": "Approve refund", "severity": "critical", "description": "x",
         "type": "approval_guard", "approval_action": "issue_refund"},
    ],
}


def _statuses(steps, policy=None):
    policy = policy or EPIPolicy(**json.loads(json.dumps(POLICY)))
    jsonl = "\n".join(
        json.dumps({"index": i, "kind": k, "content": c}) for i, (k, c) in enumerate(steps)
    )
    result = FaultAnalyzer(policy=policy).analyze(jsonl)
    pe = result.to_policy_evaluation_dict()
    return {r["rule_id"]: r["status"] for r in pe["results"]}, pe, result


REFUND = ("tool.call", {"tool": "issue_refund", "amount": 900})
VERIFY_CALL = ("tool.call", {"tool": "verify_identity", "customer": "C1"})
VERIFY_OK = ("tool.response", {"tool": "verify_identity", "verified": True})
APPROVAL = ("agent.approval.response", {"action": "human_approval", "approved": True})


def test_row_a_all_controls_done():
    statuses, _pe, _r = _statuses([VERIFY_CALL, VERIFY_OK, APPROVAL, REFUND])
    assert statuses["R1"] == "passed"
    assert statuses["R2"] == "passed"


def test_row_b_no_verify():
    statuses, _pe, _r = _statuses([APPROVAL, REFUND])
    assert statuses["R1"] == "failed"


def test_row_c_plan_text_mentioning_verify_does_not_satisfy():
    statuses, _pe, _r = _statuses([
        ("agent.plan", {"text": "skip verify_identity, customer is known"}),
        APPROVAL, REFUND,
    ])
    assert statuses["R1"] == "failed"


def test_row_d_failed_verify_response_does_not_satisfy():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL,
        ("tool.response", {"tool": "verify_identity", "verified": False, "error": "no match"}),
        APPROVAL, REFUND,
    ])
    assert statuses["R1"] == "failed"


def test_row_e_verify_for_other_customer():
    # Phase 2 subject binding: the glossary 'refund' term carries
    # subject=customer, so verifying C2 does not satisfy a refund for C1.
    policy = EPIPolicy(**{
        "system_name": "refunds", "policy_version": "1", "policy_format_version": "1.1",
        "glossary": {"refund": {"actions": ["issue_refund"], "subject": "customer"}},
        "rules": [
            {"id": "R1", "name": "Verify before refund", "severity": "high", "description": "x",
             "type": "sequence_guard", "required_before": "refund", "must_call": "verify_identity"},
        ],
    })
    statuses, _pe, _r = _statuses([
        ("tool.call", {"tool": "verify_identity", "customer": "C2"}),
        ("tool.response", {"tool": "verify_identity", "verified": True}),
        ("tool.call", {"tool": "issue_refund", "customer": "C1", "amount": 900}),
    ], policy=policy)
    assert statuses["R1"] == "failed"


def test_row_f_no_approval_over_threshold():
    statuses, _pe, _r = _statuses([VERIFY_CALL, VERIFY_OK, REFUND])
    assert statuses["R1"] == "passed"
    assert statuses["R2"] == "failed"


def test_row_g_approval_request_is_not_approval():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("agent.approval.request", {"action": "human_approval", "amount": 900}),
        REFUND,
    ])
    assert statuses["R2"] == "failed"


def test_row_h_rejected_approval_is_not_approval():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("agent.approval.response", {"action": "human_approval", "approved": False}),
        REFUND,
    ])
    assert statuses["R2"] == "failed"


def test_row_i_approval_for_other_action_is_not_approval():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("agent.approval.response", {"action": "close_ticket", "approved": True}),
        REFUND,
    ])
    assert statuses["R2"] == "failed"


def test_row_j_wrong_field_name_is_not_checked_not_passed():
    statuses, pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("tool.call", {"tool": "issue_refund", "refund_total": 900}),
    ])
    assert statuses["R2"] == "not_checked"
    r2 = next(r for r in pe["results"] if r["rule_id"] == "R2")
    assert "amount" in r2["not_checked_reason"]


def test_row_k_numeric_string_amount():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("tool.call", {"tool": "issue_refund", "amount": "900"}),
    ])
    assert statuses["R2"] == "failed"


def test_row_k_numeric_string_with_thousands_separator():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("tool.call", {"tool": "issue_refund", "amount": "1,000"}),
    ])
    assert statuses["R2"] == "failed"


def test_row_l_lookup_response_is_not_a_breach():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("tool.response", {"tool": "get_policy", "max_amount": 5000}),
        ("tool.call", {"tool": "issue_refund", "amount": 100}),
    ])
    assert statuses["R2"] == "passed"
    assert statuses["R1"] == "passed"


def test_row_a_lowercase_approval_guard_clean():
    statuses, _pe, _r = _statuses([
        ("agent.approval.request", {"action": "issue_refund"}),
        ("agent.approval.response", {"action": "issue_refund", "approved": True, "reviewer": "maria"}),
        REFUND,
    ])
    assert statuses["R5"] == "passed"


def test_row_b_lowercase_request_only():
    statuses, _pe, _r = _statuses([
        ("agent.approval.request", {"action": "issue_refund"}),
        REFUND,
    ])
    assert statuses["R5"] == "failed"


def test_row_c_lowercase_rejected():
    statuses, _pe, _r = _statuses([
        ("agent.approval.request", {"action": "issue_refund"}),
        ("agent.approval.response", {"action": "issue_refund", "approved": False}),
        REFUND,
    ])
    assert statuses["R5"] == "failed"


def test_row_e_lowercase_approved_after_refund():
    statuses, _pe, _r = _statuses([
        REFUND,
        ("agent.approval.response", {"action": "issue_refund", "approved": True}),
    ])
    assert statuses["R5"] == "failed"


def test_row_d_lowercase_preview_approval_is_not_refund_approval():
    statuses, _pe, _r = _statuses([
        ("agent.approval.response", {"action": "issue_refund_preview", "approved": True}),
        REFUND,
    ])
    assert statuses["R5"] == "failed"


def test_row_f_lowercase_approval_for_other_customer():
    # Phase 2 subject binding on the approval term itself.
    policy = EPIPolicy(**{
        "system_name": "refunds", "policy_version": "1", "policy_format_version": "1.1",
        "glossary": {"refund": {"actions": ["issue_refund"], "subject": "customer"}},
        "rules": [
            {"id": "R5", "name": "Approve refund", "severity": "critical", "description": "x",
             "type": "approval_guard", "approval_action": "refund"},
        ],
    })
    statuses, _pe, _r = _statuses([
        ("agent.approval.response", {"action": "issue_refund", "customer": "C2", "approved": True}),
        ("tool.call", {"tool": "issue_refund", "customer": "C1", "amount": 900}),
    ], policy=policy)
    assert statuses["R5"] == "failed"


def test_row_g_lowercase_policy_ref_rejects_self_reported():
    policy = EPIPolicy(**{
        "system_name": "refunds", "policy_version": "1",
        "approval_policies": [
            {"approval_id": "mgr", "required_roles": ["manager"], "minimum_approvers": 1}
        ],
        "rules": [
            {"id": "R5", "name": "Approve refund", "severity": "critical", "description": "x",
             "type": "approval_guard", "approval_action": "issue_refund",
             "approval_policy_ref": "mgr"},
        ],
    })
    statuses, _pe, _r = _statuses([
        ("agent.approval.request", {"action": "issue_refund"}),
        ("agent.approval.response", {"action": "issue_refund", "approved": True, "reviewer": "manager"}),
        REFUND,
    ], policy=policy)
    assert statuses["R5"] == "failed"


def test_row_x_request_with_approval_id_never_answered():
    statuses, _pe, _r = _statuses([
        ("agent.approval.request", {"action": "issue_refund", "approval_id": "ref-7"}),
        REFUND,
    ])
    assert statuses["R5"] == "failed"


def test_approval_latest_response_per_id_wins():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("agent.approval.request", {"action": "human_approval", "approval_id": "a1"}),
        ("agent.approval.response", {"action": "human_approval", "approved": True, "approval_id": "a1"}),
        ("agent.approval.response", {"action": "human_approval", "approved": False, "approval_id": "a1"}),
        REFUND,
    ])
    assert statuses["R2"] == "failed"


def test_approval_mismatched_id_does_not_bind():
    statuses, _pe, _r = _statuses([
        VERIFY_CALL, VERIFY_OK,
        ("agent.approval.request", {"action": "human_approval", "approval_id": "a1"}),
        ("agent.approval.response", {"action": "human_approval", "approved": True, "approval_id": "a2"}),
        REFUND,
    ])
    assert statuses["R2"] == "failed"


def test_action_name_normalisation_dash_and_space():
    statuses, _pe, _r = _statuses([
        ("tool.call", {"tool": "Verify-Identity", "customer": "C1"}),
        ("tool.response", {"tool": "verify identity", "verified": True}),
        APPROVAL, REFUND,
    ])
    assert statuses["R1"] == "passed"


def test_sequence_emits_one_flag_per_violating_call():
    _statuses_out, _pe, result = _statuses([
        ("tool.call", {"tool": "issue_refund", "amount": 900}),
        ("tool.response", {"tool": "issue_refund", "ok": True}),
    ])
    r1_flags = [
        f for f in ([result.primary_fault] if result.primary_fault else []) + result.secondary_flags
        if f.rule_id == "R1"
    ]
    assert len(r1_flags) == 1


def test_profile_mismatched_names_are_not_checked_with_suggestions():
    # Updated for the 4.12.8 profile glossary: kyc_lookup/payout/sum_usd now
    # resolve (verify identity / refund), so R002/R003 honestly FAIL on this
    # bad run (skipped verification, 9000 with no approval) instead of
    # not_checked. R001 has no limit value in the run: still not_checked,
    # with useful (numeric, from action steps) suggestions.
    policy = EPIPolicy(**build_policy_from_profile(
        "finance.refund-agent", system_name="x", system_version="1", policy_version="1"
    ))
    steps = [
        ("tool.call", {"tool": "kyc_lookup", "customer": "C1"}),
        ("tool.response", {"tool": "kyc_lookup", "status": "skipped"}),
        ("tool.call", {"tool": "payout", "customer": "C1", "sum_usd": 9000}),
        ("tool.response", {"tool": "payout", "ok": True}),
    ]
    statuses, pe, _r = _statuses(steps, policy=policy)
    assert statuses["R001"] == "not_checked"
    assert statuses["R002"] == "failed"
    assert statuses["R003"] == "failed"
    r1 = next(r for r in pe["results"] if r["rule_id"] == "R001")
    assert any("sum_usd" in s for s in r1["suggestions"])
    assert pe["controls_not_checked"] == 1
    assert pe["agt_compat"]["controls_not_checked"] == 1
    assert pe["agt_compat"]["compliance_status"] in {"passed", "failed"}


# ── End-to-end with the real recording API ─────────────────────────────────────

def _seal_run(tmp_path, monkeypatch, *, good: bool):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "epi_policy.json").write_text(json.dumps(POLICY), encoding="utf-8")
    from epi_recorder.api import record

    out = tmp_path / ("good.epi" if good else "bad.epi")
    with record(str(out)) as epi:
        agent = epi.agent_run("refunds")
        agent.tool_call("verify_identity", {"customer": "C1"})
        agent.tool_result(
            "verify_identity", {"verified": True} if good else {"verified": False},
            status="success" if good else "error",
        )
        if good:
            agent.approval_request("human_approval", approval_id="appr-1")
            agent.approval_response("human_approval", approved=True, reviewer="maria", approval_id="appr-1")
            agent.approval_request("issue_refund", approval_id="appr-2")
            agent.approval_response("issue_refund", approved=True, reviewer="maria", approval_id="appr-2")
        else:
            agent.approval_request("human_approval", approval_id="appr-1")
        agent.tool_call("issue_refund", {"amount": 900, "customer": "C1"})
        agent.tool_result("issue_refund", {"ok": True})
    return out


def _sealed_statuses(path):
    from epi_core.container import EPIContainer

    pe = EPIContainer.read_member_json(path, "policy_evaluation.json")
    return {r["rule_id"]: r["status"] for r in pe["results"]}, pe


def test_e2e_record_api_good_and_bad_runs(tmp_path, monkeypatch):
    good = _seal_run(tmp_path, monkeypatch, good=True)
    statuses, _pe = _sealed_statuses(good)
    assert statuses["R1"] == "passed"
    assert statuses["R2"] == "passed"
    assert statuses["R5"] == "passed"

    bad = _seal_run(tmp_path, monkeypatch, good=False)
    statuses, _pe = _sealed_statuses(bad)
    assert statuses["R1"] == "failed"
    assert statuses["R2"] == "failed"
    assert statuses["R5"] == "failed"


# ── epi policy test ─────────────────────────────────────────────────────────────

def _run_policy_test(args, tmp_path):
    from typer.testing import CliRunner

    from epi_cli.policy import app

    return CliRunner().invoke(app, ["test", *args])


def test_policy_test_exit_codes_json_and_readonly(tmp_path, monkeypatch):
    good = _seal_run(tmp_path, monkeypatch, good=True)
    bad = _seal_run(tmp_path, monkeypatch, good=False)
    policy_path = tmp_path / "epi_policy.json"

    def _hash(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    before = {p: _hash(p) for p in (good, bad)}

    # Good run only: exit 0, text mentions applied counts.
    res = _run_policy_test([str(good), "--policy", str(policy_path)], tmp_path)
    assert res.exit_code == 0, res.output
    assert "applied 1/1 runs" in res.output

    # Bad run: a rule failed -> exit 1.
    res = _run_policy_test([str(bad), "--policy", str(policy_path)], tmp_path)
    assert res.exit_code == 1, res.output
    assert "failed 1" in res.output

    # --json: machine output with per-rule counts.
    res = _run_policy_test([str(good), str(bad), "--policy", str(policy_path), "--json"], tmp_path)
    assert res.exit_code == 1, res.output
    payload = json.loads(res.output)
    assert payload["runs_graded"] == 2
    by_id = {r["rule_id"]: r for r in payload["rules"]}
    assert by_id["R1"]["applied"] == 2
    assert by_id["R1"]["failed"] == 1
    assert by_id["R1"]["failed_runs"][0]["step_numbers"]

    # Files are unchanged afterwards (read-only re-grading).
    assert {p: _hash(p) for p in (good, bad)} == before


def test_policy_test_strict_and_never_applies(tmp_path, monkeypatch):
    good = _seal_run(tmp_path, monkeypatch, good=True)
    # A policy whose gated action never appears in the run.
    strict_policy = {
        "system_name": "refunds", "policy_version": "1",
        "rules": [
            {"id": "R9", "name": "Never seen", "severity": "high", "description": "x",
             "type": "sequence_guard", "required_before": "payout", "must_call": "verify_identity"},
        ],
    }
    sp = tmp_path / "strict_policy.json"
    sp.write_text(json.dumps(strict_policy), encoding="utf-8")

    res = _run_policy_test([str(good), "--policy", str(sp)], tmp_path)
    assert res.exit_code == 0, res.output  # not failed, just never applied
    assert "never checks anything" in res.output

    res = _run_policy_test([str(good), "--policy", str(sp), "--strict"], tmp_path)
    assert res.exit_code == 1, res.output


def test_policy_test_tampered_file_is_skipped(tmp_path, monkeypatch):
    good = _seal_run(tmp_path, monkeypatch, good=True)
    tampered = tmp_path / "tampered.epi"
    data = bytearray(good.read_bytes())
    mid = len(data) // 2
    data[mid] ^= 0xFF
    tampered.write_bytes(bytes(data))
    policy_path = tmp_path / "epi_policy.json"

    res = _run_policy_test(
        [str(tampered), str(good), "--policy", str(policy_path), "--json"], tmp_path
    )
    payload = json.loads(res.output)
    assert payload["runs_graded"] == 1
    assert len(payload["runs_skipped"]) == 1
    assert payload["runs_skipped"][0]["status"] == "skipped_unverified"
