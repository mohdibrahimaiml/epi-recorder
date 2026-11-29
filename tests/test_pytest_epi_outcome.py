"""The pytest plugin must not record a failing test as a successful session."""

from __future__ import annotations

import time

import pytest


class _FakeSession:
    def __init__(self) -> None:
        self.exit_args = None
        self.steps = []

    def log_step(self, kind, data):  # noqa: ANN001
        self.steps.append((kind, data))

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.exit_args = (exc_type, exc_val, exc_tb)
        return False


class _FakeConfig:
    def getoption(self, name, default=None):  # noqa: ANN001
        return default


class _FakeReport:
    def __init__(self, *, passed=False, failed=False, skipped=False) -> None:
        self.passed = passed
        self.failed = failed
        self.skipped = skipped
        self.longreprtext = "assert 1 == 2"


class _FakeItem:
    def __init__(self, report, session) -> None:
        self.nodeid = "tests/test_x.py::test_y"
        self.name = "test_y"
        self._epi_session = session
        self._epi_report = report
        self._epi_start_time = time.time()
        self._epi_output_path = None
        self.config = _FakeConfig()


@pytest.mark.parametrize(
    ("report", "expected_type"),
    [
        (_FakeReport(passed=True), None),
        (_FakeReport(failed=True), AssertionError),
        (_FakeReport(skipped=True), None),
    ],
)
def test_teardown_passes_outcome_to_session(report, expected_type) -> None:
    from pytest_epi.plugin import pytest_runtest_teardown

    session = _FakeSession()
    item = _FakeItem(report, session)

    pytest_runtest_teardown(item, None)

    assert session.exit_args is not None
    assert session.exit_args[0] is expected_type
    assert any(kind == "test.result" for kind, _ in session.steps)
