"""Capture-manifest surfaces must be canonical surface names, not Python
class/function names (addendum H). `get_instrumented_surfaces()` used to
turn every name in `epi_recorder.integrations.__all__` into
`integration.<name>` — including exception and model classes — which then
leaked into sealed capture manifests and `epi verify -v` output.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from epi_core.capture_scope import KNOWN_SURFACES
from epi_core.container import EPIContainer
from epi_core.manifest import get_instrumented_surfaces
from epi_recorder.api import record

CANONICAL_INTEGRATIONS = {
    "integration.langgraph",
    "integration.openai_agents",
    "integration.litellm",
    "integration.langchain",
    "integration.opentelemetry",
    "integration.guardrails",
}


def test_instrumented_surfaces_are_canonical_names():
    surfaces = get_instrumented_surfaces()
    assert set(surfaces) <= set(KNOWN_SURFACES), surfaces
    assert CANONICAL_INTEGRATIONS <= set(surfaces), surfaces
    # No class/function names survive as surfaces.
    leaked = [s for s in surfaces if s.rsplit(".", 1)[-1][:1].isupper()]
    assert leaked == [], leaked
    assert not any("AGT" in s for s in surfaces), surfaces
    # De-duplicated.
    assert len(surfaces) == len(set(surfaces))


def test_fresh_seal_capture_manifest_surfaces_are_canonical(tmp_path, monkeypatch):
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    monkeypatch.setenv("EPI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "home" / "keys"))
    path = tmp_path / "run.epi"
    with record(str(path), goal="surfaces") as epi:
        agent = epi.agent_run("a")
        agent.tool_call("lookup", {"q": "x"})
        agent.tool_result("lookup", {"ok": True})
        agent.decision("done")
    capture = EPIContainer.read_member_json(path, "artifacts/manifest.json")
    surfaces = capture.get("instrumented_surfaces") or []
    assert surfaces, capture
    assert set(surfaces) <= set(KNOWN_SURFACES), surfaces
