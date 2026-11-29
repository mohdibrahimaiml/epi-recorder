"""Cross-process exclusive lock for a state file (stdlib only).

Windows has no atomic O_APPEND (CPython emulates it as seek+write, so
concurrent writers overwrite each other), and there is no portable fcntl.
The lock is an adjacent ``<path>.lock`` file created with O_CREAT|O_EXCL,
which IS atomic on Windows and POSIX. Stale locks (crashed holder) are
reaped by mtime.

By default a timeout raises :class:`LockTimeoutError` instead of silently
continuing unlocked: a caller that needs the exclusion (a monotonic sequence
number, an append-only log) must never write without it. Callers that can
tolerate a best-effort lock pass ``raise_on_timeout=False`` and get the old
behaviour (warning + ``False``), which is explicit at the call site.

Extracted from the witness outbox in ``epi_core/webhook.py`` so the seal
ledger uses the identical, already-proven mechanism instead of a second
implementation (``webhook`` re-exports the old private name).
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

logger = logging.getLogger("epi.filelock")


class LockTimeoutError(TimeoutError):
    """The lock could not be taken before the timeout and the caller asked to fail."""


def _pid_alive(pid: int) -> bool:
    """Best-effort liveness check that never signals the process.

    POSIX uses ``kill(pid, 0)``. Windows must not (``os.kill`` there can
    terminate), so it opens a query-only handle and reads the exit code.
    Unknown/denied access is treated as alive: never reap a live holder.
    """
    if pid <= 0:
        return False
    if os.name == "nt":  # pragma: no cover - exercised on Windows CI
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return kernel32.GetLastError() == ERROR_ACCESS_DENIED
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


class FileLock:
    """Exclusive, cross-process lock implemented as ``<path>.lock``."""

    def __init__(
        self,
        target: Path,
        *,
        timeout: float = 10.0,
        stale_after: float = 30.0,
        raise_on_timeout: bool = True,
    ) -> None:
        self._lock_path = Path(str(target) + ".lock")
        self._timeout = max(0.5, float(timeout))
        self._stale_after = max(1.0, float(stale_after))
        self._raise_on_timeout = bool(raise_on_timeout)
        self._locked = False

    def _reap_dead_holder(self) -> bool:
        """Remove the lock when its recorded owner is gone.

        A crashed holder (``os._exit``, SIGKILL) never runs ``__exit__``, so its
        lock stays fresh. Without this, the next writer would wait the full
        ``stale_after`` (30s) and then, with ``raise_on_timeout=True``, fail —
        turning a crash into an outage instead of an immediate recovery.

        The mtime check comes first on purpose: reading the lock file on
        Windows briefly blocks the holder's delete, so a waiter that polls the
        content on every iteration can starve a healthy holder. Only locks that
        have been untouched for a moment are inspected.
        """
        try:
            age = time.time() - self._lock_path.stat().st_mtime
        except OSError:
            return False
        if age < 1.0:
            return False
        try:
            raw = self._lock_path.read_text(encoding="ascii").strip()
        except OSError:
            return False
        if not raw.isdigit():
            return False
        pid = int(raw)
        if pid == os.getpid() or _pid_alive(pid):
            return False
        # Re-check before unlinking. Between the read and here another process
        # may have released its lock and a third one created a fresh lock at
        # the same path; unlinking that would hand the lock to two writers.
        try:
            if self._lock_path.read_text(encoding="ascii").strip() != raw:
                return False
            if time.time() - self._lock_path.stat().st_mtime < 1.0:
                return False
        except OSError:
            return False
        try:
            self._lock_path.unlink(missing_ok=True)
            logger.warning("Reaped stale lock %s (holder pid %s is gone)", self._lock_path, pid)
            return True
        except OSError:
            return False

    def _give_up(self) -> bool:
        if self._raise_on_timeout:
            raise LockTimeoutError(
                f"Could not acquire lock {self._lock_path} within {self._timeout:.1f}s"
            )
        logger.warning(
            "State lock could not be taken for %s; proceeding unlocked "
            "(raise_on_timeout=False)",
            self._lock_path,
        )
        return False

    def __enter__(self) -> bool:
        deadline = time.monotonic() + self._timeout
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            return self._give_up()
        while True:
            try:
                fd = os.open(str(self._lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, str(os.getpid()).encode("ascii"))
                finally:
                    os.close(fd)
                self._locked = True
                return True
            except FileExistsError:
                if self._reap_dead_holder():
                    continue
                try:
                    age = time.time() - self._lock_path.stat().st_mtime
                    if age > self._stale_after:
                        self._lock_path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass

            except OSError:
                # Windows raises a sharing violation when another process is
                # releasing the lock at the same instant. That is contention,
                # not permission to run unlocked: retry until the deadline.
                if time.monotonic() >= deadline:
                    return self._give_up()
                time.sleep(0.01)
                continue
            if time.monotonic() >= deadline:
                return self._give_up()
            time.sleep(0.01)

    def __exit__(self, *exc) -> None:
        if self._locked:
            try:
                self._lock_path.unlink(missing_ok=True)
            except OSError:
                pass
            self._locked = False
