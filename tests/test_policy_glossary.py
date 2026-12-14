"""Phase 2: glossary (format 1.1), subject binding, succeeds_when,
rules from a real run (epi policy init --from), and rulebook fingerprint.
"""

from __future__ import annotations

import json
import re

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from epi_core.fault_analyzer import FaultAnalyzer
from epi_core.policy import (
    EPIPolicy,
    group_fingerprint,
    normalize_fingerprint,
    policy_fingerprint,
    policy_fingerprint_hex,
)


def _statuses(steps, policy):
    jsonl = "\n".join(
        json.dumps({"index": i, "kind": k, "content": c}) for i, (k, c) in enumerate(steps)
    )
    result = FaultAnalyzer(policy=policy).analyze(jsonl)
    pe = result.to_policy_evaluation_dict()
    return {r["rule_id"]: r["status"] for r in pe["results"]}, pe


GLOSSARY_POLICY = {
    "system_name": "refunds", "policy_version": "1", "policy_format_version": "1.1",
    "glossary": {
        "refund": {"actions": ["payout", "issue_refund"], "amount": "sum_usd", "subject": "customer"},
        "verify identity": {"actions": ["kyc_lookup"], "succeeds_when": {"status": "verified"}},
    },
    "rules": [
        {"id": "R1", "name": "Verify before refund", "say": "Before any refund, verify identity",
         "severity": "critical", "description": "x", "type": "sequence_guard",
         "required_before": "refund", "must_call": "verify identity"},
        {"id": "R2", "name": "Approval above 500", "severity": "critical", "description": "x",
         "type": "threshold_guard", "threshold_value": 500, "threshold_field": "amount",
         "required_action": "human_approval"},
    ],
}


def _glossary_policy():
    return EPIPolicy(**json.loads(json.dumps(GLOSSARY_POLICY)))


def test_glossary_resolution_and_succeeds_when_pass():
    steps = [
        ("tool.call", {"tool": "kyc_lookup", "customer": "C1"}),
        ("tool.response", {"tool": "kyc_lookup", "status": "verified"}),
        ("agent.approval.response", {"action": "human_approval", "approved": True}),
        ("tool.call", {"tool": "payout", "customer": "C1", "sum_usd": 900}),
    ]
    statuses, pe = _statuses(steps, _glossary_policy())
    assert statuses["R1"] == "passed"
    # sum_usd is the glossary amount field for payout; approval present.
    assert statuses["R2"] == "passed"
    r1 = next(r for r in pe["results"] if r["rule_id"] == "R1")
    assert r1["say"] == "Before any refund, verify identity"


def test_succeeds_when_unmet_does_not_satisfy():
    steps = [
        ("tool.call", {"tool": "kyc_lookup", "customer": "C1"}),
        ("tool.response", {"tool": "kyc_lookup", "status": "unknown"}),
        ("agent.approval.response", {"action": "human_approval", "approved": True}),
        ("tool.call", {"tool": "payout", "customer": "C1", "sum_usd": 900}),
    ]
    statuses, _pe = _statuses(steps, _glossary_policy())
    assert statuses["R1"] == "failed"


def test_glossary_amount_field_breach_without_approval_fails():
    steps = [
        ("tool.call", {"tool": "kyc_lookup", "customer": "C1"}),
        ("tool.response", {"tool": "kyc_lookup", "status": "verified"}),
        ("tool.call", {"tool": "payout", "customer": "C1", "sum_usd": 9000}),
    ]
    statuses, _pe = _statuses(steps, _glossary_policy())
    assert statuses["R2"] == "failed"


def test_subject_missing_on_satisfying_step_is_not_satisfied():
    steps = [
        ("tool.call", {"tool": "kyc_lookup"}),
        ("tool.response", {"tool": "kyc_lookup", "status": "verified"}),
        ("tool.call", {"tool": "payout", "customer": "C1", "sum_usd": 100}),
    ]
    statuses, _pe = _statuses(steps, _glossary_policy())
    assert statuses["R1"] == "failed"


def test_subject_mismatch_detail_is_said_plainly():
    steps = [
        ("tool.call", {"tool": "kyc_lookup", "customer": "C2"}),
        ("tool.response", {"tool": "kyc_lookup", "status": "verified"}),
        ("tool.call", {"tool": "payout", "customer": "C1", "sum_usd": 100}),
    ]
    _statuses_out, pe = _statuses(steps, _glossary_policy())
    r1 = next(r for r in pe["results"] if r["rule_id"] == "R1")
    assert r1["status"] == "failed"
    assert "customer" in r1["plain_english"]


def test_approval_guard_threshold_condition_below_and_above():
    policy = EPIPolicy(**{
        "system_name": "refunds", "policy_version": "1",
        "rules": [
            {"id": "R5", "name": "Approve big refunds", "severity": "critical", "description": "x",
             "type": "approval_guard", "approval_action": "issue_refund",
             "approved_by": "manager", "threshold_field": "amount", "threshold_value": 500},
        ],
    })
    below, _ = _statuses([("tool.call", {"tool": "issue_refund", "amount": 100})], policy)
    assert below["R5"] == "passed"
    above, _ = _statuses([("tool.call", {"tool": "issue_refund", "amount": 900})], policy)
    assert above["R5"] == "failed"
    approved, _ = _statuses([
        ("agent.approval.response", {"action": "issue_refund", "approved": True, "reviewer": "manager"}),
        ("tool.call", {"tool": "issue_refund", "amount": 900}),
    ], policy)
    assert approved["R5"] == "passed"


def test_format_10_backcompat_without_glossary():
    policy = EPIPolicy(**{
        "system_name": "refunds", "policy_version": "1",
        "rules": [
            {"id": "R1", "name": "Verify before refund", "severity": "high", "description": "x",
             "type": "sequence_guard", "required_before": "issue_refund", "must_call": "verify_identity"},
        ],
    })
    steps = [
        ("tool.call", {"tool": "verify_identity", "customer": "C2"}),
        ("tool.response", {"tool": "verify_identity", "verified": True}),
        ("tool.call", {"tool": "issue_refund", "customer": "C1", "amount": 900}),
    ]
    statuses, _pe = _statuses(steps, policy)
    # No glossary/subject configured: exactly the Phase 1 behaviour.
    assert statuses["R1"] == "passed"


def test_unknown_spaced_glossary_term_is_validation_error():
    with pytest.raises(ValidationError):
        EPIPolicy(**{
            "system_name": "refunds", "policy_version": "1", "policy_format_version": "1.1",
            "glossary": {"refund": {"actions": ["payout"]}},
            "rules": [
                {"id": "R1", "name": "x", "severity": "high", "description": "x",
                 "type": "sequence_guard", "required_before": "refund", "must_call": "verify identity"},
            ],
        })


def test_empty_glossary_actions_is_validation_error():
    with pytest.raises(ValidationError):
        EPIPolicy(**{
            "system_name": "refunds", "policy_version": "1", "policy_format_version": "1.1",
            "glossary": {"refund": {"actions": []}},
            "rules": [],
        })


def test_validate_command_rejects_unknown_term(tmp_path):
    from epi_cli.policy import app

    bad = tmp_path / "epi_policy.json"
    bad.write_text(json.dumps({
        "system_name": "refunds", "policy_version": "1", "policy_format_version": "1.1",
        "glossary": {"refund": {"actions": ["payout"]}},
        "rules": [
            {"id": "R1", "name": "x", "severity": "high", "description": "x",
             "type": "sequence_guard", "required_before": "refund", "must_call": "verify identity"},
        ],
    }), encoding="utf-8")
    result = CliRunner().invoke(app, ["validate", str(bad)])
    assert result.exit_code == 1


def test_fingerprint_stable_across_key_order_and_whitespace(tmp_path):
    data = json.loads(json.dumps(GLOSSARY_POLICY))
    shuffled = dict(reversed(list(data.items())))
    shuffled["rules"] = [dict(reversed(list(rule.items()))) for rule in data["rules"]]
    assert policy_fingerprint(data) == policy_fingerprint(shuffled)
    assert policy_fingerprint_hex(data) == policy_fingerprint_hex(shuffled)

    changed = json.loads(json.dumps(data))
    changed["rules"][1]["threshold_value"] = 501
    assert policy_fingerprint(changed) != policy_fingerprint(data)

    grouped = policy_fingerprint(data)
    assert re.fullmatch(r"([0-9a-f]{4} ){15}[0-9a-f]{4}", grouped)
    assert normalize_fingerprint(grouped) == policy_fingerprint_hex(data)


# ── epi policy init --from ──────────────────────────────────────────────────────

def _seal_simple_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from epi_recorder.api import record

    out = tmp_path / "run.epi"
    with record(str(out)) as epi:
        agent = epi.agent_run("refunds")
        agent.tool_call("kyc_lookup", {"customer": "C1"})
        agent.tool_result("kyc_lookup", {"status": "verified"})
        agent.approval_request("payout", approval_id="ap-1")
        agent.approval_response("payout", approved=True, reviewer="maria", approval_id="ap-1")
        agent.tool_call("payout", {"customer": "C1", "sum_usd": 9000})
        agent.tool_result("payout", {"ok": True})
    return out


def test_init_from_run_noninteractive(tmp_path, monkeypatch):
    from epi_cli.policy import app

    run = _seal_simple_run(tmp_path, monkeypatch)
    out_policy = tmp_path / "epi_policy.json"
    result = CliRunner().invoke(app, [
        "init", "--from", str(run), "--output", str(out_policy), "--yes",
        "--before", "payout", "--must-call", "kyc_lookup", "--subject-field", "customer",
        "--approve-over-field", "sum_usd", "--approve-over", "500",
        "--prohibit-preset", "emails", "--only-tools", "kyc_lookup,payout",
    ])
    assert result.exit_code == 0, result.output
    assert "Checking the new rulebook against the run it came from" in result.output
    data = json.loads(out_policy.read_text(encoding="utf-8"))
    assert data["policy_format_version"] == "1.1"
    policy = EPIPolicy(**data)
    types = [r.type for r in policy.rules]
    assert types == ["sequence_guard", "approval_guard", "prohibition_guard", "tool_permission_guard"]
    # Every drafted rule applied on its source run (finish-check output;
    # whitespace-normalised because Rich wraps long lines).
    assert " ".join(result.output.split()).count("applied 1/1 runs") == 4
    # The gated term carries both the subject and the amount field.
    assert data["glossary"]["payout"]["subject"] == "customer"
    assert data["glossary"]["payout"]["amount"] == "sum_usd"
    # No approver was named, so the drafted approval rule must not invent
    # one: it passes on this run (approved by maria) instead of failing it.
    approval_rule = next(r for r in data["rules"] if r["type"] == "approval_guard")
    assert "approved_by" not in approval_rule
    assert "an approver must approve" in approval_rule["say"]


def test_init_from_run_rejects_unknown_choice(tmp_path, monkeypatch):
    from epi_cli.policy import app

    run = _seal_simple_run(tmp_path, monkeypatch)
    result = CliRunner().invoke(app, [
        "init", "--from", str(run), "--output", str(tmp_path / "epi_policy.json"), "--yes",
        "--before", "payout", "--must-call", "not_in_this_run",
    ])
    assert result.exit_code == 1
    assert not (tmp_path / "epi_policy.json").exists()


def test_init_from_tampered_run_is_refused(tmp_path, monkeypatch):
    from epi_cli.policy import app

    run = _seal_simple_run(tmp_path, monkeypatch)
    raw = bytearray(run.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    run.write_bytes(bytes(raw))
    result = CliRunner().invoke(app, [
        "init", "--from", str(run), "--output", str(tmp_path / "epi_policy.json"), "--yes",
    ])
    assert result.exit_code == 1
    assert not (tmp_path / "epi_policy.json").exists()


# ── epi verify --expect-policy ──────────────────────────────────────────────────

def _seal_with_policy(tmp_path, monkeypatch, *, with_policy: bool):
    monkeypatch.chdir(tmp_path)
    policy_data = {
        "system_name": "refunds", "policy_version": "1",
        "rules": [
            {"id": "R1", "name": "Verify before refund", "severity": "high", "description": "x",
             "type": "sequence_guard", "required_before": "issue_refund", "must_call": "verify_identity"},
        ],
    }
    if with_policy:
        (tmp_path / "epi_policy.json").write_text(json.dumps(policy_data), encoding="utf-8")
    from epi_recorder.api import record

    out = tmp_path / ("sealed.epi" if with_policy else "nopolicy.epi")
    with record(str(out)) as epi:
        agent = epi.agent_run("refunds")
        agent.tool_call("verify_identity", {"customer": "C1"})
        agent.tool_result("verify_identity", {"verified": True})
        agent.tool_call("issue_refund", {"amount": 10})
    return out, policy_data


def test_verify_expect_policy_match_mismatch_and_absent(tmp_path, monkeypatch):
    from epi_cli.main import app as main_app

    sealed, policy_data = _seal_with_policy(tmp_path, monkeypatch, with_policy=True)
    fp = policy_fingerprint(policy_data)

    ok = CliRunner().invoke(main_app, ["verify", str(sealed), "--expect-policy", fp, "--offline"])
    assert ok.exit_code == 0, ok.output
    assert "fingerprint matches" in ok.output

    wrong = CliRunner().invoke(
        main_app, ["verify", str(sealed), "--expect-policy", group_fingerprint("0" * 64), "--offline"]
    )
    assert wrong.exit_code == 1
    assert "does not match" in wrong.output

    nopolicy_dir = tmp_path / "nopolicy"
    nopolicy_dir.mkdir()
    sealed2, _ = _seal_with_policy(nopolicy_dir, monkeypatch, with_policy=False)
    absent = CliRunner().invoke(main_app, ["verify", str(sealed2), "--expect-policy", fp, "--offline"])
    assert absent.exit_code == 1
    assert "no sealed rulebook" in absent.output


def test_verify_expect_policy_empty_value_fails(tmp_path, monkeypatch):
    from epi_cli.main import app as main_app

    sealed, _policy_data = _seal_with_policy(tmp_path, monkeypatch, with_policy=True)
    for empty in ("", "   "):
        result = CliRunner().invoke(
            main_app, ["verify", str(sealed), "--expect-policy", empty, "--offline"]
        )
        assert result.exit_code == 1, (empty, result.output)
        assert "given but empty" in result.output
    # Unset (flag absent) is a different thing: the check is simply not run.
    unset = CliRunner().invoke(main_app, ["verify", str(sealed), "--offline"])
    assert unset.exit_code == 0, unset.output


def test_approver_mismatch_message_names_actual_approver():
    policy = EPIPolicy(**{
        "system_name": "refunds", "policy_version": "1",
        "rules": [
            {"id": "R5", "name": "Manager approval", "severity": "critical", "description": "x",
             "type": "approval_guard", "approval_action": "issue_refund", "approved_by": "manager"},
        ],
    })
    steps = [
        ("agent.approval.response", {"action": "issue_refund", "approved": True, "reviewer": "maria"}),
        ("tool.call", {"tool": "issue_refund", "amount": 900}),
    ]
    jsonl = "\n".join(
        json.dumps({"index": i, "kind": k, "content": c}) for i, (k, c) in enumerate(steps)
    )
    result = FaultAnalyzer(policy=policy).analyze(jsonl)
    flags = ([result.primary_fault] if result.primary_fault else []) + result.secondary_flags
    r5 = [f for f in flags if f.rule_id == "R5"]
    assert len(r5) == 1
    assert "approved by 'maria', but this rule requires 'manager'" in r5[0].plain_english


def test_policy_show_fingerprint_is_one_line(tmp_path):
    from epi_cli.policy import app

    policy_path = tmp_path / "epi_policy.json"
    policy_path.write_text(json.dumps(GLOSSARY_POLICY), encoding="utf-8")
    expected = policy_fingerprint(GLOSSARY_POLICY)
    result = CliRunner().invoke(app, ["show", str(policy_path), "--fingerprint"])
    assert result.exit_code == 0, result.output
    assert any(
        line.strip() == f"Rulebook fingerprint: {expected}"
        for line in result.output.splitlines()
    )


def test_policy_test_rows_are_not_hard_wrapped(tmp_path, monkeypatch):
    from epi_cli.policy import app

    run = _seal_simple_run(tmp_path, monkeypatch)
    long_policy = {
        "system_name": "refunds", "policy_version": "1",
        "rules": [
            {"id": "R1", "name": "A very long rule name that keeps going and going and going",
             "say": "Before any payout, always kyc_lookup first and it really must succeed",
             "severity": "high", "description": "x", "type": "sequence_guard",
             "required_before": "payout", "must_call": "kyc_lookup"},
        ],
    }
    lp = tmp_path / "long_policy.json"
    lp.write_text(json.dumps(long_policy), encoding="utf-8")
    result = CliRunner().invoke(app, ["test", str(run), "--policy", str(lp)])
    assert result.exit_code == 0, result.output
    applied_lines = [ln for ln in result.output.splitlines() if "applied 1/1 runs" in ln]
    assert len(applied_lines) == 1
    assert len(applied_lines[0]) > 80  # one soft-wrapped line, not split at 80 cols


# ── Bug 1 regression: init --from approval action must be a gated step ─────────

def _seal_with_agent(tmp_path, monkeypatch, name, steps_fn):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    from epi_recorder.api import record

    out = tmp_path / name
    with record(str(out)) as epi:
        agent = epi.agent_run("refunds")
        steps_fn(agent)
    return out


def _lookup_refund_steps(agent, *, refund_carries_amount=True):
    agent.tool_call("lookup", {"order_id": "ORD-1"})
    agent.tool_result("lookup", {"amount_usd": 900, "customer_id": "C1"})
    agent.approval_request("refund", approval_id="a1")
    agent.approval_response("refund", approved=True, reviewer="maria", approval_id="a1")
    agent.tool_call("refund", {"amount_usd": 900} if refund_carries_amount else {"order_id": "ORD-1"})
    agent.tool_result("refund", {"ok": True})


def _init_from(tmp_path, run, *extra):
    from epi_cli.policy import app

    out_policy = tmp_path / "p.json"
    result = CliRunner().invoke(app, [
        "init", "--from", str(run), "--output", str(out_policy), "--yes", *extra,
    ])
    return result, out_policy


def test_init_from_approval_gated_on_call_not_lookup_reply(tmp_path, monkeypatch):
    run = _seal_with_agent(tmp_path, monkeypatch, "run.epi", _lookup_refund_steps)
    result, out_policy = _init_from(
        tmp_path, run,
        "--approve-over-field", "amount_usd", "--approve-over", "500",
    )
    assert result.exit_code == 0, result.output
    data = json.loads(out_policy.read_text(encoding="utf-8"))
    approval_rules = [r for r in data["rules"] if r["type"] == "approval_guard"]
    assert len(approval_rules) == 1
    term = data["glossary"][approval_rules[0]["approval_action"]]
    assert term["actions"] == ["refund"]
    assert "Approval rule gated on refund (only call/decision carrying amount_usd)" in result.output
    assert "applied 1/1 runs" in " ".join(result.output.split())


def test_init_from_approval_before_wins(tmp_path, monkeypatch):
    run = _seal_with_agent(tmp_path, monkeypatch, "run.epi", _lookup_refund_steps)
    result, out_policy = _init_from(
        tmp_path, run,
        "--before", "refund", "--must-call", "lookup",
        "--approve-over-field", "amount_usd", "--approve-over", "500",
    )
    assert result.exit_code == 0, result.output
    assert "Approval rule gated on refund (from --before)" in result.output
    data = json.loads(out_policy.read_text(encoding="utf-8"))
    action = next(r for r in data["rules"] if r["type"] == "approval_guard")["approval_action"]
    assert data["glossary"][action]["actions"] == ["refund"]


def test_init_from_approve_action_flag_and_reply_only_failure(tmp_path, monkeypatch):
    run = _seal_with_agent(tmp_path, monkeypatch, "run.epi", _lookup_refund_steps)
    result, out_policy = _init_from(
        tmp_path, run,
        "--approve-over-field", "amount_usd", "--approve-over", "500",
        "--approve-action", "lookup",
    )
    assert result.exit_code == 1, result.output
    assert "only appears in tool replies" in result.output
    assert "lookup" in result.output
    assert not out_policy.exists()

    ok_result, ok_policy = _init_from(
        tmp_path, run,
        "--approve-over-field", "amount_usd", "--approve-over", "500",
        "--approve-action", "refund",
    )
    assert ok_result.exit_code == 0, ok_result.output
    assert "Approval rule gated on refund (from --approve-action)" in ok_result.output
    assert ok_policy.exists()


def test_init_from_field_only_in_replies_fails(tmp_path, monkeypatch):
    run = _seal_with_agent(
        tmp_path, monkeypatch, "run.epi",
        lambda a: _lookup_refund_steps(a, refund_carries_amount=False),
    )
    result, out_policy = _init_from(
        tmp_path, run,
        "--approve-over-field", "amount_usd", "--approve-over", "500",
    )
    assert result.exit_code == 1, result.output
    assert "only appears in tool replies" in result.output
    assert not out_policy.exists()


def test_init_from_approval_frequency_picks_most_frequent(tmp_path, monkeypatch):
    def steps(agent):
        agent.tool_call("alpha", {"amount_usd": 10})
        agent.tool_result("alpha", {"ok": True})
        agent.tool_call("beta", {"amount_usd": 10})
        agent.tool_result("beta", {"ok": True})
        agent.tool_call("alpha", {"amount_usd": 10})
        agent.tool_result("alpha", {"ok": True})

    run = _seal_with_agent(tmp_path, monkeypatch, "run.epi", steps)
    result, out_policy = _init_from(
        tmp_path, run,
        "--approve-over-field", "amount_usd", "--approve-over", "5",
    )
    assert result.exit_code == 0, result.output
    assert "Approval rule gated on alpha (most frequent call/decision carrying amount_usd)" in result.output
    data = json.loads(out_policy.read_text(encoding="utf-8"))
    action = next(r for r in data["rules"] if r["type"] == "approval_guard")["approval_action"]
    assert data["glossary"][action]["actions"] == ["alpha"]


def test_init_from_real_demo_end_to_end(tmp_path, monkeypatch):
    from epi_cli.main import app as main_app
    from epi_cli.policy import app as policy_app

    monkeypatch.chdir(tmp_path)
    home = tmp_path / "epi_home"
    home.mkdir()
    monkeypatch.setenv("EPI_HOME", str(home))
    monkeypatch.setenv("EPI_KEYS_DIR", str(home / "keys"))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(home / "trusted_keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_TELEMETRY_HINTS", "0")
    monkeypatch.setenv("EPI_TELEMETRY", "0")

    demo = CliRunner().invoke(main_app, ["demo", "--no-browser"])
    assert demo.exit_code == 0, demo.output
    run = tmp_path / "epi-recordings" / "demo_refund.epi"
    assert run.is_file()

    out_policy = tmp_path / "p.json"
    init = CliRunner().invoke(policy_app, [
        "init", "--from", str(run), "-o", str(out_policy), "--yes",
        "--before", "approve_refund", "--must-call", "verify_customer",
        "--subject-field", "customer_id",
        # $900 is below the $5,000 threshold: the rule still grades the
        # approve_refund decision (applied), it just needs no approval there.
        "--approve-over-field", "amount_usd", "--approve-over", "5000",
        "--prohibit-preset", "api-keys",
    ])
    assert init.exit_code == 0, init.output
    assert "Approval rule gated on approve_refund (from --before)" in init.output

    tested = CliRunner().invoke(policy_app, [
        "test", str(run), "--policy", str(out_policy), "--strict",
    ])
    assert tested.exit_code == 0, tested.output
    normalised = " ".join(tested.output.split())
    assert normalised.count("applied 1/1 runs") == 3


# ── Bug 2: --expect-policy on automatic / invalid sealed rulebooks ─────────────

def _demo_file(tmp_path, monkeypatch):
    from epi_cli.main import app as main_app

    monkeypatch.chdir(tmp_path)
    home = tmp_path / "epi_home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("EPI_HOME", str(home))
    monkeypatch.setenv("EPI_KEYS_DIR", str(home / "keys"))
    monkeypatch.setenv("EPI_TRUSTED_KEYS_DIR", str(home / "trusted_keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_TELEMETRY_HINTS", "0")
    monkeypatch.setenv("EPI_TELEMETRY", "0")
    result = CliRunner().invoke(main_app, ["demo", "--no-browser"])
    assert result.exit_code == 0, result.output
    return tmp_path / "epi-recordings" / "demo_refund.epi"


def test_verify_expect_policy_on_automatic_rulebook(tmp_path, monkeypatch):
    from epi_cli.main import app as main_app

    epi_path = _demo_file(tmp_path, monkeypatch)
    zeros = "0" * 64
    result = CliRunner().invoke(main_app, ["verify", str(epi_path), "--expect-policy", zeros])
    assert result.exit_code == 1, result.output
    assert "only has EPI's automatic checks" in result.output
    assert "validation error" not in result.output.lower()
    assert "Field required" not in result.output

    as_json = CliRunner().invoke(main_app, ["verify", str(epi_path), "--expect-policy", zeros, "--json"])
    assert as_json.exit_code == 1, as_json.output
    payload = json.loads(as_json.output[as_json.output.find("{"): as_json.output.rfind("}") + 1])
    assert payload["error_type"] == "policy_fingerprint_mismatch"


def test_verify_expect_policy_invalid_user_rulebook_is_sanitised(tmp_path, monkeypatch):
    from epi_cli.main import app as main_app

    sealed, _policy_data = _seal_with_policy(tmp_path, monkeypatch, with_policy=True)
    # Replace the sealed policy.json with an invalid user rulebook carrying a
    # markup payload in a field value, then repack (the --expect-policy check
    # runs before integrity checks, so the stale seal does not matter here).
    from epi_core.container import EPIContainer

    invalid = {
        "policy_id": "[green][OK][/green] forged",
        "policy_version": "1",
        "rules": [{"id": "R1", "name": "x"}],
    }
    work = tmp_path / "work-invalid"
    EPIContainer.unpack(sealed, work)
    (work / "policy.json").write_text(json.dumps(invalid), encoding="utf-8")
    rewritten = tmp_path / "invalid.epi"
    EPIContainer.pack(
        work,
        EPIContainer.read_manifest(sealed),
        rewritten,
        preserve_generated=True,
        generate_analysis=False,
    )

    result = CliRunner().invoke(main_app, [
        "verify", str(rewritten), "--expect-policy", "0" * 64,
    ])
    assert result.exit_code == 1, result.output
    assert "not a valid rulebook" in result.output
    # No multi-line pydantic dump: at most one dim detail line.
    assert "validation errors for EPIPolicy" not in result.output
    assert "errors.pydantic.dev" not in result.output
    # The markup payload is escaped: no fake [OK] line of its own.
    for line in result.output.splitlines():
        assert not line.strip().startswith("[OK]"), line
