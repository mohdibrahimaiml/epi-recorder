"""Two runs started at once with the same name must never share one file.

Found by the QA pass: concurrent runs both picked ``name-2.epi`` (one run's
evidence was silently lost) or one crashed with WinError 2 while the other
renamed the shared ``.epi.tmp``.
"""
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from epi_recorder import api


@pytest.fixture
def workdir(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EPI_RECORDINGS_DIR", raising=False)
    monkeypatch.delenv("EPI_OVERWRITE", raising=False)
    return tmp_path


def test_simultaneous_claims_get_distinct_names(workdir):
    results, barrier = [], threading.Barrier(8)

    def claim():
        barrier.wait()
        results.append(api._resolve_output_path("same.epi"))

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(results)) == 8, results
    api._release_all_unused_claims()


def test_claim_is_a_lock_file_that_is_released(workdir):
    path = api._resolve_output_path("gone.epi")
    lock = path.with_name("gone.epi.lock")
    assert lock.exists() and not path.exists()  # no fake .epi while running
    assert api._resolve_output_path("gone.epi").name == "gone-2.epi"
    api._release_all_unused_claims()
    assert not lock.exists()
    assert api._resolve_output_path("gone.epi").name == "gone.epi"  # free again
    api._release_all_unused_claims()


def test_empty_placeholder_is_still_reused(workdir):
    (workdir / "epi-recordings").mkdir()
    (workdir / "epi-recordings" / "pre.epi").write_bytes(b"")
    assert api._resolve_output_path("pre.epi").name == "pre.epi"
    api._release_all_unused_claims()


def test_auto_named_runs_in_the_same_second_do_not_collide(workdir, monkeypatch):
    monkeypatch.setattr(api, "utc_now", lambda: api.datetime(2026, 1, 2, 3, 4, 5))
    a = api._auto_generate_output_path("job")
    b = api._auto_generate_output_path("job")
    assert a != b
    api._release_all_unused_claims()


SCRIPT = """
import sys, time
from epi_recorder import record
with record("same.epi", goal="run " + sys.argv[1], auto_sign=False) as r:
    r.log_step("work", {"who": sys.argv[1]})
    time.sleep(0.5)
print(r.output_path)
"""


def test_concurrent_processes_each_seal_their_own_file(workdir, monkeypatch):
    monkeypatch.setenv("HOME", str(workdir / "home"))
    monkeypatch.setenv("USERPROFILE", str(workdir / "home"))
    monkeypatch.setenv("EPI_ALLOW_UNSIGNED", "1")
    monkeypatch.setenv("EPI_NOTARIZE", "0")
    root = str(Path(__file__).resolve().parents[1])
    monkeypatch.setenv("PYTHONPATH", root)
    procs = [
        subprocess.Popen([sys.executable, "-c", SCRIPT, str(i)], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, cwd=workdir)
        for i in range(4)
    ]
    outs = [p.communicate(timeout=120) for p in procs]
    for p, (out, err) in zip(procs, outs):
        assert p.returncode == 0, err
    sealed = sorted((workdir / "epi-recordings").glob("same*.epi"))
    assert len(sealed) == 4, [s.name for s in sealed]
    assert not list((workdir / "epi-recordings").glob("*.tmp"))
    assert not list((workdir / "epi-recordings").glob("*.lock"))
