"""QA-017 (fold-in): `epi demo --with-approval` records the approval
*before* the decision it gates, so approval-before-action rules can
grade it. The signed case-level review is still appended after sealing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from epi_cli.dev import _build_demo_script
from epi_core.container import EPIContainer
from epi_core.fault_analyzer import FaultAnalyzer
from epi_core.policy import EPIPolicy

REPO = Path(__file__).resolve().parents[1]

APPROVAL_POLICY = {
    "policy_format_version": "1.1",
    "policy_id": "qa017-demo-approval",
    "system_name": "test",
    "system_version": "1.0",
    "policy_version": "1",
    "rules": [
        {
            "id": "R002",
            "name": "approval over 500",
            "severity": "critical",
            "description": "approve_refund needs an approved response first when amount_usd is over 500.",
            "type": "approval_guard",
            "mode": "require_approval",
            "approval_action": "approve_refund",
            "threshold_field": "approve_refund",
            "threshold_value": 500.0,
        }
    ],
    "glossary": {
        "approve_refund": {
            "actions": ["approve_refund"],
            "subject": "customer_id",
            "amount": "amount_usd",
        }
    },
}


def test_demo_with_approval_records_approval_before_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    script = tmp_path / "demo_refund.py"
    script.write_text(_build_demo_script(False), encoding="utf-8")
    env = dict(os.environ)
    env["EPI_NOTARIZE"] = "0"
    env["EPI_DEMO_WITH_APPROVAL"] = "1"
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

    sealed = tmp_path / "epi-recordings" / "demo_refund.epi"
    assert sealed.is_file()
    steps = EPIContainer.read_steps(sealed)
    kinds = [s["kind"] for s in steps]
    assert "agent.approval.request" in kinds
    assert "agent.approval.response" in kinds
    assert kinds.index("agent.approval.response") < kinds.index("agent.decision")

    # The file still verifies, and the approval-before-action rule passes.
    ok, _mismatches = EPIContainer.verify_integrity(sealed)
    assert ok
    steps_jsonl = "\n".join(json.dumps(s) for s in steps)
    pe = (
        FaultAnalyzer(policy=EPIPolicy(**APPROVAL_POLICY))
        .analyze(steps_jsonl)
        .to_policy_evaluation_dict()
    )
    statuses = {r["rule_id"]: r["status"] for r in pe["results"]}
    assert statuses == {"R002": "passed"}, pe


def test_demo_without_flag_records_no_approval_steps(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.delenv("EPI_DEMO_WITH_APPROVAL", raising=False)
    script = tmp_path / "demo_refund.py"
    script.write_text(_build_demo_script(False), encoding="utf-8")
    env = dict(os.environ)
    env["EPI_NOTARIZE"] = "0"
    env["PYTHONPATH"] = str(REPO) + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("EPI_DEMO_WITH_APPROVAL", None)
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    steps = EPIContainer.read_steps(tmp_path / "epi-recordings" / "demo_refund.epi")
    kinds = [s["kind"] for s in steps]
    assert "agent.approval.request" not in kinds
    assert "agent.approval.response" not in kinds
