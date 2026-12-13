"""Built-in profiles must work on the demos/samples they ship with.

Refund: a freshly generated `epi demo` run graded by the
finance.refund-agent profile applies every rule, with no false failure.
Sector profiles are checked against their sector samples where a mapping
is obvious (loan, triage sequence rules); the rest honestly remain
not_checked (see PR table).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from epi_core.container import EPIContainer
from epi_core.fault_analyzer import FaultAnalyzer
from epi_core.policy import (
    EPIPolicy,
    POLICY_PROFILES,
    build_policy_from_profile,
)

REPO = Path(__file__).resolve().parents[1]


def _profile(name: str) -> EPIPolicy:
    return EPIPolicy(**build_policy_from_profile(
        name, system_name="test", system_version="1.0", policy_version="1"
    ))


def _grade(policy: EPIPolicy, steps) -> dict:
    jsonl = "\n".join(json.dumps(s) for s in steps)
    return FaultAnalyzer(policy=policy).analyze(jsonl).to_policy_evaluation_dict()


def test_refund_profile_on_fresh_demo_run(tmp_path, monkeypatch):
    from epi_cli.dev import _build_demo_script

    monkeypatch.chdir(tmp_path)
    (tmp_path / "epi_policy.json").write_text(
        _profile("finance.refund-agent").model_dump_json(indent=2), encoding="utf-8"
    )
    script = tmp_path / "demo_refund.py"
    script.write_text(_build_demo_script(False), encoding="utf-8")
    env = dict(os.environ)
    env["EPI_NOTARIZE"] = "0"
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, str(script)], cwd=str(tmp_path), env=env,
        capture_output=True, text=True, timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

    sealed = tmp_path / "epi-recordings" / "demo_refund.epi"
    assert sealed.is_file()
    pe = EPIContainer.read_member_json(sealed, "policy_evaluation.json")
    statuses = {r["rule_id"]: r["status"] for r in pe["results"]}
    assert pe["controls_not_checked"] == 0
    # Intentional demo outcome: $900 is within the $5,000 refund limit and
    # below the $5,000 approval threshold, identity was verified for the
    # same customer, and the only secret in the run was redacted.
    assert statuses == {"R001": "passed", "R002": "passed", "R003": "passed", "R004": "passed"}


def test_secret_patterns_match_values_not_words():
    credential_profiles = [
        "finance.loan-underwriting",
        "finance.refund-agent",
        "healthcare.triage",
        "healthcare.clinical-assistant",
    ]
    for name in credential_profiles:
        rules = POLICY_PROFILES[name]["rules"]
        pattern = next(r["prohibited_pattern"] for r in rules if r["type"] == "prohibition_guard")
        rx = re.compile(pattern)
        # The word for a secret is not a secret.
        assert not rx.search("Using the built-in mock LLM (no OPENAI_API_KEY)"), name
        assert not rx.search("api_key"), name
        assert not rx.search("the secret key was redacted"), name
        # Real-looking values are.
        assert rx.search("sk-" + "a" * 32), name
        assert rx.search('api_key = "' + "x" * 32 + '"'), name
        assert rx.search("bearer " + "y" * 24), name


def test_redacted_placeholder_never_flags_profile_rule():
    policy = _profile("finance.refund-agent")
    steps = [
        {"index": 0, "kind": "config.note", "content": {
            "note": "demo only",
            "api_key": "***REDACTED***:api_key:HMAC-SHA256:0c77cfeef50b2cefd5e2eecd5c***",
        }},
    ]
    pe = _grade(policy, steps)
    r4 = next(r for r in pe["results"] if r["rule_id"] == "R004")
    assert r4["status"] == "passed"


def test_sector_loan_and_triage_sequence_rules_apply():
    loan_steps = EPIContainer.read_steps(REPO / "docs" / "assets" / "demo-finance-loan-underwriter.epi")
    loan_pe = _grade(_profile("finance.loan-underwriting"), loan_steps)
    loan = {r["rule_id"]: r["status"] for r in loan_pe["results"]}
    assert loan["R002"] == "passed"

    triage_steps = EPIContainer.read_steps(REPO / "docs" / "assets" / "demo-healthcare-clinical-triage.epi")
    triage_pe = _grade(_profile("healthcare.triage"), triage_steps)
    triage = {r["rule_id"]: r["status"] for r in triage_pe["results"]}
    assert triage["R002"] == "passed"


def test_not_checked_suggestions_are_useful_not_metadata():
    policy = _profile("finance.refund-agent")
    steps = [
        {"index": 0, "kind": "session.start", "content": {
            "workflow_name": "wf", "tags": ["demo"], "timestamp": "2026-01-01T00:00:00Z",
            "capture_path": "sdk", "gateway_enforcement": "not_applicable",
        }},
        {"index": 1, "kind": "tool.call", "content": {
            "tool": "payout", "input": {"sum_usd": 9000, "customer_id": "C1"},
            "_epi_capture": {"capture_path": "sdk"},
        }},
    ]
    pe = _grade(policy, steps)
    r1 = next(r for r in pe["results"] if r["rule_id"] == "R001")
    assert r1["status"] == "not_checked"
    joined = " ".join(r1["suggestions"])
    assert "sum_usd" in joined
    for junk in ("workflow_name", "tags", "timestamp", "capture_path", "gateway_enforcement", "_epi_capture"):
        assert junk not in joined
