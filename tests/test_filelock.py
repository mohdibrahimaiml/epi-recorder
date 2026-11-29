"""Tests for epi_core.filelock — cross-process lock semantics."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from epi_core.filelock import FileLock, LockTimeoutError


def _hold_lock(path: Path) -> Path:
    """Create a live lock file that looks fresh (not stale)."""
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("held", encoding="utf-8")
    os.utime(lock_path, (time.time(), time.time()))
    return lock_path


def test_lock_round_trip(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    with FileLock(target, timeout=1.0) as acquired:
        assert acquired is True
        assert Path(str(target) + ".lock").exists()
    assert not Path(str(target) + ".lock").exists()


def test_timeout_raises_by_default(tmp_path: Path) -> None:
    """Failing closed is the default: never write without the exclusion."""
    target = tmp_path / "state.json"
    _hold_lock(target)
    with pytest.raises(LockTimeoutError):
        with FileLock(target, timeout=0.5, stale_after=3600):
            pytest.fail("body must not run without the lock")


def test_best_effort_opt_out_returns_false(tmp_path: Path) -> None:
    """Callers that can tolerate a best-effort lock opt in explicitly."""
    target = tmp_path / "state.json"
    _hold_lock(target)
    with FileLock(target, timeout=0.5, stale_after=3600, raise_on_timeout=False) as acquired:
        assert acquired is False


def test_stale_lock_is_reaped(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    lock_path = _hold_lock(target)
    old = time.time() - 120
    os.utime(lock_path, (old, old))
    with FileLock(target, timeout=1.0, stale_after=30.0) as acquired:
        assert acquired is True
