"""P3 surfaces: the viewer shows completeness facts, the website says it can't.

The viewer may display what the CLI computed, never recompute a verdict. The
browser verifier on epilabs.org/verify cannot compute operation completeness at
all, so it must say so rather than stay silent.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from epi_cli.view import _build_viewer_context
from epi_core.container import EPIContainer
from epi_recorder.api import record
from epi_recorder.instrumentation import activate, reset

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _clean_registry():
    reset()
    yield
    reset()


def _seal(tmp_path, monkeypatch, *, capture_scope=None):
    monkeypatch.setenv("EPI_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    activate("openai.chat.completions")
    path = tmp_path / "run.epi"
    with record(
        str(path), goal="surfaces", auto_sign=True, capture_scope=capture_scope
    ) as epi:
        _GOV = None
        from epi_core.operation_identity import make_correlation

        _GOV = make_correlation("opg_s", "opo_s")
        epi.log_step("llm.request", {"model": "m", "messages": [], "correlation": _GOV})
        epi.log_step("llm.response", {"model": "m", "choices": [], "correlation": _GOV})
    return path


def test_viewer_context_carries_event_audit(tmp_path, monkeypatch):
    path = _seal(tmp_path, monkeypatch)
    context = _build_viewer_context(path)
    audit = context["facts"]["event_audit"]
    assert audit["status"] == "complete"
    assert audit["basis"] == "operation_identity"
    assert "gaps" not in audit  # human strings never enter the report


def test_viewer_context_carries_capture_scope(tmp_path, monkeypatch):
    path = _seal(tmp_path, monkeypatch, capture_scope=["openai.chat.completions"])
    context = _build_viewer_context(path)
    scope = context["facts"]["capture_scope"]
    assert scope["status"] == "declared"
    assert scope["declared"] == ["openai.chat.completions"]
    assert scope["provenance_available"] is True


def test_viewer_context_without_scope_is_unknown(tmp_path, monkeypatch):
    path = _seal(tmp_path, monkeypatch)
    scope = _build_viewer_context(path)["facts"]["capture_scope"]
    assert scope["status"] == "unknown"
    assert scope["verdict"] == "unknown"


def test_viewer_dom_has_the_scope_row():
    html = (REPO / "web_viewer" / "index.html").read_text(encoding="utf-8")
    assert 'id="diag-scope"' in html
    assert "Capture scope" in html


def test_viewer_js_reads_both_facts():
    js = (REPO / "web_viewer" / "app.js").read_text(encoding="utf-8")
    assert "facts.event_audit" in js or "facts?.event_audit" in js
    assert "facts.capture_scope" in js or "facts?.capture_scope" in js
    assert "NAME ONLY" in js
    assert "UNDECLARED" in js


@pytest.mark.parametrize(
    "rel",
    [
        "website/verify/index.html",
        "site/verify/index.html",
        "verify_portal/static/verify/index.html",
    ],
)
def test_website_states_that_completeness_is_not_evaluated(rel):
    path = REPO / rel
    if not path.exists():
        pytest.skip(f"mirror not present: {rel}")
    html = path.read_text(encoding="utf-8")
    assert "does not evaluate them" in html
    assert "does not claim that every" in html
