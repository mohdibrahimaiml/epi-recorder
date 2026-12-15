"""QA-010: user-supplied regexes must not hang sealing or grading."""

from __future__ import annotations

import json
import time
import zipfile
from pathlib import Path

import pytest

import epi_core.safe_regex as safe_regex
from epi_core.policy import EPIPolicy, lint_policy
from epi_recorder.api import record


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))
    monkeypatch.setenv("EPI_REDACTION_SECRET", "test-secret-for-qa010")


def _policy_with_pattern(pattern: str) -> dict:
    return {
        "policy_format_version": "1.1",
        "policy_id": "qa010",
        "system_name": "qa010",
        "system_version": "1.0",
        "policy_version": "2026-01-01",
        "rules": [
            {
                "id": "RX",
                "name": "evil pattern",
                "severity": "high",
                "type": "prohibition_guard",
                "mode": "detect",
                "description": "must not match",
                "prohibited_pattern": pattern,
            }
        ],
    }


def _seal(tmp_path: Path, monkeypatch, pattern: str, *, steps: int = 1, epi_name="run.epi") -> Path:
    (tmp_path / "epi_policy.json").write_text(
        json.dumps(_policy_with_pattern(pattern)), encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    epi_file = tmp_path / epi_name
    with record(str(epi_file), goal="qa010") as epi:
        agent = epi.agent_run("a")
        for _ in range(steps):
            agent.tool_call("lookup", {"q": "a" * 64 + "!"})
            agent.tool_result("lookup", {"ok": True})
        agent.decision("done")
    return epi_file


def test_catastrophic_policy_pattern_times_out_not_checked(tmp_path, monkeypatch):
    # Deterministic: shrink the budget instead of relying on the evil input
    # outrunning a 1s timeout on a fast runner. (a|aa)+$ on 64 a's needs
    # orders of magnitude more than 20ms on any hardware.
    monkeypatch.setattr(safe_regex, "DEFAULT_TIMEOUT", 0.02)
    start = time.time()
    epi_file = _seal(tmp_path, monkeypatch, r"(a|aa)+$")
    elapsed = time.time() - start
    assert elapsed < 10, f"seal took {elapsed:.1f}s"

    with zipfile.ZipFile(epi_file) as zf:
        pe = json.loads(zf.read("policy_evaluation.json"))
    results = {r["rule_id"]: r for r in pe["results"]}
    assert results["RX"]["status"] == "not_checked"
    assert "timed out" in results["RX"].get("not_checked_reason", "")


def test_optimised_catastrophic_pattern_completes(tmp_path, monkeypatch):
    # The regex engine proves (a+)+$ a non-match immediately, so the seal
    # completes fast and the rule is checked (passed), never hung.
    start = time.time()
    epi_file = _seal(tmp_path, monkeypatch, r"(a+)+$", epi_name="opt.epi")
    assert time.time() - start < 10
    with zipfile.ZipFile(epi_file) as zf:
        pe = json.loads(zf.read("policy_evaluation.json"))
    results = {r["rule_id"]: r for r in pe["results"]}
    assert results["RX"]["status"] in ("passed", "not_checked")


def test_many_timeout_steps_still_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_regex, "DEFAULT_TIMEOUT", 0.02)
    start = time.time()
    epi_file = _seal(tmp_path, monkeypatch, r"(a|aa)+$", steps=50, epi_name="many.epi")
    elapsed = time.time() - start
    assert elapsed < 20, f"seal took {elapsed:.1f}s"
    with zipfile.ZipFile(epi_file) as zf:
        pe = json.loads(zf.read("policy_evaluation.json"))
    results = {r["rule_id"]: r for r in pe["results"]}
    assert results["RX"]["status"] == "not_checked"


def test_custom_redaction_pattern_timeout_redacts_whole_value(tmp_path, monkeypatch):
    # Deterministic timeout (see above): with a 1s budget a fast runner
    # finishes (a|aa)+$ on 30 a's inside the budget — no timeout, no match,
    # value kept — which is correct behaviour but flaky as a test.
    monkeypatch.setattr(safe_regex, "DEFAULT_TIMEOUT", 0.05)
    monkeypatch.setenv("EPI_REDACT_PATTERNS", r"(a|aa)+$")
    epi_file = tmp_path / "redact.epi"
    start = time.time()
    with record(str(epi_file), goal="qa010") as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"q": "a" * 64 + "b"})
        agent.tool_result("lookup", {"ok": True})
        agent.decision("done")
    assert time.time() - start < 10
    with zipfile.ZipFile(epi_file) as zf:
        steps = zf.read("steps.jsonl").decode("utf-8")
    assert "a" * 64 + "b" not in steps


def test_lint_warns_nested_quantifier():
    policy = EPIPolicy.model_validate(_policy_with_pattern(r"(a+)+$"))
    warnings = lint_policy(policy)
    messages = " ".join(w["message"] for w in warnings)
    assert "nested quantifier" in messages or "slow" in messages


def test_lint_no_warning_for_plain_pattern():
    policy = EPIPolicy.model_validate(_policy_with_pattern(r"[a-z]+@[a-z]+\.com"))
    warnings = lint_policy(policy)
    messages = " ".join(w["message"] for w in warnings)
    assert "nested quantifier" not in messages
    assert "very slow" not in messages


def test_invalid_pattern_is_lint_error():
    policy = EPIPolicy.model_validate(_policy_with_pattern(r"([a-z]+$"))
    warnings = lint_policy(policy)
    assert any(
        w.get("severity") == "error" and "not a valid regex" in w["message"] for w in warnings
    ), warnings
