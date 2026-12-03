"""`async with record(...)` reports to the witness exactly like `with record(...)`.

The async exit used to sign and stop: no audience resolution before signing,
no witness report, no customer storage copy, no SCITT anchor. Runs with
asyncio.run so it works without pytest-asyncio.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from epi_recorder import api as rec_api
from epi_recorder import record

WITNESS = "https://witness.customer.test/inbox"


@pytest.fixture()
def home(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("EPI_HOME", str(tmp_path))
    monkeypatch.setenv("EPI_ALLOW_UNSIGNED", "1")
    monkeypatch.setenv("EPI_AUTO_PUSH", "0")
    monkeypatch.setenv("EPI_WITNESS_URL", WITNESS)
    monkeypatch.setenv("EPI_WITNESS_SECRET", "s")
    return tmp_path


def _trace(monkeypatch) -> list[str]:
    order: list[str] = []
    cls = rec_api.EpiRecorderSession
    for name in ("_auto_scitt_anchor", "_witness_seal", "_store_customer_copy", "_auto_push_cloud"):
        monkeypatch.setattr(cls, name, lambda self, *a, _n=name, **k: order.append(_n))
    return order


def _sync(out: Path, sign: bool = False) -> None:
    with record(str(out), goal="sync run", auto_sign=sign):
        pass


def _async(out: Path, sign: bool = False) -> None:
    async def run():
        async with record(str(out), goal="async run", auto_sign=sign):
            pass

    asyncio.run(run())


def test_async_exit_runs_the_same_post_seal_steps_as_sync(home, monkeypatch):
    order = _trace(monkeypatch)
    _sync(home / "s.epi")
    sync_order, order[:] = list(order), []
    _async(home / "a.epi")
    assert sync_order == ["_witness_seal", "_store_customer_copy", "_auto_push_cloud"]
    assert order == sync_order
    assert (home / "a.epi").is_file()


def test_async_run_reports_with_the_entries_its_seal_allocated(home, monkeypatch):
    """The report must carry the audience entries the signed seal allocated,
    so no 'witness audience missing' gap is recorded."""
    monkeypatch.setenv("EPI_KEYS_DIR", str(home / "keys"))
    monkeypatch.setenv("EPI_KEY_PASSWORD", "test-pw")
    import epi_core.webhook as webhook

    reports: list[dict] = []

    def fake_report_seal(path, **kw):
        reports.append(kw)
        return {"_outcome": {"delivered": [WITNESS]}}

    monkeypatch.setattr(webhook, "report_seal", fake_report_seal)
    gaps: list[str] = []
    import epi_core.checkpoints as checkpoints

    monkeypatch.setattr(checkpoints, "record_gap", lambda _d, msg: gaps.append(msg))

    _sync(home / "s.epi", sign=True)
    _async(home / "a.epi", sign=True)
    assert len(reports) == 2, "both paths must report to the witness"
    sync_kw, async_kw = reports
    assert async_kw["urls"] == sync_kw["urls"] == [WITNESS]
    assert set(async_kw["audience_entries"]) == set(sync_kw["audience_entries"])
    assert async_kw["audience_entries"], "the async seal allocated no witness entries"
    assert not gaps
