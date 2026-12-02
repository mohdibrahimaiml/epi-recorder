"""Seal on SIGTERM, the signal containers actually use.

``with record(...)`` seals in ``__exit__``. Ctrl-C reaches that code because
Python raises ``KeyboardInterrupt``. SIGTERM — what ``docker stop`` and a
Kubernetes eviction send — terminates the process outright: Python runs no
``finally``, no ``atexit``, and the steps still in the temporary workspace are
lost. A 50-step run left no file at all.

The guard raises ``SystemExit`` from the handler instead, so the ``with`` block
unwinds exactly as it does on Ctrl-C and the seal still runs. It is installed
only when the process has no SIGTERM handler of its own, and only on the main
thread, so it never replaces a server's shutdown logic or breaks a worker.
"""

from __future__ import annotations

import signal
import threading
from typing import Callable, Optional


def install_termination_guard() -> Optional[Callable[[], None]]:
    """Catch SIGTERM for the life of a recording; return a restore callable.

    ``None`` means signals were left alone (not the main thread, no SIGTERM on
    this platform, a handler already installed by the application, or a
    platform that refuses the installation).
    """
    if threading.current_thread() is not threading.main_thread():
        return None
    if not hasattr(signal, "SIGTERM"):
        return None

    try:
        previous = signal.getsignal(signal.SIGTERM)
        if previous not in (signal.SIG_DFL, None):
            # The application handles SIGTERM (uvicorn, gunicorn, a supervisor).
            # Its shutdown path is the right one; do not take the signal over.
            return None

        def _raise_exit(signum: int, _frame) -> None:
            raise SystemExit(128 + signum)

        signal.signal(signal.SIGTERM, _raise_exit)
    except (ValueError, OSError, RuntimeError):
        return None

    def _restore() -> None:
        try:
            if signal.getsignal(signal.SIGTERM) is _raise_exit:
                signal.signal(signal.SIGTERM, previous)
        except (ValueError, OSError, RuntimeError):
            pass

    return _restore
