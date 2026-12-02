"""SIGTERM must not lose the run.

``docker stop`` and a Kubernetes eviction send SIGTERM. Python runs no
``finally`` for it, so ``with record(...)`` never reached ``__exit__`` and a
50-step run left no file at all — while Ctrl-C sealed cleanly. The guard turns
SIGTERM into ``SystemExit``, the same unwind Ctrl-C causes.

Skipped on Windows: Windows has no catchable SIGTERM (``os.kill`` maps it to
TerminateProcess), so this is proven on the Linux CI leg.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    os.name == "nt", reason="SIGTERM is not catchable on Windows"
)

CHILD = """
import sys, time
from epi_recorder import record, get_current_session

out, ready = sys.argv[1], sys.argv[2]
with record(out, goal="sigterm"):
    session = get_current_session()
    for i in range(50):
        session.log("tool.call", tool="lookup", n=i)
    open(ready, "w").close()
    time.sleep(120)
"""


def test_sigterm_seals_the_run(tmp_path: Path):
    script = tmp_path / "child.py"
    script.write_text(CHILD, encoding="utf-8")
    out = tmp_path / "sigterm.epi"
    ready = tmp_path / "ready"

    env = dict(os.environ, EPI_NOTARIZE="0", PYTHONPATH=str(REPO))
    proc = subprocess.Popen(
        [sys.executable, str(script), str(out), str(ready)],
        env=env,
        cwd=str(REPO),
    )
    try:
        deadline = time.time() + 120
        while not ready.exists():
            if proc.poll() is not None:
                pytest.fail(f"child exited before signalling: {proc.returncode}")
            if time.time() > deadline:
                pytest.fail("child never reached the signal point")
            time.sleep(0.05)

        proc.send_signal(signal.SIGTERM)
        returncode = proc.wait(timeout=120)
    finally:
        if proc.poll() is None:
            proc.kill()

    assert returncode == 128 + signal.SIGTERM, "the process must still exit on SIGTERM"
    assert out.is_file(), "SIGTERM lost the run: no .epi was written"

    from epi_core.container import EPIContainer
    from epi_core.trust import verify_embedded_manifest_signature

    manifest = EPIContainer.read_manifest(out)
    valid, _, message = verify_embedded_manifest_signature(manifest)
    assert valid is True, message

    import json
    import zipfile

    with zipfile.ZipFile(out) as archive:
        steps = [json.loads(line) for line in archive.read("steps.jsonl").splitlines() if line]
    assert len(steps) >= 52, f"only {len(steps)} steps survived"
