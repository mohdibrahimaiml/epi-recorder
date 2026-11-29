"""Only an explicit ``agent.run.start`` may open an open session.

The gateway recovers every row left in ``open_sessions`` on start and writes an
``agent.run.recovered`` event for it. Any other event that happened to carry a
``workflow_id`` (an LLM call, a decision, a projected gateway stream) used to
open a session as well, and nothing was guaranteed to close it, so the next
gateway start reported a false "run recovered" fault for a run that never
called ``agent.run.start``.
"""

from __future__ import annotations

from pathlib import Path

from epi_core.capture import build_capture_batch
from epi_core.case_store import CaseStore


def _store(tmp_path: Path) -> CaseStore:
    return CaseStore(tmp_path / "cases.db")


def _apply(store: CaseStore, *items: dict) -> list[str]:
    return store.apply_batch(build_capture_batch(list(items)))


def test_events_without_run_start_do_not_open_a_session(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _apply(
        store,
        {
            "case_id": "case-llm",
            "workflow_id": "wf-llm",
            "kind": "llm.request",
            "content": {"prompt": "hi"},
        },
        {
            "case_id": "case-llm",
            "workflow_id": "wf-llm",
            "kind": "llm.response",
            "content": {"text": "hello"},
        },
        {
            "case_id": "case-llm",
            "workflow_id": "wf-llm",
            "kind": "agent.decision",
            "content": {"decision": "approve"},
        },
    )

    assert store.list_open_sessions() == []
    # The workflow is still resolvable without an open session.
    assert store.find_case_id_for_workflow("wf-llm") == "case-llm"


def test_run_start_opens_and_run_end_closes_the_session(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _apply(
        store,
        {
            "case_id": "case-run",
            "workflow_id": "wf-run",
            "kind": "agent.run.start",
            "content": {"agent_name": "demo"},
        },
    )
    sessions = store.list_open_sessions()
    assert [session.workflow_id for session in sessions] == ["wf-run"]
    assert sessions[0].case_id == "case-run"

    # A mid-run event updates nothing and must not create a second session.
    _apply(
        store,
        {
            "case_id": "case-run",
            "workflow_id": "wf-run",
            "kind": "tool.call",
            "content": {"tool_name": "lookup"},
        },
    )
    assert [session.workflow_id for session in store.list_open_sessions()] == ["wf-run"]

    _apply(
        store,
        {
            "case_id": "case-run",
            "workflow_id": "wf-run",
            "kind": "agent.run.end",
            "content": {"status": "ok"},
        },
    )
    assert store.list_open_sessions() == []


def test_crashed_run_stays_open_until_recovered_once(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _apply(
        store,
        {
            "case_id": "case-crash",
            "workflow_id": "wf-crash",
            "kind": "agent.run.start",
            "content": {"agent_name": "demo"},
        },
        {
            "case_id": "case-crash",
            "workflow_id": "wf-crash",
            "kind": "tool.call",
            "content": {"tool_name": "lookup"},
        },
    )

    # The process died before agent.run.end: the session is still open, so the
    # gateway has exactly one recovered run to report.
    assert [session.workflow_id for session in store.list_open_sessions()] == ["wf-crash"]

    _apply(
        store,
        {
            "case_id": "case-crash",
            "workflow_id": "wf-crash",
            "kind": "agent.run.recovered",
            "content": {"reason": "Gateway restarted before the run ended."},
        },
    )
    assert store.list_open_sessions() == []

    # Replaying the recovered event (at-least-once delivery) keeps it closed.
    _apply(
        store,
        {
            "case_id": "case-crash",
            "workflow_id": "wf-crash",
            "kind": "agent.run.recovered",
            "content": {"reason": "Gateway restarted before the run ended."},
        },
    )
    assert store.list_open_sessions() == []
