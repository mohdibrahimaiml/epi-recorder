"""P2 instrumentation provenance: activated surfaces and enforcement mode.

`active_surfaces` is inferred from evidence. It can never show a surface that was
never instrumented. The activation registry records the other half, so a
declaration naming a surface the recorder never installed is visible instead of
silent.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from epi_cli.main import app
from epi_core.capture_scope import (
    VERDICT_NOT_INSTRUMENTED,
    assess_capture_scope,
)
from epi_core.container import EPIContainer
from epi_core.schemas import ManifestModel
from epi_core.trust import VerificationPolicy, apply_policy, create_verification_report
from epi_recorder import instrumentation
from epi_recorder.api import record
from epi_recorder.wrappers.anthropic import wrap_anthropic
from epi_recorder.wrappers.openai import wrap_openai

runner = CliRunner()


@pytest.fixture(autouse=True)
def _clean_registry():
    instrumentation.reset()
    yield
    instrumentation.reset()


# ---------------------------------------------------------------- registry


def test_activate_and_snapshot():
    instrumentation.activate("openai.chat.completions")
    snap = instrumentation.snapshot()
    assert [item["surface"] for item in snap] == ["openai.chat.completions"]
    assert snap[0]["enforcement"] == instrumentation.ENFORCEMENT_SELF_ATTESTED


def test_activation_is_idempotent_and_keeps_strongest():
    instrumentation.activate("gw", enforcement=instrumentation.ENFORCEMENT_GATEWAY)
    instrumentation.activate("gw", enforcement=instrumentation.ENFORCEMENT_SELF_ATTESTED)
    snap = instrumentation.snapshot()
    assert len(snap) == 1
    assert snap[0]["enforcement"] == instrumentation.ENFORCEMENT_GATEWAY


def test_weakest_enforcement():
    instrumentation.activate("a", enforcement=instrumentation.ENFORCEMENT_GATEWAY_FAIL_CLOSED)
    instrumentation.activate("b", enforcement=instrumentation.ENFORCEMENT_SELF_ATTESTED)
    assert (
        instrumentation.weakest_enforcement()
        == instrumentation.ENFORCEMENT_SELF_ATTESTED
    )
    assert (
        instrumentation.weakest_enforcement(["a"])
        == instrumentation.ENFORCEMENT_GATEWAY_FAIL_CLOSED
    )


def test_blank_surface_is_ignored():
    instrumentation.activate("")
    instrumentation.activate("   ")
    assert instrumentation.snapshot() == []


# ---------------------------------------------------------------- install points


class _Chat:
    def __init__(self) -> None:
        self.completions = object()


class _Client:
    def __init__(self) -> None:
        self.chat = _Chat()
        self.messages = object()


def test_wrap_openai_activates():
    wrap_openai(_Client())
    assert "openai.chat.completions" in instrumentation.activated_surfaces()


def test_wrap_anthropic_activates():
    wrap_anthropic(_Client())
    assert "anthropic.messages" in instrumentation.activated_surfaces()


def test_langchain_handler_activates():
    from epi_recorder.adapters.langchain import EpiCallbackHandler

    EpiCallbackHandler(object())
    assert "integration.langchain" in instrumentation.activated_surfaces()


# ---------------------------------------------------------------- sealed provenance


def _seal(tmp_path, monkeypatch, **kwargs):
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    instrumentation.activate("openai.chat.completions")
    path = tmp_path / "run.epi"
    with record(str(path), goal="provenance", auto_sign=True, **kwargs) as epi:
        epi.log_step("tool.call", {"tool": "lookup", "call_id": "c1"})
        epi.log_step("tool.response", {"tool": "lookup", "call_id": "c1"})
    return path


def test_manifest_carries_activated_surfaces(tmp_path, monkeypatch):
    path = _seal(tmp_path, monkeypatch)
    capture = EPIContainer.read_member_json(path, "artifacts/manifest.json")
    assert "openai.chat.completions" in capture["activated_surfaces"]
    assert (
        capture["surface_enforcement"]["openai.chat.completions"] == "self_attested"
    )


# ---------------------------------------------------------------- assessment


def _capture(**overrides):
    base = {
        "active_surfaces": ["sdk_wrapper:openai.chat.completions"],
        "declared_surfaces": ["openai.chat.completions"],
        "activated_surfaces": ["openai.chat.completions"],
        "surface_enforcement": {"openai.chat.completions": "self_attested"},
        "declaration_source": "caller",
    }
    base.update(overrides)
    return base


def test_declared_and_activated_is_consistent():
    scope = assess_capture_scope(_capture(), "4.12.0")
    assert scope["provenance_available"] is True
    assert scope["declared_not_activated"] == []
    assert scope["verdict"] == "consistent_with_declaration"


def test_declared_but_not_activated_is_not_instrumented():
    scope = assess_capture_scope(
        _capture(
            declared_surfaces=["openai.chat.completions", "integration.langgraph"],
            activated_surfaces=["openai.chat.completions"],
        ),
        "4.12.0",
    )
    assert scope["verdict"] == VERDICT_NOT_INSTRUMENTED
    assert scope["declared_not_activated"] == ["integration.langgraph"]


def test_pre_provenance_artifact_abstains():
    """An old recorder reports no activations; don't accuse the declaration."""
    scope = assess_capture_scope(
        _capture(activated_surfaces=[]), "4.11.2"
    )
    assert scope["provenance_available"] is False
    assert scope["declared_not_activated"] == []
    assert scope["verdict"] == "consistent_with_declaration"


def test_observed_without_activation_is_reported():
    scope = assess_capture_scope(
        _capture(
            active_surfaces=["sdk_wrapper:openai.chat.completions", "caller_provided:manual"],
            declared_surfaces=["openai.chat.completions"],
        ),
        "4.12.0",
    )
    assert "caller_provided:manual" in scope["observed_not_activated"]


# ---------------------------------------------------------------- policy


def _report(scope: dict) -> dict:
    report = create_verification_report(
        integrity_ok=True,
        signature_valid=True,
        signer_name="k",
        mismatches={},
        manifest=ManifestModel(spec_version="4.12.0", file_manifest={}),
        event_audit={
            "status": "complete",
            "scheme": "epi-operation/v1",
            "basis": "operation_identity",
            "families": {"llm": {"status": "complete", "basis": "operation_identity"}},
            "counts": {"started": 1, "completed": 1, "orphaned": 0},
        },
    )
    report["identity"]["status"] = "KNOWN"
    report["facts"]["capture_scope"] = scope
    return report


def test_strict_warns_when_declared_surface_was_never_instrumented():
    scope = assess_capture_scope(
        _capture(
            declared_surfaces=["openai.chat.completions", "integration.langgraph"],
        ),
        "4.12.0",
    )
    decision = apply_policy(_report(scope), VerificationPolicy.STRICT)["decision"]
    assert decision["status"] == "WARN"
    assert "never instrumented" in decision["reason"]


def test_strict_unchanged_before_the_gate():
    scope = assess_capture_scope(
        _capture(declared_surfaces=["integration.langgraph"]), "4.11.2"
    )
    decision = apply_policy(_report(scope), VerificationPolicy.STRICT)["decision"]
    assert decision["status"] == "PASS", decision


# ---------------------------------------------------------------- end to end


def test_verify_json_reports_activation(tmp_path, monkeypatch):
    path = _seal(tmp_path, monkeypatch, capture_scope=["openai.chat.completions"])
    result = runner.invoke(app, ["verify", str(path), "--offline", "--json"])
    scope = json.loads(result.stdout)["facts"]["capture_scope"]
    assert "openai.chat.completions" in scope["activated"]
    assert scope["provenance_available"] is True
    assert scope["enforced"] is False  # 4.11.2
